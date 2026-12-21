# tpres

A TUI-driven presentation engine: write slides in extended markdown, present them
from any terminal — with transitions, animations, images (sixel/kitty/iTerm2 +
universal half-block fallback), pluggable diagrams, style templates, laser/pen
ink annotations, and asciinema-capturable playback.

**Status:** v0.1.0. See [docs/PLAN.md](docs/PLAN.md) for the build plan,
[docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) for the requirements, and
[docs/walkthrough.md](docs/walkthrough.md) for a guided tour.

## Requirements

- Python ≥ 3.11
- Any truecolor terminal emulator (iTerm2, WezTerm, Kitty, Ghostty, foot,
  Windows Terminal, …). Works under tmux (passthrough is auto-wrapped).
- Optional, runtime-detected external binaries — tpres degrades gracefully
  without them: `d2`, `mmdc` (diagrams), `tectonic`/`pdflatex` (math),
  `obabel` (chemistry), `asciinema` (recording checks), `figlet` fonts.

## Install

With [pipx](https://pipx.pypa.io) (recommended — isolated, on your `PATH`):

```bash
pipx install tpres          # from PyPI, once published
# or from a checkout:
pipx install .
```

Verify:

```bash
tpres --version
tpres diag terminal
```

Development install:

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -q
```

## Quickstart

```bash
tpres present examples/basic.md      # present a deck
tpres present --watch examples/authoring.md   # reload on save
tpres edit examples/authoring.md     # $EDITOR loop, then present
tpres lint examples/gallery.md       # authoring checks
```

Example decks live in `examples/`:

- `basic.md` — minimal deck
- `images.md` — image protocols and Magic Move
- `diagrams.md` — d2/mermaid/latex/chemistry fences
- `gallery.md` — every feature in one deck
- `authoring.md` — multi-file decks with chained includes (`examples/fragments/`)

## Keys during a presentation

| Key | Action |
|---|---|
| `N` `Enter` `Space` `→` `↓` `PgDn` | Next slide / next fragment |
| `P` `Backspace` `←` `↑` `PgUp` | Previous slide / previous fragment |
| `<digits>` `Enter` | Jump to slide N (buffer shows in the status bar) |
| `Home` / `End` | First / last slide |
| `B` / `.` — `W` / `,` | Black / white screen |
| `F1` or `?` | Help overlay (the keymap) |
| `Ctrl+S` | Slide-list overlay (mini renders; arrows + Enter jump) |
| `Ctrl+N` | Speaker-notes overlay |
| `Ctrl+L` | Laser pointer (glowing dot, fades after 1.5 s) |
| `Ctrl+P` | Pen (freehand, accent color) |
| `Ctrl+A` | Arrow (drag → line in cell space) |
| `Ctrl+E` | Eraser |
| `E` | Erase all ink |
| `Ctrl+H` | Hide/show pointer |
| `Esc` | Dismiss overlay; end presentation (confirm mid-deck) |
| `Q` | Quit |

Ink is stored as stroke data and re-drawn every frame: annotations survive
transitions, Magic Move morphs, and window resizes. Ink needs mouse reporting,
which tpres enables automatically on entry (SGR/1006) and restores on exit —
including after a crash.

## Deck syntax

Slides are separated by `---` (Marp-compatible). A leading YAML frontmatter
block sets deck config:

```markdown
---
title: Launch Day
style: tech
---

<!-- tpres layout=title -->
# Launch Day

<!-- tpres id:hero anim:fade-in -->
![rocket](assets/rocket.png)

<!-- tpres transition=morph dur=600 -->
## Where we're going

<!-- tpres include: slides/02-arch.md -->
```

Directives follow one grammar — `<!-- tpres key=value ... -->` — applying to
the next block or, at slide start, to the slide (`id`, `x/y/w/h`, `anim`,
`dur`, `delay`, `opacity`, `fit`, `layout`, `transition`, `notes`, `skip`,
`include`). Code fences whose info string matches a registered diagram plugin
(`d2`, `mermaid`, `latex`/`math`, `chemistry`) render as diagrams; everything
else is highlighted code. Decks stay valid plain markdown.

## Styles

```bash
tpres style list
tpres style show tech
tpres style new mystyle --from dark-lead   # scaffolds TOML in ~/.config/tpres/styles/
```

Styles are TOML (`[palette]`, `[typography]`, `[layout]`, `[transition]`,
`[diagram]`, `[ink]`) with recursive `extends` and deep merge. Select with
deck frontmatter `style:` or CLI `--style`.

## Recordings

```bash
tpres export examples/basic.md -o demo.cast --size 80x24 --fps 30 --hold 5s
tpres play demo.cast          # replay for review/CI
asciinema rec demo.cast       # or capture a live presentation (plain escapes)
```

Exports are deterministic: same deck + style + size ⇒ identical frames.

## Diagnostics

```bash
tpres diag terminal    # size, truecolor, protocol chain, tmux, TERM_PROGRAM
tpres diag diagrams    # plugin availability, fence languages, cache location
```

Force a graphics path for testing with `TPRES_GFX=sixel|kitty|iterm2|halfblock`.

## License

MIT (matches upstream terminaltexteffects).