"""`wowlab char note set|show|clear` (M25-15).

A free-text note the player keeps for one of their characters, kept in a
small file in wowlab's own data folder (`notestore`), never in the game
folder, and shown on the character page under the banner (`char gear
--json`'s `today.note`).

`set` and `clear` show the plan and ask first unless `--yes` is given;
`--dry-run` shows the plan and changes nothing. Nothing in the game folder
changes, so there is no write gate, no snapshot and no `undo`: the file is
replaced whole, and `set` again (or `clear`) changes it back.
"""

from __future__ import annotations

from typing import Annotated

import typer

from wowlab_core import linkstore, notestore
from wowlab_core.cli._cmd_char import CharNoteText
from wowlab_core.cli._cmd_charlink import LinkCharacterOpt, LinkDryRunOpt, _link_key, _link_who
from wowlab_core.cli._common import (
    EXIT_USAGE,
    AccountOpt,
    CliError,
    FlavorOpt,
    JsonOpt,
    RootOpt,
    YesOpt,
    _confirm,
    _emit,
    _handled,
    _home_words,
    _Out,
    _say,
    _say_prose,
    char_app,
)

note_app = typer.Typer(
    help="A note you keep for one of your characters, kept in wowlab's own data folder and "
    "shown on the character page.",
    no_args_is_help=True,
)
char_app.add_typer(
    note_app,
    name="note",
    short_help="A note you keep for a character.",
)


class CharNoteReport(_Out):
    """`wowlab char note show --json`: the character, the file the notes
    are kept in, and the character's note (None when it has none)."""

    flavor_folder: str
    account: str
    character: str
    file: str
    note: CharNoteText | None


class CharNoteChangeReport(_Out):
    """`wowlab char note set|clear --json`: whether this was a dry run,
    whether the file changes (`changed`), the plan in words (`plan_lines`),
    the character, the file, the note before the change (`before`) and the
    character's note after it (`note`; for a dry run, the note as it
    stays)."""

    dry_run: bool
    changed: bool
    plan_lines: list[str]
    flavor_folder: str
    account: str
    character: str
    file: str
    before: CharNoteText | None
    note: CharNoteText | None


def _note_read() -> notestore.Stored:
    try:
        return notestore.read()
    except notestore.NoteStoreError as exc:
        raise CliError(str(exc)) from None


def _note_write(file: notestore.NoteFile) -> None:
    try:
        notestore.write(file)
    except notestore.NoteStoreError as exc:
        raise CliError(str(exc)) from None


def _note_text(note: notestore.CharacterNote | None) -> CharNoteText | None:
    return None if note is None else CharNoteText(text=note.text, saved_at=note.saved_at)


def _note_size(text: str) -> str:
    n = len(text)
    return f"{n} character" if n == 1 else f"{n} characters"


def _note_change(
    key: linkstore.CharacterKey,
    stored: notestore.Stored,
    after: notestore.NoteFile,
    *,
    changed: bool,
    plan: list[str],
    dry_run: bool,
    json_out: bool,
    yes: bool,
    question: str,
    done: str,
) -> None:
    """The plan, then (unless a dry run or no change) the confirm and the
    write; `set` and `clear` alike."""

    def report(written: bool) -> CharNoteChangeReport:
        return CharNoteChangeReport(
            dry_run=dry_run,
            changed=changed,
            plan_lines=plan,
            flavor_folder=key.flavor,
            account=key.account,
            character=key.character,
            file=stored.path,
            before=_note_text(notestore.note_for(stored.file, key)),
            note=_note_text(notestore.note_for(after if written else stored.file, key)),
        )

    if dry_run or not changed:
        if json_out:
            _emit(report(False))
            return
        for line in plan:
            _say_prose(line, keep=[key.character])
        if dry_run and changed:
            _say("Nothing was changed (a dry run).")
        return
    if not json_out:
        for line in plan:
            _say_prose(line, keep=[key.character])
    _confirm(question, yes)
    _note_write(after)
    if json_out:
        _emit(report(True))
        return
    _say_prose(f"{done} {_home_words(stored.path)}.", keep=[_home_words(stored.path)])


@note_app.command("set", short_help="Keep a note for one of your characters.")
@_handled
def char_note_set(
    text: Annotated[
        str,
        typer.Argument(
            metavar="TEXT",
            help=f"The note: up to {notestore.MAX_NOTE_CHARS} characters, line breaks and "
            "tabs allowed. Quote it.",
        ),
    ],
    character: LinkCharacterOpt,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    dry_run: LinkDryRunOpt = False,
    yes: YesOpt = False,
    json_out: JsonOpt = False,
) -> None:
    """Keep a note for one of your characters, shown on its character page
    under the banner. A character keeps one note, and a new one replaces it.

    The note is kept by character and realm: this character's folder in
    the game folder. If the folder or the character is renamed (or moved, or
    the flavor folder renamed), the note is no longer shown for the
    character.

    The note is kept in a small file in wowlab's own data folder; nothing in
    the game folder changes. Shows the plan and asks first.

    \f
    JSON: CharNoteChangeReport."""
    try:
        kept = notestore.clean(text)
    except notestore.NoteError as exc:
        raise CliError(f"not kept: {exc}", EXIT_USAGE) from None
    key = _link_key(root, flavor, account, character, reading=False)
    stored = _note_read()
    try:
        after, new, old = notestore.save(stored.file, key, kept)
    except (notestore.NoteError, notestore.NoteStoreError) as exc:
        raise CliError(str(exc)) from None
    same = old is not None and old.text == new.text
    who = _link_who(key)
    if same:
        plan = [f"The note for {who} already says this; nothing would change."]
    elif old is not None:
        plan = [
            f"Replace the note for {who} ({_note_size(old.text)}) with the new one "
            f"({_note_size(new.text)})."
        ]
    else:
        plan = [f"Keep a note for {who} ({_note_size(new.text)})."]
    _note_change(
        key,
        stored,
        after,
        changed=not same,
        plan=plan,
        dry_run=dry_run,
        json_out=json_out,
        yes=yes,
        question="Keep this note?",
        done="Kept in",
    )


@note_app.command("show", short_help="The note you keep for a character.")
@_handled
def char_note_show(
    character: LinkCharacterOpt,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """The note you keep for one of your characters, from wowlab's own data
    folder, exactly as it was saved. Reads only.

    \f
    JSON: CharNoteReport."""
    key = _link_key(root, flavor, account, character, reading=True)
    stored = _note_read()
    note = notestore.note_for(stored.file, key)
    if json_out:
        _emit(
            CharNoteReport(
                flavor_folder=key.flavor,
                account=key.account,
                character=key.character,
                file=stored.path,
                note=_note_text(note),
            )
        )
        return
    if note is None:
        _say_prose(f"No note for {_link_who(key)}.", keep=[key.character])
        return
    for line in note.text.split("\n"):
        _say(line)


@note_app.command("clear", short_help="Remove the note you keep for a character.")
@_handled
def char_note_clear(
    character: LinkCharacterOpt,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    dry_run: LinkDryRunOpt = False,
    yes: YesOpt = False,
    json_out: JsonOpt = False,
) -> None:
    """Remove the note you keep for one of your characters. Only wowlab's
    own data folder changes. Shows the plan and asks first.

    \f
    JSON: CharNoteChangeReport."""
    key = _link_key(root, flavor, account, character, reading=False)
    stored = _note_read()
    after, old = notestore.clear(stored.file, key)
    who = _link_who(key)
    plan = (
        [f"Remove the note for {who} ({_note_size(old.text)})."]
        if old is not None
        else [f"No note is kept for {who}; nothing would change."]
    )
    _note_change(
        key,
        stored,
        after,
        changed=old is not None,
        plan=plan,
        dry_run=dry_run,
        json_out=json_out,
        yes=yes,
        question="Remove it?",
        done="Removed from",
    )
