---
title: TPAS — Turbo Pascal for Apple Silicon
style: tech
---

<!-- tpres transition=tte:matrix dur=2500 -->

# TPAS

## Turbo Pascal 3.0, reborn for Apple Silicon

A full re-implementation of the classic Borland environment (1986) for
macOS on Apple Silicon:

- a full-screen TUI: menu, file pickers, compiler, runner
- Pascal → C → clang → native arm64 binaries
- zero third-party dependencies — plain Swift Package Manager

---

<!-- tpres transition=fade dur=600 -->

# What Is TPAS

## The 1986 original, running natively today

Turbo Pascal 3.0 shipped on the IBM PC in 1986. TPAS recreates that
experience on M-series Macs:

- the source of truth is the 1986 reference manual, bundled in the repo
- compiled programs run at full native speed — arm64, -O3
- CRT and GRAPH are built in — no unit files to hunt down
- the sample programs from the manual compile and run unmodified

---

<!-- tpres transition=wipe dur=500 -->

# The Pipeline

## Pascal in, native binary out

Every stage is Swift, inside TPASCore:

    hello.pas
        → Lexer      (TP3 syntax, {$} directives)
        → Parser     (recursive descent → AST)
        → Sema       (semantic analysis)
        → Codegen    (AST → C99 + embedded runtime)
        → clang -O3  (native arm64 Mach-O)

No intermediate files linger — the C is generated in memory unless you
ask for it with TPAS_DEBUG_C=1.

---

<!-- tpres transition=slide-left dur=500 -->

# Build It

## Swift 6, no dependencies

```sh
git clone <the tpas repo> && cd tpas
swift build                  # → .build/debug/TPAS
swift build -c release       # → .build/release/TPAS
```

Requirements: macOS on Apple Silicon, a Swift 6.x toolchain, and clang
(ships with Xcode command line tools). That is the whole list.

---

<!-- tpres transition=slide-up dur=500 -->

# Command Line

## The TUI is optional

```sh
./TPAS                       # launch the TUI
./TPAS hello.pas             # TUI, opening hello.pas
./TPAS --file hello.pas      # the same, explicit flag
./TPAS --compile hello.pas   # compile only → hello.com
./TPAS --compile hello.pas -o out.bin
```

Output is a native Mach-O binary; the .com extension is pure
tradition.

---

<!-- tpres transition=fade dur=600 -->

# The TUI

## A faithful 1986 workflow

The full-screen menu drives everything:

    L  working directory        W  work file
    M  main file                E  edit (your editor)
    C  compile                  R  run
    D  directory listing        O  options
    Q  quit

A compile error appears on the menu; one keypress acknowledges it and
the file reopens in your editor at the offending line. ^C interrupts a
running program and returns to the menu.

---

<!-- tpres transition=wipe dur=600 -->

# Editor Handoff

## Your editor, TPAS conventions

Editing is delegated the way git commit reaches an editor:

- the saved setting, then $VISUAL, then $EDITOR, then vim
- vim-family editors get the cursor line passed for error jumps
- a bundled Pascal syntax script colors vim and nvim identically

No built-in editor to learn — the keys you already know.

---

<!-- tpres transition=fade dur=700 -->

# The Language

## The full TP3 type system

- scalars: Integer, Byte, Real, Boolean, Char
- arrays, records — including variant records
- sets, strings, pointers, absolute variables
- typed and text files
- procedures and functions, FORWARD declarations
- # control-character constants

---

<!-- tpres transition=wipe dur=500 -->

# Control Flow

## Every statement from the manual

```pascal
if balance > 0 then ...
case code of
  1: DrawBar;
  2: DrawLine;
end;
for i := 1 to 10 do Process(i);
while not Eof(f) do ReadBlock(rec);
repeat until Done;
with header do begin Title := 'x'; end;
goto Cleanup;
```

if / case / for / while / repeat / with / goto / labels — all of it,
including the with statement and variant-record overlays.

---

<!-- tpres transition=slide-left dur=500 -->

# Stdlib

## The standard routines, per the manual

```pascal
Str(x, s);  Val(s, x, code);  Pos(sub, s);
Copy(s, i, n);  Delete(s, i, n);  Insert(t, s, i);
Concat(a, b);  UpCase(c);  Chr(o);  Ord(c);
Trunc(r);  Round(r);  Sqr(x);  Sqrt(x);
Sin(t);  Cos(t);  Exp(x);  Ln(x);  Abs(x);
Hi(w);  Lo(w);  Odd(n);  Succ(x);  Pred(x);
New(p);  Dispose(p);  Move(a, b, n);  FillChar(b, n, c);
Random(i);  Randomize;  ParamCount;  ParamStr(i);
Eof(f);  Eoln(f);  IOResult;
```

Read/Write family is type-aware: field widths, TP3 numeric constants
including $hex and &oct.

---

<!-- tpres transition=fade dur=600 -->

# Files

## Typed files and CP/M devices

- Assign / Reset / Rewrite / Close / Append / Erase
- BlockRead / BlockWrite, Seek, Flush, FileSize
- Chain / Execute for program launching
- CON: and LST: device names
- the ^Z end-of-file rule for text files
- variant-record file headers, TURBO-Access style

---

<!-- tpres transition=tte:vhstape dur=2000 -->

# Machine Access

## A 16-bit PC lives inside

Programs reach the emulated machine directly:

- Mem / MemW — seg:ofs addressing with Seg/Ofs round-tripping
- Intr — INT 10H video state, INT 16H keyboard
- MsDos — the $3C/$40/$3E file API

Built on those: two text pages at B0000/B8000 mirrored to your terminal
with CP/M-style graphics characters, and the terminal as a raw keyboard.
MicroStar and the Turbo Editor Toolbox samples compile and run.

---

<!-- tpres transition=tte:matrix dur=2500 -->

# Graphics

## CGA in a Cocoa window

Programs using the graphics routines link an embedded runtime:

- modes: GraphColorMode (320×200 CGA), HiRes (640×200), and a hi-res
  window mode at a user-chosen size
- the 16-color CGA palette, plus RGB() for exact 24-bit colors
- Plot, Line, Bar, Rectangle, Circle, Arc, FillShape, FillPattern
- turtle graphics (Forward, Back, Turn) and Sound/NoSound

{$I GRAPH.P} resolves to a built-in header — no GRAPH.P needed.

---

<!-- tpres transition=fade dur=600 -->

# Codegen

## Pascal to C99, done properly

- type-aware Write/Writeln with field widths
- runtime helpers for strings, sets, pointers, file I/O
- binary typed-file I/O
- overlays parse; native binaries keep every subprogram resident,
  so .000/.001 overlay files are not needed at run time

---

<!-- tpres transition=wipe dur=500 -->

# Debugging

## When the compiler misbehaves

Environment switches, on every run:

    TPAS_DEBUG_C=1    print the generated C code
    TPAS_DEBUG_PAS=1  dump the include-expanded Pascal
    TPAS_KEEP_C       keep the temp .c for a post-mortem
    TPAS_DEBUG_G      build with clang -g, ready for lldb

Compile errors report line and column on stderr; warnings never fail
the build, and the TUI jumps your editor to the offending line.

---

<!-- tpres transition=wipe dur=500 -->

# Tests

## Verified against the originals

```sh
swift test
```

15 suites, ~486 tests, one command:

- lexer, parser, semantic analysis, code generation
- end-to-end compile-and-run of the sample programs
- the graphics runtime and the machine intrinsics
- TUI: menu, picker, editor handoff, settings, key parsing

hello.pas and demo.pas are verified end-to-end on every run.

---

<!-- tpres transition=slide-up dur=600 -->

# Examples

## 24 programs, ready to run

The Turbo Pascal 3.0 example set — the manual's programs and the ones
shipped with the distribution:

    hello   demo    ANIMAL  BANNER  CALC    CAP
    CHICKEN  PLIFE  lister  SIGNS   ARGLIB  PP*

plus TPAS originals exercising the graphics work: GRAPHDEMO, TURTLE,
QIX, QIX2, HIRESDEMO. turb/, tutor/, and more/ hold reference sources
from the 1986 distribution.

---

<!-- tpres transition=tte:decrypt dur=2000 -->

# Pascal Time

## 1986 syntax, 2026 hardware

```pascal
program Hello;
begin
    Write('Hello, World! From my Pascal');
    Writeln;
end.
```

```sh
./TPAS --compile hello.pas && ./hello.com
```

The manual's first program, compiled and running natively — the whole
point of TPAS in four lines of Pascal.

---

<!-- tpres transition=fade dur=600 -->

# Limitations

## What is still deferred

- overlay files: declarations parse, subprograms stay resident
- inline assembly: asm blocks are not code-generated
- Rename, and the .COM/.CHN distinction (output is native Mach-O)

The roadmap lives in the repo's status notes; the core language,
files, graphics, and machine intrinsics are all implemented.

---

<!-- tpres transition=tte:beams dur=2500 -->

# Try It Today

## From source to a running .com

```sh
cd tpas
swift build -c release
.build/release/TPAS --compile examples/hello.pas -o hello
./hello
```

Hello, World! From my Pascal — on Apple Silicon, today.

Source of truth: the 1986 Turbo Pascal reference manual,
bundled in the repo.