"""`pictures` (M22-10, ADR-0040 (1)): the address of every picture the page
shows, built and checked here.

The icon chain is graded on the wago.tools recordings under
`fixtures/wago/` (L8; each has a provenance row): at 1.60.1.70888 the
`Item` subset of the twink panel's 157 items with the
`ItemModifiedAppearance`, `ItemAppearance` and `ManifestInterfaceData`
lines those items name; at 1.60.1.71037 the `SpellMisc` lines of the 59
spells of the `SpellCooldowns` subset and their `ManifestInterfaceData`
lines. No test reaches the network (ADR-0012). Cases labelled
`constructed` are hostile names and addresses, and tables edited to hold
them.
"""

from __future__ import annotations

import csv
import shutil
import urllib.parse
from pathlib import Path

import pytest

from wowlab_core import bnet, gamedata, pictures

WAGO = Path(__file__).resolve().parent / "fixtures" / "wago"
ITEMS_BUILD = "1.60.1.70888"
SPELLS_BUILD = "1.60.1.71037"
ICONS = "https://wow.zamimg.com/images/wow/icons/medium/"


def _cache(tmp_path: Path, build: str, tables: tuple[str, ...]) -> Path:
    cache = tmp_path / "m22-10-gamedata"
    folder = cache / "tables" / build
    folder.mkdir(parents=True, exist_ok=True)
    for table in tables:
        shutil.copyfile(WAGO / f"{table}.{build}.subset.csv", folder / f"{table}.csv")
    return cache


def _rows(table: str, build: str) -> list[dict[str, str]]:
    with (WAGO / f"{table}.{build}.subset.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _round_trips(url: str) -> bool:
    return urllib.parse.urlunsplit(urllib.parse.urlsplit(url)) == url


# ─── the origins ─────────────────────────────────────────────────────────────


def test_the_two_origins_are_the_adrs_hosts() -> None:
    assert dict(pictures.ORIGINS) == {
        "icon": "https://wow.zamimg.com",
        "portrait": "https://render.worldofwarcraft.com",
    }
    assert f"https://{bnet.RENDER_HOST}" == pictures.PORTRAIT_ORIGIN


# ─── icon names from the game's file names ───────────────────────────────────


def test_every_recorded_icon_file_gives_its_cdn_name() -> None:
    rows = _rows("ManifestInterfaceData", ITEMS_BUILD) + _rows(
        "ManifestInterfaceData", SPELLS_BUILD
    )
    assert rows
    for row in rows:
        assert row["FilePath"].lower() == "interface\\icons\\", row
        name = pictures.icon_name(row["FileName"])
        assert name == row["FileName"][: -len(".blp")].lower(), row
        url = pictures.icon_url(name)
        assert url == f"{ICONS}{name}.jpg" and _round_trips(url)


@pytest.mark.parametrize(
    ("file_name", "name"),
    [
        ("INV_Sword_04.blp", "inv_sword_04"),
        ("ABILITY_DRUID_NOURISH.BLP", "ability_druid_nourish"),
        ("Achievement_BG_winWSG_3-0.blp", "achievement_bg_winwsg_3-0"),
        # Recorded 2026-11-29: the CDN names a file with spaces with hyphens.
        ("ACHIEVEMENT_GUILDPERK_CHUG A LUG.BLP", "achievement_guildperk_chug-a-lug"),
    ],
)
def test_real_file_name_shapes(file_name: str, name: str) -> None:
    # Each is a FileName of the full ManifestInterfaceData download of
    # 1.60.1.71037 (docs/DATA_SOURCES.md, 2026-11-29).
    assert pictures.icon_name(file_name) == name


@pytest.mark.parametrize(
    "file_name",
    [
        pytest.param("Achievement_Boss_Kael'thasSunstrider_01.blp", id="real-apostrophe"),
        pytest.param("Ability_Druid_Mangle.tga.blp", id="real-two-dots"),
        pytest.param("Achievement_Boss_Archimonde .blp", id="real-trailing-space"),
        pytest.param("INV_Sword_04", id="constructed-no-extension"),
        pytest.param("INV_Sword_04.png", id="constructed-other-extension"),
        pytest.param("../INV_Sword_04.blp", id="constructed-dot-dot"),
        pytest.param("a/INV_Sword_04.blp", id="constructed-slash"),
        pytest.param("a\\INV_Sword_04.blp", id="constructed-backslash"),
        pytest.param("INV%2fx.blp", id="constructed-percent"),
        pytest.param("INV?x=1.blp", id="constructed-query"),
        pytest.param("INV#x.blp", id="constructed-fragment"),
        pytest.param("INV_Swörd.blp", id="constructed-unicode"),
        pytest.param("INV" + chr(0x2215) + "x.blp", id="constructed-division-slash"),
        pytest.param("INV" + chr(0x202E) + "x.blp", id="constructed-bidi"),
        pytest.param("INV  x.blp", id="constructed-two-spaces"),
        pytest.param(" INV.blp", id="constructed-leading-space"),
        pytest.param(".blp", id="constructed-empty-name"),
        pytest.param("", id="constructed-empty"),
        pytest.param("I" * 97 + ".blp", id="constructed-too-long"),
        pytest.param(None, id="constructed-none"),
        pytest.param(42, id="constructed-number"),
    ],
)
def test_a_file_name_outside_the_rule_has_no_icon(file_name: object) -> None:
    assert pictures.icon_name(file_name) is None


@pytest.mark.parametrize(
    "name",
    [
        "../inv_sword_04",
        "inv/sword",
        "inv\\sword",
        "..",
        ".",
        "inv.sword",
        "inv?x=1",
        "inv#x",
        "inv%2e%2e",
        "inv%2fx",
        "INV_Sword_04",
        "inv sword",
        "inv_swörd",
        "inv" + chr(0x2215) + "x",
        "inv\u0000x",
        "inv\nx",
        "@evil.example",
        "inv:x",
        "",
        "a" * 97,
        None,
        7,
    ],
)
def test_constructed_hostile_icon_names_are_refused(name: object) -> None:
    assert pictures.icon_url(name) is None


def test_an_icon_address_is_the_cdn_path_exactly() -> None:
    url = pictures.icon_url("inv_sword_04")
    assert url == "https://wow.zamimg.com/images/wow/icons/medium/inv_sword_04.jpg"
    parts = urllib.parse.urlsplit(url)
    assert (parts.scheme, parts.netloc, parts.query, parts.fragment) == (
        "https",
        "wow.zamimg.com",
        "",
        "",
    )
    assert parts.username is None and parts.password is None and parts.port is None
    assert _round_trips(url)


# ─── portraits ───────────────────────────────────────────────────────────────

PORTRAIT = "https://render.worldofwarcraft.com/us/character/forever/12/345678-avatar.jpg"


@pytest.mark.parametrize(
    "url",
    [
        PORTRAIT,
        "https://render.worldofwarcraft.com/classic-us/character/x/1/2-main-raw.png",
    ],
)
def test_constructed_a_render_address_is_kept_as_given(url: str) -> None:
    # The shape of a character-media `value` (constructed: no Forever reply
    # with media is recorded yet; the owner's `@live` test of M22-11 is).
    assert pictures.portrait_url(url) == url and _round_trips(url)


@pytest.mark.parametrize(
    "url",
    [
        PORTRAIT.replace("https://", "http://"),
        PORTRAIT.replace("render.", "renders."),
        PORTRAIT.replace(".com/", ".com.evil.example/"),
        PORTRAIT.replace("https://", "https://user@"),
        PORTRAIT.replace("https://", "https://user:pass@"),
        PORTRAIT.replace(".com/", ".com:443/"),
        PORTRAIT.replace("https://render", "https://RENDER"),
        PORTRAIT + "?x=1",
        PORTRAIT + "?",
        PORTRAIT + "#x",
        PORTRAIT.replace("/us/", "/us/../"),
        PORTRAIT.replace("/us/", "/us/./"),
        PORTRAIT.replace("/us/", "/us//"),
        PORTRAIT.replace("/us/", "/%2e%2e/"),
        PORTRAIT.replace("/us/", "/u s/"),
        PORTRAIT.replace("/us/", "/üs/"),
        PORTRAIT.replace("/us/", "/us\\"),
        PORTRAIT + " ",
        "https://render.worldofwarcraft.com",
        "https://render.worldofwarcraft.com/",
        "javascript:alert(1)",
        "data:image/png;base64,AAAA",
        "//render.worldofwarcraft.com/us/x.jpg",
        "https://wow.zamimg.com/images/wow/icons/medium/inv_sword_04.jpg",
        "https://render.worldofwarcraft.com/" + "a" * 600,
        "",
        None,
        3,
    ],
)
def test_constructed_hostile_portrait_addresses_are_refused(url: object) -> None:
    assert pictures.portrait_url(url) is None


def test_constructed_the_row_picture_is_the_avatar_first() -> None:
    def asset(key: str, url: str) -> bnet.BnetAsset:
        return bnet.BnetAsset(key=key, url=url)

    inset = PORTRAIT.replace("avatar", "inset")
    assert pictures.portrait_of([asset("inset", inset), asset("avatar", PORTRAIT)]) == PORTRAIT
    assert pictures.portrait_of([asset("inset", inset)]) == inset
    assert pictures.portrait_of([asset("avatar", PORTRAIT + "?x"), asset("inset", inset)]) == inset
    assert pictures.portrait_of([asset("other", PORTRAIT)]) is None
    assert pictures.portrait_of([]) is None


# ─── item icons from the recorded tables ─────────────────────────────────────


def test_item_icons_follow_the_recorded_chain(tmp_path: Path) -> None:
    cache = _cache(tmp_path, ITEMS_BUILD, pictures.ITEM_ICON_TABLES)
    items = {int(r["ID"]): r["IconFileDataID"] for r in _rows("Item", ITEMS_BUILD)}
    got = pictures.item_icons(items, ITEMS_BUILD, cache_dir=cache)
    assert got is not None
    # Every one of the 157 has an icon: 120 their own, 37 (each a
    # `IconFileDataID` of 0) the default icon of their appearance.
    assert set(got) == set(items) and len(items) == 157
    assert sum(1 for f in items.values() if f == "0") == 37
    assert got[2578] == ICONS + "inv_chest_fur.jpg"  # Sandgraal's worn chest (Item)
    assert got[2580] == ICONS + "inv_misc_cape_07.jpg"
    assert items[253937] == "0" and got[253937] == ICONS + "inv_pants_01.jpg"  # appearance
    assert items[276897] == "0" and got[276897] == ICONS + "inv_misc_book_06.jpg"
    assert all(_round_trips(u) and u.startswith(ICONS) for u in got.values())


def test_only_the_items_asked_are_answered(tmp_path: Path) -> None:
    cache = _cache(tmp_path, ITEMS_BUILD, pictures.ITEM_ICON_TABLES)
    got = pictures.item_icons([2578, 999999999, -1, 0], ITEMS_BUILD, cache_dir=cache)
    assert got == {2578: ICONS + "inv_chest_fur.jpg"}
    assert pictures.item_icons([], ITEMS_BUILD, cache_dir=cache) == {}


def test_no_cached_tables_means_no_icons_and_no_request(tmp_path: Path) -> None:
    cache = tmp_path / "m22-10-empty"
    assert pictures.item_icons([2578], ITEMS_BUILD, cache_dir=cache) is None
    assert pictures.spell_icons([100], SPELLS_BUILD, cache_dir=cache) is None
    only_items = _cache(tmp_path, ITEMS_BUILD, ("Item",))
    assert pictures.item_icons([2578], ITEMS_BUILD, cache_dir=only_items) is None
    assert not (cache / "tables").exists()  # nothing was written


def test_without_the_appearance_tables_an_items_own_icon_still_shows(tmp_path: Path) -> None:
    cache = _cache(tmp_path, ITEMS_BUILD, ("Item", "ManifestInterfaceData"))
    got = pictures.item_icons([2578, 253937], ITEMS_BUILD, cache_dir=cache)
    assert got == {2578: ICONS + "inv_chest_fur.jpg"}


def test_constructed_a_hostile_file_name_in_the_table_gives_no_icon(tmp_path: Path) -> None:
    cache = _cache(tmp_path, ITEMS_BUILD, pictures.ITEM_ICON_TABLES)
    path = cache / "tables" / ITEMS_BUILD / "ManifestInterfaceData.csv"
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    file_id = next(r for r in _rows("Item", ITEMS_BUILD) if r["ID"] == "2578")["IconFileDataID"]
    other = next(r for r in _rows("Item", ITEMS_BUILD) if r["ID"] == "2580")["IconFileDataID"]
    edited = []
    for line in lines:
        if line.startswith(f"{file_id},"):
            line = f'{file_id},Interface\\ICONS\\,"../../x?y=1.blp"\n'
        elif line.startswith(f"{other},"):
            line = f"{other},Interface\\Buttons\\,INV_Misc_Cape_07.blp\n"
        edited.append(line)
    path.write_text("".join(edited), encoding="utf-8")
    got = pictures.item_icons([2578, 2580, 2585], ITEMS_BUILD, cache_dir=cache)
    assert got == {2585: ICONS + "inv_chest_cloth_13.jpg"}


def test_a_malformed_build_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        pictures.item_icons([1], "../1.2.3.4", cache_dir=tmp_path)


def test_constructed_a_malformed_table_raises_as_gamedata_says(tmp_path: Path) -> None:
    cache = _cache(tmp_path, ITEMS_BUILD, pictures.ITEM_ICON_TABLES)
    (cache / "tables" / ITEMS_BUILD / "Item.csv").write_bytes(b"ID,IconFileDataID\n1,2,3\n")
    with pytest.raises(gamedata.MalformedTable):
        pictures.item_icons([1], ITEMS_BUILD, cache_dir=cache)


# ─── spell icons ─────────────────────────────────────────────────────────────


def test_spell_icons_follow_the_recorded_chain(tmp_path: Path) -> None:
    cache = _cache(tmp_path, SPELLS_BUILD, pictures.SPELL_ICON_TABLES)
    spells = [int(r["SpellID"]) for r in _rows("SpellMisc", SPELLS_BUILD)]
    got = pictures.spell_icons(spells, SPELLS_BUILD, cache_dir=cache)
    assert got is not None and set(got) == set(spells) and len(spells) == 59
    assert got[100] == ICONS + "ability_warrior_charge.jpg"  # Charge
    assert got[348] == ICONS + "spell_fire_immolation.jpg"  # Immolate
    assert all(_round_trips(u) for u in got.values())


def test_constructed_the_spell_row_of_difficulty_zero_wins(tmp_path: Path) -> None:
    cache = _cache(tmp_path, SPELLS_BUILD, pictures.SPELL_ICON_TABLES)
    path = cache / "tables" / SPELLS_BUILD / "SpellMisc.csv"
    rows = _rows("SpellMisc", SPELLS_BUILD)
    charge = next(r for r in rows if r["SpellID"] == "100")
    immolate = next(r for r in rows if r["SpellID"] == "348")
    # A second Charge row, of difficulty 1, naming Immolate's icon, placed first.
    extra = {**charge, "ID": "999999", "DifficultyID": "1"}
    extra["SpellIconFileDataID"] = immolate["SpellIconFileDataID"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows([extra, *rows])
    got = pictures.spell_icons([100], SPELLS_BUILD, cache_dir=cache)
    assert got == {100: ICONS + "ability_warrior_charge.jpg"}


# ─── profession (skill line) icons, M25-07 ───────────────────────────────────

SKILLS_BUILD = "1.60.1.70058"


def test_skill_line_icons_follow_the_recorded_chain(tmp_path: Path) -> None:
    cache = _cache(tmp_path, SKILLS_BUILD, pictures.SKILL_LINE_ICON_TABLES)
    lines = [int(r["ID"]) for r in _rows("SkillLine", SKILLS_BUILD)]
    got = pictures.skill_line_icons(lines, SKILLS_BUILD, cache_dir=cache)
    assert got is not None and set(got) == set(lines) and len(lines) == 5
    assert got[182] == ICONS + "trade_herbalism.jpg"  # Herbalism
    assert got[129] == ICONS + "spell_holy_sealofsacrifice.jpg"  # First Aid
    assert got[185] == ICONS + "inv_misc_food_15.jpg"  # Cooking
    assert all(_round_trips(u) for u in got.values())
    # Only the lines asked are answered.
    assert pictures.skill_line_icons([182], SKILLS_BUILD, cache_dir=cache) == {
        182: ICONS + "trade_herbalism.jpg"
    }


def test_no_cached_skill_tables_means_no_skill_icons(tmp_path: Path) -> None:
    cache = _cache(tmp_path, SKILLS_BUILD, ("SkillLine",))
    assert pictures.skill_line_icons([182], SKILLS_BUILD, cache_dir=cache) is None
    empty = tmp_path / "m25-07-empty"
    assert pictures.skill_line_icons([182], SKILLS_BUILD, cache_dir=empty) is None
