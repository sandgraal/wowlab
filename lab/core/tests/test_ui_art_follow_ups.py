"""Choose art's follow-ups from the M23 review (M24-04).

- One picture left for the next click is said in the singular.
- A thumbnail pinned to a large slot while another `art fill` runs gets no
  fill of its own (one fill at a time), and the page says so instead of
  skipping it without a word.

Driven under Node with the harness of `test_ui_art_picker.py`, fed what the
real CLI printed through the real server for the captured install. As in
the M23-12 review probe, an `art fill` reply is held until a `release`
step, so a fill is still out when the pin is pressed. The images, the side
and the level are `constructed`, as there. Nothing reads or writes a real
install.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import test_ui_art_picker as picker
import test_ui_character as char_tab
from test_ui_account import no_env_flavor  # noqa: F401 - the fixture
from test_ui_art_picker import home, install, server, timed  # noqa: F401 - fixtures
from test_ui_character import NEWER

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


def _held_harness() -> str:
    text = picker._harness()
    assert text.count(_FETCH) == 1
    text = text.replace(_FETCH, _HOLD.lstrip("\n"), 1)
    anchor = picker.hub_tab._ANCHOR
    return text.replace(anchor, _RELEASE.lstrip("\n") + anchor, 1)


def _drive_held(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = char_tab._harness
    char_tab._harness = _held_harness
    try:
        out: dict[str, Any] = char_tab._drive(folder, scenario)
    finally:
        char_tab._harness = original
    assert out.get("error") is None, out.get("error")
    return out


def test_one_picture_left_is_said_in_the_singular_constructed(
    server: Any,  # noqa: F811
    timed: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    scenario = picker._scene(server, picker.OPEN)
    picker._browsed(scenario, 0, ["fetched"] * 19 + ["not_fetched"], more=True)
    opened = picker._pickers(picker._drive(tmp_path / "node", scenario))[-1]
    assert opened["picker"]["more"] == "Get the other 1"
    assert opened["picker"]["note"] == (
        "1 more picture waits for the next click: press Get the other 1."
    )


def test_a_pin_while_another_fill_runs_says_its_full_size_was_not_fetched_constructed(
    server: Any,  # noqa: F811
    home: Path,  # noqa: F811
    timed: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """The page's own fill for the character is held; Choose art opens and
    a SteamGridDB thumbnail is pinned to the banner. The pin runs, no second
    fill starts, and the note says why and what to do."""
    shas = picker._thumbs()
    steps = [
        {"char_tab": True},
        {"picker": {}},
        {"picker": {"open": True}},
        {"picker": {"slot": "hero", "tile": 0, "press": "pin-me"}},
        {"release": True},
    ]
    scenario = picker._scene(server, steps)
    picker._side(scenario, "horde")
    picker._listed(scenario, [{"asset_type": "hero", "asset_id": 7, "author": "x"}])
    pin = {"image": shas["hero"], "slot": "hero", **picker._one(NEWER)}
    assert picker._add(scenario, server, ["art", "pin"], pin)["exit_code"] == 0
    out = _drive_held(tmp_path / "node", scenario)
    pressed = picker._pickers(out)[-1]
    assert picker._art_bodies(pressed["newRequests"])[0] == {
        "command": ["art", "pin"],
        "params": pin,
    }
    assert pressed["picker"]["note"] == (
        "Pinned. Another download is running, so its full size was not fetched: "
        "pin it again when that one ends."
    )
    [released] = [s for s in out["steps"] if "release" in s]
    assert released["mostFillsOut"] == 1


def test_control_a_pin_with_no_fill_out_says_nothing_constructed(
    server: Any,  # noqa: F811
    home: Path,  # noqa: F811
    timed: Path,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Positive control: the same pin with no fill out runs its own fill
    and leaves the note empty."""
    shas = picker._thumbs()
    steps = [*picker.OPEN, {"picker": {"slot": "hero", "tile": 0, "press": "pin-me"}}]
    scenario = picker._scene(server, steps)
    picker._side(scenario, "horde")
    pin = {"image": shas["hero"], "slot": "hero", **picker._one(NEWER)}
    assert picker._add(scenario, server, ["art", "pin"], pin)["exit_code"] == 0
    pressed = picker._pickers(picker._drive(tmp_path / "node", scenario))[-1]
    bodies = picker._art_bodies(pressed["newRequests"])
    assert bodies.count({"command": picker.FILL, "params": picker._one(NEWER)}) == 1
    assert pressed["picker"]["note"] == ""
