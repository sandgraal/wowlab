# Probe from review of m25/08-crew-enemies-friends; reproduces "11 groups (11 a matches on your side)" after the budget trim's `matches.replace("1 m", "1 a m")`.
"""CONSTRUCTED INPUT, through test_ui_crew_sides' harness: KEY_C is given
11 groups and 11 matches on your side, so the matches are said inside the
groups' parentheses. The trim of 26ddea4f builds that text as
`matches.replace("1 m", "1 a m")`, which is meant for "1 match" alone but
also matches the last digit of 11, 21, 31, ... ("11 matches" becomes
"11 a matches"). Before the trim the text was chosen by `allied === 1`."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "parser"))

import test_ui_crew_sides as sides
from _crew_build import KEY_A, KEY_C
from test_ui_crew import crew_at  # noqa: F401 - the fixture


def test_eleven_matches_inside_the_groups_read_plainly_constructed(
    crew_at: Any,  # noqa: F811
    tmp_path: Path,
) -> None:
    patch = {k: dict(v) for k, v in sides.PATCH.items()}
    # Positive control: one match within KEY_A's groups keeps "1 a match".
    patch[KEY_A].update(met=5, allied=1)
    patch[KEY_C].update(met=11, allied=11)
    crew = crew_at(sides._book())
    _, opened = sides._drive(
        crew, tmp_path / "node", [{"side_open": "crew-friends-open"}], patch=patch
    )
    rows = sides._rows(opened)
    (a_facts,) = rows[KEY_A]["facts"]
    assert "5 groups (1 a match on your side)" in a_facts, a_facts
    (c_facts,) = rows[KEY_C]["facts"]
    assert "11 groups (11 matches on your side)" in c_facts, c_facts
