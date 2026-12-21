"""Unit tests for diagram plugin discovery and the render pipeline
(FR-DIAGRAM-02, -03, -05, -07)."""

from __future__ import annotations

import logging

import pytest

from tpres.canvas.image import RasterImage
from tpres.diagrams.cache import DiagramCache
from tpres.diagrams.plugin_api import PluginHints, RenderRequest
from tpres.diagrams.registry import (
    DiagramRegistry,
    build_registry,
    default_registry,
    reset_default_registry,
)


@pytest.fixture
def _isolated_registry():
    """Every test gets a fresh process-wide registry (and restores it)."""
    reset_default_registry()
    yield
    reset_default_registry()


pytestmark = pytest.mark.usefixtures("_isolated_registry")


class FakePlugin:
    """In-process fake: records requests, returns a solid raster or None."""

    def __init__(
        self,
        name: str = "fake",
        languages: tuple[str, ...] = ("fake",),
        available: bool = True,
        fails: bool = False,
        aspect: float | None = None,
        min_cells: tuple[int, int] = (4, 2),
        color=(0x78, 0xC8, 0xFF, 255),
    ) -> None:
        self.name = name
        self.fence_languages = languages
        self.available_flag = available
        self.fails = fails
        self.aspect = aspect
        self.min_cells = min_cells
        self.color = color
        self.calls: list[RenderRequest] = []
        self.available_calls = 0

    def available(self) -> bool:
        self.available_calls += 1
        return self.available_flag

    def unavailable_reason(self) -> str | None:
        return None if self.available_flag else f"binary 'nope-{self.name}' not found"

    def render(self, request: RenderRequest) -> RasterImage | None:
        self.calls.append(request)
        if self.fails:
            return None
        return RasterImage(
            width=request.width_px,
            height=request.height_px,
            pixels=bytes(self.color) * (request.width_px * request.height_px),
        )

    def hints(self) -> PluginHints:
        return PluginHints(
            preferred_aspect=self.aspect,
            min_width_cells=self.min_cells[0],
            min_height_cells=self.min_cells[1],
        )


def _plugin_module(marker: str, language: str = "d2") -> str:
    """A self-contained plugin module source for directory discovery."""
    return f'''"""Fake tpres diagram plugin (test fixture)."""
from tpres.canvas.image import RasterImage
from tpres.diagrams.plugin_api import PluginHints


class FakePlugin:
    marker = {marker!r}

    name = "d2"
    fence_languages = ({language!r},)

    def available(self):
        return True

    def unavailable_reason(self):
        return None

    def render(self, request):
        return RasterImage(
            width=request.width_px,
            height=request.height_px,
            pixels=bytes([0x40]) * (request.width_px * request.height_px * 4),
        )

    def hints(self):
        return PluginHints()


PLUGIN = FakePlugin()
'''


class TestBuiltinDiscovery:
    def test_reference_plugins_are_discovered(self, tmp_path) -> None:
        registry = build_registry(cache=DiagramCache(tmp_path / "cache"))
        names = {plugin.name for plugin in registry.plugins()}
        # FR-DIAGRAM-04: the four reference plugins ship.
        assert {"d2", "mermaid", "latex", "chemistry"} <= names

    def test_fence_languages_cover_the_reference_set(self, tmp_path) -> None:
        registry = build_registry(cache=DiagramCache(tmp_path / "cache"))
        assert {"d2", "mermaid", "latex", "math", "chem", "chemistry"} <= registry.languages()

    def test_lookup_is_case_insensitive(self, tmp_path) -> None:
        registry = build_registry(cache=DiagramCache(tmp_path / "cache"))
        assert registry.plugin_for("D2") is not None
        assert registry.plugin_for("  Mermaid ") is not None
        assert registry.plugin_for("plantuml") is None
        assert registry.plugin_for("") is None

    def test_builtin_origins_are_recorded(self, tmp_path) -> None:
        registry = build_registry(cache=DiagramCache(tmp_path / "cache"))
        for status in registry.describe():
            assert status.origin == "builtin"
            assert isinstance(status.available, bool)
            assert status.available or status.reason  # FR-DIAGRAM-06 data


class TestDirectoryDiscovery:
    def test_project_and_user_directories_are_discovered(self, monkeypatch, tmp_path) -> None:
        project = tmp_path / "project"
        project_diag = project / "tpres" / "diagrams"
        project_diag.mkdir(parents=True)
        (project_diag / "a_project.py").write_text(_plugin_module("project-wins"))
        user_root = tmp_path / "user-config"
        user_diag = user_root / "tpres" / "diagrams"
        user_diag.mkdir(parents=True)
        (user_diag / "b_user.py").write_text(_plugin_module("user-wins"))
        monkeypatch.setenv("XDG_CONFIG_HOME", str(user_root))
        registry = build_registry(cache=DiagramCache(tmp_path / "cache"), cwd=project)
        plugin = registry.plugin_for("d2")
        assert plugin is not None
        # FR-DIAGRAM-02 order: user dir shadows the project dir shadows builtins.
        assert plugin.marker == "user-wins"
        statuses = {status.name: status for status in registry.describe()}
        assert statuses["d2"].origin == str(user_diag)

    def test_broken_plugin_module_is_a_warning_not_a_crash(
        self, monkeypatch, tmp_path, caplog
    ) -> None:
        project = tmp_path / "project"
        project_diag = project / "tpres" / "diagrams"
        project_diag.mkdir(parents=True)
        (project_diag / "broken.py").write_text("this is not python(((\n")
        (project_diag / "good.py").write_text(_plugin_module("good"))
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty-config"))
        with caplog.at_level(logging.WARNING, logger="tpres.diagrams.registry"):
            registry = build_registry(cache=DiagramCache(tmp_path / "cache"), cwd=project)
        assert registry.plugin_for("d2") is not None
        assert registry.plugin_for("d2").marker == "good"  # type: ignore[attr-defined]
        assert any("broken.py" in record.getMessage() for record in caplog.records)

    def test_entry_point_plugins_are_discovered(self, monkeypatch, tmp_path) -> None:
        import importlib.metadata as metadata

        class _EntryPoint:
            name = "fake-dist"

            def load(self):
                return FakePlugin(name="from-entry-point", languages=("ep",))

        monkeypatch.setattr(metadata, "entry_points", lambda group: [_EntryPoint()])
        registry = build_registry(cache=DiagramCache(tmp_path / "cache"), cwd=tmp_path)
        plugin = registry.plugin_for("ep")
        assert plugin is not None
        assert plugin.name == "from-entry-point"


class TestRenderPipeline:
    def test_missing_plugin_names_the_language(self, tmp_path) -> None:
        registry = DiagramRegistry(cache=DiagramCache(tmp_path))
        result = registry.render("a -> b", "plantuml", 10, 5)
        assert result.image is None
        assert "plantuml" in result.reason  # FR-DIAGRAM-05

    def test_unavailable_plugin_names_the_binary(self, tmp_path) -> None:
        registry = DiagramRegistry(cache=DiagramCache(tmp_path))
        registry.register(FakePlugin(name="mkd2", available=False))
        result = registry.render("a -> b", "fake", 10, 5)
        assert result.image is None
        assert "nope-mkd2" in result.reason  # FR-DIAGRAM-05: names the binary

    def test_failed_render_is_reported_with_a_reason(self, tmp_path) -> None:
        registry = DiagramRegistry(cache=DiagramCache(tmp_path))
        registry.register(FakePlugin(fails=True))
        result = registry.render("a -> b", "fake", 10, 5)
        assert result.image is None
        assert result.reason  # actionable, never an exception (NFR-07)

    def test_successful_render_is_cached_on_disk(self, tmp_path) -> None:
        cache_dir = tmp_path / "cache"
        registry = DiagramRegistry(cache=DiagramCache(cache_dir))
        plugin = FakePlugin()
        registry.register(plugin)
        result = registry.render("a -> b", "fake", 10, 5)
        assert result.image is not None
        assert len(plugin.calls) == 1
        assert list(cache_dir.glob("*.png"))  # FR-DIAGRAM-03: stored on disk

    def test_cache_hit_skips_re_render(self, tmp_path) -> None:
        # Acceptance criterion: a second registry (a fresh process) over the
        # same cache directory never re-invokes the plugin.
        cache_dir = tmp_path / "cache"
        first = DiagramRegistry(cache=DiagramCache(cache_dir))
        first.register(FakePlugin())
        assert first.render("a -> b", "fake", 10, 5).image is not None
        second = DiagramRegistry(cache=DiagramCache(cache_dir))
        fresh = FakePlugin()
        second.register(fresh)
        result = second.render("a -> b", "fake", 10, 5)
        assert result.image is not None
        assert fresh.calls == []

    def test_failures_are_memoized_per_registry(self, tmp_path) -> None:
        plugin = FakePlugin(available=False)
        registry = DiagramRegistry(cache=DiagramCache(tmp_path))
        registry.register(plugin)
        registry.render("s", "fake", 8, 4)
        registry.render("s", "fake", 8, 4)
        assert plugin.available_calls == 1  # one probe, not one per frame

    def test_register_replaces_and_clears_the_memo(self, tmp_path) -> None:
        registry = DiagramRegistry(cache=DiagramCache(tmp_path))
        stale = FakePlugin(name="fake", available=False)
        registry.register(stale)
        assert registry.render("s", "fake", 8, 4).image is None
        fresh = FakePlugin(name="fake", available=True)
        registry.register(fresh)  # name shadows; memo cleared
        assert registry.render("s", "fake", 8, 4).image is not None
        assert len(fresh.calls) == 1

    def test_hint_minimums_clamp_the_request(self, tmp_path) -> None:
        registry = DiagramRegistry(cache=DiagramCache(tmp_path))
        plugin = FakePlugin(min_cells=(20, 8))
        registry.register(plugin)
        registry.render("s", "fake", 5, 3)
        assert plugin.calls[0].width_cells == 20
        assert plugin.calls[0].height_cells == 8

    def test_negotiated_format_rides_the_request(self, tmp_path) -> None:
        # FR-DIAGRAM-07: the registry names the format from the protocol.
        registry = DiagramRegistry(cache=DiagramCache(tmp_path))
        plugin = FakePlugin()
        registry.register(plugin)
        registry.render("s", "fake", 8, 4, protocol="kitty")
        assert plugin.calls[0].fmt == "png"

    def test_raising_plugin_degrades_to_a_reason(self, tmp_path) -> None:
        class Raiser(FakePlugin):
            def render(self, request):
                self.calls.append(request)
                raise RuntimeError("boom")

        registry = DiagramRegistry(cache=DiagramCache(tmp_path))
        registry.register(Raiser())
        result = registry.render("s", "fake", 8, 4)
        assert result.image is None
        assert "boom" in result.reason


class TestDefaultRegistry:
    def test_default_registry_is_memoized_and_resettable(self) -> None:
        first = default_registry()
        assert default_registry() is first
        reset_default_registry()
        assert default_registry() is not first

    def test_parser_routes_fence_languages_from_the_registry(self, monkeypatch, tmp_path) -> None:
        from tpres.deck.model import ElementKind
        from tpres.deck.parser import parse_text, registered_diagram_languages

        project = tmp_path / "project"
        project_diag = project / "tpres" / "diagrams"
        project_diag.mkdir(parents=True)
        (project_diag / "zzz.py").write_text(_plugin_module("zzz", language="zzz"))
        monkeypatch.chdir(project)
        assert "zzz" in registered_diagram_languages()  # FR-PARSE-08 via FR-DIAGRAM-02
        deck = parse_text("```zzz\nx = 1\n```\n")
        assert deck.slides[0].elements[0].kind is ElementKind.DIAGRAM
        # An unregistered fence stays a Code element (FR-PARSE-08).
        deck = parse_text("```notadiagram\nx\n```\n")
        assert deck.slides[0].elements[0].kind is ElementKind.CODE
