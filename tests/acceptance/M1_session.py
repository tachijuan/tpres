#!/usr/bin/env python
"""M1 acceptance: synthetic keys drive the session state machine end-to-end.

Covers FR-NAV-01..04 against examples/basic.md and a skip-slide deck:
forward/back navigation, number jumps (including into skipped slides),
Home/End, B/W screens, Esc confirm-to-exit, quit, status bar contents,
digit-buffer cancellation, and headless CLI behavior.

Run: .venv/bin/python tests/acceptance/M1_session.py   (exit 0 = PASS)
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from tpres.cli import main as cli_main  # noqa: E402
from tpres.deck.parser import parse_deck, parse_text  # noqa: E402
from tpres.present.session import Session  # noqa: E402

FAILURES: list[str] = []


def check(condition: bool, label: str) -> None:
    status = "ok" if condition else "FAIL"
    print(f"  [{status}] {label}")
    if not condition:
        FAILURES.append(label)


def main() -> int:
    print("M1 acceptance: session state machine")

    deck_path = REPO / "examples" / "basic.md"
    deck = parse_deck(deck_path)
    check(len(deck.slides) == 3, "examples/basic.md parses to 3 slides")
    check(deck.title == "Welcome to tpres", "deck title from frontmatter")

    session = Session(deck, style_name=deck.style)
    check(session.width == 80 and session.height == 24, "default 80x24 virtual size")

    # FR-NAV-04: status bar shows slide i/N, title, style name.
    bar = session.current_canvas().text_grid().splitlines()[-1]
    check("1/3" in bar, "status bar shows slide i/N")
    check("Welcome to tpres" in bar, "status bar shows deck title")
    check("default" in bar, "status bar shows style name")

    # FR-NAV-01: forward and back.
    check(session.feed_key("n"), "session alive after n")
    check(session.index == 1, "n advances to slide 2")
    check(session.feed_key("right") and session.index == 2, "right arrow advances")
    check(session.feed_key("p") and session.index == 1, "p goes back")
    check(session.feed_key("pgup") and session.index == 0, "pgup goes back")
    check(session.feed_key("end") and session.index == 2, "End jumps to last")
    check(session.feed_key("home") and session.index == 0, "Home jumps to first")

    # FR-NAV-01: number jump with digit buffer.
    session.feed_key("3")
    check(session.digits == "3", "digit buffer accumulates")
    check(session.feed_key("enter") and session.index == 2, "Enter jumps to slide 3")
    session.feed_key("1")
    session.feed_key("n")  # cancels the buffer
    check(session.digits == "", "other key cancels digit buffer")

    # B / W screens (FR-NAV-01).
    check(session.feed_key("b") and session.black, "B toggles black screen")
    session.feed_key("b")
    check(session.feed_key("w") and session.white, "W toggles white screen")
    session.feed_key("w")

    # Esc: confirm when mid-deck, then quit (FR-NAV-01).
    check(session.feed_key("esc"), "first Esc mid-deck shows confirmation")
    check(session.feed_key("esc") is False, "second Esc ends the presentation")

    # Q and Ctrl+C quit.
    check(Session(deck).feed_key("q") is False, "Q quits")
    check(Session(deck).feed_key("ctrl+c") is False, "Ctrl+C quits")

    # FR-NAV-03: skip slides excluded from next/prev, reachable by number jump.
    skip_deck = parse_text(
        "First\n\n---\n\n<!-- tpres skip=true -->\n\nHidden\n\n---\n\nThird\n",
        file="skip.md",
    )
    check([s.skip for s in skip_deck.slides] == [False, True, False], "skip directive parsed")
    skipped = Session(skip_deck)
    check(skipped.feed_key("n") and skipped.index == 2, "n skips the skipped slide")
    check(skipped.feed_key("p") and skipped.index == 0, "p skips back over it")
    skipped.feed_key("2")
    skipped.feed_key("enter")
    check(skipped.index == 1, "number jump reaches a skipped slide")
    check(skipped.feed_key("end") and skipped.index == 2, "End lands on last visible")

    # Raw bytes through the decoder (FR-NAV-01 via VT sequences).
    raw = Session(parse_text("A\n\n---\n\nB\n", file="raw.md"))
    check(raw.feed_bytes(b"\x1b[B"), "down-arrow bytes advance")
    check(raw.index == 1, "index advanced by CSI byte sequence")
    check(raw.feed_bytes(b"\x1b[5~") and raw.index == 0, "PgUp bytes go back")

    # FR-PARSE-10 / FR-CLI: headless CLI on a non-TTY renders and exits 0.
    result = subprocess.run(
        [sys.executable, "-m", "tpres.cli", "present", str(deck_path)],
        input=b"",
        capture_output=True,
        cwd=str(REPO),
    )
    check(result.returncode == 0, "tpres present exits 0 headless")
    check(b"Welcome" in result.stdout, "headless present emits the first slide")

    # FR-PARSE-10 + FR-CLI-02: missing deck presents a placeholder, exits 1.
    missing = subprocess.run(
        [sys.executable, "-m", "tpres.cli", "present", str(REPO / "no-such-deck.md")],
        input=b"",
        capture_output=True,
        cwd=str(REPO),
    )
    check(missing.returncode == 1, "missing deck exits 1 (runtime error)")
    check(b"No such file" in missing.stderr, "missing deck reports the error")
    check(missing.stdout, "missing deck still presents a placeholder slide")

    # CLI usage error exits 2 (FR-CLI-02).
    try:
        code = cli_main(["present"])
    except SystemExit as exc:
        code = int(exc.code)
    check(code == 2, "missing deck argument is a usage error (exit 2)")

    print()
    if FAILURES:
        print(f"M1_session: FAIL ({len(FAILURES)} checks failed)")
        return 1
    print("M1_session: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
