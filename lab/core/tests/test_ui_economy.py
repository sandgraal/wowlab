"""The Economy tab of `wowlab ui` (M25-35): your own auction-house price
history.

Driven under Node with the stand-in DOM and the flavor picker's two-flavor
install of `test_ui_flavor_picker.py` (the capture plus a constructed
`_alpha_` with no character), fed what the real CLI printed through the
real server. The capture's account is given a CONSTRUCTED `Auctionator.lua`
(owner decision 2026-12-08, L8 exception for the Auctionator reader; its
shape is `_auctionator_build`'s, from Auctionator's public source), so every
test here is `constructed`. The price history goes to the stand-in home's
user data directory. Nothing reads or writes a real install.
"""

from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path
from typing import Any

import test_ui_flavor_picker as picker
from test_ui_explorer import RLO
from test_ui_flavor_picker import EMPTY, FLAVOR

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _auctionator_build import REALM_TABLE, auctionator_file, cbor

from wowlab_core import marketstore

home = picker.home
install = picker.install
server = picker.server
timed = picker.timed
two = picker.two
no_env_flavor = picker.no_env_flavor

ACCOUNT = "90000001#6"
REALM = "Inventa"  # invented
SYNC = ["market", "sync"]
HISTORY = ["market", "history"]

_VIEW = r"""
function economyView() {
  const rows = (box) => box.all().filter((e) => e.tagName === "tr").map(
    (tr) => tr.children.filter((c) => c.tagName === "td").map((c) => c.textContent)).filter((r) => r.length);
  return {
    hidden: ids["economy-view"].hidden,
    tabSelected: ids["tab-economy"].getAttribute("aria-selected"),
    status: ids["economy-status"].textContent,
    statusRole: ids["economy-status"].getAttribute("role"),
    synced: ids["economy-synced"].children.map((li) => li.textContent),
    moves: rows(ids["economy-moves"]),
    said: ids["economy-moves"].all().filter((e) => e.tagName === "p").map((e) => e.textContent),
    captions: ids["economy-moves"].all().filter((e) => e.tagName === "caption").map((e) => e.textContent),
    itemHidden: ids["economy-item-panel"].hidden,
    itemTitle: ids["economy-item-title"].textContent,
    days: rows(ids["economy-days"]),
    lines: ids["economy-chart"].all().filter((e) => e.tagName === "polyline").length,
    dots: ids["economy-chart"].all().filter((e) => e.tagName === "circle").length,
    notes: ids["economy-notes"].children.map((li) => li.textContent),
  };
}
"""

_STEPS = r"""
      } else if (step.economy_tab !== undefined) {
        const before = requests.length;
        ids["tab-economy"].fire("click");
        for (let n = 0; n < 8; n++) await tick();
        out.steps.push(Object.assign(economyView(), { newRequests: requests.slice(before) }));
      } else if (step.economy_chart !== undefined) {
        const before = requests.length;
        const buttons = ids["economy-moves"].all().filter((e) => e.tagName === "button");
        buttons[step.economy_chart].fire("click");
        for (let n = 0; n < 6; n++) await tick();
        out.steps.push(Object.assign(economyView(), { newRequests: requests.slice(before) }));
      } else if (step.economy_item !== undefined) {
        const before = requests.length;
        ids["economy-item"].value = step.economy_item;
        ids["economy-show"].fire("click");
        for (let n = 0; n < 6; n++) await tick();
        out.steps.push(Object.assign(economyView(), { newRequests: requests.slice(before) }));
      } else if (step.economy_sync !== undefined) {
        const before = requests.length;
        ids["economy-sync"].fire("click");
        for (let n = 0; n < 8; n++) await tick();
        out.steps.push(Object.assign(economyView(), { newRequests: requests.slice(before) }));
      } else if (step.economy_flavor !== undefined) {
        const before = requests.length;
        ids["run-flavor"].value = step.economy_flavor; ids["run-flavor"].fire("change");
        for (let n = 0; n < 8; n++) await tick();
        out.steps.push(Object.assign(economyView(), { newRequests: requests.slice(before) }));
"""

_ANCHOR = "      } else if (step.preview !== undefined) {\n"
_VIEW_ANCHOR = "vm.createContext(ctx);\n"


def _harness() -> str:
    text = picker._CHAR_HARNESS()
    assert text.count(_ANCHOR) == 1 and text.count(_VIEW_ANCHOR) == 1
    text = text.replace(_VIEW_ANCHOR, _VIEW + _VIEW_ANCHOR, 1)
    return text.replace(_ANCHOR, _STEPS.lstrip("\n") + _ANCHOR, 1)


def _put(root: Path, data: bytes) -> None:
    saved = root / FLAVOR / "WTF" / "Account" / ACCOUNT / "SavedVariables"
    saved.mkdir(parents=True, exist_ok=True)
    (saved / "Auctionator.lua").write_bytes(data)


def _record(server: Any, command: list[str], params: dict[str, Any]) -> dict[str, Any]:
    reply = picker.first_stage._run(server, command, params).json()
    return {
        "command": command,
        "params": params,
        "stdout": reply["stdout"],
        "stderr": reply["stderr"],
        "exit_code": reply["exit_code"],
    }


def _scenario(server: Any, steps: list[dict[str, Any]]) -> dict[str, Any]:
    """The flavor picker's scenario, then what the real CLI printed for
    `market sync` and `market history` in each flavor (the sync first, so
    the history holds what it wrote), and one item's history."""
    scenario = picker._scenario(server, steps, [FLAVOR, EMPTY])
    for flavor in (FLAVOR, EMPTY):
        scenario["runs"].append(_record(server, SYNC, {"flavor": flavor}))
        scenario["runs"].append(_record(server, HISTORY, {"flavor": flavor}))
    chart = {"flavor": FLAVOR, "items": ["2589"], "account": ACCOUNT, "realm": REALM}
    scenario["runs"].append(_record(server, HISTORY, chart))
    typed = {"flavor": FLAVOR, "items": ["p:39"]}
    scenario["runs"].append(_record(server, HISTORY, typed))
    missing = {"flavor": FLAVOR, "items": ["777"]}
    scenario["runs"].append(_record(server, HISTORY, missing))
    return scenario


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = picker.char_tab._harness
    picker.char_tab._harness = _harness
    try:
        return picker.char_tab._drive(folder, scenario)
    finally:
        picker.char_tab._harness = original


def _bodies(step: dict[str, Any]) -> list[dict[str, Any]]:
    return [r["body"] for r in step["newRequests"] if r["body"] is not None]


def _run(scenario: dict[str, Any], command: list[str], params: dict[str, Any]) -> dict[str, Any]:
    [run] = [r for r in scenario["runs"] if r["command"] == command and r["params"] == params]
    return run


# ─── the page ────────────────────────────────────────────────────────────────


def test_the_page_holds_the_tab_in_the_characters_section_constructed(server: Any) -> None:
    body = picker.first_stage._page(server).body.decode("utf-8")
    assert (
        '<button id="tab-economy" class="tab" type="button" role="tab" aria-selected="false" '
        'aria-controls="economy-view">Economy</button>' in body
    )
    view = body[body.index('<section id="economy-view"') : body.index('<section id="backups-view"')]
    assert 'role="tabpanel" aria-labelledby="tab-economy" hidden>' in view
    assert '<p id="economy-status" role="status"></p>' in view
    assert (
        "<code>wowlab market sync</code>" in view and "<code>wowlab market history</code>" in view
    )
    assert "[verify]" not in view


def test_opening_the_tab_syncs_then_lists_the_moves_constructed(
    server: Any, two: Path, tmp_path: Path
) -> None:
    _put(two, auctionator_file({REALM: cbor(REALM_TABLE)}))
    out = _drive(
        tmp_path / "node", _scenario(server, [{"economy_tab": True}, {"economy_tab": True}])
    )
    opened, again = out["steps"]
    assert _bodies(opened) == [
        {"command": SYNC, "params": {"flavor": FLAVOR}},
        {"command": HISTORY, "params": {"flavor": FLAVOR}},
    ]
    assert opened["hidden"] is False and opened["tabSelected"] == "true"
    assert opened["status"] == "" and opened["statusRole"] == "status"
    assert opened["synced"] == [
        "Inventa: 4 items and 9 days of prices read, 9 new; the history keeps 9 days of 4 items."
    ]
    assert opened["captions"] == [
        "Inventa (90000001#6): 4 items, newest day 2026-01-03. Sudden moves on the newest day, "
        "largest first"
    ]
    assert opened["moves"] == [["item 2589", "2026-01-03", "4s", "1s 23c", "up", "Chart"]]
    assert any("no seller" in n for n in opened["notes"])
    # Shown again, nothing is read again: the sync ran when the tab opened.
    assert _bodies(again) == []
    # The sync wrote the history under the stand-in home, never in the install.
    assert marketstore.default_path().is_file()
    assert not marketstore.default_path().is_relative_to(two)


def test_a_chart_reads_one_item_of_its_realm_constructed(
    server: Any, two: Path, tmp_path: Path
) -> None:
    _put(two, auctionator_file({REALM: REALM_TABLE}))
    out = _drive(
        tmp_path / "node", _scenario(server, [{"economy_tab": True}, {"economy_chart": 0}])
    )
    _, charted = out["steps"]
    assert _bodies(charted) == [
        {
            "command": HISTORY,
            "params": {"flavor": FLAVOR, "items": ["2589"], "account": ACCOUNT, "realm": REALM},
        }
    ]
    assert charted["itemHidden"] is False
    assert charted["itemTitle"] == "item 2589 in Inventa (90000001#6): 5 days kept"
    assert charted["days"][0] == ["2026-01-03", "4s", "4s", "3", "up"]
    assert charted["days"][-1] == ["2025-12-30", "1s 20c", "1s 20c", "40", ""]
    assert len(charted["days"]) == 5
    assert (charted["lines"], charted["dots"]) == (3, 1)  # the axis, high and low; one move


def test_a_typed_item_and_one_not_kept_constructed(server: Any, two: Path, tmp_path: Path) -> None:
    _put(two, auctionator_file({REALM: REALM_TABLE}))
    steps = [{"economy_tab": True}, {"economy_item": " p:39 "}, {"economy_item": "777"}]
    out = _drive(tmp_path / "node", _scenario(server, steps))
    _, typed, missing = out["steps"]
    assert _bodies(typed) == [{"command": HISTORY, "params": {"flavor": FLAVOR, "items": ["p:39"]}}]
    assert typed["itemTitle"] == "pet species 39 in Inventa (90000001#6): 1 day kept"
    assert typed["days"] == [["2026-01-02", "90s", "90s", "not recorded", ""]]
    assert missing["itemHidden"] is True
    assert missing["status"] == "Not in the price history: 777."


def test_no_auctionator_file_says_how_to_get_one_constructed(
    server: Any, two: Path, tmp_path: Path
) -> None:
    out = _drive(tmp_path / "node", _scenario(server, [{"economy_tab": True}]))
    [opened] = out["steps"]
    assert opened["synced"][0].startswith("No Auctionator price data in this game version yet.")
    assert opened["said"] == [
        "No price history yet. Scan at the auction house with Auctionator, then log out or "
        "type /reload, and open this tab again."
    ]
    assert opened["status"] == ""


def test_a_new_flavor_syncs_its_own_file_constructed(
    server: Any, two: Path, tmp_path: Path
) -> None:
    _put(two, auctionator_file({REALM: REALM_TABLE}))
    out = _drive(
        tmp_path / "node", _scenario(server, [{"economy_tab": True}, {"economy_flavor": EMPTY}])
    )
    _, switched = out["steps"]
    economy = [b for b in _bodies(switched) if b["command"][0] == "market"]
    assert economy == [
        {"command": SYNC, "params": {"flavor": EMPTY}},
        {"command": HISTORY, "params": {"flavor": EMPTY}},
    ]
    assert switched["moves"] == []
    assert switched["itemHidden"] is True


def test_a_sync_that_fails_says_why_and_still_lists_constructed(
    server: Any, two: Path, tmp_path: Path
) -> None:
    _put(two, auctionator_file({REALM: REALM_TABLE}))
    scenario = _scenario(server, [{"economy_tab": True}])
    run = _run(scenario, SYNC, {"flavor": FLAVOR})
    report = json.loads(run["stdout"])
    report["files"][0]["realms"] = []
    report["files"][0]["error"] = "CBOR at byte 3: ends early"
    run["stdout"], run["exit_code"] = json.dumps(report), 1
    run["stderr"] = "wowlab: WTF/Account/x/SavedVariables/Auctionator.lua could not be read"
    out = _drive(tmp_path / "node", scenario)
    [opened] = out["steps"]
    assert opened["synced"] == ["Auctionator's file could not be read: CBOR at byte 3: ends early"]
    assert opened["statusRole"] == "alert" and "could not be read" in opened["status"]
    assert opened["moves"]  # the history the store already held is still listed


def test_hostile_keys_and_realms_are_shown_as_text_constructed(
    server: Any, two: Path, tmp_path: Path
) -> None:
    _put(two, auctionator_file({REALM: REALM_TABLE}))
    scenario = _scenario(server, [{"economy_tab": True}])
    run = _run(scenario, HISTORY, {"flavor": FLAVOR})
    report = json.loads(run["stdout"])
    hostile = f"<img src=x>{RLO}Evil"
    report["books"][0]["realm"] = hostile
    item = copy.deepcopy(report["books"][0]["items"][0])
    item.update(key=hostile, kind="other", item_id=None)
    report["books"][0]["items"].append(item)
    run["stdout"] = json.dumps(report)
    out = _drive(tmp_path / "node", scenario)
    [opened] = out["steps"]
    assert opened["captions"][0].startswith("<img src=x>⟨U+202E⟩Evil (90000001#6)")
    assert opened["moves"][1][0] == "<img src=x>⟨U+202E⟩Evil"


def test_money_follows_the_command_lines_rule_constructed(
    server: Any, two: Path, tmp_path: Path
) -> None:
    _put(two, auctionator_file({REALM: REALM_TABLE}))
    scenario = _scenario(server, [{"economy_tab": True}])
    run = _run(scenario, HISTORY, {"flavor": FLAVOR})
    report = json.loads(run["stdout"])
    item = report["books"][0]["items"][0]
    item["points"][-1]["low"] = 12_345_678
    item["median"] = 10_003.6
    run["stdout"] = json.dumps(report)
    out = _drive(tmp_path / "node", scenario)
    [opened] = out["steps"]
    assert opened["moves"][0][2:4] == ["1,234g 56s 78c", "1g 4c"]


def test_what_was_not_read_is_one_line_per_realm_constructed(
    server: Any, two: Path, tmp_path: Path
) -> None:
    _put(two, auctionator_file({REALM: REALM_TABLE}))
    scenario = _scenario(server, [{"economy_tab": True}])
    run = _run(scenario, SYNC, {"flavor": FLAVOR})
    report = json.loads(run["stdout"])
    realm = report["files"][0]["realms"][0]
    realm.update(skipped_items=0, skipped_days=3, days_without_high=0, rounded=1, unknown_fields=2)
    run["stdout"] = json.dumps(report)
    out = _drive(tmp_path / "node", scenario)
    [opened] = out["steps"]
    assert opened["synced"] == [
        "Inventa: 4 items and 9 days of prices read, 9 new; the history keeps 9 days of 4 items.",
        "Inventa: 3 days not read, 1 price rounded down to copper, 2 record fields wowlab does "
        "not read.",
    ]


# ─── what the tab may do ─────────────────────────────────────────────────────


def test_the_tab_runs_only_the_market_commands_and_passes_no_path() -> None:
    script = (picker.first_stage._TEMPLATES / "page.js").read_text(encoding="utf-8")
    start = script.index("// ─── economy (M25-35)")
    body = script[start : script.index("  load();\n})();", start)]
    assert re.findall(r"runJson\(([^)]*)\)", body) == [
        '["market", "history"], params',
        '["market", "history"], {}',
        '["market", "sync"], {}, true',
    ]
    for word in (r"\bconfirm\b", r"\byes\b", "innerHTML", "setAttribute", r"fetch\(", "href"):
        assert not re.search(word, body), word
    for name in ("path", "root", "file", "out"):
        assert not re.search(rf"params\.{name}\b", body), name
    assert "[verify]" not in body
