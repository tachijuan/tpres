"""TerminalTextEffects integration adapter (FR-ANIM-06).

One adapter drives every TTE effect: effects are driven *manually*
(``frame_rate=0``, ``ignore_terminal_dimensions=True``) so their frames are
plain strings that tpres parses into cell grids and blits into canvas regions
(ARCH §1 point 4, §5). Nothing here touches a real terminal or a clock — the
adapter is pure frame-grid math and is deterministic (NFR-05): TTE effects
consume the global ``random`` stream, so the drive seeds it from a fixed
constant and restores the caller's stream afterwards. Identical inputs give
identical frames across processes and machines.

TTE effects run on their own internal timelines (the ``matrix`` rain, for
example, lasts far longer than any transition). The adapter drives a bounded
window (``max_frames``) and :meth:`TteRun.sample` maps normalized progress
onto that window, so an effect always fits the configured duration.

Failure never crashes a live presentation (FR-ANIM-06, NFR-07): unknown
effect names, a missing ``terminaltexteffects`` install, empty input text,
and exceptions raised while driving all log a warning and return ``None`` —
callers degrade to a plain fade (transitions) or fade-in (entrance effects).
"""

from __future__ import annotations

import argparse
import logging
import random
import re
from dataclasses import dataclass

from tpres.anim.easing import clamp01
from tpres.anim.tween import crossfade
from tpres.canvas.canvas import Canvas, Rect
from tpres.canvas.cell import RGB, Cell, blend

logger = logging.getLogger("tpres.anim.tte")

#: Prefix that selects a TTE effect in ``transition=`` / ``anim=`` directives.
TTE_PREFIX = "tte:"

#: Bounded drive window: effect frames are sampled across the transition or
#: entrance duration, so the cap only bounds construction cost (NFR-03).
DEFAULT_MAX_FRAMES = 120

#: Fixed RNG seed for drives. TTE effects pull from the global ``random``
#: module; a constant seed makes driven frames byte-identical across runs
#: (NFR-05 determinism for goldens and headless export).
DEFAULT_SEED = 20261221

_SGR_RE = re.compile(r"\x1b\[([0-9;]*)m")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]")

# Resolved effect classes, keyed by normalized name (cache; TTE import is
# heavy and resolution is name-stable for the lifetime of the process).
_effect_cache: dict[str, type | None] = {}


def is_tte(name: str) -> bool:
    """True when *name* selects a TTE effect (``tte:<name>`` with a name)."""
    return tte_effect_name(name) is not None


def tte_effect_name(name: str) -> str | None:
    """Effect name for a ``tte:<name>`` spec; ``None`` when not a TTE spec.

    ``tte:Matrix`` and ``tte:matrix`` both resolve to ``"matrix"``; case and
    separators are normalized (:func:`resolve_effect` matches TTE class names
    modulo non-alphanumerics, so ``middle-out`` finds ``MiddleOut``).
    """
    normalized = name.strip().lower()
    if not normalized.startswith(TTE_PREFIX):
        return None
    effect = normalized[len(TTE_PREFIX) :].strip()
    return effect or None


def _normalize(name: str) -> str:
    return _NON_ALNUM_RE.sub("", name.lower())


def resolve_effect(name: str) -> type | None:
    """Resolve a TTE effect class by name, or ``None`` when unknown.

    Matching is case- and separator-insensitive against the effect classes
    exported by ``terminaltexteffects.effects`` (``matrix`` → ``Matrix``,
    ``middle-out``/``middleout`` → ``MiddleOut``). A missing TTE install
    resolves nothing and logs once per name (NFR-07 graceful degradation).
    """
    key = _normalize(name)
    if not key:
        return None
    if key in _effect_cache:
        return _effect_cache[key]
    resolved: type | None = None
    try:
        import terminaltexteffects.effects as effects
        from terminaltexteffects.engine.base_effect import BaseEffect

        for value in vars(effects).values():
            if (
                isinstance(value, type)
                and issubclass(value, BaseEffect)
                and value.__module__.startswith("terminaltexteffects.effects.effect_")
                and _normalize(value.__name__) == key
            ):
                resolved = value
                break
    except ImportError:
        logger.warning("terminaltexteffects is not installed — tte effects unavailable")
    _effect_cache[key] = resolved
    return resolved


@dataclass(frozen=True)
class TteRun:
    """A driven, parsed TTE effect: cell grids sampled by progress (FR-ANIM-06).

    Frames are ``height`` rows of ``width`` cells, top row first. Empty cells
    carry no color so slide content shows through when blitted.
    """

    effect: str
    frames: tuple[tuple[tuple[Cell, ...], ...], ...]
    width: int
    height: int

    def __len__(self) -> int:
        return len(self.frames)

    def sample(self, t: float) -> tuple[tuple[Cell, ...], ...]:
        """The frame at normalized progress *t* (0 → first, 1 → last)."""
        if not self.frames:
            return ()
        index = min(int(clamp01(t) * (len(self.frames) - 1) + 0.5), len(self.frames) - 1)
        return self.frames[index]


def parse_tte_frame(frame: str, width: int, height: int) -> list[list[Cell]]:
    """Parse one TTE frame string into a ``height``×``width`` cell grid.

    TTE frames are newline-delimited rows (top row first) of characters
    interleaved with SGR sequences. Only truecolor foreground (``38;2;r;g;b``)
    is tracked; resets (``0m``) clear it and any other sequence is ignored.
    Rows are padded with blank cells or truncated to *width*; short/long frame
    bodies are padded/truncated to *height* so the grid always matches the
    requested region.
    """
    rows = frame.split("\n")
    grid: list[list[Cell]] = []
    for y in range(height):
        row = rows[y] if y < len(rows) else ""
        cells: list[Cell] = []
        fg: RGB | None = None
        position = 0
        for match in _SGR_RE.finditer(row):
            cells.extend(Cell(char=ch, fg=fg) for ch in row[position : match.start()])
            fg = _apply_sgr(match.group(1), fg)
            position = match.end()
        cells.extend(Cell(char=ch, fg=fg) for ch in row[position:])
        cells.extend([Cell()] * max(width - len(cells), 0))
        grid.append(cells[:width])
    return grid


def _apply_sgr(params: str, fg: RGB | None) -> RGB | None:
    """Update tracked foreground from one SGR parameter list."""
    if params in ("", "0"):
        return None
    parts = params.split(";")
    for index in range(len(parts) - 4):
        if parts[index] == "38" and parts[index + 1] == "2":
            try:
                return (int(parts[index + 2]), int(parts[index + 3]), int(parts[index + 4]))
            except ValueError:
                return fg
    return fg


def _build_terminal_config(width: int, height: int):
    """Manually-driven terminal config (FR-ANIM-06, ARCH §1 point 4)."""
    from terminaltexteffects.engine.terminal import TerminalConfig

    return TerminalConfig._build_config(
        argparse.Namespace(
            frame_rate=0,
            canvas_width=width,
            canvas_height=height,
            ignore_terminal_dimensions=True,
            wrap_text=False,
        )
    )


class TteAdapter:
    """Manual TTE driver with a per-instance run cache (FR-ANIM-06).

    *max_frames* bounds the driven window per effect; *seed* fixes the RNG so
    drives are deterministic (NFR-05). Driven runs are cached per
    ``(effect, text, width, height)`` because the session samples the same run
    once per frame — re-driving every frame would blow the NFR-03 budget.
    """

    def __init__(self, max_frames: int = DEFAULT_MAX_FRAMES, seed: int = DEFAULT_SEED) -> None:
        self._max_frames = max(1, max_frames)
        self._seed = seed
        self._cache: dict[tuple[str, str, int, int], TteRun | None] = {}

    @property
    def max_frames(self) -> int:
        return self._max_frames

    def drive(self, name: str, text: str, width: int, height: int) -> TteRun | None:
        """Drive effect *name* over *text* into a ``width``×``height`` region.

        Returns ``None`` (with a logged warning) on any failure: unknown
        effect, empty text, degenerate region, missing TTE, or an exception
        raised while driving (FR-ANIM-06, NFR-07). Callers degrade to a plain
        fade / fade-in.
        """
        effect = tte_effect_name(name) or name.strip().lower()
        key = (effect, text, width, height)
        if key in self._cache:
            return self._cache[key]
        run = self._drive(effect, text, width, height)
        self._cache[key] = run
        return run

    def _drive(self, effect: str, text: str, width: int, height: int) -> TteRun | None:
        effect_class = resolve_effect(effect)
        if effect_class is None:
            logger.warning("unknown tte effect %r — degrading to fade", effect)
            return None
        if width < 1 or height < 1 or not text.strip():
            logger.warning(
                "tte effect %r has nothing to animate (region %dx%d)", effect, width, height
            )
            return None
        try:
            terminal_config = _build_terminal_config(width, height)
            saved_state = random.getstate()
            random.seed(self._seed)
            try:
                instance = effect_class(text, terminal_config=terminal_config)
                iterator = iter(instance)
                frames: list[str] = []
                for _ in range(self._max_frames):
                    try:
                        frames.append(next(iterator))
                    except StopIteration:
                        break
            finally:
                random.setstate(saved_state)
        except Exception as exc:  # never crash a live presentation (FR-ANIM-06)
            logger.warning("tte effect %r failed to drive (%s) — degrading to fade", effect, exc)
            return None
        if not frames:
            logger.warning("tte effect %r produced no frames — degrading to fade", effect)
            return None
        return TteRun(
            effect=effect,
            frames=tuple(
                tuple(tuple(row) for row in parse_tte_frame(frame, width, height))
                for frame in frames
            ),
            width=width,
            height=height,
        )


def blit_grid(
    canvas: Canvas,
    grid,
    x: int,
    y: int,
    opacity: float = 1.0,
    clip: Rect | None = None,
) -> Rect:
    """Blit a parsed effect grid into *canvas* at (x, y); returns the rect.

    Region compositing (FR-ANIM-06): fully blank cells are skipped so the
    slide underneath shows through, existing cell backgrounds are preserved,
    and *clip* (when given) bounds the write to a region rect. Colors blend
    toward the canvas background at *opacity* < 1 (entrance fades).
    """
    base = canvas.bg if canvas.bg is not None else (0, 0, 0)
    for dy, row in enumerate(grid):
        if clip is not None and dy >= clip.h:
            break
        if y + dy < 0 or y + dy >= canvas.height:
            continue
        for dx, cell in enumerate(row):
            if clip is not None and dx >= clip.w:
                break
            if cell.char == " " and cell.fg is None:
                continue  # blank: slide content shows through
            cx = x + dx
            if not canvas.in_bounds(cx, y + dy):
                continue
            existing = canvas.get(cx, y + dy)
            fg = cell.fg
            if fg is not None and opacity < 1.0:
                fg = blend(existing.fg, fg, opacity, base)
            canvas.set(cx, y + dy, Cell(char=cell.char, fg=fg, bg=existing.bg, attrs=cell.attrs))
    width = min(max((len(row) for row in grid), default=0), max(canvas.width - x, 0))
    height = min(len(grid), max(canvas.height - y, 0))
    return Rect(x, y, max(width, 0), max(height, 0))


def overlay_tte(canvas: Canvas, run: TteRun, t: float, region: Rect, opacity: float = 1.0) -> None:
    """Overlay *run*'s frame at progress *t* into *region*, in place."""
    if not run or region.w <= 0 or region.h <= 0:
        return
    blit_grid(canvas, run.sample(t), region.x, region.y, opacity=opacity, clip=region)


def tte_transition_frame(a: Canvas, b: Canvas, run: TteRun, t: float, region: Rect) -> Canvas:
    """Cross-fade *a*→*b* with a TTE effect overlay at progress *t*.

    Endpoints are exact (``t=0`` → A, ``t=1`` → B), matching every other
    transition's contract (FR-ANIM-02 semantics; FR-ANIM-06 drive). The
    overlay is clipped to *region*, so neighboring slide content is untouched
    except by the underlying cross-fade.
    """
    t = clamp01(t)
    if t <= 0.0:
        return a.copy()
    if t >= 1.0:
        return b.copy()
    out = crossfade(a, b, t)
    overlay_tte(out, run, t, region)
    return out
