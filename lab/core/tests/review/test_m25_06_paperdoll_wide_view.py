# Probe from review of m25/06-gear-paperdoll; reproduces, at 40rem and wider,
# empty slots unreachable by keyboard, an open square losing its quality
# border, and the ranged slot's detail pushing the page sideways.
"""Browser probes of the paperdoll above 40rem (M25-06), on the real server
over the captured install the explorer tests use. Like the 320 px reflow test
in `test_ui_contrast.py`, they need Node with Playwright and Chromium, skip
without them, and fail instead of skipping when `WOWLAB_REQUIRE_BROWSER=1`
(CI).

Cases, each with its positive control:
- empty slot: the ticket says "hover or focus shows a tooltip"; at 320 px
  every empty slot's tip (slot name and "Empty") is shown (control), at
  960 px the tip is `display: none` and the outline is not focusable, so a
  keyboard or screen-reader user meets nothing for that slot (fails at
  fad82241);
- quality border: a closed filled square's border is its text colour, the
  quality colour (control); opening it should keep that border, but
  `.gear-more[aria-expanded="true"]`'s `border-color` wins the cascade
  (fails at fad82241);
- the ranged slot's detail: at 1280 px it stays inside the window (control);
  at 640 px it opens to the right of the last weapon square, past the
  window, and the page scrolls sideways (fails at fad82241).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_ui_explorer as first_stage
from _browser import no_browser

home = first_stage.home
install = first_stage.install
server = first_stage.server

_JS = r"""
"use strict";
let playwright;
try {
  playwright = require("playwright");
} catch (error) {
  console.log(JSON.stringify({ skip: "Playwright is not installed for Node: " + error.message }));
  process.exit(0);
}
(async () => {
  let browser;
  try {
    browser = await playwright.chromium.launch();
  } catch (error) {
    console.log(JSON.stringify({ skip: "Chromium does not launch: " + String(error.message).split("\n")[0] }));
    return;
  }
  const res = {};
  try {
    for (const width of [320, 640, 960, 1280]) {
      const ctx = await browser.newContext({ viewport: { width, height: 900 } });
      const page = await ctx.newPage();
      await page.goto(process.argv[2]);
      await page.waitForSelector("#char-cards .char-card", { timeout: 60000 });
      await page.click("#tab-character");
      await page.waitForSelector("#char-gear button.gear-tile", { timeout: 60000 });
      const info = await page.evaluate(() => {
        const empties = Array.from(document.querySelectorAll("#char-gear .gear-row-empty"));
        return {
          empty: empties.map((r) => ({
            tipShown: getComputedStyle(r.querySelector(".gear-tip")).display !== "none",
            focusable: r.querySelector(".gear-tile").tabIndex >= 0,
          })),
        };
      });
      const tiles = page.locator("#char-gear button.gear-tile");
      const n = await tiles.count();
      info.borders = [];
      for (let i = 0; i < n; i++) {
        const closed = await page.evaluate((i) => {
          const t = document.querySelectorAll("#char-gear button.gear-tile")[i];
          return getComputedStyle(t).borderTopColor;
        }, i);
        await tiles.nth(i).click();
        const open = await page.evaluate((i) => {
          const t = document.querySelectorAll("#char-gear button.gear-tile")[i];
          const d = t.parentElement.querySelector(".gear-detail").getBoundingClientRect();
          const root = document.documentElement;
          return { colour: getComputedStyle(t).color, border: getComputedStyle(t).borderTopColor,
            right: d.right, scrollWidth: root.scrollWidth, clientWidth: root.clientWidth };
        }, i);
        await tiles.nth(i).click();
        info.borders.push(Object.assign({ closed: closed }, open));
      }
      res[width] = info;
      await ctx.close();
    }
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify({ error: String(e && e.stack ? e.stack : e) })); });
"""


def _measure(tmp_path: Path, url: str) -> dict[str, Any]:
    node = shutil.which("node")
    if node is None:
        no_browser("node is not on PATH")
    script = tmp_path / "m25-06-paperdoll.js"
    script.write_text(_JS, encoding="utf-8")
    done = subprocess.run(
        [node, str(script), url],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    out: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    if "skip" in out:
        no_browser(out["skip"])
    assert "error" not in out, out["error"]
    return out


def test_empty_slots_borders_and_the_ranged_detail_above_40rem(
    tmp_path: Path, install: Path, server: Any
) -> None:
    out = _measure(tmp_path, server.url)
    narrow, mid, wide, widest = out["320"], out["640"], out["960"], out["1280"]

    # Controls first: the capture has empty slots and each one's tip shows
    # at 320 px; a closed square's border is its text colour (the
    # quality's); at 1280 px no detail pushes the page sideways.
    assert narrow["empty"] and all(e["tipShown"] for e in narrow["empty"]), narrow["empty"]
    assert wide["borders"] and all(b["closed"] == b["colour"] for b in wide["borders"])
    assert all(b["scrollWidth"] == b["clientWidth"] for b in widest["borders"]), widest["borders"]

    # The probes, all reported together.
    problems = []
    if not all(e["tipShown"] or e["focusable"] for e in wide["empty"]):
        problems.append(("960 px: an empty slot is neither focusable nor shown", wide["empty"]))
    if not all(b["border"] == b["colour"] for b in wide["borders"]):
        problems.append(("960 px: an open square loses its quality border", wide["borders"]))
    if not all(b["scrollWidth"] == b["clientWidth"] for b in mid["borders"]):
        problems.append(("640 px: an open detail scrolls the page sideways", mid["borders"]))
    assert problems == []
