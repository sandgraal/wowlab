"""`wowlab share show|diff|save` (M22-19): addon share strings, read as data.

A pasted string is read by `sharestring` (L3: nothing in it is run, and
GSE's sealed `!GSE3!+` is never decrypted). `diff --config` reads the
flavor's `WTF/Config.wtf` read-only (L1). `save` writes only into the user
data directory, through `sharestring.save`. Nothing here writes an addon's
settings or anything in an install.

Each command takes its strings as arguments, `-` for one read from stdin,
or files named with `--file` (read as text, up to the reader's cap); with
neither, it reads stdin when stdin is not a terminal.
"""

import json
import sys
from pathlib import Path
from typing import Annotated, Literal

import typer

from wowlab_core import sharestring
from wowlab_core.cli._cmd_cvar import _WHAT_THE_FILE_SAYS, _read_config
from wowlab_core.cli._common import (
    EXIT_USAGE,
    CliError,
    FlavorOpt,
    JsonOpt,
    NotesOpt,
    RootOpt,
    _emit,
    _handled,
    _home_words,
    _open,
    _Out,
    _plural,
    _say,
    _say_notes,
    _say_prose,
    share_app,
)

# ─── share ───────────────────────────────────────────────────────────────────

_SHARE_AS_DATA = (
    "A share string is read as data: nothing in it is run, a sealed one is never decrypted, "
    "and nothing in your game folder or any addon's settings changes."
)
_SHARE_FORMATS = (
    "Each kind is read as its addon wrote it in November 2026; a later version of an addon "
    "may write it another way [verify]."
)
_SHARE_SAVED = (
    "A copy is kept in wowlab's own data folder, never in your game folder; to use it again, "
    "paste it into the addon's import box in game."
)
_SHARE_NOTES = [_SHARE_AS_DATA, _SHARE_FORMATS]
_SHARE_NOTHING = (
    "no share string given: paste one as the argument, name a file with --file, or pipe one in"
)

FileOpt = Annotated[
    list[Path] | None,
    typer.Option(
        "--file",
        metavar="<path>",
        help="Read a share string from this text file (a copy `share save` kept, say).",
    ),
]
RowsOpt = Annotated[
    int,
    typer.Option(
        "--rows",
        min=0,
        max=sharestring.MAX_ROWS,
        help="How many values or differences to list; the rest are counted.",
    ),
]


class ShareShowReport(sharestring.ShareString):
    """`wowlab share show --json`: what the string is (`kind`, `addon`,
    `prefix`, `what`, `state`: `decoded`, `protected`, `recognised` or
    `unknown`), its `length` and `sha256`, its sizes once decoded, `facts`
    (what it says about itself: an ElvUI profile's name, a CVar profile's
    label), `values` (how many it holds), `rows` (at most `--rows`, each
    `path`, `type`, `value`, `cut` and `length`) and `rows_left_out`,
    `protected_why` (`sealed` or `marked`), `words`, the sentence the text
    output opens with, `caveat`, the one line it adds when one applies, and
    `notes`."""

    words: str
    caveat: str | None
    notes: list[str]


class ShareDiffReport(_Out):
    """`wowlab share diff --json`: `against` is `string` (two strings, in
    `comparison`: each side, `same_string`, `comparable`, `why`, `changes`
    with `path`, `change` (`added`, `removed` or `changed`) and each side's
    `type` and value, and `changes_left_out`) or `config` (a GRIP-EMS CVar
    profile against the flavor's Config.wtf, in `config`: the profile, each
    CVar with both values, its line and `state` (`same`, `differs` or
    `not_set`), and the counts; `config_file` is the file read, None when
    there is none), with `words`, `caveat` and `notes`."""

    against: Literal["string", "config"]
    comparison: sharestring.ShareComparison | None
    config: sharestring.ConfigComparison | None
    config_file: str | None
    words: str
    caveat: str | None
    notes: list[str]


class ShareSaveReport(sharestring.SavedShare):
    """`wowlab share save --json`: where the copy is (`path`, `name`), what
    it is (`kind`, `addon`, `state`), its `sha256` and size, `saved` (False
    when the same string was kept before, at `path`), `words` and `notes`."""

    words: str
    notes: list[str]


def _stdin() -> str:
    stream = sys.stdin
    if stream is None:
        return ""
    data: bytes = stream.buffer.read(sharestring.MAX_TEXT_CHARS + 1)
    if len(data) > sharestring.MAX_TEXT_CHARS:
        raise CliError(
            f"the input is longer than {sharestring.MAX_TEXT_CHARS} bytes; it is refused"
        )
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CliError("the input is not UTF-8 text") from None


def _share_inputs(strings: list[str], files: list[Path] | None) -> list[str]:
    """The strings as given: each argument (`-` is stdin, once), then each
    `--file`; with neither, stdin when it is not a terminal. Each is
    checked to hold something."""
    out: list[str] = []
    piped = False
    for text in strings:
        if text == "-":
            if piped:
                raise CliError("only one string can be read from stdin", EXIT_USAGE)
            piped = True
            out.append(_stdin())
        else:
            out.append(text)
    out.extend(sharestring.read_file(path) for path in files or [])
    if not out and sys.stdin is not None and not sys.stdin.isatty():
        out.append(_stdin())
    for text in out:
        if not sharestring.clean(text):
            raise CliError(_SHARE_NOTHING, EXIT_USAGE)
    return out


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


_ELVUI_HOLDS = {"private": "private settings", "global": "global settings", "filters": "filters"}
_QUOTED_FACTS = ("profile", "label", "author")


def _facts_words(facts: list[sharestring.ShareFact]) -> str:
    """The facts a string gives about itself, after its kind: an ElvUI
    export's profile or settings, then the rest in brackets."""
    named = {f.name: f.value for f in facts}
    lead = ""
    holds = named.pop("holds", None)
    if holds == "profile":
        profile = named.pop("profile", "")
        lead = f" of the profile {json.dumps(profile, ensure_ascii=False)}"
    elif holds is not None:
        lead = f" of {_ELVUI_HOLDS.get(holds, holds)}"
    parts = [
        f"{name} {json.dumps(value, ensure_ascii=False) if name in _QUOTED_FACTS else value}"
        for name, value in named.items()
    ]
    return lead + (f" ({'; '.join(parts)})" if parts else "")


def _value_words(kind: str, value: str, cut: bool = False) -> str:
    more = "…" if cut else ""
    if kind == "text":
        return json.dumps(value, ensure_ascii=False)[:-1] + more + '"'
    return value + more


def _show_words(report: sharestring.ShareString) -> str:
    facts = _facts_words(report.facts)
    if report.state == "unknown":
        return (
            "Not a share string wowlab recognises. It knows the strings that start with "
            f"{sharestring.kinds_words()}."
        )
    if report.state == "recognised":
        return f"{_cap(report.what)}{facts}. wowlab recognises it and does not read what it holds."
    if report.state == "protected":
        if report.protected_why == "marked":
            return f"{_cap(report.what)}, marked by its author as protected: protected content, not shown."
        return f"{_cap(report.what)}: protected content, not shown."
    return f"{_cap(report.what)}{facts}: {_plural(report.values, 'value')}."


def _show_caveat(report: sharestring.ShareString) -> str | None:
    if report.rows_left_out:
        return f"{_plural(report.rows_left_out, 'more value')} not listed; --rows lists more."
    return None


@share_app.command("show", short_help="What a share string is, and what it holds.")
@_handled
def share_show(
    string: Annotated[
        str | None,
        typer.Argument(
            metavar="[STRING]",
            help="The share string as pasted, or - to read it from stdin.",
            show_default=False,
        ),
    ] = None,
    file: FileOpt = None,
    rows: RowsOpt = 200,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """What a pasted share string is (ElvUI, GSE, GRIP-EMS, EllesmereUI,
    WeakAuras and others) and, for the kinds wowlab reads, every value it
    holds. A sealed GSE sequence is shown as protected and never decrypted.

    \f
    JSON: ShareShowReport."""
    given = _share_inputs([string] if string is not None else [], file)
    if len(given) != 1:
        raise CliError("give one share string to show", EXIT_USAGE)
    shared = sharestring.read(given[0], max_rows=rows)
    report = ShareShowReport(
        **shared.model_dump(),
        words=_show_words(shared),
        caveat=_show_caveat(shared),
        notes=_SHARE_NOTES,
    )
    if json_out:
        _emit(report)
        return
    _say_prose(report.words)
    for row in report.rows:
        _say(f"  {row.path or '(the whole string)'} = {_value_words(row.type, row.value, row.cut)}")
    _say_notes(report.notes, notes, report.caveat)


def _change_line(change: sharestring.ShareChange) -> str:
    before = _value_words(change.before_type or "", change.before or "")
    after = _value_words(change.after_type or "", change.after or "")
    if change.change == "added":
        return f"  added    {change.path} = {after}"
    if change.change == "removed":
        return f"  removed  {change.path} (was {before})"
    return f"  changed  {change.path}: {before} → {after}"


def _diff_words(c: sharestring.ShareComparison) -> str:
    if c.same_string:
        return "The two are the same string."
    if not c.comparable:
        return f"These two cannot be compared: {c.why}."
    if not c.changes and not c.changes_left_out:
        return "The two strings hold the same values."
    count = len(c.changes) + c.changes_left_out
    return f"The second string differs from the first in {_plural(count, 'value')}."


def _config_words(c: sharestring.ConfigComparison, rel: str | None) -> str:
    where = rel or "Config.wtf, which this game version does not have yet"
    return (
        f"{_cap(c.profile.what)}{_facts_words(c.profile.facts)}, against {where}: "
        f"{c.same} the same, {c.differs} different, {c.not_set} not set there."
    )


def _config_line(cvar: sharestring.ConfigCVar) -> str:
    if cvar.state == "same":
        return f"  same     {cvar.name} = {cvar.profile_value}"
    if cvar.state == "not_set":
        return f"  not set  {cvar.name}: profile {cvar.profile_value}"
    return (
        f"  differs  {cvar.name}: profile {cvar.profile_value}, "
        f"Config.wtf {cvar.config_value} (line {cvar.config_line})"
    )


@share_app.command(
    "diff", short_help="Compare two share strings, or a CVar profile with Config.wtf."
)
@_handled
def share_diff(
    strings: Annotated[
        list[str] | None,
        typer.Argument(
            metavar="[STRING]...",
            help="The strings to compare, as pasted; - reads one from stdin.",
            show_default=False,
        ),
    ] = None,
    file: FileOpt = None,
    config: Annotated[
        bool,
        typer.Option(
            "--config",
            help="Compare one GRIP-EMS CVar profile with this game version's Config.wtf "
            "(read only) instead.",
        ),
    ] = False,
    rows: RowsOpt = 200,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """Compare two share strings value by value: what the second adds,
    removes and changes. With --config, compare one GRIP-EMS CVar profile
    with the CVars this game version's Config.wtf sets.

    \f
    JSON: ShareDiffReport."""
    given = _share_inputs(strings or [], file)
    if config:
        if len(given) != 1:
            raise CliError("give one GRIP-EMS CVar profile to compare with Config.wtf", EXIT_USAGE)
        _, _, lay = _open(root, flavor)
        _, rel, doc = _read_config(lay, "global", None, None)
        against = sharestring.compare_config(given[0], doc)
        report = ShareDiffReport(
            against="config",
            comparison=None,
            config=against,
            config_file=rel,
            words=_config_words(against, rel),
            caveat=None,
            notes=[*_SHARE_NOTES, _WHAT_THE_FILE_SAYS],
        )
        if json_out:
            _emit(report)
            return
        _say_prose(report.words)
        for cvar in against.cvars[:rows]:
            _say(_config_line(cvar))
        left = len(against.cvars) - min(rows, len(against.cvars))
        caveat = f"{_plural(left, 'more CVar')} not listed; --rows lists more." if left else None
        _say_notes(report.notes, notes, caveat)
        return
    if len(given) != 2:
        raise CliError("give two share strings to compare, or one with --config", EXIT_USAGE)
    compared = sharestring.compare(given[0], given[1], max_changes=rows)
    caveat = (
        f"{_plural(compared.changes_left_out, 'more difference')} not listed; --rows lists more."
        if compared.changes_left_out
        else None
    )
    report = ShareDiffReport(
        against="string",
        comparison=compared,
        config=None,
        config_file=None,
        words=_diff_words(compared),
        caveat=caveat,
        notes=_SHARE_NOTES,
    )
    if json_out:
        _emit(report)
        return
    _say_prose(report.words)
    for change in compared.changes:
        _say(_change_line(change))
    _say_notes(report.notes, notes, report.caveat)


@share_app.command(
    "save", short_help="Keep a dated copy of a share string in wowlab's data folder."
)
@_handled
def share_save(
    string: Annotated[
        str | None,
        typer.Argument(
            metavar="[STRING]",
            help="The share string as pasted, or - to read it from stdin.",
            show_default=False,
        ),
    ] = None,
    file: FileOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """Keep a copy of a share string, named by today's date, its kind and
    its hash, in wowlab's own data folder. A string of a kind wowlab reads
    is checked first; one it does not recognise is not kept. Nothing in
    your game folder or any addon's settings changes.

    \f
    JSON: ShareSaveReport."""
    given = _share_inputs([string] if string is not None else [], file)
    if len(given) != 1:
        raise CliError("give one share string to save", EXIT_USAGE)
    saved = sharestring.save(given[0])
    where = _home_words(saved.path)
    words = f"Saved: {where}" if saved.saved else f"Already saved: {where}"
    report = ShareSaveReport(
        **saved.model_dump(), words=words, notes=[_SHARE_SAVED, _SHARE_AS_DATA]
    )
    if json_out:
        _emit(report)
        return
    _say_prose(report.words, keep=[where])
    _say_notes(report.notes, notes)
