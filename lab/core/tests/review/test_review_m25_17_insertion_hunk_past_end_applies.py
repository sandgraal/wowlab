# Probe from review of m25/17-proposal-validator; reproduces a pure-insertion hunk stated at a line past the file's end being applied at the end
"""ADR-0044 (3): "The diff must apply cleanly to the file's current bytes";
`proposal.py`'s own docstring: a hunk whose old lines are not the file's
lines "at exactly the place it states (no offset, no fuzz)" is refused. A
hunk with an old count of 0 is an insertion after line N; for a 3-line file
N can be 0 to 3. `_apply` compares `lines[start:start]` (always `[]`) and
so accepts any N, then slices to the end: `@@ -1000,0 +1001 @@` is planned
as an append at line 4, a place the diff does not state.

Constructed addon tree in `tmp_path` (boundary input). The positive control
is the same insertion stated at line 3, which is accepted.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from wowlab_core import proposal

DATA = b"one\ntwo\nthree\n"


def _verdict(tmp_path: Path, hunk: str) -> proposal.Verdict:
    addon = tmp_path / "Foo"
    addon.mkdir(exist_ok=True)
    (addon / "Foo.toc").write_text("## Version: 1.0\nmain.lua\n")
    (addon / "main.lua").write_bytes(DATA)
    diff = f"--- a/main.lua\n+++ b/main.lua\n{hunk}\n+print('x')\n"
    doc = (
        'character = "A-B"\n\n[[change]]\nop = "patch"\naddon = "Foo"\nfile = "main.lua"\n'
        f'version = "1.0"\nsha256 = "{hashlib.sha256(DATA).hexdigest()}"\ndiff = {json.dumps(diff)}\n'
    )
    character = proposal.Character(name="A-B", binding_commands=frozenset(), spells=frozenset())
    return proposal.validate(doc.encode(), character, addons=tmp_path)


def test_control_an_insertion_after_the_last_line_applies_constructed(tmp_path: Path) -> None:
    verdict = _verdict(tmp_path, "@@ -3,0 +4 @@")
    assert verdict.ok
    assert isinstance(verdict.changes[0], proposal.PatchChange)
    assert verdict.changes[0].after == DATA + b"print('x')\n"


def test_an_insertion_stated_past_the_end_is_refused_constructed(tmp_path: Path) -> None:
    for hunk in ("@@ -4,0 +5 @@", "@@ -1000,0 +1001 @@"):
        verdict = _verdict(tmp_path, hunk)
        assert not verdict.ok, (hunk, verdict.changes)
        assert {r.rule for r in verdict.reasons} == {"patch-apply"}
