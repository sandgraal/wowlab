"""`talentstring`: the game's talent loadout string, decoded (M12-07, carried as M25-46).

Graded on real strings (L8): every `talents.class.export` the lab-addon
recorded in the committed captures (`macos`, `macos-70058`, `macos-70425`,
`macos-70450`, `macos-70888` and `macos-71139`; provenance rows in
`fixtures/README.md`), each decoded and compared with the ranks and entries
the same file records beside it for the same nodes, and its header's
specialization with the recorded `spec.id`. The node order is the record's
node ids ascending, and, as a second reading, the recorded tables of
1.60.1.70058 (`fixtures/wago/Trait*`) for every capture whose tree has the
same nodes there.

Inputs labelled `constructed` are hostile or boundary strings (empty, one
character, a character outside the alphabet, cut short, padded, an unknown
format version, far over any real length, a record cut by the end, a
selection past the tree) and slot lists made by hand; none is presented as
something the game wrote. Nothing touches the network or an install.
"""

from __future__ import annotations

import contextlib
import shutil
from pathlib import Path
from typing import BinaryIO

import pytest

from wowlab_core import labaddon, talents, talentstring
from wowlab_core.db2lake import Lake
from wowlab_core.gamedata import GameData
from wowlab_core.talentstring import LoadoutStringError, SlotNode

# A format parser's tests: `make test-parser` runs this file too (M25-52).
pytestmark = pytest.mark.parser

FIXTURES = Path(__file__).resolve().parent / "fixtures"
WAGO = FIXTURES / "wago"
BUILD = "1.60.1.70058"  # the recorded tables read whole


def _char(root: str, account: str, character: str) -> Path:
    return (
        FIXTURES
        / root
        / "forever/WTF/Account"
        / account
        / "1"
        / character
        / "SavedVariables/WowLab.lua"
    )


# Every capture whose record holds an export string (grep `["export"]` in
# the fixtures' WowLab.lua files; 2026-12-06).
RECORDED = {
    "macos-Labchard": _char("macos", "90000001#6", "Labchard-Labrealmg"),
    "macos-Labcharb": _char("macos", "90000001#6", "Labcharb-Labrealmf"),
    "macos-70058-Labchard": _char("macos-70058", "90000001#6", "Labchard-Labrealmg"),
    "macos-70425-Labchard": _char("macos-70425", "90000001#6", "Labchard-Labrealme"),
    "macos-70450-Sangraal": _char("macos-70450", "90000001#6", "Sangraal-Sett"),
    "macos-70450-Dangling": _char("macos-70450", "90000001#6", "Dangling-Participle"),
    "macos-70888-Sandgraal": _char("macos-70888", "LABACCOUNTA", "Sandgraal-Rizzen"),
    "macos-71139-Sandgraal": _char("macos-71139", "LABACCOUNTA", "Sandgraal-Rizzen"),
}
REAL = RECORDED["macos-70058-Labchard"]
REAL_STRING = "CIdBa0K/6fjlwoPQnhZ43PxtUAAAAAAAA4EA"  # that file's export, by hand
MANY = RECORDED["macos-71139-Sandgraal"]  # ten talents ranked


def _class(path: Path) -> tuple[str, labaddon.TraitTree, int | None]:
    record = labaddon.read_char(path)
    assert record.talents is not None
    section = record.talents.class_
    assert isinstance(section, labaddon.ClassTalents)
    assert section.export, "every listed capture records an export string"
    config = section.config
    assert isinstance(config, labaddon.TraitConfig)
    (tree,) = config.trees
    spec = record.spec
    return section.export, tree, spec.id if isinstance(spec, labaddon.Spec) else None


def _recorded_ranks(tree: labaddon.TraitTree) -> dict[int, int]:
    return {n.id: n.active_rank for n in tree.nodes if n.active_rank}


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
def data(tmp_path_factory: pytest.TempPathFactory) -> talents.TalentData:
    root = tmp_path_factory.mktemp("talentstring")
    gamedata = GameData(_Recordings(), cache_dir=root / "cache")
    with Lake(BUILD, gamedata=gamedata, lake_dir=root / "lake") as lake:
        return talents.load(lake, names=False)


# ─── the real strings ────────────────────────────────────────────────────────


@pytest.mark.parametrize("path", RECORDED.values(), ids=RECORDED.keys())
def test_real_string_decodes_to_the_ranks_recorded_beside_it(path: Path) -> None:
    text, tree, spec_id = _class(path)
    loadout = talentstring.decode(text)
    assert loadout.header.version == 2
    assert spec_id is not None and loadout.header.spec_id == spec_id
    assert not loadout.header.hash_zero
    applied = talentstring.apply(loadout, talentstring.nodes_from_record(tree))
    assert {n.node: n.rank for n in applied} == _recorded_ranks(tree)
    by_id = {n.id: n for n in tree.nodes}
    for n in applied:
        assert not n.granted
        assert n.entry == by_id[n.node].active_entry
        assert n.rank == by_id[n.node].ranks_purchased
        # A record without ranks means the node's maximum, and only then.
        assert n.full == (n.rank == by_id[n.node].max_ranks)


def test_the_strings_cover_full_and_partial_ranks_and_many_nodes() -> None:
    """What the real strings exercise, so a pass above is not vacuous."""
    loadouts = [talentstring.decode(_class(p)[0]) for p in RECORDED.values()]
    records = [r for lo in loadouts for r in lo.records]
    assert any(r.ranks is None for r in records)  # full rank
    assert any(r.ranks is not None for r in records)  # partial
    assert max(len(lo.records) for lo in loadouts) == 10
    assert {lo.header.spec_id for lo in loadouts} == {1482, 1490}


def test_the_record_string_by_hand() -> None:
    text, tree, _ = _class(REAL)
    assert text == REAL_STRING
    loadout = talentstring.decode(REAL_STRING)
    assert loadout.header.spec_id == 1490
    assert loadout.header.tree_hash == "1aadfcfa379630fa406798e1f713b714"
    assert loadout.bits == 216
    assert [(r.position, r.purchased, r.ranks, r.entry_index) for r in loadout.records] == [
        (49, True, 4, None)
    ]
    assert talentstring.apply(loadout, talentstring.nodes_from_record(tree)) == [
        talentstring.AppliedNode(node=105924, rank=4, granted=False, full=False, entry=130654)
    ]


@pytest.mark.parametrize("path", RECORDED.values(), ids=RECORDED.keys())
def test_the_recorded_tables_give_the_same_ranks_where_the_tree_matches(
    path: Path, data: talents.TalentData
) -> None:
    text, tree, _ = _class(path)
    table_tree = data.tree(tree.id)
    assert table_tree is not None
    if {n.id for n in table_tree.nodes} != {n.id for n in tree.nodes}:
        pytest.skip(f"tree {tree.id} at {BUILD} has other nodes than this record's build")
    tables = {s.id: s.max_ranks for s in talentstring.nodes_from_tables(table_tree)}
    if any(tables[n.id] != n.max_ranks for n in tree.nodes):
        # Node 105923 (tree 1116) has 2 ranks in every record from 1.60.1.70425
        # on and 5 in the tables of 1.60.1.70058: a full-rank record there reads
        # as another rank, which the game's tree hash would catch.
        pytest.skip(f"tree {tree.id} at {BUILD} has other maximum ranks than this record's build")
    applied = talentstring.apply(
        talentstring.decode(text), talentstring.nodes_from_tables(table_tree)
    )
    assert {n.node: n.rank for n in applied} == _recorded_ranks(tree)


def test_the_tables_match_the_acceptance_captures(data: talents.TalentData) -> None:
    """The ticket's two captures, `macos` and `macos-70058`, are read by the
    tables of 1.60.1.70058 too (not skipped above)."""
    for key in ("macos-Labchard", "macos-Labcharb", "macos-70058-Labchard"):
        _, tree, _ = _class(RECORDED[key])
        table_tree = data.tree(tree.id)
        assert table_tree is not None
        assert {n.id for n in table_tree.nodes} == {n.id for n in tree.nodes}
        tables = {s.id: s.max_ranks for s in talentstring.nodes_from_tables(table_tree)}
        assert all(tables[n.id] == n.max_ranks for n in tree.nodes)


def test_surrounding_whitespace_is_not_the_library_s_to_strip() -> None:
    with pytest.raises(LoadoutStringError, match="character 37"):
        talentstring.decode(REAL_STRING + "\n")


# ─── constructed hostile and boundary strings ────────────────────────────────


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        pytest.param("", "the string is empty", id="constructed-empty"),
        pytest.param("C", "header alone needs 26", id="constructed-one-character"),
        pytest.param(
            REAL_STRING[:10] + "!" + REAL_STRING[11:],
            r"character 11 \('!'\) is not one",
            id="constructed-outside-alphabet",
        ),
        pytest.param(
            REAL_STRING[:10] + chr(0x202E) + REAL_STRING[11:],
            r"character 11 \(U\+202E\)",
            id="constructed-bidi-control",
        ),
        pytest.param(
            REAL_STRING[:10] + "é" + REAL_STRING[11:],
            r"character 11 \('é'\)",
            id="constructed-non-ascii",
        ),
        pytest.param(REAL_STRING + "==", "padding '='", id="constructed-padded-equals"),
        pytest.param(REAL_STRING[:25], "header alone needs 26", id="constructed-truncated-header"),
        pytest.param("D" + REAL_STRING[1:], "format version is 3", id="constructed-version-3"),
        pytest.param("A" + REAL_STRING[1:], "format version is 0", id="constructed-version-0"),
        pytest.param(
            "C" + "A" * (talentstring.MAX_CHARS + 1),
            f"{talentstring.MAX_CHARS + 2} characters, more than any",
            id="constructed-over-length",
        ),
    ],
)
def test_constructed_string_is_refused_with_a_reason(text: str, reason: str) -> None:
    with pytest.raises(LoadoutStringError, match=reason):
        talentstring.decode(text)


class _Unread(str):
    """Constructed: a string that fails the test if anything walks it."""

    def __iter__(self):  # type: ignore[no-untyped-def]
        raise AssertionError("the string was read")

    def __getitem__(self, key):  # type: ignore[no-untyped-def]
        raise AssertionError("the string was read")


def test_constructed_huge_string_is_refused_before_it_is_read() -> None:
    """A string of 50 million characters is refused by its length alone:
    not one character of it is looked at, so nothing is allocated by what
    it holds. The subclass catches Python-level iteration and indexing only;
    a C-level walk of the buffer (`str.strip`, a regex) would not trip it,
    and `decode` makes none before its length check."""
    huge = _Unread("C" + "/" * 50_000_000)
    with pytest.raises(LoadoutStringError, match=r"50000001 characters.*was not read"):
        talentstring.decode(huge)


def test_constructed_longest_string_read_is_decoded_and_refused_by_the_tree() -> None:
    """Near `MAX_CHARS`, every record bit set: every record selected,
    purchased, partially ranked (63, the widest field) and a choice. It
    decodes to records the tree cannot hold, and `apply` refuses them."""
    # The real header's 26 characters end in four zero bits (four unselected
    # records); then 484 characters of set bits, 242 whole 12-bit records.
    text = REAL_STRING[:26] + "/" * 484
    assert len(text) <= talentstring.MAX_CHARS
    loadout = talentstring.decode(text)
    assert len(loadout.records) == 242
    assert all(r.ranks == 63 and r.entry_index == 3 for r in loadout.records)
    _, tree, _ = _class(REAL)
    with pytest.raises(LoadoutStringError, match="another tree"):
        talentstring.apply(loadout, talentstring.nodes_from_record(tree))


def test_constructed_record_cut_by_the_end_is_refused() -> None:
    """The header and then one character of set bits: the first record is
    selected, purchased, partially ranked, and its ranks run past the end."""
    text = REAL_STRING[:25] + "C" + "/"
    with pytest.raises(LoadoutStringError, match="ends inside the record of the talent"):
        talentstring.decode(text)


def test_constructed_padding_past_the_tree_is_refused() -> None:
    """The real string with four more `A` (24 zero bits) after it: the game
    would ignore them; wowlab refuses a string longer than its tree."""
    _, tree, _ = _class(REAL)
    loadout = talentstring.decode(REAL_STRING + "AAAA")
    with pytest.raises(LoadoutStringError, match="past the tree's last node"):
        talentstring.apply(loadout, talentstring.nodes_from_record(tree))


def test_constructed_tree_shorter_than_the_selection_is_refused() -> None:
    _, tree, _ = _class(REAL)
    slots = talentstring.nodes_from_record(tree)[:40]
    with pytest.raises(LoadoutStringError, match="position 50, and the tree has 40 nodes"):
        talentstring.apply(talentstring.decode(REAL_STRING), slots)


def test_constructed_string_shorter_than_the_tree_reads_the_rest_unselected() -> None:
    """The game reads a node past the string's end as not selected."""
    _, tree, _ = _class(MANY)
    slots = talentstring.nodes_from_record(tree) + [
        SlotNode(id=999_000 + i, max_ranks=1, entries=(1,)) for i in range(20)
    ]
    applied = talentstring.apply(talentstring.decode(_class(MANY)[0]), slots)
    assert {n.node: n.rank for n in applied} == _recorded_ranks(tree)


def _bits_to_text(bits: str) -> str:
    """Constructed: a string from a bit list, stream order (`bits[0]` is
    bit 0 of the first character), padded with zero bits."""
    bits += "0" * (-len(bits) % 6)
    return "".join(
        talentstring.ALPHABET[sum(int(b) << i for i, b in enumerate(bits[k : k + 6]))]
        for k in range(0, len(bits), 6)
    )


def _header_bits(spec: int = 1490) -> str:
    def le(value: int, width: int) -> str:
        return "".join(str((value >> i) & 1) for i in range(width))

    return le(2, 8) + le(spec, 16) + "0" * 128


def test_constructed_choice_granted_and_full_records() -> None:
    """A granted node, a choice node at full rank, and a choice entry the
    node lacks, on a hand-made three-node tree."""
    slots = [
        SlotNode(id=1, max_ranks=1, entries=(11,)),
        SlotNode(id=2, max_ranks=None, entries=(21, 22, 23), entry_max_ranks=(1, 2, 3)),
        SlotNode(id=3, max_ranks=1, entries=(31,)),
    ]
    # node 1 granted ("10"); node 2 purchased, full, choice index 2 ("1 1 0 1 01");
    # node 3 not selected ("0").
    text = _bits_to_text(_header_bits() + "10" + "110101" + "0")
    loadout = talentstring.decode(text)
    assert loadout.header.hash_zero
    assert talentstring.apply(loadout, slots) == [
        talentstring.AppliedNode(node=1, rank=0, granted=True, full=False, entry=11),
        talentstring.AppliedNode(node=2, rank=3, granted=False, full=True, entry=23),
    ]
    beyond = _bits_to_text(_header_bits() + "0" + "110111" + "0")  # index 3 of three entries
    with pytest.raises(LoadoutStringError, match="entry 4, and it has 3"):
        talentstring.apply(talentstring.decode(beyond), slots)
    unknown = _bits_to_text(_header_bits() + "0" + "1100" + "0")  # full, no maximum known
    with pytest.raises(LoadoutStringError, match="maximum rank is not known"):
        talentstring.apply(talentstring.decode(unknown), slots)


@pytest.mark.parametrize("length", range(0, 60))
def test_constructed_every_prefix_is_read_or_refused(length: int) -> None:
    """Every prefix of a real string either decodes or is refused with
    `LoadoutStringError`, never another exception."""
    text = _class(MANY)[0][:length]
    with contextlib.suppress(LoadoutStringError):
        talentstring.decode(text)


def test_a_newer_string_read_with_older_tables_takes_the_older_maximum(
    data: talents.TalentData,
) -> None:
    """Real, across builds: the `macos-71139` string holds node 105923 at full
    rank, 2 in that record, and the 1.60.1.70058 tables give
    it 5. The decode follows the tables it is given; only the game's tree
    hash, which wowlab cannot compute, would tell the two builds apart."""
    text, tree, _ = _class(MANY)
    table_tree = data.tree(tree.id)
    assert table_tree is not None
    loadout = talentstring.decode(text)
    by_record = {
        n.node: n.rank for n in talentstring.apply(loadout, talentstring.nodes_from_record(tree))
    }
    by_tables = {
        n.node: n.rank
        for n in talentstring.apply(loadout, talentstring.nodes_from_tables(table_tree))
    }
    assert (by_record[105923], by_tables[105923]) == (2, 5)
    assert {k: v for k, v in by_record.items() if k != 105923} == {
        k: v for k, v in by_tables.items() if k != 105923
    }


def test_tables_read_tiered_and_choice_by_node_type(data: talents.TalentData) -> None:
    """Real: node 110298 (tree 1188) has five entries of one rank each and
    `Type` 1, so it is tiered, at most 5, whatever its entry count says.
    Every other node of the recorded tables has `Type` 0 and one entry or
    none."""
    tree = data.tree(1188)
    assert tree is not None
    (slot,) = [s for s in talentstring.nodes_from_tables(tree) if s.id == 110298]
    assert slot.node_type == talentstring.NODE_TIERED
    assert slot.tiered and not slot.choice
    assert slot.max_ranks == 5 and slot.entry_max_ranks == (1, 1, 1, 1, 1)
    others = [s for t in data.trees for s in talentstring.nodes_from_tables(t) if s.id != 110298]
    assert all(s.node_type == 0 and len(s.entries) <= 1 for s in others)


def test_constructed_multi_entry_node_that_is_not_tiered_has_no_maximum() -> None:
    """Constructed: a node of two entries of `Type` 2 (a choice) bought at
    full rank with no choice bit: its maximum is not known, and it is
    refused; with the choice bit it takes the chosen entry's."""
    slots = [
        SlotNode(
            id=7,
            max_ranks=None,
            entries=(71, 72),
            entry_max_ranks=(2, 3),
            node_type=2,
        )
    ]
    assert slots[0].choice and not slots[0].tiered
    no_choice = _bits_to_text(_header_bits() + "1100")
    with pytest.raises(LoadoutStringError, match="maximum rank is not known"):
        talentstring.apply(talentstring.decode(no_choice), slots)
    chosen = _bits_to_text(_header_bits() + "110110")  # entry index 1
    assert talentstring.apply(talentstring.decode(chosen), slots) == [
        talentstring.AppliedNode(node=7, rank=3, granted=False, full=True, entry=72)
    ]
