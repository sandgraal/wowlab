# Probe from review of m22/15-bg-combat-log; reproduces a second zone line for the same battleground taking the killing blows before it out of the match
"""CONSTRUCTED INPUT: the book, the kept match and the combat log as
`test_crew_battleground` builds them (invented players, the real beta
log's lines, invented Warsong Gulch zone lines).

The launch client writes `ZONE_CHANGE` more often than on a map change:
the real slice `macos-71037/.../WoWCombatLog-053126_104937.txt` has four
zone lines on instance 0 within eight minutes, two pairs 40 ms apart
(lines 2 and 4, 10 and 12). `_Reader.zone` ends the battleground stay at
every zone line, even one naming the same battleground again, so the
killing blow read before the second line keeps a stay that ended before
the match did, joins no match, and becomes a battleground fight of its
own: the match is no longer one fight (`docs/LAB_PLAN.md` §21.3 as built:
"the match staying one fight"). The positive control has one zone line.
"""

# ruff: noqa: F811 - `make` and `owner` are fixtures, imported and requested by name

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "parser"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from _crew_build import KEY_A
from _world_lines import FOE_A, log, you_kill, zone
from test_crew_battleground import WSG, _book, _put_match, at
from test_crew_spy import _players, _sync
from test_crew_world import _scan, _write_log, owner  # noqa: F401 - the fixture
from test_crewdb import make  # noqa: F401 - the fixture


def _wsg(seconds: int) -> str:
    return zone(seconds, instance=WSG, name="Warsong Gulch", difficulty=0)


def _record(make: Any, *lines: str) -> dict[str, Any]:
    env = make(_book())
    _sync(env)
    _put_match(env, at(600), [KEY_A])
    _write_log(env, log(*lines))
    assert _scan(env).exit_code == 0
    record: dict[str, Any] = _players(env)[KEY_A]["record"]
    return record


def test_constructed_positive_control_one_zone_line_one_match_fight(make: Any, owner: Any) -> None:
    record = _record(make, _wsg(5), you_kill(FOE_A, 11), you_kill(FOE_A, 40))
    assert (record["fights"], record["sources"]) == (1, {"match": 1})
    assert record["personal"]["kills"] == 2


def test_constructed_the_same_battlegrounds_zone_line_again_keeps_one_match_fight(
    make: Any, owner: Any
) -> None:
    record = _record(make, _wsg(5), you_kill(FOE_A, 11), _wsg(20), you_kill(FOE_A, 40))
    assert (record["fights"], record["sources"]) == (1, {"match": 1})
    assert record["personal"]["kills"] == 2
