"""geardiff: your gear against another player's, slot by slot (M25-33).

Both sides are saved Blizzard profiles (`bnet.load_profile`): the
equipment the player fetched on their own click (ADR-0040 (2)). Nothing is
fetched here and nothing is read from an install.

Each slot is compared by item level when both items have one, else by
their stats, armor and weapon damage per second as Blizzard lists them.
The other player out-gears you in a slot when their item level is higher,
or, with no item level to compare, when they have at least as much of
every stat as you there and more of one. Forever's equipment replies give
no item level (the owner's saved fetches, 2026-12-08), so on Forever the
stats decide.

A two-hander against a pair of one-handed items (or a one-hander and a
shield or off-hand item) is compared as one row, both hands together: the
pair's stats summed, and the item level the client's average counts for
both hands (a two-hander counted in each hand, an empty hand as nothing).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from wowlab_core.bnet import BnetItem, BnetProfile

__all__ = [
    "ARMOR",
    "DPS",
    "GearDiff",
    "SlotDiff",
    "StatGap",
    "Verdict",
    "compare",
    "gap_words",
    "slot_words",
]

Verdict = Literal["theirs", "yours", "even", "mixed", "unknown"]

# The keys the rows use for an item's armor and a weapon's damage per
# second, which Blizzard lists beside the stats, not among them.
ARMOR = "ARMOR"
DPS = "DPS"
_NAMES = {ARMOR: "Armor", DPS: "Damage per second"}

_MAIN = "MAIN_HAND"
_OFF = "OFF_HAND"
_TWO_HAND = "TWOHWEAPON"
_HANDS = "HANDS_PAIR"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class StatGap(_Model):
    """One stat the two sides differ in: yours, theirs, and `difference`
    (theirs less yours: positive when they have more)."""

    stat: str
    name: str | None
    yours: float
    theirs: float
    difference: float


class SlotDiff(_Model):
    """One slot, or both hands together (`slot` is `HANDS_PAIR`) when one
    side holds a two-hander and the other does not. `yours` and `theirs`
    are the items worn there (empty for an empty slot). The item levels are
    None when an item has none; `stats` holds only the stats that differ.
    `verdict`: `theirs` (they out-gear you here), `yours`, `even`, `mixed`
    (each ahead in something) or `unknown` (nothing to compare)."""

    slot: str
    slot_name: str
    yours: list[BnetItem]
    theirs: list[BnetItem]
    item_level_yours: float | None
    item_level_theirs: float | None
    item_level_difference: float | None
    stats: list[StatGap]
    verdict: Verdict


class GearDiff(_Model):
    """Your gear against theirs: every slot either side fills, the slots
    where they out-gear you (`outgeared`, by slot name), each verdict's
    count, the stats summed over all the gear (`totals`, only those that
    differ), and the equipped item level each profile gives."""

    slots: list[SlotDiff]
    outgeared: list[str]
    counts: dict[str, int]
    totals: list[StatGap]
    equipped_item_level_yours: int | None
    equipped_item_level_theirs: int | None
    stats_listed: bool  # whether either side's gear lists a stat, armor or damage per second


def _key(item: BnetItem) -> str | None:
    return item.slot or item.slot_name


def _amounts(items: Iterable[BnetItem]) -> dict[str, float]:
    out: dict[str, float] = {}
    for item in items:
        for s in item.stats:
            out[s.stat] = out.get(s.stat, 0.0) + s.value
        if item.armor is not None:
            out[ARMOR] = out.get(ARMOR, 0.0) + item.armor
        if item.dps is not None:
            out[DPS] = out.get(DPS, 0.0) + item.dps
    return out


def _names(items: Iterable[BnetItem]) -> dict[str, str]:
    out = dict(_NAMES)
    for item in items:
        for s in item.stats:
            if s.name is not None:
                out.setdefault(s.stat, s.name)
    return out


def _gaps(yours: Sequence[BnetItem], theirs: Sequence[BnetItem]) -> list[StatGap]:
    a = _amounts(yours)
    b = _amounts(theirs)
    names = _names([*yours, *theirs])
    order = list(dict.fromkeys([*a, *b]))
    out: list[StatGap] = []
    for stat in order:
        mine = round(a.get(stat, 0.0), 2)
        other = round(b.get(stat, 0.0), 2)
        if mine != other:
            out.append(
                StatGap(
                    stat=stat,
                    name=names.get(stat),
                    yours=mine,
                    theirs=other,
                    difference=round(other - mine, 2),
                )
            )
    return out


def _two_hander(items: Sequence[BnetItem]) -> bool:
    return any(i.inventory_type == _TWO_HAND for i in items)


def _level(items: Sequence[BnetItem], hands: int) -> float | None:
    """The item level of `items` over `hands` places: an empty place counts
    as nothing, a two-hander fills both hands. None when an item has none
    or nothing is worn."""
    if not items or any(i.item_level is None for i in items):
        return None
    if hands == 2 and _two_hander(items):
        return float(max(i.item_level or 0 for i in items))
    return round(sum(i.item_level or 0 for i in items) / hands, 2)


def _verdict(
    yours: Sequence[BnetItem],
    theirs: Sequence[BnetItem],
    level_gap: float | None,
    gaps: Sequence[StatGap],
) -> Verdict:
    if sorted(i.item_id or 0 for i in yours) == sorted(i.item_id or 0 for i in theirs) and all(
        i.item_id is not None for i in [*yours, *theirs]
    ):
        return "even"
    if level_gap is not None and level_gap != 0:
        return "theirs" if level_gap > 0 else "yours"
    if gaps:
        up = any(g.difference > 0 for g in gaps)
        down = any(g.difference < 0 for g in gaps)
        if up and down:
            return "mixed"
        return "theirs" if up else "yours"
    if level_gap == 0:
        return "even"
    if yours and theirs and not _amounts([*yours, *theirs]):
        return "unknown"
    return "even"


def _row(
    slot: str, name: str, yours: list[BnetItem], theirs: list[BnetItem], hands: int
) -> SlotDiff:
    mine = _level(yours, hands)
    other = _level(theirs, hands)
    level_gap = round(other - mine, 2) if mine is not None and other is not None else None
    gaps = _gaps(yours, theirs)
    return SlotDiff(
        slot=slot,
        slot_name=name,
        yours=yours,
        theirs=theirs,
        item_level_yours=mine,
        item_level_theirs=other,
        item_level_difference=level_gap,
        stats=gaps,
        verdict=_verdict(yours, theirs, level_gap, gaps),
    )


def _by_slot(items: Sequence[BnetItem]) -> dict[str, list[BnetItem]]:
    out: dict[str, list[BnetItem]] = {}
    for item in items:
        key = _key(item)
        if key is not None:
            out.setdefault(key, []).append(item)
    return out


def _slot_name(key: str, *sides: dict[str, list[BnetItem]]) -> str:
    for side in sides:
        for item in side.get(key, []):
            if item.slot_name:
                return item.slot_name
    return key.replace("_", " ").title()


def compare(yours: BnetProfile, theirs: BnetProfile) -> GearDiff:
    """Your saved profile's gear against theirs, slot by slot, in the order
    your equipment lists the slots, then the slots only theirs fills."""
    mine = _by_slot(yours.equipment)
    other = _by_slot(theirs.equipment)
    keys = list(dict.fromkeys([*mine, *other]))
    hands_mine = [*mine.get(_MAIN, []), *mine.get(_OFF, [])]
    hands_other = [*other.get(_MAIN, []), *other.get(_OFF, [])]
    pair = _two_hander(hands_mine) != _two_hander(hands_other)
    rows: list[SlotDiff] = []
    for key in keys:
        if pair and key in (_MAIN, _OFF):
            if any(r.slot == _HANDS for r in rows):
                continue
            main = _slot_name(_MAIN, mine, other)
            off = _slot_name(_OFF, mine, other)
            rows.append(_row(_HANDS, f"{main} and {off}", hands_mine, hands_other, 2))
            continue
        rows.append(
            _row(key, _slot_name(key, mine, other), mine.get(key, []), other.get(key, []), 1)
        )
    counts = dict.fromkeys(("theirs", "yours", "even", "mixed", "unknown"), 0)
    for r in rows:
        counts[r.verdict] += 1
    you_c = yours.character
    them_c = theirs.character
    return GearDiff(
        slots=rows,
        outgeared=[r.slot_name for r in rows if r.verdict == "theirs"],
        counts=counts,
        totals=_gaps(yours.equipment, theirs.equipment),
        equipped_item_level_yours=you_c.equipped_item_level if you_c is not None else None,
        equipped_item_level_theirs=them_c.equipped_item_level if them_c is not None else None,
        stats_listed=bool(_amounts([*yours.equipment, *theirs.equipment])),
    )


def _items_words(items: Sequence[BnetItem]) -> str:
    if not items:
        return "nothing"
    return " and ".join(i.name or (f"item {i.item_id}" if i.item_id else "an item") for i in items)


def _number(value: float) -> str:
    return str(int(value)) if value == int(value) else f"{value:.1f}"


def gap_words(gaps: Sequence[StatGap]) -> str:
    """Each stat gap as `+3 Stamina` (theirs less yours), at most eight."""
    said = [
        f"{'+' if g.difference > 0 else ''}{_number(g.difference)} {g.name or g.stat}"
        for g in gaps[:8]
    ]
    more = len(gaps) - 8
    return ", ".join(said) + (f" and {more} more" if more > 0 else "")


_VERDICT_WORDS: dict[str, str] = {
    "theirs": "they out-gear you",
    "yours": "you out-gear them",
    "even": "even",
    "mixed": "each ahead in something",
    "unknown": "nothing to compare",
}


def slot_words(row: SlotDiff) -> str:
    """One slot in words: what each side wears, the item level gap, the
    stat gaps from their side, and the verdict."""
    parts = [f"you {_items_words(row.yours)}, they {_items_words(row.theirs)}"]
    if row.item_level_difference is not None and row.item_level_difference != 0:
        d = row.item_level_difference
        parts.append(f"item level {'+' if d > 0 else ''}{_number(d)} for them")
    if row.stats:
        parts.append(f"they have {gap_words(row.stats)}")
    return f"{row.slot_name}: {'; '.join(parts)} ({_VERDICT_WORDS[row.verdict]})"
