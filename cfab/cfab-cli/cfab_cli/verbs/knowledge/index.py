"""index update-codemap / refine-codemap / prune-codemap verbs (R5, §5.3).

index update-codemap CASCADE:
  WRITE DIFF.md [+P11]
  -> R/E/W/DELETE code-map/**/index.md
  -> EDIT index.json files[]+components[] partition ONLY [D10/P6]
  -> EDIT projects.json freshness via shared primitive [D6]
  -> [hook reindex]  ← no-op stub (search-absorption sibling)

index refine-codemap CASCADE:
  R/E code-map/**/index.md ONLY
  (no git, no projects.json, no index.json)
  -> [hook reindex]

index.json 3-writer partition (D10/P6) is enforced by construction:
  update-codemap can write ONLY files[]+components[].
  system* can write ONLY systems[].
  This file never touches systems[].
"""

from __future__ import annotations

import json
import re as _re
import sys
from pathlib import Path
from typing import Optional

import click

from ...config import CFAB_DIR
from ...engine.hooks import now_utc, update_project_freshness
from ...engine.transaction import Transaction
from ...io.json_ops import read_json_optional
from ...index_engine.plan import ROOT, node_path, normalize_source_path
from ...io.markdown_ops import read_markdown_optional
from ...validation.errors import PreconditionError, ValidationError
from ... import envelope as env
from .arguments import safe_id


def _normalized_or_refuse(verb: str, source_path: str) -> str:
    """The canonical directory of *source_path*, or the envelope's refusal of `..` and a backslash."""
    try:
        return normalize_source_path(source_path)
    except ValidationError as exc:
        env.error(verb, exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)


def _hook_reindex(cfab_dir: "Path | None" = None) -> None:
    """Replay any pending journal markers (startup/next-op seam, R3)."""
    if cfab_dir is None:
        from ...config import CFAB_DIR as _cd
        cfab_dir = _cd
    from ...search import journal
    from ...search.write_through import derive_from_disk
    try:
        journal.replay(cfab_dir, derive_from_disk)
    except Exception:
        import logging
        logging.getLogger("cfab.verbs.index").warning(
            "journal replay failed (non-fatal)", exc_info=True
        )


@click.group("index", cls=env.GatewayGroup)
def index_group() -> None:
    """Knowledge-layer index verbs: maintenance of a complete project and the initial-index run.

    ``run`` and ``remove`` are intentionally unregistered; invoking them emits
    the structured ``UNKNOWN_VERB`` envelope with exit code 3.
    """


_NOT_INDEXED_STATUSES = ("pending", "in_progress", "failed")


def _refuse_not_indexed(registry: Optional[dict], project_id: str) -> None:
    # Stamping complete here would mark a half-built map as indexed.
    for entry in (registry or {}).get("projects", []):
        if isinstance(entry, dict) and entry.get("id") == project_id:
            status = entry.get("status")
            if status in _NOT_INDEXED_STATUSES:
                raise PreconditionError(
                    f"update-codemap: project '{project_id}' is not fully indexed (status '{status}'). "
                    "Complete its run with `cfab index write-node` and `cfab index finalize` first.",
                    details={"reason": "not_indexed", "project_id": project_id, "status": status},
                )
            return


@index_group.command("update-codemap")
@click.argument("project_id", callback=safe_id)
@click.argument("source_path")
@click.option("--index-md-file", "index_md_file", default="-", help="Path to new index.md content, or '-' for stdin.")
@click.option(
    "--files-json",
    "files_json",
    default=None,
    help=(
        "JSON array replacing index.json files[] WHOLESALE. Omit to preserve "
        "the existing array untouched; pass '[]' to clear it explicitly."
    ),
)
@click.option(
    "--components-json",
    "components_json",
    default=None,
    help=(
        "JSON array replacing index.json components[] WHOLESALE. Omit to "
        "preserve the existing array untouched; pass '[]' to clear it explicitly."
    ),
)
@click.option("--diff-content", "diff_content", default="", help="Content for DIFF.md [+P11]")
@click.option("--git-commit", "git_commit", default="", help="Git commit SHA to record in projects.json git_commit (R2/G9).")
@click.option("--branch", "branch", default="", help="Git branch name to record in projects.json branch (R2/G9).")
@click.pass_context
def update_codemap(
    ctx: click.Context,
    project_id: str,
    source_path: str,
    index_md_file: str,
    files_json: str | None,
    components_json: str | None,
    diff_content: str,
    git_commit: str,
    branch: str,
) -> None:
    """Update a project's code-map index.md and index.json files[]+components[] partition.

    Enforces the index.json 3-writer partition: only files[] and components[]
    are written here — never systems[] (D10/P6).

    --files-json/--components-json replace their arrays WHOLESALE when
    provided; when OMITTED the existing arrays are preserved untouched —
    omission is never destructive (an explicit '[]' is how you clear).

    Pass --git-commit and --branch so the agent's computed SHA/branch are
    persisted to projects.json (R2/G9).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    knowledge_dir = cfab_dir / "knowledge"
    proj_dir = knowledge_dir / "projects" / project_id
    directory = _normalized_or_refuse("index update-codemap", source_path)

    try:
        if index_md_file == "-":
            index_md_content = sys.stdin.read()
        else:
            bp = Path(index_md_file)
            if not bp.exists():
                raise PreconditionError(
                    f"update-codemap: index-md-file not found: {index_md_file}",
                    details={"index_md_file": index_md_file},
                )
            index_md_content = bp.read_text(encoding="utf-8")
    except PreconditionError:
        raise
    except Exception as exc:
        env.error("index update-codemap", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    try:
        try:
            new_files = json.loads(files_json) if files_json is not None else None
            new_components = json.loads(components_json) if components_json is not None else None
        except json.JSONDecodeError as exc:
            raise PreconditionError(
                f"update-codemap: invalid JSON argument: {exc}",
                details={"error": str(exc)},
            )

        now = now_utc()
        code_map_index = proj_dir / node_path(directory)
        diff_md = proj_dir / "DIFF.md"
        index_json_file = proj_dir / "index.json"
        projects_json = knowledge_dir / "projects.json"

        # A caller-supplied commit and branch let freshness reach up-to-date.
        freshness: dict = {"indexed_at": now, "status": "complete"}
        if git_commit:
            freshness["git_commit"] = git_commit
        if branch:
            freshness["branch"] = branch

        touched = [str(code_map_index), str(index_json_file), str(projects_json)]
        if diff_content:
            touched.append(str(diff_md))

        from ...search.write_through import derive_from_disk
        from ...search import journal

        # Multi-file written-set: treat code_map_index + optional diff_md as one
        # logical unit (R1 / multi-file note).
        written_set = [code_map_index]
        if diff_content:
            written_set.append(diff_md)

        # Everything written back is read under both locks, so another writer's change is kept.
        with Transaction(cfab_dir, lock_files=[index_json_file, projects_json]) as txn:
            _refuse_not_indexed(read_json_optional(projects_json), project_id)
            # Only the files[] and components[] partitions change; an omitted flag leaves its array alone.
            index_data = read_json_optional(index_json_file) or {}
            if new_files is not None:
                index_data["files"] = new_files
            if new_components is not None:
                index_data["components"] = new_components
            index_data["updated_at"] = now
            projects_data = update_project_freshness(
                projects_json_path=projects_json,
                project_id=project_id,
                freshness_fields=freshness,
            )
            if diff_content:
                txn.write_markdown(diff_md, diff_content)
            txn.write_markdown(code_map_index, index_md_content)
            txn.write_json(index_json_file, index_data)
            txn.write_json(projects_json, projects_data)
        # Journal the full written-set as one marker.
        marker = journal.write_marker(
            cfab_dir,
            written_paths=[(p, "upsert") for p in written_set],
        )
        derive_from_disk(cfab_dir, written_paths=written_set)
        if marker is not None:
            journal.clear(marker)

        _hook_reindex(cfab_dir)

    except (PreconditionError,) as exc:
        env.error("index update-codemap", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("index update-codemap", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "index update-codemap",
        statuses={project_id: "indexed"},
        files_touched=touched,
    )


@index_group.command("refine-codemap")
@click.argument("project_id", callback=safe_id)
@click.argument("source_path")
@click.option("--index-md-file", "index_md_file", default="-", help="Path to refined index.md content, or '-' for stdin.")
@click.pass_context
def refine_codemap(
    ctx: click.Context,
    project_id: str,
    source_path: str,
    index_md_file: str,
) -> None:
    """Refine a project's code-map index.md ONLY.

    Does NOT touch git, projects.json, or index.json.
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    knowledge_dir = cfab_dir / "knowledge"
    proj_dir = knowledge_dir / "projects" / project_id
    directory = _normalized_or_refuse("index refine-codemap", source_path)

    try:
        if index_md_file == "-":
            index_md_content = sys.stdin.read()
        else:
            bp = Path(index_md_file)
            if not bp.exists():
                raise PreconditionError(
                    f"refine-codemap: index-md-file not found: {index_md_file}",
                    details={"index_md_file": index_md_file},
                )
            index_md_content = bp.read_text(encoding="utf-8")
    except PreconditionError:
        raise
    except Exception as exc:
        env.error("index refine-codemap", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    try:
        code_map_index = proj_dir / node_path(directory)

        from ...search.write_through import derive_from_disk
        from ...search import journal

        with Transaction(cfab_dir) as txn:
            txn.write_markdown(code_map_index, index_md_content)
        marker = journal.write_marker(
            cfab_dir,
            written_paths=[(code_map_index, "upsert")],
        )
        derive_from_disk(cfab_dir, written_paths=[code_map_index])
        if marker is not None:
            journal.clear(marker)

        _hook_reindex(cfab_dir)

    except (PreconditionError,) as exc:
        env.error("index refine-codemap", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("index refine-codemap", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "index refine-codemap",
        statuses={project_id: "refined"},
        files_touched=[str(code_map_index)],
    )


# ---------------------------------------------------------------------------
# index prune-codemap — remove a code-map node for a deleted source directory
# ---------------------------------------------------------------------------


def prune_contents_rows(content: str, child_name: str) -> str:
    """Remove table rows / list items in *content* that reference *child_name*.

    Used to prune a deleted directory out of its parent code-map ``index.md``
    Contents table.  Matches the child name as a path token (``child/``,
    ``[child]``, ``(child/index.md)``, or a bare ``| child |`` cell) on lines
    that are markdown table rows (``|``) or list items (``-``/``*``).  Other
    lines are never touched.
    """
    token = _re.compile(
        r"(^|[|\s\[\(/`])" + _re.escape(child_name) + r"($|[\]\)/\s|`])"
    )
    kept: list[str] = []
    for line in content.split("\n"):
        stripped = line.strip()
        is_row = stripped.startswith("|") or stripped.startswith("- ") or stripped.startswith("* ")
        if is_row and token.search(stripped):
            continue
        kept.append(line)
    return "\n".join(kept)


@index_group.command("prune-codemap")
@click.argument("project_id", callback=safe_id)
@click.argument("source_path")
@click.pass_context
def prune_codemap(
    ctx: click.Context,
    project_id: str,
    source_path: str,
) -> None:
    """Prune a code-map node whose source directory no longer exists (G10).

    CASCADE:
      DELETE code-map/{source_path}/index.md (+ search-index row)
      -> EDIT parent index.md (prune the Contents-table/list row)
      -> EDIT index.json files[] (drop entries under the pruned path)

    Prune bottom-up: the verb refuses to prune a node that still has child
    index.md nodes.  The code-map root cannot be pruned.  projects.json
    freshness is untouched (that belongs to update-codemap).
    """
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    knowledge_dir = cfab_dir / "knowledge"
    proj_dir = knowledge_dir / "projects" / project_id

    source_rel = _normalized_or_refuse("index prune-codemap", source_path)
    try:
        if source_rel == ROOT:
            raise PreconditionError(
                "index prune-codemap: cannot prune the code-map root — pass a "
                "directory path relative to the project root",
                details={"source_path": source_path},
                code="VALIDATION_ERROR",
            )

        node_dir = proj_dir / "code-map" / source_rel
        node_index = node_dir / "index.md"
        if not node_index.exists():
            raise PreconditionError(
                f"index prune-codemap: no code-map node at '{source_rel}' for project "
                f"'{project_id}'",
                details={"source_path": source_rel, "expected": str(node_index)},
            )

        # Bottom-up gate: refuse while child nodes remain.
        children = sorted(
            child.name
            for child in node_dir.iterdir()
            if child.is_dir() and (child / "index.md").exists()
        )
        if children:
            raise PreconditionError(
                f"index prune-codemap: node '{source_rel}' still has child code-map "
                f"node(s) {children} — prune bottom-up (children first)",
                details={"children": children},
            )

        now = now_utc()
        child_name = source_rel.rsplit("/", 1)[-1]
        parent_rel = source_rel.rsplit("/", 1)[0] if "/" in source_rel else ""
        parent_index = (
            proj_dir / "code-map" / parent_rel / "index.md"
            if parent_rel
            else proj_dir / "code-map" / "index.md"
        )

        # Prune the parent's Contents row (only when the parent node exists).
        parent_update: str | None = None
        if parent_index.exists():
            parent_content = read_markdown_optional(parent_index) or ""
            pruned = prune_contents_rows(parent_content, child_name)
            if pruned != parent_content:
                parent_update = pruned

        # index.json files[] — drop entries under the pruned code-map path.
        # (components[]/systems[] are never touched: files[] is this verb's
        # only index.json partition interaction.)
        index_json_file = proj_dir / "index.json"
        index_data = read_json_optional(index_json_file) or {}
        prefix = f"code-map/{source_rel}/"

        def _references_pruned(entry) -> bool:
            if isinstance(entry, str):
                return entry.startswith(prefix)
            if isinstance(entry, dict):
                p = entry.get("path", "")
                return isinstance(p, str) and p.startswith(prefix)
            return False

        old_files = index_data.get("files", [])
        new_files = [f for f in old_files if not _references_pruned(f)]
        index_changed = len(new_files) != len(old_files)
        if index_changed:
            index_data["files"] = new_files
            index_data["updated_at"] = now

        touched = [str(node_index)]
        if parent_update is not None:
            touched.append(str(parent_index))
        if index_changed:
            touched.append(str(index_json_file))

        from ...search.write_through import derive_from_disk
        from ...search import journal

        # 1. Commit the parent/index.json edits via Transaction.
        with Transaction(cfab_dir, lock_files=[index_json_file]) as txn:
            if parent_update is not None:
                txn.write_markdown(parent_index, parent_update)
            if index_changed:
                txn.write_json(index_json_file, index_data)
        # 2. File-first delete ordering (same as system delete): durable delete
        #    marker before the unlink, derive, then clear.
        marker = journal.write_marker(
            cfab_dir,
            deleted_paths=[node_index],
        )
        node_index.unlink(missing_ok=True)
        derive_from_disk(cfab_dir, deleted_paths=[node_index])
        if marker is not None:
            journal.clear(marker)

        # 3. Remove the now-empty node directory (best-effort).
        try:
            node_dir.rmdir()
        except OSError:
            pass

        _hook_reindex(cfab_dir)

    except (PreconditionError,) as exc:
        env.error("index prune-codemap", exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error("index prune-codemap", env.EC_IO, str(exc), exit_code=env.EXIT_IO)

    env.success(
        "index prune-codemap",
        statuses={source_rel: "pruned"},
        files_touched=touched,
    )
