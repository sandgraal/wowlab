"""The scoreboard rows a match did not keep (M24-02, docs/LAB_PLAN.md
§21.2 and §21.3): the book's `rows_unkeyed` on a match is kept in the crew
database (schema 11, after the `.before-schema-10` copy) and said by `crew
matches` in its text and `--json`; and the 22nd scoreboard field, `gender`,
which the owner's battleground of 2026-11-30 showed.

CONSTRUCTED INPUT, every byte: each book is built at run time by
`parser/_crew_build.py` inside a copy of the captured install
`fixtures/macos-70888/` in `tmp_path`, with the invented keys only, in the
shape the lab-addon writes (`rows_unkeyed` on a match entry, left out when
none); every database is built at run time under a user data directory
redirected into `tmp_path`. Nothing here reads a real install.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path
from typing import Any

from wowlab_core import crewbook, crewdb

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_crew_matches
from _crew_build import KEY_A, KEY_C, MAP_ID, T2, book, match, player
from test_crew_matches import Env
from test_crewdb import before_schema_11

make = test_crew_matches.make  # the fixture, as `test_crew_matches` builds it

LINE_29 = (
    "29 players on the scoreboard were not kept: the game gave only part of their names, "
    "too little for wowlab to keep them by"
)


def _owner_like(**more: Any) -> bytes:
    """A schema 2 book of the shape the owner's 11 matches had (2026-11-30):
    empty sides, 29 rows not kept, plus one player so the book is not empty."""
    return book({KEY_A: player()}, schema=2, matches=[match([], [], rows_unkeyed=29, **more)])


def _db(env: Env, sql: str, *args: Any) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(env.db())
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def _put(env: Env, sql: str, *args: Any) -> None:
    conn = sqlite3.connect(env.db(), isolation_level=None)
    try:
        conn.execute(sql, args)
    finally:
        conn.close()


# ─── the reader and the sync ─────────────────────────────────────────────────


def test_the_reader_gives_the_count_on_the_match_constructed(make: Any) -> None:
    env = make(_owner_like())
    (m,) = env.book().matches
    assert (m.team, m.foes, m.rows_unkeyed) == ([], [], 29)


def test_a_fully_kept_match_has_no_count_and_reads_null_constructed(make: Any) -> None:
    """CONSTRUCTED, in the shape the lab-addon writes when every row was
    kept: `recordMatch` sets `rows_unkeyed` only when it is above 0
    (`Crew.lua`), so the entry has no such key at all, and the count reads
    null in the database, in `--json` and in the text (no line)."""
    entry = match([KEY_A], [KEY_C])
    assert "rows_unkeyed" not in entry
    env = make(book({KEY_A: player(allied=1), KEY_C: player(faced=1)}, schema=2, matches=[entry]))
    assert b"rows_unkeyed" not in env.data()
    (m,) = env.book().matches
    assert m.rows_unkeyed is None
    report = env.json("crew", "matches")
    (got,) = report["matches"]
    assert "rows_unkeyed" in got and got["rows_unkeyed"] is None
    assert (got["team"], got["foes"]) == ([KEY_A], [KEY_C])
    assert not any("not kept: the game" in line for line in report["lines"])
    assert _db(env, "SELECT rows_unkeyed FROM matches") == [(None,)]


def test_a_sync_keeps_the_count_and_none_when_the_book_says_none_constructed(
    make: Any,
) -> None:
    env = make(
        book(
            {KEY_A: player(allied=1), KEY_C: player(faced=1)},
            schema=2,
            matches=[
                match([], [], rows_unkeyed=29),
                match([KEY_A], [KEY_C], at=T2 + 600),
                match([KEY_A], [], at=T2 + 1200, rows_unkeyed=0),
            ],
        )
    )
    assert env.sync().state == "synced"
    got = {m.at: m.rows_unkeyed for m in env.matches()}
    assert got == {T2: 29, T2 + 600: None, T2 + 1200: 0}
    assert _db(env, "SELECT rows_unkeyed FROM matches WHERE at = ?", T2) == [(29,)]


def test_a_count_over_both_sides_limit_leaves_the_match_out_constructed(make: Any) -> None:
    over = crewdb.ROWS_UNKEYED_MAX + 1
    env = make(
        book(
            {KEY_A: player()},
            schema=2,
            matches=[
                match([], [], rows_unkeyed=over),
                match([], [], at=T2 + 600, rows_unkeyed=crewdb.ROWS_UNKEYED_MAX),
            ],
        )
    )
    (problem,) = crewdb.match_problems(env.book())
    assert problem.position == 1 and "scoreboard players not kept" in problem.reason
    assert str(over) not in problem.reason  # the value is never quoted
    env.sync()
    assert [(m.at, m.rows_unkeyed) for m in env.matches()] == [(T2 + 600, crewdb.ROWS_UNKEYED_MAX)]


def test_a_stored_count_out_of_bounds_reads_as_unknown_constructed(make: Any) -> None:
    env = make(_owner_like())
    env.sync()
    _put(env, "UPDATE matches SET rows_unkeyed = ?", crewdb.ROWS_UNKEYED_MAX + 1)
    (m,) = env.matches()
    assert m.rows_unkeyed is None
    # The column refuses a count below 0.
    try:
        _put(env, "UPDATE matches SET rows_unkeyed = -1")
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError("a negative count was stored")


# ─── the migration from schema 10 ────────────────────────────────────────────


def _as_schema_10(env: Env) -> None:
    conn = sqlite3.connect(env.db(), isolation_level=None)
    try:
        conn.execute("BEGIN")
        before_schema_11(conn)
        conn.execute("PRAGMA user_version = 10")
        conn.execute("COMMIT")
    finally:
        conn.close()


def test_a_schema_10_database_gains_the_column_after_a_copy_constructed(make: Any) -> None:
    env = make(_owner_like())
    env.sync()
    _as_schema_10(env)
    # The open migrates: the match synced before has no count.
    (m,) = env.matches()
    assert (m.at, m.map_id, m.team, m.foes, m.rows_unkeyed) == (T2, MAP_ID, [], [], None)
    copy = env.db().with_name(env.db().name + ".before-schema-10")
    assert copy.exists()
    conn = sqlite3.connect(copy)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 10
        columns = {r[1] for r in conn.execute("PRAGMA table_info(matches)")}
        assert conn.execute("SELECT count(*) FROM matches").fetchone()[0] == 1
    finally:
        conn.close()
    assert "rows_unkeyed" not in columns
    assert _db(env, "PRAGMA user_version") == [(crewdb.SCHEMA,)] == [(11,)]


def test_a_later_sync_fills_a_match_synced_before_and_never_changes_a_count_constructed(
    make: Any,
) -> None:
    env = make(_owner_like())
    env.sync()
    _as_schema_10(env)
    assert [m.rows_unkeyed for m in env.matches()] == [None]
    # The game wrote the book again (a later session): the same match, read
    # again, fills the count; no match is added twice.
    env.save(_owner_like() + b"\r\n")
    out = env.sync()
    assert out.state == "synced" and out.plan is not None and out.plan.matches_added == 0
    assert [m.rows_unkeyed for m in env.matches()] == [29]
    # A stored count is never changed by a later book.
    env.save(book({KEY_A: player()}, schema=2, matches=[match([], [], rows_unkeyed=3)]))
    env.sync()
    assert [m.rows_unkeyed for m in env.matches()] == [29]


def test_the_migration_statement_is_the_create_statements_column() -> None:
    (step,) = [crewdb._MIGRATIONS[k] for k in crewdb._MIGRATIONS if k[0] == 10]
    (created,) = [s for s in crewdb._SQL_CREATE if s.startswith("CREATE TABLE matches (")]
    column = step.removeprefix("ALTER TABLE matches ADD COLUMN ")
    assert column != step and f" {column})" in created.replace('"', "")
    assert crewdb.SCHEMA == 11


# ─── the three surfaces ──────────────────────────────────────────────────────


def test_crew_matches_says_the_players_not_kept_constructed(make: Any) -> None:
    env = make(
        book(
            {KEY_A: player(allied=1), KEY_C: player(faced=1)},
            schema=2,
            matches=[
                match([], [], rows_unkeyed=29),
                match([KEY_A], [KEY_C], at=T2 + 600, rows_unkeyed=1),
                match([KEY_A], [KEY_C], at=T2 + 1200, rows_unkeyed=0),
                match([KEY_A], [KEY_C], at=T2 + 1800),
            ],
        )
    )
    result = env.run("crew", "matches")
    assert result.exit_code == 0, result.output
    lines = [line.strip() for line in result.stdout.splitlines()]
    assert lines.count(LINE_29) == 1, result.stdout
    one = (
        "1 player on the scoreboard was not kept: the game gave only part of their name, "
        "too little for wowlab to keep them by"
    )
    assert lines.count(one) == 1, result.stdout
    assert sum("not kept: the game gave only part" in line for line in lines) == 2
    # The line follows the empty sides of the match it is about.
    at = lines.index(LINE_29)
    assert lines[at - 2 : at] == ["With you: none kept", "Against you: none kept"]
    report = env.json("crew", "matches")
    got = {m["at"]: m["rows_unkeyed"] for m in report["matches"]}
    assert got == {T2: 29, T2 + 600: 1, T2 + 1200: 0, T2 + 1800: None}
    assert any(line.strip() == LINE_29 for line in report["lines"])


def test_a_solo_shuffle_says_it_too_constructed(make: Any) -> None:
    env = make(
        book(
            {KEY_A: player()},
            schema=2,
            matches=[match([KEY_A], [], kind="shuffle", won=None, rows_unkeyed=2)],
        )
    )
    report = env.json("crew", "matches")
    assert report["matches"][0]["rows_unkeyed"] == 2
    lines = [line.strip() for line in report["lines"]]
    at = lines.index(
        "2 players on the scoreboard were not kept: the game gave only part of their "
        "names, too little for wowlab to keep them by"
    )
    assert lines[at - 1] == f"In it with you: {KEY_A}"


def test_a_match_synced_before_says_nothing_new_constructed(make: Any) -> None:
    env = make(_owner_like())
    env.sync()
    _as_schema_10(env)
    report = env.json("crew", "matches")
    assert report["matches"][0]["rows_unkeyed"] is None
    assert not any("not kept: the game gave only part" in line for line in report["lines"])


# ─── the 22nd scoreboard field ───────────────────────────────────────────────


def test_the_scoreboard_fields_are_the_22_the_owners_battleground_showed() -> None:
    fields = crewbook.PROBE_SCORE_FIELDS
    assert len(fields) == len(set(fields)) == 22
    assert fields[-1] == "gender"
