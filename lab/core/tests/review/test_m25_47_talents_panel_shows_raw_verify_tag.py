# Probe from review of m25/47-talents-page; reproduces the Talents panel showing the spec's raw "[verify]" tag to the player.
"""The Character page never shows the spec's "[verify]" tag: the CLI turns
it into "(not yet confirmed)" through `_player_copy`, and
`test_ui_character_page.py` asserts the page's main text never holds it.
Round 2 of M25-47 put "[verify]" into `_TALENTS_CHAR_DIFFERS`, which the
text output passes through `_player_copy` but the Talents panel shows as
it is (`visible(report.loadout_words)`).

Positive control: the same panel drives the real `macos-70058` report,
whose check agrees, and its loadout line holds no "[verify]". The
`constructed` case (L8, boundary) sets the real report's check to
`differs` with the CLI's own sentence for one node.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_ui_talent_panel as panel
from test_ui_explorer import _stdout

from wowlab_core import cli

home = panel.home
server = panel.server
install = panel.install

STEPS = [{"char_tab": True}, {"pick": 0}, {"talent_show": True}]


def _shown(server: Any, tmp_path: Path, edit: Any) -> dict[str, Any]:
    panel._cache_tables()
    printed = _stdout(server, panel.TALENTS, panel._params())
    report = json.loads(printed)
    edit(report)
    scenario = panel._scenario(server, STEPS, printed)
    panel._set_talents(scenario, report)
    step: dict[str, Any] = panel._drive(tmp_path / "node", scenario)["steps"][-1]
    return step


def test_positive_control_an_agreeing_check_shows_no_tag(
    server: Any, install: Path, tmp_path: Path
) -> None:
    step = _shown(server, tmp_path, lambda r: None)
    assert step["loadout"]["code"] == panel.STRING
    assert "holds the same ranks" in step["loadout"]["text"]
    assert "[verify]" not in step["loadout"]["text"]


def test_a_differing_check_shows_no_raw_verify_tag_constructed(
    server: Any, install: Path, tmp_path: Path
) -> None:
    words = cli._TALENTS_CHAR_DIFFERS.format(nodes="node 105924")
    assert "[verify]" in words

    def differs(report: dict[str, Any]) -> None:
        report["loadout_check"] = "differs"
        report["loadout_words"] = words

    step = _shown(server, tmp_path, differs)
    assert "differ on node 105924" in step["loadout"]["text"]
    # Defect: the player sees the spec's tag, not "(not yet confirmed)".
    assert "[verify]" not in step["loadout"]["text"], step["loadout"]["text"]
