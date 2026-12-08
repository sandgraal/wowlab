"""Use my image (M25-04, ADR-0046): the art picker's button and drop area.

The player picks a file (the button opens the file dialog) or drops one on
the area; the page sends it, unread, as the body of `POST /api/art/add`
with the Slot select's slot and the character the picker is for, with the
session header and `credentials: "omit"`, and nothing else. After a clean
run it reads the art again, as a pin does. A picture over 6 MB is not sent;
a refusal (the server's, or the command's words) is shown as text.

Driven under Node with the picker's stand-in DOM (`test_ui_art_picker.py`),
fed what the real CLI printed through the real server for the captured
install. The file is a stand-in object (`constructed`: a name and a size;
the page never reads its bytes), and the route's replies are `constructed`
(the real route is graded in `test_ui_art_add.py`). Nothing reads or writes
a real install.
"""

from __future__ import annotations

import re
import urllib.parse
from pathlib import Path
from typing import Any

import test_ui_art_picker as picker
from test_ui_account import ACCOUNT, no_env_flavor  # noqa: F401 - the fixture
from test_ui_art_page import _one
from test_ui_character import NEWER
from test_ui_explorer import FLAVOR

from wowlab_core import ui

server = picker.server
home = picker.home
install = picker.install
timed = picker.timed

_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
CHOICES = picker.CHOICES
SHOW = picker.SHOW

_VIEW = r"""
// POST /api/art/add (M25-04): recorded, answered from `scenario.art_add`
// (a constructed reply), never parsed as JSON.
const artAddPlain = ctx.fetch;
ctx.fetch = async (url, opts) => {
  if (String(url).startsWith("/api/art/add")) {
    requests.push({ url: String(url), upload: { method: opts.method, cache: opts.cache,
      credentials: opts.credentials, headers: opts.headers, body: opts.body } });
    const r = scenario.art_add || { status: 200, body: { exit_code: 0, stdout: "{}", stderr: "" } };
    return { ok: r.status === 200, status: r.status, json: async () => r.body };
  }
  return artAddPlain(url, opts);
};
"""

_STEPS = r"""
      } else if (step.upload !== undefined) {
        const before = requests.length;
        const u = step.upload;
        if (u.slot !== undefined) { ids["art-slot"].value = u.slot; ids["art-slot"].fire("change"); }
        let dialogs = 0;
        ids["art-file"].addEventListener("click", () => dialogs++);
        let over = null;
        if (u.via === "drop") {
          dispatch(ids["art-drop"], { type: "dragover" });
          over = has(ids["art-drop"], "over");
          dispatch(ids["art-drop"], { type: "drop", dataTransfer: { files: [u.file] } });
        } else {
          ids["art-mine"].fire("click");
          ids["art-file"].files = [u.file];
          ids["art-file"].fire("change");
        }
        await tick();
        out.steps.push({ picker: pickerView(), newRequests: requests.slice(before), dialogs: dialogs,
          over: over, overAfter: has(ids["art-drop"], "over"), fileValue: ids["art-file"].value });
"""


_PICKER_HARNESS = picker._harness


def _harness() -> str:
    text = _PICKER_HARNESS()
    anchor = picker.hub_tab._ANCHOR
    view_anchor = picker.hub_tab._VIEW_ANCHOR
    assert text.count(anchor) == 1 and text.count(view_anchor) == 1
    text = text.replace(view_anchor, _VIEW + view_anchor, 1)
    return text.replace(anchor, _STEPS.lstrip("\n") + anchor, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = picker._harness
    picker._harness = _harness
    try:
        return picker._drive(folder, scenario)
    finally:
        picker._harness = original


RLO = chr(0x202E)  # a right-to-left override, constructed
FILE = {"name": "my-orc.png", "size": 12_345}
BIG = {"name": "huge.png", "size": 6 * 1024 * 1024 + 1}


def _uploads(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in out["steps"] if "dialogs" in s]


def _posted(step: dict[str, Any]) -> list[dict[str, Any]]:
    return [r for r in step["newRequests"] if r["url"].startswith("/api/art/add")]


def _expected_url(slot: str) -> str:
    fields = {"slot": slot, **_one(NEWER)}
    return "/api/art/add?" + urllib.parse.urlencode(fields)


def _commands(step: dict[str, Any]) -> list[list[str]]:
    return [r["body"]["command"] for r in step["newRequests"] if r.get("body")]


# ─── the shell and the script ────────────────────────────────────────────────


def test_the_shell_has_the_button_the_drop_area_and_a_hidden_file_input() -> None:
    html = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    pick = html[html.index('<div id="art-pick"') : html.index('<p id="art-note">')]
    assert '<button id="art-mine" type="button">Use my image</button>' in pick
    assert (
        '<input id="art-file" type="file" accept="image/png,image/jpeg,image/webp" hidden>' in pick
    )
    assert '<div id="art-drop" class="art-drop">' in pick


def test_the_one_upload_request_is_keyed_and_sends_no_credentials() -> None:
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    assert script.count('fetch(api("/api/art/add")') == 1
    start = script.index("async function postPicture(")
    body = script[start : script.index("\n  }\n", start)]
    assert 'credentials: "omit"' in body and 'cache: "no-store"' in body
    assert 'headers: keyed({ "Content-Type": "application/octet-stream" })' in body
    # The page never reads the picture: no FileReader, no object URL. The one
    # reader allowed is M25-20's proposal drop (`checkProposal`), which reads a
    # dropped text file to refuse one that is not UTF-8; it never sees a
    # picture, so it is cut out before the words are looked for.
    # Every reader the page could use on bytes; a cut-out below is exempt
    # from `arrayBuffer` alone, and only for its one known use.
    banned = (
        "FileReader",
        "createObjectURL",
        "arrayBuffer",
        ".text()",
        "readAs",
        "getReader(",
        ".stream()",
        ".bytes()",
        "Blob.bytes",
    )
    assert script.count("async function checkProposal(") == 1
    start = script.index("async function checkProposal(")
    proposal = script[start : script.index("\n  }\n", start)]
    for word in banned:
        if word != "arrayBuffer":
            assert word not in proposal, word
    assert proposal.count("arrayBuffer") == 2  # its check, then its one read
    assert 'typeof file.arrayBuffer !== "function"' in proposal
    assert "bytes = await file.arrayBuffer();" in proposal
    assert proposal.count("fetch(") == 0
    assert proposal.count("const reply = await runJson(") == 1
    elsewhere = script[:start] + script[script.index("\n  }\n", start) :]
    # M25-43: the paperdoll's model read (`dollModelRead`) takes the bytes of
    # the server's own GET /api/char-model reply with `arrayBuffer()`, since
    # three.js's glTF loader parses an ArrayBuffer only. It reads no file the
    # player picks or drops, so it is cut out too, and only that one call.
    assert elsewhere.count("async function dollModelRead(") == 1
    start = elsewhere.index("async function dollModelRead(")
    model_read = elsewhere[start : elsewhere.index("\n  }\n", start)]
    for word in banned:
        if word != "arrayBuffer":
            assert word not in model_read, word
    assert model_read.count("arrayBuffer") == 1
    assert "bytes: await reply.arrayBuffer() }" in model_read
    assert model_read.count("fetch(") == 1
    assert 'fetch(api("/api/char-model") + dollQuery(w), ' in model_read
    assert model_read.count("const reply = await fetch(") == 1
    assert model_read.count("reply =") == 1
    elsewhere = elsewhere[:start] + elsewhere[elsewhere.index("\n  }\n", start) :]
    for word in banned:
        assert word not in elsewhere, word


def test_the_drop_area_has_no_motion() -> None:
    css = (_TEMPLATES / "page.css").read_text(encoding="utf-8")
    rules = re.findall(r"(\.art-drop[^{]*)\{([^}]*)\}", css)
    assert len(rules) == 2
    for selector, block in rules:
        for word in ("transition", "animation"):
            assert word not in block, (selector, word)


# ─── driven ──────────────────────────────────────────────────────────────────


def _scene(server: Any, steps: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    scenario = picker._scene(server, steps)
    scenario.update(extra)
    return scenario


def test_the_button_opens_the_dialog_and_sends_the_file_for_the_slot_and_character(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    steps = [*picker.OPEN, {"upload": {"via": "file", "file": FILE, "slot": "hero"}}]
    out = _drive(tmp_path / "node", _scene(server, steps))
    (step,) = _uploads(out)
    assert step["dialogs"] == 1
    (sent,) = _posted(step)
    assert sent["url"] == _expected_url("hero")
    up = sent["upload"]
    assert up["method"] == "POST" and up["credentials"] == "omit" and up["cache"] == "no-store"
    assert up["body"] == FILE  # the file itself, unread
    assert up["headers"]["Content-Type"] == "application/octet-stream"
    assert "X-Wowlab-Session" in up["headers"]  # keyed() (the stand-in page has no key)
    # The file input is emptied, so the same file can be chosen again.
    assert step["fileValue"] == ""
    # The art is read again after it, as after a pin.
    commands = _commands(step)
    assert SHOW in commands and CHOICES in commands
    assert step["picker"]["note"] == "Added your picture and pinned it for this character."


def test_a_dropped_file_is_sent_the_same_way(server: Any, timed: Path, tmp_path: Path) -> None:
    steps = [*picker.OPEN, {"upload": {"via": "drop", "file": FILE, "slot": "crest"}}]
    out = _drive(tmp_path / "node", _scene(server, steps))
    (step,) = _uploads(out)
    assert step["dialogs"] == 0
    assert step["over"] is True and step["overAfter"] is False
    (sent,) = _posted(step)
    assert sent["url"] == _expected_url("crest")
    assert sent["upload"]["body"] == FILE


def test_a_picture_over_six_mb_is_not_sent(server: Any, timed: Path, tmp_path: Path) -> None:
    steps = [*picker.OPEN, {"upload": {"via": "file", "file": BIG}}]
    out = _drive(tmp_path / "node", _scene(server, steps))
    (step,) = _uploads(out)
    assert step["newRequests"] == []
    assert "larger than 6 MB" in step["picker"]["note"]


def test_the_commands_refusal_is_shown_as_text_and_nothing_is_reread_constructed(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    words = 'wowlab: not added: an SVG picture is not taken <img src=x onerror="alert(1)">' + RLO
    reply = {"status": 200, "body": {"exit_code": 1, "stdout": "", "stderr": words + "\n"}}
    steps = [*picker.OPEN, {"upload": {"via": "file", "file": FILE}}]
    out = _drive(tmp_path / "node", _scene(server, steps, art_add=reply))
    (step,) = _uploads(out)
    assert len(_posted(step)) == 1
    assert _commands(step) == []
    note = step["picker"]["note"]
    assert note.startswith("wowlab: not added: an SVG picture is not taken <img")
    assert RLO not in note and "⟨U+202E⟩" in note


def test_the_servers_refusal_is_said_constructed(server: Any, timed: Path, tmp_path: Path) -> None:
    reply = {"status": 413, "body": {"error": "too_large"}}
    steps = [*picker.OPEN, {"upload": {"via": "drop", "file": FILE}}]
    out = _drive(tmp_path / "node", _scene(server, steps, art_add=reply))
    (step,) = _uploads(out)
    assert step["picker"]["note"] == "The server refused this picture: too_large"
    assert _commands(step) == []


def test_the_picker_is_for_the_character_shown(server: Any, timed: Path, tmp_path: Path) -> None:
    steps = [*picker.OPEN, {"upload": {"via": "file", "file": FILE, "slot": "background"}}]
    out = _drive(tmp_path / "node", _scene(server, steps))
    (sent,) = _posted(_uploads(out)[0])
    query = dict(urllib.parse.parse_qsl(sent["url"].partition("?")[2]))
    assert query == {"slot": "background", "character": NEWER, "account": ACCOUNT, "flavor": FLAVOR}
