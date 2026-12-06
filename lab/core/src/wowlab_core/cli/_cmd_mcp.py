"""`wowlab mcp`, `mcp log` and `mcp allow|deny crew` (M25-40, ADR-0049).

`wowlab mcp` (the group's own callback, in `_common`) serves the MCP
protocol on stdin and stdout through `wowlab_core.mcp`; it is started by
the player's own Claude Code, never by wowlab. Each tool runs an existing
`--json` report as a child of this interpreter; the proposal tool reads the
character here, with the same helpers `macros check` uses, and validates
through `wowlab_core.proposal`. Nothing here writes into an install: the
call log and kept proposals are under the user data directory, the crew
switch under the user config directory (`mcp`).

No MCP tool sets the crew switch, and `wowlab ui` refuses `mcp allow` and
`mcp deny`. `mcp allow crew` also runs only at a terminal and asks first:
that keeps it from being flipped by accident (a `wowlab ui` child, whose
input is a closed pipe, or an agent's own shell, which has no terminal),
but it is not a security boundary. A program that runs as the player can
start it on a pseudo-terminal, or write the switch file directly.
"""

import json
import os
import sys
from pathlib import Path
from typing import Annotated, Literal

import typer

from wowlab_core import (
    __version__,
    doctorredact,
    install,
    keymap,
    labaddon,
    macrocheck,
    mcp,
    proposal,
    redact,
    snapshot,
    wtfconfig,
)
from wowlab_core.cli._cmd_macros import _MACROS_LIMIT, _check_record
from wowlab_core.cli._common import (
    EXIT_USAGE,
    CliError,
    JsonOpt,
    _confirm,
    _emit,
    _handled,
    _home_words,
    _listed,
    _open,
    _Out,
    _plural,
    _RootArg,
    _say,
    _say_err,
    _select_account,
    _select_character,
    _wtf_file,
    mcp_app,
)

MCP_ADD_LINE = "claude mcp add wowlab -- wowlab mcp"
"""How a player adds the server to their own Claude Code."""

_INTERFACE = "Interface"
_ADDONS = "AddOns"

# ─── the server ──────────────────────────────────────────────────────────────


def _mcp_redactor(root: Path | None) -> redact.Redactor:
    """Account-level identifiers only (ADR-0032 as amended 2026-11-23): the
    account folders this install, the snapshots, the journal and the crew
    databases name, email addresses, BattleTags, GUIDs, the home folder,
    and this machine's login and host names. Character, realm and guild
    names stay."""
    found = doctorredact.identities(root)
    users, hosts = doctorredact.machine_names()
    return redact.Redactor(
        accounts=found.accounts, users=users, hosts=hosts, homes=doctorredact.home_folders()
    )


def _mcp_character_reader(root: Path | None, server_flavor: str | None) -> mcp.CharacterFor:
    """What the proposal tool validates against: the character folder, the
    binding commands and spellbook names its lab-addon record lists, and
    the account's and the character's macros, read as `macros check` reads
    them. The record lists no frame, so every `/click` line a proposal adds
    is refused."""

    def read(character: str, flavor: str | None) -> tuple[proposal.Character, Path | None]:
        _, _, lay = _open(root, flavor if flavor is not None else server_flavor)
        acct = _select_account(lay, None)
        char = _select_character(acct, character)
        macros: list[macrocheck.SourceMacro] = []
        for scope in ("account", "character"):
            _, found = _wtf_file(lay, "macros-cache.txt", scope, acct.folder, character)
            if found is None:
                continue
            data = _listed(snapshot.read_regular_file, lay, found.path, limit=_MACROS_LIMIT)
            doc = wtfconfig.parse_macros(data)
            macros.extend(
                macrocheck.SourceMacro(scope=scope, file=found.path, macro=m) for m in doc.macros
            )
        _, record, _ = _check_record(lay, acct, character)
        commands: frozenset[str] = frozenset()
        if isinstance(record, labaddon.CharDBV3) and isinstance(record.bindings, labaddon.Bindings):
            commands = frozenset(str(b.command) for b in record.bindings.list_)
        names, _, _ = keymap.spellbook(record)
        who = proposal.Character(
            name=char.folder,
            binding_commands=commands,
            spells=frozenset(names.values()),
            frames=frozenset(),
            macros=tuple(macros),
        )
        return who, lay.flavor_path / _INTERFACE / _ADDONS

    return read


def _mcp_serve(root: Path | None, flavor: str | None) -> None:
    """Serve MCP on stdin and stdout until stdin ends. At a terminal it
    says how to add it to Claude Code instead."""
    _RootArg.given(root)
    if sys.stdin.isatty():
        _say_err(
            "wowlab mcp is started by your own Claude Code, not typed here. To add it, run: "
            + MCP_ADD_LINE
        )
        return
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    if root is not None:
        env[install.ENV_ROOT] = str(root.absolute())
    if flavor is not None:
        env[install.ENV_FLAVOR] = flavor
    base = mcp.wowlab_argv()
    server = mcp.Server(
        run=lambda argv: mcp.run_child([*base, *argv], env=env),
        redactor=lambda: _mcp_redactor(root),
        character_for=_mcp_character_reader(root, flavor),
        version=__version__,
    )
    # Only protocol messages go to stdout: anything else printed while the
    # session runs goes to stderr.
    protocol = sys.stdout.buffer
    saved = sys.stdout
    sys.stdout = sys.stderr
    try:
        server.serve(sys.stdin.buffer, protocol)
    finally:
        sys.stdout = saved


# ─── mcp log ─────────────────────────────────────────────────────────────────


class McpLogReport(_Out):
    """`wowlab mcp log --json`: the call log's file, every call it keeps
    (oldest first, or the newest `--last`), and how many lines could not be
    read. Each call has its time (UTC), tool, arguments, the size in bytes
    of what was returned, and its outcome; never the content returned."""

    path: str
    calls: list[mcp.LogEntry]
    total: int
    unreadable_lines: int


@mcp_app.command("log", short_help="What your Claude Code asked wowlab for.")
@_handled
def mcp_log(
    last: Annotated[
        int,
        typer.Option("--last", min=1, help="Only the newest this many calls."),
    ] = 50,
    json_out: JsonOpt = False,
) -> None:
    """Every call your Claude Code made to wowlab mcp: when, which tool,
    with what arguments, how many bytes were handed back and whether it was
    answered. What was handed back is never kept. Reads only.

    \f
    JSON: McpLogReport."""
    entries, unreadable = mcp.read_log()
    path = mcp.log_path()
    shown = entries[-last:]
    report = McpLogReport(
        path=str(path), calls=shown, total=len(entries), unreadable_lines=unreadable
    )
    if json_out:
        _emit(report)
        return
    where = _home_words(str(path))
    if not entries:
        _say(f"No calls logged yet ({where}).")
        return
    calls = _plural(len(entries), "call")
    if len(shown) == len(entries):
        _say(f"{calls[0].upper()}{calls[1:]} logged in {where}, oldest first:")
    else:
        _say(f"The newest {len(shown)} of {calls} logged in {where}, oldest first:")
    for e in shown:
        args = json.dumps(e.arguments, ensure_ascii=False, separators=(", ", ": "))
        _say(f"  {e.time}  {e.tool}  {args}  {e.returned_bytes} bytes  {e.outcome}")
    if unreadable:
        _say(f"{unreadable} lines of the log could not be read.")


# ─── mcp allow | deny ────────────────────────────────────────────────────────

_CREW_WORDS = (
    "the crew book: the players you grouped with, their names, realms and guilds, and "
    "your notes and ratings"
)
_CREW_ASK = (
    "Let your Claude Code read the crew book through wowlab mcp? It sends what it reads to "
    "its model provider."
)


def _mcp_terminal() -> bool:
    """Whether input and error output are both a terminal: a guard against
    an accidental run (a page's child, an agent's shell), not proof that a
    person is there."""
    return sys.stdin.isatty() and sys.stderr.isatty()


SwitchArg = Annotated[
    Literal["crew"],
    typer.Argument(metavar="crew", help="What to allow or deny: crew, the crew book."),
]


@mcp_app.command("allow", short_help="Let your Claude Code read the crew book (asks first).")
@_handled
def mcp_allow(what: SwitchArg) -> None:
    """Let wowlab mcp hand your Claude Code the crew book: the players you
    grouped with, their names, realms and guilds, and your notes and
    ratings. Off until you run this. The matches you played (and who was on
    each side) are handed over without it. It runs only in a terminal
    and asks first; wowlab ui does not offer it, and no MCP tool can set
    it. wowlab mcp deny crew turns it off again."""
    if not _mcp_terminal():
        raise CliError(
            "wowlab mcp allow runs only in a terminal, where you answer its question yourself; "
            "nothing was changed",
            EXIT_USAGE,
        )
    _confirm(_CREW_ASK, False)
    mcp.set_crew(True)
    _say(f"wowlab mcp now hands your Claude Code {_CREW_WORDS}. wowlab mcp deny crew stops it.")


@mcp_app.command("deny", short_help="Stop your Claude Code reading the crew book.")
@_handled
def mcp_deny(what: SwitchArg) -> None:
    """Stop wowlab mcp handing your Claude Code the crew book (the default).
    Runs in a terminal; wowlab ui does not offer it."""
    if not mcp.crew_allowed():
        _say("The crew book is already off for wowlab mcp.")
        return
    mcp.set_crew(False)
    _say("wowlab mcp no longer hands your Claude Code the crew book.")
