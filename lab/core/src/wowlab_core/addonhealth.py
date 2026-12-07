"""addonhealth: a static scan of every installed addon's files (M25-22,
docs/LAB_PLAN.md §18.1 addon-audit; `wowlab addons scan`).

Read only (L1): each folder under `Interface/AddOns/` is walked by `layout`
(links reported, never followed) and each `.lua` file read whole, bounded
(`MAX_LUA_BYTES`), from the install root one folder at a time. Nothing is
run (L3): `luatokens` splits each file into tokens and the checks below look
at the tokens and the raw lines. Results are flags with a file and a line,
never verdicts: each says what is there, and code that trips one may be
fine (a library that builds code from text on purpose, an addon whose one
global is its own name).

The flags (`FlagKind`):

- `runs_text_as_code`: a global `loadstring`, `load`, `loadfile`, `dofile`
  or `RunScript`, called or taken as a value (a local of that name is not).
- `long_line`: a line over `LONG_LINE` bytes, as minified or generated
  code has.
- `escaped_text`: a string of at least `ESCAPED_MIN` numeric escapes
  (`\\104`, `\\x68`) that make up most of it, or a `string.char` call of as
  many numbers: text spelled so a reader cannot see it. Only escapes of
  printable characters count: escaped control bytes are separators in
  packed data, not hidden text.
- `encoded_blob`: a string of at least `BLOB_MIN` bytes, line breaks left
  out, all in a base64-like alphabet: data packed as text (an import
  string, a compressed table, or hidden code).
- `send_from_timer`: a call of `SendAddonMessage`, `SendChatMessage`, a
  Battle.net whisper or AceComm's `SendCommMessage` inside a function
  handed to `C_Timer.After|NewTimer|NewTicker`, AceTimer's
  `ScheduleTimer|ScheduleRepeatingTimer`, or an `OnUpdate` script (directly
  or in a function nested in one). A handler passed by name is not followed.
- `onupdate_every_frame`: a function set or hooked as an `OnUpdate` script
  that holds a loop or calls `CreateFrame`, `collectgarbage` or the addon
  memory and CPU updaters, and never reads the time passed (its second
  parameter) or a clock (`GetTime`, `GetTimePreciseSec`,
  `debugprofilestop`, `time`): it does that work in full on every frame.
- `sets_global`: a statement that assigns a global, or a global `function
  Name()`, except names the addon's TOC declares as saved variables,
  `SLASH_*` and `BINDING_*` names the client reads by convention, and names
  that hold the addon's folder name (its first run of letters and digits,
  three or more). One flag per name per file.
- `toc_file_missing`: a file line of a TOC the client may read (named after
  the folder) whose file is not in the folder, compared without case. A
  line with a `[Variable]` in its path, or a `..` part, is not checked.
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
_DYNAMIC = frozenset({b"loadstring", b"load", b"loadfile", b"dofile", b"RunScript"})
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
_TIMERS_OF = {b"C_Timer": frozenset({b"After", b"NewTimer", b"NewTicker"})}
_TIMER_METHODS = frozenset({b"ScheduleTimer", b"ScheduleRepeatingTimer"})
_SCRIPT_SETTERS = frozenset({b"SetScript", b"HookScript"})
_ONUPDATE = b"OnUpdate"
_HEAVY = frozenset(
    {b"CreateFrame", b"collectgarbage", b"UpdateAddOnMemoryUsage", b"UpdateAddOnCPUUsage"}
)
_CLOCKS = frozenset({b"GetTime", b"GetTimePreciseSec", b"debugprofilestop", b"time"})
_GLOBAL_PREFIXES = (b"SLASH_", b"BINDING_")
# Lua's own libraries: the client's documentation lists a few functions it
# adds to them (so they look like documented namespaces) but not Lua's own,
# so a call into them says nothing about the client's API.
_LUA_LIBRARIES = frozenset(
    {"string", "table", "math", "coroutine", "os", "io", "debug", "package", "bit", "utf8"}
)
_ESCAPE = re.compile(rb"\\(?:[0-9]{1,3}|x[0-9A-Fa-f]{2})")
_BLOB = re.compile(rb"[A-Za-z0-9+/=_\-()!:.]+")
_LINE_BREAKS = re.compile(rb"[\r\n]+")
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
    unread_files: int  # documentation files that could not be read
    reason: str | None  # why not, when `not_read`


class AddonsHealth(BaseModel):
    model_config = ConfigDict(frozen=True)

    addons: list[AddonHealth]
    api: ApiCheck


# ─── one file ────────────────────────────────────────────────────────────────


@dataclass
class _Func:
    start: int
    context: Literal["timer", "onupdate"] | None
    elapsed: bytes | None
    loops: int = 0
    heavy: set[bytes] = field(default_factory=set)
    timed: bool = False  # reads the time passed or a clock


@dataclass
class _Block:
    kind: str  # main, function, if, do, loophead, loop, repeat
    brackets: int  # the bracket depth when it opened
    locals: list[bytes] = field(default_factory=list)
    func: _Func | None = None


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
    value = int(escape[2:], 16) if escape[1:2] == b"x" else int(escape[1:])
    return 32 <= value < 127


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


def _assigned_list(tokens: Sequence[Token], i: int) -> bool:
    """Whether `NAME (, NAME)* =` starts at `i` (a multiple assignment)."""
    j = i + 1
    n = len(tokens)
    while j + 1 < n and tokens[j].text == b"," and tokens[j + 1].kind == "name":
        j += 2
    return j < n and tokens[j].kind == "op" and tokens[j].text == b"="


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
    for m in re.finditer(rb"[^\r\n]{%d,}" % (LONG_LINE + 1), data):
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
    n = len(tokens)

    def flag(kind: FlagKind, at: int, detail: str) -> None:
        flags.append(HealthFlag(kind=kind, file=file, line=lines.line(at), detail=detail))

    def declare(name: bytes) -> None:
        blocks[-1].locals.append(name)
        visible[name] += 1

    def nearest_func() -> _Func | None:
        for b in reversed(blocks):
            if b.func is not None:
                return b.func
        return None

    def base() -> int:
        for b in reversed(blocks):
            if b.kind == "function" or b.kind == "main":
                return b.brackets
        return 0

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
                "time passed, so it does that on every frame",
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
                blocks.append(
                    _Block("function", len(brackets), func=_Func(tok.start, context, elapsed))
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
                for name in names:
                    declare(name)
                    # `local loadstring = loadstring` (or `= _G.loadstring`)
                    # keeps the global under its own name: still the global.
                    if name in _DYNAMIC and j < n and tokens[j].text == b"=":
                        for k in range(j + 1, min(n, j + 1 + 3 * len(names))):
                            if tokens[k].text == name and tokens[k - 1].text != b":":
                                aliases.add(name)
                i = j
                continue
            if text == b"for":
                blocks.append(_Block("loophead", len(brackets)))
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
                blocks.append(_Block("loophead" if text == b"while" else "repeat", len(brackets)))
                f = nearest_func()
                if f is not None:
                    f.loops += 1
            elif text == b"do":
                if blocks[-1].kind == "loophead":
                    blocks[-1].kind = "loop"
                else:
                    blocks.append(_Block("do", len(brackets)))
            elif text == b"if":
                blocks.append(_Block("if", len(brackets)))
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
            ctx = next(
                (b.func.context for b in reversed(blocks) if b.func and b.func.context), None
            )
            if ctx is not None:
                where = "a timer" if ctx == "timer" else "an OnUpdate script"
                flag("send_from_timer", tok.start, f"calls {_text(text)} from {where}")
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
                or (nxt.text == b"," and _assigned_list(tokens, i))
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
        while j < n and tokens[j].text != b")":
            if tokens[j].kind == "name":
                params.append(tokens[j].text)
            j += 1
        j += 1
    return _Header(path, params, j)


def _context(brackets: Sequence[_Bracket]) -> Literal["timer", "onupdate"] | None:
    """What an anonymous function is handed to, from the call it is an
    argument of: an `OnUpdate` script, a timer, or neither."""
    if not brackets or brackets[-1].char != b"(":
        return None
    br = brackets[-1]
    if br.callee in _SCRIPT_SETTERS and br.first_arg == _ONUPDATE and br.args == 1:
        return "onupdate"
    if br.callee in _TIMER_METHODS or (
        br.qualifier is not None and br.callee in _TIMERS_OF.get(br.qualifier, ())
    ):
        return "timer"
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
                out.append(
                    HealthFlag(
                        kind="toc_file_missing",
                        file=t.file,
                        line=number,
                        detail=f"names {line.path.strip()}, which is not in the folder",
                    )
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
            for name in (*t.document.saved_variables, *t.document.saved_variables_per_character):
                own.add(name.encode("utf-8", errors="replace"))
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
