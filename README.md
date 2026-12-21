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

Subcommands (landing across milestones — see `docs/PLAN.md`):
`present`, `edit`, `export`, `play`, `style`, `diag`, `lint`.