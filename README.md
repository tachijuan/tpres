# tpres

[![tpres sizzle reel](sizzle.gif)](examples/gallery.md)

A TUI-driven presentation engine: write slides in extended markdown, present them
from any terminal — with transitions, animations, images (sixel/kitty/iTerm2 +
universal half-block fallback), pluggable diagrams, style templates, laser/pen
ink annotations, and asciinema-capturable playback.

**Status:** v0.3.5. Repository: <https://github.com/tachijuan/tpres> (also on
the internal Gitea). The GIF above is tpres presenting its own
[feature gallery](examples/gallery.md) — see
[docs/walkthrough.md](docs/walkthrough.md) to make your own.
See [docs/PLAN.md](docs/PLAN.md) for the build plan,
[docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) for the requirements,
[docs/walkthrough.md](docs/walkthrough.md) for a guided tour, and
[TROUBLESHOOTING.md](TROUBLESHOOTING.md) for rendering diagnostics.

## Releases

- **v0.3.5** — mixed-style paragraphs render every styled run instead of
  overwriting themselves at the element's x (both the flow and placed blit
  paths); list items parse inline `**bold**`/`` `code` `` spans like paragraphs
- **v0.3.4** — spec-compliant asciicast v2 exports (`[time, "o", data]` events,
  integer header timestamp) that `asciinema` and `agg` accept
- **v0.3.3** — TTE transitions animate screen-filling placeholder text
- **v0.3.2** — FIGlet titles formatted to the canvas width (`pyfiglet -w`)
- **v0.3.0** — full-terminal canvas with size requests and live resize
- **v0.2.1** — FIGlet renders for all level-1 headings
- **v0.1.7** — style-configurable animation timing (`[anim]` section)
- **v0.1.6** — stale inline images erased on slide changes (text slides after
  image slides no longer keep the previous diagram burned in)
- **v0.1.5** — image payloads emitted after all cell writes (iTerm2 was
  clipping diagrams to their first lines)
- **v0.1.4** — no half-block overdraw under protocol images
- **v0.1.3** — iTerm2 detection when `TERM_PROGRAM` is empty (SSH/remote)
- **v0.1.2** — iTerm2 payloads are PNG files; terminal detection through tmux
- **v0.1.1** — diagram backends against real CLIs, indented code blocks,
  iTerm2 framing fixes
- **v0.1.0** — initial release

## Requirements

- Python ≥ 3.11
- Any truecolor terminal emulator (iTerm2, WezTerm, Kitty, Ghostty, foot,
  Windows Terminal, …). Under tmux, image payloads are auto-wrapped in
  passthrough — your tmux needs `set -g allow-passthrough on` (tmux ≥ 3.3).
- No graphics protocol? Images still render via the universal half-block
  truecolor fallback; every feature works cell-only.

## Dependencies

**Core** — installed automatically with tpres (`pipx install .` or
`pip install tpres`):

| Package | Used for |
|---|---|
| `pillow` | image decode/scale (slide images, diagram output) |
| `pyfiglet` | FIGlet title banners (`.flf` fonts) |
| `terminaltexteffects` | TTE transitions and entrance effects |

**Optional diagram backends** — detected at runtime; `tpres diag diagrams`
reports availability. A missing backend renders a labeled placeholder box,
never a crash:

| Fence language | Tool | Install (macOS) |
|---|---|---|
| `d2` | [D2](https://d2lang.com) | `brew install d2` |
| `mermaid` | mermaid-cli (`mmdc`) | `brew install node`, then `npm i -g @mermaid-js/mermaid-cli` |
| `latex`, `math` | Tectonic (or `pdflatex` + poppler's `pdftoppm`) | `brew install tectonic` |
| `chem`, `chemistry` | Open Babel (provides `obabel`) | `brew install open-babel` |

On Linux, use Homebrew, your distro's packages, or the direct binaries from
each tool's website. Verify with `tpres diag diagrams`, then try
`tpres present examples/diagrams.md`.

**Optional extras:**

- `asciinema` — `brew install asciinema`. Only needed for live capture via
  `asciinema rec`; `tpres export` writes `.cast` files natively.
- FIGlet fonts — `brew install figlet`, or drop `.flf` files into
  `~/.config/tpres/fonts/`. Font resolution order: style-specified path →
  `~/.config/tpres/fonts/` → system figlet directories.

**Custom diagram tools** — the plugin contract is "source in, pixels out":
drop a module in `./tpres/diagrams/` (or `~/.config/tpres/diagrams/`), or
publish a package exposing the `tpres.diagrams` entry-point group; see
`src/tpres/diagrams/plugin_api.py` and the FR-DIAGRAM-* requirements in
[docs/REQUIREMENTS.md](docs/REQUIREMENTS.md).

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
window resizes (rescaled to the new geometry) and deck reloads; moving to the
next slide clears them. Ink needs mouse reporting, which tpres enables
automatically on entry (SGR/1006) and restores on exit — including after a
crash.

## Canvas size

A presentation fills the **full terminal window** by default, and follows the
window live: resize the terminal mid-talk and the deck re-lays out at the new
size (ink rescales with it). To pin a size, request one — it is honoured on
terminals at least that large and clamped down on smaller ones:

```bash
tpres present deck.md --size 120x40
```

or in the deck's frontmatter:

```markdown
---
title: Launch Day
size: 120x40
---
```

The CLI flag beats the frontmatter. Larger canvases are fully supported —
text rewraps, layouts and overlays reflow, and FIGlet titles are formatted
to the canvas width (pyfiglet's `-w`): a title too wide for the terminal
wraps into stacked art blocks instead of being clipped. (`tpres export
--size` sets the fixed virtual size of a recording; recordings default to
80x24 for portability.)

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
`[anim]`, `[diagram]`, `[ink]`) with recursive `extends` and deep merge.
The `[anim]` section controls in-slide entrance animation timing (`duration_ms`,
`delay_ms`); per-element `anim=` and `dur=` directives override these defaults.
Select with deck frontmatter `style:` or CLI `--style`.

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