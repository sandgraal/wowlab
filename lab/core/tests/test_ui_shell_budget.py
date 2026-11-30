"""The shell's size budget for the art wave (M23-14; ADR-0041, the plan's
"Budgets" in `docs/handoffs/M23-art-proposal.md`).

Two things are pinned:

- **No image bytes.** The page `wowlab ui` serves at `/` carries no picture:
  no `data:` URL but the font files' (ADR-0035), no base64 run that opens
  like a PNG, JPEG, GIF or WebP, no `<img>` with a `src` (the art layer's two
  are src-less until `page.js` sets one to an `/api/art/` path), and no SVG
  `<image>`. Art reaches the page only through the art route, after first
  paint.
- **The wave's growth.** `page.css` grows by at most 6 KiB and `page.js` by
  at most 15 KiB over their sizes before the wave. The baseline is the two
  files at 443aafff (`git show 443aafff:lab/core/src/wowlab_core/ui/templates/page.css`),
  the parent of 3cd52597, M23-10's merge (#754), the first M23 change to
  either. The sizes are the files' bytes on disk, which is what the shell
  inlines; the colour and font rules the server appends are not M23's and
  are not counted.

Each failure says how much of the budget is used and how much is left, so a
ticket adding to either file (the picker, M23-12) can see its headroom.
Nothing here reads or writes an install.
"""

from __future__ import annotations

import base64
import re
from pathlib import Path

from wowlab_core import ui

TEMPLATES = Path(ui.__file__).resolve().parent / "templates"

# `git show 443aafff:lab/core/src/wowlab_core/ui/templates/<file> | wc -c`,
# 2026-11-30 (M23-14): the parent of M23-10's merge commit 3cd52597 (#754).
BASE_CSS_BYTES = 60_895
BASE_JS_BYTES = 374_160
# The plan's budgets: "at most 6 KB of CSS and 15 KB of JS", read as KiB.
CSS_BUDGET_BYTES = 6 * 1024
JS_BUDGET_BYTES = 15 * 1024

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


def _grown(name: str, base: int, budget: int) -> tuple[int, str]:
    size = len((TEMPLATES / name).read_bytes())
    grown = size - base
    words = (
        f"{name} is {size:,} bytes, {grown:+,} over its pre-M23 size of {base:,} bytes "
        f"(443aafff); the wave's budget is {budget:,} bytes, "
        f"{budget - grown:,} bytes of headroom left"
    )
    return grown, words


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


# ─── the wave's growth ───────────────────────────────────────────────────────


def test_the_css_grows_by_at_most_6_kib_over_the_pre_m23_shell() -> None:
    grown, words = _grown("page.css", BASE_CSS_BYTES, CSS_BUDGET_BYTES)
    print(words)
    assert grown <= CSS_BUDGET_BYTES, words


def test_the_js_grows_by_at_most_15_kib_over_the_pre_m23_shell() -> None:
    grown, words = _grown("page.js", BASE_JS_BYTES, JS_BUDGET_BYTES)
    print(words)
    assert grown <= JS_BUDGET_BYTES, words
