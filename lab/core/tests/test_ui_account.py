"""The Account tab of `wowlab ui`: the account hub, the home tab (M17-01,
docs/LAB_PLAN.md §19 CW-1, §14.4).

The page is driven under Node with the stand-in DOM of `test_ui_explorer.py`
and the Character tab's steps of `test_ui_character.py`, fed what the real
CLI printed through the real server. The install is the two captures of
`test_cli_char_summary.py` side by side (`fixtures/macos/` as
`_classic_beta_`, schema-1 records and a folder with no record;
`fixtures/macos-70888/` as `_forever_`, the launch client's schema-4
record), under a stand-in home folder: that combination is `constructed`
(L8), as is every test labelled so (a hostile folder name, an exit 1).
Nothing reads or writes a real install.

The harness gains steps for this tab (look at it, open a card, copy a
source's path) and a view of it: the cards, the status line and "Where
this comes from" (M25-01: the cards are the roster; the table and its
filters are gone). What the page may hold is checked by reading the
templates.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import pytest
import test_cli_char_summary as hub_cli
import test_ui_character as char_tab
import test_ui_explorer as first_stage
from test_ui_explorer import IMG, RLO, _page, _page_ids, _send, _stdout

home = first_stage.home
server = first_stage.server

BETA = hub_cli.BETA
FOREVER = hub_cli.FOREVER
FIRST = hub_cli.FIRST
SECOND = hub_cli.SECOND
BARE = hub_cli.BARE
WARLOCK = hub_cli.WARLOCK
ACCOUNT = hub_cli.ACCOUNT
LAUNCH_ACCOUNT = hub_cli.LAUNCH_ACCOUNT
SUMMARY = {"summary": True}
BRIEF = {"brief": True}
PICK_READS = char_tab.PICK_READS
# Fixed file times: the warlock saved last, then FIRST, then SECOND.
TIMES = {WARLOCK: 1_770_000_000_000_000_000, FIRST: 1_760_000_000_000_000_000}
TIMES[SECOND] = 1_750_000_000_000_000_000

_VIEW = r"""
function hubView() {
  const status = ids["cards-status"];
  const active = documentStub.activeElement;
  return {
    hidden: ids["account-view"].hidden,
    tabSelected: ids["tab-account"].getAttribute("aria-selected"),
    status: status.textContent,
    statusRole: status.getAttribute("role"),
    read: ids["roster-read"].textContent,
    cards: ids["char-cards"].children.filter((c) => has(c, "char-card")).map((c) => ({
      name: (c.all().find((e) => has(e, "card-name")) || { textContent: null }).textContent,
      note: (c.all().find((e) => has(e, "card-note")) || { textContent: null }).textContent })),
    sources: ids["roster-sources"].children.map((li) => ({
      text: li.textContent,
      code: li.all().filter((e) => e.tagName === "code").map((e) => e.textContent),
      copies: li.all().filter((e) => e.tagName === "button" && has(e, "copy")).length })),
    active: active ? (active.id || active.className) : null,
    activeText: active ? active.textContent : null,
  };
}
"""

_STEPS = r"""
      } else if (step.hub !== undefined) {
        out.steps.push({ hub: hubView() });
      } else if (step.hub_open !== undefined) {
        const before = requests.length;
        const card = ids["char-cards"].children[step.hub_open];
        const target = card && card.all().find((e) => e.tagName === "button" && has(e, "card-open"));
        if (!target) { out.steps.push({ missing: "open " + step.hub_open }); continue; }
        target.fire("click"); await tick();
        out.steps.push({ hub: hubView(), char: charView(), picker: ids["char-picker"].value,
          runFlavor: ids["run-flavor"].value, newRequests: requests.slice(before) });
      } else if (step.hub_copy !== undefined) {
        const before = requests.length;
        const buttons = ids["roster-sources"].all().filter((e) => e.tagName === "button" && has(e, "copy"));
        buttons[step.hub_copy].fire("click"); await tick();
        out.steps.push({ clipboard: clipboard.slice(), newRequests: requests.slice(before) });
"""

_ANCHOR = "      } else if (step.preview !== undefined) {\n"
_VIEW_ANCHOR = "vm.createContext(ctx);\n"
_CHAR_HARNESS = char_tab._harness


def _harness() -> str:
    text = _CHAR_HARNESS()
    assert text.count(_ANCHOR) == 1 and text.count(_VIEW_ANCHOR) == 1
    text = text.replace(_VIEW_ANCHOR, _VIEW + _VIEW_ANCHOR, 1)
    text = text.replace(_ANCHOR, _STEPS.lstrip("\n") + _ANCHOR, 1)
    return text.replace(
        "out.first = snap();", "out.first = Object.assign(snap(), { hub: hubView() });", 1
    )


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = char_tab._harness
    char_tab._harness = _harness
    try:
        return char_tab._drive(folder, scenario)
    finally:
        char_tab._harness = original


@pytest.fixture(autouse=True)
def no_env_flavor(monkeypatch: pytest.MonkeyPatch) -> None:
    from wowlab_core import install as discovery

    monkeypatch.delenv(discovery.ENV_FLAVOR, raising=False)


def _lab(root: Path, flavor: str, account: str, character: str) -> Path:
    return root / flavor / "WTF" / "Account" / account / character / "SavedVariables" / "WowLab.lua"


@pytest.fixture
def both(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    from wowlab_core import install as discovery

    root = hub_cli.two_flavors(home / "Games" / "World of Warcraft")
    for character, account, flavor in (
        (WARLOCK, LAUNCH_ACCOUNT, FOREVER),
        (FIRST, ACCOUNT, BETA),
        (SECOND, ACCOUNT, BETA),
    ):
        ns = TIMES[character]
        os.utime(_lab(root, flavor, account, character), ns=(ns, ns))
    monkeypatch.setenv(discovery.ENV_ROOT, str(root))
    return root


def _run_of(server: Any, command: list[str], params: dict[str, Any]) -> dict[str, Any]:
    reply = first_stage._run(server, command, params).json()
    return {
        "command": command,
        "params": params,
        "stdout": reply["stdout"],
        "exit_code": reply["exit_code"],
        "stderr": reply["stderr"],
    }


def _scenario(
    server: Any,
    steps: list[dict[str, Any]],
    picks: tuple[tuple[str, str, str], ...] = (),
    *,
    tree: bool = False,
) -> dict[str, Any]:
    """The command list, the whole install's tree, `char list --summary`,
    `char list --brief` with no flavor and with each, and the three reads of
    each (character, account, flavor) in `picks`, as the real CLI printed
    them through the real server. Without `tree` the explorer's tree is not
    held (its run says so, and the header's flavor picker stays hidden): the
    hub does not need it, and reading it is the slow part."""
    runs = [_run_of(server, ["char", "list"], SUMMARY)]
    for flavor in (None, BETA, FOREVER):
        params = dict(BRIEF) if flavor is None else dict(BRIEF, flavor=flavor)
        runs.append(_run_of(server, ["char", "list"], params))
    for character, account, flavor in picks:
        params = {"character": character, "account": account, "flavor": flavor}
        for command in PICK_READS:
            runs.append(_run_of(server, list(command), params))
    return {
        "ids": _page_ids(),
        "sep": os.sep,
        "commands": _send(server, "GET", "/api/commands").json(),
        "first_flavor": BETA,
        "trees": {},
        "install_tree": (
            _stdout(server, ["tree"], {"whole_install": True, "explain": True}) if tree else None
        ),
        "explains": {},
        "runs": runs,
        "held": [],
        "steps": steps,
    }


def _summary_run(scenario: dict[str, Any]) -> dict[str, Any]:
    run: dict[str, Any] = scenario["runs"][0]
    assert run["params"] == SUMMARY
    return run


def _bodies(requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r["body"] for r in requests if r["body"] is not None]


# ─── the page ────────────────────────────────────────────────────────────────


def test_account_is_the_first_tab_and_opens_by_default(server: Any) -> None:
    body = _page(server).body.decode("utf-8")
    tabs = re.findall(r'<button id="tab-([a-z]+)" class="tab"[^>]*role="tab"', body)
    # Explorer moves after Character.
    # M22-20: Practice after Look up.
    assert tabs == [
        "account",
        "character",
        "crew",
        "lookup",
        "practice",
        "economy",  # M25-35
        "explorer",
        "gaps",
        "commands",
        "looks",
    ]
    assert re.search(r'<button id="tab-account"[^>]*aria-selected="true"', body)
    selected = re.findall(r'<button id="tab-([a-z]+)"[^>]*aria-selected="true"', body)
    assert selected == ["account"]
    assert re.search(r'<section id="account-view"[^>]*role="tabpanel"', body)
    assert not re.search(r'<section id="account-view"[^>]*\bhidden\b', body)
    for view in ("explorer", "gaps", "commands", "character", "looks", "practice"):
        assert re.search(rf'<section id="{view}-view"[^>]*\bhidden\b', body), view
    view = body[
        body.index('<section id="account-view"') : body.index('<section id="character-view"')
    ]
    # M18-03: the view sits under the Characters section with a visible
    # title (it was the Account tab, titled for screen readers only).
    assert '<h2 class="page-title">Your characters</h2>' in view
    assert '<p id="cards-status" class="cards-status" role="status"></p>' in view


def test_the_roster_has_no_table_and_no_filter() -> None:
    """M25-01: the cards are the roster. The table under them, its
    filters, its status line and its heading are gone from the page, and the
    script draws no such table."""
    html = (first_stage._TEMPLATES / "page.html").read_text(encoding="utf-8")
    script = (first_stage._TEMPLATES / "page.js").read_text(encoding="utf-8")
    css = (first_stage._TEMPLATES / "page.css").read_text(encoding="utf-8")
    # (The crew book's tables keep the `hub-table` box class they share.)
    for gone in ('id="hub-table"', "hub-flavor", "hub-class", "hub-status", "as a table"):
        assert gone not in html, gone
    for gone in ('"hub-table"', "hub-flavor", "hub-class", "hub-status", "drawHub", "HUB_COLUMNS"):
        assert gone not in script, gone
    for gone in ("hubSorted", "fillHubFilters", "hub-sort"):
        assert gone not in script, gone
    assert "#hub-status" not in css and ".hub-sort" not in css and ".table-title" not in css
    view = html[
        html.index('<section id="account-view"') : html.index('<section id="character-view"')
    ]
    # M25-02: the install dialog's one select asks which game, not a filter.
    dialog = view[view.index('<section id="addon-dialog"') : view.index("</section>") + 11]
    assert dialog.count("<select") == 1 and 'id="addon-dialog-flavor"' in dialog
    rest = view.replace(dialog, "")
    assert "<table" not in rest and "<select" not in rest and "hub-table" not in rest
    # "About this data" became one short list of sources, with no prose.
    assert view.endswith(
        '<details class="about"><summary>Where this comes from</summary>\n'
        '<p class="intro">As the game last saved it, at logout or /reload; not a session in '
        "progress.</p>\n"
        '<p id="roster-read" class="roster-read"></p>\n'
        '<ul id="roster-sources" class="roster-sources"></ul>\n</details>\n</section>\n'
    )


def test_the_hub_reads_every_flavor_at_the_start_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    out = _drive(tmp_path / "node", _scenario(server, [{"hub": True}]))
    runs = _bodies(out["requests"])
    # The home tab's one run comes first, with no flavor, before the tree.
    assert runs[0] == {"command": ["char", "list"], "params": SUMMARY}
    # M17-05: the patch-day card's reads start from the hub's report and run
    # beside the tree, which waits for none of them.
    card = (["addons", "check"], ["sv", "list"])
    others = [r for r in runs[1:] if r["command"] not in card]
    assert others[0] == {"command": ["tree"], "params": {"whole_install": True, "explain": True}}
    assert sum(1 for r in runs if r["params"] == SUMMARY) == 1
    # M25-01: nothing the table ran is run, and nothing runs in its place:
    # the summary once, the cards' reads, and the tree.
    assert {tuple(r["command"]) for r in runs} <= {
        ("char", "list"),
        ("addons", "check"),
        ("sv", "list"),
        ("char", "history"),
        ("art", "show"),
        ("tree",),
        ("state", "plan"),  # M25-37: the desired-state card, after the gains
    }
    view = out["first"]["hub"]
    # page.html selects the tab and shows its view; the script keeps it so.
    assert view["hidden"] is False and out["first"]["explorerHidden"] is True
    assert view["status"] == "" and view["statusRole"] == "status"
    assert [c["name"] for c in view["cards"]] == [
        *(p.split("/")[1] for p in (WARLOCK, FIRST, SECOND, BARE)),
        "Missing a character?",
    ]


def test_where_this_comes_from_lists_each_file_with_its_path_and_read_time_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    """M25-01: one line per file a card was read from, latest played first:
    the character, the file's path from the game folder (the report's path
    under its flavor folder) as text with its Copy button (which copies
    that path exactly), and when the game wrote the file (its modification
    time, the last logout or /reload). The list opens with one sentence on
    how old the data is, and the page's read time is said once. A folder
    with no lab record has no file and no line."""
    scenario = _scenario(server, [{"hub_copy": 0}])
    report = json.loads(_summary_run(scenario)["stdout"])
    out = _drive(tmp_path / "node", scenario)
    view = out["first"]["hub"]
    # The sentence is the page's own (page.html), first in the disclosure.
    html = (first_stage._TEMPLATES / "page.html").read_text(encoding="utf-8")
    assert (
        '<summary>Where this comes from</summary>\n<p class="intro">As the game last saved it, '
        "at logout or /reload; not a session in progress.</p>"
    ) in html
    assert re.fullmatch(r"Read \d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.", view["read"]), view["read"]
    sources = view["sources"]
    files = {r["label"]: r["flavor"] + "/" + r["file"] for r in report["rows"]}
    labels = [p.split("/")[1] for p in (WARLOCK, FIRST, SECOND)]
    times = {p.split("/")[1]: TIMES[p] for p in (WARLOCK, FIRST, SECOND)}
    assert len(sources) == 3
    for line, label in zip(sources, labels, strict=True):
        assert line["copies"] == 1
        [code] = line["code"]
        assert code == files[label] and code.endswith("SavedVariables/WowLab.lua"), code
        written = char_tab._local(times[label])
        assert line["text"] == (
            f"{label}, path from your game folder: {code}Copy written {written} "
            "(last logout or /reload)"
        ), line["text"]
        assert " read " not in line["text"]
    assert not any(BARE.split("/")[1] in line["text"] for line in sources)
    copied = out["steps"][0]
    assert copied["clipboard"] == [files[labels[0]]]
    assert copied["newRequests"] == [], "copying runs nothing"


def test_opening_a_card_opens_the_character_tab_on_it_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    """The header's flavor starts on the first flavor; opening the launch
    flavor's character moves it there, and the picker takes that character.
    Opening a beta character moves it back."""
    picks = ((WARLOCK, LAUNCH_ACCOUNT, FOREVER), (FIRST, ACCOUNT, BETA))
    steps = [{"hub_open": 0}, {"tab": "account"}, {"hub_open": 1}]
    out = _drive(tmp_path / "node", _scenario(server, steps, picks, tree=True))
    opened, _, again = out["steps"]
    assert opened["char"]["hidden"] is False and opened["char"]["tabSelected"] == "true"
    assert opened["hub"]["hidden"] is True and opened["hub"]["tabSelected"] == "false"
    assert opened["runFlavor"] == FOREVER
    assert _bodies(opened["newRequests"]) == [
        {"command": ["char", "list"], "params": dict(BRIEF, flavor=FOREVER)},
        *[
            {
                "command": list(c),
                "params": {"character": WARLOCK, "account": LAUNCH_ACCOUNT, "flavor": FOREVER},
            }
            for c in PICK_READS
        ],
        {"command": char_tab.ARMORY, "params": {"flavor": FOREVER, "name": WARLOCK.split("/")[1]}},
    ]
    assert opened["char"]["options"][int(opened["picker"])]["text"].startswith("Sandgraal-Rizzen")
    # Focus goes to the picker, which names the character.
    assert opened["hub"]["active"] == "char-picker"
    assert again["runFlavor"] == BETA
    assert _bodies(again["newRequests"]) == [
        {"command": ["char", "list"], "params": dict(BRIEF, flavor=BETA)},
        *[
            {"command": list(c), "params": {"character": FIRST, "account": ACCOUNT, "flavor": BETA}}
            for c in PICK_READS
        ],
        {"command": char_tab.ARMORY, "params": {"flavor": BETA, "name": FIRST.split("/")[1]}},
    ]
    assert again["char"]["options"][int(again["picker"])]["text"].startswith("Labchard-Labrealmg")
    # The hub was read once, whatever was opened.
    assert sum(1 for r in _bodies(out["requests"]) if r["params"] == SUMMARY) == 1


def test_a_run_that_exits_1_shows_its_cards_and_says_why_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    _lab(both, BETA, ACCOUNT, SECOND).write_bytes(b"WowLabCharDB = {\n")
    scenario = _scenario(server, [])
    run = _summary_run(scenario)
    assert run["exit_code"] == 1 and run["stderr"]
    report = json.loads(run["stdout"])
    error = next(r for r in report["rows"] if r["label"] == SECOND.split("/")[1])["error"]
    out = _drive(tmp_path / "node", scenario)
    view = out["first"]["hub"]
    assert len(view["cards"]) == 5
    # The card says why itself (it once pointed at the table).
    unread = next(c for c in view["cards"] if c["name"] == SECOND.split("/")[1])
    assert unread["note"].startswith(
        "wowlab could not read what the addon saved for this character: "
    )
    assert unread["note"].endswith(error[-20:])
    assert "The table below" not in unread["note"]
    line = next(s for s in view["sources"] if s["text"].startswith(SECOND.split("/")[1] + ", "))
    assert line["text"].endswith("; could not be read"), line["text"]
    assert view["status"] and view["statusRole"] == "alert"


def test_hostile_folder_names_draw_as_inert_text_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [])
    run = _summary_run(scenario)
    report = json.loads(run["stdout"])
    warlock = next(r for r in report["rows"] if r["label"] == WARLOCK.split("/")[1])
    warlock["label"] = IMG
    warlock["file"] = warlock["file"] + RLO
    run["stdout"] = json.dumps(report)
    out = _drive(tmp_path / "node", scenario)
    view = out["first"]["hub"]
    assert view["cards"][0]["name"] == IMG
    line = view["sources"][0]
    assert line["text"].startswith(IMG + ", path from your game folder: ")
    assert line["code"][0].endswith("WowLab.lua⟨U+202E⟩")


def test_the_tab_runs_only_char_list_and_holds_no_rules() -> None:
    script = (first_stage._TEMPLATES / "page.js").read_text(encoding="utf-8")
    body = script[script.index("// ─── the account hub") : script.index("// ─── tabs ───")]
    runs = re.findall(r"runJson\(([^)]*)\)", body)
    assert runs == ['["char", "list"], { summary: true }, true, true']
    # The advice and the command are the report's, never the page's.
    assert "addon install" not in body
    assert "innerHTML" not in body and "setAttribute" not in body


def test_a_card_in_a_flavor_the_header_cannot_move_to_opens_no_other_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    """Code review of M17-01: the beta character's row is made to name a
    flavor the tree does not list (constructed), so the header stays on the
    beta flavor, whose list holds the same folders under another flavor.
    The tab says the character is not in its list, and no character's
    record is read in its place."""
    scenario = _scenario(server, [{"hub_open": 1}], ((FIRST, ACCOUNT, BETA),), tree=True)
    run = _summary_run(scenario)
    report = json.loads(run["stdout"])
    gone = "_gone_"
    first = next(r for r in report["rows"] if r["label"] == FIRST.split("/")[1])
    first["flavor"] = gone
    run["stdout"] = json.dumps(report)
    out = _drive(tmp_path / "node", scenario)
    [opened] = out["steps"]
    assert opened["runFlavor"] == BETA
    assert opened["char"]["hidden"] is False
    assert opened["char"]["status"] == (
        f"{FIRST.split('/')[1]} ({gone}) is not in this tab's list of characters, so it was not "
        "opened: the tab is reading another flavor."
    )
    assert opened["char"]["statusError"] is True
    # Only the tab's list was read: no gear, keys or macros of anyone.
    assert _bodies(opened["newRequests"]) == [
        {"command": ["char", "list"], "params": dict(BRIEF, flavor=BETA)}
    ]
    assert opened["char"]["header"] == "" and opened["char"]["rows"] == []


def test_the_crew_tables_wrap_only_between_words() -> None:
    """M17-14: at 1440 px a column broke a word in the middle ("War-lock",
    `_classic_be-ta_`), because every `.char-table` cell may break
    anywhere. The tables of characters and players (the crew book's, since
    the roster's table went in M25-01) wrap only between words, and the box
    scrolls sideways instead. The other tabs' tables keep the generic rule."""
    # The sheet's reader moved with the design (M18-03: test_ui_wellspring.py
    # became test_ui_companion.py).
    import test_ui_companion as companion

    rules = companion._rules(companion._css())
    hub_rules = [(s, d) for m, s, d in rules if not m and ".hub" in s]
    # Nothing in the table may break a word.
    for selector, decls in hub_rules:
        assert decls.get("overflow-wrap") in (None, "normal"), selector
        assert decls.get("word-break") in (None, "normal"), selector
        assert decls.get("hyphens") in (None, "manual", "none"), selector
    [generic] = [d for m, s, d in rules if not m and s == ".char-table td"]
    assert generic.get("overflow-wrap") == "anywhere"

    def parts(selector: str) -> list[str]:
        return [p.strip() for p in selector.split(",")]

    override = [d for s, d in hub_rules if ".char-table.hub td" in parts(s)]
    assert override and override[-1]["overflow-wrap"] == "normal"
    assert override[-1]["word-break"] == "normal"
    selectors = [p for s, _ in hub_rules for p in parts(s)]
    assert ".char-table.hub .hub-open" in selectors
    [box] = [d for s, d in hub_rules if s == ".hub-table"]
    assert box["overflow-x"] == "auto"
    # The tables the page draws carry the class the override names.
    script = (first_stage._TEMPLATES / "page.js").read_text(encoding="utf-8")
    assert 'table.className = "char-table hub crew";' in script
