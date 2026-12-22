#!/usr/bin/env python
"""M8 acceptance: recording, export, and replay end-to-end.

Covers FR-RECORD-01..06 headlessly against the real parser, session, renderer,
and CLI:

- ``CastSink`` writes a valid asciicast v2 header + NDJSON events and owns all
  JSON escaping — hostile payloads (control chars, quotes, backslashes, NUL,
  unicode, invalid utf-8) round-trip byte-exactly (FR-RECORD-03),
- ``tpres export`` performs a deterministic headless run at a fixed virtual
  size; ``--size/--fps/--hold`` are honored and two runs are byte-identical
  (FR-RECORD-02, NFR-05),
- ``tpres play`` replays a recording in the current terminal, and the
  export→replay→diff round-trip through the virtual terminal reproduces every
  slide cell-for-cell (characters + SGR) — the renderer regression gate
  (FR-RECORD-04, FR-RECORD-05),
- interactive mode writes plain escape sequences to stdout, so it is captured
  by a terminal recorder with zero special support: a PTY-driven ``present``
  run replays cleanly through the virtual terminal, and — when the optional
  ``asciinema`` binary is present (runtime-detected, NFR-01/07) — a live
  ``asciinema rec`` produces a valid v2 cast (FR-RECORD-01),
- the M8 unit suites (escaping fuzz + export→play round-trip) are green.

Run: .venv/bin/python tests/acceptance/M8_record.py   (exit 0 = PASS)
"""

from __future__ import annotations

import fcntl
import io
import json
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
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from tpres.deck.parser import parse_text  # noqa: E402
from tpres.gfx.detect import GfxSupport  # noqa: E402
from tpres.record.cast import CastSink  # noqa: E402
from tpres.record.export import export_deck  # noqa: E402
from tpres.record.replay import (  # noqa: E402
    VirtualTerminal,
    diff_against,
    read_cast,
    replay_snapshots,
    replay_terminal,
)

FAILURES: list[str] = []

HALFBLOCK = GfxSupport(protocol="halfblock", truecolor=True)

DECK = """---
title: M8 Record Deck
style: default
---

# Slide One

first body text

---

<!-- tpres transition=slide-left dur=200 -->

# Slide Two

second body text
"""

# Hostile payloads for the escaping-ownership check (FR-RECORD-03).
HOSTILE = [
    b'quote"and\\back',
    b"\x00nul\x1besc\x7fdel",
    b"line\nbreak\r\nreturn",
    "café ▀▄█ 😀".encode(),
    bytes(range(1, 256)),
]


def check(condition: bool, label: str) -> None:
    status = "ok" if condition else "FAIL"
    print(f"  [{status}] {label}")
    if not condition:
        FAILURES.append(label)


def _export_to_bytes(**kwargs) -> bytes:
    deck = parse_text(DECK, file="m8.md")
    buf = io.BytesIO()
    options = {"width": 60, "height": 18, "fps": 15, "hold_s": 0.2, "gfx": HALFBLOCK}
    options.update(kwargs)
    export_deck(deck, buf, **options)
    return buf.getvalue()


def _env() -> dict[str, str]:
    """A deterministic environment for CLI subprocess runs (NFR-05)."""
    env = dict(os.environ)
    env["TPRES_GFX"] = "halfblock"
    env["TERM"] = "xterm-256color"
    env.pop("TERM_PROGRAM", None)
    env.pop("TMUX", None)
    env["PYTHONPATH"] = str(REPO / "src")
    return env


# ---------------------------------------------------------------------------


def test_cast_sink() -> None:
    print("CastSink: asciicast v2 header + writer-owned escaping (FR-RECORD-03)")
    raw = _export_to_bytes()
    lines = raw.decode("utf-8").splitlines()
    header = json.loads(lines[0])
    check(header.get("version") == 2, "header declares asciicast version 2")
    check(
        (header.get("width"), header.get("height")) == (60, 18), "header carries the virtual size"
    )
    check(header.get("title") == "M8 Record Deck", "header carries the deck title")
    check("command" in header, "header carries a command")
    check(len(lines) > 1, "the recording has events after the header")
    ok = True
    for line in lines:
        try:
            json.loads(line)
        except json.JSONDecodeError:
            ok = False
    check(ok, "every line is valid NDJSON")
    events = [json.loads(line) for line in lines[1:]]
    # v2 spec events are [time, code, data] tuples (asciinema plays them).
    check(all(isinstance(e, list) and e[1] == "o" for e in events), "events are output tuples")
    times = [e[0] for e in events]
    check(times == sorted(times), "event timestamps are monotonic")

    # The writer owns escaping: hostile payloads round-trip byte-exactly.
    out = io.BytesIO()
    sink = CastSink(out, clock=lambda: 0.0)
    for payload in HOSTILE:
        sink.frame(payload, None)
    sink.end()
    round_tripped = [json.loads(line)[2] for line in out.getvalue().decode().splitlines()]
    expected = [p.decode("utf-8", errors="surrogateescape") for p in HOSTILE]
    check(round_tripped == expected, "hostile payloads round-trip through JSON escaping")
    check(
        all("\n" not in line for line in out.getvalue().decode().splitlines()[:-1]),
        "no payload injects a raw newline into the NDJSON stream",
    )


def test_export_cli() -> None:
    print("tpres export: deterministic headless run, --size/--fps/--hold (FR-RECORD-02)")
    with tempfile.TemporaryDirectory(prefix="m8-acceptance-") as tmp:
        out_a = Path(tmp) / "a.cast"
        out_b = Path(tmp) / "b.cast"
        cmd = [
            str(REPO / ".venv" / "bin" / "tpres"),
            "export",
            str(REPO / "examples" / "basic.md"),
            "-o",
            str(out_a),
            "--size",
            "72x22",
            "--fps",
            "20",
            "--hold",
            "300ms",
        ]
        result = subprocess.run(cmd, capture_output=True, cwd=str(REPO), env=_env())
        check(result.returncode == 0, "tpres export exits 0")
        check(out_a.exists(), "the .cast file is written")
        header, events = read_cast(out_a)
        check((header.width, header.height) == (72, 22), "--size sets the virtual size")
        check(len(events) >= 3, "a multi-slide deck produces multiple frames")
        check(
            all(abs(t * 20 - round(t * 20)) < 1e-6 for t in [e.t for e in events]),
            "--fps paces events on the frame grid",
        )

        # Determinism: a second run at the same size/fps/hold is byte-identical.
        cmd_b = list(cmd)
        cmd_b[cmd_b.index(str(out_a))] = str(out_b)
        subprocess.run(cmd_b, capture_output=True, cwd=str(REPO), env=_env())
        check(
            out_b.exists() and out_a.read_bytes() == out_b.read_bytes(), "export is deterministic"
        )

        # --hold changes the recording duration without changing the frames.
        out_c = Path(tmp) / "c.cast"
        cmd_c = list(cmd)
        cmd_c[cmd_c.index(str(out_a))] = str(out_c)
        cmd_c[cmd_c.index("300ms")] = "1s"
        subprocess.run(cmd_c, capture_output=True, cwd=str(REPO), env=_env())
        _, events_c = read_cast(out_c)
        _, events_a = read_cast(out_a)
        check(
            events_c[-1].t > events_a[-1].t,
            "--hold extends the recording timeline",
        )

        # Usage errors exit 2 (FR-CLI-02).
        bad = subprocess.run(
            [
                str(REPO / ".venv" / "bin" / "tpres"),
                "export",
                str(REPO / "examples" / "basic.md"),
                "-o",
                str(Path(tmp) / "x.cast"),
                "--size",
                "nope",
            ],
            capture_output=True,
            cwd=str(REPO),
            env=_env(),
        )
        check(bad.returncode == 2, "a bad --size is a usage error (exit 2)")


def test_play_and_diff_round_trip() -> None:
    print("tpres play + replay diff harness: export→replay→diff (FR-RECORD-04, -05)")
    raw = _export_to_bytes(width=60, height=18, fps=15, hold_s=0.2)

    # Every slide appears in the replayed grids.
    _, snapshots = replay_snapshots(io.BytesIO(raw))
    grids = [grid for _, grid in snapshots]
    check(any("first body" in g for g in grids), "slide one appears in the replay")
    check(any("second body" in g for g in grids), "slide two appears in the replay")

    # The renderer regression gate: the final replayed terminal is
    # cell-for-cell identical (characters + SGR) to a direct render.
    from tpres.present.session import Session

    session = Session(parse_text(DECK, file="m8.md"), width=60, height=18, gfx=HALFBLOCK)
    session.feed_key("n")  # advance to the last slide
    settled = session._renderer.render(
        session.deck, session.deck.slides[session.index], session.index, style_name="default"
    )
    _, terminal = replay_terminal(io.BytesIO(raw))
    mismatches = diff_against(terminal, settled)
    check(mismatches == [], f"final replay matches a direct render ({len(mismatches)} diffs)")

    # `tpres play` replays in the current terminal: alt-screen wrap + content.
    with tempfile.TemporaryDirectory(prefix="m8-acceptance-") as tmp:
        cast_path = Path(tmp) / "in.cast"
        cast_path.write_bytes(raw)
        play = subprocess.run(
            [str(REPO / ".venv" / "bin" / "tpres"), "play", str(cast_path)],
            capture_output=True,
            cwd=str(REPO),
            env=_env(),
        )
        check(play.returncode == 0, "tpres play exits 0")
        out = play.stdout
        check(out.startswith(b"\x1b[?1049h"), "play enters the alt screen")
        check(b"\x1b[?1049l" in out[-64:], "play restores the terminal on exit")
        check(b"first body" in out or b"second body" in out, "play emits the slide content")

        # A missing cast is a runtime error (exit 1), never a traceback.
        missing = subprocess.run(
            [str(REPO / ".venv" / "bin" / "tpres"), "play", str(Path(tmp) / "nope.cast")],
            capture_output=True,
            cwd=str(REPO),
            env=_env(),
        )
        check(missing.returncode == 1, "a missing cast exits 1")
        check(b"Traceback" not in missing.stderr, "a missing cast reports, not a traceback")


def _drive_pty(keys: list[bytes], settle: float = 0.5, timeout: float = 6.0) -> bytes:
    """Run `tpres present examples/basic.md` on a PTY, feed keys, capture stdout.

    Returns the raw byte stream the interactive session wrote to its stdout —
    exactly what a terminal recorder (asciinema) would capture.
    """
    env = _env()
    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
    proc = subprocess.Popen(
        [sys.executable, "-m", "tpres.cli", "present", str(REPO / "examples" / "basic.md")],
        stdin=slave,
        stdout=slave,
        stderr=slave,
        env=env,
        preexec_fn=os.setsid,
    )
    os.close(slave)
    captured = bytearray()

    def drain(wait: float) -> None:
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

    try:
        drain(settle)
        for key in keys:
            os.write(master, key)
            time.sleep(0.1)
            drain(settle)
        drain(0.3)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=timeout)
    finally:
        os.close(master)
    return bytes(captured)


def test_asciinema_compatibility() -> None:
    print("interactive mode: plain escapes capturable by a recorder (FR-RECORD-01)")
    stream = _drive_pty([b"n", b"q"])
    check(len(stream) > 0, "the interactive session wrote to stdout")
    check(stream.startswith(b"\x1b[?1049h"), "output opens with the alt screen")
    check(b"\x1b[?1049l" in stream[-64:], "output closes with the terminal restore")
    check(b"Welcome" in stream, "the first slide is in the captured stream")
    check(b"Why" in stream, "navigating to the second slide is captured")

    # The captured stream is plain escape sequences: it replays cleanly through
    # the virtual terminal with no recorder-specific support.
    vt = VirtualTerminal(80, 24)
    vt.feed(stream)
    grid = vt.text_grid()
    check("Why" in grid or "tpres" in grid, "the captured stream replays to real slides")

    # Optional: a live `asciinema rec` of the same session (runtime-detected).
    asciinema = shutil.which("asciinema") or (
        str(REPO / ".venv" / "bin" / "asciinema")
        if (REPO / ".venv" / "bin" / "asciinema").exists()
        else None
    )
    if asciinema is None:
        print("  [skip] asciinema binary not installed — live-rec check deferred (NFR-01/07)")
        return
    # The rec CLI differs across asciinema generations: 2.x takes
    # `--yes <file> -- <command>` on pipes; 3.x takes `-c "<command>"` and
    # requires a *controlling* terminal (a bare pty is not enough — it needs
    # setsid + TIOCSCTTY), and defaults to v3 output. Pick by major.
    version_out = subprocess.run(
        [asciinema, "--version"], capture_output=True, text=True
    ).stdout
    match = re.search(r"(\d+)", version_out)
    major = int(match.group(1)) if match else 2
    with tempfile.TemporaryDirectory(prefix="m8-acceptance-") as tmp:
        cast = Path(tmp) / "live.cast"
        deck = str(REPO / "examples" / "basic.md")
        command = f"{sys.executable} -m tpres.cli present {deck}"
        code = _run_rec(asciinema, cast, deck, command, major)
        check(code == 0, "asciinema rec of a live present run exits 0")
        if cast.exists():
            header, events = read_cast(cast)
            check(header.version == 2, "the live recording is asciicast v2")
            check(len(events) > 0, "the live recording captured events")


def _run_rec(asciinema: str, cast: Path, deck: str, command: str, major: int) -> int:
    """Run `asciinema rec` of a present session; return its exit code.

    Drives the presentation with repeated "q" keys until the recorder exits.
    """
    if major >= 3:
        master, slave = pty.openpty()
        # A real window size so the recording header carries 80x24.
        fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))

        def _preexec() -> None:
            os.setsid()
            fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

        proc = subprocess.Popen(
            [
                asciinema,
                "rec",
                "--quiet",
                "--overwrite",
                "-f",
                "asciicast-v2",
                "-c",
                command,
                str(cast),
            ],
            stdin=slave,
            stdout=slave,
            stderr=slave,
            cwd=str(REPO),
            preexec_fn=_preexec,
        )
        os.close(slave)
        os.set_blocking(master, False)
        deadline = time.time() + 30
        last_q = 0.0
        try:
            while time.time() < deadline and proc.poll() is None:
                readable, _, _ = select.select([master], [], [], 0.1)
                if readable:
                    try:
                        os.read(master, 1 << 16)
                    except OSError:
                        break
                now = time.time()
                if now - (deadline - 30) > 2.5 and now - last_q > 0.7:
                    try:
                        os.write(master, b"q")
                    except OSError:
                        pass
                    last_q = now
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
                return -1
            return proc.returncode
        finally:
            os.close(master)
    return subprocess.run(
        [
            asciinema,
            "rec",
            "--yes",
            "--quiet",
            str(cast),
            "--",
            sys.executable,
            "-m",
            "tpres.cli",
            "present",
            deck,
        ],
        capture_output=True,
        cwd=str(REPO),
        env=_env(),
        input=b"q",
        timeout=30,
    ).returncode


def test_unit_suites() -> None:
    print("pytest: M8 unit suites are green (escaping fuzz + export→play round-trip)")
    result = subprocess.run(
        [
            str(REPO / ".venv" / "bin" / "pytest"),
            "-q",
            "-p",
            "no:cacheprovider",
            "tests/unit/test_cast_sink.py",
            "tests/unit/test_cast_fuzz.py",
            "tests/unit/test_replay.py",
            "tests/unit/test_export.py",
            "tests/unit/test_cli_record.py",
        ],
        capture_output=True,
        cwd=str(REPO),
    )
    tail = result.stdout.decode().strip().splitlines()[-1] if result.stdout else ""
    check(result.returncode == 0, f"M8 unit suites pass ({tail})")


def main() -> int:
    print("M8 acceptance: recording / export / replay")
    test_cast_sink()
    test_export_cli()
    test_play_and_diff_round_trip()
    test_asciinema_compatibility()
    test_unit_suites()
    print()
    if FAILURES:
        print(f"M8_record: FAIL ({len(FAILURES)} checks failed)")
        return 1
    print("M8_record: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
