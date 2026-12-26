"""Markdown file I/O for the cfab CLI."""

from __future__ import annotations

from pathlib import Path


class MarkdownReadError(Exception):
    """Raised when a markdown file cannot be read."""


class MarkdownWriteError(Exception):
    """Raised when a markdown file cannot be written."""


def read_markdown(path: Path) -> str:
    """Read a markdown file and return its contents.

    Raises:
        MarkdownReadError: If the file is missing or unreadable.
    """
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise MarkdownReadError(f"File not found: {path}")
    except PermissionError:
        raise MarkdownReadError(f"Permission denied reading: {path}")
    except OSError as exc:
        raise MarkdownReadError(f"Error reading {path}: {exc}")


def read_markdown_optional(path: Path) -> str | None:
    """Read a markdown file; return None if it does not exist."""
    if not path.exists():
        return None
    return read_markdown(path)


def write_markdown(path: Path, content: str) -> None:
    """Write *content* to *path*.

    Creates parent directories if they do not exist.

    Raises:
        MarkdownWriteError: If the file cannot be written.
    """
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    except PermissionError:
        raise MarkdownWriteError(f"Permission denied writing: {path}")
    except OSError as exc:
        raise MarkdownWriteError(f"Error writing {path}: {exc}")
