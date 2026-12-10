# Probe from review of m25/33-deep-diff; reproduces a slot judged "even" for one item id at other levels or stats, and two two-handers against a pair taking the higher level
"""Constructed replies (hostile/boundary case, labelled), as test_geardiff.py's.

The ticket (BACKLOG M25-33, PR body): "A slot is decided by item level when
both items have one". The same item id at two item levels (an upgraded copy,
other bonus ids) is decided "even" before the item levels are looked at.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_geardiff as g
from test_bnet import no_network, user_data  # noqa: F401  (autouse)

from wowlab_core import geardiff


def test_same_item_id_higher_item_level_is_theirs_constructed() -> None:
    mine = [g.item("HEAD", "Crown", 1, level=600, stats={"STAMINA": 100})]
    theirs = [g.item("HEAD", "Crown", 1, level=626, stats={"STAMINA": 140})]
    row = g.by_slot(geardiff.compare(g.profile(g.YOU, mine), g.profile(g.THEM, theirs)))["HEAD"]
    assert row.item_level_difference == 26
    assert row.verdict == "theirs"


def test_positive_control_other_item_id_higher_level_is_theirs_constructed() -> None:
    mine = [g.item("HEAD", "Crown", 1, level=600)]
    theirs = [g.item("HEAD", "Helm", 2, level=626)]
    row = g.by_slot(geardiff.compare(g.profile(g.YOU, mine), g.profile(g.THEM, theirs)))["HEAD"]
    assert row.verdict == "theirs"


def test_same_item_id_more_stats_no_item_level_is_theirs_constructed() -> None:
    # A random-suffix copy ("of the Bear"): one item id, other stats, no level.
    mine = [g.item("WAIST", "Belt", 3, stats={"STAMINA": 3})]
    theirs = [g.item("WAIST", "Belt", 3, stats={"STAMINA": 3, "STRENGTH": 4})]
    row = g.by_slot(geardiff.compare(g.profile(g.YOU, mine), g.profile(g.THEM, theirs)))["WAIST"]
    assert [s.stat for s in row.stats] == ["STRENGTH"]
    assert row.verdict == "theirs"


def test_two_two_handers_against_a_pair_average_both_hands_constructed() -> None:
    # Two two-handers worn together (one per hand) against a pair: the hands'
    # item level is the average of the two, not the higher one.
    mine = [
        g.item("MAIN_HAND", "Greataxe", 10, inv="TWOHWEAPON", level=400),
        g.item("OFF_HAND", "Maul", 11, inv="TWOHWEAPON", level=380),
    ]
    theirs = [
        g.item("MAIN_HAND", "Sword", 12, inv="WEAPON", level=395),
        g.item("OFF_HAND", "Dagger", 13, inv="WEAPON", level=395),
    ]
    row = g.by_slot(geardiff.compare(g.profile(g.YOU, mine), g.profile(g.THEM, theirs)))[
        "HANDS_PAIR"
    ]
    assert row.item_level_yours == 390
    assert row.verdict == "theirs"
