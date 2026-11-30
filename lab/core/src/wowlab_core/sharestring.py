"""sharestring: what an addon's pasted share string is, read as data (M22-19).

An addon's "export" or "share" string is a profile, a set of sequences or a
CVar profile packed into one line of text for the player to paste
somewhere. This module says what a pasted string is, shows what it holds,
compares two, compares a GRIP-EMS CVar profile with `Config.wtf`, and keeps
a dated copy in wowlab's own data folder. It never runs anything a string
holds (L3: a decoded payload is data), never writes an addon's settings or
anything in an install (L1, L2), and never decrypts anything.

The formats (`docs/LAB_FORMATS.md` §18), told apart by their prefix, which
is matched exactly, longest first:

- `!E2!` (ElvUI), `!GSE3!` (GSE), `!EMS1!` and `!GRIP1!` (GRIP-EMS
  sequences) and `!GEMSCP1!` (a GRIP-EMS CVar profile): the client's own
  `C_EncodingUtil` pipeline, base64 of raw Deflate of CBOR. ElvUI adds a
  trailer after the CBOR, inside the compressed data: `::<type>::<profile>`
  for a profile, `::<type>` for private, global or filters settings.
- `!EUI_` (an EllesmereUI profile) and `!EUI<tag>_` (an EllesmereUI
  feature's own share string): LibDeflate's print alphabet of raw Deflate
  of EllesmereUI's own serializer, a tagged text format read here by a
  narrow reader of its own.
- `!GSE3!+`: a GSE sequence sealed by gse.tools. It is shown as protected
  content and never decoded: nothing here reads past its prefix. A plain
  `!GSE3!` export is GSE's `{type = "COLLECTION", payload = {Sequences,
  Variables, Macros, ElementCount}}` envelope (or, from older code, a bare
  sequence): when any element is protected by GSE's own rules (a
  sequence's `MetaData.noExport`, a variable's `noExport`, a macro's
  `GSEProtected`, or a sealed blob), the whole string is shown as
  protected, with no value of it.
- `!WA:2!` (WeakAuras), `!E1!` (ElvUI's earlier format), `!FRG1!` (a GRIP
  forge export) and `!EUICDM_` (EllesmereUI's retired cooldown bar
  layout, which its own importer refuses) are recognised and named, and
  not read.

Every string is read within caps, each refused with what it passed and
never cut short: `MAX_TEXT_CHARS` of text; the game's own
`EncodingDecompressSizeLimit` of inflated data, read through a streaming
`zlib.decompressobj` with `max_length`, so an inflate bomb stops at the cap;
`EncodingDeserializeSizeLimit` bytes of serialized data, nesting no deeper
than `EncodingStackSizeLimit` (the documented `C_EncodingUtil` constants,
`clientlists.encoding_limits()`); `MAX_VALUES` values, so a small string
of empty tables cannot fill the memory; and `MAX_PATH_CHARS` of keys above
any one value, so a deep string of long keys cannot either. Base64 outside its alphabet, a
compressed stream cut short or followed by more bytes, CBOR outside the
reader's subset (`questiedb.decode_cbor`) and an unknown EllesmereUI tag
are refused with where they were found, and nothing of the string is
quoted in the error.

Memory stays near the inflated data: the inflated bytearray is never
copied whole (ElvUI's trailer is cut off it in place, and the readers copy
each value out of it), a value's place is a chain of its keys' segments
whose text is built only for a listed row, a listed value's text is at
most `MAX_VALUE_CHARS` (bytes read as UTF-8 a chunk at a time), and
`compare` holds a SHA-256 of each text value, never its text. Measured
peaks (constructed tests, `tracemalloc`): a byte string about 2.3 times
its size (the inflated data and the value); a CBOR text string about
2.3 times for ASCII and about 4 times for 3-byte UTF-8, which is
CPython's own decoder's cost of building the `str`.

`save` writes the string, as given with its whitespace taken out, to
`<user data>/shares/<date>-<kind>-<hash>.txt`, a folder it refuses, before
and after making it, when it is inside an install; a string saved before is
not written again.
"""

from __future__ import annotations

import base64
import binascii
import codecs
import hashlib
import json
import math
import os
import re
import stat
import uuid
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import platformdirs
from pydantic import BaseModel, ConfigDict

from wowlab_core import clientlists, wtfconfig
from wowlab_core.errors import WowlabError
from wowlab_core.lookstore import LookLocationError, refuse_install
from wowlab_core.questiedb import CborError, decode_cbor
from wowlab_core.snapshot import make_private_dirs

__all__ = [
    "FORMATS",
    "MAX_PATH_CHARS",
    "MAX_ROWS",
    "MAX_TEXT_CHARS",
    "MAX_VALUES",
    "MAX_VALUE_CHARS",
    "ConfigCVar",
    "ConfigComparison",
    "Limits",
    "SavedShare",
    "ShareChange",
    "ShareComparison",
    "ShareError",
    "ShareFact",
    "ShareFormat",
    "ShareRow",
    "ShareSide",
    "ShareString",
    "State",
    "clean",
    "compare",
    "compare_config",
    "default_folder",
    "identify",
    "kinds_words",
    "limits",
    "read",
    "read_file",
    "save",
]

MAX_TEXT_CHARS = 16 * 1024 * 1024
"""The longest share string read, in characters, whitespace taken out. A
large ElvUI profile is tens of thousands."""
MAX_VALUES = 200_000
"""The most values one string may hold, keys and tables included. A whole
ElvUI profile holds a few thousand."""
MAX_PATH_CHARS = 512
"""The longest place of one value (its keys, as `ShareRow.path` writes
them). An addon's keys are short names; a longer path is refused."""
MAX_ROWS = 5000
"""The most values a report lists, and the most differences a comparison
lists; the rest are counted."""
MAX_VALUE_CHARS = 2000
"""The longest value text a report shows; a longer one is cut and marked."""
_MAX_TRAILER = 4096
# How far from the end of an ElvUI export its `::type::profile` trailer is
# looked for: a profile name is short.
_INFLATE_CHUNK = 1024 * 1024

State = Literal["decoded", "protected", "recognised", "unknown"]
Codec = Literal["cbor", "elvui", "print", "protected", "recognised"]
RowType = Literal["text", "integer", "number", "boolean", "nil", "bytes", "table"]
_Change = Literal["added", "removed", "changed"]


class ShareError(WowlabError):
    """A share string that cannot be read within the caps, or a backup that
    cannot be saved."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ShareFormat(_Model):
    """One kind of share string: its prefix, the addon, and what it holds."""

    kind: str
    addon: str
    prefix: str
    what: str
    codec: Codec


def _format(kind: str, addon: str, prefix: str, what: str, codec: Codec) -> ShareFormat:
    return ShareFormat(kind=kind, addon=addon, prefix=prefix, what=what, codec=codec)


FORMATS: tuple[ShareFormat, ...] = (
    _format("gse-protected", "GSE", "!GSE3!+", "a GSE sequence sealed by gse.tools", "protected"),
    _format("gse", "GSE", "!GSE3!", "a GSE sequence export", "cbor"),
    _format("elvui", "ElvUI", "!E2!", "an ElvUI export", "elvui"),
    _format(
        "elvui-earlier", "ElvUI", "!E1!", "an ElvUI export in its earlier format", "recognised"
    ),
    _format("grip-ems", "GRIP-EMS", "!EMS1!", "a GRIP-EMS sequence export", "cbor"),
    _format("grip-ems", "GRIP-EMS", "!GRIP1!", "a GRIP sequence export", "cbor"),
    _format("grip-cvar", "GRIP-EMS", "!GEMSCP1!", "a GRIP-EMS CVar profile", "cbor"),
    _format("grip-forge", "GRIP-EMS", "!FRG1!", "a GRIP forge export", "recognised"),
    _format("ellesmereui", "EllesmereUI", "!EUI_", "an EllesmereUI profile export", "print"),
    _format(
        "ellesmereui-cdm",
        "EllesmereUI",
        "!EUICDM_",
        "an EllesmereUI cooldown bar layout in its retired format, which EllesmereUI no longer imports",
        "recognised",
    ),
    _format("weakauras", "WeakAuras", "!WA:2!", "a WeakAuras export", "recognised"),
)
"""Every prefix this module knows, matched exactly and longest first."""

_BY_LENGTH = sorted(FORMATS, key=lambda f: len(f.prefix), reverse=True)
# `!EUI<tag>_`: an EllesmereUI feature's own string. `!EUI_` (no tag) is
# its profile string and is matched first.
_EUI_SHARE = re.compile(r"!EUI([A-Za-z0-9]{1,32})_")
_WHITESPACE = re.compile(r"[ \t\r\n\f\v]+")


@dataclass(frozen=True)
class Limits:
    """The caps one read keeps to (module docstring)."""

    text_chars: int
    inflated_bytes: int
    serialized_bytes: int
    depth: int
    values: int


def limits() -> Limits:
    """The caps: the game's own `C_EncodingUtil` limits, and wowlab's for
    the text and the number of values."""
    game = clientlists.encoding_limits()
    try:
        return Limits(
            text_chars=MAX_TEXT_CHARS,
            inflated_bytes=game["EncodingDecompressSizeLimit"],
            serialized_bytes=game["EncodingDeserializeSizeLimit"],
            depth=game["EncodingStackSizeLimit"],
            values=MAX_VALUES,
        )
    except KeyError as exc:  # pragma: no cover - the shipped list holds all three
        raise ShareError(f"the game's encoding limit {exc} is not in this wowlab") from None


# ─── models ──────────────────────────────────────────────────────────────────


class ShareFact(_Model):
    """One thing the string says about itself (its profile's name, the
    game version it was made on), as the string gives it."""

    name: str
    value: str


class ShareRow(_Model):
    """One value the string holds. `path` is its place: keys joined with
    `.`, a number key as `[n]`, a key that is not a plain name quoted in
    brackets. `type`: `text`, `integer`, `number`, `boolean`, `nil`,
    `bytes` (not UTF-8, shown as hex) or `table` (an empty one; a table with
    values has rows of its own). `value` is cut at `MAX_VALUE_CHARS`, and
    `cut` says so; `length` is the whole value's."""

    path: str
    type: RowType
    value: str
    cut: bool = False
    length: int


class ShareString(_Model):
    """One share string, read. `state`: `decoded` (its values are listed),
    `protected` (sealed or marked protected by its addon: nothing of it is
    shown), `recognised` (a known prefix whose contents wowlab does not
    read) or `unknown` (no prefix wowlab knows). `length` counts the
    characters with whitespace taken out; `sha256` is of those. `values`
    counts the rows there are (each value that is not a table, and each
    empty table), of which `rows` lists the first and `rows_left_out`
    counts the rest."""

    kind: str | None
    addon: str | None
    prefix: str | None
    what: str
    state: State
    length: int
    sha256: str
    compressed_bytes: int | None = None
    inflated_bytes: int | None = None
    values: int = 0
    facts: list[ShareFact]
    rows: list[ShareRow]
    rows_left_out: int = 0
    protected_why: str | None = None


class ShareSide(_Model):
    """One side of a comparison, without its values."""

    kind: str | None
    addon: str | None
    prefix: str | None
    what: str
    state: State
    length: int
    sha256: str
    facts: list[ShareFact]


class ShareChange(_Model):
    """One difference between two strings: a value only the second has
    (`added`), only the first (`removed`), or both with another value or
    type (`changed`). Values are cut as `ShareRow`'s."""

    path: str
    change: _Change
    before_type: RowType | None
    before: str | None
    after_type: RowType | None
    after: str | None


class ShareComparison(_Model):
    """Two strings compared. `same_string`: the two are the same text,
    whitespace aside. `comparable`: both were decoded, so `changes` lists
    their differences; otherwise `why` says which was not."""

    a: ShareSide
    b: ShareSide
    same_string: bool
    comparable: bool
    why: str | None = None
    changes: list[ShareChange]
    changes_left_out: int = 0


class ConfigCVar(_Model):
    """One CVar of a GRIP-EMS CVar profile beside `Config.wtf`'s line for it.
    `state`: `same`, `differs`, or `not_set` (no SET line for it)."""

    name: str
    profile_value: str
    config_value: str | None
    config_line: int | None
    state: Literal["same", "differs", "not_set"]


class ConfigComparison(_Model):
    """A GRIP-EMS CVar profile against `Config.wtf`, in the profile's order."""

    profile: ShareSide
    cvars: list[ConfigCVar]
    same: int
    differs: int
    not_set: int


class SavedShare(_Model):
    """A share string kept in wowlab's data folder. `saved` is False when
    the same string was saved before, and that copy is `path`."""

    path: str
    name: str
    kind: str | None
    addon: str | None
    state: State
    sha256: str
    saved: bool
    bytes: int


# ─── reading ─────────────────────────────────────────────────────────────────


def clean(text: str) -> str:
    """The string with every space, tab and line break taken out, as a
    pasted string wrapped by an editor is meant."""
    return _WHITESPACE.sub("", text)


def identify(text: str) -> ShareFormat | None:
    """The format whose prefix `text` (cleaned) starts with, or None."""
    for fmt in _BY_LENGTH:
        if text.startswith(fmt.prefix):
            return fmt
    found = _EUI_SHARE.match(text)
    if found is not None:
        tag = found.group(1)
        return _format(
            "ellesmereui-share",
            "EllesmereUI",
            found.group(0),
            f"an EllesmereUI share string of one of its features ({tag})",
            "print",
        )
    return None


def _base64(payload: str, what: str) -> bytes:
    if not payload:
        raise ShareError(f"{what} holds nothing after its prefix")
    body = payload.rstrip("=")
    if len(payload) - len(body) > 2 or re.fullmatch(r"[A-Za-z0-9+/]*", body) is None:
        raise ShareError(f"{what} is not base64: it holds a character outside base64's alphabet")
    if len(body) % 4 == 1:
        raise ShareError(f"{what} is not base64: no base64 text has its length")
    try:
        return base64.b64decode(body + "=" * (-len(body) % 4), validate=True)
    except binascii.Error as exc:  # pragma: no cover - the checks above leave none
        raise ShareError(f"{what} is not base64 ({exc})") from None


# LibDeflate's print alphabet. Its 6-bit groups are read from the low bits
# up, where base64 reads from the high bits down, so a print string is the
# base64 of the bit-reversed bytes, written with each group bit-reversed:
# both translations run in C.
_PRINT = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789()"
_STD = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
_PRINT_TO_STD = str.maketrans(
    {c: _STD[int(f"{i:06b}"[::-1], 2)] for i, c in enumerate(_PRINT)},
)
_REVERSED_BYTES = bytes(int(f"{b:08b}"[::-1], 2) for b in range(256))


def _print_decode(payload: str, what: str) -> bytes:
    if not payload:
        raise ShareError(f"{what} holds nothing after its prefix")
    if re.fullmatch(r"[a-zA-Z0-9()]*", payload) is None:
        raise ShareError(
            f"{what} is not in LibDeflate's print alphabet: it holds a character outside it"
        )
    if len(payload) % 4 == 1:
        raise ShareError(
            f"{what} is not in LibDeflate's print alphabet: no such text has its length"
        )
    std = payload.translate(_PRINT_TO_STD)
    raw = base64.b64decode(std + "=" * (-len(std) % 4), validate=True)
    return raw.translate(_REVERSED_BYTES)


def _inflate(data: bytes, cap: int, what: str) -> bytearray:
    """Raw Deflate, read in chunks of at most `_INFLATE_CHUNK` bytes and
    stopped one byte past `cap`, so a bomb never inflates further. The
    bytearray it filled is returned as it is, never copied."""
    inflater = zlib.decompressobj(-15)
    out = bytearray()
    pending = data
    try:
        while not inflater.eof:
            room = cap + 1 - len(out)
            piece = inflater.decompress(pending, min(_INFLATE_CHUNK, room))
            tail = inflater.unconsumed_tail
            if not piece and len(tail) == len(pending):
                raise ShareError(f"{what}'s compressed data ends before its end mark")
            out += piece
            pending = tail
            if len(out) > cap:
                raise ShareError(
                    f"{what} inflates to more than {cap} bytes, the game's own limit; it is refused"
                )
    except zlib.error as exc:
        raise ShareError(f"{what} is not Deflate data ({exc})") from None
    if inflater.unused_data:
        raise ShareError(f"{what} has bytes after its compressed data")
    return out


class _LuaNumber(str):
    """A number EllesmereUI wrote that is not a plain integer or decimal
    (Lua's `inf`, `nan`), kept as its text."""

    __slots__ = ()


_INTEGER = re.compile(rb"-?[0-9]+")
_DECIMAL = re.compile(rb"-?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][-+]?[0-9]+)?")


class _Eui:
    """EllesmereUI's serializer, read as data: `s<length>:<bytes>`,
    `n<number>;`, `T`, `F`, `N`, and `{` values, `K<key><value>` pairs and
    `}`. Strings come back as bytes, as CBOR's byte strings do."""

    __slots__ = ("budget", "data", "max_depth", "pos")

    def __init__(self, data: bytes | bytearray, max_depth: int, max_values: int) -> None:
        self.data = data
        self.pos = 0
        self.max_depth = max_depth
        self.budget = max_values

    def _fail(self, at: int, message: str) -> ShareError:
        return ShareError(f"EllesmereUI data at byte {at}: {message}")

    def value(self, depth: int) -> object:
        at = self.pos
        if depth > self.max_depth:
            raise self._fail(at, f"nested deeper than {self.max_depth}")
        if self.budget <= 0:
            raise self._fail(at, "holds more values than wowlab reads in one")
        self.budget -= 1
        if at >= len(self.data):
            raise self._fail(at, "ends before its value")
        tag = self.data[at]
        self.pos = at + 1
        if tag == 0x73:  # s
            colon = self.data.find(b":", self.pos, self.pos + 13)
            digits = self.data[self.pos : colon] if colon != -1 else b""
            if colon == -1 or not digits.isdigit():
                raise self._fail(at, "a string with no length")
            end = colon + 1 + int(digits)
            if end > len(self.data):
                raise self._fail(at, "a string longer than the bytes left")
            self.pos = end
            return bytes(memoryview(self.data)[colon + 1 : end])
        if tag == 0x6E:  # n
            semi = self.data.find(b";", self.pos, self.pos + 65)
            if semi == -1:
                raise self._fail(at, "a number with no end")
            text = bytes(self.data[self.pos : semi])
            self.pos = semi + 1
            if _INTEGER.fullmatch(text):
                return int(text)
            if _DECIMAL.fullmatch(text):
                return float(text)
            if text and all(0x21 <= b < 0x7F for b in text):
                return _LuaNumber(text.decode("ascii"))
            raise self._fail(at, "a number that is not one")
        if tag == 0x54:  # T
            return True
        if tag == 0x46:  # F
            return False
        if tag == 0x4E:  # N
            return None
        if tag == 0x7B:  # {
            return self._table(depth, at)
        raise self._fail(at, "a value of a kind wowlab does not read")

    def _table(self, depth: int, at: int) -> object:
        items: list[object] = []
        keyed: dict[object, object] = {}
        while True:
            if self.pos >= len(self.data):
                raise self._fail(at, "a table that is never closed")
            mark = self.data[self.pos]
            if mark == 0x7D:  # }
                self.pos += 1
                break
            if mark != 0x4B:  # K
                items.append(self.value(depth + 1))
                continue
            self.pos += 1
            key_at = self.pos
            key = self.value(depth + 1)
            if type(key) not in (int, bytes):
                raise self._fail(key_at, "a key that is not a whole number or text")
            if key in keyed:
                raise self._fail(key_at, "a key given twice")
            keyed[key] = self.value(depth + 1)
        if not keyed:
            return items
        out: dict[object, object] = dict(enumerate(items, 1))
        for key, val in keyed.items():
            if key in out:
                raise self._fail(at, "a key given twice")
            out[key] = val
        return out


def _eui(data: bytes | bytearray, lim: Limits) -> object:
    reader = _Eui(data, lim.depth, lim.values)
    out = reader.value(0)
    if reader.pos != len(data):
        raise reader._fail(reader.pos, f"{len(data) - reader.pos} bytes after the value")
    return out


_ELVUI_KINDS = (b"profile", b"private", b"global", b"filters")


def _elvui_trailer(raw: bytearray, what: str) -> tuple[str, str | None]:
    """ElvUI's own split of its inflated data, as its `GetExportInfo` does:
    `<data>::<type>::<profile>` with the rightmost `::` that fits, else
    `<data>::<type>`; the type one of ElvUI's four. Looked for in the last
    `_MAX_TRAILER` bytes only. The trailer is cut off `raw` in place (no
    copy of the data), and its type and profile name returned."""
    floor = max(1, len(raw) - _MAX_TRAILER)
    end = len(raw)
    while True:
        i = raw.rfind(b"::", floor, end)
        if i == -1:
            break
        j = raw.find(b":", i + 2)
        if j != -1 and raw[j + 1 : j + 2] == b":":
            if bytes(raw[i + 2 : j]) in _ELVUI_KINDS:
                kind = raw[i + 2 : j].decode("ascii")
                key = raw[j + 2 :].decode("utf-8", "replace")
                del raw[i:]
                return kind, key
            break
        end = i + 1
    i = raw.rfind(b"::", floor)
    if i != -1 and b":" not in raw[i + 2 :] and bytes(raw[i + 2 :]) in _ELVUI_KINDS:
        kind = raw[i + 2 :].decode("ascii")
        del raw[i:]
        return kind, None
    raise ShareError(
        f"{what} does not end by naming what it holds (profile, private, global or filters)"
    )


@dataclass(frozen=True)
class _Read:
    fmt: ShareFormat | None
    text: str
    state: State
    value: object = None
    compressed: int | None = None
    inflated: int | None = None
    facts: tuple[tuple[str, str], ...] = ()
    protected_why: str | None = None


def _key(value: object, name: str) -> object:
    if isinstance(value, dict):
        for k in (name, name.encode("ascii")):
            if k in value:
                return value[k]
    return None


def _fact_text(value: object) -> str | None:
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, str)):
        return str(value)
    return None


def _when(value: object) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not 0 < value < 2**37:
        return None
    return datetime.fromtimestamp(value, UTC).strftime("%Y-%m-%d %H:%M UTC")


def _truthy(value: object) -> bool:
    """Lua's truth: anything but nil and false."""
    return value is not None and value is not False


def _gse_content(value: object) -> bool:
    """GSE's `IsProtectedContent`: `MetaData.noExport` on the object, or on
    the second item of the `{name, object}` pair a sequence is stored as."""
    meta = _key(value, "MetaData")
    if not isinstance(meta, dict):
        second: object = None
        if isinstance(value, list) and len(value) >= 2:
            second = value[1]
        elif isinstance(value, dict):
            second = value.get(2)
        meta = _key(second, "MetaData")
    return _truthy(_key(meta, "noExport"))


_GSE_SEALED = b"!GSE3!+"
_GSE_GROUPS = ("Sequences", "Variables", "Macros")


def _gse_element(group: str, entry: object) -> bool:
    """One element of a COLLECTION, by GSE's rules for its kind
    (`Serialisation.lua`'s `shareableVariable` and `shareableMacro`): a
    sealed blob, protected content, a variable's own `noExport`, or a
    macro whose `GSEProtected` is a string. A blob is never decoded."""
    if isinstance(entry, (bytes, str)):
        head = entry[: len(_GSE_SEALED)]
        return (head.encode("latin-1", "replace") if isinstance(head, str) else head) == _GSE_SEALED
    if _gse_content(entry):
        return True
    if group == "Variables" and _truthy(_key(entry, "noExport")):
        return True
    return group == "Macros" and isinstance(_key(entry, "GSEProtected"), (bytes, str))


def _gse_protected(value: object) -> bool:
    """Whether a decoded `!GSE3!` holds protected content anywhere GSE looks:
    the bare object, or any sequence, variable or macro of the
    `{type = "COLLECTION", payload = {Sequences, Variables, Macros}}`
    envelope GSE's export dialog writes."""
    if _gse_content(value):
        return True
    payload = _key(value, "payload")
    for group in _GSE_GROUPS:
        found = _key(payload, group)
        entries = list(found.values()) if isinstance(found, dict) else found
        if isinstance(entries, list) and any(_gse_element(group, e) for e in entries):
            return True
    return False


def _facts(fmt: ShareFormat, value: object) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []

    def add(label: str, raw: object) -> None:
        text = _fact_text(raw)
        if text:
            out.append((label, text[:200]))

    if fmt.kind == "grip-cvar":
        add("label", _key(value, "label"))
        add("author", _key(value, "author"))
        add("addon version", _key(value, "addonVersion"))
        add("game patch", _key(value, "wowPatch"))
        add("game build", _key(value, "wowBuild"))
        made = _when(_key(value, "exportedAt"))
        if made:
            out.append(("exported", made))
        overrides = _key(value, "overrides")
        if isinstance(overrides, dict):
            out.append(("CVars", str(len(overrides))))
    elif fmt.kind == "ellesmereui":
        add("type", _key(value, "type"))
        add("version", _key(value, "version"))
        add("made on", _key(value, "client"))
    return out


def _decode(text: str, lim: Limits) -> _Read:
    if len(text) > lim.text_chars:
        raise ShareError(f"the string is longer than {lim.text_chars} characters; it is refused")
    fmt = identify(text)
    if fmt is None:
        return _Read(None, text, "unknown")
    if fmt.codec == "recognised":
        return _Read(fmt, text, "recognised")
    if fmt.codec == "protected":
        # Sealed: nothing past the prefix is read, so nothing is decrypted.
        return _Read(fmt, text, "protected", protected_why="sealed")
    what = f"this {fmt.addon} string"
    payload = text[len(fmt.prefix) :]
    packed = _print_decode(payload, what) if fmt.codec == "print" else _base64(payload, what)
    raw = _inflate(packed, lim.inflated_bytes, what)
    facts: list[tuple[str, str]] = []
    if fmt.codec == "elvui":
        kind, profile = _elvui_trailer(raw, what)
        facts.append(("holds", kind))
        if profile is not None:
            facts.append(("profile", profile[:200]))
    if len(raw) > lim.serialized_bytes:
        raise ShareError(
            f"{what} holds more than {lim.serialized_bytes} bytes of data, the game's own limit"
        )
    if fmt.codec == "print":
        value = _eui(raw, lim)
    else:
        try:
            value = decode_cbor(raw, max_depth=lim.depth, max_items=lim.values)
        except CborError as exc:
            raise ShareError(f"{what} is not CBOR data wowlab reads: {exc}") from None
    facts += _facts(fmt, value)
    if fmt.kind == "gse" and _gse_protected(value):
        return _Read(
            fmt,
            text,
            "protected",
            compressed=len(packed),
            inflated=len(raw),
            protected_why="marked",
        )
    return _Read(fmt, text, "decoded", value, len(packed), len(raw), tuple(facts))


# ─── values as rows ──────────────────────────────────────────────────────────

_BARE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _segment(key: object) -> str:
    if type(key) is int:
        return f"[{key}]"
    if isinstance(key, bytes):
        try:
            text = key.decode("utf-8")
        except UnicodeDecodeError:
            return f"[0x{key.hex()}]"
    else:
        text = str(key)
    if _BARE.fullmatch(text):
        return text
    return "[" + json.dumps(text, ensure_ascii=False) + "]"


def _join(path: str, segment: str) -> str:
    if not path:
        return segment
    return path + segment if segment.startswith("[") else f"{path}.{segment}"


def _number_text(value: float) -> str:
    if math.isnan(value):
        return "nan"
    if math.isinf(value):
        return "inf" if value > 0 else "-inf"
    return repr(value)


_Place = tuple["_Place | None", str]
"""A value's place: its table's place and its own key segment. The path
text is built from it only for a row that is listed."""
_TOO_LONG = f"a value in it sits under keys longer than {MAX_PATH_CHARS} characters in all"
_UTF8_CHUNK = 1024 * 1024


def _path(place: _Place | None) -> str:
    segments: list[str] = []
    while place is not None:
        place, segment = place
        segments.append(segment)
    path = ""
    for segment in reversed(segments):
        path = _join(path, segment)
    return path


def _walk(value: object) -> Iterator[tuple[_Place | None, object]]:
    """Every value that is not a table with values, as (place, value), depth
    first, in the string's order. No text is built for it here: only each
    key's segment, and the path's length, which is kept to
    `MAX_PATH_CHARS`."""
    stack: list[tuple[_Place | None, int, object]] = [(None, 0, value)]
    while stack:
        place, length, node = stack.pop()
        if isinstance(node, (list, dict)) and node:
            pairs: Iterator[tuple[object, object]]
            pairs = enumerate(node, 1) if isinstance(node, list) else iter(node.items())
            seen: set[str] = set()
            children: list[tuple[_Place | None, int, object]] = []
            for key, child in pairs:
                if isinstance(key, (bytes, str)) and len(key) > MAX_PATH_CHARS:
                    raise ShareError(_TOO_LONG)
                segment = _segment(key)
                if segment in seen:
                    raise ShareError("two keys of one of its tables read the same")
                seen.add(segment)
                joined = 0 if place is None or segment.startswith("[") else 1
                size = length + joined + len(segment)
                if size > MAX_PATH_CHARS:
                    raise ShareError(_TOO_LONG)
                children.append(((place, segment), size, child))
            stack.extend(reversed(children))
            continue
        yield place, node


def _utf8(value: bytes) -> tuple[str, int] | None:
    """`value` read as UTF-8 a chunk at a time, never whole: its first
    `MAX_VALUE_CHARS` characters and how many it has, or None when it is not
    UTF-8."""
    reader = codecs.getincrementaldecoder("utf-8")()
    kept: list[str] = []
    have = chars = 0
    for at in range(0, len(value), _UTF8_CHUNK):
        try:
            piece = reader.decode(value[at : at + _UTF8_CHUNK], final=False)
        except UnicodeDecodeError:
            return None
        chars += len(piece)
        if have < MAX_VALUE_CHARS:
            kept.append(piece[: MAX_VALUE_CHARS - have])
            have += len(kept[-1])
    try:
        reader.decode(b"", final=True)
    except UnicodeDecodeError:
        return None
    return "".join(kept), chars


def _shown(value: object) -> tuple[RowType, str, bool, int]:
    """A value as a row shows it: its type, its text (at most
    `MAX_VALUE_CHARS` characters; bytes that are not UTF-8 as the hex of
    their first `MAX_VALUE_CHARS // 2`), whether that is cut, and the whole
    value's length (characters of text, bytes of bytes)."""
    if value is None:
        return "nil", "nil", False, 3
    if value is True or value is False:
        text = "true" if value else "false"
        return "boolean", text, False, len(text)
    if isinstance(value, _LuaNumber):
        return "number", str(value), False, len(value)
    if type(value) is int:
        text = str(value)
        return "integer", text, False, len(text)
    if isinstance(value, float):
        text = _number_text(value)
        return "number", text, False, len(text)
    if isinstance(value, bytes):
        read = _utf8(value)
        if read is not None:
            text, chars = read
            return "text", text, chars > len(text), chars
        half = MAX_VALUE_CHARS // 2
        return "bytes", "0x" + value[:half].hex(), len(value) > half, len(value)
    if isinstance(value, str):
        return "text", value[:MAX_VALUE_CHARS], len(value) > MAX_VALUE_CHARS, len(value)
    if isinstance(value, (list, dict)) and not value:
        return "table", "{}", False, 2
    raise TypeError(type(value))  # pragma: no cover - the readers return no other


def _fingerprint(value: object) -> tuple[object, ...]:
    """What `compare` holds of a value: its kind and, for text and bytes,
    a SHA-256 of it and its length, never the text."""
    if value is None:
        return ("nil",)
    if value is True or value is False:
        return ("boolean", value)
    if isinstance(value, _LuaNumber):
        return ("number", str(value))
    if type(value) is int:
        return ("integer", value)
    if isinstance(value, float):
        return ("number", _number_text(value))
    if isinstance(value, bytes):
        return ("text", hashlib.sha256(value).digest(), len(value))
    if isinstance(value, str):
        raw = value.encode("utf-8", "surrogatepass")
        return ("text", hashlib.sha256(raw).digest(), len(raw))
    return ("table",)


def _row(place: _Place | None, value: object) -> ShareRow:
    kind, text, cut, length = _shown(value)
    return ShareRow(path=_path(place), type=kind, value=text, cut=cut, length=length)


def _what(r: _Read) -> str:
    return r.fmt.what if r.fmt is not None else "not a share string wowlab recognises"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _side(r: _Read) -> ShareSide:
    return ShareSide(
        kind=r.fmt.kind if r.fmt else None,
        addon=r.fmt.addon if r.fmt else None,
        prefix=r.fmt.prefix if r.fmt else None,
        what=_what(r),
        state=r.state,
        length=len(r.text),
        sha256=_sha(r.text),
        facts=[ShareFact(name=n, value=v) for n, v in r.facts],
    )


def read(text: str, *, max_rows: int = MAX_ROWS, caps: Limits | None = None) -> ShareString:
    """What `text` is and, when it is decoded, its values: at most
    `max_rows` of them listed, the rest counted. Raises `ShareError` for a
    string of a known kind that cannot be read within the caps."""
    cleaned = clean(text)
    r = _decode(cleaned, caps or limits())
    rows: list[ShareRow] = []
    total = 0
    if r.state == "decoded":
        for place, value in _walk(r.value):
            total += 1
            if len(rows) < max_rows:
                rows.append(_row(place, value))
    side = _side(r)
    return ShareString(
        **side.model_dump(),
        compressed_bytes=r.compressed,
        inflated_bytes=r.inflated,
        values=total,
        rows=rows,
        rows_left_out=total - len(rows),
        protected_why=r.protected_why,
    )


def _not_comparable(r: _Read, name: str) -> str | None:
    if r.state == "decoded":
        return None
    if r.state == "protected":
        return f"{name} is protected content, not shown"
    if r.state == "recognised":
        return f"{name} is {_what(r)}, which wowlab does not read"
    return f"{name} is not a share string wowlab recognises"


def compare(
    a: str, b: str, *, max_changes: int = MAX_ROWS, caps: Limits | None = None
) -> ShareComparison:
    """The differences between two strings' values, by path, in the first
    string's order and then the second's new ones."""
    lim = caps or limits()
    ra, rb = _decode(clean(a), lim), _decode(clean(b), lim)
    why = _not_comparable(ra, "the first") or _not_comparable(rb, "the second")
    changes: list[ShareChange] = []
    total = 0
    if why is None:
        # Keyed by place (a chain of key segments, equal across the two
        # strings for the same path), each value held as its fingerprint.
        before = {place: (_fingerprint(v), v) for place, v in _walk(ra.value)}
        after = {place: (_fingerprint(v), v) for place, v in _walk(rb.value)}
        found: list[tuple[_Place | None, _Change, object, object]] = []
        missing = object()
        for place, (mark, was) in before.items():
            now = after.get(place)
            if now is None:
                found.append((place, "removed", was, missing))
            elif now[0] != mark:
                found.append((place, "changed", was, now[1]))
        found.extend(
            (place, "added", missing, now)
            for place, (_, now) in after.items()
            if place not in before
        )
        total = len(found)
        for place, change, old, new in found[:max_changes]:
            was_shown = _shown(old) if old is not missing else None
            now_shown = _shown(new) if new is not missing else None
            changes.append(
                ShareChange(
                    path=_path(place),
                    change=change,
                    before_type=was_shown[0] if was_shown else None,
                    before=was_shown[1] if was_shown else None,
                    after_type=now_shown[0] if now_shown else None,
                    after=now_shown[1] if now_shown else None,
                )
            )
    return ShareComparison(
        a=_side(ra),
        b=_side(rb),
        same_string=ra.text == rb.text,
        comparable=why is None,
        why=why,
        changes=changes,
        changes_left_out=total - len(changes),
    )


def _same_value(profile: str, config: str) -> bool:
    if profile == config:
        return True
    try:
        return float(profile) == float(config)
    except ValueError:
        return False


def compare_config(
    text: str, doc: wtfconfig.ConfigDocument | None, *, caps: Limits | None = None
) -> ConfigComparison:
    """A GRIP-EMS CVar profile's CVars against `doc`'s SET lines (names
    compared without case; values as text, or as numbers when both are).
    `doc` None: no `Config.wtf`, so every CVar is `not_set`. Raises
    `ShareError` for any other kind of string."""
    r = _decode(clean(text), caps or limits())
    if r.fmt is None or r.fmt.kind != "grip-cvar" or r.state != "decoded":
        raise ShareError("only a GRIP-EMS CVar profile (!GEMSCP1!) can be compared with Config.wtf")
    overrides = _key(r.value, "overrides")
    if not isinstance(overrides, dict):
        raise ShareError("this GRIP-EMS CVar profile holds no CVars")
    cvars: list[ConfigCVar] = []
    for key, value in overrides.items():
        name = _shown(key)[1]
        if len(name) > MAX_PATH_CHARS or (
            isinstance(key, (bytes, str)) and len(key) > MAX_PATH_CHARS
        ):
            raise ShareError(
                f"a CVar name in this profile is longer than {MAX_PATH_CHARS} characters"
            )
        if isinstance(value, (list, dict)):
            raise ShareError("a CVar of this profile is not a single value")
        shown = _shown(value)[1]
        found = doc.get(name) if doc is not None else None
        if found is None:
            cvars.append(
                ConfigCVar(
                    name=name,
                    profile_value=shown,
                    config_value=None,
                    config_line=None,
                    state="not_set",
                )
            )
            continue
        state: Literal["same", "differs"] = "same" if _same_value(shown, found.value) else "differs"
        cvars.append(
            ConfigCVar(
                name=name,
                profile_value=shown,
                config_value=found.value,
                config_line=found.index + 1,
                state=state,
            )
        )
    return ConfigComparison(
        profile=_side(r),
        cvars=cvars,
        same=sum(1 for c in cvars if c.state == "same"),
        differs=sum(1 for c in cvars if c.state == "differs"),
        not_set=sum(1 for c in cvars if c.state == "not_set"),
    )


# ─── a file to read, and a backup to keep ────────────────────────────────────


def read_file(path: Path, limit: int = MAX_TEXT_CHARS) -> str:
    """The text of the regular file `path`, at most `limit` bytes, read
    without waiting on a FIFO. Raises `ShareError`."""
    try:
        fd = os.open(
            path,
            os.O_RDONLY
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NONBLOCK", 0)
            | getattr(os, "O_CLOEXEC", 0),
        )
    except OSError as exc:
        raise ShareError(f"{path}: {exc.strerror or type(exc).__name__}") from None
    try:
        regular = stat.S_ISREG(os.fstat(fd).st_mode)
    except OSError:
        regular = False
    if not regular:
        os.close(fd)
        raise ShareError(f"{path} is not a regular file")
    with os.fdopen(fd, "rb") as handle:
        facts = os.fstat(handle.fileno())
        if facts.st_size > limit:
            raise ShareError(f"{path} is larger than {limit} bytes; it is refused")
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ShareError(f"{path} is larger than {limit} bytes; it is refused")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ShareError(f"{path} is not UTF-8 text") from None


def default_folder() -> Path:
    """`<user data>/shares`, where `save` keeps its copies."""
    return platformdirs.user_data_path("wowlab") / "shares"


def _slug(r: _Read) -> str:
    return r.fmt.kind if r.fmt is not None else "unknown"


def save(text: str, *, folder: Path | None = None, now: datetime | None = None) -> SavedShare:
    """Keep `text`, whitespace taken out, as `<date>-<kind>-<hash>.txt` in
    `folder` (`default_folder()`). A string of a known kind is checked
    first: one that cannot be read within the caps is refused, and so is a
    string of no known kind. Raises `ShareError`."""
    cleaned = clean(text)
    r = _decode(cleaned, limits())
    if r.state == "unknown":
        raise ShareError("not a share string wowlab recognises, so it is not saved")
    folder = default_folder() if folder is None else folder
    sha = _sha(cleaned)
    day = (now or datetime.now().astimezone()).strftime("%Y-%m-%d")
    name = f"{day}-{_slug(r)}-{sha[:12]}.txt"
    data = (cleaned + "\n").encode("utf-8")
    out = SavedShare(
        path=str(folder / name),
        name=name,
        kind=r.fmt.kind if r.fmt else None,
        addon=r.fmt.addon if r.fmt else None,
        state=r.state,
        sha256=sha,
        saved=True,
        bytes=len(data),
    )
    try:
        refuse_install(folder, "saved share strings")
        make_private_dirs(folder)
        refuse_install(folder, "saved share strings")
    except LookLocationError as exc:
        raise ShareError(str(exc)) from None
    except OSError as exc:
        raise ShareError(f"{folder}: {exc.strerror or exc}") from None
    for kept in _kept(folder, sha):
        return out.model_copy(update={"path": str(folder / kept), "name": kept, "saved": False})
    target = folder / name
    temporary = folder / f".{name}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(target)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise ShareError(f"{target}: {exc.strerror or exc}") from None
    return out


def _kept(folder: Path, sha: str) -> list[str]:
    """The names of copies already in `folder` of the string whose hash is
    `sha`, by name, whatever their date."""
    suffix = f"-{sha[:12]}.txt"
    try:
        names = sorted(p.name for p in folder.iterdir() if p.name.endswith(suffix))
    except OSError:
        return []
    kept: list[str] = []
    for found in names:
        try:
            text = clean(read_file(folder / found))
        except ShareError:
            continue
        if _sha(text) == sha:
            kept.append(found)
    return kept


def kinds_words() -> str:
    """Every prefix wowlab knows and its addon, for a player."""
    known = ", ".join(f"{f.prefix} ({f.addon})" for f in FORMATS)
    return f"{known} and !EUI<name>_ (EllesmereUI)"
