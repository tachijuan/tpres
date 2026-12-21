#!/usr/bin/env python
"""M2 acceptance: the style system end-to-end.

Covers FR-STYLE-01..07 and FR-ANIM-02 style-default wiring against the real
CLI and renderer:

- ``tpres style list|show|new`` scaffold/list/show behaviour (FR-STYLE-05)
- resolution order builtins → ./tpres/styles → user config (FR-STYLE-02)
- strict validation errors with actionable messages (FR-STYLE-03)
- frontmatter ``style:`` + CLI ``--style`` selection; missing style errors
  with the available names (FR-STYLE-07)
- style palette/background/transition defaults reach the rendered canvas
  (FR-STYLE-06, FR-ANIM-02)

Run: .venv/bin/python tests/acceptance/M2_style.py   (exit 0 = PASS)
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from tpres.cli import main as cli_main  # noqa: E402
from tpres.deck.parser import parse_text  # noqa: E402
from tpres.present.session import Session  # noqa: E402
from tpres.style.loader import load_style  # noqa: E402

FAILURES: list[str] = []


def check(condition: bool, label: str) -> None:
    status = "ok" if condition else "FAIL"
    print(f"  [{status}] {label}")
    if not condition:
        FAILURES.append(label)


def run_cli(args: list[str], *, cwd: Path, home: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "HOME": str(home)}
    env.pop("XDG_CONFIG_HOME", None)
    return subprocess.run(
        [sys.executable, "-m", "tpres.cli", *args],
        input=b"",
        capture_output=True,
        cwd=str(cwd),
        env=env,
    )


DECK = """---
title: Style Acceptance
style: dark-lead
---

# Styles

body text
"""


def main() -> int:
    print("M2 acceptance: style system")

    with tempfile.TemporaryDirectory(prefix="tpres-m2-") as tmp_name:
        tmp = Path(tmp_name)
        home = tmp / "home"
        home.mkdir()
        deck_path = tmp / "deck.md"
        deck_path.write_text(DECK, encoding="utf-8")

        # -- FR-STYLE-04/05: builtin templates and `style list` ----------------
        result = run_cli(["style", "list"], cwd=tmp, home=home)
        check(result.returncode == 0, "tpres style list exits 0")
        listed = result.stdout.decode().split()
        check(
            {"default", "dark-lead", "tech"} <= set(listed),
            "style list shows default, dark-lead, tech (FR-STYLE-04)",
        )

        # -- FR-STYLE-01: resolved style serializes every section -------------
        result = run_cli(["style", "show", "default"], cwd=tmp, home=home)
        check(result.returncode == 0, "tpres style show default exits 0")
        data = tomllib.loads(result.stdout.decode())
        check(
            {"meta", "palette", "typography", "layout", "transition", "diagram", "ink"}
            <= set(data),
            "style show emits all FR-STYLE-01 sections",
        )
        result = run_cli(["style", "show", "tech"], cwd=tmp, home=home)
        tech_data = tomllib.loads(result.stdout.decode())
        check(tech_data["meta"]["name"] == "tech", "style show tech names tech")

        # -- FR-STYLE-07: missing style errors with the available names -------
        result = run_cli(["style", "show", "nope"], cwd=tmp, home=home)
        check(result.returncode == 1, "style show missing exits 1 (FR-CLI-02)")
        check(
            "available" in result.stderr.decode(),
            "missing style lists available names (FR-STYLE-07)",
        )

        # -- FR-STYLE-05: `style new` scaffolds a loadable style --------------
        result = run_cli(["style", "new", "mine", "--from", "dark-lead"], cwd=tmp, home=home)
        check(result.returncode == 0, "style new exits 0")
        scaffold = home / ".config" / "tpres" / "styles" / "mine.toml"
        check(scaffold.is_file(), "style new writes into the user style directory")
        result = run_cli(["style", "list"], cwd=tmp, home=home)
        check("mine" in result.stdout.decode().split(), "scaffolded style appears in style list")
        result = run_cli(["style", "new", "mine"], cwd=tmp, home=home)
        check(result.returncode == 1, "style new refuses to overwrite (exit 1)")

        # The scaffolded style is a real style: it loads and can present.
        previous_home = os.environ.get("HOME")
        os.environ["HOME"] = str(home)
        os.environ.pop("XDG_CONFIG_HOME", None)
        try:
            mine = load_style("mine")
            check(mine.name == "mine", "scaffolded style loads under its own name")
            check(
                mine.palette.accent == load_style("dark-lead").palette.accent,
                "scaffold inherits the --from base palette",
            )
            result = run_cli(["present", str(deck_path), "--style", "mine"], cwd=tmp, home=home)
            check(result.returncode == 0, "presenting with a scaffolded style exits 0")
            check(b"mine" in result.stdout, "scaffolded style name reaches the status bar")
        finally:
            if previous_home is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = previous_home

        # -- FR-STYLE-02: ./tpres/styles shadows builtins ----------------------
        project = tmp / "project"
        (project / "tpres" / "styles").mkdir(parents=True)
        (project / "tpres" / "styles" / "default.toml").write_text(
            '[palette]\naccent = "#01fe01"\n', encoding="utf-8"
        )
        result = run_cli(["style", "show", "default"], cwd=project, home=home)
        check(result.returncode == 0, "project-local style show exits 0")
        check(
            tomllib.loads(result.stdout.decode())["palette"]["accent"] == "#01fe01",
            "./tpres/styles shadows the builtin default (FR-STYLE-02)",
        )

        # -- FR-STYLE-03: strict validation with actionable messages -----------
        (home / ".config" / "tpres" / "styles").mkdir(parents=True, exist_ok=True)
        (home / ".config" / "tpres" / "styles" / "bad.toml").write_text(
            "[palette]\npallete = '#ffffff'\n", encoding="utf-8"
        )
        result = run_cli(["style", "show", "bad"], cwd=tmp, home=home)
        check(result.returncode == 1, "invalid style exits 1")
        check(
            "known keys" in result.stderr.decode(),
            "validation error lists known keys (FR-STYLE-03)",
        )

        # -- FR-STYLE-06/07: styles reach the rendered canvas ------------------
        deck = parse_text(DECK, file="deck.md")
        default_session = Session(deck, style_name="default")
        tech_session = Session(deck, style_name="tech")
        check(
            tech_session.style.palette.accent != default_session.style.palette.accent,
            "styles differ in palette",
        )
        default_grid = default_session.current_canvas().text_grid()
        tech_grid = tech_session.current_canvas().text_grid()
        check(default_grid != tech_grid, "same deck renders differently per style")
        tech_canvas = tech_session.current_canvas()
        accent = tech_session.style.palette.accent
        check(
            any(
                tech_canvas.get(x, y).fg == accent
                for y in range(tech_canvas.height)
                for x in range(tech_canvas.width)
            ),
            "style accent is rendered (FR-STYLE-06)",
        )
        check(
            tech_canvas.get(0, 0).bg == tech_session.style.palette.background,
            "style background fills the canvas",
        )
        frontmatter_session = Session(deck, style_name=deck.style)
        check(
            frontmatter_session.style.name == "dark-lead",
            "frontmatter style: selects the style (FR-STYLE-07)",
        )

        # -- FR-ANIM-02: style transition default; per-slide override wins -----
        plain_slide = deck.slides[0]
        resolved = tech_session.transition_for(plain_slide)
        check(resolved.name == "wipe", "style default transition applies (FR-ANIM-02)")
        check(
            resolved.dur_ms == tech_session.style.transition.duration_ms,
            "style duration applies",
        )
        override_deck = parse_text(
            "A\n\n---\n\n<!-- tpres transition=fade dur=300 -->\n\nB\n", file="ov.md"
        )
        override_session = Session(override_deck, style_name="tech")
        explicit = override_session.transition_for(override_deck.slides[1])
        check(
            explicit.name == "fade" and explicit.dur_ms == 300,
            "transition= directive beats style default",
        )
        plain = override_session.transition_for(override_deck.slides[0])
        check(plain.name == "wipe", "non-explicit slide gets the style default")

        # -- FR-CLI: present honours --style; missing style is a runtime error -
        result = run_cli(["present", str(deck_path), "--style", "tech"], cwd=tmp, home=home)
        check(result.returncode == 0, "present --style tech exits 0 headless")
        check(b"tech" in result.stdout, "present frame shows the selected style name")
        result = run_cli(["present", str(deck_path), "--style", "nope"], cwd=tmp, home=home)
        check(result.returncode == 1, "present --style missing exits 1 (FR-CLI-02)")
        check(
            "available" in result.stderr.decode(),
            "present reports available styles (FR-STYLE-07)",
        )

        # -- In-process CLI misuse: usage error is exit 2 ----------------------
        try:
            code = cli_main(["style"])
        except SystemExit as exc:
            code = int(exc.code)
        check(code == 2, "style without a subcommand is a usage error (exit 2)")

    print()
    if FAILURES:
        print(f"M2_style: FAIL ({len(FAILURES)} checks failed)")
        return 1
    print("M2_style: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
