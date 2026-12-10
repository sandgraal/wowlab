"""geardiff (M25-33): your saved gear against another player's, slot by slot.

Provenance of the replies: **constructed**, as `test_bnet.py`'s are (no
file under `fixtures/`, and no test asks Blizzard anything, ADR-0012). The
equipment rows carry the fields the owner's own saved Forever fetches hold
(their field names and shapes were read on 2026-12-08; no value of theirs
is used): `slot` and `inventory_type` (`{"type", "name"}`), `stats` (each
`type` `{"type", "name"}`, a whole `value`, sometimes `is_equip_bonus` or
`is_hidden`, and a `display`), `armor` (`{"value", "display"}`) and
`weapon` (`damage`, `attack_speed`, `dps` `{"value", "display_string"}`).
Those fetches hold no item `level` and no `average_item_level` or
`equipped_item_level`; a reply with them is the shape of Blizzard's
documented Profile API for other games, so the item-level cases are
constructed from the documentation's field names. Every value and name
here is made up.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
import test_bnet as recorded
from test_bnet import no_network, user_data  # noqa: F401  (autouse)

from wowlab_core import bnet, geardiff

API = recorded.API
YOU = bnet.Name("Sandgraal", "Rizzen")
THEM = bnet.Name("Gorvak", "Rizzen")


def _game() -> bnet.Game:
    found = bnet.game_for_version("1.60.1.70888")
    assert found is not None
    return found


def item(
    slot: str,
    name: str,
    item_id: int,
    *,
    inv: str | None = None,
    stats: dict[str, int] | None = None,
    armor: int | None = None,
    dps: float | None = None,
    level: int | None = None,
) -> dict[str, Any]:
    """One `equipped_items` row (constructed), in the saved fetches' shape."""
    row: dict[str, Any] = {
        "item": {"key": {"href": f"{API}/data/wow/item/{item_id}"}, "id": item_id},
        "slot": {"type": slot, "name": slot.replace("_", " ").title()},
        "quality": {"type": "UNCOMMON", "name": "Uncommon"},
        "name": name,
        "inventory_type": {"type": inv or slot, "name": (inv or slot).title()},
    }
    if stats:
        row["stats"] = [
            {
                "type": {"type": key, "name": key.replace("_", " ").title()},
                "value": value,
                "display": {"display_string": f"{value:+d} {key.title()}"},
            }
            for key, value in stats.items()
        ]
    if armor is not None:
        row["armor"] = {"value": armor, "display": {"display_string": f"{armor} Armor"}}
    if dps is not None:
        row["weapon"] = {
            "damage": {"min_value": 10, "max_value": 20, "display_string": "10 - 20 Damage"},
            "attack_speed": {"value": 2600, "display_string": "Speed 2.60"},
            "dps": {"value": dps, "display_string": f"({dps:.1f} damage per second)"},
        }
    if level is not None:
        row["level"] = {"value": level, "display_string": f"Item Level {level}"}
    return row


def fetched(
    name: bnet.Name,
    rows: list[dict[str, Any]] | None,
    *,
    equipped: int | None = None,
) -> tuple[bnet.BnetProfile, dict[str, Any]]:
    """`name`'s profile from constructed replies: the profile of
    `test_bnet.py` renamed, and `rows` as its equipment (None: Blizzard
    has no equipment for it)."""
    game = _game()
    path = bnet.character_path(game, name)
    body = dict(recorded.PROFILE_BODY, name=name.first, surname=name.second)
    body.pop("guild")
    body["average_item_level"] = equipped
    body["equipped_item_level"] = equipped
    table = {
        ("POST", "/token"): recorded.reply(200, recorded.TOKEN_BODY),
        ("GET", path): recorded.reply(200, body),
    }
    if rows is not None:
        table[("GET", path + "/equipment")] = recorded.reply(200, {"equipped_items": rows})
    send = recorded.Recorded(table)
    return bnet.fetch_profile(
        recorded.creds(), game, "us", name, send=send, now=recorded.clock(recorded.T0)
    )


def profile(name: bnet.Name, rows: list[dict[str, Any]] | None, **kw: Any) -> bnet.BnetProfile:
    return fetched(name, rows, **kw)[0]


def by_slot(diff: geardiff.GearDiff) -> dict[str, geardiff.SlotDiff]:
    slots = [r.slot for r in diff.slots]
    assert len(slots) == len(set(slots)), slots  # no slot is named twice
    return {r.slot: r for r in diff.slots}


# ─── reading the stats ───────────────────────────────────────────────────────


def test_an_items_stats_armor_and_weapon_are_read_constructed() -> None:
    p = profile(
        YOU,
        [
            item("MAIN_HAND", "Oak Staff", 1, inv="TWOHWEAPON", stats={"INTELLECT": 10}, dps=20.5),
            item(
                "CHEST", "Linen Robe", 2, inv="ROBE", stats={"STAMINA": 4, "SPIRIT": -1}, armor=90
            ),
        ],
    )
    staff, robe = p.equipment
    assert staff.inventory_type == "TWOHWEAPON" and staff.dps == 20.5 and staff.armor is None
    assert staff.stats == [bnet.BnetStat(stat="INTELLECT", name="Intellect", value=10)]
    assert robe.inventory_type == "ROBE" and robe.armor == 90 and robe.dps is None
    assert [(s.stat, s.value) for s in robe.stats] == [("STAMINA", 4), ("SPIRIT", -1)]
    assert staff.item_level is None  # Forever's replies give none


def test_odd_stat_rows_are_passed_over_constructed() -> None:
    row = item("HEAD", "Cap", 3)
    row["stats"] = [
        1,
        {"type": "STAMINA", "value": 3},  # a bare string type: no `type` key
        {"type": {"type": "lower case", "name": "x"}, "value": 1},
        {"type": {"type": "AGILITY", "name": "Agility"}, "value": "4"},
        {"type": {"type": "AGILITY", "name": "Agility"}, "value": True},
        {"type": {"type": "STRENGTH", "name": "Strength"}, "value": 2},
    ] + [{"type": {"type": "SPIRIT", "name": "Spirit"}, "value": 1}] * 40
    row["weapon"] = {"dps": {"value": float("nan")}}
    row["inventory_type"] = "HEAD"
    (cap,) = profile(YOU, [row]).equipment
    assert cap.stats[0] == bnet.BnetStat(stat="STRENGTH", name="Strength", value=2)
    assert len(cap.stats) == 32
    assert cap.dps is None and cap.inventory_type is None


def test_a_fetch_saved_before_stats_were_read_gains_them_on_reading_constructed() -> None:
    got, raw = fetched(YOU, [item("HEAD", "Cap", 3, stats={"STAMINA": 3}, armor=20)])
    # As a fetch saved before 2026-12-08 holds it: the items without stats.
    bare = got.model_copy(
        update={
            "equipment": [i.model_copy(update={"stats": [], "armor": None}) for i in got.equipment]
        }
    )
    bnet.save_profile(bare, raw, at=datetime(2026, 12, 1, tzinfo=UTC))
    loaded, kept = bnet.load_profile("forever", "us", YOU)
    assert kept == 1 and loaded is not None
    assert loaded.equipment[0].stats[0].value == 3 and loaded.equipment[0].armor == 20


# ─── a full match ────────────────────────────────────────────────────────────


FULL = ["HEAD", "NECK", "SHOULDER", "CHEST", "WAIST", "LEGS", "FEET", "WRIST", "HANDS"]


def test_a_full_match_by_item_level_lists_the_slots_they_out_gear_you_in_constructed() -> None:
    mine = [item(s, f"My {s}", 100 + n, stats={"STAMINA": 5}, level=30) for n, s in enumerate(FULL)]
    theirs = [
        item(s, f"My {s}", 100 + n, stats={"STAMINA": 5}, level=30) for n, s in enumerate(FULL)
    ]
    theirs[0] = item("HEAD", "Better Helm", 900, stats={"STAMINA": 2}, level=34)
    theirs[3] = item("CHEST", "Worse Vest", 901, stats={"STAMINA": 9}, level=25)
    theirs[6] = item("FEET", "Same Boots", 902, stats={"AGILITY": 3}, level=30)
    diff = geardiff.compare(profile(YOU, mine, equipped=30), profile(THEM, theirs, equipped=31))
    rows = by_slot(diff)
    assert [r.slot for r in diff.slots] == FULL
    # Item level decides when both have one, whatever the stats say.
    assert rows["HEAD"].verdict == "theirs" and rows["HEAD"].item_level_difference == 4
    assert rows["CHEST"].verdict == "yours" and rows["CHEST"].item_level_difference == -5
    # The same item level: the stats decide (more agility, less stamina).
    assert rows["FEET"].verdict == "mixed" and rows["FEET"].item_level_difference == 0
    assert {(g.stat, g.difference) for g in rows["FEET"].stats} == {
        ("STAMINA", -5),
        ("AGILITY", 3),
    }
    for slot in ("NECK", "SHOULDER", "WAIST", "LEGS", "WRIST", "HANDS"):
        assert rows[slot].verdict == "even" and rows[slot].stats == [], slot
    assert diff.outgeared == ["Head"]
    assert diff.counts == {"theirs": 1, "yours": 1, "even": 6, "mixed": 1, "unknown": 0}
    assert (diff.equipped_item_level_yours, diff.equipped_item_level_theirs) == (30, 31)
    assert {(g.stat, g.yours, g.theirs) for g in diff.totals} == {
        ("STAMINA", 45, 41),
        ("AGILITY", 0, 3),
    }
    words = geardiff.slot_words(rows["HEAD"])
    assert words == (
        "Head: you My HEAD, they Better Helm; item level +4 for them; "
        "they have -3 Stamina (they out-gear you)"
    )


def test_a_full_match_on_forever_is_decided_by_stats_armor_and_dps_constructed() -> None:
    mine = [
        item("HEAD", "Cap", 1, stats={"STAMINA": 3}, armor=40),
        item("CHEST", "Vest", 2, stats={"STAMINA": 5}, armor=80),
        item("RANGED", "Bow", 3, inv="RANGEDRIGHT", dps=10.0),
        item("SHIRT", "Shirt", 4, inv="BODY"),
    ]
    theirs = [
        item("HEAD", "Helm", 11, stats={"STAMINA": 3}, armor=45),
        item("CHEST", "Robe", 12, inv="ROBE", stats={"STAMINA": 4}, armor=80),
        item("RANGED", "Gun", 13, inv="RANGEDRIGHT", dps=12.25),
        item("SHIRT", "Other Shirt", 14, inv="BODY"),
    ]
    diff = geardiff.compare(profile(YOU, mine), profile(THEM, theirs))
    rows = by_slot(diff)
    assert rows["HEAD"].verdict == "theirs"
    assert [(g.stat, g.difference) for g in rows["HEAD"].stats] == [("ARMOR", 5)]
    assert rows["CHEST"].verdict == "yours"
    assert rows["RANGED"].verdict == "theirs" and rows["RANGED"].stats[0].stat == "DPS"
    assert rows["RANGED"].stats[0].difference == 2.25
    assert rows["RANGED"].stats[0].name == "Damage per second"
    # Two items with nothing listed: nothing to compare.
    assert rows["SHIRT"].verdict == "unknown"
    for r in diff.slots:
        assert r.item_level_yours is None and r.item_level_theirs is None
    assert diff.outgeared == ["Head", "Ranged"] and diff.stats_listed is True


# ─── missing slots ───────────────────────────────────────────────────────────


def test_a_slot_only_one_side_fills_is_compared_against_nothing_constructed() -> None:
    mine = [
        item("HEAD", "Cap", 1, stats={"STAMINA": 3}),
        item("TABARD", "Tabard", 5),
        item("NECK", "Choker", 6, stats={"SPIRIT": 2}),
    ]
    theirs = [
        item("HEAD", "Cap", 1, stats={"STAMINA": 3}),
        item("WRIST", "Bracer", 7, stats={"STAMINA": 2}),
        item("BACK", "Cloak", 8, inv="CLOAK", armor=12),
        item("FEET", "Sandals", 9),
    ]
    diff = geardiff.compare(profile(YOU, mine), profile(THEM, theirs))
    rows = by_slot(diff)
    # Your slots in your order, then the ones only theirs fills.
    assert [r.slot for r in diff.slots] == [
        "HEAD",
        "TABARD",
        "NECK",
        "WRIST",
        "BACK",
        "FEET",
    ]
    assert rows["HEAD"].verdict == "even"
    assert rows["NECK"].verdict == "yours" and rows["NECK"].theirs == []
    assert rows["WRIST"].verdict == "theirs" and rows["WRIST"].yours == []
    assert rows["BACK"].verdict == "theirs"
    # An item with nothing listed against an empty slot gains nothing.
    assert rows["TABARD"].verdict == "even" and rows["FEET"].verdict == "even"
    assert diff.outgeared == ["Wrist", "Back"]
    assert geardiff.slot_words(rows["BACK"]) == (
        "Back: you nothing, they Cloak; they have +12 Armor (they out-gear you)"
    )


def test_an_empty_slot_against_an_item_level_counts_by_stats_alone_constructed() -> None:
    mine = [item("HEAD", "Cap", 1, level=20)]
    theirs = [item("HEAD", "Cap", 1, level=20), item("NECK", "Charm", 2, level=25)]
    rows = by_slot(geardiff.compare(profile(YOU, mine), profile(THEM, theirs)))
    assert rows["NECK"].item_level_yours is None and rows["NECK"].item_level_theirs == 25
    assert rows["NECK"].item_level_difference is None and rows["NECK"].verdict == "even"


def test_no_gear_on_either_side_compares_nothing_constructed() -> None:
    diff = geardiff.compare(profile(YOU, []), profile(THEM, None))
    assert diff.slots == [] and diff.outgeared == [] and diff.totals == []
    assert diff.stats_listed is False


# ─── a two-hander against a pair ─────────────────────────────────────────────


def test_a_two_hander_against_a_pair_is_one_row_for_both_hands_constructed() -> None:
    mine = [
        item("HEAD", "Cap", 1),
        item(
            "MAIN_HAND",
            "Oak Staff",
            20,
            inv="TWOHWEAPON",
            stats={"INTELLECT": 10, "STAMINA": 7},
            dps=20.5,
            level=30,
        ),
    ]
    theirs = [
        item(
            "MAIN_HAND", "Short Sword", 21, inv="WEAPON", stats={"STAMINA": 4}, dps=12.0, level=28
        ),
        item("OFF_HAND", "Buckler", 22, inv="SHIELD", stats={"STAMINA": 5}, armor=400, level=34),
        item("HEAD", "Cap", 1),
    ]
    diff = geardiff.compare(profile(YOU, mine), profile(THEM, theirs))
    rows = by_slot(diff)
    assert [r.slot for r in diff.slots] == ["HEAD", "HANDS_PAIR"]
    hands = rows["HANDS_PAIR"]
    assert hands.slot_name == "Main Hand and Off Hand"
    assert [i.name for i in hands.yours] == ["Oak Staff"]
    assert [i.name for i in hands.theirs] == ["Short Sword", "Buckler"]
    # The two-hander fills both hands; the pair is the mean of its two.
    assert (hands.item_level_yours, hands.item_level_theirs) == (30, 31)
    assert hands.item_level_difference == 1 and hands.verdict == "theirs"
    assert {(g.stat, g.yours, g.theirs) for g in hands.stats} == {
        ("INTELLECT", 10, 0),
        ("STAMINA", 7, 9),
        ("ARMOR", 0, 400),
    }
    # Each hand's damage per second on its own, never summed, never deciding.
    assert (hands.dps_yours, hands.dps_theirs) == ([20.5], [12.0])
    assert "damage per second by hand: yours 20.5, theirs 12;" in geardiff.slot_words(hands)
    assert diff.outgeared == ["Main Hand and Off Hand"]


def test_a_pair_against_a_two_hander_by_stats_and_a_lone_one_hander_constructed() -> None:
    mine = [item("MAIN_HAND", "Dagger", 30, inv="WEAPON", stats={"AGILITY": 3}, level=20)]
    theirs = [
        item("MAIN_HAND", "Greataxe", 31, inv="TWOHWEAPON", stats={"AGILITY": 5}, level=24),
    ]
    hands = by_slot(geardiff.compare(profile(YOU, mine), profile(THEM, theirs)))["HANDS_PAIR"]
    # An empty off hand counts as nothing: the dagger alone is 20 over two hands.
    assert (hands.item_level_yours, hands.item_level_theirs) == (10, 24)
    assert hands.verdict == "theirs"
    words = geardiff.slot_words(hands)
    assert words.startswith("Main Hand and Off Hand: you Dagger, they Greataxe; item level +14")


def test_two_two_handers_stay_slot_by_slot_constructed() -> None:
    mine = [item("MAIN_HAND", "Staff", 40, inv="TWOHWEAPON", stats={"INTELLECT": 9})]
    theirs = [item("MAIN_HAND", "Polearm", 41, inv="TWOHWEAPON", stats={"STRENGTH": 9})]
    diff = geardiff.compare(profile(YOU, mine), profile(THEM, theirs))
    assert [r.slot for r in diff.slots] == ["MAIN_HAND"]
    assert diff.slots[0].verdict == "mixed" and diff.outgeared == []


def test_a_pair_against_a_pair_stays_slot_by_slot_constructed() -> None:
    mine = [
        item("MAIN_HAND", "Sword", 50, inv="WEAPON", stats={"STAMINA": 2}),
        item("OFF_HAND", "Orb", 51, inv="HOLDABLE", stats={"INTELLECT": 2}),
    ]
    theirs = [
        item("MAIN_HAND", "Sword", 50, inv="WEAPON", stats={"STAMINA": 2}),
        item("OFF_HAND", "Shield", 52, inv="SHIELD", stats={"INTELLECT": 2}, armor=300),
    ]
    rows = by_slot(geardiff.compare(profile(YOU, mine), profile(THEM, theirs)))
    assert list(rows) == ["MAIN_HAND", "OFF_HAND"]
    assert rows["MAIN_HAND"].verdict == "even" and rows["OFF_HAND"].verdict == "theirs"


@pytest.mark.parametrize("hostile", [chr(0x202E) + "Name", "x" * 300])
def test_hostile_names_stay_data_constructed(hostile: str) -> None:
    mine = [item("HEAD", hostile, 1, stats={"STAMINA": 1})]
    theirs = [item("HEAD", "Cap", 2, stats={"STAMINA": 2})]
    rows = by_slot(geardiff.compare(profile(YOU, mine), profile(THEM, theirs)))
    assert rows["HEAD"].yours[0].name == hostile[:200]


def test_a_ranged_weapon_in_the_main_hand_fills_both_hands_constructed() -> None:
    mine = [item("MAIN_HAND", "Longbow", 60, inv="RANGEDRIGHT", stats={"AGILITY": 6}, level=30)]
    theirs = [
        item("MAIN_HAND", "Axe", 61, inv="WEAPON", stats={"AGILITY": 3}, level=30),
        item("OFF_HAND", "Axe", 61, inv="WEAPON", stats={"AGILITY": 3}, level=30),
    ]
    hands = by_slot(geardiff.compare(profile(YOU, mine), profile(THEM, theirs)))["HANDS_PAIR"]
    assert (hands.item_level_yours, hands.item_level_theirs) == (30, 30)
    assert hands.verdict == "even"


def test_dual_wielded_dps_alone_does_not_decide_constructed() -> None:
    mine = [item("MAIN_HAND", "Staff", 70, inv="TWOHWEAPON", dps=30.0)]
    theirs = [
        item("MAIN_HAND", "Sword", 71, inv="WEAPON", dps=20.0),
        item("OFF_HAND", "Dagger", 72, inv="WEAPON", dps=15.0),
    ]
    hands = by_slot(geardiff.compare(profile(YOU, mine), profile(THEM, theirs)))["HANDS_PAIR"]
    assert hands.stats == [] and hands.verdict == "unknown"
    assert (hands.dps_yours, hands.dps_theirs) == ([30.0], [20.0, 15.0])


# ─── rings and trinkets ──────────────────────────────────────────────────────


def test_swapped_rings_are_the_same_rings_constructed() -> None:
    mine = [
        item("FINGER_1", "Band", 6, inv="FINGER", stats={"SPIRIT": 2}),
        item("FINGER_2", "Loop", 7, inv="FINGER", stats={"STAMINA": 2}),
        item("TRINKET_1", "Idol", 8, inv="TRINKET", stats={"STAMINA": 1}),
    ]
    theirs = [
        item("FINGER_1", "Loop", 7, inv="FINGER", stats={"STAMINA": 2}),
        item("FINGER_2", "Band", 6, inv="FINGER", stats={"SPIRIT": 2}),
        item("TRINKET_2", "Idol", 8, inv="TRINKET", stats={"STAMINA": 1}),
    ]
    diff = geardiff.compare(profile(YOU, mine), profile(THEM, theirs))
    assert [(r.slot, r.verdict) for r in diff.slots] == [
        ("FINGER_1", "even"),
        ("FINGER_2", "even"),
        ("TRINKET_1", "even"),
    ]
    assert [(r.yours[0].name, r.theirs[0].name) for r in diff.slots] == [
        ("Band", "Band"),
        ("Loop", "Loop"),
        ("Idol", "Idol"),
    ]
    assert diff.outgeared == []


def test_a_lone_ring_is_paired_with_their_unmatched_one_constructed() -> None:
    mine = [item("FINGER_2", "Band", 6, inv="FINGER", stats={"STAMINA": 2})]
    theirs = [
        item("FINGER_1", "Signet", 9, inv="FINGER", stats={"STAMINA": 4}),
        item("FINGER_2", "Band", 6, inv="FINGER", stats={"STAMINA": 2}),
    ]
    diff = geardiff.compare(profile(YOU, mine), profile(THEM, theirs))
    rows = [
        (r.slot, [i.name for i in r.yours], [i.name for i in r.theirs], r.verdict)
        for r in diff.slots
    ]
    assert rows == [
        ("FINGER_2", ["Band"], ["Band"], "even"),
        ("FINGER_1", [], ["Signet"], "theirs"),
    ]
    assert diff.outgeared == ["Finger 1"]


# ─── what decides, and the words ─────────────────────────────────────────────


def test_a_hidden_stat_is_listed_and_never_decides_constructed() -> None:
    mine = [item("HEAD", "Cap", 1, stats={"STAMINA": 3})]
    hidden = item("HEAD", "Cap", 1, stats={"STAMINA": 3, "FIRE_RESISTANCE": 5})
    hidden["stats"][1]["is_hidden"] = True
    row = by_slot(geardiff.compare(profile(YOU, mine), profile(THEM, [hidden])))["HEAD"]
    assert [(g.stat, g.hidden) for g in row.stats] == [("FIRE_RESISTANCE", True)]
    assert row.verdict == "even"
    assert geardiff.slot_words(row).endswith("they have +5 Fire Resistance (hidden) (even)")


def test_a_trailing_comma_in_a_stat_key_is_not_shown_constructed() -> None:
    mine = [item("TRINKET_1", "Charm", 1)]
    odd = item("TRINKET_1", "Fang", 2, inv="TRINKET")
    odd["stats"] = [{"type": {"type": "BONUS_STAT_ATTACK_POWER_VS_BEAST,"}, "value": 33}]
    row = geardiff.compare(profile(YOU, mine), profile(THEM, [odd])).slots[0]
    assert row.stats[0].stat == "BONUS_STAT_ATTACK_POWER_VS_BEAST,"
    assert geardiff.stat_label(row.stats[0]) == "BONUS_STAT_ATTACK_POWER_VS_BEAST"


def test_the_headline_counts_the_mixed_slots_constructed() -> None:
    mine = [
        item("HEAD", "Cap", 1, stats={"STAMINA": 3}),
        item("FEET", "Boots", 3, stats={"AGILITY": 3}),
    ]
    theirs = [
        item("HEAD", "Hood", 2, stats={"SPIRIT": 3}),
        item("FEET", "Shoes", 4, stats={"STRENGTH": 3}),
    ]
    diff = geardiff.compare(profile(YOU, mine), profile(THEM, theirs))
    assert geardiff.headline(diff) == (
        "They out-gear you in no slot; 2 slots are mixed (each ahead in something)"
    )


def test_a_ring_left_over_takes_the_slot_still_unused_constructed() -> None:
    mine = [item("FINGER_2", "Band", 6, inv="FINGER", stats={"STAMINA": 2})]
    theirs = [
        item("FINGER_1", "Signet", 9, inv="FINGER", stats={"STAMINA": 4}),
        item("FINGER_2", "Loop", 7, inv="FINGER", stats={"STAMINA": 1}),
    ]
    diff = geardiff.compare(profile(YOU, mine), profile(THEM, theirs))
    rows = by_slot(diff)
    assert [(r.slot, r.slot_name) for r in diff.slots] == [
        ("FINGER_2", "Finger 2"),
        ("FINGER_1", "Finger 1"),
    ]
    assert [i.name for i in rows["FINGER_2"].yours] == ["Band"]
    assert [i.name for i in rows["FINGER_2"].theirs] == ["Signet"]
    assert rows["FINGER_1"].yours == [] and [i.name for i in rows["FINGER_1"].theirs] == ["Loop"]


def test_two_rings_of_yours_against_one_of_theirs_constructed() -> None:
    mine = [
        item("FINGER_1", "Signet", 9, inv="FINGER", stats={"STAMINA": 4}),
        item("FINGER_2", "Loop", 7, inv="FINGER", stats={"STAMINA": 1}),
    ]
    theirs = [item("FINGER_2", "Band", 6, inv="FINGER", stats={"STAMINA": 2})]
    diff = geardiff.compare(profile(YOU, mine), profile(THEM, theirs))
    rows = by_slot(diff)
    assert [r.slot for r in diff.slots] == ["FINGER_1", "FINGER_2"]
    assert [i.name for i in rows["FINGER_1"].theirs] == ["Band"]
    assert rows["FINGER_1"].verdict == "yours"
    assert rows["FINGER_2"].theirs == [] and rows["FINGER_2"].verdict == "yours"


def test_a_ranged_weapon_with_an_off_hand_is_not_two_handed_constructed() -> None:
    mine = [
        item("MAIN_HAND", "Crossbow", 62, inv="RANGEDRIGHT", stats={"AGILITY": 2}),
        item("OFF_HAND", "Orb", 63, inv="HOLDABLE", stats={"INTELLECT": 2}),
    ]
    theirs = [
        item("MAIN_HAND", "Sword", 64, inv="WEAPON", stats={"AGILITY": 2}),
        item("OFF_HAND", "Orb", 63, inv="HOLDABLE", stats={"INTELLECT": 2}),
    ]
    rows = by_slot(geardiff.compare(profile(YOU, mine), profile(THEM, theirs)))
    assert list(rows) == ["MAIN_HAND", "OFF_HAND"]
