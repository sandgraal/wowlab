# Probe from review of m23/12-art-picker; reproduces "Choose art" starting a second `art fill` while the page's own fill (M23-11) is still running.
"""ADR-0041 (2): a fill makes its requests one at a time, at most one a
second, and page.js's own fill keeps "one fill at a time" (`art.filling`).
The picker's fill does not consult that guard, and the server runs up to
four runs at once, so a click on "Choose art" while the page's fill is
still out starts a second `art fill` for the same character: two
processes asking SteamGridDB for the same missing pictures at once.

The harness is the branch's own (`test_ui_art_picker`), with one change:
an `art fill` reply is held until a `release` step, so the probe can see
how many fills are out at the same time. Constructed: the side, the level
and the listed picture, as in the branch's own fill test.

Positive control: with no click while the page's fill is held, exactly one
fill is ever out.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_ui_art_picker as picker
import test_ui_character as char_tab
from test_ui_account import no_env_flavor  # noqa: F401 - the fixture
from test_ui_art_picker import home, install, server, timed  # noqa: F401 - fixtures

_FETCH = "const fetchStub = async (url, opts) => {\n"
_HOLD = r"""
let fillsOut = 0;
let mostFillsOut = 0;
const heldFills = [];
const fetchStub = async (url, opts) => {
  const b0 = opts && opts.body ? JSON.parse(opts.body) : null;
  if (b0 && Array.isArray(b0.command) && b0.command.join(" ") === "art fill") {
    fillsOut++;
    mostFillsOut = Math.max(mostFillsOut, fillsOut);
    await new Promise((r) => heldFills.push(r));
    fillsOut--;
  }
  return innerFetch(url, opts);
};
const innerFetch = async (url, opts) => {
"""
_RELEASE = r"""
      } else if (step.release !== undefined) {
        const most = mostFillsOut;
        while (heldFills.length) heldFills.shift()();
        await tick();
        out.steps.push({ release: true, mostFillsOut: most });
"""


def _harness() -> str:
    text = picker._harness()
    assert text.count(_FETCH) == 1
    text = text.replace(_FETCH, _HOLD.lstrip("\n"), 1)
    anchor = picker.hub_tab._ANCHOR
    return text.replace(anchor, _RELEASE.lstrip("\n") + anchor, 1)


def _most(folder: Path, scenario: dict[str, Any]) -> int:
    original = char_tab._harness
    char_tab._harness = _harness
    try:
        out: dict[str, Any] = char_tab._drive(folder, scenario)
    finally:
        char_tab._harness = original
    assert out.get("error") is None, out.get("error")
    released = [s for s in out["steps"] if "release" in s]
    assert len(released) == 1
    return int(released[0]["mostFillsOut"])


def _scenario(ui_server: Any, steps: list[dict[str, Any]]) -> dict[str, Any]:
    scenario = picker._scene(ui_server, steps)
    picker._side(scenario, "horde")
    picker._listed(scenario, [{"asset_type": "hero", "asset_id": 7, "author": "x"}])
    return scenario


def test_control_the_page_fill_alone_is_one_fill_out(
    server: Any,  # noqa: F811
    timed: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    steps = [{"char_tab": True}, {"picker": {}}, {"release": True}]
    assert _most(tmp_path / "node", _scenario(server, steps)) == 1


def test_choose_art_while_the_page_fill_runs_starts_no_second_fill(
    server: Any,  # noqa: F811
    timed: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    steps = [{"char_tab": True}, {"picker": {}}, {"picker": {"open": True}}, {"release": True}]
    assert _most(tmp_path / "node", _scenario(server, steps)) == 1
