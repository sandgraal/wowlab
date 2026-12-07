# Probe from review of m25/16-threejs-viewer; reproduces WebKit refusing the vendored three.js modules under the hash-only CSP
"""The branch's browser test runs only in Chromium. ADR-0034 (1) keeps the
CSP hash-only only if a browser honours `script-src` hashes for module
imports named by import-map integrity, and makes the fallback an owner
ruling otherwise. This runs the branch's own browser scenario in
Playwright's WebKit (Safari's engine) and Firefox. In WebKit the three
modules imported by other modules (three.core.min.js,
BufferGeometryUtils.js, SkeletonUtils.js) are refused by `script-src-elem`,
so `show` resolves false and the element reads "The 3D view could not be
loaded." Positive controls: Chromium and Firefox draw the model. An engine
Playwright cannot launch (CI installs only Chromium's shell) is skipped."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_ui_viewer as viewer

both = viewer.both
home = viewer.home
server = viewer.server
no_env_flavor = viewer.no_env_flavor


@pytest.mark.parametrize("engine", ["chromium", "webkit", "firefox"])
def test_m25_16_viewer_draws_in_engine(
    both: Path, server: Any, tmp_path: Path, engine: str
) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("no node")
    js = viewer._BROWSER_JS
    assert js.count("playwright.chromium.launch()") == 1
    js = js.replace("playwright.chromium.launch()", f"playwright.{engine}.launch()")
    model = tmp_path / "cuboid_constructed.glb"
    model.write_bytes(viewer._cuboid_constructed())
    script = tmp_path / "m25-16-probe.js"
    script.write_text(js, encoding="utf-8")
    done = subprocess.run(
        [node, str(script), server.url, str(model)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=600,
        check=False,
    )
    out: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert "error" not in out, out
    assert out["shown"]["ok"] is True, (out["shown"], out.get("violations"), out["console"])
    assert out.get("violations") == [], out
