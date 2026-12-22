# tpres Rendering Troubleshooting

## Images appear cut off / wrong in the terminal

Run the diagnostics in order:

### 1. Version and detection

```bash
tpres --version          # expect 0.1.5+
tpres diag terminal      # protocol should match your terminal, not halfblock
tpres diag diagrams      # backends available
```

If `protocol: halfblock` on a terminal that supports images, check that
`LC_TERMINAL` / `ITERM_SESSION_ID` / `TERM_PROGRAM` are visible to tpres,
or force a path: `TPRES_GFX=iterm2 tpres present deck.md`.

### 2. Payload integrity

```bash
./debug_image.sh
```

Saves `/tmp/tpres_slide2_image.png` (canvas raster) and
`/tmp/tpres_oscpayload.png` (the PNG inside the OSC 1337 sequence).
Both should be identical, full-size, and complete when viewed with any
image tool (`timg`, Preview, ...). If they are, tpres is emitting the
frame correctly and any remaining issue is terminal-side.

### 3. Render order (the historical bug)

iTerm2 (and tmux-wrapped sessions) **clip an inline image when cell
content is written over the lines it occupies afterwards** — even seconds
later. Payloads must be emitted *after* the full row stream; the encoder
repositions the cursor per payload, so this is position-safe. This was
fixed in v0.1.5 (`Canvas.render`/`diff` in `src/tpres/canvas/canvas.py`).
The regression tests `test_payloads_emitted_after_all_cell_writes` and
`test_diff_payload_after_cell_writes` in `tests/unit/test_canvas_images.py`
guard it.

### 4. Interactive matrix

When a frame "looks wrong" but the payload bytes verify, isolate the
variable the way the v0.1.4 field matrix did: render the image (a) alone,
(b) last with nothing after it, (c) inline with cells after, (d) in the
alt screen, (e) at a known scale (thin colored bar + text marker). The
pattern of full/partial verdicts pinpoints whether the cause is payload,
write order, timing, alt screen, or cell-size assumptions.
