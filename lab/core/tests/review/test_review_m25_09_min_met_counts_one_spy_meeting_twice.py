# Probe from review of m25/09-crew-paging; reproduces `--min-met 2` counting one meeting twice: a Spy sighting and the fight or match it saw.
"""`crew list --min-met` counts "met" in `_cmd_crew._meetings` as the record's
fights plus the Spy addon's sightings. A player met once, in one open-world
fight that Spy recorded (one `Encounters` entry, one `PlayerData` row), or
faced in one battleground that Spy saw them in, has one fight and one
sighting, so `_meetings` gives 2 and `--min-met 2` (the Crew tab's default,
"met at least twice") lists them instead of putting them under "Seen once".

CONSTRUCTED INPUT, every byte: books from `parser/_crew_build.py` and Spy
files from `test_crew_spy.py`'s builders, with invented keys, in a copy of
the captured install `fixtures/macos-70888/` under `tmp_path`.

Positive control: a player Spy only saw (one sighting, no fight) is left
out, so the filter itself works and only the double count differs.
"""

# ruff: noqa: F811 - `make` is an imported fixture, requested by name

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "parser"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_crew_spy import (
    SANDGRAAL,
    SPY_A,
    SPY_B,
    TS,
    _book3,
    _players,
    _put,
    _put_match,
    _row,
    _spy_file,
    _sync,
)
from test_crewdb import make  # noqa: F401 - the fixture

SPY_C = "Inventspyc-Fakesecond"


def test_one_spy_fight_is_one_meeting_not_two(make: Any) -> None:
    env = make(_book3())
    # SPY_A: one open-world fight Spy recorded, the same moment as its one sighting.
    # SPY_B (control): seen by Spy once, never fought.
    fights = [{"t": TS, "n": SPY_A, "r": "L", "k": "recap"}]
    rows = {SPY_A: _row(SPY_A), SPY_B: _row(SPY_B)}
    _put(env, SANDGRAAL, _spy_file(rows, fights=fights))
    _sync(env)
    every = _players(env)
    assert every[SPY_A]["spy"]["sightings"] == 1
    assert every[SPY_A]["record"]["fights"] == 1
    kept = _players(env, "--min-met", "2")
    assert SPY_B not in kept  # control: one sighting alone is "seen once"
    assert SPY_A not in kept, "one Spy-recorded fight counted as two meetings"


def test_one_match_spy_saw_is_one_meeting_not_two(make: Any) -> None:
    env = make(_book3())
    end = TS + 3_600
    # SPY_C: faced in one battleground; Spy saw them during it (one sighting).
    _put(env, SANDGRAAL, _spy_file({SPY_C: _row(SPY_C, time=end - 600)}))
    _sync(env)
    _put_match(env, end, SPY_C)
    every = _players(env)
    assert every[SPY_C]["record"]["fights"] == 1
    assert every[SPY_C]["spy"]["sightings"] == 1
    assert SPY_C not in _players(env, "--min-met", "2"), (
        "one battleground, seen by Spy in it, counted as two meetings"
    )
