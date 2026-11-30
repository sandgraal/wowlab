"""`imagesniff` (M23-04, ADR-0041 (3, 5)) accepts real images the project
owns: `fixtures/images/`, one original picture encoded by Apple `sips`
(PNG, JPEG) and Google `cwebp` (simple lossy, simple lossless and extended
WebP), each with a provenance row in `fixtures/README.md` (L8). No
SteamGridDB or Blizzard image is used.

Every prefix of each of them is refused as truncated; those prefixes are
cut here and so are constructed inputs, labelled as such.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from wowlab_core.imagesniff import Refused, Sniffed, sniff

pytestmark = pytest.mark.parser

IMAGES = Path(__file__).resolve().parents[1] / "fixtures" / "images"

EXPECTED: dict[str, tuple[str, str]] = {
    "lab-gradient-48x32.sips.png": ("png", "image/png"),
    "lab-gradient-48x32.sips.jpg": ("jpeg", "image/jpeg"),
    "lab-gradient-48x32.vp8.webp": ("webp", "image/webp"),
    "lab-gradient-48x32.vp8l.webp": ("webp", "image/webp"),
    "lab-gradient-48x32.vp8x-alpha.webp": ("webp", "image/webp"),
}
# The shortest prefix that is still recognised as its kind.
_SIGNATURE_LENGTH = {"png": 8, "jpeg": 2, "webp": 12}


# Each image's SHA-256, as in its provenance row. tests/repo/test_bidi_controls.py
# leaves these exact paths out of its UTF-8 scan because they are held here.
SHA256: dict[str, str] = {
    "lab-gradient-48x32.sips.png": "ed2e3cd18d65d4682374f80356ecd30ed55826707e66992b3caa2e74bc34901d",
    "lab-gradient-48x32.sips.jpg": "a8ea08909210df244c6c863b9e622ecd61a66845f862eb15d200b60b08ec680a",
    "lab-gradient-48x32.vp8.webp": "aa52326c23f3cdae41feaec4b3dddfb08676bd2221e905633c433f523ab0ff2f",
    "lab-gradient-48x32.vp8l.webp": "46fb03baacf09c86a9ad0888135dd50a259ea26c9d529d67f41f2b44e2a9e2b4",
    "lab-gradient-48x32.vp8x-alpha.webp": (
        "0b8f2b6d66ac78d7bc5fde0fee65e68f23e1fb9277b260349c01bb3670ce9027"
    ),
}


def test_every_image_fixture_is_graded() -> None:
    # No other file may sit in the folder (the bidi scan's exemption is by exact path).
    assert sorted(p.name for p in IMAGES.iterdir() if p.name != ".DS_Store") == sorted(EXPECTED)
    assert sorted(SHA256) == sorted(EXPECTED)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_an_image_fixture_keeps_its_recorded_hash(name: str) -> None:
    assert hashlib.sha256((IMAGES / name).read_bytes()).hexdigest() == SHA256[name]


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_a_real_image_is_accepted_with_its_kind_and_size(name: str) -> None:
    kind, media_type = EXPECTED[name]
    result = sniff((IMAGES / name).read_bytes())
    assert isinstance(result, Sniffed), result
    assert (result.kind, result.width, result.height) == (kind, 48, 32)
    assert result.media_type == media_type


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_constructed_every_prefix_of_a_real_image_is_refused_as_truncated(name: str) -> None:
    data = (IMAGES / name).read_bytes()
    kind = EXPECTED[name][0]
    for cut in range(_SIGNATURE_LENGTH[kind], len(data)):
        result = sniff(data[:cut])
        assert isinstance(result, Refused), (name, cut)
        assert result.reason == "truncated", (name, cut, result)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_bytes_and_memoryview_sniff_alike(name: str) -> None:
    data = (IMAGES / name).read_bytes()
    assert sniff(memoryview(data)) == sniff(bytearray(data)) == sniff(data)
