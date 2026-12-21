"""Include expansion: ``<!-- tpres include=... -->`` (FR-PARSE-06).

``include`` is a deck key (FR-PARSE-05): it accepts a path or a glob, matches
resolve **sorted** relative to the including file's directory, and each
included file is parsed as a deck and **spliced in place** — its slides take
the position of the include directive. Recursive includes resolve with cycle
detection: a file already on the active include *chain* warns and is skipped
(a diamond include — two paths to the same file — is not a cycle).

Included files are *fragments* (FR-PARSE-03):

- their per-slide frontmatter is ignored with a warning (the parser emits it,
  FR-PARSE-03),
- their deck-level frontmatter (``title``/``style``/``size``) only fills in
  blanks the parent deck left empty — the parent always wins, and a fragment
  cannot restyle the deck (the root deck's style is authoritative,
  FR-STYLE-07),
- spliced slides carry ``from_fragment=True`` and keep their own ``file`` for
  lint and parse-error locations (FR-PARSE-10, FR-EDIT-05).

A slide whose only content is the include directive is a *marker*: it is
replaced by the spliced slides. An include marker that also carries slide
configuration (``transition=``/``skip``/``notes=``/``layout=``) passes that
configuration to the first spliced slide; a marker with element content of
its own stays in place and the spliced slides follow it (the ARCH §4 pattern).
"""

from __future__ import annotations

import glob
import logging
import os
from pathlib import Path

from tpres.deck.model import Deck, Diagnostic, IncludeRequest, Slide, Transition

_LOG = logging.getLogger("tpres.deck.includes")

_GLOB_MAGIC = ("*", "?", "[")


# ---------------------------------------------------------------------------
# Pattern resolution (FR-PARSE-06: paths and globs, sorted order)
# ---------------------------------------------------------------------------


def _has_glob_magic(pattern: str) -> bool:
    return any(ch in pattern for ch in _GLOB_MAGIC)


def resolve_include(pattern: str, base_dir: Path) -> list[Path]:
    """Resolve one include pattern to existing files in sorted order.

    Relative patterns (with or without glob magic) resolve against
    *base_dir*; absolute patterns and ``~``-prefixed paths are honored.
    Directories and non-matches drop out; the result is deterministic.
    """
    pattern = os.path.expanduser(pattern.strip())
    if not pattern:
        return []
    if not _has_glob_magic(pattern):
        candidate = Path(pattern)
        if not candidate.is_absolute():
            candidate = base_dir / candidate
        return [candidate] if candidate.is_file() else []
    try:
        matches = glob.glob(pattern, root_dir=str(base_dir), recursive=True)
    except (OSError, ValueError):  # pathological pattern: degrade, never crash (NFR-07)
        _LOG.warning("include pattern %r could not be expanded", pattern)
        return []
    files: list[Path] = []
    for match in matches:
        candidate = Path(match)
        if not candidate.is_absolute():
            candidate = base_dir / candidate
        if candidate.is_file():
            files.append(candidate)
    return sorted(set(files), key=lambda p: str(p))


# ---------------------------------------------------------------------------
# Expansion (FR-PARSE-06: spliced in place, cycle detection)
# ---------------------------------------------------------------------------


def expand_includes(deck: Deck, base_dir: Path, include_stack: tuple[str, ...] = ()) -> Deck:
    """Splice every slide's include requests in place; returns *deck*.

    *include_stack* holds the resolved paths of the files currently being
    expanded (the active include chain) — cycle detection (FR-PARSE-06).
    Called by :func:`tpres.deck.parser.parse_deck`/``parse_text``.
    """
    if not any(slide.includes for slide in deck.slides):
        return deck
    result: list[Slide] = []
    for slide in deck.slides:
        if not slide.includes:
            result.append(slide)
            continue
        result.extend(_expand_marker(deck, slide, base_dir, include_stack))
    if not result:
        result.append(Slide(file=deck.slides[0].file if deck.slides else "", line=1))
    deck.slides = result
    if not deck.title:
        for slide in deck.slides:
            if slide.title:
                deck.title = slide.title
                break
    return deck


def _marker_has_content(slide: Slide) -> bool:
    """True when an include-bearing slide carries element content of its own."""
    return bool(slide.elements or slide.heading or slide.placeholder is not None)


def _expand_marker(deck: Deck, slide: Slide, base_dir: Path, stack: tuple[str, ...]) -> list[Slide]:
    """Expand one include-bearing slide into its replacement slides.

    A marker with element content of its own stays in place (the ARCH §4
    pattern: content first, included slides spliced after it). Nothing
    spliced (missing include / cycle): the marker is kept so its content and
    configuration are not silently lost (FR-PARSE-10).
    """
    spliced: list[Slide] = []
    for request in slide.includes:
        spliced.extend(_expand_request(deck, slide, request, base_dir, stack))
    if not spliced:
        return [slide]
    if _marker_has_content(slide):
        return [slide, *spliced]
    # FR-PARSE-06: a configuration-only marker hands its slide settings
    # to the first spliced slide so ``transition=``/``skip``/``notes=``
    # next to an include still apply.
    _transfer_slide_config(slide, spliced[0])
    return spliced


def _expand_request(
    deck: Deck,
    marker: Slide,
    request: IncludeRequest,
    base_dir: Path,
    stack: tuple[str, ...],
) -> list[Slide]:
    matches = resolve_include(request.pattern, base_dir)
    if not matches:
        deck.diagnostics.append(
            Diagnostic(
                "warning",
                marker.file,
                request.line,
                1,
                f"include matches no files: {request.pattern!r}",
            )
        )
        return []
    out: list[Slide] = []
    for path in matches:
        resolved = str(path.resolve())
        if resolved in stack:
            # FR-PARSE-06: cycle detection — the file is already on the active
            # include chain; skip it with the full chain reported.
            chain = " -> ".join([*stack, resolved])
            deck.diagnostics.append(
                Diagnostic(
                    "warning",
                    marker.file,
                    request.line,
                    1,
                    f"include cycle skipped: {chain}",
                )
            )
            continue
        fragment = parse_fragment(path, include_stack=stack)
        for spliced_slide in fragment.slides:
            spliced_slide.from_fragment = True
            out.append(spliced_slide)
        _merge_deck_config(deck, fragment)
        deck.diagnostics.extend(fragment.diagnostics)
    return out


def parse_fragment(path: Path, include_stack: tuple[str, ...] = ()) -> Deck:
    """Parse one included file as a deck (FR-PARSE-06).

    Local import: ``tpres.deck.parser`` imports this module, and included
    files recurse back through it.
    """
    from tpres.deck.parser import parse_deck

    return parse_deck(path, fragment=True, include_stack=include_stack)


def _merge_deck_config(deck: Deck, fragment: Deck) -> None:
    """Parent deck config wins; fragment frontmatter fills in blanks.

    FR-PARSE-03/06: a fragment is parsed as a deck, but the deck-level
    configuration it carries only applies where the parent left a gap —
    and ``style`` never applies (FR-STYLE-07: the root deck's style, with
    the CLI override, is authoritative).
    """
    if fragment.title and not deck.title:
        deck.title = fragment.title
    if fragment.size is not None and deck.size is None:
        deck.size = fragment.size


def _transfer_slide_config(marker: Slide, first: Slide) -> None:
    """Hand a configuration-only marker's slide settings to the first slide."""
    if first.transition == Transition() and marker.transition != Transition():
        first.transition = marker.transition
    if first.layout == "content":
        first.layout = marker.layout
    if not first.notes.text and marker.notes.text:
        first.notes = marker.notes
    if marker.skip:
        first.skip = True
