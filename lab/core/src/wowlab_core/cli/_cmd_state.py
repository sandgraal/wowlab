"""`wowlab state import` and `state plan` (M25-37): one character's settings
as a desired-state file, and where the game's files now differ from it.

`state import` reads the character's settings files (read only, L1) and
writes one TOML file under wowlab's data folder, or at `--out`, never inside
an install. `state plan` reads the files back and compares. Nothing here
changes the game folder; applying a file is a later ticket.

Which of the two key bindings files the character uses is read from its
lab-addon record (`_bindings_in_use`, as `binds coach --apply` and `char
binds` read it), never guessed: without a record, both are compared and the
plan says it cannot tell.
"""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

import typer

from wowlab_core import (
    desiredstate,
    install,
    layout,
    snapshot,
    wtfconfig,
)
from wowlab_core.cli._changes import _NO_CVAR_LINE
from wowlab_core.cli._cmd_addons import _other_copies
from wowlab_core.cli._cmd_binds import _bindings_in_use, _coach_record
from wowlab_core.cli._common import (
    EXIT_ERROR,
    EXIT_USAGE,
    AccountOpt,
    CharacterOpt,
    CliError,
    FlavorOpt,
    JsonOpt,
    NotesOpt,
    RootOpt,
    _discover,
    _emit,
    _given_flavor,
    _handled,
    _listed,
    _open,
    _Out,
    _plural,
    _say,
    _say_notes,
    _select_account,
    _select_character,
    _select_flavor,
    _wtf_file,
    state_app,
)
from wowlab_core.errors import WowlabError

# What each section is read from, and how a player names it.
_DESIRED_SOURCES: dict[desiredstate.Section, tuple[str, str]] = {
    "cvars": ("global", "Config.wtf"),
    "account_bindings": ("account", "bindings-cache.wtf"),
    "character_bindings": ("character", "bindings-cache.wtf"),
    "addons": ("character", "AddOns.txt"),
    "account_macros": ("account", "macros-cache.txt"),
    "character_macros": ("character", "macros-cache.txt"),
}
_DESIRED_WORDS: dict[desiredstate.Section, str] = {
    "cvars": "CVar",
    "account_bindings": "account key",
    "character_bindings": "character key",
    "addons": "addon",
    "account_macros": "account macro",
    "character_macros": "character macro",
}
_DESIRED_READERS: dict[str, Any] = {
    "Config.wtf": wtfconfig.read_config,
    "bindings-cache.wtf": wtfconfig.read_bindings,
    "AddOns.txt": wtfconfig.read_addons,
    "macros-cache.txt": wtfconfig.read_macros,
}
_DESIRED_MACROS = ("account_macros", "character_macros")
_DESIRED_BINDINGS = ("account_bindings", "character_bindings")

_DESIRED_NOTES = [
    "The game writes these files when it exits, and a running game writes over them, so this "
    "is what the game last saved, not what it is doing now.",
    "The CVars kept are the ones this computer's Config.wtf holds for every character of this "
    "flavor; the account's and this character's own CVars (config-cache.wtf) are not kept yet.",
    "The file keeps both the account's and the character's key bindings; which set the "
    "character uses comes from its lab-addon record.",
    "The server can replace key bindings (with binding sync on) and macros at login.",
    "The file manages what it lists: a setting it does not name is not compared.",
]
_DESIRED_NO_RECORD = "wowlab has no lab-addon record saying which key bindings this character uses"
_DESIRED_NO_LINE = "no line (the game's default)"
_DESIRED_OTHER_COPY = (
    "{path} is another AddOns.txt for a character of this first name in this account; "
    "this file keeps only {who}'s."
)


class StateSectionCount(_Out):
    section: desiredstate.Section
    count: int


class StateImportReport(_Out):
    """`wowlab state import --json`: the desired-state file written."""

    file: str  # the file's full path
    flavor_folder: str
    product: str  # the flavor's product code, as discovered
    account: str
    character: str  # "<realm folder>/<character folder>"
    counts: list[StateSectionCount]  # what the file lists, per section, in file order
    # Settings left out, each with why (a value that is not UTF-8 text, a
    # macro with no END line).
    skipped: list[desiredstate.Skipped]
    replaced: bool  # a file was there and --replace wrote over it
    notes: list[str]


class StateUnread(_Out):
    """A game file, or one setting in it, that was not compared."""

    section: desiredstate.Section
    file: str  # relative to the flavor folder
    name: str | None  # the setting; None: the whole file could not be read
    reason: str


class StateFilePlan(_Out):
    """One desired-state file and how the install differs from it."""

    file: str  # the file's full path
    flavor_folder: str | None  # None: the file could not be read
    product: str | None  # as the file records it
    account: str | None
    character: str | None
    # Why this file was not compared (it could not be read, or names a
    # flavor, account or character this install does not have); None when it was.
    error: str | None
    # The key bindings set the character uses, from its lab-addon record;
    # None when there is no record that says.
    bindings_in_use: Literal["account", "character"] | None
    drift: list[desiredstate.DriftItem]  # each setting the file lists that the game does not have
    # Per section, the settings the game has that the file does not list.
    unlisted: list[StateSectionCount]
    # Game files, and settings in them, that were not compared: never drift.
    unread: list[StateUnread]
    notes: list[str]  # caveats for this file alone


class StatePlanReport(_Out):
    """`wowlab state plan --json`: every desired-state file planned, and
    where the game's files differ from each. Exit 1 when a file was not
    compared (its `error` says why); the report is printed all the same."""

    folder: str  # wowlab's folder of desired-state files
    files: list[StateFilePlan]
    more: bool  # more files than wowlab reads at once were found; the rest are not shown
    notes: list[str]


def _state_counts(
    counts: dict[desiredstate.Section, int],
) -> list[StateSectionCount]:
    return [
        StateSectionCount(section=s, count=counts[s]) for s in desiredstate.SECTIONS if s in counts
    ]


def _state_read(
    lay: layout.Layout, account: str, character: str
) -> tuple[dict[desiredstate.Section, Any], dict[desiredstate.Section, str], list[StateUnread]]:
    """Each section's parsed file (None when the game has none), the file
    each was read from, and the files that could not be read."""
    docs: dict[desiredstate.Section, Any] = {}
    paths: dict[desiredstate.Section, str] = {}
    unread: list[StateUnread] = []
    for section, (scope, name) in _DESIRED_SOURCES.items():
        _, found = _wtf_file(lay, name, scope, account, character)  # type: ignore[arg-type]
        if found is None:
            docs[section] = None
            continue
        paths[section] = found.path
        try:
            docs[section] = _listed(_DESIRED_READERS[name], lay, found.path)
        except (OSError, ValueError, WowlabError) as exc:
            unread.append(StateUnread(section=section, file=found.path, name=None, reason=str(exc)))
    return docs, paths, unread


def _state_capture(
    flavor: str,
    account: str,
    character: str,
    docs: dict[desiredstate.Section, Any],
    product: str | None = None,
    imported_at: str | None = None,
) -> desiredstate.Capture:
    return desiredstate.capture(
        flavor=flavor,
        account=account,
        character=character,
        config=docs.get("cvars"),
        account_bindings=docs.get("account_bindings"),
        character_bindings=docs.get("character_bindings"),
        addons=docs.get("addons"),
        account_macros=docs.get("account_macros"),
        character_macros=docs.get("character_macros"),
        product=product,
        imported_at=imported_at,
    )


def _state_twins(acct: layout.Account, char: layout.Character, who: str) -> list[str]:
    return [_DESIRED_OTHER_COPY.format(path=p, who=who) for p in _other_copies(acct, char)]


def _state_settings(n: int) -> str:
    return f"{n} setting differs" if n == 1 else f"{n} settings differ"


# ─── state import ────────────────────────────────────────────────────────────


@state_app.command("import", short_help="Keep a character's settings as a desired-state file.")
@_handled
def state_import(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    out: Annotated[
        Path | None,
        typer.Option(
            "--out",
            metavar="<path>",
            help="Write the file here instead of wowlab's data folder (never inside a game "
            "folder).",
        ),
    ] = None,
    replace: Annotated[
        bool, typer.Option("--replace", help="Write over a desired-state file already there.")
    ] = False,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """Keep one character's settings as a desired-state file: the CVars this
    computer's Config.wtf holds for every character of this flavor, the
    account's and the character's key bindings and macros, and the addons
    this character folder's AddOns.txt turns on. The file is TOML, in
    wowlab's data folder unless --out names another place; edit it, then
    `wowlab state plan` lists where the game's files differ. Nothing in the
    game folder changes.

    \f
    JSON: StateImportReport."""
    if character is None:
        raise CliError("name the character with --character", EXIT_USAGE)
    _, chosen, lay = _open(root, flavor)
    acct = _select_account(lay, account)
    char = _select_character(acct, character)
    who = f"{char.realm_folder}/{char.folder}"
    docs, _, unread = _state_read(lay, acct.folder, who)
    if unread:
        first = unread[0]
        raise CliError(
            f"{first.file} could not be read ({first.reason}); nothing was written",
            EXIT_ERROR,
        )
    when = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    taken = _state_capture(chosen.folder, acct.folder, who, docs, chosen.product or None, when)
    path = (
        out
        if out is not None
        else desiredstate.default_path(chosen.folder, acct.folder, char.realm_folder, char.folder)
    )
    there = path.exists()
    desiredstate.write(taken.state, path, replace=replace)
    report = StateImportReport(
        file=str(path),
        flavor_folder=chosen.folder,
        product=chosen.product,
        account=acct.folder,
        character=who,
        counts=_state_counts({s: taken.state.count(s) for s in desiredstate.SECTIONS}),
        skipped=taken.skipped,
        replaced=there,
        notes=[*_DESIRED_NOTES, *_state_twins(acct, char, who)],
    )
    if json_out:
        _emit(report)
        return
    _say(f"Kept the settings of {who} as {path}:")
    for c in report.counts:
        _say(f"  {_plural(c.count, _DESIRED_WORDS[c.section])}")
    for s in taken.skipped:
        _say(f"  left out {_DESIRED_WORDS[s.section]} {s.name}: {s.reason}")
    _say("`wowlab state plan` lists where the game's files differ from it.")
    _say_notes(report.notes, notes, caveat=_DESIRED_NOTES[0])


# ─── state plan ──────────────────────────────────────────────────────────────


def _state_flavor_gone(inst: install.Install, want: desiredstate.DesiredState) -> str | None:
    """Why the file's flavor folder cannot be compared, or None when the
    game folder has it. Never remapped: the player picks."""
    if any(f.folder == want.flavor for f in inst.flavors):
        return None
    folders = ", ".join(f.folder for f in inst.flavors) or "none"
    why = (
        f"this file was imported from the flavor folder '{want.flavor}', which this game "
        "folder no longer has (a beta folder is renamed at launch); run wowlab state import "
        f"again, or change flavor = in the file to one of: {folders}"
    )
    same = [f.folder for f in inst.flavors if want.product and f.product == want.product]
    if same:
        why += f" ({', '.join(same)} has the same product, {want.product})"
    return why


def _state_in_use(
    lay: layout.Layout, account: str, character: str
) -> Literal["account", "character"] | None:
    try:
        acct = _select_account(lay, account)
        _, _, record, _ = _coach_record(lay, acct, character)
    except (CliError, OSError, ValueError, WowlabError):
        return None
    return _bindings_in_use(record)


def _state_plan_one(
    path: Path,
    inst: install.Install | None,
    flavor_name: str | None,
    spec: str | None,
    named: bool,
) -> StateFilePlan | None:
    """One file's plan; None when `--flavor` or `--character` leave it out
    of the folder's files. A file named with `--file` is never left out: one
    the filters do not match is reported as not compared."""

    def failed(why: str, want: desiredstate.DesiredState | None = None) -> StateFilePlan:
        return StateFilePlan(
            file=str(path),
            flavor_folder=want.flavor if want else None,
            product=want.product if want else None,
            account=want.account if want else None,
            character=want.character if want else None,
            error=why,
            bindings_in_use=None,
            drift=[],
            unlisted=[],
            unread=[],
            notes=[],
        )

    try:
        want = desiredstate.read_file(path)
    except desiredstate.StateFileError as exc:
        return failed(str(exc)) if named or not (flavor_name or spec) else None
    mismatch = []
    if flavor_name is not None and want.flavor != flavor_name:
        mismatch.append(f"--flavor {flavor_name}")
    if spec is not None and spec not in (want.character, want.character.rpartition("/")[2]):
        mismatch.append(f"--character {spec}")
    if mismatch:
        if not named:
            return None
        return failed(
            f"this file is for {want.character} ({want.flavor}), not {' and '.join(mismatch)}",
            want,
        )
    if inst is None:
        return failed("no game folder was found", want)
    gone = _state_flavor_gone(inst, want)
    if gone is not None:
        return failed(gone, want)
    try:
        chosen = _select_flavor(inst, want.flavor)
        lay = layout.Layout.for_flavor(chosen, inst.root)
        docs, paths, unread = _state_read(lay, want.account, want.character)
        acct = _select_account(lay, want.account)
        char = _select_character(acct, want.character)
    except (CliError, OSError, ValueError, WowlabError) as exc:
        return failed(str(exc), want)
    have = _state_capture(want.flavor, want.account, want.character, docs).state
    found = desiredstate.drift(want, have, skip=[u.section for u in unread])
    unread += [
        StateUnread(section=w.section, file=paths.get(w.section, ""), name=w.name, reason=w.reason)
        for w in found.withheld
    ]
    in_use = _state_in_use(lay, want.account, want.character)
    drift = [
        d.model_copy(update={"in_use": d.section == f"{in_use}_bindings"})
        if in_use is not None and d.section in _DESIRED_BINDINGS
        else d
        for d in found.items
    ]
    own = _state_twins(acct, char, want.character)
    if in_use is None:
        own.insert(0, _DESIRED_NO_RECORD)
    return StateFilePlan(
        file=str(path),
        flavor_folder=want.flavor,
        product=want.product,
        account=want.account,
        character=want.character,
        error=None,
        bindings_in_use=in_use,
        drift=drift,
        unlisted=_state_counts(found.unlisted),
        unread=unread,
        notes=own,
    )


def _state_value(value: str | None, section: desiredstate.Section) -> str:
    if value is not None:
        return f'"{value}"'
    return _NO_CVAR_LINE if section == "cvars" else _DESIRED_NO_LINE


def _state_what(d: desiredstate.DriftItem) -> str:
    word = _DESIRED_WORDS[d.section]
    if d.section in _DESIRED_MACROS:
        what = f'{word} "{d.label or d.name}" ({d.name})'
    else:
        what = f"{word} {d.name}"
    return what + (" (not in use)" if d.in_use is False else "")


def _say_state_plan(plan: StateFilePlan) -> None:
    _say(plan.file)
    if plan.error is not None:
        _say(f"  not compared: {plan.error}")
        return
    who = f"{plan.character} ({plan.flavor_folder})"
    if not plan.drift:
        _say(f"  {who}: the game's files match this file")
    else:
        _say(f"  {who}: {_state_settings(len(plan.drift))} from this file")
    for d in plan.drift:
        what = _state_what(d)
        if d.field is None and d.section in _DESIRED_MACROS:
            _say(f"    {what}: the game has no macro of this id")
        elif d.field is not None:
            _say(
                f"    {what}, {d.field}: file {_state_value(d.want, d.section)}, "
                f"game {_state_value(d.have, d.section)}"
            )
        else:
            _say(
                f"    {what}: file {_state_value(d.want, d.section)}, "
                f"game {_state_value(d.have, d.section)}"
            )
    for u in plan.unread:
        if u.name is None:
            _say(f"  {u.file} could not be read, so its settings were not compared: {u.reason}")
        else:
            _say(f"  {_DESIRED_WORDS[u.section]} {u.name} was not compared: {u.reason}")
    extra = [c for c in plan.unlisted if c.count]
    if extra:
        parts = ", ".join(_plural(c.count, _DESIRED_WORDS[c.section]) for c in extra)
        _say(f"  not in the file, so not compared: {parts}")
    for note in plan.notes:
        _say(f"  {note}")


@state_app.command("plan", short_help="Where the game's files differ from your desired state.")
@_handled
def state_plan(
    file: Annotated[
        Path | None,
        typer.Option(
            "--file",
            metavar="<path>",
            help="Plan this desired-state file. Default: every one in wowlab's data folder.",
        ),
    ] = None,
    character: Annotated[
        str | None,
        typer.Option(
            "--character",
            help="Only the files of this character, as <Character> or <Realm folder>/<Character>.",
        ),
    ] = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """List where the game's settings files differ from each desired-state
    file: a CVar, key binding, macro or addon state the file names that the
    game does not have as named. Reads only; nothing is changed. Exits 1
    when a file could not be compared.

    \f
    JSON: StatePlanReport."""
    folder = desiredstate.default_dir()
    if file is not None:
        paths, more = [file], False
    else:
        try:
            paths, more = desiredstate.list_files(folder)
        except snapshot.UnsafeReadError as exc:
            raise CliError(str(exc)) from None
    inst: install.Install | None = None
    if paths:
        try:
            inst, _ = _discover(root)
        except WowlabError:
            if root is not None:
                raise
    flavor_name = _given_flavor(flavor)
    planned = [
        p
        for p in (
            _state_plan_one(path, inst, flavor_name, character, file is not None) for path in paths
        )
        if p is not None
    ]
    report = StatePlanReport(folder=str(folder), files=planned, more=more, notes=_DESIRED_NOTES)
    failed = [p for p in planned if p.error is not None]
    if json_out:
        _emit(report)
    elif not planned:
        _say(
            f"No desired-state file in {folder}. `wowlab state import --character <name>` keeps "
            "a character's settings as one."
        )
        return
    else:
        for plan in planned:
            _say_state_plan(plan)
        if more:
            _say(f"Only the first {len(planned)} files were read.")
        _say_notes(report.notes, notes, caveat=_DESIRED_NOTES[0])
    if failed:
        raise CliError(
            f"{_plural(len(failed), 'desired-state file')} could not be compared", EXIT_ERROR
        )
