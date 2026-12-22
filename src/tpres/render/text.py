"""Text rendering helpers: wrapping, figlet, syntax-highlight hook.

FR-RENDER-08 (title headings through pyfiglet) and FR-RENDER-09 (code
highlighting via a hook with no hard dependency — plain monospace rendering
when no highlighter is available).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from tpres.canvas.cell import TextStyle

if TYPE_CHECKING:
    from tpres.deck.model import Span

# A highlight hook maps (language, source) to per-line styled runs, or None to
# decline (FR-RENDER-09: plain monospace fallback).
HighlightHook = Callable[[str, str], list[list[tuple[str, TextStyle]]] | None]


def wrap_text(text: str, width: int) -> list[str]:
    """Word-wrap plain text to *width* columns, preserving explicit newlines."""
    if width <= 0:
        return []
    lines: list[str] = []
    for source_line in text.splitlines() or [""]:
        if not source_line.strip():
            lines.append("")
            continue
        current = ""
        for word in source_line.split():
            # Hard-split words longer than the line.
            while len(word) > width:
                if current:
                    lines.append(current)
                    current = ""
                lines.append(word[:width])
                word = word[width:]
            if not current:
                current = word
            elif len(current) + 1 + len(word) <= width:
                current = f"{current} {word}"
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
    return lines


def wrap_spans(spans: list[Span], width: int) -> list[list[tuple[str, TextStyle]]]:
    """Word-wrap styled spans, returning per-line (text, style) runs.

    Character styles come from :class:`~tpres.deck.model.Span` (bold/italic/
    code, FR-PARSE-07). Wrapping never splits a word unless it exceeds *width*.
    """
    if width <= 0:
        return []
    # Expand spans into characters with their style.
    chars: list[tuple[str, TextStyle]] = []
    for span in spans:
        style = TextStyle(
            attrs=(1 if span.bold else 0) | (4 if span.code else 0),
        )
        chars.extend((ch, style) for ch in span.text)
    if not chars:
        return []

    lines: list[list[tuple[str, TextStyle]]] = [[]]
    col = 0
    word_chars: list[tuple[str, TextStyle]] = []

    def flush_word() -> None:
        nonlocal col
        if not word_chars:
            return
        # Hard-split oversized words.
        while len(word_chars) > width:
            if lines[-1]:
                lines.append([])
                col = 0
            lines[-1].extend(word_chars[:width])
            del word_chars[:width]
            col = width
        if col + len(word_chars) > width and lines[-1]:
            lines.append([])
            col = 0
        _append_run(lines[-1], word_chars)
        col += len(word_chars)
        word_chars.clear()

    for ch, style in chars:
        if ch == "\n":
            flush_word()
            lines.append([])
            col = 0
        elif ch == " ":
            flush_word()
            if col and lines[-1]:
                _append_run(lines[-1], [(" ", style)])
                col += 1
        else:
            word_chars.append((ch, style))
    flush_word()
    while lines and not lines[-1]:
        lines.pop()
    return lines or [[]]


def _append_run(line: list[tuple[str, TextStyle]], runs: list[tuple[str, TextStyle]]) -> None:
    """Append runs to a line, merging adjacent same-style runs."""
    for text, style in runs:
        if line and line[-1][1] == style:
            last_text, last_style = line[-1]
            line[-1] = (last_text + text, last_style)
        else:
            line.append((text, style))


def render_figlet(text: str, font: str = "standard") -> list[str] | None:
    """Render *text* through pyfiglet (FR-RENDER-08).

    Returns the figlet lines, or ``None`` when rendering fails — callers fall
    back to plain text (NFR-07 graceful degradation). The ``.flf`` resolution
    order (style-specified path → ``~/.config/tpres/fonts/`` → bundled/system)
    is applied by :func:`tpres.style.loader.resolve_figlet_font` (M2).
    """
    try:
        import pyfiglet

        from tpres.style.loader import resolve_figlet_font

        rendered = pyfiglet.figlet_format(text, font=resolve_figlet_font(font))
    except Exception:
        return None
    lines = rendered.splitlines()
    # Strip trailing blank lines but keep internal structure.
    while lines and not lines[-1].strip():
        lines.pop()
    return lines or None


def scale_figlet(lines: list[str], max_width: int, max_height: int) -> list[str]:
    """Scale figlet ASCII art up to use the available canvas (FR-RENDER-08).

    A pyfiglet font renders at a fixed size, so on a large terminal titles
    would otherwise occupy a small corner. Each glyph cell becomes an integer
    multiple of its base size (columns duplicated horizontally, the whole art
    repeated vertically per band), so the result stays crisp at any scale and
    the aspect ratio is preserved. The largest factor that fits both
    *max_width* and *max_height* is chosen; the art is returned unchanged
    when only 1x fits.
    """
    if not lines or max_width <= 0 or max_height <= 0:
        return lines
    art_w = max((len(line) for line in lines), default=0)
    art_h = len(lines)
    if art_w <= 0 or art_h <= 0:
        return lines
    factor = min(max_width // art_w, max_height // art_h)
    if factor <= 1:
        return lines
    scaled: list[str] = []
    for _ in range(factor):
        for line in lines:
            scaled.append("".join(ch * factor for ch in line))
    return scaled


def highlight_lines(
    source: str, lang: str | None, hook: HighlightHook | None, base: TextStyle
) -> list[list[tuple[str, TextStyle]]]:
    """Apply the syntax-highlight hook if present; else plain lines (FR-RENDER-09)."""
    lines = source.splitlines() or [""]
    if hook is not None and lang:
        try:
            styled = hook(lang, source)
        except Exception:
            styled = None
        if styled is not None and len(styled) == len(lines):
            return styled
    plain = TextStyle(fg=base.fg, bg=base.bg)
    return [[(line, plain)] for line in lines]
