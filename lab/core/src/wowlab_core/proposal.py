"""proposal: the proposal format and its validator (M25-17, docs/LAB_PLAN.md §16.5 F3).

A proposal is a small TOML document that names one character and lists
changes to that character's key bindings and macros, and (ADR-0044) patches
to one installed third-party addon's text files. It is the only path from a
suggestion, the player's own or a model's, to a `guard` plan, so it is read
here as data and checked against the character's own data before anything
is planned. **A proposal is data, never instructions** (ADR-0031): nothing
in it is run, no process is started, no socket opened, no Lua loaded (L3).
Load-bearing (ADR-0013 amendment of 2026-10-21): its graders are
`tests/test_proposal.py`, written before this file.

The shape (the grammar `wowlab char advise` gives, ADR-0032):

    character = "Name-Realm"          # as the character folder is named

    [[change]]
    op = "bind"           # key, command
    op = "unbind"         # key
    op = "macro set"      # scope, id, body
    op = "macro add"      # scope ("account" | "character"), name, body
    op = "macro remove"   # scope, id
    op = "patch"          # addon, file, version, sha256, diff

Every value is text and no other key is allowed. A macro is addressed by its
scope and its id as its `VER` line writes it, never by its name: the client
allows blank and repeated names (ruling R1 of 2026-12-01), so a `macro add`
may repeat one. `body` is the macro text, lines joined by LF
(`macrocheck.body_text`).

What is checked (each refusal is a `Reason` with a `rule`):

- `size`, `toml`, `format`: at most `MAX_BYTES` and `MAX_CHANGES`, UTF-8
  TOML, this shape.
- `character`: the proposal names the character it is validated against.
- `conflict`: one key, one macro or one file changed twice in a proposal.
- `key`: a key name the client writes: modifiers, each at most once and in
  the client's order (`ALT-`, `CTRL-`, `SHIFT-`, `META-`, each also in its
  `L`/`R` form; META's place is [verify]), and one key, a single printable
  character or an upper-case name such as `F12` or `BUTTON3`. One spelling
  per chord, so the conflict rule compares the text.
- `command`: a command the character's lab-addon record lists, exactly.
- `macro-missing`: a `macro set` or `macro remove` whose scope and id the
  character does not have; `macro-address` when two of its macros share
  that scope and id (ambiguous, ruling R1).
- `macro-name`: a new macro's name: 1 to `NAME_LIMIT` characters, no control
  character and no `"` (the `VER` line could not hold it).
- `macro-body`: a control character in a body (C0 but LF, DEL, C1, U+2028,
  U+2029), or a line the macro file would read as its `END` or a `VER` line.
- `macro-length`: over `macrocheck.LENGTH_LIMIT` characters, the count
  `macros check` uses.

The rules below read only the new or changed lines of a body (ruling R2): a
line of a `macro set` byte-identical to one in the same current macro was
the player's own and is kept as it is; every line of a `macro add` is new.
A line over `macrocheck.LENGTH_LIMIT` is not read by them: its body is
already refused for `macro-length`.

- `unbalanced-brackets`: a command line whose `[` and `]` do not pair up
  (chat commands, `macrocheck.CHAT_COMMANDS`, are free text).
- `spell`: a spell name `macrocheck.spell_names` reads that the character's
  spellbook does not carry, compared without case; a trailing rank suffix
  (`Spell(Rank 3)`) is taken off when the whole name is not found.
- `escape`: a `|` in a line. The client reads `|` as the start of an escape
  sequence (colour, link, texture, protected string, `||`, `|n`).
- `code` (§16.5 amendment of 2026-10-21, ADR-0032 item 2): a line whose
  command is any spelling, in any client language, of the client's SCRIPT,
  CONSOLE, DUMP or TABLEINSPECT commands (`clientlists`, ruling R3), or of
  CLICK on a frame the record does not list (frame names compared exactly,
  split on ASCII white space only). A command is compared case-folded and
  upper-cased then case-folded, so a dotless `U+0131` does not hide `/script`.

A `patch` (ADR-0044), read under the `addons` folder the caller gives (the
flavor's `Interface/AddOns`), opened read-only (L1):

- `patch-path`: the addon is one plain folder name and the file one plain
  relative path (`/` separated; no `..`, `\\`, `:`, drive, control
  character, Windows device name or trailing dot or space), with a text
  extension (`TEXT_SUFFIXES`); every step of it is an entry spelled exactly
  so, none a symlink or junction, the last a regular file of UTF-8 text with
  no NUL, at most `MAX_FILE_BYTES`. The diff is one plain unified diff of
  that file: `--- ` and `+++ ` headers naming it (an `a/` or `b/` prefix
  allowed), then hunks, nothing else (no creation, deletion, rename, mode,
  binary or second file).
- `patch-addon`: the lab-addon (any case), or no folder of that name.
- `patch-version`: `version` is not a `## Version:` one of the addon's own
  TOC files gives.
- `patch-hash`: `sha256` is not the file's current digest; refused, never
  merged.
- `patch-apply`: a hunk whose old lines are not the file's lines at exactly
  the place it states (no offset, no fuzz; an insertion past the file's
  end included), or hunks out of order.
- `patch-text`: a diff holding, on any line (file and hunk headers, the
  no-newline marker, context, removed and added lines), a character a
  terminal or a browser does not show as itself: Unicode categories Cc (but
  TAB, LF, and a CR just before an LF), Cf, Zl, Zp, Co and Cn, the
  variation selectors and the Hangul fillers. So the diff the player reads
  is the bytes written (ADR-0044 (2)).

Each `(addon, file)` is claimed for the conflict rule before it is read, so
a file named again is refused without another read.

A validated patch carries the file's bytes after the patch (`after`); the
caller plans the write through `guard` (L2). This module writes nothing.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import tomllib
import unicodedata
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from wowlab_core import clientlists, labaddon, longpath, macrocheck, toc

__all__ = [
    "MAX_BYTES",
    "MAX_CHANGES",
    "MAX_FILE_BYTES",
    "NAME_LIMIT",
    "OPS",
    "RULES",
    "TEXT_SUFFIXES",
    "BindChange",
    "Change",
    "Character",
    "MacroAddChange",
    "MacroRemoveChange",
    "MacroSetChange",
    "PatchChange",
    "Reason",
    "Rule",
    "UnbindChange",
    "Verdict",
    "validate",
]

MAX_BYTES = 1 << 20  # a proposal larger than this is refused unread
MAX_FILE_BYTES = 8 << 20  # an addon file larger than this is not patched
MAX_CHANGES = 500  # a proposal listing more changes is refused unchecked
NAME_LIMIT = 16  # the macro name box's limit [verify]
TEXT_SUFFIXES = frozenset({".lua", ".xml", ".toc", ".txt"})
_KEY_LIMIT = 64
_PATH_LIMIT = 1024
_COMPONENT_LIMIT = 255

Rule = Literal[
    "toml",
    "format",
    "size",
    "character",
    "conflict",
    "key",
    "command",
    "macro-name",
    "macro-body",
    "macro-length",
    "macro-missing",
    "macro-address",
    "unbalanced-brackets",
    "spell",
    "code",
    "escape",
    "patch-path",
    "patch-addon",
    "patch-version",
    "patch-hash",
    "patch-apply",
    "patch-text",
]
RULES: tuple[Rule, ...] = (
    "toml",
    "format",
    "size",
    "character",
    "conflict",
    "key",
    "command",
    "macro-name",
    "macro-body",
    "macro-length",
    "macro-missing",
    "macro-address",
    "unbalanced-brackets",
    "spell",
    "code",
    "escape",
    "patch-path",
    "patch-addon",
    "patch-version",
    "patch-hash",
    "patch-apply",
    "patch-text",
)
Scope = Literal["account", "character"]
_SCOPES: frozenset[str] = frozenset({"account", "character"})

OPS: Mapping[str, frozenset[str]] = {
    "bind": frozenset({"key", "command"}),
    "unbind": frozenset({"key"}),
    "macro set": frozenset({"scope", "id", "body"}),
    "macro add": frozenset({"scope", "name", "body"}),
    "macro remove": frozenset({"scope", "id"}),
    "patch": frozenset({"addon", "file", "version", "sha256", "diff"}),
}
_TOP_LEVEL = frozenset({"character", "change"})

# The client commands a macro line may not add: each runs Lua or a console
# command, or prints or inspects any value (ruling R3).
_CODE_KEYS = frozenset({"SCRIPT", "CONSOLE", "DUMP", "TABLEINSPECT"})
_CLICK_KEYS = frozenset({"CLICK"})


# ─── the models ──────────────────────────────────────────────────────────────


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Character(_Model):
    """What a proposal is checked against: the character folder's name, the
    binding commands and spellbook names its lab-addon record lists, the
    frames a `/click` may name, and the account's and the character's
    macros as read."""

    name: str
    binding_commands: frozenset[str]
    spells: frozenset[str]
    frames: frozenset[str] = frozenset()
    macros: tuple[macrocheck.SourceMacro, ...] = ()


class Reason(_Model):
    """One reason a proposal is refused. `change` is the 0-based index of its
    `[[change]]` entry (None for the whole proposal); `line` is the TOML
    line for `toml`, the 1-based body line for a macro body rule, the diff
    line for a hunk, else None."""

    rule: Rule
    change: int | None
    line: int | None = None
    detail: str


class BindChange(_Model):
    op: Literal["bind"] = "bind"
    key: str
    command: str


class UnbindChange(_Model):
    op: Literal["unbind"] = "unbind"
    key: str


class MacroSetChange(_Model):
    op: Literal["macro set"] = "macro set"
    scope: Scope
    id: str
    body: str
    file: str  # the macros file, relative to the flavor folder
    name: str  # the macro's current name, kept


class MacroAddChange(_Model):
    op: Literal["macro add"] = "macro add"
    scope: Scope
    name: str
    body: str


class MacroRemoveChange(_Model):
    op: Literal["macro remove"] = "macro remove"
    scope: Scope
    id: str
    file: str


class PatchChange(_Model):
    op: Literal["patch"] = "patch"
    addon: str  # the folder under Interface/AddOns
    file: str  # the path in it, `/` separated
    version: str
    sha256: str  # the file's digest before the patch
    diff: str
    after: bytes  # the file's bytes after the patch


Change = (
    BindChange | UnbindChange | MacroSetChange | MacroAddChange | MacroRemoveChange | PatchChange
)


class Verdict(_Model):
    """`ok` with every change validated, or refused with every reason and
    nothing planned (`changes` empty)."""

    ok: bool
    reasons: tuple[Reason, ...]
    changes: tuple[Change, ...]


# ─── text helpers ────────────────────────────────────────────────────────────


def _is_control(ch: str) -> bool:
    """C0, DEL, C1 and the two Unicode line separators."""
    o = ord(ch)
    return o < 0x20 or 0x7F <= o <= 0x9F or ch in "\u2028\u2029"


def _has_control(text: str, *, allow: str = "") -> bool:
    return any(_is_control(ch) and ch not in allow for ch in text)


def _shown(text: str, limit: int = 60) -> str:
    """`text` quoted for a message: escaped, and cut at `limit` characters."""
    cut = text if len(text) <= limit else text[:limit] + "…"
    return ascii(cut) if _has_control(cut) else f'"{cut}"'


class _Reasons:
    def __init__(self) -> None:
        self.items: list[Reason] = []

    def add(self, rule: Rule, change: int | None, detail: str, line: int | None = None) -> None:
        self.items.append(Reason(rule=rule, change=change, line=line, detail=detail))


# ─── keys and commands ───────────────────────────────────────────────────────

# The modifier groups in the order the client writes them (`ALT-CTRL-X`,
# `CTRL-SHIFT-PAGEDOWN`); each at most once. Where META falls is [verify].
_MODIFIERS: tuple[tuple[str, ...], ...] = (
    ("ALT-", "LALT-", "RALT-"),
    ("CTRL-", "LCTRL-", "RCTRL-"),
    ("SHIFT-", "LSHIFT-", "RSHIFT-"),
    ("META-", "LMETA-", "RMETA-"),
)
_KEY_NAME = re.compile(r"[A-Z][A-Z0-9]{1,31}")


def _single_key(ch: str) -> bool:
    if ch in '"|' or ch.isspace() or _is_control(ch):
        return False
    if ch.isascii():
        return 0x21 <= ord(ch) <= 0x7E and not ch.islower()
    category = unicodedata.category(ch)
    return category[0] in "LNPS" and category != "Ll"


def _key_problem(key: str) -> str | None:
    if not key:
        return "the key is empty"
    if len(key) > _KEY_LIMIT:
        return f"a key name of {len(key)} characters; the client's are short names"
    rest = key
    for group in _MODIFIERS:
        for mod in group:
            if rest.startswith(mod) and len(rest) > len(mod):
                rest = rest[len(mod) :]
                break
    if len(rest) == 1 and _single_key(rest):
        return None
    if _KEY_NAME.fullmatch(rest) is not None:
        return None
    return f"{_shown(key)} is not a key name the client writes"


# ─── macro lines ─────────────────────────────────────────────────────────────

_COMMAND = re.compile(r"([/#][^\s\[\]]+)(.*)", re.DOTALL)
_CONDITIONS = re.compile(r"\s*(?:\[[^\[\]]*\]\s*)*")
_VER_LINE = re.compile(r"VER\s+[0-9]")
# A frame name ends at ASCII white space only: a name holding another space
# is a different name, never a listed one followed by more text.
_ASCII_SPACE = re.compile(r"[ \t\n\v\f\r]+")


def _command(line: str) -> tuple[str, str] | None:
    """A command line's command, as written, and the rest of the line."""
    match = _COMMAND.fullmatch(line.lstrip())
    if match is None:
        return None
    return match.group(1), match.group(2)


def _spellings(command: str) -> frozenset[str]:
    """`command` folded two ways: case-folded, and upper-cased then
    case-folded (so a dotless `U+0131` reads as `i`, as an upper-casing
    comparison would)."""
    return frozenset({command.casefold(), command.upper().casefold()})


def _unranked(name: str) -> str | None:
    """`name` without a trailing parenthesised suffix (`Spell(Rank 3)`), or
    None when it has none. Linear in the name's length."""
    text = name.rstrip()
    if not text.endswith(")"):
        return None
    opening = text.rfind("(")
    if opening < 0 or ")" in text[opening + 1 : -1]:
        return None
    return text[:opening].rstrip()


def _balanced(text: str) -> bool:
    depth = 0
    for ch in text:
        if ch == "[":
            if depth:
                return False
            depth = 1
        elif ch == "]":
            if not depth:
                return False
            depth = 0
    return depth == 0


def _slash_texts(keys: frozenset[str]) -> frozenset[str]:
    """Every text, case-folded, the client's shipped list gives for one of
    `keys`, in any language."""
    return frozenset(
        text
        for text, entries in clientlists.lists().slash.items()
        if any(e.key in keys for e in entries)
    )


class _Book:
    """The character's data, folded for lookups once per validation."""

    def __init__(self, character: Character) -> None:
        self.character = character
        self.spells = frozenset(s.casefold() for s in character.spells)
        self.code = _slash_texts(_CODE_KEYS) | {"/run", "/script", "/console", "/dump", "/tinspect"}
        self.click = _slash_texts(_CLICK_KEYS) | {"/click"}
        # By scope and id; an address two macros share is ambiguous (R1).
        self.macros: dict[tuple[str, str], macrocheck.SourceMacro] = {}
        self.shared: set[tuple[str, str]] = set()
        for m in character.macros:
            address = (m.scope, m.macro.macro_id)
            if address in self.macros:
                self.shared.add(address)
            self.macros[address] = m

    def knows_spell(self, name: str) -> bool:
        if name.casefold() in self.spells:
            return True
        base = _unranked(name)
        return base is not None and base.casefold() in self.spells

    def code_problem(self, line: str) -> str | None:
        parsed = _command(line)
        if parsed is None:
            return None
        command, rest = parsed
        spellings = _spellings(command)
        if spellings & self.code:
            return f"{_shown(command)} runs code or a console command"
        if spellings & self.click:
            for clause in rest.split(";"):
                conditions = _CONDITIONS.match(clause)
                text = clause[conditions.end() if conditions else 0 :]
                frame = [w for w in _ASCII_SPACE.split(text) if w]
                if not frame or frame[0] not in self.character.frames:
                    named = _shown(frame[0]) if frame else "no frame"
                    return f"{_shown(command)} clicks {named}, a frame the record does not list"
        return None


def _body_problems(body: str) -> list[tuple[int | None, str]]:
    out: list[tuple[int | None, str]] = []
    for k, line in enumerate(body.split("\n")):
        if _has_control(line):
            bad = next(ch for ch in line if _is_control(ch))
            out.append((k + 1, f"body line {k + 1} holds the control character U+{ord(bad):04X}"))
        stripped = line.strip()
        if stripped == "END" or _VER_LINE.match(stripped) is not None:
            out.append((k + 1, f"body line {k + 1} would be read as a record line of the file"))
    return out


def _check_lines(
    book: _Book, i: int, lines: Sequence[str], kept: frozenset[str], reasons: _Reasons
) -> None:
    """The rules that read only new or changed lines (ruling R2)."""
    for k, line in enumerate(lines):
        if line in kept or len(line) > macrocheck.LENGTH_LIMIT:
            # A line over the limit makes its body over it: `macro-length`
            # refuses it, and these rules need not read it.
            continue
        at = k + 1
        if "|" in line:
            reasons.add(
                "escape", i, f"body line {at} holds `|`, an escape sequence to the client", at
            )
        code = book.code_problem(line)
        if code is not None:
            reasons.add("code", i, f"body line {at}: {code}", at)
        parsed = _command(line)
        chat = parsed is not None and parsed[0].casefold() in macrocheck.CHAT_COMMANDS
        if parsed is not None and not chat and not _balanced(line):
            reasons.add("unbalanced-brackets", i, f"body line {at}: its [ and ] do not pair up", at)
        for name in macrocheck.spell_names(line.lstrip()):
            if not book.knows_spell(name):
                reasons.add(
                    "spell", i, f"body line {at}: {_shown(name)} is not in the spellbook", at
                )


def _check_body(book: _Book, i: int, body: str, kept: frozenset[str], reasons: _Reasons) -> None:
    for line, detail in _body_problems(body):
        reasons.add("macro-body", i, detail, line)
    if len(body) > macrocheck.LENGTH_LIMIT:
        reasons.add(
            "macro-length",
            i,
            f"the body is {len(body)} characters; the limit is {macrocheck.LENGTH_LIMIT}",
        )
    _check_lines(book, i, body.split("\n"), kept, reasons)


def _name_problem(name: str) -> tuple[Rule, str] | None:
    if not name:
        return "macro-name", "the name is empty"
    if len(name) > NAME_LIMIT:
        return "macro-name", f"the name is {len(name)} characters; the limit is {NAME_LIMIT}"
    if _has_control(name) or '"' in name:
        return "macro-name", f"the name {_shown(name)} holds a quote or a control character"
    if "|" in name:
        return "escape", f"the name {_shown(name)} holds `|`, an escape sequence to the client"
    return None


# ─── patches (ADR-0044) ──────────────────────────────────────────────────────

_HEX64 = re.compile(r"[0-9a-f]{64}")
_HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@.*", re.DOTALL)
_DEVICES = frozenset(
    {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    | {f"{d}{n}" for d in ("COM", "LPT") for n in [*"123456789", "¹", "²", "³"]}
)
_WINDOWS_FORBIDDEN = frozenset('<>:"|?*\\')


class _PatchRefusedError(Exception):
    def __init__(self, rule: Rule, detail: str, line: int | None = None) -> None:
        super().__init__(detail)
        self.rule: Rule = rule
        self.detail = detail
        self.line = line


def _component_problem(part: str) -> str | None:
    if part in ("", ".", ".."):
        return f"{_shown(part)} is not a name"
    if len(part) > _COMPONENT_LIMIT:
        return f"a name of {len(part)} characters"
    if _has_control(part) or any(ch in _WINDOWS_FORBIDDEN for ch in part) or "/" in part:
        return f"{_shown(part)} holds a separator, a reserved or a control character"
    if part[-1] in ". " or part[0] == " ":
        return f"{_shown(part)} starts with a space or ends with a dot or a space"
    if part.split(".", 1)[0].rstrip(" ").upper() in _DEVICES:
        return f"{_shown(part)} names a Windows device"
    return None


def _entry(folder: Path, name: str) -> os.DirEntry[str] | None:
    """The entry of `folder` spelled exactly `name`, or None."""
    for e in longpath.entries(folder):
        if e.name == name:
            return e
    return None


def _plain(e: os.DirEntry[str]) -> bool:
    junction = getattr(e, "is_junction", None)
    return not e.is_symlink() and not (junction is not None and junction())


def _addon_folder(addons: Path, addon: str) -> Path:
    problem = _component_problem(addon)
    if problem is not None:
        raise _PatchRefusedError("patch-path", f"the addon is not one folder name: {problem}")
    if addon.casefold() == labaddon.ADDON_NAME.casefold():
        raise _PatchRefusedError("patch-addon", "the lab-addon is never patched through a proposal")
    try:
        e = _entry(addons, addon)
    except OSError as exc:
        raise _PatchRefusedError(
            "patch-addon", f"the AddOns folder cannot be read: {exc}"
        ) from None
    if e is None:
        raise _PatchRefusedError(
            "patch-addon", f"no addon folder named {_shown(addon)} is installed"
        )
    if not _plain(e):
        raise _PatchRefusedError("patch-path", f"{_shown(addon)} is a link, not an addon folder")
    if not e.is_dir(follow_symlinks=False):
        raise _PatchRefusedError("patch-addon", f"{_shown(addon)} is not an addon folder")
    return addons / addon


def _file_parts(file: str) -> list[str]:
    if not file:
        raise _PatchRefusedError("patch-path", "the file is empty")
    if len(file) > _PATH_LIMIT:
        raise _PatchRefusedError("patch-path", f"a path of {len(file)} characters")
    if file.startswith("/") or "\\" in file or ":" in file:
        raise _PatchRefusedError(
            "patch-path", f"{_shown(file)} is not a path inside the addon folder"
        )
    parts = file.split("/")
    for part in parts:
        problem = _component_problem(part)
        if problem is not None:
            raise _PatchRefusedError("patch-path", f"{_shown(file)}: {problem}")
    suffix = Path(parts[-1]).suffix.casefold()
    if suffix not in TEXT_SUFFIXES:
        raise _PatchRefusedError(
            "patch-path", f"{_shown(file)} is not a text file ({', '.join(sorted(TEXT_SUFFIXES))})"
        )
    return parts


def _read_target(folder: Path, parts: list[str], file: str) -> bytes:
    """The file's bytes, every step spelled exactly so and none a link."""
    here = folder
    for k, part in enumerate(parts):
        try:
            e = _entry(here, part)
        except OSError as exc:
            raise _PatchRefusedError(
                "patch-path", f"{_shown(file)} cannot be read: {exc}"
            ) from None
        if e is None:
            raise _PatchRefusedError("patch-path", f"the addon has no {_shown(file)}")
        if not _plain(e):
            raise _PatchRefusedError("patch-path", f"{_shown(file)} goes through a link")
        last = k == len(parts) - 1
        if not last and not e.is_dir(follow_symlinks=False):
            raise _PatchRefusedError("patch-path", f"{_shown(file)} is not a file in the addon")
        if last and not e.is_file(follow_symlinks=False):
            raise _PatchRefusedError("patch-path", f"{_shown(file)} is not a regular file")
        here = here / part
    # Opened read-only (L1). What is read is only compared with the hash and
    # patched in memory; `guard` checks the path again when it writes.
    try:
        with longpath.open_read(here) as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise _PatchRefusedError("patch-path", f"{_shown(file)} is not a regular file")
            data = handle.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        raise _PatchRefusedError("patch-path", f"{_shown(file)} cannot be read: {exc}") from None
    if len(data) > MAX_FILE_BYTES:
        raise _PatchRefusedError(
            "patch-path", f"{_shown(file)} is larger than {MAX_FILE_BYTES} bytes"
        )
    if b"\x00" in data:
        raise _PatchRefusedError("patch-path", f"{_shown(file)} holds a NUL byte: not a text file")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise _PatchRefusedError("patch-path", f"{_shown(file)} is not UTF-8 text") from None
    return data


def _toc_versions(folder: Path, addon: str) -> set[str]:
    """`## Version:` of every TOC of the addon's own name (`Name.toc`,
    `Name_<suffix>.toc`, `Name-<suffix>.toc`); no flavor is named (L6)."""
    stem = addon.casefold()
    found: set[str] = set()
    for e in longpath.entries(folder):
        name = e.name.casefold()
        if not name.endswith(".toc") or not _plain(e) or not e.is_file(follow_symlinks=False):
            continue
        base = name[: -len(".toc")]
        if base != stem and not base.startswith((stem + "_", stem + "-")):
            continue
        try:
            version = toc.read_toc(folder / e.name, oversized="header").get("Version")
        except (OSError, ValueError):
            continue
        if version is not None:
            found.add(version)
    return found


def _split_lines(text: str) -> list[str]:
    """`text` cut after each LF, endings kept (and only LF: a CR stays in its
    line)."""
    lines = text.split("\n")
    out = [line + "\n" for line in lines[:-1]]
    if lines[-1]:
        out.append(lines[-1])
    return out


def _header_name(line: str, mark: str, prefix: str, file: str) -> None:
    if not line.startswith(mark):
        raise _PatchRefusedError(
            "format", f"the diff does not start with its {mark.strip()} header"
        )
    name = line[len(mark) :].rstrip("\n").split("\t", 1)[0]
    if name.startswith(prefix):
        name = name[len(prefix) :]
    if name != file:
        raise _PatchRefusedError(
            "patch-path", f"the diff's {mark.strip()} header names {_shown(name)}, not the file"
        )


_Hunk = tuple[int, list[str], list[str], int]  # old start (0-based), old, new, diff line

# What a diff may not hold anywhere (headers, hunk headers, markers, every
# kind of hunk line): a character a terminal or a browser does not show as
# itself, so the diff the player reads would differ from the bytes written
# (ADR-0044 (2)). By Unicode category: Cc (but TAB, LF, and a CR just before
# an LF, as a CRLF file has), Cf, Zl, Zp, Co and Cn; and the variation
# selectors and Hangul fillers, which show as nothing though their category
# does not say so.
_HIDDEN_CATEGORIES = frozenset({"Cc", "Cf", "Zl", "Zp", "Co", "Cn"})
_HIDDEN_EXTRA = frozenset(
    {chr(c) for c in range(0xFE00, 0xFE10)}
    | {chr(c) for c in range(0xE0100, 0xE01F0)}
    | {chr(c) for c in (0x115F, 0x1160, 0x3164, 0xFFA0)}
)
_ASCII_HIDDEN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]|\r(?!\n)")


def _hidden_at(text: str) -> int | None:
    """The index of the first hidden character in `text`, or None."""
    found = _ASCII_HIDDEN.search(text)
    first = found.start() if found is not None else None
    if not text.isascii():
        for k, ch in enumerate(text):
            if first is not None and k >= first:
                break
            if ord(ch) > 0x7F and (
                ch in _HIDDEN_EXTRA or unicodedata.category(ch) in _HIDDEN_CATEGORIES
            ):
                return k
    return first


def _check_text(diff: str) -> None:
    """Refuse a diff holding a hidden character anywhere (`patch-text`)."""
    k = _hidden_at(diff)
    if k is not None:
        line = diff.count("\n", 0, k) + 1
        raise _PatchRefusedError(
            "patch-text",
            f"diff line {line} holds the hidden character U+{ord(diff[k]):04X}",
            line,
        )


def _hunks(diff: str, file: str) -> list[_Hunk]:
    _check_text(diff)
    lines = _split_lines(diff)
    if len(lines) < 3:
        raise _PatchRefusedError("format", "the diff is not a unified diff of one file")
    _header_name(lines[0], "--- ", "a/", file)
    _header_name(lines[1], "+++ ", "b/", file)
    hunks: list[_Hunk] = []
    k = 2
    while k < len(lines):
        match = _HUNK.fullmatch(lines[k])
        if match is None:
            raise _PatchRefusedError(
                "format", f"diff line {k + 1} is not a hunk header: one file, hunks only", k + 1
            )
        at = k + 1
        old_start = int(match.group(1))
        old_count = int(match.group(2)) if match.group(2) is not None else 1
        new_count = int(match.group(4)) if match.group(4) is not None else 1
        if old_count == 0 and new_count == 0:
            raise _PatchRefusedError("format", f"diff line {at}: an empty hunk", at)
        k += 1
        body: list[tuple[str, str]] = []
        old_seen = new_seen = 0
        while old_seen < old_count or new_seen < new_count:
            if k >= len(lines):
                raise _PatchRefusedError("format", f"the hunk at diff line {at} ends early", at)
            line = lines[k]
            kind, text = line[:1], line[1:]
            if kind not in (" ", "-", "+"):
                raise _PatchRefusedError("format", f"diff line {k + 1} is not a hunk line", k + 1)
            if kind in " -":
                old_seen += 1
            if kind in " +":
                new_seen += 1
            if old_seen > old_count or new_seen > new_count:
                raise _PatchRefusedError(
                    "format", f"the hunk at diff line {at} miscounts its lines", at
                )
            body.append((kind, text))
            k += 1
            if k < len(lines) and lines[k].startswith("\\"):
                if not text.endswith("\n"):
                    raise _PatchRefusedError("format", f"diff line {k + 1} is out of place", k + 1)
                body[-1] = (kind, text[:-1])
                k += 1
        old = [t for kind, t in body if kind in " -"]
        new = [t for kind, t in body if kind in " +"]
        start = old_start if old_count == 0 else old_start - 1
        if start < 0:
            raise _PatchRefusedError("format", f"diff line {at}: a hunk before the first line", at)
        hunks.append((start, old, new, at))
    if not hunks:
        raise _PatchRefusedError("format", "the diff has no hunk")
    return hunks


def _apply(data: bytes, hunks: list[_Hunk]) -> bytes:
    """`data` with `hunks` applied exactly at their stated lines."""
    lines = _split_lines(data.decode("utf-8"))
    out: list[str] = []
    pos = 0
    for start, old, new, at in hunks:
        if start < pos:
            raise _PatchRefusedError(
                "patch-apply", f"the hunk at diff line {at} overlaps or is out of order", at
            )
        if start > len(lines) or lines[start : start + len(old)] != old:
            raise _PatchRefusedError(
                "patch-apply",
                f"the hunk at diff line {at} does not match the file at line {start + 1}",
                at,
            )
        out.extend(lines[pos:start])
        out.extend(new)
        pos = start + len(old)
    out.extend(lines[pos:])
    for k, line in enumerate(out[:-1]):
        if not line.endswith("\n"):
            raise _PatchRefusedError(
                "patch-apply", f"the result's line {k + 1} would lose its break"
            )
    after = "".join(out).encode("utf-8")
    if b"\x00" in after:
        raise _PatchRefusedError("patch-apply", "the result would hold a NUL byte")
    if len(after) > MAX_FILE_BYTES:
        raise _PatchRefusedError("patch-apply", f"the result is larger than {MAX_FILE_BYTES} bytes")
    return after


def _patch(fields: Mapping[str, str], addons: Path | None) -> PatchChange:
    addon, file = fields["addon"], fields["file"]
    if addons is None:
        raise _PatchRefusedError("patch-path", "no AddOns folder was given to read the addon from")
    folder = _addon_folder(addons, addon)
    parts = _file_parts(file)
    try:
        versions = _toc_versions(folder, addon)
    except OSError as exc:
        raise _PatchRefusedError("patch-addon", f"the addon folder cannot be read: {exc}") from None
    if fields["version"] not in versions:
        said = ", ".join(_shown(v) for v in sorted(versions)) or "no version"
        raise _PatchRefusedError(
            "patch-version", f"the patch is for {_shown(fields['version'])}; the TOC says {said}"
        )
    sha = fields["sha256"]
    if _HEX64.fullmatch(sha) is None:
        raise _PatchRefusedError("patch-hash", "sha256 is not a lower-case hex SHA-256 digest")
    # The file first: a target that is not a plain text file is refused for
    # that, whatever its diff holds.
    data = _read_target(folder, parts, file)
    hunks = _hunks(fields["diff"], file)
    if hashlib.sha256(data).hexdigest() != sha:
        raise _PatchRefusedError(
            "patch-hash", f"{_shown(file)} is not the file the patch was written for: it changed"
        )
    return PatchChange(
        addon=addon,
        file=file,
        version=fields["version"],
        sha256=sha,
        diff=fields["diff"],
        after=_apply(data, hunks),
    )


# ─── the document ────────────────────────────────────────────────────────────

_TOML_LINE = re.compile(r"at line (\d+)")


def _read(data: bytes, reasons: _Reasons) -> dict[str, object] | None:
    if len(data) > MAX_BYTES:
        reasons.add("size", None, f"the proposal is {len(data)} bytes; the limit is {MAX_BYTES}")
        return None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        reasons.add("toml", None, f"not UTF-8 text (byte {exc.start})")
        return None
    text = text.removeprefix("﻿")
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        found = _TOML_LINE.search(str(exc))
        line = int(found.group(1)) if found else None
        reasons.add("toml", None, f"not readable as TOML: {exc}", line)
    except RecursionError:
        reasons.add("toml", None, "not readable as TOML: nested too deeply")
    except (ValueError, MemoryError) as exc:
        reasons.add("toml", None, f"not readable as TOML: {type(exc).__name__}")
    return None


def _changes(doc: Mapping[str, object], reasons: _Reasons) -> list[tuple[int, dict[str, str]]]:
    """Each `[[change]]` entry of the right shape, with its index."""
    unknown = sorted(set(doc) - _TOP_LEVEL)
    if unknown:
        reasons.add("format", None, f"unknown top-level keys: {', '.join(map(_shown, unknown))}")
    if "character" not in doc:
        reasons.add("format", None, "the proposal names no character")
    elif not isinstance(doc["character"], str):
        reasons.add("format", None, "character is not text")
    raw = doc.get("change")
    if raw is None:
        reasons.add("format", None, "the proposal lists no change")
        return []
    if not isinstance(raw, list) or not all(isinstance(c, dict) for c in raw):
        reasons.add("format", None, "change is not an array of [[change]] tables")
        return []
    if not raw:
        reasons.add("format", None, "the proposal lists no change")
    if len(raw) > MAX_CHANGES:
        reasons.add(
            "size", None, f"the proposal lists {len(raw)} changes; the limit is {MAX_CHANGES}"
        )
        return []
    out: list[tuple[int, dict[str, str]]] = []
    for i, entry in enumerate(raw):
        op = entry.get("op")
        if not isinstance(op, str) or op not in OPS:
            shown = _shown(op) if isinstance(op, str) else "no op"
            reasons.add("format", i, f"{shown} is not an op ({', '.join(OPS)})")
            continue
        fields = set(entry) - {"op"}
        missing, extra = sorted(OPS[op] - fields), sorted(fields - OPS[op])
        if missing or extra:
            said = [f"missing {', '.join(missing)}"] if missing else []
            said += [f"unknown {', '.join(map(_shown, extra))}"] if extra else []
            reasons.add("format", i, f"{op}: {'; '.join(said)}")
            continue
        not_text = sorted(k for k in OPS[op] if not isinstance(entry[k], str))
        if not_text:
            reasons.add("format", i, f"{op}: not text: {', '.join(not_text)}")
            continue
        if "scope" in entry and entry["scope"] not in _SCOPES:
            reasons.add("format", i, f"{_shown(entry['scope'])} is not account or character")
            continue
        out.append((i, {k: str(v) for k, v in entry.items()}))
    return out


def _one(
    book: _Book,
    i: int,
    f: Mapping[str, str],
    addons: Path | None,
    seen: dict[tuple[str, ...], int],
    reasons: _Reasons,
) -> Change | None:
    op = f["op"]
    before = len(reasons.items)

    def claim(target: tuple[str, ...], what: str) -> None:
        if target in seen:
            reasons.add("conflict", i, f"{what} is changed by change {seen[target]} as well")
        else:
            seen[target] = i

    if op in ("bind", "unbind"):
        problem = _key_problem(f["key"])
        if problem is not None:
            reasons.add("key", i, problem)
        else:
            claim(("key", f["key"]), f"the key {f['key']}")
        if op == "bind" and f["command"] not in book.character.binding_commands:
            reasons.add(
                "command",
                i,
                f"{_shown(f['command'])} is not a binding command the character's record lists",
            )
        if len(reasons.items) > before:
            return None
        if op == "bind":
            return BindChange(key=f["key"], command=f["command"])
        return UnbindChange(key=f["key"])

    if op == "patch":
        # Claimed before anything is read, so a file named again is refused
        # without being read again.
        claim(("patch", f["addon"].casefold(), f["file"].casefold()), f"{f['addon']}/{f['file']}")
        if len(reasons.items) > before:
            return None
        try:
            return _patch(f, addons)
        except _PatchRefusedError as refused:
            reasons.add(refused.rule, i, refused.detail, refused.line)
            return None

    scope: Scope = "account" if f["scope"] == "account" else "character"
    if op == "macro add":
        named = _name_problem(f["name"])
        if named is not None:
            reasons.add(named[0], i, named[1])
        _check_body(book, i, f["body"], frozenset(), reasons)
        if len(reasons.items) > before:
            return None
        return MacroAddChange(scope=scope, name=f["name"], body=f["body"])

    current = book.macros.get((scope, f["id"]))
    if current is None:
        reasons.add("macro-missing", i, f"no {scope} macro has the id {_shown(f['id'])}")
        return None
    if (scope, f["id"]) in book.shared:
        reasons.add(
            "macro-address",
            i,
            f"more than one {scope} macro has the id {_shown(f['id'])}: the address is ambiguous",
        )
        return None
    claim(("macro", scope, f["id"]), f"the {scope} macro {f['id']}")
    if op == "macro remove":
        if len(reasons.items) > before:
            return None
        return MacroRemoveChange(scope=scope, id=f["id"], file=current.file)
    kept = frozenset(current.macro.body_lines)
    _check_body(book, i, f["body"], kept, reasons)
    if len(reasons.items) > before:
        return None
    return MacroSetChange(
        scope=scope, id=f["id"], body=f["body"], file=current.file, name=current.macro.name
    )


def validate(data: bytes, character: Character, *, addons: Path | None = None) -> Verdict:
    """Read `data` as a proposal and check every change against `character`
    (and, for a `patch`, the addons under `addons`). Never raises on any
    input bytes: an unreadable proposal is a refusal like any other."""
    reasons = _Reasons()
    changes: list[Change] = []
    doc = _read(data, reasons)
    if doc is not None:
        entries = _changes(doc, reasons)
        name = doc.get("character")
        if isinstance(name, str) and name != character.name:
            reasons.add(
                "character",
                None,
                f"the proposal is for {_shown(name)}, not {_shown(character.name)}",
            )
        book = _Book(character)
        seen: dict[tuple[str, ...], int] = {}
        for i, fields in entries:
            try:
                change = _one(book, i, fields, addons, seen, reasons)
            except (OSError, ValueError, RecursionError) as exc:
                # Never a raise: a change that could not be checked is refused.
                reasons.add("format", i, f"could not be checked: {type(exc).__name__}")
                continue
            if change is not None:
                changes.append(change)
    if reasons.items:
        return Verdict(ok=False, reasons=tuple(reasons.items), changes=())
    return Verdict(ok=True, reasons=(), changes=tuple(changes))
