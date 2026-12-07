"""The Talents panel of the Character page in `wowlab ui` (M12-08, carried
as M25-47).

Show the talents runs `wowlab talents char` with the pick's parameters
(nothing downloaded); the panel draws the class tree from each talent's
`pos_x`/`pos_y` and the edges as SVG, lists every talent as a button, shows
a talent's tip when it is picked, lays a saved plan over the tree, and shows
the loadout string with a Copy button. With the talent tables missing it
offers Download the talent tables, which runs the same command with
`fetch`.

The page is driven under Node with the stand-in DOM and the Character tab's
harness (`test_ui_character.py`), fed what the real CLI printed through the
real server for the `macos-70058` capture (tree 1116, node 105924 at rank 4,
the export string beside it), copied under a stand-in home folder. The
talent tables are the wago.tools recordings of 1.60.1.70058 put in that
home's game-data cache by `GameData` itself through `test_cli_talents`'s
`_Source` (nothing reaches the network); the reply to the Download button
is the report the same command printed once they were there. Cases
labelled `constructed` edit the real report before the page reads it:
talent names, a plan name and the loadout words that try to be markup or
carry U+2028 and U+202E. Nothing reads or writes a real install.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import test_ui_character as char_tab
import test_ui_explorer as first_stage
from test_cli_talents import BUILD, CAPTURE, RANKED, RANKED_NAME, TREE, _Source
from test_ui_explorer import FLAVOR, IMG, LSEP, RLO, _stdout

from wowlab_core import cli, gamedata, talents, ui

home = first_stage.home
server = first_stage.server

CHARACTER = "1/Labchard-Labrealmg"
ACCOUNT = "90000001#6"
TALENTS = ["talents", "char"]
STRING = "CIdBa0K/6fjlwoPQnhZ43PxtUAAAAAAAA4EA"  # the capture's export string

_VIEW = r"""
function talentView() {
  const tree = ids["char-talent-tree"];
  const svg = tree.children[0] || null;
  const of = (tag) => (svg ? svg.all().filter((e) => e.tagName === tag) : []);
  const tip = ids["char-talent-tip"];
  return {
    status: ids["char-talent-status"].textContent,
    statusError: has(ids["char-talent-status"], "error"),
    fetchHidden: ids["char-talent-fetch"].hidden,
    showDisabled: ids["char-talent-show"].disabled,
    plan: { disabled: ids["char-talent-plan"].disabled,
      options: Array.from(ids["char-talent-plan"].options, (o) => ({ text: o.textContent, value: o.value })) },
    loadout: { hidden: ids["char-talent-loadout"].hidden, text: ids["char-talent-loadout"].textContent,
      code: (ids["char-talent-loadout"].all().find((e) => e.tagName === "code") || { textContent: null }).textContent,
      copies: ids["char-talent-loadout"].all().filter((e) => e.tagName === "button" && has(e, "copy")).length },
    svg: svg ? { tag: svg.tagName, ns: svg.ns || null, viewBox: svg.getAttribute("viewBox"), hidden: svg.getAttribute("aria-hidden") } : null,
    dots: of("circle").map((c) => ({ cx: c.getAttribute("cx"), cy: c.getAttribute("cy"), cls: c.className })),
    edges: of("polyline").map((p) => ({ points: p.getAttribute("points"), cls: p.className })),
    ranks: of("text").map((t) => t.textContent),
    nodes: ids["char-talent-nodes"].all().filter((e) => e.tagName === "button")
      .map((b) => ({ text: b.textContent, pressed: b.getAttribute("aria-pressed"), cls: b.className })),
    focused: documentStub.activeElement && has(documentStub.activeElement, "talent-node") ? documentStub.activeElement.textContent : null,
    tip: { hidden: tip.hidden, text: tip.textContent,
      facts: tip.all().filter((e) => e.tagName === "dt" || e.tagName === "dd").map((e) => e.textContent) },
    notes: ids["char-talent-notes"].children.map((li) => li.textContent),
  };
}
"""

_STEPS = r"""
      } else if (step.talent_view !== undefined) {
        out.steps.push(talentView());
      } else if (step.talent_show !== undefined) {
        const before = requests.length;
        ids["char-talent-show"].fire("click"); await tick();
        out.steps.push(Object.assign(talentView(), { newRequests: requests.slice(before) }));
      } else if (step.talent_fetch !== undefined) {
        const before = requests.length;
        ids["char-talent-fetch"].fire("click"); await tick();
        out.steps.push(Object.assign(talentView(), { newRequests: requests.slice(before) }));
      } else if (step.talent_plan !== undefined) {
        ids["char-talent-plan"].value = step.talent_plan; ids["char-talent-plan"].fire("change"); await tick();
        out.steps.push(talentView());
      } else if (step.talent_node !== undefined) {
        const buttons = ids["char-talent-nodes"].all().filter((e) => e.tagName === "button");
        const at = buttons.findIndex((b) => b.textContent.startsWith(step.talent_node));
        if (at < 0) { out.steps.push({ missing: "talent " + step.talent_node }); continue; }
        buttons[at].fire("click"); await tick();
        out.steps.push(talentView());
      } else if (step.talent_dot !== undefined) {
        const svg = ids["char-talent-tree"].children[0];
        const dot = svg.all().find((e) => e.tagName === "circle" && e.getAttribute("cx") === step.talent_dot[0] && e.getAttribute("cy") === step.talent_dot[1]);
        if (!dot) { out.steps.push({ missing: "dot " + step.talent_dot }); continue; }
        dot.fire("click"); await tick();
        out.steps.push(talentView());
"""


def _harness() -> str:
    text = _ORIGINAL_HARNESS()
    anchor, view_anchor = char_tab._STEP_ANCHOR, char_tab._VIEW_ANCHOR
    assert text.count(anchor) == 1 and text.count(view_anchor) == 1
    text = text.replace(view_anchor, _VIEW + view_anchor, 1)
    return text.replace(anchor, _STEPS.lstrip("\n") + anchor, 1)


_ORIGINAL_HARNESS = char_tab._harness


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    char_tab._harness = _harness
    try:
        out: dict[str, Any] = char_tab._drive(folder, scenario)
    finally:
        char_tab._harness = _ORIGINAL_HARNESS
    return out


@pytest.fixture
def install(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The `macos-70058` capture as the install, under the stand-in home."""
    root = home / "Games" / "World of Warcraft"
    root.mkdir(parents=True)
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FLAVOR)
    monkeypatch.setenv("WOWLAB_WOW_ROOT", str(root))
    return root


def _cache_tables() -> None:
    """The recorded talent and name tables in the stand-in home's game-data
    cache, the way a download puts them there (`GameData.table`)."""
    data = gamedata.GameData(_Source(), cache_dir=gamedata.default_cache_dir())
    for table in (*talents.TABLES, talents.NAME_TABLE, "ChrSpecialization", "ChrClasses"):
        data.table(table, BUILD)


def _params() -> dict[str, Any]:
    return {"character": CHARACTER, "account": ACCOUNT, "flavor": FLAVOR}


def _scenario(server: Any, steps: list[dict[str, Any]], talents_out: str) -> dict[str, Any]:
    scenario = char_tab._scenario(server, steps, [CHARACTER])
    scenario["runs"].append({"command": TALENTS, "params": _params(), "stdout": talents_out})
    return scenario


def _talents_run(scenario: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    for run in scenario["runs"]:
        if run["command"] == TALENTS and run["params"] == params:
            report: dict[str, Any] = json.loads(run["stdout"])
            return report
    raise AssertionError(params)


def _set_talents(scenario: dict[str, Any], report: dict[str, Any]) -> None:
    for run in scenario["runs"]:
        if run["command"] == TALENTS:
            run["stdout"] = json.dumps(report)


def _requests(step: dict[str, Any]) -> list[dict[str, Any]]:
    return [r["body"] for r in step.get("newRequests", []) if r["body"] is not None]


# ─── the tree ────────────────────────────────────────────────────────────────


def test_the_tree_is_drawn_from_the_report_s_places_and_edges(
    server: Any, install: Path, tmp_path: Path
) -> None:
    _cache_tables()
    printed = _stdout(server, TALENTS, _params())
    report = cli.TalentsCharReport.model_validate_json(printed)
    assert report.tree is not None and report.tree.id == TREE and report.plan is not None
    steps = [{"char_tab": True}, {"pick": 0}, {"talent_show": True}]
    out = _drive(tmp_path / "node", _scenario(server, steps, printed))
    # Before a character is picked, Show the talents is off (as Twink's):
    # the shell's button is disabled (the stand-in DOM keeps only `hidden`).
    shell = (Path(ui.__file__).resolve().parent / "templates" / "page.html").read_text("utf-8")
    assert '<button id="char-talent-show" class="twink-show" type="button" disabled>' in shell
    view = out["steps"][-1]
    # The recorded talents' verdict leads the notes.
    assert view["notes"][0] == "The game tables do not refuse the recorded talents."
    # One run, the pick's parameters only: nothing asks for a download.
    assert _requests(view) == [{"command": TALENTS, "params": _params()}]
    assert view["statusError"] is False and view["fetchHidden"] is True
    assert view["status"].startswith("Talent tree 1116, system 10:")
    assert view["svg"] == {
        "tag": "svg",
        "ns": "http://www.w3.org/2000/svg",
        "viewBox": "620 1720 10060 4410",
        "hidden": "true",
    }
    # Every talent of the tree is a dot at its place and a button, in the
    # report's order; every edge between two of them is a line.
    assert [(d["cx"], d["cy"]) for d in view["dots"]] == [
        (str(n.pos_x), str(n.pos_y)) for n in report.tree.nodes
    ]
    places = {n.id: (n.pos_x, n.pos_y) for n in report.tree.nodes}
    assert [e["points"] for e in view["edges"]] == [
        f"{places[e.left][0]},{places[e.left][1]} {places[e.right][0]},{places[e.right][1]}"
        for e in report.tree.edges
        if e.left in places and e.right in places
    ]
    assert len(view["nodes"]) == len(report.tree.nodes) == 52
    # The recorded rank: the one talent the character has, at 4 of the tables' 5.
    at = [n.id for n in report.tree.nodes].index(RANKED)
    assert "talent-ranked" in view["dots"][at]["cls"].split()
    assert view["ranks"][at] == "4/5"
    assert view["nodes"][at]["text"] == f"{RANKED_NAME}: rank 4, maximum 5 in the tables"
    assert "talent-node-ranked" in view["nodes"][at]["cls"].split()
    assert sum("talent-ranked" in d["cls"] or "talent-full" in d["cls"] for d in view["dots"]) == 1
    # The loadout string, with its Copy button, and its check.
    assert view["loadout"]["hidden"] is False and view["loadout"]["code"] == STRING
    assert view["loadout"]["copies"] == 1
    assert "holds the same ranks as the recorded talents" in view["loadout"]["text"]
    # The report's remarks, as notes.
    assert any("last logout or /reload" in n for n in view["notes"])
    # No saved plan: nothing to lay over.
    assert view["plan"] == {"disabled": True, "options": [{"text": "None", "value": ""}]}


def test_a_talent_picked_shows_its_tip_by_button_and_by_dot(
    server: Any, install: Path, tmp_path: Path
) -> None:
    _cache_tables()
    printed = _stdout(server, TALENTS, _params())
    report = cli.TalentsCharReport.model_validate_json(printed)
    assert report.tree is not None
    ranked = next(n for n in report.tree.nodes if n.id == RANKED)
    steps = [
        {"char_tab": True},
        {"pick": 0},
        {"talent_show": True},
        {"talent_node": RANKED_NAME},
        {"talent_node": RANKED_NAME},
        {"talent_dot": [str(ranked.pos_x), str(ranked.pos_y)]},
    ]
    out = _drive(tmp_path / "node", _scenario(server, steps, printed))
    opened, closed, by_dot = out["steps"][-3:]
    assert opened["tip"]["hidden"] is False
    assert opened["tip"]["text"].startswith(RANKED_NAME)
    facts = opened["tip"]["facts"]
    assert facts[:2] == ["Recorded", "rank 4, maximum 5 in the tables"]
    entry = ranked.entries[0]
    assert f"Entry {entry.id}" in facts
    assert facts[facts.index(f"Entry {entry.id}") + 1] == (
        f"{RANKED_NAME}, spell {entry.spell_id}, up to rank 5 (chosen)"
    )
    assert "Where" in facts and "the left tree, row 1" in facts
    pressed = [n for n in opened["nodes"] if n["pressed"] == "true"]
    assert [n["text"] for n in pressed] == [f"{RANKED_NAME}: rank 4, maximum 5 in the tables"]
    # The button keeps the focus when the list is drawn again.
    assert opened["focused"] == f"{RANKED_NAME}: rank 4, maximum 5 in the tables"
    # A second pick of the same talent closes its tip.
    assert closed["tip"]["hidden"] is True
    assert all(n["pressed"] == "false" for n in closed["nodes"])
    # The dot opens the same tip.
    assert by_dot["tip"]["facts"] == facts
    at = [n.id for n in report.tree.nodes].index(RANKED)
    assert "talent-picked" in by_dot["dots"][at]["cls"].split()


def test_a_saved_plan_is_laid_over_the_tree(server: Any, install: Path, tmp_path: Path) -> None:
    _cache_tables()
    saved = _stdout(
        server,
        ["talents", "save"],
        {"name": "corruption", "tree": str(TREE), "rank": [f"{RANKED}=5", "105925=1"]},
    )
    assert json.loads(saved)["path"]
    printed = _stdout(server, TALENTS, _params())
    report = cli.TalentsCharReport.model_validate_json(printed)
    assert [p.name for p in report.plans] == ["corruption"]
    steps = [
        {"char_tab": True},
        {"pick": 0},
        {"talent_show": True},
        {"talent_plan": "0"},
        {"talent_node": RANKED_NAME},
        {"talent_plan": ""},
    ]
    out = _drive(tmp_path / "node", _scenario(server, steps, printed))
    shown, laid, tipped, gone = out["steps"][-4:]
    assert shown["plan"]["disabled"] is False
    assert [(o["text"], o["value"]) for o in shown["plan"]["options"]] == [
        ("None", ""),
        ("corruption", "0"),
    ]
    assert report.tree is not None
    order = [n.id for n in report.tree.nodes]
    at, other = order.index(RANKED), order.index(105925)
    assert "talent-planned" in laid["dots"][at]["cls"].split()
    assert "talent-differs" in laid["dots"][at]["cls"].split()  # 4 recorded, 5 planned
    assert "talent-planned" in laid["dots"][other]["cls"].split()
    assert laid["ranks"][at] == "4→5" and laid["ranks"][other] == "0→1"
    assert laid["nodes"][at]["text"] == f"{RANKED_NAME}: rank 4, maximum 5 in the tables · plan 5"
    assert laid["status"].startswith(
        "Plan corruption: 6 points spent; the tables do not refuse it."
    )
    assert tipped["tip"]["facts"][2:4] == ["Plan corruption", "rank 5"]
    assert not any("talent-planned" in d["cls"] for d in gone["dots"])
    assert gone["ranks"][at] == "4/5"
    # The open tip follows the plan picker: the plan's line goes with it.
    assert gone["tip"]["hidden"] is False
    assert not any(f.startswith("Plan ") for f in gone["tip"]["facts"])


def test_an_open_tip_follows_a_plan_picked_after_it(
    server: Any, install: Path, tmp_path: Path
) -> None:
    _cache_tables()
    plan = {"name": "corruption", "tree": str(TREE), "rank": [f"{RANKED}=5"]}
    assert json.loads(_stdout(server, ["talents", "save"], plan))["path"]
    printed = _stdout(server, TALENTS, _params())
    steps = [
        {"char_tab": True},
        {"pick": 0},
        {"talent_show": True},
        {"talent_node": RANKED_NAME},
        {"talent_plan": "0"},
    ]
    out = _drive(tmp_path / "node", _scenario(server, steps, printed))
    before, after = out["steps"][-2:]
    assert not any(f.startswith("Plan ") for f in before["tip"]["facts"])
    assert after["tip"]["facts"][2:4] == ["Plan corruption", "rank 5"]


# ─── the tables missing: the Download button ─────────────────────────────────


def test_without_the_tables_the_download_button_runs_fetch(
    server: Any, install: Path, tmp_path: Path
) -> None:
    bare = _stdout(server, TALENTS, _params())
    first = cli.TalentsCharReport.model_validate_json(bare)
    assert first.tree is None and first.tables_missing
    # The reply the Download button gets: the same command's report once
    # the tables are there (the server's run would download them).
    _cache_tables()
    full = _stdout(server, TALENTS, _params())
    steps = [{"char_tab": True}, {"pick": 0}, {"talent_show": True}, {"talent_fetch": True}]
    scenario = _scenario(server, steps, bare)
    scenario["runs"].append(
        {"command": TALENTS, "params": {**_params(), "fetch": True}, "stdout": full}
    )
    out = _drive(tmp_path / "node", scenario)
    missing, fetched = out["steps"][-2:]
    assert missing["fetchHidden"] is False
    assert missing["status"] == (
        "The talent tree needs the game's talent tables, which are not downloaded yet."
    )
    assert missing["dots"] == [] and missing["nodes"] == []
    # The loadout string needs no table.
    assert missing["loadout"]["code"] == STRING
    assert any("--fetch downloads them" in n for n in missing["notes"])
    assert _requests(fetched) == [{"command": TALENTS, "params": {**_params(), "fetch": True}}]
    assert len(fetched["dots"]) == 52 and fetched["fetchHidden"] is True


def test_the_standing_remarks_and_a_note_s_unconfirmed_part_are_shown_constructed(
    server: Any, install: Path, tmp_path: Path
) -> None:
    """The real report's standing remarks (the tables-only one among them);
    `constructed`: one note added to the recorded talents' check, holding the spec's
    tag, and the remark the CLI makes of what it leaves unconfirmed."""
    _cache_tables()
    printed = _stdout(server, TALENTS, _params())
    report = json.loads(printed)
    exported = f"Checked against build {BUILD}'s exported tables only"
    assert any(r.startswith(exported) for r in report["remarks"])
    report["plan"]["notes"].append(
        {
            "kind": "gate_unmet",
            "node": RANKED,
            "entry": None,
            "message": "a gate asks 5 points [verify]",
            "unverified": "that a gate counts its own tree's points",
        }
    )
    # As the CLI does: what a note leaves unconfirmed is a remark, said once.
    unconfirmed = "The tables do not confirm that a gate counts its own tree's points."
    report["remarks"].insert(0, unconfirmed)
    steps = [{"char_tab": True}, {"pick": 0}, {"talent_show": True}]
    scenario = _scenario(server, steps, printed)
    _set_talents(scenario, report)
    view = _drive(tmp_path / "node", scenario)["steps"][-1]
    assert view["notes"][0] == "The game tables do not refuse the recorded talents (1 note)."
    assert view["notes"][1] == "a gate asks 5 points (not yet confirmed)"
    assert view["notes"].count(unconfirmed) == 1
    assert sum("do not confirm" in n for n in view["notes"]) == 1
    assert any(n.startswith(exported) for n in view["notes"])
    assert any("talent window" in n for n in view["notes"])
    assert not any("[verify]" in n for n in view["notes"])


def test_with_only_the_names_missing_the_tree_draws_and_download_is_offered(
    server: Any, install: Path, tmp_path: Path
) -> None:
    data = gamedata.GameData(_Source(), cache_dir=gamedata.default_cache_dir())
    for table in talents.TABLES:
        data.table(table, BUILD)
    printed = _stdout(server, TALENTS, _params())
    report = cli.TalentsCharReport.model_validate_json(printed)
    assert report.tables_missing == [talents.NAME_TABLE] and report.tree is not None
    steps = [{"char_tab": True}, {"pick": 0}, {"talent_show": True}]
    out = _drive(tmp_path / "node", _scenario(server, steps, printed))
    view = out["steps"][-1]
    assert len(view["dots"]) == 52
    assert view["fetchHidden"] is False


def test_a_failed_run_shows_the_cli_s_words(server: Any, install: Path, tmp_path: Path) -> None:
    steps = [{"char_tab": True}, {"pick": 0}, {"talent_show": True}]
    scenario = char_tab._scenario(server, steps, [CHARACTER])  # no talents reply held
    out = _drive(tmp_path / "node", scenario)
    view = out["steps"][-1]
    assert view["statusError"] is True
    assert "harness: no reply for talents char" in view["status"]
    assert view["svg"] is None and view["showDisabled"] is False


# ─── hostile text ────────────────────────────────────────────────────────────


def test_hostile_talent_and_plan_text_draws_as_inert_text_constructed(
    server: Any, install: Path, tmp_path: Path
) -> None:
    _cache_tables()
    saved = _stdout(
        server, ["talents", "save"], {"name": "plain", "tree": str(TREE), "rank": [f"{RANKED}=5"]}
    )
    assert json.loads(saved)["path"]
    printed = _stdout(server, TALENTS, _params())
    hostile = "</script>" + IMG + RLO + "x" + LSEP + "y"
    escaped = "</script>" + IMG + "⟨U+202E⟩x⟨U+2028⟩y"
    report = json.loads(printed)
    node = next(n for n in report["tree"]["nodes"] if n["id"] == RANKED)
    node["name"] = hostile
    node["entries"][0]["name"] = hostile
    report["plans"][0]["name"] = hostile
    report["loadout_words"] = hostile
    report["remarks"].append(hostile)
    report["tree"]["label"] = hostile
    steps = [
        {"char_tab": True},
        {"pick": 0},
        {"talent_show": True},
        {"talent_plan": "0"},
        {"talent_node": escaped},
    ]
    scenario = _scenario(server, steps, printed)
    _set_talents(scenario, report)
    assert _talents_run(scenario, _params())["plans"][0]["name"] == hostile
    out = _drive(tmp_path / "node", scenario)
    shown, laid, tipped = out["steps"][-3:]
    assert shown["status"] == f"Talent {escaped}. Drawn from the game tables of build {BUILD}."
    assert escaped in shown["loadout"]["text"]
    assert shown["notes"][-1] == escaped
    assert [o["text"] for o in shown["plan"]["options"]] == ["None", escaped]
    assert laid["status"].startswith(f"Plan {escaped}: ")
    assert tipped["tip"]["text"].startswith(escaped)
    assert f"Plan {escaped}" in tipped["tip"]["facts"]
    drawn = json.dumps(out["steps"], ensure_ascii=False)
    assert RLO not in drawn and LSEP not in drawn
