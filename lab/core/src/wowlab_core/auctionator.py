"""auctionator: read the price history the Auctionator addon saves (M25-35).

Auctionator is a third-party auction-house addon. Its account-wide
SavedVariables file, `WTF/Account/<acct>/SavedVariables/Auctionator.lua`,
holds `AUCTIONATOR_PRICE_DATABASE`. This module reads that one table
through `luadata` (no Lua is run, L3), read-only (L1), into rows of one item
and scan day each. Nothing else in the file is read: not the posting
history, not the shopping lists, not the settings.

**Where the shape comes from (owner decision 2026-12-08, L8 exception for
the Auctionator reader).** No real Auctionator bytes are in the repository:
the scrub tool refuses the owner's file (an encoded price string reads as
thousands of email addresses to it). The shape below is taken from
Auctionator's public source, read as a reference, version 321
(`## Version: 321` in its TOC, interface 120005), in a public mirror of the
addon (`qyh214/wow_addons_private_use`, `AddOns/Auctionator/`, fetched
2026-12-08): `Source/Variables/Main.lua` (`InitializeDatabase`) and
`Source/Database/Mixin.lua` (`SetPrice`, `GetPriceHistory`). The reader is
graded on constructed records built to that shape and on an owner-run
`@live` test against the real file, which CI never runs.

- `AUCTIONATOR_PRICE_DATABASE["__dbversion"]` is 8 (`VERSION_KEY_SERIALIZED`).
  Any other value is read the same way, with a warning.
- Every other key is a realm, as `GetConnectedRealmRoot` names it. Version
  321 has two halves: its modern auction-house half (loaded on Cataclysm,
  Mists and the current game) keys a realm by the connected realms' root
  name and gear by `"g:<item>:<level>"` from item level 168 up; its legacy
  half (Classic, Burning Crusade, Wrath) keys a realm as `"<Realm>
  <Faction>"`, with a space, and gear with a random suffix by
  `"gr:<item>:<suffix text>"`. Which half Forever loads is not known from
  the source ([verify]; the `@live` test counts both forms). Both are read.
  A change of connected realms gives a new key, so the history of one
  place can split into two books.
- A realm's value is a table of items, or a string: the table serialized
  as CBOR (RFC 8949) by the game's `C_EncodingUtil.SerializeCBOR` (older
  clients: `LibCBOR-1.0`'s `Serialize`). At logout the current realm is
  packed only when the game has `C_EncodingUtil`; otherwise it stays a
  table. One other realm still a table is packed a frame after each login.
  The string's bytes, after Lua's escapes, are the CBOR.
- Seen on the owner's Auctionator 352 save (Forever, 2026-12-08, db
  version 8), and not in version 321's source: a realm's table can be
  chunked, `{serialized = true, [1] = <string>, ..., [N] = <string>}`,
  each numbered string one CBOR map of up to 10 000 items (a map with a
  two-byte length). The chunks are decoded in number order and merged;
  the numbers must run 1..N with no gap, every chunk must be a string
  holding a map, and an item key in two chunks refuses the file. Another
  key in such a table is counted as unknown. The realm's report counts
  the chunks (`chunks`) and marks it packed.
- A realm's table maps an item key (`dbKey`) to the item's record. A
  record that is itself a string is one item serialized as CBOR (a format
  of an older Auctionator that `InitializeDatabase` still reverses).
  A realm table may also hold `version` (2): it is not an item.
- An item key is the item id (`"12345"`), a battle pet's species
  (`"p:<species>"`), or gear as above. The plain item number holds every
  listing of the item, at every item level and suffix together, beside any
  `g:` or `gr:` key for the same listing; a move there may only be a
  different version of the item selling.
- An item's record is `{m = <last seen lowest price>, h = {[day] = <highest
  lowest price of the day>}, l = {[day] = <lowest lowest price of the
  day>}, a = {[day] = <most of it on sale at once that day>}}`. `l` holds a
  day only when it differs from `h`; `a` is missing from records older
  than December 2020, and for a day priced only from a price the player
  posted. Prices are in copper, and a full scan of the modern auction house
  stores a stack's buyout divided by its count, unrounded: a fraction is
  floored to copper here and counted (`rounded`). A field other than these
  four is counted (`unknown_fields`), not read.
- A day is a whole number of days since Auctionator's day 0,
  `time({year=2020, month=1, day=1, hour=0})`: the day Auctionator was
  loaded (the login or the last /reload), counted from local midnight of
  2020-01-01 on that machine. The day's keys are strings (`tostring(day)`)
  since an older conversion; numbers are read too.

**No seller names, by Auctionator 321's source.** The price database holds
what `SetPrice` records: per item, the day's lowest and highest lowest
buyout and the quantity on sale. No seller, no buyer and no character name
is in it (the ticket's question, answered from `Database/Mixin.lua`), and
the `@live` test checks that no record holds a field beyond those. wowlab
keeps none in any case: a row is the key, the day, two prices and a count.

Not confirmed from the source, checked by the owner-run `@live` test only:
whether `C_EncodingUtil.SerializeCBOR` writes Lua strings as CBOR byte
strings or text strings (both are read), whether it writes a table's
lengths as definite (an indefinite length is refused, with a message), and
whether a price can come back as a CBOR float (a fraction is floored).

A file is refused past `MAX_ROWS` item days in all, so a crafted file
cannot hold memory unbounded.

The CBOR decoder here reads only what RFC 8949 defines for the items a Lua
table can turn into (integers, byte and text strings, arrays, maps, tags,
`false`, `true`, `null`, `undefined` and floats), with bounds: the nesting
depth, every length against the bytes left, and a whole-decode budget, so
a crafted string cannot exhaust memory or time.
"""

from __future__ import annotations

import math
import re
import struct
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Final, Literal

from wowlab_core import layout, luadata
from wowlab_core.errors import WowlabError

__all__ = [
    "DATABASE_VARIABLE",
    "DAY_ZERO",
    "FILE_NAME",
    "KNOWN_DB_VERSIONS",
    "MAX_CBOR_DEPTH",
    "MAX_DAY",
    "MAX_KEY_CHARS",
    "MAX_PRICE",
    "MAX_ROWS",
    "AuctionatorError",
    "CborError",
    "Database",
    "ItemKind",
    "PriceRow",
    "RealmPrices",
    "auctionator_files",
    "day_date",
    "decode_cbor",
    "is_auctionator_file_name",
    "iter_rows",
    "key_kind",
    "key_text",
    "parse",
    "read",
    "read_database",
]

FILE_NAME: Final = "Auctionator.lua"
DATABASE_VARIABLE: Final = "AUCTIONATOR_PRICE_DATABASE"
# `VERSION_KEY_SERIALIZED` in `Source/Variables/Main.lua` (version 321).
KNOWN_DB_VERSIONS: Final[tuple[int, ...]] = (8,)
_DB_VERSION_KEY: Final = "__dbversion"
# A realm table's own marker (`realmData.version = 2`), not an item.
_REALM_VERSION_KEY: Final = "version"
# Auctionator's day 0 (`Auctionator.Constants.SCAN_DAY_0`).
DAY_ZERO: Final = date(2020, 1, 1)
# The last day read: 2020-01-01 plus 100 000 days is in the year 2293.
MAX_DAY: Final = 100_000
# The largest price or count read: a double holds every whole number below it.
MAX_PRICE: Final = 2**53
MAX_KEY_CHARS: Final = 128
MAX_CBOR_DEPTH: Final = 16
# The most rows one file may give (every realm together): past it the file
# is refused, so a crafted file cannot hold the sync's memory unbounded.
MAX_ROWS: Final = 10_000_000
# The fields of an item's record (`SetPrice`).
_RECORD_FIELDS: Final = frozenset({"m", "h", "l", "a"})

ItemKind = Literal["item", "pet", "gear", "gear_suffix", "other"]

_ITEM_RE: Final = re.compile(r"\A[0-9]{1,10}\Z")
_PET_RE: Final = re.compile(r"\Ap:([0-9]{1,10})\Z")
_GEAR_RE: Final = re.compile(r"\Ag:([0-9]{1,10}):([0-9]{1,5})\Z")
_GEAR_SUFFIX_RE: Final = re.compile(r"\Agr:([0-9]{1,10}):(.+)\Z", re.DOTALL)
# C0 and C1 controls, DEL, and the Unicode line and paragraph separators.
_CONTROL_RE: Final = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")


class AuctionatorError(WowlabError, ValueError):
    """An Auctionator file whose price database is not the shape Auctionator
    saves. The message quotes nothing from the file."""


class CborError(AuctionatorError):
    """A CBOR string that is not one this reader decodes. The message gives
    the byte offset and quotes nothing from the string."""


@dataclass(frozen=True, slots=True)
class PriceRow:
    """One item on one scan day: `low` is the lowest price seen that day,
    `high` the highest of the day's lowest prices, `available` the most on
    sale at once (None when the record has no count for the day). Copper."""

    key: str
    day: int
    low: int
    high: int
    available: int | None


@dataclass(frozen=True, slots=True)
class RealmPrices:
    """One realm's price database as read: its rows, the items they cover,
    and what was skipped (counts only; nothing quoted)."""

    realm: str
    encoded: bool  # the realm was a CBOR string, not a table
    items: int
    rows: tuple[PriceRow, ...]
    skipped_items: int  # a record that is not a table, or a key wowlab does not keep
    skipped_days: int  # a day, or a price or count, that is not a number in range
    days_without_high: int  # a day in `l` or `a` with none in `h` (Auctionator lists only `h`)
    rounded: int  # prices or counts with a fraction, floored to copper (or to a whole count)
    unknown_fields: int  # fields of an item's record other than m, h, l and a
    # (and keys of a chunked realm's table other than the flag and the parts)
    chunks: int  # the numbered CBOR parts of Auctionator 352's chunked form; 0 otherwise


# ─── CBOR (RFC 8949), bounded ───────────────────────────────────────────────


class _Cbor:
    """A one-pass decoder over `data`. Every length is checked against the
    bytes left before anything is built, and every item read is charged
    against `budget` (the length of the data), so the work is linear in the
    input."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.at = 0
        self.budget = len(data) + 1

    def fail(self, message: str) -> CborError:
        return CborError(f"CBOR at byte {self.at}: {message}")

    def take(self, n: int) -> bytes:
        if n > len(self.data) - self.at:
            raise self.fail("ends early")
        chunk = self.data[self.at : self.at + n]
        self.at += n
        return chunk

    def argument(self, info: int) -> int:
        if info < 24:
            return info
        if info == 31:
            raise self.fail("an indefinite length, which this reader does not decode")
        size = {24: 1, 25: 2, 26: 4, 27: 8}.get(info)
        if size is None:
            raise self.fail(f"reserved additional information {info}")
        return int.from_bytes(self.take(size), "big")

    def item(self, depth: int) -> object:
        if depth > MAX_CBOR_DEPTH:
            raise self.fail(f"nested deeper than {MAX_CBOR_DEPTH}")
        self.budget -= 1
        if self.budget < 0:
            raise self.fail("more items than bytes")
        head = self.take(1)[0]
        major, info = head >> 5, head & 0x1F
        if major == 7:
            return self.simple(info)
        value = self.argument(info)
        if major == 0:
            return value
        if major == 1:
            return -1 - value
        if major in (2, 3):
            raw = self.take(value)
            return raw.decode("utf-8", "surrogateescape")
        if major == 4:
            if value > len(self.data) - self.at:
                raise self.fail("an array longer than the bytes left")
            return [self.item(depth + 1) for _ in range(value)]
        if major == 5:
            if value > (len(self.data) - self.at) // 2:
                raise self.fail("a map longer than the bytes left")
            out: dict[object, object] = {}
            for _ in range(value):
                key = self.item(depth + 1)
                if isinstance(key, (list, dict)):
                    raise self.fail("a map key that is an array or a map")
                out[key] = self.item(depth + 1)
            return out
        # major 6: a tag; its number is not used, the item it wraps is.
        return self.item(depth + 1)

    def simple(self, info: int) -> object:
        if info == 20:
            return False
        if info == 21:
            return True
        if info in (22, 23):
            return None
        if info == 25:
            return struct.unpack(">e", self.take(2))[0]
        if info == 26:
            return struct.unpack(">f", self.take(4))[0]
        if info == 27:
            return struct.unpack(">d", self.take(8))[0]
        if info == 31:
            raise self.fail("a break with no indefinite length open")
        raise self.fail(f"simple value {info}, which a Lua table does not hold")


def decode_cbor(data: bytes) -> object:
    """One CBOR item from `data` (RFC 8949), as Python values: an integer,
    a `str` for a byte or text string (UTF-8 with `surrogateescape`, so the
    bytes survive), a list, a dict, a bool, None or a float. Bytes after the
    item are refused. Raises `CborError`."""
    decoder = _Cbor(bytes(data))
    value = decoder.item(0)
    if decoder.at != len(decoder.data):
        raise decoder.fail(f"{len(decoder.data) - decoder.at} bytes after the first item")
    return value


# ─── the price database ─────────────────────────────────────────────────────


def day_date(day: int) -> date:
    """The calendar date of Auctionator's scan day `day`."""
    return DAY_ZERO + timedelta(days=day)


def key_kind(key: str) -> tuple[ItemKind, int | None]:
    """What an item key names, and its item id (the pet's species for a pet;
    None for a key of no shape this reader knows)."""
    if _ITEM_RE.match(key):
        return "item", int(key)
    if m := _PET_RE.match(key):
        return "pet", int(m.group(1))
    if m := _GEAR_RE.match(key):
        return "gear", int(m.group(1))
    if m := _GEAR_SUFFIX_RE.match(key):
        return "gear_suffix", int(m.group(1))
    return "other", None


def key_text(key: object) -> str | None:
    """An item key as kept: text of 1 to `MAX_KEY_CHARS` characters with no
    control character, or a whole number (written as its digits)."""
    if isinstance(key, bool):
        return None
    if isinstance(key, int):
        return str(key) if 0 <= key < MAX_PRICE else None
    if isinstance(key, float) and key.is_integer() and 0 <= key < MAX_PRICE:
        return str(int(key))
    if not isinstance(key, str) or not 0 < len(key) <= MAX_KEY_CHARS:
        return None
    if _CONTROL_RE.search(key):
        return None
    try:
        key.encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate: not UTF-8 in the file
        return None
    return key


def _whole(value: object, high: int = MAX_PRICE) -> int | None:
    """A whole number from 0 to `high`: an int, a whole float, or a string
    of digits (a day key). Anything else is None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        number = value
    elif isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            return None
        number = int(value)
    elif isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 16:
        number = int(value)
    else:
        return None
    return number if 0 <= number <= high else None


def _amount(value: object) -> tuple[int | None, bool]:
    """A price or a count: a whole number, or a finite non-negative float
    floored to a whole number (a full scan of the modern auction house
    stores a stack's buyout divided by its count, unrounded), from 0 to
    `MAX_PRICE`; and whether it was floored. Anything else is None."""
    if isinstance(value, float) and math.isfinite(value) and not value.is_integer():
        if not 0 <= value <= MAX_PRICE:
            return None, False
        return math.floor(value), True
    return _whole(value), False


@dataclass(slots=True)
class _Days:
    """One `h`, `l` or `a` table as read: day to amount, the days whose
    amount could not be read (their day key could), and counts."""

    values: dict[int, int]
    bad_days: set[int]
    skipped: int
    rounded: int
    present: bool  # the record has the field at all
    not_table: bool  # it does, and it is not a table


def _days(value: object) -> _Days:
    """A `h`, `l` or `a` table. A table written as a Lua list (`{[1] = …}`
    loaded as a list) is read by position. A field that is there and is
    not a table counts as one skipped entry."""
    entries: Iterable[tuple[object, object]]
    if value is None:
        return _Days({}, set(), 0, 0, False, False)
    if isinstance(value, dict):
        entries = value.items()
    elif isinstance(value, list):
        entries = enumerate(value, 1)
    else:
        return _Days({}, set(), 1, 0, True, True)
    out = _Days({}, set(), 0, 0, True, False)
    for day_key, number in entries:
        day = _whole(day_key, MAX_DAY)
        amount, floored = _amount(number)
        if day is None or amount is None:
            out.skipped += 1
            if day is not None:
                out.bad_days.add(day)
            continue
        out.values[day] = amount
        out.rounded += floored
    return out


@dataclass(slots=True)
class _Item:
    rows: list[PriceRow]
    skipped: int
    orphan: int
    rounded: int
    unknown: int


def _rows_of(key: str, record: dict[object, object]) -> _Item:
    """One item's rows and what was not read. A day's low falls back to its
    high only when `l` has no entry for that day (Auctionator writes one
    only when it differs); a day whose `l` entry, or whose `l` itself,
    cannot be read gives no row."""
    high = _days(record.get("h"))
    low = _days(record.get("l"))
    available = _days(record.get("a"))
    _, m_rounded = _amount(record.get("m"))
    unknown = sum(1 for k in record if k not in _RECORD_FIELDS)
    rows: list[PriceRow] = []
    skipped = high.skipped + low.skipped + available.skipped
    for day in sorted(high.values):
        top = high.values[day]
        if day in low.bad_days or low.not_table:
            skipped += 1
            continue
        bottom = low.values.get(day, top)
        rows.append(
            PriceRow(key, day, min(bottom, top), max(bottom, top), available.values.get(day))
        )
    orphan = len((set(low.values) | set(available.values)) - set(high.values))
    rounded = high.rounded + low.rounded + available.rounded + int(m_rounded)
    return _Item(rows, skipped, orphan, rounded, unknown)


_SERIALIZED_FLAG: Final = "serialized"


def _chunked(value: object) -> bool:
    """Whether a realm's table is Auctionator 352's chunked form: it holds
    `serialized = true`."""
    return isinstance(value, dict) and value.get(_SERIALIZED_FLAG) is True


def _unchunk(value: dict[object, object]) -> tuple[dict[object, object], int, int]:
    """A chunked realm's items: each numbered string decoded as CBOR, in
    number order, and the maps merged; the number of chunks; and the keys
    of the table that are neither the flag nor a chunk number (counted as
    unknown fields). The numbers must run 1..N with no gap, every chunk
    must be a string holding a CBOR map, and an item key in two chunks is
    refused (Auctionator writes each item once). Raises `AuctionatorError`
    (`CborError` for a chunk that is not CBOR)."""
    numbers = sorted(k for k in value if isinstance(k, int) and not isinstance(k, bool) and k > 0)
    other = sum(1 for k in value if k != _SERIALIZED_FLAG and k not in numbers)
    if not numbers:
        raise AuctionatorError("a realm's price data is marked packed but holds no part")
    if numbers != list(range(1, len(numbers) + 1)):
        raise AuctionatorError("a realm's packed price data has a gap in its numbered parts")
    items: dict[object, object] = {}
    for number in numbers:
        chunk = value[number]
        if not isinstance(chunk, str):
            raise AuctionatorError(f"part {number} of a realm's packed price data is not a string")
        decoded = decode_cbor(chunk.encode("utf-8", "surrogateescape"))
        if not isinstance(decoded, dict):
            raise AuctionatorError(f"part {number} of a realm's packed price data is not a table")
        if any(k in items for k in decoded):
            raise AuctionatorError(
                f"part {number} of a realm's packed price data repeats an item of an earlier part"
            )
        items.update(decoded)
    return items, len(numbers), other


def _realm(name: str, value: object, budget: int = MAX_ROWS) -> RealmPrices:
    encoded = isinstance(value, str)
    chunks = 0
    table_unknown = 0
    if encoded:
        assert isinstance(value, str)
        value = decode_cbor(value.encode("utf-8", "surrogateescape"))
    elif _chunked(value):
        assert isinstance(value, dict)
        value, chunks, table_unknown = _unchunk(value)
        encoded = True
    entries: Iterable[tuple[object, object]]
    if isinstance(value, dict):
        entries = value.items()
    elif isinstance(value, list):
        entries = enumerate(value, 1)
    else:
        raise AuctionatorError(f"the price data of realm {name!r} is not a table")
    rows: list[PriceRow] = []
    items = skipped_items = skipped_days = orphan_days = rounded = 0
    unknown = table_unknown
    for raw_key, record in entries:
        if raw_key == _REALM_VERSION_KEY:
            continue
        if isinstance(record, str):
            # An item left in an older Auctionator's per-item CBOR format.
            try:
                record = decode_cbor(record.encode("utf-8", "surrogateescape"))
            except CborError:
                skipped_items += 1
                continue
        key = key_text(raw_key)
        if key is None or not isinstance(record, dict):
            skipped_items += 1
            continue
        item = _rows_of(key, record)
        items += 1
        rows.extend(item.rows)
        if len(rows) > budget:
            raise AuctionatorError(
                f"Auctionator's price data holds more than {MAX_ROWS} item days; it was not read"
            )
        skipped_days += item.skipped
        orphan_days += item.orphan
        rounded += item.rounded
        unknown += item.unknown
    return RealmPrices(
        realm=name,
        encoded=encoded,
        items=items,
        rows=tuple(rows),
        skipped_items=skipped_items,
        skipped_days=skipped_days,
        days_without_high=orphan_days,
        rounded=rounded,
        unknown_fields=unknown,
        chunks=chunks,
    )


def _realm_name(key: object) -> str | None:
    if not isinstance(key, str) or not 0 < len(key) <= MAX_KEY_CHARS or _CONTROL_RE.search(key):
        return None
    try:
        key.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return key


@dataclass(frozen=True, slots=True)
class Database:
    """What one file's price database holds: each realm's prices, the
    `__dbversion` as read, and warnings (wowlab's own words)."""

    realms: tuple[RealmPrices, ...]
    db_version: int | None
    warnings: tuple[str, ...]
    found: bool  # the file assigns AUCTIONATOR_PRICE_DATABASE at all


def read_database(values: dict[str, object]) -> Database:
    """The price database out of a parsed file's top-level values
    (`luadata.LuaDocument.to_python()`). A file with no
    `AUCTIONATOR_PRICE_DATABASE` gives no realm. Raises `AuctionatorError`
    when the variable is not a table, and `CborError` for an encoded realm
    that cannot be decoded."""
    if DATABASE_VARIABLE not in values or values[DATABASE_VARIABLE] is None:
        return Database(realms=(), db_version=None, warnings=(), found=False)
    table = values[DATABASE_VARIABLE]
    if not isinstance(table, dict):
        if table == []:
            return Database(realms=(), db_version=None, warnings=(), found=True)
        raise AuctionatorError(f"{DATABASE_VARIABLE} is not a table")
    warnings: list[str] = []
    version = _whole(table.get(_DB_VERSION_KEY), 1_000_000)
    if version not in KNOWN_DB_VERSIONS:
        warnings.append(
            f"Auctionator's price database is version {version if version is not None else 'unknown'}, "
            f"not one wowlab knows ({', '.join(map(str, KNOWN_DB_VERSIONS))}); it was read as "
            "version 8 is"
        )
    realms: list[RealmPrices] = []
    unnamed = 0
    used = 0  # rows of the realms read so far, against MAX_ROWS
    for key, value in table.items():
        if key == _DB_VERSION_KEY:
            continue
        name = _realm_name(key)
        if name is None:
            unnamed += 1
            continue
        realm = _realm(name, value, MAX_ROWS - used)
        used += len(realm.rows)
        realms.append(realm)
    if unnamed:
        warnings.append(f"{unnamed} realm key(s) were not text wowlab keeps and were not read")
    return Database(realms=tuple(realms), db_version=version, warnings=tuple(warnings), found=True)


def parse(data: bytes) -> Database:
    """An `Auctionator.lua` from its bytes. A file that is not data is
    refused by `luadata` (`LuaDataError`, with a position)."""
    return read_database(luadata.parse(data).to_python())


def read(path: Path, *, root: Path | None = None) -> Database:
    """Read an `Auctionator.lua` (read-only; writes nothing, L1)."""
    return read_database(luadata.read(path, root=root).to_python())


def is_auctionator_file_name(name: str) -> bool:
    """`Auctionator.lua` in any spelling of its case (never the `.bak`)."""
    return name.casefold() == FILE_NAME.casefold()


def auctionator_files(
    files: Iterable[layout.SavedVariablesFile], account: str | None = None
) -> list[layout.SavedVariablesFile]:
    """The account-wide `Auctionator.lua` files among a layout's
    SavedVariables files, by path; only `account`'s when given. The price
    database is account-wide: a character's file holds none."""
    found = [
        f
        for f in files
        if not f.backup
        and f.scope == "account"
        and is_auctionator_file_name(f.path.rsplit("/", 1)[-1])
        and (account is None or f.account == account)
    ]
    return sorted(found, key=lambda f: f.path)


def iter_rows(database: Database) -> Iterator[tuple[str, PriceRow]]:
    """Every (realm, row) of a database."""
    for realm in database.realms:
        for row in realm.rows:
            yield realm.realm, row
