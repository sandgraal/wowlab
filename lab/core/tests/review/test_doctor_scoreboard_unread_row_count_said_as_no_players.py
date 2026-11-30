# Probe from review of m22/doctor-scoreboard-summary; reproduces a scoreboard run whose row count the addon could not read (secret or not a number, so `rows` is absent) summed up as "no players listed yet", while its first row was read with plain names
"""CONSTRUCTED INPUT: the `probe_run` shape of `pvpSnapshot`, invented
values, no player name.

`pvpSnapshot` (lab/addon/WowLab/Crew.lua) stores `rows` only when
`GetNumBattlefieldScores` answers a plain number; a secret or non-number
count leaves `rows` out, while `C_PvP.GetScoreInfo(1)` may still give a row
with a plain-string name. `_probe_run_summary` reads a missing count as 0
and tells the player "no players listed yet at this check (the crew book
asks the game again)": a claim about the match, not about what wowlab
could not tell. The positive control (the same run with `rows = 17`) is
summed up as readable.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_crew_out_of_shared_output as crew

make = crew.make  # the fixture
LINE = "Battleground scoreboard, after the winner was reported: "


def _second_line(env: Any) -> str:
    text = " ".join(" ".join(line.split()) for line in crew._doctor(env).splitlines())
    start = text.index(LINE) + len(LINE)
    return text[start : start + 120]


def test_constructed_control_row_count_read_is_readable(make: Any) -> None:
    env = make(crew._probe_book(crew.probe_run(rows=0, fields={}), crew.probe_run(rows=17)))
    assert _second_line(env).startswith("readable (17 players listed"), _second_line(env)


def test_constructed_row_count_not_read_is_not_said_as_no_players(make: Any) -> None:
    run = crew.probe_run()
    del run["rows"]  # the count was secret or not a number: the addon stores none
    env = make(crew._probe_book(crew.probe_run(rows=0, fields={}), run))
    said = _second_line(env)
    assert not said.startswith("no players listed yet"), said
