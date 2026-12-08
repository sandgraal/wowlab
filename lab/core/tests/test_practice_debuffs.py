"""Practice: your debuffs on other units (M25-48).

`PracticeSummary.debuffs`: per spell, the share of the segment at least one
unit had your debuff of it, read from the aura lines whose source is you
and whose aura type is `DEBUFF`, with a unit's death taking its debuffs off.
It is what a goal such as "Corruption uptime 95%" reads.

Graded on the owner's beta fight (`fixtures/macos/`, build 1.60.1.70009)
and open-world fight (`fixtures/macos-71139/`), real logs with provenance
rows, and on constructed logs built with `test_practice.py`'s helpers
(labelled `constructed`: every number is known in advance).
"""

from __future__ import annotations

from test_practice import _HEADER, BETA, DUMMY, FIXTURES, ME, _cast, _entries, _rec, _unit

from wowlab_core import combatlog, practice

PVP = FIXTURES / "macos-71139" / "forever" / "Logs" / "WoWCombatLog-080227_122158.txt"
SECOND = "Creature-0-1-1-1-31146-0000000002"


def _debuffed(unit: str, name: str = '"Second Dummy"') -> str:
    return f"{unit},{name},0xa28,0x80000000"


def _dot(t: float, event: str, spell: int, name: str, target: str = "") -> str:
    on = target or _unit(DUMMY)
    return _rec(t, f'{event},{_unit(ME)},{on},{spell},"{name}",0x20,DEBUFF')


def _died(t: float, unit: str) -> str:
    return _rec(t, f"UNIT_DIED,0000000000000000,nil,0x80000000,0x80000000,{unit},0")


def _summary(*lines: str) -> practice.PracticeSummary:
    entries = _entries("".join([_rec(0.0, _HEADER), *lines]))
    (segment,) = practice.find_segments(entries, gap=60.0).segments
    return practice.summarize(entries, segment)


def _uptime(s: practice.PracticeSummary) -> dict[str, tuple[float, float, bool]]:
    return {d.spell_name: (d.seconds, d.share, d.on_before_log) for d in s.debuffs}


# ─── real logs ───────────────────────────────────────────────────────────────


def test_the_beta_fights_dots_on_the_bat() -> None:
    """The beta fight: Corruption on the Vampiric Duskbat from 37.863 to
    49.841 and from 56.342 to the bat's death at 01:01.969 (the removed
    lines come just before UNIT_DIED), the segment 02:16:35.890 to
    02:17:01.968: 11.978 s + 5.626 s of 26.078 s."""
    (segment,) = practice.find_segments(combatlog.read_log(BETA)).segments
    s = practice.summarize(combatlog.read_log(BETA), segment)
    assert _uptime(s) == {
        "Bane of Agony": (20.818, 0.7983, False),
        "Corruption": (17.604, 0.6751, False),
        "Immolate": (14.894, 0.5711, False),
    }
    assert s.buffs == ()  # the debuffs are not buffs on you


def test_a_debuff_on_a_unit_when_logging_began_counts_from_the_segments_start() -> None:
    """The open-world fight: Corruption is first seen removed from a Snapjaw,
    with no applied line since the log header: it was on before logging
    began, so it counts from the segment's start."""
    (segment,) = practice.find_segments(combatlog.read_log(PVP)).segments
    s = practice.summarize(combatlog.read_log(PVP), segment)
    up = _uptime(s)
    assert up["Corruption"][2] is True
    assert 0 < up["Corruption"][1] <= 1


# ─── constructed ─────────────────────────────────────────────────────────────


def test_one_dot_applied_and_removed_constructed() -> None:
    s = _summary(
        _cast(10.0, 172, "Corruption"),
        _dot(10.0, "SPELL_AURA_APPLIED", 172, "Corruption"),
        _dot(25.0, "SPELL_AURA_REMOVED", 172, "Corruption"),
        _cast(30.0, 686, "Shadow Bolt"),
    )
    assert _uptime(s) == {"Corruption": (15.0, 0.75, False)}


def test_two_units_count_once_while_both_have_it_constructed() -> None:
    """On the dummy 10 to 20 s, on a second unit 15 to 28 s: up 18 s of 20."""
    s = _summary(
        _cast(10.0, 172, "Corruption"),
        _dot(10.0, "SPELL_AURA_APPLIED", 172, "Corruption"),
        _dot(15.0, "SPELL_AURA_APPLIED", 172, "Corruption", _debuffed(SECOND)),
        _dot(20.0, "SPELL_AURA_REMOVED", 172, "Corruption"),
        _dot(28.0, "SPELL_AURA_REMOVED", 172, "Corruption", _debuffed(SECOND)),
        _cast(30.0, 686, "Shadow Bolt"),
    )
    assert _uptime(s) == {"Corruption": (18.0, 0.9, False)}


def test_a_units_death_takes_its_debuffs_off_constructed() -> None:
    """No removed line: the dummy dies at 16 s."""
    s = _summary(
        _cast(10.0, 172, "Corruption"),
        _dot(10.0, "SPELL_AURA_APPLIED", 172, "Corruption"),
        _died(16.0, _unit(DUMMY)),
        _cast(30.0, 686, "Shadow Bolt"),
    )
    assert _uptime(s) == {"Corruption": (6.0, 0.3, False)}


def test_a_refresh_and_a_second_applied_keep_it_on_constructed() -> None:
    s = _summary(
        _cast(10.0, 172, "Corruption"),
        _dot(10.0, "SPELL_AURA_APPLIED", 172, "Corruption"),
        _dot(14.0, "SPELL_AURA_REFRESH", 172, "Corruption"),
        _dot(18.0, "SPELL_AURA_APPLIED", 172, "Corruption"),
        _dot(22.0, "SPELL_AURA_REMOVED", 172, "Corruption"),
        _cast(30.0, 686, "Shadow Bolt"),
    )
    assert _uptime(s) == {"Corruption": (12.0, 0.6, False)}


def test_a_debuff_carried_from_before_logging_covers_what_came_before_constructed() -> None:
    """On the second unit 12 to 14 s, then the dummy's Corruption is first
    seen refreshed at 20 s (on since logging began, 0 s) and removed at
    24 s: up from the segment's start, 10 s, to 24 s, 14 s of 20, the
    second unit's stretch inside it counted once."""
    s = _summary(
        _cast(10.0, 172, "Corruption"),
        _dot(12.0, "SPELL_AURA_APPLIED", 172, "Corruption", _debuffed(SECOND)),
        _dot(14.0, "SPELL_AURA_REMOVED", 172, "Corruption", _debuffed(SECOND)),
        _dot(20.0, "SPELL_AURA_REFRESH", 172, "Corruption"),
        _dot(24.0, "SPELL_AURA_REMOVED", 172, "Corruption"),
        _cast(30.0, 686, "Shadow Bolt"),
    )
    assert _uptime(s) == {"Corruption": (14.0, 0.7, True)}


def test_a_debuff_still_on_at_the_end_counts_to_the_end_constructed() -> None:
    s = _summary(
        _cast(10.0, 172, "Corruption"),
        _dot(26.0, "SPELL_AURA_APPLIED", 172, "Corruption"),
        _cast(30.0, 686, "Shadow Bolt"),
    )
    assert _uptime(s) == {"Corruption": (4.0, 0.2, False)}


def test_others_debuffs_and_debuffs_on_you_are_not_yours_constructed() -> None:
    other = "Player-1-0000000B"
    s = _summary(
        _cast(10.0, 172, "Corruption"),
        _rec(
            11.0,
            f'SPELL_AURA_APPLIED,{_unit(other)},{_unit(DUMMY)},172,"Corruption",0x20,DEBUFF',
        ),
        _rec(
            12.0, f'SPELL_AURA_APPLIED,{_unit(DUMMY)},{_unit(ME)},1833,"Invented Stun",0x1,DEBUFF'
        ),
        _cast(30.0, 686, "Shadow Bolt"),
    )
    assert s.debuffs == ()


def test_a_new_log_header_forgets_what_was_on_constructed() -> None:
    """Applied before a new header and never removed: after the header it is
    not known to be on, and the segment after the header does not count it."""
    entries = _entries(
        "".join(
            [
                _rec(0.0, _HEADER),
                _dot(5.0, "SPELL_AURA_APPLIED", 172, "Corruption"),
                _rec(8.0, _HEADER),
                _cast(10.0, 686, "Shadow Bolt"),
                _cast(30.0, 686, "Shadow Bolt"),
            ]
        )
    )
    segments = practice.find_segments(entries, gap=60.0).segments
    s = practice.summarize(entries, segments[-1])
    assert s.debuffs == ()


def test_two_ranks_on_two_units_at_once_count_once_constructed() -> None:
    """Rank 1 (172) on the dummy 10 to 20 s and rank 2 (6222) on a second
    unit 12 to 24 s: one debuff by name, up 14 s of 20, not 22."""
    s = _summary(
        _cast(10.0, 172, "Corruption"),
        _dot(10.0, "SPELL_AURA_APPLIED", 172, "Corruption"),
        _dot(12.0, "SPELL_AURA_APPLIED", 6222, "Corruption", _debuffed(SECOND)),
        _dot(20.0, "SPELL_AURA_REMOVED", 172, "Corruption"),
        _dot(24.0, "SPELL_AURA_REMOVED", 6222, "Corruption", _debuffed(SECOND)),
        _cast(30.0, 686, "Shadow Bolt"),
    )
    assert _uptime(s) == {"Corruption": (14.0, 0.7, False)}
    assert [d.spell_id for d in s.debuffs] == [172]  # the first rank seen names it


def test_two_ranks_on_one_unit_stay_on_until_both_are_off_constructed() -> None:
    s = _summary(
        _cast(10.0, 172, "Corruption"),
        _dot(10.0, "SPELL_AURA_APPLIED", 172, "Corruption"),
        _dot(11.0, "SPELL_AURA_APPLIED", 6222, "Corruption"),
        _dot(15.0, "SPELL_AURA_REMOVED", 172, "Corruption"),
        _dot(18.0, "SPELL_AURA_REMOVED", 6222, "Corruption"),
        _cast(30.0, 686, "Shadow Bolt"),
    )
    assert _uptime(s) == {"Corruption": (8.0, 0.4, False)}


def test_the_spell_bound_counts_what_is_left_out_constructed() -> None:
    d = practice._Debuffs(0.0, 10.0)
    for k in range(practice.MAX_SPELLS + 3):
        d.feed(50_000 + k, f"Invented Curse {k}", "UNIT", "applied", 1.0)
    assert len(d.debuffs) == practice.MAX_SPELLS and d.left_out == 3
    assert len(d.done()) == practice.MAX_SPELLS
