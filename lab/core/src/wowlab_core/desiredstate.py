"""desiredstate: one character's settings as a desired-state file (M25-37).

wow-as-code (`docs/LAB_IDEAS.md`, picked 2026-12-01). A desired-state file is
a small TOML document, the Lab's data format: the machine-wide CVars of
`WTF/Config.wtf`, the key bindings of the account's and the character's
`bindings-cache.wtf`, the macros of the account's and the character's
`macros-cache.txt`, and the addon states of the character's `AddOns.txt`.
`wowlab state import` writes the current state as one (`capture`, then
`to_toml`); `wowlab state plan` reads it back (`from_toml`) and lists where
the install now differs (`drift`). Applying a file is a later ticket.

The file manages what it lists. A CVar, key, macro or addon the file does not
name is not drift; it is counted as unlisted. Deleting a line from the file
stops managing that setting, it does not ask for it to be removed.

**The writer.** The standard library reads TOML (`tomllib`) and does not
write it, so `to_toml` is a small writer for this file's flat shape only:
top-level strings and one integer, tables of string to string, and arrays of
tables of strings. Every key and every value is a quoted basic string; a
control character and every Unicode format or separator character (Cf, Zl,
Zp) is written as an escape, so nothing read from an install reaches a text
editor or a terminal as a control sequence. A value that is not Unicode text
(a WTF line holding bytes that are not UTF-8, kept by the parsers as lone
surrogates, L4) cannot be held by TOML: `capture` leaves that setting out and
says which.

Nothing here opens an install. `write` writes only the desired-state file,
under the user data directory or at a path the player names, and refuses a
path inside an install (`lookstore.refuse_install`, L1).
"""

from __future__ import annotations

import errno
import os
import tomllib
import unicodedata
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Literal

import platformdirs
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationError,
    field_validator,
)

from wowlab_core import snapshot, wtfconfig
from wowlab_core.errors import WowlabError
from wowlab_core.lookstore import refuse_install
from wowlab_core.snapshot import make_private_dirs

__all__ = [
    "MAX_KEY_DOTS",
    "MAX_STATE_BYTES",
    "MAX_STATE_FILES",
    "SECTIONS",
    "STATE_FORMAT",
    "STATE_VERSION",
    "Capture",
    "DesiredState",
    "Drift",
    "DriftItem",
    "Section",
    "Skipped",
    "StateExistsError",
    "StateFileError",
    "StateMacro",
    "capture",
    "default_dir",
    "default_path",
    "drift",
    "from_toml",
    "list_files",
    "macro_label",
    "read_file",
    "to_toml",
    "write",
]

STATE_FORMAT: Literal["wowlab-desired-state"] = "wowlab-desired-state"
STATE_VERSION: Literal[1] = 1
#: The largest desired-state file read or written. A real character's is a
#: few tens of kilobytes (the 70888 capture's: about 10 KB).
MAX_STATE_BYTES = 1024 * 1024
#: The most `.` a line may hold outside strings and comments: a key of more
#: parts slows `tomllib` sharply (a 40,000-part key took 15 s), and this
#: file's keys have none (every key is quoted).
MAX_KEY_DOTS = 16
#: The most desired-state files `list_files` reads from the store folder.
MAX_STATE_FILES = 500
_SUFFIX = ".toml"
_WHAT = "desired-state files"
_DEPTH = 4  # <flavor>/<account>/<realm folder>/<character>.toml

Section = Literal[
    "cvars",
    "account_bindings",
    "character_bindings",
    "addons",
    "account_macros",
    "character_macros",
]
#: The sections, in the order the file holds them and the plan lists them.
SECTIONS: tuple[Section, ...] = (
    "cvars",
    "account_bindings",
    "character_bindings",
    "addons",
    "account_macros",
    "character_macros",
)
_TABLES: tuple[Section, ...] = SECTIONS[:4]
_MACRO_SECTIONS: tuple[Section, ...] = SECTIONS[4:]

# errno values meaning "this filesystem cannot make a hard link"
_NO_HARD_LINKS = frozenset(
    code
    for code in (
        getattr(errno, "EPERM", None),
        getattr(errno, "EOPNOTSUPP", None),
        getattr(errno, "ENOTSUP", None),
        getattr(errno, "EXDEV", None),
        getattr(errno, "EMLINK", None),
    )
    if code is not None
)


class StateFileError(WowlabError):
    """A desired-state file cannot be read, parsed or written."""


class StateExistsError(StateFileError):
    """The file to write is there already and replacing it was not asked for."""

    exit_code = 3


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class StateMacro(_Model):
    """One macro. `id` is the record's id in `macros-cache.txt` (the `VER`
    line's second field), which is what a macro is matched by: in the real
    captures every macro's name is `" "`, one space, so names do not tell
    macros apart. Whether the client gives a deleted macro's id to a new
    one is **[verify]**: if it does, a file may match a different macro of
    the same id. `body` is the macro's lines joined by LF, with no final
    break, the text the client shows **[verify]** (`wtfconfig.Macro`)."""

    id: str = Field(min_length=1)
    name: str
    icon: str
    body: str


class Skipped(_Model):
    """A setting `capture` left out, and why."""

    section: Section
    name: str  # as the file spells it, with any byte that is not UTF-8 escaped
    reason: str


def _fold(name: str) -> str:
    return wtfconfig.fold_name(name)


class DesiredState(_Model):
    """A desired-state file, as read or about to be written.

    `cvars` and `addons` are compared without ASCII case, as the client's
    file parsers compare them (`wtfconfig.fold_name`), so two names that
    fold alike are refused. Keys and macro ids compare exactly."""

    format: Literal["wowlab-desired-state"] = STATE_FORMAT
    version: Literal[1] = STATE_VERSION
    flavor: str = Field(min_length=1)  # the flavor folder, as discovered (L6)
    account: str = Field(min_length=1)  # the account folder under WTF/Account/
    character: str = Field(min_length=3)  # "<realm folder>/<character folder>"
    # The flavor's product code from its .flavor.info, as discovered when
    # the file was written (L6); it names the flavor when its folder is
    # renamed (a beta folder is renamed at launch). None: not recorded.
    product: str | None = None
    # When `state import` wrote the file (UTC, ISO 8601), not when the game
    # last wrote its own files.
    imported_at: str | None = None
    cvars: dict[str, str] = {}
    account_bindings: dict[str, str] = {}
    character_bindings: dict[str, str] = {}
    addons: dict[str, str] = {}
    account_macros: list[StateMacro] = []
    character_macros: list[StateMacro] = []

    @field_validator("character")
    @classmethod
    def _realm_and_character(cls, value: str) -> str:
        realm, sep, folder = value.rpartition("/")
        if not sep or not realm or not folder:
            raise ValueError("is not <realm folder>/<character folder>")
        return value

    @field_validator("cvars", "addons")
    @classmethod
    def _no_folded_twins(cls, value: dict[str, str]) -> dict[str, str]:
        seen: dict[str, str] = {}
        for name in value:
            twin = seen.setdefault(_fold(name), name)
            if twin != name:
                raise ValueError(f"{twin!r} and {name!r} are the same name without case")
        return value

    @field_validator("account_macros", "character_macros")
    @classmethod
    def _unique_ids(cls, value: list[StateMacro]) -> list[StateMacro]:
        ids = [m.id for m in value]
        twins = sorted({i for i in ids if ids.count(i) > 1})
        if twins:
            raise ValueError(f"macro id {twins[0]!r} is listed more than once")
        return value

    # The settings `capture` saw in the game's files but could not keep
    # (`Skipped`), by section and compared name: `drift` reports them as
    # withheld, never as missing. Never read from or written to a file.
    _withheld: dict[str, dict[str, Skipped]] = PrivateAttr(default_factory=dict)

    def count(self, section: Section) -> int:
        return len(getattr(self, section))

    def withheld(self, section: Section, name: str) -> Skipped | None:
        """The setting `capture` left out under this name, if any."""
        key = _fold(name) if section in ("cvars", "addons") else name
        return self._withheld.get(section, {}).get(key)


# ─── capture: what the install says now ─────────────────────────────────────


class Capture(_Model):
    state: DesiredState
    skipped: list[Skipped]


_NOT_TEXT = "it holds bytes that are not UTF-8 text, which a TOML file cannot hold"
_INCOMPLETE = "the file ends before this macro's END line"


def _is_text(*values: str) -> bool:
    try:
        for value in values:
            value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _shown(name: str) -> str:
    return name.encode("utf-8", "surrogateescape").decode("utf-8", "backslashreplace")


_Withheld = dict[str, dict[str, Skipped]]


def _macros(
    doc: wtfconfig.MacrosDocument | None,
    section: Section,
    skipped: list[Skipped],
    withheld: _Withheld,
) -> list[StateMacro]:
    out: dict[str, StateMacro] = {}
    held = withheld.setdefault(section, {})
    for m in doc.macros if doc is not None else ():
        body = "\n".join(m.body_lines)
        why = (
            _INCOMPLETE
            if not m.complete
            else _NOT_TEXT
            if not _is_text(m.macro_id, m.name, m.icon, body)
            else None
        )
        if why is not None:
            item = Skipped(section=section, name=_shown(m.macro_id), reason=why)
            skipped.append(item)
            held[m.macro_id] = item
            out.pop(m.macro_id, None)
        else:
            # A file that repeats an id: the last record, as for a key.
            out[m.macro_id] = StateMacro(id=m.macro_id, name=m.name, icon=m.icon, body=body)
            held.pop(m.macro_id, None)
    return list(out.values())


def _pairs(
    entries: Iterable[tuple[str, str]],
    section: Section,
    skipped: list[Skipped],
    withheld: _Withheld,
    *,
    fold: bool,
) -> dict[str, str]:
    """Each name's last value (a file that sets one twice means its last
    line), under the spelling of its first line; folded names when `fold`."""
    spelling: dict[str, str] = {}
    value_of: dict[str, str] = {}
    bad: set[str] = set()
    for name, value in entries:
        key = _fold(name) if fold else name
        spelling.setdefault(key, name)
        if _is_text(name, value):
            value_of[key] = value
            bad.discard(key)
        else:
            value_of.pop(key, None)
            bad.add(key)
    held = withheld.setdefault(section, {})
    for key in sorted(bad, key=list(spelling).index):
        item = Skipped(section=section, name=_shown(spelling[key]), reason=_NOT_TEXT)
        skipped.append(item)
        held[key] = item
    return {spelling[k]: v for k, v in value_of.items() if k not in bad}


def capture(
    *,
    flavor: str,
    account: str,
    character: str,
    config: wtfconfig.ConfigDocument | None,
    account_bindings: wtfconfig.BindingsDocument | None,
    character_bindings: wtfconfig.BindingsDocument | None,
    addons: wtfconfig.AddonsDocument | None,
    account_macros: wtfconfig.MacrosDocument | None,
    character_macros: wtfconfig.MacrosDocument | None,
    product: str | None = None,
    imported_at: str | None = None,
) -> Capture:
    """The state the parsed files hold, as a desired-state document. A file
    that is not there (None) gives an empty section. A setting TOML cannot
    hold is left out, listed in `skipped`, and kept on the document as
    withheld, so `drift` never reports it as missing from the game."""
    skipped: list[Skipped] = []
    withheld: _Withheld = {}
    state = DesiredState(
        flavor=flavor,
        account=account,
        character=character,
        product=product,
        imported_at=imported_at,
        cvars=_pairs(
            ((c.name, c.value) for c in (config.cvars if config else ())),
            "cvars",
            skipped,
            withheld,
            fold=True,
        ),
        account_bindings=_pairs(
            ((b.key, b.action) for b in (account_bindings.bindings if account_bindings else ())),
            "account_bindings",
            skipped,
            withheld,
            fold=False,
        ),
        character_bindings=_pairs(
            (
                (b.key, b.action)
                for b in (character_bindings.bindings if character_bindings else ())
            ),
            "character_bindings",
            skipped,
            withheld,
            fold=False,
        ),
        addons=_pairs(
            ((s.name, s.state) for s in (addons.states if addons else ())),
            "addons",
            skipped,
            withheld,
            fold=True,
        ),
        account_macros=_macros(account_macros, "account_macros", skipped, withheld),
        character_macros=_macros(character_macros, "character_macros", skipped, withheld),
    )
    state._withheld = {k: v for k, v in withheld.items() if v}
    return Capture(state=state, skipped=skipped)


# ─── the TOML writer, for this file's flat shape ────────────────────────────

_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\b": "\\b",
    "\t": "\\t",
    "\n": "\\n",
    "\f": "\\f",
    "\r": "\\r",
}


def _quote(text: str) -> str:
    """`text` as a TOML basic string. Raises `ValueError` on a lone
    surrogate (bytes that were not UTF-8), which TOML cannot hold."""
    out = ['"']
    for ch in text:
        code = ord(ch)
        if ch in _ESCAPES:
            out.append(_ESCAPES[ch])
        elif 0xD800 <= code <= 0xDFFF:
            raise ValueError("a lone surrogate is not Unicode text")
        elif code < 0x20 or code == 0x7F or unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp"):
            out.append(f"\\u{code:04X}" if code <= 0xFFFF else f"\\U{code:08X}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


_HEADER = (
    "# wowlab desired state: one character's settings (wowlab state import).",
    "# `wowlab state plan` lists where the game's files differ from this file.",
    "# The file manages what it lists: remove a line to stop managing that setting.",
)
_COMMENTS: Mapping[Section, str] = {
    "cvars": (
        "# The CVars this computer's WTF/Config.wtf holds for every character of this flavor."
    ),
    "account_bindings": "# The account's key bindings (bindings-cache.wtf).",
    "character_bindings": (
        "# This character's own key bindings, used when character-specific key bindings are on."
    ),
    "addons": "# The addons this character folder's AddOns.txt turns on (or off).",
    "account_macros": "# The account's macros (macros-cache.txt), matched by id.",
    "character_macros": "# This character's macros (macros-cache.txt), matched by id.",
}


def to_toml(state: DesiredState) -> str:
    """The document as TOML text, which `from_toml` reads back to an equal
    document. Raises `ValueError` for text TOML cannot hold."""
    lines = [*_HEADER, ""]
    lines.append(f"format = {_quote(state.format)}")
    lines.append(f"version = {state.version}")
    lines.append(f"flavor = {_quote(state.flavor)}")
    lines.append(f"account = {_quote(state.account)}")
    lines.append(f"character = {_quote(state.character)}")
    if state.product is not None:
        lines.append(f"product = {_quote(state.product)}")
    if state.imported_at is not None:
        lines.append(f"imported_at = {_quote(state.imported_at)}")
    for section in _TABLES:
        table: dict[str, str] = getattr(state, section)
        lines += ["", _COMMENTS[section], f"[{section}]"]
        lines += [f"{_quote(k)} = {_quote(v)}" for k, v in table.items()]
    for section in _MACRO_SECTIONS:
        macros: list[StateMacro] = getattr(state, section)
        lines += ["", _COMMENTS[section]]
        if not macros:
            lines.append("# (none)")
        for m in macros:
            lines += [
                f"[[{section}]]",
                f"id = {_quote(m.id)}",
                f"name = {_quote(m.name)}",
                f"icon = {_quote(m.icon)}",
                f"body = {_quote(m.body)}",
            ]
    return "\n".join(lines) + "\n"


def _problem(exc: ValidationError) -> str:
    first = exc.errors()[0]
    where = ".".join(str(p) for p in first["loc"]) or "(top level)"
    return f"{exc.error_count()} problem(s); first at {where}: {first['msg']}"


_MULTI_LINE = "uses a multi-line string, which wowlab's files never hold"
_TOO_MANY_PARTS = "has a key with too many parts"


def _prescan(text: str) -> tuple[str, int] | None:
    """What makes `text` unfit for `tomllib`, and the 1-based line, or None.

    A plain scanner, linear in the text. `"..."` (with its backslash
    escapes) and `'...'` end at their quote or at the line's end, and `#`
    starts a comment to the line's end. Three quotes of either kind outside
    a string open a multi-line string, which `to_toml` never writes: it is
    refused, so no stray quote after one can hide the rest of a line from
    the count (security review). A line holding more than `MAX_KEY_DOTS`
    dots outside strings and comments is refused too: `tomllib` slows
    sharply on a key of many parts."""
    line = 1
    dots = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "\n":
            line += 1
            dots = 0
            i += 1
        elif ch == "#":
            end = text.find("\n", i)
            i = n if end < 0 else end
        elif text.startswith('"""', i) or text.startswith("'''", i):
            return _MULTI_LINE, line
        elif ch in "\"'":
            j = i + 1
            while j < n and text[j] != ch and text[j] != "\n":
                j += 2 if ch == '"' and text[j] == "\\" else 1
            i = j + 1 if j < n and text[j] == ch else j
        else:
            if ch == ".":
                dots += 1
                if dots > MAX_KEY_DOTS:
                    return _TOO_MANY_PARTS, line
            i += 1
    return None


def from_toml(text: str, where: str = "the text") -> DesiredState:
    """Read a desired-state document. Raises `StateFileError` with the first
    problem when the text is not TOML or not this file's shape. A file over
    `MAX_STATE_BYTES`, with a key of more parts than `MAX_KEY_DOTS`
    allows, or with a multi-line string, is refused before `tomllib` reads
    it (security review)."""
    if len(text.encode("utf-8", "surrogatepass")) > MAX_STATE_BYTES:
        raise StateFileError(f"{where} is over the {MAX_STATE_BYTES}-byte limit")
    unfit = _prescan(text)
    if unfit is not None:
        raise StateFileError(f"{where} {unfit[0]} (line {unfit[1]})")
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise StateFileError(f"{where} is not TOML: {exc}") from None
    except RecursionError:
        raise StateFileError(f"{where} is not TOML wowlab reads: it nests too deeply") from None
    if data.get("format") != STATE_FORMAT:
        raise StateFileError(f'{where} is not a desired-state file (no format = "{STATE_FORMAT}")')
    if data.get("version") != STATE_VERSION:
        raise StateFileError(
            f"{where} is version {data.get('version')!r}; this wowlab reads version {STATE_VERSION}"
        )
    try:
        return DesiredState.model_validate(data)
    except ValidationError as exc:
        raise StateFileError(f"{where} is not a desired-state file ({_problem(exc)})") from None


# ─── drift ───────────────────────────────────────────────────────────────────


class DriftItem(_Model):
    """One setting the file names that the install does not have as named.
    `want` is the file's value; `have` the install's, None when the install
    does not have the setting at all. For a macro, `field` names which of
    its parts differs (`name`, `icon` or `body`), and is None when the
    install has no macro of that id."""

    section: Section
    name: str  # the CVar, key, addon or macro id, as the file spells it
    field: Literal["name", "icon", "body"] | None = None
    want: str
    have: str | None
    # A macro's words for a player: its name when it is not blank, else the
    # first line of its body (the file's); None for any other setting.
    label: str | None = None
    # A key binding's set: whether the character uses it (the lab-addon
    # record's binding set); None when unknown or not a key binding.
    in_use: bool | None = None


class Drift(_Model):
    items: list[DriftItem]
    # Settings the file lists that the game has but `capture` could not
    # read as text: not compared, never reported as missing.
    withheld: list[Skipped]
    # Per section, the settings the install has that the file does not list.
    unlisted: dict[Section, int]


def _table_drift(
    section: Section,
    want: Mapping[str, str],
    have: DesiredState,
    withheld: list[Skipped],
    *,
    fold: bool,
) -> tuple[list[DriftItem], int]:
    key = _fold if fold else (lambda s: s)
    now = {key(k): v for k, v in getattr(have, section).items()}
    listed = {key(k) for k in want}
    items: list[DriftItem] = []
    for name, value in want.items():
        held = have.withheld(section, name)
        if held is not None:
            withheld.append(held)
        elif now.get(key(name)) != value:
            items.append(DriftItem(section=section, name=name, want=value, have=now.get(key(name))))
    return items, sum(1 for k in now if k not in listed)


def macro_label(m: StateMacro) -> str:
    """A macro in a player's words: its name when it is not blank, else the
    first line of its body that is not blank, else its id."""
    if m.name.strip():
        return m.name.strip()
    for line in m.body.split("\n"):
        if line.strip():
            return line.strip()
    return m.id


def _macro_drift(
    section: Section, want: Sequence[StateMacro], have: DesiredState, withheld: list[Skipped]
) -> tuple[list[DriftItem], int]:
    now = {m.id: m for m in getattr(have, section)}
    items: list[DriftItem] = []
    for m in want:
        held = have.withheld(section, m.id)
        if held is not None:
            withheld.append(held)
            continue
        there = now.get(m.id)
        label = macro_label(m)
        if there is None:
            items.append(DriftItem(section=section, name=m.id, want=m.body, have=None, label=label))
            continue
        for part in ("name", "icon", "body"):
            if getattr(m, part) != getattr(there, part):
                items.append(
                    DriftItem(
                        section=section,
                        name=m.id,
                        field=part,
                        want=getattr(m, part),
                        have=getattr(there, part),
                        label=label,
                    )
                )
    listed = {m.id for m in want}
    return items, sum(1 for i in now if i not in listed)


def drift(want: DesiredState, have: DesiredState, *, skip: Iterable[Section] = ()) -> Drift:
    """Where `have` (the install's state, from `capture`) differs from what
    `want` lists, section by section; sections in `skip` (a file that could
    not be read) are not compared."""
    skipped = set(skip)
    items: list[DriftItem] = []
    withheld: list[Skipped] = []
    unlisted: dict[Section, int] = {}
    for section in SECTIONS:
        if section in skipped:
            continue
        if section in _MACRO_SECTIONS:
            found, extra = _macro_drift(section, getattr(want, section), have, withheld)
        else:
            found, extra = _table_drift(
                section,
                getattr(want, section),
                have,
                withheld,
                fold=section in ("cvars", "addons"),
            )
        items += found
        unlisted[section] = extra
    return Drift(items=items, withheld=withheld, unlisted=unlisted)


# ─── the files, under the user data directory ───────────────────────────────


def default_dir() -> Path:
    """``<user data dir>/wowlab/state``."""
    return platformdirs.user_data_path("wowlab") / "state"


def _component(name: str) -> str:
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
        raise StateFileError(f"{name!r} cannot be a folder name in wowlab's data folder")
    return name


def default_path(flavor: str, account: str, realm: str, character: str) -> Path:
    """``<default_dir>/<flavor>/<account>/<realm folder>/<character>.toml``:
    the install's own folder names, one per level."""
    return (
        default_dir()
        / _component(flavor)
        / _component(account)
        / _component(realm)
        / (_component(character) + _SUFFIX)
    )


def read_file(path: Path) -> DesiredState:
    """Read one desired-state file (a regular file, not a link, at most
    `MAX_STATE_BYTES`)."""
    try:
        data = snapshot.read_regular_file(path, limit=MAX_STATE_BYTES)
    except snapshot.UnsafeReadError as exc:
        raise StateFileError(f"{path}: {exc}") from None
    except OSError as exc:
        raise StateFileError(f"{path}: {exc.strerror or exc}") from None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise StateFileError(f"{path} is not UTF-8 text") from None
    return from_toml(text, str(path))


def _walk(folder: Path, depth: int) -> Iterator[Path]:
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name)
    except OSError:
        return
    for entry in entries:
        if entry.is_symlink() or entry.is_junction():
            continue
        if entry.is_dir(follow_symlinks=False) and depth > 0:
            yield from _walk(Path(entry.path), depth - 1)
        elif entry.is_file(follow_symlinks=False) and entry.name.endswith(_SUFFIX):
            yield Path(entry.path)


def list_files(folder: Path | None = None) -> tuple[list[Path], bool]:
    """Every ``*.toml`` in the store folder, at most four folders down, by
    path, following no link; and whether `MAX_STATE_FILES` cut the list."""
    folder = default_dir() if folder is None else folder
    if not folder.is_dir():
        return [], False
    refuse_install(folder, _WHAT)
    found: list[Path] = []
    for path in _walk(folder, _DEPTH - 1):
        if len(found) == MAX_STATE_FILES:
            return found, True
        found.append(path)
    return found, False


def write(state: DesiredState, path: Path, *, replace: bool = False) -> None:
    """Write `state` to `path` whole: a temporary file beside it, then a
    rename (with `replace`) or a hard link that fails when the name is taken.
    The folder is refused before and after it is made when it is in an
    install. Raises `StateExistsError` when the file is there and `replace`
    is not given, and `StateFileError`."""
    try:
        body = to_toml(state).encode("utf-8")
    except ValueError as exc:
        raise StateFileError(f"the state cannot be written as TOML: {exc}") from None
    if len(body) > MAX_STATE_BYTES:
        raise StateFileError(
            f"the desired-state file would be {len(body)} bytes, over the {MAX_STATE_BYTES}-byte "
            "limit; nothing was written"
        )
    folder = path.parent
    try:
        refuse_install(path, _WHAT)
        make_private_dirs(folder)
        refuse_install(path, _WHAT)
    except OSError as exc:
        raise StateFileError(f"{folder}: {exc.strerror or exc}") from None
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise StateFileError(f"{path} is not a regular file; nothing was written")
    if path.exists() and not replace:
        raise StateExistsError(
            f"{path} is there already; pass --replace to write over it (nothing was written)"
        )
    temporary = folder / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("xb") as out:
            out.write(body)
            out.flush()
            os.fsync(out.fileno())
        if replace:
            temporary.replace(path)
        else:
            _publish_new(temporary, path)
    except OSError as exc:
        raise StateFileError(f"{path}: {exc.strerror or exc}") from None
    finally:
        temporary.unlink(missing_ok=True)


def _publish_new(temporary: Path, path: Path) -> None:
    try:
        path.hardlink_to(temporary)
    except FileExistsError:
        raise StateExistsError(
            f"{path} is there already; pass --replace to write over it (nothing was written)"
        ) from None
    except OSError as exc:
        if exc.errno not in _NO_HARD_LINKS:
            raise
        if path.exists():
            raise StateExistsError(
                f"{path} is there already; pass --replace to write over it (nothing was written)"
            ) from None
        temporary.replace(path)
