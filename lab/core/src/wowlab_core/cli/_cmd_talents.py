"""`wowlab talents`: trees, tree, save, show, compare and import-char
(docs/LAB_PLAN.md §14.3; M12-06, carried as M25-45).

A plan is data: the tables of one build check it (`talents.check`), and a
plan is saved under the user data directory (`talentstore`), never in an
install. Nothing here reaches the game: the client keeps talents on the
server, so the player applies a plan in the game."""

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Annotated, Literal

import typer
from pydantic import ValidationError

from wowlab_core import (
    db2lake,
    dressing,
    gamedata,
    install,
    labaddon,
    talents,
    talentstore,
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
_TALENTS_IMPORTED = (
    "Plan {name} was imported from a character's lab-addon record: each node's rank and "
    "chosen entry as the addon recorded them at the character's last logout or /reload, not "
    "changes made since. The recorded rank is taken as the one the character committed; "
    "wowlab cannot yet tell whether it also counts a change not yet applied."
)
_TALENTS_CLASS_FROM_SPEC = (
    "The class is the one the build's specialization table gives the recorded spec {spec}."
)
_TALENTS_NO_NAMES = (
    "The class is not named: the specialization or class table of build {version} is not "
    "in wowlab's cache (wowlab names fetch downloads it)."
)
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


class TalentTreeNode(_Out):
    id: int
    name: str | None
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


class TalentsTreeReport(_Out):
    """`wowlab talents tree ID --json`."""

    build: str
    id: int
    system_id: int
    label: str
    pools: list[talents.CurrencyCap]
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
    origin: Literal["typed", "imported"]
    build: str  # the build whose tables check it now
    tree: int
    tree_label: str | None  # None: the tree is not in this build
    spent: int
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
    return TalentPlanReport(
        name=plan.name,
        path=str(path) if path is not None else None,
        saved_build=saved.saved_build if path is not None else None,
        origin="imported" if plan.imported else "typed",
        build=model.build,
        tree=plan.tree,
        tree_label=tree.label() if tree is not None else None,
        spent=result.spent,
        pool=pool,
        points_held=plan.points_held,
        level=plan.level,
        nodes=_plan_nodes(plan, tree),
        refused=not result.ok,
        refusals=list(result.refusals),
        notes=list(result.notes),
        changes=changes,
        remarks=list(remarks),
    )


def _standing_notes(
    notes: Iterable[talents.Note], version: str, extra: Sequence[str] = ()
) -> list[str]:
    """What the notes leave unconfirmed, once each, the standing remarks
    (`extra`), and the tables-only note."""
    seen = dict.fromkeys(n.unverified for n in notes if n.unverified)
    return [
        *(_TALENTS_UNCONFIRMED.format(what=what) for what in seen),
        *extra,
        _TALENTS_EXPORTED_ONLY.format(version=version),
        _TALENTS_IN_GAME,
    ]


def _node_words(node: int | None, names: dict[int, str | None]) -> str:
    if node is None:
        return ""
    name = names.get(node)
    return f"{name} (node {node}): " if name else f"node {node}: "


def _say_findings(
    refusals: Sequence[talents.Refusal],
    notes: Sequence[talents.Note],
    names: dict[int, str | None],
    pad: str,
) -> None:
    # A finding is the tables' words about the tables' ids; a name is theirs.
    keep = [n for n in names.values() if n]
    for r in refusals:
        _say(f"{pad}refused: {_node_words(r.node, names)}{_player_copy(r.message, keep)}")
    for title, kinds in _TALENTS_NOTE_GROUPS:
        group = [n for n in notes if n.kind in kinds]
        if not group:
            continue
        _say(f"{pad}{title} ({len(group)}):")
        for n in group:
            _say(f"{pad}  - {_node_words(n.node, names)}{_player_copy(n.message, keep)}")


def _say_plan(report: TalentPlanReport, *, heading: str, standing: Sequence[str] = ()) -> None:
    """The plan in text; a remark in `standing` is left to --notes."""
    _say(f"{heading} {report.name} (checked against build {report.build})")
    if report.path is not None:
        _say(f"  file:      {report.path}")
    if report.saved_build is not None:
        _say(
            f"  saved:     against build {report.saved_build}, "
            f"{_TALENTS_ORIGIN_WORDS[report.origin]}"
        )
    tree = report.tree_label or f"tree {report.tree} (not in this build)"
    _say(f"  tree:      {tree}")
    pool = f" of {report.pool}" if report.pool is not None else ""
    held = (
        f"; the character held {report.points_held} at its last save"
        if report.points_held is not None
        else ""
    )
    _say(f"  points:    {report.spent}{pool} spent{held}")
    if report.level is not None:
        _say(f"  level:     {report.level}")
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
    names = {n.node: n.name for n in report.nodes}
    _say_findings(report.refusals, report.notes, names, "    ")
    if report.changes is not None:
        _say_changes(report.changes, names)
    for remark in report.remarks:
        if remark not in standing:
            _say(_player_copy(remark))


def _say_changes(changes: TalentChanges, names: dict[int, str | None]) -> None:
    if not changes.compared:
        _say(f"  since build {changes.since}: {changes.why_not}")
        return
    said = (
        changes.nodes
        or changes.refusals_added
        or changes.refusals_gone
        or changes.notes_added
        or changes.notes_gone
    )
    if not said:
        _say(f"  since build {changes.since}: nothing changed for this plan")
        return
    _say(f"  since build {changes.since}:")
    for c in changes.nodes:
        was = "not in it" if c.before is None else f"maximum rank {c.before}"
        now = "not in this build" if c.after is None else f"maximum rank {c.after}"
        name = f"{c.name} " if c.name else ""
        _say(f"    {name}(node {c.node}): {was}, now {now}")
    keep = [n for n in names.values() if n]
    for r in changes.refusals_added:
        _say(f"    now refused: {_node_words(r.node, names)}{_player_copy(r.message, keep)}")
    for r in changes.refusals_gone:
        _say(f"    no longer refused: {_node_words(r.node, names)}{_player_copy(r.message, keep)}")
    for n in changes.notes_added:
        _say(f"    new note: {_node_words(n.node, names)}{_player_copy(n.message, keep)}")
    for n in changes.notes_gone:
        _say(f"    note gone: {_node_words(n.node, names)}{_player_copy(n.message, keep)}")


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
    strays = talents.stray_nodes(tree)
    row_of: dict[int, int] = {}
    for i, row in enumerate(talents._rows(n for n in tree.nodes if n.id not in strays), 1):
        row_of.update(dict.fromkeys(row, i))
    by_id = {n.id: n for n in tree.nodes}
    ordered = sorted(
        tree.nodes, key=lambda n: (row_of.get(n.id, len(row_of) + 1), n.pos_x, n.pos_y, n.id)
    )
    gates: list[TalentTreeGate] = []
    for g in tree.gates:
        scope = talents.gate_scope(tree, g)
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
            )
        )
    standing = [
        "Rows are read from each node's height in the tables; an edge leads from a node to "
        "the node it opens, which is read as the next one down.",
        "A gate's counted nodes and the nodes it locks are wowlab's reading of the tables, "
        "not yet confirmed in the game.",
        _TALENTS_EXPORTED_ONLY.format(version=version),
    ]
    report = TalentsTreeReport(
        build=version,
        id=tree.id,
        system_id=tree.system_id,
        label=tree.label(),
        pools=list(tree.currencies),
        nodes=[
            TalentTreeNode(
                id=n.id,
                name=n.name,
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
    _say(f"  {_plural(len(report.nodes), 'node')}, {pool}")
    shown: int | None = -1
    for n in report.nodes:
        if n.row != shown:
            shown = n.row
            _say(f"  row {shown}:" if shown is not None else "  off the rows:")
        _say(f"    {n.name or 'unnamed'} (node {n.id})")
        if not n.entries:
            _say("      no entry: it cannot be ranked")
        for e in n.entries:
            label = e.name or (f"spell {e.spell_id}" if e.spell_id else "unnamed")
            _say(f"      entry {e.id}: {label}, up to rank {e.max_ranks}")
        if n.after:
            _say(f"      after: {_tree_nodes(n.after, by_id)}")
        if n.before:
            _say(f"      opens: {_tree_nodes(n.before, by_id)}")
    for gate in report.gates:
        asks = []
        if gate.spent_required:
            asks.append(f"{gate.spent_required} points spent")
        if gate.required_level:
            asks.append(f"level {gate.required_level}")
        if not asks:
            continue
        where = f" in {_plural(len(gate.counted), 'node')}" if gate.counted is not None else ""
        locks = f", before {_tree_nodes(gate.locked, by_id)}" if gate.locked is not None else ""
        _say(f"  gate {gate.id}: {' and '.join(asks)}{where}{locks}")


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
            _say_plan(report, heading="Not saved: the tables refuse plan")
        raise CliError(f"plan {name} is refused by build {version}'s tables; nothing was saved")
    path = talentstore.PlanStore().save(saved, replace=replace)
    report = _plan_report(model, saved, path, remarks)
    if json_out:
        _emit(report)
        return
    _say_plan(report, heading="Saved talent plan")
    _say_notes(_standing_notes(report.notes, version), notes)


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
        _say_plan(report, heading="Talent plan", standing=kept)
        _say_notes(_standing_notes(report.notes, version, kept), notes)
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
            _say(
                f"  {item.name}  tree {item.tree}, {_plural(item.ranked, 'node')} ranked, "
                f"{item.spent} points: {verdict}"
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
    _say(f"  points:    {ra.spent} | {rb.spent}")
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
        _say_findings(r.refusals, r.notes, {n.node: n.name for n in r.nodes}, "    ")
    for remark in remarks:
        _say(remark)
    _say_notes(_standing_notes([*ra.notes, *rb.notes], version), notes)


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
            f"{nothing}: the class talent config holds {_plural(len(config.trees), 'tree')}, "
            "not one; nothing was saved"
        )
    return config.id, config.trees[0]


def _spec_class(data: gamedata.GameData, build: str, spec_id: int) -> tuple[int | None, str | None]:
    """The class the cached specialization table gives `spec_id`, and its
    name from the cached class table; never downloads."""
    try:
        rows = gamedata.cached_rows("ChrSpecialization", build, cache_dir=data.cache_dir)
        class_id: int | None = None
        for row in rows or ():
            if row.get("ID") == str(spec_id):
                value = (row.get("ClassID") or "").strip()
                class_id = int(value) if value.isdecimal() else None
                break
        if class_id is None:
            return None, None
        name: str | None = None
        for row in gamedata.cached_rows("ChrClasses", build, cache_dir=data.cache_dir) or ():
            if row.get("ID") == str(class_id):
                name = (row.get("Name_lang") or "").strip() or None
                break
        return class_id, name
    except (ValueError, OSError, gamedata.GameDataError):
        return None, None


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
        class_id, class_name = (
            _spec_class(data, version, spec_id) if spec_id is not None else (None, None)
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
    if spec_id is not None and class_id is not None:
        standing.append(_TALENTS_CLASS_FROM_SPEC.format(spec=spec_id))
    elif spec_id is not None:
        remarks.append(_TALENTS_NO_NAMES.format(version=version))
    if client is not None and client != version:
        remarks.append(
            f"Recorded by client build {client}; checked against build {version}'s tables: a "
            "node they lack may exist only in the recording build, or come from a hotfix."
        )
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
        _say_plan(report, heading=heading, standing=standing)
        _say_notes(_standing_notes(report.notes, version, standing), notes)
    if path is None:
        raise CliError(f"plan {name} is refused by build {version}'s tables; nothing was saved")
