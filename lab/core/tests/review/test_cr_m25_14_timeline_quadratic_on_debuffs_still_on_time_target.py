# Probe from review of m25/14-practice-compare; reproduces the timeline turning quadratic when debuffs stay on across many idle stretches
"""Constructed (L8: hostile input, labelled; no real file is needed).

`_timeline` keeps the debuffs still on you in a heap (`still_on`) and, for
each idle stretch, lists and sorts the whole heap (`held = sorted(...)`)
and builds the stretch's name list from all of it. A debuff whose removal
is never read (or one lost to the `open` overwrite) stays in the heap, so
with n such debuffs each before an idle stretch the work is n^2 / 2.
Measured on this branch, process time: 2,000 -> 0.17 s, 4,000 -> 0.64 s,
8,000 -> 2.53 s (four times per doubling); at the `MAX_SEGMENT_CASTS` cap
that is about 100 s. The S1 test in test_practice_compare.py holds the
strip to 10 s at the cap; this one holds it to the same bound with the
debuffs a crafted log can add (`_Inside` keeps up to the same cap).

The positive control is the same strip with each debuff removed before
its stretch: the heap empties and the strip is quick.
"""

from __future__ import annotations

import time

from wowlab_core import practice

_BOUND = 10.0


def _strip_seconds(removed: bool) -> float:
    n = practice.MAX_SEGMENT_CASTS
    casts = practice._Casts(None)
    inside = practice._Inside()
    for k in range(n):
        t = 1000.0 + 3.0 * k
        casts.success((686, "Shadow Bolt"), t)
        inside.debuff(t + 0.5, 10_000 + k, "Invented Curse")
        if removed:
            inside.debuff_off(t + 1.0, 10_000 + k)
    began = time.process_time()
    practice._timeline(casts, inside, 1000.0, 1000.0 + 3.0 * n)
    return time.process_time() - began


def test_positive_control_debuffs_removed_keep_the_strip_quick_constructed() -> None:
    assert _strip_seconds(removed=True) < _BOUND


def test_debuffs_never_removed_keep_the_strip_quick_constructed() -> None:
    took = _strip_seconds(removed=False)
    assert took < _BOUND, f"{took:.1f} s CPU for the strip at the cast cap"
