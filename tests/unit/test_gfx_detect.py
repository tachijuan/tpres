"""Unit tests for capability detection (FR-RENDER-04, NFR-04, FR-RENDER-02)."""

from __future__ import annotations

from tpres.gfx.detect import PROTOCOL_CHAIN, GfxSupport, detect_gfx, detect_truecolor


class TestDetection:
    def test_unknown_terminal_defaults_halfblock(self) -> None:
        gfx = detect_gfx(env={}, size=(80, 24))
        assert gfx.protocol == "halfblock"
        assert not gfx.forced

    def test_term_program_heuristics(self) -> None:
        cases = {
            "iTerm.app": "iterm2",
            "WezTerm": "kitty",
            "kitty": "kitty",
            "Ghostty": "kitty",
            "vscode": "iterm2",
        }
        for term_program, expected in cases.items():
            gfx = detect_gfx(env={"TERM_PROGRAM": term_program}, size=(80, 24))
            assert gfx.protocol == expected, term_program

    def test_tpres_gfx_forces_each_path(self) -> None:
        for name in ("iterm2", "kitty", "sixel", "halfblock"):
            gfx = detect_gfx(env={"TPRES_GFX": name}, size=(80, 24))
            assert gfx.protocol == name
            assert gfx.forced

    def test_tpres_gfx_beats_term_program(self) -> None:
        gfx = detect_gfx(env={"TERM_PROGRAM": "iTerm.app", "TPRES_GFX": "sixel"}, size=(80, 24))
        assert gfx.protocol == "sixel"

    def test_unknown_tpres_gfx_degrades_to_halfblock(self) -> None:
        gfx = detect_gfx(env={"TPRES_GFX": "telepathy"}, size=(80, 24))
        assert gfx.protocol == "halfblock"

    def test_tmux_detected(self) -> None:
        gfx = detect_gfx(env={"TMUX": "/tmp/sock,1,0"}, size=(80, 24))
        assert gfx.tmux

    def test_tmux_masks_term_program_probes_iterm(self) -> None:
        """Inside tmux, TERM_PROGRAM=tmux; probe ITERM_SESSION_ID to detect iTerm2."""
        env = {
            "TMUX": "/tmp/tmux-501/default,123,0",
            "TERM_PROGRAM": "tmux",
            "ITERM_SESSION_ID": "w0t0p0:12345678-1234-1234-1234-123456789012",
        }
        support = detect_gfx(env=env)
        assert support.protocol == "iterm2"
        assert support.tmux is True

    def test_tmux_probes_wezterm(self) -> None:
        """Inside tmux, probe WEZTERM_PANE to detect WezTerm."""
        env = {
            "TMUX": "/tmp/tmux-501/default,123,0",
            "TERM_PROGRAM": "tmux",
            "WEZTERM_PANE": "0",
        }
        support = detect_gfx(env=env)
        assert support.protocol == "kitty"
        assert support.tmux is True

    def test_tmux_probes_kitty(self) -> None:
        """Inside tmux, probe KITTY_WINDOW_ID to detect kitty."""
        env = {
            "TMUX": "/tmp/tmux-501/default,123,0",
            "TERM_PROGRAM": "tmux",
            "KITTY_WINDOW_ID": "1",
        }
        support = detect_gfx(env=env)
        assert support.protocol == "kitty"

    def test_empty_term_program_probes_fallbacks(self) -> None:
        """When TERM_PROGRAM is empty, probe fallback variables (SSH/remote sessions)."""
        # iTerm2 via SSH: TERM_PROGRAM empty, but ITERM_SESSION_ID set
        env = {
            "TERM_PROGRAM": "",
            "ITERM_SESSION_ID": "w0t0p0:12345678-1234-1234-1234-123456789012",
        }
        support = detect_gfx(env=env)
        assert support.protocol == "iterm2"

    def test_empty_term_program_lc_terminal(self) -> None:
        """When TERM_PROGRAM is empty, probe LC_TERMINAL."""
        env = {
            "TERM_PROGRAM": "",
            "LC_TERMINAL": "iTerm2",
        }
        support = detect_gfx(env=env)
        assert support.protocol == "iterm2"

    def test_empty_term_program_no_probes(self) -> None:
        """When TERM_PROGRAM is empty and no fallback vars set, default to halfblock."""
        env = {"TERM_PROGRAM": ""}
        support = detect_gfx(env=env)
        assert support.protocol == "halfblock"

    def test_size_recorded(self) -> None:
        gfx = detect_gfx(env={}, size=(120, 40))
        assert (gfx.width, gfx.height) == (120, 40)

    def test_chain_order_matches_requirements(self) -> None:
        assert PROTOCOL_CHAIN == ("iterm2", "kitty", "sixel", "halfblock")


class TestTruecolor:
    def test_colorterm_truecolor(self) -> None:
        assert detect_truecolor({"COLORTERM": "truecolor"})

    def test_256color_without_colorterm_degrades(self) -> None:
        assert not detect_truecolor({"TERM": "xterm-256color"})

    def test_256color_with_colorterm_stays_truecolor(self) -> None:
        assert detect_truecolor({"TERM": "xterm-256color", "COLORTERM": "24bit"})

    def test_known_programs_stay_truecolor(self) -> None:
        assert detect_truecolor({"TERM": "xterm-256color"}, "kitty")

    def test_unknown_defaults_truecolor(self) -> None:
        assert detect_truecolor({})

    def test_gfx_support_default(self) -> None:
        gfx = GfxSupport()
        assert gfx.protocol == "halfblock" and gfx.truecolor
