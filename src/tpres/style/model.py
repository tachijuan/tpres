"""Validated ``Style`` dataclass (FR-STYLE-01, FR-STYLE-06).

``Style`` is the public contract between the style system and every renderer:
renderers consume a :class:`Style` and never raw TOML (FR-STYLE-06). The eight
TOML sections of FR-STYLE-01 map onto :class:`Style` and its section
dataclasses: ``[meta]`` (name/extends — handled by the loader), ``[palette]``,
``[typography]``, ``[layout]``, ``[transition]``, ``[anim]``, ``[diagram]``,
``[ink]``.

Defaults reproduce the M1 renderer constants exactly, so the builtin
``default`` style is byte-identical to the pre-M2 rendering (M1 goldens).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from tpres.canvas.cell import RGB


class StyleError(Exception):
    """A style TOML is invalid or a reference cannot be resolved (FR-STYLE-03).

    Messages are actionable: they name the style file, the offending key, and
    the accepted values (styles are a public API).
    """


class StyleNotFoundError(StyleError):
    """The requested style does not exist; carries the available names (FR-STYLE-07)."""

    def __init__(self, name: str, available: list[str]) -> None:
        self.name = name
        self.available = list(available)
        listed = ", ".join(self.available) if self.available else "(none found)"
        super().__init__(f"unknown style {name!r} (available: {listed})")


@dataclass(frozen=True)
class Palette:
    """``[palette]`` colors (FR-STYLE-01). ``None`` means terminal default.

    Non-optional entries default to the M1 renderer constants so partial
    styles (and the builtin ``default``) keep the baseline look.
    """

    text: RGB | None = None  # body text; None = terminal default
    heading: RGB | None = None  # level>=2 headings; None = terminal default
    accent: RGB = (0x5F, 0xAF, 0xD7)  # figlet titles + level-1 headings
    code: RGB = (0xAF, 0xD7, 0xFF)  # code elements (FR-RENDER-09)
    placeholder: RGB = (0x9E, 0x9E, 0x9E)  # image/diagram placeholder boxes
    error: RGB = (0xE1, 0x5C, 0x5C)  # parse-error placeholders (FR-PARSE-10)
    status_fg: RGB = (0x1C, 0x1C, 0x1C)  # status bar foreground (FR-NAV-04)
    status_bg: RGB = (0xAF, 0xD7, 0xFF)  # status bar background
    background: RGB | None = None  # slide background; None = terminal default


@dataclass(frozen=True)
class Typography:
    """``[typography]``: title font is a pyfiglet font name or a ``.flf`` path.

    FR-RENDER-08 resolution order (style path → ``~/.config/tpres/fonts/`` →
    system/bundled) is applied by :func:`tpres.style.loader.resolve_figlet_font`.
    """

    title_font: str = "standard"


@dataclass(frozen=True)
class LayoutStyle:
    """``[layout]``: content-area geometry (FR-RENDER-01)."""

    margin: int = 2
    gap: int = 1
    status_bar: bool = True


@dataclass(frozen=True)
class TransitionStyle:
    """``[transition]``: deck-wide transition defaults (FR-ANIM-02, FR-ANIM-04).

    Per-slide ``transition=`` directives override :attr:`default`; the M1 model
    default is ``cut`` (FR-ANIM-02). ``morph_duration_ms`` is the Magic Move
    tween duration, style-overridable (FR-ANIM-04, consumed by M4).
    ``auto_morph`` gates implicit Magic Move: elements whose ids match across
    consecutive slides morph without an explicit ``transition=morph`` only
    when the style enables it — default **off** (FR-ANIM-05).
    """

    default: str = "cut"
    duration_ms: int = 500
    morph_duration_ms: int = 500
    auto_morph: bool = False


@dataclass(frozen=True)
class AnimStyle:
    """``[anim]``: deck-wide in-slide entrance animation defaults (FR-ANIM-03).

    Per-element ``anim=`` and ``dur=`` directives override these defaults;
    ``duration_ms`` is the default entrance animation duration for elements
    with ``anim:`` but no explicit ``dur=``. ``delay_ms`` is the default
    stagger delay between consecutive fragments on the same slide.
    """

    duration_ms: int = 500
    delay_ms: int = 0


@dataclass(frozen=True)
class DiagramStyle:
    """``[diagram]``: default element size for diagram placeholders (M7)."""

    width_cells: int = 40
    height_cells: int = 10


@dataclass(frozen=True)
class InkStyle:
    """``[ink]``: pointer/annotation colors (FR-ANIM-07, M10 consumes)."""

    pen: RGB | None = None
    laser: RGB | None = None
    arrow: RGB | None = None


@dataclass(frozen=True)
class Style:
    """A fully resolved, validated style (FR-STYLE-06).

    ``source`` records the TOML file the style resolved from (provenance for
    ``tpres style show``); it is informational only.
    """

    name: str = "default"
    palette: Palette = field(default_factory=Palette)
    typography: Typography = field(default_factory=Typography)
    layout: LayoutStyle = field(default_factory=LayoutStyle)
    transition: TransitionStyle = field(default_factory=TransitionStyle)
    anim: AnimStyle = field(default_factory=AnimStyle)
    diagram: DiagramStyle = field(default_factory=DiagramStyle)
    ink: InkStyle = field(default_factory=InkStyle)
    source: str = ""
