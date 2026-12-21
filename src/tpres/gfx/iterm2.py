"""iTerm2 inline image protocol encoder (FR-RENDER-03).

Emits the OSC 1337 inline-image sequence per the iTerm2 image docs::

    ESC ] 1337 ; File = <key>=<value> ; ... ; name=<n> : <base64 PNG> BEL

The base64 payload is an encoded **PNG file**: iTerm2 decodes image file
contents, not raw pixels — sending raw RGBA made iTerm2 reject the image and
leave only the half-block underlay visible (field failure). A colon separates
the argument list from the payload; BEL (not ST) terminates the sequence,
which keeps the payload unambiguous inside tmux passthrough wrapping (NFR-04).
``width``/``height`` are bare cell counts — the iTerm2 *default unit* is
character cells, not pixels — because tpres owns sizing (FR-RENDER-05).
``preserveAspectRatio=0`` for the same reason.
"""

from __future__ import annotations

import base64
from io import BytesIO

from PIL import Image

from tpres.canvas.image import RasterImage

OSC = "\x1b]1337;File="
BEL = "\x07"


def encode(img: RasterImage, w_cells: int, h_cells: int, name: str = "image") -> bytes:
    """Encode *img* as an iTerm2 inline image occupying *w_cells*×*h_cells*.

    Width/height are bare cell counts (the iTerm2 default unit); the payload
    is base64 of a PNG encoding of the RGBA pixels. ``inline=1`` keeps the
    image in scrollback, ``quiet=1`` suppresses the response so recordings
    stay clean (FR-RECORD-01).
    """
    buf = BytesIO()
    Image.frombytes("RGBA", (img.width, img.height), img.pixels).save(buf, format="PNG")
    data = buf.getvalue()
    payload = base64.b64encode(data).decode("ascii")
    safe_name = (
        name.replace("=", "_").replace(";", "_").replace(":", "_").replace(" ", "_") or "image"
    )
    header = (
        f"{OSC}inline=1;quiet=1;preserveAspectRatio=0;"
        f"width={w_cells};height={h_cells};size={len(data)};"
        f"name={safe_name}:"
    )
    return (header + payload + BEL).encode("utf-8")
