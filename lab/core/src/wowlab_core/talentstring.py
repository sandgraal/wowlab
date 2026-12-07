"""talentstring: decode the game's talent loadout string (M12-07, carried as M25-46).

Spec: docs/LAB_PLAN.md §14.3 ("Loadout string") and docs/LAB_FORMATS.md §13,
which was written from Blizzard's interface code (`ExportUtil.lua` and
`Blizzard_ClassTalentImportExport.lua`). **Decode only**: encoding needs the
tree hash, which wowlab cannot compute (§14.5 D6).

**The text.** One character per 6 bits from the base64 alphabet, no padding,
no separators; the stream is little-endian at every level (bit i of the
stream is bit i mod 6 of character i div 6; a value is read low bit first).

**The header** is 152 bits: the serialization version (8), the
specialization id (16) and the tree hash (16 bytes). The hash is reported,
never checked: wowlab cannot compute it, so it cannot tell a string made for
another build of the tree (all zero means "skip the check" to the game).

**The content** is one record per node of the class's tree, in the order
`C_Traits.GetTreeNodes` returns them, which the format reference reads as
ascending by node id: a selected bit; when selected, a purchased bit (0 is
a node the game grants); when purchased, a partially-ranked bit with 6 bits
of ranks when set (else the node's maximum), then a choice bit with a 2-bit
entry index when set. Each record says its own length, so `decode` reads
them without the tree, by position; `apply` gives each position its node.

**Checked on real strings (2026-12-06).** Every export string the lab-addon
recorded in the committed captures (eight, two classes, builds 1.60.1.70058
to 1.60.1.71139) decodes, with the record's node ids in ascending order, to
exactly the ranks recorded beside it, and its header's specialization id is
the recorded `spec.id`. The serialization version is 2 in all of them. What
stays **[verify]**: the order on a tree whose node ids the record does not
give (the tables' ids, ascending, are used), a granted node (none is in a
capture), a choice node and its entry index (none in a capture), and a
tiered node's maximum (the sum of its entries', as the format reference
reads the import). Which nodes are tiered and which are choices is read
from `TraitNode.Type` (`NODE_TIERED`, `NODE_CHOICE`: community
documentation, **[verify]**), not from how many entries a node has: node
110298 (tree 1188) has five entries of one rank each and `Type` 1, tiered.

**The string does not name its build,** and the tree hash does not cover
maximum ranks (tree 1116's hash stayed the same while entry 130653's maximum
went from 5 to 2; docs/LAB_FORMATS.md §13). A node at full rank carries no
rank: it takes the maximum of the tables (or record) it is placed with.

**Stricter than the game, on purpose.** The game skips a character outside
the alphabet (probably, **[verify]**), raises a Lua error on a record cut
by the end of the string, and ignores what follows the tree's last node.
wowlab refuses each with a reason: a string the game wrote never has one.
A string longer than `MAX_CHARS` is refused before it is read; nothing is
allocated by any number the string holds (the widest field is 6 bits).

Nothing here names a flavor, a product or a build (L6).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Final

from pydantic import BaseModel, ConfigDict

from wowlab_core import labaddon, talents

__all__ = [
    "ALPHABET",
    "HEADER_BITS",
    "MAX_CHARS",
    "NODE_CHOICE",
    "NODE_TIERED",
    "VERSIONS",
    "AppliedNode",
    "DecodedLoadout",
    "Header",
    "LoadoutStringError",
    "Record",
    "SlotNode",
    "apply",
    "decode",
    "nodes_from_record",
    "nodes_from_tables",
]

ALPHABET: Final = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
_VALUE: Final = {c: i for i, c in enumerate(ALPHABET)}
_CHAR_BITS: Final = 6

VERSIONS: Final = frozenset({2})
"""Serialization versions this decoder reads: the version of every string in
the captures (2026-12-06). The layout of another version is not known, so a
string of one is refused, as the game refuses a version not its own. A
format version, not a flavor or a build."""

HEADER_BITS: Final = 8 + 16 + 16 * 8
_HEADER_CHARS: Final = -(-HEADER_BITS // _CHAR_BITS)  # 26

MAX_CHARS: Final = 512
"""The longest string read. The captures' strings are 36 to 43 characters;
512 holds the header and 243 nodes each at its widest record (12 bits),
four times the largest tree in the tables (54 nodes at 1.60.1.70058).
A longer string is refused before a bit of it is read."""

NODE_TIERED: Final = 1
"""`TraitNode.Type` read as a tiered node: its ranks spread over its entries
in order, its maximum their sum (community documentation, **[verify]**)."""

NODE_CHOICE: Final = frozenset({2, 3})
"""`TraitNode.Type` values read as a choice node (Selection and
SubTreeSelection): one entry chosen, its maximum the chosen entry's
(community documentation, **[verify]**). Neither is in the recorded tables."""

_RANK_BITS: Final = 6
_ENTRY_BITS: Final = 2


class LoadoutStringError(ValueError):
    """A string the decoder refuses; the message says why, in the player's
    words."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class Header(_Model):
    """The string's header. `tree_hash` is the 16 bytes as hex; all zero
    (`hash_zero`) asks the game to skip its tree check."""

    version: int
    spec_id: int
    tree_hash: str
    hash_zero: bool


class Record(_Model):
    """One selected node's record, by its position in the tree's node order
    (0 is the first node). `ranks` is the partial ranks when the string gives
    them, None for the node's maximum (or for a granted node); `entry_index`
    is the chosen entry's zero-based index on a choice node."""

    position: int
    purchased: bool
    ranks: int | None
    entry_index: int | None


class DecodedLoadout(_Model):
    """The header, each selected node's record, and `positions`: how many
    node records the string holds (selected or not), with the padding bits
    of its last character counted as unselected records."""

    header: Header
    records: tuple[Record, ...]
    positions: int
    bits: int


class SlotNode(_Model):
    """A node of the tree as `apply` needs it: its id, its maximum rank
    (None when not known), its entry ids in order, each entry's maximum rank
    and the node's `TraitNode.Type`, when known (the tables give both; a
    record gives neither)."""

    id: int
    max_ranks: int | None
    entries: tuple[int, ...]
    entry_max_ranks: tuple[int, ...] | None = None
    node_type: int | None = None

    @property
    def tiered(self) -> bool:
        """Several entries and the tiered `Type` (**[verify]**)."""
        return self.node_type == NODE_TIERED and len(self.entries) > 1

    @property
    def choice(self) -> bool:
        """A choice node by its `Type` (**[verify]**)."""
        return self.node_type in NODE_CHOICE


class AppliedNode(_Model):
    """A selected node with its rank: the ranks purchased (0 for a node the
    game grants, `granted`), and the entry: the chosen one on a choice node,
    the node's only entry otherwise, None for a node of several entries
    without a choice."""

    node: int
    rank: int
    granted: bool
    full: bool  # the string gave no ranks: the node's maximum
    entry: int | None


class _Bits:
    """The string's bit stream, read low bit first."""

    def __init__(self, values: Sequence[int]) -> None:
        self._values = values
        self.size = len(values) * _CHAR_BITS
        self.at = 0

    def take(self, width: int, what: str) -> int:
        if self.at + width > self.size:
            raise LoadoutStringError(f"the string ends inside {what}: it is cut short")
        out = 0
        for i in range(width):
            bit = self.at + i
            out |= ((self._values[bit // _CHAR_BITS] >> (bit % _CHAR_BITS)) & 1) << i
        self.at += width
        return out


def _values(text: str) -> list[int]:
    if not text:
        raise LoadoutStringError("the string is empty")
    if len(text) > MAX_CHARS:
        raise LoadoutStringError(
            f"the string is {len(text)} characters, more than any loadout string "
            f"({MAX_CHARS} at most); it was not read"
        )
    out: list[int] = []
    for i, char in enumerate(text, 1):
        value = _VALUE.get(char)
        if value is None:
            if char == "=":
                raise LoadoutStringError(
                    f"character {i} is the padding '=', which the game's loadout strings never hold"
                )
            shown = repr(char) if char.isprintable() else f"U+{ord(char):04X}"
            raise LoadoutStringError(
                f"character {i} ({shown}) is not one a loadout string is made of "
                "(A-Z, a-z, 0-9, + and /)"
            )
        out.append(value)
    if len(out) < _HEADER_CHARS:
        raise LoadoutStringError(
            f"the string is {len(out)} characters; a loadout string's header alone "
            f"needs {_HEADER_CHARS}"
        )
    return out


def decode(text: str) -> DecodedLoadout:
    """The header and the node records of `text`, by position. Raises
    `LoadoutStringError` with the reason for a string it refuses; never
    anything else for any `str`."""
    bits = _Bits(_values(text))
    version = bits.take(8, "the header")
    if version not in VERSIONS:
        known = ", ".join(str(v) for v in sorted(VERSIONS))
        raise LoadoutStringError(
            f"the string's format version is {version}; wowlab reads version {known}"
        )
    spec_id = bits.take(16, "the header")
    digest = bytes(bits.take(8, "the header") for _ in range(16))
    header = Header(
        version=version, spec_id=spec_id, tree_hash=digest.hex(), hash_zero=not any(digest)
    )
    records: list[Record] = []
    position = 0
    while bits.at < bits.size:
        what = f"the record of the talent at position {position + 1}"
        if bits.take(1, what):
            purchased = bool(bits.take(1, what))
            ranks: int | None = None
            entry: int | None = None
            if purchased:
                if bits.take(1, what):
                    ranks = bits.take(_RANK_BITS, what)
                if bits.take(1, what):
                    entry = bits.take(_ENTRY_BITS, what)
            records.append(
                Record(position=position, purchased=purchased, ranks=ranks, entry_index=entry)
            )
        position += 1
    return DecodedLoadout(header=header, records=tuple(records), positions=position, bits=bits.size)


def nodes_from_record(tree: labaddon.TraitTree) -> list[SlotNode]:
    """A recorded class-talent tree's nodes in the game's order (ascending
    id), with the maximum ranks the client gave."""
    return [
        SlotNode(id=n.id, max_ranks=n.max_ranks, entries=tuple(n.entries))
        for n in sorted(tree.nodes, key=lambda n: n.id)
    ]


def nodes_from_tables(tree: talents.TalentTree) -> list[SlotNode]:
    """A tree's nodes from one build's tables in ascending id, the order the
    game's node list is read as (**[verify]** where no record gives the
    ids). A node's maximum is its one entry's, or, for a tiered node
    (`NODE_TIERED`), the sum of its entries'; a node of several entries that
    is not tiered has none of its own (a choice takes the chosen entry's)."""
    out: list[SlotNode] = []
    for n in sorted(tree.nodes, key=lambda n: n.id):
        maxima = tuple(e.max_ranks for e in n.entries)
        if len(maxima) == 1:
            most: int | None = maxima[0]
        elif maxima and n.type == NODE_TIERED:
            most = sum(maxima)
        else:
            most = None
        out.append(
            SlotNode(
                id=n.id,
                max_ranks=most,
                entries=tuple(e.id for e in n.entries),
                entry_max_ranks=maxima,
                node_type=n.type,
            )
        )
    return out


def apply(loadout: DecodedLoadout, nodes: Iterable[SlotNode]) -> list[AppliedNode]:
    """Each selected node of `loadout` with its rank, its position given by
    `nodes` (the tree's nodes in the game's order). Raises
    `LoadoutStringError` when the string does not fit the tree: a selected
    position past its last node, more than a character's padding after it,
    an entry index the node lacks, or a maximum rank that is not known."""
    slots = list(nodes)
    past = [r for r in loadout.records if r.position >= len(slots)]
    if past:
        raise LoadoutStringError(
            f"the string selects a talent at position {past[0].position + 1}, and the tree "
            f"has {len(slots)} nodes: it was made for another tree, or another build of it"
        )
    spare = loadout.positions - len(slots)
    if spare >= _CHAR_BITS:
        raise LoadoutStringError(
            f"the string runs {spare} bits past the tree's last node: it was made for "
            "another tree, or padded"
        )
    out: list[AppliedNode] = []
    for record in loadout.records:
        slot = slots[record.position]
        entry: int | None = slot.entries[0] if len(slot.entries) == 1 else None
        most = slot.max_ranks
        if record.entry_index is not None:
            if record.entry_index >= len(slot.entries):
                raise LoadoutStringError(
                    f"node {slot.id} is given entry {record.entry_index + 1}, and it has "
                    f"{len(slot.entries)}"
                )
            entry = slot.entries[record.entry_index]
            if slot.entry_max_ranks is not None:
                most = slot.entry_max_ranks[record.entry_index]
        if not record.purchased:
            out.append(AppliedNode(node=slot.id, rank=0, granted=True, full=False, entry=entry))
            continue
        if record.ranks is None:
            if most is None:
                raise LoadoutStringError(
                    f"node {slot.id} is at its full rank, and its maximum rank is not known"
                )
            rank, full = most, True
        else:
            rank, full = record.ranks, False
        out.append(AppliedNode(node=slot.id, rank=rank, granted=False, full=full, entry=entry))
    return out
