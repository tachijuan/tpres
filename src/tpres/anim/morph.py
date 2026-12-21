"""Magic Move: element identity resolution and morph tweening (FR-ANIM-04/05).

Identity resolution between consecutive slides A→B (FR-ANIM-04):

1. Explicit ``id`` directives — authoritative; an id on A only ever matches
   the *first* element with the same id on B.
2. Fallback: same element kind + normalized content hash — text is
   whitespace/punctuation-normalized, code hashes its source, images hash
   their resolved path. Matching is greedy 1:1 in document order; when the
   greedy pick had more than one candidate, an ambiguity is recorded for
   ``tpres lint`` (FR-ANIM-04, FR-EDIT-05; the lint command itself lands in
   M9 and consumes :func:`deck_morph_diagnostics`).
3. Whatever is left over fades: unmatched-A fades out, unmatched-B fades in.

Tweening (FR-ANIM-04, sampled on the frame grid — pure functions of progress,
deterministic per NFR-05):

- matched elements tween their cell rect with cubic ease-in-out
  (:func:`~tpres.anim.easing.ease_in_out_cubic`; default duration is the
  style's ``morph_duration_ms``, 500 ms — style-overridable),
- moving *text* cross-fades (an opacity dip) while its box tweens, to avoid
  glyph-morph artifacts,
- moving *images* (and diagram placeholders) tween boxes smoothly — cells are
  interpolated with RGB lerp, no glyph dip,
- fg/bg colors lerp in RGB throughout (:mod:`tpres.anim.tween`).

The status bar is slide chrome: mid-morph frames keep the source slide's
status bar; the endpoints are exact (``t=0`` → A, ``t=1`` → B).
"""

from __future__ import annotations

import hashlib
import string
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field

from tpres.anim.easing import clamp01, ease_in_out_cubic
from tpres.anim.timeline import DEFAULT_FPS, Timeline
from tpres.anim.tween import lerp, lerp_cell
from tpres.canvas.canvas import Canvas, Rect
from tpres.canvas.cell import RGB, Cell, blend
from tpres.deck.model import Deck, Diagnostic, Element, ElementKind, Slide

# Element kinds that tween as images (smooth box tween, no cross-fade dip).
_IMAGE_KINDS = (ElementKind.IMAGE, ElementKind.DIAGRAM)

_PUNCT = set(string.punctuation)


# ---------------------------------------------------------------------------
# Content hashing (FR-ANIM-04 fallback identity)
# ---------------------------------------------------------------------------


def normalize_text(text: str) -> str:
    """Normalize text for content hashing: whitespace collapsed, punctuation
    removed (FR-ANIM-04: "text whitespace/punctuation-normalized")."""
    without_punct = "".join(ch for ch in text if ch not in _PUNCT)
    without_marks = "".join(
        ch for ch in unicodedata.normalize("NFKD", without_punct) if not unicodedata.combining(ch)
    )
    return " ".join(without_marks.split())


def content_hash(element: Element) -> str | None:
    """Stable content hash of an element, or ``None`` when it cannot match.

    - TEXT/FIGLET: hash of the whitespace/punctuation-normalized text,
    - CODE: hash of the code source,
    - IMAGE: hash of the resolved path (authored path when unresolved),
    - DIAGRAM: hash of the diagram source.

    Empty content hashes to ``None``: two empty paragraphs must not match each
    other, or every blank slide would pairwise "morph".
    """
    if element.kind in (ElementKind.TEXT, ElementKind.FIGLET):
        payload = normalize_text(element.text)
    elif element.kind in (ElementKind.CODE, ElementKind.DIAGRAM):
        payload = element.text
    elif element.kind is ElementKind.IMAGE:
        payload = str(element.image_path) if element.image_path else element.image_raw
    else:  # pragma: no cover — ElementKind is exhaustive
        payload = element.text
    if not payload.strip():
        return None
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Identity resolution (FR-ANIM-04)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MorphPair:
    """A matched element pair: slide-A index ↔ slide-B index."""

    a_index: int
    b_index: int
    method: str  # "id" (authoritative) | "hash" (content-hash fallback)


@dataclass(frozen=True)
class AmbiguousMatch:
    """A greedy hash match that had more than one candidate (lint fodder).

    ``side="b"``: element *a_index* matched *b_index* but other B elements
    (``other_indices``) shared its content. ``side="a"``: the chosen B element
    also matched a later A element with identical content — the 1:1 greedy
    rule gave it to whichever came first in document order.
    """

    a_index: int
    b_index: int
    other_indices: tuple[int, ...]
    side: str  # "a" | "b"


@dataclass
class MorphMatch:
    """The full A→B identity resolution (FR-ANIM-04)."""

    pairs: list[MorphPair] = field(default_factory=list)
    ambiguous: list[AmbiguousMatch] = field(default_factory=list)

    @property
    def unmatched_a(self) -> list[int]:
        used = {pair.a_index for pair in self.pairs}
        return [i for i in range(self._count_a) if i not in used]

    @property
    def unmatched_b(self) -> list[int]:
        used = {pair.b_index for pair in self.pairs}
        return [j for j in range(self._count_b) if j not in used]

    _count_a: int = 0
    _count_b: int = 0


def match_slides(a: Slide, b: Slide) -> MorphMatch:
    """Resolve element identity between consecutive slides A→B (FR-ANIM-04).

    Explicit ids win (authoritative, first duplicate wins); remaining elements
    match greedily 1:1 on (kind, content hash) in document order; ambiguous
    greedy picks are recorded for lint warnings.
    """
    match = MorphMatch(_count_a=len(a.elements), _count_b=len(b.elements))
    used_a: set[int] = set()
    used_b: set[int] = set()

    # Pass 1 — explicit ids are authoritative (FR-ANIM-04 step 1).
    b_by_id: dict[str, list[int]] = {}
    for j, element in enumerate(b.elements):
        if element.element_id:
            b_by_id.setdefault(element.element_id, []).append(j)
    for i, element in enumerate(a.elements):
        if element.element_id is None:
            continue
        candidates = b_by_id.get(element.element_id, [])
        if not candidates:
            continue
        j = candidates[0]  # first duplicate wins — deterministic (NFR-05)
        match.pairs.append(MorphPair(a_index=i, b_index=j, method="id"))
        used_a.add(i)
        used_b.add(j)

    # Pass 2 — greedy 1:1 on (kind, content hash), document order (FR-ANIM-04).
    b_hashes: dict[int, tuple[ElementKind, str] | None] = {
        j: (element.kind, content_hash(element)) for j, element in enumerate(b.elements)
    }
    for i, element in enumerate(a.elements):
        if i in used_a:
            continue
        key = (element.kind, content_hash(element))
        if key[1] is None:
            continue
        candidates = [
            j
            for j in range(len(b.elements))
            if j not in used_b and b_hashes[j] == key  # type: ignore[index]
        ]
        if not candidates:
            continue
        match.pairs.append(MorphPair(a_index=i, b_index=candidates[0], method="hash"))
        used_a.add(i)
        used_b.add(candidates[0])
        others = tuple(candidates[1:])
        # Ambiguity on the B side: several B elements shared this content.
        if others:
            match.ambiguous.append(
                AmbiguousMatch(a_index=i, b_index=candidates[0], other_indices=others, side="b")
            )
        # Ambiguity on the A side: a later A element shares this exact content
        # and would have matched the same B element (1:1 greedy keeps the first).
        later_same = [
            k
            for k in range(i + 1, len(a.elements))
            if k not in used_a
            and b_hashes[candidates[0]] is not None
            and (a.elements[k].kind, content_hash(a.elements[k])) == b_hashes[candidates[0]]
        ]
        if later_same:
            match.ambiguous.append(
                AmbiguousMatch(
                    a_index=i,
                    b_index=candidates[0],
                    other_indices=tuple(later_same),
                    side="a",
                )
            )

    return match


def morph_lint_diagnostics(a: Slide, b: Slide) -> list[Diagnostic]:
    """Lint warnings for ambiguous morph matches between adjacent slides.

    FR-ANIM-04: "ambiguous matches emit a ``tpres lint`` warning". Locations
    point at the B-side element for B-side ambiguity and at the A-side element
    for A-side ambiguity (FR-EDIT-05 wants ``file:line`` locations; M9's lint
    command aggregates these via :func:`deck_morph_diagnostics`).
    """
    diagnostics: list[Diagnostic] = []
    for amb in match_slides(a, b).ambiguous:
        count = 1 + len(amb.other_indices)
        if amb.side == "b":
            element = b.elements[amb.b_index]
            others = ", ".join(
                f"{b.elements[k].file}:{b.elements[k].line}" for k in amb.other_indices
            )
            message = (
                f"ambiguous morph match: element also matches slide-B elements "
                f"{others} (content-hash fallback, {count} candidates)"
            )
        else:
            element = a.elements[amb.a_index]
            others = ", ".join(
                f"{a.elements[k].file}:{a.elements[k].line}" for k in amb.other_indices
            )
            message = (
                f"ambiguous morph match: matches slide-A elements {others} as well "
                f"(content-hash fallback, 1:1 greedy keeps the first)"
            )
        diagnostics.append(
            Diagnostic(
                severity="warning",
                file=element.file,
                line=element.line,
                col=1,
                message=message,
            )
        )
    return diagnostics


def deck_morph_diagnostics(deck: Deck) -> list[Diagnostic]:
    """Ambiguous-morph warnings for every adjacent slide pair (M9 lint input)."""
    diagnostics: list[Diagnostic] = []
    for a, b in zip(deck.slides, deck.slides[1:], strict=False):
        diagnostics.extend(morph_lint_diagnostics(a, b))
    return diagnostics


# ---------------------------------------------------------------------------
# Morph tweening (FR-ANIM-04)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ElementPlacement:
    """Where one element landed on a rendered canvas (cells)."""

    kind: ElementKind
    rect: Rect


def lerp_rect(a: Rect, b: Rect, t: float) -> Rect:
    """Interpolate a cell rect component-wise at progress *t* (FR-ANIM-04)."""
    return Rect(
        x=round(lerp(a.x, b.x, t)),
        y=round(lerp(a.y, b.y, t)),
        w=round(lerp(a.w, b.w, t)),
        h=round(lerp(a.h, b.h, t)),
    )


def morph_frame(
    a: Canvas,
    b: Canvas,
    placements_a: list[ElementPlacement],
    placements_b: list[ElementPlacement],
    match: MorphMatch,
    t: float,
) -> Canvas:
    """Render the Magic Move frame at raw progress *t* (FR-ANIM-04).

    Pure function of its inputs: cubic ease-in-out drives every tween, all
    cells come from RGB lerp, and identical inputs give identical canvases
    (NFR-05). Endpoints are exact: ``t=0`` → A, ``t=1`` → B (the status bar
    of A persists mid-flight; it is slide chrome, not content).
    """
    t = clamp01(t)
    if t <= 0.0:
        return a.copy()
    if t >= 1.0:
        return b.copy()
    p = ease_in_out_cubic(t)
    base: RGB = a.bg if a.bg is not None else (0, 0, 0)
    # Mid-flight frames are raster-only: protocol image payloads are dropped
    # (FR-RENDER-06 keeps mid-morph diffs incremental) while the half-block
    # raster cells tween exactly like any other image (FR-ANIM-04: moving
    # images tween boxes smoothly). Payloads reappear at the exact endpoints.
    out = a.without_image_payloads()
    blank = Cell(char=" ", fg=None, bg=None)

    # Clear every matched source region first, in a separate pass, so erasure
    # never eats another pair's composited output when rects overlap.
    for pair in match.pairs:
        if pair.a_index >= len(placements_a) or pair.b_index >= len(placements_b):
            continue
        pa = placements_a[pair.a_index]
        pb = placements_b[pair.b_index]
        if pa.rect.w == 0 or pa.rect.h == 0 or pb.rect.w == 0 or pb.rect.h == 0:
            continue  # clipped away — nothing to tween
        _fade_toward(out, pa.rect, blank, 1.0, base)

    # Unmatched-A elements fade out in place.
    for i in match.unmatched_a:
        if i >= len(placements_a):
            continue
        _fade_toward(out, placements_a[i].rect, blank, p, base)

    # Matched pairs tween their cell rect (FR-ANIM-04).
    for pair in match.pairs:
        if pair.a_index >= len(placements_a) or pair.b_index >= len(placements_b):
            continue
        pa = placements_a[pair.a_index]
        pb = placements_b[pair.b_index]
        if pa.rect.w == 0 or pa.rect.h == 0 or pb.rect.w == 0 or pb.rect.h == 0:
            continue  # clipped away — nothing to tween
        rect = lerp_rect(pa.rect, pb.rect, p)
        if pa.kind in _IMAGE_KINDS:
            # Images tween boxes smoothly: interpolate the shifted copies
            # cell-by-cell (RGB lerp, no glyph dip).
            _tween_shifted(out, a, b, pa.rect, pb.rect, rect, p, base)
        else:
            # Moving text cross-fades (opacity dip) while its box tweens,
            # avoiding glyph-morph artifacts (FR-ANIM-04).
            _crossfade_shifted(out, a, pa.rect, rect, 1.0 - p, base)
            _crossfade_shifted(out, b, pb.rect, rect, p, base)

    # Unmatched-B elements fade in in place (composited from B's cells).
    for j in match.unmatched_b:
        if j >= len(placements_b):
            continue
        _fade_in(out, b, placements_b[j].rect, p, base)

    return out


def morph_frames(
    a: Canvas,
    b: Canvas,
    placements_a: list[ElementPlacement],
    placements_b: list[ElementPlacement],
    match: MorphMatch,
    dur_ms: float,
    fps: int = DEFAULT_FPS,
) -> Iterator[Canvas]:
    """Sample a morph on the frame grid (goldens and headless export).

    Mirrors :func:`~tpres.anim.transitions.transition_frames`: the frame at
    ``t=0`` is slide *a* itself, so only grid points after the start are
    yielded.
    """
    timeline = Timeline(fps)
    for t_ms in timeline.frame_times_ms(dur_ms):
        yield morph_frame(a, b, placements_a, placements_b, match, timeline.progress(t_ms, dur_ms))


# -- frame compositing helpers ------------------------------------------------


def _fade_toward(out: Canvas, rect: Rect, target: Cell, t: float, base: RGB) -> None:
    """Lerp every cell of *rect* in *out* toward *target* at progress *t*."""
    for y in range(rect.y, rect.y + rect.h):
        for x in range(rect.x, rect.x + rect.w):
            if not out.in_bounds(x, y):
                continue
            out.set(x, y, lerp_cell(out.get(x, y), target, t, base))


def _fade_in(out: Canvas, src: Canvas, rect: Rect, t: float, base: RGB) -> None:
    """Fade *src*'s cells in over *out*'s region at progress *t*.

    Unmatched-B elements appear this way (FR-ANIM-04: unmatched-B fades in);
    at ``t=0`` the region is untouched, at ``t=1`` it shows *src* exactly.
    """
    for y in range(rect.y, rect.y + rect.h):
        for x in range(rect.x, rect.x + rect.w):
            if not out.in_bounds(x, y):
                continue
            out.set(x, y, lerp_cell(out.get(x, y), src.get(x, y), t, base))


def _crossfade_shifted(
    out: Canvas,
    src: Canvas,
    src_rect: Rect,
    dst_rect: Rect,
    opacity: float,
    base: RGB,
) -> None:
    """Overlay *src*'s region (shifted onto *dst_rect*) at *opacity*.

    The glyph switches at opacity ≥ 0.5; colors composite with
    :func:`~tpres.canvas.cell.blend` so the moving text visibly dips in
    opacity mid-tween (FR-ANIM-04 text cross-fade).
    """
    dx = dst_rect.x - src_rect.x
    dy = dst_rect.y - src_rect.y
    for y in range(dst_rect.y, dst_rect.y + dst_rect.h):
        for x in range(dst_rect.x, dst_rect.x + dst_rect.w):
            sx = x - dx
            sy = y - dy
            if not src.in_bounds(sx, sy):
                continue
            cell = src.get(sx, sy)
            if cell.char == " " and cell.fg is None and cell.bg is None:
                continue  # empty source cell: nothing to composite
            existing = out.get(x, y)
            if opacity >= 1.0:
                out.set(x, y, cell)
                continue
            if opacity <= 0.0:
                continue
            # Opacity dip: the outgoing glyph survives the first half, the
            # incoming glyph takes over at opacity >= 0.5; colors lerp
            # continuously toward the incoming style (RGB lerp, FR-ANIM-04).
            incoming = opacity >= 0.5
            fg = blend_or(existing.fg, cell.fg, opacity, base)
            bg = blend_or(existing.bg, cell.bg, opacity, base)
            out.set(
                x,
                y,
                Cell(
                    char=cell.char if incoming else existing.char,
                    fg=fg,
                    bg=bg,
                    attrs=cell.attrs if incoming else existing.attrs,
                ),
            )


def blend_or(fg: RGB | None, src: RGB | None, opacity: float, base: RGB) -> RGB | None:
    """Blend *src* over *fg* at *opacity*; ``None`` src keeps *fg*."""
    if src is None:
        return fg
    return blend(fg, src, opacity, base)


def _tween_shifted(
    out: Canvas,
    a: Canvas,
    b: Canvas,
    ra: Rect,
    rb: Rect,
    rect: Rect,
    t: float,
    base: RGB,
) -> None:
    """Tween a matched image/diagram box: interpolate shifted A/B copies."""
    for y in range(rect.y, rect.y + rect.h):
        for x in range(rect.x, rect.x + rect.w):
            a_cell = a.get(x - (rect.x - ra.x), y - (rect.y - ra.y))
            b_cell = b.get(x - (rect.x - rb.x), y - (rect.y - rb.y))
            out.set(x, y, lerp_cell(a_cell, b_cell, t, base))
