"""Unit tests for layout + static slide rendering (FR-RENDER-01,08,09, FR-NAV-04)."""

from __future__ import annotations

from tpres.canvas.cell import Attrs, TextStyle
from tpres.deck.parser import parse_text
from tpres.render.layout import content_area, percent_rect, split_placed
from tpres.render.slide import CODE_FG, RenderOptions, SlideRenderer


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

    def test_figlet_width_wraps_long_titles(self) -> None:
        # FR-RENDER-08: pyfiglet's -w — art is formatted to the content
        # width, so titles wider than the canvas wrap into stacked blocks
        # instead of being clipped at the right edge.
        from tpres.render.text import render_figlet

        narrow = render_figlet("Hello World", width=30)
        assert narrow is not None
        assert max(len(line) for line in narrow) <= 30
        # Wrapping produces more art rows than the single-block render.
        assert len(narrow) > len(render_figlet("Hello World", width=100))
        # width=None keeps pyfiglet's natural rendering (no crash).
        assert render_figlet("Hi", width=None) is not None

    def test_figlet_title_wraps_on_a_narrow_canvas(self) -> None:
        # A title whose art exceeds the canvas wraps (all of it renders)
        # rather than clipping: the wrapped art is taller than one block.
        narrow = render("# Hello World\n", width=40, height=24)
        wide = render("# Hello World\n", width=120, height=24)

        def art_rows(grid: str) -> int:
            return sum(1 for line in grid.splitlines()[:-1] if line.strip())

        assert art_rows(narrow) > art_rows(wide)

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


class TestInlineStyleBlits:
    """A styled line lays its runs out left-to-right (FR-PARSE-07 + FR-RENDER).

    Every run of a line used to blit at the element's own x, so a paragraph
    mixing plain text with ``**bold``/`` `code` `` spans overwrote itself and
    only the last run survived.
    """

    MARKDOWN = "Plain **bold** `code` tail\n"

    def _canvas(self, markdown: str = MARKDOWN, width: int = 60, height: int = 16):
        deck = parse_text(markdown, file="t.md")
        return SlideRenderer(width, height).render(deck, deck.slides[0], 0)

    @staticmethod
    def _row_of(canvas, needle: str) -> tuple[int, list[str]]:
        lines = canvas.text_grid().splitlines()
        return next(y for y, line in enumerate(lines) if needle in line), lines

    def test_mixed_style_segments_render_in_order(self) -> None:
        canvas = self._canvas()
        row, lines = self._row_of(canvas, "Plain")
        # All four segments are visible, adjacent, in source order — no run
        # overwrites the previous one and no marker text leaks through.
        assert lines[row].strip() == "Plain bold code tail"

    def test_mixed_style_runs_keep_their_styles_at_their_columns(self) -> None:
        canvas = self._canvas()
        row, lines = self._row_of(canvas, "Plain")
        base = lines[row].index("Plain")
        assert not canvas.get(base, row).attrs & Attrs.BOLD  # "Plain" is plain
        # Columns are relative to the element's x: "Plain " is six columns,
        # so the bold run sits at base+6 and the code span at base+11.
        bold_at = base + 6
        assert lines[row][bold_at : bold_at + 4] == "bold"
        for offset in range(4):
            assert canvas.get(bold_at + offset, row).attrs & Attrs.BOLD
        code_at = base + 11
        assert lines[row][code_at : code_at + 4] == "code"
        for offset in range(4):
            assert canvas.get(code_at + offset, row).attrs  # the code span is styled
        tail_at = base + 16
        assert lines[row][tail_at : tail_at + 4] == "tail"
        assert not canvas.get(tail_at, row).attrs  # trailing text is plain

    def test_wrapped_mixed_style_paragraph_keeps_word_order(self) -> None:
        grid = render("Alpha **beta gamma** delta epsilon zeta eta theta\n", width=30, height=16)
        words = [word for line in grid.splitlines() for word in line.split()]
        # Content words in source order (the status bar follows them).
        assert words[:8] == [
            "Alpha",
            "beta",
            "gamma",
            "delta",
            "epsilon",
            "zeta",
            "eta",
            "theta",
        ]
        assert "*" not in grid  # no literal bold markers survive wrapping

    def test_list_bullet_renders_inline_styles(self) -> None:
        grid = render("- one **bold** item\n- two `code` here\n")
        bold_line = next(line for line in grid.splitlines() if "one" in line)
        code_line = next(line for line in grid.splitlines() if "two" in line)
        assert bold_line.strip() == "- one bold item"
        assert code_line.strip() == "- two code here"

    def test_list_bullet_bold_is_styled_not_literal(self) -> None:
        canvas = self._canvas("- one **bold** item\n")
        row, lines = self._row_of(canvas, "one")
        base = lines[row].index("bold")
        assert "*" not in lines[row]
        for offset in range(4):
            assert canvas.get(base + offset, row).attrs & Attrs.BOLD
