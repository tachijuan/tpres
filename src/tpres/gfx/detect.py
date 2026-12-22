"""Terminal capability detection (FR-RENDER-04, NFR-04, FR-CLI-03).

Detection is environment/``TERM_PROGRAM`` heuristics — no terminal queries,
so it is deterministic and testable. ``TPRES_GFX=sixel|kitty|iterm2|halfblock``
forces a path (tests, and users on misdetected terminals); unknown terminals
default to half-block (the safe path that works everywhere, FR-RENDER-03).
When ``$TMUX`` is set, protocol payloads must be wrapped in tmux passthrough
(``ESC _ ... ESC \\`` family — see :func:`tpres.gfx.protocol.passthrough`).

FR-RENDER-02: truecolor throughout; degrade to 256 colors only when the
terminal *reports* no truecolor support (``TERM=*256color`` without a
``COLORTERM=truecolor``/``24bit`` claim).
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Mapping
from dataclasses import dataclass

# Protocol negotiation order (REQUIREMENTS §5): iterm2 → kitty → sixel →
# half-block. ``tpres diag terminal`` reports this chain (FR-CLI-03).
PROTOCOL_CHAIN: tuple[str, ...] = ("iterm2", "kitty", "sixel", "halfblock")

# TERM_PROGRAM → best protocol (REQUIREMENTS §5 compatibility matrix).
_TERM_PROGRAM_PROTOCOL: dict[str, str] = {
    "iTerm.app": "iterm2",
    "WezTerm": "kitty",
    "kitty": "kitty",
    "Ghostty": "kitty",
    "vscode": "iterm2",  # VS Code integrated terminal (matrix: iterm2 only)
}

# When running inside tmux, TERM_PROGRAM becomes "tmux", masking the real
# terminal. Probe common terminal signals that survive tmux wrapping.
def _detect_via_tmux(environment: Mapping[str, str]) -> str | None:
    """Detect the host terminal when TERM_PROGRAM=tmux masks it."""
    # WezTerm sets WEZTERM_PANE
    if environment.get("WEZTERM_PANE"):
        return "kitty"
    # kitty/Kitty-based terminals: KITTY_WINDOW_ID (though not always exported)
    if environment.get("KITTY_WINDOW_ID"):
        return "kitty"
    # iTerm2 sets ITERM_SESSION_ID
    if environment.get("ITERM_SESSION_ID"):
        return "iterm2"
    # Ghostty: no specific env var yet; falls through to halfblock
    return None

# TERM_PROGRAMs known to support truecolor even without COLORTERM set.
_TRUECOLOR_PROGRAMS = frozenset(_TERM_PROGRAM_PROTOCOL)


@dataclass(frozen=True)
class GfxSupport:
    """Detected (or forced) terminal graphics capabilities (FR-RENDER-04)."""

    protocol: str = "halfblock"
    truecolor: bool = True
    tmux: bool = False
    term_program: str = ""
    width: int = 80
    height: int = 24
    forced: bool = False  # TPRES_GFX overrode detection


def detect_gfx(
    env: Mapping[str, str] | None = None,
    size: tuple[int, int] | None = None,
) -> GfxSupport:
    """Detect terminal graphics support from the environment (FR-RENDER-04).

    *env* defaults to ``os.environ`` and *size* to a best-effort terminal
    query (``shutil.get_terminal_size``) — both injectable for tests and for
    deterministic headless runs (NFR-05).
    """
    environment = os.environ if env is None else env
    term_program = environment.get("TERM_PROGRAM", "")
    tmux = bool(environment.get("TMUX"))

    forced = environment.get("TPRES_GFX", "").strip().lower()
    if forced:
        # FR-RENDER-04: TPRES_GFX forces a path; an unknown value degrades to
        # half-block (NFR-07) rather than failing.
        protocol = forced if forced in PROTOCOL_CHAIN else "halfblock"
    elif term_program == "tmux" or (tmux and term_program not in _TERM_PROGRAM_PROTOCOL):
        # Inside tmux, TERM_PROGRAM may be masked; probe for the real terminal.
        protocol = _detect_via_tmux(environment) or "halfblock"
    else:
        protocol = _TERM_PROGRAM_PROTOCOL.get(term_program, "halfblock")

    if size is None:
        columns, lines = shutil.get_terminal_size(fallback=(80, 24))
        size = (columns, lines)

    return GfxSupport(
        protocol=protocol,
        truecolor=detect_truecolor(environment, term_program),
        tmux=tmux,
        term_program=term_program,
        width=size[0],
        height=size[1],
        forced=bool(forced),
    )


def detect_truecolor(env: Mapping[str, str], term_program: str = "") -> bool:
    """Truecolor support heuristic (FR-RENDER-02).

    Degrades only when the terminal *reports* 256 colors and claims no
    truecolor: ``TERM=*256color`` without ``COLORTERM=truecolor``/``24bit``.
    Unknown terminals keep truecolor (best-effort; half-block still works).
    """
    colorterm = env.get("COLORTERM", "").strip().lower()
    if colorterm in ("truecolor", "24bit"):
        return True
    if term_program in _TRUECOLOR_PROGRAMS:
        return True
    term = env.get("TERM", "")
    if term.endswith("-256color") or term == "xterm":
        return False
    return True
