"""`worldpvp` on a real battleground slice with a kill or a death in a match
(M22-15, waiting for M22-O1).

The committed Forever logs enter a battleground only once so far
(`macos-71139/.../WoWCombatLog-060727_055330.txt`, 2026-11-30: Warsong Gulch
entered with the log off, no line of the match), so no committed log holds
a `PARTY_KILL` or `UNIT_DIED` read while on a battleground map. The owner
plays one battleground with the lab-addon's switch on and captures the
slice with `scripts/lab_capture.py` (`--own-guid` rewrites the owner's GUID
to `Player-9999-00000001`, as the M22-20 slice). Until that fixture lands
this test fails and is held by its strict `xfail`; once it passes, delete
the marker line to activate it (an XPASS fails the run, so it cannot be
forgotten).

What it grades, on every committed Forever log with a `PARTY_KILL` or
`UNIT_DIED` of a player read while on a battleground map of the recorded Map
table (a log that only enters one, as the entry slice, is not graded
here): the read keeps your killing blows and deaths there as battleground
kills, each one's offset is the start of its own `PARTY_KILL` or
`UNIT_DIED` line with the same time, and no open-world encounter is kept
on that map.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from wowlab_core import combatlog, worldpvp

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
MAP_TABLE = FIXTURES / "wago" / "Map.1.60.1.71037.csv"
OWNER_GUID = "Player-9999-00000001"  # the capture tool's pseudonym for the owner
_LINES = frozenset({"ZONE_CHANGE", "PARTY_KILL", "UNIT_DIED"})


def _maps() -> dict[int, int]:
    with MAP_TABLE.open(encoding="utf-8", newline="") as f:
        return worldpvp.map_types(csv.DictReader(f))


def _battleground_logs(maps: dict[int, int]) -> list[Path]:
    """The committed combat logs with a `PARTY_KILL` or `UNIT_DIED` of a
    player read while on a battleground map (after a zone line naming one,
    before the next zone line)."""
    found: list[Path] = []
    for path in sorted(FIXTURES.glob("*/forever/Logs/WoWCombatLog-*.txt")):
        on_battleground = False
        for entry in combatlog.read_log(path, events=_LINES):
            if not isinstance(entry, combatlog.Record):
                continue
            if entry.event == "ZONE_CHANGE":
                held = entry.fields[0] if entry.fields else None
                on_battleground = (
                    isinstance(held, str) and held.isdigit() and maps.get(int(held)) == 3
                )
            elif on_battleground and str(entry.fields[4]).startswith("Player-"):
                found.append(path)
                break
    return found


@pytest.mark.parser
@pytest.mark.xfail(strict=True, reason="M22-O1: no real slice with a kill or death in a match yet")
def test_a_real_battleground_slice_keeps_its_killing_blows_and_deaths() -> None:
    maps = _maps()
    logs = _battleground_logs(maps)
    assert logs, "no committed combat log holds a kill or death in a battleground"
    for path in logs:
        scan = worldpvp.read_world(path, {OWNER_GUID: None}, maps=maps)
        assert scan.battleground, f"{path.name}: no killing blow or death read"
        data = path.read_bytes()
        for k in scan.battleground:
            line = data[k.offset :].split(b"\n", 1)[0].decode("utf-8").rstrip("\r")
            event = "PARTY_KILL" if k.kind == "kill" else "UNIT_DIED"
            assert line.startswith(f"{k.stamp}  {event},"), (path.name, k.offset)
            assert k.instance_id is not None and maps.get(k.instance_id) == 3
        pvp = {k.instance_id for k in scan.battleground}
        assert not [e for e in scan.encounters if e.instance_id in pvp]
