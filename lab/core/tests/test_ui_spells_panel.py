"""The Spells panel of the Character page in `wowlab ui` (M25-31).

Show the spells runs `wowlab char spells` with the pick's parameters
(nothing downloaded); the panel lists each spellbook tab, and each spell
with its icon box, its name on its Wowhead page (one of page.html's static
links, pointed through `outsideAddress`), its rank and the keys that reach
it. "No key only" keeps the spells the report's `no_key` names.

The page is driven under Node with the stand-in DOM and the Character tab's
harness (`test_ui_character.py`), with Node's own `URL` given to the page as
a browser gives it, fed what the real CLI printed through the
real server for the `macos-71139` capture's own character (Sandgraal-Rizzen's
real schema-5 record: 64 spellbook items on 4 tabs), copied under a stand-in
home folder. Cases labelled `constructed` edit the real report before the
page reads it: a spell name that tries to be markup or carries U+2028 and
U+202E, a hostile Wowhead address, and a picture from another host. Nothing
reads or writes a real install.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest
import test_ui_character as char_tab
import test_ui_explorer as first_stage
from test_ui_explorer import FLAVOR, IMG, LSEP, RLO, _page_ids, _send, _stdout

from wowlab_core import cli, ui

home = first_stage.home
server = first_stage.server

CAPTURE = Path(__file__).resolve().parent / "fixtures" / "macos-71139"
CHARACTER = "1/Sandgraal-Rizzen"
ACCOUNT = "LABACCOUNTA"
SPELLS = ["char", "spells"]
_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"

_VIEW = r"""
ctx.URL = URL;
function spellView() {
  const box = ids["char-spells"];
  const rows = box.all().filter((e) => has(e, "spell-row")).map((li) => {
    const words = li.all().find((e) => has(e, "spell-words"));
    const label = words ? words.children[0] : null;
    const pic = li.all().find((e) => has(e, "pic"));
    const img = pic ? pic.children.find((c) => c.tagName === "img") : null;
    const part = (c) => { const e = li.all().find((x) => has(x, c)); return e ? e.textContent : null; };
    return {
      name: label ? label.textContent : null,
      tag: label ? label.tagName : null,
      id: label && label.tagName === "a" ? label.id : null,
      href: label && typeof label.href === "string" ? label.href : null,
      title: label ? label.title || null : null,
      rank: part("spell-subtext"),
      keys: part("spell-keys"),
      quiet: has(li, "spell-quiet"),
      icon: img ? String(img.src) : null,
      pics: pic ? 1 : 0,
    };
  });
  return {
    panelHidden: ids["char-spells-panel"].hidden,
    showDisabled: ids["char-spells-show"].disabled,
    status: ids["char-spells-status"].textContent,
    statusError: has(ids["char-spells-status"], "error"),
    tabs: box.all().filter((e) => e.tagName === "h4").map((e) => e.textContent),
    rows: rows,
    notes: ids["char-spells-notes"].children.map((li) => li.textContent),
  };
}
"""

_STEPS = r"""
      } else if (step.spell_view !== undefined) {
        out.steps.push(spellView());
      } else if (step.spell_show !== undefined) {
        const before = requests.length;
        ids["char-spells-show"].fire("click"); await tick();
        out.steps.push(Object.assign(spellView(), { newRequests: requests.slice(before) }));
      } else if (step.spell_nokey !== undefined) {
        ids["char-spells-nokey"].checked = step.spell_nokey; ids["char-spells-nokey"].fire("change"); await tick();
        out.steps.push(spellView());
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
    """The `macos-71139` capture as the install, under the stand-in home."""
    root = home / "Games" / "World of Warcraft"
    root.mkdir(parents=True)
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FLAVOR)
    monkeypatch.setenv("WOWLAB_WOW_ROOT", str(root))
    return root


def _params() -> dict[str, Any]:
    return {"character": CHARACTER, "account": ACCOUNT, "flavor": FLAVOR}


def _scenario(server: Any, steps: list[dict[str, Any]], spells_out: str | None) -> dict[str, Any]:
    """The Character tab's scenario for this capture's one character: the
    list, the pick's reads and, unless None, `char spells` as printed."""
    runs = [
        {
            "command": ["char", "list"],
            "params": char_tab.LIST_PARAMS,
            "stdout": _stdout(server, ["char", "list"], char_tab.LIST_PARAMS),
        }
    ]
    for command in char_tab.PICK_READS:
        runs.append(
            {
                "command": list(command),
                "params": _params(),
                "stdout": _stdout(server, list(command), _params()),
            }
        )
    if spells_out is not None:
        runs.append({"command": SPELLS, "params": _params(), "stdout": spells_out})
    return {
        "ids": _page_ids(),
        "sep": "/",
        "commands": _send(server, "GET", "/api/commands").json(),
        "first_flavor": FLAVOR,
        "trees": {},
        "explains": {},
        "runs": runs,
        "held": [],
        "steps": steps,
    }


def _requests(step: dict[str, Any]) -> list[dict[str, Any]]:
    return [r["body"] for r in step.get("newRequests", []) if r["body"] is not None]


def _shown(server: Any, steps: list[dict[str, Any]], tmp_path: Path, report: Any = None) -> Any:
    printed = _stdout(server, SPELLS, _params()) if report is None else json.dumps(report)
    return _drive(tmp_path / "node", _scenario(server, steps, printed))


# ─── the markup ──────────────────────────────────────────────────────────────


def test_the_spell_links_are_static_markup_with_no_href() -> None:
    page = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    found = re.findall(r'<a id="char-spells-wowhead-(\d+)"[^>]*>', page)
    assert found == [str(n) for n in range(300)]
    assert (
        page.count(
            'class="spell-name spell-wowhead" target="_blank" rel="noopener noreferrer" hidden></a>'
        )
        == 300
    )
    assert '<button id="char-spells-show" class="twink-show" type="button" disabled>' in page
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    assert "const SPELL_LINK_COUNT = 300;" in script
    # The one call that points a spell link: Wowhead's key, through `pointOutside`.
    assert script.count('pointOutside(spellAnchor, link.url, "wowhead")') == 1
    # The script makes no link of its own: it never creates an anchor.
    assert 'make("a"' not in script and 'createElement("a")' not in script


# ─── the panel ───────────────────────────────────────────────────────────────


def test_show_the_spells_draws_the_real_spellbook(
    server: Any, install: Path, tmp_path: Path
) -> None:
    printed = _stdout(server, SPELLS, _params())
    report = cli.CharSpellsReport.model_validate_json(printed)
    assert len(report.spells) == 64
    steps = [{"char_tab": True}, {"pick": 0}, {"spell_show": True}]
    out = _drive(tmp_path / "node", _scenario(server, steps, printed))
    view = out["steps"][-1]
    # Before a pick, Show the spells is off: the shell's button is disabled
    # (test_the_spell_links_are_static_markup_with_no_href), and nothing
    # runs `char spells` until it is pressed.
    assert not [r for step in out["steps"][:-1] for r in _requests(step) if r["command"] == SPELLS]
    # One run, the pick's parameters only.
    assert _requests(view) == [{"command": SPELLS, "params": _params()}]
    assert view["panelHidden"] is False and view["statusError"] is False
    assert view["status"] == (
        "64 items in the spellbook; 19 active spells have no key; 3 more may be cast by a "
        "macro only."
    )
    assert view["tabs"] == ["Tab 1", "Tab 2", "Tab 3", "Tab 4"]
    rows = view["rows"]
    assert len(rows) == 64 and all(r["pics"] == 1 for r in rows)
    by = {(r["name"], r["rank"]): r for r in rows}
    bolt = by[("Shadow Bolt", "Rank 4")]
    assert bolt["tag"] == "a" and bolt["href"] == "https://www.wowhead.com/forever/spell=1088"
    assert bolt["keys"] == "Keys: 5"
    assert bolt["title"] == "Wowhead: this spell's page, in a new tab"
    assert by[("Bane of Agony", "Rank 3")]["keys"] == "Keys: 2 (a macro)"
    assert by[("Shadow Bolt", "Rank 1")]["keys"] == "No key; another rank has one"
    assert by[("Banish", "Rank 1")]["keys"] == "On action slot 68, no key"
    dodge = by[("Dodge", "Passive")]
    assert dodge["keys"] == "Passive" and dodge["quiet"] is True
    # The flyout has no spell page: plain text, and its title says why.
    flyout = by[("Summon Demon", None)]
    assert flyout["tag"] == "span" and flyout["href"] is None
    assert flyout["title"] == (
        "No Wowhead link: a flyout holds several spells, so it has no one spell page"
    )
    assert flyout["keys"] == "A flyout"
    # Links are handed out in row order: the first 63 static links.
    linked = [r["id"] for r in rows if r["tag"] == "a"]
    assert linked == [f"char-spells-wowhead-{n}" for n in range(63)]
    # No icon tables are cached: every box is empty, and a note says why.
    assert all(r["icon"] is None for r in rows)
    # The report's notes, then why there are no icons.
    assert view["notes"] == [*report.notes, report.icons_absent]
    # A spell a keyed macro's body names, with no key of its own.
    assert by[("Corruption", "Rank 3")]["keys"] == (
        "No key of its own; may be cast by a macro on 2 (1Button)"
    )


def test_no_key_only_keeps_the_reports_no_key_spells(
    server: Any, install: Path, tmp_path: Path
) -> None:
    printed = _stdout(server, SPELLS, _params())
    report = cli.CharSpellsReport.model_validate_json(printed)
    names = [s.name for s in report.spells if s.slot in report.no_key]
    steps = [
        {"char_tab": True},
        {"pick": 0},
        {"spell_show": True},
        {"spell_nokey": True},
        {"spell_nokey": False},
    ]
    out = _drive(tmp_path / "node", _scenario(server, steps, printed))
    only, back = out["steps"][-2], out["steps"][-1]
    assert [r["name"] for r in only["rows"]] == names
    assert len(back["rows"]) == 64


def test_icons_are_the_reports_addresses(server: Any, install: Path, tmp_path: Path) -> None:
    report = json.loads(_stdout(server, SPELLS, _params()))
    icon = "https://wow.zamimg.com/images/wow/icons/medium/spell_shadow_shadowbolt.jpg"
    for s in report["spells"]:
        if s["spell_id"] == 1088:
            s["icon"] = icon
    report["icons_absent"] = None
    steps = [{"char_tab": True}, {"pick": 0}, {"spell_show": True}]
    view = _shown(server, steps, tmp_path, report)["steps"][-1]
    drawn = {r["name"] + " " + str(r["rank"]): r["icon"] for r in view["rows"] if r["icon"]}
    assert drawn == {"Shadow Bolt Rank 4": icon}
    assert view["notes"] == report["notes"]


def test_a_failed_run_shows_the_cli_s_words(server: Any, install: Path, tmp_path: Path) -> None:
    steps = [{"char_tab": True}, {"pick": 0}, {"spell_show": True}]
    out = _drive(tmp_path / "node", _scenario(server, steps, None))  # no reply held
    view = out["steps"][-1]
    assert view["statusError"] is True
    assert "harness: no reply for char spells" in view["status"]
    assert view["rows"] == [] and view["showDisabled"] is False


def test_an_absent_spellbook_says_why_constructed(
    server: Any, install: Path, tmp_path: Path
) -> None:
    report = json.loads(_stdout(server, SPELLS, _params()))
    report.update(spells=[], skill_lines=[], no_key=[], absent="constructed: in combat")
    steps = [{"char_tab": True}, {"pick": 0}, {"spell_show": True}]
    view = _shown(server, steps, tmp_path, report)["steps"][-1]
    assert view["status"] == "No spellbook: constructed: in combat."
    assert view["rows"] == [] and view["statusError"] is False


# ─── hostile input ───────────────────────────────────────────────────────────

_HOSTILE_URLS = [
    "https://www.wowhead.com.evil.example/forever/spell=1088",
    "https://u:p@www.wowhead.com/forever/spell=1088",
    "javascript:alert(document.domain)",
    "http://www.wowhead.com/forever/spell=1088",
    "https://www.wowhead.com:443/forever/spell=1088",
    "//www.wowhead.com/forever/spell=1088",
    "",
]


@pytest.mark.parametrize("url", _HOSTILE_URLS, ids=lambda u: f"constructed: {u!r}")
def test_a_hostile_address_draws_no_link_constructed(
    server: Any, install: Path, tmp_path: Path, url: str
) -> None:
    report = json.loads(_stdout(server, SPELLS, _params()))
    # The first spell with a link (Attack), so a link used up by the
    # refusal would move every later row to the next static link.
    for s in report["spells"]:
        if s["spell_id"] == 6603:
            s["link"]["url"] = url
            s["icon"] = "https://www.example.test/x.jpg"
    steps = [{"char_tab": True}, {"pick": 0}, {"spell_show": True}]
    view = _shown(server, steps, tmp_path, report)["steps"][-1]
    attack = next(r for r in view["rows"] if r["name"] == "Attack")
    assert attack["tag"] == "span" and attack["href"] is None
    # A picture from another host is not drawn; its box stays.
    assert attack["icon"] is None and attack["pics"] == 1
    # The refused address does not use up a static link: the next row takes
    # the first, and the links drawn are the first 62, in row order.
    drawn = [r["id"] for r in view["rows"] if r["tag"] == "a"]
    assert drawn == [f"char-spells-wowhead-{n}" for n in range(62)]


def test_hostile_spell_text_draws_as_inert_text_constructed(
    server: Any, install: Path, tmp_path: Path
) -> None:
    report = json.loads(_stdout(server, SPELLS, _params()))
    hostile = "</script>" + IMG + RLO + "x" + LSEP + "y"
    escaped = "</script>" + IMG + "⟨U+202E⟩x⟨U+2028⟩y"
    first = report["spells"][0]
    first["name"] = hostile
    first["subtext"] = hostile
    report["notes"] = []
    report["incomplete"] = hostile
    steps = [{"char_tab": True}, {"pick": 0}, {"spell_show": True}]
    out = _shown(server, steps, tmp_path, report)
    view = out["steps"][-1]
    row = view["rows"][0]
    assert row["name"] == escaped and row["rank"] == escaped
    assert view["notes"][0] == escaped
    drawn = json.dumps(out["steps"], ensure_ascii=False)
    assert RLO not in drawn and LSEP not in drawn


def test_marks_and_unfollowed_pages_are_the_reports_constructed(
    server: Any, install: Path, tmp_path: Path
) -> None:
    """CONSTRUCTED: the real report with tab 2 marked hidden, tab 3 a guild
    tab, Banish off-spec, Drain Mana only on an unfollowed page, and a key
    bound straight to Searing Pain; and an addon's-button caveat leading the
    notes."""
    report = json.loads(_stdout(server, SPELLS, _params()))
    report["skill_lines"][1]["hidden"] = True
    report["skill_lines"][2]["guild"] = True
    caveat = "1 key presses an addon's button (constructed)."
    report["notes"].insert(0, caveat)
    for s in report["spells"]:
        if s["name"] == "Banish":
            s["off_spec"] = True
        if s["name"] == "Drain Mana":
            s["on_unfollowed_page"] = True
            s["action_slots"] = [13]
        if s["name"] == "Searing Pain" and s["subtext"] == "Rank 1":
            s["keys"] = [{"key": "F", "slot": None, "through_macro": False, "direct": True}]
    steps = [{"char_tab": True}, {"pick": 0}, {"spell_show": True}]
    view = _shown(server, steps, tmp_path, report)["steps"][-1]
    assert view["tabs"] == ["Tab 1", "Tab 2 (hidden)", "Tab 3 (guild)", "Tab 4"]
    by = {(r["name"], r["rank"]): r for r in view["rows"]}
    assert by[("Banish", "Rank 1")]["keys"] == "On action slot 68, no key; off-spec"
    assert by[("Drain Mana", "Rank 1")]["keys"] == (
        "On action slot 13, on a page shown by paging, a stance or a form; keys not followed"
    )
    assert by[("Searing Pain", "Rank 1")]["keys"] == "Keys: F (bound straight to it)"
    assert view["notes"][0] == caveat
