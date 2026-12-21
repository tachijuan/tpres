# tpres walkthrough

A guided tour of the full authoring → presenting → recording pipeline. Every
command below runs against this checkout; with a `pipx`-installed tpres, drop
the `.venv/bin/` prefix.

## 0. Install and verify (NFR-02)

```bash
pipx install .                      # isolated install from this checkout
tpres --version                     # tpres 0.1.0
tpres diag terminal                 # your terminal's capabilities
```

Startup to first frame is well under 300 ms on Apple Silicon:

```bash
time tpres present examples/basic.md   # renders one frame headless when not a TTY
```

## 1. Inspect a deck

Open `examples/gallery.md` — it exercises every feature: frontmatter, a
figlet title, text styling, code, `anim:` fragments, Magic Move (`id=` +
`transition=morph`), images with `fit=`, diagram fences, a `tte:` transition,
`skip`, and speaker `notes`.

```bash
tpres lint examples/gallery.md      # authoring checks; exit 0 when clean
```

## 2. Author your own deck

Create `mydeck.md`:

```markdown
---
title: My Talk
---

<!-- tpres layout=title -->
# My Talk

<!-- tpres transition=fade -->
## First content slide

- point one
- point two

<!-- tpres notes=Pause here for questions. -->
## Summary

It's easy.
```

Edit and present iteratively — `$EDITOR` reopens on parse errors, and the
presentation starts at the slide you were editing (FR-EDIT-01..03):

```bash
tpres edit mydeck.md
```

Or keep a presentation running while you edit (`--watch` reloads on save,
preserving the current slide):

```bash
tpres present --watch mydeck.md
```

## 3. Present

```bash
tpres present examples/basic.md
```

While presenting:

- `F1` / `?` — help overlay (the full keymap).
- `Ctrl+S` — slide-list overlay: mini renders + titles; arrows move, `Enter`
  jumps. `skip`ped slides are hidden here but still reachable by number jump.
- `1`, `2`, `…` then `Enter` — jump to a slide; the digit buffer is visible
  in the status bar.
- `Ctrl+N` — speaker notes for the current slide (from `notes=` directives).
- `B` / `W` — black / white screens.

## 4. Annotate with ink

Select a tool, then draw with the mouse:

- `Ctrl+L` — laser: a glowing dot that fades after 1.5 s.
- `Ctrl+P` — pen: freehand strokes.
- `Ctrl+A` — arrow: drag to draw a line.
- `Ctrl+E` — eraser: drag over strokes to remove them.
- `E` — erase everything. `Ctrl+H` — hide/show the pointer.

Ink lives as stroke data above the slides: it survives transitions, Magic
Move morphs, and terminal resizes.

## 5. Styles

```bash
tpres style list
tpres style show tech
tpres style new mine --from dark-lead    # scaffolds into ~/.config/tpres/styles/
tpres present --style tech examples/basic.md
```

## 6. Record and replay

Deterministic headless export (asciicast v2), then replay it:

```bash
tpres export examples/basic.md -o demo.cast --size 80x24 --fps 30 --hold 5s
tpres play demo.cast
```

Or capture a live run — interactive mode writes plain escapes, so
`asciinema rec` needs zero special support (and ink/overlays are part of the
captured frames):

```bash
asciinema rec live.cast -c "tpres present examples/basic.md"
asciinema play live.cast
```

## 7. Diagrams

```bash
tpres diag diagrams     # plugin availability + active protocol chain
tpres present examples/diagrams.md
```

Missing binaries degrade to placeholder boxes naming the gap — a presentation
never crashes on a missing tool.

## Troubleshooting

- `tpres diag terminal` shows the detected protocol; force one with
  `TPRES_GFX=halfblock|sixel|kitty|iterm2`.
- Under tmux, image payloads are auto-wrapped in passthrough; if your tmux
  lacks it, tpres falls back to half-block rasterization.
- `tpres lint <deck>` reports unknown directive keys, broken image paths,
  missing includes, and ambiguous Magic Move matches with `file:line`
  locations.