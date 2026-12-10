"""Compare gear in `wowlab ui`'s Crew player panel (M25-33).

Opening a crew player fills Your character from the Character page's list
(the picked character first) and runs nothing; Compare gear runs
`blizzard compare` on its click alone and draws the report as text: one
line per slot, the slots where they out-gear you marked, and the totals.

Driven under Node with `test_ui_bnet.py`'s Crew harness (HTML sinks throw,
elements such as `a`, `img` and `script` are trapped, every request is
recorded; every crew run goes to the real server). The `char list` and
`blizzard compare` output is **constructed**: the reports the real CLI's
models make, the comparison from `test_geardiff.py`'s constructed replies
(provenance there). Nothing asks Blizzard anything (ADR-0012), and nothing
reads or writes a real install.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import test_geardiff as diff_tab
import test_ui_bnet as bnet_tab
import test_ui_crew as crew_tab

from wowlab_core import bnet, cli, geardiff

crew_at = crew_tab.crew_at
item = diff_tab.item
COMPARE = ["blizzard", "compare"]
LIST_PARAMS = {"brief": True}
ME = "Sandgraal-Rizzen"
ALT = "Alta-Rizzen"
RLO = chr(0x202E)

_STEPS = r"""
      } else if (step.compare !== undefined) {
        const before = requests.length;
        if (step.compare === "pick") { ids["bnet-crew-you"].value = step.value; ids["bnet-crew-you"].fire("change"); }
        if (step.compare === "click") ids["bnet-crew-compare"].fire("click");
        for (let i = 0; i < 40; i++) await tick();
        out.steps.push(Object.assign(compareView(), { newRequests: requests.slice(before) }));
      } else if (step.wait !== undefined) {
        for (let i = 0; i < 200; i++) await tick();
        out.steps.push({ waited: true });
"""

_VIEW = r"""
function compareView() {
  const you = ids["bnet-crew-you"];
  const slots = ids["bnet-crew-compare-slots"];
  const drawn = [];
  for (const s of ["bnet-crew-you", "bnet-crew-compare-lines", "bnet-crew-compare-slots", "bnet-crew-compare-status"]) drawn.push(...ids[s].all());
  return {
    compare: true,
    options: you.children.map((o) => ({ text: o.textContent, value: o.value })),
    value: you.value,
    youDisabled: you.disabled,
    buttonDisabled: ids["bnet-crew-compare"].disabled,
    status: ids["bnet-crew-compare-status"].textContent,
    statusError: has(ids["bnet-crew-compare-status"], "error"),
    lines: ids["bnet-crew-compare-lines"].children.map((c) => c.textContent),
    slots: slots.children.map((li) => ({ text: li.textContent, cls: li.className,
      badges: li.children.filter((c) => c.tagName === "span").map((c) => [c.className, c.textContent]) })),
    drawn: drawn.map((e) => ({ tag: e.tagName, cls: e.className, id: e.id, title: e.title,
      attrs: Object.keys(e.attrs), href: e.href === undefined ? null : String(e.href),
      src: e.src === undefined ? null : String(e.src) })),
  };
}
"""


_CREW_HARNESS = bnet_tab._crew_harness


def _harness() -> str:
    text = _CREW_HARNESS()
    anchor = crew_tab._ANCHOR
    view = crew_tab._VIEW_ANCHOR
    assert text.count(anchor) == 1 and text.count(view) == 1
    text = text.replace(view, _VIEW + view, 1)
    return text.replace(anchor, _STEPS.lstrip("\n") + anchor, 1)


def _drive(crew: Any, folder: Path, steps: list[dict[str, Any]], runs: list[dict[str, Any]]) -> Any:
    original = bnet_tab._crew_harness
    bnet_tab._crew_harness = _harness
    try:
        return bnet_tab._crew_drive(crew, folder, steps, runs)
    finally:
        bnet_tab._crew_harness = original


def _entry(label: str, **over: Any) -> dict[str, Any]:
    """One `char list --brief` row (constructed): a readable character."""
    row = {
        "label": label,
        "realm_folder": "Rizzen",
        "account": "<ACCOUNT>",
        "flavor": crew_tab.FLAVOR,
        "error": None,
        "no_lab_record": None,
        "mtime_ns": 1_700_000_000_000_000_000,
    }
    row.update(over)
    return row


def _char_list(*rows: dict[str, Any]) -> dict[str, Any]:
    stdout = json.dumps(
        {
            "flavor_folder": crew_tab.FLAVOR,
            "flavors": [],
            "account": None,
            "characters": list(rows),
            "not_looked_at": [],
            "notes": [],
        }
    )
    return bnet_tab._run(["char", "list"], LIST_PARAMS, stdout)


def _report(yours: str, theirs: str, diff: geardiff.GearDiff | None, **over: Any) -> str:
    fields: dict[str, Any] = {
        "game": "forever",
        "region": "us",
        "yours": yours.replace("-", " "),
        "theirs": theirs.replace("-", " "),
        "yours_gear": bnet.PartState(status="ok", fetched_at="2026-12-01T10:00:00+00:00"),
        "theirs_gear": bnet.PartState(status="ok", fetched_at="2026-12-02T11:30:00+00:00"),
        "absent": None,
        "diff": diff,
    }
    fields.update(over)
    return cli.BlizzardCompareReport(**fields).model_dump_json()


def _diff(head_name: str = "Helm") -> geardiff.GearDiff:
    mine = [
        item("HEAD", "Cap", 1, stats={"STAMINA": 3}),
        item("CHEST", "Vest", 3, stats={"STAMINA": 9}, armor=80),
        item("MAIN_HAND", "Oak Staff", 20, inv="TWOHWEAPON", stats={"INTELLECT": 10}),
        item("SHIRT", "Shirt", 5, inv="BODY"),
    ]
    theirs = [
        item("HEAD", head_name, 2, stats={"STAMINA": 5}),
        item("CHEST", "Robe", 4, inv="ROBE", stats={"STAMINA": 4}, armor=90),
        item("MAIN_HAND", "Sword", 21, inv="WEAPON", stats={"INTELLECT": 6}),
        item("OFF_HAND", "Orb", 22, inv="HOLDABLE", stats={"INTELLECT": 6}),
        item("SHIRT", "Shirt", 5, inv="BODY"),
    ]
    return geardiff.compare(
        diff_tab.profile(diff_tab.YOU, mine), diff_tab.profile(diff_tab.THEM, theirs)
    )


def _candidates(yours: str) -> list[dict[str, Any]]:
    key = crew_tab.KEY_A
    return [
        {"yours": yours, "theirs": key},
        {"yours": yours, "theirs": key, "flavor": crew_tab.FLAVOR},
    ]


def _opened() -> list[dict[str, Any]]:
    return [{"char_tab": True}, {"wait": True}, {"crew_tab": True}, {"crew_open": 0}]


def _compare_bodies(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [b for b in bnet_tab._blizzard_bodies(out) if b["command"] == COMPARE]


def _views(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [s for s in out["steps"] if s.get("compare") is True]


def _inert(view: dict[str, Any]) -> None:
    """Everything drawn is text: no link, picture, id, title or attribute,
    and only the comparison's own classes."""
    for e in view["drawn"]:
        assert e["tag"] in {"li", "span", "option", "#text"}, e
        assert e["cls"] in {
            "",
            "compare-theirs",
            "compare-yours",
            "badge badge-theirs",
            "badge badge-yours",
        }, e
        assert e["id"] == "" and e["title"] == "" and e["attrs"] == [], e
        assert e["href"] is None and e["src"] is None, e


def test_compare_runs_on_its_click_only_and_draws_each_slot_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(crew_tab._three())
    runs = [_char_list(_entry(ALT, mtime_ns=1), _entry(ME))]
    runs += [
        bnet_tab._run(COMPARE, p, _report(ME, crew_tab.KEY_A, _diff())) for p in _candidates(ME)
    ]
    steps = [*_opened(), {"compare": "look"}, {"compare": "click"}]
    out = _drive(crew, tmp_path / "node", steps, runs)
    looked, shown = _views(out)
    # Opening the player lists your characters, latest first, and runs nothing.
    assert [o["value"] for o in looked["options"]] == [ME, ALT]
    assert looked["value"] == ME and looked["buttonDisabled"] is False
    assert looked["youDisabled"] is False and looked["lines"] == [] and looked["slots"] == []
    assert looked["newRequests"] == []
    bodies = _compare_bodies(out)
    assert len(bodies) == 1 and bodies[0]["params"] in _candidates(ME)
    assert shown["status"] == "" and shown["statusError"] is False
    assert shown["lines"] == [
        "They out-gear you in 2 slots: Head, Main Hand and Off Hand; 1 slot is mixed (each ahead in something).",
        "All gear: they have -3 Stamina, +10 Armor, +2 Intellect",
        "Your gear fetched 2026-12-01 10:00 UTC; theirs fetched 2026-12-02 11:30 UTC",
    ]
    slots = shown["slots"]
    assert [s["text"] for s in slots] == [
        "Head: you Cap, they Helm; they have +2 StaminaThey out-gear you",
        "Chest: you Vest, they Robe; they have -5 Stamina, +10 Armor (each ahead in something)",
        "Main Hand and Off Hand: you Oak Staff, they Sword and Orb; they have +2 IntellectThey out-gear you",
        "Shirt: you Shirt, they Shirt (nothing to compare)",
    ]
    assert [s["cls"] for s in slots] == ["compare-theirs", "", "compare-theirs", ""]
    assert slots[0]["badges"] == [["badge badge-theirs", "They out-gear you"]]
    _inert(shown)


def test_another_character_of_yours_is_compared_when_chosen_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(crew_tab._three())
    mine = [item("HEAD", "Crown", 9, stats={"STAMINA": 9})]
    theirs = [item("HEAD", "Helm", 2, stats={"STAMINA": 5})]
    diff = geardiff.compare(
        diff_tab.profile(diff_tab.YOU, mine), diff_tab.profile(diff_tab.THEM, theirs)
    )
    runs = [
        _char_list(_entry(ME), _entry(ALT, mtime_ns=1), _entry("Other-Rizzen", flavor="_other_"))
    ]
    runs += [
        bnet_tab._run(COMPARE, p, _report(ALT, crew_tab.KEY_A, diff)) for p in _candidates(ALT)
    ]
    steps = [*_opened(), {"compare": "pick", "value": ALT}, {"compare": "click"}]
    out = _drive(crew, tmp_path / "node", steps, runs)
    picked, shown = _views(out)
    # Only characters of the crew book's game version are offered.
    assert [o["value"] for o in picked["options"]] == [ME, ALT]
    assert _compare_bodies(out)[0]["params"]["yours"] == ALT
    assert shown["lines"][0] == "They out-gear you in no slot."
    assert shown["slots"][0]["cls"] == "compare-yours"
    assert shown["slots"][0]["badges"] == [["badge badge-yours", "You out-gear them"]]


def test_nothing_saved_says_why_and_an_error_is_shown_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(crew_tab._three())
    absent = "nothing is saved from Blizzard for Sandgraal Rizzen; fetch it first"
    runs = [_char_list(_entry(ME))]
    runs += [
        bnet_tab._run(COMPARE, p, _report(ME, crew_tab.KEY_A, None, absent=absent, yours_gear=None))
        for p in _candidates(ME)
    ]
    steps = [*_opened(), {"compare": "click"}]
    out = _drive(crew, tmp_path / "node", steps, runs)
    (shown,) = _views(out)
    assert shown["status"] == "Nothing compared: " + absent + "."
    assert shown["statusError"] is False and shown["lines"] == [] and shown["slots"] == []


def test_without_the_character_list_there_is_nothing_to_choose(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(crew_tab._three())
    out = _drive(
        crew, tmp_path / "node", [{"crew_tab": True}, {"crew_open": 0}, {"compare": "click"}], []
    )
    (view,) = _views(out)
    assert view["options"] == [] and view["buttonDisabled"] is True and view["youDisabled"] is True
    assert view["status"] == "Open the Character page once to list your characters here."
    assert _compare_bodies(out) == []


def test_hostile_words_stay_text_constructed(crew_at: Any, tmp_path: Path) -> None:
    crew = crew_at(crew_tab._three())
    hostile = f"<img src=x onerror=alert(1)>{RLO}"
    runs = [_char_list(_entry(ME))]
    runs += [
        bnet_tab._run(COMPARE, p, _report(ME, crew_tab.KEY_A, _diff(head_name=hostile)))
        for p in _candidates(ME)
    ]
    out = _drive(crew, tmp_path / "node", [*_opened(), {"compare": "click"}], runs)
    (shown,) = _views(out)
    head = shown["slots"][0]["text"]
    assert "<img src=x onerror=alert(1)>" in head and RLO not in head
    _inert(shown)


def test_the_markup_is_static_and_the_script_runs_only_compare() -> None:
    page = (bnet_tab._TEMPLATES / "page.html").read_text(encoding="utf-8")
    start = page.index('<section id="bnet-crew-panel"')
    part = page[start : page.index("</section>", start)]
    assert '<select id="bnet-crew-you" disabled></select>' in part
    assert '<button id="bnet-crew-compare" type="button" disabled>Compare gear</button>' in part
    assert "[verify]" not in part
    script = (bnet_tab._TEMPLATES / "page.js").read_text(encoding="utf-8")
    body = script[script.index("// ─── gear against theirs (M25-33) ───") :]
    body = body[: body.index("// ─── the character's saved armory profile (M25-07) ───")]
    code = "\n".join(line for line in body.splitlines() if not line.strip().startswith("//"))
    assert re.findall(r"runJson\(\[([^\]]*)\]", code) == ['"blizzard", "compare"']
    assert script.count("() => runCompare()") == 1 and "[verify]" not in body
    classes = re.findall(r"className\s*=\s*([^;]+);", code)
    assert classes == ['"compare-" + verdict', '"badge badge-" + verdict']
