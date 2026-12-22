"""Style loading: discovery, ``extends``, deep-merge, strict validation.

FR-STYLE-02 resolution order: builtins → ``./tpres/styles/`` → the XDG-aware
user directory (``$XDG_CONFIG_HOME/tpres/styles`` or ``~/.config/tpres/styles``).
Later directories shadow earlier ones, so a user style can override a builtin
of the same name. FR-STYLE-03: ``extends`` resolves recursively with cycle
detection; dicts deep-merge (child wins), lists and scalars replace. Unknown
keys are strict errors with actionable messages — styles are a public API.
"""

from __future__ import annotations

import os
import string
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from tpres.canvas.cell import RGB
from tpres.deck.model import TRANSITIONS
from tpres.style.model import (
    AnimStyle,
    DiagramStyle,
    InkStyle,
    LayoutStyle,
    Palette,
    Style,
    StyleError,
    StyleNotFoundError,
    TransitionStyle,
    Typography,
)

# Built-in style templates ship as package data next to this module (FR-STYLE-04).
BUILTIN_DIR = Path(__file__).resolve().parent / "builtin"

_Parser = Callable[[object, str], Any]

# Strict schema (FR-STYLE-03): section → key → value-type description.
_SCHEMA: dict[str, dict[str, str]] = {
    "meta": {"name": "str", "extends": "str"},
    "palette": {
        "text": "color",
        "heading": "color",
        "accent": "color",
        "code": "color",
        "placeholder": "color",
        "error": "color",
        "status_fg": "color",
        "status_bg": "color",
        "background": "color",
    },
    "typography": {"title_font": "str"},
    "layout": {"margin": "int>=0", "gap": "int>=0", "status_bar": "bool"},
    "transition": {
        "default": "transition",
        "duration_ms": "int>0",
        "morph_duration_ms": "int>0",
        "auto_morph": "bool",
    },
    "anim": {
        "duration_ms": "int>=0",
        "delay_ms": "int>=0",
    },
    "diagram": {"width_cells": "int>0", "height_cells": "int>0"},
    "ink": {"pen": "color", "laser": "color", "arrow": "color"},
}

_COLOR_KEYS = (
    "text",
    "heading",
    "accent",
    "code",
    "placeholder",
    "error",
    "status_fg",
    "status_bg",
    "background",
)


# ---------------------------------------------------------------------------
# Discovery (FR-STYLE-02)
# ---------------------------------------------------------------------------


def config_home() -> Path:
    """XDG-aware configuration base: ``$XDG_CONFIG_HOME`` or ``~/.config``."""
    override = os.environ.get("XDG_CONFIG_HOME", "")
    if override:
        candidate = Path(override)
        if candidate.is_absolute():
            return candidate
    return Path.home() / ".config"


def user_style_dir() -> Path:
    return config_home() / "tpres" / "styles"


def user_font_dir() -> Path:
    return config_home() / "tpres" / "fonts"


def search_dirs(cwd: str | Path | None = None) -> list[Path]:
    """FR-STYLE-02 order; later entries shadow earlier ones."""
    return [
        BUILTIN_DIR,
        Path(cwd if cwd is not None else Path.cwd()) / "tpres" / "styles",
        user_style_dir(),
    ]


def available_styles(cwd: str | Path | None = None) -> list[str]:
    """All style names findable in the search path (for errors and ``list``)."""
    names: set[str] = set()
    for directory in search_dirs(cwd):
        if directory.is_dir():
            names.update(path.stem for path in directory.glob("*.toml") if path.is_file())
    return sorted(names)


def _find_style_file(name: str, cwd: str | Path | None = None) -> Path | None:
    """Last existing candidate wins: user config > project > builtins."""
    found: Path | None = None
    for directory in search_dirs(cwd):
        candidate = directory / f"{name}.toml"
        if candidate.is_file():
            found = candidate
    return found


def _resolve_reference(name: str, child_dir: Path) -> Path | None:
    """Resolve an ``extends`` target: path-like relative to the child, else search."""
    candidate = Path(name)
    if candidate.is_file():
        return candidate.resolve()
    path_like = (
        os.sep in name
        or candidate.suffix == ".toml"
        or (os.altsep is not None and os.altsep in name)
    )
    if path_like:
        relative = child_dir / name
        return relative.resolve() if relative.is_file() else None
    return _find_style_file(name)


# ---------------------------------------------------------------------------
# Loading, extends recursion, deep-merge (FR-STYLE-03)
# ---------------------------------------------------------------------------


def deep_merge(base: dict, child: dict) -> dict:
    """FR-STYLE-03: dicts deep-merge (child wins); lists and scalars replace."""
    merged = dict(base)
    for key, value in child.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = deep_merge(current, value)
        else:
            merged[key] = value
    return merged


def load_style(name_or_path: str | Path, cwd: str | Path | None = None) -> Style:
    """Resolve and validate a style by name or TOML path (FR-STYLE-02, FR-STYLE-07).

    Raises :class:`~tpres.style.model.StyleNotFoundError` listing the available
    names when the style cannot be found, and :class:`StyleError` with an
    actionable message when the TOML is invalid.
    """
    text = str(name_or_path)
    candidate = Path(text)
    if candidate.is_file():
        path = candidate.resolve()
    else:
        found = _find_style_file(text, cwd)
        if found is None:
            raise StyleNotFoundError(text, available_styles(cwd))
        path = found
    data, own_named = _load_merged(path, [])
    meta = data.get("meta")
    meta = meta if isinstance(meta, dict) else {}
    # The top-level file's own ``meta.name`` wins; otherwise the file stem is
    # the style identity (an inherited base name never leaks upward).
    name = str(meta["name"]) if own_named else path.stem
    return build_style(data, name=name, source=str(path))


def _load_merged(path: Path, chain: list[str]) -> tuple[dict, bool]:
    """Load one style TOML, resolving ``extends`` recursively.

    Returns ``(merged-data, whether this file sets ``meta.name``)``. Cycles in
    the extends graph raise :class:`StyleError`.
    """
    resolved = path.resolve()
    key = str(resolved)
    if key in chain:
        raise StyleError(f"circular extends: {' -> '.join([*chain, key])}")
    try:
        data = tomllib.loads(resolved.read_text(encoding="utf-8"))
    except OSError as exc:
        raise StyleError(f"cannot read style {resolved}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise StyleError(f"invalid TOML in {resolved}: {exc}") from exc
    if not isinstance(data, dict):
        raise StyleError(f"{resolved}: style file must be a TOML table")
    meta = data.get("meta")
    meta = meta if isinstance(meta, dict) else {}
    own_named = "name" in meta
    extends = meta.get("extends")
    if extends is None:
        return data, own_named
    if not isinstance(extends, str) or not extends:
        raise StyleError(f"{resolved}: [meta] extends must be a style name (a string)")
    parent = _resolve_reference(extends, resolved.parent)
    if parent is None:
        listed = ", ".join(available_styles()) or "none"
        raise StyleError(f"{resolved}: [meta] extends {extends!r} not found (available: {listed})")
    parent_data, _ = _load_merged(parent, [*chain, key])
    return deep_merge(parent_data, data), own_named


# ---------------------------------------------------------------------------
# Strict validation → Style (FR-STYLE-03, FR-STYLE-06)
# ---------------------------------------------------------------------------


def _describe(value: object) -> str:
    return f"{type(value).__name__} {value!r}"


def _parse_color(value: object, where: str) -> RGB:
    if isinstance(value, str):
        text = value.strip()
        digits = text[1:] if text.startswith("#") else text
        if text.startswith("#") and len(digits) == 3 and all(c in string.hexdigits for c in digits):
            digits = "".join(char * 2 for char in digits)
        if len(digits) == 6 and all(char in string.hexdigits for char in digits):
            return (
                int(digits[0:2], 16),
                int(digits[2:4], 16),
                int(digits[4:6], 16),
            )
        raise StyleError(
            f"{where}: invalid color {value!r} "
            "(expected '#rrggbb', '#rgb', or [r, g, b] with 0-255 components)"
        )
    if (
        isinstance(value, (list, tuple))
        and len(value) == 3
        and all(
            isinstance(component, int) and not isinstance(component, bool) for component in value
        )
        and all(0 <= component <= 255 for component in value)
    ):
        return (value[0], value[1], value[2])  # type: ignore[index]
    raise StyleError(
        f"{where}: invalid color {_describe(value)} "
        "(expected '#rrggbb', '#rgb', or [r, g, b] with 0-255 components)"
    )


def _int_parser(minimum: int, maximum: int | None = None) -> _Parser:
    def parse(value: object, where: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise StyleError(f"{where}: expected an integer, got {_describe(value)}")
        if value < minimum or (maximum is not None and value > maximum):
            bound = f"{minimum}..{maximum}" if maximum is not None else f">= {minimum}"
            raise StyleError(f"{where}: {value} out of range (expected {bound})")
        return value

    return parse


def _str_parser(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StyleError(f"{where}: expected a non-empty string, got {_describe(value)}")
    return value


def _bool_parser(value: object, where: str) -> bool:
    if not isinstance(value, bool):
        raise StyleError(f"{where}: expected true/false, got {_describe(value)}")
    return value


def _transition_parser(value: object, where: str) -> str:
    name = _str_parser(value, where)
    if name not in TRANSITIONS and not name.startswith("tte:"):
        listed = ", ".join(TRANSITIONS)
        raise StyleError(
            f"{where}: unknown transition {name!r} (expected one of {listed}, tte:<name>)"
        )
    return name


def _parsers_for(section: str) -> dict[str, _Parser]:
    if section == "palette":
        return {key: _parse_color for key in _SCHEMA["palette"]}
    if section == "ink":
        return {key: _parse_color for key in ("pen", "laser", "arrow")}
    if section == "typography":
        return {"title_font": _str_parser}
    if section == "layout":
        return {
            "margin": _int_parser(0),
            "gap": _int_parser(0),
            "status_bar": _bool_parser,
        }
    if section == "transition":
        return {
            "default": _transition_parser,
            "duration_ms": _int_parser(1),
            "morph_duration_ms": _int_parser(1),
            "auto_morph": _bool_parser,
        }
    if section == "anim":
        return {
            "duration_ms": _int_parser(0),
            "delay_ms": _int_parser(0),
        }
    if section == "diagram":
        return {"width_cells": _int_parser(1), "height_cells": _int_parser(1)}
    raise AssertionError(f"no parsers for section {section!r}")


def _build_section(
    data: dict, section: str, cls: type, parsers: dict[str, _Parser], where: str
) -> Any:
    raw = data.get(section, {})
    if not isinstance(raw, dict):
        raise StyleError(f"{where}[{section}] must be a table, got {_describe(raw)}")
    known = _SCHEMA[section]
    for key in raw:
        if key not in known:
            raise StyleError(
                f"{where}[{section}]: unknown key {key!r}; known keys: {', '.join(sorted(known))}"
            )
    values = {key: parsers[key](value, f"{where}[{section}].{key}") for key, value in raw.items()}
    return cls(**values)


def build_style(data: dict, *, name: str = "", source: str = "") -> Style:
    """Validate a merged TOML table into a :class:`Style` (FR-STYLE-03, FR-STYLE-06).

    Unknown sections/keys and wrong-typed values are strict errors whose
    messages name the location and list the accepted values.
    """
    where = f"{source}: " if source else ""
    for section in data:
        if section not in _SCHEMA:
            known = ", ".join(sorted(_SCHEMA))
            raise StyleError(f"{where}unknown style section [{section}]; known sections: {known}")
    meta = data.get("meta", {})
    if not isinstance(meta, dict):
        raise StyleError(f"{where}[meta] must be a table, got {_describe(meta)}")
    for key in meta:
        if key not in _SCHEMA["meta"]:
            known = ", ".join(sorted(_SCHEMA["meta"]))
            raise StyleError(f"{where}[meta]: unknown key {key!r}; known keys: {known}")
    if "name" in meta:
        _str_parser(meta["name"], f"{where}[meta].name")
    if "extends" in meta:
        _str_parser(meta["extends"], f"{where}[meta].extends")
    return Style(
        name=name,
        palette=_build_section(data, "palette", Palette, _parsers_for("palette"), where),
        typography=_build_section(
            data, "typography", Typography, _parsers_for("typography"), where
        ),
        layout=_build_section(data, "layout", LayoutStyle, _parsers_for("layout"), where),
        transition=_build_section(
            data, "transition", TransitionStyle, _parsers_for("transition"), where
        ),
        anim=_build_section(data, "anim", AnimStyle, _parsers_for("anim"), where),
        diagram=_build_section(data, "diagram", DiagramStyle, _parsers_for("diagram"), where),
        ink=_build_section(data, "ink", InkStyle, _parsers_for("ink"), where),
        source=source,
    )


# ---------------------------------------------------------------------------
# Serialization + scaffolding (FR-STYLE-05)
# ---------------------------------------------------------------------------


def _hex(color: RGB) -> str:
    return f'"#{color[0]:02x}{color[1]:02x}{color[2]:02x}"'


def style_to_toml(style: Style, name: str | None = None) -> str:
    """Serialize a resolved Style back to TOML (``tpres style show`` / ``new``).

    The output re-loads to an equivalent style; inherited values are included
    so the resolved result is visible.
    """
    display = name or style.name
    lines = [
        f"# tpres style: {display}",
        "# Resolved style — inherited values are included; edit and save to customize.",
        "",
        "[meta]",
        f'name = "{display}"',
        "",
        "[palette]",
    ]
    for key in _COLOR_KEYS:
        value = getattr(style.palette, key)
        if value is not None:
            lines.append(f"{key} = {_hex(value)}")
    lines += [
        "",
        "[typography]",
        f'title_font = "{style.typography.title_font}"',
        "",
        "[layout]",
        f"margin = {style.layout.margin}",
        f"gap = {style.layout.gap}",
        f"status_bar = {str(style.layout.status_bar).lower()}",
        "",
        "[transition]",
        f'default = "{style.transition.default}"',
        f"duration_ms = {style.transition.duration_ms}",
        f"morph_duration_ms = {style.transition.morph_duration_ms}",
        f"auto_morph = {str(style.transition.auto_morph).lower()}",
        "",
        "[anim]",
        f"duration_ms = {style.anim.duration_ms}",
        f"delay_ms = {style.anim.delay_ms}",
        "",
        "[diagram]",
        f"width_cells = {style.diagram.width_cells}",
        f"height_cells = {style.diagram.height_cells}",
        "",
        "[ink]",
    ]
    for key in ("pen", "laser", "arrow"):
        value = getattr(style.ink, key)
        if value is not None:
            lines.append(f"{key} = {_hex(value)}")
    return "\n".join(lines).rstrip() + "\n"


def scaffold_style(name: str, base: str = "default", dest_dir: str | Path | None = None) -> Path:
    """Write a new style TOML into the user style directory (FR-STYLE-05).

    The scaffold is the resolved *base* style with ``meta.name`` set to *name*,
    so it loads as-is and can be edited. Refuses to overwrite.
    """
    if not name or os.sep in name or Path(name).suffix == ".toml":
        raise StyleError(f"invalid style name {name!r} (a bare name, no path or .toml suffix)")
    target_dir = user_style_dir() if dest_dir is None else Path(dest_dir)
    target = target_dir / f"{name}.toml"
    if target.exists():
        raise StyleError(f"style {name!r} already exists: {target}")
    content = style_to_toml(load_style(base), name=name)
    target_dir.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


# ---------------------------------------------------------------------------
# Figlet font resolution (FR-RENDER-08, M2 wiring of typography)
# ---------------------------------------------------------------------------


def _strip_extension(path: Path) -> Path:
    # pyfiglet appends .tlf/.flf itself, so hand it the stem.
    return path.with_suffix("") if path.suffix in (".flf", ".tlf") else path


def resolve_figlet_font(name_or_path: str) -> str:
    """Resolve a title font for pyfiglet (FR-RENDER-08).

    Order: an explicit existing file → ``~/.config/tpres/fonts/<name>.flf`` →
    the bare name (pyfiglet bundled/system fonts). An unresolvable explicit
    path is returned as-is; the caller's figlet failure path degrades to plain
    text (NFR-07).
    """
    text = str(name_or_path)
    candidate = Path(text)
    if candidate.is_file():
        return str(_strip_extension(candidate))
    if candidate.suffix in (".flf", ".tlf") or os.sep in text:
        return str(_strip_extension(candidate))
    user_font = user_font_dir() / f"{text}.flf"
    if user_font.is_file():
        return str(_strip_extension(user_font))
    return text
