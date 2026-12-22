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
import sys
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

# Fallback probes when TERM_PROGRAM is empty or unrecognized.
# Some terminals (especially via SSH or certain configurations) don't set
# TERM_PROGRAM but do set their own identifying variables.
_FALLBACK_PROBES: list[tuple[str, str]] = [
    # (env_var, protocol)
    ("ITERM_SESSION_ID", "iterm2"),
    ("LC_TERMINAL", "iterm2"),  # LC_TERMINAL=iTerm2
    ("WEZTERM_PANE", "kitty"),
    ("KITTY_WINDOW_ID", "kitty"),
]

# TERM_PROGRAMs known to support truecolor even without COLORTERM set.
_TRUECOLOR_PROGRAMS = frozenset(_TERM_PROGRAM_PROTOCOL)

# Canvas size when neither a request nor a terminal is known (headless runs,
# tests): the historical default virtual terminal.
DEFAULT_SIZE: tuple[int, int] = (80, 24)


def query_terminal_size() -> tuple[int, int] | None:
    """The real terminal window size ``(W, H)``, or ``None`` when headless.

    Queries the process's stdout (then stdin) with ``TIOCGWINSZ``; a pipe,
    file, or closed descriptor yields ``None`` rather than a guess, so callers
    can distinguish "the terminal is 80x24" from "there is no terminal".
    """
    for stream in (sys.stdout, sys.stdin):
        try:
            size = os.get_terminal_size(stream.fileno())
        except (OSError, ValueError, AttributeError):
            continue
        if size.columns > 0 and size.lines > 0:
            return (size.columns, size.lines)
    return None


def resolve_size(
    requested: tuple[int, int] | None,
    terminal: tuple[int, int] | None,
) -> tuple[int, int]:
    """Presentation canvas size: a request clamped to the terminal, else full.

    Priority: *requested* (CLI ``--size``, then frontmatter ``size:``) wins
    over the terminal default, but never exceeds it per dimension — a request
    on a smaller terminal is clamped down, never up. With no request the full
    terminal is used. Headless (no *terminal*): the request stands, and an
    empty request falls back to :data:`DEFAULT_SIZE`.
    """
    if requested is None:
        return terminal if terminal is not None else DEFAULT_SIZE
    if terminal is None:
        return requested
    return (min(requested[0], terminal[0]), min(requested[1], terminal[1]))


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
    elif term_program in _TERM_PROGRAM_PROTOCOL:
        # Direct match from TERM_PROGRAM.
        protocol = _TERM_PROGRAM_PROTOCOL[term_program]
    else:
        # TERM_PROGRAM is empty, "tmux", or unrecognized — probe fallback vars.
        protocol = "halfblock"
        for env_var, proto in _FALLBACK_PROBES:
            if environment.get(env_var):
                protocol = proto
                break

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
