"""iTerm2 inline image protocol encoder (FR-RENDER-03).

Emits the OSC 1337 inline-image sequence per the iTerm2 image docs::

    ESC ] 1337 ; File = <key>=<value> ; ... ; name=<n> : <base64 payload> BEL

A colon separates the argument list from the base64 payload; BEL (not ST)
terminates the sequence, which keeps the payload unambiguous inside tmux
passthrough wrapping (NFR-04). ``width``/``height`` are bare cell counts —
the iTerm2 *default unit* is character cells, not pixels — because tpres owns
sizing (FR-RENDER-05): the encoder receives pixels already scaled to the cell
rect. ``preserveAspectRatio=0`` for the same reason.
"""

from __future__ import annotations

import base64

from tpres.canvas.image import RasterImage

OSC = "\x1b]1337;File="
BEL = "\x07"


def encode(img: RasterImage, w_cells: int, h_cells: int, name: str = "image") -> bytes:
    """Encode *img* as an iTerm2 inline image occupying *w_cells*×*h_cells*.

    Width/height are bare cell counts (the iTerm2 default unit); the payload
    is base64 of the RGBA pixel buffer, separated from the arguments by a
    colon. ``inline=1`` keeps the image in scrollback, ``quiet=1`` suppresses
    the response so recordings stay clean (FR-RECORD-01).
    """
    payload = base64.b64encode(img.pixels).decode("ascii")
    safe_name = (
        name.replace("=", "_").replace(";", "_").replace(":", "_").replace(" ", "_") or "image"
    )
    header = (
        f"{OSC}inline=1;quiet=1;preserveAspectRatio=0;"
        f"width={w_cells};height={h_cells};size={len(img.pixels)};"
        f"name={safe_name}:"
    )
    return (header + payload + BEL).encode("utf-8")
