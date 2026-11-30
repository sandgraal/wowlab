"""Backups' Undo the last change (M22-07): it opens the Commands tab on
`undo` and runs nothing; the plan and Confirm are that tab's, unchanged.

Driven under Node with the harness of `test_ui_account.py`, fed what the real
CLI printed through the real server, on that module's two captures side by
side (`constructed`, L8). Constructed too, as labelled: a command list with
`undo` taken out, as a server that did not offer it would send. Nothing
reads or writes a real install.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import test_ui_account as hub_tab
import test_ui_explorer as first_stage

both = hub_tab.both
home = hub_tab.home
server = hub_tab.server
no_env_flavor = hub_tab.no_env_flavor

_STEPS = r"""
      } else if (step.undo_click !== undefined) {
        const before = requests.length;
        ids["sec-backups"].fire("click"); await tick();
        const disabled = ids["backup-undo"].disabled;
        ids["backup-undo"].fire("click"); await tick();
        const active = documentStub.activeElement;
        out.steps.push({ newRequests: requests.slice(before), disabled: disabled,
          backupsHidden: ids["backups-view"].hidden, commandsHidden: ids["commands-view"].hidden,
          title: ids.title.textContent, runText: ids.run.textContent,
          status: ids["backup-status"].textContent, statusRole: ids["backup-status"].getAttribute("role"),
          active: active ? active.id : null });
"""

_ANCHOR = hub_tab._ANCHOR
_HUB_HARNESS = hub_tab._harness


def _harness() -> str:
    text = _HUB_HARNESS()
    assert text.count(_ANCHOR) == 1
    return text.replace(_ANCHOR, _STEPS.lstrip("\n") + _ANCHOR, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = hub_tab._harness
    hub_tab._harness = _harness
    try:
        return hub_tab._drive(folder, scenario)
    finally:
        hub_tab._harness = original


def test_undo_opens_the_commands_tab_on_undo_and_runs_nothing_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = hub_tab._scenario(server, [{"undo_click": True}])
    out = _drive(tmp_path / "node", scenario)
    [clicked] = out["steps"]
    assert clicked["disabled"] is False
    assert clicked["newRequests"] == [], "opening the plan's form runs nothing"
    assert clicked["backupsHidden"] is True and clicked["commandsHidden"] is False
    assert clicked["title"] == "wowlab undo"
    # The confirm step's own button: the plan comes first, as for any change.
    assert clicked["runText"] == "Show the plan"
    assert clicked["active"] == "run"


def test_undo_not_offered_says_to_use_a_terminal_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = hub_tab._scenario(server, [{"undo_click": True}])
    commands = scenario["commands"]["commands"]
    commands[:] = [c for c in commands if c["path"] != ["undo"]]
    out = _drive(tmp_path / "node", scenario)
    [clicked] = out["steps"]
    assert clicked["newRequests"] == []
    assert clicked["backupsHidden"] is False and clicked["commandsHidden"] is True
    assert clicked["status"] == "This page does not offer undo: run wowlab undo in a terminal."
    assert clicked["statusRole"] == "alert"


def test_the_undo_button_is_in_the_backup_panel_and_opens_a_form_only() -> None:
    html = (first_stage._TEMPLATES / "page.html").read_text(encoding="utf-8")
    panel = html[
        html.index('<div id="backup" ') : html.index(
            "</div>\n<details", html.index('<div id="backup" ')
        )
    ]
    assert re.search(
        r'<button id="backup-undo" class="backup-undo" type="button" disabled title="[^"]+">',
        panel,
    )
    assert ">Undo the last change…</button>" in panel
    script = (first_stage._TEMPLATES / "page.js").read_text(encoding="utf-8")
    start = script.index("  function undoLastChange() {")
    body = script[start : script.index("\n  }\n", start)]
    # It finds the form's button and fills nothing: no run, token or write of its own.
    assert 'b.textContent === "undo"' in body
    for word in ("runJson", "postRun", "confirm", "fetch(", "innerHTML", ".value ="):
        assert word not in body, word
