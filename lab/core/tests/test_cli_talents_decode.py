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
    root,
    run,
    source,
    user_data,
)

from wowlab_core import cli, labaddon

STRING = "CIdBa0K/6fjlwoPQnhZ43PxtUAAAAAAAA4EA"  # the capture's export string
# Real: the macos-70425 capture's export (warlock, spec 1490): 105924 at full
# rank (5, no rank in the string) and 105925 at rank 1.
FULL_STRING = "CIdBa0K/6fjlwoPQnhZ43PxtUAAAAAAAAYeA"
# Real: the macos capture's mage (Labcharb-Labrealmf, spec 1482, tree 1112).
MAGE_STRING = "CocBpZqSAfaBvxSUbNJQh18MtDAAAAAAAAeA"


def _bits_to_text(bits: str) -> str:
    """Constructed: a string from stream-order bits, zero-padded."""
    bits += "0" * (-len(bits) % 6)
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
    return "".join(
        alphabet[sum(int(b) << i for i, b in enumerate(bits[k : k + 6]))]
        for k in range(0, len(bits), 6)
    )


def _header(spec: int = 1490) -> str:
    def le(value: int, width: int) -> str:
        return "".join(str((value >> i) & 1) for i in range(width))

    return le(2, 8) + le(spec, 16) + "0" * 128


def _position(tree: int, node: int) -> int:
    report = _json(cli.TalentsTreeReport, "talents", "tree", str(tree), "--build", BUILD)
    return sorted(n.id for n in report.nodes).index(node)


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
    # No install: nothing ties the tree to the string's class, and it says so
    # without --notes.
    assert report.tree_check == "unknown"
    assert (
        "wowlab cannot tell whether tree 1116 belongs to specialization 1490's class; if it "
        "does not, the talents below are wrong." in text
    )
    assert "full:" not in text  # the string gives the rank
    notes = ok("talents", "decode", STRING, "--tree", str(TREE), "--build", BUILD, "--notes").stdout
    assert "tree hash is shown, not checked" in notes
    assert " ".join(notes.split()).count("(not yet confirmed)") <= 1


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


@pytest.mark.usefixtures("root")
def test_decode_in_the_install_sees_the_tree_its_character_records() -> None:
    report = _json(cli.TalentsDecodeReport, "talents", "decode", STRING, "--tree", str(TREE))
    assert report.tree_check == "seen"
    assert report.tree_check_words is not None
    assert "Labchard-Labrealmg" in report.tree_check_words
    text = ok("talents", "decode", STRING, "--tree", str(TREE)).stdout
    assert "cannot tell" not in text
    assert f"Tree {TREE} is the class tree" in text


@pytest.mark.usefixtures("root")
def test_decode_in_the_install_refuses_another_tree_for_the_same_spec() -> None:
    """The warlock string fits tree 1112 as well; the install's warlock
    records 1116 with the same specialization, so 1112 is refused."""
    result = run("talents", "decode", STRING, "--tree", "1112")
    assert result.exit_code == 1
    assert "tree 1112 is not the string's class tree" in result.stderr
    assert "--tree 1116 reads it" in result.stderr


@pytest.mark.usefixtures("root")
def test_decode_in_the_install_refuses_another_class_s_tree(request: pytest.FixtureRequest) -> None:
    """The real mage string on the warlock's tree: the install's warlock
    records 1116, and the cached specialization table says 1482 is a mage."""
    _cache_names(request.getfixturevalue("user_data"))
    result = run("talents", "decode", MAGE_STRING, "--tree", str(TREE))
    assert result.exit_code == 1
    assert "tree 1116 is another class's" in result.stderr


def test_decode_shows_a_full_rank_as_the_build_s_maximum() -> None:
    report = _json(
        cli.TalentsDecodeReport,
        "talents",
        "decode",
        FULL_STRING,
        "--tree",
        str(TREE),
        "--build",
        BUILD,
    )
    assert [(n.node, n.rank, n.full) for n in report.nodes] == [
        (RANKED, 5, True),
        (105925, 1, False),
    ]
    text = ok("talents", "decode", FULL_STRING, "--tree", str(TREE), "--build", BUILD).stdout
    assert f"(node {RANKED}): rank 5/5 (full: build {BUILD}'s maximum)" in text
    assert "the string does not name its game version" in text


def test_decode_shows_a_constructed_granted_node_as_not_counted() -> None:
    """Constructed: the first node of tree 1116 granted (bits 1, 0)."""
    text_string = _bits_to_text(_header() + "10")
    report = _json(
        cli.TalentsDecodeReport,
        "talents",
        "decode",
        text_string,
        "--tree",
        str(TREE),
        "--build",
        BUILD,
    )
    first = report.nodes[0]
    assert first.granted and first.rank == 0
    assert report.plan is not None and report.plan.nodes == []
    text = ok("talents", "decode", text_string, "--tree", str(TREE), "--build", BUILD).stdout
    assert f"(node {first.node}): granted by the game, not counted" in text
    notes = ok(
        "talents", "decode", text_string, "--tree", str(TREE), "--build", BUILD, "--notes"
    ).stdout
    flat = " ".join(notes.split())  # notes are wrapped
    assert "A talent the game grants has not been seen" in flat
    assert flat.count("(not yet confirmed)") == 1


def test_decode_reads_a_constructed_tiered_node_by_its_type() -> None:
    """Constructed: node 110298 of tree 1188 (Type 1, five entries of one
    rank) purchased at full rank: tiered, so 5, and the check's reading of
    it as a choice is said."""
    at = _position(1188, 110298)
    text_string = _bits_to_text(_header() + "0" * at + "1100")
    report = _json(
        cli.TalentsDecodeReport,
        "talents",
        "decode",
        text_string,
        "--tree",
        "1188",
        "--build",
        BUILD,
    )
    assert [(n.node, n.rank, n.full, n.entry) for n in report.nodes] == [(110298, 5, True, None)]
    assert any("is a tiered talent in the tables" in r for r in report.remarks)
    text = ok("talents", "decode", text_string, "--tree", "1188", "--build", BUILD).stdout
    assert "is a tiered talent in the tables" in text


def test_decode_refuses_a_tree_that_is_not_a_number_before_any_table() -> None:
    result = run("talents", "decode", STRING, "--tree", "abc")
    assert result.exit_code == 2
    assert "is not a tree id" in result.stderr


def test_decode_shows_a_constructed_partly_ranked_tiered_node_out_of_its_sum() -> None:
    """Constructed: node 110298 of tree 1188 (Type 1, five one-rank entries)
    purchased at partial rank 3: shown out of 5, the sum of its entries, not
    out of the plan check's 1."""
    at = _position(1188, 110298)
    # selected, purchased, partially ranked, ranks 3 (low bit first), no choice
    text_string = _bits_to_text(_header() + "0" * at + "111" + "110000" + "0")
    report = _json(
        cli.TalentsDecodeReport,
        "talents",
        "decode",
        text_string,
        "--tree",
        "1188",
        "--build",
        BUILD,
    )
    assert [(n.node, n.rank, n.full) for n in report.nodes] == [(110298, 3, False)]
    text = ok("talents", "decode", text_string, "--tree", "1188", "--build", BUILD).stdout
    assert "(node 110298): rank 3/5" in text
    assert "rank 3/1" not in text
