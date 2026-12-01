# Probe from review of m25/02-addon-install-dialog; reproduces an install that lands while the dialog, its game changed mid-run, never says so nor offers Undo
"""CONSTRUCTED INPUT: the two-flavor install of
test_ui_addon_install_dialog.py (captured `fixtures/macos/` copied into
`tmp_path`, a second flavor folder made from it).

The game picker stays live while Install runs. Changing it then starts a
new plan, which drops the install's result: the files are written into the
first game, the dialog shows a plan for the second, says nothing of the
install, and offers no Undo for it.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_ui_addon_install_dialog as dialog
from test_ui_addon_install_dialog import TOC, _drive, serve  # noqa: F401
from test_ui_confirm import FLAVOR, SECOND

_RACE = r"""
      } else if (step.addon_race !== undefined) {
        const before = requests.length;
        ids["addon-dialog-install"].fire("click");
        ids["addon-dialog-flavor"].value = step.addon_race;
        ids["addon-dialog-flavor"].fire("change"); await settle();
        out.steps.push({ addon: addonView(), newRequests: requests.slice(before) });
"""


def _with_race(monkeypatch: Any) -> None:
    monkeypatch.setattr(dialog, "_STEPS", dialog._STEPS + _RACE.lstrip("\n"))


def test_control_install_without_a_change_is_said_constructed(
    serve: Any,  # noqa: F811
    tmp_path: Path,
) -> None:
    """Positive control: the same install, the picker left alone, says
    Installed and offers Undo."""
    served = serve(second=True)
    _, installed = _drive(
        served,
        tmp_path / "node",
        [{"addon_open": True}, {"addon_click": "addon-dialog-install"}],
    )
    assert installed["addon"]["status"].startswith("Installed."), installed["addon"]
    assert installed["addon"]["undo"]["hidden"] is False


def test_changing_the_game_while_installing_hides_the_install_constructed(
    serve: Any,  # noqa: F811
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    _with_race(monkeypatch)
    served = serve(second=True)
    _, after = _drive(
        served,
        tmp_path / "node",
        [{"addon_open": True}, {"addon_race": SECOND}],
    )
    view = after["addon"]
    # Something was written into one of the two games ...
    landed = [f for f in (FLAVOR, SECOND) if (served.root / f / TOC).is_file()]
    # ... and the dialog says so, with Undo for it.
    assert not landed or (view["status"].startswith("Installed.") and not view["undo"]["hidden"]), (
        landed,
        view,
    )
