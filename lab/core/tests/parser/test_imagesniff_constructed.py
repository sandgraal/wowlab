"""`imagesniff` (M23-04, ADR-0041 (3, 5)) on constructed, hostile inputs
(L8's hostile-input allowance): SVG and other markup, APNG, animated WebP,
truncated files, headers claiming 100000 x 100000 (or the largest side a
format can state), polyglots, other formats and broken headers. Every
input here is built in this file and labelled `constructed`; what the
sniffer accepts is graded on real images in `test_imagesniff_fixtures.py`.
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pytest

from wowlab_core import png
from wowlab_core.imagesniff import MAX_SIDE, Refused, Sniffed, sniff

pytestmark = pytest.mark.parser

IMAGES = Path(__file__).resolve().parents[1] / "fixtures" / "images"
REAL_PNG = (IMAGES / "lab-gradient-48x32.sips.png").read_bytes()
REAL_JPEG = (IMAGES / "lab-gradient-48x32.sips.jpg").read_bytes()
REAL_WEBP = (IMAGES / "lab-gradient-48x32.vp8x-alpha.webp").read_bytes()


def _refused(data: bytes) -> str:
    result = sniff(data)
    assert isinstance(result, Refused), result
    assert result.detail
    return result.reason


# --- builders (constructed) -------------------------------------------------


def _chunk(kind: bytes, body: bytes) -> bytes:
    crc = zlib.crc32(body, zlib.crc32(kind))
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)


def _ihdr(width: int, height: int, depth: int = 8, colour: int = 6) -> bytes:
    return _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, colour, 0, 0, 0))


def _png(width: int = 2, height: int = 2, extra: bytes = b"", ihdr: bytes | None = None) -> bytes:
    """A PNG container: IHDR, any `extra` chunks, a token IDAT, IEND. The
    sniffer never inflates IDAT, so its bytes need not decode."""
    head = ihdr if ihdr is not None else _ihdr(width, height)
    return (
        png.SIGNATURE
        + head
        + extra
        + _chunk(b"IDAT", zlib.compress(b"\x00" * 8))
        + _chunk(b"IEND", b"")
    )


def _riff(*chunks: tuple[bytes, bytes]) -> bytes:
    body = b"WEBP"
    for kind, data in chunks:
        body += kind + struct.pack("<I", len(data)) + data + (b"\x00" if len(data) & 1 else b"")
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _vp8x(width: int, height: int, flags: int = 0) -> tuple[bytes, bytes]:
    return (
        b"VP8X",
        bytes([flags, 0, 0, 0])
        + (width - 1).to_bytes(3, "little")
        + (height - 1).to_bytes(3, "little"),
    )


def _vp8(width: int, height: int) -> tuple[bytes, bytes]:
    # Frame tag (key frame, version 0, show frame), start code, then the sizes.
    return (
        b"VP8 ",
        b"\x10\x02\x00\x9d\x01\x2a" + struct.pack("<HH", width, height) + b"\x00" * 8,
    )


def _vp8l(width: int, height: int) -> tuple[bytes, bytes]:
    bits = (width - 1) | ((height - 1) << 14) | (1 << 28)
    return (b"VP8L", b"\x2f" + bits.to_bytes(4, "little") + b"\x00" * 3)


def _jpeg(width: int, height: int, *, tail: bytes = b"") -> bytes:
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    sos = b"\xff\xda" + struct.pack(">HB", 8, 1) + b"\x01\x00\x00\x3f\x00"
    scan = b"\x12\xff\x00\x34\xff\xd0\x56"  # a stuffed 0xFF and a restart marker
    return b"\xff\xd8" + sof + sos + scan + b"\xff\xd9" + tail


# --- the builders make images the sniffer accepts ----------------------------


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(_png(7, 5), id="constructed-png"),
        pytest.param(_jpeg(7, 5), id="constructed-jpeg"),
        pytest.param(_riff(_vp8(7, 5)), id="constructed-webp-vp8"),
        pytest.param(_riff(_vp8l(7, 5)), id="constructed-webp-vp8l"),
        pytest.param(
            _riff(_vp8x(7, 5, flags=0x10), (b"ALPH", b"\x00"), _vp8(7, 5)),
            id="constructed-webp-vp8x",
        ),
    ],
)
def test_constructed_controls_are_accepted(data: bytes) -> None:
    result = sniff(data)
    assert isinstance(result, Sniffed), result
    assert (result.width, result.height) == (7, 5)


# --- SVG and markup ----------------------------------------------------------

_SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"><script>alert(1)</script></svg>'
)


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(_SVG, id="constructed-svg"),
        pytest.param(b'<?xml version="1.0"?>\n' + _SVG, id="constructed-svg-xml-prolog"),
        pytest.param(
            b"\xef\xbb\xbf \r\n\t" + _SVG.upper(), id="constructed-svg-bom-whitespace-upper"
        ),
        pytest.param(b"<!-- a comment -->" + _SVG, id="constructed-svg-after-comment"),
    ],
)
def test_constructed_svg_is_refused(data: bytes) -> None:
    assert _refused(data) == "svg"


def test_constructed_html_is_refused_as_markup() -> None:
    assert _refused(b"<!doctype html><html><img src=x onerror=alert(1)></html>") == "markup"


# --- animation ---------------------------------------------------------------


def test_constructed_apng_is_refused() -> None:
    actl = _chunk(b"acTL", struct.pack(">II", 2, 0))
    assert _refused(_png(extra=actl)) == "apng"


@pytest.mark.parametrize("kind", [b"fcTL", b"fdAT"])
def test_constructed_apng_frame_chunk_without_actl_is_refused(kind: bytes) -> None:
    assert _refused(_png(extra=_chunk(kind, b"\x00" * 26))) == "apng"


def test_constructed_apng_from_a_real_png_is_refused() -> None:
    # The real fixture with an acTL spliced in after its IHDR (8 + 25 bytes).
    actl = _chunk(b"acTL", struct.pack(">II", 2, 0))
    assert _refused(REAL_PNG[:33] + actl + REAL_PNG[33:]) == "apng"


def test_constructed_animated_webp_flag_is_refused() -> None:
    data = _riff(_vp8x(7, 5, flags=0x02), (b"ANIM", b"\x00" * 6), (b"ANMF", b"\x00" * 16))
    assert _refused(data) == "animated-webp"


def test_constructed_animated_webp_flag_alone_is_refused() -> None:
    assert _refused(_riff(_vp8x(7, 5, flags=0x02), _vp8(7, 5))) == "animated-webp"


@pytest.mark.parametrize("kind", [b"ANIM", b"ANMF"])
def test_constructed_webp_animation_chunk_without_flag_is_refused(kind: bytes) -> None:
    assert _refused(_riff(_vp8x(7, 5), _vp8(7, 5), (kind, b"\x00" * 16))) == "animated-webp"


def test_constructed_real_webp_with_its_animation_flag_set_is_refused() -> None:
    data = bytearray(REAL_WEBP)
    assert data[12:16] == b"VP8X"
    data[20] |= 0x02
    assert _refused(bytes(data)) == "animated-webp"


# --- truncated ---------------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(_png()[:-12], id="constructed-png-no-iend"),
        pytest.param(_png()[:20], id="constructed-png-cut-in-ihdr"),
        pytest.param(_jpeg(7, 5)[:-2], id="constructed-jpeg-no-eoi"),
        pytest.param(_jpeg(7, 5)[:8], id="constructed-jpeg-cut-in-sof"),
        pytest.param(b"\xff\xd8", id="constructed-jpeg-soi-only"),
        pytest.param(_riff(_vp8(7, 5))[:-4], id="constructed-webp-cut"),
        pytest.param(_riff(_vp8(7, 5))[:16], id="constructed-webp-cut-short"),
    ],
)
def test_constructed_truncated_is_refused(data: bytes) -> None:
    assert _refused(data) == "truncated"


def test_constructed_riff_chunk_running_past_its_container_is_refused() -> None:
    kind, body = _vp8(7, 5)
    inner = b"WEBP" + kind + struct.pack("<I", len(body) + 100) + body
    assert _refused(b"RIFF" + struct.pack("<I", len(inner)) + inner) == "truncated"


# --- size --------------------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(_png(100000, 100000), id="constructed-png-100000"),
        pytest.param(_png(100000, 1), id="constructed-png-100000-wide"),
        pytest.param(_png(1, 100000), id="constructed-png-100000-tall"),
        pytest.param(
            _riff(_vp8x(100000, 100000), _vp8(16383, 16383)), id="constructed-webp-vp8x-100000"
        ),
        # JPEG and the simple WebP forms cannot state 100000: their largest sides.
        pytest.param(_jpeg(65535, 65535), id="constructed-jpeg-65535"),
        pytest.param(_riff(_vp8(16383, 16383)), id="constructed-webp-vp8-16383"),
        pytest.param(_riff(_vp8l(16384, 16384)), id="constructed-webp-vp8l-16384"),
        pytest.param(_png(MAX_SIDE + 1, MAX_SIDE), id="constructed-png-4097"),
        pytest.param(_jpeg(MAX_SIDE, MAX_SIDE + 1), id="constructed-jpeg-4097"),
    ],
)
def test_constructed_oversized_header_is_refused(data: bytes) -> None:
    assert _refused(data) == "too-large"


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(_png(MAX_SIDE, MAX_SIDE), id="constructed-png-4096"),
        pytest.param(_jpeg(MAX_SIDE, MAX_SIDE), id="constructed-jpeg-4096"),
        pytest.param(_riff(_vp8l(MAX_SIDE, MAX_SIDE)), id="constructed-webp-4096"),
    ],
)
def test_constructed_the_limit_itself_is_accepted(data: bytes) -> None:
    result = sniff(data)
    assert isinstance(result, Sniffed), result
    assert (result.width, result.height) == (MAX_SIDE, MAX_SIDE)


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(_png(0, 5), id="constructed-png-zero-width"),
        pytest.param(_jpeg(5, 0), id="constructed-jpeg-zero-height"),
        pytest.param(_riff(_vp8(0, 5)), id="constructed-webp-vp8-zero-width"),
    ],
)
def test_constructed_zero_side_is_refused(data: bytes) -> None:
    assert _refused(data) == "malformed"


# --- polyglots and trailing bytes ------------------------------------------

_ZIP_EOCD = b"PK\x05\x06" + b"\x00" * 18
_HTML = b"<html><script>alert(1)</script></html>"


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(REAL_PNG + _HTML, id="constructed-polyglot-png-html"),
        pytest.param(REAL_PNG + _ZIP_EOCD, id="constructed-polyglot-png-zip"),
        pytest.param(REAL_JPEG + _SVG, id="constructed-polyglot-jpeg-svg"),
        pytest.param(REAL_JPEG + REAL_JPEG, id="constructed-two-jpegs-mpo-style"),
        pytest.param(REAL_WEBP + _HTML, id="constructed-polyglot-webp-html"),
        pytest.param(REAL_PNG + b"\x00", id="constructed-png-one-trailing-byte"),
    ],
)
def test_constructed_bytes_after_the_image_are_refused(data: bytes) -> None:
    assert _refused(data) == "trailing-data"


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"PK\x03\x04" + REAL_PNG, id="constructed-polyglot-zip-png"),
        pytest.param(b"%PDF-1.4\n" + REAL_JPEG, id="constructed-polyglot-pdf-jpeg"),
    ],
)
def test_constructed_polyglot_led_by_another_format_is_refused(data: bytes) -> None:
    assert _refused(data) == "unknown"


def test_constructed_polyglot_gif_with_svg_is_named_svg() -> None:
    # An SVG anywhere in the first bytes of an unrecognised file is named as one.
    assert _refused(b"GIF89a\x01\x00\x01\x00\x00\x00\x00;" + _SVG) == "svg"


# --- anything else -----------------------------------------------------------


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"", id="constructed-empty"),
        pytest.param(b"GIF89a\x01\x00\x01\x00\x00\x00\x00;", id="constructed-gif"),
        pytest.param(b"BM" + b"\x00" * 52, id="constructed-bmp"),
        pytest.param(b"\x00\x00\x01\x00\x01\x00", id="constructed-ico"),
        pytest.param(b"\x1f\x8b\x08\x00" + b"\x00" * 16, id="constructed-gzip-svgz"),
        pytest.param(b"RIFF\x04\x00\x00\x00WAVE", id="constructed-riff-wave"),
        pytest.param(b"\x89PNG\r\n", id="constructed-png-short-signature"),
    ],
)
def test_constructed_other_format_is_refused_as_unknown(data: bytes) -> None:
    assert _refused(data) == "unknown"


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(_png(ihdr=_ihdr(4, 4, depth=3, colour=6)), id="constructed-png-bad-depth"),
        pytest.param(
            _png(ihdr=_ihdr(4, 4, depth=8, colour=3)), id="constructed-png-palette-without-plte"
        ),
        pytest.param(png.SIGNATURE + _chunk(b"IEND", b""), id="constructed-png-no-ihdr"),
        pytest.param(
            png.SIGNATURE + _ihdr(2, 2) + _chunk(b"IEND", b""), id="constructed-png-no-idat"
        ),
        pytest.param(_png(extra=_ihdr(2, 2)), id="constructed-png-second-ihdr"),
        pytest.param(_png(extra=_chunk(b"ZZZZ", b"")), id="constructed-png-unknown-critical-chunk"),
        pytest.param(
            _png(extra=b"\x00\x00\x00\x00a1b2\x00\x00\x00\x00"),
            id="constructed-png-chunk-type-not-letters",
        ),
        pytest.param(
            # The body byte of the real file's sRGB chunk (8 + 25 + 8 bytes in).
            REAL_PNG[:41] + bytes([REAL_PNG[41] ^ 0xFF]) + REAL_PNG[42:],
            id="constructed-png-bad-crc",
        ),
        pytest.param(
            b"\xff\xd8\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00\x12\xff\xd9",
            id="constructed-jpeg-scan-before-frame",
        ),
        pytest.param(b"\xff\xd8\xff\xd9", id="constructed-jpeg-no-frame"),
        pytest.param(b"\xff\xd8\x00\xff\xd9", id="constructed-jpeg-junk-between-markers"),
        pytest.param(b"\xff\xd8\xff\xe0\x00\x01\xff\xd9", id="constructed-jpeg-segment-length-1"),
        pytest.param(
            _jpeg(7, 5)[:2] + _jpeg(7, 5)[2:15] + _jpeg(7, 5)[2:], id="constructed-jpeg-two-frames"
        ),
        pytest.param(_riff(_vp8x(7, 5), _vp8(9, 9)), id="constructed-webp-canvas-mismatch"),
        pytest.param(_riff(_vp8x(7, 5)), id="constructed-webp-vp8x-no-frame"),
        pytest.param(_riff(_vp8x(7, 5), _vp8(7, 5), _vp8(7, 5)), id="constructed-webp-two-frames"),
        pytest.param(
            _riff(_vp8(7, 5), (b"EXIF", b"")), id="constructed-webp-simple-with-extra-chunk"
        ),
        pytest.param(_riff((b"ALPH", b"\x00")), id="constructed-webp-first-chunk-unknown"),
        pytest.param(
            _riff((b"VP8 ", b"\x11\x02\x00\x9d\x01\x2a\x07\x00\x05\x00")),
            id="constructed-webp-vp8-not-keyframe",
        ),
        pytest.param(
            _riff((b"VP8 ", b"\x10\x02\x00\x00\x00\x00\x07\x00\x05\x00")),
            id="constructed-webp-vp8-no-start-code",
        ),
        pytest.param(
            _riff((b"VP8L", b"\x2e\x00\x00\x00\x00")), id="constructed-webp-vp8l-bad-signature"
        ),
        pytest.param(
            _riff((b"VP8L", b"\x2f\x00\x00\x00\x20")), id="constructed-webp-vp8l-version-1"
        ),
    ],
)
def test_constructed_broken_header_is_refused_as_malformed(data: bytes) -> None:
    assert _refused(data) == "malformed"


def test_constructed_odd_riff_chunk_padding_is_honoured() -> None:
    # A 9-byte EXIF chunk is padded to 10; the frame after it is still found.
    data = _riff(_vp8x(7, 5, flags=0x08), _vp8(7, 5), (b"EXIF", b"\x00" * 9))
    result = sniff(data)
    assert isinstance(result, Sniffed), result


def test_a_refusal_never_raises_on_random_prefixes_of_hostile_inputs() -> None:
    # Every prefix of every constructed refusal above returns a Refused (or,
    # for a whole control image, a Sniffed); none raises.
    inputs = [_png(), _jpeg(7, 5), _riff(_vp8x(7, 5), _vp8(7, 5)), _SVG, REAL_PNG + _HTML]
    for data in inputs:
        for cut in range(len(data) + 1):
            assert isinstance(sniff(data[:cut]), Sniffed | Refused)


def test_constructed_six_mib_scan_of_stuffed_bytes_is_walked() -> None:
    # A hostile scan the size of the fetch cap (6 MiB) made only of stuffed
    # 0xFF 0x00 pairs and restart markers: found to end at EOI, no per-byte loop.
    scan = (b"\xff\x00" * 7 + b"\xff\xd3") * (6 * 2**20 // 16)
    base = _jpeg(7, 5)
    sos_end = base.index(b"\xff\xda") + 10
    data = base[:sos_end] + scan + b"\xff\xd9"
    result = sniff(data)
    assert isinstance(result, Sniffed), result
    assert _refused(data[:-1]) == "truncated"
