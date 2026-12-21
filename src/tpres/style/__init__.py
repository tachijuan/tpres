"""Style templates: TOML-loaded palette, typography, layout, and transition defaults.

Public API (FR-STYLE-06): renderers consume :class:`~tpres.style.model.Style`
objects obtained from :func:`load_style`; raw TOML never leaves this package.
"""

from tpres.style.loader import (
    available_styles,
    load_style,
    resolve_figlet_font,
    scaffold_style,
    style_to_toml,
)
from tpres.style.model import (
    Style,
    StyleError,
    StyleNotFoundError,
)

__all__ = [
    "Style",
    "StyleError",
    "StyleNotFoundError",
    "available_styles",
    "load_style",
    "resolve_figlet_font",
    "scaffold_style",
    "style_to_toml",
]
