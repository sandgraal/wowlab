"""Installing the wowlab addon from a dialog on the roster (M25-02).

The missing card's "Install the wowlab addon" opens a dialog in place: it
reads the install's flavor folders from `install show --json`, asks which
game only when there are several, shows `addon install`'s plan (the folder,
each file, whether a copy is replaced), says plainly when the game is
running, installs through the server's confirm step (the page never sends
a yes of its own), and offers Undo, which goes through the same step with
the `--expect` pin the server reads from `undo`'s plan.

CONSTRUCTED INPUT: the install is the captured `fixtures/macos/` copied
into `tmp_path` by `test_ui_confirm._install`, with, for the two-flavor
tests, a second flavor folder made from it (constructed). The page runs
under Node with the stand-in DOM of `test_ui_character.py` (HTML sinks
throw; navigation and attributes outside a closed set are trapped), and
every run it asks for goes to the real server and the real CLI through the
shim of `test_ui_confirm_writes.py`'s kind: the user data directory is in
`tmp_path`, each argv is logged, and the process table is empty, or, for
the client-running tests, holds one constructed process named like the
game. Nothing reads or writes a real install.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_ui_character as char_tab
from test_ui_confirm import FLAVOR, SECOND, _commands, _install
from test_ui_explorer import _node, _page_ids

from wowlab_core import install, ui

_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
INSTALL = ["addon", "install"]
UNDO = ["undo"]
RUNNING = "Close World of Warcraft first; wowlab never writes while it runs."
TOC = Path("Interface") / "AddOns" / "WowLab" / "WowLab.toc"

# The CLI as the server runs it, its user data directory in `tmp_path` and
# each argv logged; the process table empty, or with `running`, one
# constructed process the write gate takes for the game.
_SHIM = """\
import json, sys, pathlib
data = pathlib.Path(sys.argv.pop(1))
log = pathlib.Path(sys.argv.pop(1))
mode = sys.argv.pop(1)
running = mode == "running"
with log.open("a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
import platformdirs, psutil
platformdirs.user_data_path = lambda *a, **k: data
class _Game:
    pid = 4242
    def name(self): return "World of Warcraft"
    def exe(self): return "/constructed/World of Warcraft"
    def cmdline(self): return ["/constructed/World of Warcraft"]
    def status(self): return "running"
def _processes(*a, **k):
    if mode == "unknown":
        raise RuntimeError("constructed: the process table cannot be read")
    return iter([_Game()] if running else [])
psutil.process_iter = _processes
from wowlab_core.cli import app
app(prog_name="wowlab", args=sys.argv[1:])
"""


class Served:
    """The server over the real CLI on a constructed install."""

    def __init__(self, server: ui.UiServer, root: Path, log: Path) -> None:
        self.server = server
        self.root = root
        self.log = log

    def argvs(self) -> list[list[str]]:
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]


def _versioned(root: Path) -> None:
    """The second flavor's product gets a .build.info row (constructed): a
    copy of the captured flavor's own row under its product code, so the
    plan can derive its interface version."""
    info = root / ".build.info"
    lines = info.read_bytes().split(b"\n")
    [row] = [line for line in lines if line.endswith(b"|wow_classic_beta")]
    copy = row[: -len(b"wow_classic_beta")] + b"wow_constructed"
    lines.insert(lines.index(row) + 1, copy)
    info.write_bytes(b"\n".join(lines))


@pytest.fixture
def serve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.delenv(install.ENV_FLAVOR, raising=False)
    made: list[ui.UiServer] = []

    def build(*, second: bool = False, running: bool = False, unknown: bool = False) -> Served:
        folder = tmp_path / f"m25-02-{len(made)}"
        folder.mkdir()
        root = _install(folder, second=second)
        if second:
            _versioned(root)
        monkeypatch.setenv(install.ENV_ROOT, str(root))
        log = folder / "m25-02-argv.jsonl"
        argv = [
            sys.executable,
            "-c",
            _SHIM,
            str(folder / "userdata"),
            str(log),
            "running" if running else "unknown" if unknown else "closed",
        ]
        server = ui.make_server(wowlab_argv=argv, timeout_s=120)
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        made.append(server)
        return Served(server, root, log)

    yield build
    for server in made:
        server.shutdown()
        server.server_close()


# ─── the page, under Node, over the real server ──────────────────────────────

_VIEW = r"""
const realFetch = fetch;
let inflight = 0;
// Every run goes to the real server; anything else is the stand-in's.
const standIn = ctx.fetch;
ctx.fetch = async (url, opts) => {
  if (!String(url).startsWith("/api/run")) return standIn(url, opts);
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  requests.push({ url: String(url), body: body });
  inflight += 1;
  try {
    const headers = Object.assign({}, opts.headers || {}, { "X-Wowlab-Session": scenario.addon_token });
    const reply = await realFetch(scenario.addon_server + String(url), { method: "POST", headers: headers, body: opts.body });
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
function addonView() {
  const t = (id) => ids[id].textContent;
  const active = documentStub.activeElement;
  return {
    hidden: ids["addon-dialog"].hidden,
    status: t("addon-dialog-status"),
    statusRole: ids["addon-dialog-status"].getAttribute("role"),
    flavorHidden: ids["addon-dialog-flavor-box"].hidden,
    flavors: ids["addon-dialog-flavor"].children.map((o) => [o.value, o.textContent]),
    flavor: ids["addon-dialog-flavor"].value,
    planHidden: ids["addon-dialog-plan"].hidden,
    where: t("addon-dialog-where"),
    files: ids["addon-dialog-files"].children.map((li) => li.textContent),
    install: { hidden: ids["addon-dialog-install"].hidden, disabled: ids["addon-dialog-install"].disabled },
    undo: { hidden: ids["addon-dialog-undo"].hidden, text: t("addon-dialog-undo") },
    againHidden: ids["addon-dialog-again"].hidden,
    active: active ? (active.id || active.className) : null,
  };
}
"""

_STEPS = r"""
      } else if (step.addon_open !== undefined) {
        let button = null;
        for (let i = 0; i < 50 && !button; i++) {
          await settle();
          button = ids["char-cards"].all().find((e) => e.tagName === "button" && has(e, "link-button"));
        }
        if (!button) { out.steps.push({ missing: "the install button" }); continue; }
        const before = requests.length;
        button.fire("click"); await settle();
        out.steps.push({ addon: addonView(), newRequests: requests.slice(before) });
      } else if (step.addon_click !== undefined) {
        const before = requests.length;
        ids[step.addon_click].fire("click"); await settle();
        out.steps.push({ addon: addonView(), newRequests: requests.slice(before) });
      } else if (step.addon_pick !== undefined) {
        const before = requests.length;
        ids["addon-dialog-flavor"].value = step.addon_pick;
        ids["addon-dialog-flavor"].fire("change"); await settle();
        out.steps.push({ addon: addonView(), newRequests: requests.slice(before) });
      } else if (step.addon_exists !== undefined) {
        out.steps.push({ exists: fs.existsSync(step.addon_exists) });
      } else if (step.addon_escape !== undefined) {
        ids["addon-dialog"].dispatchEvent({ type: "keydown", key: "Escape" }); await settle();
        out.steps.push({ addon: addonView() });
      } else if (step.commands_run !== undefined) {
        // The Commands tab, as a player would use it for the same thing.
        await settle();
        const before = requests.length;
        const pick = ids.commands.all().find((b) => b.tagName === "button" && b.textContent === step.commands_run);
        pick.fire("click"); await settle();
        for (const [name, value] of Object.entries(step.fill || {})) ids.fields.all().find((e) => e.id === "param-" + name).value = value;
        ids.run.fire("click"); await settle();
        out.steps.push({ newRequests: requests.slice(before) });
"""


def _harness() -> str:
    text = char_tab._harness()
    view_anchor = "vm.createContext(ctx);\n"
    step_anchor = "      } else if (step.preview !== undefined) {\n"
    assert text.count(view_anchor) == 1 and text.count(step_anchor) == 1
    text = text.replace(view_anchor, _VIEW + view_anchor, 1)
    return text.replace(step_anchor, _STEPS.lstrip("\n") + step_anchor, 1)


def _drive(served: Served, folder: Path, steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    folder.mkdir(parents=True, exist_ok=True)
    scenario = {
        "ids": _page_ids(),
        "sep": os.sep,
        "commands": {"commands": _commands(served.server), "home": "", "sep": os.sep},
        "first_flavor": FLAVOR,
        "trees": {},
        "explains": {},
        "runs": [],
        "held": [],
        "steps": steps,
        "addon_server": f"http://127.0.0.1:{served.server.port}",
        "addon_token": served.server.token,
        "outcomes": {
            str(code): ui._outcome(ui._Run(code, [], [], False, False), None) for code in range(4)
        },
    }
    harness = folder / "m25-02-harness.js"
    harness.write_text(_harness(), encoding="utf-8")
    data = folder / "m25-02-scenario.json"
    data.write_text(json.dumps(scenario), encoding="utf-8")
    done = subprocess.run(
        [_node(), str(harness), str(_TEMPLATES / "page.js"), str(data)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=600,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    out: dict[str, Any] = json.loads(done.stdout)
    assert "error" not in out, out["error"]
    assert not out["traps"], out["traps"]
    result: list[dict[str, Any]] = out["steps"]
    assert not any("missing" in s for s in result), result
    return result


def _bodies(step: dict[str, Any]) -> list[dict[str, Any]]:
    return [r["body"] for r in step["newRequests"] if r["body"] is not None]


def _addon_runs(step: dict[str, Any]) -> list[dict[str, Any]]:
    return [b for b in _bodies(step) if b["command"] in (INSTALL, UNDO)]


def _no_yes(bodies: list[dict[str, Any]]) -> None:
    """The page never says yes itself: no parameter of that name, none
    that skips the plan, and no pin of its own."""
    for body in bodies:
        assert not {"yes", "dry_run", "expect"} & set(body["params"]), body


# ─── one flavor ──────────────────────────────────────────────────────────────


def test_one_flavor_plans_installs_and_undoes_in_place_constructed(
    serve: Any, tmp_path: Path
) -> None:
    served = serve()
    toc = served.root / FLAVOR / TOC
    assert not toc.exists()
    there = {"addon_exists": str(toc)}
    opened, after_plan, installed, after_install, planned_undo, after_undo_plan, undone = _drive(
        served,
        tmp_path / "node",
        [
            {"addon_open": True},
            there,
            {"addon_click": "addon-dialog-install"},
            there,
            {"addon_click": "addon-dialog-undo"},
            there,
            {"addon_click": "addon-dialog-undo"},
        ],
    )
    view = opened["addon"]
    assert view["hidden"] is False
    # One flavor: nothing to ask.
    assert view["flavorHidden"] is True
    assert [b["command"] for b in _bodies(opened)] == [["install", "show"], INSTALL]
    plan_body = _addon_runs(opened)[0]
    assert plan_body == {"command": INSTALL, "params": {"name": "lab"}}
    # The plan: the folder, each file new, and nothing there yet.
    assert view["planHidden"] is False
    folder = str(served.root / FLAVOR / "Interface" / "AddOns" / "WowLab")
    assert view["where"] == f"Into {folder}. Nothing is there yet."
    assert "WowLab.toc (new)" in view["files"]
    assert all(f.endswith(" (new)") for f in view["files"])
    assert view["install"] == {"hidden": False, "disabled": False}
    assert view["undo"]["hidden"] is True
    assert view["active"] == "addon-dialog-plan-heading"
    assert after_plan == {"exists": False}  # the plan changed nothing

    # Install: the plan's own parameters and the server's token.
    [confirm_body] = _addon_runs(installed)
    assert confirm_body["params"] == plan_body["params"]
    assert isinstance(confirm_body.get("confirm"), str) and confirm_body["confirm"]
    assert installed["addon"]["status"].startswith("Installed."), installed["addon"]
    assert installed["addon"]["install"]["hidden"] is True
    assert installed["addon"]["undo"] == {"hidden": False, "text": "Undo"}
    assert after_install == {"exists": True}

    # Undo: its plan first, then Confirm undo with the server's pin.
    [undo_plan] = _addon_runs(planned_undo)
    assert undo_plan == {"command": UNDO, "params": {}}
    assert planned_undo["addon"]["undo"]["text"] == "Confirm undo"
    assert after_undo_plan == {"exists": True}
    [undo_confirm] = _addon_runs(undone)
    assert undo_confirm["command"] == UNDO and isinstance(undo_confirm.get("confirm"), str)
    assert undone["addon"]["status"] == "Undone: the addon folder is as it was before this install."
    assert undone["addon"]["undo"]["hidden"] is True
    assert not toc.exists()

    _no_yes([*_addon_runs(opened), confirm_body, undo_plan, undo_confirm])
    # The CLI's argvs: the plans without a yes, each confirmed run with one,
    # and the undo pinned to the install's own record.
    argvs = [a for a in served.argvs() if a[:2] == INSTALL or a[:1] == UNDO]
    plan_argv, install_argv, undo_plan_argv, undo_argv = argvs
    assert "--dry-run" in plan_argv and "--yes" not in plan_argv
    assert install_argv.count("--yes") == 1 and "--dry-run" not in install_argv
    assert "--yes" not in undo_plan_argv
    assert undo_argv.count("--yes") == 1
    assert any(a.startswith("--expect=") for a in undo_argv)


def test_the_dialog_runs_what_the_commands_tab_runs_constructed(serve: Any, tmp_path: Path) -> None:
    served = serve()
    commands, opened = _drive(
        served,
        tmp_path / "node",
        [{"commands_run": "addon install", "fill": {"name": "lab"}}, {"addon_open": True}],
    )
    [from_commands] = _addon_runs(commands)
    [from_dialog] = _addon_runs(opened)
    assert from_dialog == from_commands
    argvs = [a for a in served.argvs() if a[:2] == INSTALL]
    assert len(argvs) == 2 and argvs[0] == argvs[1]


def test_an_installed_addon_says_so_and_offers_nothing_constructed(
    serve: Any, tmp_path: Path
) -> None:
    served = serve()
    first, _, again = _drive(
        served,
        tmp_path / "node",
        [
            {"addon_open": True},
            {"addon_click": "addon-dialog-install"},
            {"addon_open": True},
        ],
    )
    assert first["addon"]["install"]["hidden"] is False
    view = again["addon"]
    assert view["status"] == (
        "The wowlab addon is already installed here and up to date: nothing to do."
    )
    assert view["where"].startswith("Already in ")
    assert all(f.endswith(" (unchanged)") for f in view["files"])
    assert view["install"]["hidden"] is True


def test_a_copy_there_is_replaced_and_said_constructed(serve: Any, tmp_path: Path) -> None:
    """An older copy (its TOC edited, constructed): the plan says a copy is
    there and the TOC is the file replaced."""
    served = serve()
    _drive(
        served, tmp_path / "first", [{"addon_open": True}, {"addon_click": "addon-dialog-install"}]
    )
    toc = served.root / FLAVOR / TOC
    toc.write_bytes(toc.read_bytes() + b"\n## X-Constructed: older\n")
    (step,) = _drive(served, tmp_path / "second", [{"addon_open": True}])
    view = step["addon"]
    assert view["where"].endswith(" A copy is already there: installing replaces it.")
    assert "WowLab.toc (replaced)" in view["files"]
    assert view["install"]["hidden"] is False


# ─── two flavors ─────────────────────────────────────────────────────────────


def test_two_flavors_ask_which_game_and_plan_for_the_one_picked_constructed(
    serve: Any, tmp_path: Path
) -> None:
    served = serve(second=True)
    opened, picked, installed = _drive(
        served,
        tmp_path / "node",
        [
            {"addon_open": True},
            {"addon_pick": SECOND},
            {"addon_click": "addon-dialog-install"},
        ],
    )
    view = opened["addon"]
    assert view["flavorHidden"] is False
    assert [value for value, _ in view["flavors"]] == sorted([FLAVOR, SECOND])
    # The header's game when it has one, else the first.
    first = view["flavor"]
    assert first in (FLAVOR, SECOND)
    assert _addon_runs(opened) == [{"command": INSTALL, "params": {"name": "lab", "flavor": first}}]
    assert str(served.root / first) in view["where"], view
    assert _addon_runs(picked) == [
        {"command": INSTALL, "params": {"name": "lab", "flavor": SECOND}}
    ]
    assert str(served.root / SECOND) in picked["addon"]["where"], picked["addon"]
    assert picked["addon"]["install"]["hidden"] is False
    [confirm_body] = _addon_runs(installed)
    assert confirm_body["params"] == {"name": "lab", "flavor": SECOND}
    assert (served.root / SECOND / TOC).is_file()
    assert not (served.root / FLAVOR / TOC).exists()


# ─── the client running ──────────────────────────────────────────────────────


def test_the_game_running_is_said_plainly_and_nothing_is_offered_constructed(
    serve: Any, tmp_path: Path
) -> None:
    served = serve(running=True)
    opened, again = _drive(
        served, tmp_path / "node", [{"addon_open": True}, {"addon_click": "addon-dialog-again"}]
    )
    for step in (opened, again):
        view = step["addon"]
        assert view["status"] == RUNNING
        assert view["statusRole"] == "alert"
        assert view["install"]["hidden"] is True
        assert view["againHidden"] is False
        assert view["planHidden"] is True
    assert _addon_runs(again) == [{"command": INSTALL, "params": {"name": "lab"}}]
    assert not (served.root / FLAVOR / TOC).exists()


def test_a_game_wowlab_cannot_check_keeps_the_clis_own_words_constructed(
    serve: Any, tmp_path: Path
) -> None:
    """The process table cannot be read (constructed): the refusal is the
    same kind, but wowlab did not see the game, so the CLI's words, which
    say it could not tell, are shown rather than "Close World of Warcraft"."""
    served = serve(unknown=True)
    (opened,) = _drive(served, tmp_path / "node", [{"addon_open": True}])
    view = opened["addon"]
    assert view["status"] != RUNNING
    assert "could not tell whether the client is running" in view["status"], view
    assert view["statusRole"] == "alert"
    assert view["install"]["hidden"] is True and view["againHidden"] is False
    assert not (served.root / FLAVOR / TOC).exists()


def test_close_and_escape_hide_the_dialog_and_give_focus_back_constructed(
    serve: Any, tmp_path: Path
) -> None:
    served = serve()
    _, closed, _, escaped = _drive(
        served,
        tmp_path / "node",
        [
            {"addon_open": True},
            {"addon_click": "addon-dialog-close"},
            {"addon_open": True},
            {"addon_escape": True},
        ],
    )
    for view in (closed["addon"], escaped["addon"]):
        assert view["hidden"] is True
        assert view["active"] == "link-button"


# ─── what the page holds ─────────────────────────────────────────────────────


def _section() -> str:
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    start = script.index("// ─── installing the wowlab addon from the roster (M25-02)")
    return script[start : script.index("// ─── the result: a generic JSON tree", start)]


def test_the_dialog_writes_only_through_the_confirm_step() -> None:
    body = _section()
    assert body.count("postRun(") == 4
    assert body.count("postRun({ command: ADDON_INSTALL, params: params })") == 1
    assert (
        body.count("postRun({ command: ADDON_INSTALL, params: plan.params, confirm: plan.token })")
        == 1
    )
    assert body.count("postRun({ command: ADDON_UNDO, params: {} })") == 1
    assert body.count("postRun({ command: ADDON_UNDO, params: {}, confirm: plan.token })") == 1
    for word in ("--yes", "yes:", "expect:", "dry_run:", "innerHTML", "fetch(", "setAttribute"):
        assert word not in body, word
