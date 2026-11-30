# Probe from review of m22/15-bg-combat-log; reproduces one battleground death counted twice, to the log's player and to Spy's
"""CONSTRUCTED INPUT: the book, Spy file and combat log as
`test_crew_battleground` builds them (invented players, the real beta
log's lines, an invented Warsong Gulch zone line); the map table is the
recorded `Map.1.60.1.71037.csv` in a redirected cache.

In a battleground with no kept match, the combat log credits your death to
B (the hostile player who last hurt you), and Spy recorded the same death,
at the same second, as a loss to A (guessed from who had you targeted).
`_spy_split` leaves a Spy fight out only when a battleground fight of its
own *with that same player* is near it, so A's Spy loss stays and the one
death counts against both A and B. A death is one event of yours: the
expected record counts it once. The positive control has no Spy fight.
"""

# ruff: noqa: F811 - `make` and `owner` are fixtures, imported and requested by name

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "parser"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _crew_build import KEY_A, KEY_B
from _world_lines import FOE_B, hits_you, log, you_die
from test_crew_battleground import _book, _wsg, at
from test_crew_spy import SANDGRAAL, _players, _put, _row, _spy_file, _sync
from test_crew_world import _scan, _write_log, owner  # noqa: F401 - the fixture
from test_crew_world_map_table import _cache_map_table
from test_crewdb import make  # noqa: F401 - the fixture


def _deaths(make: Any, fights: list[dict[str, Any]]) -> dict[str, int]:
    env = make(_book())
    _put(env, SANDGRAAL, _spy_file({KEY_A: _row(KEY_A), KEY_B: _row(KEY_B)}, fights=fights))
    _sync(env)
    _cache_map_table(env)
    _write_log(env, log(_wsg(hits_you(FOE_B, 50), you_die(52))))
    assert _scan(env).exit_code == 0
    players = _players(env)
    out: dict[str, int] = {}
    for key in (KEY_A, KEY_B):
        record = players[key]["record"]
        out[key] = 0 if record is None else record["personal"]["deaths"]
    return out


def test_constructed_positive_control_the_log_alone_counts_one_death(make: Any, owner: Any) -> None:
    assert _deaths(make, []) == {KEY_A: 0, KEY_B: 1}


def test_constructed_one_death_the_log_and_spy_credit_differently_counts_once(
    make: Any, owner: Any
) -> None:
    deaths = _deaths(make, [{"t": at(52), "n": KEY_A, "r": "L", "k": "targeting"}])
    assert sum(deaths.values()) == 1, deaths
