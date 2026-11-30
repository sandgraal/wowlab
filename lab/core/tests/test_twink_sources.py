"""Where each Twink item comes from (M22-30): `twink.with_sources` over the
answer of `lookup`'s index.

The panel is built from the recorded tables of 1.60.1.70888
(`fixtures/wago/`, as `test_twink.py` reads them). QuestieDB is a
CONSTRUCTED slice (`_questie_build.py`: no byte of the third-party data is
committed, M22-08's rule) whose item rows name items the panel lists, and
whose NPCs, quests and objects are the lookup tests' own; the zone and item
names come from the recorded subsets `fixtures/wago/*.1.60.1.71037.subset.csv`
in a cache under `tmp_path`. Nothing reads or writes a real install, and
nothing is fetched.
"""

from __future__ import annotations

import csv
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from _questie_build import FLAVOR, SLICE, VERSION, place, toc_text

from wowlab_core import gear, lookup, twink

WAGO = Path(__file__).resolve().parent / "fixtures" / "wago"
BUILD = "1.60.1.70888"

HEAD = 253981  # Filigreed Shadow Circlet: the 29 list's best head
STAFF = 249392  # Glimmering Staff: the 29 list's best two-hander
ROD = 15935  # Durable Rod: the 29 list's best off hand
SECOND_HEAD = 253955  # the 29 list's second head

# Constructed QuestieDB rows for items the panel lists (field numbers:
# QuestieDB's; see `_questie_build.SLICE`).
ITEMS: dict[int, dict[int, object]] = {
    # name, questRewards, vendors
    HEAD: {1: "Filigreed Shadow Circlet", 6: [8], 14: [1000]},
    # name, npcDrops: five NPCs, three named and two counted
    STAFF: {1: "Glimmering Staff", 2: [12676, 3, 1000, 1001, 11441]},
    # name only: QuestieDB knows it and lists no source
    ROD: {1: "Durable Rod"},
    # name: handed over with quest 55 (its sourceItemId)
    SECOND_HEAD: {1: "Second Head"},
}


def _recorded(table: str) -> Path:
    whole = WAGO / f"{table}.{BUILD}.csv"
    return whole if whole.is_file() else WAGO / f"{table}.{BUILD}.subset.csv"


def _rows(table: str) -> Iterator[dict[str, str]]:
    with _recorded(table).open(encoding="utf-8", newline="") as handle:
        yield from csv.DictReader(handle)


@pytest.fixture(scope="module")
def panel() -> twink.TwinkPanel:
    tables = twink.load_tables(BUILD, _rows)
    return twink.build_panel(
        tables,
        twink.shipped_config(),
        filled=[],
        slot_names=gear.shipped_slot_table().slots,
        class_file="WARLOCK",
        class_id=9,
        race_id=5,
        level=13,
        bracket=29,
        weights_name=None,
        weights_source="default",
        version=BUILD,
    )


def _index(tmp_path: Path, items: dict[int, dict[int, object]] | None = None) -> lookup.LookupIndex:
    flavor = tmp_path / "World of Warcraft" / FLAVOR
    quests = {**SLICE["Quest"], 55: {1: "The Lost Circlet", 4: 20, 5: 25, 11: SECOND_HEAD, 17: 12}}
    entities = {**SLICE, "Item": {**SLICE["Item"], **(ITEMS if items is None else items)}}
    entities["Quest"] = quests
    place(flavor, toc_text(entities))
    cache = tmp_path / "gamedata"
    folder = cache / "tables" / VERSION
    folder.mkdir(parents=True)
    for table in ("ItemSparse", "AreaTable"):
        shutil.copy2(WAGO / f"{table}.{VERSION}.subset.csv", folder / f"{table}.csv")
    return lookup.LookupIndex.for_flavor(flavor, VERSION, cache_dir=cache)


def _sourced(panel: twink.TwinkPanel, index: lookup.LookupIndex) -> twink.TwinkPanel:
    found = {}
    for item in twink.item_ids(panel):
        hit = index.item_sources(item)
        if hit is not None:
            found[item] = hit
    return twink.with_sources(panel, found, index.questie)


def _candidate(panel: twink.TwinkPanel, item_id: int) -> twink.TwinkCandidate:
    return next(c for s in panel.slots for c in s.candidates if c.item_id == item_id)


def test_a_panel_built_alone_has_not_looked(panel: twink.TwinkPanel) -> None:
    assert all(c.source is None and c.sources == [] for s in panel.slots for c in s.candidates)
    assert (panel.sources_read, panel.sources_absent) == (False, None)
    assert twink.SOURCE_NOTE in panel.notes


def test_item_ids_are_every_worn_and_listed_item_once(panel: twink.TwinkPanel) -> None:
    ids = twink.item_ids(panel)
    assert len(ids) == len(set(ids))
    assert set(ids) == {c.item_id for s in panel.slots for c in s.candidates}
    assert {HEAD, STAFF, ROD, SECOND_HEAD} <= set(ids)


def test_a_quest_reward_and_a_vendor_constructed(panel: twink.TwinkPanel, tmp_path: Path) -> None:
    out = _sourced(panel, _index(tmp_path))
    assert out.sources_read is True and out.sources_absent is None
    head = _candidate(out, HEAD)
    assert [(s.kind, s.id, s.name) for s in head.sources] == [
        ("quest", 8, "A Rogue's Deal"),
        ("vendor", 1000, "Innkeeper Farley"),
    ]
    quest, vendor = head.sources
    assert (quest.level, quest.zone) == (5, "Elwynn Forest")
    assert (vendor.level, vendor.zone, vendor.chance) == (30, "Elwynn Forest", None)
    assert head.source == (
        "A reward of the quest A Rogue's Deal (level 5, Elwynn Forest); "
        "sold by Innkeeper Farley (Elwynn Forest)"
    )


def test_drops_name_three_and_count_the_rest_constructed(
    panel: twink.TwinkPanel, tmp_path: Path
) -> None:
    staff = _candidate(_sourced(panel, _index(tmp_path)), STAFF)
    assert [s.kind for s in staff.sources] == ["drop"] * 5
    assert {s.id for s in staff.sources} == {12676, 3, 1000, 1001, 11441}
    # Ordered as `lookup` orders drops (by chance, then name); a place in
    # an instance wing the zone table does not name has no zone.
    assert staff.source == (
        "Drops from Flesh Eater (Duskwood), Gordok Brute, Innkeeper Farley (Elwynn Forest) "
        "and 2 more"
    )


def test_a_quest_that_hands_the_item_over_constructed(
    panel: twink.TwinkPanel, tmp_path: Path
) -> None:
    second = _candidate(_sourced(panel, _index(tmp_path)), SECOND_HEAD)
    assert [(s.kind, s.id, s.level) for s in second.sources] == [("quest_item", 55, 25)]
    assert second.source == "Given with the quest The Lost Circlet (level 25, Elwynn Forest)"


def test_an_item_with_no_known_source_says_so_constructed(
    panel: twink.TwinkPanel, tmp_path: Path
) -> None:
    out = _sourced(panel, _index(tmp_path))
    rod = _candidate(out, ROD)
    assert rod.sources == []
    assert rod.source == "Not known: the QuestieDB addon lists no quest, drop or vendor for it"
    # An item QuestieDB does not list at all.
    listed = set(ITEMS)
    other = next(c for s in out.slots for c in s.candidates if c.item_id not in listed)
    assert other.sources == []
    assert other.source == "Not known: the QuestieDB addon does not list this item"
    # Every item says something.
    assert all(c.source for s in out.slots for c in s.candidates)
    assert twink.SOURCE_READ_NOTE in out.notes and twink.SOURCE_NOTE not in out.notes


def test_a_worn_item_names_its_source_constructed(panel: twink.TwinkPanel, tmp_path: Path) -> None:
    worn = twink.TwinkWorn(
        item_id=HEAD,
        name="Filigreed Shadow Circlet",
        suffix=None,
        score=1.0,
        unscored=None,
        stats=[],
        required_level=25,
        above_cap=False,
        wowhead=None,
    )
    slots = [s.model_copy(update={"worn": worn}) if s.slot == 1 else s for s in panel.slots]
    worn_panel = panel.model_copy(update={"slots": slots})
    assert HEAD in twink.item_ids(worn_panel)
    out = _sourced(worn_panel, _index(tmp_path))
    head = next(s for s in out.slots if s.slot == 1)
    assert head.worn is not None
    assert head.worn.source == _candidate(out, HEAD).source
    assert [s.kind for s in head.worn.sources] == ["quest", "vendor"]


def test_without_questiedb_every_item_says_why(panel: twink.TwinkPanel, tmp_path: Path) -> None:
    flavor = tmp_path / FLAVOR
    flavor.mkdir()
    index = lookup.LookupIndex.for_flavor(flavor, VERSION, cache_dir=tmp_path / "none")
    out = _sourced(panel, index)
    assert out.sources_read is False
    assert out.sources_absent == "this game folder has no QuestieDB addon"
    assert out.sources_detail is None
    assert all(
        c.source == "Not known: this game folder has no QuestieDB addon" and c.sources == []
        for s in out.slots
        for c in s.candidates
    )
    note = next(n for n in out.notes if n.startswith("Where each item comes from"))
    assert note.startswith("Where each item comes from is not known: this game folder has no")
    assert "items only the other side's quests or vendors give" in note.casefold()
    # The note stays where the unread one was.
    assert out.notes.index(note) == panel.notes.index(twink.SOURCE_NOTE)


def test_an_unreadable_questiedb_keeps_its_detail_constructed(panel: twink.TwinkPanel) -> None:
    state = lookup.QuestieState(state="unreadable", detail="constructed: a broken store")
    out = twink.with_sources(panel, {}, state)
    assert out.sources_absent == "the installed QuestieDB addon could not be read"
    assert out.sources_detail == "constructed: a broken store"
    assert all(
        c.source == "Not known: the installed QuestieDB addon could not be read"
        for s in out.slots
        for c in s.candidates
    )


def test_the_words_of_unnamed_places_constructed() -> None:
    words = twink.source_words(
        [
            twink.TwinkSource(kind="object", id=31),
            twink.TwinkSource(kind="container", id=6827, name="Box of Supplies"),
            twink.TwinkSource(kind="drop", id=7, chance=2.5),
        ]
    )
    assert words == "Drops from NPC 7 (2.5%); found in object 31; found in Box of Supplies"
