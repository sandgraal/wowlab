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
import tracemalloc
from pathlib import Path

import pytest
from _questie_build import DROPS_FILE, FLAVOR, VERSION, place, toc_text
from test_cli import (
    idle,  # noqa: F401  (autouse: no client in the process table)
    run,
    user_data,  # noqa: F401  (autouse: the user data directory in tmp_path)
)

from wowlab_core import cli, install, lookup, questiedb, twink

FIXTURES = Path(__file__).resolve().parent / "fixtures"
WAGO = FIXTURES / "wago"

REPEATS, ZONES = 800, 400
WIDE, CROWD = 20000, 30000  # the one wide NPC; the first of the crowd
CROWD_SIZE = 70  # unique NPCs, more than LIST_LIMIT
ITEM = 9001
QUESTS, REWARDS = 40000, 50000  # the first of the crowd's quests; of quest 9's rewards


def _spawns(zones: int) -> dict[int, list[list[float]]]:
    return {1000 + z: [[10.0, 20.0], [11.0, 21.0]] for z in range(zones)}


def _entities() -> dict[str, dict[int, dict[int, object]]]:
    crowd_quests = [QUESTS + n for n in range(CROWD_SIZE)]
    npcs: dict[int, dict[int, object]] = {
        # name, levels, spawns, questStarts (one repeated), questEnds (many)
        WIDE: {
            1: "Wide Walker",
            4: 20,
            5: 20,
            7: _spawns(ZONES),
            10: [8] * REPEATS + [9],
            11: crowd_quests,
        },
    }
    for n in range(CROWD_SIZE):
        npcs[CROWD + n] = {1: f"Crowd {n:02d}", 4: 10, 5: 10, 7: _spawns(ZONES)}
    rewards = {
        # name, questRewards: quest 9 rewards each
        REWARDS + n: {1: f"Prize {n:02d}", 6: [9] * 3}
        for n in range(CROWD_SIZE)
    }
    return {
        "Item": {
            **rewards,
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
            # startedBy {NPCs: one repeated and the crowd, objects: one
            # repeated, items: one repeated}; finishedBy likewise
            8: {
                1: "A Rogue's Deal",
                2: {
                    1: [WIDE] * REPEATS + [CROWD + n for n in range(CROWD_SIZE)],
                    2: [31] * REPEATS,
                    3: [ITEM] * REPEATS,
                },
                3: {1: [WIDE] * REPEATS, 2: [31] * REPEATS},
                4: 1,
                5: 5,
                17: 12,
            },
            9: {1: "The Class Trial", 4: 10, 5: 10, 17: -61},
        },
        # name, questStarts (one repeated), questEnds (many), spawns, zone
        "Object": {
            31: {
                1: "Old Lion Statue",
                2: [8] * REPEATS,
                3: crowd_quests,
                4: _spawns(ZONES),
                5: 12,
            }
        },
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
    # Generous for a loaded runner; the sizes above carry the test.
    assert took < 60.0, took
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


def test_the_detail_views_stay_bounded_constructed(flavor: Path) -> None:
    index = lookup.LookupIndex.for_flavor(flavor, VERSION, cache_dir=flavor / "none")
    npc = index.npc(WIDE)
    assert npc is not None
    assert [q.id for q in npc.starts] == [8, 9]
    assert len(npc.ends) == lookup.LIST_LIMIT and npc.totals == {"ends": CROWD_SIZE}
    obj = index.object(31)
    assert obj is not None
    assert [q.id for q in obj.starts] == [8]
    assert len(obj.ends) == lookup.LIST_LIMIT and obj.totals == {"ends": CROWD_SIZE}
    quest = index.quest(8)
    assert quest is not None
    assert len(quest.started_by_npcs) == lookup.LIST_LIMIT
    assert [o.id for o in quest.started_by_objects] == [31]
    assert [i.id for i in quest.started_by_items] == [ITEM]
    assert [n.id for n in quest.finished_by_npcs] == [WIDE]
    assert [o.id for o in quest.finished_by_objects] == [31]
    assert quest.totals == {"started_by_npcs": CROWD_SIZE + 1}
    rewarded = index.quest(9)
    assert rewarded is not None
    assert len(rewarded.rewards) == lookup.LIST_LIMIT
    assert rewarded.totals == {"rewards": CROWD_SIZE + 1}  # the crowd's prizes and ITEM
    for view in (npc, obj, quest, rewarded):
        assert len(view.model_dump_json()) < 1_000_000


def test_lookup_counts_the_detail_lists_from_the_true_numbers_constructed(root: Path) -> None:
    result = run("lookup", "a rogue's deal", "--kind", "quest", "--json")
    assert result.exit_code == 0, (result.stdout, result.stderr)
    (hit,) = cli.LookupReport.model_validate_json(result.stdout).hits
    assert f"... and {CROWD_SIZE + 1 - 8} more (given by)" in hit.lines
    assert sum(1 for line in hit.lines if line.startswith("Given by ")) == 8
    result = run("lookup", "wide walker", "--kind", "npc", "--json")
    (hit,) = cli.LookupReport.model_validate_json(result.stdout).hits
    assert f"... and {CROWD_SIZE - 8} more (takes the quest)" in hit.lines


TABLES = 100_000


def test_a_million_style_drop_file_is_cut_and_stays_linear_constructed(tmp_path: Path) -> None:
    """A drop file of many empty tables (100,000 here, under 4 MB) and an item
    dropped by many NPCs: the tables past the limit are never parsed, and
    each NPC's chance looks only at the tables holding the item."""
    path = tmp_path / "World of Warcraft" / FLAVOR
    place(path, toc_text(_entities(), files=[DROPS_FILE]))
    body = [
        "local Q = QuestieLoader:CreateModule('QuestieClassicItemDrops')",
        f"Q.realData = [[return {{ [{ITEM}] = {{ [{WIDE}] = 12.5 }} }}]]",
        *(f"Q.t{n} = [[return {{}}]]" for n in range(TABLES)),
    ]
    drops = path / "Interface" / "AddOns" / "QuestieDB" / "support" / "Forever" / "DropTables"
    (drops / "classicItemDrops.lua").write_text("\n".join(body) + "\n", encoding="utf-8")
    index = lookup.LookupIndex.for_flavor(path, VERSION, cache_dir=path / "none")
    started = time.monotonic()
    data = index.drop_data()
    found = index.item_sources(ITEM)
    took = time.monotonic() - started
    assert len(data.tables) == questiedb.DROP_TABLES_LIMIT
    [cut] = [x for x in data.left_out if "more drop tables" in x.part]
    assert cut.part.startswith(f"{TABLES + 1 - questiedb.DROP_TABLES_LIMIT} more drop tables")
    assert cut.why == f"wowlab reads at most {questiedb.DROP_TABLES_LIMIT} drop tables"
    assert found is not None
    wide = next(d for d in found.drops if d.npc.id == WIDE)
    assert (wide.chance, wide.chance_from) == (12.5, "realData")
    assert took < 60.0, took


MANY = 400_000


def test_many_distinct_drop_npcs_are_ranked_before_any_is_built_constructed(
    tmp_path: Path,
) -> None:
    """400,000 distinct NPC ids in one item's drop field, with no drop
    tables: each is ranked as a plain tuple, and only the 50 kept become a
    `DropSource` with its NPC, so the peak stays far below the 720 MB the
    review measured before."""
    path = tmp_path / "World of Warcraft" / FLAVOR
    entities: dict[str, dict[int, dict[int, object]]] = {
        "Item": {ITEM: {1: "Hostile Blade", 2: list(range(1, MANY + 1))}},
    }
    place(path, toc_text(entities))
    index = lookup.LookupIndex.for_flavor(path, VERSION, cache_dir=path / "none")
    index.drop_data()  # the drop files, read before the measure
    tracemalloc.start()
    try:
        found = index.item_sources(ITEM)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert found is not None
    assert len(found.drops) == lookup.LIST_LIMIT and found.totals == {"drops": MANY}
    # No chance and no name: ranked by id.
    assert [d.npc.id for d in found.drops] == list(range(1, lookup.LIST_LIMIT + 1))
    assert len(found.model_dump_json()) < 100_000
    assert peak < 100 * 1024 * 1024, peak
