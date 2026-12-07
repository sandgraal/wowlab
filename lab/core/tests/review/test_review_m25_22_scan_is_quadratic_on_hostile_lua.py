# Probe from review of m25/22-addon-health; reproduces a 32 KB hostile .lua file making `luatokens.tokenize` and `addonhealth.scan_lua` run in quadratic time
"""CONSTRUCTED INPUT (hostile; ADR-0012 allows it for hostile-input tests).

Two shapes, each one line of 32 KB, well under `MAX_LUA_BYTES` (8 MiB):

- `"\\` repeated: every `"` starts a short string the `string` pattern
  scans to the end of the line before it fails (no closing quote), then the
  tokenizer steps one byte and starts again at the next `"`. The review
  measured 0.32 s at 5 KB, 1.18 s at 10 KB, 4.9 s at 20 KB and 34 s at 40 KB.
- `a,` repeated at the top level: `scan_lua` calls `_assigned_list` on each
  name followed by `,`, and it walks the rest of the list every time. The
  review measured 1.5 s at 10 KB, 6.0 s at 20 KB and 23.6 s at 40 KB.

Extrapolated to 8 MiB, one such file in a downloaded addon stalls `wowlab
addons scan` (and the UI's Commands form until its timeout) for days. A
linear tokenizer takes milliseconds at this size.

Positive control: 256 KB of ordinary code, eight times the hostile size,
scans well inside the bound (about 0.17 s measured).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

import pytest

from wowlab_core import addonhealth, luatokens

BOUND_S = 2.0  # process CPU seconds
SIZE = 32 * 1024


def _cpu(fn: Callable[[bytes], Any], data: bytes) -> float:
    start = time.process_time()
    fn(data)
    return time.process_time() - start


def test_ordinary_code_eight_times_larger_scans_in_bound_constructed() -> None:
    data = b'local x = "hello" -- c\nfoo(x, 1, 2)\n' * (8 * SIZE // 36)
    assert len(data) >= 8 * SIZE - 64
    assert _cpu(lambda d: addonhealth.scan_lua(d, "x.lua"), data) < BOUND_S


@pytest.mark.timeout(120)
def test_unclosed_escaped_quotes_tokenize_in_bounded_time_constructed() -> None:
    data = b'"\\' * (SIZE // 2)
    spent = _cpu(luatokens.tokenize, data)
    assert spent < BOUND_S, f"{spent:.1f} s CPU to tokenize {len(data)} bytes"


@pytest.mark.timeout(120)
def test_a_long_top_level_name_list_scans_in_bounded_time_constructed() -> None:
    data = b"a," * (SIZE // 2)
    spent = _cpu(lambda d: addonhealth.scan_lua(d, "x.lua"), data)
    assert spent < BOUND_S, f"{spent:.1f} s CPU to scan {len(data)} bytes"
