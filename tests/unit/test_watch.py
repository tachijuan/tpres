"""Unit tests for debounced watch reload (FR-EDIT-04)."""

from __future__ import annotations

from pathlib import Path

from tpres.deck.parser import parse_text
from tpres.gfx.detect import GfxSupport
from tpres.present.session import Session
from tpres.present.watch import DeckWatcher, find_target_slide, reload_preserving_slide

HALFBLOCK = GfxSupport(protocol="halfblock", truecolor=True)

DECK_A = """## Alpha

alpha body

---

## Beta

beta body

---

## Gamma
"""

DECK_B = """## Alpha

alpha body, edited

---

## Beta

beta body, edited

---

## Gamma
"""


class FakeFile:
    """A clock+stat pair driving DeckWatcher deterministically (NFR-05)."""

    def __init__(self, signature=(1, 100)) -> None:
        self.signature = signature
        self.now = 0.0

    def stat(self, _path: Path):
        return self.signature

    def clock(self) -> float:
        return self.now


def make_watcher(file: FakeFile, debounce_s: float = 1.0) -> DeckWatcher:
    return DeckWatcher(
        Path("/nonexistent/deck.md"),
        debounce_s=debounce_s,
        stat_fn=file.stat,
        now_fn=file.clock,
    )


class TestDeckWatcher:
    def test_no_change_never_reloads(self) -> None:
        file = FakeFile()
        watcher = make_watcher(file)
        for tick in range(10):
            file.now = float(tick)
            assert watcher.poll() is False

    def test_change_reloads_after_debounce(self) -> None:
        file = FakeFile()
        watcher = make_watcher(file)
        file.signature = (2, 200)  # the file changed
        file.now = 0.1
        assert watcher.poll() is False  # debounce starts
        file.now = 0.9
        assert watcher.poll() is False  # still inside the window
        file.now = 1.2
        assert watcher.poll() is True  # stable past the window
        assert watcher.poll() is False  # exactly one reload per change

    def test_changing_signature_restarts_the_debounce(self) -> None:
        file = FakeFile()
        watcher = make_watcher(file)
        file.signature = (2, 200)
        file.now = 0.1
        watcher.poll()  # pending from t=0.1
        file.now = 0.8
        file.signature = (3, 300)  # another save mid-window
        assert watcher.poll() is False  # timer restarts
        file.now = 1.5
        assert watcher.poll() is False  # 0.7s into the new window
        file.now = 1.9
        assert watcher.poll() is True

    def test_reverting_to_baseline_cancels(self) -> None:
        file = FakeFile()
        watcher = make_watcher(file)
        file.signature = (2, 200)
        file.now = 0.1
        watcher.poll()
        file.signature = (1, 100)  # saved back to the original content
        file.now = 2.0
        assert watcher.poll() is False
        file.now = 5.0
        assert watcher.poll() is False

    def test_unreadable_file_is_not_a_reload_signal(self) -> None:
        file = FakeFile()
        watcher = make_watcher(file)
        file.signature = None  # deleted mid-edit
        assert watcher.poll() is False
        file.signature = (2, 200)
        file.now = 5.0
        watcher.poll()  # baseline was None -> adopts
        file.now = 9.0
        assert watcher.poll() is True


class TestReloadPreservingSlide:
    def make_session(self, text: str = DECK_A, **kwargs) -> Session:
        return Session(
            parse_text(text, file="watch.md"),
            width=60,
            height=18,
            gfx=HALFBLOCK,
            **kwargs,
        )

    def test_same_file_line_preserves_the_slide(self, tmp_path: Path) -> None:
        path = tmp_path / "deck.md"
        path.write_text(DECK_A, encoding="utf-8")
        session = self.make_session()
        session.feed_key("n")
        assert session.index == 1  # on Beta
        path.write_text(DECK_B, encoding="utf-8")  # content edits, structure kept
        assert reload_preserving_slide(session, path) is True
        assert session.index == 1
        assert "Beta" in session.current_canvas().text_grid()
        assert "edited" in session.current_canvas().text_grid()

    def test_title_match_falls_back_when_lines_move(self, tmp_path: Path) -> None:
        path = tmp_path / "deck.md"
        path.write_text(DECK_A, encoding="utf-8")
        session = self.make_session()
        session.feed_key("n")
        assert session.index == 1
        # Gamma moved to the front: (file, line) no longer matches, titles do.
        path.write_text("## Gamma\n\n---\n\n" + DECK_A, encoding="utf-8")
        assert reload_preserving_slide(session, path) is True
        assert session.deck.slides[session.index].title == "Beta"

    def test_index_clamps_when_slides_shrink(self, tmp_path: Path) -> None:
        path = tmp_path / "deck.md"
        path.write_text(DECK_A, encoding="utf-8")
        session = self.make_session()
        for _ in range(2):
            session.feed_key("n")
        assert session.index == 2  # on Gamma
        path.write_text("## Alpha\n\n---\n\n## Beta\n", encoding="utf-8")  # Gamma gone
        reload_preserving_slide(session, path)
        assert session.index == 1

    def test_unreadable_deck_keeps_the_current_one(self, tmp_path: Path) -> None:
        path = tmp_path / "deck.md"
        path.write_text(DECK_A, encoding="utf-8")
        session = self.make_session()
        session.feed_key("n")
        path.unlink()
        assert reload_preserving_slide(session, path) is False
        assert session.deck.slides[1].title == "Beta"

    def test_style_change_reloads_the_style(self, tmp_path: Path) -> None:
        path = tmp_path / "deck.md"
        path.write_text("---\nstyle: default\n---\n\n" + DECK_A, encoding="utf-8")
        session = self.make_session("---\nstyle: default\n---\n\n" + DECK_A)
        assert session.style_name == "default"
        path.write_text("---\nstyle: tech\n---\n\n" + DECK_A, encoding="utf-8")
        reload_preserving_slide(session, path)
        assert session.style_name == "tech"

    def test_cli_style_override_survives_reload(self, tmp_path: Path) -> None:
        path = tmp_path / "deck.md"
        body = "---\nstyle: default\n---\n\n" + DECK_A
        path.write_text(body, encoding="utf-8")
        session = self.make_session(body, style_name="tech")
        path.write_text("---\nstyle: dark-lead\n---\n\n" + DECK_A, encoding="utf-8")
        reload_preserving_slide(session, path)
        assert session.style_name == "tech"  # the --style override is never clobbered

    def test_find_target_slide_prefers_identity(self) -> None:
        old = parse_text(DECK_A, file="watch.md")
        new = parse_text(DECK_A, file="watch.md")
        session = self.make_session()
        session.feed_key("n")
        assert find_target_slide(session, old, new) == 1
