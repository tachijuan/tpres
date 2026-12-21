"""Debounced deck reloading for ``tpres present --watch`` (FR-EDIT-04).

:class:`DeckWatcher` detects deck-file changes and reports them only once
the file's ``(mtime_ns, size)`` signature has been stable for the debounce
window — editor saves often land as several rapid writes, and reloading
mid-save would present a half-written deck. The stat and clock functions are
injectable so tests are deterministic (NFR-05).

:func:`reload_preserving_slide` re-parses the deck and swaps it into a live
:class:`~tpres.present.session.Session`, preserving the current slide when
possible (FR-EDIT-04): the slide with the same ``file``/``line`` as the
current one, else the same title, else the same deck index clamped to the
new slide count. An unreadable file keeps the current deck (NFR-07).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from tpres.deck.model import Deck
from tpres.deck.parser import parse_deck

if TYPE_CHECKING:  # pragma: no cover
    from tpres.present.session import Session

_LOG = logging.getLogger("tpres.present.watch")

DEFAULT_DEBOUNCE_S = 0.25

Signature = tuple[int, int] | None  # (mtime_ns, size) or None when unreadable


class DeckWatcher:
    """Change detector for one file, debounced (FR-EDIT-04).

    Call :meth:`poll` from the session loop; it returns True once per stable
    change and resets the baseline, so each save triggers exactly one reload.
    """

    def __init__(
        self,
        path: str | Path,
        *,
        debounce_s: float = DEFAULT_DEBOUNCE_S,
        stat_fn: Callable[[Path], Signature] | None = None,
        now_fn: Callable[[], float] | None = None,
    ) -> None:
        self.path = Path(path)
        self.debounce_s = debounce_s
        self._stat = stat_fn or stat_signature
        self._now = now_fn or time.monotonic
        self._baseline = self._stat(self.path)
        self._pending_sig: Signature = None
        self._pending_since: float | None = None

    def poll(self) -> bool:
        """True once when the file changed and stayed changed past the debounce."""
        sig = self._stat(self.path)
        now = self._now()
        if sig is None:
            # Unreadable (deleted/renamed mid-edit): not a reload signal.
            self._pending_sig = None
            self._pending_since = None
            return False
        if self._baseline is None:
            self._baseline = sig
            return False
        if sig == self._baseline:
            self._pending_sig = None
            self._pending_since = None
            return False
        if sig != self._pending_sig:
            # First sight of this signature: start (or restart) the debounce.
            self._pending_sig = sig
            self._pending_since = now
            return False
        assert self._pending_since is not None
        if now - self._pending_since < self.debounce_s:
            return False
        self._baseline = sig
        self._pending_sig = None
        self._pending_since = None
        return True


def stat_signature(path: Path) -> Signature:
    """The watcher's change signature: ``(mtime_ns, size)`` or None."""
    try:
        info = path.stat()
    except OSError:
        return None
    return (info.st_mtime_ns, info.st_size)


def reload_preserving_slide(session: Session, path: str | Path) -> bool:
    """Re-parse *path* and swap it into *session*, preserving the slide (FR-EDIT-04).

    Returns True when the deck was reloaded. Preservation order: same
    ``(file, line)`` as the current slide, else same title, else same index
    clamped. A deck that cannot be read at all keeps the current one (NFR-07).
    """
    new_deck = parse_deck(path)
    if new_deck.read_error:
        _LOG.warning("watch reload: cannot read %s — keeping current deck", path)
        session._message = "reload failed — keeping current deck"
        return False
    target = find_target_slide(session, session.deck, new_deck)
    session.install_deck(new_deck, target)
    return True


def find_target_slide(session: Session, old_deck: Deck, new_deck: Deck) -> int:
    """The deck index the reload should land on (FR-EDIT-04 slide preservation)."""
    slides = new_deck.slides
    current = old_deck.slides[session.index] if old_deck.slides else None
    if current is not None:
        for index, slide in enumerate(slides):
            if slide.file == current.file and slide.line == current.line:
                return index
        title = current.title
        if title:
            for index, slide in enumerate(slides):
                if slide.title == title:
                    return index
    return min(session.index, max(len(slides) - 1, 0))


__all__ = [
    "DEFAULT_DEBOUNCE_S",
    "DeckWatcher",
    "find_target_slide",
    "reload_preserving_slide",
    "stat_signature",
]
