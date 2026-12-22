"""Unit tests for the deterministic export run (FR-RECORD-02, NFR-05)."""

from __future__ import annotations

import io
import json

import pytest

from tpres.deck.parser import parse_text
from tpres.gfx.detect import GfxSupport
from tpres.record.export import (
    export_deck,
    parse_fps,
    parse_hold,
    parse_size,
)
from tpres.record.replay import read_cast, replay_snapshots

HALFBLOCK = GfxSupport(protocol="halfblock", truecolor=True)

TWO_SLIDES = """---
title: Export Deck
style: default
---

## Slide One

first body

---

<!-- tpres transition=fade dur=300 -->

## Slide Two

second body
"""


def _export(text: str = TWO_SLIDES, **kwargs) -> bytes:
    deck = parse_text(text, file="export.md")
    buf = io.BytesIO()
    options = {"width": 40, "height": 12, "fps": 10, "hold_s": 0.5, "gfx": HALFBLOCK}
    options.update(kwargs)
    export_deck(deck, buf, **options)
    return buf.getvalue()


class TestOptionParsing:
    @pytest.mark.parametrize(
        "text, expected",
        [("80x24", (80, 24)), ("100X50", (100, 50)), (" 60x20 ", (60, 20))],
    )
    def test_parse_size_valid(self, text: str, expected: tuple[int, int]) -> None:
        assert parse_size(text) == expected

    @pytest.mark.parametrize("text", ["", "80", "80*", "axb", "0x24", "80x0", "-8x24"])
    def test_parse_size_invalid(self, text: str) -> None:
        with pytest.raises(ValueError):
            parse_size(text)

    @pytest.mark.parametrize(
        "text, expected",
        [("5", 5.0), ("5s", 5.0), ("0.5", 0.5), ("0.5s", 0.5), ("500ms", 0.5), ("0", 0.0)],
    )
    def test_parse_hold_valid(self, text: str, expected: float) -> None:
        assert parse_hold(text) == pytest.approx(expected)

    @pytest.mark.parametrize("text", ["banana", "-1s", "s", "1..2"])
    def test_parse_hold_invalid(self, text: str) -> None:
        with pytest.raises(ValueError):
            parse_hold(text)

    def test_parse_fps_bounds(self) -> None:
        assert parse_fps(30) == 30
        with pytest.raises(ValueError):
            parse_fps(0)
        with pytest.raises(ValueError):
            parse_fps(241)


class TestExportDeck:
    def test_header_matches_the_virtual_size(self) -> None:
        header, _ = read_cast(io.BytesIO(_export()))
        assert (header.width, header.height) == (40, 12)
        assert header.version == 2
        assert header.title == "Export Deck"

    def test_cli_size_overrides_frontmatter_size(self) -> None:
        text = "---\ntitle: S\nsize: 100x50\n---\n\n# One\n"
        header, _ = read_cast(io.BytesIO(_export(text, width=40, height=12)))
        assert (header.width, header.height) == (40, 12)

    def test_frame_0_is_a_full_repaint(self) -> None:
        _, events = read_cast(io.BytesIO(_export()))
        assert events[0].t == 0.0
        assert str(events[0].data).startswith("\x1b[2J\x1b[H")

    def test_event_times_are_monotonic_and_grid_paced(self) -> None:
        _, events = read_cast(io.BytesIO(_export(fps=10)))
        times = [event.t for event in events]
        assert times == sorted(times)
        # 10 fps → every grid step is a multiple of 0.1 s (float tolerance).
        for t in times:
            assert abs(t * 10 - round(t * 10)) < 1e-6

    def test_hold_extends_the_recording(self) -> None:
        _, short = read_cast(io.BytesIO(_export(hold_s=0.1)))
        _, long = read_cast(io.BytesIO(_export(hold_s=2.0)))
        assert long[-1].t > short[-1].t + 1.0

    def test_transitions_are_sampled_on_the_frame_grid(self) -> None:
        # Slide Two enters with a 300 ms slide-left at 10 fps → the animation
        # is sampled on the 100 ms frame grid between the two settled slides
        # (FR-RECORD-02). The same deck with `cut` emits only the settled
        # frames. (A `fade` of two same-colored slides is a cell-level no-op
        # between glyph switches, so the positional transition is the honest
        # grid-pacing probe here.)
        cut_deck = TWO_SLIDES.replace("transition=fade dur=300", "transition=cut")
        slide_deck = TWO_SLIDES.replace("transition=fade dur=300", "transition=slide-left dur=300")
        _, cut_events = read_cast(io.BytesIO(_export(cut_deck, fps=10)))
        _, slide_events = read_cast(io.BytesIO(_export(slide_deck, fps=10)))
        assert len(cut_events) == 2
        assert len(slide_events) > len(cut_events)
        # Every event lands on the 100 ms grid.
        for event in slide_events:
            assert abs(event.t * 10 - round(event.t * 10)) < 1e-6

    def test_deterministic_across_runs(self) -> None:
        assert _export() == _export()

    def test_single_slide_deck(self) -> None:
        raw = _export("---\ntitle: Solo\n---\n\n# Only\n")
        _, events = read_cast(io.BytesIO(raw))
        assert events  # at least the frame-0 repaint
        assert all(event.t >= 0.0 for event in events)

    def test_result_reports_frames_and_duration(self) -> None:
        from tpres.record.export import export_deck as run

        deck = parse_text(TWO_SLIDES, file="export.md")
        result = run(deck, io.BytesIO(), width=40, height=12, fps=10, hold_s=0.5, gfx=HALFBLOCK)
        assert result.frames >= 2
        assert (result.width, result.height) == (40, 12)
        assert result.duration_s >= 1.0  # two holds of 0.5 s each

    def test_file_output_writes_the_cast(self, tmp_path) -> None:
        from tpres.record.export import export_deck as run

        deck = parse_text(TWO_SLIDES, file="export.md")
        path = tmp_path / "out.cast"
        result = run(deck, path, width=40, height=12, fps=10, hold_s=0.1, gfx=HALFBLOCK)
        assert result.output == str(path)
        header, events = read_cast(path)
        assert header.width == 40
        assert events

    def test_typewriter_fragments_produce_progressive_frames(self) -> None:
        text = """---
title: Frag
---

<!-- tpres anim=typewriter delay=0 dur=400 -->

## Typed heading
"""
        _, events = read_cast(io.BytesIO(_export(text, fps=10, hold_s=0.2)))
        assert len(events) >= 3  # the typewriter reveals progressively

    def test_protocol_payloads_ride_the_cast(self) -> None:
        # A forced non-halfblock protocol (FR-RENDER-04) must not break the
        # writer: payloads are plain bytes inside JSON strings (FR-RECORD-03).
        from tpres.record.export import export_deck as run

        deck = parse_text(TWO_SLIDES, file="export.md")
        buf = io.BytesIO()
        gfx = GfxSupport(protocol="iterm2", truecolor=True)
        run(deck, buf, width=40, height=12, fps=10, hold_s=0.1, gfx=gfx)
        header, events = read_cast(io.BytesIO(buf.getvalue()))
        assert header.width == 40
        assert events


class TestReplayRoundTrip:
    def test_export_then_replay_reproduces_each_slide(self) -> None:
        """FR-RECORD-05: the recorded stream, replayed through the virtual
        terminal, shows every slide exactly as the renderer drew it —
        characters *and* SGR colors against a direct render."""
        from tpres.present.session import Session
        from tpres.record.replay import diff_against, replay_terminal

        raw = _export(width=40, height=12, fps=10, hold_s=0.3)
        _, snapshots = replay_snapshots(io.BytesIO(raw))
        assert snapshots
        one = [grid for _, grid in snapshots if "first body" in grid]
        two = [grid for _, grid in snapshots if "second body" in grid]
        assert one, "slide one appears in the replay"
        assert two, "slide two appears in the replay"

        # The final replayed terminal state must be cell-identical (chars +
        # SGR) to a direct render of the last slide at the same size.
        session = Session(
            parse_text(TWO_SLIDES, file="export.md"),
            width=40,
            height=12,
            gfx=HALFBLOCK,
        )
        session.feed_key("n")
        settled = session._renderer.render(
            session.deck, session.deck.slides[1], 1, style_name="default"
        )
        _, terminal = replay_terminal(io.BytesIO(raw))
        assert diff_against(terminal, settled) == []
        assert settled.text_grid() in two

    def test_cast_is_valid_ndjson_throughout(self) -> None:
        raw = _export().decode("utf-8")
        lines = raw.splitlines()
        assert lines[0].startswith("{")
        for line in lines:
            json.loads(line)
