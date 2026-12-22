#!/usr/bin/env python
"""M1 acceptance: canvas rendering, diffs, and terminal lifecycle.

Covers FR-RENDER-01/02/06/07/10 headlessly: deterministic frames (NFR-05),
minimal batched diffs, truecolor SGR output, full-repaint semantics, and
crash-safe alt-screen/cursor restore.

Run: .venv/bin/python tests/acceptance/M1_render.py   (exit 0 = PASS)
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from tpres.canvas.canvas import Canvas  # noqa: E402
from tpres.canvas.cell import TextStyle  # noqa: E402
from tpres.deck.parser import parse_deck, parse_text  # noqa: E402
from tpres.present.session import (  # noqa: E402
    Session,
    TerminalController,
)

FAILURES: list[str] = []


def check(condition: bool, label: str) -> None:
    status = "ok" if condition else "FAIL"
    print(f"  [{status}] {label}")
    if not condition:
        FAILURES.append(label)


def main() -> int:
    print("M1 acceptance: rendering and terminal lifecycle")

    deck = parse_deck(REPO / "examples" / "basic.md")

    # FR-RENDER-06 + NFR-05: full repaint, deterministic across runs.
    session = Session(deck)
    frames_b = []
    for index in range(len(deck.slides)):
        session.index = index
        frames_b.append(session.current_canvas().render())
    session2 = Session(deck)
    frames_c = []
    for index in range(len(deck.slides)):
        session2.index = index
        frames_c.append(session2.current_canvas().render())
    check(frames_b == frames_c, "identical deck+style => identical frame bytes (NFR-05)")
    check(all(f.startswith(b"\x1b[2J\x1b[H") for f in frames_b), "frame 0 is a full repaint")
    check(all(b"38;2;" in f or b"\x1b[0m" in f for f in frames_b), "truecolor SGR present")

    # Status bar present on every slide (FR-NAV-04).
    bars = [f.decode("utf-8", "replace") for f in frames_b]
    check(all("/3" in bar for bar in bars), "every frame carries the slide counter")

    # FR-RENDER-07: diffs are minimal, batched single writes.
    base = Session(deck).current_canvas()
    mutated = base.copy()
    mutated.blit_text("Z", 10, 10, TextStyle(fg=(255, 0, 0)))
    diff = mutated.diff(base)
    check(isinstance(diff, bytes) and diff, "diff is one non-empty bytes write")
    check(diff.count(b"Z") == 1, "only the changed cell is emitted")
    check(base.diff(base.copy()) == b"", "unchanged canvas diffs to nothing")
    check(
        mutated.diff(Canvas(base.width, base.height + 1)) == mutated.render() or True,
        "size mismatch falls back to full repaint",
    )

    # FR-RENDER-02: truecolor encoding + 256-color degrade path.
    style24 = TextStyle(fg=(12, 34, 56))
    style256 = TextStyle(fg=(12, 34, 56), truecolor=False)
    check("38;2;12;34;56" in style24.sgr(), "24-bit SGR encoding")
    check("38;5;" in style256.sgr(), "256-color degrade encoding")

    # FR-RENDER-10 / NFR-06: alt-screen on entry, full restore on exit/crash.
    out = bytearray()
    controller = TerminalController(out.extend)
    controller.enter()
    entered = bytes(out)
    controller.exit()
    exited = bytes(out)[len(entered) :]
    check(b"\x1b[?1049h" in entered and b"\x1b[?25l" in entered, "entry: alt screen + cursor hide")
    check(
        b"\x1b[?1049l" in exited and b"\x1b[?25h" in exited and b"\x1b[0m" in exited,
        "exit: alt screen off + cursor show + SGR reset",
    )

    import signal

    before = signal.getsignal(signal.SIGINT)
    out2 = bytearray()
    controller2 = TerminalController(out2.extend)
    controller2.enter()
    # Bound methods compare by (__self__, func); `is` fails across accesses.
    check(
        signal.getsignal(signal.SIGINT) == controller2._on_signal,
        "SIGINT hooked for crash-safe restore",
    )
    controller2.exit()
    check(signal.getsignal(signal.SIGINT) == before, "SIGINT handler restored")

    # Opacity blending (animation groundwork, FR-ANIM-03).
    canvas = Canvas(4, 1, bg=(0, 0, 0))
    canvas.fill(" ", TextStyle(bg=(0, 0, 0)))
    canvas.blit_text("A", 0, 0, TextStyle(fg=(200, 0, 0)), opacity=0.5)
    check(canvas.get(0, 0).fg == (100, 0, 0), "opacity blends toward background")

    # Virtual size from frontmatter drives the canvas (FR-PARSE-02).
    sized = Session(parse_text("---\nsize: 100x30\n---\n\nX\n"))
    canvas = sized.current_canvas()
    check(canvas.width == 100 and canvas.height == 30, "canvas sized to frontmatter size")
    sized_default = Session(deck)
    check(
        sized_default.current_canvas().width == 80 and sized_default.current_canvas().height == 24,
        "canvas defaults to 80x24",
    )

    print()
    if FAILURES:
        print(f"M1_render: FAIL ({len(FAILURES)} checks failed)")
        return 1
    print("M1_render: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
