"""`wowlab talents char`: a character's recorded talents on its tree, for
the Character page's Talents panel (M12-08, carried as M25-47).

The character is the `macos-70058` capture (tree 1116, node 105924 at rank
4 with entry 130654, spec 1490, the export string beside it), copied into
`tmp_path` by `test_cli_talents`'s `root`; the tables are the wago.tools
recordings of 1.60.1.70058, served by its `_Source`, so nothing reaches the
network. The user data directory is redirected into `tmp_path`, and no
test finds a real install. Inputs labelled `constructed` (L8): the record
with its class talents absent, with its export string changed or removed,
and a plan file that is not a plan.
"""

# ruff: noqa: F811 - the fixtures are imported, requested by name

from __future__ import annotations

import json
from pathlib import Path

from test_cli_talents import (  # noqa: F401  (fixtures, used by name)
    BUILD,
    CAPTURE,
    CHAR_FILE,
    CHARACTER,
    FLAVOR,
    OTHER,
    RANKED,
    RANKED_ENTRY,
    RANKED_NAME,
    TREE,
    UNREACHABLE,
    _cache_names,
    _json,
    _plans,
    _save,
    _Source,
    _without_class_talents,
    no_install,
    ok,
    root,
    run,
    source,
    user_data,
)

from wowlab_core import cli, labaddon, talents

STRING = "CIdBa0K/6fjlwoPQnhZ43PxtUAAAAAAAA4EA"  # the capture's export string
MAGE_STRING = "CocBpZqSAfaBvxSUbNJQh18MtDAAAAAAAAeA"  # the macos capture's mage's


def _target(root: Path) -> Path:
    return root / FLAVOR / CHAR_FILE.relative_to(CAPTURE / "forever")


def _fetched() -> cli.TalentsCharReport:
    """The report after `--fetch`, which caches every talent table."""
    return _json(cli.TalentsCharReport, "talents", "char", "--fetch")


# ─── without the tables: nothing downloaded ──────────────────────────────────


def test_without_fetch_nothing_is_downloaded_and_the_tables_are_named(
    root: Path, source: _Source
) -> None:
    report = _json(cli.TalentsCharReport, "talents", "char")
    assert source.asked == []
    assert report.character == f"1/{CHARACTER}" and report.chosen_by == "latest"
    assert report.build == BUILD and report.tree_id == TREE
    assert report.tree is None and report.plan is None and report.plans == []
    assert set(report.tables_missing) == {*talents.TABLES, talents.NAME_TABLE}
    assert any("--fetch downloads them" in r for r in report.remarks)
    # The loadout string and its check need no table.
    assert report.loadout == STRING
    assert report.loadout_check == "agrees"
    text = ok("talents", "char").stdout
    assert f"Loadout string: {STRING}" in text
    assert "talent tables are not in wowlab's cache" in text
    assert source.asked == []


def test_fetch_downloads_the_talent_tables_once(root: Path, source: _Source) -> None:
    _fetched()
    asked = {table for table, _ in source.asked}
    assert asked == {*talents.TABLES, talents.NAME_TABLE}
    source.asked.clear()
    report = _json(cli.TalentsCharReport, "talents", "char")
    assert source.asked == []
    assert report.tables_missing == [] and report.tree is not None


# ─── the tree, the recorded ranks and the loadout string ─────────────────────


def test_the_tree_is_the_recorded_one_with_positions_and_edges(root: Path) -> None:
    report = _fetched()
    tree = report.tree
    assert tree is not None and tree.id == TREE and tree.build == BUILD
    assert len(tree.nodes) == 52 and len(tree.edges) == 8
    # The tree is `talents tree`'s, node for node.
    alone = _json(cli.TalentsTreeReport, "talents", "tree", str(TREE), "--build", BUILD)
    assert tree.nodes == alone.nodes and tree.edges == alone.edges and tree.gates == alone.gates
    ranked = next(n for n in tree.nodes if n.id == RANKED)
    assert (ranked.pos_x, ranked.pos_y) == (2220, 2130)
    assert ranked.name == RANKED_NAME
    assert [(e.id, e.max_ranks) for e in ranked.entries] == [(RANKED_ENTRY, 5)]
    assert next(n for n in tree.nodes if n.id == UNREACHABLE).after == [105876]


def test_the_recorded_ranks_are_the_record_s(root: Path) -> None:
    report = _fetched()
    record = labaddon.read_char(CHAR_FILE)
    assert record.talents is not None
    section = record.talents.class_
    assert isinstance(section, labaddon.ClassTalents)
    config = section.config
    assert isinstance(config, labaddon.TraitConfig)
    (tree,) = config.trees
    plan = report.plan
    assert plan is not None and report.config_id == config.id
    assert [(n.node, n.rank, n.entry) for n in plan.nodes] == [
        (n.id, n.active_rank or 0, n.active_entry or None) for n in tree.nodes
    ]
    assert [(n.node, n.rank, n.max_ranks) for n in plan.nodes if n.rank] == [(RANKED, 4, 5)]
    assert plan.spent == 4 and not plan.refused and plan.path is None
    assert plan.origin == "imported" and plan.recorded_client_build == BUILD
    assert report.level == 13 and report.spec_id == 1490


def test_the_loadout_string_is_the_recorded_one_and_agrees(root: Path) -> None:
    report = _fetched()
    assert report.loadout == STRING and report.loadout_absent is None
    assert report.loadout_check == "agrees"
    assert (
        report.loadout_words == "The loadout string holds the same ranks as the recorded talents."
    )


def test_a_loadout_string_for_other_ranks_differs_constructed(root: Path) -> None:
    """Constructed: the warlock's export replaced by the macos capture's
    mage string (another spec and tree)."""
    target = _target(root)
    body = target.read_bytes()
    assert body.count(STRING.encode()) == 1
    target.write_bytes(body.replace(STRING.encode(), MAGE_STRING.encode()))
    report = _json(cli.TalentsCharReport, "talents", "char")
    assert report.loadout == MAGE_STRING
    assert report.loadout_check in ("differs", "unread")
    assert report.loadout_words is not None
    assert report.loadout_words.startswith(
        ("The loadout string and the recorded talents differ", "The loadout string is not read")
    )


def test_a_record_without_an_export_says_why_constructed(root: Path) -> None:
    """Constructed: the export string's line taken out of the record."""
    target = _target(root)
    line = f'["export"] = "{STRING}",\r\n'.encode()  # the capture's lines end in CRLF
    body = target.read_bytes()
    assert body.count(line) == 1
    target.write_bytes(body.replace(line, b""))
    report = _json(cli.TalentsCharReport, "talents", "char")
    assert report.loadout is None and report.loadout_check is None
    assert report.loadout_absent == "the game did not return one"


def test_a_record_without_class_talents_says_the_addon_s_reason_constructed(
    root: Path,
) -> None:
    target = _target(root)
    target.write_bytes(_without_class_talents(target.read_bytes()))
    report = _json(cli.TalentsCharReport, "talents", "char", "--fetch")
    assert report.absent == (
        "class talents are absent, with the addon's reason: switched off by the owner"
    )
    assert report.tree is None and report.plan is None and report.tree_id is None
    assert report.loadout is None
    text = ok("talents", "char").stdout
    assert "No class talents: class talents are absent" in text


# ─── saved plans laid over the tree ──────────────────────────────────────────


def test_saved_plans_on_the_same_tree_are_laid_over_it(root: Path, user_data: Path) -> None:
    assert _save("corruption", f"{RANKED}=5").exit_code == 0
    other = run("talents", "save", "other-tree", "--tree", "1188", "--build", BUILD)
    assert other.exit_code == 0, other.stderr
    report = _fetched()
    names = [p.name for p in report.plans]
    assert names == ["corruption"]
    (plan,) = report.plans
    assert plan.tree == TREE and plan.build == BUILD
    assert [(n.node, n.rank) for n in plan.nodes] == [(RANKED, 5)]
    text = ok("talents", "char").stdout
    assert "Saved plans on this tree: corruption" in text


def test_a_damaged_plan_file_is_named_and_does_not_stop_the_read_constructed(
    root: Path, user_data: Path
) -> None:
    folder = user_data / "talents"
    folder.mkdir(parents=True)
    (folder / "broken.json").write_bytes(b"{not json")
    _fetched()
    result = run("talents", "char", "--json")
    assert result.exit_code == 0
    report = cli.TalentsCharReport.model_validate_json(result.stdout)
    assert [d.file for d in report.damaged] == ["broken.json"]
    assert "damaged talent plan file broken.json" in result.stderr


# ─── reads only ──────────────────────────────────────────────────────────────


def test_it_writes_nothing_in_the_install_and_saves_no_plan(root: Path, user_data: Path) -> None:
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    _fetched()
    ok("talents", "char")
    after = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert after == before
    assert _plans(user_data) == []


def test_the_text_names_the_class_and_the_ranked_talent(root: Path, user_data: Path) -> None:
    _cache_names(user_data)
    _fetched()
    text = ok("talents", "char", "--character", CHARACTER).stdout
    assert f"Character: 1/{CHARACTER}" in text
    assert "Class: Warlock (9)" in text
    assert "The recorded talents (checked against build 1.60.1.70058)" in text
    assert f"    {RANKED_NAME} (node {RANKED}): rank 4/5, entry {RANKED_ENTRY}" in text
    assert "notes: --notes shows them" in text
    noted = ok("talents", "char", "--notes").stdout
    assert "The talents are the class talents the lab-addon recorded" in noted
    assert noted.count("(not yet confirmed)") <= 1


def test_a_record_of_another_build_is_checked_as_that_build_s(root: Path) -> None:
    """Constructed 70059 tables (test_cli_talents' OTHER): the record was made
    by client 70058, so the plan carries that build and the check says so."""
    report = _json(cli.TalentsCharReport, "talents", "char", "--fetch", "--build", OTHER)
    assert report.build == OTHER and report.recorded_client_build == BUILD
    assert any(
        r.startswith(f"The talents were recorded by client {BUILD};") for r in report.remarks
    )
    assert report.plan is not None
    assert "build_differs" in {n.kind for n in report.plan.notes}


def test_the_rank_caveat_is_a_standing_remark(root: Path) -> None:
    report = _fetched()
    assert any("ranks the game grants rather than the character buys" in r for r in report.remarks)


# ─── the loadout check on constructed trees ──────────────────────────────────


def _bits(value: int, width: int) -> str:
    return "".join(str((value >> i) & 1) for i in range(width))


def _string(spec: int, *records: str) -> str:
    """Constructed: a version-2 loadout string, header then node records in
    stream order, zero-padded."""
    bits = _bits(2, 8) + _bits(spec, 16) + "0" * 128 + "".join(records)
    bits += "0" * (-len(bits) % 6)
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    return "".join(
        alphabet[sum(int(b) << i for i, b in enumerate(bits[k : k + 6]))]
        for k in range(0, len(bits), 6)
    )


def _tree(*nodes: dict[str, object]) -> labaddon.TraitTree:
    return labaddon.TraitTree.model_validate({"id": 1, "nodes": list(nodes), "currencies": []})


FULL = "1100"  # selected, purchased, full rank, no choice
GRANTED = "10"  # selected, not purchased: the game grants it


def _choice(index: int) -> str:
    return "1101" + _bits(index, 2)  # selected, purchased, full rank, a choice


def test_a_choice_node_s_entry_is_compared_constructed() -> None:
    tree = _tree(
        {"id": 100, "entries": [1001], "max_ranks": 1, "ranks_purchased": 1, "active_entry": 1001},
        {"id": 200, "entries": [2001, 2002], "max_ranks": 1, "ranks_purchased": 1,
         "active_entry": 2002},
    )  # fmt: skip
    same = cli._char_loadout_check(_string(1490, FULL, _choice(1)), tree, 1490)
    assert same[0] == "agrees"
    other = cli._char_loadout_check(_string(1490, FULL, _choice(0)), tree, 1490)
    assert other[0] == "differs" and "node 200" in other[1] and "[verify]" in other[1]


def test_a_granted_node_is_not_a_difference_constructed() -> None:
    """The string marks the second node granted; the record's active rank
    counts the grant, its purchased ranks do not."""
    tree = _tree(
        {"id": 100, "entries": [1001], "max_ranks": 1, "ranks_purchased": 1, "active_rank": 1},
        {"id": 200, "entries": [2001], "max_ranks": 1, "ranks_purchased": 0, "active_rank": 1},
    )
    assert cli._char_loadout_check(_string(1490, FULL, GRANTED), tree, 1490)[0] == "agrees"


def test_another_spec_differs_first_constructed() -> None:
    tree = _tree({"id": 100, "entries": [1001], "max_ranks": 1, "ranks_purchased": 1})
    check, words = cli._char_loadout_check(_string(1482, FULL), tree, 1490)
    assert check == "differs"
    assert words.startswith("The loadout string is for specialization 1482")


def test_the_json_round_trips(root: Path) -> None:
    _fetched()
    out = ok("talents", "char", "--json").stdout
    report = cli.TalentsCharReport.model_validate_json(out)
    assert json.loads(report.model_dump_json()) == json.loads(out)
