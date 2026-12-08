"""`wowlab char advise` and `char proposal` (M25-20, ADR-0032 stage one,
docs/LAB_PLAN.md §16.5 F4).

`char advise` writes the advice packet (`advice`): one text file under the
user data directory holding one character's gear, keys and macros in a
compact form, what `macros check` and `binds coach` found, the key-cost
table in use, and the proposal grammar with three worked examples. It reads
the install as `char gear`, `char binds`, `char macros` and `binds coach`
read it (their own report builders), makes no network request, holds no
key, and writes nothing but the packet. The packet holds no path, no GUID
and no account folder name; `advice.redactor` runs on each field before it
is escaped, and once more over the whole text (ADR-0032 as amended
2026-11-23: character, realm and guild names stay; keys and tokens go).

`char proposal` reads a proposal the player brought back, as text
(an argument, `-` for standard input, or `--file`), and checks it with
`proposal.validate` against the character's own data: the bindings record
and spellbook of its WowLab.lua, the account and character macros, and for
a patch the flavor's `Interface/AddOns` folder (read only). It plans and
writes nothing; a refused proposal exits 1 after its report. `wowlab ui`
passes the dropped file's text as the argument and refuses `--file`.
"""

import hashlib
import os
import stat
from collections.abc import Callable, Sequence
from contextvars import ContextVar
from pathlib import Path
from typing import Annotated

import typer

from wowlab_core import advice, bindscoach, layout, macrocheck, proposal
from wowlab_core.cli._cmd_binds import (
    BindsCoachReport,
    _binds_coach_run,
    _coach_record,
    _proposal_text_bytes,
)
from wowlab_core.cli._cmd_char import (
    CharBindsReport,
    CharGearReport,
    CharMacrosReport,
    _char_binds_run,
    _char_gear_run,
    _char_macros_file,
    _char_macros_run,
)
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
    _account_words,
    _emit,
    _handled,
    _home_words,
    _is_lab_file,
    _lab_char_file,
    _open_char,
    _Out,
    _plural,
    _say,
    _say_notes,
    _say_prose,
    _select_account,
    char_app,
)

# ─── char advise ─────────────────────────────────────────────────────────────

_ADVISE_NOTES = [
    "The packet is written on this machine only; wowlab sends it nowhere. Give it to the "
    "assistant you use yourself, and bring back the proposal it writes.",
    "Left out of the packet: your Battle.net account folder's name, email addresses, "
    "BattleTags, your home folder and anything shaped like a key or token. Character, "
    "realm and guild names stay as they are.",
    "The gear, keys and macros are the lab-addon's record as of its last save (logout or "
    "/reload) and the files the game wrote then, not the session in progress.",
]


class AdviceSection(_Out):
    """One part of the packet, and why it is missing when it is."""

    name: str  # "gear", "keys", "macros", "coach", "costs"
    included: bool
    why: str | None  # None when included


class CharAdviseReport(_Out):
    """`wowlab char advise --json`: the packet written (`text`, the file's
    exact content), where (`file`), and which parts it holds."""

    flavor_folder: str
    character: str  # "<realm folder>/<character folder>"
    proposal_character: str  # the value a proposal's `character` line must hold
    file: str  # the packet, under wowlab's data folder
    bytes: int
    sha256: str
    sections: list[AdviceSection]
    text: str
    notes: list[str]


_REDACT: ContextVar[Callable[[str], str]] = ContextVar("_REDACT", default=lambda text: text)
"""The packet's redactor while `_packet` runs: each field is redacted as
read, before `advice.shown` escapes it, so an invisible character cannot
split an address or a tag from its pattern."""


def _shown(text: str) -> str:
    """One field of the packet, redacted, then shown safely."""
    return advice.shown(_REDACT.get()(text))


def _t(text: str) -> str:
    """Text wowlab wrote or read, shown safely (`_shown`), with the
    spec's unconfirmed marker in words. Never a macro body: that is the
    player's own text, kept as it is."""
    return _shown(text).replace("[verify]", "(not yet confirmed)")


def _version_words(version: str | None) -> str:
    return f"Game version: {version}" if version else "Game version: not known"


def _gear_part(report: CharGearReport) -> list[str]:
    lines = ["## Gear", ""]
    ident = report.identity
    names = report.names
    who = [
        f"level {report.level}" if report.level is not None else None,
        names.race or (f"race id {ident.race_id}" if ident.race_id is not None else None),
        names.class_name or ident.class_file,
        f"spec {names.spec}" if names.spec else None,
    ]
    said = ", ".join(w for w in who if w)
    if said:
        lines.append(f"Character: {_t(said)}")
    avg = report.average
    if avg.absent is None:
        lines.append(
            "Average item level: "
            + ", ".join(
                f"{label} {value}"
                for label, value in (
                    ("equipped", avg.equipped),
                    ("overall", avg.overall),
                    ("PvP", avg.pvp),
                )
                if value is not None
            )
        )
    for s in report.slots:
        facts = [f"item {s.item_id}" if s.item_id is not None else None]
        if s.item_level is not None:
            facts.append(f"item level {s.item_level}")
        if s.quality:
            facts.append(s.quality)
        if s.enchant_id:
            facts.append(f"enchant {s.enchant_id}")
        if s.gem_ids:
            facts.append("gems " + " ".join(str(g) for g in s.gem_ids))
        where = s.slot_name or f"slot {s.slot}"
        what = ", ".join(f for f in facts if f)
        lines.append(f"- {where}: {_t(s.name)} ({what})")
    if report.empty_slots:
        empty = ", ".join(e.slot_name or f"slot {e.slot}" for e in report.empty_slots)
        lines.append(f"Empty: {empty}")
    return lines


def _keys_part(report: CharBindsReport, commands: Sequence[str]) -> list[str]:
    lines = ["## Keys", ""]
    lines.append("Each key, the binding command it runs, and what that does for this character:")
    for row in report.keys:
        label = row.command_label
        said = [_t(row.command)]
        if label:
            said.append(_t(label))
        if row.does != label:
            said.append(_t(row.does))
        lines.append(f"- {_t(row.key)}: {': '.join(said)}")
    if report.unreached_slots:
        lines.append("")
        lines.append("Filled action slots no key reaches:")
        lines.extend(f"- slot {u.slot}: {_t(u.does)}" for u in report.unreached_slots)
    if report.left_out_note:
        lines.append("")
        lines.append(_t(report.left_out_note))
    lines.append("")
    if commands:
        lines.append(
            "Binding commands a bind may use (the ones this character's record lists): "
            + ", ".join(_t(c) for c in sorted(commands))
        )
    else:
        lines.append(
            "Binding commands a bind may use: none, because no bindings record could be "
            "read for this character, so any bind is refused."
        )
    return lines


def _body_line(header: int, line: int | None) -> str:
    """The words ` (body line n)` for a finding at file line `line` of the
    macro whose VER line is `header`; empty for the header or no line."""
    if line is None or line <= header:
        return ""
    return f" (body line {line - header})"


def _macros_part(report: CharMacrosReport) -> list[str]:
    lines = ["## Macros", ""]
    lines.append(
        f"Each macro by [scope id], its name in quotes, and its length against the "
        f"limit of {macrocheck.LENGTH_LIMIT}; then its body, one line per | line; then what "
        "the macro check found."
    )
    if not report.macros:
        lines.append("")
        lines.append("No macros.")
    for m in report.macros:
        lines.append("")
        whole = "" if m.complete else " (its file ends before its END line)"
        lines.append(
            f'[{m.scope} {_t(m.id)}] "{_t(m.name)}": '
            f"{m.characters} of {macrocheck.LENGTH_LIMIT} characters{whole}"
        )
        if m.placement.keys:
            keys = ", ".join(_t(k.key) for k in m.placement.keys)
            lines.append(f"  keys that may press it (not confirmed): {keys}")
        for text in m.body_lines:
            lines.append(f"  | {_shown(text)}")
        for f in m.findings:
            lines.append(f"  found{_body_line(m.line, f.line)}: {f.rule}: {_t(f.detail)}")
        for c in m.cannot_judge:
            lines.append(f"  cannot judge{_body_line(m.line, c.line)}: {c.rule}: {_t(c.reason)}")
    if report.cannot_judge:
        lines.append("")
        lines.append("The macro check could not judge, for every macro:")
        lines.extend(f"- {c.rule}: {_t(c.reason)}" for c in report.cannot_judge)
    return lines


def _keycosts(costs: list[bindscoach.KeyCost]) -> str:
    return ", ".join(f"{_t(k.key)} (cost {k.cost})" for k in costs)


def _coach_part(report: BindsCoachReport) -> list[str]:
    lines = ["## Key coach", ""]
    log = report.log
    if log.file is None:
        lines.append("Combat log: none read, so nothing about casts can be judged.")
    else:
        lines.append(f"Combat log: {_t(log.file.rsplit('/', 1)[-1])}")
    for f in report.frequent_on_high_cost:
        lines.append(
            f"- cast often on costly keys: {_t(f.spell_name)}, {_plural(f.casts, 'cast')} "
            f"({f.share:.0%}); keys: {_keycosts(f.keys)}"
        )
    for c in report.cast_without_bind:
        lines.append(
            f"- cast with no key: {_t(c.spell_name)}, {_plural(c.casts, 'cast')}: {_t(c.detail)}"
        )
    for b in report.bound_never_cast:
        name = _t(b.spell_name) if b.spell_name else f"spell {b.spell_id}"
        lines.append(
            f"- bound, never cast in this log: {name} on {_keycosts(b.keys)} ({_t(b.command)})"
        )
    for u in report.on_unfollowed_page:
        lines.append(
            f"- on a bar page the coach does not follow: {_t(u.spell_name)}, "
            f"{_plural(u.casts, 'cast')}"
        )
    why: dict[str, list[str]] = {}
    for j in report.cannot_judge:
        why.setdefault(j.reason, []).append(j.report)
    for reason, reports in why.items():
        lines.append(f"- cannot judge {', '.join(reports)}: {_t(reason)}")
    lines.extend(f"- caveat: {_t(caveat)}" for caveat in report.caveats)
    return lines


def _costs_part(costs: bindscoach.Costs) -> list[str]:
    table = costs.table
    source = (
        "the shipped default, an opinion that assumes a QWERTY keyboard"
        if costs.source == "default"
        else "the player's own table"
    )
    lines = ["## Key costs", ""]
    lines.append(f"What a key costs to press (higher is harder), from {source}.")
    lines.append(
        f"High cost: {table.high_cost} or more. A spell is cast often from "
        f"{table.frequent_share:.0%} of the casts and {table.frequent_min_casts} casts up. "
        f"A key not listed costs {table.unlisted}."
    )
    lines.append(
        "Modifiers add: " + ", ".join(f"{_t(m)} {c}" for m, c in sorted(table.modifiers.items()))
    )
    lines.append(
        "Keys: "
        + ", ".join(
            f"{_t(k)} {c}" for k, c in sorted(table.keys.items(), key=lambda i: (i[1], i[0]))
        )
    )
    return lines


def _packet(
    *,
    name: str,
    character: str,
    version: str | None,
    gear: CharGearReport | str,
    binds: CharBindsReport | str,
    commands: Sequence[str],
    macros: CharMacrosReport | str,
    coach: BindsCoachReport | str,
    costs: bindscoach.Costs | str,
) -> str:
    """The packet's text, before redaction: no path, no GUID, no account."""
    lines = [
        f"# wowlab advice packet (format {advice.FORMAT})",
        "",
        f"Character: {_t(name)} (realm folder {_t(character.split('/', 1)[0])})",
        _version_words(version),
        "",
        "This packet describes one World of Warcraft character as wowlab read it from the "
        "player's own game folder. Read it, then answer with one proposal in the grammar at "
        "the end. wowlab checks the proposal against this character's data, and the player "
        "sees the plan and confirms it before anything is written.",
        "",
    ]
    lines.extend(_gear_part(gear) if isinstance(gear, CharGearReport) else _absent("Gear", gear))
    lines.append("")
    lines.extend(
        _keys_part(binds, commands)
        if isinstance(binds, CharBindsReport)
        else _absent("Keys", binds)
    )
    lines.append("")
    lines.extend(
        _macros_part(macros) if isinstance(macros, CharMacrosReport) else _absent("Macros", macros)
    )
    lines.append("")
    lines.extend(
        _coach_part(coach) if isinstance(coach, BindsCoachReport) else _absent("Key coach", coach)
    )
    lines.append("")
    lines.extend(
        _costs_part(costs) if isinstance(costs, bindscoach.Costs) else _absent("Key costs", costs)
    )
    lines.append("")
    lines.append(advice.grammar(name))
    lines.append(advice.examples(name))
    return "\n".join(lines).rstrip("\n") + "\n"


def _absent(title: str, why: str) -> list[str]:
    return [f"## {title}", "", f"Not available: {_t(why)}"]


@char_app.command(
    "advise", short_help="Write a packet about one character for the assistant you use."
)
@_handled
def char_advise(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """Write an advice packet for one character: its gear, keys and macros,
    what the macro check and the key coach found, the key-cost table, and how
    to write a proposal, with three examples. Give the packet to the assistant
    you use, by hand; check the proposal it writes with char proposal.
    wowlab sends nothing anywhere. Without --character, the character whose
    WowLab.lua was written last. Writes only the packet, in wowlab's data folder.

    \f
    JSON: CharAdviseReport."""
    _, chosen, lay = _open_char(root, flavor, account)
    acct = _select_account(lay, account)
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    target, _, _ = _lab_char_file(acct, files, character)
    realm, folder = target.realm_folder or "", target.character_folder or ""
    who = f"{realm}/{folder}"
    args = (who, acct.folder, root, chosen.folder)
    sections: list[AdviceSection] = []

    def kept[R](name: str, run: Callable[[], R]) -> R | str:
        try:
            value = run()
        except CliError as exc:
            sections.append(AdviceSection(name=name, included=False, why=str(exc)))
            return str(exc)
        sections.append(AdviceSection(name=name, included=True, why=None))
        return value

    gear = kept("gear", lambda: _char_gear_run(*args).report)
    binds = kept("keys", lambda: _char_binds_run(*args)[0])
    macros = kept("macros", lambda: _char_macros_run(*args)[0])
    coach = kept("coach", lambda: _binds_coach_run(acct.folder, who, None, root, chosen.folder)[0])
    if isinstance(coach, BindsCoachReport):
        costs: bindscoach.Costs | str = coach.costs
        sections.append(AdviceSection(name="costs", included=True, why=None))
    else:
        try:
            costs = bindscoach.load_costs()
            sections.append(AdviceSection(name="costs", included=True, why=None))
        except bindscoach.CostTableError as exc:
            costs = f"the key-cost table cannot be used: {exc}"
            sections.append(AdviceSection(name="costs", included=False, why=costs))
    _, _, record, _ = _coach_record(lay, acct, who)
    red = advice.redactor(lay.install_root, [acct.folder])
    redacting = _REDACT.set(red)
    try:
        text = _packet(
            name=folder,
            character=who,
            version=chosen.version,
            gear=gear,
            binds=binds,
            commands=sorted(advice.character_for(folder, record, ()).binding_commands),
            macros=macros,
            coach=coach,
            costs=costs,
        )
    finally:
        _REDACT.reset(redacting)
    text = red(text)  # the backstop: the whole text once more
    try:
        path = advice.save(text, (chosen.folder, acct.folder, realm, folder))
    except advice.AdviceError as exc:
        raise CliError(str(exc)) from None
    data = text.encode("utf-8")
    report = CharAdviseReport(
        flavor_folder=chosen.folder,
        character=who,
        proposal_character=folder,
        file=str(path),
        bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        sections=sections,
        text=text,
        notes=_ADVISE_NOTES,
    )
    if json_out:
        _emit(report)
        return
    held = [*_account_words(acct), _home_words(report.file)]
    _say_prose(f"Advice packet for {who}: {_home_words(report.file)}", keep=held)
    missing = [s for s in sections if not s.included]
    _say(
        f"{_plural(len(sections) - len(missing), 'part')} written"
        + (f", {len(missing)} not available:" if missing else ".")
    )
    for s in missing:
        _say_prose(f"{s.name}: {s.why}", indent="  ", hang="    ", keep=held)
    _say_notes(
        report.notes,
        notes_out,
        "Give it to the assistant you use; check the proposal it writes with "
        "wowlab char proposal --file <file>.",
        keep=held,
    )


# ─── char proposal ───────────────────────────────────────────────────────────

_CHECK_NOTES = [
    "Checking plans and writes nothing. A proposal is data: nothing in it is run.",
    "The character's binding commands and spellbook are the lab-addon's record as of its "
    "last save (logout or /reload); its macros are the files the game wrote then.",
]

ProposalFileOpt = Annotated[
    Path | None,
    typer.Option(
        "--file",
        metavar="<path>",
        help="Read the proposal from this text file.",
        show_default=False,
    ),
]


class ProposalChangeRow(_Out):
    """One validated change: its op and its fields as written (a patch's
    bytes after the change are not repeated here)."""

    op: str
    fields: dict[str, str]


class ProposalCheckReport(_Out):
    """`wowlab char proposal --json`: whether the proposal passed, every
    reason it did not (`proposal.Reason`, `change` 0-based), and the changes
    it holds when it passed (none when refused)."""

    flavor_folder: str
    character: str  # "<realm folder>/<character folder>"
    proposal_character: str  # the value the proposal's `character` line must hold
    ok: bool
    reasons: list[proposal.Reason]
    changes: list[ProposalChangeRow]
    notes: list[str]


def _proposal_bytes(text: str | None, file: Path | None) -> bytes:
    """The proposal's bytes, at most one past `proposal.MAX_BYTES` (so the
    validator refuses it for size)."""
    if (text is None) == (file is None):
        raise CliError("give one proposal: as text, - for standard input, or --file", EXIT_USAGE)
    if file is not None:
        try:
            fd = os.open(
                file,
                os.O_RDONLY
                | getattr(os, "O_BINARY", 0)
                | getattr(os, "O_NONBLOCK", 0)
                | getattr(os, "O_CLOEXEC", 0),
            )
        except OSError as exc:
            raise CliError(f"{file}: {exc.strerror or exc}") from None
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise CliError(f"{file} is not a regular file")
            chunks: list[bytes] = []
            left = proposal.MAX_BYTES + 1
            while left > 0:
                chunk = os.read(fd, min(left, 1 << 16))
                if not chunk:
                    break
                chunks.append(chunk)
                left -= len(chunk)
            return b"".join(chunks)
        except OSError as exc:
            raise CliError(f"{file}: {exc.strerror or exc}") from None
        finally:
            os.close(fd)
    if text == "-":
        return typer.get_binary_stream("stdin").read(proposal.MAX_BYTES + 1)
    assert text is not None
    return _proposal_text_bytes(text, "TEXT")


def _addons_folder(lay: layout.Layout) -> Path | None:
    """The flavor's `Interface/AddOns` folder, each step spelled as the disk
    has it and none a link; None when there is none."""
    at = lay.flavor_path
    for want in ("interface", "addons"):
        try:
            with os.scandir(at) as entries:
                found = [
                    e.name
                    for e in entries
                    if e.name.casefold() == want and e.is_dir(follow_symlinks=False)
                ]
        except OSError:
            return None
        if len(found) != 1:
            return None
        at = at / found[0]
    return at


def _proposal_checked_character(
    lay: layout.Layout, acct: layout.Account, who: str
) -> tuple[proposal.Character, Path | None]:
    """What a proposal for the character `who` (`realm/character`) of
    `acct` is checked against, for every caller (`char proposal`, the MCP
    server): `advice.character_for` over its lab-addon record and its
    account and character macros, and the flavor's `Interface/AddOns`
    folder (`_addons_folder`), or None when there is none."""
    realm, _, folder = who.partition("/")
    _, _, record, _ = _coach_record(lay, acct, who)
    sources: list[macrocheck.SourceMacro] = []
    for where in (None, (realm, folder)):
        _, read = _char_macros_file(lay, acct, where)
        sources.extend(read)
    return advice.character_for(folder, record, sources), _addons_folder(lay)


def _proposal_row(change: proposal.Change) -> ProposalChangeRow:
    fields = {
        k: str(v)
        for k, v in change.model_dump(mode="python").items()
        if k not in {"op", "after"} and not isinstance(v, bytes)
    }
    return ProposalChangeRow(op=change.op, fields=fields)


@char_app.command("proposal", short_help="Check a proposal against one character's data.")
@_handled
def char_proposal(
    text: Annotated[
        str | None,
        typer.Argument(
            metavar="[TEXT]",
            help="The proposal as text, or - to read it from standard input.",
            show_default=False,
        ),
    ] = None,
    file: ProposalFileOpt = None,
    character: CharacterOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """Check a proposal (the TOML file an assistant wrote from char advise's
    packet) against one character's key bindings, spellbook and macros, and
    for a patch the installed addon's file. Says every reason a proposal is
    refused, or the changes it holds. Plans and writes nothing; a refused
    proposal exits 1. Without --character, the character whose WowLab.lua was
    written last.

    \f
    JSON: ProposalCheckReport."""
    data = _proposal_bytes(text, file)
    _, chosen, lay = _open_char(root, flavor, account)
    acct = _select_account(lay, account)
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    target, _, _ = _lab_char_file(acct, files, character)
    realm, folder = target.realm_folder or "", target.character_folder or ""
    who = f"{realm}/{folder}"
    checked, addons = _proposal_checked_character(lay, acct, who)
    verdict = proposal.validate(data, checked, addons=addons)
    report = ProposalCheckReport(
        flavor_folder=chosen.folder,
        character=who,
        proposal_character=folder,
        ok=verdict.ok,
        reasons=list(verdict.reasons),
        changes=[_proposal_row(c) for c in verdict.changes],
        notes=_CHECK_NOTES,
    )
    if json_out:
        _emit(report)
    else:
        held = _account_words(acct)
        if report.ok:
            _say(f"The proposal passes for {who}: {_plural(len(report.changes), 'change')}.")
            for i, c in enumerate(report.changes, 1):
                what = ", ".join(
                    f"{k} {v!r}" for k, v in c.fields.items() if k not in {"body", "diff"}
                )
                _say_prose(f"{i}. {c.op}: {what}", indent="  ", hang="    ", keep=held)
        else:
            _say(f"The proposal is refused for {who}: {_plural(len(report.reasons), 'reason')}.")
            for r in report.reasons:
                where_words = [] if r.change is None else [f"change {r.change + 1}"]
                if r.line is not None:
                    where_words.append(f"line {r.line}")
                at = f" ({', '.join(where_words)})" if where_words else ""
                _say_prose(f"{r.rule}{at}: {r.detail}", indent="  ", hang="    ", keep=held)
        _say_notes(report.notes, notes_out, keep=held)
    if not report.ok:
        raise typer.Exit(EXIT_ERROR)
