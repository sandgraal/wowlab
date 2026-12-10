"""`wowlab char pvp` (M25-39): one character's PvP record for the Codex.

CONSTRUCTED INPUT for the crew data, every byte: the crew book from
`parser/_crew_build.py` with its four invented keys, synced into a crew
database built at run time under a user data directory redirected into
`tmp_path`, and open-world encounters and battleground killing blows kept
as a combat-log scan would hand them to the database (`crewdb.record_world`,
as `test_crew_nemesis.py` does). The install is a copy of the captured
`fixtures/macos-70888/` (`test_crewdb.make`); its character's WowLab.lua is
replaced with the real schema-5 record of `fixtures/macos-71139/`, which
holds the character's game id (scrubbed to `Player-9999-00000001`), so the
two captures are put together (`cross-capture` in the test ids). Nothing
here reads a real install or the real data directory.

What is graded: the matches are counted for the game account by kind and
result; only the encounters and killing blows of this character's game id
count as its own, those of another id do not; a notable fight is an
encounter with a killing blow either way, newest first, capped; a record
without a game id says why and counts nothing of its own; no database is
said in words; the game id is never in the output; the command writes
nothing; hostile player keys stay text.
"""

# ruff: noqa: F811 - `make` is test_crewdb's fixture, imported and requested by name

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from wowlab_core import cli, crewdb, snapshot, worldpvp

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _crew_build import ACCOUNT, FLAVOR, KEY_A, KEY_B, KEY_C, KEY_D, T2, book, match, player
from _world_lines import OWNER_GUID
from test_crewdb import Env, make  # noqa: F401 - the fixture

runner = CliRunner()
FIXTURES = Path(__file__).resolve().parent / "fixtures"
CHAR = "1/Sandgraal-Rizzen"
SV = "SavedVariables/WowLab.lua"
SCHEMA5 = FIXTURES / "macos-71139" / "forever" / "WTF" / "Account" / ACCOUNT / CHAR / SV
OTHER_GUID = "Player-9999-00000002"
ZONE = "Invented Test Woods"


def _matches() -> list[dict[str, Any]]:
    """Five matches (constructed): three battlegrounds (won, lost, no
    winner), an arena lost, and a solo shuffle."""
    return [
        match([KEY_A], [KEY_C], at=T2, won=True),
        match([KEY_A], [KEY_C], at=T2 + 30, won=False),
        match([KEY_A], [KEY_D], at=T2 + 60, won=None),
        match([KEY_A], [KEY_C], at=T2 + 90, won=False, kind="arena"),
        match([KEY_A, KEY_C, KEY_D], [], at=T2 + 120, won=None, kind="shuffle"),
    ]


def _p(
    key: str, side: worldpvp.Side, *, by_you: bool = False, you: bool = False
) -> worldpvp.WorldPlayer:
    name, realm = key.split("-", 1)
    return worldpvp.WorldPlayer(
        key=key,
        name=name,
        realm=realm,
        guid="Player-9998-0000000A",
        side=side,
        hits=2,
        killed_by_you=by_you,
        killed_you=you,
    )


def _encounter(
    at: int, players: list[worldpvp.WorldPlayer], owner: str = OWNER_GUID, zone: str = ZONE
) -> worldpvp.WorldEncounter:
    return worldpvp.WorldEncounter(
        owner_guid=owner,
        start=at,
        end=at + 30,
        zone=zone,
        instance_id=0,
        died=any(p.killed_you for p in players),
        players=players,
    )


def _blow(at: int, kind: worldpvp.KillKind, owner: str = OWNER_GUID) -> worldpvp.BattlegroundKill:
    name, realm = KEY_C.split("-", 1)
    return worldpvp.BattlegroundKill(
        owner_guid=owner,
        at=at,
        kind=kind,
        key=KEY_C,
        name=name,
        realm=realm,
        guid="Player-9998-0000000C",
        zone="Invented Gulch",
        instance_id=0,
        offset=at,
        stamp="1/1 00:00:00.000",
    )


def _keep(
    env: Env,
    encounters: list[worldpvp.WorldEncounter],
    blows: list[worldpvp.BattlegroundKill] = (),  # type: ignore[assignment]
    n: int = 0,
) -> None:
    scan = worldpvp.WorldScan(
        start=0,
        end=100,
        state=worldpvp.ZoneState(),
        encounters=encounters,
        battleground=list(blows),
    )
    out = crewdb.record_world(
        env.target(),
        f"Logs/invented-{n}.txt",
        100,
        str(n) * 64,
        crewdb.WorldResume(start=0, how="new"),
        scan,
    )
    assert out.state == "scanned", out.words


def _schema5(env: Env) -> Path:
    """The character's WowLab.lua, replaced with the real schema-5 record."""
    path = env.flavor / "WTF" / "Account" / ACCOUNT / CHAR / SV
    path.write_bytes(SCHEMA5.read_bytes())
    return path


def _run(env: Env, *extra: str) -> Any:
    args = ["char", "pvp", "--root", str(env.root), "--flavor", FLAVOR, "--character", CHAR]
    return runner.invoke(cli.app, [*args, *extra])


def _json(env: Env) -> dict[str, Any]:
    done = _run(env, "--json")
    assert done.exit_code == 0, done.output
    report: dict[str, Any] = json.loads(done.stdout)
    cli.CharPvpReport.model_validate(report)
    return report


def _built(make: Any) -> Env:
    env: Env = make(
        book({k: player() for k in (KEY_A, KEY_B, KEY_C, KEY_D)}, schema=2, matches=_matches())
    )
    out = env.sync()
    assert out.state == "synced", out.words
    _schema5(env)
    return env


def _tree(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_the_record_counts_the_accounts_matches_and_this_characters_fights_cross_capture(
    make: Any,
) -> None:
    env = _built(make)
    _keep(
        env,
        [
            # Yours: a kill and a death in one, a kill, a fight with neither.
            _encounter(T2 + 1000, [_p(KEY_C, "foe", you=True), _p(KEY_D, "foe", by_you=True)]),
            _encounter(T2 + 2000, [_p(KEY_C, "foe", by_you=True)], zone=""),
            _encounter(T2 + 3000, [_p(KEY_D, "foe")]),
            # Another character's: never counted here.
            _encounter(T2 + 4000, [_p(KEY_C, "foe", by_you=True)], owner=OTHER_GUID),
        ],
        [_blow(T2 + 500, "kill"), _blow(T2 + 510, "death"), _blow(T2 + 520, "kill", OTHER_GUID)],
    )
    report = _json(env)
    assert report["database"] == "read" and report["database_words"] is None
    assert report["matches_scope"] == "account" and report["character_absent"] is None
    assert [
        (t["kind"], t["played"], t["won"], t["lost"], t["no_winner"]) for t in report["matches"]
    ] == [("bg", 3, 1, 1, 1), ("arena", 1, 0, 1, 0), ("shuffle", 1, 0, 0, 1)]
    assert (report["world_encounters"], report["world_kills"], report["world_deaths"]) == (3, 2, 1)
    assert (report["battleground_kills"], report["battleground_deaths"]) == (1, 1)
    assert report["fights_total"] == 2
    assert [(f["at"], f["your_kills"], f["killed_you"], f["died"]) for f in report["fights"]] == [
        (T2 + 2000, [KEY_C], [], False),
        (T2 + 1000, [KEY_D], [KEY_C], True),
    ]
    assert [f["words"] for f in report["fights"]] == [
        f"In a zone not recorded: you killed {KEY_C}",
        f"In {ZONE}: you killed {KEY_D}; {KEY_C} killed you",
    ]
    # The first kill on record: the earliest encounter with a kill of yours.
    assert report["first_kill"] == {"at": T2 + 1000, "zone": ZONE, "foe": KEY_D}
    # The game id is compared, never given out.
    assert OWNER_GUID not in json.dumps(report) and OTHER_GUID not in json.dumps(report)


def test_the_text_says_the_same_and_counts_the_notes_cross_capture(make: Any) -> None:
    env = _built(make)
    _keep(env, [_encounter(T2 + 1000, [_p(KEY_C, "foe", you=True)])])
    report = _json(env)
    done = _run(env)
    assert done.exit_code == 0, done.output
    out = done.stdout
    assert " ".join(report["words"].split()) in " ".join(out.split())  # wrapped prose
    for line in report["lines"]:
        assert line in out
    assert "Battlegrounds and arenas, every character of this game account:" in out
    assert "  3 battlegrounds: 1 won, 1 lost, 1 with no winner recorded" in out
    assert "  1 arena match: 0 won, 1 lost" in out
    assert "  1 solo shuffle: no one result, the sides change each round" in out
    assert "This character in the open world: 1 encounter, 0 killing blows yours, 1 death" in out
    assert f"{KEY_C} killed you" in out
    assert out.rstrip().endswith("3 notes: --notes shows them")
    assert OWNER_GUID not in out
    noted = _run(env, "--notes")
    assert "does not say which character played" in " ".join(noted.stdout.split())


def test_the_fights_are_capped_newest_first_cross_capture(make: Any) -> None:
    env = _built(make)
    n = cli.PVP_FIGHTS_SHOWN + 3
    _keep(
        env, [_encounter(T2 + 1000 * i, [_p(KEY_C, "foe", by_you=True)]) for i in range(1, n + 1)]
    )
    report = _json(env)
    assert report["fights_total"] == n and len(report["fights"]) == cli.PVP_FIGHTS_SHOWN
    ats = [f["at"] for f in report["fights"]]
    assert ats == sorted(ats, reverse=True) and ats[0] == T2 + 1000 * n
    assert f"Notable fights, newest first ({cli.PVP_FIGHTS_SHOWN} of {n}):" in report["lines"]
    # The first kill on record is read over every notable fight, not only
    # the ones listed: the oldest, cut from the list by the cap.
    assert report["first_kill"] == {"at": T2 + 1000, "zone": ZONE, "foe": KEY_C}
    assert T2 + 1000 not in ats
    assert any(line.startswith("First killing blow on record: ") for line in report["lines"])


def test_a_death_no_player_is_credited_with_is_no_notable_fight_constructed(make: Any) -> None:
    env = _built(make)
    alone = _encounter(T2 + 1000, [_p(KEY_C, "foe")]).model_copy(update={"died": True})
    by_player = _encounter(T2 + 2000, [_p(KEY_D, "foe", you=True)])
    _keep(env, [alone, by_player])
    report = _json(env)
    # The death no player is credited with counts as an encounter, not a fight.
    assert report["world_encounters"] == 2 and report["world_deaths"] == 1
    assert report["fights_total"] == 1
    assert [f["at"] for f in report["fights"]] == [T2 + 2000]
    assert report["first_kill"] is None
    assert not any(line.startswith("First killing blow") for line in report["lines"])


def test_a_record_without_a_game_id_counts_only_the_account_constructed(make: Any) -> None:
    # The macos-70888 capture's own record is schema 4: no game id.
    env: Env = make(book({KEY_A: player()}, schema=2, matches=_matches()))
    assert env.sync().state == "synced"
    _keep(env, [_encounter(T2 + 1000, [_p(KEY_C, "foe", you=True)])])
    report = _json(env)
    assert report["character_absent"] and "game id" in report["character_absent"]
    for field in ("world_encounters", "world_kills", "world_deaths"):
        assert report[field] is None
    assert report["fights"] == [] and report["fights_total"] == 0
    assert [t["played"] for t in report["matches"]] == [3, 1, 1]


def test_no_crew_database_is_said_in_words_cross_capture(make: Any) -> None:
    env: Env = make(None)
    _schema5(env)
    report = _json(env)
    assert report["database"] == "none" and report["matches"] == []
    assert "no crew database" in report["database_words"]
    assert report["lines"] == [f"No PvP record: {report['database_words']}."]
    # Reading created no database.
    assert not crewdb.database_path(FLAVOR, ACCOUNT).exists()


def test_it_writes_nothing_cross_capture(make: Any) -> None:
    env = _built(make)
    _keep(env, [_encounter(T2 + 1000, [_p(KEY_C, "foe", you=True)])])
    install_before = _tree(env.root)
    data = snapshot.user_data_dir()
    data_before = _tree(data)
    _json(env)
    _run(env, "--notes")
    assert _tree(env.root) == install_before
    assert _tree(data) == data_before


@pytest.mark.parametrize("hostile", ["Evil\x1b[31m-Realm", "A\u202eb-Realm", "<img src=x>-Realm"])
def test_hostile_keys_stay_text_constructed(make: Any, hostile: str) -> None:
    env = _built(make)
    you = worldpvp.WorldPlayer(
        key=hostile,
        name=hostile.split("-")[0],
        realm="Realm",
        guid="Player-9998-0000000B",
        side="foe",
        hits=1,
        killed_by_you=False,
        killed_you=True,
    )
    _keep(env, [_encounter(T2 + 1000, [you])])
    report = _json(env)
    # The key is opaque to the database and kept as it is; JSON carries it as data.
    assert report["fights"][0]["killed_you"] == [hostile]
    done = _run(env)
    assert done.exit_code == 0
    # The text escapes every control and format character.
    assert "\x1b" not in done.stdout and "\u202e" not in done.stdout
