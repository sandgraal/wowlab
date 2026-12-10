"""Keybinds: the coach's findings, a copied layout, macros on no bar and the
cheat sheet (M25-44, docs/LAB_PLAN.md §16.5 F5).

The coach's findings (`binds coach --json`) are listed under the map, the
keys they name are marked on it, and each finding with a fix has a Fix
button that adds the fix's changes to Your changes; the check, the plan and
Confirm of M25-19 do the rest, with the proposal as text, never a file.
"Copy their keys" reads another character's `char binds` and adds one change
per key that differs. "Macros on no action bar" lists the macros `char
macros` marks `on_no_bar`, each with Remove. The cheat sheet lays the keys
out one table a layer, and prints alone.

The install and the harness are `test_ui_keybinds.py`'s: the captured
launch-client tree (`fixtures/macos-70888/` with the real schema-5 record of
`fixtures/macos-71139/`) copied into `tmp_path`, the page driven under Node
with the stand-in DOM, every run through the real server to the real CLI.
Inputs labelled `constructed` change that copy: a combat log in the real
log's format-22 layout with the capture's own caster, keys added to the
record's bindings section, a second character folder made from the first,
and a macro added to the character's macros file. Nothing reads or writes a
real install.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import test_ui_character as char_tab
import test_ui_codex as codex_page
import test_ui_keybinds as kbt
from _browser import no_browser
from test_bindscoach_layout import _sole
from test_cli_proposal_apply import ACCOUNT_MACROS, CHAR_BINDS, CHAR_DIR, CHAR_MACROS, CHAR_RECORD
from test_ui_explorer import _node, _page_ids
from test_ui_keybinds import COACH, FIX, PARAMS, Keys, _bodies, _plans_then_confirms, _proposal
from test_ui_keybinds import keys as keys  # the fixture

_TEMPLATES = kbt._TEMPLATES
# The real server over the captured install, for the browser print test (M25-39).
server = codex_page.server
install = codex_page.install
home = codex_page.home

# ─── the harness: test_ui_keybinds.py's, with these parts read too ───────────

_VIEW = r"""
let printed = 0;
ctx.window.print = () => { printed += 1; };
function kb44View() {
  const t = (id) => ids[id].textContent;
  const findings = ids["kb-findings"];
  const keyButtons = [...ids["kb-map"].all(), ...ids["kb-other"].all()]
    .filter((e) => e.tagName === "button" && has(e, "kb-key"));
  const sheet = ids["kb-sheet-body"].all().filter((e) => e.tagName === "table");
  return {
    said: t("kb-findings-said"), saidError: has(ids["kb-findings-said"], "error"),
    heads: findings.all().filter((e) => e.tagName === "h4").map((e) => e.textContent),
    items: findings.all().filter((e) => e.tagName === "li").map((e) => e.textContent),
    fixes: findings.all().filter((e) => e.tagName === "button").map((b) => ({ label: b.getAttribute("aria-label"), on: !b.disabled })),
    flagged: keyButtons.filter((b) => has(b, "kb-flagged")).map((b) => ({ key: b.dataset.key, label: b.getAttribute("aria-label") })),
    unusedHidden: ids["kb-unused"].hidden,
    unused: ids["kb-unused"].all().filter((e) => e.tagName === "h4" || e.tagName === "li").map((e) => e.textContent),
    unusedOn: ids["kb-unused"].all().filter((e) => e.tagName === "button").map((b) => !b.disabled),
    copyFrom: Array.from(ids["kb-copy-from"].options, (o) => o.textContent),
    copyOn: !ids["kb-copy"].disabled && !ids["kb-copy-from"].disabled,
    sheetOn: !ids["kb-sheet-show"].disabled, sheetHidden: ids["kb-sheet"].hidden,
    sheetExpanded: ids["kb-sheet-show"].getAttribute("aria-expanded"),
    sheetTitle: t("kb-sheet-title"), sheetNote: t("kb-sheet-note"),
    sheet: sheet.map((tb) => ({ caption: tb.children[0].textContent,
      rows: tb.all().filter((e) => e.tagName === "tr").map((r) => r.children.map((c) => c.textContent)) })),
    printed: printed,
    coachOn: !ids["kb-coach-ask"].disabled,
  };
}
// test_ui_keybinds.py's settle gives up after about 60 s with a run still in
// flight; a pick here makes one more run (`binds coach`, with a combat log to
// read), and under a loaded machine the steps after it then read a view that
// is still filling (the review of 2026-12-07 saw the sheet tests fail once
// under -n 2). This one waits up to 4 minutes (inside the 300 s the Node run
// is given), and until the page has been
// quiet for three ticks in a row.
settle = async () => {
  let quiet = 0;
  for (let i = 0; i < 12000 && quiet < 3; i++) {
    await tick();
    quiet = inflight === 0 ? quiet + 1 : 0;
    if (quiet < 3) await new Promise((r) => setTimeout(r, 20));
  }
};
// Every step of test_ui_keybinds.py's reads these parts too.
const kbViewM2519 = kbView;
kbView = () => Object.assign(kbViewM2519(), kb44View());
"""

_STEPS = r"""
      } else if (step.kb44_fix !== undefined) {
        const before = requests.length;
        const fixes = ids["kb-findings"].all().filter((e) => e.tagName === "button");
        const button = fixes[step.kb44_fix];
        if (!button) { out.steps.push({ missing: "fix " + step.kb44_fix }); continue; }
        button.fire("click"); await settle();
        out.steps.push(Object.assign(kbView(), kb44View(), { newRequests: requests.slice(before) }));
      } else if (step.kb44_unused !== undefined) {
        const before = requests.length;
        const button = ids["kb-unused"].all().filter((e) => e.tagName === "button")[step.kb44_unused];
        if (!button) { out.steps.push({ missing: "unused " + step.kb44_unused }); continue; }
        button.fire("click"); await settle();
        out.steps.push(Object.assign(kbView(), kb44View(), { newRequests: requests.slice(before) }));
      } else if (step.kb44_copy !== undefined) {
        const before = requests.length;
        const picker = ids["kb-copy-from"];
        const option = Array.from(picker.options).find((o) => o.textContent === step.kb44_copy);
        if (!option) { out.steps.push({ missing: "copy " + step.kb44_copy }); continue; }
        picker.value = option.value;
        ids["kb-copy"].fire("click"); await settle();
        out.steps.push(Object.assign(kbView(), kb44View(), { newRequests: requests.slice(before) }));
      } else if (step.kb44_click !== undefined) {
        const before = requests.length;
        ids[step.kb44_click].fire("click"); await settle();
        out.steps.push(Object.assign(kbView(), kb44View(), { newRequests: requests.slice(before) }));
      } else if (step.kb_tab !== undefined && step.kb44) {
        const before = requests.length;
        ids["sec-keybinds"].fire("click"); await settle();
        out.steps.push(Object.assign(kbView(), kb44View(), { newRequests: requests.slice(before) }));
"""


def _harness() -> str:
    text = kbt._harness()
    text = text.replace(char_tab._VIEW_ANCHOR, _VIEW + char_tab._VIEW_ANCHOR, 1)
    # Before test_ui_keybinds.py's steps, so `kb_tab` with `kb44` is read here.
    first = "      } else if (step.kb_tab !== undefined) {\n"
    assert text.count(first) == 1
    return text.replace(first, _STEPS.lstrip("\n") + first, 1)


def _drive(
    keys: Keys, folder: Path, steps: list[dict[str, Any]], *, ask: bool = True
) -> dict[str, Any]:
    """Open Keybinds, then (with `ask`) press Ask the coach, then `steps`.
    With `ask`, the first step returned is the view after the coach's run,
    and opening the view is checked to have run no coach."""
    folder.mkdir(parents=True, exist_ok=True)
    scenario = {
        "ids": _page_ids(),
        "sep": os.sep,
        "commands": {"commands": kbt._commands(keys.server), "home": "", "sep": os.sep},
        "first_flavor": kbt.FLAVOR,
        "trees": {},
        "explains": {},
        "runs": [],
        "held": [],
        "steps": [
            {"kb_tab": True, "kb44": True},
            *([{"kb44_click": "kb-coach-ask"}] if ask else []),
            *steps,
        ],
        "kb_server": f"http://127.0.0.1:{keys.server.port}",
        "kb_token": keys.server.token,
    }
    harness = folder / "m25-44-harness.js"
    harness.write_text(_harness(), encoding="utf-8")
    data = folder / "m25-44-scenario.json"
    data.write_text(json.dumps(scenario), encoding="utf-8")
    done = subprocess.run(
        [_node(), str(harness), str(_TEMPLATES / "page.js"), str(data)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    out: dict[str, Any] = json.loads(done.stdout)
    assert "error" not in out, out["error"]
    assert not out["traps"], out["traps"]
    assert not [s for s in out["steps"] if "missing" in s], out["steps"]
    if ask:
        opened, asked = out["steps"][0], out["steps"][1]
        assert not [b for b in _bodies(opened) if b["command"] == COACH]
        assert opened["coachOn"] is True
        assert [b for b in _bodies(asked) if b["command"] == COACH] == [
            {"command": COACH, "params": PARAMS}
        ]
        out["steps"] = out["steps"][1:]
    return out


# ─── constructed inputs on the copied install ────────────────────────────────

# The capture's own caster, as its real logs name it (fixtures/macos-71139/).
CASTER = 'Player-9999-00000001,"Sandgraal-Rizzen-Roleplay PvP-US",0x511,0x80000000'
HEADER = (
    "8/2/2027 12:39:29.464-6  COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,"
    "BUILD_VERSION,1.60.1,PROJECT_ID,18"
)


def _cast(spell_id: int, name: str) -> str:
    """One constructed cast in the real log's format-22 layout."""
    return (
        f"8/2/2027 13:14:56.129-6  SPELL_CAST_SUCCESS,{CASTER},"
        f'Creature-0-14-0-15-2408-0000000009,"Snapjaw",0x10a28,0x80000000,{spell_id},"{name}",'
        "0x20,Player-9999-00000001,0000000000000000,776,1161,204,141,534,0,0,0,0,1181,1327,0,"
        "-303.21,-1079.42,1424,4.8881,28"
    )


def _put_log(flavor: Path, *lines: str) -> None:
    logs = flavor / "Logs"
    logs.mkdir(exist_ok=True)
    text = "".join(f"{line}\r\n" for line in (HEADER, *lines))
    (logs / "WoWCombatLog-080327_000000.txt").write_bytes(text.encode("utf-8"))


def _add_keys(record: Path, command: str, *keys: str) -> None:
    """Keys added to one command of the record's bindings section."""
    data = record.read_bytes()
    nl = b"\r\n" if b"\r\n" in data else b"\n"
    head = b'["command"] = "' + command.encode() + b'",' + nl + b'["keys"] = {' + nl
    assert data.count(head) == 1, command
    added = b"".join(b'"' + k.encode() + b'",' + nl for k in keys)
    record.write_bytes(data.replace(head, head + added, 1))


# ─── the findings from the log, with a fix through the confirm step ──────────


def test_constructed_log_findings_are_on_the_map_and_a_fix_confirms(
    keys: Keys, tmp_path: Path
) -> None:
    """Life Tap sits on slot 7, key 7 (cost 4, high in the shipped table);
    Unending Breath on slot 53, which no key reaches."""
    _put_log(
        keys.flavor,
        *[_cast(1456, "Life Tap")] * 10,
        *[_cast(1088, "Shadow Bolt")] * 10,
        _cast(5697, "Unending Breath"),
    )
    before = (keys.flavor / CHAR_BINDS).read_bytes()
    out = _drive(
        keys,
        tmp_path / "node",
        [{"kb44_fix": 0}, {"kb_click": "kb-review"}, {"kb_click": "kb-confirm"}],
    )
    tab, fixed, planned, confirmed = out["steps"]
    assert [b for b in _bodies(tab) if b["command"] == COACH] == [
        {"command": COACH, "params": PARAMS}
    ]
    assert tab["heads"] == [
        "Cast often, on a hard reach: 1",
        "Cast with no key: 1",
        "Not judged: 1",
    ]
    often, unbound, why = tab["items"]
    assert often == (
        "Life Tap: 10 casts (48%), on 7 (cost 4)FixFix: move it to BUTTON4 (cost 1) and unbind 7"
    )
    assert unbound.startswith("Unending Breath: 1 cast, on action slot(s) no key reaches")
    assert unbound.endswith(
        "No fix here: no key reaches its action button, and a change can only move a button "
        "that already has a key: give that button a key once in the game's Key Bindings, then "
        "move it"
    )
    assert why.startswith("withheld: the log has 21 of your casts")
    assert tab["fixes"] == [{"label": "Fix: move it to BUTTON4 (cost 1) and unbind 7", "on": True}]
    assert tab["said"] == (
        "2 findings, from the keys the game saved at the last logout and "
        "Logs/WoWCombatLog-080327_000000.txt. A change you confirm here shows in the findings "
        "after your next logout."
    )
    # The key the finding names is marked on the map, and says why.
    assert tab["flagged"] == [
        {"key": "7", "label": "7: spell, Life Tap; the coach: Cast often, on a hard reach"}
    ]
    # Fix adds its changes; nothing runs until the plan.
    assert fixed["changes"] == [
        "Bind BUTTON4 to Action Button 7 (Action Bar) (ACTIONBUTTON7)",
        "Unbind 7",
    ]
    assert fixed["act"] == "Added to your changes: move it to BUTTON4 (cost 1) and unbind 7."
    assert _bodies(fixed) == []
    text = _proposal(
        {"op": "bind", "key": "BUTTON4", "command": "ACTIONBUTTON7"}, {"op": "unbind", "key": "7"}
    )
    _plans_then_confirms(keys, planned, confirmed, COACH, text)
    after = (keys.flavor / CHAR_BINDS).read_bytes()
    assert after != before and b"bind BUTTON4 ACTIONBUTTON7\r\n" in after
    assert b"bind 7 NONE\r\n" in after


# ─── the layout findings, each with its fix ──────────────────────────────────


def test_constructed_duplicate_movement_and_modifier_findings_each_fix(
    keys: Keys, tmp_path: Path
) -> None:
    """Keys added to the record's bindings: V on the button 5 is on (a
    duplicate), SHIFT-W on Action Bar 2's first button (W moves forward; Q
    holds that button too) and CTRL-SHIFT-1 on the button 8 is on (two
    modifiers). Each added key also puts its button on two keys."""
    record = keys.flavor / CHAR_RECORD
    _add_keys(record, "ACTIONBUTTON5", "V")
    _add_keys(record, "MULTIACTIONBAR1BUTTON1", "SHIFT-W")
    _add_keys(record, "ACTIONBUTTON8", "CTRL-SHIFT-1")
    out = _drive(
        keys,
        tmp_path / "node",
        [{"kb44_fix": 0}, {"kb44_fix": 3}, {"kb44_fix": 4}, {"kb_click": "kb-review"}],
    )
    tab, dup, move, over, planned = out["steps"]
    assert tab["heads"] == [
        "One button on more than one key: 3",
        "On a modifier with a movement key: 1",
        "On two or more modifiers: 1",
        "Not judged: 1",
    ]
    tail = "; one is enough unless you mean to press it from each"
    assert tab["items"][:5] == [
        f"Action Button 5 (Action Bar) (ACTIONBUTTON5): on 2 keys (5, V){tail}"
        "FixFix: keep 5 and unbind V; if you press it from each, leave it",
        # The key kept is not itself a finding, though it costs more.
        f"Action Button 8 (Action Bar) (ACTIONBUTTON8): on 2 keys (CTRL-SHIFT-1, 8){tail}"
        "FixFix: keep 8 and unbind CTRL-SHIFT-1; if you press it from each, leave it",
        f"Action Bar 2 Button 1 (MULTIACTIONBAR1BUTTON1): on 2 keys (Q, SHIFT-W){tail}"
        "FixFix: keep Q and unbind SHIFT-W; if you press it from each, leave it",
        # Each button keeps a key that is no finding (Q, 8): the fix unbinds
        # the bad key only, since a move would leave the button on two keys.
        "SHIFT-W: Action Bar 2 Button 1 (MULTIACTIONBAR1BUTTON1), with Shift held, W presses "
        "this instead of Move ForwardFixFix: unbind SHIFT-W; Action Bar 2 Button 1 stays on Q",
        "CTRL-SHIFT-1 (cost 4): Action Button 8 (Action Bar) (ACTIONBUTTON8), needs 2 "
        "modifiers held at once (Ctrl+Shift)FixFix: unbind CTRL-SHIFT-1; Action Button 8 stays "
        "on 8",
    ]
    assert [f["on"] for f in tab["fixes"]] == [True] * 5
    flagged = {f["key"]: f["label"] for f in tab["flagged"]}
    assert set(flagged) == {"5", "V", "8", "Q", "CTRL-SHIFT-1"}  # SHIFT-W: the Shift layer
    assert flagged["V"].endswith("; the coach: One button on more than one key")
    assert flagged["CTRL-SHIFT-1"].endswith(
        "; the coach: One button on more than one key, On two or more modifiers"
    )
    assert dup["changes"] == ["Unbind V"]
    assert move["changes"] == ["Unbind V", "Unbind SHIFT-W"]
    assert over["changes"] == ["Unbind V", "Unbind SHIFT-W", "Unbind CTRL-SHIFT-1"]
    check, plan = _bodies(planned)
    text = _proposal(
        {"op": "unbind", "key": "V"},
        {"op": "unbind", "key": "SHIFT-W"},
        {"op": "unbind", "key": "CTRL-SHIFT-1"},
    )
    assert check == {"command": kbt.CHECK, "params": {"text": text, **PARAMS}}
    assert plan == {"command": COACH, "params": {"proposal_text": text, **PARAMS}}
    assert planned["confirm"]["buttonHidden"] is False


def test_constructed_a_fix_onto_a_key_taken_since_is_refused(keys: Keys, tmp_path: Path) -> None:
    """SHIFT-W made Action Bar 2's only key in the record (constructed), so
    the movement fix moves the button, to BUTTON4 (Q, free in the record, is
    bound in the game's bindings file); binding BUTTON4 by hand first makes
    the fix refuse rather than replace it."""
    record = keys.flavor / CHAR_RECORD
    record.write_bytes(_sole(record.read_bytes(), "MULTIACTIONBAR1BUTTON1", "SHIFT-W"))
    out = _drive(
        keys,
        tmp_path / "node",
        [
            {"kb_key": "BUTTON4"},
            {"kb_set": "kb-command", "value": "JUMP"},
            {"kb_click": "kb-bind"},
            {"kb44_fix": 0},
        ],
    )
    tab, refused = out["steps"][0], out["steps"][-1]
    assert tab["fixes"][0]["label"] == "Fix: move it to BUTTON4 (cost 1) and unbind SHIFT-W"
    assert refused["changes"] == ["Bind BUTTON4 to Jump (Movement Keys) (JUMP)"]
    assert refused["act"] == (
        "BUTTON4 has Jump (Movement Keys) (JUMP) on it now, so this fix would replace it: pick "
        "a key on the map instead."
    )


def test_with_no_log_the_panel_says_what_was_not_judged(keys: Keys, tmp_path: Path) -> None:
    """The captured tree has no combat log: the log's findings are not
    judged, and the record's layout has none; nothing is marked."""
    out = _drive(keys, tmp_path / "node", [])
    (tab,) = out["steps"]
    assert tab["fixes"] == [] and tab["flagged"] == []
    assert tab["heads"] == ["Not judged: 1"]
    assert tab["items"][0].startswith("no combat log under Logs/")
    assert tab["said"] == (
        "Nothing found, from the keys the game saved at the last logout. A change you confirm "
        "here shows in the findings after your next logout."
    )
    assert tab["saidError"] is False


# ─── copy another character's keys ───────────────────────────────────────────

OTHER = "Zzcopy-Rizzen"  # constructed: a folder made from the captured one


def test_constructed_copy_another_characters_keys_builds_the_proposal(
    keys: Keys, tmp_path: Path
) -> None:
    other = keys.flavor / CHAR_DIR.replace("Sandgraal-Rizzen", OTHER)
    shutil.copytree(keys.flavor / CHAR_DIR, other)
    binds = other / "bindings-cache.wtf"
    data = binds.read_bytes()
    assert data.count(b"bind Q MULTIACTIONBAR1BUTTON1\r\n") == 1
    data = data.replace(b"bind Q MULTIACTIONBAR1BUTTON1\r\n", b"bind Q ACTIONBUTTON5\r\n")
    # A key on an addon's command this character's record does not list.
    data += b"bind V MULTIACTIONBAR1BUTTON2\r\nbind K SOMEADDON_TOGGLE\r\n"
    binds.write_bytes(data)
    # This character's key on an addon's command, which the other has no
    # line for: a copy leaves it alone rather than unbinding it.
    mine = keys.flavor / CHAR_BINDS
    mine.write_bytes(mine.read_bytes() + b"bind NUMPAD9 SOMEBAR_BUTTON9\r\n")
    before = mine.read_bytes()
    out = _drive(
        keys,
        tmp_path / "node",
        [{"kb44_copy": OTHER}, {"kb_click": "kb-review"}, {"kb_click": "kb-confirm"}],
    )
    tab, copied, planned, confirmed = out["steps"]
    assert tab["copyFrom"] == [OTHER] and tab["copyOn"] is True
    assert [b["command"] for b in _bodies(copied)] == [["char", "binds"]]
    assert _bodies(copied)[0]["params"] == {
        "character": f"1/{OTHER}",
        "account": PARAMS["account"],
        "flavor": PARAMS["flavor"],
    }
    assert copied["changes"] == [
        "Bind Q to Action Button 5 (Action Bar) (ACTIONBUTTON5)",
        "Bind V to Action Bar 2 Button 2 (MULTIACTIONBAR1BUTTON2)",
    ]
    assert copied["act"] == (
        f"Copied 2 key changes from {OTHER} into Your changes. A key goes to the same action "
        "button; what is on each button stays this character's. 1 key of "
        f"{OTHER} left as it is here: this character's record lists no key for its "
        "command. 1 key here runs an addon's or a click command and was left as it is."
    )
    text = _proposal(
        {"op": "bind", "key": "Q", "command": "ACTIONBUTTON5"},
        {"op": "bind", "key": "V", "command": "MULTIACTIONBAR1BUTTON2"},
    )
    _plans_then_confirms(keys, planned, confirmed, COACH, text)
    after = (keys.flavor / CHAR_BINDS).read_bytes()
    assert after.replace(b"bind Q ACTIONBUTTON5\r\n", b"bind Q MULTIACTIONBAR1BUTTON1\r\n") == (
        before + b"bind V MULTIACTIONBAR1BUTTON2\r\n"
    )


def test_copy_is_offered_only_with_another_character(keys: Keys, tmp_path: Path) -> None:
    out = _drive(keys, tmp_path / "node", [])
    (tab,) = out["steps"]
    assert tab["copyFrom"] == [] and tab["copyOn"] is False


# ─── macros on no action bar ─────────────────────────────────────────────────


def test_constructed_a_macro_on_no_bar_is_listed_and_removed(keys: Keys, tmp_path: Path) -> None:
    """A macro the record stores (index 124, "Corruption"), added to the
    character's macros file: no slot holds its index."""
    macros = keys.flavor / CHAR_MACROS
    added = (
        b'VER 3 0100000000000099 "Corruption" "134400"\r\n'
        b"#showtooltip\r\n/cast [@mouseover,harm,nodead][] Corruption\r\nEND\r\n"
    )
    before = macros.read_bytes()
    macros.write_bytes(before + added)
    out = _drive(
        keys,
        tmp_path / "node",
        [{"kb44_unused": 0}, {"kb_click": "kb-review"}, {"kb_click": "kb-confirm"}],
    )
    tab, removed, planned, confirmed = out["steps"]
    assert tab["unusedHidden"] is False
    assert tab["unused"] == ["Macros on no action bar: 1", "Character macro “Corruption”Remove"]
    assert tab["unusedOn"] == [True]
    assert removed["changes"] == ["Remove the character macro “Corruption”"]
    assert removed["unusedOn"] == [False]
    text = _proposal({"op": "macro remove", "scope": "character", "id": "0100000000000099"})
    _plans_then_confirms(keys, planned, confirmed, FIX, text)
    assert macros.read_bytes() == before
    assert confirmed["unusedHidden"] is True


def test_no_macro_on_no_bar_hides_the_list(keys: Keys, tmp_path: Path) -> None:
    """The captured macros match none the record stores, so none is judged
    to be on no bar, and nothing is listed."""
    out = _drive(keys, tmp_path / "node", [])
    (tab,) = out["steps"]
    assert tab["unusedHidden"] is True and tab["unused"] == []


# ─── the cheat sheet ─────────────────────────────────────────────────────────


def test_the_cheat_sheet_lays_out_each_layer_and_prints(keys: Keys, tmp_path: Path) -> None:
    out = _drive(
        keys,
        tmp_path / "node",
        [
            {"kb44_click": "kb-sheet-show"},
            {"kb44_click": "kb-sheet-print"},
            {"kb44_click": "kb-sheet-close"},
        ],
    )
    tab, shown, printed, closed = out["steps"]
    assert tab["sheetOn"] is True and tab["sheetHidden"] is True
    assert shown["sheetHidden"] is False and shown["sheetExpanded"] == "true"
    assert shown["sheetTitle"] == "Keys of Sandgraal-Rizzen"
    assert shown["sheetNote"] == "The keys as the game's files have them, saved at the last logout."
    tables = {t["caption"]: t["rows"] for t in shown["sheet"]}
    assert list(tables) == ["No modifier", "Shift", "Ctrl", "Alt", "More than one modifier"]
    # In the drawing's order: Esc first, the number row, then Q.
    assert tables["No modifier"][0] == ["Esc", "Toggle Game Menu"]
    assert ["Q", "Curse of Exhaustion"] in tables["No modifier"]
    assert ["Middle button", "Drain Life"] in tables["No modifier"]
    assert ["Q", "Curse of Tongues"] in tables["Shift"]
    assert tables["Alt"] == [["I", "ITEMTREE_OPEN"], ["Z", "Toggle User Interface"]]
    # By the key under the modifiers, in the drawing's order.
    assert [r[0] for r in tables["More than one modifier"]] == [
        "CTRL-SHIFT-TAB",
        "CTRL-SHIFT-PAGEDOWN",
    ]
    # A cleared key (NONE) is not on the sheet.
    assert not any(r[0] == "+" for r in tables["No modifier"])
    assert printed["printed"] == 1
    assert closed["sheetHidden"] is True and closed["sheetExpanded"] == "false"


def test_the_sheet_says_unconfirmed_changes_are_not_on_it(keys: Keys, tmp_path: Path) -> None:
    out = _drive(
        keys,
        tmp_path / "node",
        [{"kb_key": "Q"}, {"kb_click": "kb-unbind"}, {"kb44_click": "kb-sheet-show"}],
    )
    shown = out["steps"][-1]
    assert shown["sheetNote"] == (
        "The keys as the game's files have them, saved at the last logout; your changes are "
        "not on it until you confirm them."
    )
    assert ["Q", "Curse of Exhaustion"] in shown["sheet"][0]["rows"]


def test_the_print_rules_print_the_sheet_alone() -> None:
    css = (_TEMPLATES / "page.css").read_text(encoding="utf-8")
    rules = css[css.index("@media print {") :]
    # M25-39: the codex, when open, prints instead; the sheet's own rule
    # outweighs the one that hides the rest (its browser test is below).
    assert (
        "body:not(:has(#codex-view:not([hidden]))):has(#kb-sheet:not([hidden])) * "
        "{ visibility: hidden; }"
    ) in rules
    assert (
        "html body:not(:has(#codex-view:not([hidden]))) #kb-sheet:not([hidden]),\n"
        "  html body:not(:has(#codex-view:not([hidden]))) #kb-sheet:not([hidden]) * "
        "{ visibility: visible; }"
    ) in rules


_PRINT_JS = r"""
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
    await page.click("#sec-keybinds");
    await page.waitForSelector("#kb-sheet-show:not([disabled])", { timeout: 60000 });
    await page.click("#kb-sheet-show");
    await page.waitForSelector("#kb-sheet:not([hidden])", { timeout: 60000 });
    await page.emulateMedia({ media: "print" });
    for (const [format, inches] of [["A4", 210 / 25.4], ["Letter", 8.5]]) {
      await page.setViewportSize({ width: Math.floor((inches - 0.8) * 96), height: 1000 });
      res[format] = await page.evaluate(() => {
        const vis = (sel) => {
          const e = document.querySelector(sel);
          return e ? getComputedStyle(e).visibility : null;
        };
        const cells = Array.from(document.querySelectorAll("#kb-sheet .kb-sheet-table td"));
        return {
          title: vis("#kb-sheet-title"),
          sheet: vis("#kb-sheet"),
          cells: cells.length,
          cellsShown: cells.filter((c) => getComputedStyle(c).visibility === "visible").length,
          banner: vis("header.banner"),
          buttons: getComputedStyle(document.querySelector("#kb-sheet .kb-sheet-buttons")).display,
        };
      });
      const pdf = await page.pdf({ format: format });
      res[format].pdf = pdf.slice(0, 5).toString("latin1");
    }
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(res));
})().catch((e) => { console.log(JSON.stringify({ error: String(e && e.stack ? e.stack : e) })); });
"""


def test_the_cheat_sheet_prints_alone_at_a4_and_letter(
    tmp_path: Path, install: Path, server: Any
) -> None:
    """In Chromium through Playwright on the real server over the captured
    install (M25-39 review, after #852): printing with the sheet open shows
    the sheet, its title and its cells, and hides the rest. Skips without
    Playwright unless `WOWLAB_REQUIRE_BROWSER=1`."""
    node = shutil.which("node")
    if node is None:
        no_browser("node is not on PATH")
    script = tmp_path / "m25-39-sheet-print.js"
    script.write_text(_PRINT_JS, encoding="utf-8")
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
    for format in ("A4", "Letter"):
        got = out[format]
        assert got["title"] == "visible" and got["sheet"] == "visible", (format, got)
        assert got["cells"] > 0 and got["cellsShown"] == got["cells"], (format, got)
        assert got["banner"] == "hidden" and got["buttons"] == "none", (format, got)
        assert got["pdf"] == "%PDF-", (format, got)


def test_the_script_names_no_coach_rule() -> None:
    """The page lays out what the coach found; which key is costly or free
    and what counts as a conflict are the report's (§14.5 D3)."""
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    section = script[
        script.index("// ─── Keybinds: the coach's findings, a copied layout") : script.index(
            "// ─── the history panel"
        )
    ]
    for word in ("MOVEFORWARD", "STRAFE", "high-cost", "BUTTON1", "not-on-action-bar", "costs"):
        assert word not in section, word
    assert "apply:" not in section and '"apply"' not in section


@pytest.mark.parametrize("words", ["[verify]", "M25-44", "bindscoach"])
def test_the_new_page_words_hold_no_marker(words: str) -> None:
    html = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    view = html[html.index('<section id="keybinds-view"') : html.index('<section id="crew-view"')]
    assert words not in view


# ─── the domain review of 2026-12-07 ─────────────────────────────────────────


def test_constructed_an_account_macro_on_no_bar_is_listed_without_remove(
    keys: Keys, tmp_path: Path
) -> None:
    """An account macro the record stores (index 2), with another body in
    both (slot 63 shows Fear, which the real body names), written into the
    account's empty macros file: listed, with why, and no Remove."""
    record = keys.flavor / CHAR_RECORD
    body = (
        b'"#showtooltip Fear\\n/stopcasting\\n'
        b'/cast [mod,@focus,harm,nodead][@mouseover,harm,nodead][] Fear\\n"'
    )
    data = record.read_bytes()
    assert data.count(body) == 1
    record.write_bytes(data.replace(body, b'"/sit\\n"'))
    macros = keys.flavor / ACCOUNT_MACROS
    assert macros.read_bytes() == b""
    macros.write_bytes(b'VER 3 0000000000000002 "Fear" "134400"\r\n/sit\r\nEND\r\n')
    out = _drive(keys, tmp_path / "node", [])
    (tab,) = out["steps"]
    assert tab["unused"] == [
        "Macros on no action bar: 1",
        "Account macro “Fear”An account macro is shared by every character of the account; "
        "this only checks this character's bars.",
    ]
    assert tab["unusedOn"] == []


def test_constructed_account_bindings_say_the_changes_reach_every_character(
    keys: Keys, tmp_path: Path
) -> None:
    """The record's binding set made the account's (constructed): a fix says
    its changes go to every character that uses the account's keys."""
    record = keys.flavor / CHAR_RECORD
    data = record.read_bytes()
    nl = b"\r\n" if b"\r\n" in data else b"\n"
    assert data.count(b'["binding_set"] = 2,' + nl) == 1
    record.write_bytes(data.replace(b'["binding_set"] = 2,' + nl, b'["binding_set"] = 1,' + nl))
    _add_keys(record, "MULTIACTIONBAR1BUTTON1", "SHIFT-W")
    out = _drive(keys, tmp_path / "node", [{"kb44_fix": 1}])
    tab, fixed = out["steps"]
    assert tab["inUse"].startswith("Keys as the account's bindings file has them")
    assert fixed["act"] == (
        "Added to your changes: unbind SHIFT-W; Action Bar 2 Button 1 stays on Q. This character "
        "uses the account's key bindings: these changes reach every character of the account "
        "that uses them."
    )


def test_the_sheet_folds_left_and_right_modifiers_and_has_cmd(keys: Keys, tmp_path: Path) -> None:
    """Keys added to the character's file (constructed): META-1, LSHIFT-2
    and RCTRL-3 go to their own modifier's table, CTRL-SHIFT-TAB stays with
    the combinations."""
    mine = keys.flavor / CHAR_BINDS
    mine.write_bytes(
        mine.read_bytes()
        + b"bind META-1 ACTIONBUTTON1\r\nbind LSHIFT-2 ACTIONBUTTON2\r\nbind RCTRL-3 ACTIONBUTTON3\r\n"
    )
    out = _drive(keys, tmp_path / "node", [{"kb44_click": "kb-sheet-show"}])
    tables = {t["caption"]: t["rows"] for t in out["steps"][-1]["sheet"]}
    assert list(tables) == [
        "No modifier",
        "Shift",
        "Ctrl",
        "Alt",
        "Cmd (Meta)",
        "More than one modifier",
    ]
    assert [r[0] for r in tables["Cmd (Meta)"]] == ["1"]
    assert "LSHIFT-2" in [r[0] for r in tables["Shift"]]
    assert "RCTRL-3" in [r[0] for r in tables["Ctrl"]]
    assert [r[0] for r in tables["More than one modifier"]] == [
        "CTRL-SHIFT-TAB",
        "CTRL-SHIFT-PAGEDOWN",
    ]


def test_opening_keybinds_runs_no_coach_until_asked(keys: Keys, tmp_path: Path) -> None:
    """The coach reads a combat log: it runs on Ask the coach, never on a
    pick, and the panel says what it reads until then."""
    out = _drive(keys, tmp_path / "node", [], ask=False)
    (tab,) = out["steps"]
    assert not [b for b in _bodies(tab) if b["command"] == COACH]
    assert tab["coachOn"] is True
    assert tab["heads"] == [] and tab["flagged"] == []
    assert tab["said"] == (
        "The coach reads these keys and your newest combat log with this character's casts."
    )


def test_the_coach_intro_is_the_scripts_one_sentence() -> None:
    """The panel's sentence before Ask the coach is set by the script when a
    pick clears the panel (CI on #852 read an empty one when it lived only
    in the page's markup, which the stand-in DOM does not load): the page
    holds none, and the clear sets it."""
    html = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    assert '<p id="kb-findings-said" class="kb-findings-said"></p>' in html
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    sentence = "The coach reads these keys and your newest combat log with this character's casts."
    assert script.count(sentence) == 1
    clear = script[script.index("function kbClearExtras()") :]
    clear = clear[: clear.index("\n  }\n")]
    assert 'byId("kb-findings-said").textContent = kbCoachIntro();' in clear
