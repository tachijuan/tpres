"""Keymap data table (FR-NAV-02).

Bindings live here as data, not in the session loop; names are configurable by
rebinding :data:`KEYMAP`. The table mirrors the normative FR-NAV keymap.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Binding:
    """One keymap row: key names → action."""

    keys: tuple[str, ...]
    action: str
    help: str


# Canonical key names come from tpres.present.input.KeyDecoder.
KEYMAP: tuple[Binding, ...] = (
    Binding(("n", "enter", "space", "right", "down", "pgdn"), "next", "Next slide / fragment"),
    Binding(("p", "backspace", "left", "up", "pgup"), "prev", "Previous slide / fragment"),
    Binding(("home",), "first", "First slide"),
    Binding(("end",), "last", "Last slide"),
    Binding(("b", "."), "black", "Toggle black screen"),
    Binding(("w", ","), "white", "Toggle white screen"),
    Binding(("esc",), "escape", "Dismiss overlay; end presentation"),
    Binding(("ctrl+l",), "laser", "Laser pointer"),
    Binding(("ctrl+p",), "pen", "Pen (freehand)"),
    Binding(("ctrl+a",), "arrow", "Arrow (drag line)"),
    Binding(("ctrl+e",), "eraser", "Eraser"),
    Binding(("ctrl+h",), "pointer", "Hide/show pointer"),
    Binding(("e",), "erase-ink", "Erase all ink"),
    Binding(("f1", "?"), "help", "Help overlay (keymap)"),
    Binding(("ctrl+s",), "slide-list", "Slide-list overlay"),
    Binding(("ctrl+n",), "notes", "Speaker-notes overlay (stretch)"),
    Binding(("q",), "quit", "Quit"),
    Binding(("ctrl+c",), "quit", "Quit"),
)


def action_for_key(name: str) -> str | None:
    """Map a canonical key name to its action (first binding wins)."""
    for binding in KEYMAP:
        if name in binding.keys:
            return binding.action
    return None


def help_rows() -> list[tuple[str, str]]:
    """(keys, description) pairs for the help overlay (M10)."""
    return [(", ".join(b.keys), b.help) for b in KEYMAP]
