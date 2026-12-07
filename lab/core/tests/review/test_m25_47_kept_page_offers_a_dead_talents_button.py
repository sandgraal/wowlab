# Probe from review of m25/47-talents-page; reproduces a kept character's page offering an enabled Show the talents that does nothing.
"""On a character kept only in a backup (M18-06) the Twink panel is hidden
(M22-06): no command reads that character from the game folder. The
Talents panel (M25-47) stays shown with Show the talents enabled, but
`loadTalentTree` returns at once (`character.params` is null after a kept
pick): a click sends no request and says nothing. Expected: the panel is
hidden, or the button disabled, for a kept character, as the Twink panel is.

Positive control: on a listed character of the same install the same click
sends `talents char`. The store is `test_ui_kept.py`'s `constructed` one
(L8, a boundary input). Nothing reads or writes a real install.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_ui_account as hub_tab
import test_ui_home as home_tab
import test_ui_kept as kept_ui

both = kept_ui.both
home = kept_ui.home
server = kept_ui.server
no_env_flavor = kept_ui.no_env_flavor
kept = kept_ui.kept

_STEPS = r"""
      } else if (step.talent_probe !== undefined) {
        const before = requests.length;
        const state = { panelHidden: ids["char-talent-panel"].hidden,
          showDisabled: ids["char-talent-show"].disabled, twinkHidden: ids["char-twink-panel"].hidden };
        ids["char-talent-show"].fire("click"); await tick();
        out.steps.push(Object.assign(state, { status: ids["char-talent-status"].textContent,
          newRequests: requests.slice(before) }));
"""


def _harness() -> str:
    text = kept_ui._harness()
    assert text.count(kept_ui._ANCHOR) == 1
    return text.replace(kept_ui._ANCHOR, _STEPS.lstrip("\n") + kept_ui._ANCHOR, 1)


def _drive(folder: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    original = home_tab._harness
    home_tab._harness = _harness
    try:
        out: dict[str, Any] = home_tab._drive(folder, scenario)
    finally:
        home_tab._harness = original
    return out


def _talent_bodies(step: dict[str, Any]) -> list[dict[str, Any]]:
    return [b for b in hub_tab._bodies(step["newRequests"]) if b["command"] == ["talents", "char"]]


def test_positive_control_a_listed_character_s_click_runs_talents_char(
    server: Any, kept: Path, tmp_path: Path
) -> None:
    probe = _drive(tmp_path / "probe", kept_ui._scenario(server, [{"home": True}]))
    kept_at = {
        kept_ui._kept_at(probe, "Sangraal-Sett"),
        kept_ui._kept_at(probe, "Dangling-Participle"),
    }
    listed = next(i for i in range(len(kept_ui._cards(probe))) if i not in kept_at)
    steps = [{"home_open": listed}, {"talent_probe": True}]
    out = _drive(tmp_path / "node", kept_ui._scenario(server, steps))
    step = out["steps"][-1]
    assert step["panelHidden"] is False and step["showDisabled"] is False
    assert len(_talent_bodies(step)) == 1, step


def test_a_kept_page_offers_no_dead_show_the_talents_constructed(
    server: Any, kept: Path, tmp_path: Path
) -> None:
    probe = _drive(tmp_path / "probe", kept_ui._scenario(server, [{"home": True}]))
    at = kept_ui._kept_at(probe, "Sangraal-Sett")
    steps = [{"kept_open": at}, {"talent_probe": True}]
    out = _drive(tmp_path / "node", kept_ui._scenario(server, steps))
    step = out["steps"][-1]
    assert step["twinkHidden"] is True  # the Twink panel's rule for a kept page
    # The click did nothing: no request, no words.
    assert hub_tab._bodies(step["newRequests"]) == [] and step["status"] == ""
    # Defect: the control is still offered, enabled, on the kept page.
    assert step["panelHidden"] is True or step["showDisabled"] is True, step
