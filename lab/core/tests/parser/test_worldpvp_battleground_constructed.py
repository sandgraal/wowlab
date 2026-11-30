"""`worldpvp` in battlegrounds and arenas, and the one-sided swing (M22-15).
CONSTRUCTED INPUT, every line: built by `_world_lines` from the real beta
log's own lines (an NPC or the owner swapped for an invented player), the
battleground's zone line and the arena lines invented. Since 2026-11-30 the
committed build-71139 slices hold a battleground's zone line (entered with
the log off, no line of the match) and players' swings on players (written
as pairs; `test_worldpvp_real_pvp_slices.py`), but no `PARTY_KILL` or
`UNIT_DIED` inside a match and no arena line, so those are not yet
confirmed; these pin the rule the module states. The real-slice grader is `test_worldpvp_battleground_slice.py`.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from _world_lines import (
    FOE_A,
    FOE_B,
    OWNER_GUID,
    arena_end,
    arena_start,
    hits_you,
    landed_on_you,
    log,
    npc_hits_you,
    pet_kills,
    stamp,
    you_die,
    you_fall,
    you_hit,
    you_kill,
    zone,
)

from wowlab_core import combatlog, worldpvp

OWNERS = {OWNER_GUID: None}
WSG = 489  # Warsong Gulch: `InstanceType` 3 in the recorded Map table
MAPS = {0: 0, WSG: 3}
KEY_A = "Inventeda-Fakerealm"
KEY_B = "Inventedb-Fakerealm"


def _scan(data: bytes, **kw: object) -> worldpvp.WorldScan:
    return worldpvp.scan_entries(
        combatlog.tokenize(data, events=worldpvp.WORLD_EVENTS), OWNERS, **kw
    )  # type: ignore[arg-type]


def _in_wsg(*lines: str) -> bytes:
    return log(zone(5, instance=WSG, name="Warsong Gulch", difficulty=0), *lines)


def _pairs(scan: worldpvp.WorldScan) -> list[tuple[str, str, int]]:
    return [(k.kind, k.key, k.at - worldpvp.seconds_of(stamp(0))) for k in scan.battleground]  # type: ignore[operator]


# ─── the battleground segment ────────────────────────────────────────────────


@pytest.mark.parser
def test_constructed_a_battleground_keeps_your_killing_blows_and_deaths() -> None:
    scan = _scan(
        _in_wsg(
            you_hit(FOE_A, 10),
            you_kill(FOE_A, 11),
            hits_you(FOE_B, 20),
            you_die(25),
        ),
        maps=MAPS,
    )
    assert scan.encounters == [] and scan.fights == 0
    assert scan.outside_world == 2  # the damage lines, not the open world
    assert _pairs(scan) == [("kill", KEY_A, 11), ("death", KEY_B, 25)]
    kill, death = scan.battleground
    assert (kill.zone, kill.instance_id, kill.arena) == ("Warsong Gulch", WSG, False)
    assert (kill.guid, death.guid, kill.owner_guid) == (FOE_A[0], FOE_B[0], OWNER_GUID)
    assert scan.battleground_deaths_uncredited == 0


@pytest.mark.parser
def test_constructed_each_kill_is_traced_to_its_log_line() -> None:
    data = _in_wsg(you_kill(FOE_A, 11), hits_you(FOE_B, 20), you_die(25))
    scan = _scan(data, maps=MAPS)
    for k, event in zip(scan.battleground, ("PARTY_KILL", "UNIT_DIED"), strict=True):
        line = data[k.offset :].split(b"\r\n", 1)[0].decode("utf-8")
        assert line.startswith(f"{k.stamp}  {event},")
        assert k.stamp == stamp(11 if event == "PARTY_KILL" else 25)


@pytest.mark.parser
def test_constructed_the_killing_hit_decides_who_killed_you() -> None:
    """B's killing hit (overkill 0) credits B, though A hit you last."""
    scan = _scan(
        _in_wsg(hits_you(FOE_B, 20, overkill=0), hits_you(FOE_A, 21), you_die(22)), maps=MAPS
    )
    assert _pairs(scan) == [("death", KEY_B, 22)]


@pytest.mark.parser
def test_constructed_a_death_no_player_caused_is_credited_to_no_one() -> None:
    # An NPC's killing hit (a guard); and a death 31 s after the last hit.
    window = worldpvp.DEATH_WINDOW_SECONDS
    scan = _scan(
        _in_wsg(
            hits_you(FOE_A, 10),
            npc_hits_you(12, overkill=0),
            you_die(13),
            hits_you(FOE_A, 100),
            you_die(101 + window),
        ),
        maps=MAPS,
    )
    assert scan.battleground == []
    assert scan.battleground_deaths_uncredited == 2


@pytest.mark.parser
def test_constructed_your_pets_killing_blow_counts_as_yours() -> None:
    # Your own hit first, so the log knows who is logging (a pet is yours by
    # its flags only while one of your characters logs).
    scan = _scan(_in_wsg(you_hit(FOE_B, 9), pet_kills(FOE_A, 10)), maps=MAPS)
    assert _pairs(scan) == [("kill", KEY_A, 10)]


@pytest.mark.parser
def test_constructed_a_kept_match_on_the_map_is_a_battleground_without_the_table() -> None:
    data = _in_wsg(you_kill(FOE_A, 11))
    assert _pairs(_scan(data, pvp_maps={WSG})) == [("kill", KEY_A, 11)]
    # With neither, difficulty 0 reads as the open world (the old rule): the
    # kill is no battleground kill, and no encounter holds A to take it.
    plain = _scan(data)
    assert plain.battleground == [] and plain.encounters == []


@pytest.mark.parser
def test_constructed_a_dungeon_keeps_nothing() -> None:
    data = log(
        zone(5, instance=33, name="Shadowfang Keep", difficulty=0),
        you_kill(FOE_A, 11),
        hits_you(FOE_B, 20),
        you_die(25),
    )
    scan = _scan(data, maps={0: 0, 33: 1})
    assert scan.battleground == [] and scan.encounters == []
    assert scan.battleground_deaths_uncredited == 0


@pytest.mark.parser
def test_constructed_an_arena_span_keeps_kills_and_ends_at_its_end_line() -> None:
    data = log(
        zone(5, instance=2999, name="Ruins of Lordaeron", difficulty=0),
        arena_start(6),
        you_kill(FOE_A, 11),
        arena_end(30),
        you_kill(FOE_B, 31),
    )
    scan = _scan(data, maps={0: 0, 2999: 1})
    assert _pairs(scan) == [("kill", KEY_A, 11)]
    assert scan.battleground[0].arena is True


@pytest.mark.parser
def test_constructed_leaving_the_battleground_is_the_open_world_again() -> None:
    data = _in_wsg(
        you_kill(FOE_A, 11),
        zone(400, instance=0, name="Tirisfal Glades", difficulty=0),
        you_hit(FOE_B, 500),
        you_kill(FOE_B, 501),
    )
    scan = _scan(data, maps=MAPS)
    assert _pairs(scan) == [("kill", KEY_A, 11)]
    [e] = scan.encounters
    assert [(p.key, p.killed_by_you) for p in e.players] == [(KEY_B, True)]


@pytest.mark.parser
def test_constructed_a_callers_place_keeps_no_battleground_kills() -> None:
    """M22-05's match recap decides the place itself and counts its own."""
    scan = _scan(_in_wsg(you_kill(FOE_A, 11)), maps=MAPS, place=lambda s: True)
    assert scan.battleground == []


@pytest.mark.parser
def test_constructed_the_byte_skip_finds_the_same_kills(tmp_path: Path) -> None:
    data = _in_wsg(you_hit(FOE_A, 10), you_kill(FOE_A, 11), hits_you(FOE_B, 20), you_die(25))
    path = tmp_path / "WoWCombatLog-constructed.txt"
    path.write_bytes(data)
    skipped = worldpvp.read_world(path, OWNERS, maps=MAPS)
    assert skipped.battleground == _scan(data, maps=MAPS).battleground


@pytest.mark.parser
def test_constructed_the_kills_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(worldpvp, "MAX_BATTLEGROUND", 1)
    scan = _scan(_in_wsg(you_kill(FOE_A, 11), you_kill(FOE_B, 12)), maps=MAPS)
    assert len(scan.battleground) == 1 and scan.battleground_left_out == 1


# ─── the one-sided swing (amendment of 2026-11-24) ───────────────────────────


def _hits(scan: worldpvp.WorldScan) -> list[tuple[str, int]]:
    return [(p.key, p.hits) for e in scan.encounters for p in e.players]


@pytest.mark.parser
def test_constructed_a_landed_swing_alone_is_a_hit_on_you() -> None:
    """The launch client's shape: a swing on you as `SWING_DAMAGE_LANDED`
    with no `SWING_DAMAGE` (how it writes a player's swing on a player is
    not yet confirmed)."""
    assert "SWING_DAMAGE_LANDED" in worldpvp.DAMAGE_EVENTS
    scan = _scan(log(landed_on_you(FOE_A, 10)))
    assert scan.fights == 1 and _hits(scan) == [(KEY_A, 1)]


@pytest.mark.parser
@pytest.mark.parametrize(
    "landed_first", [False, True], ids=["swing-then-landed", "landed-then-swing"]
)
def test_constructed_one_swing_written_twice_counts_once(landed_first: bool) -> None:
    pair = [hits_you(FOE_A, 10), landed_on_you(FOE_A, 10)]
    if landed_first:
        pair.reverse()
    scan = _scan(log(*pair))
    assert scan.fights == 1 and _hits(scan) == [(KEY_A, 1)]


@pytest.mark.parser
def test_constructed_two_swings_each_written_twice_count_twice() -> None:
    scan = _scan(
        log(
            hits_you(FOE_A, 10),
            landed_on_you(FOE_A, 10),
            hits_you(FOE_A, 13),
            landed_on_you(FOE_A, 13),
        )
    )
    assert scan.fights == 2 and _hits(scan) == [(KEY_A, 2)]


@pytest.mark.parser
def test_constructed_two_landed_swings_are_two_hits() -> None:
    """Only a pair of the two events is one swing: two `LANDED` lines are two."""
    scan = _scan(log(landed_on_you(FOE_A, 10), landed_on_you(FOE_A, 10)))
    assert scan.fights == 2


@pytest.mark.parser
def test_constructed_a_swing_and_landed_far_apart_are_two_hits() -> None:
    late = 10 + worldpvp.SWING_REPEAT_SECONDS + 1
    scan = _scan(log(hits_you(FOE_A, 10), landed_on_you(FOE_A, late)))
    assert scan.fights == 2


@pytest.mark.parser
def test_constructed_the_repeat_lines_killing_hit_is_still_read() -> None:
    """A's swing is written twice, the killing-hit mark on its second line
    (the `LANDED` line's own health 0, overkill -1, as the beta writes its
    killing swing); B hits after it. A killed you."""
    scan = _scan(
        log(
            hits_you(FOE_A, 20),
            landed_on_you(FOE_A, 20, health=0),
            hits_you(FOE_B, 21),
            you_die(22),
        )
    )
    [e] = scan.encounters
    assert {p.key: p.killed_you for p in e.players} == {KEY_A: True, KEY_B: False}
    assert _hits(scan) == [(KEY_A, 1), (KEY_B, 1)]


# ─── review fixes (2026-11-29): who killed you ──────────────────────────────


@pytest.mark.parser
def test_constructed_a_creatures_landed_killing_swing_credits_no_one() -> None:
    """The launch shape of a guard's killing swing: `SWING_DAMAGE_LANDED`
    alone, overkill -1, your health 0 in its block. A player hit you 3 s
    before: still no one is credited (the review's probe)."""
    scan = _scan(
        _in_wsg(hits_you(FOE_A, 10), landed_on_you(None, 12, health=0), you_die(13)), maps=MAPS
    )
    assert scan.battleground == [] and scan.battleground_deaths_uncredited == 1


@pytest.mark.parser
def test_constructed_a_creatures_hit_just_before_your_death_credits_no_one() -> None:
    """No killing hit in the log, but the last hit on you, 1 s before, was a
    creature's: no player is credited, though a player hit you within 30 s."""
    scan = _scan(_in_wsg(hits_you(FOE_A, 10), landed_on_you(None, 12), you_die(13)), maps=MAPS)
    assert scan.battleground == [] and scan.battleground_deaths_uncredited == 1


@pytest.mark.parser
def test_constructed_a_fall_credits_no_one_and_a_harmless_fall_is_no_killing_hit() -> None:
    killed = _scan(_in_wsg(hits_you(FOE_A, 10), you_fall(12, health=0), you_die(13)), maps=MAPS)
    assert killed.battleground == [] and killed.battleground_deaths_uncredited == 1
    # A fall that did not kill (overkill 0, health left), long before: A's
    # later hit is the last one and A is credited, by the last hit.
    lived = _scan(_in_wsg(you_fall(5), hits_you(FOE_A, 20), you_die(25)), maps=MAPS)
    assert _pairs(lived) == [("death", KEY_A, 25)]
    assert lived.battleground[0].credit == "last_hit"


@pytest.mark.parser
def test_constructed_each_death_says_how_it_was_credited_and_by_which_line() -> None:
    data = _in_wsg(
        hits_you(FOE_B, 20, overkill=0),
        you_die(21),
        hits_you(FOE_A, 40),
        you_die(46),
    )
    scan = _scan(data, maps=MAPS)
    first, second = scan.battleground
    assert (first.key, first.credit, first.credit_at) == (KEY_B, "killing_hit", first.at - 1)
    assert (second.key, second.credit, second.at - (second.credit_at or 0)) == (
        KEY_A,
        "last_hit",
        6,
    )
    for k in scan.battleground:
        assert k.credit_offset is not None
        line = data[k.credit_offset :].split(b"\r\n", 1)[0].decode("utf-8")
        assert line.startswith(
            f"{stamp(k.credit_at - worldpvp.seconds_of(stamp(0)))}  SWING_DAMAGE,"
        )  # type: ignore[operator]


@pytest.mark.parser
def test_constructed_a_kill_has_no_credit_and_each_row_knows_its_stay() -> None:
    data = _in_wsg(
        you_kill(FOE_A, 11),
        zone(400, instance=0, name="Tirisfal Glades", difficulty=0),
    )
    [k] = _scan(data, maps=MAPS).battleground
    assert k.credit is None and k.credit_offset is None
    # The stay began at its zone line (5 s) and ended at the line leaving it.
    t0 = worldpvp.seconds_of(stamp(0))
    assert t0 is not None
    assert (k.segment_start, k.segment_end) == (t0 + 5, t0 + 400)
    # A read that stops inside the stay does not know its end, and a
    # continued read keeps the stay's start.
    head = _scan(_in_wsg(you_kill(FOE_A, 11), you_kill(FOE_B, 30)), maps=MAPS)
    assert [(r.segment_start, r.segment_end) for r in head.battleground] == [
        (t0 + 5, None),
        (t0 + 5, None),
    ]
    assert head.state.entered == t0 + 5


@pytest.mark.parser
def test_constructed_a_second_zone_line_for_the_same_battleground_keeps_the_stay() -> None:
    """The launch client writes zone lines in pairs and again within a stay
    (the 20:04 slice, lines 2/4 and 10/12): the same battleground's zone
    line again goes on with the stay; another map's ends it."""
    t0 = worldpvp.seconds_of(stamp(0))
    assert t0 is not None
    wsg = zone(20, instance=WSG, name="Warsong Gulch", difficulty=0)
    data = _in_wsg(
        you_kill(FOE_A, 11),
        wsg,
        you_kill(FOE_B, 40),
        zone(400, instance=0, name="Tirisfal Glades", difficulty=0),
    )
    scan = _scan(data, maps=MAPS)
    assert [(k.segment_start, k.segment_end) for k in scan.battleground] == [
        (t0 + 5, t0 + 400),
        (t0 + 5, t0 + 400),
    ]
    assert scan.state.entered is None
