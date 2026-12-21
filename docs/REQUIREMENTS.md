# tpres Requirements

**Status:** DRAFT — pending owner review
**Version:** 0.1.0 (2026-12-21)
**Scope:** normative for all tpres milestones. Requirement IDs (`FR-*`, `NFR-*`) are
referenced by `docs/PLAN.md` checkboxes and by verifier reports (`docs/verify/M<n>.md`).

---

## 1. Vision & Audience

tpres is a terminal-native presentation engine. Authors write decks in extended
Markdown; tpres renders them as full-screen, keyboard-driven presentations that rival
graphical tools — transitions, animations, images, diagrams — inside any terminal
emulator, and a full run can be captured as an asciinema recording.

**Audiences:**
- General presenters who want PowerPoint-style decks without leaving the terminal
  (SSH sessions, tmux, live demos).
- Technical authors: code-centric talks, mathematical/chemical diagrams, architecture
  diagrams (D2-like), via a pluggable diagram system.
- Viewers who watch recorded runs (`.cast` files) without a live presenter.

## 2. Non-Goals (normative)

- No PDF/HTML/PPTX export (revisit post-1.0).
- No WYSIWYG mouse-driven slide editing; authoring is text-first (`$EDITOR`).
- No audio / voiceover / video-in-terminal.
- No in-engine LaTeX renderer — math is delegated to diagram plugins.
- No pixel fonts / non-cell graphics beyond terminal image protocols.
- No network collaboration or presenter-over-IP second screen (stretch only).
- No Windows-native console support beyond what the terminal emulator provides.

An item outside these boundaries requires orchestrator + owner sign-off, not
implementer initiative.

## 3. Functional Requirements

### FR-PARSE — Document format

- **FR-PARSE-01**: Slides are separated by `---` on its own line (Marp-compatible).
  A deck with no separators is one slide.
- **FR-PARSE-02**: A leading YAML frontmatter block (if present) sets deck-level
  config: `title`, `style`, optional `size` (`WxH` virtual terminal).
- **FR-PARSE-03**: Per-slide frontmatter is supported (e.g. layout/transition
  overrides). Slide-level frontmatter in *included fragments* is ignored with a warning.
- **FR-PARSE-04**: Directives use a single grammar: `<!-- tpres key=value ... -->`,
  applying to the next block element — or to the slide when placed at slide start.
- **FR-PARSE-05**: Element keys: `id`, `x`, `y`, `w`, `h` (percent of slide), `anim`,
  `dur`, `delay`, `opacity`, `fit`. Slide keys: `layout`
  (`title|content|blank|custom`), `transition`, `dur`, `notes`, `skip`.
  Deck keys: `include`. Duration routing (clarified 2026-12-21, M3): `dur=` on a
  slide-start directive sets that slide's transition duration; `dur=` before a block
  element sets only that element's animation duration.
- **FR-PARSE-06**: `include` accepts paths and globs (sorted order). Included files are
  parsed as decks and spliced in place. Recursive includes resolve with cycle detection.
- **FR-PARSE-07**: Markdown content renders with standard semantics: ATX headings →
  title/heading elements; paragraphs; lists; fenced code (highlighted); inline images
  `![alt](path)`; links rendered as text + URL.
- **FR-PARSE-08**: A code fence whose info string matches a registered diagram plugin
  language becomes a Diagram element; otherwise it becomes a Code element.
- **FR-PARSE-09**: Unknown directive keys/values produce warnings (not errors) with
  `file:line` locations; `tpres lint` reports them.
- **FR-PARSE-10**: Parse errors report `file:line:col` plus the offending source line.
  A deck with a failed region still presents (placeholder slide for the failed region) —
  never a bare traceback.
- **FR-PARSE-11**: Deck files remain valid plain Markdown (all tpres syntax lives in
  frontmatter / HTML comments); a strict Markdown renderer shows readable content.

### FR-RENDER — Rendering & graphics

- **FR-RENDER-01**: All output renders to a cell canvas (char, fg, bg, attrs) sized to
  the terminal, or to frontmatter `size` when set.
- **FR-RENDER-02**: Truecolor (24-bit) throughout; degrade to 256-color only when the
  terminal reports no truecolor support.
- **FR-RENDER-03**: Image protocol degrade chain: iTerm2 inline images → kitty graphics
  → sixel → half-block (▀▄█) truecolor rasterization. The half-block path works in any
  truecolor terminal and is the CI-tested default path.
- **FR-RENDER-04**: Capability detection = environment/`TERM_PROGRAM` heuristics, with
  best-effort terminal queries; `TPRES_GFX=sixel|kitty|iterm2|halfblock` forces a path
  for tests; unknown terminals default to half-block; when `$TMUX` is set, output is
  wrapped in tmux passthrough (`ESC _ ... ESC \`).
- **FR-RENDER-05**: Images are decoded/scaled with Pillow. Sizing/positioning is
  directive-driven (`w=`, `h=`, `fit=contain|cover|stretch`); an image with no
  directives is centered, aspect-preserved, and clamped to the slide.
- **FR-RENDER-06**: Full repaint at frame 0 and whenever the image payload set
  changes (a new or changed image). An unchanged payload persists in the
  terminal and is *not* re-emitted — later frames diff incrementally
  (clarified 2026-12-21 after the v0.1.0 iTerm2 field bug).
- **FR-RENDER-07**: Frame updates are minimal diffs — cursor motion + SGR batched into
  a single write per frame.
- **FR-RENDER-08**: Title slides render the heading through the style's figlet font
  (pyfiglet). `.flf` resolution order: style-specified path → `~/.config/tpres/fonts/`
  → system figlet font directories.
- **FR-RENDER-09**: Code elements are syntax-highlighted via a hook; no hard dependency
  — plain monospace rendering when no highlighter is available.
- **FR-RENDER-10**: The real cursor is hidden (`\e[?25l`) and tpres draws its own
  pointer. Alt-screen on entry; full terminal restore on exit *including crash*
  (atexit + signal handlers).

### FR-ANIM — Transitions, animations, Magic Move

- **FR-ANIM-01**: A timeline scheduler drives all animation at configurable fps
  (default 30), drift-free: frame deadlines computed from session start, not
  per-frame sleeps.
- **FR-ANIM-02**: Built-in transitions: `cut`, `fade`, `wipe`, `slide-left`
  (+ directional variants), `black`, `white`. Selected per slide via `transition=`;
  style sets the default; default is `cut`.
- **FR-ANIM-03**: Per-element `anim:` entrance effects build slides fragment-by-fragment:
  `fade-in`, `slide-in`, `typewriter`, and TTE effects by name (`tte:<name>`).
  `delay=` / `dur=` control sequencing.
- **FR-ANIM-04** (Magic Move): Between consecutive slides A→B, elements are matched by
  (1) explicit `id` directive — authoritative; (2) fallback: same element kind +
  normalized content hash (text whitespace/punctuation-normalized; code source hash;
  image resolved-path hash), greedy 1:1, document-order tiebreak; ambiguous matches
  emit a `tpres lint` warning. Matched elements tween their cell rect (cubic
  ease-in-out, default 500 ms, style-overridable); moving *text* cross-fades
  (opacity dip) while its box tweens, to avoid glyph-morph artifacts; moving *images*
  tween boxes smoothly; fg/bg colors lerp in RGB. Unmatched-A fades out; unmatched-B
  fades in.
- **FR-ANIM-05**: `transition=morph` engages FR-ANIM-04. Auto-morph (implicit when ids
  match without an explicit transition) is style-gated, default **off**.
- **FR-ANIM-06**: TTE integration via a single adapter that drives effects manually
  (`frame_rate=0`, `ignore_terminal_dimensions=True`) and blits frames into canvas
  regions. A failing TTE effect degrades to a plain fade with a warning — never
  crashes a live presentation.
- **FR-ANIM-07**: Ink (laser/pen/arrow/eraser) is stored as cell-space polylines on a
  top layer and re-drawn from stroke data every frame — it survives transitions,
  morphs, and terminal resizes; recordings replay strokes on a timer.

### FR-NAV — Navigation & keymap (normative)

PowerPoint-compatible keymap:

| Key | Action |
|---|---|
| `N`, `Enter`, `Space`, `→`, `↓`, `PgDn` | Next slide / next animation fragment |
| `P`, `Backspace`, `←`, `↑`, `PgUp` | Previous slide / previous fragment |
| `<digits>` then `Enter` | Jump to slide N (digit buffer shown in status bar) |
| `Home` / `End` | First / last slide |
| `B` or `.` | Toggle black screen |
| `W` or `,` | Toggle white screen |
| `Esc` | Dismiss overlay; end presentation (confirm when mid-deck) |
| `Ctrl+L` | Laser pointer (glowing dot, fades after 1.5 s) |
| `Ctrl+P` | Pen (freehand stroke, accent color) |
| `Ctrl+A` | Arrow (drag → Bresenham line in cell space) |
| `Ctrl+E` | Eraser |
| `Ctrl+H` | Hide/show pointer |
| `E` | Erase all ink |
| `F1` or `?` | Help overlay (the keymap table) |
| `Ctrl+S` | Slide-list overlay (mini text renders + titles; arrows + Enter to jump) |
| `Q` | Quit |
| `Ctrl+N` | Speaker-notes overlay (stretch) |

- **FR-NAV-01**: Every binding above works in interactive presentation mode.
- **FR-NAV-02**: The keymap is a data table (names configurable), not hardcoded in the
  session loop.
- **FR-NAV-03**: `skip` slides are excluded from next/prev navigation and the slide-list
  overlay, but remain reachable by direct number-jump (deck index).
- **FR-NAV-04**: A one-line status bar shows `slide i/N`, deck title, and style name.

### FR-STYLE — Style system

- **FR-STYLE-01**: Styles are TOML (stdlib `tomllib`) with sections `[meta]`
  (`name`, `extends`), `[palette]`, `[typography]`, `[layout]`, `[transition]`,
  `[diagram]`, `[ink]`.
- **FR-STYLE-02**: Resolution order: builtins → `./tpres/styles/` →
  `~/.config/tpres/styles/` (XDG-aware).
- **FR-STYLE-03**: `extends` resolves recursively; dicts deep-merge (child wins),
  lists replace. Unknown keys are strict errors with actionable messages (styles are
  a public API).
- **FR-STYLE-04**: Shipped templates: `default`, `dark-lead`, `tech`.
- **FR-STYLE-05**: `tpres style list | show <name> | new <name> --from <base>`;
  `new` scaffolds a TOML into the user style directory.
- **FR-STYLE-06**: `Style` is a validated dataclass; renderers consume `Style`, never
  raw TOML.
- **FR-STYLE-07**: Deck frontmatter `style:` selects a style; CLI `--style` overrides;
  a missing style errors with the list of available names.

### FR-DIAGRAM — Pluggable diagram system

- **FR-DIAGRAM-01**: Plugin API: `name`, `fence_languages`, `available()`,
  `render(RenderRequest{source, fmt, width_cells, height_cells}) → RasterImage`
  (plugins always return pixels — they rasterize; no vector dependency in core),
  `hints()`.
- **FR-DIAGRAM-02**: Discovery: builtins → entry-point group `tpres.diagrams` →
  `./tpres/diagrams/*.py` → `~/.config/tpres/diagrams/` (importlib-loaded).
- **FR-DIAGRAM-03**: Render cache keyed `sha256(plugin + source + fmt + w + h)` under
  `~/.cache/tpres/diagrams/`.
- **FR-DIAGRAM-04**: Reference plugins ship: `d2`, `mermaid` (mmdc), `latex`/`math`
  (tectonic or pdflatex chain), `chemistry` (obabel stub demonstrating the contract).
  External binaries are runtime-detected, never hard dependencies.
- **FR-DIAGRAM-05**: Unavailable plugin → placeholder box naming the missing binary and
  fence language. Never crashes a presentation.
- **FR-DIAGRAM-06**: `tpres diag diagrams` lists plugins, availability, and the active
  protocol chain.
- **FR-DIAGRAM-07**: Output format is chosen by capability negotiation (protocol at the
  element's cell size, else half-block) — plugins never choose protocols.

### FR-RECORD — Recording & capture

- **FR-RECORD-01**: Interactive mode writes plain escape sequences to stdout, so
  `asciinema rec` captures a live run with zero special support.
- **FR-RECORD-02**: `tpres export deck.md -o out.cast [--size WxH] [--fps N]
  [--hold D]` performs a deterministic headless run at a fixed virtual size: each slide
  rendered at t=0, animations sampled on the frame grid, held `D` (default 5s), then
  advanced.
- **FR-RECORD-03**: Output is valid asciicast v2 NDJSON: header
  `{version: 2, width, height, timestamp, title, command}` followed by events
  `{"t": <sec since start>, "type": "o"|"r"|"m", "data": ...}`. The writer owns all
  JSON escaping (control characters) — fuzz-tested.
- **FR-RECORD-04**: `tpres play out.cast` replays a recording in the current terminal
  for review/CI.
- **FR-RECORD-05**: Export→play→diff round-trip is the renderer regression gate; runs
  headless in CI.
- **FR-RECORD-06**: Interactive and export share 100% of rendering code through a
  `FrameSink` interface (`TerminalSink` | `CastSink`).

### FR-EDIT — Authoring workflow

- **FR-EDIT-01**: `tpres edit deck.md` launches `$EDITOR` (fallback `vi`); on save the
  deck is re-parsed.
- **FR-EDIT-02**: Parse error → show `file:line` + message and reopen the editor; loop
  until valid or the user quits.
- **FR-EDIT-03**: On success, presentation starts at the slide nearest the edit
  position (tracked via `$TPRES_SLIDE` env var + slide-index comment convention).
- **FR-EDIT-04**: `tpres present --watch` reloads the deck on change (debounced),
  preserving the current slide when possible.
- **FR-EDIT-05**: `tpres lint deck.md` reports: unknown directive keys, ambiguous morph
  hash matches, broken image paths, missing include files, per-slide frontmatter in
  fragments — all with locations.

### FR-CLI — Command-line interface

- **FR-CLI-01**: Subcommands: `present`, `edit`, `export`, `play`,
  `style (list|show|new)`, `diag (terminal|diagrams)`, `lint`; `--version` works.
- **FR-CLI-02**: Exit codes: 0 success; 1 runtime error (deck/style/terminal);
  2 usage error.
- **FR-CLI-03**: `tpres diag terminal` prints detected capabilities: size, truecolor,
  protocol chain, tmux status, `TERM_PROGRAM`.

## 4. Non-Functional Requirements

- **NFR-01**: Python ≥ 3.11. Core dependencies ≤ 3: `pillow`, `pyfiglet`,
  `terminaltexteffects`. External binaries (d2, mmdc, latex, obabel, asciinema, figlet)
  are optional and runtime-detected.
- **NFR-02**: pipx-installable single package. Startup to first frame < 300 ms on
  Apple Silicon macOS.
- **NFR-03**: Render loop sustains ≥ 30 fps at 80×24; worst-case frame diff ≤ 100 ms.
- **NFR-04**: Works under tmux (passthrough auto-wrapped when `$TMUX` set, documented);
  degrades to half-block when passthrough is unavailable.
- **NFR-05**: Deterministic headless rendering: same deck + style + size ⇒ identical
  frames (golden tests, `.cast` export).
- **NFR-06**: Crash-safe terminal restore (alt-screen, cursor visibility, SGR state).
- **NFR-07**: Graceful degradation everywhere: missing protocol → fallback; missing
  plugin binary → placeholder; TTE error → fade.

## 5. Terminal Compatibility Matrix

v1 acceptance targets are starred (owner-confirmed): iTerm2, WezTerm, Kitty, Ghostty.

| Terminal | sixel | kitty | iterm2 | truecolor | v1 |
|---|---|---|---|---|---|
| iTerm2 | – | ✓ | ✓ | ✓ | ★ |
| WezTerm | ✓ (exp) | ✓ | ✓ | ✓ | ★ |
| Kitty | – | ✓ | – | ✓ | ★ |
| Ghostty | – | ✓ | – | ✓ | ★ |
| xterm (sixel build) | ✓ | – | – | ✓ | – |
| foot / Contour / mlterm | ✓ | foot ✓ | – | ✓ | – |
| Windows Terminal | partial | – | – | ✓ | – |
| VS Code integrated terminal | – | – | ✓ | ✓ | – |
| tmux (any host) | passthrough | passthrough | passthrough | ✓ | documented |

Protocol negotiation order: iterm2 → kitty → sixel → half-block. Known terminals map
to their best protocol via `TERM_PROGRAM`; unknown terminals default to half-block
(safe) unless `TPRES_GFX` forces a path.

## 6. Verification Strategy

- **Unit tests** (pytest) per module; golden-file tests for parser output, layout,
  canvas diffs, and morph matching.
- **Headless render mode**: deterministic frame snapshots assertable without a TTY
  (NFR-05).
- **Protocol correctness**: payload-framing unit tests per encoder (no real terminal
  needed); `TPRES_GFX` forces each path in acceptance runs.
- **Acceptance scripts** under `tests/acceptance/` per milestone: synthetic key
  sequences driving the session state machine, `.cast` round-trips, fake-`$EDITOR`
  scripts. Non-zero exit on failure.
- **Manual acceptance matrix** on the four starred terminals at every
  rendering-touching milestone.
- **Verifier agents** write `docs/verify/M<n>.md` per milestone: commands run, outputs,
  PASS/FAIL per requirement ID, overall verdict.
- **Traceability**: every `docs/PLAN.md` checkbox cites its `FR-*`/`NFR-*` IDs.

## 7. Decisions pending owner review

1. Status bar always on (FR-NAV-04) vs toggleable — currently normative: always on.
2. Auto-morph default off (FR-ANIM-05) — confirm.
3. Speaker notes (Ctrl+N) treated as stretch/M10 — confirm.
4. Gitea remote `juan/tpres` — create now or later — currently: later, owner's call.
5. License assumed MIT (matches TTE) — confirm.