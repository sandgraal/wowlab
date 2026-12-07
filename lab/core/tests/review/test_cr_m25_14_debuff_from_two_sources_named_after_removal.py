# Probe from review of m25/14-practice-compare; reproduces a debuff two units put on you, both removed, named in every later idle stretch
"""Constructed (L8: boundary inputs, labelled; no real file is needed).

`practice._Inside` keeps one open debuff per spell id (`open[spell]`). When
a second unit puts the same debuff on you (two warlocks' Corruption in a
battleground), the second applied line overwrites the first's index, so
only the second is closed by a removed line; the first keeps `inf` as its
removal and `_timeline` names it in every idle stretch after it, long
after both were removed.

The positive control is the same debuff from one unit: removed at 3 s, it
is named in no stretch.
"""

from __future__ import annotations

from wowlab_core import combatlog, practice

_ME = 'Player-1-0000000A,"Me-Realm-",0x511,0x80000000'
_FOE = 'Player-1-0000000B,"Foe-Realm-",0x548,0x80000000'
_FOE2 = 'Player-1-0000000C,"Foe2-Realm-",0x548,0x80000000'
_DUMMY = 'Creature-0-1-1-1-31146-0000000001,"Training Dummy",0xa28,0x80000000'
_ADV = ",".join(["Player-1-0000000A", "0000000000000000", *["0"] * 17])
_HEADER = "COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,1.60.1,PROJECT_ID,18"
_TIMINGS = {686: practice.SpellTiming(gcd_ms=1500, cooldown_ms=0)}


def _rec(seconds: float, body: str) -> str:
    whole = int(seconds)
    ms = round((seconds - whole) * 1000)
    return f"1/2/2026 10:{whole // 60:02d}:{whole % 60:02d}.{ms:03d}-4  {body}\r\n"


def _cast(t: float) -> str:
    return _rec(t, f'SPELL_CAST_SUCCESS,{_ME},{_DUMMY},686,"Shadow Bolt",0x20,{_ADV}')


def _aura(t: float, source: str, event: str) -> str:
    return _rec(t, f'{event},{source},{_ME},172,"Corruption",0x20,DEBUFF')


def _idle(two_sources: bool) -> tuple[practice.IdleStretch, ...]:
    second = _FOE2 if two_sources else _FOE
    lines = [
        _rec(0.0, _HEADER),
        _cast(0.0),
        _aura(1.0, _FOE, "SPELL_AURA_APPLIED"),
        *([_aura(2.0, second, "SPELL_AURA_APPLIED")] if two_sources else []),
        _aura(3.0, _FOE, "SPELL_AURA_REMOVED"),
        *([_aura(3.1, second, "SPELL_AURA_REMOVED")] if two_sources else []),
        _cast(9.0),
        _cast(18.0),
        _cast(27.0),
    ]
    entries = list(combatlog.tokenize("".join(lines).encode()))
    (segment,) = practice.find_segments(entries).segments
    timeline = practice.summarize(entries, segment, _TIMINGS).timeline
    assert timeline is not None
    return timeline.idle


def test_positive_control_one_source_removed_is_not_named_later_constructed() -> None:
    later = [i for i in _idle(two_sources=False) if i.start > 3.1]
    assert len(later) == 2
    assert all(i.debuffs == () for i in later)


def test_two_sources_both_removed_are_not_named_later_constructed() -> None:
    later = [i for i in _idle(two_sources=True) if i.start > 3.1]
    assert len(later) == 2
    assert [i.debuffs for i in later] == [(), ()]
