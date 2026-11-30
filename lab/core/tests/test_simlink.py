"""`simlink` (M22-17): "Open in WoWSims", the sim's share link from the record.

The oracle the ticket names is a link WoWSims itself made for the same
character, decoded with `wowsimcli decodelink`. An agent cannot make one
without running the sim, so until the owner records it the encoder is
graded on a labelled constructed round trip: the link is read back by
`_simlink_decode`, a reader written in the test from wowsims/forever's own
`.proto` files at the pinned commit (its field numbers typed from them, not
read from wowlab's format file), and every field is checked against the
values expected from the export. The export is the recorded one of
`test_simexport.py` (`snapshots/sim_export/macos-70888-Sandgraal-Rizzen.json`,
the real `macos-70888` record of an Undead warlock with two talents), and
two messages are checked byte for byte against bytes worked out by hand
from protobuf's wire format.

The oracle test (`test_the_sims_own_link_decodes_as_wowlabs`) is skipped
until `fixtures/wowsims/sim-link-oracle.toml` exists: the owner opens the
link wowlab built, exports the sim's own link for the same character with
the Gear and Talents categories, and both are recorded there with a
provenance row (L8). Cases labelled `constructed` change one value of the
export or the format file. No network: nothing here opens an address.
"""

from __future__ import annotations

import base64
import copy
import json
import tomllib
import urllib.parse
import zlib
from pathlib import Path
from typing import Any

import pytest
from _simlink_decode import decode, decode_link, page_and_query, settings_bytes, without_order

from wowlab_core import links, simexport, simlink

TESTS = Path(__file__).resolve().parent
EXPORT = json.loads(
    (TESTS / "snapshots" / "sim_export" / "macos-70888-Sandgraal-Rizzen.json").read_text("ascii")
)
VERSION = "1.60.1.70888"  # the macos-70888 fixture's client
ORACLE = TESTS / "fixtures" / "wowsims" / "sim-link-oracle.toml"
FMT = simexport.load_format()
ORIGIN = "https://www.wowsims.com"
SLOTS = 17  # the sim's ItemSlot 0 to 16 (proto/common.proto)


def _build(export: dict[str, Any] = EXPORT, version: str | None = VERSION) -> simlink.SimLink:
    return simlink.build(export, version=version)


def _expected_items(export: dict[str, Any]) -> list[dict[str, int]]:
    """The export's items as the reader gives them back: one per sim slot,
    an empty one for an empty slot (proto3 leaves out a zero)."""
    items = export["gear"]["items"]
    padded = [*items, *([None] * (SLOTS - len(items)))]
    return [{} if item is None else dict(item) for item in padded]


# ─── the recorded export, read back ──────────────────────────────────────────


def test_the_recorded_export_becomes_the_warlock_page_with_its_settings_constructed() -> None:
    made = _build()
    assert made.url is not None and made.why is None, made.why
    origin, path, query = page_and_query(made.url)
    assert (origin, path, query) == (ORIGIN, "/forever/warlock/dps/", "i=gt")
    assert (made.site, made.site_name, made.label) == ("wowsims", "WoWSims", "Open in WoWSims")
    assert (made.page, made.page_name, made.picked) == (
        "warlock/dps",
        "Warlock",
        "the class's one page",
    )
    settings = without_order(decode_link(made.url))
    assert settings == {
        "api_version": 2,
        "player": {
            "api_version": 2,
            "class": 9,  # the sim's ClassWarlock, the record's class id
            "equipment": {"items": _expected_items(EXPORT)},
            "talents_string": "022",
        },
    }


def test_the_message_is_the_bytes_worked_out_by_hand_constructed() -> None:
    """The whole message for the recorded export, written out from the wire
    format: tag = field << 3 | wire type, varints little-endian base 128."""
    expected = bytes.fromhex(
        "1a5f"  # IndividualSimSettings.player (3, length-delimited), 95 bytes
        "1009"  # Player.class (2, varint) = 9
        "1a52"  # Player.equipment (3), 82 bytes
        "0a00" "0a00" "0a00"  # Head, Neck, Shoulder: empty ItemSpecs
        "0a03" "089414"  # Back: id 2580 (0x94 0x14)
        "0a03" "089214"  # Chest: id 2578
        "0a06" "088f33" "10b063"  # Wrist: id 6543, random_suffix 12720
        "0a06" "088d33" "10c963"  # Hands: id 6541, random_suffix 12745
        "0a06" "08a16e" "10c963"  # Waist: id 14113, random_suffix 12745
        "0a03" "08d521"  # Legs: id 4309
        "0a06" "088933" "10b063"  # Feet: id 6537, random_suffix 12720
        "0a00" "0a00" "0a00" "0a00"  # Fingers and trinkets: empty
        "0a06" "08c814" "10f564"  # Main hand: id 2632, random_suffix 12917
        "0a06" "08e27c" "10b063"  # Off hand: id 15970, random_suffix 12720
        "0a03" "089758"  # Ranged: id 11287
        "ba0203" "303232"  # Player.talents_string (39: 0xba 0x02), "022"
        "b00302"  # Player.api_version (54: 0xb0 0x03) = 2
        "7802"  # IndividualSimSettings.api_version (15) = 2
    )  # fmt: skip
    made = _build()
    assert made.url is not None
    assert settings_bytes(made.url) == expected
    talents = simlink.page_of("warlock", "022", FMT)
    assert talents == ("dps", "Warlock", "the class's one page")


def test_a_one_item_message_by_hand_constructed() -> None:
    data = simlink.encode_settings(1, "5-", [{"id": 300, "enchant": 128}], FMT)
    item = bytes.fromhex("08ac02188001")  # id 300 (0xac 0x02); enchant (3) 128 (0x80 0x01)
    items = bytes([0x0A, len(item)]) + item + bytes.fromhex("0a00") * (SLOTS - 1)
    player = (
        bytes.fromhex("1001")  # class 1
        + bytes([0x1A, len(items)])
        + items
        + bytes.fromhex("ba0202") + b"5-"
        + bytes.fromhex("b00302")
    )  # fmt: skip
    assert data == bytes([0x1A, len(player)]) + player + bytes.fromhex("7802")


def test_fields_are_written_in_number_order_constructed() -> None:
    made = _build()
    assert made.url is not None
    settings = decode_link(made.url)
    assert settings["_order"] == [3, 15]
    assert settings["player"]["_order"] == [2, 3, 39, 54]
    for item in settings["player"]["equipment"]["items"]:
        assert item["_order"] == sorted(item["_order"])


def test_the_hash_is_zlib_then_standard_base64() -> None:
    made = _build()
    assert made.url is not None
    fragment = urllib.parse.urlsplit(made.url).fragment
    raw = base64.b64decode(fragment, validate=True)
    # A zlib stream (`CompressionStream('deflate')`, not 'deflate-raw'): its
    # header's method is deflate and its check bits hold.
    assert raw[0] & 0x0F == 8 and (raw[0] << 8 | raw[1]) % 31 == 0
    assert zlib.decompress(raw) == settings_bytes(made.url)
    assert base64.b64encode(raw).decode("ascii") == fragment


def test_the_shipped_example_is_the_recorded_export() -> None:
    """`link_sites.toml`'s `[[sim.example]]` holds the hash this module makes
    for the recorded export; it decodes to the same message (the compressed
    bytes may differ with the zlib a Python is built with)."""
    [example] = links.load_link_sites().sim.example
    made = _build()
    assert made.url is not None
    assert settings_bytes(example.address) == settings_bytes(made.url)
    assert example.address.split("#")[0] == made.url.split("#")[0]


def test_the_links_categories_are_the_format_files() -> None:
    sim = links.load_link_sites().sim
    assert (sim.query, sim.categories) == ("?i=", FMT.link.categories)
    assert FMT.link.categories == "gt"


def test_the_race_and_the_level_are_listed_as_not_in_the_link() -> None:
    made = _build()
    assert [x.what for x in made.left_out] == ["race", "level"]
    assert made.left_out[0].why == (
        "a link can set the race only by also resetting the spec's options, reaction time and "
        "distance from the target, so it is left out; the pasted text carries it, or choose it "
        "on the sim's page"
    )
    assert "level 60" in made.left_out[1].why
    settings = decode_link(made.url or "")
    assert "race" not in settings["player"] and "unknown" not in settings["player"]


def test_the_note_names_the_page_and_says_it_is_not_confirmed() -> None:
    made = _build()
    assert made.note.startswith("Open in WoWSims opens the sim's Warlock page")
    assert "not yet confirmed" in made.note and "[verify]" not in made.note


def test_an_export_with_neither_talents_nor_gear_gets_no_link_constructed() -> None:
    """A link naming a category it does not carry clears it on the sim's
    page; with nothing to carry there is no link."""
    made = simlink.build(
        {"class": "warlock", "flavor": "forever"},
        version=VERSION,
        left_out=[
            simexport.LeftOut(what="talents", why="the game table TraitNodeEntry is not cached"),
            simexport.LeftOut(what="gear", why="the record has no gear section"),
        ],
    )
    assert made.url is None and made.carries == []
    assert made.why == "the export holds neither gear nor talents to open in the sim"
    assert [(x.what, x.why) for x in made.left_out] == [
        ("talents", "the game table TraitNodeEntry is not cached; the sim's page keeps its own"),
        ("gear", "the record has no gear section; the sim's page keeps its own"),
    ]


@pytest.mark.parametrize(
    ("missing", "letters", "carries"),
    [("talents", "g", ["gear"]), ("gear", "t", ["talents"])],
    ids=lambda v: f"constructed: {v!r}",
)
def test_the_address_names_only_what_the_message_carries_constructed(
    missing: str, letters: str, carries: list[str]
) -> None:
    export = copy.deepcopy(EXPORT)
    export.pop(missing)
    why = f"the export's own reason for the {missing}"
    made = simlink.build(
        export, version=VERSION, left_out=[simexport.LeftOut(what=missing, why=why)]
    )
    assert made.url is not None, made.why
    assert page_and_query(made.url)[2] == f"i={letters}"
    assert made.carries == carries
    player = decode_link(made.url)["player"]
    assert ("equipment" in player, "talents_string" in player) == (
        "gear" in carries,
        "talents" in carries,
    )
    assert (missing, f"{why}; the sim's page keeps its own") in [
        (x.what, x.why) for x in made.left_out
    ]
    assert f"with this character's {carries[0]}, after" in made.note
    assert "gear and talents" not in made.note
    assert ("bonus stats" in made.note) is ("gear" in carries)
    assert ("does not know is left empty" in made.note) is ("gear" in carries)


def test_an_empty_talent_string_is_carried_as_no_points_constructed() -> None:
    export = {**copy.deepcopy(EXPORT), "talents": ""}
    made = _build(export)
    assert made.url is not None and page_and_query(made.url)[2] == "i=gt"
    assert "talents_string" not in decode_link(made.url)["player"]  # proto3: "" is not written
    assert made.carries == ["gear", "talents"]


@pytest.mark.parametrize(
    "talents", ["-----", "1-2-3-4", "---", "1 2", "+1"], ids=lambda v: f"constructed: {v!r}"
)
def test_a_talent_string_of_more_trees_than_the_class_has_is_refused_constructed(
    talents: str,
) -> None:
    made = _build({**copy.deepcopy(EXPORT), "talents": talents})
    assert made.url is None and made.why == "the talent string is not one the sim's link takes"


def test_the_note_says_what_opening_replaces_and_saves() -> None:
    note = _build().note
    assert (
        "replaces the page's gear and talents, resets its bonus stats and turns its item " in note
    )
    assert "saves that over its own saved settings for that page" in note
    assert "does not know is left empty there without a warning" in note


# ─── the page ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("klass", "talents", "spec", "name"),
    [
        ("druid", "1-05", "feralcat", "Druid Feral Cat"),
        ("druid", "5-5", "balance", "Druid Balance"),  # a tie: the first tree
        ("druid", "--1", "restoration", "Druid Restoration"),
        ("druid", None, "balance", "Druid Balance"),
        ("druid", "000", "balance", "Druid Balance"),
        ("priest", "5-5-55", "dps", "Priest DPS"),
        ("priest", "55", "healer", "Priest Healer"),
        ("warrior", "1-2-3", "protection", "Warrior Protection"),
        ("paladin", "", "retribution", "Paladin Retribution"),
        ("mage", "0-0-5", "dps", "Mage"),
    ],
    ids=lambda v: f"constructed: {v!r}",
)
def test_the_page_is_the_tree_with_the_most_points(
    klass: str, talents: str | None, spec: str, name: str
) -> None:
    got, got_name, picked = simlink.page_of(klass, talents, FMT)
    assert (got, got_name) == (spec, name)
    assert picked


def test_the_picked_words_name_the_tree() -> None:
    assert simlink.page_of("druid", "5-5", FMT)[2] == (
        "the page of the talent tree with the most points, Balance; the class's other pages "
        "are Feral Cat, Feral Bear, Restoration"
    )
    assert simlink.page_of("druid", "0-55", FMT)[2] == (
        "the page of the talent tree with the most points, Feral Combat; the class's other "
        "pages are Balance, Feral Bear, Restoration"
    )
    assert simlink.page_of("shaman", None, FMT)[2] == (
        "the export has no talent string to choose a page by; the class's other pages are "
        "Enhancement, Restoration"
    )
    assert simlink.page_of("shaman", "000-0", FMT)[2] == (
        "the record has no talent points to choose a page by; the class's other pages are "
        "Enhancement, Restoration"
    )
    assert simlink.page_of("warlock", "022", FMT)[2] == "the class's one page"


def test_every_class_has_a_page_per_tree_and_every_page_is_the_sims() -> None:
    # The sim's 18 pages at the pinned commit (`ui/specs/<class>/<spec>/`).
    sims = {
        "druid": {"balance", "feralbear", "feralcat", "restoration"},
        "hunter": {"dps"},
        "mage": {"dps"},
        "paladin": {"holy", "protection", "retribution"},
        "priest": {"dps", "healer"},
        "rogue": {"dps"},
        "shaman": {"elemental", "enhancement", "restoration"},
        "warlock": {"dps"},
        "warrior": {"dps", "protection"},
    }
    assert set(FMT.link.pages) == set(sims)
    for klass, pages in FMT.link.pages.items():
        assert set(pages.names) == sims[klass], klass
        assert {*pages.trees, pages.default} <= sims[klass]
        assert len(pages.trees) == len(FMT.talents[klass].trees)


# ─── what the link refuses ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("change", "words"),
    [
        (lambda e: e.update({"class": "monk"}), "no class the sim has"),
        (lambda e: e.pop("class"), "no class the sim has"),
        (lambda e: e.update({"talents": "02a"}), "talent string"),
        (lambda e: e.update({"talents": 22}), "talent string"),
        (lambda e: e.update({"talents": "0" * 300}), "talent string"),
        (lambda e: e.update({"gear": {"items": "x"}}), "not a list of slots"),
        (lambda e: e.update({"gear": {"items": [None] * 18}}), "more than the sim's 17 slots"),
        (lambda e: e["gear"]["items"].__setitem__(3, {"id": -1}), "not a number"),
        (lambda e: e["gear"]["items"].__setitem__(3, {"id": 1 << 31}), "not a number"),
        (lambda e: e["gear"]["items"].__setitem__(3, {"id": True}), "not a number"),
        (lambda e: e["gear"]["items"].__setitem__(3, {"id": 1, "gems": [1]}), "holds gems"),
        (lambda e: e["gear"]["items"].__setitem__(3, "2580"), "not an item"),
    ],
    ids=lambda v: f"constructed: {v!r}" if isinstance(v, str) else "constructed",
)
def test_an_export_the_link_cannot_carry_gives_no_link_and_why_constructed(
    change: Any, words: str
) -> None:
    export = copy.deepcopy(EXPORT)
    change(export)
    made = _build(export)
    assert made.url is None and made.why is not None and words in made.why, made.why
    assert made.site == "wowsims" and made.note == f"No Open in WoWSims link: {made.why}."


def test_a_version_with_no_room_gets_no_link() -> None:
    for version in (None, "11.0.2.56000"):
        made = _build(version=version)
        assert made.url is None and made.why is not None and "WoWSims" in made.why


def test_the_varint_boundaries_constructed() -> None:
    def one(value: int) -> bytes:
        items = [{"id": value}]
        data = simlink.encode_settings(1, None, items, FMT)
        decoded = decode(data)
        assert decoded["player"]["equipment"]["items"][0] == {"id": value, "_order": [1]}
        return data

    assert b"\x08\x7f" in one(127)
    assert b"\x08\x80\x01" in one(128)
    assert b"\x08\xff\xff\xff\xff\x07" in one((1 << 31) - 1)


# ─── the format file's [link] ────────────────────────────────────────────────


def _format_text() -> str:
    return (Path(simexport.__file__).parent / simexport.FORMAT_FILE).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("player_talents = 39", "player_talents = 0"),
        ("player_talents = 39", "player_talents = 2"),
        ("item_enchant = 3", "item_enchant = 1"),
        ('categories = "gt"', 'categories = "g&t"'),
        ("api_version = 2\n", "api_version = 0\n"),
        ("[link.pages.rogue]", "[link.pages.monk]"),
        ('trees = ["dps", "dps", "protection"]', 'trees = ["dps", "protection"]'),
        ('default = "retribution"', 'default = "tank"'),
        (
            'names = { dps = "DPS", healer = "Healer" }',
            'names = { dps = "<b>DPS</b>", healer = "Healer" }',
        ),
    ],
    ids=lambda v: f"constructed: {v!r}",
)
def test_a_link_section_out_of_shape_is_refused_constructed(old: str, new: str) -> None:
    text = _format_text()
    assert text.count(old) == 1
    with pytest.raises(simexport.FormatError):
        simexport.parse_format(text.replace(old, new))


def test_the_field_numbers_are_those_the_reader_was_written_from() -> None:
    f = FMT.link.fields
    assert (f.settings_api_version, f.settings_player) == (15, 3)
    assert (f.player_api_version, f.player_class, f.player_equipment, f.player_talents) == (
        54,
        2,
        3,
        39,
    )
    assert (f.equipment_items, f.item_id, f.item_random_suffix, f.item_enchant) == (1, 1, 2, 3)
    assert "proto/api.proto" in FMT.source.read and "ui/sim/state/sim_links.ts" in FMT.source.read


# ─── the oracle: a link the sim itself made (the owner's, once recorded) ─────


@pytest.mark.skipif(
    not ORACLE.exists(),
    reason="M22-17 oracle: the owner's sim-made link is not yet recorded "
    "(fixtures/wowsims/sim-link-oracle.toml)",
)
def test_the_sims_own_link_decodes_as_wowlabs() -> None:
    """The owner opened `wowlab_link` (wowlab's) in WoWSims, then exported
    the sim's own link for the same character with the Gear and Talents
    categories (`sim_link`). Every field wowlab writes decodes the same in
    both, and wowlab's encoder, given the sim's decoded class, talents and
    items, writes them back the same."""
    oracle = tomllib.loads(ORACLE.read_text(encoding="utf-8"))
    ours, theirs = decode_link(oracle["wowlab_link"]), decode_link(oracle["sim_link"])
    assert page_and_query(oracle["sim_link"])[:2] == page_and_query(oracle["wowlab_link"])[:2]

    def fields(settings: dict[str, Any]) -> dict[str, Any]:
        player = settings["player"]
        items = [
            {k: v for k, v in item.items() if k in ("id", "random_suffix", "enchant")}
            for item in player.get("equipment", {}).get("items", [])
        ]
        return {
            "class": player.get("class"),
            "talents_string": player.get("talents_string", ""),
            "items": items,
        }

    assert fields(theirs) == fields(ours)
    mine = fields(theirs)
    again = simlink.encode_settings(
        mine["class"], mine["talents_string"] or None, [i or None for i in mine["items"]], FMT
    )
    assert fields(decode(again)) == mine
