# Probe from review of m25/17-proposal-validator; reproduces hidden characters in hunk headers, file headers, no-newline markers, context and removed lines (and some format characters in added lines) passing validation
"""ADR-0044 (2): every patch is shown to the player as a diff and applied
only on their confirm, so the diff the player reads must be what it seems.
The round-1 `patch-text` rule reads only `+` lines. The player reads every
line of the diff, and a terminal acts on ESC or CR wherever it is: an ESC
`[8m` (conceal) in a hunk header hides the `+` line after it; a CR inside a
header rewinds it; the same in a file header after its tab, in a
`\\ No newline` marker, or in a context or `-` line (where the file itself
holds it). Each must be refused (`patch-text` or `format`).

Also, from the security re-check, format characters in added lines that the
round-1 list misses: a tag character (U+E0041), VARIATION SELECTOR-16
(U+FE0F), HANGUL FILLER (U+3164), INVISIBLE TIMES (U+2062).

Constructed addon trees in `tmp_path` (hostile input). Controls: each case
with the hidden text left out is accepted, and so is a clean CRLF diff.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from wowlab_core import proposal

CHARACTER = proposal.Character(name="A-B", binding_commands=frozenset(), spells=frozenset())
ESC = chr(0x1B) + "[8m"
CR = chr(0x0D)


def _q(text: str) -> str:
    """`text` as a TOML basic string, every non-printable-ASCII character
    escaped."""
    out = ['"']
    for ch in text:
        o = ord(ch)
        if ch in '"\\':
            out.append("\\" + ch)
        elif 0x20 <= o < 0x7F:
            out.append(ch)
        elif o <= 0xFFFF:
            out.append(f"\\u{o:04X}")
        else:
            out.append(f"\\U{o:08X}")
    out.append('"')
    return "".join(out)


def _verdict(tmp_path: Path, data: bytes, diff: str) -> proposal.Verdict:
    addon = tmp_path / "Foo"
    addon.mkdir()
    (addon / "Foo.toc").write_text("## Version: 1.0\nmain.lua\n")
    (addon / "main.lua").write_bytes(data)
    doc = (
        'character = "A-B"\n\n[[change]]\nop = "patch"\naddon = "Foo"\nfile = "main.lua"\n'
        f'version = "1.0"\nsha256 = "{hashlib.sha256(data).hexdigest()}"\n'
        f"diff = {_q(diff)}\n"
    )
    return proposal.validate(doc.encode(), CHARACTER, addons=tmp_path)


def _case(name: str, hidden: str) -> tuple[bytes, str]:
    """The file and the diff of case `name`, with `hidden` placed in it."""
    head = "--- a/main.lua\n+++ b/main.lua\n"
    if name == "hunk-header":
        return b"one\ntwo\n", f"{head}@@ -2 +2 @@ {hidden}\n-two\n+evil()\n"
    if name == "hunk-header-cr":
        return b"one\ntwo\n", f"{head}@@ -2 +2 @@ x{hidden}y\n-two\n+TWO\n"
    if name == "file-header":
        return b"one\ntwo\n", (
            f"--- a/main.lua\t{hidden}\n+++ b/main.lua\n@@ -2 +2 @@\n-two\n+TWO\n"
        )
    if name == "no-newline-marker":
        return b"one\ntwo", f"{head}@@ -2 +2 @@\n-two\n\\ {hidden}\n+TWO\n\\ x\n"
    if name == "context-line":
        data = f"one{hidden}\ntwo\n".encode()
        return data, f"{head}@@ -1,2 +1,2 @@\n one{hidden}\n-two\n+TWO\n"
    if name == "removed-line":
        data = f"one\ntwo{hidden}\n".encode()
        return data, f"{head}@@ -2 +2 @@\n-two{hidden}\n+TWO\n"
    raise AssertionError(name)


CASES = [
    pytest.param("hunk-header", ESC, id="esc-in-hunk-header"),
    pytest.param("hunk-header-cr", CR, id="cr-in-hunk-header"),
    pytest.param("file-header", ESC, id="esc-after-tab-in-file-header"),
    pytest.param("no-newline-marker", ESC, id="esc-in-no-newline-marker"),
    pytest.param("context-line", ESC, id="esc-in-context-line"),
    pytest.param("removed-line", ESC, id="esc-in-removed-line"),
]


@pytest.mark.parametrize(("name", "hidden"), CASES)
def test_control_the_same_diff_without_the_hidden_text_is_accepted_constructed(
    tmp_path: Path, name: str, hidden: str
) -> None:
    data, diff = _case(name, "")
    verdict = _verdict(tmp_path, data, diff)
    assert verdict.ok, [(r.rule, r.detail) for r in verdict.reasons]


def test_control_a_clean_crlf_diff_is_accepted_constructed(tmp_path: Path) -> None:
    diff = "--- a/main.lua\n+++ b/main.lua\n@@ -2 +2,2 @@\n-two\r\n+TWO\r\n+three\r\n"
    verdict = _verdict(tmp_path, b"one\r\ntwo\r\n", diff)
    assert verdict.ok, [(r.rule, r.detail) for r in verdict.reasons]


@pytest.mark.parametrize(("name", "hidden"), CASES)
def test_a_hidden_character_outside_an_added_line_is_refused_constructed(
    tmp_path: Path, name: str, hidden: str
) -> None:
    data, diff = _case(name, hidden)
    verdict = _verdict(tmp_path, data, diff)
    assert not verdict.ok, f"{name}: accepted"
    assert {r.rule for r in verdict.reasons} & {"patch-text", "format"}, verdict.reasons


@pytest.mark.parametrize("code", [0xE0041, 0xFE0F, 0x3164, 0x2062], ids=lambda c: f"U+{c:04X}")
def test_a_format_character_in_an_added_line_is_refused_constructed(
    tmp_path: Path, code: int
) -> None:
    diff = f"--- a/main.lua\n+++ b/main.lua\n@@ -2 +2 @@\n-two\n+local x = 1{chr(code)}print(x)\n"
    verdict = _verdict(tmp_path, b"one\ntwo\n", diff)
    assert not verdict.ok, f"U+{code:04X} accepted in an added line"
    assert "patch-text" in {r.rule for r in verdict.reasons}
