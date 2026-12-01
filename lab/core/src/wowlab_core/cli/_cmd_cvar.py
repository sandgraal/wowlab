"""`wowlab cvar list` and `cvar get`, and the scope option and notes that
`binds` and `macros` share (M16-111)."""

import hashlib
from collections.abc import Callable, Sequence
from typing import Annotated

import typer

from wowlab_core import (
    guard,
    install,
    layout,
    snapshot,
    wtfconfig,
    wtfedit,
)
from wowlab_core.cli._cmd_sv import _SHA256
from wowlab_core.cli._common import (
    EXIT_ERROR,
    EXIT_REFUSED,
    EXIT_USAGE,
    AccountOpt,
    CharacterOpt,
    CliError,
    FlavorOpt,
    JsonOpt,
    RootOpt,
    Scope,
    YesOpt,
    _bytes,
    _confirm,
    _emit,
    _handled,
    _listed,
    _open,
    _Out,
    _player_copy,
    _say,
    _say_err,
    _Target,
    _wtf_file,
    cvar_app,
)

# ─── cvar, binds, macros ─────────────────────────────────────────────────────


ScopeOpt = Annotated[
    Scope,
    typer.Option(
        "--scope",
        help="global: WTF/Config.wtf (machine-wide); account or character: that "
        "folder's config-cache.wtf.",
    ),
]

_WHAT_THE_FILE_SAYS = (
    "(what this file said at the client's last write; the value in effect may come from "
    "another scope, the client's default, or the server at login; a running client rewrites "
    "this file, so an edit made while it runs is lost)"
)
_ACCOUNT_BINDINGS = (
    "(account bindings; a character with character-specific key bindings on uses its own "
    "file instead [verify]. The server can replace this file at login when binding sync is "
    "on; see wowlab doctor)"
)
_NO_CHARACTER_BINDINGS = (
    "(a character has its own bindings-cache.wtf only when character-specific key bindings "
    "are on [verify]; without one it uses the account bindings)"
)
_MACRO_SYNC = "(the server can replace this file at login when macro sync is on; see wowlab doctor)"


class CVarItem(_Out):
    name: str
    value: str
    line: int  # 1-based


class CVarListReport(_Out):
    """`wowlab cvar list --json`."""

    file: str | None  # relative to the flavor folder; None when there is no such file
    scope: Scope
    account: str | None
    character: str | None
    cvars: list[CVarItem]  # every SET line, in file order, duplicates included
    duplicates: list[str]  # names set more than once (the last line is the file's value)
    unknown_lines: list[int]  # lines that are not SET lines, not shown
    notes: list[str]  # the caveats the text output prints


class CVarGetReport(_Out):
    """`wowlab cvar get --json`."""

    file: str | None
    scope: Scope
    account: str | None
    character: str | None
    name: str
    value: str | None  # None: not set in this file
    line: int | None
    times_set: int
    unknown_lines: int
    notes: list[str]  # the caveats the text output prints


def _read_config(
    lay: layout.Layout, scope: Scope, account: str | None, character: str | None
) -> tuple[_Target, str | None, wtfconfig.ConfigDocument | None]:
    name = "Config.wtf" if scope == "global" else "config-cache.wtf"
    target, found = _wtf_file(lay, name, scope, account, character)
    if found is None:
        return target, None, None
    return (
        target,
        found.path,
        _listed(wtfconfig.read_config, lay, found.path),
    )


def _no_file(what: str, target: _Target) -> str:
    who = {
        "global": "",
        "account": f" for account {target.account}",
        "character": f" for {target.character}",
    }[target.scope]
    return f"No {what}{who}."


@cvar_app.command("list", short_help="Every CVar set in one config file.")
@_handled
def cvar_list(
    scope: ScopeOpt = "global",
    account: AccountOpt = None,
    character: CharacterOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Every SET line of one config file.

    \f
    JSON: CVarListReport."""
    _, _, lay = _open(root, flavor)
    target, rel, doc = _read_config(lay, scope, account, character)
    cvars = (
        [CVarItem(name=c.name, value=c.value, line=c.index + 1) for c in doc.cvars] if doc else []
    )
    report = CVarListReport(
        file=rel,
        scope=target.scope,
        account=target.account,
        character=target.character,
        cvars=cvars,
        duplicates=[d.entries[0].name for d in doc.duplicates()] if doc else [],
        unknown_lines=[i + 1 for i, _ in doc.unknown_lines()] if doc else [],
        notes=[_WHAT_THE_FILE_SAYS],
    )
    if json_out:
        _emit(report)
        return
    if doc is None:
        _say(_no_file("config file", target))
        return
    _say(f"{rel}:")
    for c in cvars:
        _say(f'  {c.name} = "{c.value}"')
    for d in report.duplicates:
        _say(f"  {d} is set more than once; the last line is this file's value")
    if report.unknown_lines:
        _say(f"  {len(report.unknown_lines)} other line(s) are not SET lines and are not shown")
    _say(_WHAT_THE_FILE_SAYS)


@cvar_app.command("get", short_help="One CVar's value in one config file.")
@_handled
def cvar_get(
    name: Annotated[str, typer.Argument(help="CVar name; compared without case.")],
    scope: ScopeOpt = "global",
    account: AccountOpt = None,
    character: CharacterOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """One CVar's value in one config file.

    \f
    JSON: CVarGetReport."""
    _, _, lay = _open(root, flavor)
    target, rel, doc = _read_config(lay, scope, account, character)
    found = doc.get(name) if doc else None
    times = (
        sum(1 for c in doc.cvars if wtfconfig.fold_name(c.name) == wtfconfig.fold_name(name))
        if doc
        else 0
    )
    report = CVarGetReport(
        file=rel,
        scope=target.scope,
        account=target.account,
        character=target.character,
        name=found.name if found else name,
        value=found.value if found else None,
        line=found.index + 1 if found else None,
        times_set=times,
        unknown_lines=len(doc.unknown_lines()) if doc else 0,
        notes=[_WHAT_THE_FILE_SAYS],
    )
    if json_out:
        _emit(report)
        return
    if doc is None:
        _say(_no_file("config file", target))
        return
    if found is None:
        _say(
            f"{name} is not set in {rel} (the client default applies, unless another scope sets it)"
        )
    else:
        more = f"; set {times} times, this is the last" if times > 1 else ""
        _say(f'{found.name} = "{found.value}"  ({rel}, line {found.index + 1}{more})')
    if report.unknown_lines:
        _say(f"{report.unknown_lines} line(s) of the file are not SET lines; kept, not interpreted")
    _say(_WHAT_THE_FILE_SAYS)


# ─── one-file edits through the write gate (M25-41) ──────────────────────────
#
# `cvar set` and `addons disable|enable` each change one WTF file: they read
# it, build the new bytes (`wtfedit`, lossless), show the plan, ask, and
# write through one `guard` transaction. `--expect TARGET:EDITED` pins the
# plan, as `macros fix --expect` does: the file's SHA-256 as read and the
# SHA-256 of the bytes the edit writes.


def _edit_expect(expect: str | None) -> tuple[str | None, str | None]:
    """`--expect TARGET:EDITED`, split into its two SHA-256s."""
    if expect is None:
        return None, None
    target, sep, edited = expect.partition(":")
    if not sep or not _SHA256.fullmatch(target) or not _SHA256.fullmatch(edited):
        raise CliError(
            f"--expect {expect!r} is not TARGET:EDITED, the two lowercase SHA-256s "
            "target_sha256 and edited_sha256 of an earlier run's --json",
            EXIT_USAGE,
        )
    return target, edited


EditExpectOpt = Annotated[
    str | None,
    typer.Option(
        "--expect",
        metavar="TARGET:EDITED",
        help="Write only if the file still has the SHA-256 TARGET and the change would write "
        "bytes with the SHA-256 EDITED (target_sha256 and edited_sha256 in an earlier run's "
        "--json): else refused, exit 3, nothing written. For a plan shown by one run and "
        "confirmed by another.",
    ),
]


def _check_edit_pins(
    path: str,
    before: str,
    after: str | None,
    expect_target: str | None,
    expect_edited: str | None,
) -> None:
    """Refuse (exit 3) a run whose file or edit is not the pinned plan's."""
    if expect_target is not None and expect_target != before:
        raise CliError(
            f"{path} has SHA-256 {before}, not the expected {expect_target}: it changed after "
            "the plan was made, so nothing was written; run the command again to see the new "
            "plan",
            EXIT_REFUSED,
        )
    if expect_edited is not None and expect_edited != after:
        now = "has nothing to change" if after is None else f"would write SHA-256 {after}"
        raise CliError(
            f"the change to {path} {now}, not the expected {expect_edited}, so nothing was "
            "written; run the command again to see the new plan",
            EXIT_REFUSED,
        )


def _write_edit(
    chosen: install.Flavor,
    store: snapshot.SnapshotStore,
    path: str,
    data: bytes,
    *,
    label: str,
    before: str,
    expect_target: str | None,
    expect_edited: str | None,
) -> str:
    """Write `data` over `path` in one guard transaction, rolled back when the
    file is not the one read (or pinned); the journal record's id."""
    with guard.transaction(chosen, label=label, store=store.path) as tx:
        tx.write(path, data)
        # Under the write gate's locks: raising here rolls the write back.
        item = tx.plan[0]
        if expect_target is not None and item.before != expect_target:
            raise CliError(
                f"{path} changed after the plan was made (its SHA-256 is {item.before}, not "
                f"the expected {expect_target}), so the change was rolled back; run the "
                "command again to see the new plan",
                EXIT_REFUSED,
            )
        if expect_edited is not None and item.after != expect_edited:
            raise CliError(
                f"the change to {path} would write SHA-256 {item.after}, not the expected "
                f"{expect_edited}, so it was rolled back; run the command again to see the "
                "new plan",
                EXIT_REFUSED,
            )
        if [i.before for i in tx.plan] != [before]:
            raise CliError(
                f"{path} changed after it was read, so the change was rolled back; run the "
                "command again",
                EXIT_ERROR,
            )
    return guard.history(store=store.path)[-1].id


def _print_changes(show: Callable[[str], None], changes: Sequence[wtfedit.LineChange]) -> None:
    for change in changes:
        if change.before is None:
            show(f"  line {change.line}, added:  {change.after}")
        else:
            show(f"  line {change.line}:  {change.before}  ->  {change.after}")


# ─── cvar set (M25-41) ───────────────────────────────────────────────────────

# What each value of the one CVar `cvar set` writes means, in the game's words.
_OUT_OF_DATE_MEANING = {
    "0": 'out-of-date addons should load (the AddOns list\'s "Load out of date AddOns" box ticked)',
    "1": "out-of-date addons should be skipped (the box not ticked, the retail game's default)",
}
# The only evidence from this game's own files is `SET lastAddonVersion
# "16001"` in the captured Config.wtf (fixtures/macos-70888/forever/WTF/
# Config.wtf, line 125); no capture sets `checkAddonVersion`. Its name, its
# default and that it is machine-wide are the retail client's, unconfirmed
# here (M25-41 domain review).
_CVAR_SET_UNCONFIRMED = (
    "The setting's name, its default and that it covers every character come from the "
    "retail game; that this game reads it from Config.wtf, and keeps it after a patch rather "
    "than unticking it again, is not yet confirmed. The game rewrites Config.wtf when it "
    "exits, so wowlab changes it only while the game is closed. `wowlab undo` puts the old "
    "file back."
)


class CVarSetReport(_Out):
    """`wowlab cvar set --json`: the change to Config.wtf, and whether it wrote."""

    flavor_folder: str
    file: str  # relative to the flavor folder
    name: str  # as the file spells it (the usual spelling when the line is added)
    value: str
    meaning: str
    previous: list[str]  # the values the file's SET lines had for it; [] when unset
    changes: list[wtfedit.LineChange]
    added_break: bool  # the file's last line had no line break and gets one
    written: bool
    transaction: str | None  # the journal record of the write (`wowlab undo` reverses it)
    # The file's SHA-256 as read, and of the bytes the change writes (None
    # when there is nothing to change); `--expect` compares a later run's.
    target_sha256: str
    edited_sha256: str | None
    notes: list[str]


@cvar_app.command("set", short_help='The game\'s "Load out of date AddOns" box (asks first).')
@_handled
def cvar_set(
    name: Annotated[
        str,
        typer.Argument(help="The CVar: only checkAddonVersion for now (compared without case)."),
    ],
    value: Annotated[
        str,
        typer.Argument(
            help='0: out-of-date addons load ("Load out of date AddOns" ticked); 1: they are '
            "skipped, the game's default."
        ),
    ],
    expect: EditExpectOpt = None,
    yes: YesOpt = False,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Set one CVar in WTF/Config.wtf: for now only checkAddonVersion, the
    game's "Load out of date AddOns" box (0 ticked, 1 not). The line that
    sets it gets the new value, or one line is added; nothing else in the
    file changes.

    Shows the plan and asks first, then writes through the write gate: the
    game must be closed, a snapshot is taken first, and `wowlab undo` puts
    the old file back. That this game reads the box from this setting is not
    yet confirmed.

    \f
    JSON: CVarSetReport."""
    expect_target, expect_edited = _edit_expect(expect)
    try:
        wtfedit.set_cvar(wtfconfig.parse_config(b""), name, value)
    except wtfedit.EditError as exc:
        raise CliError(str(exc), EXIT_USAGE) from exc
    store = snapshot.SnapshotStore()
    _, chosen, lay = _open(root, flavor)
    _, rel, doc = _read_config(lay, "global", None, None)
    if rel is None or doc is None:
        raise CliError(
            "there is no WTF/Config.wtf: the game writes it when it exits, so start the game "
            "once, close it, and run this again; nothing was written",
            EXIT_REFUSED if expect is not None else EXIT_ERROR,
        )
    before = hashlib.sha256(doc.to_bytes()).hexdigest()
    try:
        edit = wtfedit.set_cvar(doc, name, value)
    except wtfedit.EditError as exc:
        raise CliError(f"{rel}: {exc}; nothing was written", EXIT_USAGE) from exc
    after = hashlib.sha256(edit.data).hexdigest() if edit.changed else None
    meaning = _OUT_OF_DATE_MEANING[edit.value]

    def report(*, written: bool = False, transaction: str | None = None) -> CVarSetReport:
        return CVarSetReport(
            flavor_folder=chosen.folder,
            file=rel,
            name=edit.name,
            value=edit.value,
            meaning=meaning,
            previous=edit.previous,
            changes=edit.changes,
            added_break=edit.added_break,
            written=written,
            transaction=transaction,
            target_sha256=before,
            edited_sha256=after,
            notes=[_CVAR_SET_UNCONFIRMED],
        )

    try:
        _check_edit_pins(rel, before, after, expect_target, expect_edited)
    except CliError:
        if json_out:
            _emit(report())
        raise
    if not edit.changed:
        if json_out:
            _emit(report())
            return
        _say(f'{edit.name} is already "{edit.value}" in {rel}: {meaning}. Nothing to change.')
        return
    show = _say if not json_out else _say_err
    if not yes:
        show(f'Set {edit.name} to "{edit.value}" in {rel}: {meaning}.')
        _print_changes(show, edit.changes)
        show(f"  replace  {rel}  ({_bytes(len(edit.data))})")
        show(_player_copy(_CVAR_SET_UNCONFIRMED))
    try:
        _confirm("Write the change?", yes)
    except typer.Exit:
        if json_out:
            _emit(report())
        raise
    record = _write_edit(
        chosen,
        store,
        rel,
        edit.data,
        label=f"cvar set {edit.name} {edit.value}",
        before=before,
        expect_target=expect_target,
        expect_edited=expect_edited,
    )
    done = report(written=True, transaction=record)
    if json_out:
        _emit(done)
        return
    _say(
        f'Set {edit.name} to "{edit.value}" in {rel}: {meaning}. `wowlab undo` puts the old file back.'
    )
