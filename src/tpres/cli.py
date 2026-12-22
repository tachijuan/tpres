"""tpres command-line interface.

Live: `present` (M1, `--watch` FR-EDIT-04), `edit` (M9, FR-EDIT-01..03),
`export`/`play` (M8, FR-RECORD-02/-04), `style list|show|new` (M2,
FR-STYLE-05), `diag terminal` (M5, FR-CLI-03), `diag diagrams` (M7,
FR-DIAGRAM-06), and `lint` (M9, FR-EDIT-05).

Exit codes (FR-CLI-02): 0 success; 1 runtime error (deck/style/terminal);
2 usage error (argparse default). ``lint`` exits 1 when it reports anything
(errors or warnings) — the CI-friendly contract; ``edit`` exits 1 when the
user abandons the edit loop before a valid deck (FR-EDIT-02).

``present`` (and ``edit``, which presents after a valid save) starts at the
slide named by ``$TPRES_SLIDE`` (1-based deck index, FR-EDIT-03).
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import sys
import tempfile

from tpres import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tpres",
        description="TUI-driven presentation engine: markdown in, terminal presentations out.",
    )
    parser.add_argument("--version", action="version", version=f"tpres {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("present", help="Present a markdown deck (interactive)")
    p.add_argument("deck", help="Path to the markdown deck file")
    p.add_argument("--style", help="Style template name or path")
    p.add_argument(
        "--size",
        help="Canvas size WxH (e.g. 120x40). Default: the full terminal "
        "window. A larger-than-terminal request is clamped down; frontmatter "
        "'size:' is the fallback when this flag is absent.",
    )
    p.add_argument(
        "--watch",
        action="store_true",
        help="Reload the deck on change (debounced), preserving the current slide (FR-EDIT-04)",
    )

    p = sub.add_parser("edit", help="Edit a deck in $EDITOR, then present")
    p.add_argument("deck", help="Path to the markdown deck file")
    p.add_argument(
        "--size",
        help="Canvas size WxH for the presentation (e.g. 120x40); default: full terminal",
    )

    p = sub.add_parser("export", help="Export a deterministic asciicast v2 recording")
    p.add_argument("deck", help="Path to the markdown deck file")
    p.add_argument("-o", "--output", required=True, help="Output .cast file")
    p.add_argument("--size", default="80x24", help="Virtual terminal size WxH (default 80x24)")
    p.add_argument("--fps", type=int, default=30, help="Frame rate (default 30)")
    p.add_argument("--hold", default="5s", help="Per-slide hold: 5s or 500ms (default 5s)")
    p.add_argument("--style", help="Style template name or path (overrides the deck frontmatter)")

    p = sub.add_parser("play", help="Replay an exported .cast recording")
    p.add_argument("cast", help="Path to the .cast file")

    style_sub = sub.add_parser("style", help="Manage style templates").add_subparsers(
        dest="style_command", required=True
    )
    style_sub.add_parser("list", help="List available styles")
    p = style_sub.add_parser("show", help="Show a style's resolved contents")
    p.add_argument("name", help="Style name or path")
    p = style_sub.add_parser("new", help="Create a new style from a base")
    p.add_argument("name", help="New style name")
    p.add_argument("--from", dest="base", default="default", help="Base style to copy")

    diag = sub.add_parser("diag", help="Diagnostics: terminal capabilities, diagram plugins")
    diag.add_argument("what", nargs="?", default="terminal", choices=["terminal", "diagrams"])

    p = sub.add_parser("lint", help="Check a deck for errors and warnings")
    p.add_argument("deck", help="Path to the markdown deck file")

    return parser


def _env_start_index() -> int:
    """0-based start deck index from ``$TPRES_SLIDE`` (FR-EDIT-03).

    ``tpres edit`` publishes the resolved position here before presenting;
    a user (or script) may also set it directly. Malformed values are
    ignored — the deck simply starts at its first slide.
    """
    raw = (os.environ.get("TPRES_SLIDE") or "").strip()
    if raw.isdigit():
        return max(int(raw) - 1, 0)
    return 0


@contextlib.contextmanager
def _console_quiet_logs() -> object:
    """Route ``tpres`` log records to a file while a TTY owns the console.

    Plugin warnings reach stderr through logging's last-resort handler, which
    lands *inside* the alt-screen frame stream and paints stray text over
    slides (field report, post-v0.1.0). The log file keeps the diagnostics;
    headless runs keep printing to stderr as before.
    """
    log = logging.getLogger("tpres")
    if log.handlers or not sys.stdout.isatty():
        yield
        return
    path = os.path.join(tempfile.gettempdir(), f"tpres-{os.getpid()}.log")
    handler = logging.FileHandler(path)
    handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s: %(message)s"))
    log.addHandler(handler)
    log.propagate = False
    try:
        yield
    finally:
        log.removeHandler(handler)
        log.propagate = True
        handler.close()


def cmd_present(args: argparse.Namespace) -> int:
    """Present a deck interactively (FR-CLI-01, FR-NAV-*).

    The canvas fills the terminal window by default; ``--size WxH`` (or the
    frontmatter ``size:``) requests a specific size, clamped to the terminal.
    ``--watch`` reloads the deck on debounced change, preserving the current
    slide (FR-EDIT-04). The run starts at ``$TPRES_SLIDE`` when set
    (FR-EDIT-03).
    """
    from tpres.deck.parser import parse_deck
    from tpres.present.session import Session
    from tpres.style.model import StyleError

    # Canvas size request (CLI --size): beats the frontmatter ``size:``;
    # resolved against the live terminal inside the session (clamped down,
    # or full-terminal when nothing is requested). Usage error exits 2.
    size_request: tuple[int, int] | None = None
    raw_size = getattr(args, "size", None)
    if raw_size:
        from tpres.record.export import parse_size

        try:
            size_request = parse_size(raw_size)
        except ValueError as exc:
            print(f"tpres: {exc}", file=sys.stderr)
            return 2

    deck = parse_deck(args.deck)
    for diagnostic in deck.diagnostics:
        print(f"tpres: {diagnostic}", file=sys.stderr)
    if not deck.slides:
        print(f"tpres: deck has no slides: {args.deck}", file=sys.stderr)
        return 1
    # FR-PARSE-10: a deck with errors still presents (placeholder slides);
    # FR-CLI-02: the run then exits 1 to signal the runtime error.
    had_errors = bool(deck.errors)
    # FR-STYLE-07: CLI --style overrides the deck frontmatter style.
    # (``edit`` has no --style flag; getattr keeps cmd_present callable from it.)
    style_name = getattr(args, "style", None) or deck.style or "default"
    try:
        session = Session(
            deck,
            style_name=style_name,
            size=size_request,
            start_index=_env_start_index(),
        )
    except StyleError as exc:  # unknown/invalid style: lists available names
        print(f"tpres: style error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:  # terminal problems are runtime errors (FR-CLI-02)
        print(f"tpres: terminal error: {exc}", file=sys.stderr)
        return 1
    watcher = None
    if getattr(args, "watch", False):
        from tpres.present.watch import DeckWatcher

        watcher = DeckWatcher(args.deck)  # FR-EDIT-04
    try:
        with _console_quiet_logs():
            session.run(watch=watcher)
    except OSError as exc:
        print(f"tpres: terminal error: {exc}", file=sys.stderr)
        return 1
    return 1 if had_errors else 0


def cmd_edit(args: argparse.Namespace) -> int:
    """Edit a deck in $EDITOR, then present it (FR-EDIT-01..03, FR-CLI-01).

    The edit loop (FR-EDIT-01/02) re-parses on every save and reopens the
    editor while the deck has parse errors; when the user abandons it, exit
    1. On success the presentation starts at the slide nearest the edit
    position — ``$TPRES_SLIDE`` or the ``<!-- slide-index: N -->`` comment
    convention (FR-EDIT-03) — published as ``$TPRES_SLIDE`` for ``present``.
    """
    from pathlib import Path

    from tpres.present import editor

    path = Path(args.deck)
    if not path.is_file():
        print(f"tpres: no such deck: {args.deck}", file=sys.stderr)
        return 1
    if not editor.edit_loop(path):
        return 1  # FR-EDIT-02: the user quit before a valid deck
    # FR-EDIT-03: track the start slide through $TPRES_SLIDE; cmd_present
    # reads it back, so present is the single place that resolves it.
    start = editor.start_slide_index(path)
    os.environ["TPRES_SLIDE"] = str(start + 1)
    return cmd_present(args)


def cmd_lint(args: argparse.Namespace) -> int:
    """Check a deck for errors and warnings (FR-EDIT-05, FR-CLI-01).

    Reports every FR-EDIT-05 check with ``file:line`` locations: unknown
    directive keys, ambiguous morph hash matches, broken image paths,
    missing include files, per-slide frontmatter in included fragments.
    Exit 0 when clean, 1 when anything is reported (the CI contract),
    2 usage errors (FR-CLI-02).
    """
    from tpres.deck.lint import format_summary, lint_deck
    from tpres.deck.parser import parse_deck

    deck = parse_deck(args.deck)
    diagnostics = lint_deck(deck)
    for diagnostic in diagnostics:
        print(f"tpres: {diagnostic}")
    print(f"tpres: {args.deck}: {format_summary(deck, diagnostics)}")
    return 1 if diagnostics else 0


def cmd_export(args: argparse.Namespace) -> int:
    """Deterministic headless export to asciicast v2 (FR-RECORD-02, FR-CLI-01).

    Usage errors (bad ``--size``/``--fps``/``--hold``) exit 2; runtime errors
    (unreadable deck, unknown style, unwritable output) exit 1. A deck with
    parse errors still exports (placeholder slides, FR-PARSE-10) and then
    exits 1, matching ``present`` (FR-CLI-02).
    """
    from pathlib import Path

    from tpres.deck.parser import parse_deck
    from tpres.record.export import export_deck, parse_fps, parse_hold, parse_size
    from tpres.style.model import StyleError

    try:
        width, height = parse_size(args.size)
        fps = parse_fps(args.fps)
        hold_s = parse_hold(args.hold)
    except ValueError as exc:
        print(f"tpres: {exc}", file=sys.stderr)
        return 2  # usage error (FR-CLI-02)

    deck = parse_deck(args.deck)
    for diagnostic in deck.diagnostics:
        print(f"tpres: {diagnostic}", file=sys.stderr)
    if not deck.slides:
        print(f"tpres: deck has no slides: {args.deck}", file=sys.stderr)
        return 1
    style_name = args.style or deck.style or "default"
    try:
        result = export_deck(
            deck,
            Path(args.output),
            width=width,
            height=height,
            fps=fps,
            hold_s=hold_s,
            style_name=style_name,
        )
    except StyleError as exc:
        print(f"tpres: style error: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"tpres: export error: {exc}", file=sys.stderr)
        return 1
    print(
        f"tpres: exported {result.frames} frames to {result.output} "
        f"({result.width}x{result.height}, {result.duration_s:.1f}s)"
    )
    return 1 if deck.errors else 0


def cmd_play(args: argparse.Namespace) -> int:
    """Replay a ``.cast`` recording in the current terminal (FR-RECORD-04).

    The recording's own escape sequences are written to stdout at their
    recorded timestamps, wrapped in alt-screen + crash-safe restore like a
    live run (FR-RENDER-10, NFR-06).
    """
    from tpres.present.session import _stdout_writer
    from tpres.record.replay import CastError, alt_screen_off, alt_screen_on, play_cast

    write = _stdout_writer()
    try:
        write(alt_screen_on())
        play_cast(args.cast, write)
    except KeyboardInterrupt:
        pass  # Ctrl+C ends the review; the finally below restores the terminal
    except (OSError, CastError, ValueError) as exc:
        print(f"tpres: {exc}", file=sys.stderr)
        return 1
    finally:
        try:
            write(alt_screen_off())
        except OSError:
            pass
    return 0


def cmd_diag(args: argparse.Namespace) -> int:
    """Diagnostics subcommands (FR-CLI-03, FR-DIAGRAM-06).

    ``diag terminal`` prints detected size, truecolor support, the active
    protocol and the negotiation chain, tmux status, and ``TERM_PROGRAM``.
    ``diag diagrams`` lists every discovered diagram plugin with its fence
    languages and availability, plus the active protocol chain and the
    render-cache location (FR-DIAGRAM-06).
    """
    from tpres.gfx.detect import PROTOCOL_CHAIN, detect_gfx

    gfx = detect_gfx()
    if args.what == "terminal":
        print(f"size: {gfx.width}x{gfx.height}")
        print(f"truecolor: {'yes' if gfx.truecolor else 'no (256-color)'}")
        print(f"protocol: {gfx.protocol}" + (" (forced by TPRES_GFX)" if gfx.forced else ""))
        print(f"protocol chain: {' -> '.join(PROTOCOL_CHAIN)}")
        print(f"tmux: {'yes (passthrough wrapping on)' if gfx.tmux else 'no'}")
        print(f"TERM_PROGRAM: {gfx.term_program or '(unset)'}")
        return 0
    # FR-DIAGRAM-06: plugins, availability, and the active protocol chain.
    from tpres.diagrams.registry import default_registry

    registry = default_registry()
    print("diagram plugins:")
    for status in registry.describe():
        state = "available" if status.available else f"unavailable ({status.reason})"
        fences = ", ".join(status.fence_languages) or "(none)"
        line = f"  {status.name}: {state} [fences: {fences}]"
        if status.origin and status.origin != "builtin":
            line += f"  ({status.origin})"
        print(line)
    print(f"protocol chain: {' -> '.join(PROTOCOL_CHAIN)}")
    print(f"active protocol: {gfx.protocol}" + (" (forced by TPRES_GFX)" if gfx.forced else ""))
    print(f"cache: {registry.cache.directory}")
    return 0


def cmd_style(args: argparse.Namespace) -> int:
    """Manage style templates: list / show / new (FR-STYLE-05)."""
    from tpres.style import loader
    from tpres.style.model import StyleError

    try:
        if args.style_command == "list":
            for name in loader.available_styles():
                print(name)
            return 0
        if args.style_command == "show":
            style = loader.load_style(args.name)
            print(loader.style_to_toml(style), end="")
            return 0
        if args.style_command == "new":
            path = loader.scaffold_style(args.name, base=args.base)
            print(f"tpres: created {path}")
            return 0
    except StyleError as exc:
        print(f"tpres: {exc}", file=sys.stderr)
        return 1
    return 2  # unreachable: argparse enforces the style subcommand choices


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "present":
        return cmd_present(args)
    if args.command == "edit":
        return cmd_edit(args)
    if args.command == "lint":
        return cmd_lint(args)
    if args.command == "export":
        return cmd_export(args)
    if args.command == "play":
        return cmd_play(args)
    if args.command == "style":
        return cmd_style(args)
    if args.command == "diag":
        return cmd_diag(args)
    print(f"tpres {args.command}: not implemented yet (see docs/PLAN.md)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
