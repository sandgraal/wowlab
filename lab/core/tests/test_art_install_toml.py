"""The draft `art_install.toml` (M23-02) against the derived record of the
owner's install it was drafted from (`fixtures/macos-71139/derived/install-art.json`,
written by `scripts/art_facts.py`; ADR-0033's derived layer, no asset byte).

What is held here is the file's shape and that every entry it names was
found, local and decodable in the build its range was drafted on. The reader
(`artinstall`, M23-07) is graded by its own tests.
"""

from __future__ import annotations

import itertools
import json
import re
import tomllib
from pathlib import Path
from typing import Any

import pytest

import wowlab_core

TOML = Path(wowlab_core.__file__).resolve().parent / "art_install.toml"
REPO = Path(__file__).resolve().parents[3]
FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "macos-71139" / "derived" / "install-art.json"
)
VERSION = re.compile(r"^\d+(\.\d+)*$")


def _parts(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in version.split("."))


@pytest.fixture(scope="module")
def config() -> dict[str, Any]:
    return tomllib.loads(TOML.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def facts() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return data


def _entry(config: dict[str, Any], version: str) -> dict[str, Any]:
    found = [
        r for r in config["range"] if _parts(r["from"]) <= _parts(version) < _parts(r["below"])
    ]
    assert len(found) == 1, f"{len(found)} ranges cover {version}"
    return found[0]


def test_ranges_are_well_formed_and_do_not_overlap(config: dict[str, Any]) -> None:
    spans = []
    for r in config["range"]:
        assert VERSION.match(r["from"]) and VERSION.match(r["below"]), r["label"]
        assert _parts(r["from"]) < _parts(r["below"]), r["label"]
        assert (REPO / r["evidence"]).is_file(), r["evidence"]
        spans.append((_parts(r["from"]), _parts(r["below"])))
    spans.sort()
    for (_, high), (low, _) in itertools.pairwise(spans):
        assert high <= low, "two ranges overlap"


def test_the_file_names_no_flavor_folder_or_product(config: dict[str, Any]) -> None:
    text = TOML.read_text(encoding="utf-8")
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert not re.search(r"_[a-z_]+_\b", body), "a flavor folder in art_install.toml (L6)"
    assert "wowf" not in body


def test_the_fixture_is_the_range_it_evidences(
    config: dict[str, Any], facts: dict[str, Any]
) -> None:
    entry = _entry(config, facts["version"])
    assert facts["art_install_entry"] == entry["label"]
    assert (REPO / entry["evidence"]).resolve() == FIXTURE


def test_every_class_icon_the_table_names_is_local_and_decodes(facts: dict[str, Any]) -> None:
    assert facts["class_icons"]
    for icon in facts["class_icons"]:
        assert icon["state"] == "local", icon["filename"]
        assert icon["format"] and icon["rgba_md5"], icon["filename"]


def test_each_spec_row_but_the_skipped_shows_its_class_icon(
    config: dict[str, Any], facts: dict[str, Any]
) -> None:
    skip = set(_entry(config, facts["version"])["spec_skip_class_ids"])
    for spec in facts["spec_icons"]:
        assert spec["skipped"] == (spec["class_id"] in skip)
        if not spec["skipped"]:
            assert spec["state"] == "local" and spec["same_file_as_class_icon"], spec["name"]


def test_every_mapped_race_icon_is_found_local_and_its_crop_fits(
    config: dict[str, Any], facts: dict[str, Any]
) -> None:
    mapped = _entry(config, facts["version"])["race_icon"]
    seen = set()
    for race in facts["races"]:
        name = race["client_file_string"]
        assert race["atlas_template"] == mapped.get(name), name
        if race["atlas_template"] is None:
            continue
        seen.add(name)
        for sex in ("male", "female"):
            icon = race[sex]
            assert icon["found"] and icon["state"] == "local", (name, sex)
            assert icon["crop_is_member_size"] and icon["inside_texture"], (name, sex)
            assert icon["not_transparent"] > 0.9, (name, sex)
    assert seen == set(mapped), set(mapped) - seen


def test_every_atlas_the_entries_use_matches_its_file(facts: dict[str, Any]) -> None:
    for atlas_id, atlas in facts["atlases"].items():
        assert atlas["state"] == "local", atlas_id
        assert atlas["table_size_is_file_size"], atlas_id


def test_every_crest_logo_and_background_entry_is_local_and_decodes(facts: dict[str, Any]) -> None:
    for faction, art in facts["factions"].items():
        for crest in art["crest"]:
            assert crest["state"] == "local" and crest["rgba_md5"], (faction, crest["entry"])
        background = art["background"]
        assert background["state"] == "local" and background["rgba_md5"], faction
        assert background["opaque_box"] is not None, faction
    assert facts["logos"]
    for logo in facts["logos"]:
        assert logo["found"] and logo["state"] == "local" and logo["rgba_md5"], logo["entry"]


def test_the_background_column_is_the_one_the_build_fills(
    config: dict[str, Any], facts: dict[str, Any]
) -> None:
    column = _entry(config, facts["version"])["background_column"].split(".", 1)[1]
    used = facts["loading_screens_columns_used"]
    assert used[column] > 0
    assert used["WideScreen169FileDataID"] == 0
