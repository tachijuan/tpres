"""Unit tests for `tpres diag terminal` (FR-CLI-03, FR-CLI-02)."""

from __future__ import annotations

import pytest

from tpres.cli import main


class TestDiagTerminal:
    def test_reports_all_capability_fields(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        monkeypatch.setenv("TERM_PROGRAM", "iTerm.app")
        monkeypatch.setenv("COLORTERM", "truecolor")
        monkeypatch.setenv("TMUX", "/tmp/tmux,1,0")
        monkeypatch.delenv("TPRES_GFX", raising=False)
        assert main(["diag", "terminal"]) == 0
        out = capsys.readouterr().out
        assert "size:" in out
        assert "truecolor: yes" in out
        assert "protocol: iterm2" in out
        assert "protocol chain: iterm2 -> kitty -> sixel -> halfblock" in out
        assert "tmux: yes" in out
        assert "TERM_PROGRAM: iTerm.app" in out

    def test_tpres_gfx_forced_is_reported(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        monkeypatch.setenv("TPRES_GFX", "sixel")
        monkeypatch.delenv("TERM_PROGRAM", raising=False)
        assert main(["diag", "terminal"]) == 0
        out = capsys.readouterr().out
        assert "protocol: sixel (forced by TPRES_GFX)" in out
        assert "TERM_PROGRAM: (unset)" in out

    def test_256color_degradation_reported(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        monkeypatch.setenv("TERM", "xterm-256color")
        monkeypatch.delenv("COLORTERM", raising=False)
        monkeypatch.delenv("TERM_PROGRAM", raising=False)
        monkeypatch.delenv("TPRES_GFX", raising=False)
        monkeypatch.delenv("TMUX", raising=False)
        assert main(["diag", "terminal"]) == 0
        assert "truecolor: no" in capsys.readouterr().out

    def test_diag_diagrams_lists_plugins_and_chain(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
    ) -> None:
        # FR-DIAGRAM-06: plugins, availability, and the active protocol chain.
        from tpres.diagrams.registry import reset_default_registry

        monkeypatch.delenv("TPRES_GFX", raising=False)
        reset_default_registry()
        try:
            assert main(["diag", "diagrams"]) == 0
            out = capsys.readouterr().out
            for plugin in ("d2", "mermaid", "latex", "chemistry"):
                assert f"  {plugin}:" in out
            assert "available" in out  # availability is always reported
            assert "[fences: d2]" in out
            assert "protocol chain: iterm2 -> kitty -> sixel -> halfblock" in out
            assert "active protocol:" in out
            assert "cache:" in out
        finally:
            reset_default_registry()
