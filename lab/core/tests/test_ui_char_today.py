"""The Today strip, the note and Save a copy on the character page (M25-15).

Two kinds of test, none touching a real install:

- The server, against the real CLI through `test_ui_confirm`'s shim (user
  data directory in `tmp_path`, no client running), on the Forever launch
  client's capture (`macos-70888/`) copied into `tmp_path`: `char note set`
  and `clear` are in the confirm step (a plan run with `--dry-run`, a
  token, a confirmed run with `--yes`) and write only `notes.json`; the
  note round-trips through the page's own route; Save a copy's run is
  `profile save NAME --subtree <the character's folder>` as the Commands
  tab would build it from the same parameters, and writes only wowlab's
  store.
- The page, under Node with the Character tab's harness (`test_ui_links`'s,
  which answers a plan run and its confirmed run apart), fed what the real
  CLI printed for the M15-01 capture, with `char gear`'s `today` replaced:
  each item present and absent. The Today values, the notes and the
  profile report are `constructed`.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_ui_dressing as dress
import test_ui_explorer as first_stage
import test_ui_links as links_tab
import typer
from test_ui_character import _STEP_ANCHOR, _VIEW_ANCHOR, _report, _scenario, _set_report
from test_ui_confirm import _SHIM, _confirm, _plan, _serving, _token
from test_ui_explorer import FLAVOR, _node

from wowlab_core import cli, install, ui

home = first_stage.home
server = first_stage.server
forever = dress.forever

_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
LAUNCH_FLAVOR = "_forever_"  # macos-70888's provenance row; tests may name it (L6)
SET = ("char", "note", "set")
CLEAR = ("char", "note", "clear")
SAVE = ("profile", "save")
NOTE = "Farm the cloak\nthen bank <b>x</b>"  # constructed; markup is only text
SUBTREE = f"WTF/Account/{dress.ACCOUNT}/{dress.SANGRAAL}"
# The page's clock, fixed (the harness's `Date` with no argument): 2026-12-07 09:05:30 local.
NAME = "Sangraal-Sett-20261207-090530"


# ─── the server ──────────────────────────────────────────────────────────────


def _tree() -> Any:
    return ui._read_tree(typer.main.get_command(cli.app))


@pytest.fixture
def real_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[ui.UiServer, Path, Path]]:
    monkeypatch.delenv(install.ENV_ROOT, raising=False)
    data = tmp_path / "m25-15-userdata"
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(FIXTURES / "macos-70888" / ".build.info", root / ".build.info")
    shutil.copytree(FIXTURES / "macos-70888" / "forever", root / LAUNCH_FLAVOR)
    with _serving(wowlab_argv=[sys.executable, "-c", _SHIM, str(data)]) as served:
        yield served, data, root


def _state(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_the_note_goes_through_the_confirm_step_and_round_trips(
    real_cli: tuple[ui.UiServer, Path, Path],
) -> None:
    served, data, root = real_cli
    before = _state(root)
    who: dict[str, object] = {"root": str(root), "character": "1/Sandgraal-Rizzen"}
    params = {**who, "text": NOTE}
    plan = _plan(served, SET, params)
    assert plan["exit_code"] == 0, plan["stderr"]
    report = json.loads(plan["stdout"])
    assert report["dry_run"] is True and report["changed"] is True
    assert plan["confirm"]["plan_lines"] == report["plan_lines"]
    assert not (data / "notes.json").exists()
    token = _token(plan)
    assert token is not None
    status, done = _confirm(served, SET, token, params)
    assert status == 200 and done["exit_code"] == 0, done
    assert json.loads(done["stdout"])["note"]["text"] == NOTE
    # The token is spent.
    status, _again = _confirm(served, SET, token, params)
    assert status == 403
    # Read back as the page reads it: `char gear`'s `today.note`.
    gear = _plan(served, ("char", "gear"), dict(who))
    assert json.loads(gear["stdout"])["today"]["note"]["text"] == NOTE
    shown = _plan(served, ("char", "note", "show"), dict(who))
    assert json.loads(shown["stdout"])["note"]["text"] == NOTE
    # Clear, the same way.
    plan = _plan(served, CLEAR, dict(who))
    token = _token(plan)
    assert token is not None
    status, done = _confirm(served, CLEAR, token, dict(who))
    assert status == 200 and json.loads(done["stdout"])["note"] is None
    assert json.loads((data / "notes.json").read_text(encoding="ascii"))["characters"] == []
    assert _state(root) == before


def test_the_note_commands_are_in_the_confirm_step_with_their_own_killed_note() -> None:
    leaves = _tree()
    for path in (SET, CLEAR):
        assert leaves[path].confirm == "dry_run", path
        assert path in ui._STORE_ONLY and path in ui._NOTES_ONLY
    assert leaves[("char", "note", "show")].confirm is None
    assert "notes" in ui._KILLED_NOTES_NOTE and "[verify]" not in ui._KILLED_NOTES_NOTE


def test_save_a_copy_runs_profile_save_as_the_commands_tab_would(
    real_cli: tuple[ui.UiServer, Path, Path],
) -> None:
    served, _data, root = real_cli
    before = _state(root)
    gear = _plan(served, ("char", "gear"), {"root": str(root), "character": "1/Sandgraal-Rizzen"})
    backup = json.loads(gear["stdout"])["today"]["backup"]
    subtree = "WTF/Account/LABACCOUNTA/1/Sandgraal-Rizzen"
    assert backup["subtree"] == subtree and backup["name_stem"] == "Sandgraal-Rizzen"
    assert backup["folders"] == ["SavedVariables"] and "macros-cache.txt" in backup["files"]
    name = backup["name_stem"] + "-20261207-090530"
    params: dict[str, object] = {"root": str(root), "name": name, "subtree": [subtree]}
    # The argv the Commands tab builds from these parameters: no --yes, no
    # confirm step; the server runs it as it is.
    leaf = _tree()[SAVE]
    assert leaf.confirm is None and leaf.excluded is None
    assert ui._build_argv(leaf, params) == [
        "profile", "save", f"--subtree={subtree}", f"--root={root}", "--json", "--", name,
    ]  # fmt: skip
    done = _plan(served, SAVE, params)
    assert done["exit_code"] == 0, done["stderr"]
    report = json.loads(done["stdout"])
    assert report["profile"]["name"] == name and report["profile"]["files"] > 0
    assert all(s.endswith(subtree) for s in report["subtrees"]), report["subtrees"]
    # What the page says the copy holds is what it holds: the folder's files
    # and its SavedVariables, less the lab-addon's record.
    held = {e["path"].split(subtree + "/", 1)[-1] for e in report["entries"] if e["kind"] == "file"}
    assert set(backup["files"]) <= held
    assert any(h.startswith("SavedVariables/") for h in held)
    assert not any(h.endswith("WowLab.lua") for h in held)
    assert _state(root) == before


# ─── the page ────────────────────────────────────────────────────────────────

_TODAY_VIEW = r"""
// The page's clock, fixed for a test: `new Date()` is 2026-12-07 09:05:30 local.
{
  const RealDate = Date;
  ctx.Date = class extends RealDate {
    constructor(...args) { if (args.length) super(...args); else super(2026, 11, 7, 9, 5, 30); }
    static now() { return new RealDate(2026, 11, 7, 9, 5, 30).getTime(); }
  };
}
function todayView() {
  const items = ids["char-today-items"];
  return {
    todayView: true,
    hidden: ids["char-today"].hidden,
    itemsHidden: items.hidden,
    items: items.children.map((li) => ({ text: li.textContent, cls: li.className, title: li.title })),
    when: ids["char-today-when"].textContent,
    whenHidden: ids["char-today-when"].hidden,
    noteHidden: ids["char-note-text"].hidden,
    note: ids["char-note-text"].textContent,
    noteChildren: ids["char-note-text"].children.length,
    input: ids["char-note-input"].value,
    noteStatus: ids["char-note-status"].textContent,
    noteError: has(ids["char-note-status"], "error"),
    confirmHidden: ids["char-note-confirm-box"].hidden,
    plan: ids["char-note-plan-lines"].textContent,
    buttonHidden: ids["char-note-confirm"].hidden,
    copyHidden: ids["char-copy-button"].hidden,
    copyBoxHidden: ids["char-copy-confirm-box"].hidden,
    copyPlan: ids["char-copy-plan"].textContent,
    copyStatus: ids["char-copy-status"].textContent,
    copyError: has(ids["char-copy-status"], "error"),
  };
}
"""

_TODAY_STEPS = r"""
      } else if (step.today !== undefined) {
        out.steps.push(Object.assign(todayView(), { requestsSoFar: requests.slice() }));
      } else if (step.today_type !== undefined) {
        ids["char-note-input"].value = step.today_type;
      } else if (step.today_click !== undefined) {
        const before = requests.length;
        ids[step.today_click].fire("click"); await tick();
        out.steps.push(Object.assign(todayView(), { newRequests: requests.slice(before) }));
"""


def _harness() -> str:
    text = links_tab._harness()
    assert text.count(_STEP_ANCHOR) == 1 and text.count(_VIEW_ANCHOR) == 1
    text = text.replace(_VIEW_ANCHOR, _TODAY_VIEW + _VIEW_ANCHOR, 1)
    return text.replace(_STEP_ANCHOR, _TODAY_STEPS.lstrip("\n") + _STEP_ANCHOR, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=True)
    harness = folder / "m25-15-harness.js"
    harness.write_text(_harness(), encoding="utf-8")
    data = folder / "m25-15-scenario.json"
    data.write_text(json.dumps(scenario), encoding="utf-8")
    done = subprocess.run(
        [_node(), str(harness), str(_TEMPLATES / "page.js"), str(data)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    out: dict[str, Any] = json.loads(done.stdout)
    assert "error" not in out, out["error"]
    assert not out["traps"], out["traps"]
    return out


def _views(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in out["steps"] if s.get("todayView")]


def _prof(skill_line: int, name: str | None, rank: int, cap: int) -> dict[str, Any]:
    return {
        "skill_line": skill_line,
        "name": name,
        "rank": rank,
        "max_rank": cap,
        "to_cap": cap - rank,
    }


# Constructed: every item present.
SAVED_NS = 1_765_098_000_000_000_000  # constructed: the record's save time


def _local(ns: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ns // 1_000_000_000))


def _bags(slots: int, free: int, general: tuple[int, int] | None, nearly: bool) -> dict[str, Any]:
    return {
        "slots": slots,
        "free": free,
        "general_slots": general[0] if general else None,
        "general_free": general[1] if general else None,
        "general_only": general is not None,
        "nearly_full": nearly,
        "file": "x/Syndicator.lua",
    }


FULL: dict[str, Any] = {
    "saved_ns": SAVED_NS,
    "rested_absent": "no file wowlab reads records rested XP",
    "bags": _bags(36, 10, (20, 0), True),
    "bags_absent": None,
    "professions": [
        _prof(197, "Tailoring", 133, 150),
        _prof(185, None, 75, 75),
        {"skill_line": 129, "name": "First Aid", "rank": None, "max_rank": None, "to_cap": None},
    ],
    "professions_absent": None,
    "note": {"text": NOTE, "saved_at": "2026-12-07T12:00:00Z"},
    "note_absent": None,
    "backup": {
        "subtree": SUBTREE,
        "name_stem": "Sangraal-Sett",
        "files": ["config-cache.wtf", "macros-cache.txt"],
        "folders": ["SavedVariables"],
    },
}
# Constructed: every item absent.
EMPTY: dict[str, Any] = {
    "saved_ns": SAVED_NS,
    "rested_absent": "no file wowlab reads records rested XP",
    "bags": None,
    "bags_absent": "Syndicator saves no bags in this account",
    "professions": None,
    "professions_absent": "not recorded",
    "note": None,
    "note_absent": None,
    "backup": None,
}


def _with_today(server: Any, steps: list[dict[str, Any]], today: dict[str, Any] | None) -> Any:
    scenario = _scenario(server, steps, [dress.SANGRAAL])
    report = _report(scenario, dress.SANGRAAL)
    # The real CLI's report for the capture carries the strip.
    assert set(report["today"]) == set(FULL)
    report["today"] = today
    _set_report(scenario, dress.SANGRAAL, report)
    return scenario


def _params(**extra: Any) -> dict[str, Any]:
    return {"character": dress.SANGRAAL, "account": dress.ACCOUNT, "flavor": FLAVOR, **extra}


def test_each_item_is_shown_when_present(server: Any, forever: Path, tmp_path: Path) -> None:
    scenario = _with_today(server, [{"char_tab": True}, {"today": True}], FULL)
    view = _views(_drive(tmp_path / "node", scenario))[-1]
    assert view["hidden"] is False and view["itemsHidden"] is False
    assert [(i["text"], i["cls"]) for i in view["items"]] == [
        ("Bags nearly full: 0 of 20 slots free in general bags", "today-item today-bags"),
        ("Tailoring: 133, 17 to this rank's cap of 150", "today-item today-prof"),
        ("Skill line 185: 75, at this rank's cap of 75", "today-item today-prof"),
    ]
    assert view["whenHidden"] is False
    assert view["when"] == f"As of your last logout or /reload ({_local(SAVED_NS)})"
    assert view["items"][0]["title"] == "As Syndicator last saved them, at logout or /reload"
    # The note is text: its markup is not made into elements.
    assert view["noteHidden"] is False and view["note"] == NOTE and view["noteChildren"] == 0
    assert view["input"] == NOTE
    # The button's words are page.html's (test_the_strip_carries_no_verify_marker).
    assert view["copyHidden"] is False
    texts = " ".join(i["text"] for i in view["items"]).casefold()
    assert "rested" not in texts and "[verify]" not in texts


def test_each_item_is_left_out_when_absent(server: Any, forever: Path, tmp_path: Path) -> None:
    scenario = _with_today(server, [{"char_tab": True}, {"today": True}], EMPTY)
    view = _views(_drive(tmp_path / "node", scenario))[-1]
    # The strip stays for the note field; nothing in it says a thing it does not know.
    assert view["hidden"] is False
    assert view["itemsHidden"] is True and view["items"] == []
    assert view["whenHidden"] is True
    assert view["noteHidden"] is True and view["note"] == "" and view["input"] == ""
    assert view["copyHidden"] is True
    assert view["noteStatus"] == ""


def test_bags_not_nearly_full_are_not_an_item(server: Any, forever: Path, tmp_path: Path) -> None:
    today = dict(EMPTY, bags=_bags(36, 10, None, False))
    scenario = _with_today(server, [{"char_tab": True}, {"today": True}], today)
    view = _views(_drive(tmp_path / "node", scenario))[-1]
    assert view["items"] == [] and view["itemsHidden"] is True


def test_bags_not_told_apart_say_profession_bags_are_counted(
    server: Any, forever: Path, tmp_path: Path
) -> None:
    today = dict(EMPTY, bags=_bags(36, 3, None, True))
    scenario = _with_today(server, [{"char_tab": True}, {"today": True}], today)
    view = _views(_drive(tmp_path / "node", scenario))[-1]
    assert [i["text"] for i in view["items"]] == [
        "Bags nearly full: 3 of 36 slots free (all bags, profession bags included)"
    ]


def test_no_today_hides_the_strip(server: Any, forever: Path, tmp_path: Path) -> None:
    scenario = _with_today(server, [{"char_tab": True}, {"today": True}], None)
    view = _views(_drive(tmp_path / "node", scenario))[-1]
    assert view["hidden"] is True


def test_unreadable_notes_say_why(server: Any, forever: Path, tmp_path: Path) -> None:
    today = dict(
        EMPTY, note_absent="Your notes could not be read: /x/notes.json is not a notes file"
    )
    scenario = _with_today(server, [{"char_tab": True}, {"today": True}], today)
    view = _views(_drive(tmp_path / "node", scenario))[-1]
    assert view["noteError"] is True and "could not be read" in view["noteStatus"]


def test_a_note_is_planned_then_confirmed(server: Any, forever: Path, tmp_path: Path) -> None:
    steps: list[dict[str, Any]] = [
        {"char_tab": True},
        {"today": True},
        {"today_type": NOTE},
        {"today_click": "char-note-plan"},
        {"today_click": "char-note-confirm"},
    ]
    scenario = _with_today(server, steps, EMPTY)
    params = _params(text=NOTE)
    line = f"Keep a note for {dress.SANGRAAL} in account {dress.ACCOUNT} (31 characters)."
    plan = {"dry_run": True, "changed": True, "plan_lines": [line], "note": None}
    note = {"text": NOTE, "saved_at": "2026-12-07T12:00:00Z"}
    done = {"dry_run": False, "changed": True, "plan_lines": [line], "note": note}
    scenario["runs"] += [
        links_tab._plan_run(SET, params, plan),
        {"command": list(SET), "params": params, "stage": "confirmed", "stdout": json.dumps(done)},
    ]
    out = _drive(tmp_path / "node", scenario)
    first, planned, confirmed = _views(out)
    assert first["noteHidden"] is True
    assert [r["body"] for r in planned["newRequests"]] == [{"command": list(SET), "params": params}]
    assert planned["confirmHidden"] is False and planned["buttonHidden"] is False
    assert planned["plan"] == line
    assert "nothing in the game folder changes" in planned["noteStatus"]
    assert [r["body"] for r in confirmed["newRequests"]] == [
        {"command": list(SET), "params": params, "confirm": "t" * 43}
    ]
    assert confirmed["noteHidden"] is False and confirmed["note"] == NOTE
    assert confirmed["noteStatus"] == "Saved." and confirmed["confirmHidden"] is True
    links_tab._only_api(out)


def test_clear_is_planned_then_confirmed(server: Any, forever: Path, tmp_path: Path) -> None:
    steps: list[dict[str, Any]] = [
        {"char_tab": True},
        {"today_click": "char-note-clear"},
        {"today_click": "char-note-confirm"},
    ]
    scenario = _with_today(server, steps, FULL)
    params = _params()
    plan = {"dry_run": True, "changed": True, "plan_lines": ["Remove it"], "note": FULL["note"]}
    done = {"dry_run": False, "changed": True, "plan_lines": ["Remove it"], "note": None}
    scenario["runs"] += [
        links_tab._plan_run(CLEAR, params, plan),
        {
            "command": list(CLEAR),
            "params": params,
            "stage": "confirmed",
            "stdout": json.dumps(done),
        },
    ]
    planned, confirmed = _views(_drive(tmp_path / "node", scenario))
    assert planned["note"] == NOTE and planned["buttonHidden"] is False
    assert confirmed["noteHidden"] is True and confirmed["input"] == ""
    assert confirmed["noteStatus"] == "Cleared."


def test_an_empty_note_asks_for_one_and_runs_nothing(
    server: Any, forever: Path, tmp_path: Path
) -> None:
    steps: list[dict[str, Any]] = [
        {"char_tab": True},
        {"today_type": "   "},
        {"today_click": "char-note-plan"},
    ]
    view = _views(_drive(tmp_path / "node", _with_today(server, steps, EMPTY)))[-1]
    assert view["newRequests"] == []
    assert view["noteError"] is True and view["noteStatus"] == "Write a note first, or clear it."


def test_a_plan_that_changes_nothing_offers_no_confirm(
    server: Any, forever: Path, tmp_path: Path
) -> None:
    steps: list[dict[str, Any]] = [{"char_tab": True}, {"today_click": "char-note-plan"}]
    scenario = _with_today(server, steps, FULL)
    plan = {"dry_run": True, "changed": False, "plan_lines": ["already"], "note": FULL["note"]}
    scenario["runs"].append(links_tab._plan_run(SET, _params(text=NOTE), plan))
    view = _views(_drive(tmp_path / "node", scenario))[-1]
    assert view["buttonHidden"] is True and view["confirmHidden"] is True
    assert view["noteStatus"] == "Nothing would change: it is already so."


def _profile(name: str) -> dict[str, Any]:
    return {
        "profile": {
            "name": name,
            "snapshot_id": "s1",
            "created_at": "x",
            "presets": [],
            "install_root": "x",
            "flavor_folder": FLAVOR,
            "flavor_version": None,
            "client_running": False,
            "subtrees": 1,
            "files": 7,
            "bytes": 100,
        },
        "subtrees": [],
        "excluded": [],
        "entries": [],
        "notes": [],
    }


def test_save_a_copy_confirms_on_the_page_then_runs_profile_save(
    server: Any, forever: Path, tmp_path: Path
) -> None:
    steps: list[dict[str, Any]] = [
        {"char_tab": True},
        {"today_click": "char-copy-button"},
        {"today_click": "char-copy-confirm"},
    ]
    scenario = _with_today(server, steps, FULL)
    params = {"name": NAME, "subtree": [SUBTREE], "flavor": FLAVOR}
    scenario["runs"].append(
        {"command": list(SAVE), "params": params, "stdout": json.dumps(_profile(NAME))}
    )
    out = _drive(tmp_path / "node", scenario)
    shown, saved = _views(out)
    # The click shows what it would save and runs nothing yet.
    assert shown["newRequests"] == [] and shown["copyBoxHidden"] is False
    assert shown["copyPlan"] == (
        f"Keeps this character's folder ({SUBTREE}) in wowlab's own store, as {NAME}: "
        "config-cache.wtf, macros-cache.txt, SavedVariables (your addons' saved data for this "
        "character). Not in the copy: the account's shared settings, key bindings and macros, "
        "other characters, your addons themselves, the lab-addon's own record and the game. A "
        "copy holds what the game last saved, at your last logout or /reload. Nothing in your "
        f"game folder changes; wowlab profile apply {NAME} puts it back."
    )
    assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", NAME)
    # Confirm runs the one command, no --yes, no confirm token.
    assert [r["body"] for r in saved["newRequests"]] == [{"command": list(SAVE), "params": params}]
    assert saved["copyBoxHidden"] is True
    assert saved["copyStatus"] == f"Saved a copy as the profile {NAME} (7 files)."
    links_tab._only_api(out)


def test_cancel_runs_nothing(server: Any, forever: Path, tmp_path: Path) -> None:
    steps: list[dict[str, Any]] = [
        {"char_tab": True},
        {"today_click": "char-copy-button"},
        {"today_click": "char-copy-cancel"},
        {"today_click": "char-copy-confirm"},
    ]
    out = _drive(tmp_path / "node", _with_today(server, steps, FULL))
    _shown, cancelled, again = _views(out)
    assert cancelled["copyBoxHidden"] is True and cancelled["newRequests"] == []
    assert again["newRequests"] == []


def test_a_refused_copy_says_why(server: Any, forever: Path, tmp_path: Path) -> None:
    steps: list[dict[str, Any]] = [
        {"char_tab": True},
        {"today_click": "char-copy-button"},
        {"today_click": "char-copy-confirm"},
    ]
    scenario = _with_today(server, steps, FULL)
    params = {"name": NAME, "subtree": [SUBTREE], "flavor": FLAVOR}
    scenario["runs"].append(
        {
            "command": list(SAVE),
            "params": params,
            "stdout": "",
            "stderr": f"wowlab: a profile named '{NAME}' exists",
            "exit_code": 1,
        }
    )
    saved = _views(_drive(tmp_path / "node", scenario))[-1]
    assert saved["copyError"] is True and "exists" in saved["copyStatus"]


def test_the_strip_carries_no_verify_marker() -> None:
    html = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    start = html.index('<div id="char-today"')
    strip = html[start : html.index('<div id="art-pick"', start)]
    assert "[verify]" not in strip and "Save a copy of this character" in strip
