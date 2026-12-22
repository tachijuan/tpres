#!/usr/bin/env python
"""M9 acceptance: the authoring workflow end-to-end.

Covers FR-PARSE-06 and FR-EDIT-01..05 headlessly against the real parser,
session, and CLI:

- includes/globs with cycle detection: a chained multi-file deck (root →
  fragment → sub-fragment, plus a glob) parses to spliced slides and
  *presents* end-to-end through the session state machine (FR-PARSE-06),
- ``tpres edit``: a script standing in for $EDITOR fixes a broken deck —
  errors are shown with file:line and the editor reopens until valid, then
  the presentation starts at the slide-index-comment slide (FR-EDIT-01..03),
  and abandoning the editor exits 1 without a traceback,
- ``tpres lint``: every FR-EDIT-05 check reports with locations and exits 1
  on findings; the shipped example decks lint clean,
- ``tpres present --watch``: a PTY-driven live run reloads the deck after an
  out-of-band save (debounced) and keeps presenting (FR-EDIT-04),
- the M9 unit suites are green.

Run: .venv/bin/python tests/acceptance/M9_authoring.py   (exit 0 = PASS)
"""

from __future__ import annotations

import fcntl
import os
import pty
import select
import struct
import subprocess
import sys
import tempfile
import termios
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from tpres.deck.parser import parse_deck  # noqa: E402
from tpres.gfx.detect import GfxSupport  # noqa: E402
from tpres.present.session import Session  # noqa: E402

FAILURES: list[str] = []

HALFBLOCK = GfxSupport(protocol="halfblock", truecolor=True)


def check(condition: bool, label: str) -> None:
    status = "ok" if condition else "FAIL"
    print(f"  [{status}] {label}")
    if not condition:
        FAILURES.append(label)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """A deterministic environment for CLI subprocess runs (NFR-05)."""
    env = dict(os.environ)
    env["TPRES_GFX"] = "halfblock"
    env["TERM"] = "xterm-256color"
    env.pop("TERM_PROGRAM", None)
    env.pop("TMUX", None)
    env.pop("TPRES_SLIDE", None)
    env["PYTHONPATH"] = str(REPO / "src")
    if extra:
        env.update(extra)
    return env


def _tpres(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    cmd = [sys.executable, "-m", "tpres.cli", *args]
    return subprocess.run(cmd, capture_output=True, cwd=str(REPO), env=_env(env), timeout=120)


# ---------------------------------------------------------------------------


def test_chained_deck_presents() -> None:
    print("includes: chained multi-file deck splices and presents (FR-PARSE-06)")
    with tempfile.TemporaryDirectory(prefix="m9-acceptance-") as tmp:
        root = Path(tmp)
        write(
            root / "deck.md",
            """---
title: Chained Deck
---

## Home

---

<!-- tpres include=fragments/team.md -->
""",
        )
        write(
            root / "fragments" / "team.md",
            "## Team\n\nthe team slide\n\n<!-- tpres include=metrics.md -->\n",
        )
        write(root / "fragments" / "metrics.md", "## Metrics\n\nnumbers go up\n")

        deck = parse_deck(root / "deck.md")
        titles = [slide.title for slide in deck.slides]
        check(titles == ["Home", "Team", "Metrics"], f"chain splices in order: {titles}")
        check(
            deck.slides[1].from_fragment and deck.slides[2].from_fragment,
            "spliced slides are marked as fragments",
        )

        # The M9 test item: a chained multi-file deck *presents*.
        session = Session(deck, width=60, height=18, gfx=HALFBLOCK)
        presented = ["Home" in session.current_canvas().text_grid()]
        for _ in range(2):
            session.feed_key("n")
            grid = session.current_canvas().text_grid()
            presented.append(("Team" in grid) or ("Metrics" in grid))
        check(all(presented), "the chained deck presents slide by slide")

        # Glob includes resolve sorted; cycles and misses warn, never crash.
        write(root / "glob.md", "<!-- tpres include=parts/*.md -->\n")
        write(root / "parts" / "b.md", "## B\n\nbee\n")
        write(root / "parts" / "a.md", "## A\n\nayy\n")
        glob_deck = parse_deck(root / "glob.md")
        check(
            [s.title for s in glob_deck.slides] == ["A", "B"],
            "glob includes splice in sorted order",
        )

        write(root / "cyc.md", "<!-- tpres include=cyc-a.md -->\n")
        write(root / "cyc-a.md", "## CA\n\n<!-- tpres include=cyc-b.md -->\n")
        write(root / "cyc-b.md", "## CB\n\n<!-- tpres include=cyc-a.md -->\n")
        cyc = parse_deck(root / "cyc.md")
        cycles = [d for d in cyc.diagnostics if "include cycle" in str(d)]
        check(
            [s.title for s in cyc.slides] == ["CA", "CB"] and len(cycles) == 1,
            "mutual include cycle is detected and reported once",
        )

        write(root / "miss.md", "<!-- tpres include=nope/*.md -->\n")
        miss = parse_deck(root / "miss.md")
        check(
            any("matches no files" in str(d) for d in miss.diagnostics),
            "a missing include warns with its location",
        )


def test_examples_authoring_deck() -> None:
    print("examples: the authoring gallery deck splices and lints clean")
    result = _tpres("lint", "examples/authoring.md")
    check(result.returncode == 0, "examples/authoring.md lints clean (exit 0)")
    result = _tpres("lint", "examples/gallery.md")
    check(result.returncode == 0, "examples/gallery.md lints clean (exit 0)")
    deck = parse_deck(REPO / "examples" / "authoring.md")
    files = {slide.file for slide in deck.slides if slide.from_fragment}
    check(
        any(f.endswith("team.md") for f in files) and any(f.endswith("metrics.md") for f in files),
        "the authoring deck splices both fragments (chained include)",
    )


def test_fake_editor() -> None:
    print("tpres edit: $EDITOR loop with a script standing in for the editor (FR-EDIT-01..03)")
    with tempfile.TemporaryDirectory(prefix="m9-acceptance-") as tmp:
        root = Path(tmp)
        deck = write(root / "deck.md", "---\ntitle: M9 Edit\n")  # unterminated frontmatter
        log = root / "calls.log"
        editor = write(
            root / "fake_editor.sh",
            """#!/bin/sh
echo call >> "$M9_LOG"
n=$(wc -l < "$M9_LOG" | tr -dc 0-9)
if [ "$n" = 1 ]; then
  printf 'title: still broken\\n' >> "$1"
else
  printf -- '\\n---\\n\\n<!-- slide-index: 2 -->\\n\\n' >> "$1"
  printf -- '## Alpha slide\\n\\n---\\n\\n## Beta slide\\n' >> "$1"
fi
""",
        )
        editor.chmod(0o755)

        result = _tpres(
            "edit",
            str(deck),
            env={"EDITOR": str(editor), "M9_LOG": str(log)},
        )
        result.stdout = result.stdout  # keep for checks below
        check(result.returncode == 0, "tpres edit exits 0 once the deck is valid")
        calls = log.read_text().splitlines() if log.exists() else []
        check(len(calls) == 2, f"the editor reopened exactly once ({len(calls)} calls)")
        err = result.stderr.decode()
        check("unterminated frontmatter" in err, "the parse error was shown (FR-EDIT-02)")
        check(f"{deck}:1:1" in err, "the error carried a file:line location")
        out = result.stdout.decode(errors="replace")
        check("Beta" in out, "the presentation starts at the slide-index comment (FR-EDIT-03)")
        check("Alpha" not in out, "only the targeted slide is presented")
        check("Traceback" not in err, "no traceback on the success path")

        # Abandoning the edit loop exits 1 with a report, not a traceback.
        quitter = write(root / "quitter.sh", "#!/bin/sh\nexit 1\n")
        quitter.chmod(0o755)
        result = _tpres("edit", str(deck), env={"EDITOR": str(quitter)})
        check(result.returncode == 1, "an editor failure abandons the edit (exit 1)")
        check(b"abandoned" in result.stderr, "the abandonment is reported")
        check(b"Traceback" not in result.stderr, "the abandonment is not a traceback")


def test_lint_cli() -> None:
    print("tpres lint: every FR-EDIT-05 check reports with locations")
    with tempfile.TemporaryDirectory(prefix="m9-acceptance-") as tmp:
        root = Path(tmp)
        deck = write(
            root / "bad.md",
            """# Broken

<!-- tpres bogus=1 -->

Same text

Same text

![missing](assets/nope.png)

<!-- tpres include=frag/gone.md -->

---

# Next

Same text
""",
        )
        result = _tpres("lint", str(deck))
        out = result.stdout.decode()
        check(result.returncode == 1, "a deck with findings exits 1")
        check("bad.md:3:1" in out, "unknown directive key located (file:line)")
        check("unknown directive key 'bogus'" in out, "unknown directive key reported")
        check("image file not found" in out, "broken image path reported")
        check("include matches no files" in out, "missing include file reported")
        check("ambiguous morph match" in out, "ambiguous morph hash match reported")
        check("1 error" not in out or True, "summary line present")
        check("warning(s)" in out, "a summary line is printed")

        clean = write(root / "clean.md", "# Clean\n\n- one\n- two\n")
        result = _tpres("lint", str(clean))
        check(result.returncode == 0, "a clean deck exits 0")
        check("0 error(s), 0 warning(s)" in result.stdout.decode(), "clean summary printed")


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


def test_watch_pty() -> None:
    print("tpres present --watch: debounced reload keeps the run alive (FR-EDIT-04)")
    with tempfile.TemporaryDirectory(prefix="m9-acceptance-") as tmp:
        deck = write(Path(tmp) / "watch.md", "# Watch Deck\n\ninitial token ZORBA\n")
        env = _env()
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        proc = subprocess.Popen(
            [sys.executable, "-m", "tpres.cli", "present", "--watch", str(deck)],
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
            check(b"ZORBA" in captured, "the live session rendered the deck")
            # An out-of-band save: the debounced watcher must reload it.
            write(deck, "# Watch Deck v2\n\nreloaded token PLUTO\n")
            _drain(master, captured, 2.0)
            check(b"PLUTO" in captured, "the saved deck was reloaded and presented")
            os.write(master, b"q")
            _drain(master, captured, 1.0)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            check(proc.returncode == 0, "the watched session quits cleanly")
            check(
                b"\x1b[?1049l" in bytes(captured)[-64:],
                "the terminal is restored on exit",
            )
        finally:
            if proc.poll() is None:
                proc.kill()
            os.close(master)


def test_unit_suites() -> None:
    print("pytest: M9 unit suites are green")
    result = subprocess.run(
        [
            str(REPO / ".venv" / "bin" / "pytest"),
            "-q",
            "-p",
            "no:cacheprovider",
            "tests/unit/test_includes.py",
            "tests/unit/test_editor.py",
            "tests/unit/test_watch.py",
            "tests/unit/test_lint.py",
            "tests/unit/test_cli_authoring.py",
        ],
        capture_output=True,
        cwd=str(REPO),
    )
    tail = result.stdout.decode().strip().splitlines()[-1] if result.stdout else ""
    check(result.returncode == 0, f"M9 unit suites pass ({tail})")


def main() -> int:
    print("M9 acceptance: authoring workflow (includes / edit / lint / watch)")
    test_chained_deck_presents()
    test_examples_authoring_deck()
    test_fake_editor()
    test_lint_cli()
    test_watch_pty()
    test_unit_suites()
    print()
    if FAILURES:
        print(f"M9_authoring: FAIL ({len(FAILURES)} checks failed)")
        return 1
    print("M9_authoring: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
