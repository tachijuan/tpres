"""Protocol abstraction, tmux passthrough, and the frame Renderer.

This module owns the pieces ARCH §3 assigns to the ``Renderer``:

- :class:`FrameEncoder` bundles a protocol encoder with the tmux flag and
  knows how to wrap payloads in tmux passthrough (FR-RENDER-04, NFR-04),
- :class:`Renderer` decides per frame whether to emit a full repaint or a
  minimal diff — full repaint at frame 0 *and* whenever the image payload
  set changes (a freshly emitted payload needs a resynced screen); an
  unchanged payload persists in the terminal, so later frames diff
  incrementally instead of re-emitting it every frame (FR-RENDER-06).

tmux passthrough: when ``$TMUX`` is set, a payload must be wrapped in
``ESC P tmux ; ... ESC \\`` (DCS). tmux terminates its DCS at the first ST
(``ESC \\``), so any trailing ST already inside the payload is stripped —
tmux appends its own, leaving the outer terminal with exactly one well-formed
terminator per payload.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from tpres.canvas.canvas import Canvas
from tpres.canvas.cell import RGB
from tpres.canvas.image import RasterImage

ST = "\x1b\\"
TMUX_DCS_OPEN = "\x1bPtmux;"
TMUX_DCS_CLOSE = ST


class ImageProtocol(Protocol):
    """A graphics protocol encoder (FR-RENDER-03)."""

    name: str

    def encode(self, img: RasterImage, w_cells: int, h_cells: int, base: RGB) -> bytes: ...


@dataclass(frozen=True)
class _Iterm2Protocol:
    name: str = "iterm2"

    def encode(self, img: RasterImage, w_cells: int, h_cells: int, base: RGB) -> bytes:
        from tpres.gfx import iterm2

        return iterm2.encode(img, w_cells, h_cells)


@dataclass(frozen=True)
class _KittyProtocol:
    name: str = "kitty"

    def encode(self, img: RasterImage, w_cells: int, h_cells: int, base: RGB) -> bytes:
        from tpres.gfx import kitty

        return kitty.encode(img, w_cells, h_cells)


@dataclass(frozen=True)
class _SixelProtocol:
    name: str = "sixel"

    def encode(self, img: RasterImage, w_cells: int, h_cells: int, base: RGB) -> bytes:
        from tpres.gfx import sixel

        return sixel.encode(img, base=base)


_PROTOCOLS: dict[str, ImageProtocol] = {
    "iterm2": _Iterm2Protocol(),
    "kitty": _KittyProtocol(),
    "sixel": _SixelProtocol(),
}


def get_protocol(name: str) -> ImageProtocol | None:
    """The encoder for *name*; ``None`` for ``halfblock`` (cells, no payload)."""
    return _PROTOCOLS.get(name)


def passthrough(payload: bytes, tmux: bool) -> bytes:
    """Wrap *payload* in tmux passthrough when *tmux* (FR-RENDER-04, NFR-04).

    A payload's own trailing ST is stripped so the wrapper's ST is the only
    terminator the outer terminal sees (module docstring).
    """
    if not tmux:
        return payload
    body = payload
    st = ST.encode("ascii")
    if body.endswith(st):
        body = body[: -len(st)]
    return TMUX_DCS_OPEN.encode("ascii") + body + TMUX_DCS_CLOSE.encode("ascii")


@dataclass(frozen=True)
class FrameEncoder:
    """Protocol + tmux knowledge for serializing frames with image payloads."""

    protocol: ImageProtocol | None  # None = half-block (pure cells)
    tmux: bool = False

    def encode_image(self, img: RasterImage, w_cells: int, h_cells: int, base: RGB) -> bytes:
        """Encoded (and tmux-wrapped) payload for one image, or ``b""``."""
        if self.protocol is None:
            return b""
        return passthrough(self.protocol.encode(img, w_cells, h_cells, base), self.tmux)


@dataclass
class Renderer:
    """Frame serializer: full repaint vs minimal diff (FR-RENDER-06, ARCH §3).

    ``draw`` returns the bytes to write for one frame:

    - frame 0 (``prev is None``) → full repaint,
    - frames whose image payload set differs from *prev* in ANY way — new,
      changed, **or removed** — → full repaint. The comparison is on the
      fingerprint itself: moving image→no-image changes it (one entry vs
      none), and requiring the new canvas to carry payloads (the old
      condition) let stale inline images survive a slide change to a
      text-only slide (field report, v0.1.5 slide 6).
    - otherwise → minimal diff; an unchanged payload persists in the
      terminal and is not re-emitted (FR-RENDER-06).

    Full repaints start with a screen erase (:meth:`Canvas.render`), so
    terminal-resident inline images from the previous payload set do not
    persist under the new frame.
    """

    encoder: FrameEncoder

    def draw(self, canvas: Canvas, prev: Canvas | None) -> bytes:
        if prev is None:
            return canvas.render(self.encoder)
        if (
            self.encoder.protocol is not None
            and canvas.payload_fingerprint() != prev.payload_fingerprint()
        ):
            return canvas.render(self.encoder)
        return canvas.diff(prev, self.encoder)
