"""``tpres lint`` deck health checks (FR-EDIT-05).

Every FR-EDIT-05 check, all with ``file:line`` locations:

- unknown directive keys (and every other parser diagnostic: invalid values,
  unterminated constructs, missing include files (FR-PARSE-06), per-slide
  frontmatter in included fragments (FR-PARSE-03)) — already recorded on
  ``deck.diagnostics`` during parsing (FR-PARSE-09),
- ambiguous morph hash matches between adjacent slides (FR-ANIM-04), via
  :func:`tpres.anim.morph.deck_morph_diagnostics`,
- broken image paths (FR-RENDER-05): image elements whose resolved file does
  not exist on disk.

Lint never mutates the deck and never raises on a parsed deck: a deck that
failed to parse still lints (its error diagnostics are the report,
FR-PARSE-10).
"""

from __future__ import annotations

from tpres.anim.morph import deck_morph_diagnostics
from tpres.deck.model import Deck, Diagnostic, ElementKind


def lint_deck(deck: Deck) -> list[Diagnostic]:
    """Run every FR-EDIT-05 check; results sorted by (file, line, col)."""
    diagnostics: list[Diagnostic] = list(deck.diagnostics)
    diagnostics.extend(deck_morph_diagnostics(deck))
    diagnostics.extend(_image_checks(deck))
    diagnostics.sort(key=lambda d: (d.file, d.line, d.col, d.message))
    return diagnostics


def _image_checks(deck: Deck) -> list[Diagnostic]:
    """Broken image paths (FR-EDIT-05): image files that do not exist."""
    diagnostics: list[Diagnostic] = []
    for slide in deck.slides:
        for element in slide.elements:
            if element.kind is not ElementKind.IMAGE:
                continue
            if element.image_path is None:
                diagnostics.append(
                    Diagnostic(
                        "warning",
                        element.file,
                        element.line,
                        1,
                        f"image path could not be resolved: {element.image_raw!r}",
                    )
                )
            elif not element.image_path.exists():
                diagnostics.append(
                    Diagnostic(
                        "warning",
                        element.file,
                        element.line,
                        1,
                        f"image file not found: {element.image_path}",
                    )
                )
    return diagnostics


def format_summary(deck: Deck, diagnostics: list[Diagnostic]) -> str:
    """One-line lint summary for the CLI (errors first, then warnings)."""
    errors = sum(1 for d in diagnostics if d.severity == "error")
    warnings = len(diagnostics) - errors
    return f"{errors} error(s), {warnings} warning(s)"
