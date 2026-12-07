"""pictures: the address of every picture `wowlab ui` shows (M22-10, ADR-0040 (1)).

Two hosts, and nothing else, may serve a picture to the page; the page's
CSP names exactly these two in `img-src` (`ORIGINS`):

- **Item and spell icons**, from Wowhead's icon CDN:
  `https://wow.zamimg.com/images/wow/icons/medium/<icon>.jpg`. The icon is
  the game's own file name for it, read from the game tables wowlab keeps
  for the client's exact version (`gamedata`, ADR-0022), never from a
  record or the page. For an item: `Item.IconFileDataID`, or, when that is
  0, the default icon of the item's appearance
  (`ItemModifiedAppearance` → `ItemAppearance.DefaultIconFileDataID`); for
  a spell: `SpellMisc.SpellIconFileDataID` (difficulty 0 preferred, else
  the lowest); for a profession: `SkillLine.SpellIconFileID` (M25-07). The file id becomes a name through `ManifestInterfaceData`,
  the game's table of interface files: `FilePath` `Interface\\ICONS\\` (in
  any case) and `FileName` such as `INV_Sword_04.blp`, whose icon is
  `inv_sword_04` (docs/DATA_SOURCES.md, 2026-11-29). `ItemDisplayInfo` has
  no icon column in these builds.
- **Character portraits**, from Blizzard's render host: only an address
  Blizzard's profile API returned for that character (`bnet`, saved under
  the user data directory), never one made up from a name.

Every address is built here and checked once more before it is returned
(the way `links` checks an outside link): https, the host exactly, no user
name, password or port, no query or fragment, no `.` or `..` path segment,
only the characters a URL parser keeps as they are, and a URL parser writes
it back unchanged. Anything else is None, and the page draws an empty box.
An icon name is the game's file name lower-cased with its `.blp` dropped
and each single inner space made `-` (the CDN's form, checked by hand on
2026-11-29); a name holding anything but ASCII letters, digits, `_` and
`-` gets no icon (an apostrophe, a dot, a slash, `%`, `?`, any other
character).

The tables are read from the cache only; this module never downloads
(`char twink` downloads them with its own, `wowlab db2 fetch` does one by
one). Nothing here names a flavor or a build (L6).
"""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Protocol

from wowlab_core import gamedata

__all__ = [
    "ICON_ORIGIN",
    "ITEM_ICON_TABLES",
    "ORIGINS",
    "PORTRAIT_KEYS",
    "PORTRAIT_ORIGIN",
    "SKILL_LINE_ICON_TABLES",
    "SPELL_ICON_TABLES",
    "HasAsset",
    "icon_name",
    "icon_url",
    "item_icons",
    "portrait_of",
    "portrait_url",
    "skill_line_icons",
    "spell_icons",
]

ICON_ORIGIN = "https://wow.zamimg.com"
PORTRAIT_ORIGIN = "https://render.worldofwarcraft.com"
ORIGINS: Mapping[str, str] = {"icon": ICON_ORIGIN, "portrait": PORTRAIT_ORIGIN}
"""The page's picture origins by kind: the two `img-src` names, sent to the
page with the command list so the page holds no origin of its own."""

ITEM_ICON_TABLES: tuple[str, ...] = (
    "Item",
    "ItemModifiedAppearance",
    "ItemAppearance",
    "ManifestInterfaceData",
)
"""The tables an item's icon is read from. Table names only (L6)."""

SPELL_ICON_TABLES: tuple[str, ...] = ("SpellMisc", "ManifestInterfaceData")
"""The tables a spell's icon is read from."""

SKILL_LINE_ICON_TABLES: tuple[str, ...] = ("SkillLine", "ManifestInterfaceData")
"""The tables a profession's (skill line's) icon is read from."""

PORTRAIT_KEYS: tuple[str, ...] = ("avatar", "inset", "main-raw")
"""The picture of a character a row shows, in order of choice: the small
head-and-shoulders `avatar` first (Blizzard's character-media keys)."""

_ICON_PATH = "/images/wow/icons/medium/"
_ICON_SUFFIX = ".jpg"
_ICON_NAME = re.compile(r"[a-z0-9_-]{1,96}")
_ICON_FILE = re.compile(r"([A-Za-z0-9_-]+(?: [A-Za-z0-9_-]+)*)\.[Bb][Ll][Pp]")
_ICON_FOLDER = "interface\\icons\\"
_PORTRAIT_HOST = "render.worldofwarcraft.com"
_PORTRAIT_PATH = re.compile(r"(?:/[A-Za-z0-9._-]{1,128}){1,16}")
_URL_MAX = 500
_ID = re.compile(r"[1-9][0-9]{0,9}")


def _checked(url: str, origin: str, path: re.Pattern[str]) -> bool:
    """Whether `url` is `origin` followed by a path `path` matches, with no
    `.` or `..` segment, nothing after the path, and an address a URL parser
    writes back unchanged."""
    if len(url) > _URL_MAX or not url.isascii() or not url.startswith(origin + "/"):
        return False
    tail = url[len(origin) :]
    if not path.fullmatch(tail) or any(p in (".", "..") for p in tail.split("/")[1:]):
        return False
    parts = urllib.parse.urlsplit(url)
    return (
        parts.scheme == "https"
        and f"https://{parts.netloc}" == origin
        and parts.username is None
        and parts.password is None
        and parts.port is None
        and parts.path == tail
        and parts.query == ""
        and parts.fragment == ""
        and urllib.parse.urlunsplit(parts) == url
    )


_ICON_TAIL = re.compile(re.escape(_ICON_PATH) + r"[a-z0-9_-]{1,96}" + re.escape(_ICON_SUFFIX))


def icon_name(file_name: object) -> str | None:
    """The CDN's name for the icon the game files as `file_name`
    (`ManifestInterfaceData.FileName`, such as `INV_Sword_04.blp`), or None
    when it holds anything the rule above does not allow."""
    if not isinstance(file_name, str) or not file_name.isascii():
        return None
    found = _ICON_FILE.fullmatch(file_name)
    if found is None:
        return None
    name = found.group(1).lower().replace(" ", "-")
    return name if _ICON_NAME.fullmatch(name) else None


def icon_url(name: object) -> str | None:
    """The icon's address on the CDN, or None for a name that is not one."""
    if not isinstance(name, str) or not _ICON_NAME.fullmatch(name):
        return None
    url = f"{ICON_ORIGIN}{_ICON_PATH}{name}{_ICON_SUFFIX}"
    return url if _checked(url, ICON_ORIGIN, _ICON_TAIL) else None


def portrait_url(value: object) -> str | None:
    """`value` when it is a picture address on Blizzard's render host, as
    the profile API gives it; else None."""
    if not isinstance(value, str):
        return None
    return value if _checked(value, PORTRAIT_ORIGIN, _PORTRAIT_PATH) else None


class HasAsset(Protocol):
    """One of a character's pictures as `bnet` saves it."""

    @property
    def key(self) -> str: ...

    @property
    def url(self) -> str: ...


def portrait_of(assets: Sequence[HasAsset]) -> str | None:
    """The picture a row shows from a saved profile's pictures: the first
    of `PORTRAIT_KEYS` it has whose address passes `portrait_url`."""
    for key in PORTRAIT_KEYS:
        for asset in assets:
            if asset.key == key:
                checked = portrait_url(asset.url)
                if checked is not None:
                    return checked
    return None


# ─── the icon names, from the cached tables ─────────────────────────────────


def _rows(name: str, build: str, cache_dir: Path | None) -> Iterator[dict[str, str]] | None:
    return gamedata.cached_rows(name, build, cache_dir=cache_dir)


def _id(text: str | None) -> int | None:
    return int(text) if text is not None and _ID.fullmatch(text) else None


def _names(files: set[int], build: str, cache_dir: Path | None) -> dict[int, str] | None:
    """Each of `files` that is an icon, as its address; None when
    `ManifestInterfaceData` is not cached."""
    rows = _rows("ManifestInterfaceData", build, cache_dir)
    if rows is None:
        return None
    out: dict[int, str] = {}
    if not files:
        return out
    for row in rows:
        file = _id(row.get("ID"))
        if file is None or file not in files:
            continue
        if (row.get("FilePath") or "").lower() != _ICON_FOLDER:
            continue
        url = icon_url(icon_name(row.get("FileName")))
        if url is not None:
            out[file] = url
    return out


def _wanted(ids: Iterable[int]) -> set[int]:
    return {i for i in ids if isinstance(i, int) and not isinstance(i, bool) and i > 0}


def item_icons(
    item_ids: Iterable[int], build: str, *, cache_dir: Path | None = None
) -> dict[int, str] | None:
    """Each item of `item_ids` that has an icon, as its address, from the
    tables cached for exactly `build`; None when `Item` or
    `ManifestInterfaceData` is not cached. The appearance tables are read
    only for an item whose own icon is 0, and only when cached. Raises
    `ValueError` for a malformed build and `gamedata.MalformedTable` for a
    table that cannot be read."""
    wanted = _wanted(item_ids)
    if gamedata.missing_tables(("Item", "ManifestInterfaceData"), build, cache_dir=cache_dir):
        return None
    files: dict[int, int] = {}
    rows = _rows("Item", build, cache_dir)
    for row in rows if rows is not None else ():
        item = _id(row.get("ID"))
        if item is None or item not in wanted:
            continue
        file = _id(row.get("IconFileDataID"))
        if file is not None:
            files[item] = file
    without = wanted - files.keys()
    if without:
        files.update(_appearance_icons(without, build, cache_dir))
    names = _names(set(files.values()), build, cache_dir)
    if names is None:
        return None
    return {item: names[file] for item, file in sorted(files.items()) if file in names}


def _appearance_icons(items: set[int], build: str, cache_dir: Path | None) -> dict[int, int]:
    """The default icon of each item's appearance (modifier 0 preferred,
    else the lowest), for the items that have one; empty when either table
    is not cached."""
    modified = _rows("ItemModifiedAppearance", build, cache_dir)
    appearances = _rows("ItemAppearance", build, cache_dir)
    if modified is None or appearances is None:
        return {}
    chosen: dict[int, tuple[int, int]] = {}
    for row in modified:
        item = _id(row.get("ItemID"))
        if item is None or item not in items:
            continue
        appearance = _id(row.get("ItemAppearanceID"))
        modifier = row.get("ItemAppearanceModifierID") or ""
        order = int(modifier) if modifier.isascii() and modifier.isdigit() else 1 << 30
        if appearance is not None and (item not in chosen or order < chosen[item][0]):
            chosen[item] = (order, appearance)
    wanted = {appearance for _, appearance in chosen.values()}
    icons: dict[int, int] = {}
    for row in appearances:
        appearance = _id(row.get("ID"))
        file = _id(row.get("DefaultIconFileDataID"))
        if appearance is not None and appearance in wanted and file is not None:
            icons[appearance] = file
    return {item: icons[a] for item, (_, a) in chosen.items() if a in icons}


def spell_icons(
    spell_ids: Iterable[int], build: str, *, cache_dir: Path | None = None
) -> dict[int, str] | None:
    """Each spell of `spell_ids` that has an icon, as its address, from the
    tables cached for exactly `build` (`SpellMisc`, the row of difficulty
    0, else the lowest difficulty); None when either is not cached."""
    wanted = _wanted(spell_ids)
    if gamedata.missing_tables(SPELL_ICON_TABLES, build, cache_dir=cache_dir):
        return None
    chosen: dict[int, tuple[int, int]] = {}
    rows = _rows("SpellMisc", build, cache_dir)
    for row in rows if rows is not None else ():
        spell = _id(row.get("SpellID"))
        file = _id(row.get("SpellIconFileDataID"))
        if spell is None or spell not in wanted or file is None:
            continue
        level = row.get("DifficultyID") or ""
        order = int(level) if level.isascii() and level.isdigit() else 1 << 30
        if spell not in chosen or order < chosen[spell][0]:
            chosen[spell] = (order, file)
    names = _names({file for _, file in chosen.values()}, build, cache_dir)
    if names is None:
        return None
    return {s: names[f] for s, (_, f) in sorted(chosen.items()) if f in names}


def skill_line_icons(
    skill_lines: Iterable[int], build: str, *, cache_dir: Path | None = None
) -> dict[int, str] | None:
    """Each skill line of `skill_lines` (a profession) that has an icon, as
    its address, from the tables cached for exactly `build`
    (`SkillLine.SpellIconFileID`); None when either table is not cached."""
    wanted = _wanted(skill_lines)
    if gamedata.missing_tables(SKILL_LINE_ICON_TABLES, build, cache_dir=cache_dir):
        return None
    files: dict[int, int] = {}
    rows = _rows("SkillLine", build, cache_dir)
    for row in rows if rows is not None else ():
        line = _id(row.get("ID"))
        file = _id(row.get("SpellIconFileID"))
        if line is not None and line in wanted and file is not None:
            files[line] = file
    names = _names(set(files.values()), build, cache_dir)
    if names is None:
        return None
    return {line: names[file] for line, file in sorted(files.items()) if file in names}
