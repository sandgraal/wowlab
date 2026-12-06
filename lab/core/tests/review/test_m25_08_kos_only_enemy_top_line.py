# Probe from review of m25/08-crew-enemies-friends; reproduces an enemy on Spy's kill-on-sight list with no kept sighting and no fight listed in the Enemies card's five with nothing after the name.
"""CONSTRUCTED INPUT, through test_ui_crew_sides' harness: KEY_D's Spy
entry is put on kill-on-sight with no sighting the database kept (crewdb's
`sightings` counts kept sightings only; a player read from Spy's KOS list
alone has 0). That makes KEY_D an enemy (page.js crewSides: `spy.kos ===
true`), so they are listed in the card's five, but crewTop's text has
neither "fought" (times 0) nor "seen ... by Spy" (sightings 0), and the
line reads "<name> " with nothing after it."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "parser"))

import test_ui_crew_sides as sides
from _crew_build import KEY_B, KEY_D
from test_ui_crew import crew_at  # noqa: F401 - the fixture


def test_a_kos_only_enemy_in_the_five_says_something_constructed(
    crew_at: Any,  # noqa: F811
    tmp_path: Path,
) -> None:
    patch = {k: dict(v) for k, v in sides.PATCH.items()}
    patch[KEY_D]["spy"] = sides._spy(kos=True, is_enemy=None, sightings=0)
    crew = crew_at(sides._book())
    (landing,) = sides._drive(crew, tmp_path / "node", [], patch=patch)
    top = landing["enemies"]["top"]
    # Positive control: an enemy with fights has words after the name.
    assert f"{KEY_B} fought 4 times" in top
    # KEY_D is an enemy (kill on sight) and is in the five ...
    (line,) = [t for t in top if t.startswith(KEY_D)]
    # ... and its line should say why, not end at the name.
    assert line[len(KEY_D) :].strip(), repr(line)
