"""The Character tab of `wowlab ui`: picker, header, gear (M14-08, §16.3).

The keys and macros panels (M14-09) are graded in
`test_ui_character_panels.py`, and the history panel (M17-03) in
`test_ui_character_history.py`, on this harness; a pick here asks for all
four of the character's reads.

The page is driven under Node with the stand-in DOM of `test_ui_explorer.py`
(HTML sinks throw; navigation, attributes outside the closed set and
forbidden elements are trapped), fed what the real CLI printed through the
real server for the captured install (`fixtures/macos/`, two characters with
a gear record), copied into `tmp_path` under a stand-in home folder with its
flavor folder named as its provenance row says. The harness gains steps for
this tab (open it, pick a character, click an item, copy its link, use every
control in the tab) and held replies that are not a clean exit (a refusal,
an exit 1). Nothing reads or writes a real install.

Cases labelled `constructed` are hostile or boundary inputs (L8): a record
without `gear`, a character file that cannot be read, a refusal, item names
that try to be markup or carry control characters.

What the tab may not hold is checked by reading the templates: no slot name
and no colour code of `gear_slots.toml` (the colours are rules the server
makes from the shipped table, `ui._colour_rules`).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import tomllib
from importlib import resources
from pathlib import Path
from typing import Any

import platformdirs
import pytest
import test_ui_explorer as first_stage
from test_ui_explorer import (
    _HARNESS,
    FLAVOR,
    IMG,
    LSEP,
    RLO,
    _inline,
    _node,
    _page,
    _page_ids,
    _run,
    _send,
    _stdout,
)
from typer.testing import CliRunner

from wowlab_core import cli, gear, ui

home = first_stage.home
install = first_stage.install
server = first_stage.server

_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
ACCOUNT = "90000001#6"
NEWER = "1/Labchard-Labrealmg"  # written later here, though it sorts second by name
OLDER = "1/Labcharb-Labrealmf"
# The capture's character folders without a WowLab.lua: listed, not picked (M16-35).
BARE = "1/Labcharb-Labrealmd"
TWIN = "Labrealmb Partb Partc Partd/Labchard"
NEWER_NS = 1_760_000_000_000_000_000
OLDER_NS = 1_750_000_000_000_000_000
# The five read commands the tab runs (M14-09 added binds and macros, M17-03
# history).
READS = {
    ("char", "list"),
    ("char", "gear"),
    ("char", "binds"),
    ("char", "macros"),
    ("char", "history"),
    # M21-08: Copy for WoWSims, on a click; without --out (which the server
    # refuses) it writes nothing.
    ("char", "sim-export"),
    # M25-36: the SimulationCraft profile, on a click; without --out (which
    # the server refuses) it writes nothing.
    ("char", "simc"),
    # M22-06: the Twink panel, on Show the gaps or a picker change; it reads,
    # and downloads only into wowlab's own game-table cache.
    ("char", "twink"),
    # M25-20: the advice packet, on a click of Ask an assistant. It reads the
    # install as `char gear`, `binds`, `macros` and `binds coach` do, and
    # writes only its packet under wowlab's user data directory, never the
    # game folder (test_cli_char_advise.py, the L1 sweep). It runs no confirm
    # step and takes no --yes, which the check below still holds it to.
    ("char", "advise"),
    # M25-07: the saved armory profile, read after a pick (no request to
    # the armory).
    ("blizzard", "show"),
    # M25-47: the Talents panel, on a click of Show the talents; with the
    # pick's parameters only, it downloads nothing (`--fetch` is sent only by
    # the Download the talent tables button, shown when the tables are missing).
    ("talents", "char"),
    # M25-43: the paperdoll's Show in 3D (when the character has no model
    # yet) and Draw again, on a click. It reads the install and writes only
    # the model under wowlab's user data directory (`--out` is refused from
    # the UI); no confirm step, no --yes.
    ("char", "model"),
    # M25-39: the Codex, on a click of Open the codex: the PvP record, read
    # from wowlab's crew database with no sync (test_ui_codex.py).
    ("char", "pvp"),
    # M25-31: the Spells panel, on a click of Show the spells; it reads the
    # record and the cached game tables only, and downloads nothing.
    ("char", "spells"),
}
# M25-43: the one request with no body the tab makes besides the command
# list: the paperdoll's model, read on Show in 3D from the route whose path
# the server builds from the character's folder names.
MODEL_ROUTE = "/api/char-model?"
# M21-03: the saved-links panel's buttons run the plan of `char link set`
# or `char link forget` (a dry run); a confirmed run needs the server's token.
PLANS = {
    ("char", "link", "set"),
    ("char", "link", "forget"),
    # M25-15: the Today strip's note, through the same confirm step.
    ("char", "note", "set"),
    ("char", "note", "clear"),
}
# M25-15: Save a copy of this character runs `profile save` after the page's
# own Confirm; it writes only wowlab's backups, never the game folder, and
# takes no --yes (test_ui_char_today.py).
COPIES = {("profile", "save")}
# The picker asks for no record (M13-72): `char list --json --brief`.
LIST_PARAMS = {"brief": True}
# M25-07: a pick on the Character tab no longer runs `char binds` (it has no
# action bar); Keybinds asks for it. After these, the saved armory profile.
PICK_READS = (["char", "gear"], ["char", "macros"], ["char", "history"])
ARMORY = ["blizzard", "show"]


# ─── the harness: the first stage's, with this tab's steps ───────────────────

_VIEW = r"""
function charView() {
  const gearBox = ids["char-gear"];
  const picker = ids["char-picker"];
  const named = (tr) => tr.all().find((e) => has(e, "gear-name")) || null;
  const firstOf = (box, c) => box.all().find((e) => has(e, c)) || null;
  const textOf = (box, c) => { const e = firstOf(box, c); return e ? e.textContent : null; };
  // A gear row's three parts: the slot line, the item (or "Empty"), and the
  // item level as shown (its last span; the first is for screen readers).
  const levelOf = (li) => { const e = firstOf(li, "gear-level"); return e && e.children.length ? e.children[e.children.length - 1].textContent : ""; };
  const sources = ids["char-sources"];
  const hero = ids["char-header"];
  return {
    hidden: ids["character-view"].hidden,
    tabSelected: ids["tab-character"].getAttribute("aria-selected"),
    status: ids["char-status"].textContent,
    statusError: has(ids["char-status"], "error"),
    options: Array.from(picker.options, (o) => ({ text: o.textContent, value: o.value, disabled: o.disabled, title: o.title })),
    pickerDisabled: picker.disabled,
    header: hero.textContent,
    // The banner's band (M25-03): the level in the mark's frame, the name,
    // the line under it, the banner's class look and the figures, word and value.
    hero: { tile: ids["char-mark-level"].textContent, name: textOf(hero, "char-name"), who: textOf(hero, "card-class"),
      look: ids["char-banner"].className,
      stats: hero.all().filter((e) => has(e, "char-stat")).map((e) => [textOf(e, "char-stat-word"), textOf(e, "char-stat-value")]) },
    // What the old header held, under About this data since M18-05.
    // Where this comes from (M25-07): its source lines, then the record's notes.
    sources: sources.all().filter((e) => has(e, "roster-source")).map((e) => e.textContent),
    notes: sources.all().filter((e) => e.tagName === "li" && !has(e, "roster-source")).map((e) => e.textContent),
    // The armory's gear line under the gear (M25-07).
    armoryDiff: { hidden: ids["char-armory-diff"].hidden, line: ids["char-armory-diff-line"].textContent,
      slots: ids["char-armory-diff-slots"].children.map((e) => e.textContent) },
    bnetRow: { hidden: ids["char-bnet"].hidden, status: ids["bnet-char-status"].textContent },
    profs: ids["char-profs"].all().filter((e) => has(e, "card-prof")).map((e) => ({ text: e.textContent,
      bars: e.all().filter((x) => has(x, "bar-fill") || has(x, "bar-track")).length,
      pics: e.all().filter((x) => has(x, "pic")).length })),
    profsText: ids["char-profs"].textContent,
    columns: gearBox.all().filter((e) => has(e, "gear-col")).map((ul) => ul.children.map((li) => textOf(li, "gear-slot"))),
    gearText: gearBox.textContent,
    errors: gearBox.all().filter((e) => has(e, "char-error")).map((e) => e.textContent),
    rows: gearBox.all().filter((e) => e.tagName === "li" && has(e, "gear-row")).map((tr) => {
      const name = named(tr);
      const item = name || firstOf(tr, "gear-empty");
      return { cells: [textOf(tr, "gear-slot"), item ? item.textContent : null, levelOf(tr)], empty: has(tr, "gear-row-empty"),
        name: name ? name._text : null, nameText: name ? name.textContent : null,
        nameClass: name ? name.className : null, nameTitle: name ? name.title : null,
        // Since M21-04 the name is the item's Wowhead link and its own
        // Details button opens the row.
        expanded: (firstOf(tr, "gear-more") || { getAttribute: () => null }).getAttribute("aria-expanded") };
    }),
    details: gearBox.all().filter((e) => has(e, "gear-detail")).map((tr) => ({
      hidden: tr.hidden, text: tr.textContent,
      facts: tr.all().filter((e) => e.tagName === "dt" || e.tagName === "dd").map((e) => e._text),
      link: (tr.all().find((e) => has(e, "gear-link")) || { textContent: null }).textContent,
      copies: tr.all().filter((e) => e.tagName === "button" && has(e, "copy")).length })),
  };
}
// Replies the scenario holds that are not a clean exit: a refusal (403) or
// a run that ended with an error, matched on the command and its parameters.
const plainFetch = ctx.fetch;
ctx.fetch = async (url, opts) => {
  const body = opts && opts.body ? JSON.parse(opts.body) : null;
  if (body && String(url).startsWith("/api/run")) {
    for (const held of scenario.held || []) {
      if (canon(held.command) === canon(body.command) && canon(held.params) === canon(body.params || {})) {
        requests.push({ url: String(url), body: body });
        return answer(held.reply, held.refused ? false : true);
      }
    }
  }
  return plainFetch(url, opts);
};
"""

_STEPS = r"""
      } else if (step.char_tab !== undefined) {
        const before = requests.length;
        ids["tab-character"].fire("click"); await tick();
        out.steps.push(Object.assign(charView(), { newRequests: requests.slice(before) }));
      } else if (step.keys_tab !== undefined) {
        // Keybinds (M25-07: the only view that runs `char binds`).
        const before = requests.length;
        ids["sec-keybinds"].fire("click"); await tick();
        out.steps.push(Object.assign(charView(), { newRequests: requests.slice(before) }));
      } else if (step.pick !== undefined) {
        const before = requests.length;
        ids["char-picker"].value = String(step.pick); ids["char-picker"].fire("change"); await tick();
        out.steps.push(Object.assign(charView(), { newRequests: requests.slice(before) }));
      } else if (step.item !== undefined) {
        const names = ids["char-gear"].all().filter((e) => has(e, "gear-more"));
        if (!names[step.item]) { out.steps.push({ missing: "item " + step.item }); continue; }
        const before = requests.length;
        names[step.item].fire("click"); await tick();
        out.steps.push(Object.assign(charView(), { newRequests: requests.slice(before) }));
      } else if (step.copy_link !== undefined) {
        const buttons = ids["char-gear"].all().filter((e) => e.tagName === "button" && has(e, "copy"));
        if (!buttons[step.copy_link]) { out.steps.push({ missing: "copy " + step.copy_link }); continue; }
        const before = requests.length;
        buttons[step.copy_link].fire("click"); await tick();
        out.steps.push({ clipboard: clipboard.slice(), newRequests: requests.slice(before), label: buttons[step.copy_link].textContent });
      } else if (step.char_activate !== undefined) {
        // Every control in the tab, used: each listener fired, until nothing new appears.
        const before = requests.length;
        const done = new Set();
        // The stand-in DOM keeps page.html's elements as separate roots, so
        // the tab's own controls (the picker, the M14-09 filters) are reached
        // by their ids, with everything the script drew inside them.
        const scope = () => {
          const out = [];
          for (const [id, e] of Object.entries(ids)) {
            if (id === "character-view" || id.startsWith("char-")) out.push(e, ...e.all());
          }
          return out;
        };
        for (let round = 0; round < 10; round++) {
          const fresh = scope().filter((e) => !done.has(e));
          if (!fresh.length) break;
          for (const e of fresh) {
            done.add(e);
            for (const ev of Object.keys(e.listeners)) e.fire(ev);
            await tick();
          }
        }
        out.steps.push(Object.assign(charView(), { newRequests: requests.slice(before) }));
"""

_STEP_ANCHOR = "      } else if (step.preview !== undefined) {\n"
_VIEW_ANCHOR = "vm.createContext(ctx);\n"


def _harness() -> str:
    assert _HARNESS.count(_STEP_ANCHOR) == 1 and _HARNESS.count(_VIEW_ANCHOR) == 1
    text = _HARNESS.replace(_VIEW_ANCHOR, _VIEW + _VIEW_ANCHOR, 1)
    return text.replace(_STEP_ANCHOR, _STEPS.lstrip("\n") + _STEP_ANCHOR, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=True)
    harness = folder / "m14-08-harness.js"
    harness.write_text(_harness(), encoding="utf-8")
    data = folder / "m14-08-scenario.json"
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


# ─── the install and the scenario ────────────────────────────────────────────


def _lab_file(root: Path, character: str) -> Path:
    return root / FLAVOR / "WTF" / "Account" / ACCOUNT / character / "SavedVariables" / "WowLab.lua"


@pytest.fixture
def timed(install: Path) -> Path:
    """The capture with its two lab files at fixed times, the later one on
    the folder that sorts second by name."""
    for character, ns in ((NEWER, NEWER_NS), (OLDER, OLDER_NS)):
        os.utime(_lab_file(install, character), ns=(ns, ns))
    return install


def _gear_params(character: str) -> dict[str, Any]:
    """What the page sends `char gear`, `char binds`, `char macros` and
    `char history` for a row of `char list`."""
    return {"character": character, "account": ACCOUNT, "flavor": FLAVOR}


def _armory_params(character: str) -> dict[str, Any]:
    """What the page sends `blizzard show` for a row of `char list` (M25-07):
    the character folder's name and the flavor."""
    return {"flavor": FLAVOR, "name": character.split("/", 1)[1]}


def _pick_requests(character: str) -> list[dict[str, Any]]:
    """The runs one pick on the Character tab asks for, in the order the page
    sends them: the three reads, then the saved armory profile (M25-07)."""
    reads = [{"command": c, "params": _gear_params(character)} for c in PICK_READS]
    return [*reads, {"command": ARMORY, "params": _armory_params(character)}]


def _scenario(
    server: Any, steps: list[dict[str, Any]], gear_for: list[str], *, listed: bool = True
) -> dict[str, Any]:
    """The command list, `char list` (unless not `listed`) and `char gear`,
    `char binds`, `char macros` and `char history` for each character in `gear_for`, as the
    real CLI printed them through the real server. The explorer's runs are
    not held: its tree says so and the tab is unaffected."""
    runs = []
    if listed:
        stdout = _stdout(server, ["char", "list"], LIST_PARAMS)
        runs.append({"command": ["char", "list"], "params": LIST_PARAMS, "stdout": stdout})
    for character in gear_for:
        params = _gear_params(character)
        for command in PICK_READS:
            runs.append(
                {
                    "command": list(command),
                    "params": params,
                    "stdout": _stdout(server, list(command), params),
                }
            )
    return {
        "ids": _page_ids(),
        "sep": os.sep,
        "commands": _send(server, "GET", "/api/commands").json(),
        "first_flavor": FLAVOR,
        "trees": {},
        "explains": {},
        "runs": runs,
        "held": [],
        "steps": steps,
    }


def _report(scenario: dict[str, Any], character: str) -> dict[str, Any]:
    for run in scenario["runs"]:
        if run["command"] == ["char", "gear"] and run["params"]["character"] == character:
            report: dict[str, Any] = json.loads(run["stdout"])
            return report
    raise AssertionError(character)


def _set_report(scenario: dict[str, Any], character: str, report: dict[str, Any]) -> None:
    for run in scenario["runs"]:
        if run["command"] == ["char", "gear"] and run["params"]["character"] == character:
            run["stdout"] = json.dumps(report)
            return
    raise AssertionError(character)


def _local(ns: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ns // 1_000_000_000))


# The character sheet's order (M18-05): the left column, the right column,
# then the weapons, by the client's slot numbers.
SHEET = [1, 2, 3, 15, 5, 4, 19, 9, 10, 6, 7, 8, 11, 12, 13, 14, 16, 17, 18]


def _in_sheet_order(report: dict[str, Any]) -> list[dict[str, Any]]:
    rows = [dict(s, filled=True) for s in report["slots"]]
    rows += [dict(s, filled=False) for s in report["empty_slots"]]
    return sorted(
        rows, key=lambda r: (SHEET.index(r["slot"]) if r["slot"] in SHEET else 99, r["slot"])
    )


def _first_drawn(report: dict[str, Any]) -> dict[str, Any]:
    """The filled slot drawn first: the first in the sheet's order."""
    slot: dict[str, Any] = min(report["slots"], key=lambda s: SHEET.index(s["slot"]))
    return slot


def _slot_line(slot: dict[str, Any]) -> str:
    """A gear row's slot line: the slot's name, and the quality in words."""
    quality = slot.get("quality") if slot["filled"] else None
    return slot["slot_name"] + (f" · {quality}" if quality else "")


def _tab_requests(out: dict[str, Any], start: int) -> list[dict[str, Any]]:
    """Every run the page asked for from step `start` on."""
    asked: list[dict[str, Any]] = []
    for step in out["steps"][start:]:
        asked += [r["body"] for r in step.get("newRequests", []) if r["body"] is not None]
    return asked


# ─── the tab ─────────────────────────────────────────────────────────────────


def test_the_character_tab_is_the_second_and_starts_hidden(server: Any) -> None:
    body = _page(server).body.decode("utf-8")
    tabs = re.findall(r'<button id="tab-([a-z]+)" class="tab"[^>]*role="tab"', body)
    # After the Account tab, the home tab, since M17-01 (it was the fourth).
    assert tabs[:2] == ["account", "character"]
    assert re.search(r'<section id="character-view"[^>]*\bhidden\b', body)
    for name in ("char-picker", "char-status", "char-header", "char-gear", "char-panels"):
        assert f'id="{name}"' in body, name


def test_the_picker_lists_the_characters_latest_written_first(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"char_tab": True}], [NEWER])
    listed = json.loads(scenario["runs"][0]["stdout"])
    saved = [c for c in listed["characters"] if c["no_lab_record"] is None]
    assert {f"{c['realm_folder']}/{c['label']}" for c in saved} == {NEWER, OLDER}
    # The capture's two character folders without a WowLab.lua (M16-35).
    every = {f"{c['realm_folder']}/{c['label']}" for c in listed["characters"]}
    assert every == {NEWER, OLDER, BARE, TWIN}
    out = _drive(tmp_path / "node", scenario)
    view = out["steps"][0]
    assert view["hidden"] is False and view["tabSelected"] == "true"
    assert view["pickerDisabled"] is False
    labels = [NEWER.split("/")[1], OLDER.split("/")[1]]
    # Listed after every saved one (they have no file time), never picked:
    # disabled, and no read is asked for them, so they get no record panels.
    # A name alone, with no file time (M18-05); the order is still the
    # latest written first.
    assert [o["text"] for o in view["options"]] == [
        labels[0],
        labels[1],
        f"{BARE.split('/')[1]}: no lab record",
        f"{TWIN.split('/')[1]}: <Realm>/<First> folder",
    ]
    assert [o["disabled"] for o in view["options"]] == [False, False, True, True]
    assert all(o["title"] in ("", None) for o in view["options"][2:])
    # The first (latest) is read at once, with the folders the list gave.
    assert [r["body"] for r in view["newRequests"]] == [
        {"command": ["char", "list"], "params": LIST_PARAMS},
        *_pick_requests(NEWER),
    ]
    assert view["status"] == "" and not view["statusError"]


def test_folders_with_no_lab_record_only_are_listed_and_never_read_constructed(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    """M16-35: with no WowLab.lua anywhere, `char list` still lists the four
    folders; the picker shows them, disabled, picks none, asks for no read,
    and says what the tab needs."""
    for character in (NEWER, OLDER):
        _lab_file(timed, character).unlink()
    scenario = _scenario(server, [{"char_tab": True}], [])
    out = _drive(tmp_path / "node", scenario)
    view = out["steps"][0]
    assert [o["text"].endswith(": no lab record") for o in view["options"]] == [True] * 3 + [False]
    assert view["options"][3]["text"] == f"{TWIN.split('/')[1]}: <Realm>/<First> folder"
    assert all(o["disabled"] for o in view["options"])
    assert [r["body"] for r in view["newRequests"]] == [
        {"command": ["char", "list"], "params": LIST_PARAMS}
    ]
    assert view["status"] == (
        "wowlab char list found no character folder with a lab-addon save. Run it in a "
        "terminal for what to do."
    )
    assert view["rows"] == [] and view["header"] == ""


def test_the_gear_rows_match_char_gear_for_the_picked_one(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"char_tab": True}, {"pick": 1}], [NEWER, OLDER])
    out = _drive(tmp_path / "node", scenario)
    for step, character in ((out["steps"][0], NEWER), (out["steps"][1], OLDER)):
        report = _report(scenario, character)
        expected = _in_sheet_order(report)
        assert len(step["rows"]) == len(expected) == 19, character
        # Two columns of eight, then the three weapons (M18-05).
        assert [len(c) for c in step["columns"]] == [8, 8, 3]
        for row, slot in zip(step["rows"], expected, strict=True):
            assert row["cells"][0] == _slot_line(slot), (character, slot["slot"])
            if not slot["filled"]:
                assert row["empty"] and row["name"] is None
                assert row["cells"][1:] == ["Empty", ""], (character, slot["slot"])
                continue
            assert not row["empty"]
            assert row["name"] == slot["name"]
            assert row["cells"][2] == str(slot["item_level"])
            # The quality colour: the class the server's rules paint, and the
            # word beside it in the slot line and for a pointer.
            assert gear.colour_class(slot["colour"]) in row["nameClass"].split()
            assert row["nameTitle"] == slot["quality"]
            assert row["nameText"] == slot["name"]
            assert row["expanded"] == "false"
        assert all(d["hidden"] for d in step["details"])
    # The second pick asked for the second character, and only for it.
    assert [r["body"] for r in out["steps"][1]["newRequests"]] == _pick_requests(OLDER)


def test_where_this_comes_from_names_the_file_what_is_missing_and_the_notes(
    server: Any, timed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = _scenario(server, [{"char_tab": True}], [NEWER])
    # The header's names depend on the game-data cache in the user data
    # directory. The server's child would read the real one (on Windows
    # platformdirs does not follow the environment), so the report drawn is
    # `char gear --json` run here, with an empty one in `tmp_path` (M16-31).
    data = tmp_path / "userdata" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: data)
    args = ["char", "gear", "--character", NEWER, "--account", ACCOUNT, "--flavor", FLAVOR]
    done = CliRunner().invoke(cli.app, [*args, "--json"])
    assert done.exit_code == 0, done.output
    _set_report(scenario, NEWER, json.loads(done.stdout))
    out = _drive(tmp_path / "node", scenario)
    view = out["steps"][0]
    report = _report(scenario, NEWER)
    # M25-07: one line for the file, its path from the game folder and when
    # the game wrote it; nothing the banner already says.
    first = view["sources"][0]
    assert first.startswith("Labchard-Labrealmg, path from your game folder: ")
    assert f"{FLAVOR}/{report['file']}" in first
    assert f"written {_local(NEWER_NS)} (last logout or /reload)" in first
    # A schema-1 record and no cached game tables: no class or race, each
    # reason in player words, said once (M16-31), on one line.
    assert view["sources"][1] == (
        "Not in this save: class: not recorded: this record predates the identity section; "
        "log in and out on this character with a current lab-addon (wowlab addon install lab "
        "updates it); race: as for class"
    )
    assert not any(
        line.startswith("Level") or "Average item level" in line for line in view["sources"]
    )
    # The two notes `char show` prints about what the file is, and the rest.
    for note in cli._CHAR_NOTES:
        assert note in view["notes"]
    assert view["notes"] == report["notes"]


def test_the_detail_row_carries_the_raw_link_and_copies_it(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    steps = [{"char_tab": True}, {"item": 0}, {"copy_link": 0}, {"item": 0}]
    scenario = _scenario(server, steps, [NEWER])
    out = _drive(tmp_path / "node", scenario)
    # The first item drawn: the first filled slot in the sheet's order.
    first = _first_drawn(_report(scenario, NEWER))
    opened = out["steps"][1]
    assert (
        opened["rows"][[r["name"] for r in opened["rows"]].index(first["name"])]["expanded"]
        == "true"
    )
    shown = [d for d in opened["details"] if not d["hidden"]]
    assert len(shown) == 1
    detail = shown[0]
    assert detail["link"] == first["raw_link"]
    assert detail["copies"] == 1
    facts = dict(zip(detail["facts"][::2], detail["facts"][1::2], strict=True))
    assert facts["Item id"] == str(first["item_id"])
    assert facts["Quality"] == f"{first['quality']} (colour code {first['colour']})"
    assert facts["Enchant"] == ("none" if first["enchant_id"] is None else str(first["enchant_id"]))
    assert facts["Gems"] == (", ".join(map(str, first["gem_ids"])) or "none")
    assert facts["Bonus ids"] == (", ".join(map(str, first["bonus_ids"])) or "none")
    # The sheet's first item (the back, since M18-05) has none; the capture's
    # items do.
    assert any(s["bonus_ids"] for s in _report(scenario, NEWER)["slots"])
    copied = out["steps"][2]
    assert copied["clipboard"] == [first["raw_link"]]
    assert copied["newRequests"] == [], "copying runs nothing"
    closed = out["steps"][3]
    assert all(d["hidden"] for d in closed["details"])
    assert all(r["expanded"] in ("false", None) for r in closed["rows"])


def test_the_tab_runs_only_its_reads(server: Any, timed: Path, tmp_path: Path) -> None:
    steps = [{"char_tab": True}, {"pick": 1}, {"pick": 0}, {"char_activate": True}]
    scenario = _scenario(server, steps, [NEWER, OLDER])
    out = _drive(tmp_path / "node", scenario)
    asked = _tab_requests(out, 0)
    assert asked, "the tab ran something"
    # M25-07: the Character tab has no action bar, so it never runs `char binds`.
    assert not [b for b in asked if b["command"] == ["char", "binds"]]
    for body in asked:
        if tuple(body["command"]) in PLANS:
            assert "confirm" not in body, body
            continue
        if tuple(body["command"]) in COPIES:
            assert set(body["params"]) <= {"name", "subtree", "flavor"}, body
            continue
        assert tuple(body["command"]) in READS, body
        if body["command"] == ARMORY:
            assert body["params"] in (_armory_params(NEWER), _armory_params(OLDER)), body
        elif body["command"] != ["char", "list"]:
            assert body["params"] in (_gear_params(NEWER), _gear_params(OLDER)), body
        else:
            assert body["params"] in (LIST_PARAMS, {"summary": True}), body
    # `char list` is read once, however often the tab is used. All
    # characters' own read (`--summary`) may be asked for again when the
    # page's back button shows it (M18-05); the harness holds no reply for it.
    brief = [b for b in asked if b["command"] == ["char", "list"] and b["params"] == LIST_PARAMS]
    assert len(brief) == 1
    # Every request the page made in the whole run is one the page makes
    # anyway (the command list, the explorer's tree) or one of the five.
    for request in out["requests"]:
        if request["body"] is None:
            assert request["url"].startswith(("/api/commands", MODEL_ROUTE)), request
        else:
            assert tuple(request["body"]["command"]) in READS | PLANS | COPIES | {("tree",)}, (
                request
            )
            assert "confirm" not in request["body"], request
    # All five are read commands the server offers, not excluded and not a
    # confirm-step command.
    offered = {tuple(c["path"]): c for c in scenario["commands"]["commands"]}
    for path in READS:
        assert offered[path]["excluded"] is None and not offered[path].get("confirm"), path
        assert "yes" not in {p["name"] for p in offered[path]["params"]}, path


# ─── errors: the CLI's text ──────────────────────────────────────────────────


def test_a_record_without_gear_shows_the_commands_reason_constructed(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    path = _lab_file(timed, NEWER)
    path.write_bytes(b'\nWowLabCharDB = {\n["schema"] = 1,\n}\n')
    os.utime(path, ns=(NEWER_NS, NEWER_NS))
    reply = _run(server, ["char", "gear"], _gear_params(NEWER)).json()
    assert reply["exit_code"] == 1
    # The UI runs --json: the error alone as a report (M16-22).
    report = cli.ErrorReport.model_validate_json(reply["stdout"])
    assert f"wowlab: {report.message}" in reply["stderr"]
    assert "no gear in" in reply["stderr"]
    scenario = _scenario(server, [{"char_tab": True}], [])
    scenario["held"].append(
        {"command": ["char", "gear"], "params": _gear_params(NEWER), "reply": reply}
    )
    out = _drive(tmp_path / "node", scenario)
    view = out["steps"][0]
    assert view["errors"] == [reply["stderr"].strip()]
    assert view["rows"] == [] and view["details"] == []


def test_a_refusal_shows_the_servers_word_constructed(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"char_tab": True}], [])
    scenario["held"].append(
        {
            "command": ["char", "gear"],
            "params": _gear_params(NEWER),
            "reply": {"error": "excluded"},
            "refused": True,
        }
    )
    out = _drive(tmp_path / "node", scenario)
    assert out["steps"][0]["errors"] == ["The server refused this request: excluded"]
    assert out["steps"][0]["rows"] == []


def test_a_list_with_an_unreadable_file_lists_the_rest_constructed(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    broken = _lab_file(timed, NEWER)
    broken.write_bytes(b"WowLabCharDB = function() end\n")
    os.utime(broken, ns=(NEWER_NS, NEWER_NS))
    reply = _run(server, ["char", "list"], LIST_PARAMS).json()
    assert reply["exit_code"] == 1 and reply["stdout"], reply["stderr"]
    scenario = _scenario(server, [{"char_tab": True}], [OLDER], listed=False)
    scenario["held"].append({"command": ["char", "list"], "params": LIST_PARAMS, "reply": reply})
    out = _drive(tmp_path / "node", scenario)
    view = out["steps"][0]
    bad, good, *bare = view["options"]
    assert [o["text"] for o in bare] == [
        f"{BARE.split('/')[1]}: no lab record",
        f"{TWIN.split('/')[1]}: <Realm>/<First> folder",
    ]
    assert all(o["disabled"] for o in bare)
    assert bad["text"].startswith(NEWER.split("/")[1]) and bad["disabled"] is True
    assert bad["text"].endswith(": not read") and bad["title"]
    assert good["disabled"] is False and good["text"].startswith(OLDER.split("/")[1])
    # The readable one is read; the CLI's stderr is the status.
    picked = [r["body"] for r in view["newRequests"] if r["body"]["command"] != ["char", "list"]]
    assert picked == _pick_requests(OLDER)
    assert view["statusError"] and view["status"] == reply["stderr"].strip()
    assert len(view["rows"]) == 19


def test_a_failed_list_shows_the_cli_text_and_is_asked_again_constructed(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"char_tab": True}, {"char_tab": True}], [], listed=False)
    failed = {"exit_code": 2, "timed_out": False, "truncated": False, "stdout": "",
              "stderr": "wowlab: m14-08 constructed failure\n"}  # fmt: skip
    scenario["held"].append({"command": ["char", "list"], "params": LIST_PARAMS, "reply": failed})
    out = _drive(tmp_path / "node", scenario)
    for view in out["steps"]:
        assert view["status"] == "wowlab: m14-08 constructed failure" and view["statusError"]
        # The picker stays as page.html draws it, `disabled` (the stand-in
        # DOM does not read that attribute), with no choice in it.
        assert view["options"] == [] and view["rows"] == []
    assert [r["body"]["command"] for r in out["steps"][1]["newRequests"]] == [["char", "list"]]


def test_hostile_item_text_draws_as_inert_text_constructed(
    server: Any, timed: Path, tmp_path: Path
) -> None:
    scenario = _scenario(server, [{"char_tab": True}, {"item": 0}], [NEWER])
    report = _report(scenario, NEWER)
    hostile = IMG + RLO + "x" + LSEP + "</script>"
    slot = _first_drawn(report)  # the item `{"item": 0}` opens
    slot["name"] = hostile
    slot["raw_link"] = "|cnIQ2:|Hitem:1|h[" + hostile + "]|h|r"
    slot["slot_name"] = "<b>" + RLO
    slot["colour"] = 'x" onclick="y'
    slot["quality"] = "<i>q</i>"
    _set_report(scenario, NEWER, report)
    out = _drive(tmp_path / "node", scenario)
    row = out["steps"][1]["rows"][
        [r["cells"][0] for r in out["steps"][1]["rows"]].index("<b>⟨U+202E⟩ · <i>q</i>")
    ]
    assert row["name"] == IMG + "⟨U+202E⟩x⟨U+2028⟩</script>"
    # A colour code no slot table could hold gets no class at all (the name
    # is the item's Wowhead link since M21-04 when there is one).
    assert [c for c in row["nameClass"].split() if c != "gear-wowhead"] == ["gear-name"]
    detail = next(d for d in out["steps"][1]["details"] if not d["hidden"])
    assert detail["link"] == "|cnIQ2:|Hitem:1|h[" + IMG + "⟨U+202E⟩x⟨U+2028⟩</script>]|h|r"
    drawn = json.dumps(out["steps"], ensure_ascii=False)
    assert RLO not in drawn and LSEP not in drawn


# ─── what the templates may not hold ─────────────────────────────────────────


def _shipped() -> dict[str, Any]:
    text = resources.files("wowlab_core").joinpath(gear.SLOTS_FILE).read_text(encoding="utf-8")
    return tomllib.loads(text)


def _templates() -> dict[str, str]:
    return {
        n: (_TEMPLATES / n).read_text(encoding="utf-8")
        for n in ("page.html", "page.js", "page.css")
    }


def _table_leaks(templates: dict[str, str]) -> list[tuple[str, str]]:
    """What of `gear_slots.toml` the templates hold, as (file, what) pairs:
    a slot name, a quality code, a quality colour (in the stylesheet too:
    since M16-52 no white is exempt), a quality word in the script (as written)
    or the stylesheet (any case, its words joined by a space, `-` or `_`),
    or a `.colour-` rule."""
    shipped = _shipped()
    names = sorted(set(shipped["slots"].values()))
    codes = sorted(shipped["quality"])
    words = sorted(set(shipped["quality"].values()))
    rgbs = [c[2:] for c in codes if re.fullmatch(r"[0-9a-fA-F]{8}", c)]
    found: list[tuple[str, str]] = []
    for file, text in templates.items():
        for name in names:
            if re.search(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", text):
                found.append((file, name))
        for code in codes:
            if code.lower() in text.lower():
                found.append((file, code))
        for rgb in rgbs:
            if rgb.lower() in text.lower():
                found.append((file, rgb))
    script = templates["page.js"]
    style = templates["page.css"]
    for word in words:
        if re.search(rf"(?<![A-Za-z]){re.escape(word)}(?![A-Za-z])", script):
            found.append(("page.js", word))
        spelled = r"[\s_-]*".join(re.escape(part) for part in word.split())
        if re.search(rf"(?<![A-Za-z]){spelled}(?![A-Za-z])", style, re.IGNORECASE):
            found.append(("page.css", word))
    # The stylesheet in the package paints no colour code: the rules are the
    # server's, made from the slot table.
    for file, text in (("page.css", style), ("page.js", script)):
        if ".colour-" in text:
            found.append((file, ".colour-"))
    return found


# The two class colours of COMPANION.md that equal a quality colour, as
# page.css declares them, and the button label that reads as a slot name.
_CLASS_CLASHES = ("  --class-shaman: #0070dd;\n", "  --class-priest: #ffffff;\n")
_BACK_UP_NOW = ">Back up now<"


def _without_class_clashes(templates: dict[str, str]) -> dict[str, str]:
    out = dict(templates)
    for line in _CLASS_CLASHES:
        assert out["page.css"].count(line) == 1, line
        out["page.css"] = out["page.css"].replace(line, "")
    assert out["page.html"].count(_BACK_UP_NOW) == 1
    out["page.html"] = out["page.html"].replace(_BACK_UP_NOW, "><")
    return out


def test_constructed_a_class_token_with_a_quality_colour_is_caught() -> None:
    """Review of M18-04: only the two clashing class colours are exempt; any
    other declaration that holds a quality colour still fails the check."""
    templates = _templates()
    templates["page.css"] += ":root { --class-mage-text: #a335ee; }\n"
    assert ("page.css", "a335ee") in _table_leaks(_without_class_clashes(templates))


def test_the_templates_hold_no_slot_name_and_no_colour_code() -> None:
    """§16.3: the JavaScript holds no slot table and no quality table, and the
    stylesheet no quality colour or word; the names and colours come from the
    model and the server's rules."""
    shipped = _shipped()
    names = sorted(set(shipped["slots"].values()))
    assert len(names) == 19 and "Main Hand" in names and len(shipped["quality"]) >= 9
    templates = _templates()
    # M18-04: two of WoW's class colours (COMPANION.md: Shaman 0070DD,
    # Priest FFFFFF) are also quality colours, and the home's primary button
    # says "Back up now", which reads as the Back slot. Neither is the gear
    # table. Exactly those two declarations and that one label are taken
    # out before the check, and nothing else is.
    templates = _without_class_clashes(templates)
    assert _table_leaks(templates) == []


@pytest.mark.parametrize(
    ("added", "leak"),
    [
        (".gear-name.epic { color: #a335ee; }", "a335ee"),
        (".gear-name.x { color: #A335EE; }", "a335ee"),
        (".quality-epic { font-weight: bold; }", "Epic"),
        ("[data-quality='Legendary'] { border: 0; }", "Legendary"),
        (".wow-token { border: 0; }", "WoW Token"),
        ("--other: #ffffff;", "ffffff"),
    ],
)
def test_constructed_stylesheet_quality_colour_or_word_is_caught(added: str, leak: str) -> None:
    """M13-72: a colour or a quality word added to `page.css` fails the
    check above; since M16-52 no declaration is exempt."""
    templates = _templates()
    templates["page.css"] += "\n" + added + "\n"
    assert ("page.css", leak) in _table_leaks(templates)


def test_the_colour_rules_are_made_from_the_shipped_table(server: Any) -> None:
    body = _page(server).body.decode("utf-8")
    styles = _inline(body, "style")
    assert len(styles) == 1
    style = styles[0]
    assert style.startswith(_templates()["page.css"])
    table = gear.shipped_slot_table()
    rules = dict(
        re.findall(r"\.gear-name\.(colour-[0-9a-z_]+) \{ color: #([0-9a-f]{6}); \}", style)
    )
    expected = {}
    for code in table.quality:
        rgb = gear.colour_rgb(code, table)
        if rgb is not None:
            # COMPANION.md's colour for the quality word, else the table's (M18-05).
            expected[gear.colour_class(code)] = ui._QUALITY_COLOURS.get(table.quality[code], rgb)
    assert rules == expected
    assert rules["colour-niq4_"] == rules["colour-ffa335ee"] == "b970f7"  # Epic
    assert rules["colour-niq3_"] == "4da3ff" and rules["colour-niq2_"] == "3ddc68"
    # The same colours for an item named in a sentence (What changed).
    sentence = dict(
        re.findall(r"\.item-name\.(colour-[0-9a-z_]+) \{ color: #([0-9a-f]{6}); \}", style)
    )
    assert sentence == rules
    assert "colour-niq8_" not in rules  # WoW Token: no hex code in the table
    # Every colour the captures hold has a rule.
    for code in ("nIQ0:", "nIQ1:", "nIQ2:"):
        assert gear.colour_class(code) in rules, code


def test_the_colour_rules_read_on_the_gear_backing() -> None:
    """Since M18-05 the names are body text (15 px), in COMPANION.md's
    quality colours, so each needs 4.5:1 (WCAG AA) on the gear row's own
    dark backing and, named in What changed, on the card's surface. The
    backing is `var(--gear-ground)` (M16-52), declared under `:root` and in
    no scheme block, so it is the same in both."""
    css = first_stage._css()
    row = re.search(r"\.gear-row \{([^}]*)\}", css)
    assert row is not None
    ground = re.search(r"background:\s*var\((--[\w-]+)\)\s*;", row.group(1))
    assert ground is not None and ground.group(1) == "--gear-ground"
    root = first_stage._root_vars(css)
    backing = root.get("--gear-ground", "")
    assert re.fullmatch(r"#[0-9a-fA-F]{6}", backing), backing
    assert css.count("--gear-ground:") == 1, "the gear backing is one colour in every scheme"
    surface = root.get("--surface", "")
    assert re.fullmatch(r"#[0-9a-fA-F]{6}", surface), surface
    style = ui._colour_rules()
    colours = set(re.findall(r"color: #([0-9a-f]{6});", style))
    assert colours
    for rgb in colours:
        for ground_colour in (backing, surface):
            ratio = first_stage._contrast("#" + rgb, ground_colour)
            assert ratio >= 4.5, (rgb, ground_colour, round(ratio, 2))


# ─── the colour helpers ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("code", "name"),
    [
        ("nIQ2:", "colour-niq2_"),
        ("ff1EFF00", "colour-ff1eff00"),
        ("nIQ2", "colour-niq2"),
        ("n|IQ2:", None),
        ("", None),
        ("x" * 17, None),
    ],
    ids=[
        "named",
        "hex-mixed-case",
        "no-colon",
        "constructed-bar",
        "constructed-empty",
        "constructed-long",
    ],
)
def test_colour_class(code: str, name: str | None) -> None:
    assert gear.colour_class(code) == name


def test_colour_rgb_from_the_table() -> None:
    table = gear.shipped_slot_table()
    assert gear.colour_rgb("nIQ2:", table) == "1eff00"
    assert gear.colour_rgb("NIQ3:", table) == "0070dd"  # case folded, as quality_word does
    assert gear.colour_rgb("FFA335EE", table) == "a335ee"
    assert gear.colour_rgb("ff123456", table) == "123456"  # a hex code is its own colour
    assert gear.colour_rgb("nIQ8:", table) is None  # WoW Token
    assert gear.colour_rgb("nIQ99:", table) is None
    mine = gear.parse_slot_table('[quality]\n"nIQ2:" = "Rare"\n', table)
    assert gear.colour_rgb("nIQ2:", mine) == "0070dd"
