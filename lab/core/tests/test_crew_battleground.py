"""Battleground killing blows from the combat log at the desk (M22-15).

CONSTRUCTED INPUT, every byte: the books from `parser/_crew_build.py`, the
Spy files as `test_crew_spy` builds them, the combat logs from
`parser/_world_lines.py` (the real beta log's lines with invented players
swapped in, the battleground's zone line invented), and the kept matches
written into the database as a sync of the scoreboard leaves them; the map
table is the real recording `fixtures/wago/Map.1.60.1.71037.csv` in a
redirected gamedata cache. Nothing here reads a real install, the real
data directory or the network.

What is graded: `crew scan-log` keeps your killing blows and deaths in a
battleground, each traced to its log line; each joins the kept match on
the same map by time and folds into that match's fight; a match the log
gave killing blows for counts the log's and Spy's for it drop out, while a
match with none keeps Spy's; with no kept match they are a battleground
fight of their own; Nemesis counts them and Rival team does not; forget
and the 8 -> 9 migration.
"""

# ruff: noqa: F811 - `make` and `owner` are fixtures, imported and requested by name

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from wowlab_core import crewdb, nemesis, worldpvp

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _crew_build import ACCOUNT, FLAVOR, KEY_A, KEY_B, book, player
from _world_lines import FOE_A, FOE_B, hits_you, log, stamp, you_die, you_kill, zone
from test_crew_spy import SANDGRAAL, _players, _put, _row, _show, _spy_file, _sync
from test_crew_world import _json, _scan, _write_log, owner  # noqa: F401 - the fixture
from test_crew_world_map_table import _cache_map_table
from test_crewdb import Env, before_schema_9, make  # noqa: F401 - the fixture

WSG = 489  # Warsong Gulch: a battleground in the recorded Map table


def at(seconds: int) -> int:
    """The time of the constructed log's line `seconds` in."""
    got = worldpvp.seconds_of(stamp(seconds))
    assert got is not None
    return got


def _book() -> bytes:
    return book({KEY_A: player(met=2), KEY_B: player(met=1)}, schema=3, region="US", matches=[])


def _put_match(env: Env, end: int, foes: list[str], won: int = 0) -> int:
    """A battleground match wowlab keeps on Warsong Gulch, as a sync of the
    scoreboard leaves it: its end read at `end`, `foes` on the other side."""
    conn = sqlite3.connect(env.db(), isolation_level=None)
    try:
        cur = conn.execute(
            "INSERT INTO matches (at, map, map_id, kind, won) VALUES (?, 'Warsong Gulch', ?,"
            " 'bg', ?)",
            (end, WSG, won),
        )
        for foe in foes:
            conn.execute(
                "INSERT INTO match_players (match_id, player_key, side) VALUES (?, ?, 'foes')",
                (cur.lastrowid, foe),
            )
        assert cur.lastrowid is not None
        return cur.lastrowid
    finally:
        conn.close()


def _wsg(*lines: str, start: int = 5) -> str:
    return "\r\n".join([zone(start, instance=WSG, name="Warsong Gulch", difficulty=0), *lines])


def _match_log() -> bytes:
    """In Warsong Gulch: two of your killing blows on A, and A kills you."""
    return log(_wsg(you_kill(FOE_A, 11), you_kill(FOE_A, 40), hits_you(FOE_A, 50), you_die(52)))


def _db(env: Env, sql: str, *args: Any) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(env.db())
    try:
        return [tuple(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


# ─── the read ────────────────────────────────────────────────────────────────


def test_constructed_scan_log_keeps_battleground_kills_traced_to_their_lines(
    make: Any, owner: Any
) -> None:
    env = make(_book())
    _sync(env)
    _put_match(env, at(600), [KEY_A])  # the scoreboard synced first: its map is known
    data = _match_log()
    path = _write_log(env, data)
    report = _json(_scan(env, "--json"))
    scan = report["scan"]
    assert (scan["battleground_kills"], scan["battleground_deaths"]) == (2, 1)
    assert scan["battleground_opponents"] == 1 and scan["encounters_added"] == 0
    assert (
        "and from battlegrounds and arenas 2 killing blows of yours on players and 1 death"
        in (report["words"])
    )
    text = _scan(env)  # nothing new: the same log is not read twice
    assert text.exit_code == 0
    assert _db(env, "SELECT count(*) FROM bg_kills") == [(3,)]
    kills = crewdb.battleground_kills(FLAVOR, ACCOUNT, KEY_A)
    assert [(k.kind, k.at, k.counted_in) for k in kills] == [
        ("kill", at(11), "match"),
        ("kill", at(40), "match"),
        ("death", at(52), "match"),
    ]
    for k in kills:
        assert k.log == path.name
        line = data[k.line_offset :].split(b"\r\n", 1)[0].decode("utf-8")
        event = "PARTY_KILL" if k.kind == "kill" else "UNIT_DIED"
        assert line.startswith(f"{k.line_time}  {event},")
    shown = _show(env, KEY_A)
    assert [k["kill_id"] for k in shown["battleground_kills"]] == [k.kill_id for k in kills]
    [fight] = [f for f in shown["fights"] if f["source"] == "match"]
    assert fight["log_lines"] == [k.kill_id for k in kills]
    lines = shown["lines"]
    assert (
        "  Battleground and arena killing blows from your combat logs: yours on them 2, theirs "
        "on you 1" in lines
    )
    assert any(
        x.endswith(
            f"your killing blow on them, counted in that match; from {path.name}, the "
            f"line at byte {kills[0].line_offset:,} ({kills[0].line_time})"
        )
        for x in lines
    )


def test_constructed_the_scan_text_says_the_battleground_counts(make: Any, owner: Any) -> None:
    env = make(_book())
    _sync(env)
    _put_match(env, at(600), [KEY_A])
    _write_log(env, _match_log())
    result = _scan(env)
    assert result.exit_code == 0, result.output
    assert (
        "  In battlegrounds and arenas: your killing blows on players 2, your deaths to them 1."
        in result.stdout.splitlines()
    )


# ─── where they count ────────────────────────────────────────────────────────


def test_constructed_log_kills_replace_spys_for_their_match_and_spys_stay_elsewhere(
    make: Any, owner: Any
) -> None:
    """Two kept matches against A. Spy recorded a kill and a death in each.
    The combat log covers the first only: that match counts the log's two
    kills and one death and Spy's drop out; the second keeps Spy's. Nothing
    is counted twice, and the team results are the matches' own."""
    env = make(_book())
    first, second = at(600), at(20_000)
    fights = [
        {"t": first - 300, "n": KEY_A, "r": "W", "k": "kill"},
        {"t": first - 200, "n": KEY_A, "r": "L", "k": "recap"},
        {"t": second - 300, "n": KEY_A, "r": "W", "k": "kill"},
        {"t": second - 200, "n": KEY_A, "r": "L", "k": "recap"},
    ]
    _put(env, SANDGRAAL, _spy_file({KEY_A: _row(KEY_A)}, fights=fights))
    _sync(env)
    one = _put_match(env, first, [KEY_A], won=0)
    two = _put_match(env, second, [KEY_A], won=1)
    before = _players(env)[KEY_A]
    assert before["record"]["personal"] == {"kills": 2, "deaths": 2, "nemesis": False}
    assert before["spy"]["fights_in_matches"] == 4
    _write_log(env, _match_log())
    assert _scan(env).exit_code == 0
    after = _players(env)[KEY_A]
    record = after["record"]
    assert record["fights"] == 2 and record["sources"] == {"match": 2}
    # The first match: the log's 2 and 1; the second: Spy's 1 and 1.
    assert record["personal"] == {"kills": 3, "deaths": 2, "nemesis": False}
    assert record["team"] == {"wins": 1, "losses": 1, "rival": False}
    assert after["spy"]["fights_in_matches"] == 2
    assert after["spy"]["fights_in_logged_matches"] == 2
    by_match = {
        f.row: (f.kills, f.deaths, len(f.log_lines)) for f in crewdb.fights(FLAVOR, ACCOUNT, KEY_A)
    }
    assert by_match == {one: (2, 1, 3), two: (1, 1, 0)}
    lines = _show(env, KEY_A)["lines"]
    assert any(
        "2 in a match whose combat log wowlab read, which counts the log's" in x for x in lines
    )
    # The totals every read makes equal the rows added up.
    assert (
        nemesis.record_of(crewdb.fights(FLAVOR, ACCOUNT, KEY_A))
        == crewdb.read(FLAVOR, ACCOUNT)[
            [r.key for r in crewdb.read(FLAVOR, ACCOUNT)].index(KEY_A)
        ].record
    )


def test_constructed_with_no_kept_match_they_are_a_battleground_fight(
    make: Any, owner: Any
) -> None:
    """With the map table cached and no match kept, B's killing blows are a
    battleground fight of its own; a Spy fight in it is not counted again;
    a match synced later on that map takes them into its fight."""
    env = make(_book())
    _put(
        env,
        SANDGRAAL,
        _spy_file({KEY_B: _row(KEY_B)}, fights=[{"t": at(30), "n": KEY_B, "r": "W", "k": "kill"}]),
    )
    _sync(env)
    _cache_map_table(env)
    _write_log(env, log(_wsg(you_kill(FOE_B, 30), hits_you(FOE_B, 50), you_die(52))))
    assert _scan(env).exit_code == 0
    record = _players(env)[KEY_B]["record"]
    assert record["sources"] == {"battleground": 1}
    assert record["personal"] == {"kills": 1, "deaths": 1, "nemesis": False}
    assert record["team"] == {"wins": 0, "losses": 0, "rival": False}
    [fight] = crewdb.fights(FLAVOR, ACCOUNT, KEY_B)
    assert (fight.source, fight.place, fight.at, len(fight.log_lines)) == (
        "battleground",
        "Warsong Gulch",
        at(30),
        2,
    )
    lines = _show(env, KEY_B)["lines"]
    assert any(
        "a battleground fight of its own (no kept match against them there)" in x for x in lines
    )
    assert any("1 in battlegrounds with no kept match" in x for x in lines)
    # The scoreboard's match, synced later: the same killing blows, now its own.
    _put_match(env, at(600), [KEY_B], won=0)
    record = _players(env)[KEY_B]["record"]
    assert record["sources"] == {"match": 1}
    assert record["personal"] == {"kills": 1, "deaths": 1, "nemesis": False}
    assert record["team"] == {"wins": 0, "losses": 1, "rival": False}
    assert [k.counted_in for k in crewdb.battleground_kills(FLAVOR, ACCOUNT, KEY_B)] == [
        "match",
        "match",
    ]


def test_constructed_a_match_on_another_map_or_hour_takes_none(make: Any, owner: Any) -> None:
    env = make(_book())
    _sync(env)
    _cache_map_table(env)
    late = at(52) + crewdb.BG_MATCH_SECONDS + crewdb.SPY_SAME_FIGHT_SECONDS + 1
    _put_match(env, at(52) - crewdb.SPY_SAME_FIGHT_SECONDS - 1, [KEY_A])  # ended before
    _put_match(env, late + crewdb.BG_MATCH_SECONDS, [KEY_A])  # ended over an hour after
    _write_log(env, _match_log())
    assert _scan(env).exit_code == 0
    kills = crewdb.battleground_kills(FLAVOR, ACCOUNT, KEY_A)
    # The first match ended 61 s before the death: the two kills before it
    # are within its window, the death is not.
    assert [k.counted_in for k in kills] == ["match", "match", "battleground"]


def test_constructed_battleground_deaths_make_a_nemesis_and_no_rival(make: Any, owner: Any) -> None:
    env = make(_book())
    _sync(env)
    _cache_map_table(env)
    lines = []
    for n in range(3):
        t = 20 + 60 * n
        lines += [hits_you(FOE_B, t), you_die(t + 2)]
    _write_log(env, log(_wsg(*lines)))
    assert _scan(env).exit_code == 0
    record = _players(env)[KEY_B]["record"]
    assert record["personal"] == {"kills": 0, "deaths": 3, "nemesis": True}
    assert record["team"]["rival"] is False
    assert list(_players(env, "--nemeses")) == [KEY_B]


# ─── forget and the schema ───────────────────────────────────────────────────


def test_constructed_forget_removes_their_battleground_kills(make: Any, owner: Any) -> None:
    env = make(_book())
    _sync(env)
    _cache_map_table(env)
    _write_log(env, log(_wsg(you_kill(FOE_B, 30))))
    assert _scan(env).exit_code == 0
    assert KEY_B in crewdb.holds(FLAVOR, ACCOUNT)
    result = env.run("crew", "forget", KEY_B, "--yes")
    assert result.exit_code == 0, result.output
    assert _db(env, "SELECT count(*) FROM bg_kills") == [(0,)]
    for f in env.db().parent.iterdir():
        if f.is_file():
            assert KEY_B.encode() not in f.read_bytes(), f.name


def test_constructed_a_player_only_a_battleground_kill_names_is_kept(make: Any, owner: Any) -> None:
    """Never in the game's list: a players row of their own, counted by
    `doctor`, and never dropped as held by nothing else."""
    env = make(book({KEY_A: player()}, schema=3, region="US", matches=[]))
    _sync(env)
    _cache_map_table(env)
    _write_log(env, log(_wsg(you_kill(FOE_B, 30))))
    report = _json(_scan(env, "--json"))
    assert report["scan"]["players_added"] == 1
    row = _players(env)[KEY_B]
    assert row["never_in_game_list"] is True and row["record"]["personal"]["kills"] == 1
    conn = sqlite3.connect(env.db(), isolation_level=None)
    try:
        gone = conn.execute(crewdb._SQL_DROP_LOG_ONLY_PLAYER_9, (KEY_B,)).rowcount
        aside = conn.execute(crewdb._SQL_ASIDE_ONLY_KEYS).fetchall()
    finally:
        conn.close()
    assert gone == 0 and (KEY_B,) not in aside
    (summary,) = crewdb.summaries(FLAVOR)
    assert summary.players == 2 and summary.not_in_game_list == 1


def test_the_migration_statements_are_the_create_statements() -> None:
    created = [s for s in crewdb._SQL_CREATE if "bg_kills" in s]
    stepped = [crewdb._MIGRATIONS[k] for k in sorted(crewdb._MIGRATIONS) if k[0] == 8]
    assert created == stepped and len(created) == 2
    assert crewdb.SCHEMA == 9


def test_constructed_a_schema_8_database_gains_the_table_after_a_copy(
    make: Any, owner: Any
) -> None:
    env = make(_book())
    _sync(env)
    conn = sqlite3.connect(env.db(), isolation_level=None)
    try:
        conn.execute("BEGIN")
        before_schema_9(conn)
        conn.execute("PRAGMA user_version = 8")
        conn.execute("COMMIT")
    finally:
        conn.close()
    assert len(env.rows()) == 2  # the open migrates
    copy = env.db().with_name(env.db().name + ".before-schema-8")
    assert copy.exists()
    assert _db(env, "PRAGMA user_version") == [(9,)]
    _cache_map_table(env)
    _write_log(env, log(_wsg(you_kill(FOE_A, 30))))
    report = json.loads(_scan(env, "--json").stdout)
    assert report["scan"]["battleground_kills"] == 1
