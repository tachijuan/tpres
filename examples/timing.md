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

<!-- tpres transition=fade dur=2000 -->

# Slow Fade In

This slide has a 2-second fade transition, even though the previous
slide used a quick 300ms wipe.

---

<!-- tpres transition=wipe dur=300 -->

# Quick Wipe

This slide appeared with a fast 300ms wipe transition, demonstrating how
transition speed can be tuned per slide for dramatic effect or snappy pacing.

Compare this to the 2-second fade on the previous slide — the contrast
creates rhythm in your presentation.

---

# Element Animation Timing

## Sequential reveals with independent timing

<!-- tpres anim=slide-in dur=600 delay=200 -->

### Step 1: Quick slide-in (600ms, 200ms delay)

<!-- tpres anim=fade-in dur=1000 delay=800 -->

### Step 2: Slower fade (1000ms, 800ms delay)

<!-- tpres anim=typewriter dur=1200 delay=1500 -->

### Step 3: Typewriter effect (1200ms, 1.5s delay)

Each element above has completely independent timing — each starts after its own delay from slide entry.

---

# Chained Timing: After Previous

## Elements start when the previous one finishes

<!-- tpres anim=fade-in dur=800 -->

### Step 1: Fade in (800ms)

<!-- tpres anim=slide-in dur=500 start=after-previous -->

### Step 2: Slide in (starts at +800ms, after step 1 completes)

<!-- tpres anim=typewriter dur=600 start=after-previous -->

### Step 3: Typewriter (starts at +1300ms, after step 2 completes)

The timing chains automatically — no need to calculate delays manually.

---

# Synchronized Timing: With Previous

## Elements animate simultaneously

<!-- tpres anim=fade-in dur=1200 -->

### Element 1: Takes 1200ms

<!-- tpres anim=slide-in dur=800 start=with-previous -->

### Element 2: Starts with element 1 (both start at +0ms)

<!-- tpres anim=typewriter dur=1500 start=with-previous -->

### Element 3: Also starts with elements 1 and 2

All three animate in parallel, creating a coordinated reveal.

---

<!-- tpres transition=slide-left dur=800 -->

# Implicit Timing

## Timing without specifying an animation

<!-- tpres dur=1500 delay=600 -->

This paragraph uses the default fade-in animation with custom timing:
1.5 second duration and 600ms delay. Simply specifying dur= and delay=
is enough — no anim= needed.

---

# Dramatic Pacing

## Build tension with careful timing

<!-- tpres id:hero anim=fade-in dur=200 delay=300 -->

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

<!-- tpres id:stats anim=slide-in dur=400 delay=3500 -->

### The punchline (400ms, 3.5s delay)

The delay creates dramatic pauses between reveals.

---

<!-- tpres transition=morph dur=2000 -->

# Magic Move in Action

<!-- tpres id:hero anim=fade-in dur=2000 delay=200 -->

## The same element morphs smoothly

Watch how this heading smoothly transitions from the previous slide.
The id:hero element persists and animates across the slide change.

<!-- tpres id:stats anim=fade-in dur=1500 delay=600 -->

### Stats now appear with new styling

This element also has id:stats, so it morphs from its previous position.

---

<!-- tpres transition=slide-up dur=600 -->

# Rapid-Fire Timing

## Fast, snappy transitions for dense content

<!-- tpres anim=fade-in dur=150 -->

### Bullet 1

<!-- tpres anim=fade-in dur=150 start=after-previous -->

### Bullet 2

<!-- tpres anim=fade-in dur=150 start=after-previous -->

### Bullet 3

<!-- tpres anim=fade-in dur=150 start=after-previous -->

### Bullet 4

Quick reveals chained with after-previous create a snappy, modern feel
without calculating delays manually.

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

<!-- tpres anim=slide-in dur=800 -->

### Left-to-right motion

<!-- tpres anim=fade-in dur=1200 start=after-previous -->

### Cross-fade with extended duration (starts after motion completes)

<!-- tpres anim=typewriter dur=1800 start=after-previous -->

### Code reveal with maximum drama (starts after cross-fade completes)

```rust
fn demonstrate_timing() -> &'static str {
    // Each animation chains automatically
    "You control every moment"
}
```

<!-- tpres dur=600 start=with-previous -->

### Simple fade (starts with the code reveal)

No anim= needed — just dur= and start=with-previous.

---

<!-- tpres transition=wipe dur=1000 -->

# Timing Modes

## PowerPoint-style timing control

**Independent** (default) — each element starts after its own delay from slide entry:

<!-- tpres anim=fade-in dur=500 delay=200 -->

### Element 1: starts at +200ms

<!-- tpres anim=slide-in dur=400 delay=600 -->

### Element 2: starts at +600ms (independent of element 1)

---

**After Previous** — starts when the previous element finishes:

<!-- tpres anim=fade-in dur=800 -->

### Element 1: takes 800ms

<!-- tpres anim=slide-in dur=500 start=after-previous -->

### Element 2: starts at +800ms (after element 1 completes)

<!-- tpres anim=typewriter dur=600 start=after-previous -->

### Element 3: starts at +1300ms (after element 2 completes)

---

**With Previous** — starts at the same time as the previous element:

<!-- tpres anim=fade-in dur=1000 -->

### Element 1: takes 1000ms

<!-- tpres anim=slide-in dur=800 start=with-previous -->

### Element 2: starts at +0ms (with element 1)

<!-- tpres anim=typewriter dur=1200 start=with-previous -->

### Element 3: also starts at +0ms (with elements 1 and 2)

All three animate simultaneously.

---

<!-- tpres transition=fade dur=800 -->

# TTE Effects Showcase

## TerminalTextEffects provides 35+ creative animations

TTE effects work for both **transitions** (transition=tte:<name>) and
**element animations** (anim=tte:<name>). Each effect can have its own
custom duration and delay.

Transitions animate placeholder text that fills the whole screen with the
incoming slide's words — the effect is visible everywhere, and the
placeholder disappears the moment the real slide content is presented.

---

<!-- tpres transition=tte:matrix dur=3000 -->

# Matrix Rain Effect

<!-- tpres anim=tte:decrypt dur=2000 delay=500 -->

## Decrypt effect

Text appears character-by-character as if being decoded from a cipher.

<!-- tpres anim=tte:burn dur=1800 delay=1500 -->

### Burn effect

Text appears as if burning into view with flame particles.

---

<!-- tpres transition=tte:scattered dur=2500 -->

# Scattered Assembly

<!-- tpres anim=tte:expand dur=1500 delay=300 -->

## Expand effect

Text expands outward from the center into place.

<!-- tpres anim=tte:spray dur=1800 delay=800 -->

### Spray effect

Text particles spray into position from a concentrated point.

---

<!-- tpres transition=tte:wipe dur=2000 -->

# Wipe and Slide Variants

<!-- tpres anim=tte:sweep dur=1200 delay=200 -->

## Sweep effect

A sweeping motion reveals the text smoothly.

<!-- tpres anim=tte:slide dur=1000 delay=600 -->

### Slide effect

Text slides smoothly into its final position.

---

<!-- tpres transition=tte:colorshift dur=2500 -->

# Color and Light Effects

<!-- tpres anim=tte:spotlights dur=2000 delay=400 -->

## Spotlights effect

Moving spotlights illuminate the text dynamically.

<!-- tpres anim=tte:highlight dur=1500 delay=1200 -->

### Highlight effect

A bright highlight sweeps across the text.

---

<!-- tpres transition=tte:blackhole dur=3000 -->

# Particle Effects

<!-- tpres anim=tte:bubbles dur=2000 delay=300 -->

## Bubbles effect

Text emerges from floating bubble particles.

<!-- tpres anim=tte:fireworks dur=2200 delay=1000 -->

### Fireworks effect

Text appears through explosive firework particles.

---

<!-- tpres transition=tte:thunderstorm dur=3500 -->

# Atmospheric Effects

<!-- tpres anim=tte:rain dur=2000 delay=400 -->

## Rain effect

Text appears through falling rain particles.

<!-- tpres anim=tte:smoke dur=2200 delay=1200 -->

### Smoke effect

Text materializes from swirling smoke clouds.

---

<!-- tpres transition=tte:vhstape dur=2500 -->

# Retro and Glitch Effects

<!-- tpres anim=tte:vhstape dur=1800 delay=300 -->

## VHS Tape effect

Text appears with VHS tracking distortion and color bleed.

<!-- tpres anim=tte:glitch dur=1500 delay=1000 -->

### Glitch effect

Digital glitch artifacts reveal the text with distortion.

---

<!-- tpres transition=tte:beams dur=2000 -->

# Geometric Effects

<!-- tpres anim=tte:beams dur=1600 delay=200 -->

## Beams effect

Text is revealed by converging light beams.

<!-- tpres anim=tte:rings dur=1800 delay=700 -->

### Rings effect

Expanding rings reveal the text from the center outward.

---

<!-- tpres transition=tte:swarm dur=2500 -->

# Swarm and Flow Effects

<!-- tpres anim=tte:swarm dur=2000 delay=300 -->

## Swarm effect

Text particles swarm together to form the final shape.

<!-- tpres anim=tte:waves dur=1800 delay=900 -->

### Waves effect

Text appears through undulating wave motion.

---

# Combining TTE with Custom Timing

## TTE effects respect all timing controls

<!-- tpres anim=tte:decrypt dur=3000 delay=1500 -->

```python
class DramaticReveal:
    """
    A 3-second decrypt effect with a 1.5-second delay.
    
    The TTE effect runs for the full duration you specify,
    giving you precise control over pacing.
    """
    effect = "tte:decrypt"
    duration_ms = 3000
    delay_ms = 1500
```

---

<!-- tpres transition=tte:matrix dur=3500 -->

# TTE as Transitions

## All TTE effects work as slide transitions

Use transition=te:<effect> for any of the effects shown above.
The entire slide is transformed by the effect.

<!-- tpres anim=tte:laseretch dur=2500 delay=500 -->

### Laser etch effect

Text appears as if etched by a precision laser beam.

---

# Available TTE Effects

## Complete list (35 effects)

**Transitions & entrances:**
- tte:slide • tte:swipe • tte:wipe • tte:sweep
- tte:expand • tte:spray • tte:scattered

**Text effects:**
- tte:decrypt • tte:typewriter • tte:print
- tte:highlight • tte:colorshift • tte:errorcorrect

**Particle effects:**
- tte:bubbles • tte:fireworks • tte:swarm • tte:smoke
- tte:rain • tte:snow • tte:beams • tte:spotlights

**Geometric effects:**
- tte:rings • tte:orbittingvolley • tte:bouncyballs
- tte:middleout • tte:overflow • tte:pour

**Atmospheric effects:**
- tte:blackhole • tte:burn • tte:laseretch • tte:matrix
- tte:thunderstorm • tte:unstable

**Retro/glitch effects:**
- tte:vhstape • tte:glitch • tte:synthgrid

**Special effects:**
- tte:binarypath • tte:crumble • tte:randomsequence

---

<!-- tpres transition=fade dur=800 -->

# FIGlet Text Styling

## Large ASCII art text with pyfiglet

tpres uses pyfiglet to render headings as large ASCII art. The font is
configurable via the style's [typography] section.

The heading above is rendered in FIGlet style. This works with any
heading level (# through ######).

Titles are formatted to the canvas width (pyfiglet's -w option): a title
too wide for the terminal wraps into stacked art blocks instead of being
clipped. Enlarge the window and long titles unwrap back to one line.

---

<!-- tpres transition=fade dur=800 -->

# FIGlet with Animation

## Combine FIGlet with entrance effects

<!-- tpres anim=fade-in dur=1200 -->

# ANIMATED TITLE

This heading fades in over 1.2 seconds while rendered in FIGlet style.

<!-- tpres anim=typewriter dur=2000 delay=500 -->

# CODE REVEALS TOO

Even subheadings can use typewriter effects. The FIGlet rendering
applies to all heading levels.

---

<!-- tpres transition=slide-left dur=600 -->

# FIGlet Fonts

## Customizing the ASCII art style

The default font is "standard", but you can specify any pyfiglet font:

```toml
[typography]
title_font = "big"           # or: slant, small, banner3, digital, etc.
```

Over 600 fonts available at:
https://pyfiglet.readthedocs.io/en/latest/figfonts/

Fonts can also be loaded from custom .flf files in ~/.config/tpres/fonts/

---

<!-- tpres transition=wipe dur=1000 -->

# Summary: Directives

## What you can control

**Per-slide:**
- transition= — cut, fade, wipe, slide-left/right/up/down, black, white, morph, tte:*
- dur= — transition duration in milliseconds (or s suffix for seconds)

**Per-element:**
- anim= — fade-in, slide-in, typewriter, tte:*
- dur= — animation duration
- delay= — delay before animation starts (independent mode only)
- start= — independent | with-previous | after-previous
- Combine with id= for Magic Move matching

---

# Summary: Timing Modes

## How animations coordinate

**Independent** (default):
- Each element starts after its own delay from slide entry
- Use delay= to stagger animations manually

**With previous:**
- Element starts at the same time as the previous element
- Use start=with-previous for synchronized reveals

**After previous:**
- Element starts after the previous element completes
- Use start=after-previous for automatic chaining

**Defaults:**
- Style [transition] section sets deck-wide defaults
- Style [anim] section sets element animation defaults
- Per-slide and per-element directives override style defaults

## Try it yourself

```bash
tpres present examples/timing.md
```

Every timing value shown here is fully customizable. Create the
pacing that matches your presentation style.
