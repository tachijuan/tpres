#!/usr/bin/env python
"""M7 acceptance: diagram plugins end-to-end.

Covers FR-DIAGRAM-01..07 headlessly against the real parser, registry, and
renderer:

- registry discovery finds the four reference plugins and their fence
  languages (FR-DIAGRAM-02/04),
- `tpres diag diagrams` exits 0 and lists plugins, availability, the active
  protocol chain, and the cache location (FR-DIAGRAM-06; acceptance
  criterion: "output correct"),
- a fake in-process plugin round-trips the disk cache: the first render
  misses and stores; a second registry sharing the cache hits it and never
  re-invokes the plugin (FR-DIAGRAM-03; acceptance criterion: "cache hit
  skips re-render"),
- capability negotiation owns the format: the plugin receives the negotiated
  format and never chooses a protocol (FR-DIAGRAM-07),
- an unknown diagram fence (registered language, no plugin) degrades to a
  placeholder naming the language (FR-DIAGRAM-05),
- a missing binary degrades to a placeholder naming the binary while the
  deck still presents (FR-DIAGRAM-05, NFR-07),
- a rendered diagram paints raster cells and its Session smoke-runs,
- the M7 unit suites are green (pytest).

Run: .venv/bin/python tests/acceptance/M7_diagrams.py   (exit 0 = PASS)
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from tpres.canvas.image import RasterImage  # noqa: E402
from tpres.deck.parser import parse_text, register_diagram_language  # noqa: E402
from tpres.diagrams.cache import DiagramCache  # noqa: E402
from tpres.diagrams.plugin_api import PluginHints, RenderRequest  # noqa: E402
from tpres.diagrams.registry import DiagramRegistry, build_registry  # noqa: E402
from tpres.render.slide import RenderOptions, SlideRenderer  # noqa: E402

FAILURES: list[str] = []

BLOCKS = "█▀▄"  # half-block raster glyphs (FR-RENDER-03)


def check(condition: bool, label: str) -> None:
    status = "ok" if condition else "FAIL"
    print(f"  [{status}] {label}")
    if not condition:
        FAILURES.append(label)


class FakePlugin:
    """In-process fake plugin: a solid-color raster of the requested size."""

    def __init__(
        self,
        name: str = "fake",
        languages: tuple[str, ...] = ("fake",),
        available: bool = True,
    ) -> None:
        self.name = name
        self.fence_languages = languages
        self._available = available
        self.calls: list[RenderRequest] = []

    def available(self) -> bool:
        return self._available

    def unavailable_reason(self) -> str | None:
        return None if self._available else f"binary 'nope-{self.name}' not found"

    def render(self, request: RenderRequest) -> RasterImage | None:
        self.calls.append(request)
        if not self._available:
            return None
        return RasterImage(
            width=request.width_px,
            height=request.height_px,
            pixels=bytes((0x78, 0xC8, 0xFF, 255)) * (request.width_px * request.height_px),
        )

    def hints(self) -> PluginHints:
        return PluginHints()


def test_discovery() -> None:
    print("registry: builtins discovered with runtime detection (FR-DIAGRAM-02/04)")
    with tempfile.TemporaryDirectory(prefix="m7-acceptance-") as tmp:
        registry = build_registry(cache=DiagramCache(Path(tmp) / "cache"))
        by_name = {plugin.name: plugin for plugin in registry.plugins()}
        check(
            {"d2", "mermaid", "latex", "chemistry"} <= set(by_name),
            "the four reference plugins are discovered",
        )
        languages = registry.languages()
        check(
            {"d2", "mermaid", "latex", "math", "chem", "chemistry"} <= languages,
            "reference fence languages are registered (FR-PARSE-08 routing)",
        )
        for plugin in by_name.values():
            expected = shutil.which(getattr(plugin, "binary", "")) is not None
            if plugin.name == "latex":
                # The latex chain needs an engine *and* a rasterizer.
                expected = (
                    any(shutil.which(engine) for engine in ("tectonic", "pdflatex"))
                    and shutil.which("pdftoppm") is not None
                )
            check(
                plugin.available() == expected,
                f"{plugin.name}: availability matches runtime detection",
            )
            if not plugin.available():
                check(
                    bool(plugin.unavailable_reason()),
                    f"{plugin.name}: unavailable reason is actionable",
                )


def test_diag_cli() -> None:
    print("cli: `tpres diag diagrams` reports plugins + chain (FR-DIAGRAM-06)")
    result = subprocess.run(
        [str(REPO / ".venv" / "bin" / "tpres"), "diag", "diagrams"],
        capture_output=True,
        cwd=str(REPO),
    )
    out = result.stdout.decode()
    check(result.returncode == 0, "exit code 0")
    for plugin in ("d2", "mermaid", "latex", "chemistry"):
        check(f"  {plugin}:" in out, f"{plugin} is listed")
    check("available" in out, "availability is reported for every plugin")
    check(
        "protocol chain: iterm2 -> kitty -> sixel -> halfblock" in out,
        "the active protocol chain is reported",
    )
    check("active protocol:" in out, "the active protocol is reported")
    check("cache:" in out, "the render-cache location is reported")


def test_cache_round_trip() -> None:
    print("cache: fake in-process plugin round-trips the disk cache (FR-DIAGRAM-03)")
    with tempfile.TemporaryDirectory(prefix="m7-acceptance-") as tmp:
        cache_dir = Path(tmp) / "cache"
        first = DiagramRegistry(cache=DiagramCache(cache_dir))
        plugin = FakePlugin()
        first.register(plugin)
        result_a = first.render("a -> b", "fake", 12, 6, protocol="kitty")
        check(result_a.image is not None, "first render produces pixels")
        check(
            len(plugin.calls) == 1 and plugin.calls[0].fmt == "png",
            "the negotiated format rides the request (FR-DIAGRAM-07)",
        )
        check(
            bool(list(cache_dir.glob("*.png"))),
            "the render is stored under the cache directory",
        )
        # Acceptance criterion: a cache hit skips re-render — a second
        # registry (a fresh process) over the same cache never calls the
        # plugin again.
        second = DiagramRegistry(cache=DiagramCache(cache_dir))
        fresh = FakePlugin()
        second.register(fresh)
        result_b = second.render("a -> b", "fake", 12, 6, protocol="kitty")
        check(result_b.image is not None, "the cached render is served")
        check(fresh.calls == [], "cache hit skips re-render")
        check(
            result_b.image is not None
            and result_a.image is not None
            and result_b.image.pixels == result_a.image.pixels,
            "cached pixels are identical to the fresh render",
        )


def test_placeholders() -> None:
    print("placeholders: unknown fence + missing binary degrade gracefully (FR-DIAGRAM-05)")
    register_diagram_language("m7unknown")
    with tempfile.TemporaryDirectory(prefix="m7-acceptance-") as tmp:
        # Unknown fence: the language routes to DIAGRAM but no plugin claims it.
        registry = DiagramRegistry(cache=DiagramCache(Path(tmp) / "a"))
        registry.register(FakePlugin(name="fd2", languages=("d2",)))
        renderer = SlideRenderer(60, 20, RenderOptions(), diagrams=registry)
        deck = parse_text("```m7unknown\nx = 1\n```\n\nAFTER\n", file="m7.md")
        check(
            deck.slides[0].elements[0].kind.value == "diagram",
            "the unknown fence routes to a diagram element (FR-PARSE-08)",
        )
        grid = renderer.render(deck, deck.slides[0], 0).text_grid()
        check("m7unknown" in grid, "the placeholder names the fence language")
        check("diagram" in grid, "the placeholder is a diagram box")
        check("AFTER" in grid, "the deck still presents around the placeholder")

        # Missing binary: the placeholder names the binary.
        registry = DiagramRegistry(cache=DiagramCache(Path(tmp) / "b"))
        registry.register(FakePlugin(name="mkd2", languages=("d2",), available=False))
        renderer = SlideRenderer(60, 20, RenderOptions(), diagrams=registry)
        deck = parse_text("```d2\na -> b\n```\n\nAFTER\n", file="m7.md")
        grid = renderer.render(deck, deck.slides[0], 0).text_grid()
        check("nope-mkd2" in grid, "the placeholder names the missing binary")
        check("not found" in grid, "the reason is actionable")
        check("AFTER" in grid, "the deck still presents (NFR-07)")


def test_rendered_diagram() -> None:
    print("renderer: a rendered diagram paints raster cells (FR-DIAGRAM-01/05/07)")
    with tempfile.TemporaryDirectory(prefix="m7-acceptance-") as tmp:
        registry = DiagramRegistry(cache=DiagramCache(Path(tmp) / "cache"))
        plugin = FakePlugin(name="fd2", languages=("d2",))
        registry.register(plugin)
        renderer = SlideRenderer(60, 20, RenderOptions(), diagrams=registry)
        deck = parse_text("## Title\n\n```d2\na -> b\n```\n\nAFTER\n", file="m7.md")
        canvas = renderer.render(deck, deck.slides[0], 0)
        grid = canvas.text_grid()
        check(any(glyph in grid for glyph in BLOCKS), "diagram pixels reach the canvas")
        check("diagram:" not in grid, "no placeholder box remains")
        check(
            len(plugin.calls) == 1
            and (plugin.calls[0].width_cells, plugin.calls[0].height_cells) == (40, 10),
            "the style [diagram] size drives the render request",
        )
        rects = renderer.element_rects(deck, deck.slides[0])
        diagram_rects = [
            rect
            for element, rect in zip(deck.slides[0].elements, rects, strict=True)
            if element.kind.value == "diagram"
        ]
        check(
            bool(diagram_rects) and diagram_rects[0].w == 40 and diagram_rects[0].h == 10,
            "morph placements track the rendered diagram box (FR-ANIM-04)",
        )


def test_session_smoke() -> None:
    print("session: a diagram deck presents end-to-end (FR-NAV-01 integration)")
    from tpres.present.session import Session

    deck = parse_text(
        "---\ntitle: M7 Diagrams\n---\n\n# One\n\n```d2\na -> b\n```\n\n---\n\n## Two\n",
        file="m7.md",
    )
    session = Session(deck, width=60, height=20)
    first = session.current_canvas()
    check(first is not None and first.text_grid().strip() != "", "slide 1 renders")
    session.feed_key("n")
    second = session.current_canvas()
    check(second.text_grid().strip() != "", "slide 2 renders")
    check("Two" in second.text_grid(), "navigation lands on slide 2")


def test_unit_suites() -> None:
    print("pytest: M7 unit suites are green")
    result = subprocess.run(
        [
            str(REPO / ".venv" / "bin" / "pytest"),
            "-q",
            "-p",
            "no:cacheprovider",
            "tests/unit/test_diagram_plugin_api.py",
            "tests/unit/test_diagram_cache.py",
            "tests/unit/test_diagram_registry.py",
            "tests/unit/test_diagram_plugins.py",
            "tests/unit/test_render_diagrams.py",
            "tests/unit/test_cli_diag.py",
        ],
        capture_output=True,
        cwd=str(REPO),
    )
    tail = result.stdout.decode().strip().splitlines()[-1] if result.stdout else ""
    check(result.returncode == 0, f"M7 unit suites pass ({tail})")


def main() -> int:
    print("M7 acceptance: diagram plugins")
    test_discovery()
    test_diag_cli()
    test_cache_round_trip()
    test_placeholders()
    test_rendered_diagram()
    test_session_smoke()
    test_unit_suites()
    print()
    if FAILURES:
        print(f"M7_diagrams: FAIL ({len(FAILURES)} checks failed)")
        return 1
    print("M7_diagrams: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
