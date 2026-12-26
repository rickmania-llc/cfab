"""MCP process detection and restart notification for CFAB branch management.

Scans /proc for running cfab-mcp processes and generates user-facing
restart advisory messages after branch operations that invalidate
in-memory state (e.g., cached embeddings).
"""

import os
from pathlib import Path


def find_mcp_processes() -> list[dict]:
    """Find running MCP server processes by scanning /proc.

    Looks for processes with 'cfab-mcp' or 'cfab_mcp' in their
    command line. Only scans numeric directories in /proc/ (PIDs).

    Returns:
        List of dicts with 'pid' (int) and 'cmdline' (str) for each
        matching process. Returns empty list if /proc is not available
        or no matching processes are found.
    """
    results = []
    proc_path = Path("/proc")

    if not proc_path.exists():
        return results

    for entry in proc_path.iterdir():
        # Only look at numeric directories (PIDs)
        if not entry.name.isdigit():
            continue

        # Skip our own process
        pid = int(entry.name)
        if pid == os.getpid():
            continue

        try:
            cmdline_path = entry / "cmdline"
            cmdline_raw = cmdline_path.read_bytes()

            if not cmdline_raw:
                continue

            # /proc/{pid}/cmdline uses null bytes as separators
            cmdline = cmdline_raw.decode("utf-8", errors="replace").replace("\x00", " ").strip()

            if "cfab-mcp" in cmdline or "cfab_mcp" in cmdline:
                results.append({
                    "pid": pid,
                    "cmdline": cmdline,
                })

        except (PermissionError, FileNotFoundError):
            # Process may have exited or we lack permissions — skip
            continue
        except (OSError, UnicodeDecodeError):
            # Other filesystem or encoding errors — skip
            continue

    return results


def notify_restart_needed() -> str:
    """Generate a restart advisory message if MCP processes are running.

    Scans for running MCP server processes and returns a human-readable
    message advising the user to restart them. If no MCP processes are
    found, returns an empty string.

    Returns:
        Advisory message with PIDs if MCP processes are found,
        empty string if none are running.
    """
    processes = find_mcp_processes()

    if not processes:
        return ""

    pids = [str(p["pid"]) for p in processes]
    pid_list = ", ".join(pids)

    if len(processes) == 1:
        return (
            f"MCP server is running (PID {pid_list}). "
            "Restart it to pick up the new branch's knowledge base."
        )
    else:
        return (
            f"MCP servers are running (PIDs: {pid_list}). "
            "Restart them to pick up the new branch's knowledge base."
        )
