"""The talent model and its check (M12-05, carried as M25-27).

Graded on the recorded tables of build 1.60.1.70058 (`fixtures/wago/Trait*`,
including `TraitNodeGroupXTraitNode`, and the `SpellName` subset, served through `GameData.table` into a cache and
a lake under `tmp_path`) and on the `macos-70058` lab-addon capture, whose
class config is tree 1116. Cases labelled `constructed` are plans made by
hand against those real tables, one per refusal and per note; the one gate
the recorded tables cannot show (a `RequiredLevel`, 0 on every row) is a
constructed copy of a real tree with one gate changed, and is labelled so.
Nothing touches the network, the real user data directory or an install.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import BinaryIO

import pytest
from pydantic import ValidationError

from wowlab_core import labaddon, talents
from wowlab_core.db2lake import Lake
from wowlab_core.gamedata import GameData
from wowlab_core.talents import Plan, PlanNode, TalentData, check, plan_from_config

FIXTURES = Path(__file__).resolve().parent / "fixtures"
WAGO = FIXTURES / "wago"
BUILD = "1.60.1.70058"
CAPTURE = (
    FIXTURES
    / "macos-70058/forever/WTF/Account/90000001#6/1/Labchard-Labrealmg/SavedVariables/WowLab.lua"
)
CLASS_TREE = 1116


class _Recordings:
    """Serves the recordings; `SpellName` is the committed ID-filtered subset."""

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
    root = tmp_path_factory.mktemp("talents")
    gamedata = GameData(_Recordings(), cache_dir=root / "cache")
    with Lake(BUILD, gamedata=gamedata, lake_dir=root / "lake") as lake:
        return talents.load(lake)


@pytest.fixture(scope="module")
def record() -> labaddon.TraitTree:
    char = labaddon.read_char(CAPTURE)
    assert char.talents is not None
    section = char.talents.class_
    assert isinstance(section, labaddon.ClassTalents)
    config = section.config
    assert isinstance(config, labaddon.TraitConfig)
    (tree,) = config.trees
    return tree


def _plan(tree: int, *nodes: PlanNode, **more: object) -> Plan:
    return Plan.model_validate(
        {"name": "constructed", "tree": tree, "build": BUILD, "nodes": nodes, **more}
    )


def _kinds(result: talents.CheckResult) -> tuple[list[str], list[str]]:
    return [r.kind for r in result.refusals], [n.kind for n in result.notes]


# ─── the recorded tables ─────────────────────────────────────────────────────


def test_every_tree_loads_with_the_tables_counts(data: TalentData) -> None:
    assert data.build == BUILD
    assert len(data.trees) == 17
    assert sum(len(t.nodes) for t in data.trees) == 558
    assert sum(len(t.edges) for t in data.trees) == 96
    assert len(data.entries) == 655
    assert sum(len(t.gates) for t in data.trees) == 172
    assert sum(len(t.groups) for t in data.trees) == 347
    class_tree = data.tree(CLASS_TREE)
    assert class_tree is not None and len(class_tree.groups) == 36
    assert data.problems == ()


def test_trees_carry_their_system_and_pool(data: TalentData) -> None:
    systems = {t.id: t.system_id for t in data.trees}
    assert sorted(i for i, s in systems.items() if s == 45) == [1118, 1187, 1188, 1189]
    assert sorted(i for i, s in systems.items() if s == 0) == [1058, 1081, 1082, 1089]
    tree = data.tree(CLASS_TREE)
    assert tree is not None
    assert [(c.id, c.sourced_max) for c in tree.currencies] == [(3820, 51)]
    tree_1188 = data.tree(1188)
    assert tree_1188 is not None
    assert [(c.id, c.sourced_max) for c in tree_1188.currencies] == [(4225, 16)]
    for no_pool in (1066, 1081, 1083, 1118):
        unpooled = data.tree(no_pool)
        assert unpooled is not None and unpooled.currencies == ()


def test_choice_node_entries_follow_index(data: TalentData) -> None:
    tree = data.tree(1188)
    assert tree is not None
    node = tree.node(110298)
    assert node is not None and len(node.entries) == 5


def test_names_come_from_spellname_and_the_label_uses_the_top_row(data: TalentData) -> None:
    tree = data.tree(CLASS_TREE)
    assert tree is not None
    named = [n for n in tree.nodes if n.name]
    assert named, "the SpellName subset names the warlock tree's entries"
    label = tree.label()
    assert label.startswith("tree 1116, system 10: ")
    assert all((n.name or f"node {n.id}") in label for n in tree.top_nodes())


def test_without_names_entries_are_unnamed(tmp_path: Path) -> None:
    gamedata = GameData(_Recordings(), cache_dir=tmp_path / "cache")
    with Lake(BUILD, gamedata=gamedata, lake_dir=tmp_path / "lake") as lake:
        loaded = talents.load(lake, names=False)
        assert talents.NAME_TABLE not in {t.name for t in lake.tables()}
    # Only TraitDefinition's own OverrideName_lang remains (set on one row).
    assert len([e for e in loaded.entries if e.name is not None]) <= 1


# ─── the capture joins ───────────────────────────────────────────────────────


def test_captured_class_config_joins_the_tables(
    data: TalentData, record: labaddon.TraitTree
) -> None:
    assert record.id == CLASS_TREE
    tree = data.tree(CLASS_TREE)
    assert tree is not None
    recorded = [n.id for n in record.nodes]
    assert len(recorded) == 52
    assert set(recorded) == {n.id for n in tree.nodes}
    for recorded_node in record.nodes:
        node = tree.node(recorded_node.id)
        assert node is not None
        entry = node.entry(recorded_node.active_entry or 0) or node.entries[0]
        assert (recorded_node.active_rank or 0) <= entry.max_ranks


def test_check_of_the_captured_plan_has_no_refusal(
    data: TalentData, record: labaddon.TraitTree
) -> None:
    plan = plan_from_config(record, name="captured", build=BUILD)
    assert plan.imported and plan.points_held == 4
    result = check(plan, data)
    assert result.ok, result.refusals
    assert result.spent == 4
    # Node 105924 is in the top row, which no gate locks: no note either.
    assert result.notes == ()


# ─── refusals, one constructed plan each ─────────────────────────────────────


def test_constructed_unknown_tree_is_refused(data: TalentData) -> None:
    result = check(_plan(999_999), data)
    assert _kinds(result) == (["unknown_tree"], [])
    assert "unknown to build 1.60.1.70058 (possibly a hotfix)" in result.refusals[0].message


def test_constructed_unknown_node_is_refused(data: TalentData) -> None:
    result = check(_plan(CLASS_TREE, PlanNode(node=999_999, rank=1)), data)
    assert _kinds(result)[0] == ["unknown_node"]


def test_constructed_node_of_another_tree_is_refused(data: TalentData) -> None:
    result = check(_plan(CLASS_TREE, PlanNode(node=104806, rank=0)), data)
    assert _kinds(result)[0] == ["unknown_node"]
    assert "tree 1083" in result.refusals[0].message


def test_constructed_unknown_entry_is_refused(data: TalentData) -> None:
    result = check(_plan(CLASS_TREE, PlanNode(node=105924, rank=1, entry=999_999)), data)
    assert _kinds(result)[0] == ["unknown_entry"]


def test_constructed_entry_not_on_node_is_refused(data: TalentData) -> None:
    result = check(_plan(CLASS_TREE, PlanNode(node=105924, rank=1, entry=130604)), data)
    assert _kinds(result)[0] == ["entry_not_on_node"]


def test_constructed_rank_above_max_ranks_is_refused(data: TalentData) -> None:
    result = check(_plan(CLASS_TREE, PlanNode(node=105924, rank=6)), data)
    refusals, _ = _kinds(result)
    assert refusals == ["rank_above_max"]
    assert result.refusals[0].entry == 130654
    assert "MaxRanks is 5" in result.refusals[0].message


def test_constructed_rank_on_a_node_without_entry_is_refused(data: TalentData) -> None:
    result = check(_plan(1083, PlanNode(node=104806, rank=1)), data)
    assert _kinds(result)[0] == ["rank_above_max"]


def test_constructed_more_than_sourced_max_is_refused(data: TalentData) -> None:
    tree = data.tree(CLASS_TREE)
    assert tree is not None
    full = [PlanNode(node=n.id, rank=n.entries[0].max_ranks) for n in tree.nodes]
    assert sum(p.rank for p in full) > 51
    result = check(_plan(CLASS_TREE, *full), data)
    assert _kinds(result)[0] == ["over_currency_cap"]
    assert "51" in result.refusals[0].message


# ─── notes, one constructed plan each ────────────────────────────────────────


def test_constructed_imported_unknown_ids_are_noted_not_refused(data: TalentData) -> None:
    plan = _plan(
        CLASS_TREE,
        PlanNode(node=999_999, rank=1),
        PlanNode(node=105924, rank=1, entry=999_998),
        imported=True,
    )
    result = check(plan, data)
    assert result.ok
    unknown = [n for n in result.notes if n.kind == "unknown_to_build"]
    assert len(unknown) == 2
    assert all("unknown to build 1.60.1.70058 (possibly a hotfix)" in n.message for n in unknown)
    assert check(_plan(999_999, imported=True), data).ok
    other = check(plan.model_copy(update={"build": "1.60.1.70009"}), data)
    worded = [n.message for n in other.notes if n.kind == "unknown_to_build"]
    assert len(worded) == 2
    assert all("the plan was made against build 1.60.1.70009" in m for m in worded)
    assert not any("hotfix" in m for m in worded)


def test_constructed_no_purchased_neighbour_is_noted(data: TalentData) -> None:
    result = check(_plan(CLASS_TREE, PlanNode(node=105909, rank=1)), data)
    assert result.ok
    edge = [n for n in result.notes if n.kind == "no_purchased_neighbour"]
    assert len(edge) == 1 and "105912" in edge[0].message
    assert "TraitEdge.Type" in edge[0].unverified
    bought = check(
        _plan(CLASS_TREE, PlanNode(node=105912, rank=1), PlanNode(node=105909, rank=1)), data
    )
    assert "no_purchased_neighbour" not in _kinds(bought)[1]


def test_constructed_required_neighbour_is_noted(data: TalentData) -> None:
    result = check(_plan(1089, PlanNode(node=104928, rank=1)), data)
    edge = [n for n in result.notes if n.kind == "no_purchased_neighbour"]
    assert len(edge) == 1 and "required neighbour 104927" in edge[0].message


def test_constructed_prerequisite_below_max_ranks_is_noted(data: TalentData) -> None:
    tree = data.tree(CLASS_TREE)
    assert tree is not None
    edge = next(
        e
        for e in tree.edges
        if e.type == talents.EDGE_SUFFICIENT
        and (left := tree.node(e.left)) is not None
        and left.entries[0].max_ranks > 1
    )
    short = check(
        _plan(CLASS_TREE, PlanNode(node=edge.left, rank=1), PlanNode(node=edge.right, rank=1)), data
    )
    notes = [n for n in short.notes if n.kind == "neighbour_not_full_rank"]
    assert len(notes) == 1 and notes[0].node == edge.right
    assert "may need to be fully ranked" in notes[0].message
    assert "LeftTraitNodeID (the upper row) is the prerequisite" in notes[0].unverified
    left = tree.node(edge.left)
    assert left is not None
    full = PlanNode(node=edge.left, rank=left.entries[0].max_ranks)
    ranked = check(_plan(CLASS_TREE, full, PlanNode(node=edge.right, rank=1)), data)
    assert "neighbour_not_full_rank" not in _kinds(ranked)[1]


def _gate(data: TalentData, tree_id: int, gate_id: int) -> tuple[talents.Gate, talents.GateScope]:
    tree = data.tree(tree_id)
    assert tree is not None
    gate = next(g for g in tree.gates if g.id == gate_id)
    scope = talents.gate_scope(tree, gate)
    assert scope is not None
    return gate, scope


def test_gate_scopes_on_the_recorded_groups(data: TalentData) -> None:
    """Tree 1116's subtree of node 105924: the 5-point gate (43502) counts the
    top row (group 12809, 3 nodes, holding 105924) and locks the next row;
    the 30-point gate (43497) counts the whole subtree and locks its last."""
    tree = data.tree(CLASS_TREE)
    assert tree is not None
    _, top = _gate(data, CLASS_TREE, 43502)
    assert 105924 in top.counted and len(top.counted) == 3
    assert not top.counted & top.locked
    top_y = {n.pos_y for n in tree.nodes if n.id in top.counted}
    locked_y = {n.pos_y for n in tree.nodes if n.id in top.locked}
    assert max(top_y) < min(locked_y)
    _, whole = _gate(data, CLASS_TREE, 43497)
    assert len(whole.counted) == 17 and whole.locked <= whole.counted
    assert max(n.pos_y for n in tree.nodes if n.id in whole.counted) in {
        n.pos_y for n in tree.nodes if n.id in whole.locked
    }


def test_constructed_unmet_gate_on_a_node_is_noted(data: TalentData) -> None:
    gate, scope = _gate(data, 1111, 50984)
    assert scope.locked == {105709} and gate.node_group_id == 11576
    result = check(_plan(1111, PlanNode(node=105709, rank=1)), data)
    # Its row's gate (TraitCond 43441, 20 points) is unmet too.
    gates = [n for n in result.notes if n.kind == "gate_unmet" and "TraitCond 50984" in n.message]
    assert len(gates) == 1 and gates[0].node == 105709
    assert "node group 11576" in gates[0].message


def test_constructed_points_in_another_subtree_do_not_meet_a_gate(data: TalentData) -> None:
    """The domain reviewer's case: 5 points in another subtree's top row and
    1 in the next row of 105924's subtree: gate 43502 (group 12809) is unmet."""
    tree = data.tree(CLASS_TREE)
    assert tree is not None
    _, scope = _gate(data, CLASS_TREE, 43502)
    _, other_top = _gate(data, CLASS_TREE, 43508)  # the 5-point gate of another subtree
    assert not other_top.counted & scope.counted
    spent: list[PlanNode] = []
    total = 0
    for node_id in sorted(other_top.counted):
        node = tree.node(node_id)
        assert node is not None
        rank = min(node.entries[0].max_ranks, 5 - total)
        if rank > 0:
            spent.append(PlanNode(node=node_id, rank=rank))
            total += rank
    assert total == 5
    behind = min(scope.locked)
    result = check(_plan(CLASS_TREE, *spent, PlanNode(node=behind, rank=1)), data)
    unmet = [n for n in result.notes if n.kind == "gate_unmet"]
    assert [n.message.split("TraitCond ")[1].split(",")[0] for n in unmet] == ["43502"]
    assert "node group 12809" in unmet[0].message
    assert "counted" in unmet[0].unverified and "classic tree" in unmet[0].unverified
    # The same plan with its 5 points in 105924's own top row meets the gate.
    own: list[PlanNode] = []
    total = 0
    for node_id in sorted(scope.counted):
        node = tree.node(node_id)
        assert node is not None
        rank = min(node.entries[0].max_ranks, 5 - total)
        if rank > 0:
            own.append(PlanNode(node=node_id, rank=rank))
            total += rank
    assert total == 5
    met = check(_plan(CLASS_TREE, *own, PlanNode(node=behind, rank=1)), data)
    assert "gate_unmet" not in _kinds(met)[1]


def test_stray_nodes_are_set_aside_from_the_rows(data: TalentData) -> None:
    """Hunter 1091 and priest 1114 each hold one node far below the grid
    (105003 at PosY 39300, 105865 at 21300); the 30-point gate of the
    hunter's tree still locks the real last row (Sniper Shot, 104997)."""
    strays = {t.id: talents.stray_nodes(t) for t in data.trees}
    assert {k: set(v) for k, v in strays.items() if v} == {1091: {105003}, 1114: {105865}}
    _, scope = _gate(data, 1091, 42821)
    assert scope.locked == {104997}


def test_constructed_sniper_shot_with_one_point_in_its_tree_is_noted(data: TalentData) -> None:
    gate, scope = _gate(data, 1091, 42821)
    assert gate.spent_required == 30
    tree = data.tree(1091)
    assert tree is not None
    one = min(n for n in scope.counted - scope.locked if (node := tree.node(n)) and node.entries)
    result = check(_plan(1091, PlanNode(node=one, rank=1), PlanNode(node=104997, rank=1)), data)
    unmet = [n for n in result.notes if n.kind == "gate_unmet" and "TraitCond 42821" in n.message]
    assert len(unmet) == 1 and unmet[0].node == 104997


def test_constructed_a_ranked_stray_node_is_unread(data: TalentData) -> None:
    result = check(_plan(1091, PlanNode(node=105003, rank=1)), data)
    unread = [n for n in result.notes if n.kind == "gate_unread"]
    assert len(unread) == 1 and unread[0].node == 105003 and "39300" in unread[0].message
    assert "gate_unmet" not in _kinds(result)[1]


def test_constructed_legacy_gates_with_one_locked_set_are_unread(data: TalentData) -> None:
    """Tree 1187 (system 45): the 5- and 10-point gates name one group and
    resolve to the same locked nodes, so neither is judged."""
    _, five = _gate(data, 1187, 49252)
    _, ten = _gate(data, 1187, 49251)
    assert five.locked == ten.locked
    locked = min(five.locked)
    result = check(_plan(1187, PlanNode(node=locked, rank=1)), data)
    kinds = _kinds(result)[1]
    assert kinds.count("gate_unread") == 2 and "gate_unmet" not in kinds


def test_constructed_an_upward_edge_is_unread(data: TalentData) -> None:
    """Edge 124700 runs from node 104961 (PosY 5730) up to 104964 (4530)."""
    tree = data.tree(1091)
    assert tree is not None
    edge = next(e for e in tree.edges if e.id == 124700)
    assert (edge.left, edge.right) == (104961, 104964)
    result = check(_plan(1091, PlanNode(node=104964, rank=1)), data)
    unread = [n for n in result.notes if n.kind == "edge_unread"]
    assert len(unread) == 1 and "TraitEdge 124700" in unread[0].message
    assert not any("104961" in n.message for n in result.notes if n.kind != "edge_unread")


def test_constructed_condtype_not_read_is_its_own_kind(data: TalentData) -> None:
    """Constructed table: gate 43502 with CondType 1 (0 on every recorded row)."""
    tree = data.tree(CLASS_TREE)
    assert tree is not None
    gate, _ = _gate(data, CLASS_TREE, 43502)
    changed = tree.model_copy(update={"gates": (gate.model_copy(update={"cond_type": 1}),)})
    tables = data.model_copy(update={"trees": (changed,)})
    result = check(_plan(CLASS_TREE, PlanNode(node=105924, rank=1)), tables)
    assert _kinds(result)[1] == ["gate_unread"]
    assert "CondType 1" in result.notes[0].unverified


def test_constructed_required_level_is_noted(data: TalentData) -> None:
    """Constructed table: gate 43502 with RequiredLevel 20 and no points asked
    (RequiredLevel is 0 on every recorded row)."""
    tree = data.tree(CLASS_TREE)
    assert tree is not None
    real, scope = _gate(data, CLASS_TREE, 43502)
    gate = real.model_copy(update={"required_level": 20, "spent_required": 0})
    changed = tree.model_copy(update={"gates": (gate,)})
    tables = data.model_copy(update={"trees": (changed,)})
    plan = _plan(CLASS_TREE, PlanNode(node=min(scope.locked), rank=1), level=13)
    notes = [n for n in check(plan, tables).notes if n.kind == "required_level"]
    assert len(notes) == 1 and "level 20" in notes[0].message and "level 13" in notes[0].message
    unknown = check(plan.model_copy(update={"level": None}), tables)
    assert [n.kind for n in unknown.notes] == ["required_level"]
    assert not check(plan.model_copy(update={"level": 25}), tables).notes


def test_constructed_more_than_held_is_noted(data: TalentData) -> None:
    result = check(_plan(CLASS_TREE, PlanNode(node=105924, rank=4), points_held=2), data)
    assert result.ok
    held = [n for n in result.notes if n.kind == "over_points_held"]
    assert len(held) == 1 and "TraitCost" in held[0].unverified


def test_constructed_choice_without_entry_is_noted(data: TalentData) -> None:
    result = check(_plan(1188, PlanNode(node=110298, rank=1)), data)
    assert result.ok
    assert "choice_without_entry" in _kinds(result)[1]


def test_constructed_tree_without_pool_is_noted(data: TalentData) -> None:
    tree = data.tree(1083)
    assert tree is not None
    node = next(n for n in tree.nodes if n.entries)
    result = check(_plan(1083, PlanNode(node=node.id, rank=1)), data)
    assert "no_currency_cap" in _kinds(result)[1]


def test_constructed_plan_of_another_build_is_noted(data: TalentData) -> None:
    plan = _plan(CLASS_TREE).model_copy(update={"build": "1.60.1.70009"})
    result = check(plan, data)
    assert result.ok and _kinds(result)[1] == ["build_differs"]
    assert result.build == BUILD


# ─── the models ──────────────────────────────────────────────────────────────


def test_constructed_plan_validation() -> None:
    with pytest.raises(ValidationError):
        _plan(CLASS_TREE, PlanNode(node=1, rank=1), PlanNode(node=1, rank=2))
    with pytest.raises(ValidationError):
        PlanNode(node=1, rank=-1)
    with pytest.raises(ValidationError):
        Plan(name="", tree=1, build=BUILD, nodes=())


def test_models_round_trip_as_json(data: TalentData, record: labaddon.TraitTree) -> None:
    assert TalentData.model_validate_json(data.model_dump_json()) == data
    plan = plan_from_config(record, name="captured", build=BUILD)
    assert Plan.model_validate_json(plan.model_dump_json()) == plan
    result = check(plan, data)
    assert talents.CheckResult.model_validate_json(result.model_dump_json()) == result
