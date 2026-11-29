"""Portraits on the crew rows (M22-10, ADR-0040 (1)): a player's row carries
the portrait address a saved Blizzard profile of that player holds, and
nothing for a player with no saved profile; nothing is fetched and no
address is made up from a name.

CONSTRUCTED INPUT, every byte, as in `test_crew_links.py`: crew books from
`parser/_crew_build.py` inside a copy of the captured install
`fixtures/macos-70888/` (a Forever client, `portal "US"`, so a crew key is
`<First>-<Second>`), and saved profiles written with `bnet.save_profile`
into the redirected user data directory, their portrait addresses invented
in the shape of Blizzard's character-media replies (no Forever media reply
is recorded yet; the owner's `@live` test of M22-11 is). Nothing reads or
writes a real install, and no address is requested.
"""

# ruff: noqa: F811 - `make` is an imported fixture, requested by name

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from wowlab_core import bnet, pictures

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _crew_build import KEY_A, KEY_B, KEY_C, book, player
from test_crewdb import Env, make  # noqa: F401 - the fixture

GAME = "forever"  # `bnet_games.toml`'s game for the capture's version
AVATAR = "https://render.worldofwarcraft.com/us/character/forever/12/345678-avatar.jpg"


def _save(key: str, assets: list[tuple[str, str]]) -> None:
    first, second = key.split("-")
    ok = bnet.PartState(status="ok", fetched_at="2026-11-29T12:00:00Z")
    profile = bnet.BnetProfile(
        game=GAME,
        region="us",
        name=f"{first} {second}",
        first_name=first,
        second_name=second,
        fetched_at="2026-11-29T12:00:00Z",
        character_state=ok,
        equipment_state=bnet.PartState(status="not_asked"),
        portrait=[bnet.BnetAsset(key=k, url=u) for k, u in assets],
        portrait_state=ok,
        guild_state=bnet.PartState(status="not_asked"),
    )
    bnet.save_profile(profile, {})


def _rows(env: Env, *args: str) -> dict[str, dict[str, Any]]:
    result = env.run("crew", "list", "--json", *args)
    assert result.exit_code == 0, result.output
    return {p["key"]: p for p in json.loads(result.stdout)["players"]}


def test_the_game_of_the_capture_is_forever() -> None:
    game = bnet.game_for_version("1.60.1.70888")
    assert game is not None and game.label == GAME


def test_a_saved_profile_gives_its_player_a_portrait_constructed(make: Any) -> None:
    env = make(book({KEY_A: player(), KEY_B: player(), KEY_C: player()}))
    _save(KEY_A, [("inset", AVATAR.replace("avatar", "inset")), ("avatar", AVATAR)])
    _save(KEY_B, [("main-raw", AVATAR.replace("avatar", "main-raw"))])
    rows = _rows(env)
    assert rows[KEY_A]["portrait"] == AVATAR
    assert rows[KEY_B]["portrait"] == AVATAR.replace("avatar", "main-raw")
    # No saved profile: no portrait, and none made up from the name.
    assert rows[KEY_C]["portrait"] is None
    for row in rows.values():
        assert row["portrait"] is None or pictures.portrait_url(row["portrait"]) == row["portrait"]
    shown = env.run("crew", "show", KEY_A, "--json")
    assert shown.exit_code == 0, shown.output
    assert AVATAR in shown.stdout


@pytest.mark.parametrize(
    "url",
    [
        AVATAR + "?x=1",
        AVATAR.replace("https://", "https://user@"),
        AVATAR.replace(".com/", ".com:8443/"),
        AVATAR.replace("/us/", "/us/../"),
    ],
)
def test_constructed_a_saved_address_the_check_refuses_gives_no_portrait(
    make: Any, url: str
) -> None:
    # `bnet` keeps only render-host addresses with a plain path; the row
    # checks once more, so a hand-edited saved file is refused too.
    env = make(book({KEY_A: player()}))
    _save(KEY_A, [("avatar", url)])
    assert _rows(env)[KEY_A]["portrait"] is None


def test_the_list_without_links_still_carries_the_portrait(make: Any) -> None:
    # The Crew tab asks for its list with --no-links; a portrait is not a link.
    env = make(book({KEY_A: player()}))
    _save(KEY_A, [("avatar", AVATAR)])
    row = _rows(env, "--no-links")[KEY_A]
    assert row["portrait"] == AVATAR and row["links"] == []
