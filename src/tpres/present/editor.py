"""Authoring workflow: ``tpres edit`` (FR-EDIT-01..03).

FR-EDIT-01: ``tpres edit deck.md`` launches ``$EDITOR`` (fallback ``vi``);
on save the deck is re-parsed.

FR-EDIT-02: a parse error shows ``file:line`` + message and reopens the
editor; the loop runs until the deck is valid or the user quits (the editor
exiting non-zero, failing to launch, or Ctrl+C).

FR-EDIT-03: on success the presentation starts at the slide nearest the edit
position, tracked via the ``$TPRES_SLIDE`` environment variable (1-based)
plus the *slide-index comment convention*: a ``<!-- slide-index: N -->`` HTML
comment in the deck marks the slide to present. The comment is plain HTML —
not a ``tpres`` directive — so the deck stays valid markdown (FR-PARSE-11).
``$TPRES_SLIDE`` wins over the comment; it is how a parent tpres process
(or the user's shell) tracks the viewer's position across edit/present
cycles. The resolved index is published as ``$TPRES_SLIDE`` before the
presentation starts, so ``tpres present`` is the single place that reads it.
"""

from __future__ import annotations

import logging
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from tpres.deck.parser import parse_deck

_LOG = logging.getLogger("tpres.present.editor")

# The slide-index comment convention (FR-EDIT-03).
SLIDE_INDEX_RE = re.compile(r"<!--\s*slide-index\s*[:=]\s*(\d+)\s*-->")


def resolve_editor(env: Mapping[str, str] | None = None) -> list[str]:
    """The ``$EDITOR`` command line, shlex-split; ``vi`` fallback (FR-EDIT-01)."""
    env = os.environ if env is None else env
    raw = (env.get("EDITOR") or "").strip()
    if not raw:
        return ["vi"]
    try:
        return shlex.split(raw) or ["vi"]
    except ValueError:  # unbalanced quotes in $EDITOR: use it verbatim
        return [raw]


def start_slide_index(path: str | Path, env: Mapping[str, str] | None = None) -> int:
    """0-based deck index to present at after editing (FR-EDIT-03).

    ``$TPRES_SLIDE`` (1-based) wins; otherwise the ``<!-- slide-index: N -->``
    comment convention; otherwise the first slide. Out-of-range values clamp
    in the session, not here — an unreadable deck yields 0.
    """
    env = os.environ if env is None else env
    raw = (env.get("TPRES_SLIDE") or "").strip()
    if raw.isdigit():
        return max(int(raw) - 1, 0)
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return 0
    match = SLIDE_INDEX_RE.search(text)
    if match is not None:
        return max(int(match.group(1)) - 1, 0)
    return 0


def run_editor(editor_cmd: list[str], path: Path, env: Mapping[str, str] | None = None) -> bool:
    """Run the editor once on *path* with inherited stdio; False on failure.

    ``subprocess.run`` returns when the editor exits — which, for every
    conventional editor, is after the user saved (FR-EDIT-01: on save the
    deck is re-parsed by the caller).
    """
    try:
        result = subprocess.run([*editor_cmd, str(path)], env=dict(env) if env else None)
    except OSError as exc:
        print(f"tpres: cannot run editor {' '.join(editor_cmd)!r}: {exc}", file=sys.stderr)
        return False
    return result.returncode == 0


def edit_loop(
    path: str | Path,
    *,
    editor_cmd: list[str] | None = None,
    env: Mapping[str, str] | None = None,
    out: Callable[[str], None] | None = None,
) -> bool:
    """The FR-EDIT-01/02 loop: edit, re-parse, fix-or-quit. Returns True when valid.

    The editor runs first; after each save the deck is re-parsed. Errors are
    shown with ``file:line:col`` + message and the editor reopens. The loop
    ends with False when the user quits: the editor exits non-zero, cannot be
    launched, or is interrupted (Ctrl+C).
    """
    emit = out or (lambda message: print(message, file=sys.stderr))
    path = Path(path)
    editor = editor_cmd or resolve_editor(env)
    while True:
        try:
            ok = run_editor(editor, path, env)
        except KeyboardInterrupt:
            emit("tpres: edit abandoned")
            return False
        if not ok:
            emit("tpres: editor failed — edit abandoned")
            return False
        # FR-EDIT-01: on save the deck is re-parsed.
        deck = parse_deck(path)
        if not deck.errors:
            return True
        # FR-EDIT-02: show file:line + message, reopen the editor.
        emit(f"tpres: {len(deck.errors)} error(s) in {path}:")
        for diagnostic in deck.errors:
            emit(f"tpres: {diagnostic}")
        emit("tpres: reopening $EDITOR to fix them (Ctrl+C to give up)")
