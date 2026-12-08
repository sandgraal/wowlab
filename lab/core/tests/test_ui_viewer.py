"""The model viewer of `wowlab ui` and the three.js it draws with (M25-16, ADR-0034).

Release r185 (0.185.0) of three.js lives in
`wowlab_core/ui/templates/vendor/three/`: six files copied unchanged from
the npm tarball, the release's LICENSE beside them, and `PROVENANCE.toml`,
the Lab's record of where they came from. The size and SHA-256 of each are
held here, and nothing else may sit in that folder. `scripts/check_vendor.py`
compares the same pins with the tarball; it is run by hand, never here
(ADR-0012).

The server serves the six files at `/vendor/three/<path>` with no key; the
shell's import map names them with their integrity, and the CSP's
`script-src` adds exactly the import map's hash and theirs. In Chromium
(Playwright), a `<wowlab-model>` element given a constructed `.glb`, written
by `wowlab_core.gltf`, imports them only then, draws the model, turns it on
a drag and zooms on the wheel, with no CSP violation. The browser servers
run on the two real captures side by side (`test_ui_account.py`'s `both`);
the HTTP ones on a planted Click tree. Nothing reads or writes a real install.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import posixpath
import re
import shutil
import subprocess
import tarfile
import tomllib
import zipfile
from pathlib import Path
from typing import Any

import _viewer
import pytest
import test_ui_account as hub_tab
import test_ui_server as srv
from _browser import no_browser

from wowlab_core import gltf, lookspage, ui

recorder = srv.recorder
planted = srv.planted
both = hub_tab.both
home = hub_tab.home
server = hub_tab.server
no_env_flavor = hub_tab.no_env_flavor

ROOT = Path(__file__).resolve().parents[3]
TEMPLATES = ROOT / "lab" / "core" / "src" / "wowlab_core" / "ui" / "templates"
VENDOR = TEMPLATES / "vendor" / "three"

VERSION = "0.185.0"
TAG = "r185"
TARBALL = "https://registry.npmjs.org/three/-/three-0.185.0.tgz"
# The pins: path under vendor/three/ -> (bytes, SHA-256), as fetched by hand
# on 2026-12-07.
PINS: dict[str, tuple[int, str]] = {
    "LICENSE": (1081, "8b378ebe60e2fe500158cb0ac71cb5e8b7d92953c2abcc63a0eb90499653b5bc"),
    "three.core.min.js": (
        385390,
        "0e9dd2793e01d0d9eb4f2ab00b4ffcdd4488275ebebee5c31fa8d347bc29f0bf",
    ),
    "three.module.min.js": (
        365552,
        "86bcee248b64f44bcfc23c331ae74619061957d59cab040171dcb6fb5900beb6",
    ),
    "addons/loaders/GLTFLoader.js": (
        114959,
        "97642d720f16cc9a0c9844934198e4d0c023bea8e89576d0f7545d03b2d103d2",
    ),
    "addons/controls/OrbitControls.js": (
        40504,
        "faabb4e8dfd9235ee4a9fd7c9a3d75f90f1689dbd4944bd6fd32117dacec5f93",
    ),
    "addons/utils/BufferGeometryUtils.js": (
        37621,
        "5c552223a9309883743b80538d6e9cdb45e3227f30d3ec56fb2c39b46e78d595",
    ),
    "addons/utils/SkeletonUtils.js": (
        11535,
        "b1632a703206c3d830de9fcbe515696770d04b71a15ee6b50afa6d2c3298c86f",
    ),
}
# Each file's path in the tarball (under `package/`): the release's `build/`
# files sit at the top of vendor/three/, its `examples/jsm/` files under
# `addons/` (the repository ignores every `build/` folder).
SOURCES: dict[str, str] = {
    "LICENSE": "LICENSE",
    "three.core.min.js": "build/three.core.min.js",
    "three.module.min.js": "build/three.module.min.js",
    "addons/loaders/GLTFLoader.js": "examples/jsm/loaders/GLTFLoader.js",
    "addons/controls/OrbitControls.js": "examples/jsm/controls/OrbitControls.js",
    "addons/utils/BufferGeometryUtils.js": "examples/jsm/utils/BufferGeometryUtils.js",
    "addons/utils/SkeletonUtils.js": "examples/jsm/utils/SkeletonUtils.js",
}
# The served files, in the library's order (the module build first).
SERVED = list(_viewer.SERVED)
PREFIX = _viewer.PREFIX
IMPORT_LINE = _viewer.IMPORT_LINE
MODULES_LINE = _viewer.MODULES_BLOCK


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sri(data: bytes) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(data).digest()).decode()


def _script() -> str:
    return (TEMPLATES / "page.js").read_text(encoding="utf-8")


# ─── the vendored files ──────────────────────────────────────────────────────


def test_the_vendor_folder_holds_exactly_the_pinned_files() -> None:
    assert sorted(SERVED) == sorted(name for name in PINS if name != "LICENSE")
    files = sorted(p.relative_to(VENDOR).as_posix() for p in VENDOR.rglob("*") if p.is_file())
    assert files == sorted([*PINS, "PROVENANCE.toml"])
    for name, (size, sha) in PINS.items():
        path = VENDOR / name
        assert path.is_file() and not path.is_symlink(), name
        data = path.read_bytes()
        assert (len(data), _sha(data)) == (size, sha), name
    assert not any(p.is_symlink() for p in VENDOR.rglob("*"))
    assert b"The MIT License" in (VENDOR / "LICENSE").read_bytes()
    assert b"three.js authors" in (VENDOR / "LICENSE").read_bytes()
    # ADR-0034: about 955 KB in all.
    assert sum(size for name, (size, _) in PINS.items() if name != "LICENSE") == 955561


def test_the_provenance_record_holds_the_same_pins() -> None:
    record = tomllib.loads((VENDOR / "PROVENANCE.toml").read_text(encoding="utf-8"))
    release = record["release"]
    assert (release["name"], release["version"], release["tag"]) == ("three", VERSION, TAG)
    assert release["licence"] == "MIT"
    assert release["source"] == TARBALL
    assert release["fetched"] == "2026-12-07"
    assert re.fullmatch(r"sha512-[A-Za-z0-9+/]{86}==", release["integrity"])
    assert re.fullmatch(r"[0-9a-f]{64}", release["tarball_sha256"])
    files = record["files"]
    assert {name: (row["size"], row["sha256"]) for name, row in files.items()} == PINS
    assert {name: row["source"] for name, row in files.items()} == SOURCES


def _check_vendor() -> Any:
    spec = importlib.util.spec_from_file_location(
        "check_vendor", ROOT / "scripts" / "check_vendor.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_hand_run_check_holds_the_same_pins() -> None:
    module = _check_vendor()
    assert {pin.name: (pin.size, pin.sha256) for pin in module.PINS} == PINS
    assert {pin.name: pin.source for pin in module.PINS} == SOURCES
    assert (module.VERSION, module.TAG, module.TARBALL) == (VERSION, TAG, TARBALL)
    record = tomllib.loads((VENDOR / "PROVENANCE.toml").read_text(encoding="utf-8"))
    assert record["release"]["integrity"] == module.INTEGRITY
    assert module.VENDOR == VENDOR


def test_the_hand_run_check_compares_release_pin_and_package_constructed(
    tmp_path: Path,
) -> None:
    """Constructed: a tarball made here from the package's own files passes;
    a changed, missing or extra byte fails. No request is made."""
    module = _check_vendor()
    tarball = tmp_path / "three-constructed.tgz"
    with tarfile.open(tarball, "w:gz") as tar:
        for name in PINS:
            tar.add(VENDOR / name, arcname="package/" + SOURCES[name])
        tar.add(VENDOR / "PROVENANCE.toml", arcname="package/README.md")
    released = module.released_files(tarball.read_bytes())
    assert sorted(released) == sorted(PINS)
    for pin in module.PINS:
        good = (VENDOR / pin.name).read_bytes()
        assert released[pin.name] == good
        assert module.check(pin, good, good) == []
        assert len(module.check(pin, good + b"x", good + b"x")) == 1
        assert len(module.check(pin, good, None)) == 1
        assert len(module.check(pin, None, good)) == 1
        assert len(module.check(pin, good, good[:-1])) == 1
    assert module.integrity_of(b"") == (
        "sha512-z4PhNX7vuL3xVChQ1m2AB9Yg5AULVxXcg/SpIdNs6c5H0NE8XYXysP+DGNKHfuwvY7kxvUdBeoGlODJ6+SfaPg=="
    )


def test_the_library_serves_the_pinned_files_and_names_them_in_the_import_map() -> None:
    assert list(ui._VENDOR_FILES) == SERVED
    assert ui._VENDOR_IMPORTS == {
        "three/core": PREFIX + "three.core.min.js",
        "three": PREFIX + "three.module.min.js",
        "three/addons/": PREFIX + "addons/",
    }
    served = ui._vendor()
    assert list(served) == [PREFIX + name for name in SERVED]
    for name in SERVED:
        assert served[PREFIX + name] == (VENDOR / name).read_bytes(), name


# A static import or re-export from a module, minified or not.
_IMPORTED = re.compile(
    r"""\b(?:import|export)\s*(?:\{[^}]*\}|\*\s*(?:as\s+[\w$]+)?|[\w$]+)\s*from\s*['"]([^'"]+)['"]"""
)


def test_the_vendored_modules_import_only_each_other() -> None:
    """The module build imports its core by relative path; the add-ons
    import `three` and each other by relative path. Every name they import
    resolves, through the import map, to a served file."""
    found: set[str] = set()
    for name in SERVED:
        text = (VENDOR / name).read_text(encoding="utf-8")
        code = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
        code = "\n".join(line for line in code.splitlines() if not line.lstrip().startswith("//"))
        assert re.search(r"""\bimport\s*['"]""", code) is None, name
        for spec in _IMPORTED.findall(code):
            if spec == "three":
                found.add(ui._VENDOR_IMPORTS["three"])
                continue
            assert spec.startswith(("./", "../")), (name, spec)
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name), spec))
            found.add(PREFIX + target)
        assert "import(" not in code, name
    # The page imports the module build, the loader and the controls; the
    # rest are imported by them.
    assert found == {
        PREFIX + "three.module.min.js",
        PREFIX + "three.core.min.js",
        PREFIX + "addons/utils/BufferGeometryUtils.js",
        PREFIX + "addons/utils/SkeletonUtils.js",
    }


# ─── the shell: the import map and the CSP ───────────────────────────────────


def _directives(csp: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for part in csp.split(";"):
        words = part.split()
        if words:
            assert words[0] not in out
            out[words[0]] = words[1:]
    return out


def _hash(text: str) -> str:
    return "'" + _sri(text.encode("utf-8")) + "'"


def test_the_shell_carries_one_import_map_whose_hashes_the_csp_names(planted: Any) -> None:
    reply = srv._send(planted, "GET", "/")
    assert reply.status == 200
    body = reply.body.decode("utf-8")
    maps = re.findall(r'<script type="importmap">(.*?)</script>', body, flags=re.DOTALL)
    assert len(maps) == 1 and body.count("<script") == 2
    # In the head, before the page's own script.
    assert body.index('<script type="importmap">') < body.index("</head>")
    assert json.loads(maps[0]) == {
        "imports": {
            "three/core": PREFIX + "three.core.min.js",
            "three": PREFIX + "three.module.min.js",
            "three/addons/": PREFIX + "addons/",
        },
        "integrity": {PREFIX + name: _sri((VENDOR / name).read_bytes()) for name in SERVED},
    }
    # The other suites' expectation (`_viewer`) is this very text.
    assert maps[0] == _viewer.import_map()
    (script,) = re.findall(r"<script>(.*?)</script>", body, flags=re.DOTALL)
    (csp,) = reply.all("Content-Security-Policy")
    directives = _directives(csp)
    assert directives["script-src"] == [
        _hash(script),
        _hash(lookspage._SCRIPT),
        _hash(maps[0]),
        *("'" + _sri((VENDOR / name).read_bytes()) + "'" for name in SERVED),
    ]
    # Nothing else moved: no 'self', no host, no 'unsafe-*', no 'strict-dynamic'.
    assert directives["default-src"] == ["'none'"]
    # ADR-0034's amendment of 2026-12-07 (M25-43): `blob:` in connect-src
    # and img-src, for the textures inside a `.glb`, and nowhere else.
    assert directives["connect-src"] == ["'self'", "blob:"]
    assert directives["img-src"] == ["'self'", *ui._image_origins().values(), "blob:"]
    assert [name for name, sources in directives.items() if "blob:" in sources] == [
        "connect-src",
        "img-src",
    ]
    assert all(source.startswith("'sha256-") for source in directives["script-src"])
    assert srv._csp_problems(csp) == []


def test_the_page_imports_only_the_six_names_and_only_on_demand() -> None:
    """The one `import(` of the page's script is the viewer's loader, of the
    six names the import map resolves; it runs only from `show`."""
    script = _script()
    assert script.count("import(") == 1 and script.count(IMPORT_LINE) == 1
    assert script.count(MODULES_LINE) == 1
    assert script.count("loadViewerModules()") == 2  # its definition and one call
    show = script[script.index("async show(bytes) {") :]
    assert "= await loadViewerModules());" in show[: show.index("customElements.define")]
    assert "fetch(" not in show[: show.index("customElements.define")]


def _resolve(specifier: str) -> str:
    """A bare name as the shell's import map resolves it."""
    imports = ui._VENDOR_IMPORTS
    if specifier in imports:
        return imports[specifier]
    prefix = "three/addons/"
    assert specifier.startswith(prefix), specifier
    return imports[prefix] + specifier[len(prefix) :]


def test_the_page_imports_every_file_itself_each_after_what_it_imports() -> None:
    """Review of M25-16: WebKit checks the CSP's hashes only for an import the
    page itself makes, and refuses a vendored module that another module is
    first to ask for. So the page imports all six files, one after another,
    and each comes after every file it imports."""
    order = [_resolve(name) for name in _viewer.VIEWER_MODULES]
    assert sorted(order) == sorted(PREFIX + name for name in SERVED)
    for position, path in enumerate(order):
        text = (VENDOR / path.removeprefix(PREFIX)).read_text(encoding="utf-8")
        code = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
        code = "\n".join(line for line in code.splitlines() if not line.lstrip().startswith("//"))
        name = path.removeprefix(PREFIX)
        for spec in _IMPORTED.findall(code):
            if spec == "three":
                needed = ui._VENDOR_IMPORTS["three"]
            else:
                target = posixpath.normpath(posixpath.join(posixpath.dirname(name), spec))
                needed = PREFIX + target
            assert needed in order[:position], (path, needed)
    # And it waits for each before asking for the next.
    script = _script()
    assert script.count(IMPORT_LINE) == 1


# ─── the route ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", SERVED)
@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_each_file_is_served_with_no_key(
    planted: Any, recorder: srv.Recorder, name: str, method: str
) -> None:
    data = (VENDOR / name).read_bytes()
    port = srv._port(planted)
    for origin in (None, f"http://127.0.0.1:{port}"):
        reply = srv._send(planted, method, PREFIX + name, origin=origin)
        assert reply.status == 200, (name, origin)
        assert reply.all("Content-Type") == ["text/javascript; charset=utf-8"]
        assert reply.body == (data if method == "GET" else b"")
        assert len(reply.all("Content-Security-Policy")) == 1
        assert reply.all("X-Content-Type-Options") == ["nosniff"]
        assert reply.all("Cross-Origin-Resource-Policy") == ["same-origin"]
        assert reply.all("Set-Cookie") == []
        assert [k for k, _ in reply.headers if k.lower().startswith("access-control-")] == []
    assert recorder.calls() == []


def test_a_file_with_a_query_or_fragment_is_refused(planted: Any) -> None:
    path = PREFIX + SERVED[0]
    for target in (f"{path}?", f"{path}?x=1", f"{path}#x", srv._target(planted, path)):
        reply = srv._send(planted, "GET", target)
        assert (reply.status, reply.error()) == (400, "bad_request"), target


def test_a_file_still_checks_host_and_origin(planted: Any) -> None:
    path = PREFIX + SERVED[0]
    port = srv._port(planted)
    for host in srv._bad_hosts(port):
        reply = srv._send(planted, "GET", path, host=host)
        assert (reply.status, reply.error()) == (403, "host"), host
    reply = srv._send(planted, "GET", path, origin="http://evil.example")
    assert (reply.status, reply.error()) == (403, "origin")


@pytest.mark.parametrize(
    "path",
    [PREFIX + "LICENSE", PREFIX + "PROVENANCE.toml", PREFIX, "/vendor/", "/vendor/three",
     PREFIX + "addons/", PREFIX + "addons/utils/", PREFIX + "three.module.js",
     PREFIX + "three.cjs", PREFIX + "build/three.core.min.js",
     PREFIX + "examples/jsm/loaders/GLTFLoader.js", PREFIX + "addons/loaders/DRACOLoader.js",
     # Served names, spelt another way (security review of M25-16): each
     # must miss the exact-path table.
     PREFIX + "%74hree.core.min.js", PREFIX + "THREE.core.min.js",
     PREFIX + "addons/../three.core.min.js", PREFIX + "addons%2Futils%2FSkeletonUtils.js",
     PREFIX + "./three.core.min.js", PREFIX + "addons/utils/SkeletonUtils.js/",
     PREFIX + "three.core.min.js/", PREFIX + "three.core.min.js%00",
     "/vendor//three/three.core.min.js", "/VENDOR/three/three.core.min.js",
     "/templates/vendor/three/three.core.min.js"],
)  # fmt: skip
def test_no_other_path_there_is_served(planted: Any, path: str) -> None:
    reply = srv._send(planted, "GET", path)
    assert (reply.status, reply.error()) == (403, "token"), path
    # With the key it is no file either.
    reply = srv._send(planted, "GET", srv._target(planted, path))
    assert reply.status == 404 and reply.error() == "not_found", path


def test_only_reading_a_file_needs_no_key(planted: Any, recorder: srv.Recorder) -> None:
    path = PREFIX + SERVED[0]
    for method in ("POST", "PUT", "DELETE", "OPTIONS"):
        reply = srv._send(planted, method, path, body=b"{}" if method == "POST" else None)
        assert reply.status in (403, 501), method
    reply = srv._send(planted, "POST", srv._target(planted, path), body=b"{}")
    assert (reply.status, reply.error()) == (405, "method_not_allowed")
    assert recorder.calls() == []


# ─── the wheel and the sdist ─────────────────────────────────────────────────


def test_the_wheel_and_sdist_carry_the_vendored_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Built as `test_ui_fonts.py` builds them (the sdist, then the wheel from
    it, with the dev group's pinned hatchling, in this process)."""
    from hatchling import build as backend

    out = tmp_path / "dist"
    out.mkdir()
    monkeypatch.chdir(ROOT / "lab" / "core")
    sdist = out / backend.build_sdist(str(out))
    unpacked = tmp_path / "unpacked"
    with tarfile.open(sdist) as tar:
        tar.extractall(unpacked, filter="data")
    (project,) = unpacked.iterdir()
    monkeypatch.chdir(project)
    wheel = out / backend.build_wheel(str(out))
    expected = {name: (VENDOR / name).read_bytes() for name in [*PINS, "PROVENANCE.toml"]}
    with zipfile.ZipFile(wheel) as whl:
        prefix = "wowlab_core/ui/templates/vendor/three/"
        members = {n[len(prefix) :]: n for n in whl.namelist() if n.startswith(prefix)}
        assert sorted(members) == sorted(expected)
        for name, data in expected.items():
            assert whl.read(members[name]) == data, name


# ─── in a browser: a constructed model, turned and zoomed ────────────────────


def _cuboid_constructed() -> bytes:
    """Constructed: one grey cuboid, 1 wide, 2 tall and 0.5 deep, its centre
    off the origin, with a normal per face, written by `wowlab_core.gltf` as
    the paperdoll's model will be. Not a game file."""
    positions: list[float] = []
    normals: list[float] = []
    indices: list[int] = []
    half = (0.5, 1.0, 0.25)
    offset = (0.3, 1.0, -0.2)
    for axis in range(3):
        for sign in (-1.0, 1.0):
            u, v = [a for a in range(3) if a != axis]
            base = len(positions) // 3
            for du, dv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                corner = [0.0, 0.0, 0.0]
                corner[axis] = sign * half[axis]
                corner[u] = du * half[u]
                corner[v] = dv * half[v]
                positions += [corner[i] + offset[i] for i in range(3)]
                normal = [0.0, 0.0, 0.0]
                normal[axis] = sign
                normals += normal
            # Two triangles a face; the material is double-sided, so the
            # winding does not decide what is drawn.
            indices += (base, base + 1, base + 2, base, base + 2, base + 3)
    mesh = gltf.GltfMesh(
        name="cuboid_constructed",
        positions=gltf.floats(positions),
        normals=gltf.floats(normals),
        uvs=gltf.floats([0.0, 0.0] * (len(positions) // 3)),
        primitives=(gltf.GltfPrimitive(indices=gltf.uints(indices), material=0),),
    )
    scene = gltf.GltfScene(
        nodes=(gltf.GltfNode(name="cuboid", mesh=mesh),),
        materials=(gltf.GltfMaterial(name="grey", image=None, double_sided=True),),
        images=(),
    )
    data, facts = gltf.encode_glb(scene)
    assert (facts.meshes, facts.vertices, facts.triangles) == (1, 24, 12)
    return data


_BROWSER_JS = r"""
"use strict";
let playwright;
try {
  playwright = require("playwright");
} catch (error) {
  console.log(JSON.stringify({ skip: "Playwright is not installed for Node: " + String(error.message).split("\n")[0] }));
  process.exit(0);
}
(async () => {
  const url = process.argv[2];
  const glb = require("fs").readFileSync(process.argv[3]).toString("base64");
  let browser;
  try {
    browser = await playwright.chromium.launch();
  } catch (error) {
    try {
      browser = await playwright.chromium.launch({ channel: "chrome" });
    } catch (again) {
      console.log(JSON.stringify({ skip: "Chromium does not launch: " + String(error.message).split("\n")[0] }));
      return;
    }
  }
  const out = { console: [], csp: [], requests: [], refused: [], failed: [] };
  try {
    const page = await (await browser.newContext({ viewport: { width: 1000, height: 800 } })).newPage();
    page.on("console", (m) => {
      if (/Content Security Policy|three|wowlab-model/i.test(m.text())) out.console.push(m.type() + ": " + m.text());
    });
    page.on("pageerror", (e) => out.console.push("pageerror: " + String(e)));
    page.on("request", (r) => out.requests.push(new URL(r.url()).pathname));
    page.on("requestfailed", (r) => {
      const why = r.failure() ? r.failure().errorText : "";
      if (!why.includes("ERR_ABORTED")) out.failed.push(new URL(r.url()).pathname + " " + why);
    });
    page.on("response", (r) => {
      if (r.status() >= 400) out.refused.push(r.request().method() + " " + new URL(r.url()).pathname + " " + r.status());
    });
    await page.addInitScript(() => {
      window.__violations = [];
      document.addEventListener("securitypolicyviolation", (e) => {
        window.__violations.push(e.violatedDirective + " " + e.blockedURI);
      });
    });
    out.first = (await page.goto(url)).status();
    await page.waitForSelector("#char-cards .char-card", { state: "attached", timeout: 120000 });
    out.defined = await page.evaluate(() => typeof customElements.get("wowlab-model"));
    out.beforeShow = out.requests.filter((p) => p.startsWith("/vendor/"));
    const shown = await page.evaluate(async (b64) => {
      const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)).buffer;
      const el = document.createElement("wowlab-model");
      el.id = "viewer-under-test";
      document.body.prepend(el);
      const ok = await el.show(bytes);
      return { ok, role: el.getAttribute("role"), label: el.getAttribute("aria-label"),
               children: Array.from(el.children).map((c) => c.tagName + "." + c.className) };
    }, glb);
    out.shown = shown;
    const snapshot = () => page.evaluate(() => {
      const el = document.getElementById("viewer-under-test");
      const v = el.view;
      v.draw();
      const gl = v.renderer.getContext();
      const w = gl.drawingBufferWidth, h = gl.drawingBufferHeight;
      const px = new Uint8Array(w * h * 4);
      gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px);
      let drawn = 0, sum = 0;
      for (let i = 0; i < px.length; i += 4) {
        if (px[i + 3] > 0) { drawn += 1; sum = (sum * 31 + px[i] + 7 * px[i + 1] + 13 * px[i + 2] + i) % 1000000007; }
      }
      const c = v.camera.position, t = v.controls.target;
      return { w, h, drawn, sum, camera: [c.x, c.y, c.z], distance: c.distanceTo(t) };
    });
    // A model that was not drawn leaves nothing to turn: report it as it is.
    if (shown.ok) {
      out.before = await snapshot();
      const box = await page.locator("#viewer-under-test canvas").boundingBox();
      out.box = box;
      const cx = box.x + box.width / 2, cy = box.y + box.height / 2;
      await page.mouse.move(cx, cy);
      await page.mouse.down();
      for (let i = 1; i <= 10; i += 1) await page.mouse.move(cx + 12 * i, cy, { steps: 1 });
      await page.mouse.up();
      out.turned = await snapshot();
      await page.mouse.move(cx, cy);
      await page.mouse.wheel(0, -400);
      await page.waitForTimeout(200);
      out.zoomed = await snapshot();
    }
    out.unreadable = await page.evaluate(async () => {
      const el = document.getElementById("viewer-under-test");
      const ok = await el.show(new Uint8Array([1, 2, 3, 4]).buffer);
      return { ok, text: el.textContent, canvases: el.querySelectorAll("canvas").length };
    });
    out.violations = await page.evaluate(() => window.__violations);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})().catch((error) => console.log(JSON.stringify({ error: String(error) })));
"""


def test_in_a_browser_a_constructed_model_is_drawn_turned_and_zoomed(
    both: Path, server: Any, tmp_path: Path
) -> None:
    """In Chromium through Playwright, on the two real captures: the page
    loads no three.js file until a model is shown; a `<wowlab-model>` given
    the constructed cuboid draws it, a drag turns it about its centre at
    the same distance, the wheel brings it closer, and bytes that are not a
    model leave a sentence in its place. Every vendored file is fetched once,
    nothing is refused and no CSP violation is reported. Skipped unless Node
    can load Playwright and launch Chromium."""
    node = shutil.which("node")
    if node is None:
        no_browser("node is not on PATH")
    model = tmp_path / "cuboid_constructed.glb"
    model.write_bytes(_cuboid_constructed())
    script = tmp_path / "m25-16-viewer.js"
    script.write_text(_BROWSER_JS, encoding="utf-8")
    done = subprocess.run(
        [node, str(script), server.url, str(model)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=600,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    out: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    if "skip" in out:
        no_browser(out["skip"])
    assert "error" not in out, out["error"]
    assert out["first"] == 200
    assert out["defined"] == "function"
    # Not at first paint: three.js is asked for only once a model is shown.
    assert out["beforeShow"] == []
    assert out["shown"] == {
        "ok": True,
        "role": "img",
        "label": "3D model: drag to turn it, scroll or pinch to zoom",
        "children": ["CANVAS.model-canvas"],
    }, (out["shown"], out["violations"], out["console"])
    vendor = [path for path in out["requests"] if path.startswith("/vendor/")]
    assert sorted(vendor) == sorted(PREFIX + name for name in SERVED)
    assert out["refused"] == [] and out["failed"] == [], (out["refused"], out["failed"])
    assert out["violations"] == [] and out["console"] == [], (out["violations"], out["console"])
    before, turned, zoomed = out["before"], out["turned"], out["zoomed"]
    # Drawn: the cuboid covers a good part of the square and not all of it.
    assert before["w"] == before["h"] > 0
    assert 0.02 * before["w"] * before["h"] < before["drawn"] < 0.9 * before["w"] * before["h"]
    # Turned: the camera moved round the model at the same distance, and the
    # picture changed.
    assert turned["camera"] != before["camera"]
    assert turned["distance"] == pytest.approx(before["distance"], rel=1e-6)
    assert turned["sum"] != before["sum"]
    # Zoomed: closer, and the model fills more of the picture.
    assert zoomed["distance"] < turned["distance"] * 0.95
    assert zoomed["drawn"] > turned["drawn"]
    assert out["unreadable"] == {
        "ok": False,
        "text": "This model cannot be read.",
        "canvases": 0,
    }
