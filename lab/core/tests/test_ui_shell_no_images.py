"""The shell carries no image bytes (M23-14; ADR-0041).

The page `wowlab ui` serves at `/` carries no picture: no `data:` URL but
the font files' (ADR-0035), no base64 run that opens like a PNG, JPEG, GIF
or WebP, no `<img>` with a `src` (the art layer's are src-less until
`page.js` sets one to an `/api/art/` path), and no SVG `<image>`. Art
reaches the page only through the art route, after first paint.

The size budgets M23-14 also set for `page.css` and `page.js` were dropped
by the owner on 2026-12-06 ("i dont care if the page isnt small"): the page
carries as much as it needs. Nothing here reads or writes an install.
"""

from __future__ import annotations

import base64
import re

from wowlab_core import ui

# The leading bytes of each raster kind, base64-encoded from the start of a
# string (as a `data:` URL or a pasted blob would carry them).
_IMAGE_BASE64_HEADS = {
    "png": base64.b64encode(b"\x89PNG\r\n\x1a\n")[:10].decode("ascii"),
    "jpeg": base64.b64encode(b"\xff\xd8\xff")[:4].decode("ascii"),
    "gif": base64.b64encode(b"GIF8")[:5].decode("ascii"),
    "webp/riff": base64.b64encode(b"RIFF")[:5].decode("ascii"),
}
_FONT_DATA_URL = re.compile(r"url\(data:font/woff2;base64,[A-Za-z0-9+/=]+\)")


def _shell() -> str:
    return ui.static_files()["/"].decode("utf-8")


# ─── no image bytes ──────────────────────────────────────────────────────────


def test_the_shell_carries_no_data_url_but_the_fonts() -> None:
    page = _shell()
    without_fonts = _FONT_DATA_URL.sub("", page)
    assert len(_FONT_DATA_URL.findall(page)) == 8  # ADR-0035's eight files
    # A `data:` URL is the scheme then a media type (`data:image/png;...`) or
    # a bare comma; prose such as "about this data: what ..." is neither.
    found = re.findall(r"data:\s*(?:[a-z]+/[a-z0-9.+-]+|[;,])", without_fonts, re.IGNORECASE)
    assert found == []


def test_the_shell_carries_no_base64_picture() -> None:
    page = _FONT_DATA_URL.sub("", _shell())
    found = {kind: head for kind, head in _IMAGE_BASE64_HEADS.items() if head in page}
    assert found == {}


def test_no_img_in_the_shell_has_a_source_and_no_svg_embeds_a_picture() -> None:
    page = _shell()
    imgs = re.findall(r"<img\b[^>]*>", page, flags=re.IGNORECASE)
    assert imgs, "the art layer's two src-less imgs are missing"
    assert [i for i in imgs if re.search(r"\b(src|srcset)\s*=", i, re.IGNORECASE)] == []
    assert re.search(r"<image\b", page, flags=re.IGNORECASE) is None


def test_no_style_rule_names_a_picture() -> None:
    style = _FONT_DATA_URL.sub("", _shell())
    assert re.findall(r"url\(", style) == []
    assert re.search(r"image-set\(", style) is None
