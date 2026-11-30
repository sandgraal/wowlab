"""`imagesniff` (M23-04, ADR-0041 (3, 5)) accepts real images the project
owns: `fixtures/images/`, one original picture encoded by Apple `sips`
(PNG, JPEG) and Google `cwebp` (simple lossy, simple lossless and extended
WebP), each with a provenance row in `fixtures/README.md` (L8). No
SteamGridDB or Blizzard image is used.

Every prefix of each of them is refused as truncated; those prefixes are
cut here and so are constructed inputs, labelled as such.
"""

from __future__ import annotations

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


def test_every_image_fixture_is_graded() -> None:
    assert sorted(p.name for p in IMAGES.iterdir() if p.name != ".DS_Store") == sorted(EXPECTED)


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
