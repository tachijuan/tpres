"""Session-level image tests: gfx wiring, repaint policy in the run loop
(FR-RENDER-06), and Magic Move image tweening (FR-ANIM-04)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tpres.deck.parser import parse_text
from tpres.gfx.detect import GfxSupport
from tpres.present.session import Session


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, ms: float) -> None:
        self.value += ms


@pytest.fixture()
def deck_dir(tmp_path: Path) -> Path:
    from PIL import Image

    Image.new("RGBA", (24, 16), (90, 160, 90, 255)).save(tmp_path / "shot.png")
    return tmp_path


def image_deck(deck_dir: Path, morph: bool = False) -> str:
    transition = "<!-- tpres transition=morph -->\n\n" if morph else ""
    return f"""---
title: Img
---

# One

![shot](shot.png)

---

{transition}# Two

<!-- tpres id=hero -->
![shot](shot.png)
"""


class TestGfxWiring:
    def test_tpres_gfx_env_reaches_renderer(
        self, deck_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TPRES_GFX", "kitty")
        deck = parse_text(image_deck(deck_dir), file="d.md", deck_dir=deck_dir)
        session = Session(deck, clock=FakeClock())
        assert session.gfx is not None and session.gfx.protocol == "kitty"
        assert session.current_canvas().image_payloads()

    def test_injected_gfx_is_used(self, deck_dir: Path) -> None:
        deck = parse_text(image_deck(deck_dir), file="d.md", deck_dir=deck_dir)
        gfx = GfxSupport(protocol="sixel", tmux=True, width=80, height=24)
        session = Session(deck, gfx=gfx, clock=FakeClock())
        assert session.gfx is gfx
        assert session.current_canvas().image_payloads()

    def test_default_halfblock_stores_no_payload(
        self, deck_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Clear env vars that would trigger iTerm2/kitty detection
        monkeypatch.delenv("TERM_PROGRAM", raising=False)
        monkeypatch.delenv("TPRES_GFX", raising=False)
        monkeypatch.delenv("ITERM_SESSION_ID", raising=False)
        monkeypatch.delenv("LC_TERMINAL", raising=False)
        monkeypatch.delenv("WEZTERM_PANE", raising=False)
        monkeypatch.delenv("KITTY_WINDOW_ID", raising=False)

        deck = parse_text(image_deck(deck_dir), file="d.md", deck_dir=deck_dir)
        session = Session(deck, clock=FakeClock())
        assert not session.current_canvas().image_payloads()


class TestRunLoopRepaintPolicy:
    """FR-RENDER-06: full repaint at frame 0 and after protocol payloads."""

    def test_headless_run_emits_payload(
        self, deck_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TPRES_GFX", "iterm2")
        deck = parse_text(image_deck(deck_dir), file="d.md", deck_dir=deck_dir)
        session = Session(deck, clock=FakeClock())
        written: list[bytes] = []
        session.run(out=written.append)  # non-TTY: renders once and returns
        assert written
        assert any(b"\x1b]1337;File=" in frame for frame in written)

    def test_headless_run_halfblock_has_no_payload(
        self, deck_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TPRES_GFX", "halfblock")
        deck = parse_text(image_deck(deck_dir), file="d.md", deck_dir=deck_dir)
        session = Session(deck, clock=FakeClock())
        written: list[bytes] = []
        session.run(out=written.append)
        assert written
        assert all(b"\x1b_G" not in frame and b"\x1b]1337" not in frame for frame in written)


class TestMorphImageTween:
    """FR-ANIM-04: matched images tween boxes; payloads ride the endpoints."""

    def test_mid_morph_drops_payload_endpoints_keep_it(
        self, deck_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TPRES_GFX", "kitty")
        deck = parse_text(image_deck(deck_dir, morph=True), file="d.md", deck_dir=deck_dir)
        clock = FakeClock()
        session = Session(deck, clock=clock)
        assert session.feed_key("n")  # advance to slide 2 → morph starts
        mid = session.current_canvas()  # elapsed 0 → t=0 endpoint (A)
        assert mid.image_payloads()  # t=0 keeps the payload
        clock.advance(250)  # half of the 500 ms morph
        flying = session.current_canvas()
        assert not flying.image_payloads()  # mid-flight: raster-only frames
        clock.advance(500)  # morph completes
        settled = session.current_canvas()
        assert settled.image_payloads()  # endpoint B carries its payload

    def test_morph_frames_are_deterministic(
        self, deck_dir: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("TPRES_GFX", "halfblock")
        deck = parse_text(image_deck(deck_dir, morph=True), file="d.md", deck_dir=deck_dir)
        renders = []
        for _ in range(2):
            clock = FakeClock()
            session = Session(deck, clock=clock)
            session.feed_key("n")
            clock.advance(250)
            renders.append(session.current_canvas().render())
        assert renders[0] == renders[1]  # NFR-05
