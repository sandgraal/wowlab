#!/usr/bin/env python3
"""Write a derived fixture of where the install keeps faction, race, class and
spec art (M23-02, ADR-0041 (1), ADR-0033).

    uv run python scripts/art_facts.py --flavor FOLDER --tables-dir DIR \
        --captured YYYY-MM-DD --out PATH [--root INSTALL] [--other-build VERSION ...]

Reads, for the flavor's own build, the game tables `ChrClasses`,
`ChrSpecialization`, `ChrRaces`, `UiTextureAtlas`, `UiTextureAtlasMember`,
`LoadingScreens`, `ManifestInterfaceData`, `FactionGroup` (a faction's
icon), `Map` (which maps show a background) and `UiTextureAtlasElement`
(recorded as served, not read) from wowlab's game-data cache
(`--tables-dir`, holding `tables/<version>/`, as `gamedata` writes it; the
script never downloads), and `art_install.toml`'s entry for the flavor's
version. Every file those name is looked up in the install through `casc`
(read-only) and, when local, read through `blp`: its state, content hash,
header size and format, and, for a file the art would use, the MD5 of its
decoded RGBA or of the atlas member's crop of it, the fraction of the crop's
pixels that are not fully transparent and, for a background, the box its
pixels of alpha at least 128 fill. No byte of a file, no pixel, no install path.

`--other-build` records, for another build whose tables are in the cache,
which of the atlas and art tables are there, their atlas rows for race
icons and logos, `raceicon-human-male`'s crop and the first specialization
rows (what wago.tools serves; the install is not asked).

Refusals (exit 1): `--out` that is a link, one inside a game install, one
already there; a flavor not in the install, or with no version; a table
missing from the cache; any `casc`, `install` or `blp` error opening the
build, in one line on stderr. Written only after everything is read.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import tomllib
from collections import Counter
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from wowlab_core import blp, casc
from wowlab_core.errors import WowlabError
from wowlab_core.install import InstallError, discover

SCHEMA = 1
TABLES = (
    "ChrClasses",
    "ChrSpecialization",
    "ChrRaces",
    "UiTextureAtlas",
    "UiTextureAtlasMember",
    "LoadingScreens",
    "ManifestInterfaceData",
    "FactionGroup",
    "Map",
    "UiTextureAtlasElement",
)
OTHER_TABLES = (
    "ChrClasses",
    "ChrSpecialization",
    "UiTextureAtlas",
    "UiTextureAtlasMember",
    "UiTextureAtlasElement",
    "LoadingScreens",
)
SAMPLE_MEMBER = "raceicon-human-male"  # one member whose crop is compared across builds
LS_COLUMNS = (
    "NarrowScreenFileDataID",
    "WideScreenFileDataID",
    "WideScreen169FileDataID",
    "MainImageFileDataID",
    "LogoFileDataID",
)
FACTIONS = {"0": "alliance", "1": "horde", "2": "neutral"}
TOML = Path(__file__).resolve().parent.parent / "lab/core/src/wowlab_core/art_install.toml"
INSTALL_MARKER = ".build.info"
_HALF = bytes(0 if a < 128 else 1 for a in range(256))  # alpha below 128 becomes 0


class FactsError(Exception):
    """A refusal, reported in one line."""


def refuse_install(out: Path) -> None:
    """Refuse an output path that is a link or sits inside a game install."""
    if out.is_symlink():
        raise FactsError("--out is a link; a fixture is written to a plain path")
    try:
        parent = out.parent.resolve()
    except (OSError, RuntimeError) as exc:
        raise FactsError(f"cannot resolve the folder of --out ({exc})") from None
    for candidate in (parent, *parent.parents):
        if (candidate / INSTALL_MARKER).exists():
            raise FactsError("--out is inside a game install; nothing but guard writes there")


def _parts(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in version.split("."))


def _covers(entry: dict[str, Any], version: str) -> bool:
    v = _parts(version)
    return _parts(entry["from"]) <= v < _parts(entry["below"])


class Tables:
    """One build's cached CSVs, read by column name."""

    def __init__(self, tables_dir: Path, version: str) -> None:
        self.dir = tables_dir / "tables" / version
        self.version = version

    def has(self, name: str) -> bool:
        return (self.dir / f"{name}.csv").is_file()

    def rows(self, name: str) -> Iterator[dict[str, str]]:
        path = self.dir / f"{name}.csv"
        if not path.is_file():
            raise FactsError(f"{name} {self.version} is not in the game-data cache")
        with path.open(encoding="utf-8-sig", newline="") as handle:
            yield from csv.DictReader(handle)

    def header(self, name: str) -> list[str]:
        with (self.dir / f"{name}.csv").open(encoding="utf-8-sig", newline="") as handle:
            return next(csv.reader(handle))

    def record(self, name: str) -> dict[str, Any]:
        """The fetch record (sidecar) and row count of a cached table."""
        side = json.loads((self.dir / f"{name}.csv.json").read_text(encoding="utf-8"))
        return {
            "source": side.get("source"),
            "url": side.get("url"),
            "sha256": side.get("sha256"),
            "size": side.get("size"),
            "fetched_at": side.get("fetched_at"),
            "rows": sum(1 for _ in self.rows(name)),
        }


class Files:
    """The install's files by id, decoded once each."""

    def __init__(self, source: casc.CascSource, names: dict[int, str]) -> None:
        self.source = source
        self.names = names
        self._decoded: dict[int, blp.BlpImage] = {}

    def stat(self, fdid: int) -> dict[str, Any]:
        st = self.source.stat(fdid)
        out: dict[str, Any] = {
            "file_id": fdid,
            "manifest_name": self.names.get(fdid),
            "state": st.state,
            "content_hash": st.content_key,
        }
        if st.state == "local":
            header = blp.parse_header(bytes(self.source.read(fdid)))
            out["width"] = header.width
            out["height"] = header.height
            out["blp"] = (
                f"encoding {header.encoding}, alpha depth {header.alpha_depth}, alpha type {header.alpha_type}"
            )
        return out

    def image(self, fdid: int) -> blp.BlpImage:
        if fdid not in self._decoded:
            self._decoded[fdid] = blp.decode(bytes(self.source.read(fdid)))
        return self._decoded[fdid]

    def crop(self, fdid: int, left: int, top: int, right: int, bottom: int) -> dict[str, Any]:
        """The decoded crop [left, right) x [top, bottom): its MD5 and coverage."""
        img = self.image(fdid)
        if not (0 <= left < right <= img.width and 0 <= top < bottom <= img.height):
            return {"inside_texture": False}
        rgba = b"".join(
            img.rgba[(y * img.width + left) * 4 : (y * img.width + right) * 4]
            for y in range(top, bottom)
        )
        alpha = rgba[3::4]
        return {
            "inside_texture": True,
            "format": img.format,
            "rgba_md5": hashlib.md5(rgba, usedforsecurity=False).hexdigest(),
            "not_transparent": round(1 - alpha.count(0) / len(alpha), 4),
        }

    def whole(self, fdid: int) -> dict[str, Any]:
        img = self.image(fdid)
        out = self.crop(fdid, 0, 0, img.width, img.height)
        del out["inside_texture"]
        return out

    def opaque_box(self, fdid: int) -> dict[str, int] | None:
        """The smallest box holding every pixel whose alpha is at least 128
        (the backgrounds' letterbox bands are transparent, but their first
        and last rows hold alpha 17, which a box of "not 0" would take in)."""
        img = self.image(fdid)
        alpha = img.rgba[3::4].translate(_HALF)
        w = img.width
        top = bottom = None
        left, right = w, 0
        for y in range(img.height):
            row = alpha[y * w : (y + 1) * w]
            stripped = row.lstrip(b"\x00")
            if not stripped:
                continue
            top = y if top is None else top
            bottom = y + 1
            left = min(left, w - len(stripped))
            right = max(right, len(row.rstrip(b"\x00")))
        if top is None or bottom is None:
            return None
        return {"left": left, "top": top, "right": right, "bottom": bottom}


def _int(text: str | None) -> int:
    try:
        return int(text or 0)
    except ValueError:
        return 0


def _member_sample(atlases: dict[str, dict[str, str]], row: dict[str, str]) -> dict[str, Any]:
    """One atlas member's ids, atlas size and crop, as its build's tables give them."""
    a = atlases.get(row["UiTextureAtlasID"], {})
    return {
        "member_id": _int(row["ID"]),
        "atlas_id": _int(row["UiTextureAtlasID"]),
        "file_id": _int(a.get("FileDataID")),
        "atlas_size": [_int(a.get("AtlasWidth")), _int(a.get("AtlasHeight"))],
        "crop": [
            _int(row["CommittedLeft"]),
            _int(row["CommittedTop"]),
            _int(row["CommittedRight"]),
            _int(row["CommittedBottom"]),
        ],
    }


def art_facts(
    root: str | None,
    flavor_folder: str,
    tables_dir: Path,
    captured: str,
    other_builds: Sequence[str],
) -> dict[str, Any]:
    inst = discover(Path(root) if root else None)
    flavor = next((f for f in inst.flavors if f.folder == flavor_folder), None)
    if flavor is None:
        raise FactsError(f"no flavor folder {flavor_folder!r} in the install")
    if flavor.version is None:
        raise FactsError(f"{flavor_folder}: .build.info names no version for it")
    version = flavor.version
    tables = Tables(tables_dir, version)
    for name in TABLES:
        if not tables.has(name):
            raise FactsError(f"{name} {version} is not in the game-data cache")
    config = tomllib.loads(TOML.read_text(encoding="utf-8"))
    ranges = [r for r in config.get("range", []) if _covers(r, version)]
    if len(ranges) != 1:
        raise FactsError(
            f"art_install.toml has {len(ranges)} entries covering {version}; one is needed"
        )
    entry = ranges[0]

    names = {
        _int(r["ID"]): r["FilePath"] + r["FileName"] for r in tables.rows("ManifestInterfaceData")
    }
    source = casc.open_source(inst, flavor)
    files = Files(source, names)
    atlases = {r["ID"]: r for r in tables.rows("UiTextureAtlas")}
    members = {r["CommittedName"].lower(): r for r in tables.rows("UiTextureAtlasMember")}
    atlas_facts: dict[str, dict[str, Any]] = {}

    def atlas(atlas_id: str) -> dict[str, Any]:
        if atlas_id not in atlas_facts:
            row = atlases.get(atlas_id)
            if row is None:
                atlas_facts[atlas_id] = {"row": None}
            else:
                fact = files.stat(_int(row["FileDataID"]))
                fact["table_width"] = _int(row["AtlasWidth"])
                fact["table_height"] = _int(row["AtlasHeight"])
                fact["table_size_is_file_size"] = (
                    fact.get("width") == fact["table_width"]
                    and fact.get("height") == fact["table_height"]
                )
                atlas_facts[atlas_id] = fact
        return atlas_facts[atlas_id]

    def member(name: str) -> dict[str, Any]:
        row = members.get(name.lower())
        if row is None:
            return {"atlas_member": name, "found": False}
        crop = {
            "left": _int(row["CommittedLeft"]),
            "top": _int(row["CommittedTop"]),
            "right": _int(row["CommittedRight"]),
            "bottom": _int(row["CommittedBottom"]),
        }
        out: dict[str, Any] = {
            "atlas_member": row["CommittedName"],
            "found": True,
            "member_id": _int(row["ID"]),
            "atlas_id": _int(row["UiTextureAtlasID"]),
            "width": _int(row["Width"]),
            "height": _int(row["Height"]),
            "crop": crop,
            "crop_is_member_size": (
                crop["right"] - crop["left"] == _int(row["Width"])
                and crop["bottom"] - crop["top"] == _int(row["Height"])
            ),
            "flags": _int(row["CommittedFlags"]),
        }
        fact = atlas(row["UiTextureAtlasID"])
        out["file_id"] = fact.get("file_id")
        out["state"] = fact.get("state")
        if fact.get("state") == "local":
            out.update(
                files.crop(
                    fact["file_id"], crop["left"], crop["top"], crop["right"], crop["bottom"]
                )
            )
        return out

    groups = {r["InternalName"].lower(): r for r in tables.rows("FactionGroup")}

    def candidate(item: str, faction: str = "") -> dict[str, Any]:
        if item.startswith("table:"):
            column = item.removeprefix("table:").split(".", 1)[1]
            group = groups.get(faction)
            fdid = _int(group.get(column)) if group else 0
            fact = files.stat(fdid) if fdid else {"file_id": 0, "state": "none"}
            if fact["state"] == "local":
                fact.update(files.whole(fdid))
            return {"entry": item, "faction_group_id": _int(group["ID"]) if group else None, **fact}
        if item.startswith("file:"):
            fact = files.stat(int(item.removeprefix("file:")))
            # Whether any `UiTextureAtlas` row of this build names the file (a
            # whole file kept as an atlas would be cropped instead).
            fact["atlases_naming_it"] = sorted(
                _int(a["ID"]) for a in atlases.values() if _int(a["FileDataID"]) == fact["file_id"]
            )
            if fact["state"] == "local":
                fact.update(files.whole(fact["file_id"]))
            return {"entry": item, **fact}
        return {"entry": item, **member(item)}

    # Classes.
    class_icons = []
    class_file: dict[int, int] = {}
    for r in tables.rows("ChrClasses"):
        fdid = _int(r["IconFileDataID"])
        class_file[_int(r["ID"])] = fdid
        fact = files.stat(fdid) if fdid else {"file_id": 0, "state": "none"}
        if fact["state"] == "local":
            fact.update(files.whole(fdid))
        class_icons.append({"class_id": _int(r["ID"]), "filename": r["Filename"], **fact})

    # Specs.
    skip = set(entry.get("spec_skip_class_ids", []))
    spec_icons = []
    for r in tables.rows("ChrSpecialization"):
        fdid = _int(r["SpellIconFileID"])
        class_id = _int(r["ClassID"])
        row: dict[str, Any] = {
            "spec_id": _int(r["ID"]),
            "class_id": class_id,
            "order_index": _int(r["OrderIndex"]),
            "name": r["Name_lang"],
            "skipped": class_id in skip,
            "same_file_as_class_icon": class_file.get(class_id) == fdid,
        }
        row.update(files.stat(fdid) if fdid else {"file_id": 0, "state": "none"})
        spec_icons.append(row)

    # Races.
    race_map: dict[str, str] = entry.get("race_icon", {})
    races = []
    used: set[str] = set()
    for r in tables.rows("ChrRaces"):
        playable = _int(r["PlayableRaceBit"]) >= 0
        template = race_map.get(r["ClientFileString"])
        row = {
            "race_id": _int(r["ID"]),
            "client_file_string": r["ClientFileString"],
            "alliance": _int(r["Alliance"]),
            "faction": FACTIONS.get(r["Alliance"], "unknown"),
            "playable_race_bit": _int(r["PlayableRaceBit"]),
            "atlas_template": template,
        }
        if template:
            for sex in ("male", "female"):
                name = template.format(sex=sex)
                used.add(name.lower())
                row[sex] = member(name)
        if playable or template:
            races.append(row)
    unused = sorted(
        m["CommittedName"]
        for k, m in members.items()
        if k.startswith("raceicon128-") and k not in used
    )

    # Factions and backgrounds.
    screens = {r["ID"]: r for r in tables.rows("LoadingScreens")}
    maps = list(tables.rows("Map"))
    column = entry["background_column"].split(".", 1)[1]
    factions: dict[str, Any] = {}
    for name, spec in entry.get("faction", {}).items():
        bg_row = screens.get(str(spec["background"]))
        background: dict[str, Any] = {"loading_screen_id": spec["background"], "column": column}
        background["maps"] = [
            {"map_id": _int(m["ID"]), "name": m["MapName_lang"]}
            for m in maps
            if _int(m.get("LoadingScreenID")) == spec["background"]
        ]
        if bg_row is not None:
            fdid = _int(bg_row[column])
            background["skin"] = _int(bg_row.get("LoadingScreenSkinID"))
            background.update(files.stat(fdid) if fdid else {"file_id": 0, "state": "none"})
            if background["state"] == "local":
                background.update(files.whole(fdid))
                background["opaque_box"] = files.opaque_box(fdid)
        factions[name] = {
            "crest": [candidate(c, name) for c in spec.get("crest", [])],
            "background": background,
        }

    loading_screens = []
    for r in screens.values():
        for col in LS_COLUMNS:
            fdid = _int(r.get(col))
            if fdid:
                fact = files.stat(fdid)
                loading_screens.append(
                    {
                        "loading_screen_id": _int(r["ID"]),
                        "skin": _int(r.get("LoadingScreenSkinID")),
                        "column": col,
                        **fact,
                    }
                )
    columns_used = {col: sum(1 for r in screens.values() if _int(r.get(col))) for col in LS_COLUMNS}

    logos = [candidate(name) for name in entry.get("logo", [])]

    others: dict[str, Any] = {}
    for build in other_builds:
        other = Tables(tables_dir, build)
        found = {name: other.has(name) for name in OTHER_TABLES}
        rec: dict[str, Any] = {"tables_cached": found}
        if found["UiTextureAtlasMember"] and found["UiTextureAtlas"]:
            o_atlases = {r["ID"]: r for r in other.rows("UiTextureAtlas")}
            o_members = list(other.rows("UiTextureAtlasMember"))
            rec["UiTextureAtlas_columns"] = other.header("UiTextureAtlas")
            low = [(m["CommittedName"].lower(), m) for m in o_members]
            rec["raceicon128_members"] = sum(1 for n, _ in low if n.startswith("raceicon128-"))
            race64 = [m for n, m in low if n.startswith("raceicon-")]
            rec["raceicon_members"] = len(race64)
            rec["raceicon_member_sizes"] = dict(
                Counter(f"{_int(m['Width'])}x{_int(m['Height'])}" for m in race64)
            )
            rec["logo_members"] = sorted(
                m["CommittedName"] for n, m in low if n.startswith("logo-wow-")
            )
            sample = next((m for n, m in low if n == SAMPLE_MEMBER), None)
            if sample is not None:
                rec["raceicon_human_male"] = _member_sample(o_atlases, sample)
        if found["ChrClasses"]:
            rec["class_icon_files"] = {
                r["Filename"]: _int(r["IconFileDataID"]) for r in other.rows("ChrClasses")
            }
        if found["ChrSpecialization"]:
            specs = list(other.rows("ChrSpecialization"))
            rec["spec_rows"] = len(specs)
            rec["spec_classes"] = len({r["ClassID"] for r in specs})
            rec["spec_sample"] = [
                {
                    "spec_id": _int(r["ID"]),
                    "class_id": _int(r["ClassID"]),
                    "name": r["Name_lang"],
                    "spell_icon_file_id": _int(r["SpellIconFileID"]),
                }
                for r in specs[:3]
            ]
        if found["LoadingScreens"]:
            rec["LoadingScreens_columns"] = other.header("LoadingScreens")
        rec["tables"] = {name: other.record(name) for name, ok in found.items() if ok}
        others[build] = rec

    return {
        "schema": SCHEMA,
        "kind": "install-art-derived",
        "made_by": "scripts/art_facts.py",
        "captured": captured,
        "flavor": flavor.folder,
        "product": flavor.product,
        "version": version,
        "build": flavor.build,
        "casc": {"locale": source.report.locale, "platform": source.report.platform},
        "art_install_entry": entry["label"],
        "tables": {name: tables.record(name) for name in TABLES},
        "atlases": dict(sorted(atlas_facts.items(), key=lambda kv: int(kv[0]))),
        "class_icons": class_icons,
        "spec_icons": spec_icons,
        "races": races,
        "raceicon128_members_not_mapped": unused,
        "raceicon_human_male": (
            _member_sample(atlases, members[SAMPLE_MEMBER]) if SAMPLE_MEMBER in members else None
        ),
        "factions": factions,
        "logos": logos,
        "loading_screens_columns_used": columns_used,
        "loading_screens": loading_screens,
        "other_builds": others,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--root", help="the install root (default: discovered)")
    parser.add_argument("--flavor", required=True, help="the flavor folder, e.g. _forever_")
    parser.add_argument("--tables-dir", required=True, type=Path, help="wowlab's game-data cache")
    parser.add_argument("--captured", required=True, help="the day, YYYY-MM-DD")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--other-build", action="append", default=[], help="another cached build")
    args = parser.parse_args(argv)
    try:
        refuse_install(args.out)
        if args.out.exists():
            raise FactsError(f"{args.out} is already there; nothing is overwritten")
        facts = art_facts(args.root, args.flavor, args.tables_dir, args.captured, args.other_build)
    except (FactsError, InstallError, casc.CascError, blp.BlpError, WowlabError, OSError) as exc:
        print(f"art_facts: {exc}", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(facts, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
