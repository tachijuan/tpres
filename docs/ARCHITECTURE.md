# tpres Architecture

**Status:** DRAFT — pending owner review (with docs/REQUIREMENTS.md)
Condensed from the approved build plan. Normative requirements live in
`docs/REQUIREMENTS.md`; progress lives in `docs/PLAN.md`.

## 1. Foundation decision

Custom ANSI cell-canvas engine — **no TUI framework** (Textual considered and
rejected). Rationale:

1. Image protocols (sixel/kitty/iTerm2) need raw byte control to interleave payloads
   with SGR text deterministically, including tmux passthrough.
2. Magic Move is per-cell tweening with arbitrary layer compositing (z-ordered layers:
   slide content → ink → overlays → black/white screens).
3. Deterministic offscreen rendering is required for native `.cast` export: the canvas
   model makes export a different *sink*, not a second code path.
4. TerminalTextEffects frames are plain strings driven manually
   (`frame_rate=0`, `ignore_terminal_dimensions=True`) — trivial to blit into canvas
   regions.
5. Precedent: presenterm (closest prior art) is fully custom.

Input: `termios` + `tty.setraw` + a small VT key-sequence decoder (~150 lines).
Overlays (help, slide list, jump dialog) are canvas layers.

## 2. Package layout

```
src/tpres/
  cli.py            # argparse subcommands (FR-CLI-*)
  deck/             # model.py (Deck/Slide/Element/Transition/AnimSpec/Notes)
                    # parser.py, directives.py, includes.py          (FR-PARSE-*)
  style/            # model.py, loader.py (TOML, extends, deep-merge)
                    # builtin/*.toml                                  (FR-STYLE-*)
  canvas/           # cell.py, layer.py, canvas.py (blit/diff/render), image.py
  gfx/              # detect.py, protocol.py, sixel.py, kitty.py, iterm2.py,
                    # halfblock.py                                    (FR-RENDER-*)
  render/           # layout.py, slide.py, text.py (wrap, figlet, highlight hook)
  anim/             # timeline.py, easing.py, tween.py, morph.py, tte.py (FR-ANIM-*)
  present/          # session.py, input.py, keymap.py, overlays.py, ink.py,
                    # editor.py                                       (FR-NAV-*, FR-EDIT-*)
  diagrams/         # plugin_api.py, registry.py, cache.py
                    # builtin/ (d2, mermaid, latex, chem)             (FR-DIAGRAM-*)
  record/           # sink.py (TerminalSink|CastSink), cast.py, replay.py
                                                            (FR-RECORD-*)
tests/unit/  tests/golden/  tests/acceptance/  examples/  docs/
```

## 3. Data flow & key interfaces

```
md --includes--> source --parser+directives+style--> Deck
   --render/layout--> per-slide Canvas (t=0)
   --anim/timeline+morph+tte--> frame sequence
   --present/session--> gfx detect --> Renderer --> TerminalSink | CastSink
```

```python
class Canvas:
    def __init__(self, width: int, height: int): ...
    def blit_text(self, text, x, y, style: TextStyle, opacity: float = 1.0) -> Rect
    def blit_image(self, img: RasterImage, x, y, w, h) -> None   # stores reference
    def overlay_layer(self, layer: Layer) -> None
    def render(self) -> bytes                                     # full repaint
    def diff(self, prev: Canvas) -> bytes                         # minimal update

class FrameSink(Protocol):
    def begin(self, width: int, height: int): ...
    def frame(self, full: bytes | None, delta: bytes | None): ...  # delta=None -> full
    def end(self): ...

class Renderer:
    def __init__(self, canvas_w: int, canvas_h: int, gfx: GfxSupport): ...
    def draw(self, canvas: Canvas, prev: Canvas | None) -> bytes
```

## 4. Document syntax (FR-PARSE)

- Slides: `---` on its own line (Marp-compatible). Leading YAML frontmatter sets
  `title`, `style`, optional `size`.
- One directive grammar: `<!-- tpres key=value ... -->` applying to the next block,
  or to the slide at slide start.
- Example deck:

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

- Diagram fences: ```` ```d2 ```` / ```` ```mermaid ```` / ```` ```latex ```` resolve
  through the plugin registry; other fences are code elements.
- Files stay valid plain Markdown (FR-PARSE-11).

## 5. Magic Move (FR-ANIM-04/05)

Identity resolution A→B: explicit `id` > same-kind normalized content hash
(greedy 1:1, document-order tiebreak, lint warning on ambiguity) > unmatched fade.
Tweening: cell-rect interpolation, cubic ease-in-out, default 500 ms
(style-overridable); text cross-fades during box tween; images tween boxes; RGB lerp
for colors. Sampled on the frame grid (30 fps default); `Canvas.diff` keeps output
minimal. Morph and TTE timelines are both `Timeline`s sampled into one per-frame op
list, so effects compose.

## 6. Style system (FR-STYLE)

TOML via `tomllib`. Shipped templates: `default`, `dark-lead`, `tech`. Sections:
`[meta]`, `[palette]`, `[typography]` (title-font = pyfiglet font or `.flf` path),
`[layout]` (grid, margins), `[transition]`, `[diagram]`, `[ink]`. Search order:
builtins → `./tpres/styles/` → `~/.config/tpres/styles/`. `extends` recursive; dicts
deep-merge (child wins), lists replace; strict validation. `Style` dataclass is the
public contract — renderers never read raw TOML.

## 7. Diagram plugins (FR-DIAGRAM)

`DiagramPlugin.render(RenderRequest) -> RasterImage` (always pixels). Discovery:
builtins → entry points `tpres.diagrams` → local dirs. Cache:
`sha256(plugin+source+fmt+w+h)`. Reference plugins are thin subprocess templates with
graceful placeholders. Capability negotiation owns format choice.

## 8. Recording (FR-RECORD)

`FrameSink` split gives interactive (TerminalSink) and export (CastSink) one render
path. CastSink writes asciicast v2 NDJSON; the writer owns JSON escaping (fuzz-tested);
full repaint at frame 0 and after protocol images. `record/replay.py` feeds casts into
a virtual terminal and diffs frames — the renderer regression harness.

## 9. Critical files (creation order)

1. `docs/REQUIREMENTS.md` — FR registry gating every milestone (exists, draft)
2. `docs/PLAN.md` — milestone/checkbox tracker (exists)
3. `src/tpres/canvas/canvas.py` — Cell/Canvas/diff core (M1)
4. `src/tpres/deck/parser.py` — markdown + directive grammar (M1)
5. `src/tpres/anim/morph.py` — Magic Move identity + tweening (M4)

## 10. Risk register

| Risk | Mitigation |
|---|---|
| Capability variance / tmux | detect+degrade chain; `TPRES_GFX` override; half-block is CI default; payload-framing unit tests; passthrough auto-wrap |
| Frame-diff perf | batched single write per frame; 30 fps stress test is an M3 acceptance criterion |
| TTE API drift | pin `terminaltexteffects==0.15.*`; single adapter; degrade to fade; golden tests |
| Cast fidelity | own the writer; fuzz escaping; replay round-trip in CI; repaint after images |
| Pillow/SVG gap | plugin contract = return pixels; no cairosvg in core |
| Python version drift | venv pinned to 3.11; scripts use `.venv/bin/python` explicitly |
| Scope creep | non-goals normative; out-of-milestone items need sign-off |
| Morph ambiguity | explicit ids deterministic; hash fallback greedy + lint warning |