# Probe from review of m25/39-codex; reproduces the printed codex coming out blank when the keybinds cheat sheet was left open on the Keybinds tab
"""M25-39 merged with M25-44: page.css has two `@media print` blocks. The
cheat sheet's hides every element of the body while `#kb-sheet` is not
`hidden` (`body:has(#kb-sheet:not([hidden])) * { visibility: hidden; }`)
and shows only the sheet. The sheet keeps its open state when the player
leaves the Keybinds tab. If the player opens the cheat sheet, goes back to
the Character tab, opens the codex and prints, the cheat sheet's rule hides
the codex while the sheet's own view is not displayed: the page prints blank.

Run in Chromium through Playwright on the real server over the captured
install the codex tests use (copied into `tmp_path`). It skips where
Playwright is missing, as the codex's own print test does, unless
`WOWLAB_REQUIRE_BROWSER=1`. Nothing reads or writes a real install.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_ui_codex as codex
from _browser import no_browser

server = codex.server
install = codex.install
home = codex.home

_JS = r"""
"use strict";
let playwright;
try {
  playwright = require("playwright");
} catch (error) {
  console.log(JSON.stringify({ skip: "Playwright is not installed for Node: " + error.message }));
  process.exit(0);
}
const LOOK = () => {
  const vis = (sel) => {
    const e = document.querySelector(sel);
    return e ? getComputedStyle(e).visibility : null;
  };
  return {
    sheetOpen: !document.getElementById("kb-sheet").hidden,
    codexOpen: !document.getElementById("codex-view").hidden,
    codexTitle: vis("#codex-title"),
    codexSlot: vis("#codex-book .codex-slot"),
    sheetTitle: vis("#kb-sheet-title"),
    sheetShown: getComputedStyle(document.getElementById("kb-sheet")).display !== "none" &&
      document.getElementById("kb-sheet").getClientRects().length > 0,
    banner: vis("header.banner"),
  };
};
async function toCharacter(page) {
  await page.click("#sec-characters");
  await page.click("#tab-character");
  await page.waitForSelector("#char-codex-button:not([hidden])", { timeout: 60000 });
}
async function openSheet(page) {
  await page.click("#sec-keybinds");
  await page.waitForSelector("#kb-sheet-show:not([disabled])", { timeout: 60000 });
  await page.click("#kb-sheet-show");
  await page.waitForSelector("#kb-sheet:not([hidden])", { timeout: 60000 });
}
async function openCodex(page) {
  await page.click("#char-codex-button");
  await page.waitForSelector("#codex-print:not([disabled])", { timeout: 60000 });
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
    const fresh = async () => {
      const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
      await page.goto(process.argv[2]);
      await page.waitForSelector("#char-cards .char-card", { timeout: 60000 });
      await page.click("#tab-character");
      await page.waitForSelector("#char-codex-button:not([hidden])", { timeout: 60000 });
      return page;
    };
    // Control: the codex printed with the sheet never opened.
    let page = await fresh();
    await openCodex(page);
    await page.emulateMedia({ media: "print" });
    res.codexAlone = await page.evaluate(LOOK);
    await page.close();
    // The cheat sheet printed through its own path.
    page = await fresh();
    await openSheet(page);
    await page.emulateMedia({ media: "print" });
    res.sheetAlone = await page.evaluate(LOOK);
    await page.close();
    // The sheet left open on Keybinds, then the codex opened and printed.
    page = await fresh();
    await openSheet(page);
    await toCharacter(page);
    await openCodex(page);
    await page.emulateMedia({ media: "print" });
    res.codexAfterSheet = await page.evaluate(LOOK);
    await page.close();
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify({ error: String(e && e.stack ? e.stack : e) })); });
"""


def _run(tmp_path: Path, url: str) -> dict[str, Any]:
    node = shutil.which("node")
    if node is None:
        no_browser("node is not on PATH")
    script = tmp_path / "m25-39-probe-print.js"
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


def test_printing_the_codex_after_the_cheat_sheet_was_left_open(
    tmp_path: Path, install: Path, server: Any
) -> None:
    out = _run(tmp_path, server.url)
    # Positive controls: each prints alone through its own path.
    assert out["codexAlone"]["codexTitle"] == "visible", json.dumps(out)
    assert out["codexAlone"]["codexSlot"] == "visible", json.dumps(out)
    # The sheet's own print is shown and the page around it hidden. Its
    # contents print hidden too (`body:has(...) *` outweighs `#kb-sheet *`),
    # a defect of main's sheet, not of this branch: not asserted here.
    assert out["sheetAlone"]["sheetShown"] is True, json.dumps(out)
    assert out["sheetAlone"]["banner"] == "hidden", json.dumps(out)
    # The defect: the sheet stayed open, so its print rule hides the codex.
    got = out["codexAfterSheet"]
    assert got["codexOpen"] is True, json.dumps(out)
    assert got["codexTitle"] == "visible" and got["codexSlot"] == "visible", json.dumps(out)
