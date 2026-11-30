# Probe from review of m22/15-bg-combat-log; reproduces crew scan-log losing a battleground's killing blows when the book's match is not yet synced
"""CONSTRUCTED INPUT: the book, its one match and the combat log as
`test_crew_battleground` builds them (invented players, the real beta
log's lines, an invented Warsong Gulch zone line). No map table is cached.

The player plays one battleground, logs out (the lab-addon's book now holds
the match), and runs `wowlab crew scan-log`. `scan-log` takes `pvp_maps`
from the database's kept matches only (`crewdb.world_maps`) and does not
sync the book first, so with no map table the battleground is read as the
open world (its zone line says difficulty 0) and no killing blow is kept.
The log is read once, so a later sync does not bring them back. The
positive control syncs first and keeps all three.
"""

# ruff: noqa: F811 - `make` and `owner` are fixtures, imported and requested by name

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "parser"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _crew_build import KEY_A, KEY_B, book, match, player
from test_crew_battleground import WSG, _match_log, at
from test_crew_spy import _sync
from test_crew_world import _scan, _write_log, owner  # noqa: F401 - the fixture
from test_crewdb import make  # noqa: F401 - the fixture


def _env(make: Any) -> Any:
    played = match(foes=[KEY_A], at=at(600), map="Warsong Gulch", map_id=WSG)
    return make(
        book({KEY_A: player(met=2), KEY_B: player(met=1)}, schema=3, region="US", matches=[played])
    )


def _kept(env: Any) -> tuple[int, int, int]:
    _write_log(env, _match_log())
    scan = json.loads(_scan(env, "--json").stdout)["scan"]
    return scan["battleground_kills"], scan["battleground_deaths"], scan["encounters_added"]


def test_constructed_positive_control_synced_first_keeps_the_killing_blows(
    make: Any, owner: Any
) -> None:
    env = _env(make)
    _sync(env)
    assert _kept(env) == (2, 1, 0)


def test_constructed_scan_log_right_after_the_match_keeps_the_killing_blows(
    make: Any, owner: Any
) -> None:
    assert _kept(_env(make)) == (2, 1, 0)
