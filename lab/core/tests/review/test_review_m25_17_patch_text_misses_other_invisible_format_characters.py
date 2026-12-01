# Probe from review of m25/17-proposal-validator; reproduces patch `+` lines carrying U+2060, U+00AD, U+180E or U+206A-U+206F passing the new `patch-text` rule
"""Re-check of the `patch-text` fix (round 1). `proposal._HIDDEN` lists C0,
C1, the line separators, bidi controls and U+200B-U+200D and U+FEFF, but not
the other invisible format characters (Unicode category Cf): WORD JOINER
U+2060 (the zero-width no-break space's successor), SOFT HYPHEN U+00AD,
MONGOLIAN VOWEL SEPARATOR U+180E and the deprecated format controls
U+206A-U+206F. Each renders as nothing, so the diff the player reads is not
the bytes written (ADR-0044 (2)); the module's own docstring promises
"zero-width characters" are refused.

Constructed addon tree in `tmp_path` (hostile input). Positive control: TAB,
which the fix allows on purpose, is accepted.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from wowlab_core import proposal

CHARACTER = proposal.Character(name="A-B", binding_commands=frozenset(), spells=frozenset())
DATA = b"one\ntwo\n"


def _verdict(tmp_path: Path, char: str) -> proposal.Verdict:
    addon = tmp_path / "Foo"
    addon.mkdir()
    (addon / "Foo.toc").write_text("## Version: 1.0\nmain.lua\n")
    (addon / "main.lua").write_bytes(DATA)
    diff = f"--- a/main.lua\n+++ b/main.lua\n@@ -2 +2 @@\n-two\n+local x = 1{char}print(x)\n"
    doc = (
        'character = "A-B"\n\n[[change]]\nop = "patch"\naddon = "Foo"\nfile = "main.lua"\n'
        f'version = "1.0"\nsha256 = "{hashlib.sha256(DATA).hexdigest()}"\n'
        f"diff = {json.dumps(diff)}\n"
    )
    return proposal.validate(doc.encode(), CHARACTER, addons=tmp_path)


def test_control_a_tab_in_an_added_line_is_accepted_constructed(tmp_path: Path) -> None:
    assert _verdict(tmp_path, chr(0x09)).ok


@pytest.mark.parametrize(
    "code",
    [0x2060, 0x00AD, 0x180E, 0x206A, 0x206B, 0x206C, 0x206D, 0x206E, 0x206F],
    ids=lambda c: f"U+{c:04X}",
)
def test_an_added_line_with_an_invisible_format_character_is_refused_constructed(
    tmp_path: Path, code: int
) -> None:
    verdict = _verdict(tmp_path, chr(code))
    assert not verdict.ok, f"U+{code:04X} accepted in an added line"
    assert "patch-text" in {r.rule for r in verdict.reasons}
