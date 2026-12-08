"""`wowlab talents`: trees, tree, save, show, compare, import-char and
decode (docs/LAB_PLAN.md §14.3; M12-06 and M12-07, carried as M25-45 and
M25-46).

A plan is data: the tables of one build check it (`talents.check`), and a
plan is saved under the user data directory (`talentstore`), never in an
install. Nothing here reaches the game: the client keeps talents on the
server, so the player applies a plan in the game."""

import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Annotated, Literal, NamedTuple

import typer
from pydantic import Field, ValidationError

from wowlab_core import (
    db2lake,
    dressing,
    gamedata,
    install,
    labaddon,
    talents,
    talentstore,
    talentstring,
)
from wowlab_core.cli._cmd_char import (
    _picked_words,
)
from wowlab_core.cli._cmd_db2 import (
    _build_for,
    _check_table_key,
)
from wowlab_core.cli._cmd_doctor import (
    _open_gamedata,
)
from wowlab_core.cli._common import (
    EXIT_ERROR,
    EXIT_USAGE,
    AccountOpt,
    CharacterOpt,
    CliError,
    FlavorOpt,
    JsonOpt,
    NotesOpt,
    RootOpt,
    _emit,
    _handled,
    _install_words,
    _is_lab_file,
    _keep_notes,
    _lab_char_file,
    _listed,
    _local_time,
    _note,
    _open,
    _Out,
    _player_copy,
    _plural,
    _say,
    _say_notes,
    _select_account,
    talents_app,
)

# ─── talents ─────────────────────────────────────────────────────────────────

_TALENTS_EXPORTED_ONLY = (
    "Checked against build {version}'s exported tables only: not hotfixes the server sends, "
    "and not what the character has learned or can afford when it applies the plan."
)
_TALENTS_IN_GAME = (
    "A plan is data: nothing here changes the game. The game keeps talents on its server, so "
    "a plan is applied in the game's talent window."
)
_TALENTS_UNCONFIRMED = "The tables do not confirm {what}."
_TALENTS_RANK_CAVEAT = (
    "The recorded rank is taken as the one the character committed; wowlab cannot yet tell "
    "whether it also counts a change not yet applied, or ranks the game grants rather than "
    "the character buys."
)
_TALENTS_IMPORTED = (
    "Plan {name} was imported from a character's lab-addon record: each node's rank and "
    "chosen entry as the addon recorded them at the character's last logout or /reload, not "
    "changes made since. " + _TALENTS_RANK_CAVEAT
)
_TALENTS_CLASS_FROM_SPEC = (
    "The class is the one the build's specialization table gives the recorded spec {spec}."
)
_TALENTS_NO_NAMES = (
    "The class is not named: build {version}'s {table} table is not in wowlab's cache "
    "(wowlab names fetch downloads it)."
)
_TALENTS_SPEC_UNKNOWN = (
    "The class is not named: the recorded spec {spec} is not in build {version}'s "
    "specialization table."
)
_TALENTS_CLASSIC = (
    "A class tree is three trees side by side in one: wowlab reads them, left to right, from "
    "the tables' outermost node groups, and counts a gate's points in its own tree [verify]."
)
# Hotfix wording for an id a plan imported from a record holds, when the
# recording client was another build than the one checking the plan.
_TALENTS_MODEL_HOTFIX = " (possibly a hotfix)"
_TALENTS_RECORDED_BY = (
    " (recorded by client {client}, not the build of these tables: the id may exist only in "
    "that build, or come from a hotfix)"
)
_TALENTS_SIDE_WORDS = ("left", "middle", "right")
# How a note is grouped in text output, by its kind; the gate notes of a plan
# (it is on one tree) are said under one heading.
_TALENTS_NOTE_GROUPS: tuple[tuple[str, frozenset[str]], ...] = (
    ("points", frozenset({"over_points_held", "no_currency_cap"})),
    (
        "prerequisites",
        frozenset({"no_purchased_neighbour", "neighbour_not_full_rank", "edge_unread"}),
    ),
    ("gates", frozenset({"gate_unmet", "gate_unread", "required_level"})),
    ("ids and builds", frozenset({"unknown_to_build", "build_differs", "choice_without_entry"})),
)
# Rank-0 nodes an imported plan lists are summed up, not listed, in text.
_TALENTS_ORIGIN_WORDS = {"typed": "typed", "imported": "imported from a character's record"}


class TalentTreeSummary(_Out):
    id: int
    system_id: int
    label: str  # tree id, system and the names of the top row; never a class
    nodes: int
    choice_nodes: int
    edges: int
    gates: int
    pools: list[talents.CurrencyCap]


class TalentsTreesReport(_Out):
    """`wowlab talents trees --json`."""

    build: str
    trees: list[TalentTreeSummary]
    problems: list[str]  # what the tables' joins did not close
    notes: list[str]


class TalentClassicTree(_Out):
    """One of the trees side by side in a class tree, read from the tables'
    outermost node groups, left to right (inferred, not confirmed)."""

    label: str  # "left", "middle", "right" (or "tree 1", ... for another count)
    node_group_id: int
    nodes: int


class TalentClassicPoints(_Out):
    label: str
    spent: int


class TalentTreeNode(_Out):
    id: int
    name: str | None
    classic: str | None  # the side-by-side tree it is in; None: in none of them
    row: int | None  # 1 is the top row; None: placed off the tree's rows
    pos_x: int
    pos_y: int
    type: int
    entries: list[talents.Entry]
    after: list[int]  # nodes an edge leads from (the row above)
    before: list[int]  # nodes an edge leads to


class TalentTreeGate(_Out):
    id: int
    cond_type: int
    spent_required: int
    required_level: int
    node_group_id: int
    node_id: int
    # Where its points are counted and which nodes it locks, as wowlab reads
    # them (inferred, not confirmed); None when the tables do not say.
    counted: list[int] | None
    locked: list[int] | None
    classic: str | None  # the side-by-side tree whose points it counts, when one holds them
    # False when the tables do not say which nodes it locks, or when other
    # gates resolve to the same nodes with another threshold (`locked` is then
    # wowlab's reading, not used by the check).
    locks_read: bool


class TalentsTreeReport(_Out):
    """`wowlab talents tree ID --json`."""

    build: str
    id: int
    system_id: int
    label: str
    pools: list[talents.CurrencyCap]
    classic_trees: list[TalentClassicTree]
    nodes: list[TalentTreeNode]
    edges: list[talents.Edge]
    gates: list[TalentTreeGate]
    notes: list[str]


class TalentPlanNode(_Out):
    node: int
    name: str | None  # the chosen entry's name, else the node's
    rank: int
    max_ranks: int | None  # None: the node is not in the build's tables
    entry: int | None


class TalentNodeChange(_Out):
    """A planned node whose maximum rank differs between two builds."""

    node: int
    name: str | None
    before: int | None  # the maximum in the saved build; None: not in it
    after: int | None  # in the checking build; None: not in it


class TalentChanges(_Out):
    """What changed for a plan between the build it was saved against
    (`since`) and the build that checks it now. `compared` is False when
    `since`'s tables are not in wowlab's cache (`why_not` says so); nothing
    is downloaded for this."""

    since: str
    compared: bool
    why_not: str | None
    nodes: list[TalentNodeChange]
    refusals_added: list[talents.Refusal]
    refusals_gone: list[talents.Refusal]
    notes_added: list[talents.Note]
    notes_gone: list[talents.Note]


class TalentPlanReport(_Out):
    """`wowlab talents save --json` and `wowlab talents show NAME --json`.

    `path` is None when `save` refused the plan (nothing was written)."""

    name: str
    path: str | None
    saved_build: str | None  # the build whose tables checked it when it was saved
    recorded_client_build: str | None  # for an imported plan, the client that recorded it
    origin: Literal["typed", "imported"]
    build: str  # the build whose tables check it now
    tree: int
    tree_label: str | None  # None: the tree is not in this build
    spent: int
    classic_points: list[TalentClassicPoints]  # per side-by-side tree; empty when not read
    pool: int | None  # the tree's one pool's maximum, when it has exactly one
    points_held: int | None
    level: int | None
    nodes: list[TalentPlanNode]
    refused: bool
    refusals: list[talents.Refusal]
    notes: list[talents.Note]
    changes: TalentChanges | None  # None: checked against the build it was saved against
    remarks: list[str]


class TalentPlanSummary(_Out):
    name: str
    saved_build: str
    origin: Literal["typed", "imported"]
    tree: int
    ranked: int  # nodes at rank 1 or more
    spent: int
    refused: bool
    refusals: int
    notes: int
    stray_nodes: list[int] = Field(default_factory=list)
    """The plan's nodes the tree no longer has at the build it was checked
    against (a later build dropped or moved them; M25-52), in id order.
    Empty when the tree itself is unknown there: a refusal says so."""


class TalentsListReport(_Out):
    """`wowlab talents show --json` (no name). The command exits 1 when
    `damaged` is not empty. `build` is None when there is no plan to check."""

    directory: str
    build: str | None
    plans: list[TalentPlanSummary]
    damaged: list[talentstore.DamagedPlan]
    remarks: list[str]


class TalentNodeRank(_Out):
    node: int
    name: str | None
    rank: int
    entry: int | None


class TalentNodeDifference(_Out):
    node: int
    name: str | None
    a: TalentNodeRank | None  # None: plan A leaves the node at rank 0
    b: TalentNodeRank | None


class TalentsCompareReport(_Out):
    """`wowlab talents compare --json`: both plans checked against one build.
    `same` holds the nodes both plans rank alike (rank 1 or more, the same
    entry); `different` the nodes ranked by one plan only or differently."""

    build: str
    a: TalentPlanReport
    b: TalentPlanReport
    same_tree: bool
    same: list[TalentNodeRank]
    different: list[TalentNodeDifference]
    remarks: list[str]


class TalentsImportReport(_Out):
    """`wowlab talents import-char --json`. `saved` is False when the tables
    refuse the plan (nothing written; `plan.path` is None)."""

    flavor_folder: str
    account: str
    character: str  # "<realm folder>/<character folder>"
    chosen_by: Literal["--character", "latest"]
    file: str  # relative to the flavor folder
    mtime_ns: int
    config_id: int  # the class talent config the record holds
    recorded_client_build: str | None
    spec_id: int | None
    class_id: int | None  # from the spec, through the cached specialization table
    class_name: str | None
    class_absent: str | None  # why the class is not named; None when it is
    saved: bool
    plan: TalentPlanReport


TalentsBuildOpt = Annotated[
    str | None,
    typer.Option(
        "--build",
        help="Full version string whose tables to use. Default: the flavor's version; "
        "with no install found, the build a saved plan was checked against, or the one "
        "build whose talent tables are cached.",
    ),
]
PlanNameArg = Annotated[str, typer.Argument(metavar="NAME", help="The plan's name.")]
ReplaceOpt = Annotated[
    bool, typer.Option("--replace", help="Overwrite a saved plan with this name.")
]


# ─── the tables ──────────────────────────────────────────────────────────────


def _cached_talent_builds(data: gamedata.GameData) -> list[str]:
    """Builds whose every talent table is in the cache (a listing only)."""
    tables = data.cache_dir / "tables"
    if not tables.is_dir():
        return []
    found: list[str] = []
    for entry in sorted(tables.iterdir()):
        try:
            if not gamedata.missing_tables(talents.TABLES, entry.name, cache_dir=data.cache_dir):
                found.append(entry.name)
        except ValueError:  # not a build folder
            continue
    return found


def _talents_build(
    data: gamedata.GameData,
    build: str | None,
    root: Path | None,
    flavor: str | None,
    saved_builds: Sequence[str] = (),
) -> tuple[str, list[str]]:
    """The build to check against, and a remark when it did not come from
    `--build` or the install (L6: nothing here names a build)."""
    if build is not None:
        return build, []
    try:
        return _build_for(None, root, flavor), []
    except install.InstallNotFoundError as exc:
        saved = sorted(set(saved_builds))
        if len(saved) == 1:
            return saved[0], [
                f"No install found; checked against build {saved[0]}, the build the plan "
                "was saved against (--build chooses another)."
            ]
        cached = _cached_talent_builds(data)
        if len(cached) == 1:
            return cached[0], [
                f"No install found; using build {cached[0]}, the one build whose talent "
                "tables are cached (--build chooses another)."
            ]
        have = f" (cached: {', '.join(cached)})" if cached else ""
        raise _keep_notes(
            CliError(
                f"{_install_words(exc)}. Without an install, pass --build with a full "
                f"version string{have}"
            ),
            exc,
        ) from exc


def _talent_data(data: gamedata.GameData, build: str, *, names: bool = True) -> talents.TalentData:
    """The talent trees of `build`, read through wowlab's table database in
    the user data directory (downloading a table the cache lacks)."""
    _check_table_key(data, talents.TABLES[0], build)
    try:
        with db2lake.Lake(build, gamedata=data) as lake:
            return talents.load(lake, names=names)
    except (talents.TalentTablesError, db2lake.LakeError) as exc:
        raise CliError(f"the talent tables of build {build} cannot be read: {exc}") from exc


def _cached_talent_data(data: gamedata.GameData, build: str) -> talents.TalentData | str:
    """`build`'s talent trees without names when every table is cached, else
    why not: nothing is downloaded for a comparison."""
    try:
        missing = gamedata.missing_tables(talents.TABLES, build, cache_dir=data.cache_dir)
    except ValueError as exc:
        return str(exc)
    if missing:
        return (
            f"build {build}'s talent tables are not in wowlab's cache "
            f"({', '.join(missing)} missing), so what changed since is not shown"
        )
    try:
        with db2lake.Lake(build, gamedata=data) as lake:
            return talents.load(lake, names=False)
    except (talents.TalentTablesError, db2lake.LakeError, gamedata.GameDataError) as exc:
        return f"build {build}'s talent tables cannot be read: {exc}"


class _SideTree(NamedTuple):
    label: str
    group: int
    nodes: frozenset[int]


def _side_trees(tree: talents.TalentTree) -> list[_SideTree]:
    """The trees side by side in `tree`: its outermost node groups (held by
    no larger group), when there are two or more and no two share a node,
    left to right by their leftmost node. None otherwise (the system-45
    trees have one). An inference from the tables, not confirmed."""
    on_tree = {n.id: n for n in tree.nodes}
    groups = [(g.id, frozenset(n for n in g.nodes if n in on_tree)) for g in tree.groups]
    groups = [(gid, nodes) for gid, nodes in groups if nodes]
    outer: dict[frozenset[int], int] = {}
    for gid, nodes in groups:
        if not any(nodes < other for _, other in groups):
            outer.setdefault(nodes, gid)
    if len(outer) < 2:
        return []
    sets = list(outer)
    if any(a & b for i, a in enumerate(sets) for b in sets[i + 1 :]):
        return []
    ordered = sorted(sets, key=lambda nodes: min(on_tree[n].pos_x for n in nodes))
    words = (
        _TALENTS_SIDE_WORDS
        if len(ordered) == len(_TALENTS_SIDE_WORDS)
        else tuple(f"tree {i}" for i in range(1, len(ordered) + 1))
    )
    return [_SideTree(w, outer[nodes], nodes) for w, nodes in zip(words, ordered, strict=True)]


def _side_of(classics: Sequence[_SideTree], nodes: Iterable[int]) -> str | None:
    """The side-by-side tree that holds every node of `nodes`, if one does."""
    wanted = set(nodes)
    return next((c.label for c in classics if wanted and wanted <= c.nodes), None)


def _side_points(classics: Sequence[_SideTree], plan: talents.Plan) -> list[TalentClassicPoints]:
    return [
        TalentClassicPoints(
            label=c.label, spent=sum(max(n.rank, 0) for n in plan.nodes if n.node in c.nodes)
        )
        for c in classics
    ]


def _tree_or_fail(model: talents.TalentData, text: str) -> talents.TalentTree:
    try:
        tree_id = int(text)
    except ValueError:
        raise CliError(
            f"{text!r} is not a tree id (a number, as talents trees lists)", EXIT_USAGE
        ) from None
    tree = model.tree(tree_id)
    if tree is None:
        listed = ", ".join(str(t.id) for t in model.trees) or "none"
        raise CliError(f"build {model.build} has no talent tree {tree_id} (trees: {listed})")
    return tree


def _max_ranks(node: talents.Node | None, entry: int | None) -> int | None:
    if node is None:
        return None
    if entry is not None:
        chosen = node.entry(entry)
        return chosen.max_ranks if chosen is not None else None
    if not node.entries:
        return 0
    return max(e.max_ranks for e in node.entries)


def _node_name(node: talents.Node | None, entry: int | None) -> str | None:
    if node is None:
        return None
    if entry is not None:
        chosen = node.entry(entry)
        if chosen is not None and chosen.name:
            return chosen.name
    return node.name


def _plan_nodes(plan: talents.Plan, tree: talents.TalentTree | None) -> list[TalentPlanNode]:
    out: list[TalentPlanNode] = []
    for chosen in plan.nodes:
        node = tree.node(chosen.node) if tree is not None else None
        out.append(
            TalentPlanNode(
                node=chosen.node,
                name=_node_name(node, chosen.entry),
                rank=chosen.rank,
                max_ranks=_max_ranks(node, chosen.entry),
                entry=chosen.entry,
            )
        )
    return out


# ─── a plan's report ─────────────────────────────────────────────────────────


def _finding_key(
    kind: str, node: int | None, entry: int | None, message: str, builds: Iterable[str]
) -> tuple[str, int | None, int | None, str]:
    for build in builds:
        message = message.replace(build, "<build>")
    return kind, node, entry, message


def _plan_changes(
    saved: talentstore.SavedPlan,
    now: talents.TalentData,
    checked: talents.CheckResult,
    before: talents.TalentData | str,
) -> TalentChanges:
    """What changed for the plan between its saved build and `now`."""
    since = saved.saved_build
    if isinstance(before, str):
        return TalentChanges(
            since=since,
            compared=False,
            why_not=before,
            nodes=[],
            refusals_added=[],
            refusals_gone=[],
            notes_added=[],
            notes_gone=[],
        )
    plan = saved.plan
    old_tree, new_tree = before.tree(plan.tree), now.tree(plan.tree)
    nodes: list[TalentNodeChange] = []
    for chosen in plan.nodes:
        if chosen.rank <= 0:
            continue
        old = old_tree.node(chosen.node) if old_tree is not None else None
        new = new_tree.node(chosen.node) if new_tree is not None else None
        was, now_max = _max_ranks(old, chosen.entry), _max_ranks(new, chosen.entry)
        if was != now_max:
            nodes.append(
                TalentNodeChange(
                    node=chosen.node,
                    name=_node_name(new, chosen.entry) or _node_name(old, chosen.entry),
                    before=was,
                    after=now_max,
                )
            )
    earlier = talents.check(plan, before)
    builds = (since, now.build)

    def keyed[F: (talents.Refusal, talents.Note)](
        found: Iterable[F],
    ) -> dict[tuple[str, int | None, int | None, str], F]:
        return {
            _finding_key(f.kind, f.node, f.entry, f.message, builds): f
            for f in found
            if f.kind != "build_differs"
        }

    r_old, r_new = keyed(earlier.refusals), keyed(checked.refusals)
    n_old, n_new = keyed(earlier.notes), keyed(checked.notes)
    return TalentChanges(
        since=since,
        compared=True,
        why_not=None,
        nodes=nodes,
        refusals_added=[f for k, f in r_new.items() if k not in r_old],
        refusals_gone=[f for k, f in r_old.items() if k not in r_new],
        notes_added=[f for k, f in n_new.items() if k not in n_old],
        notes_gone=[f for k, f in n_old.items() if k not in n_new],
    )


def _plan_report(
    model: talents.TalentData,
    saved: talentstore.SavedPlan,
    path: Path | None,
    remarks: Sequence[str] = (),
    *,
    before: talents.TalentData | str | None = None,
) -> TalentPlanReport:
    """`saved` checked against `model`; `before`, the saved build's tables
    (or why they are not read), when the two builds differ."""
    plan = saved.plan
    result = talents.check(plan, model)
    tree = model.tree(plan.tree)
    pool = (
        tree.currencies[0].sourced_max if tree is not None and len(tree.currencies) == 1 else None
    )
    changes = (
        _plan_changes(saved, model, result, before)
        if before is not None and saved.saved_build != model.build
        else None
    )
    notes = list(result.notes)
    client = saved.recorded_client_build
    if plan.imported and client is not None and client != model.build:
        tail = _TALENTS_RECORDED_BY.format(client=client)
        notes = [
            n.model_copy(update={"message": n.message[: -len(_TALENTS_MODEL_HOTFIX)] + tail})
            if n.kind == "unknown_to_build" and n.message.endswith(_TALENTS_MODEL_HOTFIX)
            else n
            for n in notes
        ]
    return TalentPlanReport(
        name=plan.name,
        path=str(path) if path is not None else None,
        saved_build=saved.saved_build if path is not None else None,
        recorded_client_build=saved.recorded_client_build,
        origin="imported" if plan.imported else "typed",
        build=model.build,
        tree=plan.tree,
        tree_label=tree.label() if tree is not None else None,
        spent=result.spent,
        classic_points=_side_points(_side_trees(tree), plan) if tree is not None else [],
        pool=pool,
        points_held=plan.points_held,
        level=plan.level,
        nodes=_plan_nodes(plan, tree),
        refused=not result.ok,
        refusals=list(result.refusals),
        notes=notes,
        changes=changes,
        remarks=list(remarks),
    )


def _standing_notes(
    notes: Iterable[talents.Note],
    version: str,
    extra: Sequence[str] = (),
    *,
    classic: bool = False,
) -> list[str]:
    """What the notes leave unconfirmed, once each, the standing remarks
    (`extra`), and the tables-only note."""
    seen = dict.fromkeys(n.unverified for n in notes if n.unverified)
    return [
        *(_TALENTS_UNCONFIRMED.format(what=what) for what in seen),
        *extra,
        *([_TALENTS_CLASSIC] if classic else []),
        _TALENTS_EXPORTED_ONLY.format(version=version),
        _TALENTS_IN_GAME,
    ]


class _TalentWords(NamedTuple):
    """What text output names a plan's nodes and gates by: every node of the
    tree by its name, and each gate by the side-by-side tree it counts."""

    names: dict[int, str | None]
    sides: dict[int, str | None]  # gate id -> "left", ... or None
    classic: bool  # whether the tree is read as trees side by side


def _words_for(model: talents.TalentData, tree_id: int) -> _TalentWords:
    tree = model.tree(tree_id)
    if tree is None:
        return _TalentWords({}, {}, classic=False)
    classics = _side_trees(tree)
    sides: dict[int, str | None] = {}
    for gate in tree.gates:
        scope = talents.gate_scope(tree, gate)
        sides[gate.id] = _side_of(classics, scope.counted) if scope is not None else None
    return _TalentWords({n.id: n.name for n in tree.nodes}, sides, classic=bool(classics))


def _talent_named(node: int, words: _TalentWords) -> str:
    name = words.names.get(node)
    return f"{name} (node {node})" if name else f"node {node}"


def _node_words(node: int | None, words: _TalentWords) -> str:
    return "" if node is None else f"{_talent_named(node, words)}: "


_TALENT_IDS = re.compile(r"\[([0-9, ]*)\]")


def _finding_text(kind: str, message: str, words: _TalentWords) -> str:
    """A finding in the player's terms: what the node needs first, the
    tables' ids after. The model's own words when no pattern fits, without
    list brackets."""
    if kind == "no_purchased_neighbour":
        required = re.search(r"required neighbour (\d+)", message)
        if required:
            return f"needs {_talent_named(int(required.group(1)), words)}"
        listed = re.search(r"neighbours \[([0-9, ]+)\]", message)
        if listed:
            ids = [int(i) for i in listed.group(1).split(",")]
            lead = "needs " if len(ids) == 1 else "needs one of "
            return lead + ", ".join(_talent_named(i, words) for i in ids)
    if kind == "neighbour_not_full_rank":
        short = re.search(r"prerequisite (\d+) is at rank (\d+) of (\d+)", message)
        if short:
            node, rank, most = short.groups()
            return (
                f"may need {_talent_named(int(node), words)} at full rank; the plan has it at "
                f"rank {rank} of {most}"
            )
    if kind == "gate_unmet":
        gate = re.search(
            r"TraitCond (\d+), which asks (\d+) points.*the plan spends (\d+)", message
        )
        if gate:
            gid, asks, have = gate.groups()
            side = words.sides.get(int(gid))
            where = f"the {side} tree" if side else "this tree"
            return f"needs {asks} points in {where} above it; the plan spends {have} there (gate {gid})"
    if kind == "required_level":
        level = re.search(
            r"TraitCond (\d+), which asks level (\d+); the plan is for (.+)$", message
        )
        if level:
            gid, asks, have = level.groups()
            return f"needs level {asks}; the plan is for {have} (gate {gid})"
    return _TALENT_IDS.sub(lambda m: m.group(1), message)


def _say_findings(
    refusals: Sequence[talents.Refusal],
    notes: Sequence[talents.Note],
    words: _TalentWords,
    pad: str,
) -> None:
    # A finding is the tables' words about the tables' ids; a name is theirs.
    keep = [n for n in words.names.values() if n]

    def said(kind: str, node: int | None, message: str) -> str:
        return _node_words(node, words) + _player_copy(_finding_text(kind, message, words), keep)

    for r in refusals:
        _say(f"{pad}refused: {said(r.kind, r.node, r.message)}")
    for title, kinds in _TALENTS_NOTE_GROUPS:
        group = [n for n in notes if n.kind in kinds]
        if not group:
            continue
        _say(f"{pad}{title} ({len(group)}):")
        for n in group:
            _say(f"{pad}  - {said(n.kind, n.node, n.message)}")


def _say_plan(
    report: TalentPlanReport,
    words: _TalentWords,
    *,
    heading: str,
    standing: Sequence[str] = (),
) -> None:
    """The plan in text; a remark in `standing` is left to --notes."""
    _say(f"{heading} {report.name} (checked against build {report.build})")
    if report.path is not None:
        _say(f"  file:      {report.path}")
    if report.saved_build is not None:
        _say(
            f"  saved:     against build {report.saved_build}, "
            f"{_TALENTS_ORIGIN_WORDS[report.origin]}"
        )
    client = report.recorded_client_build
    if report.origin == "imported" and client is not None and client != report.build:
        _say(f"  recorded by client build {client}")
    tree = report.tree_label or f"tree {report.tree} (not in this build)"
    _say(f"  tree:      {tree}")
    pool = f" of {report.pool}" if report.pool is not None else ""
    held = (
        f"; the character had {report.points_held} in all (spent and unspent) at its last save"
        if report.points_held is not None
        else ""
    )
    sides = (
        " (" + " / ".join(f"{p.spent} {p.label}" for p in report.classic_points) + ")"
        if report.classic_points
        else ""
    )
    _say(f"  points:    {report.spent}{pool} spent{sides}{held}")
    if report.level is not None:
        when = " (at its last save)" if report.origin == "imported" else ""
        _say(f"  level:     {report.level}{when}")
    ranked = [n for n in report.nodes if n.rank > 0]
    rest = len(report.nodes) - len(ranked)
    tail = f" ({rest} more at rank 0)" if rest else ""
    _say(f"  ranked:    {_plural(len(ranked), 'node')}{tail}")
    for n in ranked:
        name = f"{n.name} " if n.name else ""
        most = f"/{n.max_ranks}" if n.max_ranks is not None else " (not in this build)"
        entry = f", entry {n.entry}" if n.entry is not None else ""
        _say(f"    {name}(node {n.node}): rank {n.rank}{most}{entry}")
    verdict = (
        f"refused ({_plural(len(report.refusals), 'reason')})" if report.refused else "not refused"
    )
    _say(f"  verdict:   {verdict}, {_plural(len(report.notes), 'note')}")
    _say_findings(report.refusals, report.notes, words, "    ")
    if report.changes is not None:
        _say_changes(report.changes, words)
    for remark in report.remarks:
        if remark not in standing:
            _say(_player_copy(remark))


def _say_changes(changes: TalentChanges, words: _TalentWords) -> None:
    if not changes.compared:
        _say(f"  since build {changes.since}: {changes.why_not}")
        return
    anything = (
        changes.nodes
        or changes.refusals_added
        or changes.refusals_gone
        or changes.notes_added
        or changes.notes_gone
    )
    if not anything:
        _say(f"  since build {changes.since}: nothing changed for this plan")
        return
    _say(f"  since build {changes.since}:")
    for c in changes.nodes:
        was = "not in it" if c.before is None else f"maximum rank {c.before}"
        now = "not in this build" if c.after is None else f"maximum rank {c.after}"
        name = f"{c.name} " if c.name else ""
        _say(f"    {name}(node {c.node}): {was}, now {now}")
    keep = [n for n in words.names.values() if n]

    def said(kind: str, node: int | None, message: str) -> str:
        return _node_words(node, words) + _player_copy(_finding_text(kind, message, words), keep)

    for r in changes.refusals_added:
        _say(f"    now refused: {said(r.kind, r.node, r.message)}")
    for r in changes.refusals_gone:
        _say(f"    no longer refused: {said(r.kind, r.node, r.message)}")
    for n in changes.notes_added:
        _say(f"    new note: {said(n.kind, n.node, n.message)}")
    for n in changes.notes_gone:
        _say(f"    note gone: {said(n.kind, n.node, n.message)}")


def _check_plan_name(name: str) -> None:
    try:
        talentstore.check_name(name)
    except talentstore.PlanStoreError as exc:
        raise CliError(str(exc), EXIT_USAGE) from exc


# ─── trees and tree ──────────────────────────────────────────────────────────


@talents_app.command("trees", short_help="The build's talent trees.")
@_handled
def talents_trees(
    build: TalentsBuildOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """Every talent tree in the build's tables: its id, its system, the
    names of its top row, its node count and its point pool. The tables do
    not say which class a tree is for.

    \f
    JSON: TalentsTreesReport."""
    with _open_gamedata() as data:
        version, remarks = _talents_build(data, build, root, flavor)
        model = _talent_data(data, version)
    standing = [
        "A tree is named by its id, its system and the names of its top row: the tables "
        "do not say which class it is for.",
        _TALENTS_EXPORTED_ONLY.format(version=version),
    ]
    report = TalentsTreesReport(
        build=version,
        trees=[
            TalentTreeSummary(
                id=t.id,
                system_id=t.system_id,
                label=t.label(),
                nodes=len(t.nodes),
                choice_nodes=sum(1 for n in t.nodes if len(n.entries) > 1),
                edges=len(t.edges),
                gates=len(t.gates),
                pools=list(t.currencies),
            )
            for t in model.trees
        ],
        problems=list(model.problems),
        notes=[*remarks, *standing],
    )
    if json_out:
        _emit(report)
        return
    _say(f"Talent trees in build {version}'s tables:")
    for t in report.trees:
        pool = ", ".join(f"{p.sourced_max} points" for p in t.pools) or "no point pool"
        choice = f", {_plural(t.choice_nodes, 'choice node')}" if t.choice_nodes else ""
        _say(f"  {t.label}")
        _say(f"    {_plural(t.nodes, 'node')}{choice}, {pool}")
    for problem in report.problems:
        _say(f"  problem: {problem}")
    for remark in remarks:
        _say(remark)
    _say_notes(standing, notes)


def _tree_report(
    tree: talents.TalentTree, version: str, remarks: Sequence[str]
) -> tuple[TalentsTreeReport, list[str]]:
    """`tree` laid out for `talents tree` and the Talents panel: its nodes
    ordered by side-by-side tree, row and place, its gates, and the standing
    remarks (left to --notes)."""
    strays = talents.stray_nodes(tree)
    row_of: dict[int, int] = {}
    for i, row in enumerate(talents._rows(n for n in tree.nodes if n.id not in strays), 1):
        row_of.update(dict.fromkeys(row, i))
    classics = _side_trees(tree)
    side_of = {node: i for i, c in enumerate(classics) for node in c.nodes}
    ordered = sorted(
        tree.nodes,
        key=lambda n: (
            side_of.get(n.id, len(classics)),
            row_of.get(n.id, len(row_of) + 1),
            n.pos_x,
            n.pos_y,
            n.id,
        ),
    )
    # Gates that resolve to the same locked nodes with different thresholds
    # (the system-45 trees): the check does not judge them (gate_unread), so
    # which nodes each locks is not said here either.
    scopes = {g.id: talents.gate_scope(tree, g) for g in tree.gates}
    asks: dict[frozenset[int], set[int]] = {}
    for g in tree.gates:
        scope = scopes[g.id]
        if g.cond_type == 0 and g.spent_required > 0 and not g.node_id and scope is not None:
            asks.setdefault(scope.locked, set()).add(g.spent_required)
    gates: list[TalentTreeGate] = []
    for g in tree.gates:
        scope = scopes[g.id]
        gates.append(
            TalentTreeGate(
                id=g.id,
                cond_type=g.cond_type,
                spent_required=g.spent_required,
                required_level=g.required_level,
                node_group_id=g.node_group_id,
                node_id=g.node_id,
                counted=sorted(scope.counted) if scope is not None else None,
                locked=sorted(scope.locked) if scope is not None else None,
                classic=_side_of(classics, scope.counted) if scope is not None else None,
                locks_read=scope is not None
                and (bool(g.node_id) or len(asks.get(scope.locked, ())) <= 1),
            )
        )
    standing = [
        "Rows are read from each node's height in the tables; an edge leads from a node to "
        "the node it opens, which is read as the lower one.",
        "A gate's counted nodes and the nodes it locks are wowlab's reading of the tables, "
        "not yet confirmed in the game.",
        *([_TALENTS_CLASSIC] if classics else []),
        _TALENTS_EXPORTED_ONLY.format(version=version),
    ]
    report = TalentsTreeReport(
        build=version,
        id=tree.id,
        system_id=tree.system_id,
        label=tree.label(),
        pools=list(tree.currencies),
        classic_trees=[
            TalentClassicTree(label=c.label, node_group_id=c.group, nodes=len(c.nodes))
            for c in classics
        ],
        nodes=[
            TalentTreeNode(
                id=n.id,
                name=n.name,
                classic=classics[side_of[n.id]].label if n.id in side_of else None,
                row=row_of.get(n.id),
                pos_x=n.pos_x,
                pos_y=n.pos_y,
                type=n.type,
                entries=list(n.entries),
                after=sorted({e.left for e in tree.edges if e.right == n.id}),
                before=sorted({e.right for e in tree.edges if e.left == n.id}),
            )
            for n in ordered
        ],
        edges=list(tree.edges),
        gates=gates,
        notes=[*remarks, *standing],
    )
    return report, standing


@talents_app.command("tree", short_help="One talent tree: its nodes, ranks and edges.")
@_handled
def talents_tree(
    tree_id: Annotated[
        str, typer.Argument(metavar="ID", help="The tree's id, as talents trees lists it.")
    ],
    build: TalentsBuildOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """One talent tree, row by row from the top: each node with its name,
    its entries and their maximum ranks, and the nodes its edges join; then
    its gates.

    \f
    JSON: TalentsTreeReport."""
    with _open_gamedata() as data:
        version, remarks = _talents_build(data, build, root, flavor)
        model = _talent_data(data, version)
    tree = _tree_or_fail(model, tree_id)
    report, standing = _tree_report(tree, version, remarks)
    by_id = {n.id: n for n in tree.nodes}
    if json_out:
        _emit(report)
        return
    _say_tree(report, by_id)
    for remark in remarks:
        _say(remark)
    _say_notes(standing, notes)


def _say_tree(report: TalentsTreeReport, by_id: dict[int, talents.Node]) -> None:
    pool = ", ".join(f"{p.sourced_max} points" for p in report.pools) or "no point pool"
    _say(f"Talent {report.label} (build {report.build})")
    sides = ", ".join(f"{c.label} {c.nodes}" for c in report.classic_trees)
    split = f" in {len(report.classic_trees)} trees side by side ({sides})" if sides else ""
    _say(f"  {_plural(len(report.nodes), 'node')}{split}, {pool}")
    pad = "  " if report.classic_trees else ""
    side: str | None = "-"
    shown: int | None = -1
    for n in report.nodes:
        if report.classic_trees and n.classic != side:
            side, shown = n.classic, -1
            _say(f"  {side} tree:" if side is not None else "  in none of the trees:")
        if n.row != shown:
            shown = n.row
            _say(f"{pad}  row {shown}:" if shown is not None else f"{pad}  off the rows:")
        if len(n.entries) == 1:
            e = n.entries[0]
            label = n.name or e.name or (f"spell {e.spell_id}" if e.spell_id else "unnamed")
            _say(f"{pad}    {label} (node {n.id}), entry {e.id}, up to rank {e.max_ranks}")
        else:
            _say(f"{pad}    {n.name or 'unnamed'} (node {n.id})")
            if not n.entries:
                _say(f"{pad}      no entry: it cannot be ranked")
            for e in n.entries:
                label = e.name or (f"spell {e.spell_id}" if e.spell_id else "unnamed")
                _say(f"{pad}      entry {e.id}: {label}, up to rank {e.max_ranks}")
        if n.after:
            _say(f"{pad}      after: {_tree_nodes(n.after, by_id)}")
        if n.before:
            _say(f"{pad}      opens: {_tree_nodes(n.before, by_id)}")
    for gate in report.gates:
        asks = []
        if gate.spent_required:
            where = (
                f" in the {gate.classic} tree"
                if gate.classic is not None
                else (f" in {_plural(len(gate.counted), 'node')}" if gate.counted else "")
            )
            asks.append(f"{gate.spent_required} points{where}")
        if gate.required_level:
            asks.append(f"level {gate.required_level}")
        if not asks:
            continue
        if not gate.locks_read:
            locks = "; which nodes it locks is not read"
        else:
            locks = f", before {_tree_nodes(gate.locked, by_id)}" if gate.locked else ""
        _say(f"  gate {gate.id}: {' and '.join(asks)}{locks}")


def _tree_nodes(ids: Sequence[int], by_id: dict[int, talents.Node]) -> str:
    out = []
    for i in ids:
        node = by_id.get(i)
        out.append(f"{node.name} ({i})" if node is not None and node.name else str(i))
    return ", ".join(out)


# ─── save, show, compare ─────────────────────────────────────────────────────


def _parse_pairs(pairs: Sequence[str], option: str, what: str) -> dict[int, int]:
    out: dict[int, int] = {}
    for pair in pairs:
        left, sep, right = pair.partition("=")
        if not sep or not left.strip().isdecimal() or not right.strip().isdecimal():
            raise CliError(f"{option} {pair!r}: expected NODE={what}, two numbers", EXIT_USAGE)
        node, value = int(left), int(right)
        if node in out:
            raise CliError(f"{option} names node {node} twice", EXIT_USAGE)
        out[node] = value
    return out


@talents_app.command("save", short_help="Check a talent plan against the tables and save it.")
@_handled
def talents_save(
    name: PlanNameArg,
    tree: Annotated[int, typer.Option("--tree", help="The tree's id, as talents trees lists it.")],
    rank: Annotated[
        list[str] | None,
        typer.Option(
            "--rank",
            help="NODE=RANK, a node id as talents tree lists it and its rank. Repeat for more.",
        ),
    ] = None,
    entry: Annotated[
        list[str] | None,
        typer.Option(
            "--entry",
            help="NODE=ENTRY: the entry chosen on a choice node a --rank sets. Repeat for more.",
        ),
    ] = None,
    replace: ReplaceOpt = False,
    build: TalentsBuildOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """Check a talent plan against the build's tables and save it under the
    user data directory (never in the game folder). A plan the tables refuse
    (a node or entry the tree does not have, a rank above its maximum, more
    points than the tree's pool) is not saved (exit 1). Notes (a node whose
    prerequisite is not ranked, a gate not met) are shown and do not stop the
    save.

    \f
    JSON: TalentPlanReport."""
    _check_plan_name(name)
    ranks = _parse_pairs(rank or (), "--rank", "RANK")
    entries = _parse_pairs(entry or (), "--entry", "ENTRY")
    unranked = sorted(set(entries) - set(ranks))
    if unranked:
        raise CliError(
            f"--entry names node(s) {', '.join(map(str, unranked))}, which no --rank sets",
            EXIT_USAGE,
        )
    with _open_gamedata() as data:
        version, remarks = _talents_build(data, build, root, flavor)
        model = _talent_data(data, version)
    plan = talents.Plan(
        name=name,
        tree=tree,
        build=version,
        nodes=tuple(
            talents.PlanNode(node=node, rank=r, entry=entries.get(node))
            for node, r in ranks.items()
        ),
    )
    saved = talentstore.SavedPlan(saved_build=version, plan=plan)
    report = _plan_report(model, saved, None, remarks)
    if report.refused:
        if json_out:
            _emit(report)
        else:
            _say_plan(report, _words_for(model, tree), heading="Not saved: the tables refuse plan")
        raise CliError(f"plan {name} is refused by build {version}'s tables; nothing was saved")
    path = talentstore.PlanStore().save(saved, replace=replace)
    report = _plan_report(model, saved, path, remarks)
    if json_out:
        _emit(report)
        return
    _say_plan(report, _words_for(model, tree), heading="Saved talent plan")
    _say_notes(_standing_notes(report.notes, version, classic=bool(report.classic_points)), notes)


@talents_app.command("show", short_help="One saved talent plan, or every one, with its verdict.")
@_handled
def talents_show(
    name: Annotated[
        str | None,
        typer.Argument(metavar="NAME", help="A saved plan. Default: every saved plan."),
    ] = None,
    build: TalentsBuildOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """One saved talent plan checked against the build's tables, or every
    saved plan with its verdict; names each damaged file and then exits 1.
    A plan saved against another build also says what changed since, when
    that build's tables are in wowlab's cache.

    \f
    JSON: TalentPlanReport with NAME, else TalentsListReport."""
    store = talentstore.PlanStore()
    if name is not None:
        _check_plan_name(name)
        path = store.locate(name)
        one = store.read(path)
        with _open_gamedata() as data:
            version, remarks = _talents_build(data, build, root, flavor, [one.saved_build])
            model = _talent_data(data, version)
            before = (
                _cached_talent_data(data, one.saved_build) if one.saved_build != version else None
            )
        kept = [_TALENTS_IMPORTED.format(name=one.plan.name)] if one.plan.imported else []
        remarks = [*remarks, *kept]
        report = _plan_report(model, one, path, remarks, before=before)
        if json_out:
            _emit(report)
            return
        _say_plan(report, _words_for(model, one.plan.tree), heading="Talent plan", standing=kept)
        _say_notes(
            _standing_notes(report.notes, version, kept, classic=bool(report.classic_points)),
            notes,
        )
        return
    found, damaged = store.entries()
    summaries: list[TalentPlanSummary] = []
    version_used: str | None = None
    list_remarks: list[str] = []
    standing: list[str] = []
    if found:
        with _open_gamedata() as data:
            version_used, list_remarks = _talents_build(
                data, build, root, flavor, [s.saved_build for _, s in found]
            )
            model = _talent_data(data, version_used)
        standing = [_TALENTS_EXPORTED_ONLY.format(version=version_used), _TALENTS_IN_GAME]
        for _, s in found:
            result = talents.check(s.plan, model)
            tree = model.tree(s.plan.tree)
            strays = (
                sorted(n.node for n in s.plan.nodes if tree.node(n.node) is None)
                if tree is not None
                else []
            )
            summaries.append(
                TalentPlanSummary(
                    name=s.plan.name,
                    saved_build=s.saved_build,
                    origin="imported" if s.plan.imported else "typed",
                    tree=s.plan.tree,
                    ranked=sum(1 for n in s.plan.nodes if n.rank > 0),
                    spent=result.spent,
                    refused=not result.ok,
                    refusals=len(result.refusals),
                    notes=len(result.notes),
                    stray_nodes=strays,
                )
            )
    listing = TalentsListReport(
        directory=str(store.root),
        build=version_used,
        plans=summaries,
        damaged=damaged,
        remarks=[*list_remarks, *standing],
    )
    if json_out:
        _emit(listing)
    else:
        if not summaries and not damaged:
            _say(f"No saved talent plans (in {store.root}).")
        else:
            _say(f"Saved talent plans in {store.root}, checked against build {version_used}:")
        for item in summaries:
            verdict = (
                f"refused ({item.refusals})" if item.refused else "not refused"
            ) + f", {_plural(item.notes, 'note')}"
            if item.stray_nodes:
                gone = "node" if len(item.stray_nodes) == 1 else "nodes"
                verdict += f"; {gone} the tree no longer has: " + ", ".join(
                    str(n) for n in item.stray_nodes
                )
            _say(
                f"  {item.name}  tree {item.tree}, {_plural(item.ranked, 'node')} ranked, "
                f"{_plural(item.spent, 'point')}: {verdict}"
            )
        for remark in list_remarks:
            _say(remark)
        if standing:
            _say_notes(standing, notes)
    for bad in damaged:
        _note("wowlab: damaged talent plan file {}: {}", bad.file, bad.error)
    if damaged:
        raise typer.Exit(EXIT_ERROR)


def _ranked(plan: talents.Plan, names: dict[int, str | None]) -> dict[int, TalentNodeRank]:
    return {
        n.node: TalentNodeRank(node=n.node, name=names.get(n.node), rank=n.rank, entry=n.entry)
        for n in plan.nodes
        if n.rank > 0
    }


@talents_app.command("compare", short_help="Two saved talent plans side by side.")
@_handled
def talents_compare(
    a: Annotated[str, typer.Argument(metavar="A", help="A saved plan.")],
    b: Annotated[str, typer.Argument(metavar="B", help="Another saved plan.")],
    build: TalentsBuildOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """Two saved talent plans side by side, both checked against one build's
    tables: the nodes both rank alike, and the nodes they rank differently.

    \f
    JSON: TalentsCompareReport."""
    _check_plan_name(a)
    _check_plan_name(b)
    store = talentstore.PlanStore()
    path_a, path_b = store.locate(a), store.locate(b)
    first, second = store.read(path_a), store.read(path_b)
    with _open_gamedata() as data:
        version, remarks = _talents_build(
            data, build, root, flavor, [first.saved_build, second.saved_build]
        )
        model = _talent_data(data, version)
    ra = _plan_report(model, first, path_a)
    rb = _plan_report(model, second, path_b)
    names = {n.node: n.name for n in [*ra.nodes, *rb.nodes]}
    in_a, in_b = _ranked(first.plan, names), _ranked(second.plan, names)
    same: list[TalentNodeRank] = []
    different: list[TalentNodeDifference] = []
    for node in dict.fromkeys([*in_a, *in_b]):
        na, nb = in_a.get(node), in_b.get(node)
        if na is not None and na == nb:
            same.append(na)
        else:
            different.append(TalentNodeDifference(node=node, name=names.get(node), a=na, b=nb))
    report = TalentsCompareReport(
        build=version,
        a=ra,
        b=rb,
        same_tree=first.plan.tree == second.plan.tree,
        same=same,
        different=different,
        remarks=list(remarks),
    )
    if json_out:
        _emit(report)
        return

    def side(n: TalentNodeRank | None) -> str:
        if n is None:
            return "rank 0"
        entry = f", entry {n.entry}" if n.entry is not None else ""
        return f"rank {n.rank}{entry}"

    _say(f"Talent plans {ra.name} | {rb.name}, checked against build {version}")
    if report.same_tree:
        _say(f"  tree:      {ra.tree_label or ra.tree}")
    else:
        _say(f"  trees:     {ra.tree} | {rb.tree} (different trees)")

    def points(r: TalentPlanReport) -> str:
        sides = " / ".join(f"{p.spent} {p.label}" for p in r.classic_points)
        return f"{r.spent} ({sides})" if sides else str(r.spent)

    _say(f"  points:    {points(ra)} | {points(rb)}")
    _say(f"  same rank on {_plural(len(same), 'node')}:")
    for n in same:
        _say(f"    {n.name or 'unnamed'} (node {n.node}): {side(n)}")
    if different:
        _say(f"  different on {_plural(len(different), 'node')}:")
    for d in different:
        _say(f"    {d.name or 'unnamed'} (node {d.node}): {side(d.a)} | {side(d.b)}")
    for r in (ra, rb):
        verdict = f"refused ({_plural(len(r.refusals), 'reason')})" if r.refused else "not refused"
        _say(f"  {r.name}: {verdict}, {_plural(len(r.notes), 'note')}")
        _say_findings(r.refusals, r.notes, _words_for(model, r.tree), "    ")
    for remark in remarks:
        _say(remark)
    _say_notes(
        _standing_notes(
            [*ra.notes, *rb.notes],
            version,
            classic=bool(ra.classic_points or rb.classic_points),
        ),
        notes,
    )


# ─── import-char ─────────────────────────────────────────────────────────────


def _class_tree(record: labaddon.CharDB, who: str) -> tuple[int, labaddon.TraitTree]:
    """The record's class talent config id and its one tree, or a CliError
    with the addon's reason."""
    nothing = f"{who}: nothing to import"
    section = record.talents.class_ if record.talents is not None else None
    if section is None:
        raise CliError(
            f"{nothing}: the class talent record is {labaddon.NOT_IN_FILE}; nothing was saved"
        )
    if isinstance(section, labaddon.AbsentSection):
        raise CliError(
            f"{nothing}: class talents are absent, with the addon's reason: {section.absent}; "
            "nothing was saved"
        )
    config = section.config
    if isinstance(config, labaddon.AbsentConfig):
        raise CliError(
            f"{nothing}: the class talent config is absent, with the addon's reason: "
            f"{config.absent}; nothing was saved"
        )
    if len(config.trees) != 1:
        raise CliError(
            f"{who}: cannot be imported: the class talent config holds "
            f"{_plural(len(config.trees), 'tree')}, and wowlab imports a config of one tree; "
            "nothing was saved"
        )
    return config.id, config.trees[0]


def _spec_class(
    data: gamedata.GameData, build: str, spec_id: int
) -> tuple[int | None, str | None, str | None]:
    """The class the cached specialization table gives `spec_id`, its name
    from the cached class table, and why either is missing (None when both
    are there); never downloads."""
    try:
        rows = gamedata.cached_rows("ChrSpecialization", build, cache_dir=data.cache_dir)
        if rows is None:
            return None, None, _TALENTS_NO_NAMES.format(version=build, table="specialization")
        class_id: int | None = None
        for row in rows:
            if row.get("ID") == str(spec_id):
                value = (row.get("ClassID") or "").strip()
                class_id = int(value) if value.isdecimal() else None
                break
        if class_id is None:
            return None, None, _TALENTS_SPEC_UNKNOWN.format(spec=spec_id, version=build)
        classes = gamedata.cached_rows("ChrClasses", build, cache_dir=data.cache_dir)
        if classes is None:
            return class_id, None, _TALENTS_NO_NAMES.format(version=build, table="class")
        for row in classes:
            if row.get("ID") == str(class_id):
                name = (row.get("Name_lang") or "").strip() or None
                return class_id, name, None
        return class_id, None, f"Class {class_id} is not in build {build}'s class table."
    except (ValueError, OSError, gamedata.GameDataError) as exc:
        return None, None, f"The class is not named: the cached tables cannot be read ({exc})."


@talents_app.command(
    "import-char", short_help="Save a character's recorded class talents as a plan."
)
@_handled
def talents_import_char(
    name: PlanNameArg,
    character: CharacterOpt = None,
    account: AccountOpt = None,
    replace: ReplaceOpt = False,
    build: TalentsBuildOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """Save a character's class talents, as the lab-addon recorded them at
    its last logout or /reload, as a plan under the user data directory
    (never in the game folder). Reads the character's WowLab.lua (read
    only); without --character, the one written last. A character with no
    recorded class talents gets the addon's reason (exit 1). The plan is
    checked like `talents save`: one the tables refuse is not saved (exit
    1); a node the tables lack is noted, not refused.

    \f
    JSON: TalentsImportReport."""
    _check_plan_name(name)
    _, chosen, lay = _open(root, flavor)
    acct = _select_account(lay, account)
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    target, how, tie = _lab_char_file(acct, files, character)
    who = f"{target.realm_folder}/{target.character_folder}"
    record = _listed(labaddon.read_char, lay, target.path)
    config_id, tree = _class_tree(record, f"{who}{_picked_words(how, tie)}")
    client = labaddon.client_build(record)
    spec = record.spec
    spec_id = spec.id if isinstance(spec, labaddon.Spec) else None
    with _open_gamedata() as data:
        version, remarks = _talents_build(data, build, root, flavor)
        model = _talent_data(data, version)
        class_id, class_name, class_absent = (
            _spec_class(data, version, spec_id)
            if spec_id is not None
            else (None, None, "The record holds no spec, so the class is not named.")
        )
    try:
        plan = talents.plan_from_config(
            tree, name=name, build=version, level=dressing.level_of(record)
        )
    except ValidationError as exc:
        raise CliError(
            f"{who}: the class talent record cannot be read as a plan "
            f"({exc.errors()[0]['msg']}); nothing was saved"
        ) from None
    standing = [_TALENTS_IMPORTED.format(name=name)]
    if class_id is not None:
        standing.append(_TALENTS_CLASS_FROM_SPEC.format(spec=spec_id))
    if class_absent is not None:
        remarks.append(class_absent)
    remarks.extend(standing)
    saved = talentstore.SavedPlan(saved_build=version, recorded_client_build=client, plan=plan)
    report = _plan_report(model, saved, None, remarks)
    path: Path | None = None
    if not report.refused:
        path = talentstore.PlanStore().save(saved, replace=replace)
        report = _plan_report(model, saved, path, remarks)
    out = TalentsImportReport(
        flavor_folder=chosen.folder,
        account=acct.folder,
        character=who,
        chosen_by=how,
        file=target.path,
        mtime_ns=target.mtime_ns,
        config_id=config_id,
        recorded_client_build=client,
        spec_id=spec_id,
        class_id=class_id,
        class_name=class_name,
        class_absent=class_absent,
        saved=path is not None,
        plan=report,
    )
    if json_out:
        _emit(out)
    else:
        _say(f"Character: {who} in account {acct.folder}{_picked_words(how, tie)}")
        _say(f"File: {target.path}")
        _say(f"Written: {_local_time(target.mtime_ns)} (the file's modification time)")
        if class_id is not None:
            _say(f"Class: {class_name or 'unnamed'} ({class_id})")
        heading = (
            "Imported talent plan" if path is not None else "Not saved: the tables refuse plan"
        )
        _say_plan(report, _words_for(model, plan.tree), heading=heading, standing=standing)
        _say_notes(
            _standing_notes(report.notes, version, standing, classic=bool(report.classic_points)),
            notes,
        )
    if path is None:
        raise CliError(f"plan {name} is refused by build {version}'s tables; nothing was saved")


# ─── decode ──────────────────────────────────────────────────────────────────

_TALENTS_DECODE_HASH = (
    "The string's tree hash is shown, not checked: the game refuses a string whose hash is "
    "not zero and does not match its tree, but wowlab cannot compute the hash, so a string "
    "made for another build of the tree may decode here to other talents than the game "
    "would read."
)
_TALENTS_DECODE_CLASS = (
    "The class is the one the build's specialization table gives the string's "
    "specialization {spec}."
)
_TALENTS_DECODE_ORDER = "Talents are read in the order of build {version}'s tree, by node id."
_TALENTS_DECODE_UNSEEN = "{what} has not been seen in a loadout string yet [verify]."
_TALENTS_DECODE_FULL = (
    "A talent at full rank carries no rank in the string, and the string does not name its "
    "game version (its tree hash does not cover maximum ranks either): the rank shown is "
    "build {version}'s maximum."
)
_TALENTS_DECODE_TREE_UNKNOWN = (
    "wowlab cannot tell whether tree {tree} belongs to specialization {spec}'s class; if it "
    "does not, the talents below are wrong."
)
_TALENTS_DECODE_TREE_SEEN = (
    "Tree {tree} is the class tree {who} records with specialization {other}, of the same class."
)
_TALENTS_DECODE_TIERED = (
    "{name} has several entries and is a tiered talent in the tables, its ranks spread over "
    "them [verify]; the plan check reads a talent of several entries as a choice of one, so "
    "its verdict on this talent may be wrong."
)
_TALENTS_DECODE_PLAN = "loadout string"
# Longer than this, a pasted string is handed on unstripped: the decoder
# refuses it by its length before reading a character.
_TALENTS_DECODE_STRIP = talentstring.MAX_CHARS * 4


class TalentsDecodeReport(_Out):
    """`wowlab talents decode STRING --json`. The header always; with
    `--tree`, the build whose tables placed the talents, each selected node
    with its rank (`nodes`; `full` when the string gave no rank and the
    build's maximum is shown), the string read as a plan and checked
    (`plan`; granted nodes are not in it), and `tree_check`: `seen` when a
    character of the install records the tree with a specialization of the
    string's class, `unknown` when nothing tells (`tree_check_words` says
    so). Without `--tree` those are None and `nodes` is empty. `records` are
    the selected positions as the string holds them (`position` 0 is the
    tree's first node in its order)."""

    version: int
    spec_id: int
    tree_hash: str
    hash_zero: bool
    positions: int
    records: list[talentstring.Record]
    tree: int | None
    build: str | None
    class_id: int | None
    class_name: str | None
    tree_check: Literal["seen", "unknown"] | None
    tree_check_words: str | None
    nodes: list[talentstring.AppliedNode]
    plan: TalentPlanReport | None
    remarks: list[str]


def _decoded_record_words(record: talentstring.Record) -> str:
    if not record.purchased:
        rank = "granted by the game, not counted"
    elif record.ranks is None:
        rank = "full rank"
    else:
        rank = f"rank {record.ranks}"
    entry = f", entry {record.entry_index + 1}" if record.entry_index is not None else ""
    return f"position {record.position + 1}: {rank}{entry}"


def _recorded_class_trees(root: Path | None, flavor: str | None) -> list[tuple[str, int, int]]:
    """Each character of the install whose lab-addon record holds a spec
    and a class talent config of one tree: its label, spec and tree. Empty
    when no install or flavor is found; never raises for a record."""
    try:
        _, _, lay = _open(root, flavor)
        rows = labaddon.read_all(lay)
    except (CliError, OSError, install.InstallNotFoundError):
        return []
    out: list[tuple[str, int, int]] = []
    for row in rows:
        record = row.record
        if record is None:
            continue
        spec = record.spec
        section = record.talents.class_ if record.talents is not None else None
        if not isinstance(spec, labaddon.Spec) or spec.id is None:
            continue
        if not isinstance(section, labaddon.ClassTalents):
            continue
        config = section.config
        if isinstance(config, labaddon.TraitConfig) and len(config.trees) == 1:
            out.append((f"{row.realm_folder}/{row.label}", spec.id, config.trees[0].id))
    return out


def _check_tree_class(
    data: gamedata.GameData,
    version: str,
    spec_id: int,
    class_id: int | None,
    tree_id: int,
    recorded: Sequence[tuple[str, int, int]],
) -> tuple[Literal["seen", "unknown"], str]:
    """Whether the install's records tie `tree_id` to the string's class:
    `seen` and the line saying so; `unknown` and the warning; a CliError
    when a record of the same class has another tree, or one of another
    class has this one."""
    classes: dict[int, int | None] = {}

    def class_of(spec: int) -> int | None:
        if spec not in classes:
            classes[spec] = _spec_class(data, version, spec)[0]
        return classes[spec]

    def same(spec: int) -> bool:
        return spec == spec_id or (class_id is not None and class_of(spec) == class_id)

    for who, spec, tree in recorded:
        if tree == tree_id and same(spec):
            return "seen", _TALENTS_DECODE_TREE_SEEN.format(tree=tree_id, who=who, other=spec)
    for who, spec, tree in recorded:
        if tree != tree_id and same(spec):
            raise CliError(
                f"tree {tree_id} is not the string's class tree: {who} records tree {tree} "
                f"with specialization {spec}, of the same class (--tree {tree} reads it)"
            )
        other = class_of(spec) if class_id is not None else None
        if tree == tree_id and other is not None and other != class_id:
            raise CliError(
                f"tree {tree_id} is another class's: {who} records it with specialization "
                f"{spec} (class {other}), and the string's specialization {spec_id} is "
                f"class {class_id}"
            )
    return "unknown", _TALENTS_DECODE_TREE_UNKNOWN.format(tree=tree_id, spec=spec_id)


def _unseen_kinds(
    slots: Sequence[talentstring.SlotNode], applied: Sequence[talentstring.AppliedNode]
) -> str | None:
    """The `[verify]` sentence for the kinds of node no captured string has
    held, when this tree or string has one."""
    kinds: list[str] = []
    if any(s.choice for s in slots):
        kinds.append("a choice talent")
    if any(s.tiered for s in slots):
        kinds.append("a talent of several ranks spread over entries")
    if any(n.granted for n in applied):
        kinds.append("a talent the game grants")
    if not kinds:
        return None
    what = kinds[0] if len(kinds) == 1 else ", ".join(kinds[:-1]) + " or " + kinds[-1]
    return _TALENTS_DECODE_UNSEEN.format(what=what[0].upper() + what[1:])


def _say_decoded(
    report: TalentsDecodeReport,
    plan: TalentPlanReport,
    words: _TalentWords,
    standing: Sequence[str],
    maxima: Mapping[int, int | None],
) -> None:
    """The --tree text. `maxima` is each node's maximum as the decoder
    reads it (a tiered node's is the sum of its entries'), not the plan
    check's."""
    tree = plan.tree_label or f"tree {plan.tree}"
    _say(f"Tree: {tree} (build {plan.build})")
    if report.tree_check_words is not None:
        _say(_player_copy(report.tree_check_words))
    _say(f"Talents selected: {len(report.nodes)}")
    for n in report.nodes:
        name = words.names.get(n.node)
        label = f"{name} (node {n.node})" if name else f"node {n.node}"
        if n.granted:
            _say(f"  {label}: granted by the game, not counted")
            continue
        most = maxima.get(n.node)
        if n.full:
            _say(f"  {label}: rank {n.rank}/{n.rank} (full: build {plan.build}'s maximum)")
        else:
            shown = f"/{most}" if most is not None else ""
            _say(f"  {label}: rank {n.rank}{shown}")
    pool = f" of {plan.pool}" if plan.pool is not None else ""
    sides = (
        " (" + " / ".join(f"{p.spent} {p.label}" for p in plan.classic_points) + ")"
        if plan.classic_points
        else ""
    )
    _say(f"Points: {plan.spent}{pool} spent{sides}")
    verdict = (
        f"refused ({_plural(len(plan.refusals), 'reason')})" if plan.refused else "not refused"
    )
    _say(f"Verdict: {verdict}, {_plural(len(plan.notes), 'note')}")
    _say_findings(plan.refusals, plan.notes, words, "  ")
    for remark in report.remarks:
        if remark not in standing:
            _say(_player_copy(remark))


@talents_app.command("decode", short_help="Read a talent loadout string.")
@_handled
def talents_decode(
    string: Annotated[
        str,
        typer.Argument(metavar="STRING", help="The loadout string, as the game exports it."),
    ],
    tree_id: Annotated[
        str | None,
        typer.Option(
            "--tree",
            metavar="ID",
            help="The class's talent tree (talents trees lists them): names each talent "
            "the string selects and checks the result like a plan.",
        ),
    ] = None,
    build: TalentsBuildOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """Read a talent loadout string: its format version, its specialization
    and, with --tree, each talent it selects at its rank, checked against the
    tables like a saved plan. A tree that a character of the install records
    for another class, or a character of the same class records instead, is
    refused. Nothing is saved and nothing reaches the game. A string that is
    not a loadout string wowlab can read is refused with the reason (exit 1).

    \f
    JSON: TalentsDecodeReport."""
    pasted = string if len(string) > _TALENTS_DECODE_STRIP else string.strip()
    try:
        loadout = talentstring.decode(pasted)
    except talentstring.LoadoutStringError as exc:
        raise CliError(f"not read as a loadout string: {exc}") from None
    wanted: int | None = None
    if tree_id is not None:
        try:
            wanted = int(tree_id)
        except ValueError:
            raise CliError(
                f"{tree_id!r} is not a tree id (a number, as talents trees lists)", EXIT_USAGE
            ) from None
    head = loadout.header
    standing = [_TALENTS_DECODE_HASH]
    remarks: list[str] = []
    applied: list[talentstring.AppliedNode] = []
    plan_report: TalentPlanReport | None = None
    version: str | None = None
    tree: talents.TalentTree | None = None
    model: talents.TalentData | None = None
    class_id: int | None = None
    class_name: str | None = None
    tree_check: Literal["seen", "unknown"] | None = None
    tree_words: str | None = None
    maxima: dict[int, int | None] = {}
    if wanted is not None:
        with _open_gamedata() as data:
            version, remarks = _talents_build(data, build, root, flavor)
            model = _talent_data(data, version)
            class_id, class_name, class_absent = _spec_class(data, version, head.spec_id)
            tree = _tree_or_fail(model, str(wanted))
            tree_check, tree_words = _check_tree_class(
                data,
                version,
                head.spec_id,
                class_id,
                tree.id,
                _recorded_class_trees(root, flavor),
            )
        slots = talentstring.nodes_from_tables(tree)
        maxima = {slot.id: slot.max_ranks for slot in slots}
        try:
            applied = talentstring.apply(loadout, slots)
        except talentstring.LoadoutStringError as exc:
            raise CliError(
                f"the string does not fit tree {tree.id} of build {version}: {exc}"
            ) from None
        if class_absent is not None:
            remarks.append(class_absent)
        else:
            standing.append(_TALENTS_DECODE_CLASS.format(spec=head.spec_id))
        if any(n.full for n in applied):
            remarks.append(_TALENTS_DECODE_FULL.format(version=version))
        by_slot = {s.id: s for s in slots}
        names = {n.id: n.name for n in tree.nodes}
        for n in applied:
            if n.rank > 0 and by_slot[n.node].tiered:
                remarks.append(
                    _TALENTS_DECODE_TIERED.format(name=names.get(n.node) or f"node {n.node}")
                )
        standing.append(_TALENTS_DECODE_ORDER.format(version=version))
        unseen = _unseen_kinds(slots, applied)
        if unseen is not None:
            standing.append(unseen)
        plan = talents.Plan(
            name=_TALENTS_DECODE_PLAN,
            tree=tree.id,
            build=version,
            nodes=tuple(
                talents.PlanNode(node=n.node, rank=n.rank, entry=n.entry)
                for n in applied
                if n.rank > 0
            ),
        )
        saved = talentstore.SavedPlan(saved_build=version, recorded_client_build=None, plan=plan)
        plan_report = _plan_report(model, saved, None, [*remarks, *standing])
    report = TalentsDecodeReport(
        version=head.version,
        spec_id=head.spec_id,
        tree_hash=head.tree_hash,
        hash_zero=head.hash_zero,
        positions=loadout.positions,
        records=list(loadout.records),
        tree=tree.id if tree is not None else None,
        build=version,
        class_id=class_id,
        class_name=class_name,
        tree_check=tree_check,
        tree_check_words=tree_words,
        nodes=applied,
        plan=plan_report,
        remarks=[*remarks, *standing],
    )
    if json_out:
        _emit(report)
        return
    _say(f"Loadout string: format version {head.version}, specialization {head.spec_id}")
    if class_id is not None:
        _say(f"Class: {class_name or 'unnamed'} ({class_id}), from the string's specialization")
    zero = " (all zero: the game skips its tree check)" if head.hash_zero else ""
    _say(f"Tree hash: {head.tree_hash}{zero}")
    if plan_report is None or model is None or version is None:
        _say(f"Talents selected: {len(loadout.records)}")
        for record in loadout.records:
            _say(f"  {_decoded_record_words(record)}")
        _say("--tree ID names them (talents trees lists the trees).")
        _say_notes(standing, notes)
        return
    words = _words_for(model, plan_report.tree)
    _say_decoded(report, plan_report, words, standing, maxima)
    _say_notes(
        _standing_notes(
            plan_report.notes, version, standing, classic=bool(plan_report.classic_points)
        ),
        notes,
    )


# ─── char: the Character page's Talents panel ────────────────────────────────

_TALENTS_CHAR_READ = (
    "The talents are the class talents the lab-addon recorded at the character's last logout "
    "or /reload, not changes made since; the loadout string is the one the game exported then."
)
_TALENTS_CHAR_UNNAMED = (
    "The talents are not named: build {version}'s spell name table is not in wowlab's cache "
    "(--fetch downloads it)."
)
_TALENTS_CHAR_MISSING = (
    "The talent tree is not drawn: build {version}'s talent tables are not in wowlab's cache "
    "({tables} missing); --fetch downloads them."
)
_TALENTS_CHAR_NO_TREE = "Tree {tree} is not in build {version}'s tables, so it is not drawn."
_TALENTS_CHAR_AGREES = "The loadout string holds the same ranks as the recorded talents."
_TALENTS_CHAR_DIFFERS = (
    "The loadout string and the recorded talents differ on {nodes}. Both were recorded "
    "together, so wowlab may be misreading a granted rank, a change not yet applied, or a "
    "choice [verify]."
)
_TALENTS_CHAR_SPEC = (
    "The loadout string is for specialization {spec}, and the record holds specialization "
    "{held}: the game would not import it for this specialization."
)
_TALENTS_CHAR_CLIENT = (
    "The talents were recorded by client {client}; the tree and maximum ranks are build "
    "{version}'s, so a rank the tables refuse may be the build change, not the character."
)
_TALENTS_CHAR_UNREAD = "The loadout string is not read: {why}."
_TALENTS_CHAR_PLAN = "recorded talents"
_FULL_BUILD = re.compile(r"[0-9]+(\.[0-9]+){3}")
# At most this many differing nodes are named in the loadout check's words.
_TALENTS_CHAR_SHOWN = 8


class TalentsCharReport(_Out):
    """`wowlab talents char --json`: one character's recorded class talents,
    for the Character page's Talents panel. `absent` says why the record
    holds none (the talent fields below it are then None or empty).
    `loadout` is the export string as recorded and `loadout_absent` why
    there is none; `loadout_check` is `agrees` when the string decodes to
    the recorded ranks, `differs` when it does not (`loadout_words` says
    where), `unread` when it does not decode (`loadout_words` says why).
    `tree` is the class tree from `build`'s tables, to draw from each
    node's `pos_x`/`pos_y` and the `edges`, and `plan` the recorded talents
    checked against those tables; both are None when the talent tables are
    not cached (`tables_missing`, which `--fetch` downloads) or lack the
    tree. `plans` are the saved plans on the same tree, checked against
    `build`, to lay over it; `damaged` the plan files that cannot be read."""

    flavor_folder: str
    account: str
    character: str  # "<realm folder>/<character folder>"
    chosen_by: Literal["--character", "latest"]
    file: str  # relative to the flavor folder
    mtime_ns: int
    recorded_client_build: str | None
    level: int | None
    spec_id: int | None
    class_id: int | None
    class_name: str | None
    class_absent: str | None
    absent: str | None
    config_id: int | None
    tree_id: int | None
    loadout: str | None
    loadout_absent: str | None
    loadout_check: Literal["agrees", "differs", "unread"] | None
    loadout_words: str | None
    build: str
    tables_missing: list[str]
    tree: TalentsTreeReport | None
    plan: TalentPlanReport | None
    plans: list[TalentPlanReport]
    damaged: list[talentstore.DamagedPlan]
    remarks: list[str]


def _char_class_tree(record: labaddon.CharDB) -> tuple[int, labaddon.TraitTree] | str:
    """The record's class talent config id and its one tree, or why there
    is none (as `_class_tree` says it, without refusing)."""
    section = record.talents.class_ if record.talents is not None else None
    if section is None:
        return f"the class talent record is {labaddon.NOT_IN_FILE}"
    if isinstance(section, labaddon.AbsentSection):
        return f"class talents are absent, with the addon's reason: {section.absent}"
    config = section.config
    if isinstance(config, labaddon.AbsentConfig):
        return f"the class talent config is absent, with the addon's reason: {config.absent}"
    if len(config.trees) != 1:
        return (
            f"the class talent config holds {_plural(len(config.trees), 'tree')}, and wowlab "
            "reads a config of one tree"
        )
    return config.id, config.trees[0]


def _char_export(record: labaddon.CharDB) -> tuple[str | None, str | None]:
    """The recorded export string, or why there is none."""
    section = record.talents.class_ if record.talents is not None else None
    if not isinstance(section, labaddon.ClassTalents):
        return None, None
    if section.export:
        return section.export, None
    if section.export == "":
        return None, "the game returned an empty string"
    if section.export_absent is not None:
        return None, f"absent, with the addon's reason: {section.export_absent}"
    return None, "the game did not return one"


def _char_loadout_check(
    export: str, tree: labaddon.TraitTree, spec_id: int | None
) -> tuple[Literal["agrees", "differs", "unread"], str]:
    """Whether the recorded export string, placed on the recorded tree's own
    nodes (no table needed), is for the recorded spec and holds the recorded
    purchased ranks and chosen entries.

    The string counts ranks bought, so the record's side is
    `ranks_purchased` (`active_rank` when the record lacks it); a node the
    string marks granted by the game is left out on both sides. A chosen
    entry is compared when both sides name one."""
    try:
        loadout = talentstring.decode(export)
        applied = talentstring.apply(loadout, talentstring.nodes_from_record(tree))
    except talentstring.LoadoutStringError as exc:
        return "unread", _TALENTS_CHAR_UNREAD.format(why=exc)
    spec = loadout.header.spec_id
    if spec_id is not None and spec != spec_id:
        return "differs", _TALENTS_CHAR_SPEC.format(spec=spec, held=spec_id)
    granted = {n.node for n in applied if n.granted}
    from_string = {n.node: (n.rank, n.entry) for n in applied if not n.granted and n.rank > 0}
    recorded: dict[int, tuple[int, int | None]] = {}
    for n in tree.nodes:
        bought = n.ranks_purchased if n.ranks_purchased is not None else n.active_rank
        if n.id not in granted and bought is not None and bought > 0:
            recorded[n.id] = (bought, n.active_entry or None)

    def same(node: int) -> bool:
        a, b = from_string.get(node), recorded.get(node)
        if a is None or b is None:
            return a is b
        return a[0] == b[0] and (a[1] is None or b[1] is None or a[1] == b[1])

    differ = sorted(n for n in set(from_string) | set(recorded) if not same(n))
    if differ:
        named = ", ".join(f"node {n}" for n in differ[:_TALENTS_CHAR_SHOWN])
        more = len(differ) - _TALENTS_CHAR_SHOWN
        tail = f" and {more} more" if more > 0 else ""
        return "differs", _TALENTS_CHAR_DIFFERS.format(nodes=named + tail)
    return "agrees", _TALENTS_CHAR_AGREES


def _char_talent_data(
    data: gamedata.GameData, version: str, fetch: bool
) -> tuple[talents.TalentData | None, list[str]]:
    """`version`'s talent trees, named when the spell name table is there,
    and the tables the cache lacks. Without `fetch` nothing is downloaded:
    a missing talent table leaves no trees."""
    if fetch:
        return _talent_data(data, version), []
    _check_table_key(data, talents.TABLES[0], version)
    try:
        missing = gamedata.missing_tables(
            (*talents.TABLES, talents.NAME_TABLE), version, cache_dir=data.cache_dir
        )
    except ValueError as exc:
        raise CliError(str(exc), EXIT_USAGE) from exc
    if any(t in missing for t in talents.TABLES):
        return None, missing
    return _talent_data(data, version, names=not missing), missing


class _CharTalents(NamedTuple):
    tree: TalentsTreeReport | None
    plan: TalentPlanReport | None
    plans: list[TalentPlanReport]
    standing: list[str]


def _char_on_tree(
    model: talents.TalentData,
    tree: talents.TalentTree,
    saved: talentstore.SavedPlan,
    others: Sequence[tuple[Path, talentstore.SavedPlan]],
    befores: Mapping[str, talents.TalentData | str],
) -> _CharTalents:
    """The tree laid out, the recorded talents checked on it, and each saved
    plan on the same tree checked against the same build."""
    layout, standing = _tree_report(tree, model.build, [])
    overlays = [
        _plan_report(model, one, path, before=befores.get(one.saved_build))
        for path, one in others
        if one.plan.tree == tree.id
    ]
    return _CharTalents(layout, _plan_report(model, saved, None), overlays, standing)


@talents_app.command("char", short_help="A character's recorded talents on its talent tree.")
@_handled
def talents_char(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    fetch: Annotated[
        bool,
        typer.Option(
            "--fetch",
            help="Download the talent tables wowlab's cache lacks. Without it nothing is "
            "downloaded, and the tree is shown only when its tables are already there.",
        ),
    ] = False,
    build: TalentsBuildOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """A character's class talents as the lab-addon recorded them at its
    last logout or /reload: the talent tree from the build's tables with
    each recorded rank, the loadout string the game exported then, checked
    against the recorded ranks, and the saved talent plans on the same
    tree. Reads the character's WowLab.lua (read only); without
    --character, the one written last. Saves nothing and changes nothing in
    the game.

    \f
    JSON: TalentsCharReport."""
    _, chosen, lay = _open(root, flavor)
    acct = _select_account(lay, account)
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    target, how, tie = _lab_char_file(acct, files, character)
    who = f"{target.realm_folder}/{target.character_folder}"
    record = _listed(labaddon.read_char, lay, target.path)
    client = labaddon.client_build(record)
    level = dressing.level_of(record)
    spec = record.spec
    spec_id = spec.id if isinstance(spec, labaddon.Spec) else None
    found = _char_class_tree(record)
    loadout, loadout_absent = _char_export(record)
    remarks: list[str] = []
    standing = [_TALENTS_CHAR_READ, _TALENTS_RANK_CAVEAT]
    model: talents.TalentData | None = None
    missing: list[str] = []
    others: list[tuple[Path, talentstore.SavedPlan]] = []
    damaged: list[talentstore.DamagedPlan] = []
    befores: dict[str, talents.TalentData | str] = {}
    with _open_gamedata() as data:
        version, build_remarks = _talents_build(data, build, root, flavor)
        remarks.extend(build_remarks)
        class_id, class_name, class_absent = (
            _spec_class(data, version, spec_id)
            if spec_id is not None
            else (None, None, "The record holds no spec, so the class is not named.")
        )
        if not isinstance(found, str):
            model, missing = _char_talent_data(data, version, fetch)
            if model is not None:
                others, damaged = talentstore.PlanStore().entries()
                for _, one in others:
                    if one.plan.tree == found[1].id and one.saved_build != version:
                        befores.setdefault(
                            one.saved_build, _cached_talent_data(data, one.saved_build)
                        )
    if class_id is not None:
        standing.append(_TALENTS_CLASS_FROM_SPEC.format(spec=spec_id))
    elif class_absent is not None:
        remarks.append(class_absent)
    config_id: int | None = None
    tree_id: int | None = None
    check: Literal["agrees", "differs", "unread"] | None = None
    check_words: str | None = None
    drawn = _CharTalents(None, None, [], [])
    if not isinstance(found, str):
        config_id, recorded = found
        tree_id = recorded.id
        # The plan carries the recording client's build, so the check notes a
        # build other than the tables' (`build_differs`).
        stamped = client if client is not None and _FULL_BUILD.fullmatch(client) else version
        if labaddon.older_client(client, version) or labaddon.older_client(version, client):
            remarks.append(_TALENTS_CHAR_CLIENT.format(client=client, version=version))
        try:
            plan = talents.plan_from_config(
                recorded, name=_TALENTS_CHAR_PLAN, build=stamped, level=level
            )
        except ValidationError as exc:
            raise CliError(
                f"{who}: the class talent record cannot be read ({exc.errors()[0]['msg']})"
            ) from None
        if loadout is not None:
            check, check_words = _char_loadout_check(loadout, recorded, spec_id)
        tree = model.tree(tree_id) if model is not None else None
        if model is None:
            lacking = ", ".join(t for t in missing if t in talents.TABLES)
            remarks.append(_TALENTS_CHAR_MISSING.format(version=version, tables=lacking))
        elif tree is None:
            remarks.append(_TALENTS_CHAR_NO_TREE.format(tree=tree_id, version=version))
        else:
            if missing:
                remarks.append(_TALENTS_CHAR_UNNAMED.format(version=version))
            saved = talentstore.SavedPlan(
                saved_build=version, recorded_client_build=client, plan=plan
            )
            drawn = _char_on_tree(model, tree, saved, others, befores)
            # The side-by-side and tables-only remarks are `_standing_notes`'.
            said = (_TALENTS_CLASSIC, _TALENTS_EXPORTED_ONLY.format(version=version))
            standing.extend(s for s in drawn.standing if s not in standing and s not in said)
    # Every standing remark the text output keeps for --notes, in the report
    # too: the panel shows them all (the tables-only, in-game and
    # side-by-side remarks, and what each note leaves unconfirmed).
    said_all = _standing_notes(
        drawn.plan.notes if drawn.plan is not None else [],
        version,
        standing,
        classic=bool(drawn.tree is not None and drawn.tree.classic_trees),
    )
    report = TalentsCharReport(
        flavor_folder=chosen.folder,
        account=acct.folder,
        character=who,
        chosen_by=how,
        file=target.path,
        mtime_ns=target.mtime_ns,
        recorded_client_build=client,
        level=level,
        spec_id=spec_id,
        class_id=class_id,
        class_name=class_name,
        class_absent=class_absent,
        absent=found if isinstance(found, str) else None,
        config_id=config_id,
        tree_id=tree_id,
        loadout=loadout,
        loadout_absent=loadout_absent,
        loadout_check=check,
        loadout_words=check_words,
        build=version,
        tables_missing=missing,
        tree=drawn.tree,
        plan=drawn.plan,
        plans=drawn.plans,
        damaged=damaged,
        remarks=[*remarks, *said_all],
    )
    if json_out:
        _emit(report)
    else:
        _say(f"Character: {who} in account {acct.folder}{_picked_words(how, tie)}")
        _say(f"File: {target.path}")
        _say(f"Written: {_local_time(target.mtime_ns)} (the file's modification time)")
        _say_char_talents(report, model)
        for remark in remarks:
            _say(_player_copy(remark))
        _say_notes(said_all, notes)
    for bad in damaged:
        _note("wowlab: damaged talent plan file {}: {}", bad.file, bad.error)


def _say_char_talents(report: TalentsCharReport, model: talents.TalentData | None) -> None:
    """The text of `talents char` after the character's own lines."""
    if report.class_id is not None:
        _say(f"Class: {report.class_name or 'unnamed'} ({report.class_id})")
    if report.absent is not None:
        _say(f"No class talents: {report.absent}.")
        return
    if report.loadout is not None:
        _say(f"Loadout string: {report.loadout}")
        if report.loadout_words is not None:
            _say(f"  {_player_copy(report.loadout_words)}")
    elif report.loadout_absent is not None:
        _say(f"Loadout string: {report.loadout_absent}")
    if report.plan is not None and model is not None:
        _say_plan(report.plan, _words_for(model, report.plan.tree), heading="The")
    elif report.tree_id is not None:
        _say(f"Talent tree {report.tree_id}: not drawn (see below)")
    if report.plans:
        names = ", ".join(p.name for p in report.plans)
        _say(f"Saved plans on this tree: {names} (talents show NAME shows one)")
