"""iTerm2 inline image protocol encoder (FR-RENDER-03).

Emits the OSC 1337 inline-image sequence::

    ESC [ 1337 ; File = <key>=<value> ; ... ; <base64 payload> BEL

The payload is base64 of the RGBA pixel buffer. BEL (not ST) terminates the
sequence, which keeps the payload unambiguous inside tmux passthrough
wrapping (NFR-04). ``preserveAspectRatio=0`` because tpres owns sizing
(FR-RENDER-05): the encoder receives pixels already scaled to the cell rect.
"""

from __future__ import annotations

import base64

from tpres.canvas.image import CELL_H_PX, CELL_W_PX, RasterImage

OSC = "\x1b[1337;File="
BEL = "\x07"


def encode(img: RasterImage, w_cells: int, h_cells: int, name: str = "image") -> bytes:
    """Encode *img* as an iTerm2 inline image occupying *w_cells*×*h_cells*.

    Width/height are given in pixels (iTerm2 scales the payload to the cell
    grid); ``inline=1`` keeps the image in scrollback, ``quiet=1`` suppresses
    the response so recordings stay clean (FR-RECORD-01).
    """
    payload = base64.b64encode(img.pixels).decode("ascii")
    width_px = w_cells * CELL_W_PX
    height_px = h_cells * CELL_H_PX
    safe_name = name.replace("=", "_").replace(";", "_").replace(":", "_") or "image"
    header = (
        f"{OSC}inline=1;quiet=1;preserveAspectRatio=0;"
        f"width={width_px};height={height_px};size={len(img.pixels)};"
        f"name={safe_name};"
    )
    return (header + payload + BEL).encode("utf-8")
