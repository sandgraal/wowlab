"""bindscoach: the reports `wowlab binds coach` makes (M13-08, docs/LAB_PLAN.md §15.2).

Pure functions over what other modules already read: the player's own casts
in a combat log (`combatlog.cast_counts`) and the character's lab-addon
record (`labaddon`, schema 3, for the action bars, the bindings and the
spellbook). The one file this module reads itself is the cost table, from
the package or from wowlab's user config folder, never from an install;
nothing here writes anywhere (L1).

Key to spell. `bindings-cache.wtf` maps keys to binding commands, not to
spells, and what sits in an action slot is server state (§15.2), so a key
reaches a spell through two records of the lab-addon: `bindings` (the keys
`GetBindingKey` gave for each command) and `actionbars` (what each slot
held). A command reaches a slot through `BAR_PAGES`: the default UI's action
buttons, where button n of the bar showing page p is slot (p - 1) * 12 + n.
That numbering is the default UI's **[verify]**. The real record is
consistent with it and proves no more: `MULTIACTIONBAR1BUTTON1` to `3` hold
keys and slots 61 to 63 hold spells, and slots 49 and 50 fit page 5; no
`MULTIACTIONBAR5` to `7` command has a key in it, so Action Bars 6 to 8 are
unconfirmed on Forever. The main bar is read at page 1 only. Its other pages
(`UNFOLLOWED_SLOTS`: page 2, and the pages forms, stances and stealth show)
are not followed, nor are the pet and stance bars, an addon's buttons, or a
key bound straight to a spell, macro or click (the record leaves those
commands out and counts them). Only spell slots count: an item's use logs
the item's spell, which no slot record ties to the item, and a macro slot
holds a macro index, not what the macro casts. The slot rule (`BAR_PAGES`,
`UNFOLLOWED_SLOTS`, `command_slot`) and the spellbook lookup are
`wowlab_core.keymap`'s since M14-06, re-exported here unchanged.

A cast matches the slots that hold its exact spell id. A cast at an id no
slot holds falls back to the slots whose spell the character's spellbook
names with the cast's name (compared without case), and says so on the
spell's line: the real log is older than the real record, and casts Shadow
Bolt at the id of its rank 2 while the bar, recorded later, holds rank 3.
A player who binds two ranks on purpose keeps both apart, since each rank's
id is on its own slot. Without a spellbook record, ids alone match, and the
report says so.

The reports:

- `frequent-on-high-cost`: a spell the player casts often (at least
  `frequent_share` of their casts and at least `frequent_min_casts`) whose
  every key is a high-cost key (`high_cost` or more). Casts at several ids
  (ranks) of one spell that matched the same slots press the same keys, so
  they are added up first; ranks bound on purpose to their own slots stay
  apart.
- `cast-without-bind`: a spell cast with no key reaching it: on an action
  slot no key reaches (clicked), or on no slot at all (cast from a macro, the
  spellbook, an addon's button, or a key bound straight to it). A spell held
  only on unfollowed main-bar pages is listed apart (`on_unfollowed_page`),
  not here.
- `bound-never-cast`: a slot a key reaches whose spell the log never shows
  the player casting: no cast at the slot's own id, and none matched to it by
  name. Withheld (cannot judge) below a minimum sample, `never_cast_min_casts`
  of the player's casts in the log (200 in the shipped table, M16-36): a
  short log leaves out the spells cast once a fight or less, and would list
  them as never cast. With none of the player's casts every bound spell would
  be listed, so that is said on its own.

"High-cost" is an opinion: the cost table is `binds_coach_costs.toml`,
shipped beside this module, which a player overrides key by key with a file
of the same name in wowlab's user config folder.

A record section whose own probes say values were dropped (a call raised, a
value was secret or untestable, a needed function was missing), or that
holds slots with no type, makes every report "cannot judge": a key or slot
dropped may be the one that changes the answer. Many binding commands left
out of the record (an action-bar addon binds through its own click
commands) make `cast-without-bind` and `frequent-on-high-cost` "cannot
judge" too, when they have anything to report: a key the coach cannot see
may reach the spell, and may be cheaper. Whenever the record counts any
command or key it left out, `CoachResult.unseen` says so before any finding
(M16-36), in words that name no addon: which program bound them is not
something the record shows.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from importlib import resources
from pathlib import Path
from typing import Any, Literal

import platformdirs
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from wowlab_core import combatlog, labaddon, snapshot
from wowlab_core.keymap import (
    BAR_PAGES,
    GET_RECORD,
    UNFOLLOWED_SLOTS,
    command_label,
    command_slot,
    spellbook,
)
from wowlab_core.keymap import dropped as _dropped
from wowlab_core.keymap import held as _held

__all__ = [
    "BAR_PAGES",
    "COSTS_FILE",
    "COSTS_LIMIT",
    "GET_RECORD",
    "LEFT_OUT_LIMIT",
    "MODIFIERS",
    "MOVEMENT_COMMANDS",
    "NEVER_CAST_LIMIT",
    "RARE_SPELLS",
    "REPORTS",
    "UNFOLLOWED_SLOTS",
    "UNSEEN_NOTE",
    "BoundNeverCast",
    "CannotJudge",
    "CastSpell",
    "CastWithoutBind",
    "CoachResult",
    "CostTable",
    "CostTableError",
    "Costs",
    "DuplicateKeys",
    "Fix",
    "FixChange",
    "FrequentOnHighCost",
    "KeyCost",
    "ModifierOverload",
    "MovementConflict",
    "OnUnfollowedPage",
    "Report",
    "coach",
    "command_slot",
    "key_cost",
    "key_parts",
    "load_costs",
    "parse_costs",
    "shipped_costs_path",
    "unseen_words",
    "user_costs_path",
]

COSTS_FILE = "binds_coach_costs.toml"
COSTS_LIMIT = 1024 * 1024  # a cost table is a few KiB; a bigger file is refused unread

Report = Literal["frequent-on-high-cost", "cast-without-bind", "bound-never-cast"]
REPORTS: tuple[Report, ...] = ("frequent-on-high-cost", "cast-without-bind", "bound-never-cast")

MODIFIERS = ("ALT", "CTRL", "SHIFT", "META")
_SIDES = ("L", "R")

# M25-44: the client's binding commands that move the character (JUMP too).
# An action button on a modifier with one of their keys (SHIFT-W where W is
# MOVEFORWARD) is pressed instead of moving whenever that modifier is down.
# The names are the ones the real records hold (fixtures/macos-70450/...
# /Dangling-Participle/SavedVariables/WowLab.lua, and the 70888 and 71139
# records); that they are the same on every flavor is [verify]. MOVEANDSTEER
# is left out until a capture shows it.
MOVEMENT_COMMANDS = frozenset(
    {
        "MOVEFORWARD",
        "MOVEBACKWARD",
        "STRAFELEFT",
        "STRAFERIGHT",
        "TURNLEFT",
        "TURNRIGHT",
        "JUMP",
    }
)
# The modifiers a fix may put a free key under, in the order it tries them.
_FREE_MODIFIERS = ("", "SHIFT", "CTRL", "ALT")
# Keys a fix never takes, whatever a cost table says: the mouse's left and
# right buttons select and turn the camera.
_NEVER_FREE = frozenset({"BUTTON1", "BUTTON2"})

# A bar's worth of binding commands left out of the record: past this, keys
# probably go through an action-bar addon's click commands, which the coach
# cannot read, so "cast with no bind" cannot be judged.
LEFT_OUT_LIMIT = 12
_BAR_ADDONS = "an action-bar addon may bind through commands like these"
RARE_SPELLS = (
    "a spell cast rarely (a long buff, a resurrection, a long cooldown) can be missing from any log"
)
# The upper bound of `never_cast_min_casts` in a cost table.
NEVER_CAST_LIMIT = 100_000
_UNFOLLOWED_DETAIL = (
    "on a main-bar page shown by a form, stance, stealth, paging, or a possess, override or "
    "vehicle bar, which the coach does not follow"
)

_ACTIONBARS_NEEDS = frozenset({"GetActionInfo"})
_BINDINGS_NEEDS = frozenset({"GetNumBindings", "GetBinding", "GetBindingKey"})


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ─── the cost table ──────────────────────────────────────────────────────────


class CostTableError(ValueError):
    """A cost table that cannot be used, with the file it came from."""


class CostTable(_Model):
    """The cost of each key, the modifiers' costs and the two thresholds."""

    high_cost: int = Field(ge=0, le=1000)
    frequent_share: float = Field(gt=0, le=1)
    frequent_min_casts: int = Field(ge=1, le=1000)
    # "Bound, never cast" is withheld below this many of the player's casts.
    never_cast_min_casts: int = Field(ge=1, le=NEVER_CAST_LIMIT)
    unlisted: int = Field(ge=0, le=1000)
    modifiers: dict[str, int]  # ALT, CTRL, SHIFT, META
    keys: dict[str, int]  # upper case, as the client writes key names


class Costs(_Model):
    """The table in effect and where it came from."""

    source: Literal["default", "user"]  # "default": the shipped table, unchanged
    shipped: str  # the shipped table's path
    user_file: str  # where a player's own table is read from
    table: CostTable


def shipped_costs_path() -> str:
    return str(resources.files("wowlab_core").joinpath(COSTS_FILE))


def user_costs_path() -> Path:
    return platformdirs.user_config_path("wowlab") / COSTS_FILE


_SECTIONS = {"coach", "modifiers", "keys"}
_COACH = {"high_cost", "frequent_share", "frequent_min_casts", "never_cast_min_casts", "unlisted"}


def _cost(where: str, value: object, least: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not least <= value <= 1000:
        raise CostTableError(
            f"{where}: a cost is a whole number from {least} to 1000, not {value!r}"
        )
    return value


def _share(where: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 < value <= 1:
        raise CostTableError(
            f"{where}: a share is a fraction above 0 and at most 1 (0.05 is 5%), not {value!r}"
        )
    return float(value)


def _casts(where: str, value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= NEVER_CAST_LIMIT:
        raise CostTableError(
            f"{where}: a number of casts is a whole number from 1 to {NEVER_CAST_LIMIT}, "
            f"not {value!r}"
        )
    return value


def _coach_value(name: str, value: object) -> int | float:
    where = f"[coach] {name}"
    if name == "frequent_share":
        return _share(where, value)
    if name == "never_cast_min_casts":
        return _casts(where, value)
    return _cost(where, value, 1 if name == "frequent_min_casts" else 0)


def parse_costs(text: str, base: CostTable | None = None) -> CostTable:
    """A cost table from TOML text; with `base`, each value given replaces
    `base`'s and the rest keep theirs. Raises `CostTableError`."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise CostTableError(f"not valid TOML: {exc}") from exc
    unknown = sorted(set(data) - _SECTIONS)
    if unknown:
        raise CostTableError(
            f"unknown table or key {', '.join(unknown)} (known: coach, modifiers, keys)"
        )
    merged: dict[str, Any] = (
        base.model_dump() if base is not None else {"modifiers": {}, "keys": {}}
    )
    merged["modifiers"] = dict(merged["modifiers"])
    merged["keys"] = dict(merged["keys"])
    for name, part in data.items():
        if not isinstance(part, dict):
            raise CostTableError(f"[{name}] must be a table")
        if name == "coach":
            extra = sorted(set(part) - _COACH)
            if extra:
                raise CostTableError(
                    f"[coach]: unknown key {', '.join(extra)} (known: {', '.join(sorted(_COACH))})"
                )
            for key, value in part.items():
                merged[key] = _coach_value(key, value)
        elif name == "modifiers":
            for mod, value in part.items():
                if mod.upper() not in MODIFIERS:
                    raise CostTableError(
                        f"[modifiers]: {mod!r} is not a modifier (known: {', '.join(MODIFIERS)})"
                    )
                merged["modifiers"][mod.upper()] = _cost(f"[modifiers] {mod}", value)
        else:
            for key, value in part.items():
                if not key or key != key.strip() or "-" in key[:-1]:
                    raise CostTableError(
                        f"[keys]: {key!r} is not one key (give modifiers their cost under "
                        "[modifiers])"
                    )
                merged["keys"][key.upper()] = _cost(f"[keys] {key}", value)
    missing = sorted(_COACH - set(merged))
    if missing:
        raise CostTableError(f"[coach]: {', '.join(missing)} not set")
    try:
        return CostTable.model_validate(merged, strict=True)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        raise CostTableError(f"[coach] {where}: {first['msg']}") from exc


def load_costs() -> Costs:
    """The shipped table, with the player's own file over it when there is one.
    Raises `CostTableError` naming the file at fault."""
    shipped = shipped_costs_path()
    text = resources.files("wowlab_core").joinpath(COSTS_FILE).read_text(encoding="utf-8")
    try:
        table = parse_costs(text)
    except CostTableError as exc:  # a packaging fault, not the player's
        raise CostTableError(f"{shipped}: {exc}") from exc
    user = user_costs_path()
    if not user.exists() and not user.is_symlink():
        return Costs(source="default", shipped=shipped, user_file=str(user), table=table)
    try:
        data = snapshot.read_regular_file(user, limit=COSTS_LIMIT)
        # utf-8-sig: an editor that saves a byte-order mark is not an error.
        mine = parse_costs(data.decode("utf-8-sig"), table)
    except (OSError, snapshot.UnsafeReadError, UnicodeDecodeError, CostTableError) as exc:
        raise CostTableError(f"{user}: {exc}") from exc
    return Costs(source="user", shipped=shipped, user_file=str(user), table=mine)


class KeyCost(_Model):
    key: str  # as the client wrote it
    cost: int


def key_cost(key: str, table: CostTable) -> KeyCost:
    """`key`'s cost: its base key's, plus each modifier's. A modifier is a
    prefix such as `CTRL-` (or `LCTRL-`); what follows the last one is the
    base key, which may itself be `-` (`CTRL--`)."""
    rest = key.upper()
    cost = 0
    while True:
        head, sep, tail = rest.partition("-")
        name = head[1:] if head[:1] in _SIDES and head[1:] in MODIFIERS else head
        if not sep or not tail or name not in MODIFIERS:
            break
        cost += table.modifiers.get(name, table.unlisted)
        rest = tail
    return KeyCost(key=key, cost=cost + table.keys.get(rest, table.unlisted))


def key_parts(key: str) -> tuple[list[str], str]:
    """`key`'s modifiers as written (`CTRL`, `LSHIFT`) and its base key, by
    `key_cost`'s rule: `CTRL-SHIFT-1` is (["CTRL", "SHIFT"], "1"), `CTRL--`
    is (["CTRL"], "-")."""
    rest = key.upper()
    mods: list[str] = []
    while True:
        head, sep, tail = rest.partition("-")
        name = head[1:] if head[:1] in _SIDES and head[1:] in MODIFIERS else head
        if not sep or not tail or name not in MODIFIERS:
            return mods, rest
        mods.append(head)
        rest = tail


# ─── fixes (M25-44) ──────────────────────────────────────────────────────────


class FixChange(_Model):
    """One change of a fix, in a proposal's terms: `bind` puts `command` on
    `key`; `unbind` clears `key` (`command` None)."""

    op: Literal["bind", "unbind"]
    key: str
    command: str | None = None


class Fix(_Model):
    """What would put one finding right, as the changes of a proposal, and
    those changes in words. A fix is a suggestion: nothing applies it but a
    proposal the player checks and confirms."""

    changes: list[FixChange]
    words: str


# ─── the reports ─────────────────────────────────────────────────────────────

MatchedBy = Literal["spell id", "spell name", "none"]


class CastSpell(_Model):
    """One spell id the player cast under one name, how often, the action
    slots it was matched to and the keys that reach them. `matched_by`:
    "spell id" when a slot holds that id; "spell name" when none does and
    the spellbook names a slot's spell with the cast's name (`match_note`
    says what the bar holds); "none" when no slot was matched."""

    spell_name: str
    spell_id: int
    casts: int
    share: float  # of the player's casts
    matched_by: MatchedBy
    match_note: str | None
    keys: list[KeyCost]  # cheapest first
    slots: list[int]  # matched action slots, with or without a key


class FrequentOnHighCost(_Model):
    """A spell pressed often on high-cost keys: the casts of every id (rank)
    of it that matched the same slots, added up."""

    spell_name: str
    spell_ids: list[int]
    casts: int
    share: float
    match_note: str | None
    keys: list[KeyCost]  # every key reaching it, each high-cost
    cheapest: int
    # M25-44: what would move it to a free low-cost key, or why nothing would.
    fix: Fix | None = None
    no_fix: str | None = None


class CastWithoutBind(_Model):
    spell_name: str
    spell_id: int
    casts: int
    slots: list[int]  # matched action slots no key reaches; empty: on no slot
    detail: str
    # M25-44: never a fix: a proposal may bind only a command the record
    # lists with a key, and no key reaches these; `no_fix` says what to do.
    fix: Fix | None = None
    no_fix: str | None = None


class OnUnfollowedPage(_Model):
    """A spell cast with no key the coach can follow, held only on main-bar
    pages it does not follow (`UNFOLLOWED_SLOTS`): not counted as no bind."""

    spell_name: str
    spell_id: int
    casts: int
    slots: list[int]
    detail: str


class BoundNeverCast(_Model):
    slot: int
    command: str
    keys: list[KeyCost]
    spell_id: int
    spell_name: str | None  # from the spellbook record; None when it does not name it
    # M25-44: unbinding its keys, which frees them.
    fix: Fix | None = None
    no_fix: str | None = None


class DuplicateKeys(_Model):
    """M25-44: one action button on two or more keys (`keys`, cheapest
    first). The fix keeps the cheapest and unbinds the others."""

    command: str
    slot: int
    keys: list[KeyCost]
    detail: str
    fix: Fix | None
    no_fix: str | None


class MovementConflict(_Model):
    """M25-44: an action button on a modifier with a key that moves the
    character (`movement_key`, bound to `movement_command` with no
    modifier): while the modifier is down that key presses the button
    instead of moving."""

    key: str
    command: str
    slot: int
    movement_key: str
    movement_command: str
    detail: str
    fix: Fix | None
    no_fix: str | None


class ModifierOverload(_Model):
    """M25-44: an action button on a key that needs two or more modifiers
    held at once."""

    key: str
    cost: int
    modifiers: list[str]
    command: str
    slot: int
    detail: str
    fix: Fix | None
    no_fix: str | None


class CannotJudge(_Model):
    report: Report
    reason: str


class CoachResult(_Model):
    matched_by: Literal["spell id or spellbook name", "spell id"]
    # The record's counts of the binding commands and keys it left out, which
    # the coach cannot see; None without a usable bindings record.
    commands_unseen: int | None
    keys_unseen: int | None
    unseen: str | None  # said before any finding; None without a usable bindings record
    spells: list[CastSpell]
    frequent_on_high_cost: list[FrequentOnHighCost]
    cast_without_bind: list[CastWithoutBind]
    on_unfollowed_page: list[OnUnfollowedPage]
    bound_never_cast: list[BoundNeverCast]
    never_cast_withheld: bool  # under the minimum sample; its cannot_judge row says so
    cannot_judge: list[CannotJudge]
    caveats: list[str]  # what may make a report wrong without making it unjudgeable
    # M25-44: judged from the record's bindings alone, with no log.
    duplicate_keys: list[DuplicateKeys] = Field(default_factory=list)
    movement_conflicts: list[MovementConflict] = Field(default_factory=list)
    modifier_overload: list[ModifierOverload] = Field(default_factory=list)
    layout_cannot_judge: str | None = None  # why those three could not be judged


def _sections(
    record: labaddon.CharDB | None, no_record: str
) -> tuple[labaddon.ActionBars, labaddon.Bindings] | str:
    """The record's action bars and bindings, or why they cannot be used."""
    if record is None:
        return no_record
    if not isinstance(record, labaddon.CharDBV3):
        return (
            f"no action-bar or bindings record (schema {record.schema_} has neither; {GET_RECORD})"
        )
    bars, binds = record.actionbars, record.bindings
    for name, section in (("action-bar", bars), ("bindings", binds)):
        if section is None:
            return f"no {name} record ({GET_RECORD})"
        if isinstance(section, labaddon.AbsentProbedSection):
            return f"no {name} record (the section is absent: {section.absent})"
    assert isinstance(bars, labaddon.ActionBars) and isinstance(binds, labaddon.Bindings)
    why = _dropped(bars, _ACTIONBARS_NEEDS) + labaddon.quiet_words(bars)
    untyped = sum(1 for s in bars.slots if s.type is None)
    if untyped:
        why.append(f"{untyped} slot(s) have no type")
    if why:
        return (
            f"the action-bar record is incomplete ({'; '.join(why)}), so a slot dropped may "
            "hold the spell"
        )
    why = _dropped(binds, _BINDINGS_NEEDS) + labaddon.quiet_words(binds)
    if why:
        return (
            f"the bindings record is incomplete ({'; '.join(why)}), so a key dropped may reach "
            "the spell"
        )
    return bars, binds


UNSEEN_NOTE = (
    "a key bound straight to a spell or to an addon's button may be in neither count [verify]"
)


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def unseen_words(commands: int, keys: int) -> str:
    """What the coach cannot see in the bindings record, said before any
    finding whenever there is a bindings record, also at 0 and 0: the counts
    in `char binds`'s words, and `UNSEEN_NOTE`. Generic: the record does not
    say which program, if any, bound them."""
    counts = (
        f"Left out of the bindings record, counted with no list: "
        f"{_plural(commands, 'binding command')} it did not read, whether or not a key is "
        f"bound to {'it' if commands == 1 else 'them'} (not named in plain upper case), and "
        f"{_plural(keys, 'key')} whose "
        "name is not printable ASCII."
    )
    if commands or keys:
        counts += (
            " Any of these may reach a spell, so a spell reported with no key may have one, "
            "and a key reported as costly may not be the only one."
        )
    return f"{counts} {UNSEEN_NOTE[:1].upper()}{UNSEEN_NOTE[1:]}."


def _cheapest(keys: list[KeyCost]) -> list[KeyCost]:
    return sorted(keys, key=lambda k: (k.cost, k.key))


def coach(
    counts: combatlog.CastCounts | None,
    record: labaddon.CharDB | None,
    costs: CostTable,
    *,
    no_record: str = f"no lab-addon record ({GET_RECORD})",
    no_log: str = "no combat log",
    file_binds: Mapping[str, str] | None = None,
) -> CoachResult:
    """The three reports for one log's casts and one character's record.
    `file_binds` is every `bind KEY ACTION` line of the bindings file the
    game loads for the character (key to action, as the file has them), or
    None when that file could not be read: a key bound there, to a click, a
    macro, a spell or an item the record may not list, is never free (M25-44)."""
    names, subtexts, no_book = spellbook(record)
    sections = _sections(record, no_record)
    total = counts.mine if counts is not None else 0
    cannot: list[CannotJudge] = []
    caveats: list[str] = []
    withheld = False
    if no_book is not None:
        caveats.append(
            f"{no_book}: casts match slots by spell id only, so a spell cast at another rank's "
            "id than the one on the bar reads as cast with no bind"
        )
    if counts is not None and counts.sources > 1:
        caveats.append(
            f"the log holds casts by {counts.sources} of your characters (logging stayed on "
            "across a character change); their casts are added together and judged against "
            "this one character's record"
        )
    if counts is None:
        cannot.extend(CannotJudge(report=r, reason=no_log) for r in REPORTS)
    elif isinstance(sections, str):
        cannot.extend(CannotJudge(report=r, reason=sections) for r in REPORTS)
    elif total == 0:
        cannot.append(
            CannotJudge(
                report="bound-never-cast",
                reason="the log has none of your casts, so every bound spell would be listed",
            )
        )
    elif total < costs.never_cast_min_casts:
        withheld = True
        cannot.append(
            CannotJudge(
                report="bound-never-cast",
                reason=(
                    f"withheld: the log has {total} of your casts, under the minimum sample of "
                    f"{costs.never_cast_min_casts}, and a spell you cast once a fight or less "
                    "may simply not be in a log this short"
                ),
            )
        )

    spell_slots: dict[int, int] = {}  # slot -> spell id
    keys_of: dict[int, list[KeyCost]] = {}  # slot -> keys reaching it
    command_of: dict[int, str] = {}
    left_out = 0
    keys_left_out = 0
    unseen: str | None = None
    commands_unseen: int | None = None
    keys_unseen: int | None = None
    if not isinstance(sections, str):
        bars, binds = sections
        spell_slots = {s.slot: s.id for s in bars.slots if s.type == "spell" and s.id is not None}
        for b in binds.list_:
            slot = command_slot(b.command)
            if slot is None or not b.keys:
                continue
            command_of.setdefault(slot, b.command)
            keys_of.setdefault(slot, []).extend(key_cost(k, costs) for k in b.keys)
        left_out, keys_left_out = binds.commands_left_out, binds.keys_left_out
        commands_unseen, keys_unseen = left_out, keys_left_out
        unseen = unseen_words(left_out, keys_left_out)

    spells: list[CastSpell] = []
    frequent: list[FrequentOnHighCost] = []
    unbound: list[CastWithoutBind] = []
    unfollowed: list[OnUnfollowedPage] = []
    matched_slots: set[int] = set()
    pressed: dict[tuple[str, tuple[int, ...]], list[CastSpell]] = {}
    for s in counts.spells if counts is not None else ():
        matched_by: MatchedBy = "none"
        note: str | None = None
        slots = sorted(slot for slot, i in spell_slots.items() if i == s.spell_id)
        if slots:
            matched_by = "spell id"
        else:  # no slot holds this id: fall back to the spellbook name
            folded = s.spell_name.casefold()
            slots = sorted(
                slot
                for slot, i in spell_slots.items()
                if (known := names.get(i)) is not None and known.casefold() == folded
            )
            if slots:
                matched_by = "spell name"
                held = sorted({spell_slots[slot] for slot in slots})
                note = (
                    f"matched by name: cast at {_held(s.spell_id, subtexts)}, the bar holds "
                    f"{', '.join(_held(i, subtexts) for i in held)}"
                )
        matched_slots.update(slots)
        keys = _cheapest([k for slot in slots for k in keys_of.get(slot, [])])
        share = s.casts / total if total else 0.0
        spells.append(
            CastSpell(
                spell_name=s.spell_name,
                spell_id=s.spell_id,
                casts=s.casts,
                share=share,
                matched_by=matched_by,
                match_note=note,
                keys=keys,
                slots=slots,
            )
        )
        if isinstance(sections, str):
            continue
        if not keys:
            followed = [slot for slot in slots if slot not in UNFOLLOWED_SLOTS]
            if slots and not followed:
                unfollowed.append(
                    OnUnfollowedPage(
                        spell_name=s.spell_name,
                        spell_id=s.spell_id,
                        casts=s.casts,
                        slots=slots,
                        detail=_UNFOLLOWED_DETAIL,
                    )
                )
                continue
            if followed:
                detail = (
                    "on action slot(s) no key reaches: clicked, or bound in a way the record "
                    "does not show"
                )
                paged = [slot for slot in slots if slot in UNFOLLOWED_SLOTS]
                if paged:
                    detail += (
                        f"; also on main-bar page slot(s) {', '.join(map(str, paged))}, which "
                        "the coach does not follow"
                    )
            else:
                detail = (
                    "on no action slot: cast from a macro, the spellbook or an addon's button, "
                    "with a key bound straight to it, or triggered by another spell or an item"
                )
            unbound.append(
                CastWithoutBind(
                    spell_name=s.spell_name,
                    spell_id=s.spell_id,
                    casts=s.casts,
                    slots=followed,
                    detail=detail,
                )
            )
        else:
            # Ranks of one spell that reach the same slots press the same keys:
            # their casts add up before the thresholds are applied.
            pressed.setdefault((s.spell_name.casefold(), tuple(slots)), []).append(spells[-1])

    for rows in pressed.values():
        casts = sum(r.casts for r in rows)
        share = casts / total if total else 0.0
        keys = rows[0].keys
        if (
            casts >= costs.frequent_min_casts
            and share >= costs.frequent_share
            and keys[0].cost >= costs.high_cost
        ):
            notes = [r.match_note for r in rows if r.match_note]
            frequent.append(
                FrequentOnHighCost(
                    spell_name=rows[0].spell_name,
                    spell_ids=sorted(r.spell_id for r in rows),
                    casts=casts,
                    share=share,
                    match_note="; ".join(notes) or None,
                    keys=keys,
                    cheapest=keys[0].cost,
                )
            )
    frequent.sort(key=lambda f: (-f.casts, f.spell_name.casefold(), f.spell_ids))

    if left_out >= LEFT_OUT_LIMIT:
        hidden = (
            f"the bindings record left out {left_out} binding commands that are not plain "
            f"command names ({_BAR_ADDONS}), so a key the coach cannot see may reach these "
            "spells"
        )
        if unbound:
            cannot.append(CannotJudge(report="cast-without-bind", reason=hidden))
            unbound = []
        if frequent:
            cannot.append(CannotJudge(report="frequent-on-high-cost", reason=hidden))
            frequent = []
    elif unbound and (left_out or keys_left_out):
        caveats.append(
            "a spell listed as cast with no bind may be reached by one of the bindings the "
            "coach cannot see (said at the top)"
        )

    never: list[BoundNeverCast] = []
    if not any(c.report == "bound-never-cast" for c in cannot):
        for slot in sorted(keys_of):
            spell_id = spell_slots.get(slot)
            if spell_id is None or slot in matched_slots:
                continue
            never.append(
                BoundNeverCast(
                    slot=slot,
                    command=command_of[slot],
                    keys=_cheapest(keys_of[slot]),
                    spell_id=spell_id,
                    spell_name=names.get(spell_id),
                )
            )
    if never:
        caveats.append(RARE_SPELLS)
    spells.sort(key=lambda c: (-c.casts, c.spell_name.casefold(), c.spell_id))
    result = CoachResult(
        matched_by="spell id" if no_book is not None else "spell id or spellbook name",
        commands_unseen=commands_unseen,
        keys_unseen=keys_unseen,
        unseen=unseen,
        spells=spells,
        frequent_on_high_cost=frequent,
        cast_without_bind=unbound,
        on_unfollowed_page=unfollowed,
        bound_never_cast=never,
        never_cast_withheld=withheld,
        cannot_judge=cannot,
        caveats=caveats,
    )
    if isinstance(sections, str):
        return result.model_copy(update={"layout_cannot_judge": sections})
    return _with_layout(result, sections[1], costs, file_binds)


# ─── the layout and the fixes (M25-44) ───────────────────────────────────────

NO_FREE_KEY = (
    "no free key costs less than the high-cost mark of the key-cost table: choose a key yourself"
)
FREE_KEY_CAVEAT = (
    "a key a fix calls free may be bound through one of the bindings the coach cannot see "
    "(said at the top)"
)
FREE_KEY_ADDON_CAVEAT = (
    "a key a fix calls free may be bound to an action-bar addon's button, which the record may "
    "not list"
)
_NO_KEY_ON_BUTTON = (
    "no key reaches its action button, and a change can only move a button that already has a "
    "key: give that button a key once in the game's Key Bindings, then move it"
)
_ON_NO_BUTTON = (
    "it is on no action button, so there is no button to move: if a macro casts it, give that "
    "macro's button a key; else put the spell on a button in the game first"
)


def _label(command: str) -> str:
    """The game's name for a binding command without its category, else the command."""
    label = command_label(command)
    return re.sub(r" \([^()]*\)$", "", label) if label else command


_MOD_NAMES = {"SHIFT": "Shift", "CTRL": "Ctrl", "ALT": "Alt", "META": "Cmd (Meta)"}


def _mod_words(mods: list[str]) -> str:
    """Modifiers as the keyboard names them: `LSHIFT` is "Left Shift"."""

    def one(mod: str) -> str:
        side = {"L": "Left ", "R": "Right "}.get(mod[:1], "") if mod[1:] in _MOD_NAMES else ""
        base = mod[1:] if side else mod
        return side + _MOD_NAMES.get(base, base.capitalize())

    return "+".join(one(m) for m in mods)


class _FreeKeys:
    """The keys a fix may move a button to, cheapest first: the cost table's
    keys, with no modifier or with Shift, Ctrl or Alt, that cost less than its
    high-cost mark, that no key of the record holds, and that are not a
    modifier on a movement key. Each is handed out once. With `blocked`, no
    key is handed out, and `why` says so."""

    def __init__(self, taken: dict[str, str], costs: CostTable, blocked: str | None) -> None:
        self.why = blocked or NO_FREE_KEY
        moving = {
            base
            for key, command in taken.items()
            if command in MOVEMENT_COMMANDS
            for mods, base in [key_parts(key)]
            if not mods
        }
        found: list[tuple[int, int, int, KeyCost]] = []
        for order, base in enumerate(costs.keys):
            if base in _NEVER_FREE or key_parts(base)[0]:
                continue
            for rank, mod in enumerate(_FREE_MODIFIERS):
                if mod and base in moving:
                    continue
                key = f"{mod}-{base}" if mod else base
                if key in taken:
                    continue
                cost = key_cost(key, costs)
                if cost.cost < costs.high_cost:
                    found.append((cost.cost, rank, order, cost))
        found.sort(key=lambda f: f[:3])
        self._left = [] if blocked else [f[3] for f in found]
        self.given = 0  # keys handed out: a fix bound one

    def take(self) -> KeyCost | None:
        if not self._left:
            return None
        self.given += 1
        return self._left.pop(0)


def _move(command: str, old: list[str], free: _FreeKeys) -> tuple[Fix | None, str | None]:
    """`command` moved from the keys `old` to the next free key."""
    new = free.take()
    if new is None:
        return None, free.why
    changes = [FixChange(op="bind", key=new.key, command=command)]
    changes += [FixChange(op="unbind", key=k) for k in old]
    words = f"move it to {new.key} (cost {new.cost}) and unbind {', '.join(old)}"
    return Fix(changes=changes, words=words), None


def _with_layout(
    result: CoachResult,
    binds: labaddon.Bindings,
    costs: CostTable,
    file_binds: Mapping[str, str] | None,
) -> CoachResult:
    """The three layout reports, judged from the record's bindings alone, and
    a fix for each finding that has one. A key is taken when the record lists
    it for any command; the record's keys are the game's at the last logout."""
    taken: dict[str, str] = {}
    for b in binds.list_:
        for k in b.keys:
            taken.setdefault(k.upper(), b.command)
    # A key the game's bindings file binds is taken too: a bar addon's click
    # keys may be in no record (schema 5 counts nothing left out). A cleared
    # key (NONE) is not.
    for key, action in (file_binds or {}).items():
        if action.upper() != "NONE":
            taken.setdefault(key.upper(), action)
    # Keys bound through commands the record leaves out (an action-bar
    # addon's) are in no list: past a bar's worth, no key can be called free.
    left_out, keys_left_out = binds.commands_left_out, binds.keys_left_out
    blocked = (
        f"the bindings record left out {left_out} commands that are not plain names (an "
        "action-bar addon's keys), so no key can be called free"
        if left_out >= LEFT_OUT_LIMIT
        else None
    )
    free = _FreeKeys(taken, costs, blocked)

    frequent: list[FrequentOnHighCost] = []
    for f in result.frequent_on_high_cost:
        command = taken.get(f.keys[0].key.upper()) if f.keys else None
        if command is None:
            frequent.append(f)
            continue
        old = [k.key for k in f.keys if taken.get(k.key.upper()) == command]
        fix, no_fix = _move(command, old, free)
        frequent.append(f.model_copy(update={"fix": fix, "no_fix": no_fix}))
    unbound = [
        u.model_copy(update={"no_fix": _NO_KEY_ON_BUTTON if u.slots else _ON_NO_BUTTON})
        for u in result.cast_without_bind
    ]
    never = [
        b.model_copy(
            update={
                "fix": Fix(
                    changes=[FixChange(op="unbind", key=k.key) for k in b.keys],
                    words=f"unbind {', '.join(k.key for k in b.keys)}, which frees "
                    + ("it" if len(b.keys) == 1 else "them"),
                )
            }
        )
        for b in result.bound_never_cast
    ]

    duplicates: list[DuplicateKeys] = []
    conflicts: list[MovementConflict] = []
    overload: list[ModifierOverload] = []

    def plain(key: str) -> bool:
        """A key that is itself no finding: not on two modifiers, not a
        modifier on a movement key."""
        mods, base = key_parts(key)
        return len(mods) < 2 and not (mods and taken.get(base) in MOVEMENT_COMMANDS)

    def put_right(command: str, bad: str, keys: list[KeyCost]) -> tuple[Fix | None, str | None]:
        """A button on a bad key: unbound there when another key of it is
        no finding (moving it would leave it on two keys). With none, the
        button's cheapest bad key (`keys` is cheapest first, ties by name)
        moves to a free key and every other bad key is only unbound, so the
        fixes followed together leave it on one key."""
        label = _label(command)
        other = next((k for k in keys if k.key != bad and plain(k.key)), None)
        if other is not None:
            words = f"unbind {bad}; {label} stays on {other.key}"
            return Fix(changes=[FixChange(op="unbind", key=bad)], words=words), None
        mover = keys[0].key
        if bad == mover:
            return _move(command, [bad], free)
        words = f"unbind {bad}; the fix for {mover} moves {label} to one key"
        return Fix(changes=[FixChange(op="unbind", key=bad)], words=words), None

    for b in binds.list_:
        slot = command_slot(b.command)
        if slot is None:
            continue
        keys = _cheapest([key_cost(k, costs) for k in dict.fromkeys(b.keys)])
        if len(keys) > 1:
            # The key kept is the cheapest that is itself no finding.
            kept = next((k for k in keys if plain(k.key)), None)
            dup_fix: Fix | None = None
            dup_no_fix: str | None = None
            if kept is None:
                # Every key of it is a finding: their own fixes move it to one key.
                dup_no_fix = (
                    "every key of it is itself a finding: the fixes for those keys move it to "
                    "one key"
                )
            else:
                rest = [k.key for k in keys if k is not kept]
                dup_fix = Fix(
                    changes=[FixChange(op="unbind", key=k) for k in rest],
                    words=(
                        f"keep {kept.key} and unbind {', '.join(rest)}; if you press it "
                        "from each, leave it"
                    ),
                )
            duplicates.append(
                DuplicateKeys(
                    command=b.command,
                    slot=slot,
                    keys=keys,
                    detail=(
                        f"on {len(keys)} keys ({', '.join(k.key for k in keys)}); one is enough "
                        "unless you mean to press it from each"
                    ),
                    fix=dup_fix,
                    no_fix=dup_no_fix,
                )
            )
        for one in keys:
            mods, base = key_parts(one.key)
            moves = taken.get(base)
            if mods and moves is not None and moves in MOVEMENT_COMMANDS:
                fix, no_fix = put_right(b.command, one.key, keys)
                conflicts.append(
                    MovementConflict(
                        key=one.key,
                        command=b.command,
                        slot=slot,
                        movement_key=base,
                        movement_command=moves,
                        detail=(
                            f"with {_mod_words(mods)} held, {base} presses this instead of "
                            f"{_label(moves)}"
                        ),
                        fix=fix,
                        no_fix=no_fix,
                    )
                )
            elif len(mods) > 1:
                fix, no_fix = put_right(b.command, one.key, keys)
                overload.append(
                    ModifierOverload(
                        key=one.key,
                        cost=one.cost,
                        modifiers=mods,
                        command=b.command,
                        slot=slot,
                        detail=f"needs {len(mods)} modifiers held at once ({_mod_words(mods)})",
                        fix=fix,
                        no_fix=no_fix,
                    )
                )

    def caveats() -> list[str]:
        """The report's caveats, and, when a fix binds a key it calls free,
        why that key may not be: bindings the record counts and leaves out,
        or, with no bindings file read, an addon's buttons a schema-5 record
        may not list."""
        out = list(result.caveats)
        if not free.given:
            return out
        if left_out or keys_left_out:
            out.append(FREE_KEY_CAVEAT)
        elif file_binds is None and isinstance(binds, labaddon.BindingsV5):
            out.append(FREE_KEY_ADDON_CAVEAT)
        return out

    return result.model_copy(
        update={
            "frequent_on_high_cost": frequent,
            "cast_without_bind": unbound,
            "bound_never_cast": never,
            "duplicate_keys": sorted(duplicates, key=lambda d: d.slot),
            "movement_conflicts": sorted(conflicts, key=lambda c: c.key),
            "modifier_overload": sorted(overload, key=lambda o: o.key),
            "caveats": caveats(),
        }
    )
