"""Kitty graphics protocol encoder (FR-RENDER-03).

Emits the APC-based kitty graphics protocol::

    ESC _ G <action>=T,f=100,q=2 ; <base64 chunk> ESC \\

The RGBA payload is transmitted in ≤4096-byte base64 chunks; continuation
chunks carry ``m=1`` (more). ``a=T`` transmits and displays at the cursor —
the canvas serializer positions the cursor before each payload, so tpres owns
placement (FR-RENDER-05). ``q=2`` silences per-image acks (clean recordings,
FR-RECORD-01).
"""

from __future__ import annotations

import base64

from tpres.canvas.image import RasterImage

APC_START = "\x1b_G"
ST = "\x1b\\"
_MAX_CHUNK = 4096  # kitty's documented safe APC payload size


def encode(img: RasterImage, w_cells: int, h_cells: int) -> bytes:
    """Encode *img* as a kitty graphics transmission at the cursor.

    *w_cells*×*h_cells* is the destination cell rect; ``f=100`` sends raw RGBA
    so the terminal does no color conversion (FR-RENDER-02 truecolor).
    """
    data = base64.b64encode(img.pixels).decode("ascii")
    control = f"a=T,f=100,q=2,w={w_cells},h={h_cells}"
    chunks = [data[i : i + _MAX_CHUNK] for i in range(0, len(data), _MAX_CHUNK)] or [""]
    out = bytearray()
    for index, chunk in enumerate(chunks):
        if index == 0:
            header = control
        else:
            header = "m=1"
        out += (APC_START + header + ";" + chunk + ST).encode("utf-8")
    return bytes(out)
