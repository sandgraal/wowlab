# Probe from review of m25/17-proposal-validator; reproduces a dotless-i spelling of /script and a /click whose frame is split on a non-ASCII space escaping the code rule
"""LAB_PLAN §16.5 F3, amendment of 2026-10-21 and the note of 2026-12-01:
every spelling of SCRIPT, CONSOLE, DUMP and TABLEINSPECT is code, and so is
`/click` on a frame the record does not list (frames compared exactly).

- `/scr` U+0131 `pt` (dotless i): `str.casefold` leaves U+0131 as it is, so the
  command is not in the code set; an upper-casing comparison, as the client
  makes of a slash command, reads it as `/SCRIPT`. Refusing it is the safe
  side.
- `/click OkFrame<U+3000>Evil`: `str.split()` splits on the ideographic
  space and checks only `OkFrame`, which is listed; the frame text the line
  names is not `OkFrame`.

Constructed hostile input. Positive controls: `/click OkFrame` is accepted,
`/script print(1)` is refused as `code`.
"""

from __future__ import annotations

import json

import pytest

from wowlab_core import proposal

CHARACTER = proposal.Character(
    name="A-B", binding_commands=frozenset(), spells=frozenset(), frames=frozenset({"OkFrame"})
)


def _verdict(line: str) -> proposal.Verdict:
    doc = (
        'character = "A-B"\n\n[[change]]\nop = "macro add"\nscope = "character"\n'
        f'name = "n"\nbody = {json.dumps(line)}\n'
    )
    return proposal.validate(doc.encode(), CHARACTER)


def test_control_click_on_a_listed_frame_is_accepted_constructed() -> None:
    assert _verdict("/click OkFrame").ok


def test_control_script_is_code_constructed() -> None:
    assert "code" in {r.rule for r in _verdict("/script print(1)").reasons}


@pytest.mark.parametrize(
    "line",
    [
        pytest.param("/scr" + chr(0x131) + "pt print(1)", id="dotless-i-script"),
        pytest.param("/click OkFrame" + chr(0x3000) + "Evil", id="click-ideographic-space"),
    ],
)
def test_a_unicode_spelling_of_a_code_line_is_refused_constructed(line: str) -> None:
    verdict = _verdict(line)
    assert not verdict.ok
    assert "code" in {r.rule for r in verdict.reasons}
