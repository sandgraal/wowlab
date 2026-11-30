# Probe from review of m22/12-addon-reads-more; reproduces the addon's chatText leaving a bidirectional override in a kept chat line, rebuilt by its own removals
"""CONSTRUCTED INPUT (L8, hostile case). Crew.lua's `chatText` removes the
bidirectional embeddings and overrides (U+202A..U+202E, bytes E2 80 AA..AE),
then the isolates (E2 81 A6..A9), then control characters and `|`, each in
one `gsub` pass. A removal can join the bytes on either side into a
sequence an earlier pass already looked for: `E2 80 | AE` loses its `|`
and becomes U+202E (RIGHT-TO-LEFT OVERRIDE), and `E2 80 E2 80 AA AE` loses
its inner U+202A and becomes U+202E too. The book's own rule (Crew.lua's
comment, `docs/LAB_FORMATS.md` amendment of 2026-11-29, the README) is that
no kept `text` holds a bidirectional embedding, override or isolate.

Lua is never run (L3): the source is checked to make the three passes in
this order (the pinned text of test_m22_12_chat.py), and the line-for-line
Python model of `chatText` in that test file is played. The positive
control is a plain U+202E, which the model removes."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "tests" / "addon"))

import test_m22_12_chat as m  # noqa: E402

RLO = chr(0x202E).encode()


def test_the_source_makes_the_three_passes_in_this_order() -> None:
    text = m._text(m._flow(), "chatText")
    embeds = text.index("embeds = string . gsub ( head")
    isolates = text.index("isolates = string . gsub ( embeds")
    removed = text.index("removed = string . gsub ( isolates")
    assert embeds < isolates < removed


def test_a_plain_override_is_removed() -> None:
    assert m.chat_text(m.Client(), b"a" + RLO + b"b", False) == b"ab"


def test_a_removed_bar_does_not_leave_an_override() -> None:
    got = m.chat_text(m.Client(), b"a\xe2\x80|\xaeb", False)
    assert got is not None and RLO not in got, got


def test_a_removed_embedding_does_not_leave_an_override() -> None:
    got = m.chat_text(m.Client(), b"a\xe2\x80\xe2\x80\xaa\xaeb", False)
    assert got is not None and RLO not in got, got
