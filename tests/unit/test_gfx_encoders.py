"""Payload-framing unit tests per protocol encoder (FR-RENDER-03).

No real terminal needed: each encoder's output is verified structurally
(start/end markers, chunking, base64 round-trips) and — for sixel — decoded
back to pixels by a small independent parser. tmux passthrough wrapping
(FR-RENDER-04, NFR-04) is verified to be self-consistent.
"""

from __future__ import annotations

import base64

import pytest

from tpres.canvas.canvas import Canvas
from tpres.canvas.image import RasterImage
from tpres.gfx import iterm2, kitty, sixel
from tpres.gfx.protocol import FrameEncoder, Renderer, get_protocol, passthrough


def gradient(width: int = 8, height: int = 6) -> RasterImage:
    pixels = bytearray()
    for y in range(height):
        for x in range(width):
            pixels += bytes([(x * 32) % 256, (y * 40) % 256, 128, 255])
    return RasterImage(width=width, height=height, pixels=bytes(pixels))


class TestIterm2Encoder:
    def test_frame_is_osc1337_bel_terminated(self) -> None:
        payload = iterm2.encode(gradient(), 4, 3)
        assert payload.startswith(b"\x1b]1337;File=")  # OSC, not CSI (iTerm2 docs)
        assert payload.endswith(b"\x07")
        assert b"\x1b\\" not in payload  # BEL-terminated: tmux-safe

    def test_base64_roundtrip(self) -> None:
        img = gradient()
        payload = iterm2.encode(img, 4, 3).decode("ascii")
        body = payload[len("\x1b]1337;File=") :]
        assert body.endswith("\x07")
        meta, _, encoded = body[:-1].rpartition(":")  # colon separates args from data
        raw = base64.b64decode(encoded)
        # iTerm2 decodes image *files*, not raw RGBA (field failure).
        assert raw.startswith(b"\x89PNG")
        from io import BytesIO

        from PIL import Image as PILImage

        decoded = PILImage.open(BytesIO(raw)).convert("RGBA")
        assert decoded.tobytes() == img.pixels
        assert "preserveAspectRatio=0" in meta  # tpres owns sizing (FR-RENDER-05)
        assert "inline=1" in meta and "quiet=1" in meta
        assert f"size={len(raw)};" in meta  # size= is the encoded file length

    def test_dimensions_are_cell_units(self) -> None:
        # iTerm2 reads bare width=/height= as character cells (its default
        # unit) — the encoder must emit cell counts, not pixels.
        payload = iterm2.encode(gradient(), 5, 2).decode("ascii")
        assert "width=5;height=2;" in payload

    def test_name_is_sanitized(self) -> None:
        payload = iterm2.encode(gradient(), 1, 1, name="a=b;c:d e").decode("ascii")
        assert "name=a_b_c_d_e:" in payload  # trailing colon = data separator


class TestKittyEncoder:
    def test_frame_is_apc_st_terminated(self) -> None:
        payload = kitty.encode(gradient(), 4, 3)
        assert payload.startswith(b"\x1b_Ga=T,f=100,q=2,")
        assert payload.endswith(b"\x1b\\")

    def test_control_keys(self) -> None:
        payload = kitty.encode(gradient(), 7, 4).decode("utf-8")
        first = payload.split("\x1b\\")[0]
        control = first[len("\x1b_G") :].split(";")[0]
        assert "a=T" in control  # transmit + display at cursor
        assert "f=100" in control  # raw RGBA (FR-RENDER-02)
        assert "q=2" in control  # quiet
        assert "w=7" in control and "h=4" in control

    def test_chunking_and_roundtrip(self) -> None:
        img = gradient(64, 64)  # 16 KiB RGBA → multiple 4096-char chunks
        payload = kitty.encode(img, 8, 8)
        frames = payload.decode("utf-8").split("\x1b\\")[:-1]
        assert len(frames) > 1
        decoded = bytearray()
        for index, frame in enumerate(frames):
            assert frame.startswith("\x1b_G")
            control, _, chunk = frame[len("\x1b_G") :].partition(";")
            if index == 0:
                assert control.startswith("a=T")
            else:
                assert "m=1" in control  # more-chunks marker
            assert len(chunk) <= 4096
            decoded += base64.b64decode(chunk)
        assert bytes(decoded) == img.pixels

    def test_single_chunk_has_no_more_marker(self) -> None:
        payload = kitty.encode(gradient(2, 1), 1, 1).decode("utf-8")
        assert "m=1" not in payload


class TestSixelEncoder:
    def test_frame_is_dcs_st(self) -> None:
        payload = sixel.encode(gradient())
        assert payload.startswith(b'\x1bPq\x1b"q')
        assert payload.endswith(b"\x1b\\")

    def test_color_registers_and_rows(self) -> None:
        img = RasterImage(width=4, height=2, pixels=bytes([255, 0, 0, 255] * 8))
        payload = sixel.encode(img).decode("latin-1")
        assert "#0;2;255;0;0" in payload  # truecolor register (FR-RENDER-02)
        body = payload[6:-2]
        # One row of 4 red pixels: a single run of 4 → chr(67) = 'C'.
        assert "#0;C$" in body

    def test_sixel_roundtrip(self) -> None:
        """Decode the emitted sixel back to pixels with an independent parser."""
        img = gradient(12, 8)
        decoded = _decode_sixel(sixel.encode(img))
        assert decoded is not None
        width, height, pixels = decoded
        assert (width, height) == (12, 8)
        # Compare a sample of pixels within quantization tolerance.
        for x in (0, 5, 11):
            for y in (0, 3, 7):
                offset = (y * 12 + x) * 4
                expected = img.pixels[offset : offset + 3]
                actual = pixels[(y * width + x) * 3 : (y * width + x) * 3 + 3]
                assert all(abs(a - b) <= 2 for a, b in zip(expected, actual, strict=True))

    def test_quantization_caps_palette(self) -> None:
        # 300 random-ish colors exceed the 256-register limit; the encoder
        # must quantize to the deterministic color cube instead of failing.
        pixels = bytearray()
        for i in range(40):
            for j in range(10):
                pixels += bytes([(i * 6) % 256, (j * 25) % 256, (i * j) % 256, 255])
        img = RasterImage(width=40, height=10, pixels=bytes(pixels))
        payload = sixel.encode(img)
        registers = payload.count(b";2;")
        assert registers <= 256


def _decode_sixel(payload: bytes) -> tuple[int, int, bytearray] | None:
    """Minimal independent sixel decoder for the framing tests.

    Parses ``#n;2;R;G;B`` register definitions and ``#n;<runs>`` data rows
    (``$`` = row advance), then reassembles an RGB buffer.
    """
    assert payload.startswith(b'\x1bPq\x1b"q')
    assert payload.endswith(b"\x1b\\")
    body = payload[6:-2]
    palette: dict[int, tuple[int, int, int]] = {}
    rows: list[dict[int, int]] = []
    row: dict[int, int] = {}
    x = 0
    i = 0
    n = len(body)
    while i < n:
        marker = body[i : i + 1]
        if marker == b"$":
            rows.append(row)
            row = {}
            x = 0
            i += 1
            continue
        if marker == b"#":
            j = i + 1
            while j < n and body[j : j + 1] not in (b"#", b"$"):
                j += 1
            head, _, data = body[i + 1 : j].partition(b";")
            index = int(head)
            if data.startswith(b"2;"):
                r, g, b = data[2:].split(b";")
                palette[index] = (int(r), int(g), int(b))
            else:
                for byte in data:  # sixel runs: chr(63 + count)
                    for _ in range(byte - 63):
                        row[x] = index
                        x += 1
            i = j
            continue
        i += 1
    if row:  # a trailing partial row not terminated by $
        rows.append(row)
    if not rows:
        return None
    width = max((max(r, default=-1) + 1) for r in rows)
    pixels = bytearray()
    for row in rows:
        for x in range(width):
            pixels += bytes(palette.get(row.get(x, -1), (0, 0, 0)))
    return width, len(rows), pixels


class TestPassthrough:
    def test_no_tmux_is_identity(self) -> None:
        payload = b"\x1b_Gabc\x1b\\"
        assert passthrough(payload, tmux=False) is payload

    def test_tmux_wrap_shape(self) -> None:
        wrapped = passthrough(b"\x1b_Payload\x1b\\", tmux=True)
        assert wrapped.startswith(b"\x1bPtmux;")
        assert wrapped.endswith(b"\x1b\\")
        # Exactly one ST in the wrapper: the inner one was stripped.
        assert wrapped.count(b"\x1b\\") == 1

    def test_tmux_wrap_recovers_payload(self) -> None:
        payload = b'\x1bPq\x1b"q#0;2;1;2;3$\x1b\\'
        wrapped = passthrough(payload, tmux=True)
        inner = wrapped[len(b"\x1bPtmux;") : -len(b"\x1b\\")]
        assert inner + b"\x1b\\" == payload  # tmux forwards inner + its ST

    def test_bel_payloads_wrap_cleanly(self) -> None:
        wrapped = passthrough(iterm2.encode(gradient(), 1, 1), tmux=True)
        assert wrapped.startswith(b"\x1bPtmux;")
        assert wrapped.count(b"\x1b\\") == 1


class TestProtocolRegistry:
    @pytest.mark.parametrize("name", ["iterm2", "kitty", "sixel"])
    def test_registry_returns_encoders(self, name: str) -> None:
        protocol = get_protocol(name)
        assert protocol is not None and protocol.name == name


class TestRendererPayloadPolicy:
    """FR-RENDER-06: emit each payload once; idle frames stay silent.

    Regression for the v0.1.0 iTerm2 field bug: the idle run loop redraws at
    ~20 Hz and every frame re-emitted the image payload — a continuous bell
    plus a garbage stream on any slide carrying an image.
    """

    def _scene(self, img: RasterImage, x: int = 3) -> Canvas:
        canvas = Canvas(20, 6)
        canvas.blit_text("a", 0, 0)
        canvas.blit_image(img, x, 2, 4, 2)
        return canvas

    def _renderer(self) -> Renderer:
        return Renderer(FrameEncoder(protocol=get_protocol("iterm2")))

    def test_frame0_emits_payload_once(self) -> None:
        out = self._renderer().draw(self._scene(gradient()), None)
        assert out.count(b"\x1b]1337;File=") == 1

    def test_idle_frames_reemit_nothing(self) -> None:
        renderer = self._renderer()
        canvas = self._scene(gradient())
        renderer.draw(canvas, None)
        assert renderer.draw(canvas.copy(), canvas) == b""

    def test_changed_image_reemits_payload(self) -> None:
        renderer = self._renderer()
        before = self._scene(gradient(8, 6))
        after = self._scene(gradient(6, 4))
        renderer.draw(before, None)
        out = renderer.draw(after, before)
        assert out.count(b"\x1b]1337;File=") == 1

    def test_moved_image_reemits_payload(self) -> None:
        renderer = self._renderer()
        img = gradient()
        before = self._scene(img, x=3)
        after = self._scene(img, x=9)
        renderer.draw(before, None)
        out = renderer.draw(after, before)
        assert out.count(b"\x1b]1337;File=") == 1

    def test_halfblock_has_no_payload_protocol(self) -> None:
        assert get_protocol("halfblock") is None

    def test_frame_encoder_halfblock_encodes_nothing(self) -> None:
        encoder = FrameEncoder(protocol=None, tmux=True)
        assert encoder.encode_image(gradient(), 2, 2, (0, 0, 0)) == b""


class TestRendererRepaintPolicy:
    """FR-RENDER-06: full repaint at frame 0 and after image payloads."""

    def _encoder(self, name: str = "kitty") -> FrameEncoder:
        return FrameEncoder(protocol=get_protocol(name), tmux=False)

    def test_frame_zero_is_full(self) -> None:
        from tpres.canvas.canvas import Canvas

        renderer = Renderer(encoder=FrameEncoder(protocol=None))
        canvas = Canvas(4, 2)
        out = renderer.draw(canvas, None)
        assert out == canvas.render()

    def test_image_payload_forces_full_repaint(self) -> None:
        from tpres.canvas.canvas import Canvas

        renderer = Renderer(encoder=self._encoder())
        canvas = Canvas(8, 4)
        canvas.blit_image(gradient(4, 2), 1, 1, 4, 2)
        prev = canvas.copy()
        prev._images = []
        delta = renderer.draw(canvas, prev)
        assert delta == canvas.render(self._encoder())  # not an incremental diff
        assert b"\x1b_G" in delta

    def test_image_to_no_image_full_repaint_with_erase(self) -> None:
        """Regression (field report, v0.1.5 slide 6): moving from an image
        slide to a text-only slide must full-repaint WITH a screen erase —
        inline images persist in the terminal across cell writes, so a
        diff-only frame leaves the stale image burned in. The old
        repaint condition required the NEW canvas to carry payloads, so
        image→none fell through to diff."""
        from tpres.canvas.canvas import Canvas

        renderer = Renderer(encoder=self._encoder("iterm2"))
        with_image = Canvas(20, 6)
        with_image.blit_image(gradient(4, 2), 2, 2, 4, 2)
        text_only = Canvas(20, 6)
        text_only.blit_text("hello", 1, 1)

        renderer.draw(with_image, None)  # frame 0: image on screen
        out = renderer.draw(text_only, with_image)
        assert out.startswith(b"\x1b[2J")  # screen erased: stale image gone
        assert out == text_only.render(self._encoder("iterm2"))  # full repaint

    def test_no_image_to_no_image_stays_incremental(self) -> None:
        # equal (empty) fingerprints must NOT force repaints every frame.
        from tpres.canvas.canvas import Canvas

        renderer = Renderer(encoder=self._encoder("iterm2"))
        a = Canvas(20, 6)
        a.blit_text("x", 0, 0)
        b = a.copy()
        b.blit_text("y", 5, 5)
        renderer.draw(a, None)
        out = renderer.draw(b, a)
        assert not out.startswith(b"\x1b[2J")  # incremental diff, no erase
        assert b"\x1b[6;6H" in out  # the changed cell is written

    def test_mid_morph_frames_diff_incrementally(self) -> None:
        # without_image_payloads() drops references so diffs stay minimal.
        from tpres.canvas.canvas import Canvas

        canvas = Canvas(8, 4)
        canvas.blit_image(gradient(4, 2), 1, 1, 4, 2)
        stripped = canvas.without_image_payloads()
        assert stripped.image_payloads() is False
        other = stripped.copy()
        assert stripped.diff(other, self._encoder()) == b""
