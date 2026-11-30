# Probe from review of m22/17-open-in-wowsims; reproduces a link for an export without talents (or gear) that still asks the sim to apply Talents (Gear), so it clears them, while its note claims "this character's gear and talents" and left_out does not name them.
"""When `char sim-export` leaves the talents out (TraitNodeEntry not cached,
the documented common case) or the gear out, `simlink.build` still gives
`?i=gt`. At the pinned commit, `Player.fromProto` (ui/sim/player/player.ts)
applies the Talents category as `setTalentsString(proto.talentsString)` and
the Gear category as `setGear(proto.equipment ? ... : new Gear({}))`, so the
page's own talents (gear) are replaced by none. The link's note still says
it opens the page "with this character's gear and talents", and its
`left_out` lists only race and level. Inputs are the recorded export with one
key removed (constructed)."""

from __future__ import annotations

import copy
import json
import urllib.parse
from pathlib import Path

import pytest

from wowlab_core import simlink

EXPORT = json.loads(
    (
        Path(__file__).resolve().parent.parent
        / "snapshots"
        / "sim_export"
        / "macos-70888-Sandgraal-Rizzen.json"
    ).read_text("ascii")
)
VERSION = "1.60.1.70888"


def _check(made: simlink.SimLink, key: str, letter: str) -> None:
    assert made.url is not None, made.why
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(made.url).query)
    applied = letter in "".join(query.get("i", [""]))
    listed = key in [x.what for x in made.left_out]
    # Either the page is not told to apply the missing category, or the
    # link says it leaves it out (and so clears it).
    assert not applied or listed, (made.url.split("#")[0], [x.what for x in made.left_out])
    assert "gear and talents" not in made.note, made.note


def test_positive_control_full_export_carries_talents_and_gear() -> None:
    made = simlink.build(EXPORT, version=VERSION)
    assert made.url is not None
    assert "?i=gt#" in made.url and "gear and talents" in made.note


@pytest.mark.parametrize(("key", "letter"), [("talents", "t"), ("gear", "g")])
def test_an_export_without_it_does_not_claim_or_clear_it_constructed(key: str, letter: str) -> None:
    export = copy.deepcopy(EXPORT)
    export.pop(key)
    _check(simlink.build(export, version=VERSION), key, letter)
