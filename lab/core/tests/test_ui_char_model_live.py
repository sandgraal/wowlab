"""The paperdoll's 3D character on the owner's install, by hand (M25-43;
ADR-0033 layer c). Never run in CI (ADR-0012):

    WOWLAB_WOW_ROOT=<the install> uv run pytest -m live \
        lab/core/tests/test_ui_char_model_live.py -s

Run `wowlab char model` first (or Show in 3D under the paperdoll in
`wowlab ui`), so wowlab's data folder holds a model of this game version.
For each model there (at most `_MOST`), a `wowlab ui` server started here
serves it from `GET /api/char-model`, built from the folder names alone,
byte for byte; then, where Node can load Playwright and launch Chromium,
the real page draws it in a `<wowlab-model>` with no CSP violation (its
textures read through `blob:`), and a picture of it is written to the
test's temporary folder, its path printed, for the owner to look at.

A read: the install is only discovered and its character folders looked
at, and wowlab's data folder is only listed and read. Nothing is written
anywhere but the test's own temporary folder. Skipped when
`$WOWLAB_WOW_ROOT` is not set or no model of the install's game version is
there.
"""

from __future__ import annotations

import http.client
import json
import shutil
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pytest
from _live_install import live_root

from wowlab_core import cascfiles, install, ui

_MOST = 3
_ROUTE = "/api/char-model"


def _models(root: Path) -> list[tuple[str, str, str, str, Path]]:
    """(flavor, account, realm, character, path) of each model `char model`
    wrote for this install's game versions, read-only."""
    found: list[tuple[str, str, str, str, Path]] = []
    for flavor in install.discover(root).flavors:
        version = (flavor.version or "").strip()
        if not flavor.product or not version:
            continue
        try:
            home = cascfiles.characters_dir(flavor.product, version)
        except cascfiles.CascOutError:
            continue
        for glb in sorted(home.glob("*/*/*.glb")):
            account, realm = glb.parent.parent.name, glb.parent.name
            if (flavor.path / "WTF" / "Account" / account / realm / glb.stem).is_dir():
                found.append((flavor.folder, account, realm, glb.stem, glb))
    return found[:_MOST]


@pytest.fixture
def served() -> Iterator[Any]:
    server = ui.make_server()
    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(10)


def _query(flavor: str, account: str, realm: str, character: str) -> str:
    return urlencode({"account": account, "realm": realm, "character": character, "flavor": flavor})


_BROWSER_JS = r"""
"use strict";
let playwright;
try {
  playwright = require("playwright");
} catch (error) {
  console.log(JSON.stringify({ skip: "Playwright is not installed for Node" }));
  process.exit(0);
}
(async () => {
  const [url, query, picture] = process.argv.slice(2);
  let browser;
  try {
    browser = await playwright.chromium.launch();
  } catch (error) {
    console.log(JSON.stringify({ skip: "Chromium does not launch" }));
    return;
  }
  const out = { console: [] };
  try {
    const page = await (await browser.newContext({ viewport: { width: 900, height: 900 } })).newPage();
    page.on("console", (m) => { if (m.type() === "error") out.console.push(m.text()); });
    page.on("pageerror", (e) => out.console.push("pageerror: " + String(e)));
    await page.addInitScript(() => {
      window.__violations = [];
      document.addEventListener("securitypolicyviolation", (e) => window.__violations.push(e.violatedDirective + " " + e.blockedURI));
    });
    await page.goto(url);
    await page.waitForFunction(() => typeof customElements.get("wowlab-model") === "function");
    out.shown = await page.evaluate(async (q) => {
      const key = window.localStorage.getItem("wowlab-session");
      const reply = await fetch("/api/char-model?" + q, { cache: "no-store", credentials: "omit", headers: { "X-Wowlab-Session": key } });
      const el = document.createElement("wowlab-model");
      el.id = "live-model";
      el.style.width = "720px";
      el.style.maxWidth = "720px";
      document.body.prepend(el);
      return { status: reply.status, ok: await el.show(await reply.arrayBuffer()) };
    }, query);
    if (out.shown.ok) {
      out.pixels = await page.evaluate(() => {
        const v = document.getElementById("live-model").view;
        v.draw();
        const gl = v.renderer.getContext();
        const px = new Uint8Array(gl.drawingBufferWidth * gl.drawingBufferHeight * 4);
        gl.readPixels(0, 0, gl.drawingBufferWidth, gl.drawingBufferHeight, gl.RGBA, gl.UNSIGNED_BYTE, px);
        let n = 0;
        for (let i = 3; i < px.length; i += 4) if (px[i] > 0) n += 1;
        return n;
      });
      await page.locator("#live-model").screenshot({ path: picture });
    }
    out.violations = await page.evaluate(() => window.__violations);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})().catch((error) => console.log(JSON.stringify({ error: String(error) })));
"""


@pytest.mark.live
def test_live_the_paperdoll_serves_and_draws_the_owners_model(served: Any, tmp_path: Path) -> None:
    root = live_root("paperdoll model")
    models = _models(root)
    if not models:
        pytest.skip(
            "no model of this game version in wowlab's data folder: run `wowlab char model` "
            "or Show in 3D in `wowlab ui` first"
        )
    node = shutil.which("node")
    for flavor, account, realm, character, path in models:
        query = _query(flavor, account, realm, character)
        connection = http.client.HTTPConnection("127.0.0.1", int(served.port), timeout=120)
        try:
            connection.request(
                "GET",
                f"{_ROUTE}?{query}&token={served.token}",
                headers={"Host": f"127.0.0.1:{served.port}"},
            )
            reply = connection.getresponse()
            body = reply.read()
        finally:
            connection.close()
        assert reply.status == 200, body[:200]
        assert reply.headers["Content-Type"] == "model/gltf-binary"
        assert body == path.read_bytes()
        if node is None:
            continue
        script = tmp_path / "m25-43-live.js"
        script.write_text(_BROWSER_JS, encoding="utf-8")
        picture = tmp_path / f"m25-43-{realm}-{character}.png"
        done = subprocess.run(
            [node, str(script), served.url, query, str(picture)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=600,
            check=False,
        )
        out: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
        if "skip" in out:
            continue
        assert "error" not in out, out["error"]
        assert out["shown"] == {"status": 200, "ok": True}, out
        assert out["pixels"] > 0
        assert out["violations"] == [] and out["console"] == [], out
        print(f"\n{realm}/{character}: look at {picture}")
