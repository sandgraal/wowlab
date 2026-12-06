"""`wowlab talents` through Typer's runner (M12-06, carried as M25-45;
docs/LAB_PLAN.md §14.3).

The tables are the wago.tools recordings for 1.60.1.70058 under
`fixtures/wago/` (README rows; `SpellName` and `ChrSpecialization` are the
committed ID-filtered subsets), served through `GameData` by a `Source` that
reads those files, so nothing here reaches the network (ADR-0012). The
character is the `macos-70058` capture, whose class config is tree 1116 with
one node ranked (105924, rank 4, entry 130654), copied into `tmp_path` and
named by `WOWLAB_WOW_ROOT`. The user data directory is redirected into
`tmp_path`, and no test finds a real install.

Inputs labelled `constructed` (L8): build 1.60.1.70059, the 70058 tables
with entry 130654's MaxRanks lowered from 5 to 3 (no second build's talent
tables are recorded whole), the capture with its class talents replaced by
an absent reason, damaged plan files, and a user data directory inside an
install.
"""

from __future__ import annotations

import os
import shutil
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, BinaryIO

import platformdirs
import pytest
from pydantic import BaseModel
from typer.testing import CliRunner

from wowlab_core import cli, db2lake, install, labaddon, luadata, talents, talentstore
from wowlab_core.gamedata import GameData, TableNotPublished

FIXTURES = Path(__file__).resolve().parent / "fixtures"
WAGO = FIXTURES / "wago"
CAPTURE = FIXTURES / "macos-70058"
FLAVOR = "_classic_beta_"  # the capture's flavor folder, as its provenance row says
BUILD = "1.60.1.70058"  # the capture's .build.info version and the recorded tables
OTHER = "1.60.1.70059"  # constructed: BUILD's tables with one MaxRanks lowered
CHARACTER = "Labchard-Labrealmg"
CHAR_FILE = CAPTURE / "forever/WTF/Account/90000001#6/1" / CHARACTER / "SavedVariables/WowLab.lua"
TREE = 1116
RANKED, RANKED_ENTRY, RANKED_NAME = 105924, 130654, "Improved Corruption"
UNREACHABLE = 105874  # Incinerate: an edge from 105876 and a 30-point gate
SUBSETS = {"SpellName", "ChrSpecialization"}

runner = CliRunner()


def _recorded(table: str, build: str) -> bytes:
    suffix = ".subset.csv" if table in SUBSETS else ".csv"
    return (WAGO / f"{table}.{build}{suffix}").read_bytes()


def _lowered(body: bytes) -> bytes:
    """Constructed: TraitNodeEntry with entry 130654's MaxRanks 5 made 3."""
    row = f"{RANKED_ENTRY},135455,5,1,0\n".encode()
    assert body.count(row) == 1
    return body.replace(row, f"{RANKED_ENTRY},135455,3,1,0\n".encode())


class _Source:
    """Serves the recorded 70058 tables and the constructed 70059 copy; any
    other build or table is not published."""

    name = "fixtures"

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []

    def fetch_builds(self, dest: BinaryIO) -> str:
        raise AssertionError("not needed")

    def fetch_table(self, table: str, build: str, dest: BinaryIO) -> str:
        self.asked.append((table, build))
        if build not in (BUILD, OTHER):
            raise TableNotPublished(table, build)
        try:
            body = _recorded(table, BUILD)
        except FileNotFoundError:
            raise TableNotPublished(table, build) from None
        if build == OTHER and table == "TraitNodeEntry":
            body = _lowered(body)
        dest.write(body)
        return f"fixture:{table}.{build}.csv"


@pytest.fixture(autouse=True)
def user_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    redirected = tmp_path / "userdata" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: redirected)
    return redirected


@pytest.fixture(autouse=True)
def no_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Discovery finds nothing: no env root, and defaults that hold no install."""
    monkeypatch.delenv(install.ENV_ROOT, raising=False)
    empty = tmp_path / "defaults" / "World of Warcraft"
    empty.mkdir(parents=True)
    monkeypatch.setattr(install, "default_roots", lambda **k: (empty,))


@pytest.fixture(autouse=True)
def source(monkeypatch: pytest.MonkeyPatch, user_data: Path) -> _Source:
    served = _Source()

    @contextmanager
    def fake() -> Iterator[GameData]:
        yield GameData(served, cache_dir=user_data / "gamedata")

    monkeypatch.setattr(cli, "_open_gamedata", fake)
    return served


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The `macos-70058` capture as an install, named by `WOWLAB_WOW_ROOT`."""
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FLAVOR)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    return root


def run(*args: str) -> Any:
    return runner.invoke(cli.app, list(args))


def ok(*args: str) -> Any:
    result = run(*args)
    assert result.exit_code == 0, (result.stdout, result.stderr, result.exception)
    return result


def _json[M: BaseModel](model: type[M], *args: str) -> M:
    return model.model_validate_json(ok(*args, "--json").stdout)


def _plans(user_data: Path) -> list[str]:
    folder = user_data / "talents"
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def _save(name: str, *ranks: str, extra: tuple[str, ...] = ()) -> Any:
    args = ["talents", "save", name, "--tree", str(TREE), "--build", BUILD]
    for r in ranks:
        args += ["--rank", r]
    return run(*args, *extra)


def _cache_names(user_data: Path) -> None:
    """The name tables `names fetch` would cache, from the recordings."""
    data = GameData(_Source(), cache_dir=user_data / "gamedata")
    data.table("ChrSpecialization", BUILD)
    data.table("ChrClasses", BUILD)


# ─── trees and tree ──────────────────────────────────────────────────────────


def test_trees_lists_every_tree_of_the_build() -> None:
    report = _json(cli.TalentsTreesReport, "talents", "trees", "--build", BUILD)
    assert report.build == BUILD
    assert len(report.trees) == 17
    assert report.problems == []
    tree = next(t for t in report.trees if t.id == TREE)
    assert tree.system_id == 10 and tree.nodes == 52
    assert [(p.id, p.sourced_max) for p in tree.pools] == [(3820, 51)]
    assert tree.label.startswith("tree 1116, system 10: Improved Life Tap")
    assert next(t for t in report.trees if t.id == 1188).choice_nodes == 1

    text = ok("talents", "trees", "--build", BUILD).stdout
    assert f"Talent trees in build {BUILD}'s tables:" in text
    assert "52 nodes, 51 points" in text
    assert "notes: --notes shows them" in text


def test_trees_without_an_install_uses_the_one_cached_build() -> None:
    first = run("talents", "trees")
    assert first.exit_code == 1
    assert "pass --build" in first.stderr
    ok("talents", "trees", "--build", BUILD)  # caches the tables
    report = _json(cli.TalentsTreesReport, "talents", "trees")
    assert report.build == BUILD
    assert any("the one build whose talent tables are cached" in n for n in report.notes)


def test_trees_takes_the_build_from_discovery(root: Path) -> None:
    assert _json(cli.TalentsTreesReport, "talents", "trees").build == BUILD


def test_tree_lists_nodes_with_names_ranks_entries_and_edges() -> None:
    report = _json(cli.TalentsTreeReport, "talents", "tree", str(TREE), "--build", BUILD)
    assert report.id == TREE and len(report.nodes) == 52
    assert len(report.edges) == 8
    ranked = next(n for n in report.nodes if n.id == RANKED)
    assert ranked.name == RANKED_NAME and ranked.row == 1
    assert [(e.id, e.max_ranks) for e in ranked.entries] == [(RANKED_ENTRY, 5)]
    incinerate = next(n for n in report.nodes if n.id == UNREACHABLE)
    assert incinerate.after == [105876]
    havoc = next(n for n in report.nodes if n.id == 105876)
    assert havoc.before == [UNREACHABLE]
    # Three trees side by side: the outermost node groups, left to right.
    assert [(c.label, c.nodes) for c in report.classic_trees] == [
        ("left", 17),
        ("middle", 19),
        ("right", 16),
    ]
    assert ranked.classic == "left" and incinerate.classic == "right"
    for side in ("left", "middle", "right"):
        rows = [n.row for n in report.nodes if n.classic == side]
        assert rows == sorted(rows, key=lambda r: r if r is not None else 99)
    gate = next(g for g in report.gates if g.id == 43509)
    assert gate.spent_required == 30 and gate.locked is not None and UNREACHABLE in gate.locked
    assert gate.classic == "right"

    text = ok("talents", "tree", str(TREE), "--build", BUILD).stdout
    assert "  52 nodes in 3 trees side by side (left 17, middle 19, right 16), 51 points" in text
    assert "  left tree:\n    row 1:" in text
    assert f"      {RANKED_NAME} (node {RANKED}), entry {RANKED_ENTRY}, up to rank 5" in text
    assert "        after: Bane of Havoc (105876)" in text
    assert "  gate 43509: 30 points in the right tree, before Incinerate (105874)" in text
    with_notes = ok("talents", "tree", str(TREE), "--build", BUILD, "--notes").stdout
    assert "which is read as the lower one" in with_notes
    assert "outermost node groups" in with_notes and "(not yet confirmed)" in with_notes


def test_a_choice_node_lists_each_entry() -> None:
    text = ok("talents", "tree", "1188", "--build", BUILD).stdout
    assert "(node 110298)\n" in text
    assert text.count("      entry ") + text.count("        entry ") >= 5


def test_tree_refuses_an_unknown_or_malformed_id() -> None:
    missing = run("talents", "tree", "9999", "--build", BUILD)
    assert missing.exit_code == 1
    assert "has no talent tree 9999" in missing.stderr
    assert run("talents", "tree", "abc", "--build", BUILD).exit_code == 2


def test_a_malformed_build_is_a_usage_error() -> None:
    result = run("talents", "trees", "--build", "70058")
    assert result.exit_code == 2


# ─── save ────────────────────────────────────────────────────────────────────


def test_save_writes_a_plan_under_the_user_data_directory(user_data: Path) -> None:
    report = _json(
        cli.TalentPlanReport,
        "talents",
        "save",
        "corruption",
        "--tree",
        str(TREE),
        "--rank",
        f"{RANKED}=4",
        "--build",
        BUILD,
    )
    assert not report.refused and report.spent == 4 and report.pool == 51
    assert report.path == str(user_data / "talents" / "corruption.json")
    saved = talentstore.PlanStore().load("corruption")
    assert saved.format == 1 and saved.saved_build == BUILD
    assert saved.plan.tree == TREE and saved.plan.build == BUILD
    assert [(n.node, n.rank, n.entry) for n in saved.plan.nodes] == [(RANKED, 4, None)]
    taken = _save("Corruption", f"{RANKED}=1")
    assert taken.exit_code == 1 and "--replace" in taken.stderr
    assert _save("Corruption", f"{RANKED}=1", extra=("--replace",)).exit_code == 0
    assert _plans(user_data) == ["corruption.json"]


def test_save_refuses_an_over_rank_plan_and_writes_nothing(user_data: Path) -> None:
    result = _save("over", f"{RANKED}=6")
    assert result.exit_code == 1
    assert "Not saved: the tables refuse plan over" in result.stdout
    assert f"refused: {RANKED_NAME} (node {RANKED}): rank 6 on node {RANKED}" in result.stdout
    assert "nothing was saved" in result.stderr
    as_json = run(
        "talents", "save", "over", "--tree", str(TREE), "--rank", f"{RANKED}=6", "--build", BUILD,
        "--json",
    )  # fmt: skip
    assert as_json.exit_code == 1
    report = cli.TalentPlanReport.model_validate_json(as_json.stdout)
    assert report.refused and report.path is None
    assert [r.kind for r in report.refusals] == ["rank_above_max"]
    assert _plans(user_data) == []


def test_save_shows_a_note_for_an_unreachable_node(user_data: Path) -> None:
    result = _save("incinerate", f"{UNREACHABLE}=1")
    assert result.exit_code == 0, result.stderr
    text = result.stdout
    assert "Saved talent plan incinerate" in text
    assert "  prerequisites (1):" in text
    assert f"- Incinerate (node {UNREACHABLE}): needs Bane of Havoc (node 105876)\n" in text
    assert "  gates (1):" in text
    assert (
        f"- Incinerate (node {UNREACHABLE}): needs 30 points in the right tree above it; the "
        "plan spends 0 there (gate 43509)"
    ) in text
    assert "[" not in text
    assert "  points:    1 of 51 spent (0 left / 0 middle / 1 right)" in text
    assert _plans(user_data) == ["incinerate.json"]
    with_notes = run(
        "talents", "show", "incinerate", "--build", BUILD, "--notes"
    ).stdout  # fmt: skip
    assert "The tables do not confirm that TraitEdge.Type 2 means" in with_notes


@pytest.mark.parametrize(
    ("args", "words"),
    [
        (("--rank", "x=1"), "expected NODE=RANK"),
        (("--rank", f"{RANKED}=1", "--rank", f"{RANKED}=2"), "twice"),
        (("--rank", f"{RANKED}=1", "--entry", "105921=1"), "which no --rank sets"),
    ],
    ids=["malformed", "twice", "entry-without-rank"],
)
def test_save_refuses_malformed_options(args: tuple[str, ...], words: str) -> None:
    result = run("talents", "save", "p", "--tree", str(TREE), "--build", BUILD, *args)
    assert result.exit_code == 2
    assert words in result.stderr


def test_save_refuses_a_bad_name() -> None:
    assert _save("../up", f"{RANKED}=1").exit_code == 2


def test_the_store_path_is_refused_inside_an_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: _Source
) -> None:
    """Constructed: the user data directory inside a folder holding .build.info."""
    inst = tmp_path / "fake install"
    inst.mkdir()
    (inst / ".build.info").write_bytes(b"")
    inside = inst / "data" / "wowlab"
    ok("talents", "trees", "--build", BUILD)  # the tables, cached outside
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: inside)

    @contextmanager
    def outside() -> Iterator[GameData]:
        yield GameData(source, cache_dir=tmp_path / "userdata" / "wowlab" / "gamedata")

    monkeypatch.setattr(cli, "_open_gamedata", outside)
    lakes = tmp_path / "userdata" / "wowlab" / "db2lake"
    monkeypatch.setattr(db2lake, "default_lake_dir", lambda: lakes)  # the lake, outside
    result = run(
        "talents", "save", "p", "--tree", str(TREE), "--rank", f"{RANKED}=1", "--build", BUILD
    )
    assert result.exit_code == 1, result.stdout
    assert "saved talent plans never live in an install" in result.stderr
    assert not (inside / "talents").exists()


# ─── show, compare and another build ─────────────────────────────────────────


def test_show_lists_saved_plans_and_names_a_damaged_file(user_data: Path) -> None:
    assert _save("a", f"{RANKED}=4").exit_code == 0
    listing = _json(cli.TalentsListReport, "talents", "show", "--build", BUILD)
    assert [(p.name, p.ranked, p.spent, p.refused) for p in listing.plans] == [("a", 1, 4, False)]
    (user_data / "talents" / "broken.json").write_text("{}", encoding="utf-8")
    result = run("talents", "show", "--build", BUILD)
    assert result.exit_code == 1
    assert "damaged talent plan file broken.json" in result.stderr
    assert "  a  tree 1116, 1 node ranked, 4 points: not refused" in result.stdout


def test_show_of_no_plans_says_so() -> None:
    assert "No saved talent plans" in ok("talents", "show").stdout


def test_show_of_a_missing_plan_fails() -> None:
    result = run("talents", "show", "nope", "--build", BUILD)
    assert result.exit_code == 1
    assert "no saved talent plan 'nope'" in result.stderr


def test_compare_lists_same_and_different_nodes() -> None:
    assert _save("a", f"{RANKED}=4", "105921=1").exit_code == 0
    assert _save("b", f"{RANKED}=4", "105921=2", "105925=1").exit_code == 0
    report = _json(cli.TalentsCompareReport, "talents", "compare", "a", "b", "--build", BUILD)
    assert report.same_tree
    assert [(n.node, n.rank) for n in report.same] == [(RANKED, 4)]
    different = {d.node: d for d in report.different}
    assert set(different) == {105921, 105925}
    assert different[105921].a is not None and different[105921].a.rank == 1
    assert different[105921].b is not None and different[105921].b.rank == 2
    assert different[105925].a is None
    text = ok("talents", "compare", "a", "b", "--build", BUILD).stdout
    assert "  same rank on 1 node:" in text
    assert f"    {RANKED_NAME} (node {RANKED}): rank 4" in text
    assert "  different on 2 nodes:" in text
    assert "    Improved Life Tap (node 105921): rank 1 | rank 2" in text
    assert "(node 105925): rank 0 | rank 1" in text


def test_a_plan_checked_against_another_build_reports_what_changed_constructed() -> None:
    """Saved at 70058 with rank 4 on a 5-rank node; 70059 (constructed)
    lowers that node's maximum to 3, so the plan is now refused there, and
    `show` says what changed since the build it was saved against."""
    assert _save("corruption", f"{RANKED}=4").exit_code == 0
    report = _json(cli.TalentPlanReport, "talents", "show", "corruption", "--build", OTHER)
    assert report.build == OTHER and report.saved_build == BUILD
    assert report.refused
    assert "build_differs" in [n.kind for n in report.notes]
    changes = report.changes
    assert changes is not None and changes.compared and changes.since == BUILD
    assert [(c.node, c.before, c.after) for c in changes.nodes] == [(RANKED, 5, 3)]
    assert [r.kind for r in changes.refusals_added] == ["rank_above_max"]
    assert changes.refusals_gone == []
    text = ok("talents", "show", "corruption", "--build", OTHER).stdout
    assert f"  since build {BUILD}:" in text
    assert f"    {RANKED_NAME} (node {RANKED}): maximum rank 5, now maximum rank 3" in text
    assert "    now refused: " in text
    # Against the build it was saved against, nothing is compared.
    same = _json(cli.TalentPlanReport, "talents", "show", "corruption", "--build", BUILD)
    assert same.changes is None and not same.refused


def test_another_build_without_the_saved_builds_tables_says_so_constructed(
    user_data: Path,
) -> None:
    assert _save("corruption", f"{RANKED}=4").exit_code == 0
    shutil.rmtree(user_data / "gamedata" / "tables" / BUILD)
    report = _json(cli.TalentPlanReport, "talents", "show", "corruption", "--build", OTHER)
    assert report.changes is not None and not report.changes.compared
    assert "not in wowlab's cache" in (report.changes.why_not or "")


# ─── import-char ─────────────────────────────────────────────────────────────


def test_import_char_reproduces_the_captured_tree_and_saves(root: Path, user_data: Path) -> None:
    _cache_names(user_data)
    report = _json(cli.TalentsImportReport, "talents", "import-char", "warlock")
    assert report.saved and report.character == f"1/{CHARACTER}"
    assert report.recorded_client_build == BUILD
    assert (report.spec_id, report.class_id, report.class_name) == (1490, 9, "Warlock")
    record = labaddon.read_char(CHAR_FILE)
    assert record.talents is not None
    section = record.talents.class_
    assert isinstance(section, labaddon.ClassTalents)
    config = section.config
    assert isinstance(config, labaddon.TraitConfig)
    (tree,) = config.trees
    assert report.config_id == config.id
    plan = report.plan
    assert plan.tree == tree.id == TREE and not plan.refused
    assert [(n.node, n.rank, n.entry) for n in plan.nodes] == [
        (n.id, n.active_rank or 0, n.active_entry or None) for n in tree.nodes
    ]
    assert [(n.node, n.rank, n.entry) for n in plan.nodes if n.rank] == [(RANKED, 4, RANKED_ENTRY)]
    assert plan.spent == 4 and plan.level == 13
    saved = talentstore.PlanStore().load("warlock")
    assert saved.plan.imported and saved.recorded_client_build == BUILD
    assert saved.plan == talents.plan_from_config(tree, name="warlock", build=BUILD, level=13)
    assert _plans(user_data) == ["warlock.json"]

    text = ok("talents", "import-char", "warlock2", "--character", CHARACTER).stdout
    assert "Class: Warlock (9)" in text
    assert "Imported talent plan warlock2 (checked against build 1.60.1.70058)" in text
    assert f"    {RANKED_NAME} (node {RANKED}): rank 4/5, entry {RANKED_ENTRY}" in text
    assert "  ranked:    1 node (51 more at rank 0)" in text


def test_import_char_without_the_name_tables_does_not_name_the_class(root: Path) -> None:
    report = _json(cli.TalentsImportReport, "talents", "import-char", "warlock")
    assert report.spec_id == 1490 and report.class_id is None
    assert any("wowlab names fetch" in r for r in report.plan.remarks)


def _without_class_talents(text: bytes) -> bytes:
    """Constructed: the record's `talents.class` table replaced by an absent
    reason (a brace count from its key to its closing brace; no string in the
    capture holds a brace)."""
    key = b'["class"] = {'
    start = text.index(key)
    assert text.count(key) == 1
    depth, i = 0, start + len(key) - 1
    while True:
        depth += {ord("{"): 1, ord("}"): -1}.get(text[i], 0)
        if depth == 0:
            break
        i += 1
    return text[:start] + b'["class"] = {\n["absent"] = "switched off by the owner",\n}' + text[
        i + 1 :
    ]  # fmt: skip


def test_import_char_without_class_talents_gives_the_addons_reason_constructed(
    root: Path, user_data: Path
) -> None:
    target = root / FLAVOR / CHAR_FILE.relative_to(CAPTURE / "forever")
    target.write_bytes(_without_class_talents(target.read_bytes()))
    result = run("talents", "import-char", "nothing", "--json")
    assert result.exit_code == 1
    assert (
        "nothing to import: class talents are absent, with the addon's reason: switched off "
        "by the owner; nothing was saved"
    ) in result.stderr
    assert _plans(user_data) == []


def test_import_char_reads_the_install_and_writes_nothing_there(root: Path) -> None:
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    ok("talents", "import-char", "warlock")
    after = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert after == before


def test_the_saved_plan_file_round_trips(user_data: Path) -> None:
    assert _save("a", f"{RANKED}=4").exit_code == 0
    path = user_data / "talents" / "a.json"
    saved = talentstore.SavedPlan.model_validate_json(path.read_bytes())
    assert saved.model_dump_json(indent=2).encode() + b"\n" == path.read_bytes()


def test_a_damaged_or_hostile_plan_file_is_named_constructed(user_data: Path) -> None:
    folder = user_data / "talents"
    folder.mkdir(parents=True)
    (folder / "big.json").write_bytes(b" " * (talentstore.MAX_PLAN_BYTES + 1))
    (folder / "other.json").write_bytes(
        talentstore.SavedPlan(
            saved_build=BUILD, plan=talents.Plan(name="x", tree=TREE, build=BUILD, nodes=())
        )
        .model_dump_json()
        .encode()
    )
    store = talentstore.PlanStore()
    found, damaged = store.entries()
    assert found == []
    words = {d.file: d.error for d in damaged}
    assert "over the" in words["big.json"]
    assert "holds a plan named 'x'" in words["other.json"]


@pytest.mark.skipif(os.name != "posix", reason="folder modes are POSIX")
def test_the_talents_folder_is_private(user_data: Path) -> None:
    assert _save("a", f"{RANKED}=1").exit_code == 0
    assert stat.S_IMODE((user_data / "talents").stat().st_mode) == 0o700


# ─── review round 1 ──────────────────────────────────────────────────────────


def _record_dict() -> dict[str, Any]:
    value = luadata.parse(CHAR_FILE.read_bytes()).to_python()["WowLabCharDB"]
    assert isinstance(value, dict)
    return value


def test_a_config_of_several_trees_is_not_imported_constructed() -> None:
    """Constructed: the record's one class tree listed twice."""
    char = _record_dict()
    trees = char["talents"]["class"]["config"]["trees"]
    trees.append(trees[0])
    record = labaddon.load_char(char)
    with pytest.raises(cli.CliError) as caught:
        cli._class_tree(record, "1/Who")
    assert str(caught.value) == (
        "1/Who: cannot be imported: the class talent config holds 2 trees, and wowlab imports "
        "a config of one tree; nothing was saved"
    )


def test_the_listing_says_one_point(user_data: Path) -> None:
    assert _save("one", f"{RANKED}=1").exit_code == 0
    assert _save("two", f"{RANKED}=2").exit_code == 0
    text = ok("talents", "show", "--build", BUILD).stdout
    assert "  one  tree 1116, 1 node ranked, 1 point: not refused" in text
    assert "  two  tree 1116, 1 node ranked, 2 points: not refused" in text


def test_import_text_says_points_and_level_as_of_the_last_save(root: Path) -> None:
    text = ok("talents", "import-char", "warlock").stdout
    assert (
        "  points:    4 of 51 spent (4 left / 0 middle / 0 right); the character had 4 in all "
        "(spent and unspent) at its last save"
    ) in text
    assert "  level:     13 (at its last save)" in text
    shown = ok("talents", "show", "warlock", "--build", BUILD, "--notes").stdout
    assert "  level:     13 (at its last save)" in shown
    assert "ranks the game grants" in shown


def test_the_class_says_which_name_table_is_missing(root: Path, user_data: Path) -> None:
    none = _json(cli.TalentsImportReport, "talents", "import-char", "a")
    assert none.class_id is None
    assert "specialization table is not in wowlab's cache" in (none.class_absent or "")
    assert "wowlab names fetch" in (none.class_absent or "")
    GameData(_Source(), cache_dir=user_data / "gamedata").table("ChrSpecialization", BUILD)
    half = _json(cli.TalentsImportReport, "talents", "import-char", "b")
    assert (half.class_id, half.class_name) == (9, None)
    assert "class table is not in wowlab's cache" in (half.class_absent or "")
    GameData(_Source(), cache_dir=user_data / "gamedata").table("ChrClasses", BUILD)
    whole = _json(cli.TalentsImportReport, "talents", "import-char", "c")
    assert (whole.class_id, whole.class_name, whole.class_absent) == (9, "Warlock", None)


def test_a_spec_the_cached_table_lacks_is_said_so_constructed(root: Path, user_data: Path) -> None:
    """Constructed: the record's spec id replaced by one no table row has."""
    target = root / FLAVOR / CHAR_FILE.relative_to(CAPTURE / "forever")
    body = target.read_bytes()
    assert body.count(b'["id"] = 1490,') == 1
    target.write_bytes(body.replace(b'["id"] = 1490,', b'["id"] = 999999,'))
    GameData(_Source(), cache_dir=user_data / "gamedata").table("ChrSpecialization", BUILD)
    report = _json(cli.TalentsImportReport, "talents", "import-char", "a")
    assert report.class_id is None
    assert "the recorded spec 999999 is not in build" in (report.class_absent or "")


def test_an_id_from_another_recording_build_is_worded_so_constructed(user_data: Path) -> None:
    """Constructed: an imported plan recorded by another client build holding
    a node the checking build lacks."""
    plan = talents.Plan(
        name="old",
        tree=TREE,
        build=BUILD,
        nodes=(talents.PlanNode(node=RANKED, rank=1), talents.PlanNode(node=999999, rank=1)),
        imported=True,
    )
    store = talentstore.PlanStore()
    store.save(
        talentstore.SavedPlan(saved_build=BUILD, recorded_client_build="1.60.1.69999", plan=plan)
    )
    report = _json(cli.TalentPlanReport, "talents", "show", "old", "--build", BUILD)
    (note,) = [n for n in report.notes if n.kind == "unknown_to_build"]
    assert note.message == (
        f"node 999999 is unknown to build {BUILD} (recorded by client 1.60.1.69999, not the "
        "build of these tables: the id may exist only in that build, or come from a hotfix)"
    )
    same = talentstore.SavedPlan(saved_build=BUILD, recorded_client_build=BUILD, plan=plan)
    store.save(same, replace=True)
    report = _json(cli.TalentPlanReport, "talents", "show", "old", "--build", BUILD)
    (note,) = [n for n in report.notes if n.kind == "unknown_to_build"]
    assert note.message.endswith("(possibly a hotfix)")


# ─── review round 2 ──────────────────────────────────────────────────────────


def test_gates_of_one_row_with_different_thresholds_do_not_say_what_they_lock() -> None:
    """Tree 1188 (system 45): its 5- and 10-point gates resolve to the same
    nodes, which the check reports as gate_unread; `tree` does not name them."""
    report = _json(cli.TalentsTreeReport, "talents", "tree", "1188", "--build", BUILD)
    spent = [g for g in report.gates if g.spent_required > 0]
    assert sorted(g.spent_required for g in spent) == [5, 10]
    assert all(not g.locks_read for g in spent)
    text = ok("talents", "tree", "1188", "--build", BUILD).stdout
    assert text.count("; which nodes it locks is not read") == 2
    assert "before Field Medicine" not in text
    # A class tree's gates each lock their own row.
    tree = _json(cli.TalentsTreeReport, "talents", "tree", str(TREE), "--build", BUILD)
    assert all(g.locks_read for g in tree.gates if g.spent_required > 0)


def test_a_plan_recorded_by_another_client_build_says_so(root: Path) -> None:
    # At 70059 (constructed) the recorded rank 4 is over the maximum of 3:
    # refused, and the line is still there.
    refused = run("talents", "import-char", "other", "--build", OTHER)
    assert refused.exit_code == 1
    assert f"  recorded by client build {BUILD}\n" in refused.stdout
    assert "recorded by client build" not in ok("talents", "import-char", "warlock").stdout
    shown = ok("talents", "show", "warlock", "--build", OTHER).stdout
    assert f"  recorded by client build {BUILD}\n" in shown
    same = ok("talents", "show", "warlock", "--build", BUILD).stdout
    assert "recorded by client build" not in same


def test_a_prerequisite_below_its_maximum_may_need_full_rank() -> None:
    """Master Summoner (105898, up to rank 2) opens Fel Domination (105895)."""
    text = _save("summoner", "105898=1", "105895=1").stdout
    assert (
        "- Fel Domination (node 105895): may need Master Summoner (node 105898) at full rank; "
        "the plan has it at rank 1 of 2"
    ) in text


_WORDS = cli._TalentWords(names={1: "First", 2: "Second", 3: None}, sides={7: "left"}, classic=True)


@pytest.mark.parametrize(
    ("kind", "message", "said"),
    [
        (
            "no_purchased_neighbour",
            "node 1 is ranked and none of its neighbours [2, 3] along an edge is purchased",
            "needs one of Second (node 2), node 3",
        ),
        (
            "no_purchased_neighbour",
            "node 1 is ranked and its required neighbour 2 is not purchased",
            "needs Second (node 2)",
        ),
        (
            "neighbour_not_full_rank",
            "node 1 is ranked and its prerequisite 2 is at rank 1 of 3; it may need to be "
            "fully ranked",
            "may need Second (node 2) at full rank; the plan has it at rank 1 of 3",
        ),
        (
            "required_level",
            "node(s) [1] are behind TraitCond 7, which asks level 20; the plan is for level 10",
            "needs level 20; the plan is for level 10 (gate 7)",
        ),
        (
            "gate_unmet",
            "node(s) [1] are ranked behind TraitCond 7, which asks 10 points spent in node "
            "group 5 (3 nodes); the plan spends 2 there",
            "needs 10 points in the left tree above it; the plan spends 2 there (gate 7)",
        ),
        (
            "gate_unread",
            "TraitCond 4 and other gates asking [5, 10] points resolve to the same nodes [1]; "
            "which nodes each locks is not read",
            "TraitCond 4 and other gates asking 5, 10 points resolve to the same nodes 1; "
            "which nodes each locks is not read",
        ),
    ],
    ids=["one-of-constructed", "required", "full-rank", "level-constructed", "gate", "fallback"],
)
def test_finding_text_in_player_terms(kind: str, message: str, said: str) -> None:
    assert cli._finding_text(kind, message, _WORDS) == said
