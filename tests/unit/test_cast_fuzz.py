"""Escaping fuzz for the cast writer (FR-RECORD-03: "the writer owns all
JSON escaping (control characters) — fuzz-tested").

Every generated payload must survive ``CastSink.frame`` → file → ``json.loads``
with byte-exact fidelity, and every emitted line must be single-line valid
NDJSON regardless of payload content.
"""

from __future__ import annotations

import io
import json
import random

import pytest

from tpres.record.cast import CastSink

# Payloads that break naive writers: quotes, backslashes, control characters,
# line terminators, NUL, the exact escape sequences tpres itself emits, and
# multi-byte/combining text.
SYSTEMATIC_PAYLOADS = [
    b"",
    b"\x00",
    b"\x1b[H\x1b[2;1H",
    b'"quoted"',
    b"back\\slash",
    b'both\\"quotes',
    b"line\nbreak\r\nreturn\rcarriage",
    b"\ttab\x0bvertical\x0cform",
    b"\x7fdel\x01\x02\x1f",
    b"\xc3\xa9caf\xc3\xa9",  # utf-8 accented
    b"\xe2\x96\x80\xe2\x96\x84\xe2\x96\x88",  # half-block glyphs
    b"\xf0\x9f\x98\x80 emoji",
    b'mixed \x00\x1b[0m \xe2\x96\x88 "\\\n',
    b"\xed\xa0\xbdlone surrogate-ish utf-8",  # invalid utf-8 (surrogateescape path)
    bytes(range(1, 256)),  # every byte except NUL
]


def _roundtrip(payload: bytes) -> str:
    out = io.BytesIO()
    sink = CastSink(out, clock=lambda: 0.0)
    sink.frame(payload, None)
    if not payload:
        assert out.getvalue() == b""  # empty payloads write no event
        return ""
    raw = out.getvalue().decode("utf-8")
    lines = raw.split("\n")
    assert lines[-1] == ""
    assert len(lines) == 2, "event must be exactly one NDJSON line"
    line = lines[0]
    assert "\r" not in line
    event = json.loads(line)
    assert isinstance(event, list) and event[1] == "o"  # v2 spec: [time, code, data]
    assert event[0] == 0.0
    # surrogateescape decode → the payload's lossy utf-8 string form
    return event[2]


@pytest.mark.parametrize("payload", SYSTEMATIC_PAYLOADS, ids=range(len(SYSTEMATIC_PAYLOADS)))
def test_systematic_payloads_round_trip(payload: bytes) -> None:
    got = _roundtrip(payload)
    expected = payload.decode("utf-8", errors="surrogateescape")
    assert got == expected


def test_generated_fuzz_round_trips() -> None:
    rng = random.Random(20261221)  # seeded: deterministic CI (NFR-05 spirit)
    alphabet = [
        *[chr(c) for c in range(0, 32)],  # control characters
        *[chr(c) for c in (34, 39, 92, 127)],  # " ' \ DEL
        "\n",
        "\r",
        "\t",
        "a",
        "Z",
        "0",
        " ",
        "é",
        "▀",
        "😀",
        "​",
    ]
    out = io.BytesIO()
    sink = CastSink(out, clock=lambda: 0.0)
    payloads: list[bytes] = []
    for _ in range(300):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 60)))
        payloads.append(text.encode("utf-8", errors="surrogateescape"))
    for payload in payloads:
        sink.frame(payload, None)
    sink.end()
    raw = out.getvalue().decode("utf-8")
    lines = raw.split("\n")
    assert lines[-1] == ""
    assert len(lines) == len(payloads) + 1
    for line, payload in zip(lines[:-1], payloads, strict=True):
        event = json.loads(line)
        assert event[2] == payload.decode("utf-8", errors="surrogateescape")


def test_no_raw_control_characters_in_the_stream() -> None:
    """The NDJSON stream itself carries no raw control bytes inside lines."""
    out = io.BytesIO()
    sink = CastSink(out, clock=lambda: 0.0)
    sink.frame(bytes(range(1, 128)), None)
    sink.end()
    for line in out.getvalue().decode("utf-8").splitlines():
        for char in line:
            assert char == "\t" or char >= " ", f"raw control char {char!r} in NDJSON line"
        json.loads(line)
