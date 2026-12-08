"""`wowlab char spells` (M25-31): one character's spellbook as the lab-addon
recorded it.

Each item of the record's `spellbook` section, in the client's order: its
name and subtext (a rank such as `Rank 2`, or a label such as `Racial` or
`Passive`), what kind of item it is (the record's own `item_types`, the
client's `Enum.SpellBookItemType`), whether it is passive or off-spec, its
icon and its Wowhead page, and the keys that reach it. The icon is read from
the game tables wowlab keeps for the client's exact version
(`pictures.spell_icons`, never fetched here); the page from
`links.wowhead_spell`.

A key reaches a spell three ways, read from the same record and bindings
`char binds` reads (`keymap`), so the two commands never disagree: its
binding presses an action slot that holds the spell or a macro showing it;
it is bound straight to the spell (`SPELL <name>`, matched by name with any
`(Rank N)` taken off); or it reaches a macro whose body names the spell.
The last is "may be cast by a macro": a macro on a keyed slot (by its index,
or, for a slot that shows a spell, every macro whose body names that spell)
or bound straight (`MACRO <name>`), and the spells its `/cast`,
`/castsequence` and `/use` lines name, read as plain text (conditions,
`reset=`, `!` and rank suffixes taken off, compared without case). A macro
is never run or evaluated (L3). `no_key` lists, once per spell name, the
learned active spells no key reaches any of these ways; `may_be_via_macro`
the ones only a macro may reach. The Keybinds map's "unbound spells" reads
both (M25-44 draws it).

Reads only: the record is opened read-only by `labaddon`, and nothing is
written anywhere (L1). Nothing here names a flavor or a build (L6).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Literal

from pydantic import Field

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
    sources give it, the action slot its command presses (None for a key
    bound straight to the spell), whether that slot is a macro showing the
    spell rather than the spell itself, and whether the key is bound
    straight to the spell (`SPELL <name>`)."""

    key: str
    slot: int | None
    through_macro: bool
    direct: bool = False


class CharSpellMacroKey(_Out):
    """A key that reaches a macro whose body names the spell: the key, the
    macro's name, and the action slot the key presses (None for a key bound
    straight to the macro). The macro may cast the spell; which line runs
    is the game's to decide."""

    key: str
    macro: str
    slot: int | None


class CharSpell(_Out):
    """One spellbook item as the record holds it. `slot` is its place in the
    spellbook and `skill_line` the spellbook tab it is on (the record keeps
    the tab's number, not its name). `type` is the client's own name for the
    item's kind from the record's `item_types` (`Spell`, `FutureSpell` for
    one not yet learned, `Flyout`, `PetAction`, ...), None when the record
    has no name for its number or names it `None`. `subtext` is the client's
    subtext: a rank such as `Rank 2`, or a label such as `Racial` or
    `Passive`. `icon` is the icon's address on the icon CDN, None when the
    game tables for this version are not in wowlab's cache or have none.
    `link` is the spell's Wowhead page, or no link and why. `action_slots`
    are the action slots that hold it (or a macro showing it); `keys` the
    keys that reach them or are bound straight to it; `macro_keys` the keys
    that reach a macro whose body names it. `on_unfollowed_page` is True when
    no key reaches it and every slot holding it is on a main-bar page shown
    by paging, a stance or a form, whose keys are not followed.
    `rank_has_key` is True when this item or another one of the same name
    (another rank) has a key."""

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
    macro_keys: list[CharSpellMacroKey] = Field(default_factory=list)
    on_unfollowed_page: bool = False
    rank_has_key: bool = False


class CharSpellsReport(_Out):
    """`wowlab char spells --json`: one character's spellbook from the
    lab-addon's `spellbook` record, item by item in the client's order
    (`CharSpell`), with the tabs as recorded (`skill_lines`, each with its
    `hidden` and `guild` flags). `absent` says why there are no items (no
    record, a record before schema 3, or the section absent); `incomplete`
    why some may be missing. `icons_absent` says why there are no icons,
    None when the tables were read; `keys_absent` why no key could be
    placed, None when they were. `no_key` holds, once per spell name, the
    spellbook slot of each learned, active, on-spec spell that no key
    reaches by any of its ranks, straight or through a macro (the last rank
    listed); `may_be_via_macro` likewise the ones only a macro whose body
    names them may reach. Both are empty when `keys_absent` is set, and a
    spell held only on a main-bar page that is not followed is in neither.
    `notes` lead with what the record cannot show (keys on an addon's
    buttons) when that applies."""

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
    may_be_via_macro: list[int] = Field(default_factory=list)
    no_key_caveat: str | None  # the record's left-out keys, when it counts any
    # What keys on an addon's buttons (CLICK bindings) leave unseen; also
    # the first of `notes`. None when no key presses an addon's button.
    click_caveat: str | None = None
    notes: list[str]


_SPELLBOOK_NEEDS = frozenset(
    {"C_SpellBook.GetSpellBookItemInfo", "C_SpellBook.GetSpellBookItemName"}
)
_LINKED_TYPES = frozenset({"Spell", "FutureSpell", "PetAction"})
# The client's `Enum.SpellBookItemType` member for "no item": not a kind.
_NO_TYPE = "None"
_SPELLS_NOTES = [
    "Under each spell is the client's subtext (a rank such as Rank 2, or a label such as "
    "Racial or Passive), as recorded; a spell the character learned after the save is not "
    "listed.",
    "A key reaches a spell when its binding presses an action slot holding the spell or a "
    "macro showing it (on the main bar's first page or another bar, as char binds places "
    "keys), when it is bound straight to the spell, or, as may be cast by a macro, when it "
    "reaches a macro whose /cast, /castsequence or /use lines name the spell.",
    "Icons come from the game tables already downloaded for this game version; nothing is "
    "fetched to find them.",
]
_UNFOLLOWED_WORDS = "on a page shown by paging, a stance or a form; keys not followed"

# Macro lines, read as plain text (L3): the command, then clauses split on
# `;`, each with its `[conditions]`, a list command's `reset=` and `!` taken
# off, and a trailing `(Rank N)` (or any parenthesised suffix) dropped.
_MACRO_LINE = re.compile(r"\s*(/[A-Za-z]+)(.*)", re.DOTALL)
_MACRO_CASTS = {"/cast": False, "/castsequence": True, "/use": False}
_CONDITIONS = re.compile(r"\s*(?:\[[^\[\]]*\]\s*)*")
_RESET = re.compile(r"reset=\S*\s*", re.IGNORECASE)
_DIRECT_SPELL = re.compile(r"SPELL (.+)", re.DOTALL)
_SHOW_LINE = re.compile(r"\s*#show(?:tooltip)?\b(.*)", re.DOTALL | re.IGNORECASE)
_DIRECT_MACRO = re.compile(r"MACRO (.+)", re.DOTALL)


def _split_suffix(name: str) -> tuple[str, str | None]:
    """A name without a trailing parenthesised suffix (`(Rank 2)`, with or
    without a space before it), and the suffix's inner text, or None when
    there is none. String scanning only, linear in the name's length."""
    text = name.rstrip()
    if not text.endswith(")"):
        return text, None
    start = text.rfind("(")
    inner = text[start + 1 : -1]
    if start < 0 or "(" in inner or ")" in inner:
        return text, None
    return text[:start].rstrip(), inner


def _bare(name: str) -> str:
    """A spell name without a parenthesised suffix, compared without case."""
    return _split_suffix(name)[0].strip().casefold()


def _macro_spells(body: str) -> set[str]:
    """The spell names (`_bare`) a macro body's /cast, /castsequence and
    /use lines name. Plain text matching only; nothing is run (L3)."""
    out: set[str] = set()
    for line in body.splitlines():
        match = _MACRO_LINE.fullmatch(line)
        if match is None:
            continue
        listed = _MACRO_CASTS.get(match.group(1).casefold())
        if listed is None:
            continue
        for clause in match.group(2).split(";"):
            found = _CONDITIONS.match(clause)
            text = clause[found.end() :] if found else clause
            if listed:
                text = _RESET.sub("", text, count=1)
            for part in text.split(",") if listed else [text]:
                name = _bare(part.strip().lstrip("!"))
                if name and not name.isdigit():
                    out.add(name)
    return out


def _macro_shown(body: str) -> set[str]:
    """The spell names (`_bare`) a macro body's `#showtooltip` and `#show`
    lines name: what the macro shows, not what it casts. Plain text only."""
    out: set[str] = set()
    for line in body.splitlines():
        match = _SHOW_LINE.fullmatch(line)
        if match is None:
            continue
        for clause in match.group(1).split(";"):
            found = _CONDITIONS.match(clause)
            name = _bare((clause[found.end() :] if found else clause).strip().lstrip("!"))
            if name and not name.isdigit():
                out.add(name)
    return out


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


def _bar_slots(record: labaddon.CharDB | None) -> list[labaddon.ActionSlot]:
    bars = getattr(record, "actionbars", None) if record is not None else None
    return list(bars.slots) if isinstance(bars, labaddon.ActionBars) else []


def _slots_of(record: labaddon.CharDB | None) -> dict[int, tuple[int, bool]]:
    """Each action slot that holds a spell, or a macro showing one: slot ->
    (spell id, through a macro)."""
    out: dict[int, tuple[int, bool]] = {}
    for s in _bar_slots(record):
        if s.id is None:
            continue
        if s.type == "spell":
            out[s.slot] = (s.id, False)
        elif s.type == "macro" and s.sub_type == "spell":
            out[s.slot] = (s.id, True)
    return out


def _record_macros(record: labaddon.CharDB | None) -> list[labaddon.Macro]:
    macros = getattr(record, "macros", None) if record is not None else None
    return list(macros.list_) if isinstance(macros, labaddon.Macros) else []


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


def _live_rows(binds: CharBindsReport) -> list[keymap.KeyRow]:
    """The key rows that bind a key (not cleared, not `NONE`)."""
    return [r for r in binds.keys if r.command != "NONE" and r.agreement != "cleared"]


def _keys_by_slot(binds: CharBindsReport) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for row in _live_rows(binds):
        if row.slot is None:
            continue
        keys = out.setdefault(row.slot, [])
        if row.key not in keys:
            keys.append(row.key)
    return out


def _direct_spell_keys(binds: CharBindsReport) -> list[tuple[str, str, str | None]]:
    """Keys bound straight to a spell: (key, bare name, the suffix's text or None)."""
    out: list[tuple[str, str, str | None]] = []
    for row in _live_rows(binds):
        match = _DIRECT_SPELL.fullmatch(row.command)
        if match is None:
            continue
        base, inner = _split_suffix(match.group(1))
        rank = inner.strip().casefold() if inner is not None else None
        out.append((row.key, base.strip().casefold(), rank or None))
    return out


def _macro_reach(
    binds: CharBindsReport, record: labaddon.CharDB | None, names: dict[int, str]
) -> dict[str, list[CharSpellMacroKey]]:
    """For each spell name (`_bare`), the keys that reach a macro whose body
    names it: through a keyed macro slot (by its index; for a slot showing a
    spell, every macro whose body names that spell) or a `MACRO <name>` bind."""
    macros = _record_macros(record)
    if not macros:
        return {}
    spells_of = {id(m): _macro_spells(m.body or "") for m in macros}
    shows = {id(m): _macro_shown(m.body or "") for m in macros}
    by_index = {m.index: m for m in macros}
    by_slot = _keys_by_slot(binds)
    reached: list[tuple[str, labaddon.Macro, int | None]] = []
    for s in _bar_slots(record):
        if s.type != "macro" or s.id is None or s.slot not in by_slot:
            continue
        if s.sub_type is None:
            candidates: Iterable[labaddon.Macro] = [by_index[s.id]] if s.id in by_index else []
        elif s.sub_type == "spell" and s.id in names:
            shown = _bare(names[s.id])
            # A candidate names the shown spell in a cast line or after
            # #showtooltip / #show; only its cast lines count as what it casts.
            candidates = [m for m in macros if shown in spells_of[id(m)] | shows[id(m)]]
        else:
            continue
        for m in candidates:
            reached += [(k, m, s.slot) for k in by_slot[s.slot]]
    for row in _live_rows(binds):
        match = _DIRECT_MACRO.fullmatch(row.command)
        if match is None:
            continue
        wanted = match.group(1).casefold()
        reached += [(row.key, m, None) for m in macros if m.name.casefold() == wanted]
    out: dict[str, list[CharSpellMacroKey]] = {}
    for key, m, slot in reached:
        for spell in sorted(spells_of[id(m)]):
            entry = CharSpellMacroKey(key=key, macro=m.name, slot=slot)
            if entry not in out.setdefault(spell, []):
                out[spell].append(entry)
    return out


def _learned_groups(spells: Sequence[CharSpell]) -> list[list[CharSpell]]:
    """The learned, active, on-spec spells, grouped by name (their ranks)."""
    groups: dict[str, list[CharSpell]] = {}
    for s in spells:
        if s.type != "Spell" or s.passive is not False or s.off_spec is True or not s.name:
            continue
        groups.setdefault(s.name.casefold(), []).append(s)
    return list(groups.values())


def _no_key(spells: Sequence[CharSpell]) -> tuple[list[int], list[int]]:
    """Once per name, the last-listed rank of each learned, active, on-spec
    spell that no key reaches by any rank, and of each only a macro may
    reach; a spell an unfollowed main-bar page holds is in neither."""
    none: list[int] = []
    via: list[int] = []
    for ranks in _learned_groups(spells):
        if any(s.keys for s in ranks):
            continue
        if any(slot in keymap.UNFOLLOWED_SLOTS for s in ranks for slot in s.action_slots):
            continue
        (via if any(s.macro_keys for s in ranks) else none).append(ranks[-1].slot)
    return sorted(none), sorted(via)


def _click_caveat(binds: CharBindsReport) -> str | None:
    """What keys on an addon's buttons (`CLICK` bindings) leave unseen."""
    clicks = {r.key for r in _live_rows(binds) if r.command.startswith("CLICK ")}
    if not clicks:
        return None
    return (
        f"{_plural(len(clicks), 'key')} {'presses' if len(clicks) == 1 else 'press'} an "
        "addon's button (such as an action-bar "
        "addon's); what those buttons cast is not recorded, so a spell listed with no key may "
        "be on one of them."
    )


def _char_spells_run(
    character: str | None, account: str | None, root: Path | None, flavor: str | None
) -> tuple[CharSpellsReport, list[str]]:
    """`char spells`'s report, and the account's names its text keeps whole."""
    binds, acct, record, chosen = _char_binds_read(character, account, root, flavor)
    version = chosen.version
    book, absent, incomplete = _book(record, binds.record_error)
    items = book.list_ if book is not None else []
    kinds = (
        {v: k for k, v in (book.item_types or {}).items() if k != _NO_TYPE}
        if book is not None
        else {}
    )
    icons, icons_absent = _icons(
        {
            i.spell_id
            for i in items
            if i.spell_id is not None and i.type is not None and kinds.get(i.type) in _LINKED_TYPES
        },
        version,
    )
    names = {i.spell_id: i.spell_name for i in items if i.spell_id is not None and i.spell_name}
    held = _slots_of(record)
    by_slot = _keys_by_slot(binds)
    direct = _direct_spell_keys(binds)
    via_macro = _macro_reach(binds, record, names)
    subtexts: dict[str, set[str]] = {}
    for i in items:
        if i.spell_name and i.subtext:
            subtexts.setdefault(_bare(i.spell_name), set()).add(i.subtext.casefold())
    spells: list[CharSpell] = []
    for item in items:
        kind = kinds.get(item.type) if item.type is not None else None
        slots: list[int] = []
        keys: list[CharSpellKey] = []
        macro_keys: list[CharSpellMacroKey] = []
        if kind in _LINKED_TYPES:
            # A slot's id is matched to the item's spell id or its action id
            # **[verify]**: the two have been equal for every spell recorded
            # so far, and which one a slot keeps when they differ is not known.
            ids = {i for i in (item.spell_id, item.action_id) if i is not None}
            for slot, (spell, macro) in sorted(held.items()):
                if spell not in ids:
                    continue
                slots.append(slot)
                keys += [
                    CharSpellKey(key=k, slot=slot, through_macro=macro)
                    for k in by_slot.get(slot, [])
                ]
            if item.spell_name:
                bare = _bare(item.spell_name)
                sub = item.subtext.casefold() if item.subtext else None
                for key, name, rank in direct:
                    if name != bare:
                        continue
                    # A bind that names a rank the spellbook lists reaches that
                    # rank; one naming no rank, or a rank not listed, reaches each.
                    if rank is None or rank not in subtexts.get(bare, set()) or rank == sub:
                        keys.append(
                            CharSpellKey(key=key, slot=None, through_macro=False, direct=True)
                        )
                macro_keys = list(via_macro.get(bare, []))
        on_unfollowed = (
            bool(slots) and not keys and all(slot in keymap.UNFOLLOWED_SLOTS for slot in slots)
        )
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
                macro_keys=macro_keys,
                on_unfollowed_page=on_unfollowed,
            )
        )
    keyed = {s.name.casefold() for s in spells if s.keys and s.name}
    spells = [
        s.model_copy(update={"rank_has_key": s.name.casefold() in keyed}) if s.name else s
        for s in spells
    ]
    keys_absent: str | None = None
    if book is not None:
        if binds.cannot_place is not None:
            keys_absent = binds.cannot_place
        elif not binds.keys and binds.commands_left_out is None:
            keys_absent = "no binding record or bindings file names a key"
    no_key, via = _no_key(spells) if keys_absent is None and book is not None else ([], [])
    click = _click_caveat(binds)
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
        no_key=no_key,
        may_be_via_macro=via,
        no_key_caveat=binds.left_out_note
        if (binds.commands_left_out or binds.keys_left_out)
        else None,
        click_caveat=click,
        notes=[*([click] if click else []), *_SPELLS_NOTES, _CHAR_NOTES[0]],
    )
    return report, _account_words(acct)


def _spell_key_words(k: CharSpellKey) -> str:
    if k.direct:
        return f"{k.key} (bound straight to it)"
    return k.key + (" (a macro)" if k.through_macro else "")


def _macro_words(keys: Sequence[CharSpellMacroKey]) -> str:
    return "may be cast by a macro on " + ", ".join(f"{k.key} ({k.macro})" for k in keys)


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
        state = "keys: " + ", ".join(_spell_key_words(k) for k in s.keys)
    elif s.rank_has_key:
        state = "no key; another rank has one"
    elif s.on_unfollowed_page:
        state = "on action slot " + ", ".join(map(str, s.action_slots)) + ", " + _UNFOLLOWED_WORDS
    elif s.macro_keys:
        state = "no key of its own; " + _macro_words(s.macro_keys)
    elif s.action_slots:
        state = "on action slot " + ", ".join(map(str, s.action_slots)) + ", no key"
    else:
        state = "no key"
    if s.off_spec:
        state += "; off-spec"
    return f"{name}{sub}{ident}: {state}"


def _tab_words(report: CharSpellsReport, tab: int) -> str:
    line = next((t for t in report.skill_lines if t.index == tab), None)
    marks = [
        w for w, on in (("hidden", line and line.hidden), ("guild", line and line.guild)) if on
    ]
    return f"Tab {tab}" + (f" ({', '.join(marks)})" if marks else "") + ":"


def _names_of(report: CharSpellsReport, slots: Sequence[int]) -> str:
    wanted = set(slots)
    return (
        ", ".join(s.name or f"item {s.slot}" for s in report.spells if s.slot in wanted) or "none"
    )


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
        _say(_tab_words(report, tab))
        for s in report.spells:
            if s.skill_line == tab:
                _say_prose(_spell_words(s), indent="  ", hang="    ")
    if report.keys_absent is not None:
        _say_prose(f"Keys: not placed ({report.keys_absent})", keep=keep)
    else:
        _say_prose(f"Spells with no key: {_names_of(report, report.no_key)}")
        if report.may_be_via_macro:
            _say_prose(f"May be cast by a macro only: {_names_of(report, report.may_be_via_macro)}")
    if report.icons_absent is not None:
        _say_prose(f"Icons: none ({report.icons_absent})", keep=keep)
    caveat = (
        report.incomplete + "."
        if report.incomplete
        else report.no_key_caveat or report.click_caveat
    )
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
    with its rank or label, whether it is passive or not yet learned, its
    icon and Wowhead page, and the keys that reach it through the action
    bars, bound straight to it, or through a macro that names it; then the
    learned spells no key reaches. Icons come from the game tables already
    downloaded for this game version; nothing is fetched. Without
    --character, the character whose WowLab.lua was written last. Reads
    only.

    \f
    JSON: CharSpellsReport."""
    report, keep = _char_spells_run(character, account, root, flavor)
    if json_out:
        _emit(report)
        return
    _say_char_spells(report, notes_out, keep)
