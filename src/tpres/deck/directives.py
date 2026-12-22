"""Directive grammar: ``<!-- tpres key=value ... -->`` (FR-PARSE-04,05,09).

One grammar for the whole document. A directive applies to the *next block
element*, or to the slide when placed at slide start. Unknown keys/values are
warnings with ``file:line`` locations, never errors (FR-PARSE-09).

Both ``key=value`` (FR-PARSE-04 canonical form) and ``key:value`` (the form
used in the ARCH §4 example) are accepted; ``=`` is canonical.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tpres.deck.model import (
    ANIMS,
    FITS,
    LAYOUTS,
    TRANSITIONS,
    AnimSpec,
    Diagnostic,
    Element,
    Notes,
    Rect,
    Slide,
    Transition,
)

DIRECTIVE_RE = re.compile(r"^\s*<!--\s*tpres\s+(.*?)\s*-->\s*$")
_KEY_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*[=:]\s*")
_NEXT_KEY_RE = re.compile(r"\s+([A-Za-z_][A-Za-z0-9_]*)\s*[=:]")
_BARE_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)")

ELEMENT_KEYS = frozenset(
    {"id", "x", "y", "w", "h", "anim", "dur", "delay", "start", "opacity", "fit"}
)
SLIDE_KEYS = frozenset({"layout", "transition", "dur", "notes", "skip"})
DECK_KEYS = frozenset({"include"})

_ANIM_RE = re.compile(r"^(fade-in|slide-in|typewriter|tte:.+)$")
_DUR_RE = re.compile(r"^(\d+(?:\.\d+)?)(ms|s)?$")


@dataclass
class Directive:
    """A parsed ``<!-- tpres ... -->`` directive (raw key/value pairs)."""

    keys: dict[str, str]
    file: str
    line: int
    col: int = 1


@dataclass
class PendingDirectives:
    """Element-scoped directives awaiting the next block element."""

    values: dict[str, str] = field(default_factory=dict)
    file: str = ""
    line: int = 0


def parse_directive(text: str, file: str = "", line: int = 0) -> Directive | None:
    """Parse one line as a tpres directive.

    Returns ``None`` when the line is not a ``<!-- tpres ... -->`` comment
    (including unterminated comments, which callers report separately).
    """
    match = DIRECTIVE_RE.match(text)
    if match is None:
        return None
    body = match.group(1)
    keys: dict[str, str] = {}
    pos = 0
    length = len(body)
    while pos < length:
        key_match = _KEY_RE.match(body, pos)
        if key_match is not None:
            key = key_match.group(1)
            keys.setdefault(key, "")
            pos = key_match.end()
            next_match = _NEXT_KEY_RE.search(body, pos)
            end = next_match.start() if next_match else length
            value = body[pos:end].strip()
            if value:
                keys[key] = f"{keys[key]} {value}".strip() if keys[key] else value
            pos = end if next_match else length
            continue
        bare_match = _BARE_RE.match(body, pos)
        if bare_match is not None:
            keys.setdefault(bare_match.group(1), "true")  # bare flag: ``tpres skip``
            pos = bare_match.end()
            continue
        pos += 1
    return Directive(keys=keys, file=file, line=line)


def _warn(diagnostics: list[Diagnostic], directive: Directive, message: str) -> None:
    diagnostics.append(
        Diagnostic(
            severity="warning",
            file=directive.file,
            line=directive.line,
            col=directive.col,
            message=message,
        )
    )


def _parse_duration(value: str, directive: Directive, diagnostics: list[Diagnostic]) -> int | None:
    match = _DUR_RE.match(value)
    if match is None:
        _warn(diagnostics, directive, f"invalid duration {value!r} (expected ms or s)")
        return None
    number = float(match.group(1))
    unit = match.group(2) or "ms"
    return int(number * 1000) if unit == "s" else int(number)


def _parse_percent(value: str, directive: Directive, diagnostics: list[Diagnostic]) -> float | None:
    try:
        number = float(value)
    except ValueError:
        _warn(diagnostics, directive, f"invalid percentage {value!r}")
        return None
    if not 0.0 <= number <= 100.0:
        _warn(diagnostics, directive, f"percentage {value!r} outside 0..100")
        return None
    return number


def apply_element_directives(
    element: Element,
    pending: PendingDirectives,
    diagnostics: list[Diagnostic],
) -> Element:
    """Validate and attach pending element directives to *element* (FR-PARSE-05).

    Unknown keys and invalid values emit warnings (FR-PARSE-09); the element
    is still returned with whatever applied cleanly.
    """
    rect_overrides: dict[str, float] = {}
    anim_parts: dict[str, object] = {}
    loc = Directive({}, pending.file, pending.line)  # location for warnings
    for key, value in pending.values.items():
        if key not in ELEMENT_KEYS:
            _warn(diagnostics, loc, f"unknown element directive key {key!r}")
            continue
        if key == "id":
            element.element_id = value
        elif key in ("x", "y", "w", "h"):
            number = _parse_percent(value, loc, diagnostics)
            if number is not None:
                rect_overrides[key] = number
        elif key == "anim":
            if not _ANIM_RE.match(value):
                _warn(
                    diagnostics,
                    loc,
                    f"unknown animation {value!r} (expected one of {', '.join(ANIMS)}, tte:<name>)",
                )
                continue
            anim_parts["name"] = value
        elif key in ("dur", "delay"):
            duration = _parse_duration(value, loc, diagnostics)
            if duration is not None:
                anim_parts["dur_ms" if key == "dur" else "delay_ms"] = duration
        elif key == "start":
            if value not in ("independent", "with-previous", "after-previous"):
                _warn(
                    diagnostics,
                    loc,
                    "unknown start mode "
                    f"{value!r} (expected: independent, with-previous, after-previous)",
                )
            else:
                anim_parts["start"] = value
        elif key == "opacity":
            try:
                number = float(value)
            except ValueError:
                _warn(diagnostics, loc, f"invalid opacity {value!r}")
                continue
            if not 0.0 <= number <= 1.0:
                _warn(diagnostics, loc, f"opacity {value!r} outside 0..1")
            else:
                element.opacity = number
        elif key == "fit":
            if value not in FITS:
                _warn(
                    diagnostics,
                    loc,
                    f"unknown fit {value!r} (expected one of {', '.join(FITS)})",
                )
            else:
                element.fit = value
    if rect_overrides:
        base = element.rect or Rect()
        element.rect = Rect(
            x=rect_overrides.get("x", base.x),
            y=rect_overrides.get("y", base.y),
            w=rect_overrides.get("w", base.w),
            h=rect_overrides.get("h", base.h),
        )
    if anim_parts.get("name"):
        element.anim = AnimSpec(
            name=str(anim_parts["name"]),
            dur_ms=anim_parts.get("dur_ms"),  # type: ignore[arg-type]
            delay_ms=anim_parts.get("delay_ms"),  # type: ignore[arg-type]
            start=str(anim_parts.get("start", "independent")),
        )
    elif "dur_ms" in anim_parts or "delay_ms" in anim_parts:
        element.anim = AnimSpec(
            name="fade-in",
            dur_ms=anim_parts.get("dur_ms"),  # type: ignore[arg-type]
            delay_ms=anim_parts.get("delay_ms"),  # type: ignore[arg-type]
        )
    return element


def apply_slide_directive(
    slide: Slide,
    directive: Directive,
    diagnostics: list[Diagnostic],
    slide_start: bool = True,
) -> None:
    """Apply a slide directive's slide/deck keys (FR-PARSE-05 slide keys).

    Element keys are collected into *pending* by the caller via
    :func:`split_directive_keys`; this function handles slide/deck keys and
    warns about unknown ones (FR-PARSE-09).

    ``slide_start=False`` marks a directive found mid-slide: FR-PARSE-04 says
    it applies to the *next block element*, so the shared ``dur`` key (both an
    element and a slide key) must not stomp the slide's transition duration.
    """
    for key, value in directive.keys.items():
        if key in SLIDE_KEYS:
            if key == "dur" and not slide_start:
                continue  # mid-slide dur= is an element key for the next block
            _apply_slide_key(slide, key, value, directive, diagnostics)
        elif key in ELEMENT_KEYS or key in DECK_KEYS:
            continue  # handled by the parser (pending element / include)
        else:
            _warn(diagnostics, directive, f"unknown directive key {key!r}")


def _apply_slide_key(
    slide: Slide,
    key: str,
    value: str,
    directive: Directive,
    diagnostics: list[Diagnostic],
) -> None:
    if key == "layout":
        if value not in LAYOUTS:
            _warn(
                diagnostics,
                directive,
                f"unknown layout {value!r} (expected one of {', '.join(LAYOUTS)})",
            )
        else:
            slide.layout = value
    elif key == "transition":
        if value not in TRANSITIONS and not value.startswith("tte:"):
            _warn(
                diagnostics,
                directive,
                f"unknown transition {value!r} (expected one of "
                f"{', '.join(TRANSITIONS)}, tte:<name>)",
            )
        else:
            slide.transition = Transition(name=value, dur_ms=slide.transition.dur_ms, explicit=True)
    elif key == "dur":
        duration = _parse_duration(value, directive, diagnostics)
        if duration is not None:
            slide.transition = Transition(
                name=slide.transition.name,
                dur_ms=duration,
                explicit=slide.transition.explicit,
            )
    elif key == "notes":
        slide.notes = Notes(text=value)
    elif key == "skip":
        low = value.lower()
        if low in ("true", "yes", "1"):
            slide.skip = True
        elif low in ("false", "no", "0"):
            slide.skip = False
        else:
            _warn(diagnostics, directive, f"invalid skip value {value!r} (expected true/false)")


def split_directive_keys(
    directive: Directive,
) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Partition directive keys into (element, slide, deck) buckets."""
    element = {k: v for k, v in directive.keys.items() if k in ELEMENT_KEYS}
    slide = {k: v for k, v in directive.keys.items() if k in SLIDE_KEYS}
    deck = {k: v for k, v in directive.keys.items() if k in DECK_KEYS}
    return element, slide, deck
