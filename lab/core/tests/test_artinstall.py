"""`artinstall` on constructed textures, atlases and tables (M23-07; ADR-0033
layer a, labelled `constructed`). The real build's ids and crops are graded in
`test_artinstall_derived.py`, the real pixels in `test_artinstall_live.py`.

Every texture here is a constructed BLP2 (`parser/_blp_build.py`), every table
a handful of constructed rows, and the install a fake `Files` holding them:
no install, no game asset byte (ADR-0033), and the store is in `tmp_path`.
"""

from __future__ import annotations

import ast
import re
import struct
import sys
import zlib
from collections.abc import Iterable, Mapping
from pathlib import Path

import pytest

import wowlab_core
from wowlab_core import art, artinstall, casc
from wowlab_core.artinstall import (
    ArtInstall,
    ArtInstallError,
    Character,
    InstallFiller,
    StoredInstallArt,
    TableMissingError,
    TableRows,
    candidates,
    character_of,
    load_config,
    range_for_version,
)
from wowlab_core.artstore import ArtStore, Crop
from wowlab_core.gamedata import GameDataError, TableNotPublished

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))

from _blp_build import BLUE, RED, bc1, blp_file

SRC = Path(wowlab_core.__file__).resolve().parent / "artinstall.py"

# A constructed art_install.toml, one range, every kind of entry.
CONFIG = """
[[range]]
label = "test"
from = "1.60"
below = "2"
evidence = "constructed"
class_icon = "ChrClasses.IconFileDataID"
spec_icon = "ChrSpecialization.SpellIconFileID"
spec_skip_class_ids = [0]
background_column = "LoadingScreens.MainImageFileDataID"
logo = ["logo-missing", "logo-big"]

[range.race_icon]
Human = "raceicon-human-{sex}"
Scourge = "raceicon-undead-{sex}"

[range.faction.alliance]
crest = ["file:900", "crest-alliance", "table:FactionGroup.HonorCurrencyTextureFileID"]
background = 4

[range.faction.horde]
crest = ["file:901", "table:FactionGroup.HonorCurrencyTextureFileID"]
background = 3

[range.faction.neutral]
crest = []
"""
VERSION = "1.60.1.12345"
PRODUCT = "test"

# Atlas 500 is a constructed 8 x 4 BGRA texture whose pixel (x, y) is
# R = x, G = y, B = 7, A = 200 + x + y, so every crop has its own bytes.
ATLAS_W, ATLAS_H = 8, 4


def _atlas_pixel(x: int, y: int) -> bytes:
    return bytes((x, y, 7, 200 + x + y))  # RGBA


def _bgra_blp(width: int, height: int, pixel: object) -> bytes:
    body = bytearray()
    for y in range(height):
        for x in range(width):
            r, g, b, a = pixel(x, y)  # type: ignore[operator]
            body += bytes((b, g, r, a))
    return blp_file(width, height, 3, 8, 8, bytes(body))


def _rgba(width: int, height: int, pixel: object, box: tuple[int, int, int, int]) -> bytes:
    left, top, right, bottom = box
    return b"".join(
        bytes(pixel(x, y))  # type: ignore[operator]
        for y in range(top, bottom)
        for x in range(left, right)
    )


ATLAS = _bgra_blp(ATLAS_W, ATLAS_H, _atlas_pixel)
# A whole 4 x 4 DXT1 file: one block, red and blue endpoints.
DXT1 = blp_file(4, 4, 2, 0, 0, bc1(RED, BLUE, [[0, 1, 0, 1]] * 4))


class FakeFiles:
    """A constructed install: file id to bytes, with states, counting reads."""

    def __init__(self, files: Mapping[int, bytes], states: Mapping[int, str] | None = None):
        self.files = dict(files)
        self.states = dict(states or {})
        self.reads: list[int] = []
        self.raises: dict[int, casc.CascError] = {}

    def stat(self, fdid: int) -> casc.CascFileStat:
        state = self.states.get(fdid, "local" if fdid in self.files else "not_local")
        return casc.CascFileStat(fdid=fdid, state=state, words=casc.STATE_WORDS[state])  # type: ignore[arg-type]

    def read(self, fdid: int) -> memoryview:
        self.reads.append(fdid)
        if fdid in self.raises:
            raise self.raises[fdid]
        return memoryview(self.files[fdid])


def _tables() -> dict[str, list[dict[str, str]]]:
    def member(i: int, name: str, atlas: int, box: tuple[int, int, int, int]) -> dict[str, str]:
        left, top, right, bottom = box
        return {
            "ID": str(i),
            "CommittedName": name,
            "UiTextureAtlasID": str(atlas),
            "CommittedLeft": str(left),
            "CommittedTop": str(top),
            "CommittedRight": str(right),
            "CommittedBottom": str(bottom),
        }

    return {
        "ChrClasses": [
            {"ID": "1", "IconFileDataID": "100"},
            {"ID": "2", "IconFileDataID": "0"},
            {"ID": "3", "IconFileDataID": "103"},
        ],
        "ChrSpecialization": [
            {"ID": "10", "ClassID": "1", "SpellIconFileID": "100"},
            {"ID": "11", "ClassID": "0", "SpellIconFileID": "100"},
        ],
        "ChrRaces": [
            {"ID": "1", "ClientFileString": "Human", "Alliance": "0"},
            {"ID": "5", "ClientFileString": "Scourge", "Alliance": "1"},
            {"ID": "9", "ClientFileString": "Harronir", "Alliance": "0"},
        ],
        "UiTextureAtlas": [
            {"ID": "50", "FileDataID": "500", "AtlasWidth": "8", "AtlasHeight": "4"},
            # A table size that is not the file's: never scaled.
            {"ID": "51", "FileDataID": "500", "AtlasWidth": "16", "AtlasHeight": "8"},
        ],
        "UiTextureAtlasMember": [
            member(1, "RaceIcon-Human-Male", 50, (0, 0, 2, 2)),
            member(2, "raceicon-human-female", 50, (2, 0, 4, 2)),
            member(3, "raceicon-undead-male", 51, (0, 0, 2, 2)),
            member(4, "raceicon-undead-female", 50, (6, 2, 9, 4)),  # past the atlas
            member(5, "crest-alliance", 50, (5, 1, 8, 4)),
            member(6, "logo-big", 50, (0, 0, 8, 4)),
        ],
        "FactionGroup": [
            {"ID": "2", "InternalName": "Alliance", "HonorCurrencyTextureFileID": "100"},
            {"ID": "3", "InternalName": "Horde", "HonorCurrencyTextureFileID": "0"},
        ],
        "LoadingScreens": [
            {"ID": "4", "MainImageFileDataID": "400"},
            {"ID": "3", "MainImageFileDataID": "0"},
        ],
    }


def _reader(
    tmp_path: Path,
    files: FakeFiles,
    *,
    version: str | None = VERSION,
    tables: Mapping[str, list[dict[str, str]]] | None = None,
) -> ArtInstall:
    rows = dict(_tables() if tables is None else tables)

    def read(name: str) -> Iterable[Mapping[str, str]]:
        return rows[name]

    return ArtInstall(
        product=PRODUCT,
        version=version,
        files=files,
        tables=TableRows(read),
        store=ArtStore(tmp_path / "art"),
        config=load_config(CONFIG),
    )


def _png_rgba(data: bytes) -> tuple[int, int, bytes]:
    """The pixels of a PNG `png.encode` wrote (RGBA, filter 0 on every row)."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, width, height = 8, b"", 0, 0
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        kind, body = data[pos + 4 : pos + 8], data[pos + 8 : pos + 8 + length]
        if kind == b"IHDR":
            width, height = struct.unpack(">II", body[:8])
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    raw = zlib.decompress(idat)
    line = width * 4 + 1
    assert all(raw[y * line] == 0 for y in range(height))
    return width, height, b"".join(raw[y * line + 1 : (y + 1) * line] for y in range(height))


def _stored(reader: ArtInstall, sha: str) -> tuple[int, int, bytes]:
    got = reader.store.read_image(sha)
    assert got is not None
    return _png_rgba(got[1])


ALLIANCE_HUMAN_MALE = Character(class_id=1, spec_id=10, race_id=1, sex="male", faction="alliance")


# ─── the file ────────────────────────────────────────────────────────────────


def test_the_packaged_file_loads_and_covers_only_its_own_range() -> None:
    config = load_config()
    assert [r.label for r in config.range] == ["forever"]
    assert range_for_version("1.60.1.71139", config) is not None
    assert range_for_version("1.60", config) is not None
    # The Classic builds of M23-02 and anything not dotted numbers: no install art.
    for version in ("1.15.9.70576", "2.5.6.70577", "5.5.4.71089", "2.0", "1.59.9", "x.1", None):
        assert range_for_version(version, config) is None, version


@pytest.mark.parametrize(
    ("change", "says"),
    [
        (('below = "2"', 'below = "1.5"'), "from must be below below"),
        (('"ChrClasses.IconFileDataID"', '"ChrRaces.IconFileDataID"'), "not a column of"),
        (('"file:900"', '"file:abc"'), "file:<id>"),
        (('"file:900"', '"table:Nope"'), "table:<Table>.<Column>"),
        (('"file:900"', '"table:ChrClasses.IconFileDataID"'), "names no column of FactionGroup"),
        (('"logo-missing"', '"table:FactionGroup.X"'), "no row of its own"),
        (('"logo-missing"', '"has space"'), "atlas member name"),
        (('"raceicon-human-{sex}"', '"raceicon-human-male"'), "must name {sex} once"),
        (('"raceicon-human-{sex}"', '"raceicon-{race}-{sex}"'), "not an atlas member template"),
        (("evidence", "proof"), "evidence: Field required"),
        (("[[range]]", "[[range]]\nflavor = 1"), "Extra inputs"),
        (("[range.faction.neutral]", "[range.faction.pirate]"), "faction.pirate"),
    ],
    ids=lambda v: f"constructed-{v}" if isinstance(v, str) else "constructed",
)
def test_constructed_a_bad_file_is_refused(change: tuple[str, str], says: str) -> None:
    with pytest.raises(ArtInstallError, match=re.escape(says)):
        load_config(CONFIG.replace(*change, 1))


def test_constructed_overlapping_ranges_are_refused() -> None:
    second = CONFIG.split("[range.race_icon]")[0].replace('label = "test"', 'label = "two"')
    second = second.replace('from = "1.60"', 'from = "1.99"').replace('below = "2"', 'below = "3"')
    with pytest.raises(ArtInstallError, match="overlap"):
        load_config(CONFIG + second)
    with pytest.raises(ArtInstallError, match="not TOML"):
        load_config("[[range]")


# ─── candidates ──────────────────────────────────────────────────────────────


def test_constructed_candidates_come_from_the_tables_and_the_file() -> None:
    entry = load_config(CONFIG).range[0]
    tables = TableRows(lambda name: _tables()[name])
    ch = ALLIANCE_HUMAN_MALE

    def got(slot: artinstall.InstallSlot, c: Character = ch) -> list[tuple[str, int | None]]:
        return [(x.entry, x.file_id) for x in candidates(slot, c, tables, entry)]

    assert got("class_icon") == [("ChrClasses.IconFileDataID", 100)]
    assert got("spec_icon") == [("ChrSpecialization.SpellIconFileID", 100)]
    # The member is matched without regard to case; its crop is [L, R) x [T, B).
    (race,) = candidates("race_icon", ch, tables, entry)
    assert (race.entry, race.file_id, race.atlas_size) == ("raceicon-human-male", 500, (8, 4))
    assert race.crop == Crop(x=0, y=0, width=2, height=2)
    assert got("race_icon", ch.model_copy(update={"sex": "female"})) == [
        ("raceicon-human-female", 500)
    ]
    assert got("crest") == [
        ("file:900", 900),
        ("crest-alliance", 500),
        ("table:FactionGroup.HonorCurrencyTextureFileID", 100),
    ]
    assert got("background") == [("LoadingScreens.MainImageFileDataID", 400)]
    assert got("logo") == [("logo-missing", None), ("logo-big", 500)]


@pytest.mark.parametrize(
    ("slot", "character", "missing"),
    [
        ("class_icon", Character(class_id=2), "names no file"),
        ("class_icon", Character(class_id=99), "no single row"),
        ("race_icon", Character(race_id=5, sex="female"), "outside its 8 x 4 atlas"),
        ("crest", Character(faction="horde"), "names no file"),
        ("background", Character(faction="horde"), "names no file"),
    ],
    ids=lambda v: f"constructed-{v}" if isinstance(v, str) else "constructed",
)
def test_constructed_an_entry_with_no_file_says_why(
    slot: artinstall.InstallSlot, character: Character, missing: str
) -> None:
    entry = load_config(CONFIG).range[0]
    found = candidates(slot, character, TableRows(lambda name: _tables()[name]), entry)
    assert found and missing in (found[-1].missing or "")


@pytest.mark.parametrize(
    ("slot", "character"),
    [
        ("class_icon", Character()),
        ("spec_icon", Character(spec_id=11)),  # ClassID 0: skipped
        ("spec_icon", Character()),
        ("race_icon", Character(race_id=9, sex="male")),  # a client string not listed
        ("race_icon", Character(race_id=1)),  # no sex: no guess
        ("race_icon", Character(race_id=77, sex="male")),
        ("crest", Character(faction="neutral")),
        ("crest", Character()),
        ("background", Character(faction="neutral")),
    ],
    ids=lambda v: f"constructed-{v}" if isinstance(v, str) else "constructed",
)
def test_constructed_no_candidate_when_nothing_says_which(
    slot: artinstall.InstallSlot, character: Character
) -> None:
    entry = load_config(CONFIG).range[0]
    assert candidates(slot, character, TableRows(lambda name: _tables()[name]), entry) == []


# ─── reading, cropping, storing ──────────────────────────────────────────────


def test_constructed_an_atlas_member_is_cropped_by_slicing(tmp_path: Path) -> None:
    files = FakeFiles({500: ATLAS})
    reader = _reader(tmp_path, files)
    for sex, box in (("male", (0, 0, 2, 2)), ("female", (2, 0, 4, 2))):
        ch = ALLIANCE_HUMAN_MALE.model_copy(update={"sex": sex})
        filled = reader.fill("race_icon", ch)
        assert filled.image is not None and filled.added, filled
        assert filled.key is not None and filled.key.file_id == 500
        assert (filled.key.product, filled.key.version) == (PRODUCT, VERSION)
        w, h, rgba = _stored(reader, filled.image.sha256)
        assert (w, h) == (box[2] - box[0], box[3] - box[1])
        assert rgba == _rgba(ATLAS_W, ATLAS_H, _atlas_pixel, box)
    # One atlas, read and decoded once for both members.
    assert files.reads == [500]


def test_constructed_a_whole_file_is_stored_whole(tmp_path: Path) -> None:
    reader = _reader(tmp_path, FakeFiles({100: DXT1}))
    filled = reader.fill("class_icon", ALLIANCE_HUMAN_MALE)
    assert filled.image is not None and filled.key is not None and filled.key.crop is None
    w, h, rgba = _stored(reader, filled.image.sha256)
    red, blue = bytes((255, 0, 0, 255)), bytes((0, 0, 255, 255))
    assert (w, h) == (4, 4) and rgba == (red + blue) * 8
    assert filled.image.source == "install" and filled.image.kind == "png"


def test_constructed_a_key_already_stored_is_not_read_again(tmp_path: Path) -> None:
    files = FakeFiles({100: DXT1})
    first = _reader(tmp_path, files).fill("class_icon", ALLIANCE_HUMAN_MALE)
    files.reads.clear()
    # A fresh reader on the same store, even with other bytes behind the id (L5).
    files.files[100] = blp_file(4, 4, 2, 0, 0, bc1(BLUE, RED, [[0] * 4] * 4))
    again = _reader(tmp_path, files).fill("class_icon", ALLIANCE_HUMAN_MALE)
    assert again.image == first.image and not again.added and files.reads == []


def test_constructed_the_crest_list_is_tried_in_order(tmp_path: Path) -> None:
    # file:900 is encrypted, crest-alliance's atlas will not decode: the
    # table's file gives the crest, and both passes are kept with their reason.
    files = FakeFiles({500: b"not a texture", 100: DXT1}, {900: "encrypted"})
    filled = _reader(tmp_path, files).fill("crest", ALLIANCE_HUMAN_MALE)
    assert filled.entry == "table:FactionGroup.HonorCurrencyTextureFileID"
    assert filled.key is not None and filled.key.file_id == 100
    assert [(p.entry, p.file_id) for p in filled.passed_over] == [
        ("file:900", 900),
        ("crest-alliance", 500),
    ]
    assert "encrypted" in filled.passed_over[0].reason
    assert "not a texture wowlab reads" in filled.passed_over[1].reason


@pytest.mark.parametrize(
    ("files", "says"),
    [
        (FakeFiles({}), "not in your client's local files"),
        (FakeFiles({}, {400: "not_in_build"}), "not part of this game version"),
        (FakeFiles({400: DXT1}, {400: "encrypted"}), "encrypted"),
        (FakeFiles({400: DXT1[:150]}), "not a texture wowlab reads"),
        # Wider than the store takes: refused from the header, before decoding.
        (FakeFiles({400: blp_file(4097, 4, 3, 8, 8, b"")}), "at most 4096 a side"),
    ],
    ids=lambda v: f"constructed-{v}" if isinstance(v, str) else "constructed",
)
def test_constructed_a_file_that_cannot_be_used_is_passed_over(
    tmp_path: Path, files: FakeFiles, says: str
) -> None:
    filled = _reader(tmp_path, files).fill("background", ALLIANCE_HUMAN_MALE)
    assert filled.image is None and filled.reason and filled.reason.startswith("no install art")
    (passed,) = filled.passed_over
    assert passed.file_id == 400 and says in passed.reason
    assert ArtStore(tmp_path / "art").index().images == []


def test_constructed_a_read_error_is_passed_over(tmp_path: Path) -> None:
    files = FakeFiles({400: DXT1})
    files.raises[400] = casc.CascMalformedError("the record is short")
    filled = _reader(tmp_path, files).fill("background", ALLIANCE_HUMAN_MALE)
    assert filled.image is None and "could not be read" in filled.passed_over[0].reason


def test_constructed_an_atlas_whose_table_size_is_not_the_files_is_never_scaled(
    tmp_path: Path,
) -> None:
    filled = _reader(tmp_path, FakeFiles({500: ATLAS})).fill(
        "race_icon", Character(race_id=5, sex="male")
    )
    assert filled.image is None
    assert "16 x 8 in the table" in filled.passed_over[0].reason
    assert "no scale is guessed" in filled.passed_over[0].reason


def test_constructed_a_member_not_in_the_build_falls_to_the_next(tmp_path: Path) -> None:
    filled = _reader(tmp_path, FakeFiles({500: ATLAS})).fill("logo", Character())
    assert filled.entry == "logo-big" and filled.image is not None
    assert filled.passed_over[0].entry == "logo-missing"
    assert "no atlas member" in filled.passed_over[0].reason
    assert (filled.image.width, filled.image.height) == (8, 4)


def test_constructed_a_version_no_range_covers_gets_no_install_art(tmp_path: Path) -> None:
    def no_files() -> FakeFiles:
        raise AssertionError("the install is not opened for a build with no install art")

    def no_tables(name: str) -> Iterable[Mapping[str, str]]:
        raise AssertionError("no table is read for a build with no install art")

    for version in ("1.15.9.70576", "2.5.6.70577", None):
        reader = ArtInstall(
            product=PRODUCT,
            version=version,
            files=no_files,
            tables=TableRows(no_tables),
            store=ArtStore(tmp_path / "art"),
            config=load_config(CONFIG),
        )
        assert reader.range is None
        for filled in reader.fill_all(ALLIANCE_HUMAN_MALE):
            assert filled.image is None and filled.reason is not None
            if version is None:
                assert filled.reason == (
                    "no install art: the client's version is not known "
                    "(no .build.info entry for this flavor)"
                )
            else:
                assert filled.reason == (
                    f"no install art: art_install.toml has no entry for version {version}"
                )


def test_constructed_the_install_is_opened_only_when_a_file_is_needed(tmp_path: Path) -> None:
    opened: list[int] = []
    files = FakeFiles({100: DXT1})

    def opener() -> FakeFiles:
        opened.append(1)
        return files

    def reader() -> ArtInstall:
        return ArtInstall(
            product=PRODUCT,
            version=VERSION,
            files=opener,
            tables=TableRows(lambda name: _tables()[name]),
            store=ArtStore(tmp_path / "art"),
            config=load_config(CONFIG),
        )

    assert reader().fill("crest", Character(faction="neutral")).image is None
    assert opened == []
    assert reader().fill("class_icon", ALLIANCE_HUMAN_MALE).image is not None
    assert opened == [1]
    assert reader().fill("class_icon", ALLIANCE_HUMAN_MALE).image is not None  # stored already
    assert opened == [1]


def test_fill_all_answers_every_slot(tmp_path: Path) -> None:
    files = FakeFiles({100: DXT1, 400: DXT1, 500: ATLAS})
    got = {f.slot: f for f in _reader(tmp_path, files).fill_all(ALLIANCE_HUMAN_MALE)}
    assert set(got) == set(artinstall.SLOTS)
    assert all(f.image is not None for f in got.values()), got
    assert got["crest"].entry == "crest-alliance"  # file:900 is not local


# ─── a reason for every empty slot ───────────────────────────────────────────


@pytest.mark.parametrize(
    ("slot", "character", "reason"),
    [
        ("class_icon", Character(), "the character's class is not known"),
        ("spec_icon", Character(), "the character's specialization is not known"),
        (
            "spec_icon",
            Character(spec_id=11),
            "specialization 11 belongs to class 0, which art_install.toml's 'test' entry skips",
        ),
        ("race_icon", Character(sex="male"), "the character's race is not known"),
        ("race_icon", Character(race_id=1), "the character's sex is not known"),
        ("race_icon", Character(race_id=77, sex="male"), "race 77 is not in this build's ChrRaces"),
        (
            "race_icon",
            Character(race_id=9, sex="male"),
            "race 9's client string 'Harronir' has no icon in art_install.toml",
        ),
        ("crest", Character(), "the character's faction is not known"),
        ("crest", Character(faction="neutral"), "names no crest for the neutral faction"),
        ("background", Character(faction="neutral"), "no background for the neutral faction"),
    ],
    ids=lambda v: f"constructed-{v}" if isinstance(v, str) else "constructed",
)
def test_constructed_each_empty_slot_says_why(
    tmp_path: Path, slot: artinstall.InstallSlot, character: Character, reason: str
) -> None:
    filled = _reader(tmp_path, FakeFiles({})).fill(slot, character)
    assert filled.image is None and filled.passed_over == []
    assert filled.reason is not None and filled.reason.startswith("no install art: ")
    assert reason in filled.reason


def test_constructed_an_entry_with_no_slot_line_says_so(tmp_path: Path) -> None:
    bare = CONFIG.split('class_icon = "')[0] + "\n[range.faction.alliance]\ncrest = []\n"
    reader = ArtInstall(
        product=PRODUCT,
        version=VERSION,
        files=FakeFiles({}),
        tables=TableRows(lambda name: _tables()[name]),
        store=ArtStore(tmp_path / "art"),
        config=load_config(bare),
    )
    said = {f.slot: f.reason for f in reader.fill_all(ALLIANCE_HUMAN_MALE)}
    assert "'test' entry names no class icon" in (said["class_icon"] or "")
    assert "'test' entry names no spec icon" in (said["spec_icon"] or "")
    assert "'test' entry names no logo" in (said["logo"] or "")
    assert "has no icon in art_install.toml" in (said["race_icon"] or "")
    assert "names no background for the alliance faction" in (said["background"] or "")
    horde = reader.fill("crest", Character(faction="horde"))
    assert "names no art for the horde faction" in (horde.reason or "")


# ─── what raises ─────────────────────────────────────────────────────────────


def test_constructed_a_table_the_source_cannot_give_raises(tmp_path: Path) -> None:
    def read(name: str) -> Iterable[Mapping[str, str]]:
        raise TableNotPublished(name, VERSION)

    reader = ArtInstall(
        product=PRODUCT,
        version=VERSION,
        files=FakeFiles({}),
        tables=TableRows(read),
        store=ArtStore(tmp_path / "art"),
        config=load_config(CONFIG),
    )
    with pytest.raises(GameDataError):
        reader.fill("class_icon", ALLIANCE_HUMAN_MALE)


def test_constructed_a_game_store_that_will_not_open_raises(tmp_path: Path) -> None:
    def opener() -> FakeFiles:
        raise casc.CascMissingError("no Data folder")

    reader = ArtInstall(
        product=PRODUCT,
        version=VERSION,
        files=opener,
        tables=TableRows(lambda name: _tables()[name]),
        store=ArtStore(tmp_path / "art"),
        config=load_config(CONFIG),
    )
    with pytest.raises(casc.CascMissingError):
        reader.fill("class_icon", ALLIANCE_HUMAN_MALE)


# ─── the background's letterbox ──────────────────────────────────────────────

BAND_W, BAND_H = 6, 10


def _banded(x: int, y: int) -> tuple[int, int, int, int]:
    """A constructed loading screen: rows 0 and 9 transparent bands, rows 1
    and 8 a faint band edge (alpha 17), rows 2-7 the picture, its first
    column at alpha 127 (under the line) and the rest opaque."""
    if y in (1, 8):
        return (9, 9, 9, 17)
    if 2 <= y <= 7:
        return (x, y, 50, 127 if x == 0 else 255)
    return (0, 0, 0, 0)


def test_constructed_a_background_is_trimmed_to_its_opaque_rows_and_columns(
    tmp_path: Path,
) -> None:
    reader = _reader(tmp_path, FakeFiles({400: _bgra_blp(BAND_W, BAND_H, _banded)}))
    filled = reader.fill("background", ALLIANCE_HUMAN_MALE)
    assert filled.image is not None and filled.key is not None
    assert (filled.key.crop, filled.key.trim) == (None, "opaque")
    w, h, rgba = _stored(reader, filled.image.sha256)
    assert (w, h) == (5, 6)
    assert rgba == _rgba(BAND_W, BAND_H, _banded, (1, 2, 6, 8))


def test_constructed_the_trim_is_for_the_background_only(tmp_path: Path) -> None:
    reader = _reader(tmp_path, FakeFiles({100: _bgra_blp(BAND_W, BAND_H, _banded)}))
    filled = reader.fill("class_icon", ALLIANCE_HUMAN_MALE)
    assert filled.image is not None and filled.key is not None and filled.key.trim is None
    assert (filled.image.width, filled.image.height) == (BAND_W, BAND_H)


@pytest.mark.parametrize(
    ("pixel", "why"),
    [
        (lambda x, y: (1, 2, 3, 0), "no pixel is opaque"),
        (lambda x, y: (1, 2, 3, 255 if y < 4 else 0), "the box is under half the height"),
        (lambda x, y: (1, 2, 3, 255 if x < 2 else 0), "the box is under half the width"),
        (lambda x, y: (1, 2, 3, 255), "the box is the whole picture"),
    ],
    ids=lambda v: f"constructed-{v}" if isinstance(v, str) else "constructed",
)
def test_constructed_a_background_with_no_fair_box_is_kept_whole(
    tmp_path: Path, pixel: object, why: str
) -> None:
    reader = _reader(tmp_path, FakeFiles({400: _bgra_blp(BAND_W, BAND_H, pixel)}))
    filled = reader.fill("background", ALLIANCE_HUMAN_MALE)
    assert filled.image is not None, why
    w, h, rgba = _stored(reader, filled.image.sha256)
    assert (w, h) == (BAND_W, BAND_H), why
    assert rgba == _rgba(BAND_W, BAND_H, pixel, (0, 0, BAND_W, BAND_H)), why


def test_constructed_the_trim_keys_its_own_image(tmp_path: Path) -> None:
    """L5: the trimmed picture and the whole one of the same file are two keys."""
    files = FakeFiles({400: _bgra_blp(BAND_W, BAND_H, _banded)})
    reader = _reader(tmp_path, files)
    trimmed = reader.fill("background", ALLIANCE_HUMAN_MALE)
    assert trimmed.key is not None
    whole_key = trimmed.key.model_copy(update={"trim": None})
    assert reader.store.install_entry(whole_key) is None
    assert reader.store.install_entry(trimmed.key) == trimmed.image


# ─── L6 ──────────────────────────────────────────────────────────────────────

_L6 = (
    re.compile(r"(?<![\d.x])\d{5,}(?![\d.])"),  # a file id or build number
    re.compile(r"(?<![\d.])\d+(?:\.\d+){2,}"),  # a dotted client version
    re.compile(r"_(?:retail|classic|forever|ptr|beta|xptr|anniversary)[a-z_]*_"),
    re.compile(
        r"(?<![A-Za-z0-9])wow(?:_[a-z0-9_]*|t|f|z|e|dev|xptr|livetest|classic[a-z_]*)?"
        r"(?![A-Za-z0-9])"
    ),
)


def _l6_findings(text: str) -> list[str]:
    found = [m.group(0) for pattern in _L6 for m in pattern.finditer(text)]
    tree = ast.parse(text)
    found += [
        str(n.value)
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant)
        and isinstance(n.value, int)
        and not isinstance(n.value, bool)
        and n.value > 4096
    ]
    return found


def test_the_module_names_no_file_id_flavor_product_or_build() -> None:
    """No number of five digits or more, no dotted version, no flavor folder
    and no product code in the library's code (docstrings and comments
    included), and no int literal past a texture's side."""
    assert _l6_findings(SRC.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(
    ("planted", "caught"),
    [
        ("X = 516949", "516949"),
        ('V = "1.60.1.71139"', "1.60.1.71139"),
        ('V = "1.15.9"', "1.15.9"),
        ("V = (2, 5, 6)  # 2.5.6", "2.5.6"),
        ('P = "wow"', "wow"),
        ('P = "wowt"', "wowt"),
        ('P = "wowf"', "wowf"),
        ('P = "wow_classic_era"', "wow_classic_era"),
        ('P = "wowclassic"', "wowclassic"),
        ('F = "_forever_"', "_forever_"),
        ('F = "_classic_era_"', "_classic_era_"),
        ("N = 8200", "8200"),
    ],
    ids=lambda v: f"constructed-{v}",
)
def test_constructed_the_l6_scan_catches(planted: str, caught: str) -> None:
    text = SRC.read_text(encoding="utf-8") + "\n" + planted + "\n"
    assert caught in _l6_findings(text)


def test_constructed_the_l6_scan_lets_the_package_name_and_short_versions_through() -> None:
    assert _l6_findings('import wowlab_core\nV = "1.60"\nB = "2"\nN = 4096\n') == []


# ─── the resolver's protocols over the reader (M23-06) ───────────────────────


def _facts(**over: object) -> art.CharacterFacts:
    base: dict[str, object] = {
        "character": "Realm/Char",
        "faction": "alliance",
        "sex": "male",
        "race": "Human",
        "race_id": 1,
        "class_id": 1,
        "spec_id": 10,
    }
    return art.CharacterFacts.model_validate({**base, **over})


def test_constructed_the_install_filler_stores_and_the_source_finds_it(tmp_path: Path) -> None:
    files = FakeFiles({100: DXT1})
    reader = _reader(tmp_path, files)
    source, filler = StoredInstallArt(reader), InstallFiller(reader)
    assert filler.source == "install"
    assert character_of(_facts()) == ALLIANCE_HUMAN_MALE
    # Nothing stored yet: found through the tables alone, no file opened.
    assert source.find("class_icon", _facts()) is None and files.reads == []
    done = filler.fill("class_icon", _facts(), [])
    assert done.state == "filled" and len(done.added) == 1
    assert source.find("class_icon", _facts()) == done.added[0]
    again = filler.fill("class_icon", _facts(), [])
    assert (again.state, again.added) == ("nothing", [])
    # SteamGridDB's slot: no install art.
    assert filler.fill("hero", _facts(), []).state == "nothing"
    assert source.find("hero", _facts()) is None


def test_constructed_a_table_not_at_hand_is_not_available_and_finds_nothing(
    tmp_path: Path,
) -> None:
    def read(name: str) -> Iterable[Mapping[str, str]]:
        raise TableMissingError(f"the game table {name} is not downloaded")

    reader = ArtInstall(
        product=PRODUCT,
        version=VERSION,
        files=FakeFiles({}),
        tables=TableRows(read),
        store=ArtStore(tmp_path / "art"),
        config=load_config(CONFIG),
    )
    done = InstallFiller(reader).fill("class_icon", _facts(), [])
    assert done.state == "not_available" and "ChrClasses" in (done.detail or "")
    assert StoredInstallArt(reader).find("class_icon", _facts()) is None


def test_constructed_a_game_store_that_will_not_open_is_a_failed_fill(tmp_path: Path) -> None:
    def opener() -> FakeFiles:
        raise casc.CascMissingError("no Data folder")

    reader = ArtInstall(
        product=PRODUCT,
        version=VERSION,
        files=opener,
        tables=TableRows(lambda name: _tables()[name]),
        store=ArtStore(tmp_path / "art"),
        config=load_config(CONFIG),
    )
    done = InstallFiller(reader).fill("class_icon", _facts(), [])
    assert (done.state, done.detail) == ("failed", "no Data folder")
    # Finding what is stored never opens the game's files.
    assert StoredInstallArt(reader).find("class_icon", _facts()) is None


def test_constructed_a_slot_with_no_install_art_says_why(tmp_path: Path) -> None:
    reader = _reader(tmp_path, FakeFiles({}))
    done = InstallFiller(reader).fill("crest", _facts(faction="horde"), [])
    assert done.state == "nothing" and "horde" in (done.detail or "")


# ─── every class's and race's icon (M25-08) ──────────────────────────────────


def _named_tables() -> dict[str, list[dict[str, str]]]:
    """`_tables()` with the class file names and the names a game shows
    (constructed), and a second Human row, as the real table has (race 23)."""
    tables = _tables()
    names = [("WARRIOR", "Warrior"), ("PALADIN", "Paladin"), ("HUNTER", "Hunter")]
    tables["ChrClasses"] = [
        dict(row, Filename=f, Name_lang=n)
        for row, (f, n) in zip(tables["ChrClasses"], names, strict=True)
    ]
    races = ["Human", "Undead", "Harronir"]
    tables["ChrRaces"] = [
        dict(row, Name_lang=n) for row, n in zip(tables["ChrRaces"], races, strict=True)
    ]
    tables["ChrRaces"].append(
        {"ID": "23", "ClientFileString": "Human", "Alliance": "0", "Name_lang": "Human"}
    )
    return tables


def test_constructed_every_icon_reads_each_class_and_race_once(tmp_path: Path) -> None:
    files = FakeFiles({100: DXT1, 500: ATLAS})
    got = artinstall.every_icon(_reader(tmp_path, files, tables=_named_tables()))
    assert got.reason is None
    classes = [(i.id, i.key, i.name, i.image is not None) for i in got.classes]
    assert classes == [
        (1, "WARRIOR", "Warrior", True),
        (2, "PALADIN", "Paladin", False),
        (3, "HUNTER", "Hunter", False),
    ]
    assert "names no file" in (got.classes[1].reason or "")
    assert "file 103" in (got.classes[2].reason or "")
    # Each race once per name (race 23 is race 1's Human), both sexes; a
    # client string art_install.toml does not list (Harronir) has none.
    races = [(i.id, i.key, i.name, i.sex, i.image is not None) for i in got.races]
    assert races == [
        (1, "Human", "Human", "male", True),
        (1, "Human", "Human", "female", True),
        # The same file and crop as the Human male's, already held.
        (5, "Scourge", "Undead", "male", True),
        (5, "Scourge", "Undead", "female", False),
    ]
    assert got.races[2].image == got.races[0].image
    assert "outside" in (got.races[3].reason or "")
    # A second run reads no file: the store holds them.
    again = FakeFiles({})
    second = artinstall.every_icon(_reader(tmp_path, again, tables=_named_tables()))
    assert again.reads == []
    assert [i.image for i in second.classes] == [i.image for i in got.classes]
    assert [i.image for i in second.races] == [i.image for i in got.races]


def test_constructed_every_icon_without_fill_reads_no_file(tmp_path: Path) -> None:
    files = FakeFiles({100: DXT1, 500: ATLAS})
    got = artinstall.every_icon(_reader(tmp_path, files, tables=_named_tables()), fill=False)
    assert files.reads == []
    assert all(i.image is None for i in got.classes + got.races)
    assert got.classes[0].reason == "not in wowlab's art folder yet"


def test_constructed_a_game_store_that_will_not_open_stops_the_reading(tmp_path: Path) -> None:
    opened: list[int] = []

    def opener() -> FakeFiles:
        opened.append(1)
        raise casc.CascMissingError("no Data folder")

    reader = ArtInstall(
        product=PRODUCT,
        version=VERSION,
        files=opener,
        tables=TableRows(lambda name: _named_tables()[name]),
        store=ArtStore(tmp_path / "art"),
        config=load_config(CONFIG),
    )
    got = artinstall.every_icon(reader)
    assert opened == [1]
    assert "your game folder's files could not be read" in (got.classes[0].reason or "")
    assert all(i.image is None for i in got.classes + got.races)


def test_constructed_no_icons_without_a_table_or_a_version(tmp_path: Path) -> None:
    def read(name: str) -> Iterable[Mapping[str, str]]:
        raise TableMissingError(f"the game table {name} is not downloaded")

    reader = ArtInstall(
        product=PRODUCT,
        version=VERSION,
        files=FakeFiles({}),
        tables=TableRows(read),
        store=ArtStore(tmp_path / "art"),
        config=load_config(CONFIG),
    )
    got = artinstall.every_icon(reader)
    assert (got.classes, got.races) == ([], [])
    assert got.reason == "the game table ChrClasses is not downloaded"
    unknown = artinstall.every_icon(_reader(tmp_path, FakeFiles({}), version=None))
    assert unknown.reason is not None and "version is not known" in unknown.reason
    other = artinstall.every_icon(_reader(tmp_path, FakeFiles({}), version="1.15.9.1"))
    assert other.reason == "art_install.toml has no entry for version 1.15.9.1"
