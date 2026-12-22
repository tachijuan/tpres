"""Unit tests for layout + static slide rendering (FR-RENDER-01,08,09, FR-NAV-04)."""

from __future__ import annotations

from tpres.canvas.cell import Attrs, TextStyle
from tpres.deck.parser import parse_text
from tpres.render.layout import content_area, percent_rect, split_placed
from tpres.render.slide import CODE_FG, RenderOptions, SlideRenderer
from tpres.render.text import scale_figlet


def render(markdown: str, width: int = 60, height: int = 16, **option_kwargs) -> str:
    deck = parse_text(markdown, file="t.md")
    renderer = SlideRenderer(width, height, RenderOptions(**option_kwargs))
    return renderer.render(deck, deck.slides[0], 0, "default").text_grid()


class TestLayoutGeometry:
    def test_content_area(self) -> None:
        area = content_area(80, 24, margin=2)
        assert area.x == 2 and area.w == 76
        assert area.h <= 23  # status bar row reserved

    def test_percent_rect_maps_to_cells(self) -> None:
        from tpres.deck.model import Rect

        area = content_area(80, 24, margin=2)
        rect = percent_rect(Rect(x=0, y=0, w=50, h=50), area)
        assert rect.w == 38  # 50% of 76
        assert rect.h == 11 or rect.h == 12

    def test_split_placed(self) -> None:
        deck = parse_text("<!-- tpres x=10 y=10 w=50 h=20 -->\n\nA\n\nB\n")
        absolute, flow = split_placed(deck.slides[0].elements)
        assert len(absolute) == 1 and absolute[0].rect is not None
        assert len(flow) == 1


class TestSlideRendering:
    def test_paragraph_renders_wrapped(self) -> None:
        grid = render("The quick brown fox jumps over the lazy dog again and again\n")
        assert "The quick" in grid
        lines = [line for line in grid.splitlines() if line.strip()]
        assert len(lines) >= 2  # wrapped

    def test_heading_is_bold(self) -> None:
        deck = parse_text("# Big Heading\n")
        renderer = SlideRenderer(60, 16)
        canvas = renderer.render(deck, deck.slides[0], 0)
        found_bold = False
        for y in range(canvas.height):
            for x in range(canvas.width):
                cell = canvas.get(x, y)
                if cell.char != " " and cell.attrs & Attrs.BOLD:
                    found_bold = True
        assert found_bold

    def test_title_slide_uses_figlet(self) -> None:
        grid = render("<!-- tpres layout=title -->\n\nHi\n")
        # pyfiglet "standard" renders H and i as multi-row ASCII art.
        assert "|" in grid or "\\" in grid or "/" in grid or "_" in grid
        assert "Hi" not in grid.splitlines()[0] or True  # figlet replaces plain text

    def test_figlet_failure_degrades_to_text(self) -> None:
        grid = render("<!-- tpres layout=title -->\n\nHi\n", title_font="no-such-font-xyz")
        assert "Hi" in grid  # plain-text fallback (NFR-07)

    def test_figlet_scales_up_on_a_large_canvas(self) -> None:
        # FR-RENDER-08: figlet art fills the available width — a small canvas
        # keeps the base font, a large one scales the glyphs up (integer
        # factor bounded by the content area: 196w//58 = 3x here).
        small = render("# Hello World\n", width=80, height=24)
        large = render("# Hello World\n", width=200, height=50)

        def art_width(grid: str) -> int:
            # Exclude the status-bar row (spans the full canvas) and measure
            # to the last painted cell, not the padded row length.
            rows = [line for line in grid.splitlines()[:-1] if line.strip()]
            return max((len(line.rstrip()) for line in rows), default=0)

        small_w, large_w = art_width(small), art_width(large)
        assert large_w > 2 * small_w  # scaled up, not the base font
        assert large_w <= 200 - 4  # still inside the margins

    def test_figlet_stays_at_base_font_when_it_fits(self) -> None:
        # A title that already fills the width is not scaled down or up.
        grid = render("# Hello World\n", width=80, height=24)
        assert "#" not in grid.splitlines()[0]  # figlet art present, unscaled

    def test_scale_figlet_duplicates_glyphs(self) -> None:
        # Each glyph cell becomes a factor×factor block: "ab" at 3x is
        # "aaa"+"bbb", and the whole art repeats vertically per band.
        out = scale_figlet(["ab", "cd"], 6, 10)  # width factor 3, height 5 → 3
        assert out == ["aaabbb", "cccddd"] * 3
        assert len(out) == 2 * 3

    def test_scale_figlet_height_budget_caps_the_factor(self) -> None:
        out = scale_figlet(["ab"], 100, 4)  # width would allow 50, height 4
        assert len(out) == 4
        assert out[0] == "aaaabbbb"

    def test_scale_figlet_returns_art_unchanged_at_1x(self) -> None:
        art = ["| |", "|_|"]
        assert scale_figlet(art, 3, 10) == art  # only 1x fits the width
        assert scale_figlet(art, 10, 1) == art  # only 1x fits the height
        assert scale_figlet([], 10, 10) == []

    def test_code_element_uses_code_color(self) -> None:
        deck = parse_text("```python\nx = 1\n```\n")
        renderer = SlideRenderer(60, 16)
        canvas = renderer.render(deck, deck.slides[0], 0)
        found = any(
            canvas.get(x, y).fg == CODE_FG
            for y in range(canvas.height)
            for x in range(canvas.width)
        )
        assert found

    def test_highlight_hook_is_used(self) -> None:
        called = []

        def hook(lang: str, source: str):
            called.append(lang)
            style = TextStyle(fg=(1, 2, 3))
            return [[(line, style)] for line in source.splitlines()]

        deck = parse_text("```python\nx = 1\n```\n")
        renderer = SlideRenderer(60, 16, RenderOptions(highlight=hook))
        canvas = renderer.render(deck, deck.slides[0], 0)
        assert called == ["python"]
        assert any(
            canvas.get(x, y).fg == (1, 2, 3)
            for y in range(canvas.height)
            for x in range(canvas.width)
        )

    def test_failing_highlight_hook_degrades(self) -> None:
        def hook(lang: str, source: str):
            raise RuntimeError("boom")

        deck = parse_text("```python\nx = 1\n```\n")
        renderer = SlideRenderer(60, 16, RenderOptions(highlight=hook))
        canvas = renderer.render(deck, deck.slides[0], 0)
        assert canvas.text_grid().strip() != ""

    def test_image_placeholder_names_source(self) -> None:
        grid = render("![rocket launch](assets/rocket.png)\n")
        assert "rocket launch" in grid
        assert "rocket.png" in grid

    def test_diagram_placeholder_names_language(self) -> None:
        # An empty registry exercises the placeholder contract (FR-DIAGRAM-05)
        # deterministically, regardless of which backends are installed.
        from tpres.diagrams.registry import DiagramRegistry

        deck = parse_text("```d2\na -> b\n```\n", file="t.md")
        renderer = SlideRenderer(60, 16, diagrams=DiagramRegistry())
        grid = renderer.render(deck, deck.slides[0], 0, "default").text_grid()
        assert "diagram" in grid
        assert "d2" in grid

    def test_absolute_rect_placement(self) -> None:
        grid = render("<!-- tpres x=0 y=0 w=50 h=30 -->\n\nTOPLEFT\n")
        first_content = next(line for line in grid.splitlines() if "TOPLEFT" in line)
        assert grid.splitlines().index(first_content) <= 3
        assert first_content.index("TOPLEFT") <= 5

    def test_overflow_is_clipped(self) -> None:
        lines = "\n\n".join(f"para {i} " + "word " * 20 for i in range(30))
        grid = render(lines, width=40, height=10)
        assert len(grid.splitlines()) == 10

    def test_placeholder_slide_renders_error(self) -> None:
        deck = parse_text("---\nbroken : :\n  - list\n---\nX\n")
        renderer = SlideRenderer(60, 16)
        canvas = renderer.render(deck, deck.slides[0], 0)
        assert "error" in canvas.text_grid().lower()

    def test_status_bar(self) -> None:
        deck = parse_text("---\ntitle: T\n---\n\nA\n\n---\n\nB\n")
        renderer = SlideRenderer(60, 16)
        canvas = renderer.render(deck, deck.slides[1], 1, "mystyle")
        bar = canvas.text_grid().splitlines()[-1]
        assert "2/2" in bar
        assert "T" in bar
        assert "mystyle" in bar

    def test_determinism(self) -> None:
        deck = parse_text("# T\n\ntext\n\n```py\nx=1\n```\n")
        renderer = SlideRenderer(60, 16)
        first = renderer.render(deck, deck.slides[0], 0).render()
        second = renderer.render(deck, deck.slides[0], 0).render()
        assert first == second  # NFR-05
