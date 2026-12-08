"""`wowlab char spells` (M25-31): one character's spellbook as the lab-addon
recorded it.

Each item of the record's `spellbook` section, in the client's order: its
name and subtext (where a rank shows), what kind of item it is (the record's
own `item_types`, the client's `Enum.SpellBookItemType`), whether it is
passive or off-spec, its icon and its Wowhead page, and the keys that reach
it. The icon is read from the game tables wowlab keeps for the client's
exact version (`pictures.spell_icons`, never fetched here); the page from
`links.wowhead_spell`. A key reaches a spell when its binding command
presses an action slot that holds the spell, or a macro slot showing it, as
`char binds` places keys (`keymap`): the same record and the same rule, so
the two commands never disagree. `no_key` lists, once per spell name, the
learned active spells no key reaches: what the Keybinds map's "unbound
spells" reads (M25-44 draws it).

Reads only: the record is opened read-only by `labaddon`, and nothing is
written anywhere (L1). Nothing here names a flavor or a build (L6).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from wowlab_core import gamedata, keymap, labaddon, links, pictures
from wowlab_core.cli._cmd_char import (
    _CHAR_NOTES,
    CharBindsReport,
    _char_binds_read,
    _say_record,
)
from wowlab_core.cli._common import (
    AccountOpt,
    CharacterOpt,
    FlavorOpt,
    JsonOpt,
    NotesOpt,
    RootOpt,
    _account_words,
    _emit,
    _handled,
    _Out,
    _plural,
    _say,
    _say_notes,
    _say_prose,
    char_app,
)
from wowlab_core.links import Link, NoLink

# ─── char spells ─────────────────────────────────────────────────────────────


class CharSpellKey(_Out):
    """One key that reaches a spellbook item: the key as the binding
    sources give it, the action slot its command presses, and whether that
    slot is a macro showing the spell rather than the spell itself."""

    key: str
    slot: int
    through_macro: bool


class CharSpell(_Out):
    """One spellbook item as the record holds it. `slot` is its place in the
    spellbook and `skill_line` the spellbook tab it is on (the record keeps
    the tab's number, not its name). `type` is the client's own name for the
    item's kind from the record's `item_types` (`Spell`, `FutureSpell` for
    one not yet learned, `Flyout`, `PetAction`, ...), None when the record
    has no name for its number. `subtext` is where the client shows a rank.
    `icon` is the icon's address on the icon CDN, None when the game tables
    for this version are not in wowlab's cache or have none. `link` is the
    spell's Wowhead page, or no link and why. `action_slots` are the action
    slots that hold it (or a macro showing it); `keys` the keys that reach
    them. `rank_has_key` is True when this item or another one of the same
    name (another rank) has a key."""

    slot: int
    skill_line: int
    type: str | None
    spell_id: int | None
    name: str | None
    subtext: str | None
    passive: bool | None
    off_spec: bool | None
    icon: str | None
    link: Link | NoLink
    action_slots: list[int]
    keys: list[CharSpellKey]
    rank_has_key: bool = False


class CharSpellsReport(_Out):
    """`wowlab char spells --json`: one character's spellbook from the
    lab-addon's `spellbook` record, item by item in the client's order
    (`CharSpell`), with the tabs as recorded (`skill_lines`). `absent` says
    why there are no items (no record, a record before schema 3, or the
    section absent); `incomplete` why some may be missing. `icons_absent`
    says why there are no icons, None when the tables were read; `keys_absent`
    why no key could be placed, None when they were. `no_key` holds, once
    per spell name, the spellbook slot of each learned, active, on-spec
    spell that no key reaches by any of its ranks (the last rank listed);
    it is empty when `keys_absent` is set, and a spell held only on a
    main-bar page that is not followed is left out of it."""

    flavor_folder: str
    account: str
    character: str | None  # "<realm folder>/<character folder>"
    chosen_by: Literal["--character", "latest"] | None
    record_file: str | None
    record_mtime_ns: int | None
    record_schema: int | None
    record_error: str | None
    version: str | None
    absent: str | None
    incomplete: str | None
    skill_lines: list[labaddon.SpellbookLine]
    spells: list[CharSpell]
    icons_absent: str | None
    keys_absent: str | None
    no_key: list[int]
    no_key_caveat: str | None  # the record's left-out keys, when it counts any
    notes: list[str]


_SPELLBOOK_NEEDS = frozenset(
    {"C_SpellBook.GetSpellBookItemInfo", "C_SpellBook.GetSpellBookItemName"}
)
_LINKED_TYPES = frozenset({"Spell", "FutureSpell", "PetAction"})
_SPELLS_NOTES = [
    "Ranks are the client's subtext for each spell, as recorded; a spell the character "
    "learned after the save is not listed.",
    "A key reaches a spell when its binding presses an action slot holding the spell, or a "
    "macro showing it, on the main bar's first page or another bar, as char binds places "
    "keys; a key bound straight to a spell, or an action-bar addon's button, is not seen.",
    "Icons come from the game tables already downloaded for this game version; nothing is "
    "fetched to find them.",
]


def _book(
    record: labaddon.CharDB | None, error: str | None
) -> tuple[labaddon.Spellbook | None, str | None, str | None]:
    """The record's spellbook, why there is none, and why it may be incomplete."""
    if record is None:
        return None, f"no lab-addon record: {error}" if error else "no lab-addon record", None
    if not isinstance(record, labaddon.CharDBV3):
        return (
            None,
            f"this record (schema {record.schema_}) has no spellbook; the wowlab addon records "
            "one from schema 3 on",
            None,
        )
    book = record.spellbook
    if book is None:
        return None, "the record holds no spellbook section", None
    if isinstance(book, labaddon.AbsentProbedSection):
        return None, f"the spellbook section is absent: {book.absent}", None
    why = keymap.dropped(book, _SPELLBOOK_NEEDS) + labaddon.quiet_words(book)
    return book, None, (f"the spellbook record is incomplete ({'; '.join(why)})" if why else None)


def _icons(ids: set[int], version: str | None) -> tuple[dict[int, str], str | None]:
    """Each spell's icon address from the tables cached for `version`, and
    why there are none. Never fetches and never raises."""
    if not ids:
        return {}, None
    if version is None:
        return {}, "wowlab cannot tell this game folder's version, so it has no spell icons"
    try:
        found = pictures.spell_icons(ids, version)
    except (ValueError, gamedata.GameDataError, OSError) as exc:
        return {}, f"the spell icon tables could not be read: {exc}"
    if found is None:
        names = [f'"{name}"' for name in pictures.SPELL_ICON_TABLES]
        return {}, (
            "the spell icon tables are not downloaded for this game version; run wowlab db2 "
            f"fetch <table> --build {version} for each of {', '.join(names[:-1])} and "
            f"{names[-1]}"
        )
    return found, None


def _slots_of(record: labaddon.CharDB | None) -> dict[int, tuple[int, bool]]:
    """Each action slot that holds a spell, or a macro showing one: slot ->
    (spell id, through a macro)."""
    bars = getattr(record, "actionbars", None) if record is not None else None
    if not isinstance(bars, labaddon.ActionBars):
        return {}
    out: dict[int, tuple[int, bool]] = {}
    for s in bars.slots:
        if s.id is None:
            continue
        if s.type == "spell":
            out[s.slot] = (s.id, False)
        elif s.type == "macro" and s.sub_type == "spell":
            out[s.slot] = (s.id, True)
    return out


def _link(item: labaddon.SpellbookItem, kind: str | None, version: str | None) -> Link | NoLink:
    made = links.wowhead_spell(item.spell_id if kind in _LINKED_TYPES else None, version=version)
    if isinstance(made, Link) or kind in _LINKED_TYPES:
        return made
    why = (
        "a flyout holds several spells, so it has no one spell page"
        if kind == "Flyout"
        else "the record does not say this item is a spell"
    )
    return made.model_copy(update={"why": why})


def _keys_by_slot(binds: CharBindsReport) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for row in binds.keys:
        if row.slot is None or row.command == "NONE" or row.agreement == "cleared":
            continue
        keys = out.setdefault(row.slot, [])
        if row.key not in keys:
            keys.append(row.key)
    return out


def _no_key(spells: Sequence[CharSpell]) -> list[int]:
    """Once per name, the last-listed rank of each learned, active, on-spec
    spell that no key reaches by any rank and that no unfollowed main-bar
    page holds."""
    groups: dict[str, list[CharSpell]] = {}
    for s in spells:
        if s.type != "Spell" or s.passive is not False or s.off_spec is True or not s.name:
            continue
        groups.setdefault(s.name.casefold(), []).append(s)
    out: list[int] = []
    for ranks in groups.values():
        if any(s.keys for s in ranks):
            continue
        if any(slot in keymap.UNFOLLOWED_SLOTS for s in ranks for slot in s.action_slots):
            continue
        out.append(ranks[-1].slot)
    return sorted(out)


def _char_spells_run(
    character: str | None, account: str | None, root: Path | None, flavor: str | None
) -> tuple[CharSpellsReport, list[str]]:
    """`char spells`'s report, and the account's names its text keeps whole."""
    binds, acct, record, chosen = _char_binds_read(character, account, root, flavor)
    version = chosen.version
    book, absent, incomplete = _book(record, binds.record_error)
    items = book.list_ if book is not None else []
    names = {v: k for k, v in (book.item_types or {}).items()} if book is not None else {}
    icons, icons_absent = _icons(
        {
            i.spell_id
            for i in items
            if i.spell_id is not None and names.get(i.type or -1) in _LINKED_TYPES
        },
        version,
    )
    held = _slots_of(record)
    by_slot = _keys_by_slot(binds)
    spells: list[CharSpell] = []
    for item in items:
        kind = names.get(item.type) if item.type is not None else None
        slots: list[int] = []
        keys: list[CharSpellKey] = []
        if item.spell_id is not None and kind in _LINKED_TYPES:
            for slot, (spell, macro) in sorted(held.items()):
                if spell != item.spell_id:
                    continue
                slots.append(slot)
                keys += [
                    CharSpellKey(key=k, slot=slot, through_macro=macro)
                    for k in by_slot.get(slot, [])
                ]
        spells.append(
            CharSpell(
                slot=item.slot,
                skill_line=item.skill_line,
                type=kind,
                spell_id=item.spell_id,
                name=item.spell_name,
                subtext=item.subtext,
                passive=item.passive,
                off_spec=item.off_spec,
                icon=icons.get(item.spell_id) if item.spell_id is not None else None,
                link=_link(item, kind, version),
                action_slots=slots,
                keys=keys,
            )
        )
    keyed = {s.name.casefold() for s in spells if s.keys and s.name}
    spells = [
        s.model_copy(update={"rank_has_key": bool(s.name) and s.name.casefold() in keyed})
        if s.name
        else s
        for s in spells
    ]
    keys_absent: str | None = None
    if book is not None:
        if binds.cannot_place is not None:
            keys_absent = binds.cannot_place
        elif not binds.keys and binds.commands_left_out is None:
            keys_absent = "no binding record or bindings file names a key"
    report = CharSpellsReport(
        flavor_folder=binds.flavor_folder,
        account=binds.account,
        character=binds.character,
        chosen_by=binds.chosen_by,
        record_file=binds.record_file,
        record_mtime_ns=binds.record_mtime_ns,
        record_schema=binds.record_schema,
        record_error=binds.record_error,
        version=version,
        absent=absent,
        incomplete=incomplete,
        skill_lines=list(book.skill_lines) if book is not None else [],
        spells=spells,
        icons_absent=icons_absent,
        keys_absent=keys_absent,
        no_key=_no_key(spells) if keys_absent is None and book is not None else [],
        no_key_caveat=binds.left_out_note
        if (binds.commands_left_out or binds.keys_left_out)
        else None,
        notes=[*_SPELLS_NOTES, _CHAR_NOTES[0]],
    )
    return report, _account_words(acct)


def _spell_words(s: CharSpell) -> str:
    name = s.name if s.name else f"spellbook item {s.slot}"
    sub = f", {s.subtext}" if s.subtext else ""
    ident = f" ({s.spell_id})" if s.spell_id is not None else ""
    if s.type == "FutureSpell":
        state = "not yet learned"
    elif s.type == "Flyout":
        state = "a flyout"
    elif s.type == "PetAction":
        state = "a pet action"
    elif s.passive:
        state = "passive"
    elif s.keys:
        state = "keys: " + ", ".join(
            k.key + (" (a macro)" if k.through_macro else "") for k in s.keys
        )
    elif s.rank_has_key:
        state = "no key; another rank has one"
    elif s.action_slots:
        state = "on action slot " + ", ".join(map(str, s.action_slots)) + ", no key"
    else:
        state = "no key"
    return f"{name}{sub}{ident}: {state}"


def _say_char_spells(
    report: CharSpellsReport, show_notes: bool = False, keep: Sequence[str] = ()
) -> None:
    if report.character is None:
        _say(f"Character: none in account {report.account} has a {labaddon.LAB_FILE_NAME}")
    else:
        picked = " (written last; choose another with --character)" * (report.chosen_by == "latest")
        _say(f"Character: {report.character} in account {report.account}{picked}")
    _say_record(
        report.record_file, report.record_error, report.record_schema, report.record_mtime_ns, keep
    )
    if report.absent is not None:
        _say_prose(f"Spellbook: none ({report.absent})", keep=keep)
        _say_notes(report.notes, show_notes, keep=keep)
        return
    tabs = sorted({s.skill_line for s in report.spells})
    _say(f"Spellbook: {_plural(len(report.spells), 'item')} on {_plural(len(tabs), 'tab')}")
    for tab in tabs:
        _say(f"Tab {tab}:")
        for s in report.spells:
            if s.skill_line == tab:
                _say_prose(_spell_words(s), indent="  ", hang="    ")
    if report.keys_absent is not None:
        _say_prose(f"Keys: not placed ({report.keys_absent})", keep=keep)
    else:
        unbound = [s for s in report.spells if s.slot in set(report.no_key)]
        listed = ", ".join(s.name or f"item {s.slot}" for s in unbound) or "none"
        _say_prose(f"Spells with no key: {listed}")
    if report.icons_absent is not None:
        _say_prose(f"Icons: none ({report.icons_absent})", keep=keep)
    caveat = report.incomplete + "." if report.incomplete else report.no_key_caveat
    _say_notes(report.notes, show_notes, caveat=caveat, keep=keep)


@char_app.command(
    "spells", short_help="One character's spellbook, with the keys that reach each spell."
)
@_handled
def char_spells(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """One character's spellbook as the wowlab addon recorded it: each spell
    with its rank, whether it is passive or not yet learned, its icon and
    Wowhead page, and the keys that reach it through the action bars; then
    the learned spells no key reaches. Icons come from the game tables
    already downloaded for this game version; nothing is fetched. Without
    --character, the character whose WowLab.lua was written last. Reads
    only.

    \f
    JSON: CharSpellsReport."""
    report, keep = _char_spells_run(character, account, root, flavor)
    if json_out:
        _emit(report)
        return
    _say_char_spells(report, notes_out, keep)
