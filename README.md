# tpres

A TUI-driven presentation engine: write slides in extended markdown, present them
from any terminal — with transitions, animations, images (sixel/kitty/iTerm2 +
universal fallback), pluggable diagrams, style templates, and asciinema-capturable
playback.

**Status:** early development. See [docs/PLAN.md](docs/PLAN.md) for the build plan
and [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) for the requirements.

## Install (development)

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

## Usage

```bash
.venv/bin/tpres present examples/basic.md
```

Subcommands: `present` (`--watch` reloads the deck on save), `edit`
(`$EDITOR` loop, then present), `export`/`play` (asciicast v2 recordings),
`style` (list/show/new), `diag` (terminal/diagrams), `lint`.

Example decks live in `examples/`:

- `basic.md` — minimal deck
- `images.md` — image protocols and Magic Move
- `diagrams.md` — d2/mermaid/latex/chemistry fences
- `gallery.md` — every feature in one deck
- `authoring.md` — multi-file decks with chained includes (`examples/fragments/`)

```bash
.venv/bin/tpres lint examples/gallery.md
.venv/bin/tpres edit examples/authoring.md
.venv/bin/tpres present --watch examples/authoring.md
```