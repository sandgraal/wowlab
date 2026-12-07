"""The Keybinds view of `wowlab ui` (M25-19, docs/LAB_PLAN.md §16.5 F5).

Keybinds is a view of its own: the picked character's keys drawn on a
keyboard and the mouse, one modifier layer at a time, each key coloured by
what `char binds` says is on it; a click picks a key to bind, unbind or
swap; the macro panel edits, adds and removes macros with the
255-character count. Every edit is a line of Your changes; Check and show
the plan writes them as one proposal, checks it with `char proposal` (TEXT),
then runs `binds coach --proposal TEXT` (`macros fix --proposal TEXT` for
macros alone) as the confirm step's plan, and Confirm runs it with the
server's token and the plan's pin. The page never names a file.

The install is the captured launch-client tree of
`test_cli_proposal_apply.py` (`fixtures/macos-70888/`, with the later real
schema-5 record of `fixtures/macos-71139/`), copied into `tmp_path`. The page
is driven under Node with the stand-in DOM of `test_ui_explorer.py` (HTML
sinks throw; navigation and attributes outside a closed set are trapped),
and every run it asks for goes through the real server to the real CLI,
through the shim of `test_ui_confirm_writes.py`: the user data directory is
redirected into `tmp_path`, the process table is empty (constructed: no
client is running) and each argv is logged. A test whose id says
`constructed` types hostile or oversized text, or sends the server a
confirm whose proposal is not the planned one. Nothing reads or writes a
real install.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_ui_character as char_tab
from test_cli_proposal_apply import (
    ACCOUNT,
    CAPTURE,
    CHAR_BINDS,
    CHAR_MACROS,
    CHAR_RECORD,
    CHARACTER,
    FLAVOR,
    ONE,
    RECORD_71139,
)
from test_ui_confirm import _commands, _confirm, _plan, _post, _token
from test_ui_confirm_writes import _SHIM, _serving
from test_ui_explorer import _node, _page_ids

from wowlab_core import guard, ui

_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
WHO = f"1/{CHARACTER}"
PARAMS = {"character": WHO, "account": ACCOUNT, "flavor": FLAVOR}
CHECK = ["char", "proposal"]
COACH = ["binds", "coach"]
FIX = ["macros", "fix"]


def _proposal(*changes: dict[str, str]) -> str:
    """The text the page writes for `changes`, as the TOML the CLI reads."""

    def q(text: str) -> str:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'

    lines = [f"character = {q(CHARACTER)}"]
    for change in changes:
        lines += ["", "[[change]]"]
        lines += [f"{k} = {q(v)}" for k, v in change.items()]
    return "\n".join(lines) + "\n"


# ─── the server over the real CLI, on the captured install ───────────────────


class Keys:
    def __init__(self, server: ui.UiServer, flavor: Path, data: Path, log: Path) -> None:
        self.server = server
        self.flavor = flavor
        self.data = data
        self.log = log

    def history(self) -> tuple[guard.HistoryRecord, ...]:
        store = self.data / "store"
        return guard.history(store=store) if store.exists() else ()

    def argvs(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]


@pytest.fixture
def keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Keys]:
    from wowlab_core import install as discovery

    monkeypatch.delenv(discovery.ENV_FLAVOR, raising=False)
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FLAVOR)
    shutil.copy2(RECORD_71139, root / FLAVOR / CHAR_RECORD)
    monkeypatch.setenv(discovery.ENV_ROOT, str(root))
    data = tmp_path / "userdata"
    log = tmp_path / "argv.jsonl"
    with _serving(wowlab_argv=[sys.executable, "-c", _SHIM, str(data), str(log)]) as served:
        yield Keys(served, root / FLAVOR, data, log)


# ─── the harness ─────────────────────────────────────────────────────────────

_VIEW = r"""
ctx.TextDecoder = TextDecoder;
const realFetch = fetch;
let inflight = 0;
// Every run goes to the real server; the command list is the scenario's.
const standIn = ctx.fetch;
ctx.fetch = async (url, opts) => {
  if (!String(url).startsWith("/api/run")) return standIn(url, opts);
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  requests.push({ url: String(url), body: body });
  inflight += 1;
  try {
    const headers = Object.assign({}, opts.headers || {}, { "X-Wowlab-Session": scenario.kb_token });
    const reply = await realFetch(scenario.kb_server + String(url), { method: "POST", headers: headers, body: opts.body });
    const obj = await reply.json();
    return { ok: reply.ok, status: reply.status, json: async () => obj };
  } finally {
    inflight -= 1;
  }
};
async function settle() {
  for (let i = 0; i < 3000; i++) {
    await tick();
    if (inflight === 0) {
      await tick();
      if (inflight === 0) return;
    }
    await new Promise((r) => setTimeout(r, 20));
  }
}
function kbKeys(box) {
  return box.all().filter((e) => e.tagName === "button" && has(e, "kb-key")).map((b) => ({
    key: b.dataset.key, cls: b.className, cap: b.children[0].textContent, what: b.children[1].textContent,
    label: b.getAttribute("aria-label"), pressed: b.getAttribute("aria-pressed") }));
}
function kbView() {
  const t = (id) => ids[id].textContent;
  const macros = ids["char-macros"].all().filter((e) => e.tagName === "article" && has(e, "macro"));
  return {
    shown: Object.keys(ids).filter((id) => id.endsWith("-view") && !ids[id].hidden),
    status: t("kb-status"),
    picker: Array.from(ids["kb-picker"].options, (o) => o.textContent),
    pickerValue: ids["kb-picker"].value,
    layers: ["none", "shift", "ctrl", "alt"].map((l) => ids["kb-layer-" + l].getAttribute("aria-pressed")),
    groups: ids["kb-map"].all().filter((e) => e.tagName === "h4").map((e) => e.textContent),
    map: kbKeys(ids["kb-map"]),
    other: kbKeys(ids["kb-other"]),
    otherHeads: ids["kb-other"].all().filter((e) => e.tagName === "h4").map((e) => e.textContent),
    commands: ids["kb-commands"].children.map((o) => o.value),
    edit: { hidden: ids["kb-edit"].hidden, title: t("kb-edit-title"), now: t("kb-edit-now"),
      unbind: !ids["kb-unbind"].disabled, swap: ids["kb-swap"].getAttribute("aria-pressed"),
      bind: !ids["kb-bind"].disabled, swapOn: !ids["kb-swap"].disabled },
    inUse: ids["kb-in-use"].hidden ? "" : t("kb-in-use"), inUseError: has(ids["kb-in-use"], "error"),
    changes: ids["kb-changes"].children.map((li) => li.children[0].textContent),
    noneHidden: ids["kb-changes-none"].hidden,
    review: !ids["kb-review"].disabled,
    act: t("kb-act-status"), actRole: ids["kb-act-status"].getAttribute("role"),
    reasons: ids["kb-reasons"].hidden ? [] : ids["kb-reasons"].children.map((e) => e.textContent),
    said: ids["kb-act-said"].hidden ? "" : t("kb-act-said"),
    confirm: { boxHidden: ids["kb-confirm-box"].hidden, planHidden: ids["kb-plan-box"].hidden,
      plan: t("kb-plan-lines"), note: t("kb-confirm-note"), buttonHidden: ids["kb-confirm"].hidden,
      button: t("kb-confirm") },
    macroEdit: { hidden: ids["kb-macro-edit"].hidden, title: t("kb-macro-edit-title"), count: t("kb-macro-count"),
      countError: has(ids["kb-macro-count"], "error"), save: !ids["kb-macro-save"].disabled,
      nameShown: !ids["kb-macro-name-box"].hidden },
    newMacro: !ids["kb-macro-new"].disabled,
    macros: macros.map((m) => ({ name: (m.all().find((e) => has(e, "macro-name")) || { textContent: "" }).textContent,
      buttons: m.all().filter((e) => e.tagName === "button").map((e) => e.textContent),
      changed: (m.all().find((e) => has(e, "kb-macro-changed")) || { textContent: "" }).textContent })),
  };
}
"""

_STEPS = r"""
      } else if (step.kb_tab !== undefined) {
        const before = requests.length;
        ids["sec-keybinds"].fire("click"); await settle();
        out.steps.push(Object.assign(kbView(), { newRequests: requests.slice(before) }));
      } else if (step.kb_key !== undefined) {
        const before = requests.length;
        const all = [...ids["kb-map"].all(), ...ids["kb-other"].all()];
        const button = all.find((e) => e.tagName === "button" && has(e, "kb-key") && e.dataset.key === step.kb_key);
        if (!button) { out.steps.push({ missing: "key " + step.kb_key }); continue; }
        button.fire("click"); await settle();
        out.steps.push(Object.assign(kbView(), { newRequests: requests.slice(before) }));
      } else if (step.kb_set !== undefined) {
        const before = requests.length;
        const el = ids[step.kb_set];
        el.value = step.value; el.fire(step.event || "input"); await settle();
        out.steps.push(Object.assign(kbView(), { newRequests: requests.slice(before) }));
      } else if (step.kb_click !== undefined) {
        const before = requests.length;
        ids[step.kb_click].fire("click"); await settle();
        out.steps.push(Object.assign(kbView(), { newRequests: requests.slice(before) }));
      } else if (step.kb_macro !== undefined) {
        const before = requests.length;
        const cards = ids["char-macros"].all().filter((e) => e.tagName === "article" && has(e, "macro"));
        const card = cards.find((m) => (m.all().find((e) => has(e, "macro-name")) || {}).textContent === step.kb_macro);
        const button = card && card.all().find((e) => e.tagName === "button" && e.textContent === step.action);
        if (!button) { out.steps.push({ missing: "macro " + step.kb_macro + " " + step.action }); continue; }
        button.fire("click"); await settle();
        out.steps.push(Object.assign(kbView(), { newRequests: requests.slice(before) }));
"""


def _harness() -> str:
    text = char_tab._harness()
    assert text.count(char_tab._STEP_ANCHOR) == 1 and text.count(char_tab._VIEW_ANCHOR) == 1
    text = text.replace(char_tab._VIEW_ANCHOR, _VIEW + char_tab._VIEW_ANCHOR, 1)
    return text.replace(char_tab._STEP_ANCHOR, _STEPS.lstrip("\n") + char_tab._STEP_ANCHOR, 1)


def _drive(keys: Keys, folder: Path, steps: list[dict[str, Any]]) -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=True)
    scenario = {
        "ids": _page_ids(),
        "sep": os.sep,
        "commands": {"commands": _commands(keys.server), "home": "", "sep": os.sep},
        "first_flavor": FLAVOR,
        "trees": {},
        "explains": {},
        "runs": [],
        "held": [],
        "steps": [{"kb_tab": True}, *steps],
        "kb_server": f"http://127.0.0.1:{keys.server.port}",
        "kb_token": keys.server.token,
    }
    harness = folder / "m25-19-harness.js"
    harness.write_text(_harness(), encoding="utf-8")
    data = folder / "m25-19-scenario.json"
    data.write_text(json.dumps(scenario), encoding="utf-8")
    done = subprocess.run(
        [_node(), str(harness), str(_TEMPLATES / "page.js"), str(data)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    out: dict[str, Any] = json.loads(done.stdout)
    assert "error" not in out, out["error"]
    assert not out["traps"], out["traps"]
    assert not [s for s in out["steps"] if "missing" in s], out["steps"]
    return out


def _bodies(step: dict[str, Any]) -> list[dict[str, Any]]:
    return [r["body"] for r in step["newRequests"] if r["body"] is not None]


def _plans_then_confirms(
    keys: Keys, planned: dict[str, Any], confirmed: dict[str, Any], command: list[str], text: str
) -> None:
    """The check, then the plan, both with the page's proposal as text and
    the character's own parameters; then the confirmed run of exactly that
    plan, with the server's token, which wrote through the write gate."""
    check, plan = _bodies(planned)
    assert check == {"command": CHECK, "params": {"text": text, **PARAMS}}
    assert plan == {"command": command, "params": {"proposal_text": text, **PARAMS}}
    assert planned["confirm"]["boxHidden"] is False and planned["confirm"]["buttonHidden"] is False
    assert planned["confirm"]["plan"], planned
    # The confirmed run, then the keys and the macros read again.
    done, *reads = _bodies(confirmed)
    assert [r["command"] for r in reads] == [["char", "binds"], ["char", "macros"]]
    assert all(r["params"] == PARAMS for r in reads)
    assert done["command"] == command and done["params"] == plan["params"] and done["confirm"]
    assert confirmed["act"].startswith("After Confirm: Done"), confirmed["act"]
    assert confirmed["changes"] == [] and confirmed["noneHidden"] is False
    # The plan ran with no --yes; the confirmed run with --yes and the pin.
    runs = [a for a in keys.argvs() if a[:2] == command]
    plan_argv, done_argv = runs[-2], runs[-1]
    assert "--yes" not in plan_argv and f"--proposal={text}" in plan_argv
    assert done_argv.count("--yes") == 1 and f"--proposal={text}" in done_argv
    assert any(a.startswith("--expect=") for a in done_argv)
    assert not any(a.startswith("--apply") for a in plan_argv + done_argv)
    (record,) = keys.history()
    assert record.state == "committed"
    assert record.label == f"{' '.join(command)} --proposal {WHO}"


# ─── the view and the map ────────────────────────────────────────────────────


def test_keybinds_is_a_view_of_its_own_with_the_map(keys: Keys, tmp_path: Path) -> None:
    out = _drive(
        keys, tmp_path / "node", [{"kb_click": "kb-layer-shift"}, {"kb_click": "kb-layer-alt"}]
    )
    tab, shift, alt = out["steps"]
    assert tab["shown"] == ["keybinds-view"]
    assert tab["picker"] == [CHARACTER] and tab["pickerValue"] == "0"
    assert tab["layers"] == ["true", "false", "false", "false"]
    assert tab["groups"] == ["Keyboard", "Arrows and editing keys", "Number pad", "Mouse"]
    by_key = {k["key"]: k for k in tab["map"]}
    # Coloured by what is on each key, the kind said in its label too.
    assert by_key["Q"]["cls"] == "kb-key kb-spell"
    assert by_key["Q"]["what"] == "Curse of Exhaustion"
    assert by_key["Q"]["label"] == "Q: spell, Curse of Exhaustion"
    assert by_key["E"]["cls"] == "kb-key kb-macro"
    assert by_key["9"]["cls"] == "kb-key kb-item"
    assert by_key["1"]["cls"] == "kb-key kb-slot"
    assert by_key["W"]["cls"] == "kb-key kb-game" and by_key["W"]["what"] == "Move Forward"
    assert by_key[";"]["cls"] == "kb-key kb-addoncmd"
    assert by_key["NUMPADPLUS"]["cls"] == "kb-key kb-unbound"
    assert by_key["V"]["cls"] == "kb-key kb-free"
    assert by_key["V"]["label"] == "V: nothing on it"
    # The mouse buttons are on the map.
    assert by_key["BUTTON3"]["cls"] == "kb-key kb-spell kb-w2"
    assert by_key["BUTTON3"]["cap"] == "Middle button"
    assert by_key["MOUSEWHEELUP"]["what"] == "Zoom In"
    # A chord of two modifiers is listed under the map, on every layer.
    assert tab["otherHeads"] == ["Keys with more than one modifier: 2"]
    assert [k["key"] for k in tab["other"]] == ["CTRL-SHIFT-PAGEDOWN", "CTRL-SHIFT-TAB"]
    # The record's commands are offered to bind; NONE is not one.
    assert "JUMP" in tab["commands"] and "NONE" not in tab["commands"]
    assert tab["edit"]["hidden"] is True and tab["review"] is False
    # The Shift and Alt layers.
    assert shift["layers"] == ["false", "true", "false", "false"]
    shifted = {k["key"]: k for k in shift["map"]}
    assert shifted["SHIFT-Q"]["what"] == "Curse of Tongues"
    assert shifted["SHIFT-MOUSEWHEELUP"]["cls"] == "kb-key kb-game kb-w2"
    assert {k["key"]: k for k in alt["map"]}["ALT-I"]["cls"] == "kb-key kb-addoncmd"
    # Reading the view ran only reads: no write, no confirm.
    bodies = [b for st in out["steps"] for b in _bodies(st)]
    assert not [b for b in bodies if "confirm" in b or b["command"] in (FIX, CHECK)]
    # M25-44: the coach is asked once, as a read: no proposal, no --yes.
    assert [b for b in bodies if b["command"] == COACH] == [{"command": COACH, "params": PARAMS}]
    assert keys.history() == ()


def test_the_page_names_no_proposal_file_and_has_no_form() -> None:
    page = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    view = page[page.index('<section id="keybinds-view"') : page.index('<section id="crew-view"')]
    assert "<form" not in view and 'type="file"' not in view
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    section = script[
        script.index("// ─── Keybinds (M25-19") : script.index("// ─── the history panel")
    ]
    # The proposal reaches the commands only as text: never `apply`, never a path.
    assert "apply:" not in section and '"apply"' not in section
    assert "proposal_text: text" in section
    assert '["char", "proposal"]' in section


# ─── each edit builds its proposal and goes through the confirm step ─────────


def test_bind_builds_the_proposal_and_confirms(keys: Keys, tmp_path: Path) -> None:
    before = (keys.flavor / CHAR_BINDS).read_bytes()
    steps = [
        {"kb_click": "kb-layer-ctrl"},
        {"kb_key": "CTRL-F11"},
        {"kb_set": "kb-command", "value": "JUMP"},
        {"kb_click": "kb-bind"},
        {"kb_click": "kb-review"},
        {"kb_click": "kb-confirm"},
    ]
    out = _drive(keys, tmp_path / "node", steps)
    _, _, picked, _, bound, planned, confirmed = out["steps"]
    assert picked["edit"]["hidden"] is False and picked["edit"]["title"] == "CTRL-F11"
    assert picked["edit"]["now"] == "Now: nothing on this key."
    assert {k["key"]: k for k in picked["map"]}["CTRL-F11"]["pressed"] == "true"
    assert bound["changes"] == ["Bind CTRL-F11 to Jump (Movement Keys) (JUMP)"]
    assert bound["review"] is True and _bodies(bound) == []
    marked = {k["key"]: k for k in bound["map"]}["CTRL-F11"]
    assert "kb-changed" in marked["cls"] and marked["what"] == "\u2192 Jump (Movement Keys) (JUMP)"
    text = _proposal({"op": "bind", "key": "CTRL-F11", "command": "JUMP"})
    _plans_then_confirms(keys, planned, confirmed, COACH, text)
    assert "CTRL-F11: no line in this file -> JUMP" in planned["confirm"]["plan"]
    assert (keys.flavor / CHAR_BINDS).read_bytes() == before + b"bind CTRL-F11 JUMP\r\n"
    # The keys are read again: the map shows the new binding.
    redrawn = {k["key"]: k for k in confirmed["map"]}["CTRL-F11"]
    assert redrawn["cls"] == "kb-key kb-game" and redrawn["what"] == "Jump"


def test_unbind_builds_the_proposal_and_confirms(keys: Keys, tmp_path: Path) -> None:
    before = (keys.flavor / CHAR_BINDS).read_bytes()
    steps = [
        {"kb_key": "Q"},
        {"kb_click": "kb-unbind"},
        {"kb_click": "kb-review"},
        {"kb_click": "kb-confirm"},
    ]
    out = _drive(keys, tmp_path / "node", steps)
    _, picked, unbound, planned, confirmed = out["steps"]
    assert picked["edit"]["unbind"] is True
    assert picked["edit"]["now"].startswith("Now: Curse of Exhaustion (MULTIACTIONBAR1BUTTON1)")
    assert unbound["changes"] == ["Unbind Q"]
    _plans_then_confirms(keys, planned, confirmed, COACH, _proposal({"op": "unbind", "key": "Q"}))
    after = (keys.flavor / CHAR_BINDS).read_bytes()
    assert after == before.replace(b"bind Q MULTIACTIONBAR1BUTTON1\r\n", b"bind Q NONE\r\n")
    assert {k["key"]: k for k in confirmed["map"]}["Q"]["cls"] == "kb-key kb-unbound"


def test_swap_builds_two_binds_and_confirms(keys: Keys, tmp_path: Path) -> None:
    before = (keys.flavor / CHAR_BINDS).read_bytes()
    steps = [
        {"kb_key": "Q"},
        {"kb_click": "kb-swap"},
        {"kb_key": "E"},
        {"kb_click": "kb-review"},
        {"kb_click": "kb-confirm"},
    ]
    out = _drive(keys, tmp_path / "node", steps)
    _, _, swapping, swapped, planned, confirmed = out["steps"]
    assert swapping["edit"]["swap"] == "true"
    assert swapping["act"] == "Pick the key to swap Q with."
    assert swapped["edit"]["swap"] == "false"
    assert swapped["changes"] == [
        "Bind Q to Action Bar 2 Button 3 (MULTIACTIONBAR1BUTTON3)",
        "Bind E to Action Bar 2 Button 1 (MULTIACTIONBAR1BUTTON1)",
    ]
    text = _proposal(
        {"op": "bind", "key": "Q", "command": "MULTIACTIONBAR1BUTTON3"},
        {"op": "bind", "key": "E", "command": "MULTIACTIONBAR1BUTTON1"},
    )
    _plans_then_confirms(keys, planned, confirmed, COACH, text)
    after = (keys.flavor / CHAR_BINDS).read_bytes()
    assert b"bind Q MULTIACTIONBAR1BUTTON3\r\n" in after
    assert b"bind E MULTIACTIONBAR1BUTTON1\r\n" in after
    assert len(after.splitlines()) == len(before.splitlines())
    mapped = {k["key"]: k for k in confirmed["map"]}
    assert mapped["Q"]["cls"] == "kb-key kb-macro" and mapped["E"]["cls"] == "kb-key kb-spell"


def test_macro_set_builds_the_proposal_and_confirms(keys: Keys, tmp_path: Path) -> None:
    before = (keys.flavor / CHAR_MACROS).read_bytes()
    steps = [
        {"kb_macro": "zz wowlab one", "action": "Edit"},
        {"kb_set": "kb-macro-body", "value": "/dance\n/sit"},
        {"kb_click": "kb-macro-save"},
        {"kb_click": "kb-review"},
        {"kb_click": "kb-confirm"},
    ]
    out = _drive(keys, tmp_path / "node", steps)
    _, editing, typed, saved, planned, confirmed = out["steps"]
    assert editing["macroEdit"]["hidden"] is False and editing["macroEdit"]["nameShown"] is False
    assert editing["macroEdit"]["title"] == "Edit the character macro \u201czz wowlab one\u201d"
    assert editing["macroEdit"]["count"] == "6 of 255 characters"
    assert typed["macroEdit"]["count"] == "11 of 255 characters" and typed["macroEdit"]["save"]
    assert saved["changes"] == ["Change the character macro \u201czz wowlab one\u201d"]
    one = next(m for m in saved["macros"] if m["name"] == "zz wowlab one")
    assert one["changed"] == "Your change: Change the character macro \u201czz wowlab one\u201d."
    text = _proposal({"op": "macro set", "scope": "character", "id": ONE, "body": "/dance\n/sit"})
    _plans_then_confirms(keys, planned, confirmed, FIX, text)
    after = (keys.flavor / CHAR_MACROS).read_bytes()
    assert after != before and b"/sit" in after


def test_macro_add_builds_the_proposal_and_confirms(keys: Keys, tmp_path: Path) -> None:
    steps = [
        {"kb_click": "kb-macro-new"},
        {"kb_set": "kb-macro-body", "value": "/cast Corruption"},
        {"kb_set": "kb-macro-name", "value": "lab new"},
        {"kb_click": "kb-macro-save"},
        {"kb_click": "kb-review"},
        {"kb_click": "kb-confirm"},
    ]
    out = _drive(keys, tmp_path / "node", steps)
    _, opened, unnamed, named, saved, planned, confirmed = out["steps"]
    assert opened["macroEdit"]["title"] == "New macro" and opened["macroEdit"]["nameShown"]
    # A new macro needs a name before it can be added.
    assert unnamed["macroEdit"]["save"] is False and named["macroEdit"]["save"] is True
    assert saved["changes"] == ["Add a new character macro \u201clab new\u201d"]
    text = _proposal(
        {"op": "macro add", "scope": "character", "name": "lab new", "body": "/cast Corruption"}
    )
    _plans_then_confirms(keys, planned, confirmed, FIX, text)
    assert b"lab new" in (keys.flavor / CHAR_MACROS).read_bytes()
    assert any(m["name"] == "lab new" for m in confirmed["macros"])


def test_macro_remove_builds_the_proposal_and_confirms(keys: Keys, tmp_path: Path) -> None:
    steps = [
        {"kb_macro": "zz wowlab one", "action": "Remove"},
        {"kb_click": "kb-review"},
        {"kb_click": "kb-confirm"},
    ]
    out = _drive(keys, tmp_path / "node", steps)
    _, removed, planned, confirmed = out["steps"]
    assert removed["changes"] == ["Remove the character macro \u201czz wowlab one\u201d"]
    text = _proposal({"op": "macro remove", "scope": "character", "id": ONE})
    _plans_then_confirms(keys, planned, confirmed, FIX, text)
    assert b"zz wowlab one" not in (keys.flavor / CHAR_MACROS).read_bytes()
    assert not any(m["name"] == "zz wowlab one" for m in confirmed["macros"])


def test_keys_and_macros_together_are_one_binds_coach_plan(keys: Keys, tmp_path: Path) -> None:
    steps = [
        {"kb_key": "Q"},
        {"kb_click": "kb-unbind"},
        {"kb_macro": "zz wowlab one", "action": "Remove"},
        {"kb_click": "kb-review"},
    ]
    out = _drive(keys, tmp_path / "node", steps)
    planned = out["steps"][-1]
    text = _proposal(
        {"op": "unbind", "key": "Q"}, {"op": "macro remove", "scope": "character", "id": ONE}
    )
    _, plan = _bodies(planned)
    assert plan == {"command": COACH, "params": {"proposal_text": text, **PARAMS}}
    assert planned["confirm"]["buttonHidden"] is False
    assert keys.history() == ()


# ─── the count, the check, and what the page refuses itself ──────────────────


def test_the_count_says_255_and_stops_a_longer_macro(keys: Keys, tmp_path: Path) -> None:
    steps = [
        {"kb_macro": "zz wowlab one", "action": "Edit"},
        {"kb_set": "kb-macro-body", "value": "x" * 255},
        {"kb_set": "kb-macro-body", "value": "x" * 256},
        {"kb_set": "kb-macro-body", "value": "\u00e9" * 200},
    ]
    out = _drive(keys, tmp_path / "node", steps)
    _, _, full, over, wide = out["steps"]
    assert full["macroEdit"]["count"] == "255 of 255 characters" and full["macroEdit"]["save"]
    assert over["macroEdit"]["count"] == "256 of 255 characters: 1 too many"
    assert over["macroEdit"]["countError"] is True and over["macroEdit"]["save"] is False
    # Characters, as `macros check` counts them; the bytes said when only they pass.
    assert wide["macroEdit"]["count"] == (
        "200 of 255 characters (400 bytes: too long if the game counts bytes, not yet confirmed)"
    )
    assert wide["macroEdit"]["save"] is True


def test_a_change_the_check_refuses_is_never_planned_constructed(
    keys: Keys, tmp_path: Path
) -> None:
    """A command typed with a quote and a line break stays one TOML string:
    the check reads one change and refuses its command; no plan runs."""
    hostile = 'JUMP"\n[[change]]\nop = "unbind"\nkey = "W'
    steps = [
        {"kb_key": "V"},
        {"kb_set": "kb-command", "value": hostile},
        {"kb_click": "kb-bind"},
        {"kb_click": "kb-review"},
    ]
    out = _drive(keys, tmp_path / "node", steps)
    reviewed = out["steps"][-1]
    text = _proposal({"op": "bind", "key": "V", "command": hostile})
    assert _bodies(reviewed) == [{"command": CHECK, "params": {"text": text, **PARAMS}}]
    assert reviewed["act"] == "The check refused these changes: 1 reason. Nothing is planned."
    assert reviewed["actRole"] == "alert"
    (reason,) = reviewed["reasons"]
    assert reason.startswith("Bind V to ") and ": command: " in reason
    assert reviewed["confirm"]["boxHidden"] is True
    assert keys.history() == ()


def test_changes_over_the_page_limit_are_not_sent_constructed(keys: Keys, tmp_path: Path) -> None:
    steps = [
        {"kb_key": "V"},
        {"kb_set": "kb-command", "value": "J" * 30001},
        {"kb_click": "kb-bind"},
        {"kb_click": "kb-review"},
    ]
    out = _drive(keys, tmp_path / "node", steps)
    reviewed = out["steps"][-1]
    assert _bodies(reviewed) == []
    assert reviewed["act"] == (
        "These changes are more than the page passes on at once (30000 bytes): make them in "
        "smaller batches."
    )


def test_a_change_back_to_the_files_is_no_change_and_remove_drops_one(
    keys: Keys, tmp_path: Path
) -> None:
    steps = [
        {"kb_key": "Q"},
        {"kb_set": "kb-command", "value": "MULTIACTIONBAR1BUTTON1"},
        {"kb_click": "kb-bind"},
        {"kb_click": "kb-unbind"},
        {"kb_click": "kb-clear"},
    ]
    out = _drive(keys, tmp_path / "node", steps)
    _, _, _, same, unbound, cleared = out["steps"]
    assert same["changes"] == [] and same["review"] is False
    assert unbound["changes"] == ["Unbind Q"]
    assert cleared["changes"] == [] and cleared["noneHidden"] is False


# ─── the server: the text is the plan's, and only text ───────────────────────


def test_a_confirm_with_other_text_than_the_plan_is_refused(keys: Keys) -> None:
    """The token is bound to the plan's argv, the proposal's text in it: a
    confirm that sends any other text is refused (403 `confirm`) and runs
    nothing; the planned text's confirm still writes."""
    text = _proposal({"op": "unbind", "key": "Q"})
    planned = _plan(keys.server, tuple(COACH), {"proposal_text": text, **PARAMS})
    assert planned["exit_code"] == 1, planned["stderr"]
    token = _token(planned)
    assert token is not None
    other = _proposal({"op": "unbind", "key": "E"})
    before = len(keys.argvs())
    assert _confirm(keys.server, tuple(COACH), token, {"proposal_text": other, **PARAMS}) == (
        403,
        {"error": "confirm"},
    )
    assert len(keys.argvs()) == before and keys.history() == ()
    # The token was spent by the refusal: a new plan, then its own confirm.
    token = _token(_plan(keys.server, tuple(COACH), {"proposal_text": text, **PARAMS}))
    assert token is not None
    status, done = _confirm(keys.server, tuple(COACH), token, {"proposal_text": text, **PARAMS})
    assert status == 200 and done["exit_code"] == 0, done["stderr"]
    assert len(keys.history()) == 1


def test_the_text_over_the_body_limit_is_refused_by_the_server_constructed(
    keys: Keys,
) -> None:
    text = _proposal({"op": "unbind", "key": "Q"}) + "#" * ui.MAX_BODY_BYTES
    status, payload = _post(keys.server, {"command": COACH, "params": {"proposal_text": text}})
    assert status == 413 and payload == {"error": "too_large"}
    assert keys.argvs() == []


@pytest.mark.parametrize("path", [COACH, FIX], ids=" ".join)
def test_apply_stays_refused_and_proposal_is_offered(keys: Keys, path: list[str]) -> None:
    status, payload = _post(keys.server, {"command": path, "params": {"apply": "/etc/hosts"}})
    assert (status, payload) == (403, {"error": "excluded"})
    listed = {tuple(c["path"]): c for c in _commands(keys.server)}[tuple(path)]
    params = {p["name"]: p for p in listed["params"]}
    assert params["proposal_text"]["refused"] is None
    assert params["apply"]["refused"] == "from the UI a proposal file is not read"
    assert listed["confirm"] == "declined"


def test_a_record_that_cannot_say_which_file_is_in_use_is_said_and_keys_are_not_edited(
    keys: Keys, tmp_path: Path
) -> None:
    """The 70888 capture's own schema-4 record has no binding set: the page
    says wowlab cannot tell, draws the record's keys, and offers no key edit
    (`binds coach` would refuse it); macros can still be edited."""
    shutil.copy2(CAPTURE / "forever" / CHAR_RECORD, keys.flavor / CHAR_RECORD)
    out = _drive(keys, tmp_path / "node", [{"kb_key": "Q"}])
    tab, picked = out["steps"]
    assert tab["inUse"].startswith("wowlab cannot tell whether this character uses its own key")
    assert tab["inUseError"] is True
    assert picked["edit"]["bind"] is False and picked["edit"]["swapOn"] is False
    assert picked["edit"]["unbind"] is False
    assert tab["newMacro"] is True


def test_the_bindings_file_in_use_is_named_on_the_page(keys: Keys, tmp_path: Path) -> None:
    out = _drive(keys, tmp_path / "node", [])
    (tab,) = out["steps"]
    assert tab["inUse"] == (
        "Keys as this character's own bindings file has them, the file the game loads for it."
    )
    assert tab["inUseError"] is False
