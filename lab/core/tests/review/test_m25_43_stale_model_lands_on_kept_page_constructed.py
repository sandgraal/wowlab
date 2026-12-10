# Probe from review of m25/43-3d-character; reproduces a model read started for one character drawn on a kept character's page opened while it was in flight
"""Constructed (a held reply, L8 boundary): Show in 3D for a listed
character, its model read still in flight, then a kept character's page
opened from its card. `pickKept` -> `clearCharacter` never bumps
`doll3d.seq`, and the kept page's `drawGear` makes a new centre with no bar
and does not call `dollModelShow` (its `dollWho()` is null), so when the
first read lands, `dollModelDrawn` draws the first character's model in the
kept character's paperdoll, with no button to put the art back.

The positive control runs the same held read without the kept page: the
model is drawn, so the hold and release work."""

# ruff: noqa: F811 - the fixtures are imported, requested by name

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_ui_account as hub_tab
import test_ui_char_model as char_model
import test_ui_home as home_tab
import test_ui_kept as kept_tab
from test_ui_account import both, home, no_env_flavor, server  # noqa: F401 - fixtures
from test_ui_kept import kept  # noqa: F401 - the fixture

_HOLD_VIEW = r"""
// Probe: hold the first GET /api/char-model until a `release` step.
let heldModel = null;
const unheldFetch = ctx.fetch;
ctx.fetch = async (url, opts) => {
  if (String(url).startsWith("/api/char-model") && scenario.hold_model && !heldModel) {
    const reply = await unheldFetch(url, opts);
    return new Promise((resolve) => { heldModel = () => resolve(reply); });
  }
  return unheldFetch(url, opts);
};
"""

_HOLD_STEPS = r"""
      } else if (step.release !== undefined) {
        if (heldModel) heldModel();
        await tick(); await tick();
        out.steps.push({ released: true });
"""

_KEPT_HARNESS = kept_tab._harness


def _harness() -> str:
    text = _KEPT_HARNESS()
    anchor, view_anchor = hub_tab._ANCHOR, hub_tab._VIEW_ANCHOR
    assert text.count(anchor) == 1 and text.count(view_anchor) == 1
    text = text.replace(view_anchor, char_model._VIEW + _HOLD_VIEW + view_anchor, 1)
    steps = char_model._STEPS.lstrip("\n") + _HOLD_STEPS.lstrip("\n")
    return text.replace(anchor, steps + anchor, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = home_tab._harness
    home_tab._harness = _harness
    try:
        out: dict[str, Any] = home_tab._drive(folder, scenario)
    finally:
        home_tab._harness = original
    assert out.get("error") is None, out.get("error")
    return out


def _scenario(server_: Any, steps: list[dict[str, Any]]) -> dict[str, Any]:
    scenario = kept_tab._scenario(server_, steps)
    params = {"character": hub_tab.FIRST, "account": hub_tab.ACCOUNT, "flavor": hub_tab.BETA}
    for command in hub_tab.PICK_READS:
        scenario["runs"].append(hub_tab._run_of(server_, list(command), params))
    scenario["char_model"] = [200]
    scenario["hold_model"] = True
    return scenario


def _last_view(out: dict[str, Any]) -> dict[str, Any]:
    views = [s for s in out["steps"] if "model3d" in s]
    view: dict[str, Any] = views[-1]["model3d"]
    return view


def test_control_the_held_read_draws_the_model_when_released(
    server: Any, kept: Path, tmp_path: Path
) -> None:
    steps = [{"hub_open": 1}, {"model3d": "doll-3d-show"}, {"release": True}, {"model3d": None}]
    out = _drive(tmp_path / "control", _scenario(server, steps))
    assert out["steps"][1]["model3d"]["shows"] == []  # held: nothing drawn yet
    view = _last_view(out)
    assert view["shows"] == ["constructed glb bytes 0"]
    assert view["centre"] == "doll-centre doll-3d-on"


def test_a_read_in_flight_is_not_drawn_on_a_kept_page_opened_meanwhile(
    server: Any, kept: Path, tmp_path: Path
) -> None:
    probe = kept_tab._drive(tmp_path / "probe", kept_tab._scenario(server, [{"home": True}]))
    at = kept_tab._kept_at(probe, "Sangraal-Sett")
    steps = [
        {"hub_open": 1},
        {"model3d": "doll-3d-show"},
        {"kept_open": at},
        {"release": True},
        {"model3d": None},
    ]
    out = _drive(tmp_path / "node", _scenario(server, steps))
    kept_step = out["steps"][2]
    assert kept_step.get("keptHidden") is False, kept_step
    view = _last_view(out)
    # The kept page has no 3D bar; it must keep its art, the model unshown.
    assert view["bar"] is False
    assert view["shows"] == [], view
    assert view["centre"] == "doll-centre", view
    assert view["modelHidden"] is True, view
