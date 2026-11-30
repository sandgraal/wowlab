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

import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest

from wowlab_core.artinstall import (
    Character,
    TableRows,
    candidates,
    load_config,
    range_for_version,
    trimmed,
)
from wowlab_core.artstore import Crop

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
