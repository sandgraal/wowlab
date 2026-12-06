# Probe from review of m25/27-talents-model; reproduces a group gate compared with the whole plan's spend, not the group's
"""The recorded node groups (``TraitNodeGroupXTraitNode`` at 1.60.1.70888, the
recording `talentlink` reads; every node id of tree 1116 at 1.60.1.70058 is in
it) show what a ``TraitCond`` on a group counts. On tree 1116 the six gated
groups of one subtree are nested tiers from the top row down (3, 6, 10, 13,
15, 17 nodes, asking 5, 10, 15, 20, 25, 30 points). The smallest, asking 5,
is the top row and holds node 105924, which the ``macos-70058`` capture
bought to rank 4 with 4 points spent: the client let that node be bought
without the group's 5 points, so the group is where the points are counted,
not what the gate holds back. ``talents._gates`` compares every group gate
with the points the whole plan spends, across all three subtrees, so 30
points in one subtree meet every gate of the other two.

Real tables, a labelled constructed plan.
"""

from __future__ import annotations

import csv
import shutil
from pathlib import Path
from typing import BinaryIO

import pytest

from wowlab_core import labaddon, talents
from wowlab_core.db2lake import Lake
from wowlab_core.gamedata import GameData
from wowlab_core.talents import Plan, PlanNode, TalentData, check

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
WAGO = FIXTURES / "wago"
BUILD = "1.60.1.70058"
GROUPS = WAGO / "TraitNodeGroupXTraitNode.1.60.1.70888.csv"
CAPTURE = (
    FIXTURES
    / "macos-70058/forever/WTF/Account/90000001#6/1/Labchard-Labrealmg/SavedVariables/WowLab.lua"
)
TREE = 1116
SUBTREE_A = 11629  # asks 30 points
SUBTREE_A_TIER5 = 12805  # asks 25 points; SUBTREE_A minus this is the bottom tier
TOP_ROW_A = 12809  # asks 5 points
SUBTREE_B = 11636


class _Recordings:
    name = "fixtures"

    def fetch_builds(self, dest: BinaryIO) -> str:
        raise AssertionError("not needed")

    def fetch_table(self, table: str, build: str, dest: BinaryIO) -> str:
        suffix = ".subset.csv" if table == talents.NAME_TABLE else ".csv"
        with (WAGO / f"{table}.{build}{suffix}").open("rb") as handle:
            shutil.copyfileobj(handle, dest)
        return f"fixture:{table}.{build}{suffix}"


@pytest.fixture(scope="module")
def data(tmp_path_factory: pytest.TempPathFactory) -> TalentData:
    root = tmp_path_factory.mktemp("m25_27_probe")
    gamedata = GameData(_Recordings(), cache_dir=root / "cache")
    with Lake(BUILD, gamedata=gamedata, lake_dir=root / "lake") as lake:
        return talents.load(lake)


def _members() -> dict[int, set[int]]:
    out: dict[int, set[int]] = {}
    with GROUPS.open(newline="") as handle:
        for row in csv.DictReader(handle):
            out.setdefault(int(row["TraitNodeGroupID"]), set()).add(int(row["TraitNodeID"]))
    return out


def test_positive_control_the_capture_bought_a_top_row_node_under_its_5_point_gate(
    data: TalentData,
) -> None:
    members = _members()
    tree = data.tree(TREE)
    assert tree is not None
    gate = next(g for g in tree.gates if g.node_group_id == TOP_ROW_A)
    assert gate.spent_required == 5
    char = labaddon.read_char(CAPTURE)
    assert char.talents is not None and isinstance(char.talents.class_, labaddon.ClassTalents)
    config = char.talents.class_.config
    assert isinstance(config, labaddon.TraitConfig)
    (recorded,) = config.trees
    bought = [n for n in recorded.nodes if (n.active_rank or 0) > 0]
    assert [(n.id, n.active_rank) for n in bought] == [(105924, 4)]
    assert 105924 in members[TOP_ROW_A]
    for small, big in [(12809, 12808), (12808, 12807), (12807, 12806), (12806, 12805)]:
        assert members[small] <= members[big]
    assert members[SUBTREE_A_TIER5] <= members[SUBTREE_A]
    assert not members[SUBTREE_A] & members[SUBTREE_B]


def test_constructed_points_in_one_subtree_do_not_meet_another_subtrees_gate(
    data: TalentData,
) -> None:
    members = _members()
    tree = data.tree(TREE)
    assert tree is not None
    nodes: list[PlanNode] = []
    total = 0
    for node_id in sorted(members[SUBTREE_B]):
        if total >= 30:
            break
        node = tree.node(node_id)
        assert node is not None and node.entries
        nodes.append(PlanNode(node=node_id, rank=node.entries[0].max_ranks))
        total += node.entries[0].max_ranks
    bottom_a = min(members[SUBTREE_A] - members[SUBTREE_A_TIER5])
    nodes.append(PlanNode(node=bottom_a, rank=1))
    plan = Plan(name="constructed", tree=TREE, build=BUILD, nodes=tuple(nodes))
    result = check(plan, data)
    gated = [n for n in result.notes if n.kind == "gate_unmet"]
    assert gated, (
        f"node {bottom_a} sits in subtree A's bottom tier with 0 points spent in subtree A, "
        f"yet the {result.spent} points spent in subtree B meet every gate"
    )
