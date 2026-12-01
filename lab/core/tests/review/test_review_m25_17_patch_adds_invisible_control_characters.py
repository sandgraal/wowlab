# Probe from review of m25/17-proposal-validator; reproduces patch `+` lines carrying a lone CR, ESC, C1, line separators, bidi or zero-width characters being accepted
"""ADR-0044 (2): every patch is shown to the player as a diff and applied
only on their confirm. A `+` line holding a character a terminal or a
browser does not show as itself (a lone CR that rewinds the line, ESC that
starts a terminal sequence, C1, U+2028/U+2029, a bidi override or isolate,
a zero-width character) lets the diff the player reads differ from the bytes
written. `_hunks` and `_apply` check only for NUL, so each is accepted.

Constructed addon tree in `tmp_path` (hostile input). Positive control: a
CRLF file patched with CRLF `+` lines (the CR at the end of the line, before
LF) is still accepted.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from wowlab_core import proposal

CHARACTER = proposal.Character(name="A-B", binding_commands=frozenset(), spells=frozenset())


def _verdict(tmp_path: Path, data: bytes, diff: str) -> proposal.Verdict:
    addon = tmp_path / "Foo"
    addon.mkdir()
    (addon / "Foo.toc").write_text("## Version: 1.0\nmain.lua\n")
    (addon / "main.lua").write_bytes(data)
    doc = (
        'character = "A-B"\n\n[[change]]\nop = "patch"\naddon = "Foo"\nfile = "main.lua"\n'
        f'version = "1.0"\nsha256 = "{hashlib.sha256(data).hexdigest()}"\n'
        f"diff = {json.dumps(diff)}\n"
    )
    return proposal.validate(doc.encode(), CHARACTER, addons=tmp_path)


def test_control_a_crlf_file_with_crlf_added_lines_is_accepted_constructed(
    tmp_path: Path,
) -> None:
    data = b"one\r\ntwo\r\n"
    diff = "--- a/main.lua\n+++ b/main.lua\n@@ -2 +2,2 @@\n-two\r\n+TWO\r\n+three\r\n"
    verdict = _verdict(tmp_path, data, diff)
    assert verdict.ok, [(r.rule, r.detail) for r in verdict.reasons]
    assert isinstance(verdict.changes[0], proposal.PatchChange)
    assert verdict.changes[0].after == b"one\r\nTWO\r\nthree\r\n"


@pytest.mark.parametrize(
    "char",
    [
        pytest.param(chr(0x000D), id="lone-cr-inside-the-line"),
        pytest.param(chr(0x001B), id="esc"),
        pytest.param(chr(0x0085), id="c1-nel"),
        pytest.param(chr(0x2028), id="line-separator"),
        pytest.param(chr(0x2029), id="paragraph-separator"),
        pytest.param(chr(0x202E), id="bidi-rlo"),
        pytest.param(chr(0x2066), id="bidi-lri"),
        pytest.param(chr(0x200F), id="rlm"),
        pytest.param(chr(0x061C), id="alm"),
        pytest.param(chr(0x200B), id="zero-width-space"),
        pytest.param(chr(0xFEFF), id="zero-width-no-break"),
    ],
)
def test_an_added_line_with_a_hidden_character_is_refused_constructed(
    tmp_path: Path, char: str
) -> None:
    data = b"one\ntwo\n"
    diff = f"--- a/main.lua\n+++ b/main.lua\n@@ -2 +2 @@\n-two\n+local x = 1{char}print(x)\n"
    verdict = _verdict(tmp_path, data, diff)
    assert not verdict.ok, f"U+{ord(char):04X} accepted in an added line"
    assert verdict.changes == ()
