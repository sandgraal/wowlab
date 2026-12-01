"""`art`: the resolver of the pictures `wowlab ui` shows (M23-08, ADR-0041 (1)).

The faction is read from the recorded wago.tools export of `ChrRaces` for
1.60.1.70058 (`fixtures/wago/ChrRaces.1.60.1.70058.csv`, its provenance
row in the fixture index), and through `looks.Race` built from those rows.
The resolver cases are `constructed`: an index, pins and picks made here
(SHA-256 names of made-up bytes, made-up SteamGridDB ids), and two stand-in
sources, since the resolver takes all of them as data and reads no file
but the packaged picks.
"""

from __future__ import annotations

import csv
import hashlib
from collections.abc import Sequence
from pathlib import Path

import pytest

from wowlab_core import art, artstore, looks
from wowlab_core.art import CharacterFacts, GameAsset, Pick, Picks
from wowlab_core.artstore import ArtFile, ImageEntry, IndexFile, Pin, Slot

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CHR_RACES = FIXTURES / "wago" / "ChrRaces.1.60.1.70058.csv"


def _rows() -> list[dict[str, str]]:
    with CHR_RACES.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


# ─── faction ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("race_id", "client_file", "faction"),
    [
        (1, "Human", "alliance"),
        (2, "Orc", "horde"),
        (4, "NightElf", "alliance"),
        (5, "Scourge", "horde"),
        (24, "Pandaren", "neutral"),  # a Pandaren who has not chosen a side
        (25, "Pandaren", "alliance"),
        (26, "Pandaren", "horde"),
        (52, "Dracthyr", "alliance"),
        (70, "Dracthyr", "horde"),
        (95, "Skyborne", "alliance"),
        (96, "Skyborne", "horde"),
    ],
)
def test_the_faction_comes_from_chrraces_alliance(
    race_id: int, client_file: str, faction: str
) -> None:
    found = art.race_facts(_rows(), race_id)
    assert found is not None
    assert (found.client_file_string, found.faction) == (client_file, faction)


def test_the_race_name_is_the_tables_name_lang() -> None:
    """M25-08: the name the game shows, which the crew book records of
    another player, so the Crew tab can find that race's icon."""
    rows = _rows()
    names = {r: art.race_facts(rows, r).name for r in (1, 5, 4)}  # type: ignore[union-attr]
    assert names == {1: "Human", 5: "Undead", 4: "Night Elf"}
    assert art.race_facts([{"ID": "7", "Alliance": "0", "Name_lang": " "}], 7).name is None  # type: ignore[union-attr]


def test_every_race_row_gets_the_side_its_alliance_cell_says() -> None:
    rows = _rows()
    assert len(rows) > 50
    for row in rows:
        found = art.race_facts(rows, int(row["ID"]))
        assert found is not None
        want = {"0": "alliance", "1": "horde"}.get(row["Alliance"], "neutral")
        assert found.faction == want, row["ID"]


def test_faction_of_a_looks_race_built_from_the_table() -> None:
    for row in _rows():
        race = looks.Race(
            id=int(row["ID"]),
            name=row["Name_lang"],
            client_file_string=row["ClientFileString"],
            flags=int(row["Flags"]),
            playable_race_bit=int(row["PlayableRaceBit"]),
            faction_id=int(row["FactionID"]),
            alliance=int(row["Alliance"]),
            body_types=(),
        )
        assert art.faction_of(race) == art.race_facts([row], race.id).faction  # type: ignore[union-attr]


def test_a_race_not_in_the_table_or_unreadable_has_no_facts_constructed() -> None:
    assert art.race_facts(_rows(), 9999) is None
    assert art.faction_for_alliance(None) == "neutral"
    assert art.faction_for_alliance(3) == "neutral"


def test_a_side_cell_that_is_not_a_number_says_so_constructed() -> None:
    """Not the same as a race the table lacks: the row is there, its
    `Alliance` cell cannot be read."""
    with pytest.raises(art.ArtError, match=r"race 7's side .* 'x', not a whole number"):
        art.race_facts([{"ID": "7", "Alliance": "x"}], 7)


def test_unit_sex_maps_to_the_race_icons_sex() -> None:
    assert [art.sex_for_unit_sex(v) for v in (2, 3, 1, 0, None)] == [
        "male",
        "female",
        None,
        None,
        None,
    ]


def test_an_unknown_side_skips_faction_pins_and_picks_constructed() -> None:
    """A side that is not known is not neutral: no `faction:` pin or pick
    applies (not even the neutral ones), and the gradient is the neutral
    one."""
    unknown = FACTS.model_copy(update={"faction": None})
    assert art.pin_scopes(unknown) == [f"character:{CHARACTER}"]
    assert not any(k.startswith("faction:") for k in art.pick_keys(unknown))
    neutral_pin = Pin(scope="faction:neutral", slot="background", sha256=_sha("pin-faction"))
    neutral_pick = _pick("faction:neutral", 40)
    got = art.resolve(
        "background",
        unknown.model_copy(update={"character": None}),
        art=ArtFile(pins=[neutral_pin]),
        index=FULL_INDEX,
        picks=Picks(pick=[neutral_pick]),
    )
    assert [c.source for c in got.candidates] == ["install", "game", "gradient"]
    assert got.chosen.gradient == "neutral"
    assert CharacterFacts().faction is None


# ─── the picks file ──────────────────────────────────────────────────────────


def test_the_packaged_picks_file_loads_with_the_first_drafted_set() -> None:
    """M23-16 drafted the first picks for the three sides and Forever, for
    the owner to review; that each id is on the recorded SteamGridDB list
    is `test_artsgdb.test_every_packaged_pick_is_on_the_recorded_first_page`."""
    picks = art.load_picks()
    assert picks.format == 1
    assert {p.for_ for p in picks.pick} == {
        "faction:alliance",
        "faction:horde",
        "faction:neutral",
        "game:forever",
    }
    keyed = [(p.for_, p.slot) for p in picks.pick]
    assert len(keyed) == len(set(keyed)), "one pick per key and slot"
    assert all(p.reason.strip() == p.reason and p.reason for p in picks.pick)


def test_a_pick_reads_with_its_for_key_constructed() -> None:
    picks = art.load_picks(
        'format = 1\n[[pick]]\nfor = "race:NightElf"\nslot = "hero"\n'
        'asset_type = "hero"\nasset_id = 12345\nreason = "Teldrassil at night"\n'
    )
    (pick,) = picks.pick
    assert (pick.for_, pick.slot, pick.store_id) == ("race:NightElf", "hero", "hero-12345")


@pytest.mark.parametrize(
    ("line", "slot", "asset_type"),
    [
        ('for = "race:Night Elf"', "hero", "hero"),  # a space
        ('for = "class:warrior"', "hero", "hero"),  # the class file name is upper case
        ('for = "spec:0"', "hero", "hero"),
        ('for = "faction:pirate"', "hero", "hero"),
        ('for = "realm:Doomhammer"', "hero", "hero"),
        ('for = "faction:horde"', "class_icon", "hero"),  # an icon slot takes icons
        ('for = "faction:horde"', "logo", "icon"),
        ('for = "faction:horde"', "banner", "hero"),
    ],
)
def test_a_bad_pick_is_refused_constructed(line: str, slot: str, asset_type: str) -> None:
    text = (
        f'[[pick]]\n{line}\nslot = "{slot}"\nasset_type = "{asset_type}"\n'
        'asset_id = 1\nreason = "x"\n'
    )
    with pytest.raises(art.ArtError):
        art.load_picks(text)


def test_a_pick_holds_an_id_and_one_line_never_bytes_constructed() -> None:
    base = '[[pick]]\nfor = "game:any"\nslot = "logo"\nasset_type = "logo"\n'
    with pytest.raises(art.ArtError):
        art.load_picks(base + 'asset_id = 1\nreason = "two\\nlines"\n')
    with pytest.raises(art.ArtError):
        art.load_picks(base + 'asset_id = "https://cdn2.steamgriddb.com/x.png"\nreason = "x"\n')
    with pytest.raises(art.ArtError):
        art.load_picks(base + 'asset_id = 1\nreason = "x"\nbytes = "iVBOR"\n')
    with pytest.raises(art.ArtError):
        art.load_picks("not toml = = =")


# ─── resolving ───────────────────────────────────────────────────────────────

CHARACTER = "Doomhammer/Sandgraal"
FACTS = CharacterFacts(
    character=CHARACTER,
    faction="alliance",
    race="NightElf",
    race_id=4,
    class_file="DRUID",
    class_id=11,
    spec_id=102,
    game="forever",
)


def _sha(tag: str) -> str:
    return hashlib.sha256(tag.encode()).hexdigest()


def _entry(
    tag: str, order: int, *, source: str = "steamgriddb", asset: str | None = None
) -> ImageEntry:
    return ImageEntry.model_validate(
        {
            "sha256": _sha(tag),
            "kind": "png",
            "width": 64,
            "height": 64,
            "bytes": 100,
            "source": source,
            "author": "maker" if source == "steamgriddb" else None,
            "asset_id": asset,
            "added_at": "2026-11-30T12:00:00Z",
            "order": order,
        }
    )


def _pick(for_: str, asset_id: int, slot: Slot = "background", asset_type: str = "hero") -> Pick:
    return Pick.model_validate(
        {
            "for": for_,
            "slot": slot,
            "asset_type": asset_type,
            "asset_id": asset_id,
            "reason": f"pick {asset_id}",
        }
    )


class Install:
    def __init__(self, found: dict[art.ArtSlot, str] | None = None) -> None:
        self.found = found or {}
        self.asked: list[art.ArtSlot] = []

    def find(self, slot: art.ArtSlot, facts: CharacterFacts) -> str | None:
        self.asked.append(slot)
        return self.found.get(slot)


class Game:
    def __init__(self, top: GameAsset | None = None, gone: Sequence[str] = ()) -> None:
        self._top = top
        self._gone = frozenset(gone)

    def top(self, slot: Slot, facts: CharacterFacts) -> GameAsset | None:
        return self._top

    def gone(self) -> frozenset[str]:
        return self._gone

    def choices(self, slot: Slot) -> list[GameAsset]:
        return [self._top] if self._top else []


# Every source of every kind, all present in the store.
PICKS = Picks(
    pick=[
        _pick("faction:alliance", 40),
        _pick("game:any", 60),
        _pick("race:NightElf", 30),
        _pick("spec:102", 10),
        _pick("game:forever", 50),
        _pick("class:DRUID", 20),
        _pick("faction:horde", 99),  # another side: never a candidate
        _pick("spec:102", 11, slot="logo", asset_type="logo"),  # another slot
    ]
)
TOP = GameAsset(asset_type="hero", asset_id=70)
FULL_INDEX = IndexFile(
    next_order=12,
    images=[
        _entry("pin-character", 0),
        _entry("pin-faction", 1),
        _entry("install", 2, source="install", asset="1234"),
        *(
            _entry(f"pick-{n}", 3 + i, asset=f"hero-{n}")
            for i, n in enumerate((10, 20, 30, 40, 50, 60))
        ),
        _entry("top", 9, asset="hero-70"),
    ],
)
PINS = [
    Pin(scope=f"character:{CHARACTER}", slot="background", sha256=_sha("pin-character")),
    Pin(scope="faction:alliance", slot="background", sha256=_sha("pin-faction")),
    Pin(scope="faction:horde", slot="background", sha256=_sha("pin-faction")),
    Pin(scope=f"character:{CHARACTER}", slot="logo", sha256=_sha("pin-character")),
]


def _resolve(
    *,
    pins: Sequence[Pin] = PINS,
    index: IndexFile = FULL_INDEX,
    picks: Picks = PICKS,
    level: artstore.ArtLevel = "full",
    install: dict[art.ArtSlot, str] | None = None,
    game: Game | None = None,
    facts: CharacterFacts = FACTS,
) -> art.SlotArt:
    return art.resolve(
        "background",
        facts,
        art=ArtFile(level=level, pins=list(pins)),
        index=index,
        picks=picks,
        install=Install({"background": _sha("install")} if install is None else install),
        game=game if game is not None else Game(TOP),
    )


def _order(got: art.SlotArt) -> list[tuple[str, str | None, int | None]]:
    return [(c.source, c.key, c.asset_id) for c in got.candidates]


def test_the_order_is_pins_install_picks_game_gradient_constructed() -> None:
    got = _resolve()
    assert _order(got) == [
        ("pin", f"character:{CHARACTER}", None),
        ("pin", "faction:alliance", None),
        ("install", None, None),
        ("pick", "spec:102", 10),
        ("pick", "class:DRUID", 20),
        ("pick", "race:NightElf", 30),
        ("pick", "faction:alliance", 40),
        ("pick", "game:forever", 50),
        ("pick", "game:any", 60),
        ("game", None, 70),
        ("gradient", None, None),
    ]
    assert all(c.state == "ready" for c in got.candidates)
    assert got.chosen == got.candidates[0]
    assert got.chosen.sha256 == _sha("pin-character")
    assert got.chosen.url == f"/api/art/{_sha('pin-character')}.png"
    assert got.candidates[-1].gradient == "alliance"


def test_each_source_falls_through_to_the_next_constructed() -> None:
    """Take the candidates out of the store one at a time, front first:
    each time the next one is chosen."""
    expected = [
        _sha("pin-character"),
        _sha("pin-faction"),
        _sha("install"),
        *(_sha(f"pick-{n}") for n in (10, 20, 30, 40, 50, 60)),
        _sha("top"),
    ]
    images = list(FULL_INDEX.images)
    for want in expected:
        got = _resolve(index=IndexFile(images=images))
        assert got.chosen.sha256 == want
        images = [e for e in images if e.sha256 != want]
    got = _resolve(index=IndexFile(images=images))
    assert got.chosen.source == "gradient" and got.chosen.gradient == "alliance"
    assert {c.state for c in got.candidates[:-1]} == {"missing"}
    assert art.needs_fill(got)


def test_a_stale_pick_id_falls_through_to_the_next_pick_constructed() -> None:
    """A pick whose id SteamGridDB no longer serves is `stale` and passed
    over; a pick not yet downloaded is `missing` and passed over too."""
    no_spec = [e for e in FULL_INDEX.images if e.asset_id not in ("hero-10",)]
    got = _resolve(
        pins=[],
        install={},
        index=IndexFile(images=no_spec),
        game=Game(TOP, gone=["hero-10"]),
    )
    spec = got.candidates[1]
    assert (spec.source, spec.asset_id, spec.state) == ("pick", 10, "stale")
    assert got.chosen.asset_id == 20 and got.chosen.key == "class:DRUID"
    # Not known to be gone, only not downloaded: missing, and passed over.
    got = _resolve(pins=[], install={}, index=IndexFile(images=no_spec))
    assert got.candidates[1].state == "missing"
    assert got.chosen.asset_id == 20


def test_a_stale_id_in_every_pick_reaches_the_game_then_the_gradient_constructed() -> None:
    gone = [f"hero-{n}" for n in (10, 20, 30, 40, 50, 60)]
    kept = [e for e in FULL_INDEX.images if e.asset_id not in gone]
    got = _resolve(pins=[], install={}, index=IndexFile(images=kept), game=Game(TOP, gone=gone))
    assert [c.state for c in got.candidates if c.source == "pick"] == ["stale"] * 6
    assert got.chosen.source == "game" and got.chosen.asset_id == 70
    got = _resolve(pins=[], install={}, index=IndexFile(), game=Game(TOP, gone=[*gone, "hero-70"]))
    assert got.chosen.source == "gradient"
    assert got.candidates[-2].state == "stale"


def test_a_pin_whose_image_is_gone_falls_through_constructed() -> None:
    images = [e for e in FULL_INDEX.images if e.sha256 != _sha("pin-character")]
    got = _resolve(index=IndexFile(images=images))
    assert got.candidates[0].state == "missing"
    assert got.chosen.key == "faction:alliance"
    assert not art.needs_fill(got)  # it shows a picture


def test_the_level_turns_sources_off_constructed() -> None:
    got = _resolve(level="install")
    states = {(c.source, c.state) for c in got.candidates}
    # Both pins name SteamGridDB images: off at level install.
    assert [c.state for c in got.candidates[:2]] == ["off", "off"]
    assert got.chosen.source == "install"
    assert all(c.state == "off" for c in got.candidates if c.source in ("pick", "game"))
    assert ("gradient", "ready") in states
    got = _resolve(level="off")
    assert got.chosen.source == "gradient"
    assert all(c.state == "off" for c in got.candidates[:-1])
    assert not art.needs_fill(got)


def test_a_pinned_install_image_shows_at_level_install_constructed() -> None:
    pins = [Pin(scope="faction:alliance", slot="background", sha256=_sha("install"))]
    got = _resolve(pins=pins, level="install")
    assert got.chosen.source == "pin" and got.chosen.sha256 == _sha("install")


def test_another_sides_pins_and_picks_never_apply_constructed() -> None:
    horde = FACTS.model_copy(update={"faction": "horde", "character": None})
    got = _resolve(facts=horde)
    assert [c.key for c in got.candidates if c.source == "pin"] == ["faction:horde"]
    assert ("pick", "faction:horde", 99) in _order(got)
    assert ("pick", "faction:alliance", 40) not in _order(got)
    assert got.candidates[-1].gradient == "horde"


def test_a_character_with_no_facts_gets_the_neutral_gradient_constructed() -> None:
    got = art.resolve(
        "background",
        CharacterFacts(),
        art=ArtFile(),
        index=IndexFile(),
        picks=art.load_picks(),
    )
    assert [c.source for c in got.candidates] == ["install", "game", "gradient"]
    assert got.chosen.gradient == "neutral"


def test_resolve_all_covers_every_slot_in_order_constructed() -> None:
    got = art.resolve_all(FACTS, art=ArtFile(pins=PINS), index=FULL_INDEX, picks=PICKS)
    assert [s.slot for s in got] == list(art.ART_SLOTS)
    assert list(art.SLOTS) == ["background", "hero", "logo", "crest", "class_icon", "spec_icon"]
    assert list(art.ART_SLOTS) == [*art.SLOTS, "race_icon"]
    by_slot = {s.slot: s for s in got}
    assert by_slot["logo"].chosen.source == "pin"
    assert by_slot["background"].chosen.source == "pin"
    assert by_slot["crest"].chosen.source == "gradient"


def test_the_hero_banner_has_no_install_candidate_constructed() -> None:
    """The install has no hero art: the resolver never asks it for one,
    and the hero goes from its pins straight to the picks."""
    install = Install({"hero": _sha("install")})
    hero_picks = Picks(pick=[_pick("faction:alliance", 40, slot="hero")])
    got = art.resolve(
        "hero", FACTS, art=ArtFile(), index=FULL_INDEX, picks=hero_picks, install=install
    )
    assert [c.source for c in got.candidates] == ["pick", "game", "gradient"]
    assert install.asked == []
    assert got.chosen.asset_id == 40


def test_the_race_icon_comes_from_the_install_only_constructed() -> None:
    """`race_icon` is the install's alone: no pin (the store has no such
    slot), no pick and no SteamGridDB picture; the install's icon, else
    the side's gradient tile."""
    pins = [*PINS, Pin(scope="faction:alliance", slot="crest", sha256=_sha("pin-faction"))]
    every_slot = Picks(pick=[_pick("faction:alliance", 40, slot="crest", asset_type="icon")])
    install = Install({"race_icon": _sha("install")})
    got = art.resolve(
        "race_icon",
        FACTS,
        art=ArtFile(pins=pins),
        index=FULL_INDEX,
        picks=every_slot,
        install=install,
        game=Game(TOP),
    )
    assert [c.source for c in got.candidates] == ["install", "gradient"]
    assert got.chosen.source == "install" and got.chosen.sha256 == _sha("install")
    assert install.asked == ["race_icon"]
    missing = art.resolve(
        "race_icon", FACTS, art=ArtFile(), index=IndexFile(), picks=every_slot, game=Game(TOP)
    )
    assert [(c.source, c.state) for c in missing.candidates] == [
        ("install", "missing"),
        ("gradient", "ready"),
    ]
    assert art.needs_fill(missing)
    assert art.store_slot_of("race_icon") is None
    assert art.store_slot_of("crest") == "crest"
    off = art.resolve(
        "race_icon",
        FACTS,
        art=ArtFile(level="off"),
        index=FULL_INDEX,
        picks=every_slot,
        install=install,
    )
    assert off.chosen.source == "gradient" and off.candidates[0].state == "off"


def test_pick_keys_and_pin_scopes_most_specific_first() -> None:
    assert art.pick_keys(FACTS) == [
        "spec:102",
        "class:DRUID",
        "race:NightElf",
        "faction:alliance",
        "game:forever",
        "game:any",
    ]
    assert art.pin_scopes(FACTS) == [f"character:{CHARACTER}", "faction:alliance"]
    assert art.pick_keys(CharacterFacts()) == ["game:any"]
    neutral = CharacterFacts(faction="neutral")
    assert art.pick_keys(neutral) == ["faction:neutral", "game:any"]
    assert art.pin_scopes(neutral) == ["faction:neutral"]


def test_the_stand_in_filler_fills_nothing_and_says_so() -> None:
    filler = art.NotBuiltFiller("steamgriddb", "not built")
    got = filler.fill("hero", FACTS, [])
    assert (got.source, got.state, got.detail, got.added) == (
        "steamgriddb",
        "not_available",
        "not built",
        [],
    )
