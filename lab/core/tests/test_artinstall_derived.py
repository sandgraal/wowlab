"""`artinstall`'s candidates against the owner's build, as M23-02 recorded it
(ADR-0033 layer b: `fixtures/macos-71139/derived/install-art.json`, written by
`scripts/art_facts.py`; no asset byte).

The game tables are rebuilt from the rows the record holds (the class, spec
and race rows, every atlas member and atlas the art uses, the faction groups
and loading screens), and the packaged `art_install.toml` is read as it
ships. For every class, spec, race and sex, faction and logo the record
names, the candidates must be the files and crops recorded. One field is not
in the record and is restored from how it was read: the script matched a
`FactionGroup` row by its `InternalName` lowered to the faction's name, so the
row's name is the faction's, capitalised.

The pixels of those files and crops are graded on the install itself in
`test_artinstall_live.py`.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from wowlab_core.artinstall import (
    ArtInstall,
    Character,
    TableRows,
    candidates,
    every_icon,
    load_config,
    range_for_version,
    trimmed,
)
from wowlab_core.artstore import ArtStore, Crop, InstallKey

FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "macos-71139" / "derived" / "install-art.json"
)
FACTS: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))


def _members() -> list[dict[str, Any]]:
    found = []
    for race in FACTS["races"]:
        found += [race[sex] for sex in ("male", "female") if sex in race]
    for art in FACTS["factions"].values():
        found += [c for c in art["crest"] if "atlas_member" in c]
    found += FACTS["logos"]
    return [m for m in found if m.get("found")]


def _tables() -> dict[str, list[dict[str, str]]]:
    t: dict[str, list[dict[str, str]]] = defaultdict(list)
    for c in FACTS["class_icons"]:
        t["ChrClasses"].append(
            {
                "ID": str(c["class_id"]),
                "Filename": c["filename"],
                "IconFileDataID": str(c["file_id"]),
            }
        )
    for s in FACTS["spec_icons"]:
        t["ChrSpecialization"].append(
            {
                "ID": str(s["spec_id"]),
                "ClassID": str(s["class_id"]),
                "OrderIndex": str(s["order_index"]),
                "SpellIconFileID": str(s["file_id"]),
            }
        )
    for r in FACTS["races"]:
        t["ChrRaces"].append(
            {
                "ID": str(r["race_id"]),
                "ClientFileString": r["client_file_string"],
                "Alliance": str(r["alliance"]),
            }
        )
    seen: set[int] = set()
    for m in _members():
        if m["member_id"] in seen:
            continue
        seen.add(m["member_id"])
        crop = m["crop"]
        t["UiTextureAtlasMember"].append(
            {
                "ID": str(m["member_id"]),
                "CommittedName": m["atlas_member"],
                "UiTextureAtlasID": str(m["atlas_id"]),
                "Width": str(m["width"]),
                "Height": str(m["height"]),
                "CommittedLeft": str(crop["left"]),
                "CommittedTop": str(crop["top"]),
                "CommittedRight": str(crop["right"]),
                "CommittedBottom": str(crop["bottom"]),
            }
        )
    for atlas_id, a in FACTS["atlases"].items():
        t["UiTextureAtlas"].append(
            {
                "ID": atlas_id,
                "FileDataID": str(a["file_id"]),
                "AtlasWidth": str(a["table_width"]),
                "AtlasHeight": str(a["table_height"]),
            }
        )
    screens: dict[int, dict[str, str]] = {}
    for s in FACTS["loading_screens"]:
        screens.setdefault(s["loading_screen_id"], {"ID": str(s["loading_screen_id"])})[
            s["column"]
        ] = str(s["file_id"])
    for name, art in FACTS["factions"].items():
        bg = art["background"]
        screens.setdefault(bg["loading_screen_id"], {"ID": str(bg["loading_screen_id"])})[
            bg["column"]
        ] = str(bg["file_id"])
        for c in art["crest"]:
            if c["entry"].startswith("table:FactionGroup."):
                column = c["entry"].split(".", 1)[1]
                t["FactionGroup"].append(
                    {
                        "ID": str(c["faction_group_id"]),
                        "InternalName": name.capitalize(),
                        column: str(c["file_id"]),
                    }
                )
    t["LoadingScreens"] = list(screens.values())
    return dict(t)


TABLES = TableRows(lambda name: _tables()[name])
ENTRY = range_for_version(FACTS["version"], load_config())


def _crop(c: dict[str, int]) -> Crop:
    return Crop(
        x=c["left"], y=c["top"], width=c["right"] - c["left"], height=c["bottom"] - c["top"]
    )


def test_the_packaged_file_covers_the_recorded_build() -> None:
    assert ENTRY is not None and ENTRY.label == FACTS["art_install_entry"]


def test_other_builds_recorded_get_no_install_art() -> None:
    # The Classic builds M23-02 read from their tables alone have no entry.
    assert FACTS["other_builds"]
    for version in FACTS["other_builds"]:
        assert range_for_version(version, load_config()) is None, version


@pytest.mark.parametrize("row", FACTS["class_icons"], ids=lambda r: r["filename"])
def test_each_class_icon_is_the_recorded_file(row: dict[str, Any]) -> None:
    assert ENTRY is not None
    (got,) = candidates("class_icon", Character(class_id=row["class_id"]), TABLES, ENTRY)
    assert (got.file_id, got.crop, got.missing) == (row["file_id"], None, None)


@pytest.mark.parametrize("row", FACTS["spec_icons"], ids=lambda r: f"{r['spec_id']}-{r['name']}")
def test_each_spec_icon_is_the_recorded_file_or_skipped(row: dict[str, Any]) -> None:
    assert ENTRY is not None
    got = candidates("spec_icon", Character(spec_id=row["spec_id"]), TABLES, ENTRY)
    if row["skipped"]:
        assert got == []
    else:
        assert [(g.file_id, g.missing) for g in got] == [(row["file_id"], None)]


@pytest.mark.parametrize(
    "row", FACTS["races"], ids=lambda r: f"{r['race_id']}-{r['client_file_string']}"
)
@pytest.mark.parametrize("sex", ["male", "female"])
def test_each_race_icon_is_the_recorded_member_and_crop(row: dict[str, Any], sex: str) -> None:
    assert ENTRY is not None
    character = Character(race_id=row["race_id"], sex=sex)  # type: ignore[arg-type]
    got = candidates("race_icon", character, TABLES, ENTRY)
    if row["atlas_template"] is None:
        assert got == [], row["client_file_string"]
        return
    want = row[sex]
    (g,) = got
    atlas = FACTS["atlases"][str(want["atlas_id"])]
    assert g.entry == want["atlas_member"] and g.missing is None
    assert (g.file_id, g.crop) == (want["file_id"], _crop(want["crop"]))
    assert g.atlas_size == (atlas["width"], atlas["height"])


@pytest.mark.parametrize("faction", sorted(FACTS["factions"]))
def test_each_faction_crest_list_and_background_is_the_recorded_one(faction: str) -> None:
    assert ENTRY is not None
    art = FACTS["factions"][faction]
    character = Character(faction=faction)  # type: ignore[arg-type]
    crests = candidates("crest", character, TABLES, ENTRY)
    assert [c.entry for c in crests] == [c["entry"] for c in art["crest"]]
    for got, want in zip(crests, art["crest"], strict=True):
        assert got.file_id == want["file_id"] and got.missing is None
        assert got.crop == (_crop(want["crop"]) if "crop" in want else None)
    (bg,) = candidates("background", character, TABLES, ENTRY)
    assert bg.file_id == art["background"]["file_id"] and bg.crop is None
    assert bg.trim == "opaque"


def test_the_logos_are_the_recorded_members_in_order() -> None:
    assert ENTRY is not None
    got = candidates("logo", Character(), TABLES, ENTRY)
    assert [(g.entry, g.file_id, g.crop) for g in got] == [
        (w["entry"], w["file_id"], _crop(w["crop"])) for w in FACTS["logos"]
    ]


@pytest.mark.parametrize("faction", sorted(FACTS["factions"]))
def test_constructed_a_background_of_the_recorded_size_trims_to_the_recorded_box(
    faction: str,
) -> None:
    """Constructed pixels laid out as the fixture records the real loading
    screen: its size, transparent bands outside the box its alpha >= 128
    fills, and a faint (alpha 17) row against each band edge, which the
    trim must not take in. The trim gives back the recorded box."""
    bg = FACTS["factions"][faction]["background"]
    width, height, box = bg["width"], bg["height"], bg["opaque_box"]
    clear, faint, solid = (
        bytes(4) * width,
        bytes((5, 5, 5, 17)) * width,
        b"\x40\x50\x60\xff" * width,
    )
    rows = []
    for y in range(height):
        if box["top"] <= y < box["bottom"]:
            rows.append(solid)
        elif y in (box["top"] - 1, box["bottom"]):
            rows.append(faint)
        else:
            rows.append(clear)
    got = trimmed(b"".join(rows), width, height)
    assert got == _crop(box)


# ─── every class's and race's icon (M25-08) ──────────────────────────────────


@dataclass(frozen=True)
class _Sniff:
    kind: str = "png"
    width: int = 64
    height: int = 64


def test_every_icon_of_the_recorded_build_from_a_store_that_holds_them(tmp_path: Path) -> None:
    """Every class and race the record names gets its icon from the store,
    keyed by the recorded file and crop; with everything held, no game file
    is opened, filling or not. The images are constructed (no asset byte):
    one distinct PNG per key."""
    store = ArtStore(tmp_path / "art")
    product, version = FACTS["product"], FACTS["version"]

    def held(file_id: int, crop: Crop | None) -> str:
        key = InstallKey(product=product, version=version, file_id=file_id, crop=crop)
        data = b"\x89PNG\r\n\x1a\n" + f"{file_id}-{crop}".encode() + b"\0" * 32
        return store.put_install(key, data, _Sniff()).entry.sha256  # type: ignore[arg-type]

    want_class = {c["class_id"]: held(c["file_id"], None) for c in FACTS["class_icons"]}
    want_race: dict[tuple[str, str], str] = {}
    for race in FACTS["races"]:
        for sex in ("male", "female"):
            member = race.get(sex)
            if race["atlas_template"] is not None and member and member.get("found"):
                key = (race["client_file_string"], sex)
                want_race[key] = held(member["file_id"], _crop(member["crop"]))
    assert len(want_class) == 9 and want_race

    def no_files() -> Any:
        raise AssertionError("the game's files were opened")

    for fill in (False, True):
        reader = ArtInstall(
            product=product, version=version, files=no_files, tables=TABLES, store=store
        )
        got = every_icon(reader, fill=fill)
        assert got.reason is None
        assert {i.id: i.image.sha256 for i in got.classes if i.image} == want_class
        assert {i.key for i in got.classes} == {c["filename"] for c in FACTS["class_icons"]}
        races = {(i.key, i.sex): i.image.sha256 for i in got.races if i.image}
        assert races == want_race
        # One row per client string and sex: the record keeps no race names.
        assert len(got.races) == 2 * len({k for k, _ in want_race})


WAGO_RACES = Path(__file__).resolve().parent / "fixtures" / "wago" / "ChrRaces.1.60.1.70058.csv"


def test_every_icon_lists_each_playable_race_once_by_its_real_name(tmp_path: Path) -> None:
    """The record keeps no race names, so the race table is the recorded
    wago.tools export of an earlier build of the same game (provenance row in
    fixtures/README.md), read with the record's atlas rows: each playable
    race once per name, the rows no player can pick (race 23's Gilnean, 75
    and 76's Visage) left out, and every icon the one the record names."""
    with WAGO_RACES.open(encoding="utf-8", newline="") as fh:
        races = list(csv.DictReader(fh))
    rows = dict(_tables(), ChrRaces=races)
    store = ArtStore(tmp_path / "art")
    product, version = FACTS["product"], FACTS["version"]
    held: dict[tuple[str, str], str] = {}
    for race in FACTS["races"]:
        for sex in ("male", "female"):
            member = race.get(sex)
            if race["atlas_template"] is None or not (member and member.get("found")):
                continue
            key = InstallKey(
                product=product,
                version=version,
                file_id=member["file_id"],
                crop=_crop(member["crop"]),
            )
            data = b"\x89PNG\r\n\x1a\n" + f"{key}".encode() + b"\0" * 32
            sha = store.put_install(key, data, _Sniff()).entry.sha256  # type: ignore[arg-type]
            held[(race["client_file_string"], sex)] = sha

    def no_files() -> Any:
        raise AssertionError("the game's files were opened")

    reader = ArtInstall(
        product=product,
        version=version,
        files=no_files,
        tables=TableRows(lambda name: rows[name]),
        store=store,
    )
    got = every_icon(reader, fill=False)
    names = [i.name for i in got.races if i.sex == "male"]
    assert len(names) == len(set(names))
    assert {"Pandaren", "Dracthyr", "Undead", "Night Elf", "High Order Skyborne"} <= set(names)
    # Rows no player can pick (PlayableRaceBit -1) are left out.
    assert not {"Gilnean", "Visage"} & set(names)
    # Haranir is playable (race 86) but absent for another reason: the
    # recorded build's atlas rows name no icon for it.
    assert "Haranir" not in set(names)
    for icon in got.races:
        assert icon.sex is not None
        assert icon.image is not None and icon.image.sha256 == held[(icon.key, icon.sex)], icon
