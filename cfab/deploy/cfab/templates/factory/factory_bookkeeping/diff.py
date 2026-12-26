"""diff.py — DIFF.md + diff.html generation.

Produces two artifacts per run, both written into
``~/.cfab/factory/runs/{run_id}/``:

- ``DIFF.md`` — Markdown wrapping the raw ``git diff`` output in a
  fenced ``diff`` code block. Quick to read in the UI and in Code
  review tools.
- ``diff.html`` — Self-contained HTML rendering of the same diff with
  syntax highlighting via the ``diff2html`` CDN library. Useful when
  the UI opens the file in a new browser tab.

Both files run all user content through ``html.escape()`` to prevent
XSS if the diff.html is ever served from the UI (the worktree author
controls the diff content, but we still escape as a hardening measure).

Diff command uses the 3-dot syntax ``git diff {base}...{dev}`` so that
only commits unique to ``dev`` are shown (merge commits from ``base``
into ``dev`` do not pollute the output).
"""

from __future__ import annotations

import html
import logging
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)


DIFF_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Factory Diff: {run_id}</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/diff2html/bundles/css/diff2html.min.css" />
<script src="https://cdn.jsdelivr.net/npm/diff2html/bundles/js/diff2html-ui.min.js"></script>
<style>
  body {{ margin: 0; padding: 1rem; font-family: -apple-system, BlinkMacSystemFont,
    'Segoe UI', Roboto, sans-serif; background: #1a1a1a; color: #e0e0e0; }}
  h1 {{ font-size: 1.25rem; margin-top: 0; }}
  .meta {{ font-family: monospace; font-size: 0.85rem; color: #888;
    margin-bottom: 1rem; }}
  #diff-container {{ background: #fff; color: #000; border-radius: 6px;
    padding: 0.5rem; }}
</style>
</head>
<body>
<h1>Factory Diff</h1>
<div class="meta">
  Run: {run_id} &middot; Range: {base}...{dev}
</div>
<div id="diff-container"></div>
<script type="text/plain" id="diff-source">{diff_escaped}</script>
<script>
  const diffString = document.getElementById('diff-source').textContent;
  const targetElement = document.getElementById('diff-container');
  const ui = new Diff2HtmlUI(targetElement, diffString, {{
    drawFileList: true,
    matching: 'lines',
    outputFormat: 'side-by-side',
  }});
  ui.draw();
</script>
</body>
</html>
"""


def _run_git_diff(
    project_root: Path,
    base_branch: str,
    dev_branch: str,
    timeout: int = 90,
) -> str | None:
    """Run ``git diff base...dev`` and return stdout, or None on error."""
    cmd = ["git", "diff", f"{base_branch}...{dev_branch}"]
    try:
        completed = subprocess.run(
            cmd,
            cwd=str(project_root),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        logger.warning(
            "_run_git_diff: failed (cwd=%s, %s): %s",
            project_root,
            " ".join(cmd),
            exc,
        )
        return None

    if completed.returncode != 0:
        logger.warning(
            "_run_git_diff: git returned %d, stderr=%s",
            completed.returncode,
            completed.stderr.strip()[:500],
        )
        return None

    return completed.stdout


def generate_diff_artifacts(
    run_id: str,
    *,
    project_root: Path | str,
    base_branch: str,
    dev_branch: str,
    run_dir: Path | str,
    timeout: int = 90,
) -> tuple[Path | None, Path | None]:
    """Write ``DIFF.md`` and ``diff.html`` into ``run_dir``.

    Best-effort — if the underlying ``git diff`` fails (branch deleted,
    permissions, timeout), the function logs a warning and returns
    ``(None, None)`` instead of raising. The run is still considered
    complete.

    Args:
        run_id: Run id (used in HTML page title).
        project_root: Absolute path to the canonical repo (NOT the
            worktree — the diff lives in the canonical repo's history).
        base_branch: Base branch (e.g. ``main``).
        dev_branch: Dev branch (e.g. ``dev-feature-x``).
        run_dir: Absolute path to ``~/.cfab/factory/runs/{run_id}/``.
        timeout: Subprocess timeout in seconds (default 90; the
            orchestrator's Bash timeout is 120s).

    Returns:
        Tuple ``(diff_md_path | None, diff_html_path | None)``.
    """
    project_root = Path(project_root)
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)

    diff_text = _run_git_diff(project_root, base_branch, dev_branch, timeout)
    if diff_text is None:
        logger.warning(
            "generate_diff_artifacts: skipping artifacts for run %s "
            "(git diff failed)",
            run_id,
        )
        return None, None

    # --- DIFF.md ---
    md_path = run_dir / "DIFF.md"
    md_body = (
        f"# Factory Diff\n\n"
        f"- **Run:** `{run_id}`\n"
        f"- **Range:** `{base_branch}...{dev_branch}`\n"
        f"- **Project:** `{project_root}`\n\n"
        f"```diff\n{diff_text}\n```\n"
    )
    try:
        md_path.write_text(md_body, encoding="utf-8")
    except OSError as exc:
        logger.warning(
            "generate_diff_artifacts: failed to write %s: %s",
            md_path,
            exc,
        )
        md_path = None

    # --- diff.html (XSS hardening via html.escape) ---
    html_path: Path | None = run_dir / "diff.html"
    diff_escaped = html.escape(diff_text)
    html_body = DIFF_HTML_TEMPLATE.format(
        run_id=html.escape(run_id),
        base=html.escape(base_branch),
        dev=html.escape(dev_branch),
        diff_escaped=diff_escaped,
    )
    try:
        html_path.write_text(html_body, encoding="utf-8")
    except OSError as exc:
        logger.warning(
            "generate_diff_artifacts: failed to write %s: %s",
            html_path,
            exc,
        )
        html_path = None

    return md_path, html_path
