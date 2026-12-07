# Probe from review of m25/47-talents-page; reproduces the Talents panel saying each "The tables do not confirm ..." sentence twice.
"""Round 3 of M25-47 made `talents char`'s `remarks` carry
`_standing_notes(...)`, which already holds "The tables do not confirm
<unverified>." once per note, and also made `drawTalentVerdict` append the
same sentence to each note's line. On a real report with such a note the
panel lists the sentence twice.

The report is what the real CLI prints, through the real server, for the
`macos-70058` record checked against `test_cli_talents`'s `constructed`
1.60.1.70059 tables (L8, boundary: BUILD's recorded tables with one
MaxRanks lowered), so the recorded talents carry a `build_differs` note.

Positive control: the same sentence is in the report's remarks exactly once
and in the note's `unverified`, so the CLI side says it once.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_ui_talent_panel as panel
from test_cli_talents import OTHER, _Source
from test_ui_explorer import _stdout

from wowlab_core import gamedata, talents

home = panel.home
server = panel.server
install = panel.install

STEPS = [{"char_tab": True}, {"pick": 0}, {"talent_show": True}]


def _other_report(server: Any) -> tuple[str, str]:
    data = gamedata.GameData(_Source(), cache_dir=gamedata.default_cache_dir())
    for table in talents.TABLES:
        data.table(table, OTHER)
    printed = _stdout(server, panel.TALENTS, {**panel._params(), "build": OTHER})
    report = json.loads(printed)
    whats = [n["unverified"] for n in report["plan"]["notes"] if n.get("unverified")]
    assert whats, report["plan"]["notes"]
    return printed, f"The tables do not confirm {whats[0]}."


def test_positive_control_the_cli_says_it_once(server: Any, install: Path) -> None:
    printed, sentence = _other_report(server)
    assert json.loads(printed)["remarks"].count(sentence) == 1


def test_the_panel_says_each_unconfirmed_part_once_constructed(
    server: Any, install: Path, tmp_path: Path
) -> None:
    printed, sentence = _other_report(server)
    scenario = panel._scenario(server, STEPS, printed)
    panel._set_talents(scenario, json.loads(printed))
    view = panel._drive(tmp_path / "node", scenario)["steps"][-1]
    said = sum(n.count(sentence) for n in view["notes"])
    assert said == 1, [n for n in view["notes"] if sentence in n]
