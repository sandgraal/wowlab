# Probe from review of m22/15-bg-combat-log; reproduces one swing written twice counted twice when a continued read splits its two lines
"""CONSTRUCTED INPUT: the `_world_lines` beta lines (the real SWING_DAMAGE and
its SWING_DAMAGE_LANDED, NPC swapped for an invented hostile player).

`worldpvp` pairs a swing's two lines (LAB_FORMATS §8, 2026-11-29) only
within one read: `_Reader.swings` is not carried in `ZoneState`. `crew
scan-log` reads a log that is still being written up to its last whole
line, so when the client has flushed the `SWING_DAMAGE` and not yet the
`SWING_DAMAGE_LANDED`, the next (continued) read counts the second line
as a hit of its own, and opens an encounter of its own when the swing was
the fight's last. The positive control reads the same bytes in one read.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "parser"))

from _world_lines import FOE_A, OWNER_GUID, hits_you, landed_on_you, log

from wowlab_core import worldpvp

OWNERS: dict[str, str | None] = {OWNER_GUID: None}


def _hits(scans: list[worldpvp.WorldScan]) -> int:
    return sum(p.hits for s in scans for e in s.encounters for p in e.players)


def test_constructed_positive_control_one_read_counts_the_pair_once(tmp_path: Path) -> None:
    path = tmp_path / "WoWCombatLog-040126_021630.txt"
    path.write_bytes(log(hits_you(FOE_A, 10), landed_on_you(FOE_A, 10)))
    scan = worldpvp.read_world(path, OWNERS)
    assert (scan.fights, len(scan.encounters), _hits([scan])) == (1, 1, 1)


def test_constructed_a_continued_read_between_the_two_lines_counts_the_pair_once(
    tmp_path: Path,
) -> None:
    path = tmp_path / "WoWCombatLog-040126_021630.txt"
    path.write_bytes(log(hits_you(FOE_A, 10)))  # the client has flushed the first line
    first = worldpvp.read_world(path, OWNERS)
    path.write_bytes(log(hits_you(FOE_A, 10), landed_on_you(FOE_A, 10)))
    second = worldpvp.read_world(path, OWNERS, start=first.end, state=first.state)
    assert first.end < path.stat().st_size  # the second read did continue
    assert first.fights + second.fights == 1
    assert _hits([first, second]) == 1
    assert len(first.encounters) + len(second.encounters) == 1
