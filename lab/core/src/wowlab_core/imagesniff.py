"""imagesniff: what kind of image a byte string is, and how big, or why it
is refused (ADR-0041 (3, 5), M23-04). Standard library only.

The art store keeps an image only after this module accepts it. Three
kinds are accepted: PNG, JPEG and still WebP, each with both sides from 1
to `MAX_SIDE` pixels. Everything else is refused with a reason:

- SVG (markup, which a browser may run) and any other markup;
- APNG (a PNG with an `acTL`, `fcTL` or `fdAT` chunk) and animated WebP
  (the VP8X animation flag, or an `ANIM` or `ANMF` chunk);
- a truncated file (a chunk, segment or scan that runs past the end, or a
  missing `IEND` or EOI);
- a declared side over `MAX_SIDE` (a header claiming 100000 x 100000 is
  refused before any pixel would be decoded);
- bytes after the end of the image (the usual way to make a polyglot, a
  file that is a valid image and also something else);
- any other format, and any header that breaks its format's rules.

Nothing is decoded: the sniffer walks the container (PNG chunks with their
CRCs, JPEG markers and scans, WebP's RIFF chunks) and reads the frame
header that carries the size. It never opens a file; the caller passes
the bytes it already holds, so it can cap them first (ADR-0041 (3): 6 MiB).
"""

from __future__ import annotations

import re
import struct
import zlib
from typing import Literal

from pydantic import BaseModel, ConfigDict

MAX_SIDE = 4096
"""The largest side accepted, in pixels (ADR-0041 (3))."""

Kind = Literal["png", "jpeg", "webp"]
RefusalReason = Literal[
    "svg",
    "markup",
    "apng",
    "animated-webp",
    "truncated",
    "too-large",
    "trailing-data",
    "malformed",
    "unknown",
]

MEDIA_TYPES: dict[str, str] = {
    "png": "image/png",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_ANIMATION = frozenset({b"acTL", b"fcTL", b"fdAT"})
_PNG_KNOWN_CRITICAL = frozenset({b"IHDR", b"PLTE", b"IDAT", b"IEND"})
# Colour type -> the bit depths the PNG specification allows for it.
_PNG_DEPTHS: dict[int, frozenset[int]] = {
    0: frozenset({1, 2, 4, 8, 16}),
    2: frozenset({8, 16}),
    3: frozenset({1, 2, 4, 8}),
    4: frozenset({8, 16}),
    6: frozenset({8, 16}),
}

# JPEG start-of-frame markers (every SOFn but DHT C4, JPG C8 and DAC CC).
_JPEG_SOF = frozenset(
    {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)
_JPEG_RST = frozenset(range(0xD0, 0xD8))
_JPEG_SOI, _JPEG_EOI, _JPEG_SOS, _JPEG_TEM = 0xD8, 0xD9, 0xDA, 0x01
_JPEG_SCAN_END = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]")

_WEBP_ANIMATION_FLAG = 0x02
_WEBP_ANIMATION_CHUNKS = frozenset({b"ANIM", b"ANMF"})
_WEBP_IMAGE_CHUNKS = frozenset({b"VP8 ", b"VP8L"})

# How far into a file to look for markup when no image signature matched.
_MARKUP_WINDOW = 4096


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Sniffed(_Model):
    """An accepted image: its kind and its declared size in pixels."""

    kind: Kind
    width: int
    height: int

    @property
    def media_type(self) -> str:
        """The `Content-Type` to serve it with (ADR-0041 (4))."""
        return MEDIA_TYPES[self.kind]


class Refused(_Model):
    """A refused byte string: a stable reason code and a sentence for a person."""

    reason: RefusalReason
    detail: str


class _RefusalError(Exception):
    def __init__(self, reason: RefusalReason, detail: str) -> None:
        super().__init__(detail)
        self.reason: RefusalReason = reason
        self.detail = detail


def sniff(data: bytes | bytearray | memoryview) -> Sniffed | Refused:
    """The kind and size of `data` if it is a PNG, JPEG or still WebP of at
    most `MAX_SIDE` x `MAX_SIDE`; otherwise why it is refused."""
    raw = bytes(data)
    try:
        if raw.startswith(_PNG_SIGNATURE):
            width, height = _png(raw)
            kind: Kind = "png"
        elif raw.startswith(b"\xff\xd8"):
            width, height = _jpeg(raw)
            kind = "jpeg"
        elif raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
            width, height = _webp(raw)
            kind = "webp"
        else:
            raise _not_an_image(raw)
        _check_size(width, height)
    except _RefusalError as refusal:
        return Refused(reason=refusal.reason, detail=refusal.detail)
    return Sniffed(kind=kind, width=width, height=height)


def _check_size(width: int, height: int) -> None:
    if width < 1 or height < 1:
        raise _RefusalError("malformed", f"a declared size of {width} x {height}")
    if width > MAX_SIDE or height > MAX_SIDE:
        raise _RefusalError(
            "too-large",
            f"a declared size of {width} x {height}; the limit is {MAX_SIDE} x {MAX_SIDE}",
        )


def _not_an_image(raw: bytes) -> _RefusalError:
    head = raw[:_MARKUP_WINDOW]
    if head.startswith(b"\xef\xbb\xbf"):
        head = head[3:]
    stripped = head.lstrip(b" \t\r\n\f")
    lowered = head.lower()
    if b"<svg" in lowered:
        return _RefusalError("svg", "an SVG image; only PNG, JPEG and still WebP are kept")
    if stripped.startswith(b"<"):
        return _RefusalError("markup", "markup (XML or HTML), not an image")
    return _RefusalError("unknown", "not a PNG, JPEG or WebP file")


def _count(n: int) -> str:
    return "1 byte" if n == 1 else f"{n} bytes"


def _truncated(what: str) -> _RefusalError:
    return _RefusalError("truncated", f"the file ends inside {what}")


# --- PNG -------------------------------------------------------------------


def _png(raw: bytes) -> tuple[int, int]:
    pos = len(_PNG_SIGNATURE)
    end = len(raw)
    width = height = colour = 0
    seen_ihdr = seen_plte = seen_idat = False
    while True:
        if pos + 8 > end:
            raise _truncated("a PNG chunk header (no IEND)")
        (length,) = struct.unpack_from(">I", raw, pos)
        kind = raw[pos + 4 : pos + 8]
        if length > 2**31 - 1:
            raise _RefusalError("malformed", f"a PNG chunk length of {length}")
        if not all(65 <= c <= 90 or 97 <= c <= 122 for c in kind):
            raise _RefusalError("malformed", f"a PNG chunk type {kind!r} that is not four letters")
        body_end = pos + 8 + length
        if body_end + 4 > end:
            raise _truncated(f"the PNG chunk {kind.decode('ascii')}")
        body = raw[pos + 8 : body_end]
        (crc,) = struct.unpack_from(">I", raw, body_end)
        if zlib.crc32(body, zlib.crc32(kind)) != crc:
            raise _RefusalError("malformed", f"the PNG chunk {kind.decode('ascii')} fails its CRC")
        pos = body_end + 4
        if not seen_ihdr:
            if kind != b"IHDR" or length != 13:
                raise _RefusalError("malformed", "a PNG whose first chunk is not a 13-byte IHDR")
            seen_ihdr = True
            width, height, depth, colour, compression, filtering, interlace = struct.unpack(
                ">IIBBBBB", body
            )
            _check_size(width, height)
            if depth not in _PNG_DEPTHS.get(colour, frozenset()):
                raise _RefusalError("malformed", f"PNG colour type {colour} at bit depth {depth}")
            if compression != 0 or filtering != 0 or interlace not in (0, 1):
                raise _RefusalError("malformed", "a PNG IHDR with an unknown method")
            continue
        if kind in _PNG_ANIMATION:
            raise _RefusalError(
                "apng",
                f"an animated PNG (an {kind.decode('ascii')} chunk); only still images are kept",
            )
        if kind == b"IHDR":
            raise _RefusalError("malformed", "a PNG with a second IHDR")
        if kind == b"PLTE":
            seen_plte = True
        elif kind == b"IDAT":
            seen_idat = True
        elif kind == b"IEND":
            break
        elif 65 <= kind[0] <= 90 and kind not in _PNG_KNOWN_CRITICAL:
            raise _RefusalError(
                "malformed", f"an unknown critical PNG chunk {kind.decode('ascii')}"
            )
    if not seen_idat:
        raise _RefusalError("malformed", "a PNG with no IDAT chunk")
    if colour == 3 and not seen_plte:
        raise _RefusalError("malformed", "a palette PNG with no PLTE chunk")
    if pos != end:
        raise _RefusalError("trailing-data", f"{_count(end - pos)} after the PNG's IEND chunk")
    return width, height


# --- JPEG ------------------------------------------------------------------


def _jpeg(raw: bytes) -> tuple[int, int]:
    end = len(raw)
    pos = 2  # after SOI
    size: tuple[int, int] | None = None
    scans = 0
    while True:
        if pos >= end:
            raise _truncated("a JPEG before its EOI marker")
        if raw[pos] != 0xFF:
            raise _RefusalError("malformed", f"a JPEG byte {raw[pos]:#04x} where a marker belongs")
        while pos < end and raw[pos] == 0xFF:
            pos += 1  # a marker may be preceded by fill bytes
        if pos >= end:
            raise _truncated("a JPEG marker")
        marker = raw[pos]
        pos += 1
        if marker == _JPEG_EOI:
            break
        if marker == 0x00 or marker == _JPEG_SOI:
            raise _RefusalError("malformed", f"a JPEG marker {marker:#04x} out of place")
        if marker in _JPEG_RST or marker == _JPEG_TEM:
            continue  # standalone markers carry no length
        if pos + 2 > end:
            raise _truncated("a JPEG segment length")
        (length,) = struct.unpack_from(">H", raw, pos)
        if length < 2:
            raise _RefusalError("malformed", f"a JPEG segment length of {length}")
        if pos + length > end:
            raise _truncated(f"the JPEG segment {marker:#04x}")
        segment = raw[pos + 2 : pos + length]
        pos += length
        if marker in _JPEG_SOF:
            if size is not None:
                raise _RefusalError("malformed", "a JPEG with a second frame header")
            if len(segment) < 6:
                raise _RefusalError("malformed", "a JPEG frame header too short to hold a size")
            height, width = struct.unpack_from(">HH", segment, 1)
            _check_size(width, height)
            size = (width, height)
        elif marker == _JPEG_SOS:
            if size is None:
                raise _RefusalError("malformed", "a JPEG scan before its frame header")
            scans += 1
            pos = _jpeg_skip_scan(raw, pos)
    if size is None or scans == 0:
        raise _RefusalError("malformed", "a JPEG with no frame header or no scan")
    if pos != end:
        raise _RefusalError("trailing-data", f"{_count(end - pos)} after the JPEG's EOI marker")
    return size


def _jpeg_skip_scan(raw: bytes, pos: int) -> int:
    """The offset of the first marker after the entropy-coded data at `pos`:
    an 0xFF followed by neither a stuffed 0x00, a restart marker nor another
    fill 0xFF. One regular-expression search, so a hostile scan made of
    stuffed bytes costs no Python loop per byte."""
    found = _JPEG_SCAN_END.search(raw, pos)
    if found is None:
        raise _truncated("a JPEG scan")
    return found.start()


# --- WebP ------------------------------------------------------------------


def _webp(raw: bytes) -> tuple[int, int]:
    end = len(raw)
    if end < 12:
        raise _truncated("the RIFF header")
    (riff_size,) = struct.unpack_from("<I", raw, 4)
    if riff_size + 8 > end:
        raise _truncated(f"the RIFF container (it declares {riff_size + 8} bytes, has {end})")
    if riff_size + 8 < end:
        raise _RefusalError(
            "trailing-data", f"{_count(end - riff_size - 8)} after the RIFF container"
        )
    chunks = _riff_chunks(raw)
    if not chunks:
        raise _RefusalError("malformed", "a WebP with no chunks")
    first, first_body = chunks[0]
    if first in _WEBP_IMAGE_CHUNKS:
        if len(chunks) != 1:
            raise _RefusalError("malformed", "a simple WebP with more than one chunk")
        return _webp_frame(first, first_body)
    if first != b"VP8X":
        raise _RefusalError("malformed", f"a WebP whose first chunk is {first!r}")
    if len(first_body) < 10:
        raise _RefusalError("malformed", "a VP8X chunk too short to hold the canvas")
    flags = first_body[0]
    if flags & _WEBP_ANIMATION_FLAG:
        raise _RefusalError("animated-webp", "an animated WebP (VP8X animation flag)")
    width = 1 + int.from_bytes(first_body[4:7], "little")
    height = 1 + int.from_bytes(first_body[7:10], "little")
    _check_size(width, height)
    frames: list[tuple[int, int]] = []
    for kind, body in chunks[1:]:
        if kind in _WEBP_ANIMATION_CHUNKS:
            raise _RefusalError(
                "animated-webp", f"an animated WebP (a {kind.decode('ascii')} chunk)"
            )
        if kind == b"VP8X":
            raise _RefusalError("malformed", "a WebP with a second VP8X chunk")
        if kind in _WEBP_IMAGE_CHUNKS:
            frames.append(_webp_frame(kind, body))
    if len(frames) != 1:
        raise _RefusalError("malformed", f"a still WebP with {len(frames)} image chunks")
    if frames[0] != (width, height):
        raise _RefusalError(
            "malformed",
            f"a WebP canvas of {width} x {height} around an image of {frames[0][0]} x {frames[0][1]}",
        )
    return width, height


def _riff_chunks(raw: bytes) -> list[tuple[bytes, bytes]]:
    chunks: list[tuple[bytes, bytes]] = []
    pos, end = 12, len(raw)
    while pos < end:
        if pos + 8 > end:
            raise _truncated("a RIFF chunk header")
        kind = raw[pos : pos + 4]
        (size,) = struct.unpack_from("<I", raw, pos + 4)
        body_end = pos + 8 + size
        if body_end > end:
            raise _truncated(f"the RIFF chunk {kind!r}")
        chunks.append((kind, raw[pos + 8 : body_end]))
        pos = body_end + (size & 1)  # a chunk of odd size is padded to even
        if pos > end:
            raise _truncated(f"the padding of the RIFF chunk {kind!r}")
    return chunks


def _webp_frame(kind: bytes, body: bytes) -> tuple[int, int]:
    if kind == b"VP8 ":
        if len(body) < 10:
            raise _truncated("a VP8 frame header")
        if body[0] & 0x01:
            raise _RefusalError("malformed", "a VP8 frame that is not a key frame")
        if body[3:6] != b"\x9d\x01\x2a":
            raise _RefusalError("malformed", "a VP8 frame without its start code")
        width = int.from_bytes(body[6:8], "little") & 0x3FFF
        height = int.from_bytes(body[8:10], "little") & 0x3FFF
        return width, height
    if len(body) < 5:
        raise _truncated("a VP8L header")
    if body[0] != 0x2F:
        raise _RefusalError("malformed", "a VP8L chunk without its signature byte")
    bits = int.from_bytes(body[1:5], "little")
    if bits >> 29:
        raise _RefusalError("malformed", f"a VP8L version of {bits >> 29}")
    return 1 + (bits & 0x3FFF), 1 + ((bits >> 14) & 0x3FFF)
