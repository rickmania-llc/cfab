"""Follows the fences of a list entry line by line as Markdown does, and claims none that it is not sure of."""

from __future__ import annotations

import re

from .backlog_markdown import _is_fence_close, _match_fence_open

_RULE_RE = re.compile(r"([-*_])(?: *\1){2,} *$")
_ITEM_RE = re.compile(r"(?:[-*+]|(\d{1,9})[.)])( +|$)")
# Each level reads the rest of the line again, and nobody begins so many list entries on one line.
_MOST_AT_ONCE = 20


class CodeBlocks:
    """The fences below the first line of an entry whose text begins at the column *base*."""

    def __init__(self, base: int) -> None:
        self._levels = [base]
        self._fence: tuple[str, int, int] | None = None
        self._in_text = True
        # Once the depth of the inner lists is in doubt, no later line counts as a fence.
        self._is_sure = True

    def holds(self, line: str) -> bool:
        """True when the next line still belongs to the open block; one with less indent ends its list entry and so the block."""
        return self._fence is not None and (not line.strip(" ") or len(line) - len(line.lstrip(" ")) >= self._fence[2])

    def takes(self, line: str) -> bool:
        """Read the next line, which holds no tab, and say whether it is a part of a code block."""
        bare = line.lstrip(" ")
        column = len(line) - len(bare)
        if self.holds(line):
            mark, length, base = self._fence
            if column - base <= 3 and _is_fence_close(bare, mark, length):
                self._fence, self._in_text = None, False
            return True
        if self._fence is not None:
            self._fence, self._in_text = None, False
        if not bare:
            self._in_text = False
            return False
        was_text, self._in_text = self._in_text, True
        return self._opens(bare, column, was_text)

    def _opens(self, bare: str, column: int, was_text: bool) -> bool:
        """Go into the list entries that begin on this line, and say whether a fence opens in the last of them."""
        depth = len(self._levels)
        while len(self._levels) > 1 and column < self._levels[-1]:
            self._levels.pop()
        is_outer, begins = len(self._levels) < depth, False
        self._is_sure = self._is_sure and column >= self._levels[0]
        while column - self._levels[-1] <= 3:
            if len(self._levels) - depth > _MOST_AT_ONCE:
                self._is_sure = False
                return False
            if opened := _match_fence_open(bare):
                # Parsers disagree about a backslash at the end of the opening line.
                self._is_sure = self._is_sure and not bare.rstrip().endswith("\\")
                self._fence = (*opened, self._levels[-1]) if self._is_sure else None
                return self._is_sure
            item = None if _RULE_RE.match(bare) else _ITEM_RE.match(bare)
            if item is None:
                break
            # Inside a paragraph only a list that begins with 1 is one, and an empty entry follows rules of its own.
            is_doubtful = was_text and not is_outer and int(item.group(1) or 1) != 1
            if is_doubtful or item.end() == len(bare):
                self._is_sure = False
                return False
            is_code = len(item.group(2)) > 4
            column += item.start(2) + 1 if is_code else item.end()
            self._levels.append(column)
            bare, begins = bare[item.end():], True
            if is_code:
                return False
        # A text with less indent may still belong to the paragraph of the inner entry.
        self._is_sure = self._is_sure and not (was_text and is_outer and not begins)
        return False

    def closing(self) -> str | None:
        """The line that ends a block which is still open."""
        if self._fence is None:
            return None
        mark, length, base = self._fence
        return " " * base + mark * length
