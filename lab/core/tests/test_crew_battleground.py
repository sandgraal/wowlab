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
from _world_lines import (
    FOE_A,
    FOE_B,
    hits_you,
    landed_on_you,
    log,
    stamp,
    you_die,
    you_kill,
    zone,
)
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
        "on you 1 (1 of those deaths: they hit you last)" in lines
    )
    assert (
        "  No battleground's combat log has been checked yet, so how the game writes killing "
        "blows and deaths there has not been confirmed" in lines
    )
    assert any(
        x.endswith(
            f"you died; they hit you last, 2 s before, counted in that match; from {path.name}, "
            f"the line at byte {kills[2].line_offset:,} ({kills[2].line_time})"
        )
        for x in lines
    )
    death = shown["battleground_kills"][2]
    assert (death["credit"], death["credit_at"]) == ("last_hit", at(50))
    hit = data[death["credit_offset"] :].split(b"\r\n", 1)[0].decode("utf-8")
    assert hit.startswith(f"{stamp(50)}  SWING_DAMAGE,")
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


def test_constructed_only_a_match_that_ended_in_the_stay_takes_its_kills(
    make: Any, owner: Any
) -> None:
    """Domain review M2: you left one Warsong Gulch early (not kept) and
    finished the next, which is kept, within the hour. The first stay's
    killing blows join no match: the kept one ended after that stay was
    left. A match that ended before the stay began takes none either."""
    env = make(_book())
    _sync(env)
    _cache_map_table(env)
    near = crewdb.SPY_SAME_FIGHT_SECONDS
    first = log(
        _wsg(you_kill(FOE_A, 11), hits_you(FOE_A, 50), you_die(52)),
        zone(300, instance=0, name="Tirisfal Glades", difficulty=0),
        _wsg(you_kill(FOE_A, 400), start=360),
        zone(1500, instance=0, name="Tirisfal Glades", difficulty=0),
    )
    _put_match(env, at(4), [KEY_A])  # ended before the first stay began
    later = _put_match(env, at(1490), [KEY_A])  # the second stay's own match
    _put_match(env, at(1500) + near + 1, [KEY_A])  # ended after both stays
    _write_log(env, first)
    assert _scan(env).exit_code == 0
    kills = crewdb.battleground_kills(FLAVOR, ACCOUNT, KEY_A)
    assert [(k.at, k.counted_in, k.match_id) for k in kills] == [
        (at(11), "battleground", None),
        (at(52), "battleground", None),
        (at(400), "match", later),
    ]
    record = _players(env)[KEY_A]["record"]
    assert record["sources"] == {"match": 3, "battleground": 1}
    assert record["personal"] == {"kills": 2, "deaths": 1, "nemesis": False}


def test_constructed_a_stay_with_no_end_read_is_bounded_by_the_hour(make: Any, owner: Any) -> None:
    env = make(_book())
    _sync(env)
    _cache_map_table(env)
    _put_match(env, at(5) + crewdb.BG_MATCH_SECONDS + 1, [KEY_A])
    _write_log(env, _match_log())  # the log stops inside the battleground
    assert _scan(env).exit_code == 0
    kills = crewdb.battleground_kills(FLAVOR, ACCOUNT, KEY_A)
    assert [k.counted_in for k in kills] == ["battleground"] * 3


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
    created = [s for s in crewdb._SQL_CREATE if " bg_" in s]
    stepped = [crewdb._MIGRATIONS[k] for k in sorted(crewdb._MIGRATIONS) if k[0] == 8]
    assert created == stepped and len(created) == 3
    assert crewdb.SCHEMA >= 9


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
    assert _db(env, "PRAGMA user_version") == [(crewdb.SCHEMA,)]
    _cache_map_table(env)
    _write_log(env, log(_wsg(you_kill(FOE_A, 30))))
    report = json.loads(_scan(env, "--json").stdout)
    assert report["scan"]["battleground_kills"] == 1


# ─── review fixes (2026-11-29) ───────────────────────────────────────────────


def test_constructed_spys_fights_before_the_log_covered_the_match_still_count(
    make: Any, owner: Any
) -> None:
    """Domain review M3: you joined the match under way and the log went on
    later. Spy's kill before the log's stay began still counts in the match;
    its kill in the stay is replaced by the log's."""
    env = make(_book())
    end = at(600)
    fights = [
        {"t": at(5) - 100, "n": KEY_A, "r": "W", "k": "kill"},  # before the log's stay
        {"t": at(20), "n": KEY_A, "r": "W", "k": "kill"},  # in it
    ]
    _put(env, SANDGRAAL, _spy_file({KEY_A: _row(KEY_A)}, fights=fights))
    _sync(env)
    match_id = _put_match(env, end, [KEY_A])
    _write_log(env, _match_log())
    assert _scan(env).exit_code == 0
    row = _players(env)[KEY_A]
    # The log's 2 kills and 1 death, and Spy's earlier kill.
    assert row["record"]["personal"] == {"kills": 3, "deaths": 1, "nemesis": False}
    assert (row["spy"]["fights_in_matches"], row["spy"]["fights_in_logged_matches"]) == (1, 1)
    [fight] = [f for f in crewdb.fights(FLAVOR, ACCOUNT, KEY_A) if f.source == "match"]
    assert (fight.row, fight.kills, fight.deaths) == (match_id, 3, 1)


def test_constructed_a_spy_loss_at_an_open_world_death_is_that_death(make: Any, owner: Any) -> None:
    """Code review 1, the open world too: the log credits your death to B;
    Spy guessed it was A. One death, counted once."""
    env = make(_book())
    _put(
        env,
        SANDGRAAL,
        _spy_file(
            {KEY_A: _row(KEY_A), KEY_B: _row(KEY_B)},
            fights=[{"t": at(15), "n": KEY_A, "r": "L", "k": "targeting"}],
        ),
    )
    _sync(env)
    _write_log(env, log(hits_you(FOE_B, 11), you_die(15)))
    assert _scan(env).exit_code == 0
    players = _players(env)
    deaths = {
        k: 0 if players[k]["record"] is None else players[k]["record"]["personal"]["deaths"]
        for k in (KEY_A, KEY_B)
    }
    assert deaths == {KEY_A: 0, KEY_B: 1}


def test_constructed_a_spy_loss_at_a_death_no_player_caused_is_left_out(
    make: Any, owner: Any
) -> None:
    """Domain re-review: a guard killed you in a battleground (the launch
    shape: a creature's `LANDED`, your health 0), so the log credits no one;
    Spy guessed A from who had you targeted. The death is one event: Spy's
    guess is not counted either. A Spy loss far from it stays."""
    env = make(_book())
    fights = [
        {"t": at(13), "n": KEY_A, "r": "L", "k": "targeting"},  # the guard's kill
        {"t": at(13) + 600, "n": KEY_A, "r": "L", "k": "recap"},  # another death
    ]
    _put(env, SANDGRAAL, _spy_file({KEY_A: _row(KEY_A)}, fights=fights))
    _sync(env)
    _cache_map_table(env)
    _write_log(env, log(_wsg(hits_you(FOE_A, 10), landed_on_you(None, 12, health=0), you_die(13))))
    report = _json(_scan(env, "--json"))
    assert report["scan"]["battleground_deaths_uncredited"] == 1
    assert _db(env, "SELECT at FROM bg_unknown_deaths") == [(at(13),)]
    record = _players(env)[KEY_A]["record"]
    assert record["personal"]["deaths"] == 1 and record["sources"] == {"spy": 1}
