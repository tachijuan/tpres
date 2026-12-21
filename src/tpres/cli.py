"""tpres command-line interface.

Live: `present` (M1), `style list|show|new` (M2, FR-STYLE-05),
`diag terminal` (M5, FR-CLI-03), and `diag diagrams` (M7, FR-DIAGRAM-06).
Remaining subcommands are stubbed until their milestone lands (see
docs/PLAN.md): edit (M9), export/play (M8), lint (M9).

Exit codes (FR-CLI-02): 0 success; 1 runtime error (deck/style/terminal);
2 usage error (argparse default).
"""

from __future__ import annotations

import argparse
import sys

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

    p = sub.add_parser("edit", help="Edit a deck in $EDITOR, then present")
    p.add_argument("deck", help="Path to the markdown deck file")

    p = sub.add_parser("export", help="Export a deterministic asciicast v2 recording")
    p.add_argument("deck", help="Path to the markdown deck file")
    p.add_argument("-o", "--output", required=True, help="Output .cast file")
    p.add_argument("--size", default="80x24", help="Virtual terminal size WxH (default 80x24)")
    p.add_argument("--fps", type=int, default=30, help="Frame rate (default 30)")
    p.add_argument("--hold", default="5s", help="Per-slide hold time (default 5s)")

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


def cmd_present(args: argparse.Namespace) -> int:
    """Present a deck interactively (FR-CLI-01, FR-NAV-*)."""
    from tpres.deck.parser import parse_deck
    from tpres.present.session import Session
    from tpres.style.model import StyleError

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
    style_name = args.style or deck.style or "default"
    try:
        session = Session(deck, style_name=style_name)
    except StyleError as exc:  # unknown/invalid style: lists available names
        print(f"tpres: style error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:  # terminal problems are runtime errors (FR-CLI-02)
        print(f"tpres: terminal error: {exc}", file=sys.stderr)
        return 1
    try:
        session.run()
    except OSError as exc:
        print(f"tpres: terminal error: {exc}", file=sys.stderr)
        return 1
    return 1 if had_errors else 0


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
    if args.command == "style":
        return cmd_style(args)
    if args.command == "diag":
        return cmd_diag(args)
    print(f"tpres {args.command}: not implemented yet (see docs/PLAN.md)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
