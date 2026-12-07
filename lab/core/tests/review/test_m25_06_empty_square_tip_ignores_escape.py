# Probe from review of m25/06-gear-paperdoll; reproduces Escape not hiding the
# tip that keyboard focus shows on an empty square (it does on a filled one).
"""Round 2 of the M25-06 review, at 0b46651a. Empty squares became keyboard
stops whose focus shows their tip (the fix for round 1's finding). On a
filled square, Escape hides a tip that focus showed (`gearItem`'s keydown
handler adds `tip-off`); `emptyItem` has no such handler, so a tip that
focus showed on an empty square cannot be dismissed without moving focus
(WCAG 1.4.13, Dismissible).

Browser test on the real server over the captured install, like the 320 px
reflow test in `test_ui_contrast.py`: skips without Node, Playwright and
Chromium, and fails instead under `WOWLAB_REQUIRE_BROWSER=1` (CI).

- control: at 960 px, a filled square reached by Tab shows its tip, and
  Escape clips it to 1 px;
- the probe: an empty square reached by Tab shows its tip, and Escape
  should clip it the same way (fails at 0b46651a: the tip stays about
  71 px wide).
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
  const out = {};
  try {
    const ctx = await browser.newContext({ viewport: { width: 960, height: 900 } });
    const page = await ctx.newPage();
    await page.goto(process.argv[2]);
    await page.waitForSelector("#char-cards .char-card", { timeout: 60000 });
    await page.click("#tab-character");
    await page.waitForSelector("#char-gear button.gear-tile", { timeout: 60000 });
    const tipWidth = () => page.evaluate(() =>
      document.activeElement.parentElement.querySelector(".gear-tip").getBoundingClientRect().width);
    for (const [name, selector] of [["filled", "#char-gear button.gear-tile"], ["empty", "#char-gear .gear-row-empty .gear-tile"]]) {
      const tile = page.locator(selector).first();
      if (!(await tile.count())) { out[name] = null; continue; }
      // Reach it by Tab, so the focus is keyboard focus (`:focus-visible`).
      await tile.focus();
      await page.keyboard.press("Shift+Tab");
      await page.keyboard.press("Tab");
      const shown = await tipWidth();
      await page.keyboard.press("Escape");
      out[name] = { shown: shown, afterEscape: await tipWidth() };
    }
    await ctx.close();
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})().catch((e) => { console.log(JSON.stringify({ error: String(e && e.stack ? e.stack : e) })); });
"""


def test_escape_hides_the_tip_focus_showed_on_an_empty_square(
    tmp_path: Path, install: Path, server: Any
) -> None:
    node = shutil.which("node")
    if node is None:
        no_browser("node is not on PATH")
    script = tmp_path / "m25-06-escape.js"
    script.write_text(_JS, encoding="utf-8")
    done = subprocess.run(
        [node, str(script), server.url],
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
    filled, empty = out["filled"], out["empty"]
    # Control: the filled square's tip shows on focus and Escape clips it.
    assert filled is not None and filled["shown"] > 1 and filled["afterEscape"] <= 1, filled
    # The capture has an empty slot, and focus shows its tip.
    assert empty is not None and empty["shown"] > 1, empty
    # Probe: Escape clips it too.
    assert empty["afterEscape"] <= 1, empty
