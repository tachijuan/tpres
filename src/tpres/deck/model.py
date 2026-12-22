"""Deck data model (FR-PARSE-01..05).

`Deck`/`Slide`/`Element`/`Transition`/`AnimSpec`/`Notes` are the parsed
representation every downstream stage consumes. Renderers and the session
never re-read markdown; they work from these objects (ARCH §3).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path


class ElementKind(Enum):
    """Element kinds (PLAN M1 item 1: text/code/image/diagram/figlet)."""

    TEXT = "text"
    CODE = "code"
    IMAGE = "image"
    DIAGRAM = "diagram"
    FIGLET = "figlet"


LAYOUTS = ("title", "content", "blank", "custom")
TRANSITIONS = (
    "cut",
    "fade",
    "wipe",
    "slide-left",
    "slide-right",
    "slide-up",
    "slide-down",
    "black",
    "white",
    "morph",
)
FITS = ("contain", "cover", "stretch")
ANIMS = ("fade-in", "slide-in", "typewriter")


@dataclass(frozen=True)
class Rect:
    """Placement rect in percent of slide (FR-PARSE-05: x/y/w/h)."""

    x: float = 0.0
    y: float = 0.0
    w: float = 100.0
    h: float = 100.0


@dataclass(frozen=True)
class AnimSpec:
    """Per-element entrance animation (FR-PARSE-05: anim/dur/delay/start)."""

    name: str
    dur_ms: int | None = None
    delay_ms: int | None = None
    start: str = "independent"  # "independent" | "with-previous" | "after-previous"


@dataclass(frozen=True)
class Transition:
    """Slide transition (FR-PARSE-05: transition/dur).

    ``explicit`` marks a transition set by an author directive or per-slide
    frontmatter; the style's default transition applies only to non-explicit
    slides (FR-ANIM-02, resolved in M2).
    """

    name: str = "cut"
    dur_ms: int | None = None
    explicit: bool = False


@dataclass(frozen=True)
class Notes:
    """Speaker notes (FR-PARSE-05: notes)."""

    text: str = ""


@dataclass(frozen=True)
class IncludeRequest:
    """One ``tpres include=`` request found on a slide (FR-PARSE-06).

    ``pattern`` is a path or glob relative to the including file's directory;
    ``line`` is the 1-based directive line in that file (FR-EDIT-05 locations).
    Expansion happens in :mod:`tpres.deck.includes`.
    """

    pattern: str
    line: int


@dataclass(frozen=True)
class Span:
    """A run of inline text with character styling (FR-PARSE-07)."""

    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False


@dataclass
class Element:
    """One block-level slide element.

    `text` holds plain text (text elements, joined spans), code source,
    diagram source, or heading source (figlet). `spans` carries styled inline
    runs for TEXT elements. `image_path`/`image_alt` for IMAGE elements.
    """

    kind: ElementKind
    text: str = ""
    spans: list[Span] = field(default_factory=list)
    lang: str | None = None  # code fence info string / diagram language
    image_path: Path | None = None  # resolved against the deck directory
    image_raw: str = ""  # path exactly as authored (for lint, FR-EDIT-05)
    image_alt: str = ""
    element_id: str | None = None  # FR-PARSE-05 id= (Magic Move identity, M4)
    rect: Rect | None = None  # FR-PARSE-05 x/y/w/h
    anim: AnimSpec | None = None  # FR-PARSE-03/05 anim/dur/delay
    opacity: float = 1.0  # FR-PARSE-05 opacity
    fit: str | None = None  # FR-PARSE-05 fit
    level: int = 0  # ATX heading level (1-6) for heading elements
    file: str = ""  # source file (lint locations)
    line: int = 0  # 1-based source line


@dataclass
class Slide:
    """One slide: ordered elements + slide-level configuration."""

    elements: list[Element] = field(default_factory=list)
    layout: str = "content"
    transition: Transition = Transition()
    notes: Notes = Notes()
    skip: bool = False  # FR-NAV-03
    heading: str | None = None  # first heading text (status/slide-list/figlet)
    file: str = ""
    line: int = 1
    placeholder: str | None = None  # parse-failure text (FR-PARSE-10)
    from_fragment: bool = False  # came through an include (FR-PARSE-03, M9)
    includes: list[IncludeRequest] = field(default_factory=list)  # FR-PARSE-06

    @property
    def title(self) -> str:
        """Best-effort slide title for status bar / slide list."""
        if self.heading:
            return self.heading
        for el in self.elements:
            if el.kind is ElementKind.TEXT and el.text.strip():
                return el.text.strip().splitlines()[0][:60]
        return ""


@dataclass
class Diagnostic:
    """Parser/lint diagnostic with source location (FR-PARSE-09/10)."""

    severity: str  # "warning" | "error"
    file: str
    line: int
    col: int
    message: str
    source_line: str = ""

    def __str__(self) -> str:
        loc = f"{self.file}:{self.line}:{self.col}"
        return f"{self.severity}: {loc}: {self.message}"


@dataclass
class Deck:
    """A parsed presentation deck (FR-PARSE-01..03)."""

    title: str = ""
    style: str = "default"
    size: tuple[int, int] | None = None  # (W, H) virtual terminal, FR-PARSE-02
    slides: list[Slide] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    source: str = ""  # deck file path ("" for in-memory decks)
    read_error: bool = False  # the deck file itself could not be read (FR-PARSE-10)

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "error"]

    @property
    def warnings(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "warning"]
