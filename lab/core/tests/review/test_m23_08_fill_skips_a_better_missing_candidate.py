# Probe from review of m23/08-art-resolver; reproduces `needs_fill` refusing to
# fill a slot whose better candidate (install art, a race pick) is missing once
# a less specific SteamGridDB picture, fetched for another character, is stored.
"""Constructed: made-up image hashes and SteamGridDB ids, two stand-in sources.

ADR-0041 (1) orders install art and the packaged picks before the game's top
SteamGridDB asset, and its Consequences say per-character theming is a data
change (a pick). `art.needs_fill` asks for a fill only while the slot shows
its gradient, so the first character filled (whose fill also downloads the
game's top picture, `test_cli_art.py::test_fill_asks_each_source_for_what_it_
serves_by_level` asserts SteamGridDB is asked for every store slot) leaves
the shared top picture in the store, and every later character of any race
or class then shows it: its own install class icon or race pick is never
asked for, by `art fill` or by the UI's trigger.
"""

from __future__ import annotations

import hashlib

from wowlab_core import art
from wowlab_core.art import CharacterFacts, GameAsset
from wowlab_core.artstore import ArtFile, ImageEntry, IndexFile


def _sha(tag: str) -> str:
    return hashlib.sha256(tag.encode()).hexdigest()


def _entry(tag: str, order: int, *, source: str, asset: str | None = None) -> ImageEntry:
    return ImageEntry.model_validate(
        {
            "sha256": _sha(tag),
            "kind": "png",
            "width": 64,
            "height": 64,
            "bytes": 100,
            "source": source,
            "asset_id": asset,
            "added_at": "2026-11-30T00:00:00Z",
            "order": order,
        }
    )


class _Install:
    """The install has a class icon for the mage only (already decoded)."""

    def find(self, slot: art.ArtSlot, facts: CharacterFacts) -> str | None:
        if slot == "class_icon":
            return _sha(f"install-{facts.class_file}")
        return None


class _Game:
    def top(self, slot: art.Slot, facts: CharacterFacts) -> GameAsset | None:
        return GameAsset(asset_type="icon", asset_id=70) if slot == "class_icon" else None

    def gone(self) -> frozenset[str]:
        return frozenset()

    def choices(self, slot: art.Slot) -> list[GameAsset]:
        return []


WARLOCK = CharacterFacts(
    character="Realm/Warlock", faction="horde", race="Scourge", class_file="WARLOCK"
)


def _resolve(index: IndexFile) -> art.SlotArt:
    return art.resolve(
        "class_icon",
        WARLOCK,
        art=ArtFile(),
        index=index,
        picks=art.Picks(),
        install=_Install(),
        game=_Game(),
    )


def test_positive_control_an_empty_store_asks_for_a_fill_constructed() -> None:
    got = _resolve(IndexFile())
    assert got.chosen.source == "gradient"
    assert art.needs_fill(got)


def test_a_shared_top_picture_shadows_the_warlocks_missing_install_icon_constructed() -> None:
    # The mage's fill stored its install icon and the game's top icon.
    index = IndexFile(
        next_order=2,
        images=[
            _entry("install-MAGE", 0, source="install"),
            _entry("top", 1, source="steamgriddb", asset="icon-70"),
        ],
    )
    got = _resolve(index)
    assert [(c.source, c.state) for c in got.candidates[:2]] == [
        ("install", "missing"),
        ("game", "ready"),
    ]
    # The warlock's own class icon, ranked first, is missing; a fill would get it.
    assert art.needs_fill(got), "the install's warlock icon is never asked for"


def test_a_shared_top_hero_shadows_a_missing_race_pick_constructed() -> None:
    picks = art.load_picks(
        '[[pick]]\nfor = "race:Scourge"\nslot = "hero"\nasset_type = "hero"\n'
        'asset_id = 30\nreason = "Undercity"\n'
    )

    class _TopHero(_Game):
        def top(self, slot: art.Slot, facts: CharacterFacts) -> GameAsset | None:
            return GameAsset(asset_type="hero", asset_id=71) if slot == "hero" else None

    index = IndexFile(
        next_order=1, images=[_entry("top-hero", 0, source="steamgriddb", asset="hero-71")]
    )
    got = art.resolve(
        "hero",
        WARLOCK,
        art=ArtFile(),
        index=index,
        picks=picks,
        install=_Install(),
        game=_TopHero(),
    )
    assert [(c.source, c.state) for c in got.candidates[:2]] == [
        ("pick", "missing"),
        ("game", "ready"),
    ]
    assert art.needs_fill(got), "the race pick is never fetched once the top hero is stored"
