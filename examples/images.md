---
title: Images in tpres
style: default
---

<!-- tpres layout=title -->
# Images in tpres

<!-- tpres id:logo w=40 -->
![tpres demo](assets/tpres-demo.png)

---

<!-- tpres transition=morph -->
## Magic Move + images

<!-- tpres id:logo x=50 y=8 w=30 fit=cover -->
![tpres demo](assets/tpres-demo.png)

---

<!-- tpres transition=fade -->
## Protocol check

The image above renders via your terminal's best protocol:

- iTerm2 / WezTerm: iterm2 or kitty payloads
- Kitty / Ghostty: kitty payloads
- any truecolor terminal: half-block fallback (always works)

Check what was detected:

```
tpres diag terminal
```

Force a path for comparison:

```
TPRES_GFX=kitty     tpres present examples/images.md
TPRES_GFX=iterm2    tpres present examples/images.md
TPRES_GFX=sixel     tpres present examples/images.md
TPRES_GFX=halfblock tpres present examples/images.md
```