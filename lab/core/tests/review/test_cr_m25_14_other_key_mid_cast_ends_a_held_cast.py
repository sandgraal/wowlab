# Probe from review of m25/14-practice-compare; reproduces a failed press of another spell mid-cast ending a cast that a held re-press kept running
"""Constructed (L8: boundary inputs, labelled; no real file is needed).

Round 2 holds a failure of the spell being cast (`_Casts.held`) until its
success says it was a re-press. But a failure of any other spell calls
`settle()`, which closes the held failure as the cast's end and drops the
pending start. Pressing Shadow Bolt again and then Corruption while Shadow
Bolt is still being cast does not end the cast: its success follows at
2.5 s. wowlab then reads Shadow Bolt as cast in no time from 2.5 s, and
0.5 to 2.5 s as idle, a whole global cooldown the player spent casting.

Whether the client writes these failure lines for presses mid-cast is not
confirmed on a real log; the fixtures show "Not yet recovered" for
instant spells only. The positive controls are the same cast with only
the re-press, and with only the other key: both are busy from 0 to 2.5 s.
"""

from __future__ import annotations

import pytest

from wowlab_core import combatlog, practice

_ME = 'Player-1-0000000A,"Me-Realm-",0x511,0x80000000'
_DUMMY = 'Creature-0-1-1-1-31146-0000000001,"Training Dummy",0xa28,0x80000000'
_ADV = ",".join(["Player-1-0000000A", "0000000000000000", *["0"] * 17])
_HEADER = "COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,1.60.1,PROJECT_ID,18"
_NO_UNIT = "0000000000000000,nil,0x80000000,0x80000000"
_TIMINGS = {
    686: practice.SpellTiming(gcd_ms=1500, cooldown_ms=0),
    172: practice.SpellTiming(gcd_ms=1500, cooldown_ms=0),
}
_BUSY = "Another action is in progress"


def _rec(seconds: float, body: str) -> str:
    whole = int(seconds)
    ms = round((seconds - whole) * 1000)
    return f"1/2/2026 10:{whole // 60:02d}:{whole % 60:02d}.{ms:03d}-4  {body}\r\n"


def _start(t: float) -> str:
    return _rec(t, f'SPELL_CAST_START,{_ME},{_NO_UNIT},686,"Shadow Bolt",0x20')


def _success(t: float, spell: int, name: str) -> str:
    return _rec(t, f'SPELL_CAST_SUCCESS,{_ME},{_DUMMY},{spell},"{name}",0x20,{_ADV}')


def _fail(t: float, spell: int, name: str) -> str:
    return _rec(t, f'SPELL_CAST_FAILED,{_ME},{_NO_UNIT},{spell},"{name}",0x20,"{_BUSY}"')


def _shadow_bolt(presses: list[str]) -> tuple[float, float]:
    text = "".join(
        [
            _rec(0.0, _HEADER),
            _start(0.0),
            *presses,
            _success(2.5, 686, "Shadow Bolt"),
            _success(10.0, 172, "Corruption"),
        ]
    )
    entries = list(combatlog.tokenize(text.encode()))
    (segment,) = practice.find_segments(entries).segments
    timeline = practice.summarize(entries, segment, _TIMINGS).timeline
    assert timeline is not None
    (bolt,) = (c for c in timeline.casts if c.spell_name == "Shadow Bolt")
    return bolt.start, bolt.end


@pytest.mark.parametrize(
    "presses",
    [[_fail(0.5, 686, "Shadow Bolt")], [_fail(1.0, 172, "Corruption")]],
    ids=["re-press-only", "other-key-only"],
)
def test_positive_control_constructed(presses: list[str]) -> None:
    assert _shadow_bolt(presses) == (0.0, 2.5)


def test_a_re_press_then_another_key_keeps_the_cast_constructed() -> None:
    presses = [_fail(0.5, 686, "Shadow Bolt"), _fail(1.0, 172, "Corruption")]
    assert _shadow_bolt(presses) == (0.0, 2.5)
