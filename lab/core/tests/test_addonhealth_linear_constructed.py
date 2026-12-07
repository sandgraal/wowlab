"""The addon scan stays linear on hostile input (M25-22, review round 1).

CONSTRUCTED INPUT (hostile; ADR-0012 allows constructed input for hostile
and boundary tests). An addon's Lua is a stranger's text: each shape below
made a step of the first version quadratic, so one crafted 8 MiB file would
have stalled `wowlab addons scan` for days. Each is about 1 MiB here and is
held to a bound a quadratic step would miss by hours; ordinary code of the
same size takes about half a second.

- `"\\` repeated: an unclosed quote used to be rescanned from every byte.
- `a,` repeated: each name re-walked the rest of a would-be assignment list.
- `do ` repeated, then names: each name walked the whole block stack.
- long lines: `[^\\r\\n]{2001,}` retried from every start inside a line.
- `function(` repeated: each parameter list was read to the end of the file.
- `local load, load, …`: each name looked through the whole value list.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import pytest

from wowlab_core import addonhealth, luatokens

MIB = 1024 * 1024
BOUND_S = 10.0  # process CPU seconds for about 1 MiB


def _cpu(fn: Callable[[], object]) -> float:
    start = time.process_time()
    fn()
    return time.process_time() - start


def _repeat(unit: bytes, size: int = MIB) -> bytes:
    return unit * (size // len(unit))


SHAPES = {
    "unclosed-escaped-quotes": _repeat(b'"\\'),
    "unclosed-quotes-on-lines": _repeat(b'x = "' + b"a" * 60 + b"\n"),
    "name-list": _repeat(b"a,"),
    "deep-blocks": _repeat(b"do ", MIB // 2) + _repeat(b"x ", MIB // 2),
    "one-long-line": b"x = " + b"1" * MIB,
    "lines-just-over-the-limit": _repeat(b"y" * (addonhealth.LONG_LINE + 1) + b"\n"),
    "lines-just-under-the-limit": _repeat(b"y" * (addonhealth.LONG_LINE - 1) + b"\n"),
    "unclosed-parameter-lists": _repeat(b"function("),
    "local-dynamic-list": b"local " + _repeat(b"load,") + b"load = 1",
    "deep-functions": _repeat(b"f(function() ", MIB // 2) + _repeat(b"SendChatMessage('x') "),
    "string-char-starts": _repeat(b"string.char(1,"),
    "unclosed-long-brackets": _repeat(b"--[==[ [=[ "),
}


@pytest.mark.timeout(300)
@pytest.mark.parametrize("name", list(SHAPES))
def test_hostile_input_scans_in_linear_time_constructed(name: str) -> None:
    data = SHAPES[name]
    assert len(data) >= MIB // 2
    spent = _cpu(lambda: addonhealth.scan_lua(data, "x.lua"))
    assert spent < BOUND_S, f"{name}: {spent:.1f} s CPU to scan {len(data)} bytes"


@pytest.mark.timeout(300)
def test_the_tokenizer_alone_is_linear_on_unclosed_quotes_constructed() -> None:
    data = _repeat(b"'\\")
    spent = _cpu(lambda: luatokens.tokenize(data))
    assert spent < BOUND_S / 2, f"{spent:.1f} s CPU to tokenize {len(data)} bytes"


def test_ordinary_code_of_the_same_size_is_the_positive_control_constructed() -> None:
    data = _repeat(b'local x = "hello" -- c\nfoo(x, 1, 2)\nif x then y = 1 end\n')
    spent = _cpu(lambda: addonhealth.scan_lua(data, "x.lua"))
    assert spent < BOUND_S
