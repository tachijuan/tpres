#!/usr/bin/env python
"""M5 acceptance: images + graphics protocols end-to-end.

Covers FR-RENDER-03/04/05, FR-RENDER-06, FR-CLI-03, NFR-04/05/07 against
the real parser/renderer/session:

- the same deck renders under all four forced protocols (TPRES_GFX), each
  emitting its protocol's payload framing (iterm2 OSC 1337, kitty APC,
  sixel DCS, half-block cells), deterministically (NFR-05),
- directive-driven sizing/positioning (w=/h=/fit=) and the centered clamp
  default (FR-RENDER-05),
- tmux passthrough wrapping (FR-RENDER-04, NFR-04),
- clean degradation when a protocol/image is absent (NFR-07),
- full repaint after protocol image payloads (FR-RENDER-06),
- image animation: fade-in fragments and Magic Move box tweens (M3/M4),
- `tpres diag terminal` reports capabilities (FR-CLI-03).

Run: .venv/bin/python tests/acceptance/M5_graphics.py   (exit 0 = PASS)
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from tpres.deck.parser import parse_text  # noqa: E402
from tpres.gfx.detect import PROTOCOL_CHAIN, detect_gfx  # noqa: E402
from tpres.gfx.halfblock import FULL, LOWER, UPPER  # noqa: E402
from tpres.gfx.protocol import FrameEncoder, Renderer, get_protocol  # noqa: E402
from tpres.present.session import Session  # noqa: E402
from tpres.render.slide import RenderOptions, SlideRenderer  # noqa: E402

FAILURES: list[str] = []

DECK = """---
title: Graphics
---

<!-- tpres x=0 y=0 w=60 h=40 -->
![hero](hero.png)

---

<!-- tpres transition=morph -->
# Moved

<!-- tpres id=hero x=20 y=20 w=40 h=40 -->
![hero](hero.png)
"""


def check(condition: bool, label: str) -> None:
    status = "ok" if condition else "FAIL"
    print(f"  [{status}] {label}")
    if not condition:
        FAILURES.append(label)


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, ms: float) -> None:
        self.value += ms


def make_workspace() -> Path:
    from PIL import Image

    workspace = Path(tempfile.mkdtemp(prefix="tpres-m5-"))
    img = Image.new("RGBA", (64, 32))
    for x in range(64):
        for y in range(32):
            img.putpixel((x, y), ((x * 4) % 256, (y * 8) % 256, 128, 255))
    img.save(workspace / "hero.png")
    return workspace


def test_forced_protocols(workspace: Path) -> None:
    print("forced-protocol rendering (FR-RENDER-03, FR-RENDER-04)")
    markers = {
        "iterm2": b"\x1b]1337;File=",
        "kitty": b"\x1b_Ga=T,f=100",
        "sixel": b'\x1bPq\x1b"q',
    }
    for protocol in PROTOCOL_CHAIN:
        os.environ["TPRES_GFX"] = protocol
        deck = parse_text(DECK, file="deck.md", deck_dir=workspace)
        session = Session(deck, style_name="default", clock=FakeClock())
        check(
            session.gfx is not None and session.gfx.protocol == protocol,
            f"TPRES_GFX={protocol} forces the {protocol} path",
        )
        canvas = session.current_canvas()
        encoder = FrameEncoder(protocol=get_protocol(protocol))
        out = canvas.render(encoder)
        if protocol == "halfblock":
            grid = canvas.text_grid()
            check(
                (UPPER in grid or FULL in grid or LOWER in grid),
                "halfblock rasterizes into cells",
            )
            check(
                b"\x1b_G" not in out and b"\x1b]1337" not in out and b"\x1bPq" not in out,
                "halfblock emits no protocol payloads",
            )
        else:
            check(
                markers[protocol] in out,
                f"{protocol} payload framing present",
            )
            check(canvas.image_payloads(), f"{protocol} stores payload references")
        # NFR-05: deterministic re-render.
        again = session.current_canvas().render(encoder)
        check(out == again, f"{protocol} frames are deterministic (NFR-05)")


def test_degradation(workspace: Path) -> None:
    print("clean degradation (NFR-07)")
    os.environ.pop("TPRES_GFX", None)
    # Unknown terminal → half-block default.
    # Filter out terminal-identifying env vars that would trigger detection.
    exclude = (
        "TERM_PROGRAM",
        "TPRES_GFX",
        "ITERM_SESSION_ID",
        "LC_TERMINAL",
        "WEZTERM_PANE",
        "KITTY_WINDOW_ID",
    )
    env = {k: v for k, v in os.environ.items() if k not in exclude}
    gfx = detect_gfx(env=env, size=(80, 24))
    check(gfx.protocol == "halfblock", "unknown terminal defaults to half-block")
    # Unknown TPRES_GFX value degrades instead of failing.
    check(
        detect_gfx(env={"TPRES_GFX": "hologram"}, size=(80, 24)).protocol == "halfblock",
        "unknown TPRES_GFX value degrades to half-block",
    )
    # Missing image file → placeholder box naming the source.
    deck = parse_text("![ghost](ghost.png)\n", file="deck.md", deck_dir=workspace)
    renderer = SlideRenderer(80, 24, RenderOptions())
    grid = renderer.render(deck, deck.slides[0], 0).text_grid()
    check("ghost" in grid and "ghost.png" in grid, "missing image degrades to placeholder")


def test_directive_sizing(workspace: Path) -> None:
    print("directive-driven sizing (FR-RENDER-05)")
    deck = parse_text(DECK, file="deck.md", deck_dir=workspace)
    renderer = SlideRenderer(80, 24, RenderOptions())
    canvas = renderer.render(deck, deck.slides[0], 0)
    # The directive rect x=0 y=0 w=60 h=40 must place the image top-left.
    top_left_cells = sum(
        1
        for y in range(0, 10)
        for x in range(0, 50)
        if canvas.get(x, y).char in (UPPER, LOWER, FULL)
    )
    check(top_left_cells > 20, "w=/h= directive places the image in its rect")
    # Fit modes change the geometry.
    contain_deck = parse_text(
        "<!-- tpres x=0 y=0 w=60 h=40 fit=contain -->\n\n![hero](hero.png)\n",
        file="deck.md",
        deck_dir=workspace,
    )
    stretch_deck = parse_text(
        "<!-- tpres x=0 y=0 w=60 h=40 fit=stretch -->\n\n![hero](hero.png)\n",
        file="deck.md",
        deck_dir=workspace,
    )
    contain = renderer.render(contain_deck, contain_deck.slides[0], 0).text_grid()
    stretch = renderer.render(stretch_deck, stretch_deck.slides[0], 0).text_grid()
    check(contain != stretch, "fit=contain vs fit=stretch differ")


def test_tmux_passthrough(workspace: Path) -> None:
    print("tmux passthrough (FR-RENDER-04, NFR-04)")
    for protocol in ("iterm2", "kitty", "sixel"):
        env = {"TPRES_GFX": protocol, "TMUX": "/tmp/tmux-501/default,1,0"}
        gfx = detect_gfx(env=env, size=(80, 24))
        check(gfx.tmux, f"{protocol}: tmux detected from $TMUX")
    deck = parse_text(DECK, file="deck.md", deck_dir=workspace)
    os.environ["TPRES_GFX"] = "sixel"
    session = Session(deck, clock=FakeClock())
    canvas = session.current_canvas()
    encoder = FrameEncoder(protocol=get_protocol("sixel"), tmux=True)
    out = canvas.render(encoder)
    check(b"\x1bPtmux;" in out, "sixel payload wrapped in DCS tmux passthrough")
    check(out.count(b"\x1b\\") == 1, "exactly one ST survives the passthrough wrap")
    os.environ.pop("TPRES_GFX", None)


def test_repaint_policy(workspace: Path) -> None:
    print("repaint policy (FR-RENDER-06, clarified post-v0.1.0)")
    os.environ["TPRES_GFX"] = "kitty"
    deck = parse_text(DECK, file="deck.md", deck_dir=workspace)
    session = Session(deck, clock=FakeClock())
    renderer = Renderer(FrameEncoder(protocol=get_protocol("kitty")))
    first = session.current_canvas()
    frame0 = renderer.draw(first, None)
    check(frame0 == first.render(renderer.encoder), "frame 0 is a full repaint")
    check(frame0.count(b"\x1b_Ga=T") >= 1, "frame 0 emits the image payload")
    # Idle frame: the payload persists in the terminal — it must NOT be
    # re-emitted (the v0.1.0 iTerm2 bell/garbage bug was 20 Hz re-emission).
    second = session.current_canvas()
    after = renderer.draw(second, first)
    check(
        b"\x1b_Ga=T" not in after and after != second.render(renderer.encoder),
        "idle frame after a payload is incremental (no re-emission)",
    )
    # A changed image set forces a full repaint carrying the new payloads.
    changed = second.copy()
    changed.blit_image(second._images[0].image, 0, 0, 4, 4)
    moved = renderer.draw(changed, second)
    check(moved == changed.render(renderer.encoder), "changed image forces a full repaint")
    check(moved.count(b"\x1b_Ga=T") >= 2, "the changed frame re-emits payloads")
    os.environ.pop("TPRES_GFX", None)


def test_image_animation(workspace: Path) -> None:
    print("image animation (FR-ANIM-03, FR-ANIM-04)")
    # Fade-in fragment: hidden → partial → full.
    fade_deck = parse_text(
        "<!-- tpres anim=fade-in dur=300 -->\n\n![hero](hero.png)\n",
        file="deck.md",
        deck_dir=workspace,
    )
    renderer = SlideRenderer(80, 24, RenderOptions())
    slide = fade_deck.slides[0]
    hidden = renderer.render_anim(fade_deck, slide, 0, reveals={0: 0.0})
    partial = renderer.render_anim(fade_deck, slide, 0, reveals={0: 0.5})
    full = renderer.render(fade_deck, slide, 0)
    check(
        hidden.render() != partial.render() != full.render(),
        "fade-in image animates through intermediate frames",
    )
    # Magic Move between the shared-id hero images: mid-flight frames differ
    # from both endpoints and settle exactly on slide B.
    os.environ["TPRES_GFX"] = "halfblock"
    deck = parse_text(DECK, file="deck.md", deck_dir=workspace)
    clock = FakeClock()
    session = Session(deck, clock=clock)
    endpoint_a = session.current_canvas().render()
    check(session.feed_key("n"), "session advances")
    clock.advance(250)
    mid = session.current_canvas()
    clock.advance(500)
    endpoint_b = session.current_canvas()
    check(mid.render() != endpoint_a, "mid-morph frame differs from A")
    check(mid.render() != endpoint_b.render(), "mid-morph frame differs from B")
    check(endpoint_b.render() != endpoint_a, "endpoints differ (the image moved)")
    os.environ.pop("TPRES_GFX", None)


def test_diag_cli() -> None:
    print("tpres diag terminal (FR-CLI-03)")
    env = dict(os.environ)
    env.update({"TPRES_GFX": "kitty", "TMUX": "/tmp/tmux-501/default,1,0"})
    result = subprocess.run(
        [str(REPO / ".venv" / "bin" / "tpres"), "diag", "terminal"],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    check(result.returncode == 0, "diag terminal exits 0")
    out = result.stdout
    check("size:" in out, "reports size")
    check("truecolor:" in out, "reports truecolor")
    check("protocol: kitty" in out, "reports the forced protocol")
    check(" -> ".join(PROTOCOL_CHAIN) in out, "reports the negotiation chain")
    check("tmux: yes" in out, "reports tmux status")
    check("TERM_PROGRAM:" in out, "reports TERM_PROGRAM")


def main() -> int:
    print("M5 acceptance: images + graphics protocols")
    workspace = make_workspace()
    test_forced_protocols(workspace)
    test_degradation(workspace)
    test_directive_sizing(workspace)
    test_tmux_passthrough(workspace)
    test_repaint_policy(workspace)
    test_image_animation(workspace)
    test_diag_cli()
    print()
    if FAILURES:
        print(f"M5_graphics: FAIL ({len(FAILURES)} checks failed)")
        return 1
    print("M5_graphics: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
