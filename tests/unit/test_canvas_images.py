"""Unit tests for canvas image payloads and truecolor degradation
(FR-RENDER-02, FR-RENDER-03, FR-RENDER-06)."""

from __future__ import annotations

from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import TextStyle
from tpres.canvas.image import RasterImage
from tpres.gfx.protocol import FrameEncoder, get_protocol


def img(width: int = 4, height: int = 2) -> RasterImage:
    return RasterImage(
        width=width,
        height=height,
        pixels=bytes([10, 20, 30, 255] * (width * height)),
    )


class TestBlitImage:
    def test_stores_reference(self) -> None:
        canvas = Canvas(10, 5)
        assert not canvas.image_payloads()
        canvas.blit_image(img(), 1, 1, 4, 2)
        assert canvas.image_payloads()

    def test_copy_preserves_references(self) -> None:
        canvas = Canvas(10, 5)
        canvas.blit_image(img(), 1, 1, 4, 2)
        clone = canvas.copy()
        assert clone.image_payloads()
        assert clone.render() == canvas.render()

    def test_without_image_payloads_keeps_cells(self) -> None:
        canvas = Canvas(10, 5)
        canvas.blit_text("hi", 0, 0)
        canvas.blit_image(img(), 1, 1, 4, 2)
        stripped = canvas.without_image_payloads()
        assert not stripped.image_payloads()
        assert stripped.text_grid() == canvas.text_grid()


class TestPayloadSerialization:
    def test_no_encoder_means_cells_only(self) -> None:
        canvas = Canvas(20, 6)
        canvas.blit_image(img(), 2, 2, 4, 2)
        out = canvas.render()  # half-block default: no protocol bytes
        assert b"\x1b_G" not in out
        assert b"\x1b]1337" not in out
        assert out.startswith(b"\x1bPq") is False

    def test_kitty_payload_emitted_at_rect(self) -> None:
        encoder = FrameEncoder(protocol=get_protocol("kitty"))
        canvas = Canvas(20, 6)
        canvas.blit_image(img(), 3, 2, 4, 2)
        out = canvas.render(encoder).decode("utf-8", errors="replace")
        assert "\x1b_Ga=T,f=100,q=2,w=4,h=2;" in out
        # Cursor positioned at the blit rect (1-based) before the payload.
        assert "\x1b[3;4H" in out

    def test_iterm2_payload(self) -> None:
        encoder = FrameEncoder(protocol=get_protocol("iterm2"))
        canvas = Canvas(20, 6)
        canvas.blit_image(img(), 1, 1, 4, 2)
        out = canvas.render(encoder)
        assert b"\x1b]1337;File=" in out

    def test_payloads_emitted_after_all_cell_writes(self) -> None:
        """Regression (field test matrix, v0.1.4): iTerm2 clips an inline
        image when cell content is written over its lines afterwards, so
        payloads must ride AFTER the full row stream — never inline."""
        encoder = FrameEncoder(protocol=get_protocol("iterm2"))
        canvas = Canvas(20, 6)
        canvas.blit_image(img(), 1, 1, 4, 2)
        out = canvas.render(encoder)
        osc = out.index(b"\x1b]1337;File=")
        # The last row (y=5) is positioned after every cell write; the
        # payload must come after it.
        last_row_move = out.rindex(b"\x1b[6;1H")
        assert osc > last_row_move
        assert out.endswith(b"\x07")  # payload terminates the frame

    def test_diff_payload_after_cell_writes(self) -> None:
        encoder = FrameEncoder(protocol=get_protocol("iterm2"))
        canvas = Canvas(20, 6)
        canvas.blit_text("a", 0, 0)
        prev = canvas.copy()
        canvas.blit_text("b", 10, 4)  # a real cell change to diff against
        canvas.blit_image(img(), 5, 2, 4, 2)
        delta = canvas.diff(prev, encoder)
        osc = delta.index(b"\x1b]1337;File=")
        # The changed cell (row 4, col 10 → 1-based 5;11) precedes payload.
        cell_move = delta.index(b"\x1b[5;11H")
        assert osc > cell_move
        assert delta.endswith(b"\x07")

    def test_sixel_payload_wrapped_under_tmux(self) -> None:
        encoder = FrameEncoder(protocol=get_protocol("sixel"), tmux=True)
        canvas = Canvas(20, 6)
        canvas.blit_image(img(), 1, 1, 4, 2)
        out = canvas.render(encoder)
        assert b"\x1bPtmux;" in out
        assert out.count(b"\x1b\\") == 1  # exactly one ST (passthrough)

    def test_multiple_images_sorted_by_position(self) -> None:
        encoder = FrameEncoder(protocol=get_protocol("kitty"))
        canvas = Canvas(40, 8)
        canvas.blit_image(img(), 20, 3, 4, 2)
        canvas.blit_image(img(), 2, 1, 4, 2)
        out = canvas.render(encoder).decode("utf-8", errors="replace")
        first = out.index("\x1b[2;3H")  # (y=1, x=2) blit
        second = out.index("\x1b[4;21H")  # (y=3, x=20) blit
        assert first < second


class TestRepaintPolicy:
    """FR-RENDER-06: payloads ride new/changed images; diffs stay incremental."""

    def test_diff_emits_payload_for_new_blit(self) -> None:
        encoder = FrameEncoder(protocol=get_protocol("kitty"))
        canvas = Canvas(20, 6)
        canvas.blit_text("a", 0, 0)
        prev = canvas.copy()
        canvas.blit_image(img(), 5, 2, 4, 2)
        delta = canvas.diff(prev, encoder)
        assert delta != canvas.render(encoder)  # incremental, not a repaint
        assert delta.count(b"\x1b_Ga=T") == 1  # the new payload rides the diff

    def test_diff_with_unchanged_payload_is_silent(self) -> None:
        encoder = FrameEncoder(protocol=get_protocol("kitty"))
        canvas = Canvas(20, 6)
        canvas.blit_image(img(), 5, 2, 4, 2)
        assert canvas.diff(canvas.copy(), encoder) == b""

    def test_diff_reemits_only_changed_image(self) -> None:
        encoder = FrameEncoder(protocol=get_protocol("kitty"))
        canvas = Canvas(20, 6)
        canvas.blit_image(img(), 5, 2, 4, 2)
        prev = canvas.copy()
        changed = RasterImage(width=4, height=2, pixels=bytes([200, 100, 50, 255] * 8))
        canvas.blit_image(changed, 5, 2, 4, 2)
        delta = canvas.diff(prev, encoder)
        assert delta.count(b"\x1b_Ga=T") == 1  # only the changed image re-emits

    def test_diff_without_images_stays_incremental(self) -> None:
        encoder = FrameEncoder(protocol=get_protocol("kitty"))
        canvas = Canvas(20, 6)
        prev = canvas.copy()
        canvas.blit_text("a", 0, 0)
        delta = canvas.diff(prev, encoder)
        assert delta != canvas.render(encoder)
        assert b"\x1b_G" not in delta


class TestTruecolorDegrade:
    def test_256color_sgr_encoding(self) -> None:
        canvas = Canvas(10, 2, truecolor=False)
        canvas.blit_text("x", 0, 0, TextStyle(fg=(255, 128, 0)))
        out = canvas.render()
        assert b"38;2;255;128;0" not in out  # not truecolor
        assert b"38;5;" in out  # 256-color approximation

    def test_truecolor_default(self) -> None:
        canvas = Canvas(10, 2)
        canvas.blit_text("x", 0, 0, TextStyle(fg=(255, 128, 0)))
        assert b"38;2;255;128;0" in canvas.render()
