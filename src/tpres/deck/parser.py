"""Markdown deck parser (FR-PARSE-01..11).

Hand-rolled block parser: the core dependency budget (NFR-01) leaves no room
for a markdown library, and the tpres grammar is a small subset — ATX
headings, paragraphs, lists, fenced and indented code, inline images/links/styles
(FR-PARSE-07). All tpres syntax lives in frontmatter or HTML comments, so
deck files remain valid plain markdown (FR-PARSE-11).

Parse errors never raise: a failed region becomes a placeholder slide with a
``file:line:col`` diagnostic and the offending source line (FR-PARSE-10).

``include`` directives (FR-PARSE-06) are collected during parsing and expanded
by :mod:`tpres.deck.includes` once the file's slides exist: included files are
parsed as decks (fragments, FR-PARSE-03) and spliced in place with cycle
detection.
"""

from __future__ import annotations

import re
from pathlib import Path

from tpres.deck.directives import (
    SLIDE_KEYS,
    Directive,
    PendingDirectives,
    apply_element_directives,
    apply_slide_directive,
    parse_directive,
    split_directive_keys,
)
from tpres.deck.frontmatter import FrontmatterError, extract_frontmatter, parse_frontmatter
from tpres.deck.includes import expand_includes
from tpres.deck.model import (
    Deck,
    Diagnostic,
    Element,
    ElementKind,
    IncludeRequest,
    Slide,
    Span,
)
from tpres.diagrams.registry import default_registry

# ---------------------------------------------------------------------------
# Diagram language registry (FR-PARSE-08). The plugin registry (M7,
# FR-DIAGRAM-02) is the source of truth: a fence whose info string matches a
# registered plugin language becomes a Diagram element, anything else a Code
# element. Embedders/tests can register additional names on top.
# ---------------------------------------------------------------------------

_EXTRA_DIAGRAM_LANGUAGES: set[str] = set()


def register_diagram_language(language: str) -> None:
    """Register a fence language that renders through a diagram plugin."""
    _EXTRA_DIAGRAM_LANGUAGES.add(language.lower())


def registered_diagram_languages() -> set[str]:
    """Every language routed to diagram plugins (registry + extras)."""
    return default_registry().languages() | set(_EXTRA_DIAGRAM_LANGUAGES)


def is_diagram_language(language: str | None) -> bool:
    """True when a fence *language* routes to a diagram plugin (FR-PARSE-08)."""
    return bool(language) and language.lower() in registered_diagram_languages()


# ---------------------------------------------------------------------------
# Block-level patterns
# ---------------------------------------------------------------------------

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_FENCE_RE = re.compile(r"^(\s*)(`{3,}|~{3,})\s*(\S*)\s*$")
_LIST_ITEM_RE = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_BOLD_RE = re.compile(r"(\*\*|__)(.+?)\1", re.DOTALL)
_ITALIC_RE = re.compile(r"(?<![\*_])(\*|_)(?!\s)(.+?)(?<!\s)\1(?![\*_])", re.DOTALL)
_CODE_SPAN_RE = re.compile(r"`([^`]+)`")
_SLIDE_FRONTMATTER_KEYS = ("layout", "transition", "dur", "notes", "skip")


def _split_slides(lines: list[str]) -> list[tuple[int, list[str]]]:
    """Split on ``---`` own-line separators outside fenced code (FR-PARSE-01).

    Returns ``[(1-based-line, chunk-lines)]``; ``---`` inside a code fence does
    not split. A deck with no separators yields one chunk.
    """
    chunks: list[tuple[int, list[str]]] = []
    current: list[str] = []
    start = 1
    fence_char: str | None = None
    for index, line in enumerate(lines):
        stripped = line.strip()
        fence_match = _FENCE_RE.match(line)
        if fence_char is None:
            if stripped == "---":
                chunks.append((start, current))
                current = []
                start = index + 2
                continue
            if fence_match is not None:
                fence_char = fence_match.group(2)[0]
        elif fence_match is not None and fence_match.group(2)[0] == fence_char:
            fence_char = None
        current.append(line)
    chunks.append((start, current))
    return chunks


_FM_LINE_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_-]*)\s*:(\s|$)")


def _looks_like_frontmatter(chunk: list[str]) -> bool:
    """Heuristic: chunk is per-slide frontmatter, not slide body (FR-PARSE-03).

    A chunk qualifies only if every meaningful line is a comment or a
    ``key:`` line AND at least one line sets a *known* slide key. The
    known-key guard matters because an ATX heading is indistinguishable
    from a YAML comment to the line test: without it, a heading-only
    slide (``# Divider``) or a ``key: value`` prose slide is merged into
    the following chunk and silently dropped (FR-PARSE-01, FR-PARSE-07).
    """
    meaningful = [line for line in chunk if line.strip()]
    if not meaningful:
        return False
    keys = {_FM_LINE_RE.match(line).group(1) for line in meaningful if _FM_LINE_RE.match(line)}
    if not keys & set(_SLIDE_FRONTMATTER_KEYS):
        return False
    return all(
        (not line.strip()) or line.strip().startswith("#") or _FM_LINE_RE.match(line)
        for line in chunk
    )


def _rejoin_slide_frontmatter(
    chunks: list[tuple[int, list[str]]],
) -> list[tuple[int, list[str]]]:
    """Reassemble per-slide frontmatter that splitting tore apart (FR-PARSE-03).

    A per-slide frontmatter block ``---\\nkey: value\\n---`` is split into its
    own chunk by the separator rule. When a chunk looks like frontmatter, it is
    merged with the following chunk and re-delimited so the slide parser sees
    ``---`` ... ``---`` at chunk start.
    """
    out: list[tuple[int, list[str]]] = []
    index = 0
    while index < len(chunks):
        start_line, chunk = chunks[index]
        if (
            _looks_like_frontmatter(chunk)
            and index + 1 < len(chunks)
            and out  # there must be a preceding chunk (the opening ---)
        ):
            fm_lines = ["---", *chunk, "---"]
            next_chunk = chunks[index + 1][1]
            out.append((start_line, [*fm_lines, *next_chunk]))
            index += 2
            continue
        out.append((start_line, chunk))
        index += 1
    return out


# ---------------------------------------------------------------------------
# Inline parsing (FR-PARSE-07)
# ---------------------------------------------------------------------------


def _styled_scan(text: str, bold: bool, italic: bool, out: list[tuple[str, bool, bool]]) -> None:
    """Recursively resolve bold/italic markers into (text, bold, italic) runs."""
    candidates: list[tuple[int, int, str, bool, bool]] = []
    if not bold:
        for match in _BOLD_RE.finditer(text):
            candidates.append((match.start(), match.end(), match.group(2), True, italic))
    if not italic:
        for match in _ITALIC_RE.finditer(text):
            candidates.append((match.start(), match.end(), match.group(2), bold, True))
    candidates.sort(key=lambda c: (c[0], c[1] - c[0]))
    mark = 0
    for start, end, inner, new_bold, new_italic in candidates:
        if start < mark:
            continue
        if start > mark:
            out.append((text[mark:start], bold, italic))
        _styled_scan(inner, new_bold, new_italic, out)
        mark = end
    if mark < len(text):
        out.append((text[mark:], bold, italic))


def _emit_spans(items: list[object], chunk: str) -> None:
    """Emit styled spans from an inline chunk.

    Code spans are kept as text with ``code=True``. Links render as
    ``text (url)`` (FR-PARSE-07).
    """
    if not chunk:
        return
    segments: list[tuple[str, bool]] = []  # (text, is_code)
    pos = 0
    for code_match in _CODE_SPAN_RE.finditer(chunk):
        if code_match.start() > pos:
            segments.append((chunk[pos : code_match.start()], False))
        segments.append((code_match.group(1), True))
        pos = code_match.end()
    if pos < len(chunk):
        segments.append((chunk[pos:], False))

    for segment, is_code in segments:
        if is_code:
            items.append(Span(text=segment, code=True))
            continue
        segment = _LINK_RE.sub(lambda m: f"{m.group(1)} ({m.group(2)})", segment)
        runs: list[tuple[str, bool, bool]] = []
        _styled_scan(segment, False, False, runs)
        for run_text, bold, italic in runs:
            if run_text:
                items.append(Span(text=run_text, bold=bold, italic=italic))


def _parse_inline(text: str) -> list[object]:
    """Parse inline markdown into Span objects and image tuples.

    Images (``![alt](path)``) become ``("image", alt, path)`` tuples so the
    caller can split them into IMAGE elements (FR-PARSE-07).
    """
    items: list[object] = []
    position = 0
    for image_match in _IMAGE_RE.finditer(text):
        _emit_spans(items, text[position : image_match.start()])
        items.append(("image", image_match.group(1), image_match.group(2)))
        position = image_match.end()
    _emit_spans(items, text[position:])
    return items


def _list_spans(list_items: list[str]) -> list[Span]:
    """Parse inline markup inside list items into styled spans (FR-PARSE-07).

    Bullets keep their literal "- "/"1. " marker text; the item *content* is
    parsed exactly like a paragraph, so bold and code spans inside a bullet
    render styled instead of verbatim. Items stay one element and are joined
    with newlines (the renderer wraps each line separately).

    An item containing an inline image degrades to verbatim text: images are
    split into their own IMAGE elements only at block level, and a bullet is
    never split into several elements.
    """
    spans: list[Span] = []
    for index, raw in enumerate(list_items):
        items = _merge_spans(_parse_inline(raw))
        if any(not isinstance(item, Span) for item in items):
            spans.append(Span(text=raw))  # image in a bullet: keep it literal
            continue
        spans.extend(items)
        if index < len(list_items) - 1:
            spans.append(Span(text="\n"))
    return spans


def _merge_spans(items: list[object]) -> list[object]:
    """Merge adjacent same-style spans into single spans."""
    merged: list[object] = []
    for item in items:
        if isinstance(item, Span) and merged and isinstance(merged[-1], Span):
            prev: Span = merged[-1]  # type: ignore[assignment]
            if (prev.bold, prev.italic, prev.code) == (item.bold, item.italic, item.code):
                merged[-1] = Span(
                    text=prev.text + item.text,
                    bold=item.bold,
                    italic=item.italic,
                    code=item.code,
                )
                continue
        merged.append(item)
    return merged


# ---------------------------------------------------------------------------
# Block parsing for one slide chunk
# ---------------------------------------------------------------------------


def _parse_slide_block(
    lines: list[str],
    start_line: int,
    file: str,
    deck_dir: Path | None,
    diagnostics: list[Diagnostic],
    fragment: bool = False,
) -> Slide:
    slide = Slide(file=file, line=start_line)
    pending: PendingDirectives | None = None
    paragraph: list[str] = []
    paragraph_line = 0
    list_items: list[str] = []
    list_line = 0
    had_error = False

    def flush_paragraph() -> None:
        nonlocal paragraph, paragraph_line, pending
        text = " ".join(paragraph).strip()
        line = paragraph_line  # capture before the reset (lint locations, FR-EDIT-05)
        paragraph = []
        paragraph_line = 0
        if text:
            elements = _inline_to_elements(
                text,
                file=file,
                line=line,
                deck_dir=deck_dir,
                pending=pending,
                diagnostics=diagnostics,
            )
            slide.elements.extend(elements)
            pending = None  # directive applies to the next block only

    def flush_list() -> None:
        nonlocal list_items, list_line, pending
        if list_items:
            spans = _list_spans(list_items)
            element = Element(
                kind=ElementKind.TEXT,
                text="".join(span.text for span in spans),
                spans=spans,
                file=file,
                line=list_line,
            )
            if pending is not None:
                apply_element_directives(element, pending, diagnostics)
            slide.elements.append(element)
            list_items = []
            list_line = 0
            pending = None

    def flush_all() -> None:
        flush_paragraph()
        flush_list()

    def consume_pending(element: Element) -> None:
        nonlocal pending
        if pending is not None:
            apply_element_directives(element, pending, diagnostics)
            pending = None

    index = 0
    while index < len(lines):
        raw = lines[index]
        line_no = start_line + index
        stripped = raw.strip()

        # Per-slide frontmatter at chunk start (FR-PARSE-03).
        if index == 0 and stripped == "---":
            close = -1
            for probe in range(1, len(lines)):
                if lines[probe].strip() == "---":
                    close = probe
                    break
            if close >= 0:
                if fragment:
                    # FR-PARSE-03: slide-level frontmatter in *included
                    # fragments* is ignored with a warning.
                    diagnostics.append(
                        Diagnostic(
                            "warning",
                            file,
                            start_line,
                            1,
                            "per-slide frontmatter ignored in included fragment",
                        )
                    )
                else:
                    error = _apply_slide_frontmatter(
                        lines[1:close], start_line, file, slide, diagnostics
                    )
                    had_error = had_error or error
                index = close + 1
            else:
                diagnostics.append(
                    Diagnostic(
                        "error",
                        file,
                        start_line,
                        1,
                        "unterminated slide frontmatter (missing closing ---)",
                        source_line=stripped,
                    )
                )
                had_error = True
            continue

        # Directives (FR-PARSE-04).
        if _HTML_COMMENT_START(raw):
            directive = parse_directive(raw, file, line_no)
            if directive is None:
                # Unterminated or malformed tpres comment: error, skip to end.
                if re.search(r"<!--\s*tpres", raw):
                    diagnostics.append(
                        Diagnostic(
                            "error",
                            file,
                            line_no,
                            1,
                            "unterminated tpres directive (missing -->)",
                            source_line=stripped,
                        )
                    )
                    had_error = True
                while index + 1 < len(lines) and "-->" not in lines[index]:
                    index += 1
                index += 1
                continue
            flush_all()
            at_slide_start = not slide.elements
            apply_slide_directive(slide, directive, diagnostics, slide_start=at_slide_start)
            element_keys, _, deck_keys = split_directive_keys(directive)
            include_pattern = deck_keys.get("include")
            if include_pattern is not None:
                # FR-PARSE-06: the include is spliced in place after parsing;
                # the request rides the slide until then.
                slide.includes.append(IncludeRequest(pattern=include_pattern, line=line_no))
            if at_slide_start and directive.keys.keys() & (SLIDE_KEYS - {"dur"}):
                # FR-PARSE-04: a slide-start directive configures the slide, so
                # its dur/delay belong to the slide's transition — not to the
                # next element's entrance anim.
                element_keys = {k: v for k, v in element_keys.items() if k not in ("dur", "delay")}
            pending = (
                PendingDirectives(values=element_keys, file=file, line=line_no)
                if element_keys
                else None
            )
            index += 1
            continue

        # Blank line: paragraph/list boundary.
        if not stripped:
            flush_all()
            index += 1
            continue

        # Fenced code (FR-PARSE-07/08).
        fence_match = _FENCE_RE.match(raw)
        if fence_match is not None:
            flush_all()
            marker = fence_match.group(2)
            lang = fence_match.group(3).lower() or None
            code_lines: list[str] = []
            index += 1
            closed = False
            while index < len(lines):
                inner = lines[index].strip()
                if inner.startswith(marker[0] * 3) and not inner.strip(marker[0]).strip():
                    closed = True
                    index += 1
                    break
                code_lines.append(lines[index])
                index += 1
            if not closed:
                diagnostics.append(
                    Diagnostic(
                        "warning",
                        file,
                        line_no,
                        1,
                        "unterminated code fence (treated as closed at EOF)",
                        source_line=stripped,
                    )
                )
            kind = ElementKind.DIAGRAM if is_diagram_language(lang) else ElementKind.CODE
            element = Element(
                kind=kind,
                text="\n".join(code_lines),
                lang=lang,
                file=file,
                line=line_no,
            )
            consume_pending(element)
            slide.elements.append(element)
            continue

        # ATX heading (FR-PARSE-07).
        heading_match = _HEADING_RE.match(raw)
        if heading_match is not None:
            flush_all()
            level = len(heading_match.group(1))
            text = heading_match.group(2)
            if slide.heading is None:
                slide.heading = text
            element = Element(
                kind=ElementKind.TEXT,
                text=text,
                level=level,
                file=file,
                line=line_no,
            )
            consume_pending(element)
            slide.elements.append(element)
            index += 1
            continue

        # List item (FR-PARSE-07).
        list_match = _LIST_ITEM_RE.match(raw)
        if list_match is not None:
            flush_paragraph()
            if not list_items:
                list_line = line_no
            list_items.append(raw.rstrip())
            index += 1
            continue

        # Indented code block (FR-PARSE-07): four-or-more leading spaces while
        # neither a paragraph nor a list is open (CommonMark: an indented line
        # cannot interrupt a paragraph, and inside a list it is list content).
        if raw.startswith("    ") and not paragraph and not list_items:
            code_lines: list[str] = []
            while index < len(lines):
                cur = lines[index]
                if cur.startswith("    "):
                    code_lines.append(cur[4:])
                    index += 1
                elif not cur.strip():
                    # A blank line belongs to the block only when more indented
                    # lines follow; otherwise the block ends here.
                    probe = index
                    while probe < len(lines) and not lines[probe].strip():
                        probe += 1
                    if probe < len(lines) and lines[probe].startswith("    "):
                        code_lines.extend("" for _ in range(probe - index))
                        index = probe
                    else:
                        break
                else:
                    break
            element = Element(
                kind=ElementKind.CODE,
                text="\n".join(code_lines),
                file=file,
                line=line_no,
            )
            consume_pending(element)
            slide.elements.append(element)
            continue

        # Paragraph continuation.
        if not paragraph:
            paragraph_line = line_no
        paragraph.append(stripped)
        index += 1

    flush_all()
    if pending is not None and pending.values:
        diagnostics.append(
            Diagnostic(
                "warning",
                file,
                pending.line,
                1,
                "directive at end of slide applies to no element",
            )
        )
    if had_error and not slide.elements and slide.placeholder is None:
        slide.placeholder = "parse error — see diagnostics"
    return slide


def _HTML_COMMENT_START(raw: str) -> bool:
    return raw.lstrip().startswith("<!--")


def _apply_slide_frontmatter(
    lines: list[str],
    start_line: int,
    file: str,
    slide: Slide,
    diagnostics: list[Diagnostic],
) -> bool:
    """Apply per-slide frontmatter; returns True when an error was recorded."""
    try:
        mapping = parse_frontmatter(lines)
    except FrontmatterError as exc:
        offending = lines[exc.line - 1] if 0 < exc.line <= len(lines) else ""
        diagnostics.append(
            Diagnostic(
                "error",
                file,
                start_line + exc.line,
                exc.col,
                exc.args[0],
                source_line=offending,
            )
        )
        slide.placeholder = exc.args[0]
        return True
    for offset, (key, value) in enumerate(mapping.items()):
        if key not in _SLIDE_FRONTMATTER_KEYS:
            diagnostics.append(
                Diagnostic(
                    "warning",
                    file,
                    start_line + offset + 2,
                    1,
                    f"unknown slide frontmatter key {key!r}",
                )
            )
            continue
        directive = Directive(keys={key: str(value)}, file=file, line=start_line + offset + 2)
        apply_slide_directive(slide, directive, diagnostics)
    return False


def _inline_to_elements(
    text: str,
    file: str,
    line: int,
    deck_dir: Path | None,
    pending: PendingDirectives | None,
    diagnostics: list[Diagnostic],
) -> list[Element]:
    """Convert inline markup to elements; text runs merge, images split out."""
    items = _merge_spans(_parse_inline(text))
    elements: list[Element] = []
    text_spans: list[Span] = []
    pending_left = pending

    def flush_text() -> None:
        nonlocal text_spans, pending_left
        if text_spans:
            element = Element(
                kind=ElementKind.TEXT,
                text="".join(span.text for span in text_spans),
                spans=list(text_spans),
                file=file,
                line=line,
            )
            if pending_left is not None:
                apply_element_directives(element, pending_left, diagnostics)
                pending_left = None
            elements.append(element)
            text_spans = []

    for item in items:
        if isinstance(item, tuple):
            _, alt, path = item  # type: ignore[misc]
            flush_text()
            resolved: Path | None = None
            candidate = Path(path)
            if deck_dir is not None and not candidate.is_absolute():
                resolved = deck_dir / candidate
            element = Element(
                kind=ElementKind.IMAGE,
                image_path=resolved,
                image_raw=path,
                image_alt=alt,
                file=file,
                line=line,
            )
            if pending_left is not None:
                # FR-PARSE-04: a directive applies to the next block element —
                # images are block elements too (sizing/anim/fit, FR-RENDER-05).
                apply_element_directives(element, pending_left, diagnostics)
                pending_left = None
            elements.append(element)
        else:
            text_spans.append(item)  # type: ignore[arg-type]
    flush_text()
    if not elements:
        elements.append(Element(kind=ElementKind.TEXT, text=text, file=file, line=line))
    return elements


# ---------------------------------------------------------------------------
# Deck-level parsing
# ---------------------------------------------------------------------------


def _placeholder_deck(message: str, file: str, diagnostics: list[Diagnostic]) -> Deck:
    """A one-slide deck whose slide is a placeholder for a failed region."""
    return Deck(
        slides=[Slide(file=file, line=1, placeholder=message)],
        diagnostics=diagnostics,
        source=file,
    )


def _build_deck(text: str, file: str, deck_dir: Path | None, fragment: bool = False) -> Deck:
    diagnostics: list[Diagnostic] = []
    lines = text.splitlines()
    try:
        front, remainder = extract_frontmatter(lines)
    except FrontmatterError as exc:
        diagnostics.append(
            Diagnostic(
                "error",
                file,
                exc.line,
                exc.col,
                exc.args[0],
                source_line=lines[exc.line - 1] if 0 < exc.line <= len(lines) else "",
            )
        )
        return _placeholder_deck(exc.args[0], file, diagnostics)

    offset = len(lines) - len(remainder)  # frontmatter consumed this many lines
    deck = Deck(source=file)
    if front is not None:
        for key, value in front.items():
            if key == "title":
                deck.title = str(value)
            elif key == "style":
                deck.style = str(value)
            elif key == "size":
                size = _parse_size(str(value), file, diagnostics)
                if size is not None:
                    deck.size = size
            else:
                diagnostics.append(
                    Diagnostic(
                        "warning",
                        file,
                        1,
                        1,
                        f"unknown deck frontmatter key {key!r}",
                    )
                )

    for start_line, chunk in _rejoin_slide_frontmatter(_split_slides(remainder)):
        try:
            slide = _parse_slide_block(
                chunk, start_line + offset, file, deck_dir, diagnostics, fragment=fragment
            )
            _promote_headings(slide)
            deck.slides.append(slide)
        except Exception as exc:  # defensive: never a bare traceback (FR-PARSE-10)
            diagnostics.append(
                Diagnostic(
                    "error",
                    file,
                    start_line + offset,
                    1,
                    f"slide parse failed: {exc}",
                    source_line=chunk[0] if chunk else "",
                )
            )
            deck.slides.append(
                Slide(file=file, line=start_line + offset, placeholder=f"parse error: {exc}")
            )

    if not deck.slides:
        deck.slides.append(Slide(file=file, line=1))
    if not deck.title:
        for slide in deck.slides:
            if slide.title:
                deck.title = slide.title
                break
    deck.diagnostics = diagnostics
    return deck


def _parse_size(value: str, file: str, diagnostics: list[Diagnostic]) -> tuple[int, int] | None:
    match = re.fullmatch(r"\s*(\d+)\s*[xX]\s*(\d+)\s*", value)
    if match is None:
        diagnostics.append(
            Diagnostic(
                "warning",
                file,
                1,
                1,
                f"invalid size {value!r} (expected WxH, e.g. 80x24)",
            )
        )
        return None
    return int(match.group(1)), int(match.group(2))


def _promote_headings(slide: Slide) -> None:
    """Promote level-1 headings to FIGLET elements (FR-RENDER-08).

    All level-1 headings (# text) become FIGLET elements regardless of layout.
    This allows large ASCII art text anywhere in the presentation.
    """
    for element in slide.elements:
        if element.level == 1:
            element.kind = ElementKind.FIGLET


def parse_text(
    text: str,
    file: str = "<string>",
    deck_dir: Path | None = None,
    fragment: bool = False,
) -> Deck:
    """Parse deck markdown from a string (FR-PARSE-01..11).

    Includes (FR-PARSE-06) expand only when *deck_dir* is given — string
    decks without a directory have nothing to resolve patterns against.
    """
    deck = _build_deck(text, file, deck_dir, fragment=fragment)
    if deck_dir is not None:
        expand_includes(deck, deck_dir, include_stack=_chain_for(file, ()))
    return deck


def parse_deck(
    path: str | Path,
    *,
    fragment: bool = False,
    include_stack: tuple[str, ...] = (),
) -> Deck:
    """Parse a deck file. Unreadable files degrade to a placeholder deck.

    Includes are resolved and spliced in place (FR-PARSE-06) with cycle
    detection over *include_stack* — the chain of files currently being
    expanded (set by :mod:`tpres.deck.includes` for recursive includes).
    """
    file = str(path)
    try:
        text = Path(file).read_text(encoding="utf-8")
    except OSError as exc:
        deck = _placeholder_deck(
            f"cannot read deck: {exc}",
            file,
            [Diagnostic("error", file, 1, 1, str(exc))],
        )
        deck.read_error = True
        return deck
    deck_dir = Path(file).resolve().parent
    deck = _build_deck(text, file, deck_dir, fragment=fragment)
    expand_includes(deck, deck_dir, include_stack=_chain_for(file, include_stack))
    return deck


def _chain_for(file: str, stack: tuple[str, ...]) -> tuple[str, ...]:
    """The active include chain: *stack* plus this file, if not already on it."""
    resolved = str(Path(file).resolve())
    if resolved in stack:
        return stack
    return (*stack, resolved)
