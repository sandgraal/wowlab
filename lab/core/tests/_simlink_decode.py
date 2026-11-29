"""A protobuf reader for the tests of `simlink` (M22-17), and nothing else.

Written from wowsims/forever's own `.proto` files at the commit
`wowsims_format.toml` names (proto/ui.proto `IndividualSimSettings`,
proto/api.proto `Player`, proto/common.proto `EquipmentSpec` and
`ItemSpec`), with the field numbers typed here from those files rather than
read from wowlab's format file, so a wrong number there is caught. It reads
the link's `#` part as `wowsimcli decodelink` does (standard base64, then
zlib, then the message) and gives each known field by name; a field it
does not know is kept by number with its wire type, so a sim-made link
(which holds many more fields) decodes too. It is a test helper: the
library has no protobuf reader.
"""

from __future__ import annotations

import base64
import urllib.parse
import zlib
from typing import Any

# message -> field number -> (name, kind, repeated); kind is "int" (a varint),
# "str" (UTF-8 text) or the name of a message.
SCHEMA: dict[str, dict[int, tuple[str, str, bool]]] = {
    "IndividualSimSettings": {
        15: ("api_version", "int", False),  # proto/ui.proto line 395
        3: ("player", "Player", False),  # line 401
    },
    "Player": {
        54: ("api_version", "int", False),  # proto/api.proto line 28
        51: ("name", "str", False),  # line 30
        1: ("race", "int", False),  # line 32
        2: ("class", "int", False),  # line 33
        3: ("equipment", "EquipmentSpec", False),  # line 35
        39: ("talents_string", "str", False),  # line 76
    },
    "EquipmentSpec": {
        1: ("items", "ItemSpec", True),  # proto/common.proto line 711
    },
    "ItemSpec": {
        1: ("id", "int", False),  # proto/common.proto line 702
        2: ("random_suffix", "int", False),  # line 703
        3: ("enchant", "int", False),  # line 704
    },
}


class DecodeError(ValueError):
    pass


def _varint(data: bytes, at: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        if at >= len(data) or shift > 63:
            raise DecodeError(f"a varint runs past the end at {at}")
        byte = data[at]
        at += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return value, at


def decode(data: bytes, message: str = "IndividualSimSettings") -> dict[str, Any]:
    """`data` as `message`: known fields by name (a repeated one as a list,
    in order), the others under `"unknown"` as (number, wire type) pairs."""
    schema = SCHEMA[message]
    out: dict[str, Any] = {}
    unknown: list[tuple[int, int]] = []
    order: list[int] = []
    at = 0
    while at < len(data):
        key, at = _varint(data, at)
        number, wire = key >> 3, key & 7
        order.append(number)
        if wire == 0:
            value, at = _varint(data, at)
        elif wire == 2:
            size, at = _varint(data, at)
            if at + size > len(data):
                raise DecodeError(f"field {number} runs past the end")
            value, at = data[at : at + size], at + size
        elif wire == 1:
            value, at = data[at : at + 8], at + 8
        elif wire == 5:
            value, at = data[at : at + 4], at + 4
        else:
            raise DecodeError(f"wire type {wire} at field {number}")
        known = schema.get(number)
        if known is None:
            unknown.append((number, wire))
            continue
        name, kind, repeated = known
        if kind == "int":
            if wire != 0:
                raise DecodeError(f"{message}.{name} is not a varint")
            item: Any = value
        elif kind == "str":
            if wire != 2:
                raise DecodeError(f"{message}.{name} is not length-delimited")
            item = bytes(value).decode("utf-8")
        else:
            if wire != 2:
                raise DecodeError(f"{message}.{name} is not a message")
            item = decode(bytes(value), kind)
        if repeated:
            out.setdefault(name, []).append(item)
        else:
            out[name] = item  # proto3: the last one wins
    if unknown:
        out["unknown"] = unknown
    out["_order"] = order
    return out


def without_order(decoded: Any) -> Any:
    """`decoded` without the `_order` lists, for comparing contents."""
    if isinstance(decoded, dict):
        return {k: without_order(v) for k, v in decoded.items() if k != "_order"}
    if isinstance(decoded, list):
        return [without_order(v) for v in decoded]
    return decoded


def settings_bytes(url: str) -> bytes:
    """The message a link's `#` part holds, as `wowsimcli decodelink` reads
    it: everything after the one `#`, standard base64, then zlib."""
    parts = url.split("#")
    if len(parts) != 2 or not parts[1]:
        raise DecodeError("not a link with one # part")
    raw = base64.b64decode(parts[1], validate=True)
    return zlib.decompress(raw)


def decode_link(url: str) -> dict[str, Any]:
    return decode(settings_bytes(url))


def page_and_query(url: str) -> tuple[str, str, str]:
    """The link's origin, path and query."""
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}", parts.path, parts.query
