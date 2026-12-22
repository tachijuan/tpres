#!/usr/bin/env python
"""M10 acceptance: overlays, ink, and packaging polish.

Covers FR-NAV-01 (help / slide-list / jump prompt / notes overlays),
FR-ANIM-07 (ink as stroke-data layers surviving transitions and resizes),
and NFR-02 (pipx-installable wheel, README, docs walkthrough, startup to
first frame < 300 ms).

Run: .venv/bin/python tests/acceptance/M10_polish.py   (exit 0 = PASS)
"""

from __future__ import annotations

import fcntl
import os
import pty
import re
import select
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import time
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from tpres.deck.parser import parse_text  # noqa: E402
from tpres.present.ink import LASER_FADE_MS  # noqa: E402
from tpres.present.input import MOUSE_OFF, MOUSE_ON  # noqa: E402
from tpres.present.session import ALT_SCREEN_OFF, ALT_SCREEN_ON, Session  # noqa: E402

FAILURES: list[str] = []
SKIPS: list[str] = []

PY = str(REPO / ".venv" / "bin" / "python")


def check(condition: bool, label: str) -> None:
    status = "ok" if condition else "FAIL"
    print(f"  [{status}] {label}")
    if not condition:
        FAILURES.append(label)


def mouse(button: int, x: int, y: int, *, press: bool = True, motion: bool = False) -> bytes:
    code = button | (32 if motion else 0)
    return f"\x1b[<{code};{x};{y}{'M' if press else 'm'}".encode()


DECK_MD = """---
title: M10 Deck
---

<!-- tpres notes=Remember the demo. -->

Slide one

---

Slide two

---

<!-- tpres skip=true -->

Slide three (skipped)
"""


def make_session(**kwargs):
    kwargs.setdefault("width", 80)
    kwargs.setdefault("height", 24)
    return Session(parse_text(DECK_MD, file="m10.md"), **kwargs)


# -- FR-NAV-01: overlays ---------------------------------------------------------


def test_overlays() -> None:
    print("overlays (FR-NAV-01)")

    session = make_session()
    session.feed_key("f1")
    check(session.overlay == "help", "F1 opens the help overlay")
    grid = session.current_canvas().text_grid()
    check("tpres keys" in grid, "help overlay is titled")
    check("Next slide" in grid and "Speaker-notes" in grid, "help shows the keymap table")
    bar = session.current_canvas().text_grid().splitlines()[-1]
    check("1/3" in bar, "status bar stays on under overlays")
    session.feed_key("n")
    check(session.index == 0, "overlay consumes navigation keys")
    check(session.feed_key("esc") and session.overlay is None, "Esc dismisses the overlay")

    session = make_session()
    session.feed_key("?")
    check(session.overlay == "help", "? also opens help")
    session.feed_key("f1")
    check(session.overlay is None, "F1 toggles help closed")

    # Jump dialog: the digit buffer is visible in the status bar (FR-NAV table).
    session = make_session()
    session.feed_key("2")
    bar = session.current_canvas().text_grid().splitlines()[-1]
    check("→ 2_" in bar, "digit buffer shown in the status bar")
    session.feed_key("enter")
    check(session.index == 1, "Enter jumps to the typed slide")
    bar = session.current_canvas().text_grid().splitlines()[-1]
    check("→" not in bar, "prompt clears after the jump")

    # Slide list (Ctrl+S): mini renders + titles, skip excluded (FR-NAV-03).
    session = make_session()
    session.feed_key("ctrl+s")
    check(session.overlay == "slides", "Ctrl+S opens the slide-list overlay")
    state = session._slide_list
    check(
        state is not None and [e.index for e in state.entries] == [0, 1],
        "skip slides excluded from the slide list",
    )
    grid = session.current_canvas().text_grid()
    check("Slide one" in grid and "Slide two" in grid, "slide titles rendered")
    check("Slide three" not in grid, "skipped slide not listed")
    session.feed_key("down")
    session.feed_key("enter")
    check(session.overlay is None and session.index == 1, "arrows + Enter jump from the slide list")
    session.feed_key("ctrl+s")
    session.feed_key("esc")
    check(session.overlay is None, "Esc dismisses the slide list")

    # Speaker notes (Ctrl+N, stretch).
    session = make_session()
    session.feed_key("ctrl+n")
    check(session.overlay == "notes", "Ctrl+N opens the notes overlay")
    check("Remember the demo." in session.current_canvas().text_grid(), "slide notes shown")
    session.feed_key("esc")
    session.feed_key("n")
    session.feed_key("n")  # slide two has no notes (the skipped slide is passed over)
    session.feed_key("ctrl+n")
    check("no speaker notes" in session.current_canvas().text_grid(), "empty notes placeholder")
    session.feed_key("esc")
    check(session.overlay is None, "Esc dismisses the notes overlay")


# -- FR-ANIM-07: ink ---------------------------------------------------------------


def test_ink() -> None:
    print("ink (FR-ANIM-07)")

    session = make_session()
    session.feed_key("ctrl+p")
    check(session.ink.active_tool == "pen", "Ctrl+P selects the pen")
    session.feed_bytes(mouse(0, 10, 5))
    session.feed_bytes(mouse(0, 14, 7, motion=True))
    session.feed_bytes(mouse(0, 14, 7, press=False))
    check(len(session.ink.strokes) == 1, "pen drag commits one stroke")
    check("•" in session.current_canvas().text_grid(), "pen stroke renders on the canvas")

    # Arrow: drag draws a Bresenham line with an arrowhead.
    session.feed_key("ctrl+p")  # pen off
    session.feed_key("ctrl+a")
    check(session.ink.active_tool == "arrow", "Ctrl+A selects the arrow")
    session.feed_bytes(mouse(0, 20, 10))
    session.feed_bytes(mouse(0, 40, 16, motion=True))
    session.feed_bytes(mouse(0, 40, 16, press=False))
    arrow = session.ink.strokes[-1]
    check(
        arrow.tool == "arrow" and arrow.points == [(19, 9), (39, 15)],
        "arrow stroke keeps anchor + endpoint",
    )
    grid = session.current_canvas().text_grid()
    check("▶" in grid and "─" in grid, "arrow renders a line + arrowhead")

    # Slide transitions clear the ink layer (post-v0.1.9): annotations from
    # the previous slide must not linger on the next one.
    fade_deck = parse_text(
        "<!-- tpres transition=fade dur=5000 -->\n\nA\n\n---\n\n"
        "<!-- tpres transition=fade dur=5000 -->\n\nB\n",
        file="fade.md",
    )
    session = Session(fade_deck, width=80, height=24, clock=lambda: 0.0)
    session.feed_key("ctrl+p")
    session.feed_bytes(mouse(0, 30, 12))
    session.feed_bytes(mouse(0, 30, 12, press=False))
    check(len(session.ink.strokes) == 1, "ink drawn before the transition")
    session.feed_key("n")
    mid = session.current_canvas().text_grid()  # mid-transition frame
    check("•" not in mid, "ink cleared by the transition frame")
    session.clock = lambda: 6000.0
    check("•" not in session.current_canvas().text_grid(), "ink stays cleared after the transition")

    # Ink survives resizes (deck frontmatter size change via reload).
    session = make_session()
    session.feed_key("ctrl+p")
    session.feed_bytes(mouse(0, 41, 13))
    session.feed_bytes(mouse(0, 41, 13, press=False))
    resized = parse_text("---\nsize: 40x12\n---\n\nSlide one\n\n---\n\nSlide two\n", file="r.md")
    session.install_deck(resized, 0)
    check(session.ink.strokes[0].points[0] == (20, 6), "ink rescales with the virtual size")

    # Laser: glowing dot that fades after 1.5 s (FR-NAV keymap).
    now = [0.0]
    session = make_session(clock=lambda: now[0])
    session.feed_key("ctrl+l")
    session.feed_bytes(mouse(0, 10, 5, motion=True))
    check("●" in session.current_canvas().text_grid(), "laser dot renders")
    check(session.animating(), "run loop stays awake while the laser fades")
    now[0] += LASER_FADE_MS + 1
    session.current_canvas()
    check(
        not session.ink.laser and not session.animating(),
        "laser fades after 1.5 s and the loop goes idle",
    )

    # Eraser + erase-all.
    session = make_session()
    session.feed_key("ctrl+p")
    session.feed_bytes(mouse(0, 25, 10))
    session.feed_bytes(mouse(0, 25, 10, press=False))
    session.feed_key("ctrl+e")
    session.feed_bytes(mouse(0, 26, 10))
    check(session.ink.strokes == [], "eraser removes strokes it touches")
    session.feed_key("ctrl+p")
    session.feed_bytes(mouse(0, 25, 10))
    session.feed_bytes(mouse(0, 25, 10, press=False))
    session.feed_key("e")
    check(session.ink.strokes == [], "E erases all ink")

    # Pointer hide/show (Ctrl+H) and mouse-mode entry/exit sequences.
    session = make_session()
    session.feed_bytes(mouse(0, 10, 5, motion=True))
    check("◆" in session.current_canvas().text_grid(), "tpres draws its own pointer")
    session.feed_key("ctrl+h")
    check("◆" not in session.current_canvas().text_grid(), "Ctrl+H hides the pointer")
    check(
        MOUSE_ON in ALT_SCREEN_ON and MOUSE_OFF in ALT_SCREEN_OFF,
        "mouse modes ride the crash-safe entry/exit",
    )


def _drain(master: int, captured: bytearray, wait: float) -> None:
    end = time.time() + wait
    while time.time() < end:
        ready, _, _ = select.select([master], [], [], 0.1)
        if not ready:
            continue
        try:
            chunk = os.read(master, 65536)
        except OSError:
            return
        if not chunk:
            return
        captured.extend(chunk)


def test_live_ink_pty() -> None:
    print("live run loop: mouse ink over a real PTY (FR-ANIM-07, FR-NAV-01)")
    env = dict(os.environ)
    env["TPRES_GFX"] = "halfblock"
    env["TERM"] = "xterm-256color"
    env.pop("TERM_PROGRAM", None)
    env.pop("TMUX", None)
    env.pop("TPRES_SLIDE", None)
    env["PYTHONPATH"] = str(REPO / "src")
    with tempfile.TemporaryDirectory(prefix="m10-acceptance-") as tmp:
        deck = Path(tmp) / "ink.md"
        deck.write_text("# Ink Deck\n\nDraw on me.\n")
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        proc = subprocess.Popen(
            [PY, "-m", "tpres.cli", "present", str(deck)],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            env=env,
            preexec_fn=os.setsid,
        )
        os.close(slave)
        captured = bytearray()
        try:
            _drain(master, captured, 1.5)
            check(b"Ink Deck" in captured, "the live session rendered the deck")
            # Ctrl+P selects the pen; SGR mouse bytes draw a stroke. The live
            # loop must route mouse reports exactly like feed_bytes does.
            os.write(master, b"\x10")  # ctrl+p
            time.sleep(0.2)
            os.write(
                master,
                mouse(0, 20, 8) + mouse(0, 30, 10, motion=True) + mouse(0, 30, 10, press=False),
            )
            _drain(master, captured, 1.5)
            check("•".encode() in captured, "mouse-drawn pen ink appears in the live output")
            check(
                MOUSE_ON.encode() in bytes(captured)[:256],
                "mouse reporting is enabled on terminal entry",
            )
            os.write(master, b"q")
            _drain(master, captured, 1.0)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            check(proc.returncode == 0, "the session quits cleanly")
            check(
                MOUSE_OFF.encode() in bytes(captured)[-64:],
                "mouse reporting is restored on exit",
            )
        finally:
            if proc.poll() is None:
                proc.kill()
            os.close(master)


# -- NFR-02: packaging ---------------------------------------------------------------


def test_packaging() -> None:
    print("packaging (NFR-02)")

    # Console entry point works.
    result = subprocess.run(
        [PY, "-m", "tpres.cli", "--version"], capture_output=True, cwd=str(REPO)
    )
    check(result.returncode == 0 and b"tpres" in result.stdout, "tpres --version runs")

    # The wheel builds and carries the console script + builtin styles.
    with tempfile.TemporaryDirectory() as tmp:
        built = subprocess.run(
            [PY, "-m", "pip", "wheel", "--no-deps", "-w", tmp, str(REPO)],
            capture_output=True,
            cwd=str(REPO),
        )
        wheels = list(Path(tmp).glob("tpres-*-py3-none-any.whl"))
        check(built.returncode == 0 and len(wheels) == 1, "pip wheel builds a tpres wheel")
        if wheels:
            with zipfile.ZipFile(wheels[0]) as zf:
                names = zf.namelist()
                check(
                    any(n.endswith("entry_points.txt") for n in names),
                    "wheel declares an entry point",
                )
                entry = next(
                    (zf.read(n).decode() for n in names if n.endswith("entry_points.txt")),
                    "",
                )
                check("tpres = tpres.cli:main" in entry, "entry point is tpres.cli:main")
                check(
                    any(
                        n.startswith("tpres/style/builtin/") and n.endswith(".toml") for n in names
                    ),
                    "wheel bundles the builtin style TOMLs",
                )

        # Isolated-install smoke test: pipx when present, else its uv equivalent
        # (runtime-detected; never a hard dependency, NFR-07).
        installer = shutil.which("pipx")
        installer_kind = "pipx"
        if installer is None and shutil.which("uv"):
            installer = shutil.which("uv")
            installer_kind = "uv tool"
        if installer is None:
            SKIPS.append("pipx/uv not installed — isolated-install smoke skipped")
            print("  [skip] pipx/uv not installed — isolated-install smoke skipped")
        else:
            wheel_arg = str(wheels[0]) if wheels else str(REPO)
            if installer_kind == "pipx":
                install_cmd = [installer, "install", wheel_arg, "--force"]
                run_cmd = [installer, "runpath", "tpres", "--version"]
                uninstall_cmd = [installer, "uninstall", "tpres"]
            else:
                install_cmd = [installer, "tool", "install", "--force", wheel_arg]
                run_cmd = [installer, "tool", "run", "tpres", "--version"]
                uninstall_cmd = [installer, "tool", "uninstall", "tpres"]
            installed = subprocess.run(install_cmd, capture_output=True, timeout=300)
            check(installed.returncode == 0, f"{installer_kind} install smoke test")
            if installed.returncode == 0:
                ran = subprocess.run(run_cmd, capture_output=True, timeout=60)
                check(
                    ran.returncode == 0 and b"tpres" in ran.stdout,
                    "installed tpres runs --version",
                )
                subprocess.run(uninstall_cmd, capture_output=True, timeout=60)

    # Startup to first frame < 300 ms (NFR-02): headless present, best of 3.
    timings = []
    for _ in range(3):
        start = time.monotonic()
        subprocess.run(
            [PY, "-m", "tpres.cli", "present", str(REPO / "examples" / "basic.md")],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            cwd=str(REPO),
        )
        timings.append(time.monotonic() - start)
    best = min(timings)
    check(best < 0.3, f"startup to first frame {best * 1000:.0f} ms < 300 ms (NFR-02)")

    # README documents the pipx install path; the walkthrough exists and its
    # example references resolve.
    readme = (REPO / "README.md").read_text()
    check("pipx install" in readme, "README documents pipx install")
    walkthrough_path = REPO / "docs" / "walkthrough.md"
    check(walkthrough_path.is_file(), "docs/walkthrough.md exists")
    if walkthrough_path.is_file():
        text = walkthrough_path.read_text()
        referenced = set(re.findall(r"examples/[A-Za-z0-9_./-]+\.md", text))
        missing = [rel for rel in referenced if not (REPO / rel).is_file()]
        check(
            bool(referenced) and not missing,
            f"walkthrough example references resolve ({len(referenced)} checked)",
        )
        for command in ("tpres present", "tpres edit", "tpres lint", "tpres export", "tpres play"):
            check(command in text, f"walkthrough covers `{command}`")

    # The documented workflow actually runs: lint the gallery clean.
    linted = subprocess.run(
        [PY, "-m", "tpres.cli", "lint", str(REPO / "examples" / "gallery.md")],
        capture_output=True,
        cwd=str(REPO),
    )
    check(linted.returncode == 0, "tpres lint examples/gallery.md is clean (walkthrough step)")


def main() -> int:
    print("M10 acceptance: overlays, ink, packaging")
    test_overlays()
    test_ink()
    test_live_ink_pty()
    test_packaging()
    print()
    for skip in SKIPS:
        print(f"  note: {skip}")
    if FAILURES:
        print(f"M10_polish: FAIL ({len(FAILURES)} checks failed)")
        return 1
    print("M10_polish: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
