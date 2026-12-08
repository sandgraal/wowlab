"""The Character page's codex (M25-39): a printable book of one character.

Driven under Node on the harness of `test_ui_character.py` (the stand-in
DOM of `test_ui_explorer.py`: HTML sinks throw; navigation, attributes
outside the closed set and forbidden elements are trapped), fed what the
real CLI printed through the real server over the captured install
(`fixtures/macos/`, copied into `tmp_path` with its flavor folder named as
its provenance row says): `char list`, `char gear`, `char macros`, `char
history`, `talents char` and `char pvp` of the picked character. The real
`char pvp` finds no crew database there; the codex's richer cases replace
the history and the PvP record with constructed reports (`constructed` in
the test ids, L8), built with the CLI's own models. Nothing reads or writes
a real install.

The print layout is graded twice: on the style sheet's text (the print
rules show the book alone, name no page size and give nothing a width wider
than a narrow page), and, where Node can load Playwright and launch
Chromium, in a browser on the real server, printed at A4 and at Letter: the
book alone is shown, nothing is wider than the printable width of either
page, and both print to PDF.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import test_ui_character as gear_tab
import test_ui_character_history as history_tab
import test_ui_explorer as first_stage
from _browser import no_browser
from test_ui_character import NEWER, _gear_params
from test_ui_explorer import _node, _stdout

from wowlab_core import cli

home = first_stage.home
install = first_stage.install
server = first_stage.server
timed = gear_tab.timed

_TEMPLATES = gear_tab._TEMPLATES
PVP = ["char", "pvp"]
TALENTS = ["talents", "char"]
HISTORY = ["char", "history"]
DAY = 86_400 * 10**9
T1 = gear_tab.NEWER_NS


# ─── the harness: the gear tab's, with the codex's steps ─────────────────────

_VIEW = r"""
ctx.URL = URL;
let printed = 0;
win.print = () => { printed += 1; };
function codexView() {
  const own = (id) => (ids[id] ? ids[id].textContent : null);
  const all = (id) => (ids[id] ? ids[id].all() : []);
  const cls = (id, c) => all(id).filter((e) => has(e, c));
  return {
    hidden: ids["codex-view"].hidden,
    buttonHidden: ids["char-codex-button"].hidden,
    printDisabled: ids["codex-print"].disabled,
    printed: printed,
    status: own("codex-status"),
    title: own("codex-title"),
    line: own("codex-line"),
    banner: ids["codex-banner"].className,
    mark: { text: own("codex-mark"), imgs: all("codex-mark").filter((e) => e.tagName === "img").map((e) => e.src) },
    columns: cls("codex-gear", "codex-col").map((ul) => ul.children.length),
    slots: cls("codex-gear", "codex-slot").map((li) => ({
      empty: has(li, "codex-slot-empty"),
      slot: (li.all().find((e) => has(e, "codex-slot-name")) || { textContent: null }).textContent,
      name: (li.all().find((e) => has(e, "item-name")) || { textContent: null }).textContent,
      nameClass: (li.all().find((e) => has(e, "item-name")) || { className: null }).className,
      facts: (li.all().find((e) => has(e, "codex-slot-facts")) || { textContent: null }).textContent })),
    gearText: own("codex-gear"),
    profs: cls("codex-profs", "prof-chip").map((e) => e.textContent),
    profsText: own("codex-profs"),
    talents: cls("codex-talents", "codex-talents").flatMap((ul) => ul.children.map((li) => li.textContent)),
    talentsText: own("codex-talents"),
    journal: cls("codex-journal", "codex-entry").map((li) => ({ cls: li.className, text: li.textContent })),
    journalText: own("codex-journal"),
    pvp: all("codex-pvp").filter((e) => e.tagName === "dt").map((dt) => {
      const dd = dt.parentElement.children[dt.parentElement.children.indexOf(dt) + 1];
      return [dt.textContent, dd ? dd.textContent : null];
    }),
    pvpText: own("codex-pvp"),
    foot: own("codex-foot"),
    focused: documentStub.activeElement ? documentStub.activeElement.id || documentStub.activeElement.className : null,
  };
}
"""

_STEPS = r"""
      } else if (step.codex !== undefined) {
        const before = requests.length;
        ids["char-codex-button"].fire("click"); await tick();
        out.steps.push(Object.assign(codexView(), { newRequests: requests.slice(before) }));
      } else if (step.codex_close !== undefined) {
        ids["codex-close"].fire("click"); await tick();
        out.steps.push(codexView());
      } else if (step.codex_print !== undefined) {
        ids["codex-print"].fire("click"); await tick();
        out.steps.push(codexView());
"""


def _harness() -> str:
    text = gear_tab._harness()
    assert text.count(gear_tab._STEP_ANCHOR) == 1 and text.count(gear_tab._VIEW_ANCHOR) == 1
    text = text.replace(gear_tab._VIEW_ANCHOR, _VIEW + gear_tab._VIEW_ANCHOR, 1)
    return text.replace(gear_tab._STEP_ANCHOR, _STEPS.lstrip("\n") + gear_tab._STEP_ANCHOR, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=True)
    harness = folder / "m25-39-harness.js"
    harness.write_text(_harness(), encoding="utf-8")
    data = folder / "m25-39-scenario.json"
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


def _set(scenario: dict[str, Any], command: list[str], report: dict[str, Any] | str) -> None:
    text = report if isinstance(report, str) else json.dumps(report)
    for run in scenario["runs"]:
        if run["command"] == command and run["params"] == _gear_params(NEWER):
            run["stdout"] = text
            return
    scenario["runs"].append({"command": command, "params": _gear_params(NEWER), "stdout": text})


def _scenario(server: Any, steps: list[dict[str, Any]]) -> dict[str, Any]:
    """The Character tab opened (it picks the latest character, NEWER),
    then `steps`; the runs the real CLI printed for NEWER, `talents char`
    and `char pvp` included."""
    scenario = gear_tab._scenario(server, [{"char_tab": True}, *steps], [NEWER])
    params = _gear_params(NEWER)
    for command in (TALENTS, PVP):
        scenario["runs"].append(
            {"command": command, "params": params, "stdout": _stdout(server, command, params)}
        )
    return scenario


def _report(scenario: dict[str, Any], command: list[str]) -> dict[str, Any]:
    for run in scenario["runs"]:
        if run["command"] == command and run["params"] == _gear_params(NEWER):
            report: dict[str, Any] = json.loads(run["stdout"])
            return report
    raise AssertionError(command)


def _pvp(**update: Any) -> dict[str, Any]:
    """A `char pvp` report (constructed), as the CLI's own model writes it."""
    base: dict[str, Any] = {
        "flavor_folder": first_stage.FLAVOR,
        "account": gear_tab.ACCOUNT,
        "character": NEWER,
        "chosen_by": "--character",
        "file": "WTF/x",
        "database": "read",
        "database_words": None,
        "matches": [
            {"kind": "bg", "played": 3, "won": 1, "lost": 1, "no_winner": 1},
            {"kind": "shuffle", "played": 2, "won": 0, "lost": 0, "no_winner": 2},
        ],
        "character_absent": None,
        "world_encounters": 2,
        "world_kills": 1,
        "world_deaths": 1,
        "battleground_kills": 4,
        "battleground_deaths": 0,
        "fights": [
            {
                "at": T1 // 10**9 + 2 * 86_400,
                "end": T1 // 10**9 + 2 * 86_400 + 30,
                "zone": "Invented Test Woods",
                "died": True,
                "foes": ["Inventedc-Otherfakerealm"],
                "your_kills": [],
                "killed_you": ["Inventedc-Otherfakerealm"],
                "words": "In Invented Test Woods: Inventedc-Otherfakerealm killed you",
            },
            {
                "at": T1 // 10**9 + 86_400 // 2,
                "end": T1 // 10**9 + 86_400 // 2 + 30,
                "zone": "Invented Test Woods",
                "died": False,
                "foes": ["Inventedd-Otherfakerealm"],
                "your_kills": ["Inventedd-Otherfakerealm"],
                "killed_you": [],
                "words": "In Invented Test Woods: you killed Inventedd-Otherfakerealm",
            },
        ],
        "fights_total": 2,
        "words": "PvP record",
        "lines": [],
        "notes": [],
    }
    base.update(update)
    # `first_kill` as the CLI reads it over every notable fight: with every
    # fight listed, the earliest listed kill; with some cut by the cap, it is
    # not in the listed ones, so a caller that does not give it gets none.
    if "first_kill" not in update:
        kills = [f for f in base["fights"] if f["your_kills"]]
        listed_all = base["fights_total"] <= len(base["fights"])
        first = min(kills, key=lambda f: f["at"]) if kills and listed_all else None
        base["first_kill"] = (
            {"at": first["at"], "zone": first["zone"], "foe": first["your_kills"][0]}
            if first
            else None
        )
    return cli.CharPvpReport.model_validate(base).model_dump(mode="json")


def _history(scenario: dict[str, Any]) -> dict[str, Any]:
    """The real history of NEWER with two later saves (constructed): the
    next day the level rises and a profession is learned; the day after,
    nothing changes."""
    report = _report(scenario, HISTORY)
    first = report["rows"][0]
    second = dict(first, saved_at_ns=T1 + DAY, level=(first["level"] or 1) + 5)
    second["changed_from_ns"] = T1
    second["profession_changes"] = [
        {
            "skill_line": 164,
            "name": "Invented Smithing",
            "before": None,
            "after": 12,
            "max_before": None,
            "max_after": 75,
            "listed_before": False,
            "listed_after": True,
        }
    ]
    third = dict(
        second, saved_at_ns=T1 + 2 * DAY + DAY, profession_changes=[], changed_from_ns=T1 + DAY
    )
    report = dict(report, rows=[dict(first, saved_at_ns=T1), second, third], texts=[])
    return report


def _requests(view: dict[str, Any]) -> list[list[str]]:
    return [r["body"]["command"] for r in view["newRequests"] if r["body"]]


# ─── the book ────────────────────────────────────────────────────────────────


def test_the_codex_lays_out_the_pick_from_the_reports_it_holds(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"codex": True}])
    gear = _report(scenario, ["char", "gear"])
    out = _drive(tmp_path / "node", scenario)
    page, view = out["steps"][0], out["steps"][1]
    assert page["hidden"] is False
    # Closed until opened; the button is shown once a character is picked.
    assert view["buttonHidden"] is False and view["hidden"] is False
    # The history the Timeline read is reused: the codex runs only what the
    # page does not hold, each with the pick's parameters, never `fetch`.
    assert _requests(view) == [TALENTS, PVP]
    for r in view["newRequests"]:
        assert r["body"]["params"] == _gear_params(NEWER)
    # The banner: the name and the line the character page shows.
    assert view["title"] == page["hero"]["name"]
    assert view["line"] == page["hero"]["who"]
    assert view["mark"]["imgs"] == [] and view["mark"]["text"] == page["hero"]["tile"]
    # The paperdoll: every slot of the report once, in the sheet's columns.
    assert len(view["slots"]) == len(gear["slots"]) + len(gear["empty_slots"])
    assert view["columns"][:2] == [8, 8]
    named = sorted(s["name"] for s in view["slots"] if not s["empty"])
    assert named == sorted(s["name"] for s in gear["slots"])
    for s in gear["slots"]:
        drawn = next(v for v in view["slots"] if v["name"] == s["name"])
        assert drawn["facts"] == f"{s['quality']} · item level {s['item_level']}"
        assert drawn["nameClass"].startswith("item-name")
    # The professions: the character page's chips.
    assert view["profs"] == [p["text"] for p in page["profs"]]
    # The journal: the one save there is, as the first.
    assert [e["cls"] for e in view["journal"]] == ["codex-entry codex-first"]
    assert "The first save wowlab holds" in view["journal"][0]["text"]
    # The real PvP record: no crew database in the sandbox, said in its words.
    pvp = _report(scenario, PVP)
    assert pvp["database"] == "none"
    assert view["pvpText"] == f"No PvP record: {pvp['database_words']}."
    assert view["printDisabled"] is False and view["status"].startswith("The codex is ready.")
    assert view["foot"].startswith("Made by wowlab on ")
    assert view["focused"] == "codex-close"


def test_the_journal_holds_the_milestones_and_the_fights_constructed(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"codex": True}])
    history_tab._set_history(scenario, _history(scenario))
    _set(scenario, PVP, _pvp())
    out = _drive(tmp_path / "node", scenario)
    view = out["steps"][1]
    texts = [e["text"] for e in view["journal"]]
    kinds = [e["cls"].split()[-1] for e in view["journal"]]
    # Oldest first: the first save, the fight half a day later (the first
    # killing blow on record), the next day's level and profession, the
    # death the day after; the save that changed nothing is left out.
    assert kinds == ["codex-first", "codex-fight", "codex-level", "codex-fight"], texts
    assert texts[1].endswith(
        "First killing blow on record. In Invented Test Woods: you killed Inventedd-Otherfakerealm"
    )
    assert "Reached level " in texts[2] and "Invented Smithing learned, at 12" in texts[2]
    assert texts[3].endswith("In Invented Test Woods: Inventedc-Otherfakerealm killed you")
    assert "First killing blow" not in texts[3]
    # The record: the account's matches by kind, then this character's own.
    assert view["pvp"] == [
        ["Battlegrounds", "3 played · 1 won · 1 lost · 1 with no winner recorded"],
        ["Solo shuffles", "2 played"],
        ["In the open world", "2 encounters · 1 killing blow · 1 death"],
        ["In battlegrounds, from combat logs", "4 killing blows · 0 deaths"],
    ]
    assert "the crew book does not say which character played" in view["pvpText"]


def test_a_first_kill_cut_from_the_list_is_a_line_of_its_own_constructed(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"codex": True}])
    older = T1 // 10**9 - 30 * 86_400
    first = {"at": older, "zone": "Invented Older Woods", "foe": "Inventeda-Fakerealm"}
    _set(scenario, PVP, _pvp(fights_total=30, first_kill=first))
    view = _drive(tmp_path / "node", scenario)["steps"][1]
    texts = [e["text"] for e in view["journal"]]
    marked = [t for t in texts if "First killing blow on record" in t]
    # One line, the report's first kill, before everything else; no listed
    # fight is marked as the first.
    assert len(marked) == 1, texts
    assert marked[0].endswith(
        "First killing blow on record: in Invented Older Woods, you killed Inventeda-Fakerealm"
    )
    assert texts[0] == marked[0]


def test_the_codex_button_waits_for_the_picks_runs() -> None:
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    start = script.index("  async function pickCharacter(entry) {")
    body = script[start : script.index("\n  }\n", start)]
    shown = body.index('byId("char-codex-button").hidden = false;')
    # Shown only after every run of the pick, never before its gear is read.
    assert body.index("character.done = seq;") < shown
    assert body.index("for (const load of steps)") < shown
    assert body.count('byId("char-codex-button")') == 1


def test_a_record_without_a_game_id_says_so_constructed(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"codex": True}])
    absent = "this record does not hold the character's game id"
    _set(
        scenario,
        PVP,
        _pvp(
            character_absent=absent,
            world_encounters=None,
            world_kills=None,
            world_deaths=None,
            battleground_kills=None,
            battleground_deaths=None,
            fights=[],
            fights_total=0,
            matches=[],
        ),
    )
    view = _drive(tmp_path / "node", scenario)["steps"][1]
    assert view["pvp"] == [["Battlegrounds and arenas", "none kept"]]
    assert f"This character's own fights: not known: {absent}." in view["pvpText"]
    assert not any("fight" in e["cls"] for e in view["journal"])


def test_a_refused_or_failed_pvp_run_shows_the_cli_text_constructed(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    for reply, refused, said in (
        ({"error": "busy"}, True, "The server refused this request: busy"),
        (
            {
                "exit_code": 1,
                "timed_out": False,
                "truncated": False,
                "stdout": "",
                "stderr": "wowlab: m25-39 constructed failure\n",
            },
            False,
            "wowlab: m25-39 constructed failure",
        ),
    ):
        scenario = _scenario(server, [{"codex": True}])
        scenario["held"].append(
            {"command": PVP, "params": _gear_params(NEWER), "reply": reply, "refused": refused}
        )
        view = _drive(tmp_path / f"node-{refused}", scenario)["steps"][1]
        assert view["pvpText"] == said
        # The rest of the book is drawn, and it can still be printed.
        assert view["journal"] and view["slots"] and view["printDisabled"] is False


def test_hostile_report_text_draws_as_text_constructed(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    rlo = chr(0x202E)
    hostile = f'<img src=x onerror="alert(1)">{rlo}Evil\x1b[31m'
    scenario = _scenario(server, [{"codex": True}])
    fight = dict(_pvp()["fights"][1], words=f"In {hostile}: you killed {hostile}-Realm")
    _set(scenario, PVP, _pvp(fights=[fight], database_words=hostile))
    out = _drive(tmp_path / "node", scenario)
    view = out["steps"][1]
    drawn = view["journalText"]
    assert "<img src=x onerror=" in drawn  # as text
    assert rlo not in drawn and "\x1b" not in drawn
    assert "⟨U+202E⟩" in drawn and "⟨U+001B⟩" in drawn
    # A database that cannot be read says why, in its words, as text.
    _set(scenario, PVP, _pvp(database="unreadable", database_words=hostile, fights=[]))
    view = _drive(tmp_path / "node2", scenario)["steps"][1]
    assert view["pvpText"].startswith("No PvP record: <img src=x")
    assert rlo not in view["pvpText"]


def test_close_and_print(server: Any, timed: Path, tmp_path: Path) -> None:
    scenario = _scenario(server, [{"codex": True}, {"codex_print": True}, {"codex_close": True}])
    out = _drive(tmp_path / "node", scenario)
    opened, printed, closed = out["steps"][1:4]
    assert opened["printed"] == 0
    # Print hands the page to the browser's own print, once per click.
    assert printed["printed"] == 1 and printed["hidden"] is False
    # Close hides the book and gives the focus back to its button.
    assert closed["hidden"] is True and closed["focused"] == "char-codex-button"
    assert closed["printDisabled"] is True


def test_the_codex_runs_only_reads() -> None:
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    start = script.index("  // ─── the Codex (M25-39) ───")
    end = script.index("  // ─── ", start + 10)
    part = script[start:end]
    used = {
        tuple(json.loads("[" + inside + "]"))
        for inside in re.findall(r"runJson\(\[([^\]]*)\]", part)
    }
    assert used == {("talents", "char"), ("char", "history"), ("char", "pvp")}
    # Never the download, never a confirm step, never a file.
    assert "fetch: true" not in part and "params.fetch" not in part
    assert not re.search(r"\bconfirm\s*:", part) and "postRun(" not in part
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in part


# ─── the print layout ────────────────────────────────────────────────────────


def _css() -> str:
    return (_TEMPLATES / "page.css").read_text(encoding="utf-8")


def test_the_print_rules_show_the_book_alone_at_any_page_size() -> None:
    css = _css()
    # No page size is named: the browser's (A4, Letter or any other) holds.
    assert "@page" not in css and not re.search(r"(?<![-\w])size\s*:", css)
    # M25-39 merge: another @media print block (the keybinds sheet's, M25-44)
    # now comes first, so the codex's own block is the one holding its rule.
    blocks = [b[: b.index("\n}\n") + 3] for b in css.split("@media print {")[1:]]
    block = next(b for b in blocks if ".codex-bar" in b)
    assert ".codex-bar, #codex-view > .about { display: none; }" in block
    # The book alone, on screen and printed: everything else is hidden
    # while it is open.
    assert (
        "body:has(> main > #codex-view:not([hidden])) > :not(main),\n"
        "main:has(> #codex-view:not([hidden])) > :not(#codex-view) { display: none; }"
    ) in css
    # Ink on paper in print, whatever the screen's theme.
    assert "color: var(--ink); background: var(--paper);" in block
    # Nothing in the codex's rules is wider than a narrow page: no fixed
    # width over 120px (the portrait is 96px) and no min-width but 0.
    rules = re.findall(r"([^{}]*\.codex[^{}]*)\{([^}]*)\}", css)
    assert rules
    for selector, body in rules:
        for prop, value in re.findall(r"(?<![-\w])((?:min-)?width)\s*:\s*([^;]+)", body):
            px = re.fullmatch(r"(\d+)px", value.strip())
            if prop == "min-width":
                assert value.strip() == "0", (selector, value)
            elif px:
                assert int(px.group(1)) <= 120, (selector, value)
            else:
                assert value.strip() in ("100%",), (selector, value)
    # Parts keep together where a page break would cut them.
    assert "break-inside: avoid" in block and "break-after: avoid" in block


_JS = r"""
"use strict";
let playwright;
try {
  playwright = require("playwright");
} catch (error) {
  console.log(JSON.stringify({ skip: "Playwright is not installed for Node: " + error.message }));
  process.exit(0);
}
(async () => {
  let browser;
  try {
    browser = await playwright.chromium.launch();
  } catch (error) {
    console.log(JSON.stringify({ skip: "Chromium does not launch: " + String(error.message).split("\n")[0] }));
    return;
  }
  const res = {};
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    await page.goto(process.argv[2]);
    await page.waitForSelector("#char-cards .char-card", { timeout: 60000 });
    await page.click("#tab-character");
    await page.waitForSelector("#char-gear button.gear-tile", { timeout: 60000 });
    await page.waitForSelector("#char-codex-button:not([hidden])", { timeout: 60000 });
    await page.click("#char-codex-button");
    await page.waitForSelector("#codex-print:not([disabled])", { timeout: 60000 });
    res.screen = await page.evaluate(() => ({
      header: getComputedStyle(document.querySelector("header.banner")).display,
      character: getComputedStyle(document.getElementById("character-view")).display,
      codex: getComputedStyle(document.getElementById("codex-view")).display,
    }));
    await page.emulateMedia({ media: "print" });
    // The printable width of each page at 96 CSS px to the inch, with the
    // browser's default margins (0.4in a side): A4 210 mm, Letter 8.5 in.
    for (const [format, inches] of [["A4", 210 / 25.4], ["Letter", 8.5]]) {
      const width = Math.floor((inches - 0.8) * 96);
      await page.setViewportSize({ width: width, height: 1000 });
      res[format] = await page.evaluate((width) => {
        const root = document.documentElement;
        const book = document.getElementById("codex-book");
        const parts = Array.from(book.querySelectorAll("*"));
        const over = parts.filter((e) => {
          const r = e.getBoundingClientRect();
          return r.width > 0 && r.right > width + 0.5;
        }).map((e) => e.tagName + "." + e.className);
        const shown = Array.from(document.querySelectorAll("body > *, main > *"))
          .filter((e) => getComputedStyle(e).display !== "none")
          .map((e) => e.tagName.toLowerCase() + (e.id ? "#" + e.id : ""));
        return {
          width: width, scrollWidth: root.scrollWidth, over: over, shown: shown,
          bar: getComputedStyle(document.querySelector(".codex-bar")).display,
          ink: getComputedStyle(book).color, paper: getComputedStyle(book).backgroundColor,
          slots: book.querySelectorAll(".codex-slot").length,
        };
      }, width);
      const pdf = await page.pdf({ format: format });
      res[format].pdf = pdf.slice(0, 5).toString("latin1");
      res[format].pages = (pdf.toString("latin1").match(/\/Type\s*\/Page[^s]/g) || []).length;
    }
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify({ error: String(e && e.stack ? e.stack : e) })); });
"""


def test_the_codex_prints_at_a4_and_letter(tmp_path: Path, install: Path, server: Any) -> None:
    node = shutil.which("node")
    if node is None:
        no_browser("node is not on PATH")
    script = tmp_path / "m25-39-print.js"
    script.write_text(_JS, encoding="utf-8")
    done = subprocess.run(
        [node, str(script), server.url],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    out: dict[str, Any] = json.loads(done.stdout.strip().splitlines()[-1])
    if "skip" in out:
        no_browser(out["skip"])
    assert "error" not in out, out["error"]
    # On screen the book is its own page: the header and the character page
    # are not shown beside it.
    assert out["screen"] == {"header": "none", "character": "none", "codex": "flex"}
    for format in ("A4", "Letter"):
        got = out[format]
        # Printed, the book alone: no header, no other view, no tool bar.
        assert got["shown"] == ["main", "section#codex-view"], (format, got["shown"])
        assert got["bar"] == "none"
        # Nothing is wider than the page's printable width.
        assert got["over"] == [] and got["scrollWidth"] <= got["width"], (format, got)
        assert got["slots"] > 0
        # Ink on paper.
        assert got["ink"] == "rgb(26, 26, 26)" and got["paper"] == "rgb(253, 253, 251)"
        assert got["pdf"] == "%PDF-" and got["pages"] >= 1, (format, got)
