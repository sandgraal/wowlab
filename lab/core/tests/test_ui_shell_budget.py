"""The shell's size budget for the art wave (M23-14; ADR-0041, the plan's
"Budgets" in `docs/handoffs/M23-art-proposal.md`).

Two things are pinned:

- **No image bytes.** The page `wowlab ui` serves at `/` carries no picture:
  no `data:` URL but the font files' (ADR-0035), no base64 run that opens
  like a PNG, JPEG, GIF or WebP, no `<img>` with a `src` (the art layer's two
  are src-less until `page.js` sets one to an `/api/art/` path), and no SVG
  `<image>`. Art reaches the page only through the art route, after first
  paint.
- **The growth since the last wave.** `page.css` grows by at most 12,000
  bytes and `page.js` by at most 80,000 over the baseline (M23's budgets:
  the plan's "6 KB", read strictly, and its "15 KB" of JS raised to 20,000
  by the owner on 2026-11-30 for M23-12's picker, then to 40,000 and later
  the same day to 80,000 on 2026-12-06 for M25's page rework, with the CSS
  raised to 12,000 with it, the baseline kept). The two files grew
  4,458 and 18,415 bytes over 443aafff (M22-30's #777 included, 130 and
  574), the parent of M23's first change to
  either file (#754). At the wave's close (M23-15) the baseline moved to
  the two files at d3fa8125, main after M23-17 (#781), and the same budgets
  carry on until a wave sets its own. The sizes are the files' bytes on
  disk, which is what the shell inlines; the colour and font rules the
  server appends are not counted.

When the next wave that sets a budget closes, move the baseline again:
set `BASE_CSS_BYTES` and `BASE_JS_BYTES` to the two files' sizes on `main`
at that merge, name the commit in the comment above them, and set each
budget to the wave after's, or delete these two tests if none sets one.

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

# `git show d3fa8125:lab/core/src/wowlab_core/ui/templates/<file> | wc -c`,
# 2026-11-30 (M23-15): main at the wave's close, after M23-17's merge (#781).
# They grew 4,458 and 18,415 bytes over 443aafff's 60,895 and 374,160 (M22-30's
# #777 included, 130 and 574). The budgets below
# carry on for whatever edits the two files next, until a wave sets its own.
BASE_COMMIT = "d3fa8125"
BASE_CSS_BYTES = 65_353
BASE_JS_BYTES = 392_575
# The budgets in bytes, strictly: the plan's "at most 6 KB of CSS", raised by
# the owner to 12,000 on 2026-12-06, and the plan's 15 KB of JS, raised by the
# owner to 20,000 on 2026-11-30 for M23-12, then to 40,000 and 80,000 on
# 2026-12-06 for M25's page rework.
CSS_BUDGET_BYTES = 12_000  # owner: 12,000 on 2026-12-06
JS_BUDGET_BYTES = 80_000  # owner: 20,000 on 2026-11-30, 80,000 on 2026-12-06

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


def budget_words(name: str, size: int, base: int, budget: int) -> str:
    """What a budget test prints, and says when it fails: the size, the
    change from the baseline, and the headroom left or the overrun."""
    grown = size - base
    change = f"{grown:,} bytes larger than" if grown >= 0 else f"{-grown:,} bytes smaller than"
    if grown <= budget:
        left = f"{budget - grown:,} bytes of headroom left"
    else:
        left = f"{grown - budget:,} bytes over it"
    return (
        f"{name} is {size:,} bytes, {change} its size at the baseline of {base:,} bytes "
        f"({BASE_COMMIT}); the budget is {budget:,} bytes of growth, {left}"
    )


def _grown(name: str, base: int, budget: int) -> tuple[int, str]:
    size = len((TEMPLATES / name).read_bytes())
    return size - base, budget_words(name, size, base, budget)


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


def test_the_css_grows_by_at_most_12_kb_over_the_pre_m23_shell() -> None:
    grown, words = _grown("page.css", BASE_CSS_BYTES, CSS_BUDGET_BYTES)
    print(words)
    assert grown <= CSS_BUDGET_BYTES, words


def test_the_js_grows_by_at_most_80_kb_over_the_pre_m23_shell() -> None:
    grown, words = _grown("page.js", BASE_JS_BYTES, JS_BUDGET_BYTES)
    print(words)
    assert grown <= JS_BUDGET_BYTES, words


def test_constructed_budget_words_read_for_growth_shrinkage_and_overrun() -> None:
    grew = budget_words("page.js", 1_400, 1_000, 1_000)
    assert "400 bytes larger than its size at the baseline of 1,000 bytes" in grew
    assert grew.endswith("600 bytes of headroom left")
    shrank = budget_words("page.js", 900, 1_000, 1_000)
    assert "100 bytes smaller than its size at the baseline" in shrank
    assert shrank.endswith("1,100 bytes of headroom left")
    over = budget_words("page.js", 2_250, 1_000, 1_000)
    assert "1,250 bytes larger than" in over
    assert over.endswith("250 bytes over it")
    assert "-" not in over.replace(BASE_COMMIT, "")
