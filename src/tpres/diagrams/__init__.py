"""Pluggable diagram rendering: plugin API, registry, and cache (FR-DIAGRAM-*).

Public surface (ARCH §7): :mod:`tpres.diagrams.plugin_api` defines the
pixels-only plugin contract, :mod:`tpres.diagrams.registry` discovers
plugins and drives the cached render pipeline, and :mod:`tpres.diagrams.cache`
is the ``~/.cache/tpres/diagrams/`` store (FR-DIAGRAM-03).
"""

from tpres.diagrams.cache import DiagramCache, default_cache_dir
from tpres.diagrams.plugin_api import (
    DiagramPlugin,
    PluginHints,
    RenderRequest,
    SubprocessDiagramPlugin,
    negotiate_format,
)
from tpres.diagrams.registry import (
    DiagramRegistry,
    DiagramRender,
    PluginStatus,
    build_registry,
    default_registry,
    reset_default_registry,
)

__all__ = [
    "DiagramCache",
    "DiagramPlugin",
    "DiagramRegistry",
    "DiagramRender",
    "PluginHints",
    "PluginStatus",
    "RenderRequest",
    "SubprocessDiagramPlugin",
    "build_registry",
    "default_cache_dir",
    "default_registry",
    "negotiate_format",
    "reset_default_registry",
]
