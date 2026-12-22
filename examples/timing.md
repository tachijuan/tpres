---
title: Timing Control Showcase
style: default
---

<!-- tpres transition=fade dur=1200 -->

# Welcome to Timing Control

<!-- tpres anim=fade-in dur=800 delay=400 -->

## Every slide can have its own transition timing

<!-- tpres anim=typewriter dur=1500 delay=1200 -->

```python
def precise_timing():
    """And every element can have its own animation timing.

    This typewriter effect takes 1.5 seconds and starts 1.2 seconds
    after the slide appears.
    """
    return "PowerPoint-level control"
```

---

<!-- tpres transition=wipe dur=300 -->

# Quick Transitions

<!-- tpres transition=fade dur=2000 -->

## Now a slow transition in

Notice how this slide appeared with a 2-second fade, even though
the previous slide used a fast 300ms wipe.

---

# Element Animation Timing

## Sequential reveals with custom timing

<!-- tpres anim=slide-in dur=600 delay=200 -->

### Step 1: Quick slide-in (600ms, 200ms delay)

<!-- tpres anim=fade-in dur=1000 delay=800 -->

### Step 2: Slower fade (1000ms, 800ms delay)

<!-- tpres anim=typewriter dur=1200 delay=1500 -->

### Step 3: Typewriter effect (1200ms, 1.5s delay)

Each element above has completely independent timing.

---

<!-- tpres transition=slide-left dur=800 -->

# Implicit Timing

## Timing without specifying an animation

<!-- tpres dur=1500 delay=600 -->

This element uses the default fade-in animation with custom timing:
1.5 second duration and 600ms delay. You don't need to specify
`anim=fade-in` — just `dur=` and `delay=` are enough.

---

# Dramatic Pacing

## Build tension with careful timing

<!-- tpres anim=fade-in dur=200 delay=300 -->

### A quick reveal

<!-- tpres anim=typewriter dur=2500 delay=1000 -->

```javascript
// A long, dramatic typewriter effect
function buildAnticipation() {
  const timing = {
    duration: 2500,  // 2.5 seconds
    delay: 1000      // 1 second pause
  };
  return "patience pays off";
}
```

<!-- tpres anim=slide-in dur=400 delay=3500 -->

### The punchline (400ms, 3.5s delay)

The delay creates dramatic pauses between reveals.

---

<!-- tpres transition=morph dur=1500 -->

# Magic Move Timing

<!-- tpres id:hero anim=fade-in dur=1800 delay=300 -->

## Elements can morph between slides

<!-- tpres id:stats anim=fade-in dur=1000 delay=800 -->

### Statistics appear with their own timing

When elements have matching `id=` directives, they can morph
smoothly between slides with Magic Move transitions.

---

<!-- tpres transition=slide-up dur=600 -->

# Rapid-Fire Timing

## Fast, snappy transitions for dense content

<!-- tpres anim=fade-in dur=150 delay=50 -->

### Bullet 1

<!-- tpres anim=fade-in dur=150 delay=150 -->

### Bullet 2

<!-- tpres anim=fade-in dur=150 delay=250 -->

### Bullet 3

<!-- tpres anim=fade-in dur=150 delay=350 -->

### Bullet 4

Quick reveals with minimal delays create a snappy, modern feel.

---

<!-- tpres transition=black dur=2500 -->

# Cinematic Pacing

## Long, dramatic transitions

<!-- tpres anim=typewriter dur=3000 delay=2000 -->

```python
class CinematicReveal:
    """
    This class definition types out over 3 seconds,
    but doesn't start until 2 seconds after the slide
    appears (which itself took 2.5 seconds to fade in).
    """
    duration_ms = 3000
    delay_ms = 2000
```

<!-- tpres anim=fade-in dur=2000 delay=5500 -->

## The final thought arrives...

...after a long, deliberate pause.

---

# Combining Multiple Effects

## Complex choreography is possible

<!-- tpres anim=slide-in dur=800 delay=200 -->

### Left-to-right motion

<!-- tpres anim=fade-in dur=1200 delay=600 -->

### Cross-fade with extended duration

<!-- tpres anim=typewriter dur=1800 delay=1200 -->

### Code reveal with maximum drama

```rust
fn demonstrate_timing() -> &'static str {
    // Each animation operates independently
    "You control every moment"
}
```

<!-- tpres dur=600 delay=2500 -->

### Simple fade with custom timing

No `anim=` needed — just `dur=` and `delay=`.

---

<!-- tpres transition=wipe dur=1000 -->

# Summary

## What you can control

**Per-slide:**
- `transition=` — cut, fade, wipe, slide-left/right/up/down, black, white, morph, tte:*
- `dur=` — transition duration in milliseconds (or `s` suffix for seconds)

**Per-element:**
- `anim=` — fade-in, slide-in, typewriter, tte:*
- `dur=` — animation duration
- `delay=` — delay before animation starts
- Combine with `id=` for Magic Move matching

**Defaults:**
- Style `[transition]` section sets deck-wide defaults
- Style `[anim]` section sets element animation defaults
- Per-slide and per-element directives override style defaults

## Try it yourself

```bash
tpres present examples/timing.md
```

Every timing value shown here is fully customizable. Create the
pacing that matches your presentation style.