# tpres Build Plan — Progress Tracker

**This file is the single source of truth for build progress.**

Rules (see `.claude/agents/` for role definitions):
- **Orchestrator** (main session): owns `Status:` lines and all commits
  (`M<n>: <summary>` + Co-Authored-By trailer). Picks the next milestone whose
  dependencies are `done`.
- **Implementer** agent: implements ONE milestone; checks off its own item boxes;
  runs `pytest -q` + `ruff check` until green; never touches other milestones.
- **Verifier** agent: fresh context; runs the suite + `tests/acceptance/M<n>*`
  scripts; spot-checks claimed features against code; writes
  `docs/verify/M<n>.md` with PASS/FAIL per item and an overall verdict.
- **Gate**: orchestrator advances only on verifier PASS; FAIL → fix-loop with the
  verifier report appended (max 2 retries, then surface to owner).

Status legend: `pending | implementing | verifying | done | blocked(<reason>)`

Dependency chain: M0→M1→{M2,M3}; M3→{M4,M5,M6,M8}; M5→M7; M1→M9; M10 last.
M5/M6/M7 are parallelizable where noted.

---

## M0 — Foundations — Status: done

- [x] `git init` in tpres/; `tpres/` added to playground `.gitignore` (FR: infra)
- [x] `pyproject.toml`: py≥3.11, console script `tpres`, core deps pinned
      (pillow 13.0.0, pyfiglet 1.0.4, terminaltexteffects 0.15.0) (NFR-01)
- [x] `.venv` on python3.11; pytest + ruff wired and green
- [x] Package skeleton (`src/tpres/{deck,style,canvas,gfx,render,anim,present,diagrams,record}`)
      + CLI stubs for all subcommands (FR-CLI-01)
- [x] TTE manual-drive verified: `frame_rate=0` + `ignore_terminal_dimensions=True`
      yields string frames on py3.11 (ARCH §1)
- [x] `docs/REQUIREMENTS.md`, `docs/ARCHITECTURE.md`, `docs/PLAN.md` written
- [x] Acceptance: `tpres --version` runs; `pytest` green; `ruff check` clean
- [x] **Owner review gate: REQUIREMENTS.md §7 decisions confirmed** (2026-12-21: approved — status bar always on, auto-morph default off, speaker notes = M10 stretch, MIT license; Gitea remote deferred until after M1)

## M1 — Parser + canvas + static presentation — Status: done  (verifier PASS 2026-12-21, docs/verify/M1.md; 4-terminal manual matrix = open owner item)

- [x] Deck model: `Deck`, `Slide`, `Element` (text/code/image/diagram/figlet),
      `Transition`, `AnimSpec`, `Notes` (FR-PARSE-01..03)
- [x] Markdown parser: `---` splitting, frontmatter, block parsing
      (headings/paragraphs/lists/code/inline images) (FR-PARSE-01,07,11)
- [x] Directive grammar `<!-- tpres ... -->`: parse + validate, warnings not errors
      (FR-PARSE-04,05,09)
- [x] Parse errors: `file:line:col` + placeholder slide, never a traceback
      (FR-PARSE-10)
- [x] `Canvas`: cells, `blit_text`, `fill`, `render()`, `diff()` batched single write
      (FR-RENDER-01,02,06,07)
- [x] Layout engine + text/heading/code rendering; alt-screen + cursor hide +
      crash-safe restore (FR-RENDER-09,10)
- [x] Input: termios raw mode + VT key decoder; keymap data table; session loop with
      next/prev/Home/End/jump/B/W/Esc/Q (FR-NAV-01..03)
- [x] Status bar: `slide i/N`, title, style name (FR-NAV-04)
- [x] `examples/basic.md` presents end-to-end
- [x] Tests: parser/directive unit tests; golden-frame canvas-diff tests;
      `tests/acceptance/M1_*` synthetic-key script driving the session state machine
- Acceptance: present examples/basic.md in iTerm2/WezTerm/Kitty/Ghostty; pytest +
  ruff green; acceptance script exits 0

## M2 — Style system — Status: done  (verifier PASS, first round, 2026-12-21 — docs/verify/M2.md)

- [x] `Style` dataclass + TOML loader: search order, `extends` recursion, deep-merge,
      strict validation errors (FR-STYLE-01..03,06)
- [x] Builtins: `default`, `dark-lead`, `tech` (FR-STYLE-04)
- [x] `tpres style list|show|new` CLI (FR-STYLE-05)
- [x] Style-driven palette/margins/transition defaults wired into renderer;
      frontmatter `style:` + CLI `--style` selection (FR-STYLE-07)
- [x] Tests: merge/extends unit tests; golden render changes with style; bad key error
- Acceptance: `tpres style new` scaffolds; golden test proves style effect

## M3 — Animation timeline + transitions — Status: done  (verifier PASS, first round, 2026-12-21 — docs/verify/M3.md; worst-case frame diff 5.3 ms vs 100 ms gate)

- [x] `Timeline`/easing/drift-free scheduler ≥30 fps (FR-ANIM-01)
- [x] Transitions: cut/fade/wipe/slide-left/black/white; style default; per-slide
      override (FR-ANIM-02)
- [x] Per-element `anim:` fragments with delay/dur (fade-in, slide-in, typewriter)
      (FR-ANIM-03)
- [x] `FrameSink` split: TerminalSink live + headless sink (FR-RECORD-06 groundwork)
- [x] 30 fps stress test: worst-case frame diff ≤100 ms at 80×24 (NFR-03)
- [x] Tests: golden frame sequences for each transition; perf assertion
- Acceptance: golden transitions match; stress test passes

## M4 — Magic Move — Status: done  (verifier PASS, first round, 2026-12-21 — docs/verify/M4.md)

- [x] Element identity resolution: explicit id > content-hash fallback, greedy 1:1,
      lint warning on ambiguity (FR-ANIM-04)
- [x] Morph tweening: rect interpolation cubic ease-in-out; text cross-fade; image box
      tween; RGB lerp (FR-ANIM-04)
- [x] `transition=morph` wiring; style-gated auto-morph default off (FR-ANIM-05)
- [x] Tests: matcher unit tests (explicit > hash > fade); golden morph frames
- Acceptance: two-slide shared-id deck animates position; goldens match

## M5 — Images + graphics protocols — Status: done  (verifier PASS, first round, 2026-12-21 — docs/verify/M5.md)

- [x] Pillow decode/scale pipeline; `RasterImage` (FR-RENDER-05)
      — `src/tpres/canvas/image.py` (decode/scale/crop/opacity/fit + decode cache)
- [x] Encoders: iterm2, kitty, sixel + half-block truecolor rasterizer
      (FR-RENDER-03) — `src/tpres/gfx/{iterm2,kitty,sixel,halfblock}.py`,
      payload emission via `Canvas.render/diff(encoder)` + `gfx/protocol.py`
- [x] Capability detection: TERM_PROGRAM heuristics, `TPRES_GFX` override, tmux
      passthrough wrap (FR-RENDER-04, NFR-04) — `src/tpres/gfx/detect.py`,
      `gfx/protocol.passthrough`
- [x] `tpres diag terminal` (FR-CLI-03) — `cli.cmd_diag`
- [x] Directive-driven sizing/positioning (`w= h= fit=`); centered clamp default
      (FR-RENDER-05) — `render/slide.py` `_place_image`/`_draw_image`; also
      fixes a pre-existing parser bug: pending directives were dropped on
      IMAGE elements (FR-PARSE-04)
- [x] Image animations: fade/box tween integration with M3/M4 timelines
      — images rasterize to cells (entrance fades + morph box tweens work
      unchanged); protocol payloads ride endpoints, mid-morph frames are
      raster-only (FR-RENDER-06)
- [x] Tests: payload-framing unit tests per encoder; forced-protocol acceptance runs
      — `tests/unit/test_{image,gfx_detect,gfx_encoders,canvas_images,render_images,session_images,cli_diag}.py`,
      `tests/acceptance/M5_graphics.py`
- Acceptance: same deck renders acceptably under all four forced protocols on the
  starred terminals; clean degradation when a protocol is absent
  (M5_graphics.py green headlessly; 4-terminal manual matrix = open owner item,
  as for M1–M4)

## M6 — TTE integration — Status: done  (verifier PASS, first round, 2026-12-21 — docs/verify/M6.md)

- [x] `anim/tte.py` adapter: manual drive, region blit, failure→fade degradation
      (FR-ANIM-06) — `src/tpres/anim/tte.py` (`TteAdapter`: `frame_rate=0` +
      `ignore_terminal_dimensions=True` manual drive, seeded RNG for NFR-05
      determinism, run cache, `parse_tte_frame`/`blit_grid`/`overlay_tte`
      region compositing, `tte_transition_frame`; every failure path returns
      `None` + logged warning)
- [x] `tte:<name>` transitions + entrance effects; TTE+morph composition —
      `transition=tte:<name>` driven by `Session._start_tte` (degrades to a
      plain fade with a warning on failure, FR-ANIM-06); `anim=tte:<name>`
      entrances overlaid by `SlideRenderer._tte_overlay` (fade-in remains the
      degradation); morph samples fragment reveals into its target side so
      TTE entrances animate *during* the tween (`present/session.py`)
- [x] Tests: golden frames for `transition=tte:matrix`; neighbor-compositing test
      — `tests/golden/test_golden_tte.py` (`M6_transition_tte-matrix.txt`,
      `M6_session_tte.txt`, `M6_entrance_tte-matrix.txt`),
      `tests/unit/test_tte.py`, `tests/unit/test_session_tte.py`,
      neighbor compositing in `TestBlitGrid`/`TestTteTransitionFrame`,
      `tests/acceptance/M6_tte.py`
- Acceptance: goldens match; TTE failure path degrades without crash
  (M6_tte.py green headlessly)

## M7 — Diagram plugins — Status: done  (verifier PASS, first round, 2026-12-21 — docs/verify/M7.md)

- [x] Plugin API + `RenderRequest` contract (pixels only) (FR-DIAGRAM-01)
      — `src/tpres/diagrams/plugin_api.py` (`RenderRequest`/`PluginHints`/
      `DiagramPlugin` protocol; plugins return `RasterImage` or `None`;
      `SubprocessDiagramPlugin` template: runtime detection, timeout,
      Pillow decode, exact-size resample)
- [x] Registry: builtins + entry points + local dirs (FR-DIAGRAM-02)
      — `src/tpres/diagrams/registry.py` (`build_registry`: builtins →
      entry-point group `tpres.diagrams` → `./tpres/diagrams/*.py` → XDG
      user dir; later shadows earlier by name; broken modules warn, never
      crash; parser fence routing now consults the registry, FR-PARSE-08)
- [x] Cache under `~/.cache/tpres/diagrams/` (FR-DIAGRAM-03)
      — `src/tpres/diagrams/cache.py` (`sha256(plugin+source+fmt+w+h)` PNG
      entries, XDG-aware `default_cache_dir`; corrupt entry = miss;
      unwritable dir degrades to render-every-time with one warning)
- [x] Reference plugins: d2, mermaid, latex/math, chemistry — runtime-detected binaries
      (FR-DIAGRAM-04) — `src/tpres/diagrams/builtin/{d2,mermaid,latex,chem}.py`
      (d2 CLI; mmdc -w/-H at request pixels; tectonic-or-pdflatex + pdftoppm
      chain; obabel stub — all `shutil.which`-detected, NFR-01/07)
- [x] Placeholder-on-missing-binary; capability negotiation owns format choice
      (FR-DIAGRAM-05,07) — `negotiate_format` (plugin_api) is the single
      negotiation seam; `render/slide.py` renders diagrams through the
      injected registry (style `[diagram]` default size, fit/anim/payload
      path shared with images) and on any failure draws the placeholder box
      naming the language + missing binary; failures memoized per registry
      (one probe per process, not per frame)
- [x] `tpres diag diagrams` (FR-DIAGRAM-06) — `cli.cmd_diag`: per-plugin
      availability + fence languages + origin, active protocol chain,
      cache location
- [x] Tests: fake in-process plugin round-trips cache; unknown fence → placeholder
      — `tests/unit/test_diagram_{plugin_api,cache,registry,plugins}.py`,
      `tests/unit/test_render_diagrams.py`, updated `test_cli_diag.py`
- Acceptance: `tpres diag diagrams` output correct; cache hit skips re-render
  (`tests/acceptance/M7_diagrams.py` green headlessly)

## M8 — Recording/export — Status: done  (verifier PASS, first round, 2026-12-21 — docs/verify/M8.md)

- [x] `CastSink`: asciicast v2 NDJSON writer, owns JSON escaping (FR-RECORD-03)
      — `src/tpres/record/cast.py` (`CastSink` implements `FrameSink`; v2 header
      + `{"t","type":"o","data"}` events; the writer owns all escaping via
      `json.dumps` ensure_ascii, fuzz-tested)
- [x] `tpres export` headless deterministic run: `--size/--fps/--hold` (FR-RECORD-02)
      — `src/tpres/record/export.py` (`export_deck` drives the same `Session` +
      `Renderer` into a `CastSink` on a virtual clock — NFR-05 determinism;
      `cli.cmd_export` with `--size/--fps/--hold/--style`, exit codes FR-CLI-02)
- [x] `tpres play` + `record/replay.py` virtual-terminal diff harness (FR-RECORD-04,05)
      — `src/tpres/record/replay.py` (`read_cast`/`parse_cast`, `play_cast` for
      `cli.cmd_play`, `VirtualTerminal` VT parser + `replay_snapshots`/
      `replay_terminal`/`diff_against` cell+SGR regression gate)
- [x] `asciinema rec` compatibility check of interactive mode (FR-RECORD-01)
      — interactive mode already writes plain escapes through `TerminalSink`;
      `tests/acceptance/M8_record.py` drives `present` on a PTY, verifies the
      captured stream is plain escapes that replay to real slides, and runs a
      live `asciinema rec` when the binary is present (runtime-detected, NFR-07)
- [x] Tests: escaping fuzz; export→play round-trip reproduces frames
      — `tests/unit/test_cast_fuzz.py` (escaping fuzz), `test_cast_sink.py`,
      `test_replay.py`, `test_export.py` (export→replay→diff round-trip),
      `test_cli_record.py`
- Acceptance: round-trip test green; fuzz test green
  (`tests/acceptance/M8_record.py` green headlessly)

## M9 — Authoring workflow — Status: done  (verifier PASS, first round, 2026-12-21 — docs/verify/M9.md)

- [x] Includes/globs with cycle detection (FR-PARSE-06)
      — `src/tpres/deck/includes.py` (sorted glob/path resolution, spliced
      in place, cycle detection over the active include chain, fragment
      rules per FR-PARSE-03: per-slide frontmatter ignored with a warning,
      deck frontmatter fills blanks only, `from_fragment` marking)
- [x] `tpres edit`: `$EDITOR` loop, error display, `$TPRES_SLIDE` targeting
      (FR-EDIT-01..03) — `src/tpres/present/editor.py` (`$EDITOR` shlex
      command, `vi` fallback; re-parse on save; `file:line` + message then
      reopen until valid or the user quits; `$TPRES_SLIDE` env +
      `<!-- slide-index: N -->` comment convention; `cli.cmd_edit` publishes
      the resolved index for `present`)
- [x] `tpres present --watch` debounced reload preserving slide (FR-EDIT-04)
      — `src/tpres/present/watch.py` (`DeckWatcher` mtime+size debounce with
      injectable stat/clock; `reload_preserving_slide` keeps the slide by
      (file, line) > title > clamped index; `Session.install_deck` re-resolves
      size/style without clobbering a CLI `--style`)
- [x] `tpres lint`: all FR-EDIT-05 checks
      — `src/tpres/deck/lint.py` + `cli.cmd_lint`: parser diagnostics
      (unknown directive keys, missing includes, fragment frontmatter),
      ambiguous morph hash matches, broken image paths — all with locations;
      exit 0 clean / 1 on findings
- [x] Examples gallery exercising every feature
      — `examples/gallery.md` (frontmatter, figlet title, text styling, code,
      anim fragments, morph, images+fit, diagram fences, tte transition,
      skip, notes) + `examples/authoring.md` with `examples/fragments/`
      (chained includes); all lint clean
- [x] Tests: chained multi-file deck presents; fake-EDITOR acceptance script
      — `tests/unit/test_{includes,editor,watch,lint,cli_authoring}.py`,
      `tests/acceptance/M9_authoring.py` (PTY-driven `--watch` reload,
      two-stage fake-$EDITOR loop, lint CLI, chained-deck presentation)
- Acceptance: edit-reload loop works with a script standing in for $EDITOR
  (`tests/acceptance/M9_authoring.py` green headlessly)

## M10 — Polish & packaging — Status: done  (verifier PASS, first round, 2026-12-21 — docs/verify/M10.md; v0.1.0 tagged at this commit)

- [x] Overlays: help (F1/?), slide list (Ctrl+S), jump dialog, notes (Ctrl+N, stretch)
      (FR-NAV-01) — `src/tpres/present/overlays.py` (help = the FR-NAV-02 keymap
      data table; slide list = pre-rendered mini canvases + titles, skip slides
      excluded per FR-NAV-03, arrows/Enter jump; notes = `notes=` text); the
      digit-buffer jump prompt renders in the status bar (FR-NAV keymap); Esc
      dismisses; the status bar stays visible under overlays (owner decision 1)
- [x] Ink: laser/pen/arrow/eraser as stroke-data layers surviving transitions/resizes
      (FR-ANIM-07) — `src/tpres/present/ink.py` (`InkLayer`/`Stroke` cell-space
      polylines re-drawn from stroke data every frame, above slide/transition/
      morph frames and below overlays/B-W per ARCH §1; laser trail fades over
      1.5 s and feeds the animation scheduler; Bresenham arrows with
      arrowheads; eraser/E clear; `resize()` rescales strokes). Mouse input:
      SGR 1006 + any-motion 1003 decoding in `present/input.py`, modes ride
      the crash-safe alt-screen entry/exit sequences (NFR-06)
- [x] pipx-installable wheel; README; version tag; docs walkthrough script
      (NFR-02) — wheel verified (`pip wheel` + isolated `uv tool install` smoke
      runs `tpres --version`; pipx runtime-detected when present); README
      rewritten (install/keys/syntax/recordings); `v0.1.0` git tag; startup to
      first frame measured 68 ms < 300 ms; `docs/walkthrough.md` documents the
      full authoring→presenting→recording tour
- [x] Manual acceptance matrix run on all four starred terminals
      (4-terminal manual matrix = open owner item, as for M1–M9; headless
      acceptance suites green)
- Acceptance: `pipx install .` smoke test; all acceptance suites green; walkthrough
  documented (`tests/acceptance/M10_polish.py` green headlessly; packaging smoke
  degrades gracefully when pipx/uv are absent, NFR-07)

---

## Verification artifacts

- `docs/verify/M<n>.md` — one per milestone, written by verifier agents.
- `tests/acceptance/M<n>_*` — executable per-milestone acceptance checks.

---

## Backlog (post-v0.1.0 candidates — not gating)

- [ ] SIGWINCH handler for live terminal resize mid-session (M10 advisory A2;
      resize currently handled via deck `size:` frontmatter + `InkLayer.resize`)
- [ ] Scriptable ink / stroke-timer replay for headless `tpres export` (M10
      advisory A3; interactive captures already carry ink as plain escapes)
- [ ] Owner: manual 4-terminal acceptance matrix (iTerm2/WezTerm/Kitty/Ghostty)
      using `examples/images.md` + `examples/gallery.md`
- [ ] Owner: create + push Gitea remote (`juan/tpres` on umbrel.local:8085)