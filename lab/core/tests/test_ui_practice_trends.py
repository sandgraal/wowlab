"""The Practice tab's trends and goals (M25-48).

Two kinds of test, none touching a real install:

- The server, against the real CLI through `test_ui_confirm`'s shim (user
  data directory in `tmp_path`, no client running), on a tree copied into
  `tmp_path` holding the owner's beta fight: `log practice-save` and `log
  practice-goal set` and `remove` are in the confirm step (a plan run with
  `--dry-run`, a token, a confirmed run with `--yes`); the confirmed runs
  write only `practice.json` in the user data directory; `log
  practice-trends` reads it.
- The page, under Node with the Practice tab's harness of
  `test_ui_practice_compare.py` (HTML sinks throw, SVG only through the
  allowed tags), fed what the real CLI printed (`--json`) on that tree with
  two real fights kept and goals set. The stand-in server answers a plan run
  and its confirmed run apart, as `test_ui_links.py`'s does. Cases labelled
  `constructed` make a kept session's names hostile.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import platformdirs
import pytest
import test_ui_flavor_picker as picker
import test_ui_practice_compare as compare_tab
from test_practice import BETA, FIXTURES
from test_practice import FLAVOR as LOG_FLAVOR
from test_ui_confirm import _SHIM, _confirm, _plan, _serving, _token
from test_ui_explorer import _node
from test_ui_flavor_picker import EMPTY, FLAVOR
from typer.testing import CliRunner

from wowlab_core import cli, ui
from wowlab_core import install as discovery

home = picker.home
install = picker.install
server = picker.server
timed = picker.timed
two = picker.two
no_env_flavor = picker.no_env_flavor

PVP = compare_tab.PVP
SAVE = ("log", "practice-save")
GOAL_SET = ("log", "practice-goal", "set")
GOAL_REMOVE = ("log", "practice-goal", "remove")
TRENDS = ("log", "practice-trends")
_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"


def _tree(tmp_path: Path) -> Path:
    root = tmp_path / "practice-tree" / "World of Warcraft"
    logs = root / LOG_FLAVOR / "Logs"
    logs.mkdir(parents=True)
    shutil.copy2(FIXTURES / "macos-71037" / ".build.info", root / ".build.info")
    shutil.copy2(
        FIXTURES / "macos-71037" / "forever" / ".flavor.info", root / LOG_FLAVOR / ".flavor.info"
    )
    for when, log in enumerate((BETA, PVP), 1):
        shutil.copy2(log, logs / log.name)
        os.utime(logs / log.name, ns=(when * 10**18, when * 10**18))
    return root


def _state(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


# ─── the server ──────────────────────────────────────────────────────────────


@pytest.fixture
def real_cli(tmp_path: Path) -> Iterator[tuple[ui.UiServer, Path, Path]]:
    data = tmp_path / "userdata"
    root = _tree(tmp_path)
    with _serving(wowlab_argv=[sys.executable, "-c", _SHIM, str(data)]) as served:
        yield served, data, root


def test_keeping_and_goals_go_through_the_confirm_step(
    real_cli: tuple[ui.UiServer, Path, Path],
) -> None:
    served, data, root = real_cli
    before = _state(root)
    store = data / "practice.json"
    goal: dict[str, object] = {"metric": "uptime", "target": "95%", "spell": "Corruption"}
    plan = _plan(served, GOAL_SET, goal)
    assert plan["exit_code"] == 0, plan["stderr"]
    report = json.loads(plan["stdout"])
    assert report["dry_run"] is True and report["changed"] is True
    assert plan["confirm"]["plan_lines"] == ["New goal: Corruption uptime: at least 95%"]
    assert not store.exists()
    token = _token(plan)
    assert token is not None
    status, done = _confirm(served, GOAL_SET, token, goal)
    assert status == 200 and done["exit_code"] == 0, done
    assert json.loads(store.read_text(encoding="ascii"))["goals"][0]["target"] == 0.95
    status, _again = _confirm(served, GOAL_SET, token, goal)
    assert status == 403  # the token is spent
    keep: dict[str, object] = {"root": str(root), "file": BETA.name, "segment": 1}
    plan = _plan(served, SAVE, keep)
    assert plan["exit_code"] == 0, plan["stderr"]
    assert plan["confirm"]["plan_lines"][0].startswith(f"Keep session 1: segment 1 of {BETA.name}")
    token = _token(plan)
    assert token is not None
    status, done = _confirm(served, SAVE, token, keep)
    assert status == 200 and done["exit_code"] == 0, done
    trends = _plan(served, TRENDS)  # a read: no plan, no confirm step
    assert trends["exit_code"] == 0 and "confirm" not in trends
    rows = json.loads(trends["stdout"])["rows"]
    assert [(r["session"]["log"], r["met"]) for r in rows] == [(BETA.name, 0)]
    remove: dict[str, object] = {"metric": "uptime", "spell": "corruption"}
    plan = _plan(served, GOAL_REMOVE, remove)
    token = _token(plan)
    assert token is not None
    status, done = _confirm(served, GOAL_REMOVE, token, remove)
    assert status == 200 and json.loads(done["stdout"])["goals"] == []
    assert _state(root) == before  # L1: the logs and the game folder only read
    assert sorted(p.name for p in data.iterdir()) == ["practice.json"]


def test_a_plan_that_changes_nothing_reports_changed_false(
    real_cli: tuple[ui.UiServer, Path, Path],
) -> None:
    """The server mints a token for any whole dry-run plan, as it does for
    `char link set`; the page offers Confirm only when the report says
    `changed` (graded in test_a_plan_that_changes_nothing_says_so below),
    and a confirmed no-op writes nothing."""
    served, data, _root = real_cli
    plan = _plan(served, GOAL_REMOVE, {"metric": "dps"})
    assert plan["exit_code"] == 0
    assert json.loads(plan["stdout"])["changed"] is False
    assert not (data / "practice.json").exists()


def test_the_practice_leaves_say_a_killed_run_changes_only_wowlabs_file() -> None:
    assert {SAVE, GOAL_SET, GOAL_REMOVE} == ui._PRACTICE_ONLY
    assert ui._PRACTICE_ONLY <= ui._STORE_ONLY
    assert "practice sessions and goals" in ui._KILLED_PRACTICE_NOTE


# ─── what the real CLI printed ───────────────────────────────────────────────


def _cli(tmp_path: Path, argvs: list[list[str]]) -> list[str]:
    """Each argv run in order with `--json` on the two-log tree, sharing one
    user data directory, so saves and goals persist between them."""
    root = tmp_path / "practice-tree" / "World of Warcraft"
    if not root.exists():
        _tree(tmp_path)
    out: list[str] = []
    with pytest.MonkeyPatch.context() as mp:
        data = tmp_path / "practice-tree" / "userdata"
        mp.setattr(platformdirs, "user_data_path", lambda *a, **k: data / "wowlab")
        mp.setenv(discovery.ENV_ROOT, str(root))
        mp.delenv(discovery.ENV_FLAVOR, raising=False)
        for argv in argvs:
            result = CliRunner().invoke(cli.app, [*argv, "--json"])
            assert result.exit_code == 0, (argv, result.stdout, result.stderr)
            out.append(result.stdout)
    return out


def _kept(tmp_path: Path) -> dict[str, str]:
    """Two real fights kept, two goals set, and what the page reads."""
    (
        listing,
        _,
        _,
        _,
        _,
        trends,
        summary,
    ) = _cli(
        tmp_path,
        [
            ["log", "practice"],
            ["log", "practice-save", "--file", BETA.name, "--segment", "1", "--label", "dummy", "--yes"],
            ["log", "practice-save", "--file", PVP.name, "--segment", "1", "--yes"],
            ["log", "practice-goal", "set", "uptime", "60", "--spell", "Corruption", "--yes"],
            ["log", "practice-goal", "set", "gcd-busy", "50", "--yes"],
            ["log", "practice-trends"],
            ["log", "practice", "--file", PVP.name, "--segment", "1"],
        ],
    )  # fmt: skip
    return {"listing": listing, "trends": trends, "summary": summary}


# ─── the page ────────────────────────────────────────────────────────────────

_VIEW = r"""
function keptView() {
  const tr = (box) => box.all().filter((e) => e.tagName === "tr" && e.parentElement && e.parentElement.tagName === "tbody")
    .map((r) => r.children.map((td) => td.textContent));
  const chart = ids["practice-trends-chart"];
  const optionsOf = (id) => ids[id].children.filter((e) => e.tagName === "option").map((o) => ({ text: o.textContent, value: o.value }));
  return {
    keptView: true,
    status: ids["practice-kept-status"].textContent,
    statusRole: ids["practice-kept-status"].getAttribute("role"),
    confirmHidden: ids["practice-kept-confirm-box"].hidden,
    plan: ids["practice-kept-plan"].textContent,
    keepHidden: ids["practice-keep"].hidden,
    gradedHidden: ids["practice-graded"].hidden,
    graded: ids["practice-graded"].all().filter((e) => e.tagName === "li").map((e) => ({ text: e.textContent, met: has(e, "practice-goal-met"), missed: has(e, "practice-goal-missed"), none: has(e, "practice-goal-none") })),
    gradedHead: ids["practice-graded"].all().filter((e) => e.tagName === "p").map((e) => e.textContent),
    dots: chart.all().filter((e) => e.tagName === "circle" && has(e, "practice-trend-dot")).map((e) => [e.getAttribute("cx"), e.getAttribute("cy")]),
    lines: chart.all().filter((e) => e.tagName === "polyline" && has(e, "practice-trend-line")).length,
    goalLines: chart.all().filter((e) => e.tagName === "polyline" && has(e, "practice-goal-line")).length,
    chartText: chart.all().filter((e) => e.tagName === "p").map((e) => e.textContent),
    svgLabels: chart.all().filter((e) => e.tagName === "text").map((e) => e.textContent),
    rows: tr(ids["practice-trends-table"]),
    heads: ids["practice-trends-table"].all().filter((e) => e.tagName === "th").map((e) => e.textContent),
    tableWords: ids["practice-trends-table"].all().filter((e) => e.tagName === "p").map((e) => e.textContent),
    goals: ids["practice-goal-list"].children.map((li) => li.textContent),
    who: optionsOf("practice-trends-who"),
    metrics: optionsOf("practice-trends-metric"),
    goalMetrics: optionsOf("practice-goal-metric"),
    spellDisabled: Boolean(ids["practice-goal-spell"].disabled),
    summaryHidden: ids["practice-summary"].hidden,
    debuffRows: ids["practice-summary-body"].all().filter((e) => e.tagName === "table" &&
        (e.children.find((c) => c.tagName === "caption") || { textContent: "" }).textContent.startsWith("Your debuffs"))
      .flatMap((t) => tr(t)),
  };
}
"""

_STEPS = r"""
      } else if (step.kept !== undefined) {
        out.steps.push(Object.assign(keptView(), { requestsSoFar: requests.slice() }));
      } else if (step.kept_set !== undefined) {
        for (const [id, value] of Object.entries(step.kept_set)) {
          ids[id].value = value;
          if (ids[id].tagName === "select") ids[id].fire("change");
        }
        await tick();
      } else if (step.kept_click !== undefined) {
        const before = requests.length;
        ids[step.kept_click].fire("click"); for (let i = 0; i < 20; i++) await tick();
        out.steps.push(Object.assign(keptView(), { newRequests: requests.slice(before) }));
      } else if (step.kept_remove !== undefined) {
        const before = requests.length;
        const buttons = ids["practice-goal-list"].all().filter((e) => e.tagName === "button");
        buttons[step.kept_remove].fire("click"); for (let i = 0; i < 20; i++) await tick();
        out.steps.push(Object.assign(keptView(), { newRequests: requests.slice(before) }));
"""

# The stand-in server answers a plan run and its confirmed run apart, and
# gives a plan run the confirm offer the real server would (`offer`), as
# test_ui_links.py's does.
_MATCH = "canon(run.command) === canon(body.command) && canon(run.params) === canon(params)"
_STAGED = (
    _MATCH
    + ' && (run.stage === undefined || (run.stage === "confirmed") === Boolean(body.confirm))'
)
_ANSWER = (
    "return answer({ exit_code: code, timed_out: false, truncated: false, outcome: outcome(code), "
    "stdout: stdout, stderr: stderr });"
)
_ANCHOR = "      } else if (step.preview !== undefined) {\n"
_VIEW_ANCHOR = "vm.createContext(ctx);\n"


def _harness() -> str:
    text = compare_tab._harness()
    for old in (_MATCH, "      stdout = run.stdout;\n", "  let stdout = null;\n", _ANSWER):
        assert text.count(old) == 1, old
    assert text.count(_ANCHOR) == 1 and text.count(_VIEW_ANCHOR) == 1
    text = text.replace(_MATCH, _STAGED, 1)
    text = text.replace(
        "      stdout = run.stdout;\n",
        "      stdout = run.stdout; offered = run.offer || null;\n",
        1,
    )
    text = text.replace(
        "  let stdout = null;\n", "  let stdout = null;\n  let offered = null;\n", 1
    )
    text = text.replace(
        _ANSWER, _ANSWER.replace("stderr: stderr }", "stderr: stderr, confirm: offered }"), 1
    )
    text = text.replace(_VIEW_ANCHOR, _VIEW_ANCHOR + _VIEW, 1)
    return text.replace(_ANCHOR, _STEPS.lstrip("\n") + _ANCHOR, 1)


def _drive(folder: Path, steps: list[dict[str, Any]], runs: list[dict[str, Any]]) -> dict[str, Any]:
    scenario = picker._scenario(picker_server[0], steps, [FLAVOR, EMPTY])
    scenario["runs"] += runs
    scenario["live_report"] = compare_tab._live_report()
    folder.mkdir(parents=True, exist_ok=True)
    harness = folder / "m25-48-harness.js"
    harness.write_text(_harness(), encoding="utf-8")
    data = folder / "m25-48-scenario.json"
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


picker_server: list[Any] = []


@pytest.fixture
def page(server: Any, two: Path) -> Any:
    picker_server[:] = [server]
    yield
    picker_server.clear()


def _practice(params: dict[str, Any], stdout: str) -> dict[str, Any]:
    return {
        "command": ["log", "practice"],
        "params": {"flavor": FLAVOR, **params},
        "stdout": stdout,
        "exit_code": 0,
    }


def _trends(stdout: str) -> dict[str, Any]:
    return {"command": list(TRENDS), "params": {}, "stdout": stdout, "exit_code": 0}


def _plan_run(command: tuple[str, ...], params: dict[str, Any], report: Any) -> dict[str, Any]:
    return {
        "command": list(command),
        "params": params,
        "stage": "plan",
        "stdout": json.dumps(report),
        "offer": {
            "stage": "plan",
            "token": "t" * 43,
            "plan_lines": report["plan_lines"],
            "note": None,
            "label": "Confirm",
        },
    }


def _confirmed(command: tuple[str, ...], params: dict[str, Any], report: Any) -> dict[str, Any]:
    done = dict(report, dry_run=False)
    return {
        "command": list(command),
        "params": params,
        "stage": "confirmed",
        "stdout": json.dumps(done),
    }


def _steps_of(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in out["steps"] if s.get("keptView")]


def _bodies(step: dict[str, Any]) -> list[dict[str, Any]]:
    return [r["body"] for r in step["newRequests"]]


def test_the_trends_are_drawn_from_the_kept_sessions(page: Any, tmp_path: Path) -> None:
    kept = _kept(tmp_path)
    trends = json.loads(kept["trends"])
    out = _drive(
        tmp_path / "node",
        [{"practice_tab": True}, {"kept": True}],
        [_practice({}, kept["listing"]), _trends(kept["trends"])],
    )
    (view,) = _steps_of(out)
    # Opening the tab read the trends once, with no flavor (the store is not a flavor's).
    asked = [
        r["body"]
        for r in view["requestsSoFar"]
        if r["body"] and r["body"].get("command") == list(TRENDS)
    ]
    assert asked == [{"command": list(TRENDS), "params": {}}]
    # Who: all, then each character; the newest session's character is picked.
    assert [o["text"] for o in view["who"]] == ["All characters", *trends["characters"]]
    assert [o["value"] for o in view["who"]] == [str(i) for i in range(len(view["who"]))]
    # The chart's numbers: the six that need no spell, then by name.
    texts = [o["text"] for o in view["metrics"]]
    assert texts[:6] == [
        "Busy casting or on the global cooldown",
        "Idle for a global cooldown or more",
        "Pauses over 3 s a minute",
        "Longest pause",
        "Damage a second",
        "Casts a minute",
    ]
    assert (
        "Corruption uptime on at least one" in texts and "Corruption cast rate, a minute" in texts
    )
    # The goal form offers every number, those that need a spell said so.
    assert [o["text"] for o in view["goalMetrics"]][-2:] == [
        "Uptime (name it)",
        "Cooldown use (name it)",
    ]
    assert view["spellDisabled"] is True  # gcd-busy takes no spell
    # The goals, in the command's words, each with Remove.
    assert view["goals"] == [w + " Remove" for w in trends["goal_words"]]
    # Busy across the sessions of the character picked: one dot per session,
    # the goal's dashed line, a table row each.
    who = trends["rows"][-1]["session"]["character"]
    mine = [r for r in trends["rows"] if r["session"]["character"] == who]
    assert len(view["dots"]) == len(mine) and view["goalLines"] == 1
    assert view["lines"] == (1 if len(mine) > 1 else 0)
    assert view["heads"] == [
        "#",
        "When",
        "Label",
        "Who",
        "Busy casting or on the global cooldown",
        "Goals met",
    ]
    assert [r[0] for r in view["rows"]] == [str(r["session"]["id"]) for r in mine]
    first = mine[0]
    assert (
        view["rows"][0][4]
        == f"{compare_tab._js_round(first['session']['numbers']['gcd_busy'] * 100)}%"
    )
    assert view["rows"][0][5] == f"{first['met']} of 2"
    assert view["chartText"] == ["The dashed line is your goal: at least 50%."]
    assert view["svgLabels"] == ["0", "100%"]


def test_all_characters_and_another_number(page: Any, tmp_path: Path) -> None:
    kept = _kept(tmp_path)
    trends = json.loads(kept["trends"])
    metric_options = None
    out = _drive(
        tmp_path / "node",
        [{"practice_tab": True}, {"kept": True}],
        [_practice({}, kept["listing"]), _trends(kept["trends"])],
    )
    metric_options = _steps_of(out)[0]["metrics"]
    corruption = next(
        o["value"] for o in metric_options if o["text"] == "Corruption uptime on at least one"
    )
    out = _drive(
        tmp_path / "node2",
        [
            {"practice_tab": True},
            {"kept_set": {"practice-trends-who": "0", "practice-trends-metric": corruption}},
            {"kept": True},
        ],
        [_practice({}, kept["listing"]), _trends(kept["trends"])],
    )
    (view,) = _steps_of(out)
    assert len(view["rows"]) == len(trends["rows"]) == 2
    assert view["heads"][4] == "Corruption uptime on at least one"
    # Every session here was timed without the spell table: marked, and said once.
    assert all(r[1].endswith(" (timings assumed)") for r in view["rows"])
    assert view["tableWords"] == [
        "Busy and idle compare only between sessions timed the same way: a session marked "
        "timings assumed took every cast as a 1.5 s global cooldown, without the game's spell table."
    ]
    ups = [
        {d["name"]: d["value"] for d in r["session"]["numbers"]["debuffs"]}["Corruption"]
        for r in trends["rows"]
    ]
    assert [r[4] for r in view["rows"]] == [f"{compare_tab._js_round(u * 100)}%" for u in ups]
    assert len(view["dots"]) == 2 and view["lines"] == 1 and view["goalLines"] == 1
    assert view["chartText"] == ["The dashed line is your goal: at least 60%."]


def test_a_segment_is_graded_and_kept_through_plan_and_confirm(page: Any, tmp_path: Path) -> None:
    kept = _kept(tmp_path)
    summary = json.loads(kept["summary"])
    params = {"flavor": FLAVOR, "file": PVP.name, "segment": 1}
    plan = {
        "dry_run": True,
        "changed": True,
        "plan_lines": [f"Keep session 3: segment 1 of {PVP.name}, <b>x</b>"],
        "file": "practice.json",
        "session": json.loads(kept["trends"])["rows"][-1]["session"],
        "dropped": [],
        "sessions": 2,
    }
    out = _drive(
        tmp_path / "node",
        [
            {"practice_tab": True},
            {"practice_button": "Show", "row": 0},
            {"kept": True},
            {"kept_click": "practice-keep"},
            {"kept_click": "practice-kept-confirm"},
        ],
        [
            _practice({}, kept["listing"]),
            _trends(kept["trends"]),
            _practice({"file": PVP.name, "segment": 1}, kept["summary"]),
            _plan_run(SAVE, params, plan),
            _confirmed(SAVE, params, plan),
        ],
    )
    shown, planned, confirmed = _steps_of(out)
    # The segment's grades, from `log practice --segment`'s `goals`.
    assert shown["keepHidden"] is False and shown["gradedHidden"] is False
    grades = summary["goals"]
    met = sum(1 for g in grades if g["met"])
    assert shown["gradedHead"] == [f"Goals: {met} of {len(grades)} met"]
    assert [g["text"] for g in shown["graded"]] == [g["words"] for g in grades]
    assert [g["met"] for g in shown["graded"]] == [g["met"] is True for g in grades]
    assert [g["missed"] for g in shown["graded"]] == [g["met"] is False for g in grades]
    # Your debuffs on others, one carried from before logging said so.
    debuffs = summary["summary"]["debuffs"]
    assert [r[0] for r in shown["debuffRows"]] == [
        d["spell_name"] + (" (on before logging began)" if d["on_before_log"] else "")
        for d in debuffs
    ]
    assert any(d["on_before_log"] for d in debuffs)
    assert any("(on at least one unit)" in g["text"] for g in shown["graded"])
    # Keep: the plan run, its lines as text, then Confirm.
    assert _bodies(planned) == [{"command": list(SAVE), "params": params}]
    assert planned["confirmHidden"] is False
    assert planned["plan"] == plan["plan_lines"][0]  # text, never markup
    assert _bodies(confirmed) == [
        {"command": list(SAVE), "params": params, "confirm": "t" * 43},
        {"command": list(TRENDS), "params": {}},
    ]
    assert confirmed["status"] == "Kept." and confirmed["confirmHidden"] is True


def test_a_goal_is_set_and_removed_through_plan_and_confirm(page: Any, tmp_path: Path) -> None:
    kept = _kept(tmp_path)
    trends = json.loads(kept["trends"])
    metrics = [m["metric"] for m in trends["metrics"]]
    uptime = str(metrics.index("uptime"))
    params = {"metric": "uptime", "target": "90%", "spell": "Bane of Agony"}
    set_plan = {
        "dry_run": True,
        "changed": True,
        "plan_lines": ["New goal: Bane of Agony uptime: at least 90%"],
        "file": "practice.json",
        "goal": None,
        "dropped": None,
        "goals": trends["goals"],
    }
    remove_params = {"metric": "uptime", "spell": "Corruption"}
    remove_plan = dict(set_plan, plan_lines=["Remove the goal Corruption uptime: at least 60%"])
    out = _drive(
        tmp_path / "node",
        [
            {"practice_tab": True},
            {"kept_set": {"practice-goal-metric": uptime, "practice-goal-spell": " Bane of Agony ",
                          "practice-goal-target": "90%"}},
            {"kept": True},
            {"kept_click": "practice-goal-set"},
            {"kept_click": "practice-kept-confirm"},
            {"kept_remove": 0},
            {"kept_click": "practice-kept-cancel"},
        ],
        [
            _practice({}, kept["listing"]),
            _trends(kept["trends"]),
            _plan_run(GOAL_SET, params, set_plan),
            _confirmed(GOAL_SET, params, set_plan),
            _plan_run(GOAL_REMOVE, remove_params, remove_plan),
        ],
    )  # fmt: skip
    filled, planned, confirmed, removing, cancelled = _steps_of(out)
    assert filled["spellDisabled"] is False
    assert _bodies(planned) == [{"command": list(GOAL_SET), "params": params}]
    assert planned["plan"] == "New goal: Bane of Agony uptime: at least 90%"
    assert _bodies(confirmed) == [
        {"command": list(GOAL_SET), "params": params, "confirm": "t" * 43},
        {"command": list(TRENDS), "params": {}},
    ]
    assert confirmed["status"] == "Goal set."
    assert _bodies(removing) == [{"command": list(GOAL_REMOVE), "params": remove_params}]
    assert removing["plan"] == "Remove the goal Corruption uptime: at least 60%"
    assert cancelled["confirmHidden"] is True and cancelled["status"] == "Nothing was changed."
    assert _bodies(cancelled) == []


def test_a_goal_form_missing_its_parts_runs_nothing(page: Any, tmp_path: Path) -> None:
    kept = _kept(tmp_path)
    trends = json.loads(kept["trends"])
    uptime = str([m["metric"] for m in trends["metrics"]].index("uptime"))
    out = _drive(
        tmp_path / "node",
        [
            {"practice_tab": True},
            {"kept_click": "practice-goal-set"},
            {"kept_set": {"practice-goal-metric": uptime, "practice-goal-target": "95"}},
            {"kept_click": "practice-goal-set"},
        ],
        [_practice({}, kept["listing"]), _trends(kept["trends"])],
    )
    no_target, no_spell = _steps_of(out)
    assert (
        no_target["status"] == "Type a target first, such as 95%."
        and no_target["statusRole"] == "alert"
    )
    assert no_spell["status"] == "Name the spell, buff or debuff first."
    assert _bodies(no_target) == [] and _bodies(no_spell) == []


def test_a_plan_that_changes_nothing_says_so(page: Any, tmp_path: Path) -> None:
    kept = _kept(tmp_path)
    trends = json.loads(kept["trends"])
    gcd = str([m["metric"] for m in trends["metrics"]].index("gcd-busy"))
    params = {"metric": "gcd-busy", "target": "50"}
    same = {
        "dry_run": True,
        "changed": False,
        "plan_lines": ["The goal is already Busy casting or on the global cooldown: at least 50%; nothing would change."],
        "file": "practice.json",
        "goal": None,
        "dropped": None,
        "goals": trends["goals"],
    }  # fmt: skip
    out = _drive(
        tmp_path / "node",
        [
            {"practice_tab": True},
            {"kept_set": {"practice-goal-metric": gcd, "practice-goal-target": "50"}},
            {"kept_click": "practice-goal-set"},
        ],
        [
            _practice({}, kept["listing"]),
            _trends(kept["trends"]),
            {"command": list(GOAL_SET), "params": params, "stdout": json.dumps(same)},
        ],
    )
    (view,) = _steps_of(out)
    assert view["confirmHidden"] is True and view["status"] == same["plan_lines"][0]
    assert view["statusRole"] == "status"


def test_no_kept_sessions_says_how_to_keep_one(page: Any, tmp_path: Path) -> None:
    listing, trends = _cli(tmp_path, [["log", "practice"], ["log", "practice-trends"]])
    out = _drive(
        tmp_path / "node",
        [{"practice_tab": True}, {"kept": True}],
        [_practice({}, listing), _trends(trends)],
    )
    (view,) = _steps_of(out)
    assert view["tableWords"] == [
        "No kept sessions yet: show a segment, then choose Keep this segment for trends."
    ]
    assert view["goals"] == ["No goals yet: set one below."]
    assert view["dots"] == [] and view["rows"] == []


def test_hostile_names_are_text_and_never_values_constructed(page: Any, tmp_path: Path) -> None:
    """CONSTRUCTED: a kept session whose character, label and spell names
    hold markup and a right-to-left override: shown as text, the override as
    a visible code, and never an option's value."""
    kept = _kept(tmp_path)
    trends = json.loads(kept["trends"])
    evil = "<img src=x onerror=alert(1)>\u202eKcah"
    for row in trends["rows"]:
        row["session"]["character"] = evil
        row["session"]["label"] = evil
        row["session"]["numbers"]["debuffs"][0]["name"] = evil
    trends["characters"] = [evil]
    trends["goal_words"] = [evil, evil]
    out = _drive(
        tmp_path / "node",
        [{"practice_tab": True}, {"kept_set": {"practice-trends-who": "1"}}, {"kept": True}],
        [_practice({}, kept["listing"]), _trends(json.dumps(trends))],
    )
    (view,) = _steps_of(out)
    shown = "<img src=x onerror=alert(1)>⟨U+202E⟩Kcah"
    assert view["who"][1] == {"text": shown, "value": "1"}
    assert any(o["text"] == shown + " uptime on at least one" for o in view["metrics"])
    assert all(o["value"].isdigit() for o in view["metrics"] + view["who"])
    assert {r[2] for r in view["rows"]} == {shown} and {r[3] for r in view["rows"]} == {shown}
    assert view["goals"][0] == shown + " Remove"
