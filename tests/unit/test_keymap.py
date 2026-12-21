"""Unit tests for the keymap data table (FR-NAV-02)."""

from __future__ import annotations

import pytest

from tpres.present.keymap import KEYMAP, action_for_key, help_rows

# The normative FR-NAV table: key → action.
NORMATIVE = {
    "n": "next",
    "enter": "next",
    "space": "next",
    "right": "next",
    "down": "next",
    "pgdn": "next",
    "p": "prev",
    "backspace": "prev",
    "left": "prev",
    "up": "prev",
    "pgup": "prev",
    "home": "first",
    "end": "last",
    "b": "black",
    ".": "black",
    "w": "white",
    ",": "white",
    "esc": "escape",
    "ctrl+l": "laser",
    "ctrl+p": "pen",
    "ctrl+a": "arrow",
    "ctrl+e": "eraser",
    "ctrl+h": "pointer",
    "e": "erase-ink",
    "f1": "help",
    "?": "help",
    "ctrl+s": "slide-list",
    "q": "quit",
    "ctrl+n": "notes",
}


@pytest.mark.parametrize(("key", "action"), sorted(NORMATIVE.items()))
def test_normative_binding(key: str, action: str) -> None:
    assert action_for_key(key) == action


def test_keymap_is_data_not_code() -> None:
    assert isinstance(KEYMAP, tuple)
    assert all(hasattr(binding, "keys") and hasattr(binding, "action") for binding in KEYMAP)


def test_unknown_key_has_no_action() -> None:
    assert action_for_key("ctrl+z") is None


def test_help_rows_cover_table() -> None:
    rows = help_rows()
    assert len(rows) == len(KEYMAP)
    assert all(keys and desc for keys, desc in rows)
