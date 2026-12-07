"""The twink gaps on the paperdoll (M25-12).

Show the gaps marks each paperdoll slot from the same `char twink --json`
run: a slot with a better candidate is lit and its mark gives the gap's
size, a slot whose worn item no candidate beats is marked "Top", a slot
whose worn item is not scored is marked "?", and a slot with no candidate
gets no mark. A mark opens the side panel beside the gear: the slot's
candidates as the report ranks them, each with its icon, name, item level,
required level, score, its gain and stat changes against the worn item,
where it comes from and its Wowhead link; the bracket's planner link; and
the slots already at their best.

Driven under Node with the harness of `test_ui_twink.py` (that of
`test_ui_character_page.py` and the modules before it), fed what the real
CLI printed through the real server for the captured warlock (Sandgraal,
`macos-70888`) and the recorded game tables of 1.60.1.70888. Sandgraal
wears nothing that is the best for a bracket, so that case is
`constructed`: the real report edited so the chest's worn item is its
first candidate. Hostile names and foreign addresses are `constructed`
too. Nothing reads or writes a real install.
"""

# ruff: noqa: F811 - `server`, `both` and `tables` are imported fixtures, requested by name

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import test_ui_home as home_tab
import test_ui_twink as twink_tab
from test_ui_twink import both, home, server, tables  # noqa: F401 - the fixtures

from wowlab_core import ui

TWINK = twink_tab.TWINK
RLO = twink_tab.RLO
PLANNER = twink_tab.PLANNER
_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"

_STEPS = r"""
      } else if (step.doll_gaps !== undefined) {
        const before = requests.length;
        if (step.doll_gaps === "mark") {
          const marks = ids["char-gear"].all().filter((e) => e.tagName === "button" && has(e, "gap-mark")
            && String(e.getAttribute("aria-label")).startsWith(step.slot + ":"));
          if (!marks[0]) { out.steps.push({ missing: "mark " + step.slot }); continue; }
          marks[0].fire("click"); await tick();
        }
        if (step.doll_gaps === "close") { ids["char-gaps-close"].fire("click"); await tick(); }
        if (step.doll_gaps === "escape") { ids["char-gaps"].dispatchEvent({ type: "keydown", key: "Escape" }); await tick(); }
        out.steps.push({ dollGaps: Object.assign(dollGapsView(), { newRequests: requests.slice(before) }) });
"""

_VIEW = r"""
function dollGapsView() {
  const doll = ids["char-gear"];
  const side = ids["char-gaps"];
  const first = (e, c) => e.all().find((x) => has(x, c)) || null;
  const rows = doll.all().filter((e) => e.tagName === "li" && has(e, "gear-row"));
  const planner = ids["char-gaps-planner"];
  return {
    marks: rows.filter((li) => first(li, "gap-mark")).map((li) => {
      const mark = first(li, "gap-mark");
      return { slot: String(mark.getAttribute("aria-label")).split(":")[0], text: mark.textContent,
        cls: mark.className, row: li.className, expanded: mark.getAttribute("aria-expanded"),
        label: mark.getAttribute("aria-label") };
    }),
    rows: rows.length,
    hidden: side.hidden,
    open: has(ids["char-gear-panel"], "gaps-open"),
    title: ids["char-gaps-title"].textContent,
    worn: ids["char-gaps-worn"].textContent,
    verdict: ids["char-gaps-verdict"].textContent,
    best: ids["char-gaps-best"].textContent,
    noteHidden: ids["char-gaps-note"].hidden,
    plannerHidden: planner.hidden, plannerHref: planner.href || null,
    focused: documentStub.activeElement ? (documentStub.activeElement.id || documentStub.activeElement.className) : null,
    cands: ids["char-gaps-list"].children.map((li) => {
      const name = first(li, "gaps-name");
      return {
        name: name.textContent, tag: name.tagName, href: name.tagName === "a" && !name.hidden ? name.href : null,
        imgs: li.all().filter((x) => x.tagName === "img").map((x) => String(x.src)),
        facts: first(li, "gaps-facts").textContent,
        stats: first(li, "gaps-stats").children.map((s) => [s.textContent, s.className]),
        from: first(li, "gaps-from").textContent,
      };
    }),
  };
}
"""


_BASE = twink_tab._harness  # the Twink panel's harness, before this module wraps it


def _harness() -> str:
    text = _BASE()
    assert text.count(home_tab._ANCHOR) == 1 and text.count(home_tab._VIEW_ANCHOR) == 1
    text = text.replace(home_tab._VIEW_ANCHOR, _VIEW + home_tab._VIEW_ANCHOR, 1)
    return text.replace(home_tab._ANCHOR, _STEPS.lstrip("\n") + home_tab._ANCHOR, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = twink_tab._harness
    twink_tab._harness = _harness
    try:
        out = twink_tab._drive(folder, scenario)
    finally:
        twink_tab._harness = original
    assert out.get("error") is None, out.get("error")
    return out


def _gap_steps(out: dict[str, Any]) -> list[dict[str, Any]]:
    missing = [s for s in out["steps"] if "missing" in s]
    assert not missing, missing
    return [s["dollGaps"] for s in out["steps"] if "dollGaps" in s]


def _slot(panel: dict[str, Any], n: int) -> dict[str, Any]:
    [found] = [s for s in panel["slots"] if s["slot"] == n]
    return found


def _named(c: dict[str, Any]) -> str:
    suffix = c["suffix"]["name"] if c["suffix"] and c["suffix"]["name"] else None
    return f"{c['name']} {suffix}" if suffix else str(c["name"])


def _signed(value: float) -> str:
    return f"+{value:g}" if value > 0 else f"{value:g}"


def _stat_rows(candidate: dict[str, Any]) -> list[list[str]]:
    return [
        [
            f"{_signed(s['amount'])} {s['name'].replace('_', ' ')} (worth {_signed(s['worth'])})",
            "gaps-up" if s["amount"] > 0 else "gaps-down",
        ]
        for s in candidate["stat_changes"]
    ]


# ─── the markup ──────────────────────────────────────────────────────────────


def test_the_side_panel_is_static_markup_with_links_and_no_href() -> None:
    page = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    anchors = re.findall(r"<a\b[^>]*>", page)
    gap_links = [a for a in anchors if 'id="char-gaps-' in a]
    assert gap_links == [
        '<a id="char-gaps-planner" class="dressing-link" target="_blank" '
        'rel="noopener noreferrer" hidden>',
        *(
            f'<a id="char-gaps-wowhead-{i}" class="gaps-name gaps-wowhead" target="_blank" '
            'rel="noopener noreferrer" hidden>'
            for i in range(20)
        ),
    ]
    side = page[page.index('<aside id="char-gaps"') : page.index("</aside>")]
    assert (
        '<p id="char-gaps-note" class="gaps-note">Crafted items are not covered; an item with '
        "no required level may still need a quest's level.</p>"
    ) in side
    assert " hidden>" in side.splitlines()[0]
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    # Every gap link goes through the one checked helper, for its own site.
    assert script.count('pointOutside(anchor, c.wowhead, "wowhead")') == 1
    assert script.count('pointOutside(planner, panel.planner, "forevertwinking")') == 1
    # The section is named, and the paperdoll's drawGear only hands it rows.
    assert script.count("// ─── the twink gaps on the paperdoll (M25-12) ───") == 1
    assert script.count('runJson(["char", "twink"], params)') == 1


# ─── the marks and the side panel ────────────────────────────────────────────


def test_a_slot_with_suggestions_lights_and_opens_its_items(
    server: Any, both: Path, tables: Path, tmp_path: Path
) -> None:
    steps = [
        {"doll_gaps": "look"},
        {"twink": "show"},
        {"doll_gaps": "look"},
        {"doll_gaps": "mark", "slot": "Chest"},
    ]
    scenario = twink_tab._scenario(server, steps)
    panel = twink_tab._report(scenario)["twink"]
    out = _drive(tmp_path / "node", scenario)
    before, shown, opened = _gap_steps(out)
    # Nothing marked before Show the gaps; the paperdoll is drawn.
    assert before["rows"] > 0 and before["marks"] == [] and before["hidden"] is True
    # After: one mark per slot with candidates and a verdict, in sheet order.
    marked = {m["slot"]: m for m in shown["marks"]}
    chest = _slot(panel, 5)
    assert chest["verdict"] == "better"
    assert marked["Chest"]["text"] == f"+{chest['gap']:g}" == "+11.05"
    assert "gap-mark-better" in marked["Chest"]["cls"] and "gap-lit" in marked["Chest"]["row"]
    assert marked["Chest"]["label"] == (
        f"Chest: {chest['gap_words']}. Show the items for this slot"
    )
    # A worn item that is not scored: "?", not lit.
    assert marked["Waist"]["text"] == "?" and "gap-lit" not in marked["Waist"]["row"]
    assert "gap-unknown" in marked["Waist"]["row"]
    # No candidate in the 19 list for the trinkets: no mark.
    assert {"Trinket 1", "Trinket 2", "Shirt", "Tabard"}.isdisjoint(marked)
    lit = {s["slot_name"] for s in panel["slots"] if s["verdict"] == "better"}
    assert {m["slot"] for m in shown["marks"] if "gap-lit" in m["row"]} == lit
    # Opening asks for nothing; the side panel shows the chest's items.
    assert opened["newRequests"] == []
    assert opened["hidden"] is False and opened["open"] is True
    assert opened["title"] == "Items for this slot: Chest · level 19 bracket · affliction weights"
    assert opened["worn"] == "Worn: Barbaric Linen Vest · item level 14 · score 3.6"
    assert opened["verdict"] == chest["gap_words"]
    assert [c["name"] for c in opened["cands"]] == [_named(c) for c in chest["candidates"]]
    best = chest["candidates"][0]
    top = opened["cands"][0]
    level = (
        f"requires level {best['required_level']}"
        if best["required_level"] > 1
        else "no level required"
    )
    assert top["facts"].startswith(
        f"item level {best['item_level']} · {level} · score {best['score']:g} · "
        f"+{best['score_gain']:g} against the worn item"
    )
    assert top["stats"] == _stat_rows(best)
    assert ["-2 spell power (worth -2)", "gaps-down"] in top["stats"]
    assert top["from"] == f"Where to get it: {best['source']}"
    assert top["tag"] == "a" and top["href"] == best["wowhead"]
    if best["icon"]:
        assert top["imgs"] == [best["icon"]]
    assert opened["plannerHidden"] is False
    assert opened["plannerHref"] == PLANNER.replace("l29", "l19")
    assert opened["best"] == (
        "Every worn item has a candidate that scores higher under these weights, or is not scored."
    )
    # What the panel does not cover: a static line under the list (its words
    # are graded in the markup test; the stand-in DOM holds no static text).
    assert opened["noteHidden"] is False
    assert opened["focused"] == "char-gaps-close"
    assert {m["slot"]: m["expanded"] for m in opened["marks"]}["Chest"] == "true"
    assert not out["traps"]
    twink_tab._only_api(out)


def test_an_empty_slot_shows_the_whole_candidate(
    server: Any, both: Path, tables: Path, tmp_path: Path
) -> None:
    steps = [{"twink": "show"}, {"doll_gaps": "mark", "slot": "Head"}, {"doll_gaps": "close"}]
    scenario = twink_tab._scenario(server, steps)
    panel = twink_tab._report(scenario)["twink"]
    out = _drive(tmp_path / "node", scenario)
    opened, closed = _gap_steps(out)
    head = _slot(panel, 1)
    assert head["worn"] is None and head["verdict"] == "better"
    mark = {m["slot"]: m for m in opened["marks"]}["Head"]
    assert mark["text"] == f"+{head['gap']:g}" and "gap-lit" in mark["row"]
    assert "gear-row-empty" in mark["row"]
    assert opened["worn"] == "Empty"
    assert opened["verdict"] == head["gap_words"]
    first = head["candidates"][0]
    assert f"+{first['score']:g} in the empty slot" in opened["cands"][0]["facts"]
    assert opened["cands"][0]["stats"] == _stat_rows(first)
    assert all(row[1] == "gaps-up" for row in opened["cands"][0]["stats"])
    # Close hides the panel and puts focus back on the slot's mark.
    assert closed["hidden"] is True and closed["open"] is False
    assert closed["cands"] == [] and closed["plannerHidden"] is True
    assert "gap-mark" in str(closed["focused"])
    assert all(m["expanded"] == "false" for m in closed["marks"])
    assert not out["traps"]


def test_a_best_in_slot_slot_constructed(
    server: Any, both: Path, tables: Path, tmp_path: Path
) -> None:
    steps = [{"twink": "show"}, {"doll_gaps": "look"}, {"doll_gaps": "mark", "slot": "Chest"}]
    scenario = twink_tab._scenario(server, steps)
    report = twink_tab._report(scenario)
    chest = _slot(report["twink"], 5)
    # As the library reports a worn item that is its slot's first candidate
    # (test_cli_char_twink_gaps.py builds one from the same tables).
    chest["verdict"] = "best"
    chest["gap"] = 0
    chest["gap_words"] = "the worn item is as good as the best candidate, or better"
    first = chest["candidates"][0]
    first.update(worn=True, score_gain=0, stat_changes=[])
    for c in chest["candidates"][1:]:
        c["score_gain"] = round(c["score"] - first["score"], 2)
    twink_tab._twink_run(scenario)["stdout"] = json.dumps(report)
    out = _drive(tmp_path / "node", scenario)
    shown, opened = _gap_steps(out)
    mark = {m["slot"]: m for m in shown["marks"]}["Chest"]
    assert mark["text"] == "Top" and "gap-mark-best" in mark["cls"]
    assert "gap-best" in mark["row"] and "gap-lit" not in mark["row"]
    assert opened["verdict"] == chest["gap_words"]
    assert opened["best"] == (
        "No candidate scores higher under these weights: Chest (Barbaric Linen Vest)"
    )
    top = opened["cands"][0]
    assert " · 0 against the worn item · " in top["facts"] and top["facts"].endswith(" · worn")
    assert top["stats"] == [
        [
            "The same scored stats as the worn item (weapon damage and armour are not compared)",
            "",
        ]
    ]
    # The others are worse: a gain below 0.
    second = chest["candidates"][1]
    assert f"{second['score_gain']:g} against the worn item" in opened["cands"][1]["facts"]
    assert not out["traps"]


def test_a_bracket_change_marks_again_and_redraws_the_open_slot(
    server: Any, both: Path, tables: Path, tmp_path: Path
) -> None:
    steps = [
        {"twink": "show"},
        {"doll_gaps": "mark", "slot": "Chest"},
        {"twink": "bracket", "value": 29},
        {"doll_gaps": "look"},
    ]
    scenario = twink_tab._scenario(server, steps)
    at_19 = twink_tab._report(scenario)["twink"]
    at_29 = twink_tab._report(scenario, 29)["twink"]
    out = _drive(tmp_path / "node", scenario)
    opened, after = _gap_steps(out)
    assert opened["title"] == "Items for this slot: Chest · level 19 bracket · affliction weights"
    assert opened["cands"][0]["name"] == _named(_slot(at_19, 5)["candidates"][0])
    # The side panel stays on the chest, now from the 29 list.
    chest = _slot(at_29, 5)
    assert after["hidden"] is False and after["title"] == (
        "Items for this slot: Chest · level 29 bracket · affliction weights"
    )
    assert [c["name"] for c in after["cands"]] == [_named(c) for c in chest["candidates"]]
    assert after["verdict"] == chest["gap_words"] == "the best candidate scores 17.6 more"
    assert after["plannerHref"] == PLANNER
    # An item with random suffixes is shown with its best; which drops is chance.
    for shown_c, c in zip(after["cands"], chest["candidates"], strict=True):
        words = "with its best suffix; which suffix drops is chance"
        if c["suffix"]:
            n = len(c["other_suffixes"])
            count = " (1 other)" if n == 1 else f" ({n} others)" if n else ""
            assert f"{words}{count}" in shown_c["facts"]
        else:
            assert words not in shown_c["facts"]
    assert any(c["suffix"] for c in chest["candidates"])
    marked = {m["slot"]: m for m in after["marks"]}
    assert marked["Chest"]["text"] == "+17.6" and marked["Chest"]["expanded"] == "true"
    # The 29 list has trinkets: their empty slots are lit now; one mark each.
    assert marked["Trinket 1"]["text"] == f"+{_slot(at_29, 13)['gap']:g}"
    assert len(after["marks"]) == len({m["slot"] for m in after["marks"]})
    assert not out["traps"]


def test_a_worn_item_above_the_cap_and_suffix_counts_constructed(
    server: Any, both: Path, tables: Path, tmp_path: Path
) -> None:
    steps = [{"twink": "show"}, {"doll_gaps": "mark", "slot": "Chest"}]
    scenario = twink_tab._scenario(server, steps)
    report = twink_tab._report(scenario)
    chest = _slot(report["twink"], 5)
    # As the library reports a worn item whose required level is above the
    # cap (test_cli_char_twink_gaps.py runs one): set against nothing.
    chest["worn"].update(above_cap=True, required_level=22)
    first, second, third = chest["candidates"][:3]
    chest["gap"] = first["score"]
    chest["gap_words"] = (
        "the worn item needs a level above this bracket's, so it counts as nothing; the "
        f"best candidate scores {first['score']:g}"
    )
    suffix = {"id": 1, "name": "of the Owl", "score": 1.0, "stats": []}
    for c, others in ((first, 0), (second, 1), (third, 2)):
        c["score_gain"] = c["score"]
        c["stat_changes"] = [
            {"stat": t["stat"], "name": t["name"], "amount": t["amount"], "worth": 0.5}
            for t in c["stats"]
        ]
        c["suffix"] = suffix
        c["other_suffixes"] = [dict(suffix, id=10 + i) for i in range(others)]
    twink_tab._twink_run(scenario)["stdout"] = json.dumps(report)
    out = _drive(tmp_path / "node", scenario)
    [opened] = _gap_steps(out)
    assert opened["worn"].endswith(" · above this bracket's level")
    assert opened["verdict"] == chest["gap_words"]
    facts = [c["facts"] for c in opened["cands"][:3]]
    for line, c in zip(facts, (first, second, third), strict=True):
        assert f"+{c['score']:g} (the worn item counts as nothing in this bracket)" in line
        assert "against the worn item" not in line
    words = "with its best suffix; which suffix drops is chance"
    assert f"{words} ·" in facts[0] and "other" not in facts[0]
    assert f"{words} (1 other)" in facts[1]
    assert f"{words} (2 others)" in facts[2]
    assert not out["traps"]


def test_a_failed_run_takes_the_marks_away_constructed(
    server: Any, both: Path, tables: Path, tmp_path: Path
) -> None:
    steps = [
        {"twink": "show"},
        {"doll_gaps": "mark", "slot": "Chest"},
        {"twink": "bracket", "value": 29},
        {"doll_gaps": "look"},
    ]
    scenario = twink_tab._scenario(server, steps)
    twink_tab._twink_run(scenario, 29).update(exit_code=1, stdout="", stderr="tables down")
    out = _drive(tmp_path / "node", scenario)
    _, after = _gap_steps(out)
    assert after["marks"] == [] and after["hidden"] is True
    assert not out["traps"]


def test_hostile_words_are_text_and_foreign_addresses_get_no_link_constructed(
    server: Any, both: Path, tables: Path, tmp_path: Path
) -> None:
    steps = [{"twink": "show"}, {"doll_gaps": "mark", "slot": "Chest"}, {"doll_gaps": "escape"}]
    scenario = twink_tab._scenario(server, steps)
    report = twink_tab._report(scenario)
    panel = report["twink"]
    panel["planner"] = "https://forevertwinking.com.evil.example/planner"
    chest = _slot(panel, 5)
    chest["gap_words"] = "<img src=x onerror=alert(1)>" + RLO
    first = chest["candidates"][0]
    first["name"] = "<b>Shiny</b>" + RLO
    first["wowhead"] = "https://www.wowhead.com@evil.example/item=1"
    first["icon"] = "https://evil.example/icon.jpg"
    first["source"] = "javascript:alert(1)"
    first["stat_changes"] = [{"stat": 7, "name": "<i>x</i>", "amount": 3, "worth": 1.5}]
    twink_tab._twink_run(scenario)["stdout"] = json.dumps(report)
    out = _drive(tmp_path / "node", scenario)
    opened, escaped = _gap_steps(out)
    assert opened["verdict"] == "<img src=x onerror=alert(1)>⟨U+202E⟩"
    top = opened["cands"][0]
    assert top["name"] == "<b>Shiny</b>⟨U+202E⟩" and top["tag"] == "span"
    assert top["imgs"] == [] and top["from"] == "Where to get it: javascript:alert(1)"
    assert top["stats"] == [["+3 <i>x</i> (worth +1.5)", "gaps-up"]]
    # The second candidate keeps its own link.
    assert opened["cands"][1]["href"] == chest["candidates"][1]["wowhead"]
    assert opened["plannerHidden"] is True and opened["plannerHref"] is None
    # Escape closes the panel.
    assert escaped["hidden"] is True
    assert not out["traps"]
    twink_tab._only_api(out)
