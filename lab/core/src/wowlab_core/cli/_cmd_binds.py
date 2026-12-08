"""`wowlab binds list` and `binds coach` (M16-111)."""

import hashlib
import re
import tomllib
import unicodedata
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Annotated, Literal, NamedTuple

import typer

from wowlab_core import (
    bindscoach,
    combatlog,
    guard,
    labaddon,
    layout,
    luadata,
    macrocheck,
    macroplace,
    proposal,
    proposalwrite,
    snapshot,
    wtfconfig,
    wtfedit,
)
from wowlab_core.cli._cmd_cvar import (
    _ACCOUNT_BINDINGS,
    _NO_CHARACTER_BINDINGS,
    _no_file,
)
from wowlab_core.cli._cmd_log import (
    _BATCHES,
    _NO_LOG,
    _logs_dir,
    _rel,
)
from wowlab_core.cli._cmd_sv import _SHA256
from wowlab_core.cli._common import (
    EXIT_REFUSED,
    EXIT_USAGE,
    AccountOpt,
    CharacterOpt,
    CliError,
    FlavorOpt,
    JsonOpt,
    NotesOpt,
    RootOpt,
    Scope,
    _account_words,
    _bytes,
    _chosen_lab_file,
    _confirm,
    _emit,
    _handled,
    _home_words,
    _is_lab_file,
    _lab_char_file,
    _listed,
    _open,
    _Out,
    _player_copy,
    _plural,
    _say,
    _say_err,
    _say_note,
    _say_notes,
    _say_prose,
    _select_account,
    _select_character,
    _wtf_file,
    binds_app,
)


def _bindings_note(scope: Scope, found: bool) -> str:
    if scope == "character" and not found:
        return _NO_CHARACTER_BINDINGS
    if scope == "account":
        return _ACCOUNT_BINDINGS
    return "(the server can replace this file at login when binding sync is on; see wowlab doctor)"


class BindItem(_Out):
    key: str
    action: str
    line: int


class BindsReport(_Out):
    """`wowlab binds list --json`."""

    file: str | None
    scope: Scope
    account: str | None
    character: str | None
    bindings: list[BindItem]
    unknown_lines: int
    notes: list[str]  # the caveats the text output prints


@binds_app.command("list", short_help="Key bindings of the account or of one character.")
@_handled
def binds_list(
    account: AccountOpt = None,
    character: CharacterOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Key bindings of the account, or of one character with --character.

    \f
    JSON: BindsReport."""
    _, _, lay = _open(root, flavor)
    scope: Scope = "character" if character is not None else "account"
    target, found = _wtf_file(lay, "bindings-cache.wtf", scope, account, character)
    doc = _listed(wtfconfig.read_bindings, lay, found.path) if found else None
    report = BindsReport(
        file=found.path if found else None,
        scope=target.scope,
        account=target.account,
        character=target.character,
        bindings=[BindItem(key=b.key, action=b.action, line=b.index + 1) for b in doc.bindings]
        if doc
        else [],
        unknown_lines=len(doc.unknown_lines()) if doc else 0,
        notes=[_bindings_note(scope, doc is not None)],
    )
    if json_out:
        _emit(report)
        return
    if doc is None:
        _say(_no_file("bindings-cache.wtf", target))
        if scope == "character":
            _say_note(_NO_CHARACTER_BINDINGS)
        return
    _say(f"{report.file}:")
    for b in report.bindings:
        _say(f"  {b.key:<24} {b.action}")
    if report.unknown_lines:
        _say(f"  {report.unknown_lines} other line(s) are not bind lines and are not shown")
    _say_note(report.notes[0])


_COMBATLOG_ON = (
    "Casts are counted only from a combat log, which the client writes only while combat "
    "logging is on: type /combatlog in game before you play (whether it stays on after "
    "logout has not been checked)."
)
_COACH_LOG_SCAN = 10  # the newest logs looked through for the character's casts
# Bytes of logs older than the newest read while looking for the character's
# casts; past this the scan stops, and says so.
_COACH_LOG_BUDGET = 256 * 1024 * 1024
_COACH_NOTES = [
    "Without --character, the character judged is the one whose lab-addon record has the "
    "newest schema, and of those the one written last: a newer schema records more.",
    f"Without --log, the newest of the {_COACH_LOG_SCAN} newest combat logs under Logs/ with "
    "casts by the character judged is read (older logs are looked through only up to "
    f"{_COACH_LOG_BUDGET // (1024 * 1024)} MiB); if none has any, the newest is read and a "
    "warning says whose casts it holds. A log names a character <First>-<Realm>-. A Forever "
    "character folder is <First>-<Second>, whose second name is not a realm; a retail one is "
    "<Name> under its realm's folder. So the two are matched by first name only, and two of "
    "your characters with one first name are not told apart. Your casts are the log's "
    "SPELL_CAST_SUCCESS records whose source flags say yours and a player (not a pet); the "
    "name only chooses the log.",
    "The action bars and key bindings are the lab-addon's record as of its last save (logout "
    "or /reload), not the session in progress; the log may be older or newer than it. A key "
    "reaches a spell through the default UI's action buttons only: the main bar at page 1, "
    "and the bottom, right and extra bars. Its other pages (forms, stances, stealth, paging), "
    "the pet and stance bars, an addon's buttons, items and macros are not followed.",
    "An auto-repeating spell (a wand's Shoot, Auto Shot) may be logged once per shot rather "
    "than once per key press; that has not been checked against a real log, so its count "
    "may be high.",
    "Action buttons on more than one key, on a modifier with a movement key, or on two or more "
    "modifiers are judged from the lab-addon's record of the key bindings alone, with no log. "
    "A fix moves a button to the cheapest key the record shows free that costs less than the "
    "high-cost mark (never the mouse's left or right button, nor a modifier on a movement "
    "key); a key bound to a command the record leaves out may look free. A fix changes "
    "nothing by itself: the Keybinds view of wowlab ui turns it into changes you check and "
    "confirm.",
]
_SPAN_TIME = re.compile(r"\d{1,2}:\d{2}:\d{2}")


# "first name shared": the log's caster has the judged character's first name,
# and so does another character folder of the account.
# "no caster name": your casts carry no quoted name to compare.
CasterMatch = Literal[
    "matches", "first name shared", "does not match", "no casts", "no caster name", "no character"
]


class CoachLog(_Out):
    file: str | None  # relative to the flavor folder; None: no combat log under Logs/
    # "caster name": the newest of the newest logs with casts by the character
    # judged; "newest": no log had any, or there is no character to look for.
    chosen_by: Literal["caster name", "newest", "--log"] | None
    character_name: str | None  # the first name looked for, from the character folder
    casters: list[str]  # the source names of your casts in this log, as written
    caster_match: CasterMatch | None  # None: no combat log
    warning: str | None  # said when the log's casts may not be the character's
    # Older logs skipped (unreadable) or not looked at (the byte budget), in one line.
    scan_note: str | None
    counts: combatlog.CastCounts | None


class BindsCoachReport(_Out):
    """`wowlab binds coach --json`. Findings alone leave the exit code at 0."""

    flavor_folder: str
    account: str
    character: str | None  # "<realm folder>/<character folder>" of the record read
    # "newest schema": the record with the newest schema, then the one written last.
    chosen_by: Literal["--character", "newest schema"] | None
    chosen_because: str | None  # why that character, without --character
    record_file: str | None  # the character's WowLab.lua: action bars, bindings, spellbook
    record_schema: int | None
    record_error: str | None  # why no WowLab.lua was read
    log: CoachLog
    costs: bindscoach.Costs
    commands_unseen: int | None  # binding commands the record counts and leaves out
    keys_unseen: int | None  # keys the record counts and leaves out
    unseen: str | None  # said before any finding; None without a usable bindings record
    matched_by: Literal["spell id or spellbook name", "spell id"]
    spells: list[bindscoach.CastSpell]
    frequent_on_high_cost: list[bindscoach.FrequentOnHighCost]
    cast_without_bind: list[bindscoach.CastWithoutBind]
    on_unfollowed_page: list[bindscoach.OnUnfollowedPage]
    bound_never_cast: list[bindscoach.BoundNeverCast]
    # True when "bound, never cast" is withheld for a log under the minimum
    # sample (costs.table.never_cast_min_casts); its cannot_judge row says so.
    never_cast_withheld: bool
    cannot_judge: list[bindscoach.CannotJudge]
    caveats: list[str]
    # M25-44: judged from the record's bindings alone, with no log; each
    # finding above and here carries a `fix` (the changes of a proposal) or
    # says why it has none (`no_fix`).
    duplicate_keys: list[bindscoach.DuplicateKeys]
    movement_conflicts: list[bindscoach.MovementConflict]
    modifier_overload: list[bindscoach.ModifierOverload]
    layout_cannot_judge: str | None  # why those three could not be judged
    notes: list[str]


def _coach_record(
    lay: layout.Layout, acct: layout.Account, character: str | None
) -> tuple[
    layout.SavedVariablesFile | None,
    Literal["--character", "latest"] | None,
    labaddon.CharDB | None,
    str | None,
]:
    """The character's WowLab.lua as `char show` chooses it, or why there is
    none to read. A --character naming no folder stays a usage error; a
    record that is missing or unreadable is reported, and the casts are still
    counted."""
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    try:
        target, how, _ = _lab_char_file(acct, files, character)
    except CliError as exc:
        if exc.code == EXIT_USAGE:
            raise
        return None, None, None, str(exc)
    try:
        return target, how, _listed(labaddon.read_char, lay, target.path), None
    except (labaddon.LabAddonError, luadata.LuaDataError, OSError) as exc:
        return target, how, None, str(exc)


def _coach_log(lay: layout.Layout, name: str | None) -> Path | None:
    """The combat log to read: the one `--log` names, directly under Logs/,
    or the newest. A name that is a path, or not a combat log there, is a
    usage error; only regular files count, never a link."""
    logs = _logs_dir(lay)
    if name is None:
        return combatlog.newest_log(logs) if logs is not None else None
    if "/" in name or "\\" in name or name in {"", ".", ".."}:
        raise CliError(f"--log takes a file name under Logs/, not a path: {name!r}", EXIT_USAGE)
    found = combatlog.find_logs(logs) if logs is not None else []
    match = [p for p in found if p.name == name] or [
        p for p in found if p.name.casefold() == name.casefold()
    ]
    if len(match) != 1:
        listing = ", ".join(p.name for p in found) or "none"
        raise CliError(
            f"no combat log {name!r} under Logs/ (combat logs there: {listing})", EXIT_USAGE
        )
    return match[0]


Folder = tuple[str, str]  # (realm folder, character folder)
_CoachRanked = tuple[
    int,  # the record's schema; -1 when it could not be read
    int,  # the folder's newest WowLab.lua, by modification time
    Folder,
    layout.SavedVariablesFile | None,
    labaddon.CharDB | None,
    str | None,  # why no record was read
]


def _coach_default_record(
    lay: layout.Layout, acct: layout.Account
) -> tuple[
    layout.SavedVariablesFile | None,
    Literal["newest schema"] | None,
    labaddon.CharDB | None,
    str | None,
    str | None,
    Folder | None,
]:
    """Without --character, `binds coach` judges the character whose
    WowLab.lua has the newest schema, then the one written last (ties: the
    last by folder name), and says why (docs/LAB_PLAN.md §16.2, amended
    2026-11-04). Every character's record is read to learn its schema; one
    that cannot be read ranks below every one that can. The last value is the
    character folder judged, also when its record could not be used. The
    `char` commands keep their own rule."""
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    folders: dict[Folder, list[layout.SavedVariablesFile]] = {}
    for f in files:
        if f.scope == "character" and f.realm_folder and f.character_folder:
            folders.setdefault((f.realm_folder, f.character_folder), []).append(f)
    if not folders:
        target, how, record, error = _coach_record(lay, acct, None)
        return target, None if how is None else "newest schema", record, error, None, None
    ranked: list[_CoachRanked] = []
    for folder, mine in folders.items():
        newest = max(f.mtime_ns for f in mine)
        try:
            target = _chosen_lab_file(mine)
        except CliError as exc:
            ranked.append((-1, newest, folder, None, None, str(exc)))
            continue
        try:
            record = _listed(labaddon.read_char, lay, target.path)
        except (labaddon.LabAddonError, luadata.LuaDataError, OSError) as exc:
            ranked.append((-1, newest, folder, target, None, str(exc)))
            continue
        ranked.append((record.schema_, newest, folder, target, record, None))
    ranked.sort(key=lambda r: (r[0], r[1], r[2]), reverse=True)
    _, _, folder, target, record, error = ranked[0]
    return target, "newest schema", record, error, _coach_because(ranked), folder


def _coach_because(ranked: Sequence[_CoachRanked]) -> str:
    """Why the first of `ranked` is the character judged, in a player's words."""
    schema, mtime = ranked[0][0], ranked[0][1]
    if len(ranked) == 1:
        return "the only character with a lab-addon record"
    if schema < 0:
        why = f"no character's record could be read ({len(ranked)} tried); the one written last"
    else:
        same = [r for r in ranked if r[0] == schema]
        why = (
            f"its record has the newest schema ({schema}) of the {len(ranked)} characters' records"
        )
        if len(same) > 1:
            why += f", and of the {len(same)} at that schema it was written last"
        later = [r for r in ranked if r[1] > mtime]
        if later:
            last = max(later, key=lambda r: (r[1], r[2]))
            at = f"schema {last[0]}" if last[0] >= 0 else "a record that could not be read"
            why += f"; {'/'.join(last[2])} was written later, at {at}"
    tied = [r for r in ranked[1:] if (r[0], r[1]) == (schema, mtime)]
    if tied:
        why += f"; tied on that with {'/'.join(tied[0][2])}, it is the last by folder name"
    return why


def _first_name(name: str) -> str:
    """The part before the first hyphen, normalised for comparison: a combat
    log names a character `<First>-<Realm>-`, and a character folder is
    `<First>` or `<First>-<Second>`. NFC first, since a macOS folder name
    may be stored decomposed."""
    return unicodedata.normalize("NFC", name.split("-", 1)[0]).casefold()


def _caster_match(counts: combatlog.CastCounts, who: str | None) -> CasterMatch:
    """Whether the casts counted are by a character with `who`'s first name
    (`who`: a character folder name). Picked by the character's own GUID
    (M20-13), the casts counted are that character's by construction."""
    if counts.by_guid:
        return "matches" if counts.mine else "does not match"
    if who is None:
        return "no character"
    if not counts.mine:
        return "no casts"
    if not counts.source_names:
        return "no caster name"
    wanted = _first_name(who)
    if any(_first_name(n) == wanted for n in counts.source_names):
        return "matches"
    return "does not match"


def _namesakes(acct: layout.Account, folder: Folder) -> list[str]:
    """The account's other character folders with `folder`'s first name, as
    "<realm folder>/<folder>". A retail-style twin that holds only
    AddOns.txt (the Forever `<Realm>/<First>/` beside `<digits>/<First>-<Second>/`)
    is the same character's, not another one, and is left out."""
    wanted = _first_name(folder[1])
    found: list[str] = []
    for realm in acct.realms:
        for c in realm.characters:
            if (c.realm_folder, c.folder) == folder or _first_name(c.folder) != wanted:
                continue
            if c.twins and not c.folders and [f.casefold() for f in c.files] == ["addons.txt"]:
                continue
            found.append(f"{c.realm_folder}/{c.folder}")
    return sorted(found)


def _read_counts(path: Path, own_guid: str | None = None) -> combatlog.CastCounts:
    return combatlog.cast_counts(
        combatlog.read_log(path, events=combatlog.CAST_COUNT_EVENTS), own_guid
    )


def _own_guid(record: labaddon.CharDB | None) -> str | None:
    """The character's own GUID from a schema-5 record (M20-13), or None."""
    if isinstance(record, labaddon.CharDBV5) and isinstance(record.identity, labaddon.IdentityV5):
        return record.identity.guid
    return None


def _shared_warning(first: str, namesakes: Sequence[str]) -> str:
    return (
        f"{', '.join(namesakes)} also {'has' if len(namesakes) == 1 else 'have'} the first name "
        f"{first}, and the coach matches a log to a character by first name only: these casts "
        "may be another of your characters'."
    )


def _coach_pick_log(
    lay: layout.Layout,
    acct: layout.Account,
    name: str | None,
    who: Folder | None,
    own_guid: str | None = None,
) -> CoachLog:
    """The combat log `binds coach` reads, and whether its casts are by the
    character judged (`who`, its folder). With --log, that log, with a
    warning when its casts are someone else's. Otherwise the newest of the
    `_COACH_LOG_SCAN` newest logs with casts by `who`'s first name, read newest
    first and stopping at the first; older logs are read up to
    `_COACH_LOG_BUDGET` bytes in all, and one that cannot be read is skipped.
    When none has (or there is no character), the newest, with the warning.
    A match on a first name another of the account's characters shares is
    "first name shared", with its own warning. With the character's own GUID
    (a schema-5 record, M20-13) the casts are picked by it, and a first name
    shared needs no warning."""
    folder_name = who[1] if who is not None else None
    first = folder_name.split("-", 1)[0] if folder_name is not None else None
    namesakes = _namesakes(acct, who) if who is not None else []

    def matched(counts: combatlog.CastCounts) -> CasterMatch:
        match = _caster_match(counts, folder_name)
        shared = namesakes and not counts.by_guid
        return "first name shared" if match == "matches" and shared else match

    def out(
        path: Path,
        how: Literal["caster name", "newest", "--log"],
        counts: combatlog.CastCounts,
        warning: str | None,
        scan_note: str | None = None,
    ) -> CoachLog:
        match = matched(counts)
        if match == "first name shared" and first is not None:
            warning = _shared_warning(first, namesakes)
        return CoachLog(
            file=_rel(lay, path),
            chosen_by=how,
            character_name=first,
            casters=list(counts.source_names),
            caster_match=match,
            warning=warning,
            scan_note=scan_note,
            counts=counts,
        )

    if name is not None:
        path = _coach_log(lay, name)
        assert path is not None
        counts = _read_counts(path, own_guid)
        warning = None
        if matched(counts) == "does not match":
            warning = (
                f"this log's casts are by {', '.join(counts.source_names)}, not {first}, the "
                "character judged: the findings below may be about another character."
            )
        return out(path, "--log", counts, warning)
    logs_dir = _logs_dir(lay)
    logs = combatlog.find_logs(logs_dir) if logs_dir is not None else []
    if not logs:
        return CoachLog(
            file=None,
            chosen_by=None,
            character_name=first,
            casters=[],
            caster_match=None,
            warning=None,
            scan_note=None,
            counts=None,
        )
    newest = logs[-1]
    newest_counts = _read_counts(newest, own_guid)  # the log read anyway: its errors stay errors
    if who is None:
        return out(newest, "newest", newest_counts, None)
    if matched(newest_counts) in ("matches", "first name shared"):
        return out(newest, "caster name", newest_counts, None)
    read, used = 1, 0
    skipped: list[str] = []  # could not be read
    too_big: list[str] = []  # larger than what is left of the budget
    for path in list(reversed(logs))[1:_COACH_LOG_SCAN]:
        try:
            size = path.stat().st_size
            if used + size > _COACH_LOG_BUDGET:
                too_big.append(path.name)
                continue
            counts = _read_counts(path, own_guid)
        except OSError:
            skipped.append(path.name)
            continue
        used += size
        read += 1
        if matched(counts) in ("matches", "first name shared"):
            return out(path, "caster name", counts, None, _scan_note(skipped, too_big))
    warning = None
    if matched(newest_counts) == "does not match":  # with no casts, its reports say so
        whose = ", ".join(newest_counts.source_names)
        if len(logs) == 1:
            where = f"the only combat log has no casts by {first}, the character judged"
        elif read == 1:
            where = (
                f"the newest combat log, the only one read, has no casts by {first}, the "
                "character judged"
            )
        else:
            where = (
                f"none of the {read} combat logs read has casts by {first}, the character "
                "judged, so the newest is read"
            )
        warning = (
            f"{where}; its casts are by {whose}: the findings below may be about another character."
        )
    return out(newest, "newest", newest_counts, warning, _scan_note(skipped, too_big))


def _scan_note(skipped: Sequence[str], too_big: Sequence[str]) -> str | None:
    """One line on the older logs not read, or None."""
    parts = []
    if skipped:
        parts.append(
            f"{_plural(len(skipped), 'older combat log')} could not be read and "
            f"{'was' if len(skipped) == 1 else 'were'} skipped ({', '.join(skipped)})"
        )
    if too_big:
        parts.append(
            f"{_plural(len(too_big), 'older combat log')} ({', '.join(too_big)}) "
            f"{'was' if len(too_big) == 1 else 'were'} not read, since older logs are looked "
            f"through only up to {_COACH_LOG_BUDGET // (1024 * 1024)} MiB in all; --log FILE "
            "reads one"
        )
    if not parts:
        return None
    line = "; ".join(parts)
    return f"{line[:1].upper()}{line[1:]}."


def _key_words(keys: Sequence[bindscoach.KeyCost]) -> str:
    return ", ".join(f"{k.key} (cost {k.cost})" for k in keys)


def _clock(stamp: str | None) -> str | None:
    found = _SPAN_TIME.search(stamp) if stamp is not None else None
    return found.group() if found else None


LogNameOpt = Annotated[
    str | None,
    typer.Option(
        "--log",
        help="A combat log's file name under Logs/ to read instead of the newest one.",
    ),
]


ApplyOpt = Annotated[
    Path | None,
    typer.Option(
        "--apply",
        metavar="PROPOSAL",
        help="A proposal file (TOML: bind, unbind, macro set, macro add, macro remove) to "
        "check against the character's own data and write, asking first.",
    ),
]
# M25-19: the same proposal as text, for `wowlab ui` (which reads no file)
# and scripts; checked, planned and written exactly as --apply's file is.
ProposalTextOpt = Annotated[
    str | None,
    typer.Option(
        "--proposal",
        metavar="TEXT",
        help="The proposal itself as text, instead of a file: checked and written as "
        "--apply PROPOSAL is.",
        show_default=False,
    ),
]
ApplyYesOpt = Annotated[
    bool,
    typer.Option(
        "--yes", "-y", help="With --apply or --proposal: do not ask before changing files."
    ),
]
ApplyExpectOpt = Annotated[
    str | None,
    typer.Option(
        "--expect",
        metavar="TARGET:FIXED",
        help="With --apply or --proposal: write only if the proposal and the files it was "
        "checked against "
        "still have the SHA-256 TARGET and the plan would write what FIXED pins "
        "(target_sha256 and fixed_sha256 in an earlier run's --json): else refused, exit 3, "
        "nothing written. For a plan shown by one run and confirmed by another.",
    ),
]


def _coach_file_binds(
    lay: layout.Layout,
    acct: layout.Account,
    record: labaddon.CharDB | None,
    folder: Folder | None,
) -> dict[str, str] | None:
    """Every `bind KEY ACTION` of the bindings file the game loads for the
    character (the one `--apply` writes), read as data, or None when the
    record cannot name it or it cannot be read (M25-44): the coach never
    calls a key bound there free."""
    in_use = _bindings_in_use(record)
    if in_use is None or (in_use == "character" and folder is None):
        return None
    where = None if in_use == "account" else folder
    try:
        read = _read_wtf(lay, acct, where, "bindings-cache.wtf", wtfconfig.BINDINGS_BUDGET)
        if read.data is None:
            return None
        doc = wtfconfig.parse_bindings(read.data)
    except (CliError, OSError, ValueError):
        return None
    return {b.key: b.action for b in doc.bindings}


def _binds_coach_run(
    account: str | None,
    character: str | None,
    log: str | None,
    root: Path | None,
    flavor: str | None,
) -> tuple[BindsCoachReport, layout.Account]:
    """`binds coach`'s report and the account it read (for `char advise` too)."""
    _, chosen, lay = _open(root, flavor)
    acct = _select_account(lay, account)
    how: Literal["--character", "newest schema"] | None
    because: str | None = None
    folder: Folder | None = None
    if character is not None:
        target, given, record, record_error = _coach_record(lay, acct, character)
        how = None if given is None else "--character"
        named = _select_character(acct, character)
        folder = (named.realm_folder, named.folder)
    else:
        target, how, record, record_error, because, folder = _coach_default_record(lay, acct)
    if target is not None and target.realm_folder and target.character_folder:
        folder = (target.realm_folder, target.character_folder)
    if log is not None:
        _coach_log(lay, log)  # a bad --log is a usage error before the table or a log is read
    try:
        costs = bindscoach.load_costs()
    except bindscoach.CostTableError as exc:
        raise CliError(f"the key-cost table cannot be used: {exc}") from exc
    coach_log = _coach_pick_log(lay, acct, log, folder, _own_guid(record))
    counts = coach_log.counts
    if record_error is not None:
        no_record = f"no lab-addon record: {record_error}"
    else:
        no_record = f"no lab-addon record ({bindscoach.GET_RECORD})"
    result = bindscoach.coach(
        counts,
        record,
        costs.table,
        no_record=no_record,
        no_log=f"{_NO_LOG}. {_COMBATLOG_ON}",
        file_binds=_coach_file_binds(lay, acct, record, folder),
    )
    report = BindsCoachReport(
        flavor_folder=chosen.folder,
        account=acct.folder,
        character=f"{target.realm_folder}/{target.character_folder}" if target else None,
        chosen_by=how,
        chosen_because=because,
        record_file=target.path if target else None,
        record_schema=record.schema_ if record is not None else None,
        record_error=record_error,
        log=coach_log,
        costs=costs,
        commands_unseen=result.commands_unseen,
        keys_unseen=result.keys_unseen,
        unseen=result.unseen,
        matched_by=result.matched_by,
        spells=result.spells,
        frequent_on_high_cost=result.frequent_on_high_cost,
        cast_without_bind=result.cast_without_bind,
        on_unfollowed_page=result.on_unfollowed_page,
        bound_never_cast=result.bound_never_cast,
        never_cast_withheld=result.never_cast_withheld,
        cannot_judge=result.cannot_judge,
        caveats=result.caveats,
        duplicate_keys=result.duplicate_keys,
        movement_conflicts=result.movement_conflicts,
        modifier_overload=result.modifier_overload,
        layout_cannot_judge=result.layout_cannot_judge,
        notes=[_COMBATLOG_ON, f"{_BATCHES[:1].upper()}{_BATCHES[1:]}.", *_COACH_NOTES],
    )
    return report, acct


@binds_app.command(
    "coach", short_help="Spells you cast often on costly keys, and keys you never use."
)
@_handled
def binds_coach(
    account: AccountOpt = None,
    character: CharacterOpt = None,
    log: LogNameOpt = None,
    apply: ApplyOpt = None,
    proposal_text: ProposalTextOpt = None,
    yes: ApplyYesOpt = False,
    expect: ApplyExpectOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """Coach your key bindings from a combat log: spells you cast often on
    high-cost keys, spells you cast with no key, and keys bound to spells you did not
    cast in that log (only from a stated number of your casts up). Keys reach spells
    through the lab-addon's record of the action bars and bindings of one character:
    --character, or the one whose record has the newest schema, then the one written
    last. The log is --log, or the newest with that character's casts. Combat logging
    must be on (/combatlog) for a log to exist. What a key costs is an opinion, from a
    table you can override. Reads only.

    With --apply PROPOSAL, changes key bindings and macros instead: the proposal file
    (yours, or one an assistant wrote) names the character and lists bind, unbind and
    macro changes. Each is checked against that character's lab-addon record and
    macros; a proposal with any problem is refused with every reason and nothing is
    changed. Shows the plan and asks first, then writes through the write gate: the
    game must be closed, a snapshot is taken first, and `wowlab undo` puts every file
    back. --proposal TEXT is the same proposal given as text instead of a file.

    \f
    JSON: BindsCoachReport; with --apply or --proposal, ProposalApplyReport."""
    given = _proposal_given(apply, proposal_text)
    if given is None:
        if yes or expect is not None:
            raise CliError(
                "--yes and --expect go with --apply PROPOSAL or --proposal TEXT", EXIT_USAGE
            )
    else:
        if log is not None:
            raise CliError("--log does not go with --apply or --proposal", EXIT_USAGE)
        _apply_proposal(
            "binds coach",
            given,
            account=account,
            character=character,
            yes=yes,
            expect=expect,
            root=root,
            flavor=flavor,
            json_out=json_out,
            notes_out=notes_out,
        )
        return
    report, acct = _binds_coach_run(account, character, log, root, flavor)
    if json_out:
        _emit(report)
        return
    _say_coach(report, notes_out, _account_words(acct))


_SHORT_REASON = re.compile(r" \(|: |\. |, so ")


def _short_reason(reason: str) -> str:
    """A cannot-judge reason up to its first explanation, for the count line
    it replaces; the whole reason is said once below the counts."""
    m = _SHORT_REASON.search(reason)
    return reason[: m.start()] if m else reason


def _say_coach(
    report: BindsCoachReport, show_notes: bool = False, keep: Sequence[str] = ()
) -> None:
    counts = report.log.counts
    against = report.record_file or "no lab-addon record"
    if report.log.file is None or counts is None:
        _say(f"Combat log: {_NO_LOG}")
    else:
        versions = ", ".join(counts.versions) or "none"
        span = (
            f"; your casts from {counts.first_timestamp} to {counts.last_timestamp}, log time"
            if counts.first_timestamp is not None
            else "; none of your casts"
        )
        newest = {
            # Not the judged character's log, perhaps: said here, so the
            # caveat slot is free (domain review, M16-16).
            "newest": " (the newest, whichever character wrote it; choose another with --log)",
            "--log": " (--log)",
            "caster name": f" (the newest with casts by {report.log.character_name})",
            None: "",
        }[report.log.chosen_by]
        _say_prose(
            f"Combat log: {report.log.file}{newest} ({_plural(counts.lines, 'line')}; "
            f"COMBAT_LOG_VERSION {versions}{span}), judged against {against}",
            keep=[report.log.file, report.record_file],
        )
        held = [*keep, report.log.file, *report.log.casters]
        if report.log.warning is not None:
            _say_prose(f"Warning: {report.log.warning}", indent="  ", hang="    ", keep=held)
        if report.log.scan_note is not None:
            _say_prose(f"Note: {report.log.scan_note}", indent="  ", hang="    ", keep=held)
        _say(
            f"  Your casts: {counts.mine} of {counts.cast_events} SPELL_CAST_SUCCESS record(s) "
            f"(picked by the source flags: yours, and a player); {counts.others} by other units"
        )
        if counts.by_guid:
            _say(
                "  Picked by this character's own game ID from its lab-addon record: "
                f"{counts.other_guid} of your cast(s) under another of your characters were "
                "not counted"
            )
        if counts.other_version:
            _say(
                f"  {counts.other_version} cast(s) under a COMBAT_LOG_VERSION other than "
                f"{combatlog.CAST_LAYOUT_VERSION}, or before any, were not counted: their "
                "layout is not known"
            )
        if counts.not_read:
            _say(f"  {counts.not_read} cast(s) without the expected fields were not counted")
        if counts.unparsed:
            _say(f"  {_plural(counts.unparsed, 'line')} the tokenizer could not read")
    if report.record_file is None:
        why = report.record_error or bindscoach.GET_RECORD
        _say_prose(f"Action bars and bindings: no lab-addon record ({why})", keep=keep)
    elif report.record_error is not None:
        _say(f"Action bars and bindings: {report.record_file} not read ({report.record_error})")
    else:
        picked = ""
        if report.chosen_by == "newest schema":
            because = report.chosen_because or "the newest record schema, then written last"
            picked = f" ({because}; choose another with --character)"
        _say_prose(
            f"Action bars and bindings: {report.record_file} "
            f"(schema {report.record_schema}){picked}",
            keep=[*keep, report.record_file],
        )
    if report.unseen is not None:
        _say_prose(_player_copy(report.unseen))
    costs = report.costs
    table = costs.table
    # No absolute path: the tables' places are in --json and --notes (M16-16).
    if costs.source == "default":
        _say_prose(
            "Key costs: the shipped default table, an opinion that assumes a QWERTY keyboard, "
            "the left hand on W A S D and a mouse with two side buttons"
        )
    else:
        _say_prose(
            f"Key costs: your {bindscoach.COSTS_FILE} in wowlab's user config folder, over the "
            "shipped default"
        )
    _say(
        f"  High-cost: {table.high_cost} or more. Frequent: at least {table.frequent_share:.0%} "
        f"of your casts and at least {_plural(table.frequent_min_casts, 'cast')}."
    )
    # A report the coach cannot judge says so where its count would be: a 0
    # there read as "nothing wrong" (M16-16).
    unjudged: dict[str, str] = {}
    for c in report.cannot_judge:
        unjudged.setdefault(c.report, c.reason)
    # Without bars or bindings the coach cannot see a key: "no key" would
    # claim one (domain review, M16-16).
    no_key = "key unknown" if "cast-without-bind" in unjudged else "no key"
    _say(f"Your casts by spell (matched to slots by {report.matched_by}):")
    if not report.spells:
        _say("  none")
    for s in report.spells:
        keys = _key_words(s.keys) if s.keys else no_key
        note = f"; {s.match_note}" if s.match_note else ""
        _say(f"  {s.casts:>6}  {s.spell_name} ({s.spell_id}): {keys}{note}")

    def count(rule: str, n: int) -> str:
        if rule in unjudged:
            return f"cannot judge ({_short_reason(unjudged[rule])})"
        return str(n)

    frequent = count("frequent-on-high-cost", len(report.frequent_on_high_cost))
    _say_prose(f"Frequent spells on high-cost keys: {frequent}", keep=keep)
    for f in report.frequent_on_high_cost:
        note = f"; {f.match_note}" if f.match_note else ""
        _say(
            f"  {f.spell_name} ({', '.join(map(str, f.spell_ids))}): "
            f"{_plural(f.casts, 'cast')} ({f.share:.0%}), "
            f"{_key_words(f.keys)}{note}"
        )
    _say_prose(
        f"Spells cast with no bind: {count('cast-without-bind', len(report.cast_without_bind))}"
    )
    for u in report.cast_without_bind:
        where = f" (slots {', '.join(map(str, u.slots))})" if u.slots else ""
        _say_prose(
            f"{u.spell_name} ({u.spell_id}): {_plural(u.casts, 'cast')}{where}: {u.detail}",
            indent="  ",
            hang="    ",
        )
    if report.on_unfollowed_page:
        _say(
            "Spells only on main-bar pages the coach does not follow: "
            f"{len(report.on_unfollowed_page)}"
        )
        for p in report.on_unfollowed_page:
            _say(
                f"  {p.spell_name} ({p.spell_id}): {_plural(p.casts, 'cast')} (slots "
                f"{', '.join(map(str, p.slots))}): {p.detail}"
            )
    mine = counts.mine if counts is not None else 0
    start = _clock(counts.first_timestamp) if counts is not None else None
    end = _clock(counts.last_timestamp) if counts is not None else None
    span = f", {start} to {end} log time" if start and end else ""
    least = table.never_cast_min_casts
    withheld = report.never_cast_withheld
    if withheld:
        _say_prose(
            f"Binds to spells not cast in this log: withheld, this log has {mine} of your casts, "
            f"under the minimum sample of {least}"
        )
    elif "bound-never-cast" in unjudged:
        _say_prose(
            "Binds to spells not cast in this log: "
            f"{count('bound-never-cast', len(report.bound_never_cast))}"
        )
    else:
        _say_prose(
            f"Binds to spells not cast in this log ({_plural(mine, 'cast')}{span}; judged from "
            f"{_plural(least, 'cast')} up): {len(report.bound_never_cast)}"
        )
    for b in report.bound_never_cast:
        name = b.spell_name or "a spell the spellbook record does not name"
        _say(f"  {_key_words(b.keys)}: slot {b.slot}, {name} ({b.spell_id})")
    # M25-44: the layout, from the bindings record alone; a section is said
    # only when it found something (a record that cannot be used is said above).
    layout_rows: list[tuple[str, list[tuple[str, str, bindscoach.Fix | None, str | None]]]] = [
        (
            "Action buttons on more than one key",
            [
                (f"{d.command} (slot {d.slot})", d.detail, d.fix, d.no_fix)
                for d in report.duplicate_keys
            ],
        ),
        (
            "Action buttons on a modifier with a movement key",
            [
                (f"{c.key}: {c.command} (slot {c.slot})", c.detail, c.fix, c.no_fix)
                for c in report.movement_conflicts
            ],
        ),
        (
            "Action buttons on two or more modifiers",
            [
                (f"{o.key} (cost {o.cost}): {o.command} (slot {o.slot})", o.detail, o.fix, o.no_fix)
                for o in report.modifier_overload
            ],
        ),
    ]
    for title, rows in layout_rows:
        if not rows:
            continue
        _say(f"{title}: {len(rows)}")
        for what, detail, fix, no_fix in rows:
            _say_prose(f"{what}: {detail}", indent="  ", hang="    ")
            said = f"Fix: {fix.words}" if fix is not None else f"No fix: {no_fix}"
            _say_prose(said, indent="    ", hang="      ")
    # Each reason once, in full, when a count line gave it short; the
    # withheld sample has its own line above.
    shown = [c for c in report.cannot_judge if not (withheld and c.report == "bound-never-cast")]
    for reason in dict.fromkeys(c.reason for c in shown):
        if _short_reason(reason) != reason:
            _say_prose(f"Cannot judge because: {reason}", keep=keep)
    # The one caveat is the first of the coach's own for this result; any
    # other joins the standing notes.
    caveats = [f"{c[:1].upper()}{c[1:]}." for c in report.caveats]
    standing = [*caveats[1:], *report.notes]
    if costs.source == "default":
        standing.append(
            f"To change what a key costs, put the values to change in "
            f"{_home_words(costs.user_file)} (create the folder if it is missing); a value there "
            "replaces the shipped one."
        )
    _say_notes(standing, show_notes, caveats[0] if caveats else None)


# ─── binds coach --apply and macros fix --apply (M25-18) ─────────────────────

# What was tested (docs/LAB_FORMATS.md §6 and §7, 2026-11-12): one key of a
# character's bindings-cache.wtf moved to another key, with binding sync on
# and off, and a character macro's body changed, each kept after login on one
# client build. Adding, removing and clearing were not tested. No build
# number or flavor name here (L6).
_APPLY_BINDS_KEPT = (
    "In tests on one game version, a character's key binding moved to another key with the "
    "game closed was kept after login, with binding sync on and off. Adding a key, clearing "
    "one, and the account's bindings file were not tested."
)
_APPLY_MACROS_KEPT = (
    "In two tests on one game version, a character macro whose text was changed with the game "
    "closed was still changed after logging in. Adding and removing macros, account macros, "
    "other game versions, and servers that keep their own copy of your macros were not tested."
)
_APPLY_UNDO = "`wowlab undo` puts every file this changes back, in one step."
_APPLY_RENUMBERED = (
    "A new macro can take another macro's place: the game sorts macros by name when it next "
    "saves them, and a new macro added where one was removed takes the removed one's place. "
    "An action button holds a macro by its place, so a button may show a different macro "
    "[verify]. Check your action bars after logging in, and again after your next logout and "
    "login."
)
_APPLY_ADDED = (
    "A new macro goes at the end of its file with the icon the game gave a new macro in a "
    "capture (134400, believed to be the question mark [verify])."
)
_APPLY_UNBIND = (
    "An unbound key is written as NONE, as the game writes a cleared key; this may not "
    "clear the game's own default for that key [verify]."
)
_APPLY_NO_BINDING_SET = (
    "the lab-addon record does not say whether this character uses its own key bindings or "
    "the account's: log in once on the character with the current lab-addon installed (`wowlab addon "
    "install lab` updates it), log out, and try again"
)
# Shown with the plan whether or not --notes is given.
_APPLY_ALWAYS = (_APPLY_RENUMBERED, _APPLY_UNBIND, _APPLY_BINDS_KEPT, _APPLY_MACROS_KEPT)
_APPLY_NO_RECORD = (
    "checking a proposal needs the character's lab-addon record (its binding commands and "
    "spellbook)"
)


class ProposalApplyReport(_Out):
    """`wowlab binds coach --apply --json` and `wowlab macros fix --apply
    --json`: the proposal's verdict, and what it writes or would write."""

    flavor_folder: str
    account: str
    character: str | None  # "<realm folder>/<character folder>"; None when none was found
    proposal_sha256: str
    ok: bool  # False: refused with every reason, nothing planned
    reasons: list[proposal.Reason]
    record_file: str | None  # the character's WowLab.lua the proposal was checked against
    bindings_file: str | None  # the bindings file a bind or unbind writes
    bindings_file_because: str | None
    binds: list[proposalwrite.BindPlanned]
    macros: list[proposalwrite.MacroPlanned]
    files: list[proposalwrite.PlannedFile]
    written: bool
    transaction: str | None  # the journal record of the write (`wowlab undo` reverses it)
    # The pin (`--expect TARGET:FIXED`): what the plan was made from (the
    # proposal, the record and the four bindings and macros files, each as
    # read or absent) and what it writes (each path and its new bytes). None
    # when refused; `fixed_sha256` is None when nothing would change.
    target_sha256: str | None
    fixed_sha256: str | None
    notes: list[str]


def _apply_expect(expect: str | None) -> tuple[str | None, str | None]:
    if expect is None:
        return None, None
    target, sep, fixed = expect.partition(":")
    if not sep or not _SHA256.fullmatch(target) or not _SHA256.fullmatch(fixed):
        raise CliError(
            f"--expect {expect!r} is not TARGET:FIXED, the two lowercase SHA-256s "
            "target_sha256 and fixed_sha256 of an earlier run's --json",
            EXIT_USAGE,
        )
    return target, fixed


def _read_proposal(path: Path) -> bytes:
    """The proposal file's bytes, at most one byte past the limit (the
    validator refuses a larger one for its size). Read-only; it is the
    player's own file, never one in the install."""
    try:
        with path.open("rb") as f:
            return f.read(proposal.MAX_BYTES + 1)
    except OSError as exc:
        raise CliError(
            f"cannot read the proposal {path}: {exc.strerror or exc}", EXIT_USAGE
        ) from exc


class ProposalGiven(NamedTuple):
    """A proposal as `--apply` read it from a file (`name`, the file's name)
    or as `--proposal` gave it as text (`name` None)."""

    data: bytes
    name: str | None


def _proposal_given(apply: Path | None, text: str | None) -> ProposalGiven | None:
    """The proposal `--apply PROPOSAL` or `--proposal TEXT` gives, at most
    one byte past `proposal.MAX_BYTES` either way (the validator refuses a
    larger one for its size); None when neither is given."""
    if apply is not None and text is not None:
        raise CliError("give the proposal once: --apply PROPOSAL or --proposal TEXT", EXIT_USAGE)
    if apply is not None:
        return ProposalGiven(_read_proposal(apply), apply.name)
    if text is not None:
        return ProposalGiven(
            _proposal_text_bytes(text, "--proposal")[: proposal.MAX_BYTES + 1], None
        )
    return None


def _proposal_text_bytes(text: str, given_as: str) -> bytes:
    """A proposal given as text on the command line, as bytes. Text the
    terminal could not decode keeps its bytes (`surrogateescape`), and the
    validator refuses them as not UTF-8. A lone surrogate outside that
    range, which a Windows terminal can pass on (half of an emoji's pair),
    is no text at all: a usage error that names where it is, never a
    traceback (M25-52)."""
    try:
        return text.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError as exc:
        bad = text[exc.start]
        raise CliError(
            f"the proposal given as {given_as} holds U+{ord(bad):04X} at character "
            f"{exc.start + 1}, half of a character the terminal split; save the proposal "
            "in a file and give the file instead",
            EXIT_USAGE,
        ) from None


def _proposal_character(data: bytes) -> str | None:
    """The `character` a proposal names, if it can be read at all; the
    validator says why when it cannot."""
    if len(data) > proposal.MAX_BYTES:
        return None
    try:
        doc = tomllib.loads(data.decode("utf-8").removeprefix("﻿"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, RecursionError, ValueError):
        return None
    name = doc.get("character")
    return name if isinstance(name, str) and name else None


def _wtf_path(acct: str, folder: tuple[str, str] | None, name: str) -> str:
    """Where a WTF file of the account, or of a character folder, is."""
    if folder is None:
        return f"WTF/Account/{acct}/{name}"
    return f"WTF/Account/{acct}/{folder[0]}/{folder[1]}/{name}"


def _read_wtf(
    lay: layout.Layout,
    acct: layout.Account,
    folder: tuple[str, str] | None,
    name: str,
    budget: wtfconfig.WtfBudget,
) -> proposalwrite.FileRead:
    scope: Scope = "account" if folder is None else "character"
    spec = None if folder is None else f"{folder[0]}/{folder[1]}"
    _, found = _wtf_file(lay, name, scope, acct.folder, spec)
    if found is None:
        return proposalwrite.FileRead(path=_wtf_path(acct.folder, folder, name))
    data = _listed(snapshot.read_regular_file, lay, found.path, limit=budget.max_bytes)
    return proposalwrite.FileRead(path=found.path, data=data)


BINDINGS_IN_USE_WORDS: dict[str, str] = {
    "character": "the character uses its own key bindings",
    "account": "the character uses the account's key bindings",
}


def _bindings_in_use(record: labaddon.CharDB | None) -> Literal["account", "character"] | None:
    """Which bindings file the character uses: the one the record's binding
    set names (the client's own `Enum.BindingSet`, read from the record, so
    no number is assumed here). None when the record cannot say: the file is
    never guessed. `binds coach --apply` writes this file, and `char binds`
    reports it (M25-19)."""
    section = getattr(record, "bindings", None)
    if isinstance(section, labaddon.BindingsV5) and section.binding_sets:
        which = section.binding_set
        if which is not None and section.binding_sets.get("Character") == which:
            return "character"
        if which is not None and section.binding_sets.get("Account") == which:
            return "account"
    return None


def _bindings_choice(
    record: labaddon.CharDB,
    account_file: proposalwrite.FileRead,
    character_file: proposalwrite.FileRead,
) -> tuple[proposalwrite.FileRead, str] | None:
    """The bindings file the character uses (`_bindings_in_use`) and why;
    None when the record cannot say."""
    scope = _bindings_in_use(record)
    if scope is None:
        return None
    return (character_file if scope == "character" else account_file), BINDINGS_IN_USE_WORDS[scope]


def _apply_macro_limits(record: labaddon.CharDB) -> dict[proposalwrite.MacroScope, int]:
    """How many account macros the game holds, from the record's macro
    section (the account's slots end just before the character's first
    index); else the count the candidate numbering uses, 120 [verify]."""
    section = getattr(record, "macros", None)
    if isinstance(section, labaddon.Macros) and section.first_character_index > 1:
        return {"account": section.first_character_index - 1}
    return {"account": macroplace.ACCOUNT_MACROS}


def _say_apply_notes(notes: Sequence[str], show: bool) -> None:
    """The plan's notes: the ones about moved macros and cleared keys always,
    the rest behind --notes."""
    always = [n for n in notes if n in _APPLY_ALWAYS]
    for note in always[:-1]:
        _say_prose(_player_copy(note))
    rest = [n for n in notes if n not in always[:-1]]
    _say_notes(rest, show, always[-1] if always else (rest[0] if rest else None))


def _apply_proposal(
    command: str,
    given: ProposalGiven,
    *,
    account: str | None,
    character: str | None,
    yes: bool,
    expect: str | None,
    root: Path | None,
    flavor: str | None,
    json_out: bool,
    notes_out: bool,
) -> None:
    """`binds coach --apply` and `macros fix --apply`: validate the proposal
    (`wowlab_core.proposal`), plan its writes (`proposalwrite`), show the plan
    and ask, then write every file in one `guard` transaction."""
    expect_target, expect_fixed = _apply_expect(expect)
    data = given.data
    called = "the proposal" if given.name is None else f"the proposal {given.name}"
    proposal_sha = hashlib.sha256(data).hexdigest()
    store = snapshot.SnapshotStore()
    _, chosen, lay = _open(root, flavor)
    acct = _select_account(lay, account)
    spec = character if character is not None else _proposal_character(data)

    def report(**fields: object) -> ProposalApplyReport:
        base: dict[str, object] = {
            "flavor_folder": chosen.folder,
            "account": acct.folder,
            "character": None,
            "proposal_sha256": proposal_sha,
            "ok": False,
            "reasons": [],
            "record_file": None,
            "bindings_file": None,
            "bindings_file_because": None,
            "binds": [],
            "macros": [],
            "files": [],
            "written": False,
            "transaction": None,
            "target_sha256": None,
            "fixed_sha256": None,
            "notes": [],
        }
        base.update(fields)
        return ProposalApplyReport.model_validate(base)

    def refused(rep: ProposalApplyReport) -> None:
        if json_out:
            _emit(rep)
        else:
            _say("The proposal was refused, and nothing was planned:")
            for r in rep.reasons:
                where = "the proposal" if r.change is None else f"change {r.change + 1}"
                line = "" if r.line is None else f", line {r.line}"
                _say(f"  {where}{line} ({r.rule}): {r.detail}")
        raise CliError(
            f"{called} was refused ({_plural(len(rep.reasons), 'reason')}); nothing was written",
            EXIT_REFUSED,
        )

    if spec is None:
        verdict = proposal.validate(
            data,
            proposal.Character(name="", binding_commands=frozenset(), spells=frozenset()),
        )
        reasons = [r for r in verdict.reasons if r.rule != "character"]
        if not reasons:
            raise CliError(
                "the proposal names no character wowlab can read; give one with --character",
                EXIT_USAGE,
            )
        refused(report(reasons=reasons))
        return
    char = _select_character(acct, spec)
    folder = (char.realm_folder, char.folder)
    who = f"{char.realm_folder}/{char.folder}"
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    try:
        target, _, _ = _lab_char_file(acct, files, who)
        record = _listed(labaddon.read_char, lay, target.path)
        record_bytes = _listed(snapshot.read_regular_file, lay, target.path)
    except (CliError, labaddon.LabAddonError, luadata.LuaDataError, OSError) as exc:
        raise CliError(f"{_APPLY_NO_RECORD}: {exc}") from exc
    reads = {
        "account bindings": _read_wtf(
            lay, acct, None, "bindings-cache.wtf", wtfconfig.BINDINGS_BUDGET
        ),
        "character bindings": _read_wtf(
            lay, acct, folder, "bindings-cache.wtf", wtfconfig.BINDINGS_BUDGET
        ),
        "account": _read_wtf(lay, acct, None, "macros-cache.txt", wtfconfig.MACROS_BUDGET),
        "character": _read_wtf(lay, acct, folder, "macros-cache.txt", wtfconfig.MACROS_BUDGET),
    }
    try:
        sources = [
            macrocheck.SourceMacro(scope=scope, file=reads[scope].path, macro=m)
            for scope in ("account", "character")
            for m in wtfconfig.parse_macros(reads[scope].data or b"").macros
        ]
    except ValueError as exc:
        raise CliError(f"the macros could not be read: {exc}") from exc
    checked = proposalwrite.character(char.folder, record, sources)
    verdict = proposal.validate(data, checked)
    record_read = proposalwrite.FileRead(path=target.path, data=record_bytes)
    target_sha = proposalwrite.read_digest(data, [record_read, *reads.values()])
    if not verdict.ok:
        refused(report(character=who, reasons=list(verdict.reasons), record_file=target.path))
        return
    has_binds = any(
        isinstance(c, proposal.BindChange | proposal.UnbindChange) for c in verdict.changes
    )
    chosen_file = _bindings_choice(record, reads["account bindings"], reads["character bindings"])
    if has_binds and chosen_file is None:
        raise CliError(_APPLY_NO_BINDING_SET, EXIT_REFUSED)
    bindings_file, because = chosen_file if chosen_file is not None else (None, None)
    try:
        planned = proposalwrite.plan(
            verdict.changes,
            bindings=bindings_file if has_binds else None,
            macros={"account": reads["account"], "character": reads["character"]},
            limits=_apply_macro_limits(record),
        )
    except (proposalwrite.PlanError, ValueError) as exc:
        raise CliError(f"the proposal cannot be written: {exc}", EXIT_REFUSED) from exc
    fixed_sha = proposalwrite.write_digest(planned.files) if planned.files else None
    notes: list[str] = []
    if planned.binds:
        notes.append(_APPLY_BINDS_KEPT)
        if any(b.after == wtfedit.UNBOUND for b in planned.binds):
            notes.append(_APPLY_UNBIND)
    if planned.macros:
        notes.append(_APPLY_MACROS_KEPT)
    if any(m.op == "macro add" for m in planned.macros):
        notes.append(_APPLY_ADDED)
    if planned.renumbered:
        notes.append(_APPLY_RENUMBERED)
    if planned.files:
        notes.append(_APPLY_UNDO)

    def done(*, written: bool = False, transaction: str | None = None) -> ProposalApplyReport:
        return report(
            character=who,
            ok=True,
            record_file=target.path,
            bindings_file=bindings_file.path if has_binds and bindings_file else None,
            bindings_file_because=because if has_binds else None,
            binds=planned.binds,
            macros=planned.macros,
            files=[f.shown() for f in planned.files],
            written=written,
            transaction=transaction,
            target_sha256=target_sha,
            fixed_sha256=fixed_sha,
            notes=notes,
        )

    if expect_target is not None and expect_target != target_sha:
        raise CliError(
            "the proposal or a file it was checked against changed after the plan was made "
            f"(SHA-256 {target_sha}, not the expected {expect_target}), so nothing was "
            "written; run the command again to see the new plan",
            EXIT_REFUSED,
        )
    if expect_fixed is not None and expect_fixed != fixed_sha:
        if json_out:
            _emit(done())
        now = "changes nothing" if fixed_sha is None else f"would write SHA-256 {fixed_sha}"
        raise CliError(
            f"the plan {now}, not the expected {expect_fixed}, so nothing was written; run "
            "the command again to see the new plan",
            EXIT_REFUSED,
        )
    if not planned.files:
        if json_out:
            _emit(done())
            return
        _say(f"Nothing to change for {who}: the files already say what the proposal asks for.")
        return
    if not yes:
        _print_apply(_say if not json_out else _say_err, done())
        if not json_out:
            _say_apply_notes(notes, notes_out)
    try:
        _confirm(f"Write {_plural(len(planned.files), 'file')}?", yes)
    except typer.Exit:
        if json_out:
            _emit(done())
        raise
    # The journal names the form the proposal came in (`undo` shows it).
    form = "--apply" if given.name is not None else "--proposal"
    with guard.transaction(chosen, label=f"{command} {form} {who}", store=store.path) as tx:
        for fw in planned.files:
            tx.write(fw.path, fw.data)
        # Under the write gate's locks: raising here rolls every write back.
        # Each file must still be the one the proposal was checked against.
        for item, fw in zip(tx.plan, planned.files, strict=True):
            if item.path != fw.path or item.before != fw.before_sha256:
                raise CliError(
                    f"{fw.path} changed after the proposal was checked (its SHA-256 is "
                    f"{item.before}, not {fw.before_sha256}), so it was rolled back and "
                    "nothing was written; run the command again",
                    EXIT_REFUSED,
                )
    record_id = guard.history(store=store.path)[-1].id
    rep = done(written=True, transaction=record_id)
    if json_out:
        _emit(rep)
        return
    if yes:
        _print_apply(_say, rep)
    _say(f"Wrote {_plural(len(rep.files), 'file')} for {who}. {_player_copy(_APPLY_UNDO)}")
    if yes:
        _say_apply_notes([n for n in notes if n != _APPLY_UNDO], notes_out)


def _print_apply(show: Callable[[str], None], rep: ProposalApplyReport) -> None:
    show(f"Proposal for {rep.character}, checked against its lab-addon record and macros:")
    if rep.binds:
        show(f"Key bindings in {rep.bindings_file} ({rep.bindings_file_because}):")
        for b in rep.binds:
            was = ", ".join(b.before) if b.before else "no line in this file"
            show(f"  {b.key}: {was} -> {b.after}")
    if rep.macros:
        show("Macros:")
    for m in rep.macros:
        verb = {"macro set": "change", "macro add": "add", "macro remove": "remove"}[m.op]
        show(f'  {verb} {m.scope} macro {m.id} "{m.name}" in {m.file}')
        for label, body in (("before", m.before), ("after", m.after)):
            if body is None:
                continue
            show(f"    {label}:")
            for line in body:
                show(f"      {line}")
    for f in rep.files:
        extra = "; its last line is given a line break" if f.added_break else ""
        show(f"  replace  {f.path}  ({_bytes(f.size)}{extra})")
