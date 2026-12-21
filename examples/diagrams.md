---
title: Diagrams in tpres
style: tech
---

<!-- tpres layout=title -->
# Diagrams in tpres

Pluggable rendering — backends are detected at runtime

---

## D2 architecture diagram

```d2
server -> db: queries
server -> cache: reads
cache -> db: fallback
```

---

## Mermaid flow

```mermaid
flowchart LR
  md[markdown] --> tpres[tpres] --> terminal[terminal presentation]
```

---

## Math (LaTeX)

```latex
\frac{\partial^2 u}{\partial t^2} = c^2 \nabla^2 u
```

---

## Chemistry

```chem
CCO
```

---

## Backends

Check availability:

    tpres diag diagrams

Install to light up the slides above:

    brew install d2                      # D2 architecture diagrams
    npm i -g @mermaid-js/mermaid-cli     # mermaid
    brew install tectonic                # LaTeX math
    brew install open-babel              # chemistry (provides obabel)

Missing backends render a placeholder naming the language and the
missing binary — presentations never crash on a missing tool.