# Probe from review of m25/03-character-banner; reproduces the banner showing a stored non-pin hero and crest over the player's pinned background and class icon (M25-03 "the player's pins first").

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_ui_account import both, no_env_flavor
from test_ui_art_page import (
    NEWER,
    _address,
    _drive,
    _pin,
    _ready,
    _stock_both,
    _views,
    home,
    install,
    scene,
    server,
)
from test_ui_character import timed

__all__ = ["both", "home", "install", "no_env_flavor", "scene", "server", "timed"]


def _banner(scene: Any, tmp_path: Path, chosen: dict[str, Any]) -> dict[str, Any]:
    scenario = scene([{"char_tab": True}, {"art": True}])
    _stock_both(scenario, NEWER, "horde", chosen)
    [view] = _views(_drive(tmp_path / "node", scenario))
    return view


def test_positive_control_a_pin_on_the_first_slot_leads_constructed(
    scene: Any, tmp_path: Path
) -> None:
    view = _banner(
        scene,
        tmp_path,
        {
            "hero": _pin("hero"),
            "background": _ready("background"),
            "crest": _pin("crest"),
            "class_icon": _ready("class_icon"),
        },
    )
    assert view["hero"]["pic"]["src"] == _address("hero")
    assert view["mark"]["pic"]["src"] == _address("crest")


def test_a_pinned_background_leads_a_picked_hero_constructed(scene: Any, tmp_path: Path) -> None:
    """The player pinned a background; the hero is wowlab's own pick. The
    pin should lead the banner's art."""
    view = _banner(scene, tmp_path, {"hero": _ready("hero"), "background": _pin("background")})
    assert view["hero"]["pic"]["src"] == _address("background"), view["hero"]


def test_a_pinned_class_icon_leads_a_picked_crest_constructed(scene: Any, tmp_path: Path) -> None:
    """The player pinned a class icon; the crest is wowlab's own pick. The
    pin should be the banner's mark."""
    view = _banner(scene, tmp_path, {"crest": _ready("crest"), "class_icon": _pin("class_icon")})
    assert view["mark"]["pic"]["src"] == _address("class_icon"), view["mark"]
