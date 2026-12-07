"""The Addons view's "Crashes" panel (M25-42): per flavor, what
`addons crashes --json` read from Errors/, the first time the Addons view
is shown.

The page is driven under Node with the harness of `test_ui_account.py`,
fed what the real CLI printed through the real server. The install is that
module's two captures side by side; the launch client's folder is given the
two real crash reports of `fixtures/macos-71309/forever/Errors/`
(`cross-capture`: another capture's folder). Tests labelled `constructed`
edit what the page reads or add files written for the test. Nothing reads
or writes a real install.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

import test_ui_account as hub_tab
from test_ui_explorer import RLO

both = hub_tab.both
home = hub_tab.home
server = hub_tab.server
no_env_flavor = hub_tab.no_env_flavor

BETA = hub_tab.BETA
FOREVER = hub_tab.FOREVER
CRASHES = ["addons", "crashes"]
ERRORS = Path(__file__).resolve().parent / "fixtures" / "macos-71309" / "forever" / "Errors"

_VIEW = r"""
function crashesView() {
  const blocks = ids["crashes-lines"].children.map((li) => ({
    flavor: (li.children.find((e) => e.tagName === "h4") || { textContent: null }).textContent,
    items: li.all().filter((e) => has(e, "crashes-item")).map((e) => e.textContent),
    files: li.all().filter((e) => has(e, "crashes-file")).map((e) => e.textContent),
    clear: li.all().filter((e) => has(e, "crashes-clear")).map((e) => e.textContent),
    errors: li.all().filter((e) => has(e, "crashes-error")).map((e) => e.textContent),
  }));
  return {
    blocks: blocks,
    status: ids["crashes-status"].textContent,
    statusRole: ids["crashes-status"].getAttribute("role"),
  };
}
"""

_STEPS = r"""
      } else if (step.crashes_open !== undefined) {
        const before = requests.length;
        ids["sec-addons"].fire("click");
        for (let n = 0; n < 8; n++) await tick();
        out.steps.push({ crashes: crashesView(), newRequests: requests.slice(before) });
      } else if (step.crashes !== undefined) {
        out.steps.push({ crashes: crashesView() });
"""

_ANCHOR = hub_tab._ANCHOR
_VIEW_ANCHOR = hub_tab._VIEW_ANCHOR
_HUB_HARNESS = hub_tab._harness


def _harness() -> str:
    text = _HUB_HARNESS()
    assert text.count(_ANCHOR) == 1 and text.count(_VIEW_ANCHOR) == 1
    text = text.replace(_VIEW_ANCHOR, _VIEW + _VIEW_ANCHOR, 1)
    return text.replace(_ANCHOR, _STEPS.lstrip("\n") + _ANCHOR, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = hub_tab._harness
    hub_tab._harness = _harness
    try:
        return hub_tab._drive(folder, scenario)
    finally:
        hub_tab._harness = original


def _scenario(server: Any, steps: list[dict[str, Any]]) -> dict[str, Any]:
    scenario = hub_tab._scenario(server, steps)
    for flavor in (BETA, FOREVER):
        run = hub_tab._run_of(server, CRASHES, {"flavor": flavor})
        assert run["exit_code"] == 0, run["stderr"]
        scenario["runs"].append(run)
    return scenario


def _crash_run(scenario: dict[str, Any], flavor: str) -> dict[str, Any]:
    [run] = [
        r for r in scenario["runs"] if r["command"] == CRASHES and r["params"] == {"flavor": flavor}
    ]
    return run


def _blocks(view: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {b["flavor"]: b for b in view["blocks"]}


def _reports(root: Path) -> None:
    shutil.copytree(ERRORS, root / FOREVER / "Errors")


# ─── the panel ───────────────────────────────────────────────────────────────


def test_the_page_holds_the_panel_in_the_addons_section(server: Any) -> None:
    body = hub_tab._page(server).body.decode("utf-8")
    view = body[body.index('<section id="addons-view"') : body.index('<section id="explorer-view"')]
    assert (
        '<div id="crashes" class="panel crashes" role="region" aria-labelledby="crashes-heading">'
        in view
    )
    assert '<h3 id="crashes-heading">Crashes</h3>' in view
    assert '<p id="crashes-status" role="status"></p>' in view
    assert view.index('id="sources"') < view.index('id="crashes"') < view.index('class="about"')
    assert "<code>wowlab addons crashes</code>" in view
    assert "[verify]" not in view


def test_cross_capture_reports_are_listed_newest_first_per_flavor(
    server: Any, both: Path, tmp_path: Path
) -> None:
    _reports(both)
    steps = [{"crashes": True}, {"crashes_open": True}, {"crashes_open": True}]
    out = _drive(tmp_path / "node", _scenario(server, steps))
    before, shown, again = out["steps"]
    assert before["crashes"]["blocks"] == []  # nothing read until the view is shown
    reads = [
        {"command": CRASHES, "params": {"flavor": BETA}},
        {"command": CRASHES, "params": {"flavor": FOREVER}},
    ]
    assert [r for r in hub_tab._bodies(out["requests"]) if r["command"] == CRASHES] == reads
    assert shown["crashes"]["status"] == "" and shown["crashes"]["statusRole"] == "status"
    blocks = _blocks(shown["crashes"])
    assert list(blocks) == [BETA, FOREVER]
    assert blocks[BETA]["clear"] == [
        "No Errors folder. A crash may not always leave a report here."
    ]
    forever = blocks[FOREVER]
    assert forever["errors"] == []
    assert [re.sub(r"\s+", " ", i) for i in forever["items"]] == [
        "2026-11-20 11:50:20 SIGTERM [HANG]: Terminated, process 43169"
        "2026-11-20_11.50.20_Crash_43169.txt",
        "2026-11-20 11:17:07 SIGTERM [HANG]: Terminated, process 25640"
        "2026-11-20_11.17.07_Crash_25640.txt",
    ]
    assert forever["files"] == [
        "2026-11-20_11.50.20_Crash_43169.txt",
        "2026-11-20_11.17.07_Crash_25640.txt",
    ]
    # Shown again, nothing is read again.
    assert [r for r in hub_tab._bodies(again["newRequests"]) if r["command"] == CRASHES] == []


def test_an_unread_report_says_why_constructed(server: Any, both: Path, tmp_path: Path) -> None:
    errors = both / FOREVER / "Errors"
    errors.mkdir()
    (errors / "2026-11-20_11.17.07_Crash_1.txt").write_bytes(b"App: \xff\n")
    out = _drive(tmp_path / "node", _scenario(server, [{"crashes_open": True}]))
    [item] = _blocks(out["steps"][0]["crashes"])[FOREVER]["items"]
    assert "not text wowlab can read (not UTF-8 text (byte 5))" in item


def test_a_failed_run_is_said_in_its_block_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    _reports(both)
    scenario = _scenario(server, [{"crashes_open": True}])
    run = _crash_run(scenario, FOREVER)
    run["exit_code"], run["stdout"], run["stderr"] = 1, "", "wowlab: something went wrong"
    out = _drive(tmp_path / "node", scenario)
    blocks = _blocks(out["steps"][0]["crashes"])
    assert blocks[FOREVER]["errors"] == ["wowlab: something went wrong"]
    assert blocks[FOREVER]["items"] == []
    assert blocks[BETA]["errors"] == []


def test_unrecognised_and_unread_lines_are_counted_apart_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    _reports(both)
    scenario = _scenario(server, [{"crashes_open": True}])
    run = _crash_run(scenario, FOREVER)
    report = json.loads(run["stdout"])
    report["crashes"]["reports"][0]["text"]["unclassified"] = 2
    report["crashes"]["reports"][1]["text"]["tail_lines"] = 1
    run["stdout"] = json.dumps(report)
    out = _drive(tmp_path / "node", scenario)
    first, second = _blocks(out["steps"][0]["crashes"])[FOREVER]["items"]
    assert "process 43169, 2 lines wowlab does not recognise" in first
    assert "past wowlab's limit" not in first
    assert "process 25640, 1 more line past wowlab's limit, not read" in second
    assert "does not recognise" not in second


def test_hostile_report_text_is_shown_not_applied_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    _reports(both)
    scenario = _scenario(server, [{"crashes_open": True}])
    run = _crash_run(scenario, FOREVER)
    report = json.loads(run["stdout"])
    for crash in report["crashes"]["reports"]:
        crash["text"]["exception"] = f"<img src=x>{RLO}Evil"
    run["stdout"] = json.dumps(report)
    out = _drive(tmp_path / "node", scenario)
    items = _blocks(out["steps"][0]["crashes"])[FOREVER]["items"]
    assert items and all("<img src=x>⟨U+202E⟩Evil, process" in i for i in items)


# ─── what the section may do ─────────────────────────────────────────────────


def test_the_section_runs_only_addons_crashes_and_changes_nothing() -> None:
    script = (hub_tab.first_stage._TEMPLATES / "page.js").read_text(encoding="utf-8")
    start = script.index("// ─── crash reports (M25-42)")
    body = script[start : script.index("// ─── where each addon came from (M22-16)", start)]
    assert re.findall(r"runJson\(([^)]*)\)", body) == [
        '["addons", "crashes"], { flavor: folder }, false, true'
    ]
    for word in (r"\bconfirm\b", r"\byes\b", "innerHTML", "setAttribute", r"fetch\(", "href"):
        assert not re.search(word, body), word
    assert script.count("loadCrashes()") - script.count("function loadCrashes()") == 1
    assert 'if (name === "addons") alone(crashesSay, () => loadCrashes());' in script
