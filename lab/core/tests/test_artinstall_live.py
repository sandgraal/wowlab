"""`artinstall` on the owner's install, by hand (M23-07; ADR-0033 layer c).
Never run in CI (ADR-0012):

    WOWLAB_WOW_ROOT=<the install> uv run pytest -m live \
        lab/core/tests/test_artinstall_live.py -s -p no:cacheprovider

The client must be closed (`pgrep` finds no World of Warcraft). The build is
the derived fixture's (`fixtures/macos-71139/derived/install-art.json`);
skipped when the install has patched past it. The game tables of that build
are fetched once, serialised, from wago.tools into `tmp_path` (seven
requests; do not loop this), each checked against the sha256 the fixture
recorded. Then every slot the fixture names is filled into a store in
`tmp_path`: each class and spec icon, each race icon of either sex, each
faction's crest and background and the logo. The PNG stored for each must
decode to the very pixels M23-02 recorded (the MD5 of the RGBA of the file
or of the atlas member's crop), from the first entry of each list. A
background is the exception: it is stored trimmed to its opaque box, so the
whole picture is decoded here too, its MD5 checked against the recorded
one, and the stored PNG must be the recorded `opaque_box`'s rows and columns
of it, by `TRIMMED_MD5` (computed on the owner's install, 2026-11-30, client
closed). L1: every file opened under the install is opened read-only.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import time
import zlib
from pathlib import Path
from typing import Any

import pytest

from wowlab_core import blp, casc
from wowlab_core.artinstall import ArtInstall, Character, InstallSlot, TableRows
from wowlab_core.artstore import ArtStore
from wowlab_core.gamedata import GameData, WagoSource

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _live_install import live_root, live_source

FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "macos-71139" / "derived" / "install-art.json"
)
FACTS: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
TABLES = (
    "ChrClasses",
    "ChrSpecialization",
    "ChrRaces",
    "UiTextureAtlas",
    "UiTextureAtlasMember",
    "LoadingScreens",
    "FactionGroup",
)
# The MD5 of the RGBA of each background's recorded `opaque_box`, by file id.
TRIMMED_MD5: dict[int, str] = {
    7963776: "636c18161da63fc5a578157262b8e2b3",
    7963779: "cd24c6ae991cef5a631ff2163309adc3",
    7963775: "b4410e16f224ea730c12f9bf63425337",
}
_WRITING = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_OPENED: list[list[tuple[str, int]]] = []


def _audit(event: str, args: tuple[Any, ...]) -> None:
    if event == "open" and _OPENED:
        path, _mode, flags = args
        if isinstance(path, (str, bytes, os.PathLike)):
            _OPENED[-1].append((os.fsdecode(path), flags if isinstance(flags, int) else 0))


sys.addaudithook(_audit)


def _rgba_md5(png_bytes: bytes) -> tuple[int, int, str]:
    pos, idat, width, height = 8, b"", 0, 0
    while pos < len(png_bytes):
        (length,) = struct.unpack(">I", png_bytes[pos : pos + 4])
        kind, body = png_bytes[pos + 4 : pos + 8], png_bytes[pos + 8 : pos + 8 + length]
        if kind == b"IHDR":
            width, height = struct.unpack(">II", body[:8])
        elif kind == b"IDAT":
            idat += body
        pos += 12 + length
    raw = zlib.decompress(idat)
    line = width * 4 + 1
    rgba = b"".join(raw[y * line + 1 : (y + 1) * line] for y in range(height))
    return width, height, hashlib.md5(rgba, usedforsecurity=False).hexdigest()


def _cases() -> list[tuple[InstallSlot, Character, dict[str, Any]]]:
    """(slot, character, the fixture's row for what must be stored)."""
    out: list[tuple[InstallSlot, Character, dict[str, Any]]] = []
    for c in FACTS["class_icons"]:
        out.append(("class_icon", Character(class_id=c["class_id"]), c))
    classes = {c["class_id"]: c for c in FACTS["class_icons"]}
    for s in FACTS["spec_icons"]:
        if not s["skipped"]:
            out.append(("spec_icon", Character(spec_id=s["spec_id"]), classes[s["class_id"]]))
    for r in FACTS["races"]:
        if r["atlas_template"]:
            for sex in ("male", "female"):
                out.append(("race_icon", Character(race_id=r["race_id"], sex=sex), r[sex]))  # type: ignore[arg-type]
    for name, art in FACTS["factions"].items():
        faction = Character(faction=name)  # type: ignore[arg-type]
        if art["crest"]:
            out.append(("crest", faction, art["crest"][0]))
        out.append(("background", faction, art["background"]))
    out.append(("logo", Character(), FACTS["logos"][0]))
    return out


@pytest.mark.live
def test_live_every_slot_stores_the_recorded_pixels(tmp_path: Path) -> None:
    root = live_root("artinstall")
    source = live_source(FACTS, "artinstall")
    with WagoSource(max_attempts=2) as wago:
        data = GameData(wago, cache_dir=tmp_path / "gamedata")
        for name in TABLES:
            body = data.table(name, FACTS["version"]).read_bytes()
            assert hashlib.sha256(body).hexdigest() == FACTS["tables"][name]["sha256"], name
    reader = ArtInstall(
        product=FACTS["product"],
        version=FACTS["version"],
        files=source,
        tables=TableRows(lambda name: data.rows(name, FACTS["version"])),
        store=ArtStore(tmp_path / "art"),
    )
    assert reader.range is not None and reader.range.label == FACTS["art_install_entry"]
    opened: list[tuple[str, int]] = []
    _OPENED.append(opened)
    started = time.perf_counter()
    try:
        for slot, character, want in _cases():
            began = time.perf_counter()
            filled = reader.fill(slot, character)
            assert filled.image is not None, (slot, character, filled.passed_over)
            assert filled.passed_over == [], (slot, filled.passed_over)
            assert filled.key is not None and filled.key.file_id == want["file_id"]
            got = reader.store.read_image(filled.image.sha256)
            assert got is not None
            width, height, md5 = _rgba_md5(got[1])
            if slot == "background":
                assert filled.key.trim == "opaque"
                whole = blp.decode(source.read(want["file_id"]))
                assert (
                    hashlib.md5(whole.rgba, usedforsecurity=False).hexdigest() == (want["rgba_md5"])
                )
                box = want["opaque_box"]
                line = whole.width * 4
                rows = b"".join(
                    whole.rgba[y * line + box["left"] * 4 : y * line + box["right"] * 4]
                    for y in range(box["top"], box["bottom"])
                )
                expected = hashlib.md5(rows, usedforsecurity=False).hexdigest()
                print(f"background {want['file_id']}: trimmed MD5 {expected}")
                assert (width, height) == (box["right"] - box["left"], box["bottom"] - box["top"])
                assert md5 == expected, (slot, character)
                assert md5 == TRIMMED_MD5[want["file_id"]]
            else:
                assert md5 == want["rgba_md5"], (slot, character)
            print(
                f"{slot} {character.model_dump(exclude_none=True)}: file {want['file_id']} "
                f"{width}x{height} {len(got[1])} bytes "
                f"{'new' if filled.added else 'stored'} {time.perf_counter() - began:.2f} s"
            )
    finally:
        _OPENED.remove(opened)
    print(f"all slots: {time.perf_counter() - started:.1f} s")
    inside = [(p, f) for p, f in opened if Path(p).resolve().is_relative_to(root.resolve())]
    assert inside, "nothing was read from the install"
    assert all(flags & _WRITING == 0 for _, flags in inside)
    assert isinstance(source, casc.CascSource)
