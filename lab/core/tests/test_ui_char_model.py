"""The 3D character in the paperdoll's centre (M25-43, ADR-0034 and its
amendments of 2026-12-07, ADR-0033).

The server: `GET /api/char-model` needs the session key and answers the
`.glb` `char model` wrote for one character, at the path the server builds
from the query's folder names (`account`, `realm`, `character`, at most one
`flavor`) and the flavor's product and version, opened by
`cascfiles.open_character` and copied, never held whole;
`GET /api/char-model-facts` answers the facts file `char model` writes
beside it, by the same query and checks; anything else is 400 or a 404
that names no path. The CSP gains `blob:` in `connect-src` and `img-src` and nowhere else.

The page: "Show in 3D" under the paperdoll reads the model and gives it to
the `<wowlab-model>` in the centre; with no model it runs `char model` once
and reads again; "Draw again" runs it again; "Show the art" goes back. A
failed run, a missing model or a viewer that cannot draw leaves the banner's
art with the sentence why (the fallback). Driven under Node with the
stand-in DOM and the paperdoll harness (`test_ui_paperdoll.py`), fed what the
real CLI printed through the real server for the captured install
(`fixtures/macos/`), whose `char model` fails as it has no game archives:
that real failure is the fallback's text. In Chromium (Playwright), the
real page draws a constructed, textured model from the real route.

Every model here is constructed (written by `wowlab_core.gltf`, not a game
file: ADR-0033 keeps every asset byte out of the repository). The owner's
look at a real model is `test_ui_char_model_live.py`. Nothing reads or
writes a real install.
"""

# ruff: noqa: F811 - `scene` is an imported fixture, requested by name

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import test_ui_art_page as art_page
import test_ui_character as char_tab
import test_ui_explorer as first_stage
import test_ui_paperdoll as paperdoll
import test_ui_server as srv
import test_ui_viewer as viewer
from _browser import no_browser
from test_ui_account import both, no_env_flavor  # noqa: F401 - the fixtures
from test_ui_art_page import scene  # noqa: F401 - the fixture
from test_ui_character import ACCOUNT, NEWER, NEWER_NS, OLDER, timed  # noqa: F401 - the fixture
from test_ui_explorer import FLAVOR

from wowlab_core import cascfiles, charmodel, cli, gltf, png, ui
from wowlab_core import install as discovery

home = first_stage.home
install = first_stage.install
server = first_stage.server

ROUTE = "/api/char-model"
FACTS_ROUTE = "/api/char-model-facts"
MODEL = ["char", "model"]
_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
_SCRIPT = _TEMPLATES / "page.js"


def _split(character: str) -> tuple[str, str]:
    realm, _, name = character.partition("/")
    return realm, name


def _build(root: Path) -> tuple[str, str]:
    """The captured flavor's product and version, as discovery reads them."""
    [flavor] = [f for f in discovery.discover(root).flavors if f.folder == FLAVOR]
    assert flavor.product and flavor.version
    return flavor.product, flavor.version.strip()


def _model_path(root: Path, character: str, version: str | None = None) -> tuple[Path, Path]:
    product, found = _build(root)
    realm, name = _split(character)
    version = version or found
    target = cascfiles.character_path(product, version, ACCOUNT, realm, name)
    return target, cascfiles.build_dir(product, version)


def _textured_cuboid_constructed() -> bytes:
    """Constructed: the viewer test's cuboid with a red 4 x 4 texture in the
    binary chunk, which the loader reads through a `blob:` address. Not a
    game file."""
    plain = viewer._cuboid_constructed()
    assert plain[:4] == b"glTF"
    positions: list[float] = []
    normals: list[float] = []
    uvs: list[float] = []
    indices: list[int] = []
    half = (0.5, 1.0, 0.25)
    for axis in range(3):
        for sign in (-1.0, 1.0):
            u, v = [a for a in range(3) if a != axis]
            base = len(positions) // 3
            for du, dv in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                corner = [0.0, 0.0, 0.0]
                corner[axis] = sign * half[axis]
                corner[u] = du * half[u]
                corner[v] = dv * half[v]
                positions += corner
                normal = [0.0, 0.0, 0.0]
                normal[axis] = sign
                normals += normal
                uvs += [(du + 1) / 2, (dv + 1) / 2]
            indices += (base, base + 1, base + 2, base, base + 2, base + 3)
    mesh = gltf.GltfMesh(
        name="cuboid_constructed",
        positions=gltf.floats(positions),
        normals=gltf.floats(normals),
        uvs=gltf.floats(uvs),
        primitives=(gltf.GltfPrimitive(indices=gltf.uints(indices), material=0),),
    )
    red = png.encode(4, 4, bytes([220, 20, 20, 255]) * 16)
    scene_ = gltf.GltfScene(
        nodes=(gltf.GltfNode(name="cuboid", mesh=mesh),),
        materials=(gltf.GltfMaterial(name="red", image=0, double_sided=True),),
        images=(gltf.GltfImage(name="red_constructed", png=red),),
    )
    data, facts = gltf.encode_glb(scene_)
    assert facts.images == 1
    return data


def _plant(root: Path, character: str, data: bytes, version: str | None = None) -> Path:
    target, _ = _model_path(root, character, version)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def _query(character: str, **extra: str) -> str:
    realm, name = _split(character)
    fields = {"account": ACCOUNT, "realm": realm, "character": name, "flavor": FLAVOR}
    fields.update(extra)
    from urllib.parse import urlencode

    return urlencode({k: v for k, v in fields.items() if v is not None})


def _get(
    server_: Any, query: str, method: str = "GET", token: bool = True, route: str = ROUTE
) -> Any:
    port = int(server_.port)
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        target = route + "?" + query
        if token:
            target += ("&" if query else "") + f"token={server_.token}"
        connection.request(method, target, headers={"Host": f"127.0.0.1:{port}"})
        response = connection.getresponse()
        return first_stage._Reply(response.status, response.headers, response.read())
    finally:
        connection.close()


def _snapshot(root: Path) -> dict[str, tuple[int, int]]:
    out: dict[str, tuple[int, int]] = {}
    for folder, _, files in os.walk(root):
        for name in files:
            st = os.lstat(Path(folder) / name)
            out[str(Path(folder) / name)] = (st.st_size, st.st_mtime_ns)
    return out


# ─── the server ──────────────────────────────────────────────────────────────


def test_the_route_serves_the_planted_model_constructed(server: Any, install: Path) -> None:
    """A constructed model at the path `char model` writes is served whole,
    as `model/gltf-binary`, with the headers every response carries; HEAD
    gives the headers alone. The install is not touched."""
    data = _textured_cuboid_constructed()
    _plant(install, NEWER, data)
    before = _snapshot(install)
    reply = _get(server, _query(NEWER))
    assert reply.status == 200, reply.body[:200]
    assert reply.body == data
    assert reply.headers["Content-Type"] == "model/gltf-binary"
    assert reply.headers["Content-Length"] == str(len(data))
    assert reply.headers["Content-Security-Policy"] == ui._shell()[1]
    assert reply.headers["Cache-Control"] == "no-store"
    assert reply.headers["X-Content-Type-Options"] == "nosniff"
    assert reply.headers["Cross-Origin-Resource-Policy"] == "same-origin"
    head = _get(server, _query(NEWER), method="HEAD")
    assert head.status == 200 and head.body == b""
    assert head.headers["Content-Type"] == "model/gltf-binary"
    assert head.headers["Content-Length"] == str(len(data))
    # With one flavor folder, the flavor may be left out.
    assert _get(server, _query(NEWER, flavor=None)).body == data  # type: ignore[arg-type]
    assert _snapshot(install) == before


def test_the_route_needs_the_session_key(server: Any, install: Path) -> None:
    _plant(install, NEWER, _textured_cuboid_constructed())
    reply = _get(server, _query(NEWER), token=False)
    assert (reply.status, reply.json()) == (403, {"error": "token"})
    wrong = _get(server, _query(NEWER) + "&token=wrong", token=False)
    assert (wrong.status, wrong.json()) == (403, {"error": "token"})


def test_no_model_is_a_404_that_names_no_path(server: Any, install: Path) -> None:
    """No model yet: the page's cue to offer or run `char model`."""
    reply = _get(server, _query(NEWER))
    assert (reply.status, reply.json()) == (404, {"error": "not_found"})
    target, _ = _model_path(install, NEWER)
    assert str(target) not in reply.body.decode() and "casc" not in reply.body.decode()


@pytest.mark.parametrize(
    "query",
    [
        "",  # nothing named
        "account=a&realm=r",  # no character
        "account=a&realm=r&character=",  # an empty one
        "account=a&realm=r&character=c&character=d",  # twice
        "account=a&realm=r&character=c&path=%2Fetc%2Fpasswd",  # another field
        "account=a&realm=r&character=c&flavor=_retail_",  # no such flavor folder
        "account=a&realm=r&character=c&flavor=x&flavor=y",
    ],
)
def test_a_query_that_is_not_exactly_the_fields_is_refused(
    server: Any, install: Path, query: str
) -> None:
    reply = _get(server, query)
    assert (reply.status, reply.json()) == (400, {"error": "bad_request"})


def test_a_fragment_is_refused(server: Any, install: Path) -> None:
    _plant(install, NEWER, _textured_cuboid_constructed())
    reply = _get(server, _query(NEWER) + f"&token={server.token}#frag", token=False)
    assert (reply.status, reply.json()) == (400, {"error": "bad_request"})


@pytest.mark.parametrize(
    ("account", "realm", "character"),
    [
        (ACCOUNT, "..", "x"),
        (ACCOUNT, "1", ".."),
        ("..", "..", "etc"),
        (ACCOUNT, "1/..", "Labchard-Labrealmg"),
        (ACCOUNT, "1", "Labchard-Labrealmg.glb"),
        (ACCOUNT, "1", "Labchard-Labrealmg\\..\\x"),
        (ACCOUNT, "1", "con"),
    ],
)
def test_names_that_are_not_safe_folder_names_find_nothing_constructed(
    server: Any, install: Path, account: str, realm: str, character: str
) -> None:
    """Constructed hostile names: none is joined into a path; each is 404."""
    _plant(install, NEWER, _textured_cuboid_constructed())
    from urllib.parse import urlencode

    query = urlencode({"account": account, "realm": realm, "character": character})
    reply = _get(server, query)
    assert (reply.status, reply.json()) == (404, {"error": "not_found"})


def test_a_model_for_a_folder_the_install_does_not_have_is_not_served_constructed(
    server: Any, install: Path
) -> None:
    """Constructed: a model under `characters/` for a character folder that
    is not in the install is never served."""
    _plant(install, "1/Nobodyhere-Labrealmg", _textured_cuboid_constructed())
    reply = _get(server, _query("1/Nobodyhere-Labrealmg"))
    assert (reply.status, reply.json()) == (404, {"error": "not_found"})


def test_a_model_of_another_build_is_not_served_constructed(server: Any, install: Path) -> None:
    """L5: the build folder is the flavor's own version; a model drawn for
    another build is not this one's."""
    _plant(install, NEWER, _textured_cuboid_constructed(), version="1.0.0.1")
    reply = _get(server, _query(NEWER))
    assert (reply.status, reply.json()) == (404, {"error": "not_found"})


def _hostile_file(kind: str, target: Path, tmp_path: Path) -> None:
    data = _textured_cuboid_constructed()
    target.parent.mkdir(parents=True, exist_ok=True)
    if kind == "link":
        outside = tmp_path / "outside_constructed.glb"
        outside.write_bytes(data)
        try:
            target.symlink_to(outside)
        except OSError as error:
            pytest.skip(f"cannot make a symlink here: {error}")
    elif kind == "hard_link":
        target.write_bytes(data)
        try:
            os.link(target, tmp_path / "second_name_constructed.glb")
        except OSError as error:
            pytest.skip(f"cannot make a hard link here: {error}")
    elif kind == "folder":
        target.mkdir()
    elif kind == "not_glb":
        target.write_bytes(b"PK\x03\x04" + data[4:])
    elif kind == "short":
        target.write_bytes(data[:-4])
    elif kind == "version_1":
        target.write_bytes(data[:4] + (1).to_bytes(4, "little") + data[8:])
    elif kind == "tiny":
        target.write_bytes(b"glTF")
    else:
        raise AssertionError(kind)


@pytest.mark.parametrize(
    "kind", ["link", "hard_link", "folder", "not_glb", "short", "version_1", "tiny"]
)
def test_a_file_that_is_not_a_model_to_serve_is_a_404_constructed(
    server: Any, install: Path, tmp_path: Path, kind: str
) -> None:
    """Constructed: a link, a file with another hard link, a folder, bytes
    that are not a glTF 2.0 binary or whose header length is not its size."""
    target, _ = _model_path(install, NEWER)
    _hostile_file(kind, target, tmp_path)
    reply = _get(server, _query(NEWER))
    assert (reply.status, reply.json()) == (404, {"error": "not_found"})


def test_a_model_over_the_cap_is_a_404_constructed(
    server: Any, install: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _textured_cuboid_constructed()
    _plant(install, NEWER, data)
    monkeypatch.setattr(ui, "MAX_CHAR_MODEL_BYTES", len(data) - 1)
    assert _get(server, _query(NEWER)).status == 404
    monkeypatch.setattr(ui, "MAX_CHAR_MODEL_BYTES", len(data))
    assert _get(server, _query(NEWER)).status == 200


def test_the_route_answers_only_get_and_head(server: Any) -> None:
    for route in (ROUTE, FACTS_ROUTE):
        reply = first_stage._send(server, "POST", route, b"{}")
        assert (reply.status, reply.json()) == (405, {"error": "method_not_allowed"})


def test_open_character_opens_only_what_check_character_allows_constructed(
    home: Path, tmp_path: Path
) -> None:
    """`cascfiles.open_character` on its own: a good file opened at its
    start with its size; None for a missing one, one over the limit, and a
    target outside `characters/`."""
    data = _textured_cuboid_constructed()
    target = cascfiles.character_path("wow_constructed", "1.2.3.4", "A", "R", "C")
    folder = cascfiles.build_dir("wow_constructed", "1.2.3.4")
    assert cascfiles.open_character(target, folder, 1 << 20) is None
    target.parent.mkdir(parents=True)
    target.write_bytes(data)
    opened = cascfiles.open_character(target, folder, 1 << 20)
    assert opened is not None
    with opened[0] as handle:
        assert opened[1] == len(data) and handle.read() == data
    assert cascfiles.open_character(target, folder, len(data) - 1) is None
    outside = folder / "elsewhere.glb"
    outside.write_bytes(data)
    assert cascfiles.open_character(outside, folder, 1 << 20) is None
    facts = cascfiles.facts_path(target)
    assert facts == target.with_name("C.json")
    assert cascfiles.read_character_facts(facts, folder, 1 << 10) is None
    facts.write_bytes(b'{"constructed": true}')
    assert cascfiles.read_character_facts(facts, folder, 1 << 10) == b'{"constructed": true}'
    assert cascfiles.read_character_facts(facts, folder, 4) is None


def test_the_facts_route_serves_the_facts_beside_the_model_constructed(
    server: Any, install: Path
) -> None:
    """The facts file beside the model, by the same query: one JSON object,
    as `application/json`; missing, not an object, or over its cap, 404."""
    target = _plant(install, NEWER, _textured_cuboid_constructed())
    facts = cascfiles.facts_path(target)
    assert _get(server, _query(NEWER), route=FACTS_ROUTE).status == 404
    body = json.dumps(_facts()).encode()
    facts.write_bytes(body)
    reply = _get(server, _query(NEWER), route=FACTS_ROUTE)
    assert reply.status == 200 and reply.body == body
    assert reply.headers["Content-Type"] == "application/json"
    assert reply.headers["Content-Security-Policy"] == ui._shell()[1]
    # Constructed: a list, not JSON, over the cap, and nested past the
    # parser's recursion limit (a RecursionError, never a traceback).
    deep = b'{"a":' + b"[" * 30000 + b"]" * 30000 + b"}"
    assert len(deep) < 64 * 1024
    for bad in (b"[1, 2]", b"not json", b"{" + b" " * (64 * 1024) + b"}", deep):
        facts.write_bytes(bad)
        reply = _get(server, _query(NEWER), route=FACTS_ROUTE)
        assert (reply.status, reply.json()) == (404, {"error": "not_found"}), bad[:20]
    # The same query rules and the same key.
    assert _get(server, _query(NEWER) + "&path=x", route=FACTS_ROUTE).status == 400
    assert _get(server, _query(NEWER), route=FACTS_ROUTE, token=False).status == 403
    from urllib.parse import urlencode

    dots = urlencode({"account": ACCOUNT, "realm": "1", "character": ".."})
    no_dots = _get(server, dots, route=FACTS_ROUTE)
    assert no_dots.status == 404


def test_a_large_model_is_streamed_whole_constructed(
    server: Any, install: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Constructed: a model of several copy chunks arrives byte for byte;
    the reader opens it and reads only its header before the copy."""
    base = _textured_cuboid_constructed()
    pad = 3 * 1024 * 1024 + 5
    data = base[:8] + (len(base) + pad).to_bytes(4, "little") + base[12:] + b"\0" * pad
    _plant(install, NEWER, data)
    reply = _get(server, _query(NEWER))
    assert reply.status == 200 and reply.body == data
    assert reply.headers["Content-Length"] == str(len(data))


def test_the_real_char_model_fails_on_the_capture_and_the_route_stays_404(
    server: Any, timed: Path
) -> None:
    """The fallback's cause, for real: the captured install has no game
    archives, so `char model` exits 1 with its reason and writes nothing,
    and the route still has no model."""
    reply = first_stage._run(server, MODEL, art_page._one(NEWER)).json()
    assert reply["exit_code"] == 1
    assert reply["stderr"].strip()
    assert _get(server, _query(NEWER)).status == 404


def test_the_ui_refuses_char_models_out(server: Any) -> None:
    """From the UI the model goes only to its default place (§17.1)."""
    reply = first_stage._run(server, MODEL, dict(art_page._one(NEWER), out="x.glb"))
    assert (reply.status, reply.json()) == (403, {"error": "excluded"})


# ─── the CSP ─────────────────────────────────────────────────────────────────


def test_blob_is_in_connect_src_and_img_src_only(server: Any) -> None:
    csp = first_stage._page(server).headers["Content-Security-Policy"]
    directives = {d.split()[0]: d.split()[1:] for d in csp.split("; ")}
    assert directives["connect-src"] == ["'self'", "blob:"]
    assert directives["img-src"][-1] == "blob:"
    assert [n for n, s in directives.items() if "blob:" in s] == ["connect-src", "img-src"]
    assert csp.count("blob:") == 2
    assert srv._csp_problems(csp) == []


# ─── the page, under Node ────────────────────────────────────────────────────

_VIEW = r"""
// The paperdoll's model (M25-43): GET /api/char-model answers from the
// scenario's `char_model` statuses in turn (404 once they run out), GET
// /api/char-model-facts with the scenario's `char_facts` (404 without); a
// `char model` run stops at its time limit when the scenario says so; a
// `<wowlab-model>` is a stand-in whose `show` records what it was given and
// draws unless the scenario says it cannot.
const modelReplies = (scenario.char_model || []).slice();
const modelShows = [];
const modelFetch = ctx.fetch;
ctx.fetch = async (url, opts) => {
  const text = String(url);
  const headers = opts && opts.headers ? Object.assign({}, opts.headers) : {};
  const seen = () => requests.push({ url: text, body: null, key: headers["X-Wowlab-Session"] === undefined ? null : "sent",
    credentials: opts ? opts.credentials : null });
  if (text.startsWith("/api/char-model-facts?")) {
    seen();
    const facts = scenario.char_facts;
    const found = facts !== undefined && facts !== null;
    return { ok: found, status: found ? 200 : 404, json: async () => (found ? facts : { error: "not_found" }) };
  }
  if (text.startsWith("/api/char-model?")) {
    seen();
    const status = modelReplies.length ? modelReplies.shift() : 404;
    return { ok: status === 200, status: status, json: async () => ({ error: "not_found" }),
      arrayBuffer: async () => "constructed glb bytes " + modelShows.length };
  }
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  if (scenario.model_timed_out && text.startsWith("/api/run") && body && body.command.join(" ") === "char model") {
    requests.push({ url: text, body: body });
    return { ok: true, status: 200, json: async () => ({ exit_code: -9, timed_out: true, truncated: false, stdout: "", stderr: "" }) };
  }
  return modelFetch(url, opts);
};
const modelCreate = documentStub.createElement;
documentStub.createElement = (t) => {
  const el = modelCreate(t);
  if (String(t).toLowerCase() === "wowlab-model" && scenario.viewer !== false) {
    el.show = async (bytes) => {
      modelShows.push(String(bytes));
      if (scenario.model_draws === false) { el.textContent = "This browser cannot draw 3D here."; return false; }
      return true;
    };
    el.clear = () => { modelShows.push("clear"); };
  }
  return el;
};
function model3dView() {
  const box = ids["char-gear"];
  const first = (c) => box.all().find((x) => has(x, c)) || null;
  const centre = first("doll-centre");
  const model = first("doll-model");
  const figure = first("doll-figure");
  const button = (c) => { const b = first(c); return b ? { text: b.textContent, hidden: b.hidden, disabled: b.disabled } : null; };
  const note = first("doll-3d-note");
  const caveat = first("doll-3d-caveat");
  const notes = first("doll-3d-notes");
  return {
    centre: centre ? centre.className : null,
    inCentre: centre ? centre.children.map((c) => c.tagName + "." + c.className) : null,
    modelHidden: model ? model.hidden : null,
    figureIn: Boolean(centre && figure && figure.parentElement === centre),
    bar: Boolean(first("doll-3d")),
    barAfterDoll: (() => { const bar = first("doll-3d"); const doll = first("doll"); return Boolean(bar && doll && box.children.indexOf(bar) > box.children.indexOf(doll)); })(),
    show: button("doll-3d-show"), again: button("doll-3d-again"), art: button("doll-3d-art"),
    note: note ? { text: note.textContent, role: note.getAttribute("role") } : null,
    caveat: caveat ? { text: caveat.textContent, hidden: caveat.hidden } : null,
    notes: notes ? { hidden: notes.hidden, lines: notes.children.map((c) => c.tagName + ": " + c.textContent) } : null,
    shows: modelShows.slice(),
  };
}
"""

_STEPS = r"""
      } else if (step.model3d !== undefined) {
        const before = requests.length;
        if (step.model3d) {
          const b = ids["char-gear"].all().find((x) => has(x, step.model3d));
          if (!b) { out.steps.push({ missing: step.model3d }); continue; }
          b.fire("click"); await tick();
        }
        out.steps.push({ model3d: model3dView(), newRequests: requests.slice(before) });
"""


def _harness() -> str:
    text = paperdoll._harness()
    anchor, view_anchor = art_page.hub_tab._ANCHOR, art_page.hub_tab._VIEW_ANCHOR
    assert text.count(anchor) == 1 and text.count(view_anchor) == 1
    text = text.replace(view_anchor, _VIEW + view_anchor, 1)
    return text.replace(anchor, _STEPS.lstrip("\n") + anchor, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = char_tab._harness
    char_tab._harness = _harness
    try:
        out: dict[str, Any] = char_tab._drive(folder, scenario)
    finally:
        char_tab._harness = original
    assert out.get("error") is None, out.get("error")
    assert out["traps"] == []
    return out


def _views(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in out["steps"] if "model3d" in s]


def _get_url(character: str, route: str = ROUTE) -> str:
    realm, name = _split(character)
    from urllib.parse import urlencode

    return (
        route
        + "?"
        + urlencode({"account": ACCOUNT, "realm": realm, "character": name, "flavor": FLAVOR})
    )


def _facts_url(character: str) -> str:
    return _get_url(character, FACTS_ROUTE)


def _model_run_ok(scenario: dict[str, Any], character: str) -> None:
    """Constructed: a `char model` run that wrote the model (exit 0, its
    report cut to one field; the page reads only the exit)."""
    scenario["runs"].append(
        {
            "command": MODEL,
            "params": art_page._one(character),
            "stdout": json.dumps({"outcome": "written"}),
            "exit_code": 0,
            "stderr": "",
        }
    )


def _model_run_real(scenario: dict[str, Any], server_: Any, character: str) -> dict[str, Any]:
    """The real `char model` run on the capture, through the real server."""
    run = art_page.hub_tab._run_of(server_, MODEL, art_page._one(character))
    assert run["exit_code"] == 1 and run["stderr"].strip()
    scenario["runs"].append(run)
    return run


def _facts(**changes: Any) -> dict[str, Any]:
    """Constructed facts, as `char model` writes them (its own model and
    sentences), for the record saved at NEWER_NS."""
    facts = cli.CharModelFacts(
        version="1.60.1.70959",
        character=NEWER,
        gear_saved_ns=NEWER_NS,
        gear_drawn=True,
        gear_why=None,
        stand_in=None,
        rest_pose=charmodel.REST_POSE,
        likeness=charmodel.LIKENESS,
        sheathed=cli._SHEATHED,
    ).model_dump(mode="json")
    facts.update(changes)
    return facts


def _local(ns: int) -> str:
    """`localTime` of page.js: the browser's local time, as the CLI writes it."""
    return datetime.fromtimestamp(ns / 1e9, tz=UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S")


SHOWN = (
    "Drag to turn it, scroll or pinch to zoom. Draw again after you change gear or look and "
    "then log out or /reload."
)
NONE = (
    "No 3D model of this character for this game version yet: Show in 3D draws one from the "
    "game's files on this computer."
)
TIMED_OUT = (
    "The page's two-minute limit ended the run before the model was drawn. The game tables "
    "already downloaded are kept: Show in 3D again continues, or run wowlab char model --character "
    f"{NEWER} --flavor {FLAVOR} --account {ACCOUNT} in a terminal, which has no limit."
)
NO_FACTS = "Drawn from the last logout or /reload; not an exact picture of the character in game."
NO_SESSION = ui._NO_SESSION.strip()
OFF_BUTTONS = {
    "show": {"text": "Show in 3D", "hidden": False, "disabled": False},
    "again": {"text": "Draw again", "hidden": True, "disabled": False},
    "art": {"text": "Show the art", "hidden": True, "disabled": False},
}
SHOWN_BUTTONS = {
    "show": {"text": "Show in 3D", "hidden": True, "disabled": False},
    "again": {"text": "Draw again", "hidden": False, "disabled": False},
    "art": {"text": "Show the art", "hidden": False, "disabled": False},
}
HIDDEN_FACTS = {"caveat": {"text": "", "hidden": True}, "notes": {"hidden": True, "lines": []}}


def _buttons(view: dict[str, Any]) -> dict[str, Any]:
    return {k: view[k] for k in ("show", "again", "art")}


def _said(view: dict[str, Any]) -> dict[str, Any]:
    return {k: view[k] for k in ("caveat", "notes")}


def test_the_centre_holds_the_art_and_the_model_and_nothing_runs_first(
    scene: Any, tmp_path: Path
) -> None:
    """Before a click: the art in the centre, the model hidden beside it,
    the bar under the paperdoll with Show in 3D alone, and no model read or
    run (the library is not loaded either: nothing was shown)."""
    scenario = scene([{"char_tab": True}, {"model3d": None}])
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    shown = view["model3d"]
    assert shown["centre"] == "doll-centre"
    assert shown["inCentre"] == ["span.art-hero doll-figure", "wowlab-model.doll-model"]
    assert shown["figureIn"] is True and shown["modelHidden"] is True
    assert shown["bar"] is True and shown["barAfterDoll"] is True
    assert _buttons(shown) == OFF_BUTTONS
    assert shown["note"] == {"text": "", "role": None}
    assert _said(shown) == HIDDEN_FACTS
    assert shown["shows"] == []
    assert not [r for r in out["requests"] if r["url"].startswith(ROUTE)]
    assert not [r for r in out["requests"] if r["body"] and r["body"].get("command") == MODEL]


def test_a_saved_model_is_shown_with_its_gear_date_and_notes_constructed(
    scene: Any, tmp_path: Path
) -> None:
    """Show in 3D with a model there: one GET for the picked character's
    folder names, with the session key and no credentials, its bytes given
    to the model; then its facts. The art steps aside; the one caveat is
    the date the gear is as of, and likeness, pose and sheathed items are
    behind Notes."""
    scenario = scene([{"char_tab": True}, {"model3d": "doll-3d-show"}])
    scenario["char_model"] = [200]
    scenario["char_facts"] = _facts()
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    shown = view["model3d"]
    asked = {"body": None, "key": "sent", "credentials": "omit"}
    assert view["newRequests"] == [
        {"url": _get_url(NEWER), **asked},
        {"url": _facts_url(NEWER), **asked},
    ]
    assert shown["shows"] == ["constructed glb bytes 0"]
    assert shown["centre"] == "doll-centre doll-3d-on" and shown["modelHidden"] is False
    assert _buttons(shown) == SHOWN_BUTTONS
    assert shown["note"] == {"text": SHOWN, "role": "status"}
    assert _said(shown) == {
        "caveat": {
            "text": f"Gear as of the last logout or /reload ({_local(NEWER_NS)}).",
            "hidden": False,
        },
        "notes": {
            "hidden": False,
            "lines": [
                "summary: Notes",
                f"p: {charmodel.LIKENESS}",
                f"p: {charmodel.REST_POSE}",
                f"p: {cli._SHEATHED}",
            ],
        },
    }


@pytest.mark.parametrize(
    ("changes", "caveat"),
    [
        ({"stand_in": "constructed stand-in sentence"}, "constructed stand-in sentence"),
        (
            {"gear_drawn": False, "gear_why": "constructed reason"},
            "No gear drawn: constructed reason.",
        ),
    ],
)
def test_the_caveat_is_the_stand_in_or_why_no_gear_constructed(
    scene: Any, tmp_path: Path, changes: dict[str, Any], caveat: str
) -> None:
    scenario = scene([{"char_tab": True}, {"model3d": "doll-3d-show"}])
    scenario["char_model"] = [200]
    scenario["char_facts"] = _facts(sheathed=None, **changes)
    [view] = _views(_drive(tmp_path / "node", scenario))
    assert view["model3d"]["caveat"] == {"text": caveat, "hidden": False}
    assert view["model3d"]["notes"]["lines"] == [
        "summary: Notes",
        f"p: {charmodel.LIKENESS}",
        f"p: {charmodel.REST_POSE}",
    ]


def test_a_model_without_facts_says_the_fixed_caveat_constructed(
    scene: Any, tmp_path: Path
) -> None:
    """A model with no facts file beside it (one drawn before facts were
    written): the fixed caveat, no notes."""
    scenario = scene([{"char_tab": True}, {"model3d": "doll-3d-show"}])
    scenario["char_model"] = [200]
    [view] = _views(_drive(tmp_path / "node", scenario))
    assert [r["url"] for r in view["newRequests"]] == [_get_url(NEWER), _facts_url(NEWER)]
    assert _said(view["model3d"]) == {
        "caveat": {"text": NO_FACTS, "hidden": False},
        "notes": {"hidden": True, "lines": []},
    }


def test_no_model_yet_runs_char_model_once_then_shows_it_constructed(
    scene: Any, tmp_path: Path
) -> None:
    """Show in 3D with no model: GET (404), one `char model` run for the
    character, GET again, shown, its facts read."""
    scenario = scene([{"char_tab": True}, {"model3d": "doll-3d-show"}])
    scenario["char_model"] = [404, 200]
    scenario["char_facts"] = _facts()
    _model_run_ok(scenario, NEWER)
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    asked = view["newRequests"]
    assert [r["url"] for r in asked] == [
        _get_url(NEWER),
        "/api/run",
        _get_url(NEWER),
        _facts_url(NEWER),
    ]
    assert asked[1]["body"] == {"command": MODEL, "params": art_page._one(NEWER)}
    assert view["model3d"]["shows"] == ["constructed glb bytes 0"]
    assert _buttons(view["model3d"]) == SHOWN_BUTTONS


def test_a_failed_run_leaves_the_art_with_its_reason(
    scene: Any, server: Any, tmp_path: Path
) -> None:
    """The fallback, with the real CLI's failure on the capture: the art
    stays, the model is not shown, the reason is an alert, and Show in 3D
    is offered again."""
    scenario = scene([{"char_tab": True}, {"model3d": "doll-3d-show"}])
    scenario["char_model"] = [404]
    run = _model_run_real(scenario, server, NEWER)
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    shown = view["model3d"]
    assert [r["url"] for r in view["newRequests"]] == [_get_url(NEWER), "/api/run"]
    assert shown["shows"] == []
    assert shown["centre"] == "doll-centre" and shown["modelHidden"] is True
    assert shown["figureIn"] is True
    assert _buttons(shown) == OFF_BUTTONS
    assert shown["note"] == {"text": run["stderr"].strip(), "role": "alert"}
    assert _said(shown) == HIDDEN_FACTS


def test_a_run_stopped_at_the_time_limit_says_so_constructed(scene: Any, tmp_path: Path) -> None:
    """Constructed: the run stops at the page's limit (a first run that
    downloads every game table can). The art stays; the sentence says the
    tables are kept and how to go on."""
    scenario = scene([{"char_tab": True}, {"model3d": "doll-3d-show"}])
    scenario["char_model"] = [404]
    scenario["model_timed_out"] = True
    [view] = _views(_drive(tmp_path / "node", scenario))
    assert [r["url"] for r in view["newRequests"]] == [_get_url(NEWER), "/api/run"]
    assert view["model3d"]["note"] == {"text": TIMED_OUT, "role": "alert"}
    assert _buttons(view["model3d"]) == OFF_BUTTONS
    assert view["model3d"]["modelHidden"] is True


def _page_function(script: str, name: str) -> str:
    start = script.index("  function " + name + "(")
    return script[start : script.index("\n  }\n", start) + 4]


@pytest.mark.parametrize(
    ("params", "line"),
    [
        (
            {
                "character": "Kel'Thuzad Area 52/Labchard",
                "account": "90000001#6",
                "flavor": "_retail_",
            },
            "wowlab char model --character 'Kel'\\''Thuzad Area 52/Labchard' --flavor _retail_ "
            "--account 90000001#6",
        ),
        (
            {"character": "1/Labchard-Labrealmg", "account": "A B"},
            "wowlab char model --character 1/Labchard-Labrealmg --account 'A B'",
        ),
    ],
)
def test_the_time_limit_command_quotes_each_value_for_a_shell_constructed(
    tmp_path: Path, params: dict[str, str], line: str
) -> None:
    """Constructed folder names: a realm with a space and an apostrophe,
    an account with a space. The command the time-limit sentence names
    quotes each value as the Addons plans do (`addonsQuote`), so it pastes
    into a shell as one word; the page's own functions, run under Node."""
    script = _SCRIPT.read_text(encoding="utf-8")
    source = "\n".join(
        [
            "const UNSAFE = /[\\p{Cc}\\p{Cf}\\p{Zl}\\p{Zp}]/gu;",
            _page_function(script, "visible"),
            _page_function(script, "addonsQuote"),
            _page_function(script, "dollTimedOut"),
            "process.stdout.write(dollTimedOut(JSON.parse(process.argv[2])));",
        ]
    )
    probe = tmp_path / "m25-43-quote.js"
    probe.write_text(source, encoding="utf-8")
    done = subprocess.run(
        [first_stage._node(), str(probe), json.dumps(params)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=True,
    )
    assert done.stdout == (
        "The page's two-minute limit ended the run before the model was drawn. The game "
        "tables already downloaded are kept: Show in 3D again continues, or run "
        + line
        + " in a terminal, which has no limit."
    )


def test_a_viewer_that_cannot_draw_leaves_the_art_constructed(scene: Any, tmp_path: Path) -> None:
    """The fallback when the browser cannot draw: the element's sentence,
    the art."""
    scenario = scene([{"char_tab": True}, {"model3d": "doll-3d-show"}])
    scenario["char_model"] = [200]
    scenario["model_draws"] = False
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    shown = view["model3d"]
    assert shown["shows"] == ["constructed glb bytes 0"]
    assert shown["centre"] == "doll-centre" and shown["modelHidden"] is True
    assert _buttons(shown) == OFF_BUTTONS
    assert shown["note"] == {"text": "This browser cannot draw 3D here.", "role": "alert"}
    assert _said(shown) == HIDDEN_FACTS


@pytest.mark.parametrize(
    ("status", "words"),
    [(403, NO_SESSION), (500, "The 3D model could not be read from wowlab.")],
)
def test_a_read_that_fails_otherwise_runs_nothing_constructed(
    scene: Any, tmp_path: Path, status: int, words: str
) -> None:
    """A refusal that is not "no model" runs nothing: the art and one
    sentence; a 403 is the page's own sentence for a lost session."""
    scenario = scene([{"char_tab": True}, {"model3d": "doll-3d-show"}])
    scenario["char_model"] = [status]
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    assert [r["url"] for r in view["newRequests"]] == [_get_url(NEWER)]
    assert view["model3d"]["note"] == {"text": words, "role": "alert"}
    assert _buttons(view["model3d"]) == OFF_BUTTONS


def test_draw_again_runs_then_shows_and_show_the_art_goes_back_constructed(
    scene: Any, tmp_path: Path
) -> None:
    steps = [
        {"char_tab": True},
        {"model3d": "doll-3d-show"},
        {"model3d": "doll-3d-again"},
        {"model3d": "doll-3d-art"},
    ]
    scenario = scene(steps)
    scenario["char_model"] = [200, 200]
    scenario["char_facts"] = _facts()
    _model_run_ok(scenario, NEWER)
    out = _drive(tmp_path / "node", scenario)
    first, again, back = _views(out)
    assert first["model3d"]["shows"] == ["constructed glb bytes 0"]
    assert [r["url"] for r in again["newRequests"]] == [
        "/api/run",
        _get_url(NEWER),
        _facts_url(NEWER),
    ]
    assert again["newRequests"][0]["body"] == {"command": MODEL, "params": art_page._one(NEWER)}
    assert again["model3d"]["shows"] == ["constructed glb bytes 0", "constructed glb bytes 1"]
    assert _buttons(again["model3d"]) == SHOWN_BUTTONS
    assert again["model3d"]["caveat"]["hidden"] is False
    # Show the art: no request, the model cleared and hidden, the art back.
    assert back["newRequests"] == []
    assert back["model3d"]["shows"][-1] == "clear"
    assert back["model3d"]["centre"] == "doll-centre" and back["model3d"]["modelHidden"] is True
    assert _buttons(back["model3d"]) == OFF_BUTTONS
    assert back["model3d"]["note"] == {"text": "", "role": "status"}
    assert _said(back["model3d"]) == HIDDEN_FACTS


def test_another_character_shows_its_model_without_a_run_constructed(
    scene: Any, tmp_path: Path
) -> None:
    """Once asked, the choice holds for the page session: picking another
    character reads its model and never runs `char model`; with none it
    keeps the art and says so."""
    steps = [
        {"char_tab": True},
        {"model3d": "doll-3d-show"},
        {"pick": 1},
        {"model3d": None},
    ]
    scenario = scene(steps)
    scenario["char_model"] = [200, 404]
    out = _drive(tmp_path / "node", scenario)
    first, later = _views(out)
    assert _buttons(first["model3d"]) == SHOWN_BUTTONS
    picked = out["steps"][2]["newRequests"]
    reads = [r for r in picked if r["url"].startswith(ROUTE)]
    assert [r["url"] for r in reads] == [_get_url(OLDER)]
    assert not [r for r in picked if r["body"] and r["body"].get("command") == MODEL]
    assert later["model3d"]["note"] == {"text": NONE, "role": "status"}
    assert _buttons(later["model3d"]) == OFF_BUTTONS
    assert _said(later["model3d"]) == HIDDEN_FACTS


def test_no_bar_when_char_model_is_not_offered_constructed(scene: Any, tmp_path: Path) -> None:
    scenario = scene([{"char_tab": True}, {"model3d": None}])
    for command in scenario["commands"]["commands"]:
        if command["path"] == MODEL:
            command["excluded"] = "constructed"
    out = _drive(tmp_path / "node", scenario)
    [view] = _views(out)
    assert view["model3d"]["bar"] is False
    assert view["model3d"]["inCentre"] == ["span.art-hero doll-figure", "wowlab-model.doll-model"]


def test_the_page_names_no_file_and_reads_the_model_only_from_its_route() -> None:
    """The model's and its facts' addresses are their routes and the four
    folder-name fields; the run's parameters are the character, account and
    flavor alone (no `out`); the page holds no game rule about what is
    drawn. A new character page bumps the sequence, so nothing in flight
    lands on it."""
    script = _SCRIPT.read_text(encoding="utf-8")
    block = script[
        script.index("const doll3d = {") : script.index(
            "// ─── the ", script.index("const doll3d = {")
        )
    ]
    assert block.count("fetch(") == 2
    assert block.count('fetch(api("/api/char-model") + dollQuery(w), ') == 1
    assert block.count('fetch(api("/api/char-model-facts") + dollQuery(w), ') == 1
    assert "new URLSearchParams({ account: w.account, realm: w.realm, character: w.name })" in block
    assert 'runJson(["char", "model"], params, false, true)' in block
    assert "out" not in re.findall(r"params\.(\w+) =", block) and "no_held" not in block
    assert block.count('credentials: "omit", headers: keyed()') == 2
    clear = script[script.index("function clearCharacter() {") :]
    assert "clearDoll3d();" in clear[: clear.index("\n  }\n")]
    assert "function clearDoll3d() {\n    doll3d.seq += 1;" in block


def test_the_centre_is_hidden_below_40rem_unless_the_model_is_drawn() -> None:
    css = (_TEMPLATES / "page.css").read_text(encoding="utf-8")
    wide = paperdoll._block(css, "@media (min-width: 40rem) {")
    outside = css.replace(wide, "")
    assert ".doll-centre { display: none; }" in outside
    assert ".doll-centre.doll-3d-on { display: block;" in outside
    assert ".doll-centre.doll-3d-on .doll-figure { display: none; }" in outside
    assert ".doll .doll-centre { display: block; grid-area: f;" in wide
    assert ".doll .doll-3d-on .doll-figure { display: none; }" in wide


# ─── in a browser: the real page draws a constructed model ───────────────────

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
  const out = { console: [], requests: [], refused: [], failed: [] };
  try {
    const page = await (await browser.newContext({ viewport: { width: 1200, height: 1000 } })).newPage();
    page.on("console", (m) => {
      if (/Content Security Policy|three|wowlab-model|blob/i.test(m.text())) out.console.push(m.type() + ": " + m.text());
    });
    page.on("pageerror", (e) => out.console.push("pageerror: " + String(e)));
    page.on("request", (r) => out.requests.push(r.url().startsWith("blob:") ? "blob:" : new URL(r.url()).pathname));
    page.on("requestfailed", (r) => {
      const why = r.failure() ? r.failure().errorText : "";
      if (!why.includes("ERR_ABORTED")) out.failed.push(r.url().slice(0, 40) + " " + why);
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
    await page.click("#sec-characters");
    await page.click("#tab-character");
    await page.waitForSelector("#char-gear .doll-3d-show", { timeout: 120000 });
    out.beforeShow = out.requests.filter((p) => p.startsWith("/vendor/") || p.startsWith("/api/char-model"));
    await page.click("#char-gear .doll-3d-show");
    await page.waitForFunction(() => {
      const again = document.querySelector("#char-gear .doll-3d-again");
      const note = document.querySelector("#char-gear .doll-3d-note");
      return (again && !again.hidden) || (note && note.getAttribute("role") === "alert");
    }, null, { timeout: 120000 });
    out.note = await page.evaluate(() => document.querySelector("#char-gear .doll-3d-note").textContent);
    out.caveat = await page.evaluate(() => document.querySelector("#char-gear .doll-3d-caveat").textContent);
    out.state = await page.evaluate(() => {
      const centre = document.querySelector("#char-gear .doll-centre");
      const el = centre.querySelector("wowlab-model");
      const figure = centre.querySelector(".doll-figure");
      const v = el.view;
      if (!v) return { drawn: false, cls: centre.className };
      v.draw();
      const gl = v.renderer.getContext();
      const w = gl.drawingBufferWidth, h = gl.drawingBufferHeight;
      const px = new Uint8Array(w * h * 4);
      gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, px);
      let drawn = 0, red = 0;
      for (let i = 0; i < px.length; i += 4) {
        if (px[i + 3] > 0) {
          drawn += 1;
          if (px[i] > 2 * px[i + 1] && px[i] > 2 * px[i + 2] && px[i] > 60) red += 1;
        }
      }
      const box = el.getBoundingClientRect();
      return { drawn: true, cls: centre.className, w, h, pixels: drawn, red,
        figureShown: getComputedStyle(figure).display !== "none", modelWidth: box.width, modelHeight: box.height };
    });
    await page.click("#char-gear .doll-3d-art");
    out.back = await page.evaluate(() => {
      const centre = document.querySelector("#char-gear .doll-centre");
      return { cls: centre.className, figureShown: getComputedStyle(centre.querySelector(".doll-figure")).display !== "none",
        modelHidden: centre.querySelector("wowlab-model").hidden };
    });
    out.violations = await page.evaluate(() => window.__violations);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})().catch((error) => console.log(JSON.stringify({ error: String(error) })));
"""


def test_in_a_browser_the_paperdoll_draws_a_textured_model_constructed(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    """In Chromium through Playwright, on the captured install: a
    constructed model with an embedded red texture planted for every
    character folder; Show in 3D reads it from the route, the paperdoll's
    centre draws it (red pixels: the texture was read through `blob:`), the
    art steps aside, and Show the art brings it back. Nothing is refused and
    no CSP violation is reported. Skipped unless Node can load Playwright
    and launch Chromium."""
    node = shutil.which("node")
    if node is None:
        no_browser("node is not on PATH")
    data = _textured_cuboid_constructed()
    accounts = timed / FLAVOR / "WTF" / "Account"
    planted = 0
    for account in sorted(p for p in accounts.iterdir() if p.is_dir()):
        for realm in sorted(p for p in account.iterdir() if p.is_dir()):
            if realm.name == "SavedVariables":
                continue
            for character in sorted(p for p in realm.iterdir() if p.is_dir()):
                product, version = _build(timed)
                try:
                    target = cascfiles.character_path(
                        product, version, account.name, realm.name, character.name
                    )
                except cascfiles.CascOutError:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                cascfiles.facts_path(target).write_text(
                    json.dumps(_facts(stand_in="constructed stand-in sentence")),
                    encoding="utf-8",
                )
                planted += 1
    assert planted
    script = tmp_path / "m25-43-paperdoll.js"
    script.write_text(_BROWSER_JS, encoding="utf-8")
    done = subprocess.run(
        [node, str(script), server.url],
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
    # Nothing before the click: no model read, no three.js.
    assert out["beforeShow"] == []
    assert out["note"] == SHOWN, (out["note"], out["violations"], out["console"])
    assert out["caveat"] == "constructed stand-in sentence"
    state = out["state"]
    assert state["drawn"] is True and state["cls"] == "doll-centre doll-3d-on"
    assert state["figureShown"] is False
    assert state["modelWidth"] > 100 and state["modelHeight"] > 100
    assert 0.02 * state["w"] * state["h"] < state["pixels"] < 0.9 * state["w"] * state["h"]
    # The texture, read through a blob: address, coloured the model.
    assert state["red"] > 0.5 * state["pixels"], state
    assert out["back"] == {"cls": "doll-centre", "figureShown": True, "modelHidden": True}
    assert out["requests"].count(ROUTE) == 1 and out["requests"].count(FACTS_ROUTE) == 1
    assert out["refused"] == [] and out["failed"] == [], (out["refused"], out["failed"])
    assert out["violations"] == [] and out["console"] == [], (out["violations"], out["console"])
