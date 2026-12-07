"""The fields `char twink --json` gained for the gap panel on the paperdoll
(M25-12): each slot's `verdict`, each candidate's `score_gain` and
`stat_changes` against the worn item, and the worn item's `item_level`.

The CLI cases run `wowlab char twink` on the `macos-70888` capture with the
recorded tables of 1.60.1.70888, through the fixtures of
`test_cli_char_twink.py` (nothing fetched, nothing written in the copy).
Sandgraal wears nothing that is the best for a bracket, so the case of a
worn item that is already the best is `constructed`: the panel is built in
the library from the same recorded tables, with the head slot's first
candidate worn (L8: a boundary case of the verdict).
"""

# ruff: noqa: F811 - `served` and `root` are imported fixtures, requested by name

from __future__ import annotations

import csv
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from test_cli_char_twink import WAGO, Tables, report, root, served, slot  # noqa: F401
from typer.testing import CliRunner

from wowlab_core import cli, gear, twink

BUILD = "1.60.1.70888"


def _changes(c: twink.TwinkCandidate) -> list[tuple[str, int, float]]:
    assert c.stat_changes is not None
    return [(s.name, s.amount, s.worth) for s in c.stat_changes]


def test_a_worn_item_with_a_better_candidate(served: Tables, root: Path) -> None:
    chest = slot(report("--bracket", "29"), 5)
    assert chest.verdict == "better" and chest.gap == 17.6
    assert chest.worn is not None
    # Barbaric Linen Vest: ItemSparse.ItemLevel of item 2578.
    assert (chest.worn.item_id, chest.worn.item_level) == (2578, 14)
    best = chest.candidates[0]
    assert best.item_id == 253967 and best.score == 21.2
    assert best.score_gain == chest.gap == 17.6
    # Each stat the two differ in, the candidate's less the vest's (2
    # stamina, 2 spell power), worth its amount times the affliction weight.
    assert _changes(best) == [
        ("intellect", 7, 2.8),
        ("spirit", 4, 0.6),
        ("stamina", 4, 3.2),
        ("spell_power", -2, -2.0),
        ("shadow_damage", 13, 13.0),
    ]
    assert round(sum(s.worth for s in best.stat_changes or []), 2) == best.score_gain
    # Every candidate is set against the same worn item.
    for c in chest.candidates:
        assert c.score_gain == round(c.score - 3.6, 2)


def test_an_empty_slot_gains_the_whole_candidate(served: Tables, root: Path) -> None:
    head = slot(report("--bracket", "29"), 1)
    assert head.worn is None and head.verdict == "better"
    best = head.candidates[0]
    assert best.score_gain == best.score == head.gap == 23.6
    assert _changes(best) == [("stamina", 12, 9.6), ("shadow_damage", 14, 14.0)]


def test_a_worn_item_not_scored_has_no_gain(served: Tables, root: Path) -> None:
    waist = slot(report("--bracket", "29"), 6)
    assert waist.verdict == "not_scored" and waist.gap is None
    assert waist.worn is not None and waist.worn.item_level is None
    assert waist.candidates
    assert all(c.score_gain is None and c.stat_changes is None for c in waist.candidates)


def test_a_slot_with_no_candidate(served: Tables, root: Path) -> None:
    # No trinket in the 19 list of the recorded tables for a warlock.
    r = report("--bracket", "19")
    for n in (13, 14):
        found = slot(r, n)
        assert found.candidates == [] and found.verdict == "no_candidates"
    # The 29 list has one: the verdict follows the bracket.
    assert slot(report("--bracket", "29"), 13).verdict == "better"


def test_every_slot_has_a_verdict_that_matches_its_gap(served: Tables, root: Path) -> None:
    for bracket in ("19", "29"):
        for s in report("--bracket", bracket).twink.slots:
            if not s.candidates:
                expected = "no_candidates"
            elif s.gap is None:
                expected = "not_scored"
            else:
                expected = "better" if s.gap > 0 else "best"
            assert s.verdict == expected, (bracket, s.slot)


def test_the_new_fields_round_trip_in_the_json(served: Tables, root: Path) -> None:
    result = CliRunner().invoke(
        cli.app, ["char", "twink", "--character", "1/Sandgraal-Rizzen", "--json"]
    )
    assert result.exit_code == 0, result.stdout
    data = json.loads(result.stdout)
    chest = next(s for s in data["twink"]["slots"] if s["slot"] == 5)
    assert chest["verdict"] == "better" and chest["worn"]["item_level"] == 14
    first = chest["candidates"][0]
    assert set(first["stat_changes"][0]) == {"stat", "name", "amount", "worth"}
    assert isinstance(first["score_gain"], float)


# ─── the best in slot, in the library (constructed) ──────────────────────────


def _rows(table: str) -> Iterator[dict[str, str]]:
    whole = WAGO / f"{table}.{BUILD}.csv"
    path = whole if whole.is_file() else WAGO / f"{table}.{BUILD}.subset.csv"
    with path.open(encoding="utf-8", newline="") as handle:
        yield from csv.DictReader(handle)


@pytest.fixture(scope="module")
def tables() -> twink.TwinkTables:
    return twink.load_tables(BUILD, _rows)


def _worn(item_id: int, name: str, slot_number: int) -> gear.GearSlot:
    """A constructed worn item: a plain link to the real item `item_id`."""
    return gear.GearSlot(
        slot=slot_number,
        slot_name=None,
        raw_link=f"|cff1eff00|Hitem:{item_id}::::::::19:::::|h[{name}]|h|r",
        item_id=item_id,
        name=name,
        colour="ff1eff00",
        quality="Uncommon",
        item_level=None,
        item_level_api=None,
        enchant_id=None,
        gem_ids=[],
        suffix_id=None,
        spec_id=None,
        bonus_ids=[],
        upgrade=gear.GearUpgrade(mask=None, modifiers=[]),
        crafter_removed=False,
    )


def _panel(tables: twink.TwinkTables, filled: list[gear.GearSlot]) -> twink.TwinkPanel:
    return twink.build_panel(
        tables,
        twink.shipped_config(),
        filled=filled,
        slot_names=gear.shipped_slot_table().slots,
        class_file="WARLOCK",
        class_id=9,
        race_id=5,
        level=13,
        bracket=19,
        weights_name="affliction",
        weights_source="default",
        version=BUILD,
    )


def test_a_worn_item_that_is_the_best_constructed(tables: twink.TwinkTables) -> None:
    empty = _panel(tables, [])
    [head] = [s for s in empty.slots if s.slot == 1]
    top = head.candidates[0]
    worn = _panel(tables, [_worn(top.item_id, top.name, 1)])
    [head] = [s for s in worn.slots if s.slot == 1]
    assert head.worn is not None and head.worn.score == top.score
    assert head.worn.item_level == top.item_level
    assert head.gap == 0 and head.verdict == "best"
    assert head.gap_words == "the worn item is as good as the best candidate, or better"
    first = head.candidates[0]
    assert first.worn is True and first.score_gain == 0 and first.stat_changes == []
    # The others are worse than what is worn: their gains are below 0.
    assert all((c.score_gain or 0) < 0 for c in head.candidates[1:] if c.score < top.score)
