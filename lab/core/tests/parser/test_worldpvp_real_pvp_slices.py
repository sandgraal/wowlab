"""`worldpvp` on real player-versus-player slices of the launch client
(M22-15 follow-up; LAB_FORMATS §8, amendment of 2026-11-30).

Real inputs (L8), all three from one capture run of build 1.60.1.71139,
`fixtures/macos-71139/`, cut as whole lines from the owner's logs into a
scratch copy of the install and then run through
`scripts/lab_capture.py --pseudonymise-other-players --own-guid ...`
(provenance rows in `fixtures/README.md`):

- `WoWCombatLog-080227_122158.txt` (198 lines): an open-world fight in
  Hillsbrad Foothills. A hostile rogue (`Player-9998-00000034`,
  `"Labotheraz-Kidney-Roleplay PvP-US"`) kills the owner
  (`Player-9999-00000001`, a warlock) twice: once, then again after the
  Soulstone brings the owner back. The owner's imp (Hukrath) fights back;
  the owner's Corruption ticks on the rogue.
- `WoWCombatLog-081527_132845.txt` (83 lines): a duel between two other
  players, both flagged friendly to the logging player, with ranged, spell
  and melee damage between them.
- `WoWCombatLog-060727_055330.txt` (92 lines): entering Warsong Gulch with
  the log switched off for the match (the battleground grader,
  `test_worldpvp_battleground_slice.py`, waits for a slice with kills).
"""

from __future__ import annotations

import csv
from collections.abc import Iterable
from pathlib import Path

import pytest

from wowlab_core import combatlog, worldpvp

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
LOGS = FIXTURES / "macos-71139" / "forever" / "Logs"
WORLD_FIGHT = LOGS / "WoWCombatLog-080227_122158.txt"
DUEL = LOGS / "WoWCombatLog-081527_132845.txt"
BATTLEGROUND_ENTRY = LOGS / "WoWCombatLog-060727_055330.txt"
MAP_TABLE = FIXTURES / "wago" / "Map.1.60.1.71037.csv"

OWNER = "Player-9999-00000001"  # the capture tool's pseudonym for the owner
FOE = "Player-9998-00000034"  # the hostile rogue
DAMAGE = frozenset(
    {"SWING_DAMAGE", "SWING_DAMAGE_LANDED", "SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "RANGE_DAMAGE"}
)


def _maps() -> dict[int, int]:
    with MAP_TABLE.open(encoding="utf-8", newline="") as f:
        return worldpvp.map_types(csv.DictReader(f))


def _records(path: Path) -> list[combatlog.Record]:
    return [e for e in combatlog.read_log(path) if isinstance(e, combatlog.Record)]


def _scan(entries: Iterable[combatlog.Record]) -> worldpvp.WorldScan:
    return worldpvp.scan_entries(iter(entries), {OWNER: None}, maps=_maps(), second_names=True)


def _pet() -> str:
    """The owner's pet: the unit whose own swings name the owner in the
    advanced block's owner slot (LAB_FORMATS §8, 2026-11-24)."""
    pets = {
        r.fields[0]
        for r in _records(WORLD_FIGHT)
        if r.event == "SWING_DAMAGE" and r.fields[9] == OWNER and r.fields[0] != OWNER
    }
    assert len(pets) == 1, pets
    return str(pets.pop())


def _between_foe_and_you(r: combatlog.Record, you: frozenset[str]) -> bool:
    if r.event not in DAMAGE:
        return False
    ends = {r.fields[0], r.fields[4]}
    return FOE in ends and bool(ends & you)


def _ms(timestamp: str) -> int:
    """A line's time in milliseconds: its seconds and its own fraction."""
    seconds = worldpvp.seconds_of(timestamp)
    assert seconds is not None
    return seconds * 1000 + int(timestamp.rsplit(".", 1)[1][:3])


def _foe_hits(entries: Iterable[combatlog.Record]) -> int:
    scan = _scan(entries)
    [encounter] = scan.encounters
    [player] = encounter.players
    assert player.guid == FOE
    return player.hits


@pytest.mark.parser
def test_the_world_fight_is_one_encounter_with_the_hostile_player() -> None:
    scan = worldpvp.read_world(WORLD_FIGHT, {OWNER: None}, maps=_maps(), second_names=True)
    assert (scan.lines, scan.unparsed, scan.bad_lines) == (198, 0, 0)
    assert (scan.outside_world, scan.unknown_map, scan.no_zone, scan.left_out) == (0, 0, 0, 0)
    [encounter] = scan.encounters
    assert encounter.owner_guid == OWNER
    assert (encounter.zone, encounter.instance_id, encounter.by_map) == (
        "Hillsbrad Foothills",
        0,
        True,
    )
    [player] = encounter.players
    assert (player.guid, player.side, player.key) == (FOE, "foe", "Labotheraz-Kidney")
    assert (player.second_name, player.log_realm, player.region) == ("Kidney", "Roleplay PvP", "US")


@pytest.mark.parser
def test_a_paired_swing_counts_once_and_a_landed_only_swing_counts_once() -> None:
    records = _records(WORLD_FIGHT)
    you = frozenset({OWNER, _pet()})
    fight = [r for r in records if _between_foe_and_you(r, you)]
    swings = [r for r in fight if r.event == "SWING_DAMAGE"]
    landed = [r for r in fight if r.event == "SWING_DAMAGE_LANDED"]
    # Every player-on-player swing that landed is written twice, as
    # SWING_DAMAGE and SWING_DAMAGE_LANDED with the same attacker, target and
    # amount (field 27, after the 19-field block), at most 3 ms apart: 8 of
    # the rogue's on the owner and 3 of the imp's on the rogue.
    assert len(swings) == 11
    paired = []
    for s in swings:
        twin = [
            r
            for r in landed
            if r.fields[0] == s.fields[0]
            and r.fields[4] == s.fields[4]
            and r.fields[27] == s.fields[27]
            and r.offset - s.offset >= 0
            and abs(_ms(r.timestamp) - _ms(s.timestamp)) <= 3
        ]
        assert len(twin) == 1, s.offset
        paired.append(twin[0])
    # One SWING_DAMAGE_LANDED has no SWING_DAMAGE: a swing the owner's
    # Transformative Cocoon absorbed, written as SWING_MISSED ABSORB, then
    # SPELL_ABSORBED, then LANDED with amount 0 (base 99, 86 absorbed).
    [alone] = [r for r in landed if r not in paired]
    assert (alone.fields[0], alone.fields[4]) == (FOE, OWNER)
    # Fields after the block: amount, base amount, overkill, school,
    # resisted, blocked, absorbed.
    assert (alone.fields[27], alone.fields[28], alone.fields[33]) == ("0", "99", "86")
    before = [r for r in records if r.offset < alone.offset][-2:]
    assert [r.event for r in before] == ["SWING_MISSED", "SPELL_ABSORBED"]
    assert before[0].fields[8] == "ABSORB"

    # 40 damage lines between the rogue and the owner's side are 29 hits:
    # each pair once, the absorbed swing once.
    assert len(fight) == 40
    assert _foe_hits(records) == len(fight) - len(paired) == 29
    # Without its SWING_DAMAGE lines, each pair is a LANDED alone, still one
    # hit; without the LANDED lines, only the absorbed swing is lost.
    assert _foe_hits(r for r in records if r.event != "SWING_DAMAGE") == 29
    assert _foe_hits(r for r in records if r.event != "SWING_DAMAGE_LANDED") == 28
    assert _foe_hits(r for r in records if r is not alone) == 28


@pytest.mark.parser
def test_spell_damage_both_ways_counts_toward_the_encounter() -> None:
    records = _records(WORLD_FIGHT)
    you = frozenset({OWNER, _pet()})
    spells = [
        r
        for r in records
        if _between_foe_and_you(r, you) and r.event in {"SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE"}
    ]
    by_way = sorted((r.event, r.fields[0] == FOE, r.fields[4] == OWNER) for r in spells)
    # The rogue's Sinister Strike, Shank, Eviscerate and Instant Poison on
    # the owner (9), its Blade Flurry on the imp (5), and the owner's
    # Corruption ticks on the rogue (3).
    assert by_way.count(("SPELL_DAMAGE", True, True)) == 9
    assert by_way.count(("SPELL_DAMAGE", True, False)) == 5
    assert by_way.count(("SPELL_PERIODIC_DAMAGE", False, False)) == 3
    assert len(spells) == 17
    assert _foe_hits(r for r in records if r not in spells) == 29 - 17


@pytest.mark.parser
def test_the_logging_players_own_spell_and_ranged_damage_is_written() -> None:
    """Answers the M22-15 amendment's [verify]: the launch client writes the
    logging player's own ranged and spell damage (the 20:04 slice of
    2026-11-23 held none, for other players)."""
    own = {
        (r.event, str(r.fields[8]))
        for r in _records(WORLD_FIGHT)
        if r.fields[0] == OWNER and r.event in DAMAGE and str(r.fields[4]).startswith("Creature-")
    }
    assert ("RANGE_DAMAGE", "5019") in own  # Shoot (a wand), on a Snapjaw
    assert ("SPELL_DAMAGE", "1260198") in own  # Touch of the Grave
    assert ("SPELL_PERIODIC_DAMAGE", "6223") in own  # Corruption


@pytest.mark.parser
def test_a_creatures_swing_on_the_logging_player_is_written_twice() -> None:
    """Unlike the 20:04 slice (a creature's swing on another player was
    LANDED alone), a creature's swing on the logging player is a pair."""
    records = _records(WORLD_FIGHT)
    on_you = [
        r
        for r in records
        if r.event in {"SWING_DAMAGE", "SWING_DAMAGE_LANDED"}
        and str(r.fields[0]).startswith("Creature-")
        and r.fields[4] == OWNER
    ]
    events = [r.event for r in on_you]
    assert events.count("SWING_DAMAGE") == events.count("SWING_DAMAGE_LANDED") > 0


@pytest.mark.parser
def test_your_deaths_are_credited_to_the_hostile_player_whose_hit_killed_you() -> None:
    records = _records(WORLD_FIGHT)
    deaths = [r for r in records if r.event == "UNIT_DIED" and r.fields[4] == OWNER]
    assert len(deaths) == 2  # the Soulstone brought the owner back between them
    for death in deaths:
        swing, landed = [
            r
            for r in records
            if r.offset < death.offset
            and r.event in {"SWING_DAMAGE", "SWING_DAMAGE_LANDED"}
            and r.fields[4] == OWNER
        ][-2:]
        assert (swing.event, landed.event) == ("SWING_DAMAGE", "SWING_DAMAGE_LANDED")
        assert swing.fields[0] == landed.fields[0] == FOE
        # The killing swing: overkill (field 29) above 0 on both lines, and
        # the LANDED line's block (the unit hit, the owner) at health 0.
        assert int(str(swing.fields[29])) > 0 and swing.fields[29] == landed.fields[29]
        assert (landed.fields[8], landed.fields[10]) == (OWNER, "0")
        assert _ms(death.timestamp) - _ms(landed.timestamp) <= 3

    scan = _scan(records)
    [encounter] = scan.encounters
    assert encounter.died
    [player] = encounter.players
    assert (player.guid, player.killed_you, player.killed_by_you) == (FOE, True, False)


@pytest.mark.parser
def test_a_duel_between_two_other_players_is_no_encounter() -> None:
    records = _records(DUEL)
    between = [
        r
        for r in records
        if r.event in DAMAGE
        and str(r.fields[0]).startswith("Player-")
        and str(r.fields[4]).startswith("Player-")
    ]
    # How player-on-player damage is written: ranged, spell and periodic
    # lines, and each landed swing as SWING_DAMAGE then SWING_DAMAGE_LANDED.
    events = [r.event for r in between]
    assert events.count("RANGE_DAMAGE") == 5
    assert events.count("SPELL_DAMAGE") == 2
    assert events.count("SPELL_PERIODIC_DAMAGE") == 18
    assert events.count("SWING_DAMAGE") == events.count("SWING_DAMAGE_LANDED") == 4
    for s in (r for r in between if r.event == "SWING_DAMAGE"):
        after = between[between.index(s) + 1]
        assert after.event == "SWING_DAMAGE_LANDED"
        assert (after.fields[0], after.fields[4], after.fields[27]) == (
            s.fields[0],
            s.fields[4],
            s.fields[27],
        )
        assert after.timestamp == s.timestamp
    # Both duellists are flagged friendly to the logging player
    # (reaction 0x10), and neither is the owner: nothing to count.
    assert {str(r.fields[2]) for r in between} | {str(r.fields[6]) for r in between} == {"0x518"}
    assert not [r for r in records if OWNER in r.fields]
    scan = worldpvp.read_world(DUEL, {OWNER: None}, maps=_maps(), second_names=True)
    assert (scan.lines, scan.unparsed, scan.fights, scan.encounters) == (83, 0, 0, [])
    duellist = str(between[0].fields[4])
    as_duellist = worldpvp.read_world(DUEL, {duellist: None}, maps=_maps(), second_names=True)
    assert (as_duellist.fights, as_duellist.encounters) == (0, [])


@pytest.mark.parser
def test_entering_a_battleground_with_the_log_off_writes_its_zone_line_on_return() -> None:
    """How the launch client wrote entering Warsong Gulch with logging off
    for the match: at the next header (logging back on, 10 minutes later),
    a `ZONE_CHANGE` with the battleground's map id (489) and the earlier time
    of entering it, then `ZONE_CHANGE,0` with the same name and the
    header's time, then the zone left to. No line of the match."""
    maps = _maps()
    records = _records(BATTLEGROUND_ENTRY)
    lines = [
        (
            r.event,
            r.fields[0],
            r.fields[1].text if isinstance(r.fields[1], combatlog.Quoted) else None,
            r.timestamp,
        )
        for r in records
        if r.event in {"COMBAT_LOG_VERSION", "ZONE_CHANGE"}
    ]
    assert [line[:3] for line in lines] == [
        ("COMBAT_LOG_VERSION", "22", None),
        ("ZONE_CHANGE", "1", "Durotar"),
        ("COMBAT_LOG_VERSION", "22", None),
        ("ZONE_CHANGE", "489", "Warsong Gulch"),
        ("ZONE_CHANGE", "0", "Warsong Gulch"),
        ("ZONE_CHANGE", "1", "Thunder Bluff"),
    ]
    header, entered, left = (_ms(line[3]) for line in lines[2:5])
    assert entered < header == left
    assert 600_000 <= header - entered <= 610_000
    assert (maps[489], maps[0], maps[1]) == (3, 0, 0)  # battleground; open world

    scan = worldpvp.read_world(BATTLEGROUND_ENTRY, {OWNER: None}, maps=maps, second_names=True)
    assert (scan.lines, scan.unparsed, scan.fights) == (92, 0, 0)
    assert (scan.encounters, scan.battleground, scan.battleground_uncredited) == ([], [], [])
    assert (scan.state.zone, scan.state.instance_id) == ("Thunder Bluff", 1)
