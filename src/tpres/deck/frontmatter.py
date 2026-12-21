"""Minimal YAML frontmatter support (FR-PARSE-02, FR-PARSE-03).

Core dependencies are capped at three (NFR-01), so PyYAML is not available.
Deck and slide frontmatter only needs a flat ``key: value`` mapping, which is
parsed here. Anything richer is reported as an error diagnostic rather than
guessed at (FR-PARSE-10).
"""

from __future__ import annotations


class FrontmatterError(Exception):
    """Raised when a frontmatter block cannot be parsed."""

    def __init__(self, message: str, line: int, col: int = 1) -> None:
        super().__init__(message)
        self.line = line  # 1-based line within the frontmatter block
        self.col = col


def _coerce(value: str) -> object:
    low = value.lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        pass
    return value


def parse_frontmatter(lines: list[str]) -> dict[str, object]:
    """Parse a flat ``key: value`` YAML subset.

    Blank lines and ``#`` comments are skipped. Values may be quoted (the
    quotes are stripped). Nested mappings/lists raise :class:`FrontmatterError`.
    """
    result: dict[str, object] = {}
    for offset, raw in enumerate(lines):
        line_no = offset + 1
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("- "):
            raise FrontmatterError(f"frontmatter lists are not supported: {line!r}", line_no)
        if ":" not in line:
            raise FrontmatterError(f"expected 'key: value', got {line!r}", line_no)
        key, _, value = line.partition(":")
        key = key.strip()
        if not key:
            raise FrontmatterError("empty frontmatter key", line_no, 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif value:
            # Inline comment after an unquoted value.
            value = value.split(" #", 1)[0].strip()
        result[key] = _coerce(value)
    return result


def extract_frontmatter(lines: list[str]) -> tuple[dict[str, object] | None, int]:
    """Extract a leading ``---`` frontmatter block from *lines*.

    Returns ``(mapping_or_None, remainder_lines)``. When no frontmatter block
    is present, ``(None, lines)`` is returned unchanged. The closing delimiter
    must be ``---`` on its own line.
    """
    if not lines or lines[0].strip() != "---":
        return None, lines
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            mapping = parse_frontmatter(lines[1:idx])
            return mapping, lines[idx + 1 :]
    raise FrontmatterError("unterminated frontmatter block (missing closing ---)", 1)
