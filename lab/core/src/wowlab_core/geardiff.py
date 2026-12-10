"""geardiff: your gear against another player's, slot by slot (M25-33).

Both sides are saved Blizzard profiles (`bnet.load_profile`): the
equipment the player fetched on their own click (ADR-0040 (2)). Nothing is
fetched here and nothing is read from an install.

Each slot is compared by item level when both items have one, else by
their stats, armor and weapon damage per second as Blizzard lists them.
The other player out-gears you in a slot when their item level is higher,
or, with no item-level gap, when they have at least as much of every
listed stat, armor and weapon damage there and more of one. Forever's
equipment replies give no item level (the owner's saved fetches,
2026-12-08), so on Forever the stats decide. The same item id is no
shortcut: a random-suffix copy or an upgraded copy differs in its stats or
level. Hidden stats (Blizzard's `is_hidden`) are listed and never decide.
Enchants, gems, on-use and equip effects and set bonuses are not counted.

Rings and trinkets: the two of each kind are matched by item id first, then
what is left in slot order, so two rings worn in swapped slots are the same
rings.

A two-hander against a pair of one-handed items (or a one-hander and a
shield or off-hand item) is compared as one row, both hands together: the
pair's stats summed, and the item level averaged over both hands (a lone
two-hander fills both, an empty hand counts as nothing). Each hand's weapon
damage per second is shown on its own there (`dps_yours`, `dps_theirs`),
never summed, and does not decide the row. A bow, gun or crossbow
(`RANGED`, `RANGEDRIGHT`) worn in the main hand, with no off-hand item,
counts as filling both hands, for clients that put ranged weapons in the
main hand (unconfirmed which); Forever's saved fetches hold one only in
the ranged slot.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from wowlab_core.bnet import BnetItem, BnetProfile

__all__ = [
    "ARMOR",
    "DPS",
    "VERDICT_WORDS",
    "GearDiff",
    "SlotDiff",
    "StatGap",
    "Verdict",
    "compare",
    "gap_words",
    "headline",
    "slot_words",
    "stat_label",
]

Verdict = Literal["theirs", "yours", "even", "mixed", "unknown"]

# The keys the rows use for an item's armor and a weapon's damage per
# second, which Blizzard lists beside the stats, not among them.
ARMOR = "ARMOR"
DPS = "DPS"
_NAMES = {ARMOR: "Armor", DPS: "Damage per second"}

_MAIN = "MAIN_HAND"
_OFF = "OFF_HAND"
_TWO_HANDED = frozenset({"TWOHWEAPON"})
# A ranged weapon in the main hand, with no off-hand item, fills both hands
# (see the module note; unconfirmed which clients put one there).
_TWO_HANDED_IN_MAIN = frozenset({"RANGED", "RANGEDRIGHT"})
_HANDS = "HANDS_PAIR"
# The paired slots whose two items are matched by item id (Blizzard's slot
# type words).
_PAIRED = re.compile(r"\A(FINGER|TRINKET)_[12]\Z")


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class StatGap(_Model):
    """One stat the two sides differ in: yours, theirs, and `difference`
    (theirs less yours: positive when they have more). `hidden`: a stat the
    game's tooltip does not show, which never decides a slot."""

    stat: str
    name: str | None
    yours: float
    theirs: float
    difference: float
    hidden: bool = False


class SlotDiff(_Model):
    """One slot, or both hands together (`slot` is `HANDS_PAIR`) when one
    side holds a two-hander and the other does not. `yours` and `theirs`
    are the items worn there (empty for an empty slot). The item levels are
    None when an item has none; `stats` holds only the stats that differ.
    In a `HANDS_PAIR` row, `dps_yours` and `dps_theirs` are each hand's
    weapon damage per second (empty elsewhere) and DPS is not among `stats`.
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
    dps_yours: list[float] = []
    dps_theirs: list[float] = []
    verdict: Verdict


class GearDiff(_Model):
    """Your gear against theirs: every slot either side fills, the slots
    where they out-gear you (`outgeared`, by slot name), each verdict's
    count, the stats summed over all the gear (`totals`, only those that
    differ; weapon damage per second is not summed), and the equipped item
    level each profile gives."""

    slots: list[SlotDiff]
    outgeared: list[str]
    counts: dict[str, int]
    totals: list[StatGap]
    equipped_item_level_yours: int | None
    equipped_item_level_theirs: int | None
    stats_listed: bool  # whether either side's gear lists a stat, armor or damage per second


def _key(item: BnetItem) -> str | None:
    return item.slot or item.slot_name


_Amount = tuple[str, bool]  # a stat's key, and whether it is hidden


def _amounts(items: Iterable[BnetItem], *, dps: bool = True) -> dict[_Amount, float]:
    out: dict[_Amount, float] = {}
    for item in items:
        for s in item.stats:
            k = (s.stat, s.hidden)
            out[k] = out.get(k, 0.0) + s.value
        if item.armor is not None:
            out[(ARMOR, False)] = out.get((ARMOR, False), 0.0) + item.armor
        if dps and item.dps is not None:
            out[(DPS, False)] = out.get((DPS, False), 0.0) + item.dps
    return out


def _names(items: Iterable[BnetItem]) -> dict[str, str]:
    out = dict(_NAMES)
    for item in items:
        for s in item.stats:
            if s.name is not None:
                out.setdefault(s.stat, s.name)
    return out


def _gaps(
    yours: Sequence[BnetItem], theirs: Sequence[BnetItem], *, dps: bool = True
) -> list[StatGap]:
    a = _amounts(yours, dps=dps)
    b = _amounts(theirs, dps=dps)
    names = _names([*yours, *theirs])
    out: list[StatGap] = []
    for key in dict.fromkeys([*a, *b]):
        stat, hidden = key
        mine = round(a.get(key, 0.0), 2)
        other = round(b.get(key, 0.0), 2)
        if mine != other:
            out.append(
                StatGap(
                    stat=stat,
                    name=names.get(stat),
                    yours=mine,
                    theirs=other,
                    difference=round(other - mine, 2),
                    hidden=hidden,
                )
            )
    return out


def _fills_both_hands(item: BnetItem, *, off_hand: bool) -> bool:
    kind = item.inventory_type
    if kind in _TWO_HANDED:
        return True
    return not off_hand and kind in _TWO_HANDED_IN_MAIN and _key(item) == _MAIN


def _two_hander(items: Sequence[BnetItem]) -> bool:
    """Whether one side's hands hold a two-hander (`items` are that side's
    main-hand and off-hand items)."""
    off_hand = any(_key(i) == _OFF for i in items)
    return any(_fills_both_hands(i, off_hand=off_hand) for i in items)


def _level(items: Sequence[BnetItem], hands: int) -> float | None:
    """The item level of `items` over `hands` places: a lone two-hander
    fills both hands, an empty place counts as nothing, anything else is
    averaged (two two-handers, one per hand, too). None when an item has
    none or nothing is worn."""
    if not items or any(i.item_level is None for i in items):
        return None
    if hands == 2 and len(items) == 1 and _two_hander(items):
        return float(items[0].item_level or 0)
    return round(sum(i.item_level or 0 for i in items) / hands, 2)


def _verdict(
    yours: Sequence[BnetItem],
    theirs: Sequence[BnetItem],
    level_gap: float | None,
    gaps: Sequence[StatGap],
    *,
    dps: bool = True,
) -> Verdict:
    if level_gap is not None and level_gap != 0:
        return "theirs" if level_gap > 0 else "yours"
    deciding = [g for g in gaps if not g.hidden]
    if deciding:
        up = any(g.difference > 0 for g in deciding)
        down = any(g.difference < 0 for g in deciding)
        if up and down:
            return "mixed"
        return "theirs" if up else "yours"
    if level_gap == 0:
        return "even"
    listed = [k for k in _amounts([*yours, *theirs], dps=dps) if not k[1]]
    if yours and theirs and not listed:
        return "unknown"
    return "even"


def _row(
    slot: str, name: str, yours: list[BnetItem], theirs: list[BnetItem], hands: int
) -> SlotDiff:
    mine = _level(yours, hands)
    other = _level(theirs, hands)
    level_gap = round(other - mine, 2) if mine is not None and other is not None else None
    pair = slot == _HANDS
    gaps = _gaps(yours, theirs, dps=not pair)
    return SlotDiff(
        slot=slot,
        slot_name=name,
        yours=yours,
        theirs=theirs,
        item_level_yours=mine,
        item_level_theirs=other,
        item_level_difference=level_gap,
        stats=gaps,
        dps_yours=[i.dps for i in yours if i.dps is not None] if pair else [],
        dps_theirs=[i.dps for i in theirs if i.dps is not None] if pair else [],
        verdict=_verdict(yours, theirs, level_gap, gaps, dps=not pair),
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


def _name_of(item: BnetItem) -> str:
    key = _key(item) or "?"
    return item.slot_name or key.replace("_", " ").title()


def _paired_rows(
    family: list[str], mine: dict[str, list[BnetItem]], other: dict[str, list[BnetItem]]
) -> list[SlotDiff]:
    """The two rings (or trinkets) of each side, matched by item id first,
    then what is left in slot order. Each row takes the slot of your item
    (else theirs), or, when an earlier row has it, a slot of the pair still
    unused, so no slot is named twice."""
    keys = sorted(family)
    match = _PAIRED.match(keys[0])
    places = [f"{match.group(1)}_1", f"{match.group(1)}_2"] if match is not None else []
    left = [i for k in keys for i in mine.get(k, [])]
    right = [i for k in keys for i in other.get(k, [])]
    pairs: list[tuple[BnetItem | None, BnetItem | None]] = []
    rest: list[BnetItem] = []
    for a in left:
        at = next(
            (n for n, b in enumerate(right) if a.item_id is not None and b.item_id == a.item_id),
            None,
        )
        if at is None:
            rest.append(a)
        else:
            pairs.append((a, right.pop(at)))
    for a in rest:
        pairs.append((a, right.pop(0) if right else None))
    pairs.extend((None, b) for b in right)
    rows: list[SlotDiff] = []
    used: set[str] = set()
    for one, two in pairs:
        named = one if one is not None else two
        if named is None:
            continue
        slot = _key(named) or "?"
        if slot in used:
            slot = next((k for k in places if k not in used), slot)
        used.add(slot)
        name = _name_of(named) if slot == _key(named) else _slot_name(slot, mine, other)
        rows.append(
            _row(
                slot,
                name,
                [one] if one is not None else [],
                [two] if two is not None else [],
                1,
            )
        )
    return rows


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
    done: set[str] = set()
    for key in keys:
        if key in done:
            continue
        if pair and key in (_MAIN, _OFF):
            done.update((_MAIN, _OFF))
            main = _slot_name(_MAIN, mine, other)
            off = _slot_name(_OFF, mine, other)
            rows.append(_row(_HANDS, f"{main} and {off}", hands_mine, hands_other, 2))
            continue
        paired = _PAIRED.match(key)
        if paired is not None:
            family = [k for k in keys if (m := _PAIRED.match(k)) and m.group(1) == paired.group(1)]
            done.update(family)
            rows.extend(_paired_rows(family, mine, other))
            continue
        done.add(key)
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
        totals=_gaps(yours.equipment, theirs.equipment, dps=False),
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


def stat_label(gap: StatGap) -> str:
    """A stat's name for a reader: Blizzard's name, else its key; a
    trailing comma (some keys carry one) dropped; "(hidden)" after a stat
    the tooltip does not show."""
    label = (gap.name or gap.stat).rstrip(",").strip()
    return f"{label} (hidden)" if gap.hidden else label


def gap_words(gaps: Sequence[StatGap]) -> str:
    """Each stat gap as `+3 Stamina` (theirs less yours), at most eight."""
    said = [
        f"{'+' if g.difference > 0 else ''}{_number(g.difference)} {stat_label(g)}"
        for g in gaps[:8]
    ]
    more = len(gaps) - 8
    return ", ".join(said) + (f" and {more} more" if more > 0 else "")


VERDICT_WORDS: dict[str, str] = {
    "theirs": "they out-gear you",
    "yours": "you out-gear them",
    "even": "even",
    "mixed": "each ahead in something",
    "unknown": "nothing to compare",
}


def headline(diff: GearDiff) -> str:
    """The comparison in one line: the slots where they out-gear you, and
    how many are mixed."""
    if diff.outgeared:
        said = f"They out-gear you in: {', '.join(diff.outgeared)}"
    else:
        said = "They out-gear you in no slot"
    mixed = diff.counts.get("mixed", 0)
    if mixed:
        slots = "1 slot is" if mixed == 1 else f"{mixed} slots are"
        said += f"; {slots} mixed (each ahead in something)"
    return said


def slot_words(row: SlotDiff) -> str:
    """One slot in words: what each side wears, the item level gap, each
    hand's weapon damage in a both-hands row, the stat gaps from their side,
    and the verdict."""
    parts = [f"you {_items_words(row.yours)}, they {_items_words(row.theirs)}"]
    if row.item_level_difference is not None and row.item_level_difference != 0:
        d = row.item_level_difference
        parts.append(f"item level {'+' if d > 0 else ''}{_number(d)} for them")
    if row.dps_yours or row.dps_theirs:
        mine = " and ".join(_number(v) for v in row.dps_yours) or "none"
        other = " and ".join(_number(v) for v in row.dps_theirs) or "none"
        parts.append(f"damage per second by hand: yours {mine}, theirs {other}")
    if row.stats:
        parts.append(f"they have {gap_words(row.stats)}")
    return f"{row.slot_name}: {'; '.join(parts)} ({VERDICT_WORDS[row.verdict]})"
