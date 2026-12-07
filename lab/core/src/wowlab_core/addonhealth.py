"""addonhealth: a static scan of every installed addon's files (M25-22,
docs/LAB_PLAN.md §18.1 addon-audit; `wowlab addons scan`).

Read only (L1): each folder under `Interface/AddOns/` is walked by `layout`
(links reported, never followed) and each `.lua` file read whole, bounded
(`MAX_LUA_BYTES`), from the install root one folder at a time. Nothing is
run (L3): `luatokens` splits each file into tokens and the checks below look
at the tokens and the raw lines. Results are flags with a file and a line,
never verdicts: each says what is there, and code that trips one may be
fine (a library that builds code from text on purpose, an addon whose one
global is its own name). Every `.lua` file below an addon folder is read,
whether or not a TOC or an XML file loads it (a library's test files, an
unused file left behind), so a flag may come from code the game never runs.
The time of a scan is linear in the size of what it reads, whatever the
bytes (hostile input is graded in `test_addonhealth_linear_constructed.py`).

The flags (`FlagKind`):

- `runs_text_as_code`: a global `loadstring`, `load` or `RunScript`,
  called or taken as a value (a local of that name is not). `loadfile` and
  `dofile` are left out: the client is reported not to provide them
  (**[verify]**).
- `long_line`: a line over `LONG_LINE` bytes, as minified or generated
  code has.
- `escaped_text`: a string of at least `ESCAPED_MIN` decimal escapes
  (`\\104`; Lua 5.1 has no `\\x` escape) that make up most of it, or a `string.char` call of as
  many numbers: text spelled so a reader cannot see it. Only escapes of
  printable characters count: escaped control bytes are separators in
  packed data, not hidden text.
- `encoded_blob`: a string of at least `BLOB_MIN` bytes, line breaks left
  out, all in a base64-like alphabet: data packed as text (an import
  string, a compressed table, or hidden code).
- `send_from_timer`: a call of `SendAddonMessage`, `SendChatMessage`, a
  Battle.net whisper or AceComm's `SendCommMessage` inside a function
  handed to a one-shot timer (`C_Timer.After|NewTimer`, AceTimer's
  `ScheduleTimer`), a repeating one (`C_Timer.NewTicker`,
  `ScheduleRepeatingTimer`) or an `OnUpdate` script (directly or in a
  function nested in one); the flag says which. A handler passed by name is
  not followed.
- `onupdate_every_frame`: a function set or hooked as an `OnUpdate` script
  that holds a loop or calls `CreateFrame`, `collectgarbage` or the addon
  memory and CPU updaters, and never reads the time passed (its second
  parameter) or a clock (`GetTime`, `GetTimePreciseSec`, `GetServerTime`,
  `debugprofilestop`, `time`): while its frame is shown and the script is
  set, it does that work in full on every frame.
- `sets_global`: a statement that assigns a global, or a global `function
  Name()`, except names the addon's TOC declares as saved variables
  (`SavedVariables`, `SavedVariablesPerCharacter`, `SavedVariablesMachine`)
  or names in `AddonCompartmentFunc`, `AddonCompartmentFuncOnEnter` and
  `AddonCompartmentFuncOnLeave`, `SLASH_*` and `BINDING_*` names the
  client reads by convention, and names
  that hold the addon's folder name (its first run of letters and digits,
  three or more). One flag per name per file. Globals that XML files or
  `Bindings.xml` name (a handler a frame's XML calls by name) are not
  read from the XML, so code that sets one is flagged although the XML
  needs it.
- `toc_file_missing`: a file line of a TOC the client may read (named after
  the folder) whose file is not in the folder, compared without case;
  the flag names the TOC's suffix (as a game type when it is one of
  LAB_FORMATS §3's known suffixes) and the line's load condition, when it
  has them. A line with a `[Variable]` in its path, or a `..` part,
  is not checked, nor are the files an XML file's `<Include>` or `<Script>`
  names.
- `api_not_documented`: a call `Namespace.Function(...)` where the
  client's own API documentation lists `Namespace` and not `Function`
  (`apidocs`), and the addon never assigns that field nor uses it other
  than by calling it (an `if C_X.F then` test means it is checked for).
  Lua's own libraries (`string`, `table`, `math`, ...) are left out: the
  documentation lists what the client adds to them, not Lua's own.
  Only when the documentation could be read from this build; otherwise the
  check is left out and the scan says why (no hand-kept list stands in
  for it, L6).

XML files' inline scripts are not read; only `.lua` files are scanned.
Counts are kept for every flag found; at most `MAX_SHOWN` per kind per
addon are listed with their place.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict

from wowlab_core import snapshot
from wowlab_core.layout import Addon, FsText, Layout
from wowlab_core.luatokens import Lines, Token, string_body, tokenize

__all__ = [
    "BLOB_MIN",
    "ESCAPED_MIN",
    "FLAG_KINDS",
    "LONG_LINE",
    "MAX_LUA_BYTES",
    "MAX_SHOWN",
    "AddonHealth",
    "AddonsHealth",
    "ApiCheck",
    "FileFacts",
    "FlagKind",
    "HealthFlag",
    "NotScanned",
    "scan_addon",
    "scan_addons",
    "scan_lua",
]

FlagKind = Literal[
    "runs_text_as_code",
    "long_line",
    "escaped_text",
    "encoded_blob",
    "send_from_timer",
    "onupdate_every_frame",
    "sets_global",
    "toc_file_missing",
    "api_not_documented",
]
FLAG_KINDS: tuple[FlagKind, ...] = get_args(FlagKind)

LONG_LINE = 2000  # bytes
ESCAPED_MIN = 32  # numeric escapes in one string, or numbers in one string.char call
BLOB_MIN = 1024  # bytes of a string, line breaks left out
MAX_LUA_BYTES = 8 * 1024 * 1024  # the largest on the owner's install is 2.3 MB
MAX_SHOWN = 50  # flags listed per kind per addon; the counts hold them all

_LUA_SUFFIX = ".lua"
_DYNAMIC = frozenset({b"loadstring", b"load", b"RunScript"})
_SENDS = frozenset(
    {
        b"SendAddonMessage",
        b"SendAddonMessageLogged",
        b"SendChatMessage",
        b"BNSendWhisper",
        b"BNSendGameData",
        b"SendCommMessage",
    }
)
# Timers by whether they run once or repeat (`C_Timer`'s own; AceTimer's methods).
_ONCE_OF = {b"C_Timer": frozenset({b"After", b"NewTimer"})}
_REPEAT_OF = {b"C_Timer": frozenset({b"NewTicker"})}
_ONCE_METHODS = frozenset({b"ScheduleTimer"})
_REPEAT_METHODS = frozenset({b"ScheduleRepeatingTimer"})
_SCRIPT_SETTERS = frozenset({b"SetScript", b"HookScript"})
_ONUPDATE = b"OnUpdate"
_HEAVY = frozenset(
    {b"CreateFrame", b"collectgarbage", b"UpdateAddOnMemoryUsage", b"UpdateAddOnCPUUsage"}
)
_CLOCKS = frozenset(
    {b"GetTime", b"GetTimePreciseSec", b"GetServerTime", b"debugprofilestop", b"time"}
)
_GLOBAL_PREFIXES = (b"SLASH_", b"BINDING_")
# The TOC suffixes that name a game type (LAB_FORMATS §3, "Known suffixes"):
# the format's vocabulary, matched without case. Any other suffix is only
# named as one (an addon's own `Foo_Options.toc` is no game type).
_GAME_TYPE_SUFFIXES = frozenset(
    s.casefold() for s in ("Mainline", "Classic", "Vanilla", "TBC", "Wrath", "Cata", "Mists")
)
# TOC directives whose value is a global function the client calls by name.
_COMPARTMENT_KEYS = (
    "AddonCompartmentFunc",
    "AddonCompartmentFuncOnEnter",
    "AddonCompartmentFuncOnLeave",
)
# The Lua libraries the client provides: Lua 5.1's own that it keeps, and
# `bit`, its own bitwise library (from memory, **[verify]**). The
# documentation at 71309 lists namespaces `string` and `table` for the few
# functions the client adds to them (seen in the M25-22 probe of the owner's
# install), not Lua's own, so a call into these says nothing about the
# client's API.
_LUA_LIBRARIES = frozenset({"string", "table", "math", "coroutine", "os", "debug", "bit"})
_ESCAPE = re.compile(rb"\\[0-9]{1,3}")  # Lua 5.1 has no `\x` escape
_BLOB = re.compile(rb"[A-Za-z0-9+/=_\-()!:.]+")
_LINE_BREAKS = re.compile(rb"[\r\n]+")
_LINE = re.compile(rb"[^\r\n]+")
_STRING_CHAR = re.compile(
    rb"string\s*\.\s*char\s*\(\s*[0-9]+(?:\s*,\s*[0-9]+){%d,}" % (ESCAPED_MIN - 1)
)
_FIRST_RUN = re.compile(r"[A-Za-z0-9]+")


class HealthFlag(BaseModel):
    """One thing the scan saw: where, and what, in words."""

    model_config = ConfigDict(frozen=True)

    kind: FlagKind
    file: FsText  # relative to the addon folder, `/`-separated
    line: int | None  # 1-based; None when the flag is about the file as a whole
    detail: str


class NotScanned(BaseModel):
    model_config = ConfigDict(frozen=True)

    file: FsText  # relative to the addon folder; for a link, relative to the flavor folder
    reason: str


class AddonHealth(BaseModel):
    """One addon folder's scan."""

    model_config = ConfigDict(frozen=True)

    name: FsText
    files_scanned: int  # `.lua` files read
    bytes_scanned: int
    counts: dict[FlagKind, int]  # every flag found, by kind; kinds with none left out
    flags: list[HealthFlag]  # at most `MAX_SHOWN` per kind, in file order
    not_scanned: list[NotScanned]
    walk_incomplete: bool  # a link, an unreadable folder, or past the walk's bound


class ApiCheck(BaseModel):
    """Whether calls were checked against the client's API documentation."""

    model_config = ConfigDict(frozen=True)

    state: Literal["read", "not_read"]
    version: str | None  # the build the documentation was read from
    namespaces: int
    functions: int
    files: int  # documentation files its TOC lists
    unread_files: int  # of those, the ones that could not be read
    reason: str | None  # why not, when `not_read`


class AddonsHealth(BaseModel):
    model_config = ConfigDict(frozen=True)

    addons: list[AddonHealth]
    api: ApiCheck


# ─── one file ────────────────────────────────────────────────────────────────


_Context = Literal["once", "repeat", "onupdate"]


@dataclass
class _Func:
    start: int
    context: _Context | None
    elapsed: bytes | None
    loops: int = 0
    heavy: set[bytes] = field(default_factory=set)
    timed: bool = False  # reads the time passed or a clock


@dataclass
class _Block:
    kind: str  # main, function, if, do, loophead, loop, repeat
    brackets: int  # the bracket depth when it opened
    locals: list[bytes] = field(default_factory=list)
    func: _Func | None = None  # the function this block opens
    # Kept on every block when it is pushed, so no lookup walks the stack:
    # the nearest enclosing function, the bracket depth a statement starts
    # at in it, and the nearest timer or OnUpdate context around it.
    nearest: _Func | None = None
    base: int = 0
    context: _Context | None = None


@dataclass
class _Bracket:
    char: bytes
    callee: bytes | None = None
    qualifier: bytes | None = None
    first_arg: bytes | None = None
    args: int = 0  # commas seen at this level


@dataclass
class FileFacts:
    """What one file showed: its flags (lines filled in), and its uses of
    namespaced fields for the API check, which needs the whole addon."""

    flags: list[HealthFlag] = field(default_factory=list)
    # (namespace, field) -> first call's line, for fields only ever called
    calls: dict[tuple[str, str], int] = field(default_factory=dict)
    # fields assigned, or used other than by a call, anywhere in the file
    other_uses: set[tuple[str, str]] = field(default_factory=set)


def _printable(escape: bytes) -> bool:
    """Whether a numeric escape spells a printable ASCII character: a letter
    hidden this way is obfuscation, a control byte (a separator in packed
    data) is not."""
    return 32 <= int(escape[1:]) < 127


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", errors="replace")


def _strings(tokens: Sequence[Token], lines: Lines, file: str, flags: list[HealthFlag]) -> None:
    for tok in tokens:
        if tok.kind != "string":
            continue
        body = string_body(tok)
        if len(body) >= 2 * ESCAPED_MIN:
            escapes = [e for e in _ESCAPE.findall(body) if _printable(e)]
            if len(escapes) >= ESCAPED_MIN and 2 * sum(map(len, escapes)) >= len(body):
                flags.append(
                    HealthFlag(
                        kind="escaped_text",
                        file=file,
                        line=lines.line(tok.start),
                        detail=f"a string of {len(escapes)} numeric escapes",
                    )
                )
                continue
        if len(body) >= BLOB_MIN:
            packed = _LINE_BREAKS.sub(b"", body)
            if (
                len(packed) >= BLOB_MIN
                and _BLOB.fullmatch(packed)
                and re.search(rb"[0-9]", packed)
                and re.search(rb"[A-Za-z]", packed)
            ):
                flags.append(
                    HealthFlag(
                        kind="encoded_blob",
                        file=file,
                        line=lines.line(tok.start),
                        detail=f"a string of {len(packed)} bytes in a packed, base64-like form",
                    )
                )


def _assigned_list(tokens: Sequence[Token], i: int, memo: dict[int, bool]) -> bool:
    """Whether `NAME (, NAME)* =` starts at `i` (a multiple assignment). The
    answer is the same for every name of the list, so it is kept in `memo`
    for each: a list is walked once, however many of its names ask."""
    if i in memo:
        return memo[i]
    j = i + 1
    n = len(tokens)
    names = [i]
    while j + 1 < n and tokens[j].text == b"," and tokens[j + 1].kind == "name":
        names.append(j + 1)
        j += 2
    found = j < n and tokens[j].kind == "op" and tokens[j].text == b"="
    for k in names:
        memo[k] = found
    return found


def scan_lua(
    data: bytes,
    file: str,
    *,
    own_globals: frozenset[bytes] = frozenset(),
    own_prefix: str | None = None,
) -> FileFacts:
    """The flags of one Lua file (`api_not_documented` and
    `toc_file_missing` excepted: they need the addon and the
    documentation). `own_globals` are names the addon declares (its saved
    variables); `own_prefix` is the folded run a global named for the addon
    holds. Never raises on bad Lua."""
    facts = FileFacts()
    flags = facts.flags
    lines = Lines(data)
    for m in _LINE.finditer(data):  # every line once; `{2001,}` would retry each start
        if m.end() - m.start() <= LONG_LINE:
            continue
        flags.append(
            HealthFlag(
                kind="long_line",
                file=file,
                line=lines.line(m.start()),
                detail=f"a line of {m.end() - m.start()} bytes",
            )
        )
    for m in _STRING_CHAR.finditer(data):
        flags.append(
            HealthFlag(
                kind="escaped_text",
                file=file,
                line=lines.line(m.start()),
                detail=f"a string.char call of {m.group().count(b',') + 1} numbers",
            )
        )
    tokens = tokenize(data)
    _strings(tokens, lines, file, flags)

    visible: Counter[bytes] = Counter()
    blocks: list[_Block] = [_Block("main", 0)]
    brackets: list[_Bracket] = []
    globals_seen: set[bytes] = set()
    aliases: set[bytes] = set()  # dynamic names kept as locals of the same name
    assigned: dict[int, bool] = {}  # `_assigned_list`'s answers, by token index
    n = len(tokens)

    def flag(kind: FlagKind, at: int, detail: str) -> None:
        flags.append(HealthFlag(kind=kind, file=file, line=lines.line(at), detail=detail))

    def declare(name: bytes) -> None:
        blocks[-1].locals.append(name)
        visible[name] += 1

    def push(kind: str) -> None:
        top = blocks[-1]
        blocks.append(
            _Block(kind, len(brackets), nearest=top.nearest, base=top.base, context=top.context)
        )

    def nearest_func() -> _Func | None:
        return blocks[-1].nearest

    def base() -> int:
        return blocks[-1].base

    def close() -> None:
        if len(blocks) == 1:
            return
        b = blocks.pop()
        for name in b.locals:
            visible[name] -= 1
        f = b.func
        if f is not None and f.context == "onupdate" and not f.timed and (f.loops or f.heavy):
            what = []
            if f.loops:
                what.append("a loop")
            if f.heavy:
                what.append("calls " + ", ".join(sorted(_text(h) for h in f.heavy)))
            flag(
                "onupdate_every_frame",
                f.start,
                f"an OnUpdate script with {' and '.join(what)}, and nothing in it reads the "
                "time passed, so while its frame is shown and the script is set, it does that "
                "on every frame",
            )

    def set_global(name: bytes, at: int) -> None:
        if visible[name] or name in globals_seen or name in own_globals:
            return
        if name.startswith(_GLOBAL_PREFIXES):
            return
        if own_prefix and own_prefix in _text(name).casefold():
            return
        globals_seen.add(name)
        flag("sets_global", at, f"sets the global {_text(name)}")

    def field_use(i: int) -> None:
        """`tokens[i]` is a field name after `.`: record `NS.F` uses."""
        if i < 2 or tokens[i - 2].kind != "name":
            return
        before = tokens[i - 3].text if i >= 3 else b""
        if before in (b".", b":"):
            return
        key = (_text(tokens[i - 2].text), _text(tokens[i].text))
        nxt = tokens[i + 1] if i + 1 < n else None
        if nxt is not None and (nxt.text == b"(" or nxt.kind == "string" or nxt.text == b"{"):
            facts.calls.setdefault(key, lines.line(tokens[i - 2].start))
        else:
            facts.other_uses.add(key)

    i = 0
    while i < n:
        tok = tokens[i]
        kind = tok.kind
        text = tok.text
        prev = tokens[i - 1].text if i else b""
        if kind == "op":
            if text in (b"(", b"{", b"["):
                br = _Bracket(text)
                if text == b"(" and i and tokens[i - 1].kind == "name":
                    br.callee = tokens[i - 1].text
                    if i >= 3 and tokens[i - 2].text in (b".", b":"):
                        br.qualifier = tokens[i - 3].text
                brackets.append(br)
            elif text in (b")", b"}", b"]"):
                if brackets:
                    brackets.pop()
            elif text == b"," and brackets:
                brackets[-1].args += 1
            i += 1
            continue
        if kind == "string":
            if brackets and prev == b"(" and brackets[-1].args == 0:
                brackets[-1].first_arg = string_body(tok)
            i += 1
            continue
        if kind == "keyword":
            if text == b"function":
                head = _function_header(tokens, i)
                if len(head.path) == 1:
                    if prev == b"local":
                        declare(head.path[0])
                    else:
                        set_global(head.path[0], tokens[i + 1].start)
                elif len(head.path) == 3 and head.path[1] == b".":
                    facts.other_uses.add((_text(head.path[0]), _text(head.path[2])))
                context = None if head.path else _context(brackets)
                elapsed = head.params[1] if context == "onupdate" and len(head.params) > 1 else None
                func = _Func(tok.start, context, elapsed)
                blocks.append(
                    _Block(
                        "function",
                        len(brackets),
                        func=func,
                        nearest=func,
                        base=len(brackets),
                        context=context or blocks[-1].context,
                    )
                )
                for param in head.params:
                    declare(param)
                i = head.after
                continue
            if text == b"local":
                j = i + 1
                if j < n and tokens[j].text == b"function":
                    i = j  # `local function NAME`: the function branch declares it
                    continue
                names: list[bytes] = []
                while j < n and tokens[j].kind == "name":
                    names.append(tokens[j].text)
                    j += 1
                    if j + 2 < n and tokens[j].text == b"<":  # a 5.4 attribute
                        j += 3
                    if j < n and tokens[j].text == b",":
                        j += 1
                        continue
                    break
                # `local loadstring = loadstring` (or `= _G.loadstring`)
                # keeps the global under its own name: still the global. The
                # values are looked at once for the whole list.
                values: set[bytes] = set()
                if j < n and tokens[j].text == b"=" and any(nm in _DYNAMIC for nm in names):
                    window = range(j + 1, min(n, j + 1 + 3 * len(names)))
                    values = {tokens[k].text for k in window if tokens[k - 1].text != b":"}
                for name in names:
                    declare(name)
                    if name in _DYNAMIC and name in values:
                        aliases.add(name)
                i = j
                continue
            if text == b"for":
                push("loophead")
                f = nearest_func()
                if f is not None:
                    f.loops += 1
                j = i + 1
                while j < n and tokens[j].kind == "name":
                    declare(tokens[j].text)
                    j += 1
                    if j < n and tokens[j].text == b",":
                        j += 1
                        continue
                    break
                i = j
                continue
            if text == b"while" or text == b"repeat":
                push("loophead" if text == b"while" else "repeat")
                f = nearest_func()
                if f is not None:
                    f.loops += 1
            elif text == b"do":
                if blocks[-1].kind == "loophead":
                    blocks[-1].kind = "loop"
                else:
                    push("do")
            elif text == b"if":
                push("if")
            elif text == b"end" or text == b"until":
                close()
            i += 1
            continue
        if kind != "name":
            i += 1
            continue
        nxt = tokens[i + 1] if i + 1 < n else None
        called = nxt is not None and (nxt.text == b"(" or nxt.kind == "string")
        if text in _SENDS and called:
            ctx = blocks[-1].context
            if ctx is not None:
                flag("send_from_timer", tok.start, f"calls {_text(text)} from {_WHERE[ctx]}")
        if prev in (b".", b":"):
            if prev == b".":
                field_use(i)
            i += 1
            continue
        f = nearest_func()
        if f is not None and f.context == "onupdate":
            if text == f.elapsed or text in _CLOCKS:
                f.timed = True
            if text in _HEAVY and called:
                f.heavy.add(text)
        if (
            text in _DYNAMIC
            and (not visible[text] or text in aliases)
            and not (nxt is not None and nxt.text == b"=")  # a table field, or an assignment
        ):
            flag(
                "runs_text_as_code",
                tok.start,
                f"{'calls' if called else 'uses'} {_text(text)}, which runs text as code",
            )
        if (
            len(brackets) == base()
            and nxt is not None
            and (
                (nxt.kind == "op" and nxt.text == b"=")
                or (nxt.text == b"," and _assigned_list(tokens, i, assigned))
            )
        ):
            set_global(text, tok.start)
        i += 1
    while len(blocks) > 1:
        close()
    return facts


@dataclass
class _Header:
    path: list[bytes]  # the name as written: `f`, `t . f`, `t : m`; empty when anonymous
    params: list[bytes]
    after: int  # the index after the parameter list


def _function_header(tokens: Sequence[Token], i: int) -> _Header:
    """The name and parameters of the `function` keyword at `i`."""
    n = len(tokens)
    j = i + 1
    path: list[bytes] = []
    while j < n and (tokens[j].kind == "name" or tokens[j].text in (b".", b":")):
        path.append(tokens[j].text)
        j += 1
    params: list[bytes] = []
    if j < n and tokens[j].text == b"(":
        j += 1
        # Only names, commas and `...` belong here; stopping at anything else
        # keeps an unclosed list from being read to the end of the file once
        # per `function` (linear on any input).
        while j < n and (tokens[j].kind == "name" or tokens[j].text in (b",", b"...")):
            if tokens[j].kind == "name":
                params.append(tokens[j].text)
            j += 1
        if j < n and tokens[j].text == b")":
            j += 1
    return _Header(path, params, j)


_WHERE: dict[_Context, str] = {
    "once": "a one-shot timer",
    "repeat": "a repeating timer",
    "onupdate": "an OnUpdate script, which runs every frame while its frame is shown",
}


def _context(brackets: Sequence[_Bracket]) -> _Context | None:
    """What an anonymous function is handed to, from the call it is an
    argument of: an `OnUpdate` script, a one-shot or a repeating timer, or
    neither."""
    if not brackets or brackets[-1].char != b"(":
        return None
    br = brackets[-1]
    if br.callee in _SCRIPT_SETTERS and br.first_arg == _ONUPDATE and br.args == 1:
        return "onupdate"
    q = br.qualifier
    if br.callee in _REPEAT_METHODS or (q is not None and br.callee in _REPEAT_OF.get(q, ())):
        return "repeat"
    if br.callee in _ONCE_METHODS or (q is not None and br.callee in _ONCE_OF.get(q, ())):
        return "once"
    return None


# ─── one addon ───────────────────────────────────────────────────────────────


def _own_prefix(name: str) -> str | None:
    m = _FIRST_RUN.search(name)
    return m.group().casefold() if m and len(m.group()) >= 3 else None


def _shown(flags: Iterable[HealthFlag]) -> tuple[list[HealthFlag], dict[FlagKind, int]]:
    counts: Counter[FlagKind] = Counter()
    shown: list[HealthFlag] = []
    for f in flags:
        counts[f.kind] += 1
        if counts[f.kind] <= MAX_SHOWN:
            shown.append(f)
    return shown, {k: counts[k] for k in FLAG_KINDS if counts[k]}


def _missing_toc_files(addon: Addon, present: set[str]) -> list[HealthFlag]:
    out: list[HealthFlag] = []
    for t in addon.tocs:
        doc = t.document
        if not t.matches_folder or doc is None or doc.partial:
            continue
        for number, line in enumerate(doc.lines, start=1):
            if line.kind != "file" or line.variables:
                continue
            parts = [p for p in re.split(r"[\\/]", line.path.strip()) if p]
            if not parts or ".." in parts:
                continue
            if "/".join(parts).casefold() not in present:
                detail = f"names {line.path.strip()}, which is not in the folder"
                if t.suffix and t.suffix.casefold() in _GAME_TYPE_SUFFIXES:
                    detail += f" (this TOC is for the game type {t.suffix})"
                elif t.suffix:
                    detail += f" (TOC suffix {t.suffix})"
                if line.conditions:
                    when = ", ".join(c.text for c in line.conditions)
                    detail += f" (a line loaded only when [{when}])"
                out.append(
                    HealthFlag(kind="toc_file_missing", file=t.file, line=number, detail=detail)
                )
    return out


def scan_addon(
    lay: Layout, addon: Addon, docs: Mapping[str, frozenset[str]] | None = None
) -> AddonHealth:
    """One addon folder: every `.lua` file below it, its TOCs' file lines,
    and, with `docs` (namespace to function names), the API check."""
    found = lay.addon_files(addon)
    present = {f.path.casefold() for f in found.files}
    own: set[bytes] = set()
    for t in addon.tocs:
        if t.matches_folder and t.document is not None:
            doc = t.document
            declared = [
                *doc.saved_variables,
                *doc.saved_variables_per_character,
                *doc.list_value("SavedVariablesMachine"),
                *(doc.get(key) or "" for key in _COMPARTMENT_KEYS),
            ]
            for name in declared:
                if name.strip():
                    own.add(name.strip().encode("utf-8", errors="replace"))
    prefix = _own_prefix(addon.name)
    flags: list[HealthFlag] = []
    not_scanned = [NotScanned(file=link, reason="a link; not followed") for link in found.links]
    not_scanned += [NotScanned(file=e, reason="could not be read") for e in found.errors]
    calls: dict[tuple[str, str], tuple[str, int]] = {}
    other_uses: set[tuple[str, str]] = set()
    scanned = size = 0
    folder = lay.flavor_path.joinpath(*addon.path.split("/"))
    for f in found.files:
        if not f.path.casefold().endswith(_LUA_SUFFIX):
            continue
        if f.size > MAX_LUA_BYTES:
            not_scanned.append(
                NotScanned(file=f.path, reason=f"larger than {MAX_LUA_BYTES} bytes; not read")
            )
            continue
        try:
            data = snapshot.read_regular_file(
                folder.joinpath(*f.path.split("/")), limit=MAX_LUA_BYTES, root=lay.install_root
            )
        except (OSError, snapshot.UnsafeReadError) as exc:
            not_scanned.append(NotScanned(file=f.path, reason=f"could not be read ({exc})"))
            continue
        scanned += 1
        size += len(data)
        facts = scan_lua(data, f.path, own_globals=frozenset(own), own_prefix=prefix)
        flags += facts.flags
        for key, line in facts.calls.items():
            calls.setdefault(key, (f.path, line))
        other_uses |= facts.other_uses
    flags += _missing_toc_files(addon, present)
    if docs is not None:
        for (ns, fn), (path, line) in calls.items():
            listed = docs.get(ns)
            if listed is None or fn in listed or (ns, fn) in other_uses or ns in _LUA_LIBRARIES:
                continue
            flags.append(
                HealthFlag(
                    kind="api_not_documented",
                    file=path,
                    line=line,
                    detail=f"calls {ns}.{fn}, which this game version's API documentation "
                    f"does not list under {ns}",
                )
            )
    shown, counts = _shown(flags)
    return AddonHealth(
        name=addon.name,
        files_scanned=scanned,
        bytes_scanned=size,
        counts=counts,
        flags=shown,
        not_scanned=not_scanned,
        walk_incomplete=bool(found.links or found.errors or found.truncated),
    )


def scan_addons(
    lay: Layout,
    addons: Sequence[Addon],
    docs: Mapping[str, frozenset[str]] | None,
    api: ApiCheck,
) -> AddonsHealth:
    """Every addon in `addons`, in order."""
    return AddonsHealth(addons=[scan_addon(lay, a, docs) for a in addons], api=api)
