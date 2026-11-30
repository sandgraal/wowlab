"""Constructed share strings for the share-string tests (M22-19).

CONSTRUCTED INPUT. Every string here is built by this file from values the
tests invent, the way each addon builds its own (`docs/LAB_FORMATS.md` §18):
no string is copied from an addon, a website or a repository. The encoders
are written from the format descriptions, separately from the reader they
grade: CBOR as the client's `C_EncodingUtil.SerializeCBOR` writes a Lua
table (every string a byte string, through `_questie_build.cbor`), raw
Deflate as `CompressString(…, Deflate)` and LibDeflate's `CompressDeflate`
write it, standard base64, LibDeflate's print alphabet as its
`EncodeForPrint` loop does it (three bytes to four characters, low bits
first), and EllesmereUI's tagged text serializer. A GSE export is built in
the `COLLECTION` envelope its export dialog writes (`gse`).
"""

from __future__ import annotations

import base64
import zlib
from collections.abc import Mapping

from _questie_build import cbor


def deflate(raw: bytes) -> bytes:
    """Raw Deflate (no zlib header), at the best compression."""
    packer = zlib.compressobj(9, zlib.DEFLATED, -15)
    return packer.compress(raw) + packer.flush()


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def cbor_string(prefix: str, value: object) -> str:
    """`prefix` + base64(raw Deflate(CBOR(value))): GSE, GRIP-EMS."""
    return prefix + b64(deflate(cbor(value)))


def gse(
    sequences: Mapping[str, object],
    variables: Mapping[str, object] | None = None,
    macros: Mapping[str, object] | None = None,
) -> str:
    """A GSE `!GSE3!` export as its export dialog writes one (`GSE_GUI/
    Export.lua`, `compileExport`): `{type = "COLLECTION", payload =
    {Sequences, Variables, Macros, ElementCount}}`, each group by name."""
    groups = {
        "Sequences": dict(sequences),
        "Variables": dict(variables or {}),
        "Macros": dict(macros or {}),
    }
    count = sum(len(g) for g in groups.values())
    payload: dict[str, object] = {**groups, "ElementCount": count}
    return cbor_string("!GSE3!", {"type": "COLLECTION", "payload": payload})


def elvui(value: object, kind: str = "profile", profile: str | None = "Default") -> str:
    """An ElvUI `!E2!` export: the CBOR, then `::kind::profile` (a profile)
    or `::kind`, deflated and base64'd."""
    trailer = f"::{kind}" + (f"::{profile}" if profile is not None else "")
    return "!E2!" + b64(deflate(cbor(value) + trailer.encode("utf-8")))


def grip_cvar(overrides: Mapping[str, object], **meta: object) -> str:
    """A GRIP-EMS `!GEMSCP1!` CVar profile."""
    body: dict[str, object] = {"format": "GEMSCP1", "overrides": dict(overrides)}
    body.update(meta)
    return cbor_string("!GEMSCP1!", body)


_PRINT = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789()"


def print_encode(raw: bytes) -> str:
    """LibDeflate's `EncodeForPrint`, step by step: each three bytes as one
    24-bit number (first byte lowest), written as four 6-bit characters
    lowest first; the last one or two bytes as two or three characters."""
    out: list[str] = []
    whole = len(raw) - len(raw) % 3
    for i in range(0, whole, 3):
        cache = raw[i] + raw[i + 1] * 256 + raw[i + 2] * 65536
        for _ in range(4):
            out.append(_PRINT[cache % 64])
            cache //= 64
    cache, bits = 0, 0
    for byte in raw[whole:]:
        cache += byte << bits
        bits += 8
    while bits > 0:
        out.append(_PRINT[cache % 64])
        cache //= 64
        bits -= 6
    return "".join(out)


def eui_serialize(value: object) -> bytes:
    """EllesmereUI's serializer: `s<len>:<bytes>`, `n<number>;`, `T`, `F`,
    `N`, and `{` array values then `K<key><value>` pairs `}`. A list is an
    array; a dict's keys are written as `K` pairs."""
    if value is None:
        return b"N"
    if value is True:
        return b"T"
    if value is False:
        return b"F"
    if isinstance(value, (int, float)):
        return b"n" + repr(value).encode("ascii") + b";"
    if isinstance(value, str):
        value = value.encode("utf-8")
    if isinstance(value, bytes):
        return b"s" + str(len(value)).encode("ascii") + b":" + value
    if isinstance(value, (list, tuple)):
        return b"{" + b"".join(eui_serialize(v) for v in value) + b"}"
    if isinstance(value, dict):
        pairs = b"".join(b"K" + eui_serialize(k) + eui_serialize(v) for k, v in value.items())
        return b"{" + pairs + b"}"
    raise TypeError(type(value))


def eui(value: object, tag: str = "") -> str:
    """An EllesmereUI `!EUI_` profile string, or `!EUI<tag>_` share string."""
    return f"!EUI{tag}_" + print_encode(deflate(eui_serialize(value)))


def eui_raw(serialized: bytes, tag: str = "") -> str:
    """An EllesmereUI string around bytes given as they are (hostile tests)."""
    return f"!EUI{tag}_" + print_encode(deflate(serialized))
