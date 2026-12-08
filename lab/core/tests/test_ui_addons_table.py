"""The Addons page as a table, with fixes in place (M25-21).

Per flavor, one table of every addon folder: name, version, source, status
chips (OK, made for another version, missing dependency, can't be checked,
error), size, last changed and per-row actions; under it, the issues with a
button each. Every fix is a command with a plan: the page posts the plan run
(never an answer yes), shows the server's plan lines and Confirm, and
Confirm posts the plan's own command and parameters with the server's
token. Backups are profiles. M25-54: Scan the addons runs `addons scan` on
its click only (the real CLI's report of the captures, whose TOCs name Lua
files they do not hold), a chip per addon and the flags in the row's detail.

The page is driven under Node with the harness of
`test_ui_account_patch_day.py` (the Account tab's, over `test_ui_explorer`'s
stand-in DOM), fed what the real CLI printed through the real server: the
two captures side by side (`constructed`, L8, as that module says). The plan
replies of `addons disable`, `addons enable`, `sv remove-orphans` and `cvar
set` are the real server's, run with the parameters the page builds, so the
server's own confirm step answers them. Constructed, as labelled: report
fields edited before the page reads them (a status the captures do not hold,
an app's record of an addon, a hostile address), the confirmed replies, and
the profile replies, whose names carry the time. Nothing reads or writes a
real install, and no confirmed run reaches the CLI.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest
import test_ui_account as hub_tab
import test_ui_account_patch_day as card
from test_ui_explorer import RLO, _run, _send

from wowlab_core import ui
from wowlab_core.cli._cmd_addons import _SCAN_API, _SCAN_FLAGS, _SCAN_LIMITS, _SCAN_NO_API

both = card.both
home = card.home
server = card.server
no_env_flavor = card.no_env_flavor

BETA = card.BETA
FOREVER = card.FOREVER
CHECK = card.CHECK
SV_LIST = card.SV_LIST
LIST = ["addons", "list"]
DISABLE = ["addons", "disable"]
ENABLE = ["addons", "enable"]
ORPHANS = ["sv", "remove-orphans"]
CVAR = ["cvar", "set"]
SAVE = ["profile", "save"]
PROFILES = ["profile", "list"]
PROFILE = ["profile", "show"]
APPLY = ["profile", "apply"]
ACCOUNT = "90000001#6"
CHARACTER = "Labrealmb Partb Partc Partd/Labchard"
WAGO_PAGE = "https://addons.wago.io/addons/deadly-boss-mods-dbm"
_SCRIPT = Path(ui.__file__).resolve().parent / "templates" / "page.js"

_VIEW = r"""
ctx.URL = URL; // as test_ui_dressing.py gives it: a link's address is parsed
// Replies the scenario holds for one run (M25-21): matched on the command,
// its parameters (or only the command, with `any_params`) and the confirm
// token it carries, if any.
const addonStandIn = ctx.fetch;
ctx.fetch = async (url, opts) => {
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  if (body && String(url).startsWith("/api/run")) {
    for (const r of scenario.addon_replies || []) {
      if (canon(r.command) !== canon(body.command)) continue;
      if (!r.any_params && canon(r.params) !== canon(body.params || {})) continue;
      if ((r.confirm || null) !== (body.confirm || null)) continue;
      requests.push({ url: String(url), body: body });
      return answer(r.reply);
    }
  }
  return addonStandIn(url, opts);
};
function addonsView() {
  const blocks = ids["addons-tables"].children.map((b) => ({
    flavor: (b.children.find((e) => e.tagName === "h4") || { textContent: null }).textContent,
    all: b.all().filter((e) => e.tagName === "button" && has(e, "addons-do") && !e.all().length &&
      !b.all().some((t) => t.tagName === "tr" && t.all().includes(e))).map((e) => e.textContent),
    text: b.textContent,
    head: b.all().filter((e) => e.tagName === "th" && e.scope === "col").map((e) => e.textContent),
    rows: b.all().filter((e) => e.tagName === "tr" && has(e, "addons-row")).map((tr) => ({
      name: tr.children[0].children[0].textContent,
      cells: tr.children.slice(1, 6).map((c) => c.textContent),
      titles: tr.children.slice(1, 6).map((c) => c.title),
      chips: tr.all().filter((e) => has(e, "addon-chip")).map((e) => [e.className, e.textContent]),
      chipTitles: tr.all().filter((e) => has(e, "addon-chip")).map((e) => e.title),
      // M25-54: the scan's flags, in the status cell's detail.
      flags: tr.all().filter((e) => e.tagName === "li").map((e) => e.textContent),
      flagSummary: tr.all().filter((e) => e.tagName === "summary").map((e) => e.textContent),
      flagLimits: tr.all().filter((e) => has(e, "addon-flags-limits")).map((e) => e.textContent),
      actions: tr.all().filter((e) => e.tagName === "button" && has(e, "addons-do"))
        .map((e) => [e.textContent, e.disabled]),
    })),
  }));
  const fixes = ids["patch-day-lines"].all().filter((e) => e.tagName === "button" && has(e, "addons-do"))
    .map((e) => e.textContent);
  const t = (id) => ids[id].textContent;
  return {
    blocks: blocks,
    fixes: fixes,
    status: t("addons-table-status"),
    act: {
      hidden: ids["addons-act"].hidden,
      heading: t("addons-act-heading"),
      words: t("addons-act-words"),
      pickHidden: ids["addons-act-pick-box"].hidden,
      pickLabel: t("addons-act-pick-label"),
      pick: ids["addons-act-pick"].all().filter((o) => o.tagName === "option").map((o) => o.textContent),
      groups: ids["addons-act-pick"].children.filter((o) => o.tagName === "optgroup").map((o) => o.label),
      planHidden: ids["addons-act-plan"].hidden,
      linkHidden: ids["addons-act-link-box"].hidden,
      link: ids["addons-act-link"].href || null,
      linkText: t("addons-act-link"),
      status: t("addons-act-status"),
      statusRole: ids["addons-act-status"].getAttribute("role"),
      confirmBoxHidden: ids["addons-act-confirm-box"].hidden,
      confirmHidden: ids["addons-act-confirm"].hidden,
      confirm: t("addons-act-confirm"),
      planLines: t("addons-act-plan-lines"),
      note: t("addons-act-note"),
      said: t("addons-act-said"),
    },
  };
}
async function addonsSettle() {
  for (let i = 0; i < 40; i++) await tick();
}
"""

_STEPS = r"""
      } else if (step.addons_open !== undefined) {
        const before = requests.length;
        ids["sec-addons"].fire("click"); await addonsSettle();
        out.steps.push({ addons: addonsView(), newRequests: requests.slice(before) });
      } else if (step.addons_do !== undefined) {
        const where = step.row === undefined ? [...ids["patch-day-lines"].all(), ...ids["addons-tables"].all()]
          : ids["addons-tables"].all().filter((e) => e.tagName === "tr" && has(e, "addons-row") &&
              e.children[0].children[0].textContent === step.row).flatMap((tr) => tr.all());
        const buttons = where.filter((e) => e.tagName === "button" && has(e, "addons-do") && e.textContent === step.addons_do);
        const button = buttons[step.nth || 0];
        if (!button) { out.steps.push({ missing: step.addons_do }); continue; }
        const before = requests.length;
        button.fire("click"); await addonsSettle();
        out.steps.push({ addons: addonsView(), newRequests: requests.slice(before) });
      } else if (step.addons_scan !== undefined) {
        // M25-54: the flavor block's Scan the addons.
        const block = ids["addons-tables"].children.find((b) =>
          (b.children.find((e) => e.tagName === "h4") || { textContent: null }).textContent === step.addons_scan);
        const button = (block ? block.all() : []).find((e) => e.tagName === "button" && e.textContent === "Scan the addons");
        if (!button) { out.steps.push({ missing: "Scan the addons" }); continue; }
        const before = requests.length;
        button.fire("click"); await addonsSettle();
        out.steps.push({ addons: addonsView(), newRequests: requests.slice(before) });
      } else if (step.addons_plan !== undefined) {
        ids["addons-act-pick"].value = String(step.addons_plan);
        const before = requests.length;
        ids["addons-act-plan"].fire("click"); await addonsSettle();
        out.steps.push({ addons: addonsView(), newRequests: requests.slice(before) });
      } else if (step.addons_confirm !== undefined) {
        const before = requests.length;
        ids["addons-act-confirm"].fire("click"); await addonsSettle();
        out.steps.push({ addons: addonsView(), newRequests: requests.slice(before) });
"""


def _harness() -> str:
    text = card._harness()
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


def _scenario(server: Any, steps: list[dict[str, Any]]) -> dict[str, Any]:
    """The patch-day card's runs, and `addons list` of each flavor, as the
    real CLI printed them through the real server."""
    scenario = card._scenario(server, [{"addons_open": True}, *steps])
    for flavor in (BETA, FOREVER):
        run = hub_tab._run_of(server, LIST, {"flavor": flavor})
        assert run["exit_code"] == 0, run["stderr"]
        scenario["runs"].append(run)
    scenario["addon_replies"] = []
    return scenario


def _run_of(scenario: dict[str, Any], command: list[str], flavor: str) -> dict[str, Any]:
    [run] = [
        r
        for r in scenario["runs"]
        if r["command"] == command
        and r["params"].get("flavor") == flavor
        and (command != SV_LIST or r["params"].get("orphans") is True)
    ]
    return run


def _edit(scenario: dict[str, Any], command: list[str], flavor: str, change: Any) -> None:
    """Constructed: the report of `command` for `flavor`, edited by `change`."""
    run = _run_of(scenario, command, flavor)
    report = json.loads(run["stdout"])
    change(report)
    run["stdout"] = json.dumps(report)


def _real_plan(server: Any, command: list[str], params: dict[str, Any]) -> dict[str, Any]:
    """The real server's plan reply for `command` with `params`."""
    reply = _run(server, command, params)
    assert reply.status == 200, reply.body[:300]
    result: dict[str, Any] = reply.json()
    return result


def _hold(
    scenario: dict[str, Any],
    command: list[str],
    params: dict[str, Any] | None,
    reply: dict[str, Any],
    confirm: str | None = None,
) -> None:
    scenario["addon_replies"].append(
        {
            "command": command,
            "params": params or {},
            "any_params": params is None,
            "confirm": confirm,
            "reply": reply,
        }
    )


def _done(report: dict[str, Any], note: str = "") -> dict[str, Any]:
    """Constructed: a confirmed run that wrote."""
    return {
        "exit_code": 0,
        "timed_out": False,
        "truncated": False,
        "outcome": {"text": "Done: the change is written.", "alert": False},
        "stdout": json.dumps(report),
        "stderr": "",
        "confirm": {"stage": "confirmed", "note": note},
    }


def _ran(reply: dict[str, Any], report: Any) -> dict[str, Any]:
    """Constructed: a plain run that printed `report`."""
    return {
        "exit_code": 0,
        "timed_out": False,
        "truncated": False,
        "outcome": {"text": "It ran.", "alert": False},
        "stdout": json.dumps(report),
        "stderr": "",
        **reply,
    }


def _addons(out: dict[str, Any], at: int = 0) -> dict[str, Any]:
    view: dict[str, Any] = out["steps"][at]["addons"]
    return view


def _block(view: dict[str, Any], flavor: str) -> dict[str, Any]:
    [block] = [b for b in view["blocks"] if b["flavor"] == flavor]
    return block


def _row(view: dict[str, Any], flavor: str, name: str) -> dict[str, Any]:
    [row] = [r for r in _block(view, flavor)["rows"] if r["name"] == name]
    return row


def _bodies(step: dict[str, Any]) -> list[dict[str, Any]]:
    return [r["body"] for r in step["newRequests"] if r["body"] is not None]


# ─── the table ───────────────────────────────────────────────────────────────


def test_the_table_lists_every_addon_with_its_columns_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [])
    out = _drive(tmp_path / "node", scenario)
    view = _addons(out)
    for flavor in (BETA, FOREVER):
        block = _block(view, flavor)
        check = json.loads(_run_of(scenario, CHECK, flavor)["stdout"])["check"]
        listed = json.loads(_run_of(scenario, LIST, flavor)["stdout"])
        assert block["head"] == [
            "Name",
            "Version",
            "Source",
            "Status",
            "Size",
            "Last changed",
            "Actions",
        ]
        assert [r["name"] for r in block["rows"]] == [a["name"] for a in check["addons"]]
        # M25-54 adds Scan the addons, one per flavor, after the two backups; M25-25 adds Update all….
        assert block["all"] == [
            "Save a copy of all addons",
            "Restore all addons…",
            "Scan the addons",
            "Update all…",
        ]
        sizes = {s["folder"]: s for s in listed["sizes"]}
        for row in block["rows"]:
            size = sizes[row["name"]]
            # The size, with the exact bytes in its title; the day of the
            # newest file, with its time in the title.
            assert row["titles"][3].startswith(f"{size['bytes']:,} byte")
            assert re.fullmatch(r"[0-9.]+ (KB|MB|GB)|[0-9,]+ bytes?", row["cells"][3])
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", row["cells"][4])
            assert row["titles"][4].startswith("Newest file time on disk: " + row["cells"][4] + " ")
            # M25-25: and Update… after On or off….
            assert [a[0] for a in row["actions"]] == [
                "On or off…",
                "Update…",
                "Save a copy",
                "Restore…",
            ]
        # The version is the one its TOC gives: a counted TOC's first.
        for addon in check["addons"]:
            counted = [t for t in addon["tocs"] if t["file"] in addon["counted_tocs"]]
            given = [t["version"] for t in [*counted, *addon["tocs"]] if t["version"]]
            assert _row(view, flavor, addon["name"])["cells"][0] == (given[0] if given else "")
    assert any(r["cells"][0] for r in _block(view, FOREVER)["rows"])
    # The source: a folder in neither app's list.
    assert _row(view, BETA, "DBM-Brawlers")["cells"][1] in ("By hand or another app", "")


def test_each_status_is_a_chip_constructed(server: Any, both: Path, tmp_path: Path) -> None:
    scenario = _scenario(server, [])

    def statuses(report: dict[str, Any]) -> None:
        addons = report["check"]["addons"]
        base = addons[0]
        current = copy.deepcopy(base)
        current.update(
            name="Constructed-OK",
            path="Interface/AddOns/Constructed-OK",
            out_of_date=False,
            no_toc_for_client=False,
            missing_dependencies=[],
            unloadable_dependencies=[],
        )
        for toc in current["tocs"]:
            toc["interface_status"] = "matches"
        current["counted_tocs"] = [t["file"] for t in current["tocs"]]
        unchecked = copy.deepcopy(current)
        unchecked.update(name="Constructed-None", path="Interface/AddOns/Constructed-None")
        for toc in unchecked["tocs"]:
            toc["interface_status"] = "none"
        broken = copy.deepcopy(current)
        broken.update(
            name="Constructed-NoToc",
            path="Interface/AddOns/Constructed-NoToc",
            selection="no_toc",
            tocs=[],
            counted_tocs=[],
        )
        addons.extend([current, unchecked, broken])

    _edit(scenario, CHECK, BETA, statuses)
    out = _drive(tmp_path / "node", scenario)
    view = _addons(out)
    chips = {r["name"]: r["chips"] for r in _block(view, BETA)["rows"]}
    assert chips["Constructed-OK"] == [["addon-chip addon-chip-ok", "OK"]]
    assert chips["Constructed-None"] == [["addon-chip addon-chip-unchecked", "Can't be checked"]]
    assert chips["Constructed-NoToc"] == [["addon-chip addon-chip-error", "Error"]]
    # The captured DBM-Brawlers: made for another version, and missing DBM-Core.
    assert chips["DBM-Brawlers"] == [
        ["addon-chip addon-chip-needs", "Missing dependency"],
        ["addon-chip addon-chip-late", "Made for another version"],
    ]


def test_a_later_check_has_a_place_for_its_chip() -> None:
    script = _SCRIPT.read_text(encoding="utf-8")
    # M25-54: the scan's chip is the first, and so far the only, further chip.
    assert script.count("const ADDON_EXTRA_CHIPS = [addonScanChip];") == 1
    assert "for (const more of ADDON_EXTRA_CHIPS) {" in script


def test_the_source_is_the_apps_record_constructed(server: Any, both: Path, tmp_path: Path) -> None:
    scenario = _scenario(server, [])

    def recorded(report: dict[str, Any]) -> None:
        sources = report["sources"]
        [folder] = [f for f in sources["folders"] if f["folder"] == "DBM-Brawlers"]
        folder.update(claims=[{"manager": "WowUp", "record_id": "constructed"}], unclaimed=False)
        sources["records"].append(_record(WAGO_PAGE))

    _edit(scenario, LIST, BETA, recorded)
    out = _drive(tmp_path / "node", scenario)
    assert _row(_addons(out), BETA, "DBM-Brawlers")["cells"][1] == "Wago (WowUp)"


def _record(url: str) -> dict[str, Any]:
    """Constructed: WowUp's record of DBM-Brawlers."""
    return {
        "manager": "WowUp",
        "record_id": "constructed",
        "name": "DBM - Brawlers",
        "provider": "Wago",
        "provider_known": True,
        "external_url": url,
        "installed_version": None,
        "latest_version": None,
        "update_available": None,
        "ignored": None,
        "installation": "this_folder",
        "installation_folder": None,
        "folders_here": ["DBM-Brawlers"],
        "folders_missing": [],
        "same_name_here": [],
        "toc_versions": [],
        "version_check": "unknown",
        "stale": False,
        "stale_why": [],
    }


# ─── the fixes ───────────────────────────────────────────────────────────────


def _disable_params() -> dict[str, Any]:
    return {"addon": "DBM-Brawlers", "character": CHARACTER, "account": ACCOUNT, "flavor": BETA}


def test_turning_an_addon_off_plans_then_confirms_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(
        server,
        [
            {"addons_do": "On or off…", "row": "DBM-Brawlers"},
            {"addons_plan": 0},
            {"addons_confirm": True},
        ],
    )
    params = _disable_params()
    plan = _real_plan(server, DISABLE, params)
    # The real server's step: a plan with a token, never a yes.
    assert plan["confirm"]["stage"] == "plan"
    token = plan["confirm"]["token"]
    _hold(scenario, DISABLE, params, plan)
    report = json.loads(plan["stdout"])
    _hold(scenario, DISABLE, params, _done(dict(report, written=True)), confirm=token)
    out = _drive(tmp_path / "node", scenario)
    opened, planned, confirmed = out["steps"][1:4]
    act = opened["addons"]["act"]
    assert not act["hidden"]
    assert act["heading"] == "Turn DBM-Brawlers off or on"
    # The capture's AddOns.txt does not list DBM-Brawlers, or lists it on:
    # Turn off first, and Turn on too when it is at the game's default.
    assert act["pick"][0].startswith(f"Turn off for {CHARACTER}")
    assert act["groups"] == ["Labchard"]
    assert "Some characters have two AddOns.txt files" in act["words"]
    assert "as the AddOns list" not in act["words"]
    assert not act["planHidden"]
    assert _bodies(opened) == []
    assert _bodies(planned) == [{"command": DISABLE, "params": params}]
    act = planned["addons"]["act"]
    assert not act["confirmHidden"]
    assert act["confirm"] == plan["confirm"]["label"]
    assert act["planLines"] == "\n".join(plan["confirm"]["plan_lines"])
    assert "DBM-Brawlers" in act["planLines"]
    # Confirm: the plan's command and parameters, and the server's token.
    assert _bodies(confirmed)[0] == {"command": DISABLE, "params": params, "confirm": token}
    assert confirmed["addons"]["act"]["status"] == "Done: the change is written."
    # Then the addons are read again.
    assert {"command": CHECK, "params": {"flavor": BETA}} in _bodies(confirmed)


def test_an_addon_off_for_a_character_is_turned_on_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(
        server, [{"addons_do": "On or off…", "row": "DBM-Brawlers"}, {"addons_plan": 0}]
    )

    def off(report: dict[str, Any]) -> None:
        [addon] = [a for a in report["check"]["addons"] if a["name"] == "DBM-Brawlers"]
        realm, character = CHARACTER.split("/")
        addon["characters"] = [
            {
                "account": ACCOUNT,
                "realm_folder": realm,
                "character_folder": character,
                "state": "disabled",
                "enabled": False,
            }
        ]

    _edit(scenario, CHECK, BETA, off)
    params = _disable_params()
    _hold(scenario, ENABLE, params, _real_plan(server, ENABLE, params))
    out = _drive(tmp_path / "node", scenario)
    # The capture's account also holds a Labchard-<Second> folder, so this
    # one is marked as the first-name folder.
    [choice] = out["steps"][1]["addons"]["act"]["pick"]
    assert choice.startswith(f"Turn on for {CHARACTER}")
    assert _bodies(out["steps"][2]) == [{"command": ENABLE, "params": params}]


def test_removing_orphans_plans_one_addons_or_all_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(
        server,
        [{"addons_do": "Remove"}, {"addons_do": "Remove all of them"}],
    )
    one = {"flavor": BETA, "addon": "DBM-Party-Vanilla"}
    every = {"flavor": BETA}
    plan_one = _real_plan(server, ORPHANS, one)
    plan_all = _real_plan(server, ORPHANS, every)
    for plan in (plan_one, plan_all):
        assert plan["confirm"]["stage"] == "plan"
    _hold(scenario, ORPHANS, one, plan_one)
    _hold(scenario, ORPHANS, every, plan_all)
    out = _drive(tmp_path / "node", scenario)
    view = _addons(out)
    # One Remove per addon whose saved data is listed, then Remove all.
    assert view["fixes"].count("Remove all of them") == 2  # each flavor that has orphans
    first, second = out["steps"][1:3]
    assert _bodies(first) == [{"command": ORPHANS, "params": one}]
    assert first["addons"]["act"]["heading"] == "Remove DBM-Party-Vanilla's saved data"
    assert first["addons"]["act"]["planLines"] == "\n".join(plan_one["confirm"]["plan_lines"])
    assert not first["addons"]["act"]["confirmHidden"]
    assert _bodies(second) == [{"command": ORPHANS, "params": every}]


def test_load_out_of_date_ticks_the_games_box_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"addons_do": "Load out of date addons"}])
    params = {"flavor": BETA, "name": "checkAddonVersion", "value": "0"}
    plan = _real_plan(server, CVAR, params)
    _hold(scenario, CVAR, params, plan)
    out = _drive(tmp_path / "node", scenario)
    step = out["steps"][1]
    assert _bodies(step) == [{"command": CVAR, "params": params}]
    act = step["addons"]["act"]
    if plan["confirm"] and plan["confirm"].get("token"):
        assert not act["confirmHidden"]
    else:
        # The capture's box is already ticked: nothing would change.
        assert act["status"] == "Nothing would change: it is already so."


def test_a_missing_dependency_links_to_the_page_of_the_addon_that_needs_it_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"addons_do": "Where to get it"}])

    def recorded(report: dict[str, Any]) -> None:
        sources = report["sources"]
        [folder] = [f for f in sources["folders"] if f["folder"] == "DBM-Brawlers"]
        folder.update(claims=[{"manager": "WowUp", "record_id": "constructed"}], unclaimed=False)
        sources["records"].append(_record(WAGO_PAGE))

    _edit(scenario, LIST, BETA, recorded)
    out = _drive(tmp_path / "node", scenario)
    step = out["steps"][1]
    # A link, opened by the player's click; no run.
    assert _bodies(step) == []
    act = step["addons"]["act"]
    assert act["heading"] == "What DBM-Brawlers needs"
    assert act["words"].startswith("DBM-Brawlers needs DBM-Core, which is not installed.")
    assert not act["linkHidden"]
    assert act["link"] == WAGO_PAGE
    assert act["linkText"] == "Open DBM-Brawlers's page on Wago"
    assert act["planHidden"]


def test_a_record_on_another_site_gets_no_link_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"addons_do": "Where to get it"}])

    def hostile(report: dict[str, Any]) -> None:
        sources = report["sources"]
        [folder] = [f for f in sources["folders"] if f["folder"] == "DBM-Brawlers"]
        folder.update(claims=[{"manager": "WowUp", "record_id": "constructed"}], unclaimed=False)
        sources["records"].append(_record("https://addons.wago.io.example.com/addons/dbm"))

    _edit(scenario, LIST, BETA, hostile)
    out = _drive(tmp_path / "node", scenario)
    act = out["steps"][1]["addons"]["act"]
    assert act["linkHidden"]
    assert act["link"] is None
    assert act["status"].startswith("wowlab knows no page for DBM-Brawlers")


def test_backing_up_one_addon_saves_its_folder_and_saved_data_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"addons_do": "Save a copy", "row": "DBM-Challenges"}])
    sv = hub_tab._run_of(server, SV_LIST, {"flavor": BETA})
    scenario["runs"].append(sv)
    saved = {"profile": {"name": "addon-DBM-Challenges-x", "files": 3}}
    _hold(scenario, SAVE, None, _ran({}, saved))
    out = _drive(tmp_path / "node", scenario)
    step = out["steps"][1]
    listed, save = _bodies(step)
    assert listed == {"command": SV_LIST, "params": {"flavor": BETA}}
    assert save["command"] == SAVE
    params = save["params"]
    assert re.fullmatch(r"addon-DBM-Challenges-\d{8}-\d{6}", params["name"])
    assert params["flavor"] == BETA
    files = json.loads(sv["stdout"])["files"]
    expected = [
        f["path"]
        for f in files
        if f["addon"] and f["addon"].lower() == "dbm-challenges" and not f["backup"]
    ]
    assert params["subtree"] == ["Interface/AddOns/DBM-Challenges", *expected]
    assert set(params) == {"name", "flavor", "subtree"}
    assert step["addons"]["act"]["status"].startswith(
        "Kept DBM-Challenges as addon-DBM-Challenges-x"
    )


def test_backing_up_all_addons_saves_the_addons_preset_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"addons_do": "Save a copy of all addons"}])
    _hold(scenario, SAVE, None, _ran({}, {"profile": {"name": "addons-x", "files": 9}}))
    out = _drive(tmp_path / "node", scenario)
    [save] = _bodies(out["steps"][1])
    assert save["command"] == SAVE
    assert re.fullmatch(r"addons-\d{8}-\d{6}", save["params"]["name"])
    assert save["params"]["preset"] == ["addons"]
    assert save["params"]["flavor"] == BETA


def _profiles() -> dict[str, Any]:
    """Constructed: `profile list --json` with backups of this game folder."""

    def one(name: str, at: str, presets: list[str], flavor: str = BETA) -> dict[str, Any]:
        return {
            "name": name,
            "snapshot_id": name,
            "created_at": at,
            "presets": presets,
            "install_root": "/constructed",
            "flavor_folder": flavor,
            "flavor_version": None,
            "client_running": False,
            "subtrees": 1,
            "files": 1,
            "bytes": 1,
        }

    return {
        "profiles": [
            one("addon-DBM-Challenges-20261201-100000", "2026-12-01T10:00:00Z", []),
            one("addon-DBM-Challenges-20261202-100000", "2026-12-02T10:00:00Z", []),
            one("addon-DBM-Challenges-20261203-100000", "2026-12-03T10:00:00Z", [], FOREVER),
            # Another folder's name that starts the same: never looked into.
            one("addon-DBM-Challenges-Extra-20261204-100000", "2026-12-04T10:00:00Z", []),
            one("addons-20261202-110000", "2026-12-02T11:00:00Z", ["addons"]),
            one("ui-only", "2026-12-02T12:00:00Z", ["ui"]),
        ],
        "damaged": [],
    }


def test_restoring_one_addon_offers_its_backups_then_plans_the_apply_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(
        server, [{"addons_do": "Restore…", "row": "DBM-Challenges"}, {"addons_plan": 0}]
    )
    _hold(scenario, PROFILES, {}, _ran({}, _profiles()))
    held = f"{BETA}/Interface/AddOns/DBM-Challenges"
    for name, subtrees in (
        ("addon-DBM-Challenges-20261202-100000", [held]),
        # The same name's spelling, of another folder: not offered.
        ("addon-DBM-Challenges-20261201-100000", [f"{BETA}/Interface/AddOns/DBM_Challenges"]),
    ):
        _hold(scenario, PROFILE, {"name": name}, _ran({}, {"subtrees": subtrees}))
    plan = {
        "exit_code": 0,
        "timed_out": False,
        "truncated": False,
        "outcome": {"text": "The plan is shown; nothing was changed.", "alert": False},
        "stdout": json.dumps({"dry_run": True, "applied": False}),
        "stderr": "",
        "confirm": {
            "stage": "plan",
            "token": "constructed-token",
            "plan_lines": ["replace Interface/AddOns/DBM-Challenges/DBM-Challenges.toc"],
            "label": "Apply the profile",
            "note": "",
        },
    }
    _hold(scenario, APPLY, {"name": "addon-DBM-Challenges-20261202-100000"}, plan)
    out = _drive(tmp_path / "node", scenario)
    opened, planned = out["steps"][1:3]
    assert [b["command"] for b in _bodies(opened)] == [PROFILES, PROFILE, PROFILE]
    assert [b["params"] for b in _bodies(opened)][1:] == [
        {"name": "addon-DBM-Challenges-20261202-100000"},
        {"name": "addon-DBM-Challenges-20261201-100000"},
    ]
    act = opened["addons"]["act"]
    assert act["pickLabel"] == "Backup"
    assert [p.split(",")[0] for p in act["pick"]] == ["addon-DBM-Challenges-20261202-100000"]
    assert _bodies(planned) == [
        {"command": APPLY, "params": {"name": "addon-DBM-Challenges-20261202-100000"}}
    ]
    assert planned["addons"]["act"]["confirm"] == "Apply the profile"
    assert not planned["addons"]["act"]["confirmHidden"]


def test_restoring_all_addons_offers_the_addons_preset_backups_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"addons_do": "Restore all addons…"}, {"addons_plan": 0}])
    _hold(scenario, PROFILES, {}, _ran({}, _profiles()))
    _hold(scenario, APPLY, {"name": "addons-20261202-110000"}, _ran({}, {"dry_run": True}))
    out = _drive(tmp_path / "node", scenario)
    opened, planned = out["steps"][1:3]
    assert [b["command"] for b in _bodies(opened)] == [PROFILES]
    assert [p.split(",")[0] for p in opened["addons"]["act"]["pick"]] == ["addons-20261202-110000"]
    assert _bodies(planned) == [{"command": APPLY, "params": {"name": "addons-20261202-110000"}}]


# ─── what the page may hold ──────────────────────────────────────────────────


def _section() -> str:
    script = _SCRIPT.read_text(encoding="utf-8")
    start = script.index("  // ─── the addons table (M25-21) ───")
    return script[start : script.index("  // ─── where each addon came from (M22-16) ───")]


def test_nothing_new_writes_outside_the_cli_and_its_confirm_step() -> None:
    section = _section()
    # Runs go through the page's two helpers only; a confirmed run carries
    # the plan's command, parameters and the server's token, never a yes.
    assert "/api/run" not in section
    assert "fetch(" not in section
    assert re.search(r"\byes\s*:", section) is None
    assert '"--yes"' not in section
    assert section.count("confirm: plan.token") == 1
    # The commands it names: the M25-41 fixes, the profile commands and
    # `sv list`, and no other.
    named = set(re.findall(r'const ADDONS_[A-Z_]+ = \["([a-z-]+)", "([a-z-]+)"\];', section))
    # Each run names one of them, or the command of the plan it confirms.
    calls = re.findall(r"\b(?:runJson|postRun)\(\{? ?(?:command: )?([A-Za-z_.]+)", section)
    # M25-54 adds `addons scan`, a read, run on its button's click.
    assert set(calls) <= {
        "ADDONS_SCAN",
        "ADDONS_SV_LIST",
        "ADDONS_SAVE",
        "ADDONS_PROFILES",
        "ADDONS_PROFILE",
        # M25-25: GitHub's releases for one addon, and a pin (wowlab's own data).
        "ADDONS_UPDATES",
        "ADDONS_PIN",
        "command",
        "plan.command",
    }, calls
    assert named == {
        ("addons", "scan"),
        ("addons", "disable"),
        ("addons", "enable"),
        ("sv", "remove-orphans"),
        ("cvar", "set"),
        ("sv", "list"),
        ("profile", "save"),
        ("profile", "list"),
        ("profile", "show"),
        ("profile", "apply"),
        # M25-25: an addon's releases, installed or updated through the plan,
        # and pinned.
        ("addons", "updates"),
        ("addons", "install"),
        ("addons", "update"),
        ("addons", "pin"),
    }
    # The one outside link goes through the page's one check and sink.
    assert section.count("outsideAddress(record.external_url, site)") == 1
    assert section.count("pointLink(link, checked);") == 1


def test_the_page_holds_the_table_and_the_panel(server: Any) -> None:
    body = hub_tab._page(server).body.decode("utf-8")
    view = body[body.index('<section id="addons-view"') : body.index('<section id="live-view"')]
    assert view.index('id="addons-table-panel"') < view.index('id="addons-act"')
    assert view.index('id="addons-act"') < view.index('id="patch-day"')
    assert '<h3 id="addons-table-heading">Your addons</h3>' in view
    assert (
        '<a id="addons-act-link" class="dressing-link" target="_blank" '
        'rel="noopener noreferrer" hidden></a>'
    ) in view
    assert '<p id="addons-act-status" role="status"></p>' in view


def test_the_page_offers_the_fix_commands_through_the_confirm_step(server: Any) -> None:
    listed = _send(server, "GET", "/api/commands").json()["commands"]
    for path in (DISABLE, ENABLE, ORPHANS, CVAR, APPLY):
        [command] = [c for c in listed if c["path"] == path]
        assert not command["excluded"]
        assert command["confirm"], path


def test_an_unlisted_addon_offers_both_and_a_first_name_folder_is_marked_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"addons_do": "On or off…", "row": "Auctionator"}])

    def folders(report: dict[str, Any]) -> None:
        check = report["check"]
        base = check["addons_txt"][0]
        check["addons_txt"] = [
            dict(base, realm_folder="1", character_folder="Sandgraal-Rizzen"),
            dict(base, realm_folder="Constructed Realm", character_folder="Sandgraal"),
        ]
        check["first_names"] = [{"account": base["account"], "first_name": "Sandgraal"}]
        for addon in check["addons"]:
            addon["characters"] = []

    _edit(scenario, CHECK, FOREVER, folders)
    out = _drive(tmp_path / "node", scenario)
    act = out["steps"][1]["addons"]["act"]
    default = " (not listed: at the game's default)"
    shared = " (first-name folder; may be shared by characters of this first name)"
    assert act["groups"] == ["Sandgraal"]
    assert act["pick"] == [
        "Turn off for 1/Sandgraal-Rizzen" + default,
        "Turn on for 1/Sandgraal-Rizzen" + default,
        "Turn off for Constructed Realm/Sandgraal" + shared + default,
        "Turn on for Constructed Realm/Sandgraal" + shared + default,
    ]


def test_an_unread_toc_cannot_be_checked_and_ok_says_why_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [])

    def unread(report: dict[str, Any]) -> None:
        addons = report["check"]["addons"]
        broken = copy.deepcopy(addons[0])
        broken.update(name="Constructed-Unread", path="Interface/AddOns/Constructed-Unread")
        for toc in broken["tocs"]:
            toc["interface_status"] = "unread"
        broken["counted_tocs"] = [t["file"] for t in broken["tocs"]]
        addons.append(broken)

    _edit(scenario, CHECK, BETA, unread)
    out = _drive(tmp_path / "node", scenario)
    row = _row(_addons(out), BETA, "Constructed-Unread")
    assert ["addon-chip addon-chip-unchecked", "Can't be checked"] in row["chips"]
    assert ["addon-chip addon-chip-error", "Error"] not in row["chips"]


def test_a_plan_with_nothing_in_it_offers_no_confirm_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"addons_do": "Restore all addons…"}, {"addons_plan": 0}])
    _hold(scenario, PROFILES, {}, _ran({}, _profiles()))
    empty = _ran(
        {
            "confirm": {
                "stage": "plan",
                "token": "constructed-token",
                "plan_lines": [],
                "label": "Apply the profile",
                "note": "",
            }
        },
        {"dry_run": True, "applied": False, "plan": []},
    )
    _hold(scenario, APPLY, {"name": "addons-20261202-110000"}, empty)
    out = _drive(tmp_path / "node", scenario)
    act = out["steps"][2]["addons"]["act"]
    assert act["status"] == "Nothing would change."
    assert act["confirmHidden"]


def test_the_out_of_date_and_orphan_words_say_what_is_not_confirmed() -> None:
    section = _section()
    assert "that this game uses the same setting is not yet confirmed" in section
    assert "(not yet confirmed for this game)" in _SCRIPT.read_text(encoding="utf-8")
    assert "If an addon of this name declares this saved data again" in section


def test_a_first_name_folder_is_marked_from_the_accounts_folders_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    """Builds up to 69977 kept the AddOns.txt only in `<Realm>/<First>/`: the
    mark comes from the account's folders, not from the AddOns.txt list."""
    scenario = _scenario(server, [{"addons_do": "On or off…", "row": "Auctionator"}])

    def folders(report: dict[str, Any]) -> None:
        check = report["check"]
        base = check["addons_txt"][0]
        check["addons_txt"] = [
            dict(base, realm_folder="Constructed Realm", character_folder="Sandgraal")
        ]
        check["first_names"] = [{"account": base["account"], "first_name": "Sandgraal"}]
        realm = "Constructed Realm"
        for addon in check["addons"]:
            addon["characters"] = [
                {
                    "account": base["account"],
                    "realm_folder": realm,
                    "character_folder": "Sandgraal",
                    "state": "maybe",
                    "enabled": None,
                }
            ]

    _edit(scenario, CHECK, FOREVER, folders)
    out = _drive(tmp_path / "node", scenario)
    act = out["steps"][1]["addons"]["act"]
    shared = " (first-name folder; may be shared by characters of this first name)"
    said = " (the file says 'maybe')"
    assert act["pick"] == [
        "Turn off for Constructed Realm/Sandgraal" + shared + said,
        "Turn on for Constructed Realm/Sandgraal" + shared + said,
    ]


def test_a_plan_too_long_to_show_keeps_confirm_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    """The server leaves the lines out of a plan over its output limit and
    still sends the token and the note."""
    scenario = _scenario(server, [{"addons_do": "Restore all addons…"}, {"addons_plan": 0}])
    _hold(scenario, PROFILES, {}, _ran({}, _profiles()))
    long = _ran(
        {
            "confirm": {
                "stage": "plan",
                "token": "constructed-token",
                "plan_lines": [],
                "label": "Apply the profile",
                "note": "Constructed note: the plan is long.",
            }
        },
        {"dry_run": True, "applied": False, "plan": [{"path": "Interface/AddOns/X/X.toc"}]},
    )
    _hold(scenario, APPLY, {"name": "addons-20261202-110000"}, long)
    out = _drive(tmp_path / "node", scenario)
    act = out["steps"][2]["addons"]["act"]
    assert not act["confirmHidden"]
    assert act["confirm"] == "Apply the profile"
    assert act["note"] == "Constructed note: the plan is long."
    assert act["planLines"].startswith("The plan is too long to show here.")
    assert "wowlab profile apply" in act["planLines"]


def _too_long(report: dict[str, Any]) -> dict[str, Any]:
    """Constructed: a plan whose lines the server left out (over its output
    limit), with its token and note."""
    return _ran(
        {
            "exit_code": 1,
            "confirm": {
                "stage": "plan",
                "token": "constructed-token",
                "plan_lines": [],
                "label": "Confirm",
                "note": "Constructed note.",
            },
        },
        report,
    )


_DISABLE_TEXT = (
    f"wowlab addons disable DBM-Brawlers --character '{CHARACTER}' --account {ACCOUNT} "
    f"--flavor {BETA}"
)


@pytest.mark.parametrize(
    ("kind", "steps", "command", "params", "text"),
    [
        (
            "disable",
            [{"addons_do": "On or off…", "row": "DBM-Brawlers"}, {"addons_plan": 0}],
            DISABLE,
            {"addon": "DBM-Brawlers", "character": CHARACTER, "account": ACCOUNT, "flavor": BETA},
            _DISABLE_TEXT,
        ),
        (
            "orphans",
            [{"addons_do": "Remove"}],
            ORPHANS,
            {"flavor": BETA, "addon": "DBM-Party-Vanilla"},
            f"wowlab sv remove-orphans --flavor {BETA} --addon DBM-Party-Vanilla",
        ),
        (
            "orphans-all",
            [{"addons_do": "Remove all of them"}],
            ORPHANS,
            {"flavor": BETA},
            f"wowlab sv remove-orphans --flavor {BETA}",
        ),
        (
            "cvar",
            [{"addons_do": "Load out of date addons"}],
            CVAR,
            {"flavor": BETA, "name": "checkAddonVersion", "value": "0"},
            f"wowlab cvar set checkAddonVersion 0 --flavor {BETA}",
        ),
    ],
)
def test_a_plan_too_long_to_show_names_the_whole_command_constructed(
    server: Any,
    both: Path,
    tmp_path: Path,
    kind: str,
    steps: list[dict[str, Any]],
    command: list[str],
    params: dict[str, Any],
    text: str,
) -> None:
    scenario = _scenario(server, steps)
    _hold(scenario, command, params, _too_long({"changes": [{"line": 1}], "files": [{}]}))
    out = _drive(tmp_path / "node", scenario)
    act = out["steps"][-1]["addons"]["act"]
    assert not act["confirmHidden"], kind
    assert act["planLines"] == (
        "The plan is too long to show here. To read it whole first, run this in a terminal: "
        + text
        + " (it shows the plan and asks before it changes anything)."
    )


def test_a_restore_too_long_to_show_names_the_whole_command_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"addons_do": "Restore all addons…"}, {"addons_plan": 0}])
    _hold(scenario, PROFILES, {}, _ran({}, _profiles()))
    _hold(
        scenario,
        APPLY,
        {"name": "addons-20261202-110000"},
        _too_long({"dry_run": True, "plan": [{"path": "x"}]}),
    )
    out = _drive(tmp_path / "node", scenario)
    lines = out["steps"][2]["addons"]["act"]["planLines"]
    assert "run this in a terminal: wowlab profile apply addons-20261202-110000 (" in lines


def test_an_enable_too_long_to_show_names_the_whole_command_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(
        server, [{"addons_do": "On or off…", "row": "DBM-Brawlers"}, {"addons_plan": 0}]
    )

    def off(report: dict[str, Any]) -> None:
        [addon] = [a for a in report["check"]["addons"] if a["name"] == "DBM-Brawlers"]
        realm, character = CHARACTER.split("/")
        addon["characters"] = [
            {
                "account": ACCOUNT,
                "realm_folder": realm,
                "character_folder": character,
                "state": "disabled",
                "enabled": False,
            }
        ]

    _edit(scenario, CHECK, BETA, off)
    params = _disable_params()
    _hold(scenario, ENABLE, params, _too_long({"changes": [{"line": 1}]}))
    out = _drive(tmp_path / "node", scenario)
    lines = out["steps"][2]["addons"]["act"]["planLines"]
    assert (
        "run this in a terminal: " + _DISABLE_TEXT.replace(" disable ", " enable ") + " ("
    ) in lines


# ─── the scan of each addon's files (M25-54) ─────────────────────────────────

SCAN = ["addons", "scan"]
_AT = r"Scanned at \d{2}:\d{2}\."
_TOOK = r"(less than a second|[0-9,]+ seconds?)"


def _scan_scenario(server: Any, steps: list[dict[str, Any]]) -> dict[str, Any]:
    """`_scenario`, with `addons scan` of each flavor as the real CLI printed
    it through the real server: the captures' TOCs name Lua files the
    captures do not hold, so every addon there has flags. The synthetic
    install has no game archives, so the API check is left out."""
    scenario = _scenario(server, steps)
    for flavor in (BETA, FOREVER):
        run = hub_tab._run_of(server, SCAN, {"flavor": flavor})
        assert run["exit_code"] == 0, run["stderr"]
        scenario["runs"].append(run)
    return scenario


def _scan_commands(requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    bodies = [r["body"] for r in requests if r["body"] is not None]
    return [b for b in bodies if b.get("command") == SCAN]


def _api_read(report: dict[str, Any]) -> None:
    """Constructed: the API check as if the documentation had been read."""
    report["scan"]["api"].update(
        state="read",
        version="1.15.8.63829",
        namespaces=10,
        functions=100,
        files=12,
        unread_files=0,
        reason=None,
    )
    report["notes"] = [_SCAN_FLAGS, _SCAN_LIMITS, _SCAN_API]


def _health(name: str, **fields: Any) -> dict[str, Any]:
    """Constructed: one addon's scan."""
    health: dict[str, Any] = {
        "name": name,
        "files_scanned": 3,
        "bytes_scanned": 900,
        "counts": {},
        "flags": [],
        "not_scanned": [],
        "walk_incomplete": False,
    }
    health.update(fields)
    return health


def _with_ok_addon(report: dict[str, Any]) -> None:
    """Constructed: an addon `addons check` finds current, as in
    `test_each_status_is_a_chip_constructed`."""
    addons = report["check"]["addons"]
    ok = copy.deepcopy(addons[0])
    ok.update(
        name="Constructed-OK",
        path="Interface/AddOns/Constructed-OK",
        out_of_date=False,
        no_toc_for_client=False,
        missing_dependencies=[],
        unloadable_dependencies=[],
    )
    for toc in ok["tocs"]:
        toc["interface_status"] = "matches"
    ok["counted_tocs"] = [t["file"] for t in ok["tocs"]]
    addons.append(ok)


def test_the_scan_runs_only_on_its_click(server: Any, both: Path, tmp_path: Path) -> None:
    scenario = _scan_scenario(server, [{"addons_scan": BETA}])
    out = _drive(tmp_path / "node", scenario)
    opened = out["steps"][0]
    # Opening the page reads the addons, never the scan, and no row has a
    # scan chip or detail yet.
    assert _scan_commands(opened["newRequests"]) == []
    for flavor in (BETA, FOREVER):
        for row in _block(_addons(out), flavor)["rows"]:
            assert not any(k in c[0] for c in row["chips"] for k in ("flagged", "clean", "partial"))
            assert row["flags"] == [] and row["flagSummary"] == []
    # The click runs it once, for its own flavor only.
    clicked = out["steps"][1]
    assert _scan_commands(clicked["newRequests"]) == [{"command": SCAN, "params": {"flavor": BETA}}]
    assert _scan_commands(out["requests"]) == [{"command": SCAN, "params": {"flavor": BETA}}]
    for row in _block(_addons(out, 1), FOREVER)["rows"]:
        assert not any("flagged" in c[0] for c in row["chips"])


def test_an_addon_with_flags_gets_a_chip_and_its_flags_in_the_detail(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scan_scenario(server, [{"addons_scan": BETA}])
    report = json.loads(_run_of(scenario, SCAN, BETA)["stdout"])
    out = _drive(tmp_path / "node", scenario)
    view = _addons(out, 1)
    [health] = [a for a in report["scan"]["addons"] if a["name"] == "DBM-Brawlers"]
    total = sum(health["counts"].values())
    assert list(health["counts"]) == ["toc_file_missing"] and total > 1 and health["flags"]
    row = _row(view, BETA, "DBM-Brawlers")
    # `addons check`'s chips first, then the scan's, which counts the kinds
    # of flag, not the lines (domain review).
    assert row["chips"] == [
        ["addon-chip addon-chip-needs", "Missing dependency"],
        ["addon-chip addon-chip-late", "Made for another version"],
        ["addon-chip addon-chip-flagged", "1 kind of flag"],
    ]
    assert re.fullmatch(
        rf"Worth a look, not a verdict: TOC names a missing file {total}\. {_AT}",
        row["chipTitles"][2],
    ), row["chipTitles"][2]
    assert row["flagSummary"] == ["What the scan flagged"]
    first = health["flags"][0]
    assert row["flags"][0] == (
        f"TOC names a missing file: {first['file']}:{first['line']}, {first['detail']}"
    )
    assert len(row["flags"]) == len(health["flags"]) + (1 if total > len(health["flags"]) else 0)
    # What the scan reads at all is in the disclosure, from the report.
    assert row["flagLimits"] == [_SCAN_LIMITS]
    flagged = sum(1 for a in report["scan"]["addons"] if a["counts"])
    names = len(report["scan"]["addons"])
    # The status line: when, how long, how many, and the one caveat: the API
    # check was left out, with the report's reason in place of "--json says why".
    api = report["scan"]["api"]
    assert api["state"] == "not_read" and api["reason"]
    assert "(--json says why)" in _SCAN_NO_API
    caveat = _SCAN_NO_API.replace(" (--json says why).", f" ({api['reason']}).")
    assert re.fullmatch(
        rf"Scanned at \d{{2}}:\d{{2}}, in {_TOOK}: {names} addons of {re.escape(BETA)}, "
        rf"{flagged} with flags\. " + re.escape(caveat),
        view["status"],
    ), view["status"]


def test_an_addon_without_flags_says_what_was_read_and_keeps_ok_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scan_scenario(server, [{"addons_scan": BETA}])

    def clean(report: dict[str, Any]) -> None:
        report["scan"]["addons"].append(_health("Constructed-OK"))
        # A hostile file name in a flag of another addon: shown, never applied.
        [brawlers] = [a for a in report["scan"]["addons"] if a["name"] == "DBM-Brawlers"]
        brawlers["flags"][0]["file"] = "Brawl" + RLO + "ers.toc"

    _edit(scenario, CHECK, BETA, _with_ok_addon)
    _edit(scenario, SCAN, BETA, clean)
    out = _drive(tmp_path / "node", scenario)
    view = _addons(out, 1)
    row = _row(view, BETA, "Constructed-OK")
    # Not a clean bill of health: which files were read, and, with the API
    # check left out, that calls were not checked (domain review).
    assert row["chips"] == [
        ["addon-chip addon-chip-ok", "OK"],
        ["addon-chip addon-chip-clean", "Lua and TOC: nothing flagged, calls not checked"],
    ]
    assert re.fullmatch(
        r"The scan read its 3 Lua files and its TOC files as text and flagged nothing in them; "
        r"it does not read XML files, and it cannot tell whether the addon works\. Calls were "
        rf"not checked against the game's API documentation\. {_AT}",
        row["chipTitles"][1],
    ), row["chipTitles"][1]
    assert row["flags"] == [] and row["flagSummary"] == []
    assert _row(view, BETA, "DBM-Brawlers")["flags"][0].startswith(
        "TOC names a missing file: Brawl⟨U+202E⟩ers.toc:"
    )
    # Before the click, the same addon has only OK.
    assert _row(_addons(out), BETA, "Constructed-OK")["chips"] == [
        ["addon-chip addon-chip-ok", "OK"]
    ]


def test_with_the_api_checked_the_caveat_is_what_a_flag_is_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scan_scenario(server, [{"addons_scan": BETA}])

    def read(report: dict[str, Any]) -> None:
        _api_read(report)
        report["scan"]["addons"].append(_health("Constructed-OK"))

    _edit(scenario, CHECK, BETA, _with_ok_addon)
    _edit(scenario, SCAN, BETA, read)
    out = _drive(tmp_path / "node", scenario)
    view = _addons(out, 1)
    assert _row(view, BETA, "Constructed-OK")["chips"][1] == [
        "addon-chip addon-chip-clean",
        "Lua and TOC: nothing flagged",
    ]
    assert "Calls were not checked" not in _row(view, BETA, "Constructed-OK")["chipTitles"][1]
    assert view["status"].endswith(" with flags. " + _SCAN_FLAGS), view["status"]


def test_a_flagged_call_makes_the_caveat_why_it_may_still_work_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scan_scenario(server, [{"addons_scan": BETA}])

    def call(report: dict[str, Any]) -> None:
        _api_read(report)
        flag = {
            "kind": "api_not_documented",
            "file": "Core.lua",
            "line": 7,
            "detail": "C_Constructed.Missing() is not in the documentation",
        }
        report["scan"]["addons"].append(
            _health("Constructed-OK", counts={"api_not_documented": 1}, flags=[flag])
        )

    _edit(scenario, CHECK, BETA, _with_ok_addon)
    _edit(scenario, SCAN, BETA, call)
    out = _drive(tmp_path / "node", scenario)
    view = _addons(out, 1)
    assert view["status"].endswith(" with flags. " + _SCAN_API), view["status"]


def test_long_lines_and_packed_data_are_usual_in_a_database_addon_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scan_scenario(server, [{"addons_scan": BETA}])

    def database(report: dict[str, Any]) -> None:
        flags = [
            {
                "kind": "long_line",
                "file": "Data.lua",
                "line": 1,
                "detail": "a line of 90,000 bytes",
            },
            {"kind": "encoded_blob", "file": "Data.lua", "line": 2, "detail": "a packed string"},
        ]
        counts = {"long_line": 3120, "encoded_blob": 2}
        report["scan"]["addons"].append(_health("Constructed-OK", counts=counts, flags=flags))

    _edit(scenario, CHECK, BETA, _with_ok_addon)
    _edit(scenario, SCAN, BETA, database)
    out = _drive(tmp_path / "node", scenario)
    row = _row(_addons(out, 1), BETA, "Constructed-OK")
    # Two kinds, not 3,122 lines.
    assert row["chips"][1] == ["addon-chip addon-chip-flagged", "2 kinds of flag"]
    usual = " (usual in a data or database addon)"
    assert row["chipTitles"][1].startswith(
        f"Worth a look, not a verdict: very long lines 3,120{usual}, packed data 2{usual}. "
    )
    assert row["flags"][:2] == [
        f"very long lines: Data.lua:1, a line of 90,000 bytes{usual}",
        f"packed data: Data.lua:2, a packed string{usual}",
    ]
    assert row["flags"][2] == "and 3,120 more of the same kinds"


def test_a_folder_not_read_whole_is_partly_read_not_clean_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scan_scenario(server, [{"addons_scan": BETA}])

    def partial(report: dict[str, Any]) -> None:
        report["scan"]["addons"].append(_health("Constructed-OK", walk_incomplete=True))
        report["scan"]["addons"].append(
            _health(
                "Constructed-None",
                not_scanned=[{"file": "Big.lua", "reason": "larger than the scan reads"}],
            )
        )

    def two(report: dict[str, Any]) -> None:
        _with_ok_addon(report)
        none = copy.deepcopy(report["check"]["addons"][-1])
        none.update(name="Constructed-None", path="Interface/AddOns/Constructed-None")
        report["check"]["addons"].append(none)

    _edit(scenario, CHECK, BETA, two)
    _edit(scenario, SCAN, BETA, partial)
    out = _drive(tmp_path / "node", scenario)
    view = _addons(out, 1)
    walked = _row(view, BETA, "Constructed-OK")
    assert walked["chips"][1] == ["addon-chip addon-chip-partial", "Partly read"]
    assert walked["flagSummary"] == ["What the scan could not read"]
    assert walked["flags"] == [
        "Part of the folder was not read: a link, which is never followed, a folder wowlab "
        "could not open, or more than it reads in one folder."
    ]
    skipped = _row(view, BETA, "Constructed-None")
    assert skipped["chips"][1] == ["addon-chip addon-chip-partial", "Partly read"]
    assert skipped["flags"] == ["Not read: Big.lua, larger than the scan reads"]


def test_a_scan_that_fails_says_why_and_draws_no_chip_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scan_scenario(server, [{"addons_scan": BETA}])
    run = _run_of(scenario, SCAN, BETA)
    run.update(exit_code=1, stdout="", stderr="wowlab: the addons could not be scanned")
    out = _drive(tmp_path / "node", scenario)
    view = _addons(out, 1)
    assert view["status"] == "wowlab: the addons could not be scanned"
    for row in _block(view, BETA)["rows"]:
        assert not any(k in c[0] for c in row["chips"] for k in ("flagged", "clean", "partial"))


def test_a_restore_an_install_and_its_undo_drop_the_scans() -> None:
    script = _SCRIPT.read_text(encoding="utf-8")
    # The confirmed restore (the probe of the code review drives it), the
    # confirmed addon install and the confirmed undo of it: each may change
    # the addons' files, so each drops the scans and their line.
    assert script.count("dropAddonScans();") == 3
    # M25-25: a confirmed `addons install` or `addons update` from the
    # table changes the addons' files too, so the same line drops the scans
    # for all three plans.
    assert (
        "if (plan.command === ADDONS_APPLY || plan.command === ADDONS_INSTALL || "
        "plan.command === ADDONS_UPDATE) dropAddonScans();"
    ) in script
    install = script[script.index("  async function confirmAddon() {") :]
    install = install[: install.index("\n  }\n")]
    assert "dropAddonScans();" in install
    undo = script[script.index("  async function confirmAddonUndo() {") :]
    undo = undo[: undo.index("\n  }\n")]
    assert "dropAddonScans();" in undo
