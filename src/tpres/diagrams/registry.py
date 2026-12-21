"""Diagram plugin discovery and the render pipeline (FR-DIAGRAM-02, -05, -07).

Discovery order (FR-DIAGRAM-02, mirroring the style system's search order,
FR-STYLE-02): builtin plugins ship next to this package → the entry-point
group ``tpres.diagrams`` → ``./tpres/diagrams/*.py`` → the XDG user
directory (``$XDG_CONFIG_HOME/tpres/diagrams`` or ``~/.config/tpres/
diagrams``). Later sources shadow earlier ones by plugin *name*. A plugin
module exposes its instance as ``PLUGIN`` (a :class:`DiagramPlugin` or a
callable returning one); a module that fails to import is a logged warning,
never a crash (NFR-07).

The render pipeline (:meth:`DiagramRegistry.render`) puts capability
negotiation first (FR-DIAGRAM-07: the renderer names the format, plugins
never choose protocols), consults the disk cache (FR-DIAGRAM-03), and only
on a miss drives the plugin. Outcomes — including failures — are memoized
per registry for the process lifetime, so a broken diagram costs one failed
subprocess per process rather than one per animation frame (the same
precedent as the TTE adapter's run cache, FR-ANIM-06).
"""

from __future__ import annotations

import importlib.util
import logging
from dataclasses import dataclass
from pathlib import Path

from tpres.canvas.image import RasterImage
from tpres.diagrams.cache import DiagramCache
from tpres.diagrams.plugin_api import (
    DiagramPlugin,
    PluginHints,
    RenderRequest,
    negotiate_format,
)
from tpres.style.loader import config_home

logger = logging.getLogger("tpres.diagrams.registry")

#: Builtin reference plugins ship as package data next to this package.
BUILTIN_DIR = Path(__file__).resolve().parent / "builtin"

#: Third-party discovery (FR-DIAGRAM-02).
ENTRY_POINT_GROUP = "tpres.diagrams"


@dataclass(frozen=True)
class PluginStatus:
    """One plugin's row in ``tpres diag diagrams`` (FR-DIAGRAM-06)."""

    name: str
    fence_languages: tuple[str, ...]
    available: bool
    reason: str  # "" when available
    origin: str  # "builtin", "entry-point <name>", or a directory path


@dataclass(frozen=True)
class DiagramRender:
    """The outcome of a render request: pixels, or the reason there are none.

    ``reason`` is "" on success; otherwise it names the gap for the
    placeholder box (FR-DIAGRAM-05): no plugin, a missing binary, or a
    failed render.
    """

    image: RasterImage | None
    plugin: DiagramPlugin | None
    reason: str = ""


def user_diagram_dir() -> Path:
    """XDG-aware user plugin directory (FR-DIAGRAM-02)."""
    return config_home() / "tpres" / "diagrams"


def _load_plugin(path: Path) -> DiagramPlugin | None:
    """Import one plugin module and resolve its ``PLUGIN`` export."""
    module_name = f"tpres_diagram_{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    plugin = getattr(module, "PLUGIN", None)
    if isinstance(plugin, type):  # a class: instantiate it
        plugin = plugin()
    elif callable(plugin):  # a factory function
        plugin = plugin()
    if plugin is None or not hasattr(plugin, "render"):
        return None
    return plugin  # type: ignore[return-value]


class DiagramRegistry:
    """Discovered plugins plus the cached render pipeline (FR-DIAGRAM-02/03/05)."""

    def __init__(self, cache: DiagramCache | None = None) -> None:
        self._plugins: dict[str, DiagramPlugin] = {}
        self._origins: dict[str, str] = {}
        self._cache = cache if cache is not None else DiagramCache()
        self._memo: dict[tuple[str, str, str, int, int], DiagramRender] = {}

    # -- registration ---------------------------------------------------------

    def register(self, plugin: DiagramPlugin, origin: str = "") -> None:
        """Add or replace a plugin; the name shadows (later wins, FR-STYLE-02
        search-order precedent)."""
        self._plugins[plugin.name] = plugin
        self._origins[plugin.name] = origin
        self._memo.clear()

    def plugins(self) -> list[DiagramPlugin]:
        return [self._plugins[name] for name in sorted(self._plugins)]

    def languages(self) -> set[str]:
        """Every fence language any plugin claims (FR-PARSE-08 routing)."""
        languages: set[str] = set()
        for plugin in self._plugins.values():
            languages.update(lang.lower() for lang in plugin.fence_languages)
        return languages

    def plugin_for(self, language: str) -> DiagramPlugin | None:
        """The plugin claiming *language* (case-insensitive); None when unknown."""
        needle = (language or "").strip().lower()
        if not needle:
            return None
        for plugin in self.plugins():
            if needle in {lang.lower() for lang in plugin.fence_languages}:
                return plugin
        return None

    def hints_for(self, language: str) -> PluginHints:
        """The claiming plugin's hints; empty hints when no plugin claims it."""
        plugin = self.plugin_for(language)
        return plugin.hints() if plugin is not None else PluginHints()

    def describe(self) -> list[PluginStatus]:
        """Per-plugin availability rows for ``tpres diag diagrams`` (FR-DIAGRAM-06)."""
        statuses: list[PluginStatus] = []
        for plugin in self.plugins():
            try:
                ok = plugin.available()
            except Exception as exc:  # a broken plugin never breaks diagnostics
                ok, reason = False, f"availability check failed: {exc}"
            else:
                reason = "" if ok else (plugin.unavailable_reason() or "unavailable")
            statuses.append(
                PluginStatus(
                    name=plugin.name,
                    fence_languages=tuple(plugin.fence_languages),
                    available=ok,
                    reason=reason,
                    origin=self._origins.get(plugin.name, ""),
                )
            )
        return statuses

    # -- rendering -------------------------------------------------------------

    @property
    def cache(self) -> DiagramCache:
        return self._cache

    def render(
        self,
        source: str,
        language: str,
        width_cells: int,
        height_cells: int,
        protocol: str | None = None,
    ) -> DiagramRender:
        """Render one diagram through its plugin (FR-DIAGRAM-01..07).

        Capability negotiation picks the format (FR-DIAGRAM-07); the disk
        cache is consulted before the plugin runs (FR-DIAGRAM-03); failures
        come back as a :class:`DiagramRender` carrying the placeholder
        reason and are memoized — never an exception (NFR-07).
        """
        fmt = negotiate_format(protocol)
        width = max(1, width_cells)
        height = max(1, height_cells)
        plugin = self.plugin_for(language)
        if plugin is None:
            return DiagramRender(
                image=None, plugin=None, reason=f"no diagram plugin for {language!r}"
            )
        hints = plugin.hints()
        width = max(width, hints.min_width_cells)
        height = max(height, hints.min_height_cells)
        memo_key = (plugin.name, source, fmt, width, height)
        memoized = self._memo.get(memo_key)
        if memoized is not None:
            return memoized
        result = self._render_plugin(plugin, source, fmt, width, height)
        self._memo[memo_key] = result
        return result

    def _render_plugin(
        self, plugin: DiagramPlugin, source: str, fmt: str, width: int, height: int
    ) -> DiagramRender:
        key = DiagramCache.cache_key(plugin.name, source, fmt, width, height)
        image = self._cache.get(key)
        if image is not None:
            return DiagramRender(image=image, plugin=plugin)
        if not plugin.available():
            reason = plugin.unavailable_reason() or "unavailable"
            logger.warning("diagram %r unavailable (%s)", plugin.name, reason)
            return DiagramRender(image=None, plugin=plugin, reason=reason)
        request = RenderRequest(source=source, fmt=fmt, width_cells=width, height_cells=height)
        try:
            image = plugin.render(request)
        except Exception as exc:  # a plugin never crashes a presentation (FR-DIAGRAM-05)
            logger.warning("diagram plugin %r raised: %s", plugin.name, exc)
            return DiagramRender(image=None, plugin=plugin, reason=f"{plugin.name} failed: {exc}")
        if image is None:
            return DiagramRender(
                image=None, plugin=plugin, reason=f"{plugin.name} failed to render"
            )
        self._cache.put(key, image)
        return DiagramRender(image=image, plugin=plugin)


# ---------------------------------------------------------------------------
# Discovery (FR-DIAGRAM-02)
# ---------------------------------------------------------------------------


def _load_directory(directory: Path, registry: DiagramRegistry, origin: str) -> None:
    if not directory.is_dir():
        return
    for path in sorted(directory.glob("*.py")):
        if path.name == "__init__.py":
            continue
        try:
            plugin = _load_plugin(path)
        except Exception as exc:
            logger.warning("diagram plugin %s failed to load: %s", path, exc)
            continue
        if plugin is not None:
            registry.register(plugin, origin=origin)
        else:
            logger.warning("diagram plugin %s exposes no PLUGIN", path)


def build_registry(
    cache: DiagramCache | None = None, cwd: str | Path | None = None
) -> DiagramRegistry:
    """Build a registry: builtins → entry points → local dirs (FR-DIAGRAM-02)."""
    registry = DiagramRegistry(cache=cache)
    _load_directory(BUILTIN_DIR, registry, origin="builtin")
    try:
        from importlib.metadata import entry_points

        for entry_point in entry_points(group=ENTRY_POINT_GROUP):
            try:
                plugin = entry_point.load()
                if isinstance(plugin, type):
                    plugin = plugin()
                registry.register(plugin, origin=f"entry-point {entry_point.name}")
            except Exception as exc:
                logger.warning("entry point %r failed to load: %s", entry_point.name, exc)
    except Exception as exc:
        logger.warning("diagram entry-point discovery failed: %s", exc)
    base = Path(cwd if cwd is not None else Path.cwd())
    project_dir = base / "tpres" / "diagrams"
    _load_directory(project_dir, registry, origin=str(project_dir))
    _load_directory(user_diagram_dir(), registry, origin=str(user_diagram_dir()))
    return registry


_default_registry: DiagramRegistry | None = None


def default_registry() -> DiagramRegistry:
    """The process-wide registry, built on first use (FR-DIAGRAM-02)."""
    global _default_registry
    if _default_registry is None:
        _default_registry = build_registry()
    return _default_registry


def reset_default_registry() -> None:
    """Drop the memoized registry (tests; environment changes)."""
    global _default_registry
    _default_registry = None
