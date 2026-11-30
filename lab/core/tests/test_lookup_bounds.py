"""`lookup` stays bounded on a crafted QuestieDB (M22-30 review, security).

HOSTILE, CONSTRUCTED INPUT (L8). A QuestieDB slice (`_questie_build.py`)
whose item rows repeat NPC, object and quest ids hundreds of times and whose
NPCs and objects spawn in hundreds of zones. Before the fix, one item cost
repeats times zones places (389 MB at 800 by 400, measured in review), and
`char twink` now asks for every item it lists. The lists keep each id once
and at most `lookup.LIST_LIMIT` entries, the spawn tables at most
`lookup.PLACES_LIMIT` zones, with the true counts; `wowlab lookup` says the
true counts; the Twink words do too. Nothing reads or writes a real install.
"""

from __future__ import annotations

import shutil
import time
from pathlib import Path

import pytest
from _questie_build import FLAVOR, VERSION, place, toc_text
from test_cli import (
    idle,  # noqa: F401  (autouse: no client in the process table)
    run,
    user_data,  # noqa: F401  (autouse: the user data directory in tmp_path)
)

from wowlab_core import cli, install, lookup, twink

FIXTURES = Path(__file__).resolve().parent / "fixtures"
WAGO = FIXTURES / "wago"

REPEATS, ZONES = 800, 400
WIDE, CROWD = 20000, 30000  # the one wide NPC; the first of the crowd
CROWD_SIZE = 70  # unique NPCs, more than LIST_LIMIT
ITEM = 9001


def _spawns(zones: int) -> dict[int, list[list[float]]]:
    return {1000 + z: [[10.0, 20.0], [11.0, 21.0]] for z in range(zones)}


def _entities() -> dict[str, dict[int, dict[int, object]]]:
    npcs: dict[int, dict[int, object]] = {
        WIDE: {1: "Wide Walker", 4: 20, 5: 20, 7: _spawns(ZONES)},
    }
    for n in range(CROWD_SIZE):
        npcs[CROWD + n] = {1: f"Crowd {n:02d}", 4: 10, 5: 10, 7: _spawns(ZONES)}
    return {
        "Item": {
            # name, npcDrops (one NPC repeated, then the crowd), objectDrops
            # repeated, questRewards repeated, vendors repeated
            ITEM: {
                1: "Hostile Blade",
                2: [WIDE] * REPEATS + [CROWD + n for n in range(CROWD_SIZE)],
                3: [31] * REPEATS,
                6: [8] * REPEATS + [9],
                14: [WIDE] * REPEATS,
            },
        },
        "Npc": npcs,
        "Quest": {
            8: {1: "A Rogue's Deal", 4: 1, 5: 5, 17: 12},
            9: {1: "The Class Trial", 4: 10, 5: 10, 17: -61},
        },
        "Object": {31: {1: "Old Lion Statue", 4: _spawns(ZONES), 5: 12}},
    }


@pytest.fixture
def flavor(tmp_path: Path) -> Path:
    path = tmp_path / "World of Warcraft" / FLAVOR
    place(path, toc_text(_entities()))
    return path


def test_a_repeated_id_and_a_wide_spawn_table_stay_bounded_constructed(flavor: Path) -> None:
    index = lookup.LookupIndex.for_flavor(flavor, VERSION, cache_dir=flavor / "none")
    started = time.monotonic()
    found = index.item_sources(ITEM)
    took = time.monotonic() - started
    assert found is not None
    # Each id once, at most LIST_LIMIT, the true count kept.
    assert len(found.drops) == lookup.LIST_LIMIT
    assert found.totals == {"drops": CROWD_SIZE + 1}
    assert len({d.npc.id for d in found.drops}) == lookup.LIST_LIMIT
    assert [o.id for o in found.object_drops] == [31]
    assert [q.id for q in found.quest_rewards] == [8, 9]
    assert [v.id for v in found.vendors] == [WIDE]
    # Each NPC's and object's spawn table cut to PLACES_LIMIT zones.
    for npc in [d.npc for d in found.drops] + found.vendors:
        assert len(npc.places) == lookup.PLACES_LIMIT and npc.places_total == ZONES
    statue = found.object_drops[0]
    assert len(statue.places) == lookup.PLACES_LIMIT and statue.places_total == ZONES
    # Bounded in size and time: 50 drops of 20 places each, not 870 x 400.
    assert len(found.model_dump_json()) < 1_000_000
    assert took < 10.0, took
    # Each NPC is built once per index: asked again, the same object.
    assert index._npc_ref(WIDE) is found.vendors[0]
    assert index._npc_ref(CROWD) is next(d.npc for d in found.drops if d.npc.id == CROWD)


def test_twink_words_say_the_true_count_and_plural_quests_constructed(flavor: Path) -> None:
    index = lookup.LookupIndex.for_flavor(flavor, VERSION, cache_dir=flavor / "none")
    found = index.item_sources(ITEM)
    assert found is not None
    sources, counts = twink._sources_of(found)
    assert sum(1 for s in sources if s.kind == "drop") == lookup.LIST_LIMIT
    assert counts == {"quest": 2, "drop": CROWD_SIZE + 1, "object": 1, "vendor": 1}
    words = twink.source_words(sources, counts)
    assert words.startswith("A reward of the quests A Rogue's Deal (level 5), The Class Trial")
    assert f"and {CROWD_SIZE + 1 - 3} more" in words


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, user_data: Path) -> Path:  # noqa: F811
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    launch = FIXTURES / "macos-70888"
    info = (launch / ".build.info").read_bytes().replace(b"1.60.1.70888", VERSION.encode())
    (root / ".build.info").write_bytes(info)
    shutil.copytree(launch / "forever", root / FLAVOR)
    place(root / FLAVOR, toc_text(_entities()))
    folder = user_data / "gamedata" / "tables" / VERSION
    folder.mkdir(parents=True, exist_ok=True)
    for table in ("ItemSparse", "AreaTable"):
        shutil.copy2(WAGO / f"{table}.{VERSION}.subset.csv", folder / f"{table}.csv")
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.delenv(install.ENV_FLAVOR, raising=False)
    monkeypatch.chdir(tmp_path)
    return root


def test_lookup_says_the_true_counts_constructed(root: Path) -> None:
    result = run("lookup", "hostile blade", "--json")
    assert result.exit_code == 0, (result.stdout, result.stderr)
    (hit,) = cli.LookupReport.model_validate_json(result.stdout).hits
    more = [line for line in hit.lines if line.startswith("... and")]
    # Eight named of the true number, not of the fifty kept.
    assert more == [f"... and {CROWD_SIZE + 1 - 8} more (drops from)"]
    # Each NPC's zones: three named, the rest counted from the true number.
    assert any(f"and {ZONES - 3} more zones" in line for line in hit.lines)
