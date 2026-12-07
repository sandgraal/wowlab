"""`wowlab live recap --json`: each opponent joined to the crew book (M25-10).

The install, the records and the combat log are `test_cli_live.py`'s (its
docstring says what is real and what is CONSTRUCTED); the log here adds a
second player in the battleground, `Inventedb-Fakerealm`, whom the book does
not hold. The crew book is CONSTRUCTED (`parser/_crew_build.book`): it holds
`Inventedd-Otherfakerealm`, the battleground's other opponent, with a class,
a race and match counters. The nemesis case reads a CONSTRUCTED database row
through a stand-in for `crewdb.read`, since the record that makes a nemesis
is `nemesis.py`'s to add up and its own tests grade it. The user data
directory is redirected into `tmp_path`; nothing reads a real install.
The counts between two syncs are graded on a real sync of the constructed
book into the redirected crew database.
"""

# ruff: noqa: F811 - `make` is test_crewdb's fixture, imported and requested by name

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import pytest
import test_cli_live as base
from test_cli_live import _json, _session, owner  # noqa: F401 - the fixture
from test_crewdb import make  # noqa: F401 - the fixture

from wowlab_core import crewdb, live, nemesis

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))

from _crew_build import KEY_C, KEY_D, MAP, MAP_ID, book, match, player
from _world_lines import (
    FOE_A,
    FOE_B,
    FOE_D,
    hits_you,
    log,
    you_die,
    you_hit,
    you_kill,
    zone,
)

KEY_B = "Inventedb-Fakerealm"


def _battle_log() -> bytes:
    return log(
        you_hit(FOE_A, 10),
        zone(100, instance=MAP_ID, name=MAP),
        you_hit(FOE_D, 105),
        you_kill(FOE_D, 106),
        hits_you(FOE_B, 108),
        hits_you(FOE_D, 111, overkill=0),
        you_die(112),
        zone(200),
    )


def _book(faced: int = 3, won: int = 1) -> bytes:
    entry = player(race="Orc", faced=faced, faced_won=won)
    entry["class"] = "ROGUE"
    return book(
        {KEY_C: player(), KEY_D: entry},
        schema=2,
        matches=[match([], [KEY_C, KEY_D], at=base.BASE + 205, won=True)],
    )


def _env(make: Any) -> Any:
    env = make(_book())
    path = _session(env)
    stamp = path.stat().st_mtime_ns
    path.write_bytes(_battle_log())
    os.utime(path, ns=(stamp, stamp))
    return env


def test_an_opponent_in_the_book_carries_class_race_and_record_constructed(
    make: Any, owner: Any
) -> None:
    data = _json(_env(make))
    by_key = {o["key"]: o for o in data["match"]["opponents"]}
    assert set(by_key) == {KEY_D, KEY_B}
    assert by_key[KEY_D]["crew"] == {
        "class_token": "ROGUE",
        "race": "Orc",
        "faced": 3,
        "faced_won": 1,
        "nemesis": False,
        "rival": False,
    }
    assert data["crew_words"] is None
    # The session's opponents are joined the same way.
    met = {o["key"]: o for o in data["session"]["opponents"]}
    assert met[KEY_C]["crew"]["class_token"] == "MAGE"


def test_an_opponent_not_in_the_book_has_null_crew_constructed(make: Any, owner: Any) -> None:
    data = _json(_env(make))
    (stranger,) = [o for o in data["match"]["opponents"] if o["key"] == KEY_B]
    assert stranger["crew"] is None
    assert stranger["hits"] == 1 and stranger["killed_you"] is False
    met = {o["key"]: o for o in data["session"]["opponents"]}
    assert met["Inventeda-Fakerealm"]["crew"] is None  # open world, not in the book


def test_the_database_row_gives_class_race_and_the_nemesis_constructed(
    make: Any, owner: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _env(make)
    row = crewdb.CrewRow(
        key=KEY_D,
        class_token=None,  # the book's is kept where the row has none
        race="Orc",
        faced=7,
        faced_won=2,
        record=nemesis.Record(
            fights=9,
            personal=nemesis.Personal(kills=1, deaths=5, nemesis=True),
            team=nemesis.Team(wins=2, losses=5, rival=True),
        ),
    )
    seen: list[tuple[str, str]] = []

    def read(flavor: str, account: str, *a: Any, **k: Any) -> list[crewdb.CrewRow]:
        seen.append((flavor, account))
        return [row]

    monkeypatch.setattr(crewdb, "read", read)
    # The counts are what the next sync would store (`pending_faced`).
    monkeypatch.setattr(crewdb, "pending_faced", lambda f, a, b: {KEY_D: (8, 3)})
    data = _json(env)
    (d,) = [o for o in data["match"]["opponents"] if o["key"] == KEY_D]
    assert d["crew"] == {
        "class_token": "ROGUE",
        "race": "Orc",
        "faced": 8,
        "faced_won": 3,
        "nemesis": True,
        "rival": True,
    }
    assert seen == [(base.FLAVOR, base.ACCOUNT)]


def test_an_unreadable_database_keeps_the_book_and_says_why_constructed(
    make: Any, owner: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _env(make)

    def read(*a: Any, **k: Any) -> list[crewdb.CrewRow]:
        raise crewdb.CrewDbError("The crew database cannot be read now (locked).")

    monkeypatch.setattr(crewdb, "read", read)
    data = _json(env)
    assert data["crew_words"] == "The crew database cannot be read now (locked)."
    (d,) = [o for o in data["match"]["opponents"] if o["key"] == KEY_D]
    assert d["crew"]["class_token"] == "ROGUE" and d["crew"]["nemesis"] is False


def test_the_text_output_is_unchanged_by_the_join_constructed(
    make: Any, owner: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = _env(make)
    joined = env.run("live", "recap")
    assert joined.exit_code == 0, joined.output
    # The same run with no crew facts at all: the text is the same.
    monkeypatch.setattr(live, "join_crew", lambda m, s, crew: (m, s))
    bare = env.run("live", "recap")
    assert bare.exit_code == 0, bare.output
    assert joined.stdout == bare.stdout
    assert f"    {KEY_D}: 2 hits, you killed them, they killed you" in joined.stdout
    assert f"    {KEY_B}: 1 hit" in joined.stdout
    assert "ROGUE" not in joined.stdout and "Orc" not in joined.stdout


def test_no_opponent_reads_no_database_constructed(
    make: Any, owner: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = make(_book())  # no combat log, no earlier save: no opponent to join
    called: list[object] = []
    monkeypatch.setattr(crewdb, "read", lambda *a, **k: called.append(a) or [])
    data = _json(env)
    assert data["match"] is None and called == []


def test_join_crew_is_pure_and_keys_exactly() -> None:
    opp = live.MatchOpponent(
        key="Foe-Realm",
        name="Foe",
        realm="Realm",
        unit_name=None,
        hits=1,
        killed_by_you=False,
        killed_you=False,
    )
    recap = live.MatchRecap(
        log="x.txt",
        zone="z",
        instance_id=1,
        difficulty=None,
        start=None,
        end=None,
        over=True,
        ended_by="left",
        arena=True,
        opponents=[opp, opp.model_copy(update={"key": "foe-realm"})],
        killing_blows=0,
        deaths=0,
        result=None,
        result_from=None,
        fights=1,
        lines=1,
    )
    facts = live.OpponentCrew(class_token="PRIEST", faced=1)
    got, session = live.join_crew(recap, None, {"Foe-Realm": facts})
    assert session is None and got is not None
    assert [o.crew for o in got.opponents] == [facts, None]
    assert recap.opponents[0].crew is None  # the input is not changed


def test_counts_after_a_reload_are_what_the_next_sync_would_store_constructed(
    make: Any, owner: Any
) -> None:
    """The database holds 3 matches against them (and 1 won) from its last
    sync; the book, saved again at a /reload, now shows 5 and 2. The card
    shows 5 and 2 at once, as `crew sync` would store them."""
    env = _env(make)
    env.sync()
    (row,) = [r for r in crewdb.read(base.FLAVOR, base.ACCOUNT) if r.key == KEY_D]
    assert (row.faced, row.faced_won) == (3, 1)
    env.save(_book(faced=5, won=2))
    data = _json(env)
    (d,) = [o for o in data["match"]["opponents"] if o["key"] == KEY_D]
    assert (d["crew"]["faced"], d["crew"]["faced_won"]) == (5, 2)
    # The next sync stores the same.
    env.sync()
    (row,) = [r for r in crewdb.read(base.FLAVOR, base.ACCOUNT) if r.key == KEY_D]
    assert (row.faced, row.faced_won) == (5, 2)
    assert _json(env)["match"]["opponents"][0]["crew"]["faced"] == 5


def test_the_database_total_carries_past_a_book_that_started_again_constructed(
    make: Any, owner: Any
) -> None:
    """The game dropped the player and the book counts them from 1 again:
    the database's 3 plus the book's new 1, as the next sync adds them."""
    env = _env(make)
    env.sync()
    env.save(_book(faced=1, won=0))
    data = _json(env)
    (d,) = [o for o in data["match"]["opponents"] if o["key"] == KEY_D]
    assert (d["crew"]["faced"], d["crew"]["faced_won"]) == (4, 1)
    env.sync()
    (row,) = [r for r in crewdb.read(base.FLAVOR, base.ACCOUNT) if r.key == KEY_D]
    assert (row.faced, row.faced_won) == (4, 1)


def test_the_book_state_and_the_result_line_are_in_the_json_constructed(
    make: Any, owner: Any
) -> None:
    data = _json(_env(make))
    assert data["crew_book"] == "on"
    assert data["result_words"] == "Result: won (from the crew book)."
    assert "  " + data["result_words"] in data["lines"]


def test_a_result_not_yet_saved_says_why_in_the_json_constructed(make: Any, owner: Any) -> None:
    env = _env(make)
    # The book holds the map but no match near this one: no result yet.
    env.save(
        book(
            {KEY_D: player()},
            schema=2,
            matches=[match([], [KEY_D], at=base.BASE - 90_000, won=True)],
        )
    )
    data = _json(env)
    assert data["match"]["result"] is None
    words = data["result_words"]
    assert words is not None and words.startswith("Result: not in the combat log")
    assert "  " + words in data["lines"]


def test_without_a_crew_book_the_json_says_missing_constructed(make: Any, owner: Any) -> None:
    env = _env(make)
    env.file.unlink()
    data = _json(env)
    assert data["crew_book"] == "missing"
    # The log's place is a match only by the book's map (the log alone
    # reads it as the open world): no match, so no result line.
    assert data["match"] is None and data["result_words"] is None


def test_an_unreadable_crew_book_says_unreadable_constructed(make: Any, owner: Any) -> None:
    env = _env(make)
    env.file.write_bytes(env.data().replace(b'["schema"] = 2', b'["schema"] = 999'))
    data = _json(env)
    assert data["crew_book"] == "unreadable"


def test_a_file_with_no_book_says_not_turned_on_constructed(make: Any, owner: Any) -> None:
    env = _env(make)
    env.save(None)
    assert _json(env)["crew_book"] == "not_turned_on"


def test_a_book_turned_off_says_off_constructed(make: Any, owner: Any) -> None:
    env = _env(make)
    env.file.write_bytes(env.data().replace(b'["on"] = true', b'["on"] = false'))
    assert _json(env)["crew_book"] == "off"


def test_no_match_has_no_result_line_constructed(make: Any) -> None:
    data = _json(make(_book()))
    assert data["match"] is None and data["result_words"] is None
    # No earlier save: the session says so, and the page shows that, not counts.
    assert data["session"]["since_ns"] is None and data["session"]["not_compared"]
