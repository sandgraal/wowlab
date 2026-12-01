"""talents: the class talent trees of one build, plans, and the check (M12-05, M25-27).

Spec: docs/LAB_PLAN.md §14.3 and its amendment of 2026-12-01. A plan is data:
nothing here reaches the game, and the client keeps talents on the server, so
the player applies a plan in the game.

**The tables.** Everything is read through ``db2lake.Lake.rows`` from one
build's lake (ADR-0028), which loads a table from ``gamedata``'s cache on
demand: ``TraitTree`` (trees and their system), ``TraitNode`` (each node's
tree, ``PosX``/``PosY``, ``Type``, ``Flags``), ``TraitNodeXTraitNodeEntry``
(which entries a node offers, ordered by ``_Index``), ``TraitNodeEntry``
(``TraitDefinitionID``, ``MaxRanks``, ``NodeEntryType``), ``TraitDefinition``
(``SpellID``, ``OverrideName_lang``), ``TraitEdge`` (``LeftTraitNodeID`` →
``RightTraitNodeID``, ``Type``), ``TraitCond`` (the gates), ``TraitCurrency``
(``SourcedMax``), ``TraitTreeXTraitCurrency`` (a tree's point pools) and
``TraitNodeGroupXTraitNode`` (the nodes of each node group); and, for names
only, ``SpellName``. What a join does not close (an entry a node names that
``TraitNodeEntry`` lacks, a node of a tree ``TraitTree`` lacks, an edge
between unknown nodes) is kept in ``TalentData.problems``, never dropped
silently.

**The check follows the ``looks`` principle (§13.2).** It *refuses* only what
the tables decide: a tree, node or entry the build does not have, a node of
another tree, an entry that is not on its node, a rank above the entry's
``MaxRanks`` (a node with no entry has none), and more points spent than the
tree currency's ``SourcedMax``. It *notes* the rest, each note saying what
stays unverified: a ranked node with no purchased neighbour along an edge or
a prerequisite below its ``MaxRanks``, an unmet ``TraitCond`` gate (or one
it cannot read), a ``RequiredLevel``, more points than the character held at
its last save, a choice node ranked without a chosen entry, a tree without a
point pool, and a plan made against another build. A plan imported from a
character's record (``Plan.imported``) whose ids the build lacks is not
refused: each such id is "unknown to build V (possibly a hotfix)", or, for a
plan made against another build, says so.

**Gates.** Forever's class tree is three classic trees in one ``C_Traits``
tree. A ``TraitCond`` names the node group whose points it *counts* (the
``macos-70058`` capture bought node 105924, in the 5-point gate's group
12809, with 4 points spent), and the nested groups of each classic tree are
its tiers from the top row down. Which nodes a gate locks is not in the
tables: ``gate_scope`` takes the row below the counted group in the same
classic tree (the tree's largest group holding it), or the node a gate names.
Nodes placed off the row spacing (``stray_nodes``) are left out of the rows
and get a ``gate_unread`` note when ranked; gates of one tree that resolve to
the same locked nodes with different thresholds (the system-45 trees) are
``gate_unread``, not judged; an edge whose left node sits below its right is
``edge_unread``, not read as a prerequisite.

**What stays [verify]** (community documentation or inference, not the
tables): one point per rank (``TraitCost`` is not read; the capture spent 4
on one node at rank 4), the meaning of ``TraitEdge.Type`` (2 "sufficient", 3
"required", 0 visual only), that ``LeftTraitNodeID`` (the upper row) is the
prerequisite and whether it must be fully ranked, ``TraitCond.CondType`` 0 as
"available when", which side of a gate its group is, that points are counted
per classic tree, the locked row, and ``active_rank`` as the committed rank.

**Which class a tree is** is not in the tables (§14.3 amendment of
2026-12-01): a tree is labelled by its id, its trait system and the names of
its top row (``TalentTree.label``).

Nothing here names a flavor, a product or a build (L6): the build is the
lake's.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from itertools import pairwise
from typing import Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from wowlab_core import labaddon
from wowlab_core.db2lake import Cell, Lake
from wowlab_core.talentlink import ROW_TOLERANCE

__all__ = [
    "EDGE_REQUIRED",
    "EDGE_SUFFICIENT",
    "NAME_TABLE",
    "STRAY_GAP",
    "TABLES",
    "CheckResult",
    "CurrencyCap",
    "Edge",
    "Entry",
    "Gate",
    "GateScope",
    "Node",
    "NodeGroup",
    "Note",
    "NoteKind",
    "Plan",
    "PlanNode",
    "Refusal",
    "RefusalKind",
    "TalentData",
    "TalentTablesError",
    "TalentTree",
    "check",
    "gate_scope",
    "load",
    "plan_from_config",
    "stray_nodes",
]

TABLES: Final = (
    "TraitTree",
    "TraitNode",
    "TraitNodeEntry",
    "TraitDefinition",
    "TraitNodeXTraitNodeEntry",
    "TraitEdge",
    "TraitCond",
    "TraitCurrency",
    "TraitTreeXTraitCurrency",
    "TraitNodeGroupXTraitNode",
)
"""The tables the model is built from (docs/LAB_PLAN.md §14.3 and its
amendment of 2026-12-01, which adds the node groups the gates count)."""

NAME_TABLE: Final = "SpellName"
"""Read only for names (``load(..., names=True)``)."""

EDGE_SUFFICIENT: Final = 2
"""``TraitEdge.Type`` read as "one purchased neighbour of this type is
enough" (community documentation, **[verify]**)."""

EDGE_REQUIRED: Final = 3
"""``TraitEdge.Type`` read as "this neighbour must be purchased" (community
documentation, **[verify]**). Other types (0, visual only) are not read as
requirements."""

_COND_AVAILABLE: Final = 0  # TraitCond.CondType read as "available when" [verify]

_ONE_POINT = "that one rank costs one point (TraitCost is not read)"


class TalentTablesError(Exception):
    """A recorded table lacks a column the model reads, or holds a cell of
    the wrong type."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ─── the tables ──────────────────────────────────────────────────────────────


class Entry(_Model):
    """One ``TraitNodeEntry``: what a rank on a node buys."""

    id: int
    definition_id: int
    max_ranks: int
    entry_type: int
    spell_id: int | None = None
    name: str | None = None


class Node(_Model):
    """One ``TraitNode`` and its entries in ``_Index`` order. A node with more
    than one entry is a choice node."""

    id: int
    tree_id: int
    pos_x: int
    pos_y: int
    type: int
    flags: int
    entries: tuple[Entry, ...]

    def entry(self, entry_id: int) -> Entry | None:
        return next((e for e in self.entries if e.id == entry_id), None)

    @property
    def name(self) -> str | None:
        """The first entry's name, if the tables give one."""
        return next((e.name for e in self.entries if e.name), None)


class Edge(_Model):
    """One ``TraitEdge``, from ``left`` to ``right``."""

    id: int
    left: int
    right: int
    type: int
    visual_style: int


class Gate(_Model):
    """One ``TraitCond``. ``node_id`` 0 means the gate is on a node group (or
    the tree) rather than on one node."""

    id: int
    cond_type: int
    tree_id: int
    node_group_id: int
    node_id: int
    entry_id: int
    currency_id: int
    spent_required: int
    required_level: int


class CurrencyCap(_Model):
    """One of a tree's point pools: ``TraitCurrency`` through
    ``TraitTreeXTraitCurrency``."""

    id: int
    type: int
    sourced_max: int


class NodeGroup(_Model):
    """One ``TraitNodeGroup`` of a tree and its nodes
    (``TraitNodeGroupXTraitNode``), in file order."""

    id: int
    nodes: tuple[int, ...]


class TalentTree(_Model):
    id: int
    system_id: int
    flags: int
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    gates: tuple[Gate, ...]
    groups: tuple[NodeGroup, ...]
    currencies: tuple[CurrencyCap, ...]

    def node(self, node_id: int) -> Node | None:
        return next((n for n in self.nodes if n.id == node_id), None)

    def group(self, group_id: int) -> NodeGroup | None:
        return next((g for g in self.groups if g.id == group_id), None)

    def top_nodes(self) -> tuple[Node, ...]:
        """The nodes of the top row (``PosY`` within ``ROW_TOLERANCE`` of the
        smallest), left to right."""
        if not self.nodes:
            return ()
        top = min(n.pos_y for n in self.nodes)
        row = [n for n in self.nodes if n.pos_y <= top + ROW_TOLERANCE]
        return tuple(sorted(row, key=lambda n: (n.pos_x, n.id)))

    def label(self) -> str:
        """``tree ID, system S`` and the names of the top row; the tables do
        not say which class a tree is."""
        head = f"tree {self.id}, system {self.system_id}"
        names = [n.name or f"node {n.id}" for n in self.top_nodes()]
        return f"{head}: {', '.join(names)}" if names else f"{head} (no nodes)"


class TalentData(_Model):
    """Every trait tree of one build, every entry (also those no node
    lists), and what the joins did not close."""

    build: str
    trees: tuple[TalentTree, ...]
    entries: tuple[Entry, ...]
    problems: tuple[str, ...]

    def tree(self, tree_id: int) -> TalentTree | None:
        return next((t for t in self.trees if t.id == tree_id), None)


# ─── loading ─────────────────────────────────────────────────────────────────


def _read(lake: Lake, table: str, columns: Iterable[str]) -> list[dict[str, Cell]]:
    wanted = tuple(columns)
    rows = list(lake.rows(table))
    if rows:
        missing = [c for c in wanted if c not in rows[0]]
        if missing:
            raise TalentTablesError(
                f"{table} at build {lake.build} has no column {', '.join(missing)}"
            )
    return rows


def _int(row: Mapping[str, Cell], table: str, column: str, *, empty: int | None = None) -> int:
    value = row[column]
    if value is None and empty is not None:
        return empty
    if isinstance(value, bool) or not isinstance(value, int):
        raise TalentTablesError(f"{table}.{column} holds {value!r}, not an integer")
    return value


def _text(row: Mapping[str, Cell], column: str) -> str:
    value = row.get(column)
    return "" if value is None else str(value)


def _names(lake: Lake, wanted: set[int]) -> dict[int, str]:
    out: dict[int, str] = {}
    if not wanted:
        return out
    for row in _read(lake, NAME_TABLE, ("ID", "Name_lang")):
        spell = _int(row, NAME_TABLE, "ID")
        if spell in wanted:
            name = _text(row, "Name_lang")
            if name:
                out[spell] = name
    return out


def load(lake: Lake, *, names: bool = True) -> TalentData:
    """Every trait tree of ``lake``'s build. ``names`` also reads
    ``SpellName`` for the entries' names."""
    build = lake.build
    problems: list[str] = []

    definitions: dict[int, tuple[int, str]] = {}
    for row in _read(lake, "TraitDefinition", ("ID", "SpellID", "OverrideName_lang")):
        definitions[_int(row, "TraitDefinition", "ID")] = (
            _int(row, "TraitDefinition", "SpellID", empty=0),
            _text(row, "OverrideName_lang"),
        )
    spell_names = (
        _names(lake, {spell for spell, _ in definitions.values() if spell}) if names else {}
    )

    entries: dict[int, Entry] = {}
    table = "TraitNodeEntry"
    for row in _read(lake, table, ("ID", "TraitDefinitionID", "MaxRanks", "NodeEntryType")):
        definition = _int(row, table, "TraitDefinitionID", empty=0)
        spell, override = definitions.get(definition, (0, ""))
        if definition and definition not in definitions:
            problems.append(f"entry {_int(row, table, 'ID')}: definition {definition} not found")
        entries[_int(row, table, "ID")] = Entry(
            id=_int(row, table, "ID"),
            definition_id=definition,
            max_ranks=_int(row, table, "MaxRanks", empty=0),
            entry_type=_int(row, table, "NodeEntryType", empty=0),
            spell_id=spell or None,
            name=override or spell_names.get(spell),
        )

    tree_rows = _read(lake, "TraitTree", ("ID", "TraitSystemID", "Flags"))
    tree_ids = [_int(r, "TraitTree", "ID") for r in tree_rows]

    node_rows = _read(lake, "TraitNode", ("ID", "TraitTreeID", "PosX", "PosY", "Type", "Flags"))
    node_tree = {_int(r, "TraitNode", "ID"): _int(r, "TraitNode", "TraitTreeID") for r in node_rows}

    on_node: dict[int, list[tuple[int, int, int]]] = {}
    table = "TraitNodeXTraitNodeEntry"
    for row in _read(lake, table, ("ID", "TraitNodeID", "TraitNodeEntryID", "_Index")):
        node_id = _int(row, table, "TraitNodeID")
        entry_id = _int(row, table, "TraitNodeEntryID")
        if node_id not in node_tree:
            problems.append(f"{table} {_int(row, table, 'ID')}: node {node_id} not found")
            continue
        if entry_id not in entries:
            problems.append(f"{table} {_int(row, table, 'ID')}: entry {entry_id} not found")
            continue
        index = _int(row, table, "_Index", empty=0)
        on_node.setdefault(node_id, []).append((index, _int(row, table, "ID"), entry_id))

    nodes_of: dict[int, list[Node]] = {}
    for row in node_rows:
        node_id = _int(row, "TraitNode", "ID")
        listed = sorted(on_node.get(node_id, []))
        node = Node(
            id=node_id,
            tree_id=node_tree[node_id],
            pos_x=_int(row, "TraitNode", "PosX", empty=0),
            pos_y=_int(row, "TraitNode", "PosY", empty=0),
            type=_int(row, "TraitNode", "Type", empty=0),
            flags=_int(row, "TraitNode", "Flags", empty=0),
            entries=tuple(entries[e] for _, _, e in listed),
        )
        if node.tree_id not in tree_ids:
            problems.append(f"node {node_id}: tree {node.tree_id} not in TraitTree")
        nodes_of.setdefault(node.tree_id, []).append(node)

    edges_of: dict[int, list[Edge]] = {}
    table = "TraitEdge"
    for row in _read(lake, table, ("ID", "LeftTraitNodeID", "RightTraitNodeID", "Type")):
        edge = Edge(
            id=_int(row, table, "ID"),
            left=_int(row, table, "LeftTraitNodeID"),
            right=_int(row, table, "RightTraitNodeID"),
            type=_int(row, table, "Type", empty=0),
            visual_style=_int(row, table, "VisualStyle", empty=0) if "VisualStyle" in row else 0,
        )
        ends = {node_tree.get(edge.left), node_tree.get(edge.right)}
        if len(ends) != 1 or None in ends:
            problems.append(f"edge {edge.id}: nodes {edge.left} and {edge.right} not on one tree")
        home = node_tree.get(edge.left, node_tree.get(edge.right))
        if home is not None:  # the left node's tree, else the right's
            edges_of.setdefault(home, []).append(edge)

    gates_of: dict[int, list[Gate]] = {}
    table = "TraitCond"
    columns = (
        "ID",
        "CondType",
        "TraitTreeID",
        "TraitNodeGroupID",
        "TraitNodeID",
        "TraitNodeEntryID",
        "TraitCurrencyID",
        "SpentAmountRequired",
        "RequiredLevel",
    )
    for row in _read(lake, table, columns):
        values = {c: _int(row, table, c, empty=0) for c in columns}
        gate = Gate(
            id=values["ID"],
            cond_type=values["CondType"],
            tree_id=values["TraitTreeID"],
            node_group_id=values["TraitNodeGroupID"],
            node_id=values["TraitNodeID"],
            entry_id=values["TraitNodeEntryID"],
            currency_id=values["TraitCurrencyID"],
            spent_required=values["SpentAmountRequired"],
            required_level=values["RequiredLevel"],
        )
        if gate.tree_id not in tree_ids:
            problems.append(f"TraitCond {gate.id}: tree {gate.tree_id} not in TraitTree")
        gates_of.setdefault(gate.tree_id, []).append(gate)

    currencies: dict[int, CurrencyCap] = {}
    table = "TraitCurrency"
    for row in _read(lake, table, ("ID", "Type", "SourcedMax")):
        cap = CurrencyCap(
            id=_int(row, table, "ID"),
            type=_int(row, table, "Type", empty=0),
            sourced_max=_int(row, table, "SourcedMax", empty=0),
        )
        currencies[cap.id] = cap
    pools: dict[int, list[tuple[int, int, CurrencyCap]]] = {}
    table = "TraitTreeXTraitCurrency"
    for row in _read(lake, table, ("ID", "_Index", "TraitTreeID", "TraitCurrencyID")):
        tree_id = _int(row, table, "TraitTreeID")
        currency = _int(row, table, "TraitCurrencyID")
        if currency not in currencies:
            problems.append(f"{table} {_int(row, table, 'ID')}: currency {currency} not found")
            continue
        key = (_int(row, table, "_Index", empty=0), _int(row, table, "ID"))
        pools.setdefault(tree_id, []).append((*key, currencies[currency]))

    members: dict[int, list[int]] = {}
    table = "TraitNodeGroupXTraitNode"
    for row in _read(lake, table, ("ID", "TraitNodeGroupID", "TraitNodeID")):
        node_id = _int(row, table, "TraitNodeID")
        if node_id not in node_tree:
            problems.append(f"{table} {_int(row, table, 'ID')}: node {node_id} not found")
            continue
        in_group = members.setdefault(_int(row, table, "TraitNodeGroupID"), [])
        if node_id not in in_group:
            in_group.append(node_id)
    groups_of: dict[int, set[int]] = {}
    for group, in_group in members.items():
        homes = {node_tree[n] for n in in_group}
        if len(homes) != 1:
            problems.append(f"node group {group}: nodes of trees {sorted(homes)}")
        for home in homes:
            groups_of.setdefault(home, set()).add(group)

    trees = tuple(
        TalentTree(
            id=tree_id,
            system_id=_int(row, "TraitTree", "TraitSystemID", empty=0),
            flags=_int(row, "TraitTree", "Flags", empty=0),
            nodes=tuple(nodes_of.get(tree_id, ())),
            edges=tuple(edges_of.get(tree_id, ())),
            gates=tuple(gates_of.get(tree_id, ())),
            groups=tuple(
                NodeGroup(id=group, nodes=tuple(members[group]))
                for group in sorted(groups_of.get(tree_id, ()))
            ),
            currencies=tuple(c for _, _, c in sorted(pools.get(tree_id, []), key=lambda p: p[:2])),
        )
        for tree_id, row in zip(tree_ids, tree_rows, strict=True)
    )
    return TalentData(
        build=build, trees=trees, entries=tuple(entries.values()), problems=tuple(problems)
    )


# ─── plans and the check ─────────────────────────────────────────────────────


class PlanNode(_Model):
    """One node of a plan: its rank and, for a choice node, the chosen
    entry (``None`` lets a single-entry node use its one entry)."""

    node: int
    rank: int = Field(ge=0)
    entry: int | None = None


class Plan(_Model):
    """A name, a tree, the build it was made against, and per node a rank
    and the chosen entry. ``points_held`` is what the character held in the
    tree's pool at its last save and ``level`` its level, when known. ``imported`` marks a
    plan read from a character's record, whose ids the tables may lack."""

    name: str = Field(min_length=1)
    tree: int
    build: str
    nodes: tuple[PlanNode, ...]
    points_held: int | None = Field(default=None, ge=0)
    level: int | None = Field(default=None, ge=1)
    imported: bool = False

    @model_validator(mode="after")
    def _one_row_per_node(self) -> Self:
        twice = sorted(n for n, k in Counter(p.node for p in self.nodes).items() if k > 1)
        if twice:
            raise ValueError(f"nodes given more than once: {twice}")
        return self


RefusalKind = Literal[
    "unknown_tree",
    "unknown_node",
    "unknown_entry",
    "entry_not_on_node",
    "rank_above_max",
    "over_currency_cap",
]
NoteKind = Literal[
    "unknown_to_build",
    "build_differs",
    "no_purchased_neighbour",
    "neighbour_not_full_rank",
    "edge_unread",
    "gate_unmet",
    "gate_unread",
    "required_level",
    "over_points_held",
    "choice_without_entry",
    "no_currency_cap",
]


class Refusal(_Model):
    """What the tables decide the plan cannot be."""

    kind: RefusalKind
    message: str
    node: int | None = None
    entry: int | None = None


class Note(_Model):
    """What the plan may break, and what about it stays unverified."""

    kind: NoteKind
    message: str
    unverified: str
    node: int | None = None
    entry: int | None = None


class CheckResult(_Model):
    plan: str
    tree: int
    build: str
    """The build of the tables the plan was checked against."""
    spent: int
    """Ranks on the tree's known nodes, one point each (**[verify]**)."""
    refusals: tuple[Refusal, ...]
    notes: tuple[Note, ...]

    @property
    def ok(self) -> bool:
        return not self.refusals


def _unknown(build: str, plan_build: str, what: str) -> str:
    if plan_build != build:
        return f"{what} is unknown to build {build}; the plan was made against build {plan_build}"
    return f"{what} is unknown to build {build} (possibly a hotfix)"


def check(plan: Plan, data: TalentData) -> CheckResult:
    """Check ``plan`` against ``data``'s tables: refuse what they decide,
    note the rest."""
    build = data.build
    refusals: list[Refusal] = []
    notes: list[Note] = []

    def result(spent: int = 0) -> CheckResult:
        return CheckResult(
            plan=plan.name,
            tree=plan.tree,
            build=build,
            spent=spent,
            refusals=tuple(refusals),
            notes=tuple(notes),
        )

    if plan.build != build:
        notes.append(
            Note(
                kind="build_differs",
                message=f"the plan was made against build {plan.build}, checked against {build}",
                unverified="whether the trees are the same in both builds",
            )
        )
    tree = data.tree(plan.tree)
    if tree is None:
        what = _unknown(build, plan.build, f"tree {plan.tree}")
        if plan.imported:
            notes.append(Note(kind="unknown_to_build", message=what, unverified="the whole plan"))
        else:
            refusals.append(Refusal(kind="unknown_tree", message=what))
        return result()

    known_entries = {e.id for e in data.entries}
    tree_of = {n.id: t.id for t in data.trees for n in t.nodes}
    ranks: dict[int, int] = {}
    maxes: dict[int, int] = {}  # the MaxRanks each ranked node was checked against

    for chosen in plan.nodes:
        node = tree.node(chosen.node)
        if node is None:
            other = tree_of.get(chosen.node)
            if other is not None:
                refusals.append(
                    Refusal(
                        kind="unknown_node",
                        node=chosen.node,
                        message=f"node {chosen.node} is on tree {other}, not tree {tree.id}",
                    )
                )
            elif plan.imported:
                notes.append(
                    Note(
                        kind="unknown_to_build",
                        node=chosen.node,
                        message=_unknown(build, plan.build, f"node {chosen.node}"),
                        unverified=f"its rank {chosen.rank} and entry",
                    )
                )
            else:
                refusals.append(
                    Refusal(
                        kind="unknown_node",
                        node=chosen.node,
                        message=_unknown(build, plan.build, f"node {chosen.node}"),
                    )
                )
            continue
        ranks[node.id] = chosen.rank
        max_ranks: int | None
        if chosen.entry is not None:
            entry = node.entry(chosen.entry)
            if entry is None:
                if chosen.entry in known_entries:
                    refusals.append(
                        Refusal(
                            kind="entry_not_on_node",
                            node=node.id,
                            entry=chosen.entry,
                            message=f"entry {chosen.entry} is not on node {node.id}",
                        )
                    )
                elif plan.imported:
                    notes.append(
                        Note(
                            kind="unknown_to_build",
                            node=node.id,
                            entry=chosen.entry,
                            message=_unknown(build, plan.build, f"entry {chosen.entry}"),
                            unverified=f"the rank {chosen.rank} on node {node.id}",
                        )
                    )
                else:
                    refusals.append(
                        Refusal(
                            kind="unknown_entry",
                            node=node.id,
                            entry=chosen.entry,
                            message=_unknown(build, plan.build, f"entry {chosen.entry}"),
                        )
                    )
                continue
            max_ranks = entry.max_ranks
        elif len(node.entries) > 1:
            max_ranks = max(e.max_ranks for e in node.entries)
            if chosen.rank > 0:
                notes.append(
                    Note(
                        kind="choice_without_entry",
                        node=node.id,
                        message=(
                            f"node {node.id} offers {len(node.entries)} entries and the plan "
                            "chooses none; its rank is checked against the largest MaxRanks"
                        ),
                        unverified="which entry the rank buys",
                    )
                )
        else:
            max_ranks = node.entries[0].max_ranks if node.entries else 0
        maxes[node.id] = max_ranks
        if chosen.rank > max_ranks:
            entry_id = chosen.entry if chosen.entry is not None else None
            if entry_id is None and len(node.entries) == 1:
                entry_id = node.entries[0].id
            why = (
                f"node {node.id} has no entry in TraitNodeXTraitNodeEntry"
                if not node.entries
                else f"MaxRanks is {max_ranks}"
            )
            refusals.append(
                Refusal(
                    kind="rank_above_max",
                    node=node.id,
                    entry=entry_id,
                    message=f"rank {chosen.rank} on node {node.id} is above its maximum: {why}",
                )
            )

    spent = sum(ranks.values())
    _pool(tree, spent, plan, refusals, notes)
    _edges(tree, ranks, maxes, notes)
    _gates(tree, ranks, plan, notes)
    return result(spent)


def _pool(
    tree: TalentTree, spent: int, plan: Plan, refusals: list[Refusal], notes: list[Note]
) -> None:
    if spent and not tree.currencies:
        notes.append(
            Note(
                kind="no_currency_cap",
                message=f"tree {tree.id} has no point pool in TraitTreeXTraitCurrency",
                unverified="what caps the points spent on it",
            )
        )
    elif len(tree.currencies) > 1 and spent:
        notes.append(
            Note(
                kind="no_currency_cap",
                message=f"tree {tree.id} has {len(tree.currencies)} point pools",
                unverified="which pool each rank spends; no cap was checked",
            )
        )
    elif len(tree.currencies) == 1:
        cap = tree.currencies[0]
        if spent > cap.sourced_max:
            refusals.append(
                Refusal(
                    kind="over_currency_cap",
                    message=(
                        f"the plan spends {spent} points; currency {cap.id} allows "
                        f"{cap.sourced_max} (SourcedMax)"
                    ),
                )
            )
    if plan.points_held is not None and spent > plan.points_held:
        notes.append(
            Note(
                kind="over_points_held",
                message=(
                    f"the plan spends {spent} points; the character held {plan.points_held} "
                    "at its last save"
                ),
                unverified=f"{_ONE_POINT}, and what the character holds when it applies the plan",
            )
        )


_EDGE_RULE: Final = (
    f"that TraitEdge.Type {EDGE_SUFFICIENT} means one purchased neighbour is enough and "
    f"{EDGE_REQUIRED} that the neighbour is required, that LeftTraitNodeID (the upper row) "
    "is the prerequisite, and that a prerequisite may need to be fully ranked"
)


def _edges(
    tree: TalentTree, ranks: Mapping[int, int], maxes: Mapping[int, int], notes: list[Note]
) -> None:
    def full(left: int) -> bool:
        return ranks.get(left, 0) >= maxes.get(left, 1)

    def short(node_id: int, left: int) -> Note:
        return Note(
            kind="neighbour_not_full_rank",
            node=node_id,
            message=(
                f"node {node_id} is ranked and its prerequisite {left} is at rank "
                f"{ranks.get(left, 0)} of {maxes.get(left, 0)}; it may need to be fully ranked"
            ),
            unverified=_EDGE_RULE,
        )

    by_id = {n.id: n for n in tree.nodes}

    def upward(edge: Edge) -> bool:
        left, right = by_id.get(edge.left), by_id.get(edge.right)
        return left is not None and right is not None and left.pos_y > right.pos_y + ROW_TOLERANCE

    for edge in tree.edges:
        if edge.type in (EDGE_SUFFICIENT, EDGE_REQUIRED) and upward(edge):
            ranked = [n for n in (edge.left, edge.right) if ranks.get(n, 0) > 0]
            if ranked:
                notes.append(
                    Note(
                        kind="edge_unread",
                        node=ranked[0],
                        message=(
                            f"TraitEdge {edge.id} runs from node {edge.left} up to node "
                            f"{edge.right}, the row above; which is the prerequisite is not read"
                        ),
                        unverified=_EDGE_RULE,
                    )
                )

    for node_id, rank in ranks.items():
        if rank <= 0:
            continue
        incoming = [e for e in tree.edges if e.right == node_id and not upward(e)]
        sufficient = sorted({e.left for e in incoming if e.type == EDGE_SUFFICIENT})
        bought = [left for left in sufficient if ranks.get(left, 0) > 0]
        if sufficient and not bought:
            notes.append(
                Note(
                    kind="no_purchased_neighbour",
                    node=node_id,
                    message=(
                        f"node {node_id} is ranked and none of its neighbours "
                        f"{sufficient} along an edge is purchased"
                    ),
                    unverified=_EDGE_RULE,
                )
            )
        elif bought and not any(full(left) for left in bought):
            notes.extend(short(node_id, left) for left in bought)
        for left in sorted({e.left for e in incoming if e.type == EDGE_REQUIRED}):
            if ranks.get(left, 0) <= 0:
                notes.append(
                    Note(
                        kind="no_purchased_neighbour",
                        node=node_id,
                        message=(
                            f"node {node_id} is ranked and its required neighbour {left} "
                            "is not purchased"
                        ),
                        unverified=_EDGE_RULE,
                    )
                )
            elif not full(left):
                notes.append(short(node_id, left))


def _rows(nodes: Iterable[Node]) -> list[list[int]]:
    """Node ids by row, top first: a row is the nodes whose ``PosY`` lies
    within ``ROW_TOLERANCE`` of the row's first."""
    out: list[list[int]] = []
    first = 0
    for node in sorted(nodes, key=lambda n: (n.pos_y, n.pos_x, n.id)):
        if out and node.pos_y <= first + ROW_TOLERANCE:
            out[-1].append(node.id)
        else:
            out.append([node.id])
            first = node.pos_y
    return out


STRAY_GAP: Final = 2
"""A row more than this many times the tree's usual row gap (the median gap
between row tops) below the row above it is off the grid, and so is every
row under it. Layout, not a flavor or a build."""


def stray_nodes(tree: TalentTree) -> frozenset[int]:
    """The nodes of ``tree`` placed off its row spacing (1.60.1.70058: node
    105003 of tree 1091 at ``PosY`` 39300 and 105865 of tree 1114 at 21300,
    where the rows are 600 apart and end at 5730). No gate is read for them."""
    nodes = {n.id: n for n in tree.nodes}
    rows = _rows(tree.nodes)
    tops = [nodes[row[0]].pos_y for row in rows]
    gaps = sorted(b - a for a, b in pairwise(tops))
    if not gaps:
        return frozenset()
    usual = gaps[(len(gaps) - 1) // 2]
    for i in range(1, len(rows)):
        if usual > 0 and tops[i] - tops[i - 1] > STRAY_GAP * usual:
            return frozenset(n for row in rows[i:] for n in row)
    return frozenset()


class GateScope(_Model):
    """Where a gate counts points and which nodes it locks (inferred)."""

    counted: frozenset[int]
    """The gate's node group: the nodes whose points it counts."""
    locked: frozenset[int]
    """The node a gate names; else the row below the counted group's lowest
    row in the same classic tree (the largest group of the tree holding the
    counted one), or that tree's last row when the counted group already
    reaches it; rows are taken without ``stray_nodes``. **[verify]**: an
    inference from ``PosY``, checked on class trees (systems 10 and 0)."""


def gate_scope(tree: TalentTree, gate: Gate) -> GateScope | None:
    """The scope of ``gate`` on ``tree``, or ``None`` when the tables do
    not say (a group gate whose group lists no node)."""
    group = tree.group(gate.node_group_id) if gate.node_group_id else None
    if gate.node_id:
        counted = set(group.nodes) if group is not None else {n.id for n in tree.nodes}
        return GateScope(counted=frozenset(counted), locked=frozenset({gate.node_id}))
    if group is None or not group.nodes:
        return None
    counted = set(group.nodes)
    holders = [set(g.nodes) for g in tree.groups if counted <= set(g.nodes)]
    classic = max(holders, key=len, default=counted)
    strays = stray_nodes(tree)
    rows = _rows(n for n in tree.nodes if n.id in classic and n.id not in strays)
    reached = [i for i, row in enumerate(rows) if counted.intersection(row)]
    if not reached:
        return None
    below = reached[-1] + 1
    locked = rows[below] if below < len(rows) else rows[-1]
    return GateScope(counted=frozenset(counted), locked=frozenset(locked))


_GATE_RULE: Final = (
    "that a gate's node group is where its points are counted, not what it locks; "
    "that it locks the next row of the same classic tree (inferred from PosY); "
    f"and {_ONE_POINT}"
)


def _gates(tree: TalentTree, ranks: Mapping[int, int], plan: Plan, notes: list[Note]) -> None:
    if not any(rank > 0 for rank in ranks.values()):
        return
    pools = {c.id for c in tree.currencies}
    for stray in sorted(stray_nodes(tree)):
        if ranks.get(stray, 0) > 0:
            node = tree.node(stray)
            notes.append(
                Note(
                    kind="gate_unread",
                    node=stray,
                    message=(
                        f"node {stray} sits off its tree's rows (PosY "
                        f"{node.pos_y if node else '?'}); no gate is read for it"
                    ),
                    unverified="which row the node is drawn in and which gate locks it",
                )
            )
    # Gates of one tree that resolve to the same locked nodes with different
    # thresholds (the system-45 trees at 1.60.1.70058): the inference does
    # not hold there, so none of them is judged.
    thresholds: dict[frozenset[int], set[int]] = {}
    for gate in tree.gates:
        if gate.cond_type == _COND_AVAILABLE and gate.spent_required > 0 and not gate.node_id:
            scope = gate_scope(tree, gate)
            if scope is not None:
                thresholds.setdefault(scope.locked, set()).add(gate.spent_required)
    for gate in tree.gates:
        if not (gate.cond_type or gate.spent_required or gate.required_level):
            continue  # an all-zero row asks nothing
        if gate.cond_type != _COND_AVAILABLE:
            notes.append(
                Note(
                    kind="gate_unread",
                    node=gate.node_id or None,
                    message=f"TraitCond {gate.id} has CondType {gate.cond_type}, which is not read",
                    unverified=f"what CondType {gate.cond_type} asks",
                )
            )
            continue
        scope = gate_scope(tree, gate)
        if scope is None:
            notes.append(
                Note(
                    kind="gate_unread",
                    message=(
                        f"TraitCond {gate.id} names node group {gate.node_group_id}, which "
                        "TraitNodeGroupXTraitNode does not list on this tree"
                    ),
                    unverified="which nodes the gate counts and locks",
                )
            )
            continue
        hit = sorted(n for n in scope.locked if ranks.get(n, 0) > 0)
        if not hit:
            continue
        asks = thresholds.get(scope.locked, set())
        if not gate.node_id and len(asks) > 1:
            notes.append(
                Note(
                    kind="gate_unread",
                    node=hit[0],
                    message=(
                        f"TraitCond {gate.id} and other gates asking {sorted(asks)} points "
                        f"resolve to the same nodes {hit}; which nodes each locks is not read"
                    ),
                    unverified="which rows this tree's gates lock",
                )
            )
            continue
        group = (
            f"node group {gate.node_group_id}" if gate.node_group_id else f"tree {tree.id}"
        ) + f" ({len(scope.counted)} nodes)"
        if gate.required_level > 0 and (plan.level is None or plan.level < gate.required_level):
            have = "an unknown level" if plan.level is None else f"level {plan.level}"
            notes.append(
                Note(
                    kind="required_level",
                    node=hit[0],
                    message=(
                        f"node(s) {hit} are behind TraitCond {gate.id}, which asks level "
                        f"{gate.required_level}; the plan is for {have}"
                    ),
                    unverified=f"the character's level when it applies the plan; {_GATE_RULE}",
                )
            )
        if gate.spent_required <= 0:
            continue
        if gate.currency_id and gate.currency_id not in pools:
            notes.append(
                Note(
                    kind="gate_unread",
                    node=hit[0],
                    message=(
                        f"TraitCond {gate.id} asks {gate.spent_required} points of currency "
                        f"{gate.currency_id}, which is not tree {tree.id}'s pool"
                    ),
                    unverified="how those points are earned",
                )
            )
            continue
        have_spent = sum(ranks.get(n, 0) for n in scope.counted - scope.locked)
        if have_spent < gate.spent_required:
            notes.append(
                Note(
                    kind="gate_unmet",
                    node=hit[0],
                    message=(
                        f"node(s) {hit} are ranked behind TraitCond {gate.id}, which asks "
                        f"{gate.spent_required} points spent in {group}; the plan spends "
                        f"{have_spent} there"
                    ),
                    unverified=_GATE_RULE,
                )
            )


# ─── a character's record ────────────────────────────────────────────────────


def plan_from_config(
    tree: labaddon.TraitTree, *, name: str, build: str, level: int | None = None
) -> Plan:
    """The plan a recorded class-talent tree holds: every recorded node at
    its ``active_rank`` (read as the committed rank, **[verify]**: it may
    include ranks the client grants; ``TraitCond.GrantedRanks`` is 0 on every
    recorded row; 0 when missing) with its
    ``active_entry``. ``points_held`` is the recorded pool, unspent plus
    spent (else the client's ``max_quantity``), when the record has exactly
    one pool."""
    nodes = tuple(
        PlanNode(node=n.id, rank=max(n.active_rank or 0, 0), entry=n.active_entry or None)
        for n in tree.nodes
    )
    held: int | None = None
    pools = tree.currencies
    if not isinstance(pools, labaddon.AbsentRecord) and len(pools) == 1:
        pool = pools[0]
        if pool.quantity is not None and pool.spent is not None:
            held = pool.quantity + pool.spent
        elif pool.max_quantity is not None:
            held = pool.max_quantity
        if held is not None and held < 0:
            held = None
    return Plan(
        name=name,
        tree=tree.id,
        build=build,
        nodes=nodes,
        points_held=held,
        level=level,
        imported=True,
    )
