"""Constructed Auctionator price databases for the M25-35 tests.

CONSTRUCTED INPUT (owner decision 2026-12-08, L8 exception for the
Auctionator reader). No byte of a real `Auctionator.lua` is in the
repository: the scrub tool refuses the owner's file. What is built here is
the shape Auctionator's public source gives, version 321 (`## Version: 321`,
interface 120005), read in the public mirror `qyh214/wow_addons_private_use`
(`AddOns/Auctionator/`, fetched 2026-12-08):

- `Source/Variables/Main.lua`, `InitializeDatabase`:
  `AUCTIONATOR_PRICE_DATABASE = {["__dbversion"] = 8, [<realm>] = <table or
  string>}`; at logout the realm's table is replaced by
  `C_EncodingUtil.SerializeCBOR(raw)` (else `LibCBOR:Serialize`), a CBOR
  string; an older per-item CBOR string is still reversed; a realm table may
  hold `version = 2`.
- `Source/Database/Mixin.lua`, `SetPrice`: an item's record is
  `{m = <price>, h = {[day] = <price>}, l = {[day] = <price>}, a = {[day] =
  <count>}}` with `day = tostring(<scan day>)`; `l` only where it differs.
- `Source/Utilities/DBKeyFromLink.lua`, `DBKeyFromBrowseResult.lua`: item
  keys `"<item>"`, `"p:<species>"`, `"g:<item>:<level>"`, `"gr:<item>:<suffix>"`.

The file text follows `docs/LAB_FORMATS.md` §4.2 (what the client writes):
a leading empty line, a tab per level, every entry ending with a comma, CRLF
on macOS, strings with `\\"`, `\\\\`, `\\n`, `\\r` and decimal `\\ddd` for other
control bytes (here always three digits, so a digit after one is never read
into it), other bytes raw. Whether `C_EncodingUtil.SerializeCBOR`
writes a Lua string as a CBOR byte string or a text string is not in the
source: `cbor(..., text=True)` builds either, and the owner-run `@live` test
reads the real file. Every realm, item, price and count is invented.
"""

from __future__ import annotations

import struct
from collections.abc import Mapping, Sequence

CRLF = b"\r\n"


def _head(major: int, n: int) -> bytes:
    if n < 24:
        return bytes([major << 5 | n])
    for info, size in ((24, 1), (25, 2), (26, 4), (27, 8)):
        if n < 1 << (8 * size):
            return bytes([major << 5 | info]) + n.to_bytes(size, "big")
    raise ValueError("too large")


def cbor(value: object, *, text: bool = False, floats: bool = False) -> bytes:
    """CBOR (RFC 8949) for a Lua-shaped value: an int, a str (a byte string,
    or a text string with `text`), a bool, None, a float, a list (an array)
    or a dict (a map). With `floats`, every int is written as a double."""
    if isinstance(value, bool):
        return bytes([0xF5 if value else 0xF4])
    if value is None:
        return bytes([0xF6])
    if isinstance(value, int):
        if floats:
            return b"\xfb" + struct.pack(">d", float(value))
        return _head(0, value) if value >= 0 else _head(1, -1 - value)
    if isinstance(value, float):
        return b"\xfb" + struct.pack(">d", value)
    if isinstance(value, (str, bytes)):
        raw = value.encode("utf-8") if isinstance(value, str) else value
        return _head(3 if text else 2, len(raw)) + raw
    if isinstance(value, Sequence):
        return _head(4, len(value)) + b"".join(cbor(v, text=text, floats=floats) for v in value)
    if isinstance(value, Mapping):
        out = _head(5, len(value))
        for k, v in value.items():
            out += cbor(k, text=text, floats=floats) + cbor(v, text=text, floats=floats)
        return out
    raise TypeError(type(value))


def lua_string(data: bytes) -> bytes:
    """A Lua string literal as the client writes one (§4.2)."""
    out = bytearray(b'"')
    for byte in data:
        if byte == 0x22:
            out += b'\\"'
        elif byte == 0x5C:
            out += b"\\\\"
        elif byte == 0x0A:
            out += b"\\n"
        elif byte == 0x0D:
            out += b"\\r"
        elif byte < 0x20 or byte == 0x7F:
            out += b"\\%03d" % byte
        else:
            out.append(byte)
    out += b'"'
    return bytes(out)


def _key(key: object) -> bytes:
    if isinstance(key, int):
        return b"[" + str(key).encode("ascii") + b"]"
    assert isinstance(key, str)
    return b"[" + lua_string(key.encode("utf-8")) + b"]"


def lua_value(value: object, depth: int = 1) -> bytes:
    """A Lua value as the client writes one, tables over several lines."""
    if isinstance(value, bool):
        return b"true" if value else b"false"
    if isinstance(value, int):
        return str(value).encode("ascii")
    if isinstance(value, float):
        return repr(value).encode("ascii")
    if isinstance(value, bytes):
        return lua_string(value)
    if isinstance(value, str):
        return lua_string(value.encode("utf-8"))
    assert isinstance(value, Mapping)
    pad = b"\t" * depth
    lines = [b"{"]
    for k, v in value.items():
        lines.append(pad + _key(k) + b" = " + lua_value(v, depth + 1) + b",")
    lines.append(b"\t" * (depth - 1) + b"}")
    return CRLF.join(lines)


def item(
    high: Mapping[int, int],
    low: Mapping[int, int] | None = None,
    available: Mapping[int, int] | None = None,
    *,
    last: int | None = None,
    int_days: bool = False,
) -> dict[str, object]:
    """One item's record as `SetPrice` leaves it: day keys as strings
    (`tostring(day)`), or as numbers with `int_days`."""

    def days(m: Mapping[int, int]) -> dict[object, int]:
        return {(d if int_days else str(d)): v for d, v in m.items()}

    record: dict[str, object] = {
        "l": days(low or {}),
        "h": days(high),
    }
    if available is not None:
        record["a"] = days(available)
    record["m"] = last if last is not None else (list(high.values())[-1] if high else 0)
    return record


def auctionator_file(
    realms: Mapping[str, object],
    *,
    db_version: int = 8,
    before: bytes = b"",
) -> bytes:
    """An account `Auctionator.lua`: an `AUCTIONATOR_SAVEDVARS` table (and
    `before`, more top-level lines), then the price database, then the
    posting history. A realm's value that is `bytes` is written as a string
    (an encoded realm), anything else as a table."""
    database: dict[str, object] = {"__dbversion": db_version}
    database.update(realms)
    parts = [
        b"",
        b"AUCTIONATOR_SAVEDVARS = {" + CRLF + b'\t["LastScanTime"] = 1764000000,' + CRLF + b"}",
    ]
    if before:
        parts.append(before)
    parts.append(b"AUCTIONATOR_PRICE_DATABASE = " + lua_value(database))
    parts.append(
        b"AUCTIONATOR_POSTING_HISTORY = {" + CRLF + b'\t["__dbversion"] = 1,' + CRLF + b"}"
    )
    return CRLF.join(parts) + CRLF


# A realm of three items and a pet, over five scan days (day 2190 is 2025-12-30).
DAY = 2190
REALM_TABLE: dict[str, object] = {
    "2589": item(
        {DAY: 120, DAY + 1: 130, DAY + 2: 125, DAY + 3: 128, DAY + 4: 400},
        {DAY + 1: 110},
        {DAY: 40, DAY + 1: 55, DAY + 2: 38, DAY + 3: 41, DAY + 4: 3},
    ),
    "g:15211:18": item({DAY + 2: 25000, DAY + 4: 24000}, None, {DAY + 2: 1, DAY + 4: 2}),
    "p:39": item({DAY + 3: 9000}),
    "gr:15211:of the Bear": item({DAY: 31000}),
}
