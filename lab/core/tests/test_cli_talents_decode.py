"""`wowlab talents decode` through Typer's runner (M12-07, carried as M25-46).

The string is the real export the `macos-70058` capture records beside its
class config (tree 1116, node 105924 at rank 4, spec 1490); the tables are
the wago.tools recordings of 1.60.1.70058, served by `test_cli_talents`'s
`_Source`, so nothing reaches the network. The user data directory is
redirected into `tmp_path` and no test finds a real install. Strings
labelled `constructed` are hostile inputs (L8).
"""

from __future__ import annotations

import pytest
from test_cli_talents import (  # noqa: F401  (fixtures, used by name)
    BUILD,
    CHAR_FILE,
    RANKED,
    RANKED_ENTRY,
    RANKED_NAME,
    TREE,
    _cache_names,
    _json,
    no_install,
    ok,
    run,
    source,
    user_data,
)

from wowlab_core import cli, labaddon

STRING = "CIdBa0K/6fjlwoPQnhZ43PxtUAAAAAAAA4EA"  # the capture's export string


def test_the_string_is_the_capture_s() -> None:
    record = labaddon.read_char(CHAR_FILE)
    assert record.talents is not None
    section = record.talents.class_
    assert isinstance(section, labaddon.ClassTalents)
    assert section.export == STRING


def test_decode_without_a_tree_reads_the_header_and_positions(
    request: pytest.FixtureRequest,
) -> None:
    report = _json(cli.TalentsDecodeReport, "talents", "decode", STRING)
    assert (report.version, report.spec_id) == (2, 1490)
    assert report.tree_hash == "1aadfcfa379630fa406798e1f713b714"
    assert not report.hash_zero
    assert [(r.position, r.ranks) for r in report.records] == [(49, 4)]
    assert report.tree is None and report.build is None and report.plan is None
    assert report.nodes == []
    assert request.getfixturevalue("source").asked == []  # no table was asked for

    text = ok("talents", "decode", STRING).stdout
    assert "Loadout string: format version 2, specialization 1490" in text
    assert "position 50: rank 4" in text
    assert "--tree ID names them" in text


def test_decode_with_the_tree_gives_the_recorded_rank(request: pytest.FixtureRequest) -> None:
    _cache_names(request.getfixturevalue("user_data"))
    report = _json(
        cli.TalentsDecodeReport, "talents", "decode", STRING, "--tree", str(TREE), "--build", BUILD
    )
    assert report.tree == TREE and report.build == BUILD
    assert [(n.node, n.rank, n.entry) for n in report.nodes] == [(RANKED, 4, RANKED_ENTRY)]
    assert report.class_name == "Warlock"
    assert report.plan is not None
    assert not report.plan.refused
    assert report.plan.spent == 4
    assert [(n.node, n.rank, n.max_ranks) for n in report.plan.nodes] == [(RANKED, 4, 5)]

    text = ok("talents", "decode", STRING, "--tree", str(TREE), "--build", BUILD).stdout
    assert f"{RANKED_NAME} (node {RANKED}): rank 4/5" in text
    assert "Class: Warlock" in text
    assert "not refused" in text
    assert "[verify]" not in text
    notes = ok("talents", "decode", STRING, "--tree", str(TREE), "--build", BUILD, "--notes").stdout
    assert "tree hash is shown, not checked" in notes
    assert notes.count("(not yet confirmed)") <= 1


def test_decode_tolerates_surrounding_whitespace() -> None:
    report = _json(cli.TalentsDecodeReport, "talents", "decode", f"  {STRING}\n")
    assert report.spec_id == 1490


def test_decode_on_a_tree_that_does_not_fit_is_refused() -> None:
    result = run("talents", "decode", STRING, "--tree", "1188", "--build", BUILD)
    assert result.exit_code == 1
    assert "does not fit tree 1188" in result.stderr


def test_decode_an_unknown_tree_is_refused() -> None:
    result = run("talents", "decode", STRING, "--tree", "9999", "--build", BUILD)
    assert result.exit_code == 1
    assert "no talent tree 9999" in result.stderr


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        pytest.param("C", "header alone needs 26", id="constructed-one-character"),
        pytest.param(STRING[:10] + "!" + STRING[11:], "is not one", id="constructed-alphabet"),
        pytest.param(STRING + "==", "padding", id="constructed-padded"),
        pytest.param("D" + STRING[1:], "format version is 3", id="constructed-version"),
        pytest.param("C" + "A" * 600, "more than any", id="constructed-over-length"),
    ],
)
def test_decode_refuses_a_constructed_string_with_its_reason(text: str, reason: str) -> None:
    result = run("talents", "decode", text)
    assert result.exit_code == 1
    assert "not read as a loadout string" in result.stderr
    assert reason in result.stderr
    assert "Traceback" not in result.stderr


def test_decode_refusal_in_json_is_an_error_report() -> None:
    result = run("talents", "decode", "", "--json")
    assert result.exit_code == 1
    report = cli.ErrorReport.model_validate_json(result.stdout)
    assert "the string is empty" in report.message
