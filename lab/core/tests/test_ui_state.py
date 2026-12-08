"""The desired-state card on the Characters home of `wowlab ui` (M25-37).

The home runs `state plan` once, after the cards' gains, with no parameter:
the server's child reads every desired-state file in wowlab's data folder
(the page never names a path; `state import --out` and `state plan --file`
are refused from the UI). The card counts what differs and lists the first
few settings in words.

The page is driven under Node with the harness of `test_ui_home.py`, fed
what the real CLI printed through the real server. The install is that
module's two captures side by side (`constructed`, L8); the desired-state
file is the one the real `state import` wrote for the launch client's
warlock (`fixtures/macos-70888/`, through the server, into the redirected
home's data folder), edited as labelled to make it differ. Nothing reads or
writes a real install.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import test_ui_account as hub_tab
import test_ui_home as home_tab
from test_ui_explorer import _run, _script, _send

both = hub_tab.both
home = hub_tab.home
server = hub_tab.server
no_env_flavor = hub_tab.no_env_flavor

FOREVER = hub_tab.FOREVER
WARLOCK = hub_tab.WARLOCK
ACCOUNT = hub_tab.ACCOUNT
LAUNCH_ACCOUNT = hub_tab.LAUNCH_ACCOUNT
PLAN = ["state", "plan"]

_VIEW = r"""
function stateView() {
  const card = ids["home-state"];
  return {
    cls: card.className,
    title: ids["home-state-title"].textContent,
    detail: ids["home-state-detail"].textContent,
    items: ids["home-state-list"].children.map((li) => li.textContent),
    text: card.textContent,
  };
}
"""

_STEPS = r"""
      } else if (step.state !== undefined) {
        out.steps.push({ state: stateView() });
"""


def _harness() -> str:
    text = home_tab._harness()
    assert text.count(hub_tab._ANCHOR) == 1 and text.count(hub_tab._VIEW_ANCHOR) == 1
    text = text.replace(hub_tab._VIEW_ANCHOR, _VIEW + hub_tab._VIEW_ANCHOR, 1)
    return text.replace(hub_tab._ANCHOR, _STEPS.lstrip("\n") + hub_tab._ANCHOR, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = hub_tab._harness
    hub_tab._harness = _harness
    try:
        return hub_tab._drive(folder, scenario)
    finally:
        hub_tab._harness = original


def _import(server: Any) -> Path:
    params = {"character": WARLOCK, "account": LAUNCH_ACCOUNT, "flavor": FOREVER}
    run = hub_tab._run_of(server, ["state", "import"], params)
    assert run["exit_code"] == 0, run["stderr"]
    return Path(json.loads(run["stdout"])["file"])


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new), encoding="utf-8")


def _scenario(server: Any) -> dict[str, Any]:
    scenario = home_tab._scenario(server, [{"state": True}])
    run = hub_tab._run_of(server, PLAN, {})
    assert run["exit_code"] == 0, run["stderr"]
    scenario["runs"].append(run)
    return scenario


def _state(tmp_path: Path, scenario: dict[str, Any]) -> tuple[dict[str, Any], list[Any]]:
    out = _drive(tmp_path / "node", scenario)
    bodies = [r["body"] for r in out["requests"] if r["body"] is not None]
    return out["steps"][0]["state"], bodies


def test_the_card_shows_the_drift_of_the_desired_state_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    path = _import(server)
    _edit(path, '"farclip" = "8000"', '"farclip" = "6000"')
    _edit(path, '"Q" = "MULTIACTIONBAR1BUTTON1"', '"Q" = "JUMP"')
    state, bodies = _state(tmp_path, _scenario(server))
    assert "status-warn" in state["cls"].split()
    assert state["title"] == "2 settings differ from your desired state"
    assert state["detail"] == "For Sandgraal-Rizzen."
    assert state["items"] == [
        "Sandgraal-Rizzen: CVar farclip is “8000”, the file wants “6000”",
        "Sandgraal-Rizzen: key Q is “MULTIACTIONBAR1BUTTON1”, the file wants “JUMP”",
    ]
    # One run, with no parameter: the page names no file, flavor or account.
    plans = [b for b in bodies if b["command"] == PLAN]
    assert plans == [{"command": PLAN, "params": {}}]
    # Read after the other home reads, so it takes no run slot beside them.
    assert bodies[-1] == {"command": PLAN, "params": {}}
    # No folder, account or path of wowlab's on the card.
    for word in (FOREVER, ACCOUNT, LAUNCH_ACCOUNT, "1/", str(path), ".toml", "WTF"):
        assert word not in state["text"], word


def test_the_card_says_when_the_settings_match_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    _import(server)
    state, _ = _state(tmp_path, _scenario(server))
    assert "status-ok" in state["cls"].split()
    assert state["title"] == "Your settings match your desired state"
    assert state["items"] == []


def test_the_card_offers_import_when_no_file_is_kept_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    state, _ = _state(tmp_path, _scenario(server))
    assert "status-wait" in state["cls"].split()
    assert state["title"] == "No desired state kept yet"
    assert "wowlab state import --character <name>" in state["detail"]


def test_a_long_drift_lists_five_and_points_at_the_command_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    path = _import(server)
    text = path.read_text(encoding="utf-8")
    text = text.replace(
        "[cvars]\n", "[cvars]\n" + "".join(f'"wanted{i}" = "1"\n' for i in range(7))
    )
    path.write_text(text, encoding="utf-8")
    state, _ = _state(tmp_path, _scenario(server))
    assert state["title"] == "7 settings differ from your desired state"
    assert len(state["items"]) == 5
    assert state["items"][0] == "Sandgraal-Rizzen: CVar wanted0 is not set, the file wants “1”"
    assert state["detail"].endswith("wowlab state plan lists everything.")


def test_a_value_is_shown_visibly_and_cut_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    path = _import(server)
    long = "x" * 80
    _edit(path, "[cvars]\n", f'[cvars]\n"rlo" = "a\\u202Eb"\n"long" = "{long}"\n')
    state, _ = _state(tmp_path, _scenario(server))
    assert chr(0x202E) not in state["text"]
    assert state["items"][0].endswith("the file wants “a⟨U+202E⟩b”")
    assert state["items"][1].endswith("the file wants “" + "x" * 60 + "…”")


def test_a_failed_plan_says_so_without_its_text_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = home_tab._scenario(server, [{"state": True}])
    scenario["runs"].append(
        {
            "command": PLAN,
            "params": {},
            "stdout": "",
            "exit_code": 1,
            "stderr": "wowlab: /secret/path",
        }
    )
    state, _ = _state(tmp_path, scenario)
    assert "status-warn" in state["cls"].split()
    assert state["title"] == "wowlab could not check your desired state"
    assert "/secret/path" not in state["text"]


def test_the_ui_never_names_a_path_for_state(server: Any, both: Path, tmp_path: Path) -> None:
    listed = _send(server, "GET", "/api/commands").json()
    offered = {tuple(c["path"]): c for c in listed["commands"]}
    for path, name in ((("state", "import"), "out"), (("state", "plan"), "file")):
        params = {p["name"]: p for p in offered[path]["params"]}
        assert params[name]["refused"], (path, name)
    out = tmp_path / "elsewhere.toml"
    refused = _run(
        server, ["state", "import"], {"character": WARLOCK, "flavor": FOREVER, "out": str(out)}
    )
    assert refused.status == 403
    assert not out.exists()
    assert _run(server, PLAN, {"file": str(out)}).status == 403
    # The page itself runs `state plan` only, from the literal array.
    assert 'runJson(["state", "plan"], {}, false, true)' in _script()
    assert '"state", "import"' not in _script()
