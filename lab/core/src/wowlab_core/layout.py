"""layout: typed, read-only walk of a flavor folder (docs/LAB_PLAN.md §6.2, M10-06).

Input is a flavor folder, usually from `wowlab_core.install` (`Layout.for_flavor`,
`layouts(install)`), and the install root that holds it. Output is the
inventory every later tool starts from: accounts with their realms and
characters, SavedVariables with scope and owning addon, addons with every
TOC, WTF files, and the other areas (caches, logs, screenshots, errors,
fonts, loose overrides under `Interface/`). `classify()` answers what any
path is from the file map (`wowlab_core.filemap`, `docs/LAB_FILE_MAP.md`).

Account folder shapes (LAB_FILE_MAP "Folder shape", GLOSSARY "Second name"):

- `WTF/Account/<ACCOUNT>/<Realm>/<Character>/`: the retail shape. The realm
  folder is the realm's display name.
- `WTF/Account/<ACCOUNT>/<digits>/<First>-<Second>/`: the Forever beta
  shape. A folder made only of ASCII digits is reported as a numeric folder
  (probably the realm's numeric id, **[verify]**), never as a realm name; its character folders are split at the first hyphen into first and
  second name (character names are believed not to contain one,
  **[verify]**). The retail-style `<Realm>/<First>/` twin that holds only
  `AddOns.txt` is an ordinary character folder of the first shape;
  `Character.twins` names the folders of the other shape with the same
  first name, a match by name only, because which realm name goes with which
  numeric folder is unknown.

Not every folder under `WTF/Account/` is an account (M13-50): one is an
account folder when its name has the `<digits>#<n>` shape of a current
client's account folder, or when it holds a character folder (a realm or
digits folder with a folder inside other than `SavedVariables/`; an account
folder under an old account name). Any other is named in `not_accounts` and
is no `Account`; a file below it is a `WtfFile` of scope `other` with no
account, never a SavedVariables file of an account, and gets no account row
of the file map. One such folder is the client's own:
`WTF/Account/SavedVariables/`, where the client writes Blizzard
SavedVariables that belong to no account (`Blizzard_*.lua`, each with a
`.lua.bak`; when it writes them and whether it reads them back are
**[verify]**), which has file-map rows of its own.

Reads only (L1): directories are listed, files are `lstat`ed, and TOC files
are opened for reading. Nothing is created anywhere. A link is never
followed, whether it points inside the install or out: a symlink, a Windows
junction, or any other Windows reparse point that names another path (the
name-surrogate bit: a WCI link, a WSL symlink; `is_link`, the one test
discovery, `gaps` and `explain` use, M13-35, M13-37). Each is reported in `symlinks` with its
target text and whether that target resolves inside the install, and is
left out of the typed lists. Any other Windows reparse point (a cloud
placeholder, a deduplicated file, a file compressed with `compact /EXE`)
holds real content, so it is walked like a plain entry and named in
`reparse_points`, because the write gate refuses it all the same (M13-33).
Walks are
bounded in depth and entry count (`Limits`); a walk that hits a bound says so
in `truncated`. `wtf_walk()` walks `WTF/` alone and also names what the typed
lists leave out there (folders, FIFOs and other non-regular entries, links,
read errors), so a reader can say what it could not look at (M12-09). Nothing about a flavor is known here (L6): the folder comes
from the caller or from discovery.

Strings that come from file names are kept exactly as the operating system
returns them, which on POSIX can include lone surrogates for bytes that are
not UTF-8. JSON cannot carry those, so in JSON every such code point (and a
literal NUL) is written as NUL followed by four hex digits, the scheme
`snapshot` uses, and read back the same way:
`Inventory.model_validate_json(inv.model_dump_json()) == inv`.
"""

from __future__ import annotations

import os
import re
import stat
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    ValidationInfo,
)

from wowlab_core import charname, longpath
from wowlab_core import filemap as _filemap
from wowlab_core.filemap import FileMapEntry

# `is_link`: the one link test, defined in `install` so discovery uses it
# too (M13-37) and exported here: `layout.is_link is install.is_link`.
from wowlab_core.install import Flavor, Install, is_link
from wowlab_core.toc import MAX_TOC_BYTES, TocDocument, read_toc
from wowlab_core.verdict import gate_refuses_stat

__all__ = [
    "Account",
    "Addon",
    "AddonFile",
    "AddonFiles",
    "AddonSize",
    "AddonToc",
    "AddonsScan",
    "Area",
    "Character",
    "Classified",
    "Inventory",
    "Layout",
    "Limits",
    "Other",
    "Override",
    "Realm",
    "SavedVariablesFile",
    "Symlink",
    "Unclassified",
    "WalkError",
    "WtfFile",
    "WtfWalk",
    "absent",
    "classify",
    "has_second_names",
    "is_link",
    "layouts",
    "link_facts",
]

# Client-written folder and file names inside a flavor folder, looked up
# case-insensitively. None of them names a flavor (L6).
_WTF = "WTF"
_ACCOUNT = "Account"
_SAVED_VARIABLES = "SavedVariables"
# M13-50: the name of a current client's account folder, `<digits>#<n>`.
_ACCOUNT_NAME = re.compile(r"[0-9]+#[0-9]+")
# M13-50: what `tree` and the account choice say about a folder under
# `WTF/Account/` that is not taken as an account folder.
NOT_TAKEN_AS_ACCOUNT = (
    "not taken as an account folder: its name is not like 12345678#1 and it holds no "
    "realm folder with a character folder inside"
)
CLIENT_SAVED_VARIABLES = (
    "not an account folder: the client's own folder of Blizzard SavedVariables that "
    "belong to no account"
)
_OS_METADATA = "os-metadata"  # file-map entry id
_BLIZZARD_SV = "SavedVariables.lua"
_INTERFACE = "Interface"
_ADDONS = "AddOns"
_FONTS = "Fonts"
_SCREENSHOTS = "Screenshots"
_SV_SUFFIX = ".lua"
_BAK_SUFFIX = ".lua.bak"
_TOC_SUFFIX = ".toc"
_BLIZZARD_ADDON_PREFIX = "Blizzard_"
# Areas reported by `other()` as counts (LAB_PLAN §6.2), in this order.
_AREAS = (
    "Cache",
    "Logs",
    _SCREENSHOTS,
    "Errors",
    _FONTS,
    "BlizzardInterfaceCode",
    "BlizzardInterfaceArt",
)


# ─── JSON-safe strings from file names ──────────────────────────────────────

_NEEDS_ESCAPE = re.compile("[\x00\ud800-\udfff]")
_ESCAPED = re.compile("\x00([0-9A-F]{4})")


def _escape(text: str) -> str:
    return _NEEDS_ESCAPE.sub(lambda m: f"\x00{ord(m.group()):04X}", text)


def _unescape(text: str) -> str:
    if "\x00" not in text:
        return text
    restored = _ESCAPED.sub(lambda m: chr(int(m.group(1), 16)), text)
    if _escape(restored) != text:
        raise ValueError("malformed NUL escape in a file-name string")
    return restored


def _from_json_text(value: Any, info: ValidationInfo) -> Any:
    return _unescape(value) if info.mode == "json" and isinstance(value, str) else value


# A string taken from a file name: lone surrogates allowed, escaped in JSON.
FsText = Annotated[
    str,
    BeforeValidator(_from_json_text),
    PlainSerializer(_escape, when_used="json"),
]
FsPath = Annotated[
    Path,
    BeforeValidator(_from_json_text),
    PlainSerializer(lambda p: _escape(str(p)), return_type=str, when_used="json"),
]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ─── models ──────────────────────────────────────────────────────────────────


class Limits(_Model):
    """Bounds on every walk. `max_depth` counts folders below the walk's start."""

    max_depth: int = 24
    max_entries: int = 1_000_000
    max_toc_bytes: int = MAX_TOC_BYTES


class Symlink(_Model):
    """A link met by a walk (`is_link`: a symlink, a junction, or another
    Windows reparse point that names another path): reported, never
    followed."""

    path: FsText  # relative to the flavor folder, `/`-separated
    # The link text as stored; on Windows without an extended-length prefix
    # where it has a plain spelling (M13-43). None if it cannot be read.
    target: FsText | None
    # Whether the target resolves inside the install root. None when that is
    # unknown (M13-35): the link text cannot be read (a WCI link or a WSL
    # symlink on Windows), or resolving it fails (a loop) or ends at the
    # link itself (`link_facts`).
    inside_install: bool | None
    entry_id: str | None  # file-map entry for the link's own location


class ReparsePoint(_Model):
    """A Windows reparse point the walk went into (M13-33): no link
    (`is_link`), so it holds real content (a cloud placeholder, a
    deduplicated file, a file compressed with `compact /EXE`) and `layout`
    lists it and what is under it, but the write gate refuses it and
    everything under it (`verdict.gate_refuses_stat`)."""

    path: FsText  # relative to the flavor folder, `/`-separated


class WalkError(_Model):
    """A folder that could not be listed or an entry that could not be `lstat`ed."""

    path: FsText
    error: str


class Character(_Model):
    folder: FsText  # as found on disk
    path: FsText  # relative to the flavor folder
    realm_folder: FsText
    # `realm_name`: under a realm-name folder (`<Realm>/<Character>/`);
    # `numeric_folder`: under a digits-only folder (`<digits>/<First>-<Second>/`),
    # probably the realm's numeric id **[verify]**; not asserted to be a realm.
    shape: Literal["realm_name", "numeric_folder"]
    first_name: FsText  # the folder name, or the part before the first hyphen
    second_name: FsText | None  # after the first hyphen, numeric_folder shape only
    files: tuple[FsText, ...]  # regular files directly inside, sorted
    folders: tuple[FsText, ...]  # sub-folders, sorted (e.g. "SavedVariables")
    # Character folders of the other shape in the same account whose first
    # name matches (compared with case folded): a name match, not proof.
    twins: tuple[FsText, ...]


class Realm(_Model):
    folder: FsText
    path: FsText
    # `name`: a realm display name; `numeric`: a digits-only folder, probably
    # the realm's numeric id **[verify]**; never read as a realm name.
    kind: Literal["name", "numeric"]
    characters: tuple[Character, ...]


class Account(_Model):
    folder: FsText  # the account folder name (personal data; scrubbed in fixtures)
    path: FsText
    files: tuple[FsText, ...]  # regular files directly inside, sorted
    has_saved_variables: bool  # whether `SavedVariables/` exists
    realms: tuple[Realm, ...]


class SavedVariablesFile(_Model):
    path: FsText
    scope: Literal["account", "character"]
    # The owning addon, from the file name (`<Addon>.lua`, `<Addon>.lua.bak`);
    # None for Blizzard's own `SavedVariables.lua`.
    addon: FsText | None
    blizzard: bool  # Blizzard UI's own `SavedVariables.lua` (or its `.bak`)
    backup: bool  # a `.lua.bak` sibling, the previous write
    account: FsText
    realm_folder: FsText | None
    character_folder: FsText | None
    size: int
    mtime_ns: int
    entry_id: str | None


class WtfFile(_Model):
    """A regular file under `WTF/` other than SavedVariables."""

    path: FsText
    name: FsText
    # `machine`: directly in `WTF/`; `account`: directly in an account
    # folder; `character`: directly in a character folder; `other`: anywhere
    # else under `WTF/`.
    scope: Literal["machine", "account", "character", "other"]
    account: FsText | None
    realm_folder: FsText | None
    character_folder: FsText | None
    size: int
    mtime_ns: int
    entry_id: str | None


class AddonToc(_Model):
    file: FsText  # file name inside the addon folder
    # What follows the folder name and one `_` or `-` in the file stem
    # (`Foo_Mainline.toc` -> "Mainline"); None for `<Folder>.toc` and for a
    # TOC whose stem does not start with the folder name.
    suffix: FsText | None
    # Whether the stem is the folder name, optionally with a suffix. The
    # client loads only TOCs named after the folder.
    matches_folder: bool
    size: int
    # None when it could not be read. A TOC over `Limits.max_toc_bytes` is
    # read in part: its header only, `document.partial` (M22-21).
    document: TocDocument | None
    error: str | None


class Addon(_Model):
    name: FsText  # the folder name
    path: FsText
    # A folder named like one of Blizzard's own addons (`Blizzard_*`). The
    # client loads its own addons from game data, not from here **[verify]**;
    # an interface export writes under `BlizzardInterfaceCode/` instead
    # **[verify]**, so one here was most likely copied in.
    blizzard: bool
    tocs: tuple[AddonToc, ...]  # every `*.toc` directly inside, sorted by file name
    # The TOC the client would read, if it loads the addon at all, when that
    # follows from the file names alone: the one `<Folder>.toc` when no
    # suffixed TOC is present. With suffixed TOCs the choice depends on the
    # flavor's game type, which is not encoded here (Forever's preferred
    # suffix is **[verify]**).
    selected_toc: FsText | None
    selection: Literal["single", "depends_on_game_type", "no_toc"]


class AddonSize(_Model):
    """What one addon folder holds on disk (M25-21): its regular files, their
    bytes and the newest file time, from a bounded walk that never follows a
    link. `complete` is False when the walk met a link, a reparse point or
    an entry it could not read, or stopped at its bound: the numbers are
    then those of what it saw."""

    folder: FsText  # the addon folder's name, as `Addon.name`
    files: int | None  # None when the walk's bound was reached before this folder
    bytes: int | None
    changed_ns: int | None  # the newest regular file's modification time; None with no file
    complete: bool


class Override(_Model):
    """A loose file under `Interface/` outside `AddOns/`, or under `Fonts/`."""

    path: FsText
    area: Literal["interface", "fonts"]
    size: int
    mtime_ns: int
    entry_id: str | None


class Area(_Model):
    """One top-level area of the flavor folder, summarised."""

    name: str
    path: FsText | None  # as found on disk; None when absent
    present: bool
    symlink: bool  # the area folder itself is a symlink (not walked)
    files: int
    folders: int
    bytes: int
    truncated: bool


class Other(_Model):
    areas: tuple[Area, ...]
    overrides: tuple[Override, ...]


class AddonFile(_Model):
    path: FsText  # relative to the addon folder, `/`-separated
    size: int


class AddonFiles(_Model):
    """`Layout.addon_files()` (M25-22): every regular file below one addon
    folder, sorted depth first, and what the walk could not see."""

    files: tuple[AddonFile, ...]
    # Links met below the folder (never followed), and entries that could
    # not be listed or read, relative to the flavor folder.
    links: tuple[FsText, ...]
    errors: tuple[FsText, ...]
    truncated: bool  # past the walk's bound on depth or entries


class AddonsScan(_Model):
    """`Layout.addons_scan()` (M25-41): the addons, and what the scan could
    not see, for a reader that acts on what is *not* installed (`sv
    remove-orphans`): an absence counts only when the folder was read whole."""

    addons: tuple[Addon, ...]
    # Why `Interface/AddOns/` as a whole was not read: missing, a link or a
    # reparse point, not listable, or past the walk's bound. None when it was.
    problem: str | None
    # Names directly under `Interface/AddOns/` that are links or reparse
    # points, or that could not be read whole: an addon may be installed
    # there, so its saved data is not judged.
    unjudged: tuple[FsText, ...]


class Inventory(_Model):
    install_root: FsPath
    flavor_path: FsPath
    flavor_folder: FsText
    accounts: tuple[Account, ...]
    saved_variables: tuple[SavedVariablesFile, ...]
    addons: tuple[Addon, ...]
    wtf_files: tuple[WtfFile, ...]
    other: Other
    symlinks: tuple[Symlink, ...]
    # M13-33: every entry the walk went into whose `lstat` the write gate
    # refuses although it is no link, sorted by path. Empty off Windows.
    reparse_points: tuple[ReparsePoint, ...] = ()
    # Files the file map classifies `os-metadata` (`.DS_Store`, `._*`, …):
    # listed here and kept out of every other list and count.
    os_metadata: tuple[FsText, ...]
    errors: tuple[WalkError, ...]
    truncated: bool
    # M13-50: every folder directly under `WTF/Account/` that is not an
    # account folder, sorted by path. Left out of the JSON when empty.
    not_accounts: tuple[FsText, ...] = Field(default=(), exclude_if=lambda v: not v)


class WtfWalk(_Model):
    """`Layout.wtf_walk()`: one bounded walk of `WTF/` and nothing else
    (M12-09), with what the typed lists leave out, so a reader can say what
    it could not look at. `truncated` is this walk's own bound only."""

    accounts: tuple[Account, ...]
    saved_variables: tuple[SavedVariablesFile, ...]
    wtf_files: tuple[WtfFile, ...]
    folders: tuple[FsText, ...]  # every real folder below `WTF/` the walk met, sorted
    # Entries that are not a regular file, a folder or a link (FIFOs,
    # sockets, devices), sorted: named, never opened.
    not_regular: tuple[FsText, ...]
    symlinks: tuple[Symlink, ...]  # met at or below `WTF/`, never followed
    errors: tuple[WalkError, ...]  # folders that could not be listed, entries not `lstat`ed
    truncated: bool
    # M13-50: as `Inventory.not_accounts`. Left out of the JSON when empty.
    not_accounts: tuple[FsText, ...] = Field(default=(), exclude_if=lambda v: not v)


class Classified(_Model):
    """A path and its file-map entry."""

    status: Literal["classified"] = "classified"
    path: FsText  # relative to `base`, `/`-separated; "" is the base itself
    base: Literal["root", "flavor"]
    flavor_folder: FsText | None
    entry: FileMapEntry


class Unclassified(_Model):
    """A path the file map has no row for, or that is not inside the install."""

    status: Literal["unclassified"] = "unclassified"
    path: FsText
    base: Literal["root", "flavor"] | None
    flavor_folder: FsText | None
    reason: str


# ─── walking ─────────────────────────────────────────────────────────────────


@dataclass
class _Entry:
    rel: tuple[str, ...]  # relative to the flavor folder
    is_dir: bool
    size: int
    mtime_ns: int


@dataclass
class _Report:
    symlinks: list[Symlink] = field(default_factory=list)
    errors: list[WalkError] = field(default_factory=list)
    os_metadata: list[str] = field(default_factory=list)
    truncated: bool = False
    entries: int = 0
    # Entries that are not a regular file, a folder or a link (FIFOs,
    # sockets, devices): named here, never opened (M12-09).
    not_regular: list[str] = field(default_factory=list)
    # Every real folder the WTF walk met (M12-09).
    wtf_folders: list[str] = field(default_factory=list)
    # M13-33: entries walked although the write gate refuses them.
    reparse_points: list[ReparsePoint] = field(default_factory=list)
    # M13-50: folders under `WTF/Account/` that are not account folders.
    not_accounts: list[str] = field(default_factory=list)


def _is_saved_variables_name(name: str) -> bool:
    return name.casefold() == _SAVED_VARIABLES.casefold()


def not_account_note(folder: str) -> str:
    """M13-50: what a folder under `WTF/Account/` that is no account folder is,
    in words: the client's own `SavedVariables/`, or any other folder not
    taken as an account."""
    return CLIENT_SAVED_VARIABLES if _is_saved_variables_name(folder) else NOT_TAKEN_AS_ACCOUNT


def below_no_account(found: Classified | Unclassified) -> bool:
    """M13-50: whether `found` has no row because the account rows that
    matched it do not apply: it lies below a folder of `WTF/Account/` that is
    no account folder (the reason says which, and why)."""
    return isinstance(found, Unclassified) and any(
        f" is {words}" in found.reason for words in (NOT_TAKEN_AS_ACCOUNT, CLIENT_SAVED_VARIABLES)
    )


def _account_row(entry: FileMapEntry) -> bool:
    """M13-50: whether a file-map row describes something in an account
    folder (one of its patterns starts `WTF/Account/*`) and lets the gate
    write it: a row that says "no" is kept wherever it matches, so a path
    below a folder that is no account never becomes more editable."""
    if entry.edit == "no":
        return False
    return any(
        tuple(seg.casefold() for seg in p.split("/")[:3]) == ("wtf", "account", "*")
        for p in entry.match
    )


def _pick(
    fm: _filemap.FileMap,
    parts: tuple[str, ...],
    base: Literal["root", "flavor"],
    kind: _filemap.Kind,
    not_account: Callable[[str], bool],
) -> tuple[FileMapEntry | None, bool]:
    """The file-map row of `parts` and whether an account row was left out
    (M13-50): below `WTF/Account/<X>/` where `not_account(X)`, the rows of an
    account folder do not apply. `not_account` is asked only when an
    account row would win."""
    found = fm.matches(parts, base, kind)
    if (
        base == "flavor"
        and len(parts) >= 3
        and parts[0].casefold() == _WTF.casefold()
        and parts[1].casefold() == _ACCOUNT.casefold()
        and found
        and _account_row(found[0])
        and not_account(parts[2])
    ):
        kept = [e for e in found if not _account_row(e)]
        return (kept[0] if kept else None), True
    return (found[0] if found else None), False


def without_account_rows(
    found: Iterable[FileMapEntry],
    parts: tuple[str, ...],
    base: Literal["root", "flavor"],
    not_account: Callable[[str], bool],
) -> tuple[tuple[FileMapEntry, ...], bool]:
    """M13-69: every row of `found` (`FileMap.matches` of `parts`, in order)
    that applies, and whether account rows were left out: below
    `WTF/Account/<X>/` where `not_account(X)`, none of the rows of an account
    folder applies, as `_pick` decides for one row. `not_account` is asked
    only when an account row is among them. For a walk such as `gaps` that
    takes a row other than the first (M13-50 rule, M13-69)."""
    rows = tuple(found)
    if (
        base == "flavor"
        and len(parts) >= 3
        and parts[0].casefold() == _WTF.casefold()
        and parts[1].casefold() == _ACCOUNT.casefold()
        and any(_account_row(e) for e in rows)
        and not_account(parts[2])
    ):
        return tuple(e for e in rows if not _account_row(e)), True
    return rows, False


def not_account_on_disk(folder: Path) -> bool:
    """M13-69: `_not_account_on_disk`, for a walk outside this module
    (`gaps`) that judges a folder of `WTF/Account/` where `Layout.classify`
    with no list would."""
    return _not_account_on_disk(folder)


def _real_dirs(path: Path) -> list[str]:
    """The names of the real folders (no links) directly inside `path`;
    none when it cannot be listed."""
    out: list[str] = []
    try:
        listed = list(longpath.entries(path))
    except OSError:
        return out
    for e in listed:
        try:
            st = lstat_entry(e)
        except OSError:
            continue
        if stat.S_ISDIR(st.st_mode) and not is_link(path / e.name, st):
            out.append(e.name)
    return out


def _not_account_on_disk(folder: Path) -> bool:
    """M13-50: whether `folder` (a `WTF/Account/<X>`) is a real folder on
    disk that is no account folder, by the rule `Layout.accounts()` uses. A
    folder that is not there, or is a link, is not judged: False."""
    try:
        st = longpath.lstat(folder)
    except OSError:
        return False
    if not stat.S_ISDIR(st.st_mode) or is_link(folder, st):
        return False
    realms = ((r, _real_dirs(folder / r)) for r in _real_dirs(folder))
    return not _is_account_folder(folder.name, realms)


def _is_account_folder(name: str, realms: Iterable[tuple[str, Iterable[str]]]) -> bool:
    """M13-50: whether a folder under `WTF/Account/` is an account folder:
    its name has the `<digits>#<n>` shape, or one of `realms` (each sub-folder
    with the names of the folders inside it) other than `SavedVariables/`
    holds a folder other than `SavedVariables/`, a character folder."""
    if _ACCOUNT_NAME.fullmatch(name):
        return True
    return any(
        not _is_saved_variables_name(realm)
        and any(not _is_saved_variables_name(c) for c in characters)
        for realm, characters in realms
    )


def _rel_text(rel: Iterable[str]) -> str:
    return "/".join(rel)


def lstat_entry(entry: os.DirEntry[str]) -> os.stat_result:
    """`lstat` of one listed entry: never follows a link. One place, so a
    test can stand in Windows reparse-point attributes on any system."""
    return entry.stat(follow_symlinks=False)


def _is_within(child: Path, parent: Path) -> bool:
    return child == parent or parent in child.parents


def link_facts(path: Path, real_root: Path | None) -> tuple[str | None, bool | None]:
    """`(target, inside)` for the link at `path`: its link text exactly as
    stored (not normalised by pathlib; on Windows an extended-length prefix
    is dropped where the text has a plain spelling, M13-43), and whether it resolves inside
    `real_root` (the install root, resolved; None when that failed). Never
    lists or reads anything through the link; on Windows, resolving opens it
    with no access to read its final name. `inside` is None when it is
    unknown (M13-35): the link text cannot be read (`os.readlink` refuses a
    WCI link or a WSL symlink on Windows), the install root could not be
    resolved, or resolving the link fails (a loop) or ends at the link
    itself, so nothing says where it points."""
    try:
        target: str | None = os.readlink(longpath.extended(path))  # noqa: PTH115
    except (OSError, ValueError):
        target = None
    if target is None:
        return None, None
    if longpath.ON_WINDOWS:
        # Windows answers an absolute symlink's text as `\\?\C:\...`
        # (M13-43): shown plain, as every path is (M13-15). Text only, not
        # through `Path`, so a relative text is kept exactly as stored.
        target = longpath.plain_text(target)
    try:
        if real_root is None:
            return target, None
        resolved = longpath.resolve(path)
        if resolved == longpath.resolve(path.parent) / path.name:
            return target, None
        return target, _is_within(resolved, real_root)
    except (OSError, RuntimeError):  # a loop: RuntimeError on 3.12, OSError later
        return target, None


class Layout:
    """A read-only view of one flavor folder.

    `flavor_path` is the flavor folder; `install_root` defaults to its
    parent (a flavor folder is a child of the install root). Every method
    reads the disk afresh; nothing is cached between calls.
    """

    def __init__(
        self,
        flavor_path: Path | str,
        *,
        install_root: Path | str | None = None,
        limits: Limits | None = None,
    ) -> None:
        self.flavor_path = Path(flavor_path).absolute()
        self.install_root = (
            Path(install_root).absolute() if install_root is not None else self.flavor_path.parent
        )
        if not _is_within(self.flavor_path, self.install_root):
            raise ValueError(f"{self.flavor_path} is not inside {self.install_root}")
        self.limits = limits if limits is not None else Limits()
        self._filemap = _filemap.load()
        self._os_entry = self._filemap.entry(_OS_METADATA)
        self._real_root: Path | None = None

    @classmethod
    def for_flavor(
        cls, flavor: Flavor, install_root: Path | str | None = None, limits: Limits | None = None
    ) -> Layout:
        """A layout for a discovered flavor (`install.Flavor`)."""
        return cls(flavor.path, install_root=install_root, limits=limits)

    @property
    def flavor_folder(self) -> str:
        return self.flavor_path.name

    # ── low-level reads ────────────────────────────────────────────────────

    def _abs(self, rel: Iterable[str]) -> Path:
        return self.flavor_path.joinpath(*rel)

    def _children(self, rel: tuple[str, ...], report: _Report) -> list[os.DirEntry[str]]:
        try:
            # Entries' own `.path` may be extended-length (M13-15): callers
            # build a child's path from `rel` and the name.
            return sorted(longpath.entries(self._abs(rel)), key=lambda e: e.name)
        except FileNotFoundError:
            return []
        except OSError as exc:
            report.errors.append(WalkError(path=_rel_text(rel), error=exc.strerror or str(exc)))
            return []

    def _child(self, rel: tuple[str, ...], name: str, report: _Report) -> str | None:
        """The on-disk spelling of `name` in folder `rel`, compared with case folded."""
        wanted = name.casefold()
        for entry in self._children(rel, report):
            if entry.name.casefold() == wanted:
                return entry.name
        return None

    def _symlink(self, rel: tuple[str, ...]) -> Symlink:
        path = self._abs(rel)
        try:
            if self._real_root is None:
                self._real_root = longpath.resolve(self.install_root)
            real_root: Path | None = self._real_root
        except (OSError, RuntimeError):
            real_root = None
        target, inside = link_facts(path, real_root)
        found = self._filemap.classify(rel, "flavor", "any")
        return Symlink(
            path=_rel_text(rel),
            target=target,
            inside_install=inside,
            entry_id=found.id if found else None,
        )

    def _without_account_rows(self, link: Symlink, not_accounts: frozenset[str]) -> Symlink:
        """`link` with its entry id taken again so that below a folder of
        `WTF/Account/` named in `not_accounts` (the walk's, last parts) no
        account row applies (M13-69, as `Layout.classify` does)."""
        rel = tuple(link.path.split("/"))
        found, dropped = _pick(self._filemap, rel, "flavor", "any", not_accounts.__contains__)
        if not dropped:
            return link
        return link.model_copy(update={"entry_id": found.id if found else None})

    def _stat(
        self, rel: tuple[str, ...], entry: os.DirEntry[str], report: _Report
    ) -> _Entry | None:
        """`lstat` one entry; a link (`is_link`) is reported and dropped."""
        try:
            st = lstat_entry(entry)
        except OSError as exc:
            report.errors.append(WalkError(path=_rel_text(rel), error=exc.strerror or str(exc)))
            return None
        # Built from `rel`: an entry's own `.path` may be extended-length (M13-15).
        if is_link(self._abs(rel), st):
            report.symlinks.append(self._symlink(rel))
            return None
        self._note_reparse(rel, st, report)
        if stat.S_ISDIR(st.st_mode):
            return _Entry(rel, True, 0, st.st_mtime_ns)
        if stat.S_ISREG(st.st_mode):
            return _Entry(rel, False, st.st_size, st.st_mtime_ns)
        # FIFOs, sockets, devices: never opened, not inventoried; named in
        # the report for `wtf_walk`.
        report.not_regular.append(_rel_text(rel))
        return None

    def _list(self, rel: tuple[str, ...], report: _Report) -> list[_Entry]:
        """One folder's entries (no recursion), counted against the bound."""
        out: list[_Entry] = []
        for child in self._children(rel, report):
            if report.entries >= self.limits.max_entries:
                report.truncated = True
                break
            report.entries += 1
            found = self._stat((*rel, child.name), child, report)
            if found is not None:
                out.append(found)
        return out

    def _walk(self, top: tuple[str, ...], report: _Report) -> Iterator[_Entry]:
        """Depth-first, sorted, bounded walk below `top` (not including it)."""
        stack: list[tuple[tuple[str, ...], int]] = [(top, 0)]
        while stack:
            rel, depth = stack.pop()
            entries = self._list(rel, report)
            subdirs: list[tuple[str, ...]] = []
            for e in entries:
                yield e
                if e.is_dir:
                    subdirs.append(e.rel)
            if subdirs and depth >= self.limits.max_depth:
                report.truncated = True
                continue
            stack.extend((d, depth + 1) for d in reversed(subdirs))

    def _top(self, name: str, report: _Report) -> tuple[str, ...] | None:
        """A top-level folder of the flavor, if it is a real folder (not a link)."""
        return self._sub((), name, report)

    def _sub(self, rel: tuple[str, ...], name: str, report: _Report) -> tuple[str, ...] | None:
        """A sub-folder of `rel`, if it is a real folder (not a link)."""
        found = self._child(rel, name, report)
        if found is None:
            return None
        path = self._abs((*rel, found))
        try:
            st = longpath.lstat(path)
        except OSError as exc:
            report.errors.append(
                WalkError(path=_rel_text((*rel, found)), error=exc.strerror or str(exc))
            )
            return None
        if is_link(path, st):
            report.symlinks.append(self._symlink((*rel, found)))
            return None
        self._note_reparse((*rel, found), st, report)
        return (*rel, found) if stat.S_ISDIR(st.st_mode) else None

    @staticmethod
    def _note_reparse(rel: tuple[str, ...], st: os.stat_result, report: _Report) -> None:
        """Record `rel` when the write gate refuses its `lstat` (M13-33)."""
        if gate_refuses_stat(st):
            report.reparse_points.append(ReparsePoint(path=_rel_text(rel)))

    def _entry_id(
        self,
        rel: tuple[str, ...],
        is_dir: bool,
        not_account: Callable[[str], bool] = lambda _: False,
    ) -> str | None:
        """The file-map row's id; below a folder of `WTF/Account/` for which
        `not_account` holds, no account row (M13-50)."""
        found, _ = _pick(self._filemap, rel, "flavor", "dir" if is_dir else "file", not_account)
        return found.id if found else None

    def _os_metadata(self, e: _Entry, report: _Report) -> bool:
        """True (and recorded) when a file is operating-system metadata."""
        if e.is_dir or not self._os_entry.matches(e.rel, "file"):
            return False
        report.os_metadata.append(_rel_text(e.rel))
        return True

    # ── WTF ────────────────────────────────────────────────────────────────

    def _scan_wtf(
        self, report: _Report
    ) -> tuple[list[Account], list[SavedVariablesFile], list[WtfFile]]:
        accounts: list[Account] = []
        svs: list[SavedVariablesFile] = []
        wtf_files: list[WtfFile] = []
        wtf = self._top(_WTF, report)
        if wtf is None:
            return accounts, svs, wtf_files
        account_root = self._sub(wtf, _ACCOUNT, report)
        first_link = len(report.symlinks)
        entries = [e for e in self._walk(wtf, report) if not self._os_metadata(e, report)]
        report.wtf_folders.extend(_rel_text(e.rel) for e in entries if e.is_dir)
        by_folder: dict[tuple[str, ...], list[_Entry]] = {}
        for e in entries:
            by_folder.setdefault(e.rel[:-1], []).append(e)

        def files_in(rel: tuple[str, ...]) -> tuple[str, ...]:
            return tuple(e.rel[-1] for e in by_folder.get(rel, []) if not e.is_dir)

        def dirs_in(rel: tuple[str, ...]) -> tuple[str, ...]:
            return tuple(e.rel[-1] for e in by_folder.get(rel, []) if e.is_dir)

        account_names: list[str] = []
        strays: list[str] = []
        if account_root is not None:
            for name in dirs_in(account_root):
                arel = (*account_root, name)
                below = ((r, dirs_in((*arel, r))) for r in dirs_in(arel))
                if _is_account_folder(name, below):
                    account_names.append(name)
                else:
                    report.not_accounts.append(_rel_text(arel))
                    strays.append(name)
        known = frozenset(account_names)
        if strays:
            # M13-69: a link met below a folder that is no account takes no
            # account row, as `Layout.classify` gives it with this list.
            report.symlinks[first_link:] = [
                self._without_account_rows(s, frozenset(strays))
                for s in report.symlinks[first_link:]
            ]

        n_wtf = len(wtf)
        for e in entries:
            if e.is_dir:
                continue
            sub = e.rel[n_wtf:]
            sv = self._as_saved_variables(e, sub, known)
            if sv is not None:
                svs.append(sv)
                continue
            wtf_files.append(self._as_wtf_file(e, sub, known))

        if account_root is not None:
            for account_name in account_names:
                arel = (*account_root, account_name)
                realms: list[Realm] = []
                for realm_name in dirs_in(arel):
                    if realm_name.casefold() == _SAVED_VARIABLES.casefold():
                        continue
                    rrel = (*arel, realm_name)
                    numeric = charname.is_numeric_folder(realm_name)
                    characters = []
                    for char_name in dirs_in(rrel):
                        if char_name.casefold() == _SAVED_VARIABLES.casefold():
                            continue  # not a character (review probe, M10-06)
                        crel = (*rrel, char_name)
                        first, second = charname.split_folder(char_name, numeric=numeric)
                        characters.append(
                            Character(
                                folder=char_name,
                                path=_rel_text(crel),
                                realm_folder=realm_name,
                                shape="numeric_folder" if numeric else "realm_name",
                                first_name=first,
                                second_name=second,
                                files=files_in(crel),
                                folders=dirs_in(crel),
                                twins=(),
                            )
                        )
                    realms.append(
                        Realm(
                            folder=realm_name,
                            path=_rel_text(rrel),
                            kind="numeric" if numeric else "name",
                            characters=tuple(characters),
                        )
                    )
                accounts.append(
                    Account(
                        folder=account_name,
                        path=_rel_text(arel),
                        files=files_in(arel),
                        has_saved_variables=any(
                            d.casefold() == _SAVED_VARIABLES.casefold() for d in dirs_in(arel)
                        ),
                        realms=_with_twins(realms),
                    )
                )
        return accounts, svs, wtf_files

    def _as_saved_variables(
        self, e: _Entry, sub: tuple[str, ...], accounts: frozenset[str]
    ) -> SavedVariablesFile | None:
        """`sub` is relative to `WTF/`: `Account/<A>/…`, where `<A>` is one of
        the account folders `accounts` (M13-50: a file below a folder that is
        no account folder is no account's SavedVariables)."""
        if len(sub) < 3 or sub[0].casefold() != _ACCOUNT.casefold() or sub[1] not in accounts:
            return None
        name = sub[-1]
        lower = name.casefold()
        account = sub[1]
        if len(sub) == 3 and lower in (_BLIZZARD_SV.casefold(), (_BLIZZARD_SV + ".bak").casefold()):
            return SavedVariablesFile(
                path=_rel_text(e.rel),
                scope="account",
                addon=None,
                blizzard=True,
                backup=lower.endswith(".bak"),
                account=account,
                realm_folder=None,
                character_folder=None,
                size=e.size,
                mtime_ns=e.mtime_ns,
                entry_id=self._entry_id(e.rel, False),
            )
        if sub[-2].casefold() != _SAVED_VARIABLES.casefold() or len(sub) not in (4, 6):
            return None
        if lower.endswith(_BAK_SUFFIX.casefold()):
            addon, backup = name[: -len(_BAK_SUFFIX)], True
        elif lower.endswith(_SV_SUFFIX):
            addon, backup = name[: -len(_SV_SUFFIX)], False
        else:
            return None
        if not addon:
            return None
        character = len(sub) == 6
        return SavedVariablesFile(
            path=_rel_text(e.rel),
            scope="character" if character else "account",
            addon=addon,
            blizzard=False,
            backup=backup,
            account=account,
            realm_folder=sub[2] if character else None,
            character_folder=sub[3] if character else None,
            size=e.size,
            mtime_ns=e.mtime_ns,
            entry_id=self._entry_id(e.rel, False),
        )

    def _as_wtf_file(self, e: _Entry, sub: tuple[str, ...], accounts: frozenset[str]) -> WtfFile:
        # M13-50: below a folder of `WTF/Account/` that is no account folder,
        # a file is of scope `other` and of no account.
        in_accounts = (
            len(sub) >= 3 and sub[0].casefold() == _ACCOUNT.casefold() and sub[1] in accounts
        )
        account = realm = character = None
        scope: Literal["machine", "account", "character", "other"]
        if len(sub) == 1:
            scope = "machine"
        elif in_accounts and len(sub) == 3:
            scope, account = "account", sub[1]
        elif (
            in_accounts
            and len(sub) == 5
            and _SAVED_VARIABLES.casefold()
            not in (
                sub[2].casefold(),
                sub[3].casefold(),
            )
        ):
            scope, account, realm, character = "character", sub[1], sub[2], sub[3]
        else:
            scope = "other"
            if in_accounts:
                account = sub[1]
        return WtfFile(
            path=_rel_text(e.rel),
            name=sub[-1],
            scope=scope,
            account=account,
            realm_folder=realm,
            character_folder=character,
            size=e.size,
            mtime_ns=e.mtime_ns,
            entry_id=self._entry_id(e.rel, False, lambda name: name not in accounts),
        )

    # ── Interface ──────────────────────────────────────────────────────────

    def _scan_addons(self, report: _Report) -> list[Addon]:
        interface = self._top(_INTERFACE, report)
        if interface is None:
            return []
        addons_rel = self._sub(interface, _ADDONS, report)
        if addons_rel is None:
            return []
        out: list[Addon] = []
        for folder in self._list(addons_rel, report):
            self._os_metadata(folder, report)  # e.g. `Interface/AddOns/.DS_Store`
            if folder.is_dir:
                out.append(self._addon(folder.rel, report))
        return out

    def _addon(self, rel: tuple[str, ...], report: _Report) -> Addon:
        name = rel[-1]
        folded = name.casefold()
        tocs: list[AddonToc] = []
        for e in self._list(rel, report):
            fname = e.rel[-1]
            if self._os_metadata(e, report):
                continue  # e.g. an AppleDouble `._Foo.toc` is not a TOC
            if e.is_dir or not fname.casefold().endswith(_TOC_SUFFIX):
                continue
            stem = fname[: -len(_TOC_SUFFIX)]
            suffix: str | None = None
            head, sep, rest = (
                stem[: len(name)],
                stem[len(name) : len(name) + 1],
                stem[len(name) + 1 :],
            )
            if stem.casefold() == folded:
                matches = True
            elif head.casefold() == folded and sep in ("_", "-") and rest:
                matches, suffix = True, rest
            else:
                matches = False
            document: TocDocument | None = None
            error: str | None = None
            try:
                # A TOC over the limit gives its header only, marked
                # `partial` (M22-21); the limit is never raised for it.
                document = read_toc(
                    self._abs(e.rel), max_bytes=self.limits.max_toc_bytes, oversized="header"
                )
            except OSError as exc:
                error = exc.strerror or str(exc)
            tocs.append(
                AddonToc(
                    file=fname,
                    suffix=suffix,
                    matches_folder=matches,
                    size=e.size,
                    document=document,
                    error=error,
                )
            )
        candidates = [t for t in tocs if t.matches_folder]
        plain = [t for t in candidates if t.suffix is None]
        selection: Literal["single", "depends_on_game_type", "no_toc"]
        if not candidates:
            selection, selected = "no_toc", None
        elif len(candidates) == 1 and plain:
            selection, selected = "single", plain[0].file
        else:
            selection, selected = "depends_on_game_type", None
        return Addon(
            name=name,
            path=_rel_text(rel),
            blizzard=folded.startswith(_BLIZZARD_ADDON_PREFIX.casefold()),
            tocs=tuple(tocs),
            selected_toc=selected,
            selection=selection,
        )

    def _scan_other(self, report: _Report) -> Other:
        areas: list[Area] = []
        overrides: list[Override] = []
        for name in _AREAS:
            found = self._child((), name, report)
            if found is None:
                areas.append(
                    Area(
                        name=name,
                        path=None,
                        present=False,
                        symlink=False,
                        files=0,
                        folders=0,
                        bytes=0,
                        truncated=False,
                    )
                )
                continue
            top = self._top(name, report)
            if top is None:  # a symlink (reported) or not a folder
                linked = any(s.path == found for s in report.symlinks)
                areas.append(
                    Area(
                        name=name,
                        path=found,
                        present=True,
                        symlink=linked,
                        files=0,
                        folders=0,
                        bytes=0,
                        truncated=False,
                    )
                )
                continue
            sub_report = _Report(entries=report.entries)
            files = folders = size = 0
            for e in self._walk(top, sub_report):
                if self._os_metadata(e, sub_report):
                    continue
                if e.is_dir:
                    folders += 1
                else:
                    files += 1
                    size += e.size
                    if name == _FONTS:
                        overrides.append(self._override(e, "fonts"))
            report.entries = sub_report.entries
            report.symlinks.extend(sub_report.symlinks)
            report.reparse_points.extend(sub_report.reparse_points)
            report.os_metadata.extend(sub_report.os_metadata)
            report.errors.extend(sub_report.errors)
            report.truncated = report.truncated or sub_report.truncated
            areas.append(
                Area(
                    name=name,
                    path=found,
                    present=True,
                    symlink=False,
                    files=files,
                    folders=folders,
                    bytes=size,
                    truncated=sub_report.truncated,
                )
            )
        interface = self._top(_INTERFACE, report)
        if interface is not None:
            for child in self._list(interface, report):
                if child.rel[-1].casefold() == _ADDONS.casefold():
                    continue
                if self._os_metadata(child, report):
                    continue
                if not child.is_dir:
                    overrides.append(self._override(child, "interface"))
                    continue
                for e in self._walk(child.rel, report):
                    if not e.is_dir and not self._os_metadata(e, report):
                        overrides.append(self._override(e, "interface"))
        return Other(areas=tuple(areas), overrides=tuple(overrides))

    def _override(self, e: _Entry, area: Literal["interface", "fonts"]) -> Override:
        return Override(
            path=_rel_text(e.rel),
            area=area,
            size=e.size,
            mtime_ns=e.mtime_ns,
            entry_id=self._entry_id(e.rel, False),
        )

    # ── public ─────────────────────────────────────────────────────────────

    def accounts(self) -> tuple[Account, ...]:
        """Account folders under `WTF/Account/`, each with realms and
        characters; a folder there that is no account folder (M13-50: its
        name is not `<digits>#<n>` and it holds no character folder) is not
        one of them."""
        return tuple(self._scan_wtf(_Report())[0])

    def is_account_folder(self, folder: str) -> bool:
        """M13-50: whether `WTF/Account/<folder>/` is a real folder and an
        account folder by the rule `accounts()` uses, from a listing of it and
        of its sub-folders only (no walk of `WTF/`)."""
        report = _Report()
        wtf = self._top(_WTF, report)
        account_root = None if wtf is None else self._sub(wtf, _ACCOUNT, report)
        arel = None if account_root is None else self._sub(account_root, folder, report)
        if arel is None:
            return False
        realms = (
            (r.rel[-1], [c.rel[-1] for c in self._list(r.rel, report) if c.is_dir])
            for r in self._list(arel, report)
            if r.is_dir
        )
        return _is_account_folder(arel[-1], realms)

    def saved_variables(
        self, scope: Literal["account", "character"] | None = None
    ) -> tuple[SavedVariablesFile, ...]:
        """Every SavedVariables file, optionally of one scope, including
        Blizzard's `SavedVariables.lua` and `.lua.bak` siblings (flagged)."""
        found = self._scan_wtf(_Report())[1]
        return tuple(sv for sv in found if scope is None or sv.scope == scope)

    def wtf_files(self) -> tuple[WtfFile, ...]:
        """Every regular file under `WTF/` that is not a SavedVariables file."""
        return tuple(self._scan_wtf(_Report())[2])

    def wtf_walk(self) -> WtfWalk:
        """`accounts()`, `saved_variables()` and `wtf_files()` from one walk
        of `WTF/` only, with every folder it met, every entry that is not a
        regular file, folder or link, every symlink (never followed), every
        read error, and whether the walk hit a bound (M12-09)."""
        report = _Report()
        accounts, svs, wtf_files = self._scan_wtf(report)
        return WtfWalk(
            accounts=tuple(accounts),
            saved_variables=tuple(svs),
            wtf_files=tuple(wtf_files),
            folders=tuple(sorted(set(report.wtf_folders))),
            not_regular=tuple(sorted(set(report.not_regular))),
            symlinks=tuple(sorted({s.path: s for s in report.symlinks}.values(), key=_by_path)),
            errors=tuple(dict.fromkeys(report.errors)),
            truncated=report.truncated,
            not_accounts=tuple(sorted(report.not_accounts)),
        )

    def addons(self) -> tuple[Addon, ...]:
        """Every folder under `Interface/AddOns/`, with every TOC parsed."""
        return tuple(self._scan_addons(_Report()))

    def addon_sizes(self, folders: Iterable[str]) -> tuple[AddonSize, ...]:
        """Each named folder of `Interface/AddOns/`, walked (M25-21): its
        regular files, their bytes and the newest file time. A name is one
        plain path part (no separator, not `.` or `..`); the path is built
        here, never taken from the caller, and must be a real folder: a name
        that is a link, is not a folder or is not there is `complete=False`
        with no numbers. Reads directory listings and `lstat` only; a link
        inside is counted as an incomplete walk, never followed. A folder
        deeper than this layout's `max_depth` marks that folder incomplete.
        Every folder counts against one bound, this layout's `max_entries`:
        once it is reached, each folder not yet walked is `complete=False`
        with no numbers."""

        def unread(name: str) -> AddonSize:
            return AddonSize(folder=name, files=None, bytes=None, changed_ns=None, complete=False)

        top = _Report()
        interface = self._top(_INTERFACE, top)
        addons_rel = self._sub(interface, _ADDONS, top) if interface is not None else None
        # `Interface/AddOns/` listed once for every name, by exact name; its
        # entries count against the one bound.
        listed: dict[str, os.DirEntry[str]] = {}
        if addons_rel is not None:
            listed = {entry.name: entry for entry in self._children(addons_rel, top)}
        entries = len(listed)
        out: list[AddonSize] = []
        for name in folders:
            plain = (
                bool(name)
                and name not in (".", "..")
                and "/" not in name
                and "\\" not in name
                and "\x00" not in name
            )
            if addons_rel is None or not plain or entries >= self.limits.max_entries:
                out.append(unread(name))
                continue
            # A real folder of that name, or nothing: a link, a file or a
            # missing name is never walked.
            found = listed.get(name)
            if found is None:
                out.append(unread(name))
                continue
            rel = (*addons_rel, found.name)
            # `lstat` of that one entry: a link (reported, not followed) or
            # anything but a folder is not walked.
            stat_of = self._stat(rel, found, _Report())
            if stat_of is None or not stat_of.is_dir:
                out.append(unread(name))
                continue
            report = _Report(entries=entries)
            files = size = 0
            newest: int | None = None
            for e in self._walk(rel, report):
                if e.is_dir or self._os_metadata(e, report):
                    continue
                files += 1
                size += e.size
                newest = e.mtime_ns if newest is None else max(newest, e.mtime_ns)
            entries = report.entries
            complete = not (
                report.truncated
                or report.symlinks
                or report.reparse_points
                or report.errors
                or report.not_regular
            )
            out.append(
                AddonSize(
                    folder=name,
                    files=files,
                    bytes=size,
                    changed_ns=newest,
                    complete=complete,
                )
            )
        return tuple(out)

    def addon_files(self, addon: Addon) -> AddonFiles:
        """Every regular file below `addon`'s folder, links reported and
        never followed (M25-22). Operating-system metadata
        (`.DS_Store`, AppleDouble files) is left out."""
        report = _Report()
        top = tuple(addon.path.split("/"))
        files: list[AddonFile] = []
        for e in self._walk(top, report):
            if e.is_dir or self._os_metadata(e, report):
                continue
            files.append(AddonFile(path=_rel_text(e.rel[len(top) :]), size=e.size))
        return AddonFiles(
            files=tuple(files),
            links=tuple(s.path for s in report.symlinks),
            errors=tuple(e.path for e in report.errors),
            truncated=report.truncated,
        )

    def addons_scan(self) -> AddonsScan:
        """`addons()`, with what the scan could not see (M25-41)."""
        report = _Report()
        found = self._scan_addons(report)
        interface = self._child((), _INTERFACE, report)
        linked = {s.path for s in report.symlinks}
        addons = (
            self._child((interface,), _ADDONS, report)
            if interface is not None and interface not in linked  # never listed through a link
            else None
        )
        above = {""}  # the flavor folder itself, listed to find `Interface/`
        if interface is not None:
            above.add(interface)
        folder = f"{interface}/{addons}" if interface is not None and addons is not None else None
        if folder is not None:
            above.add(folder)
        problem: str | None = None
        unjudged: dict[str, None] = {}
        met = [
            *(s.path for s in report.symlinks),
            *(r.path for r in report.reparse_points),
            *(e.path for e in report.errors),
        ]
        for path in met:
            if path in above:
                problem = problem or (
                    f"{path}/ is a link, a reparse point, or could not be read"
                    if path
                    else "the game folder could not be read"
                )
            elif folder is not None and path.startswith(folder + "/"):
                unjudged[path[len(folder) + 1 :].split("/", 1)[0]] = None
        # An entry that is there but is no real folder (a regular file, a
        # Finder alias): not an empty addon folder (M25-41 review round 2).
        if problem is None and interface is not None and self._top(interface, _Report()) is None:
            problem = f"{interface} is not a folder"
        if (
            problem is None
            and interface is not None
            and addons is not None
            and self._sub((interface,), addons, _Report()) is None
        ):
            problem = f"{folder} is not a folder"
        if problem is None and folder is None:
            problem = f"there is no {_INTERFACE}/{_ADDONS}/ folder"
        if problem is None and report.truncated:
            problem = f"{folder}/ holds more entries than wowlab reads"
        return AddonsScan(addons=tuple(found), problem=problem, unjudged=tuple(unjudged))

    def other(self) -> Other:
        """Caches, logs, screenshots, errors, fonts, interface exports, and
        loose overrides under `Interface/` outside `AddOns/` and in `Fonts/`."""
        return self._scan_other(_Report())

    def inventory(self) -> Inventory:
        """Everything above in one pass, with every symlink met, every read
        error, and whether a bound was hit."""
        report = _Report()
        for e in self._list((), report):  # OS metadata at the flavor root
            self._os_metadata(e, report)
        accounts, svs, wtf_files = self._scan_wtf(report)
        addons = self._scan_addons(report)
        other = self._scan_other(report)
        seen: set[str] = set()
        symlinks = []
        for s in report.symlinks:
            if s.path not in seen:
                seen.add(s.path)
                symlinks.append(s)
        return Inventory(
            install_root=self.install_root,
            flavor_path=self.flavor_path,
            flavor_folder=self.flavor_folder,
            accounts=tuple(accounts),
            saved_variables=tuple(svs),
            addons=tuple(addons),
            wtf_files=tuple(wtf_files),
            other=other,
            symlinks=tuple(sorted(symlinks, key=lambda s: s.path)),
            reparse_points=tuple(
                sorted({r.path: r for r in report.reparse_points}.values(), key=lambda r: r.path)
            ),
            os_metadata=tuple(sorted(set(report.os_metadata))),
            errors=tuple(report.errors),
            truncated=report.truncated,
            not_accounts=tuple(sorted(report.not_accounts)),
        )

    def snapshot_subtrees(self, *, screenshots: bool = False) -> tuple[str, ...]:
        """The default snapshot subtrees of this flavor (LAB_PLAN §6.9),
        relative to the flavor folder: `WTF/`, `Interface/` (which holds
        `AddOns/` and the loose overrides outside it) and `Fonts/`, plus
        `Screenshots/` when `screenshots` is set. Each is named as it is
        spelled on disk (compared with case folded), or as the client
        spells it when it is absent. `Cache/`, `Logs/`, `Errors/`, the
        interface exports and anything outside the flavor folder (`Data/`)
        are never among them. Lists the flavor folder only; reads nothing else.
        """
        names = [_WTF, _INTERFACE, _FONTS]
        if screenshots:
            names.append(_SCREENSHOTS)
        report = _Report()
        return tuple(self._child((), name, report) or name for name in names)

    def classify(
        self,
        path: Path | str,
        *,
        is_dir: bool | None = None,
        not_accounts: Iterable[str] | None = None,
    ) -> Classified | Unclassified:
        """The file-map entry for `path`: absolute, or relative to the flavor
        folder. A path inside the install root but outside this flavor is
        matched against the install-root rows. Below a folder of
        `WTF/Account/` that is no account folder, no account row applies
        (M13-50): `not_accounts` names those folders (as `Inventory`'s, the
        last part of each path), or, None, each is judged on disk."""
        p = Path(path)
        absolute = p if p.is_absolute() else self.flavor_path / p
        names = None if not_accounts is None else frozenset(not_accounts)
        return _classify(
            absolute,
            self.install_root,
            {self.flavor_folder},
            _dir_hint(path, is_dir),
            probe=is_dir is None,
            not_accounts=names,
        )


def _by_path(link: Symlink) -> str:
    return link.path


def _with_twins(realms: list[Realm]) -> tuple[Realm, ...]:
    """Fill `Character.twins`: folders of the other shape whose first names
    match with case folded (LAB_FILE_MAP "Folder shape"; a name match only)."""
    by_first: dict[tuple[str, str], list[str]] = {}
    for realm in realms:
        for c in realm.characters:
            by_first.setdefault((c.shape, c.first_name.casefold()), []).append(c.path)
    out = []
    for realm in realms:
        chars = []
        for c in realm.characters:
            other = "realm_name" if c.shape == "numeric_folder" else "numeric_folder"
            twins = tuple(sorted(by_first.get((other, c.first_name.casefold()), [])))
            chars.append(c.model_copy(update={"twins": twins}))
        out.append(realm.model_copy(update={"characters": tuple(chars)}))
    return tuple(out)


def _normalize(path: Path) -> Path:
    """Absolute, with `.` and `..` resolved lexically (symlinks untouched)."""
    parts: list[str] = []
    anchor = path.anchor
    for part in path.absolute().parts[1 if anchor else 0 :]:
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    return Path(anchor, *parts) if anchor else Path(*parts)


def _dir_hint(path: Path | str | PurePath, is_dir: bool | None) -> bool | None:
    """`is_dir`, or True when the caller's path text ends in a separator."""
    if is_dir is None and isinstance(path, str) and path.endswith(("/", os.sep)):
        return True
    return is_dir


def _kind(
    path: Path, root: Path, is_dir: bool | None, *, probe: bool
) -> tuple[_filemap.Kind, bool]:
    """`(kind, absent)`: what to match `path` as, and whether nothing is on
    disk there. `is_dir` (the caller's word, or a trailing separator) sets
    the kind; `probe` (the caller gave no `is_dir`) allows an `lstat`.

    A path that is not on disk is matched as a file unless `is_dir` says
    folder (M13-29): a folder-only row describes a folder that is there, and
    a name alone cannot show it is one, so a missing `WTF/Account/A/x.txt`
    never matches the `realm-folder` row. File rows, which name a file by
    its shape, and `**` rows still match it. Only "no such file" and "not a
    directory" count as absent, and only with no link on the way down from
    `root` (`_missing`); a link on the way, or any other error (a folder
    that cannot be read), leaves the kind unknown, as before.
    """
    given: _filemap.Kind | None = None if is_dir is None else "dir" if is_dir else "file"
    if given is not None and not probe:
        return given, False
    try:
        st = longpath.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        if _missing(path, root):
            return given or "file", True
        return given or "any", False
    except OSError:
        return given or "any", False
    if given is not None:
        return given, False
    if stat.S_ISDIR(st.st_mode) and not is_link(path, st):
        return "dir", False
    if stat.S_ISREG(st.st_mode):
        return "file", False
    return "any", False  # a symlink, never followed to find out, or something else


def _same_file(candidate: Path, known: Path) -> bool:
    """Whether `candidate` is the folder `known` itself, never through a link.

    Compares `lstat` results (`os.path.samestat`), and refuses a candidate
    that is a link (`is_link`), so a case-only spelling is accepted on a
    case-insensitive volume (same entry) and a link is never followed.
    """
    try:
        st = longpath.lstat(candidate)
        if is_link(candidate, st):
            return False
        return os.path.samestat(st, longpath.lstat(known))
    except OSError:
        return False


def _relative_parts(target: Path, root: Path) -> tuple[str, ...] | None:
    """`target`'s parts below `root`, or None when it is not inside.

    An exact prefix is inside. A prefix that differs only in case is inside
    when it is the same folder on disk (a case-insensitive volume); on a
    case-sensitive volume the two spellings are different folders.
    """
    if _is_within(target, root):
        return target.relative_to(root).parts
    t_parts, r_parts = target.parts, root.parts
    if len(t_parts) < len(r_parts):
        return None
    if any(a.casefold() != b.casefold() for a, b in zip(t_parts, r_parts, strict=False)):
        return None
    if not _same_file(Path(*t_parts[: len(r_parts)]), root):
        return None
    return t_parts[len(r_parts) :]


def _flavor_spelling(first: str, root: Path, flavor_folders: set[str]) -> str | None:
    """The discovered spelling of the flavor folder `first` names, if any:
    the same string, or one differing only in case that is the same folder
    on disk."""
    if first in flavor_folders:
        return first
    for folder in sorted(flavor_folders):
        if folder.casefold() == first.casefold() and _same_file(root / first, root / folder):
            return folder
    return None


def _missing(path: Path, root: Path) -> bool:
    """Whether nothing is at `path`, found by walking down from `root` one
    `lstat` at a time: True at the first "no such file" or "not a
    directory". A link on the way (a symlink, a junction, or a reparse point
    that names another path) is never followed, so what is behind it is not
    known: False, as for any other error, or for a path that is there."""
    parts = _relative_parts(path, root)
    if parts is None:
        return False
    current = root
    for part in parts:
        current = current / part
        try:
            # Extended-length past the plain limit (M13-15): a long path
            # Windows refuses plainly is not "absent".
            st = longpath.lstat(current)
        except (FileNotFoundError, NotADirectoryError):
            return True
        except OSError:
            return False
        if is_link(current, st):
            return False
    return False


def absent(path: Path | str, install_root: Path | str) -> bool:
    """Whether nothing is on disk at `path` (absolute, inside
    `install_root`): "no such file" or "not a directory" with no link on the
    way down from the install root (M13-29). False for a path that is there,
    one behind a link, one that cannot be read, and one outside the root."""
    return _missing(_normalize(Path(path)), _normalize(Path(install_root)))


NO_ROW = "no file-map row matches"
"""`Unclassified.reason` for a path that is there but has no row."""
NOT_FOUND = "not found; nothing is at this path"
"""How every reason for a path that is not on disk begins (M13-29)."""
NO_ROW_LIKE = "no file-map row matches this whole path"
"""Rows match a whole path, never a bare name: a row may still name a file
by this path's last part elsewhere (M16-18; `explain` lists them)."""
AS_FOLDER = "end it with / to see what a folder by this name would be (/ works on Windows too)"
_NOT_FOUND_REASON = f"{NOT_FOUND}, and {NO_ROW_LIKE}"


def _no_row_reason(
    fm: _filemap.FileMap,
    parts: tuple[str, ...],
    base: Literal["root", "flavor"],
    kind: _filemap.Kind,
    *,
    absent: bool,
    inferred: bool,
) -> str:
    """Why no row matched, in plain words. For a path not on disk, "not
    found", and, when it was matched as a file only because nothing is
    there to say otherwise, how to ask for the folder row a trailing
    separator would match (M13-29)."""
    if not absent:
        return NO_ROW
    if inferred and kind == "file" and fm.classify(parts, base, "dir") is not None:
        return f"{_NOT_FOUND_REASON}; {AS_FOLDER}"
    return _NOT_FOUND_REASON


def _classify(
    path: Path,
    root: Path,
    flavor_folders: set[str],
    is_dir: bool | None,
    *,
    probe: bool,
    not_accounts: frozenset[str] | None = None,
) -> Classified | Unclassified:
    target = _normalize(path)
    root = _normalize(root)
    parts = _relative_parts(target, root)
    if parts is None:
        return Unclassified(
            path=str(target), base=None, flavor_folder=None, reason="not inside the install root"
        )
    rel = parts
    if not rel:
        return Unclassified(
            path="", base="root", flavor_folder=None, reason="the install root itself"
        )
    kind, absent = _kind(target, root, is_dir, probe=probe)
    inferred = is_dir is None
    fm = _filemap.load()
    flavor = _flavor_spelling(rel[0], root, flavor_folders)
    if flavor is not None:
        sub = rel[1:]

        def not_account(name: str) -> bool:
            if not_accounts is not None:
                return name in not_accounts
            return _not_account_on_disk(root.joinpath(flavor, *sub[:2], name))

        found, dropped = _pick(fm, sub, "flavor", kind, not_account)
        if found is not None:
            return Classified(path=_rel_text(sub), base="flavor", flavor_folder=flavor, entry=found)
        if dropped:
            # M13-50: the account rows matched, but the folder is no account.
            why = f"{_rel_text(sub[:3])} is {not_account_note(sub[2])}"
            return Unclassified(
                path=_rel_text(sub),
                base="flavor",
                flavor_folder=flavor,
                reason=f"{NOT_FOUND}, and {why}" if absent else why,
            )
        return Unclassified(
            path=_rel_text(sub),
            base="flavor",
            flavor_folder=flavor,
            reason=_no_row_reason(fm, sub, "flavor", kind, absent=absent, inferred=inferred),
        )
    found = fm.classify(rel, "root", kind)
    if found is not None:
        return Classified(path=_rel_text(rel), base="root", flavor_folder=None, entry=found)
    return Unclassified(
        path=_rel_text(rel),
        base="root",
        flavor_folder=None,
        reason=_no_row_reason(fm, rel, "root", kind, absent=absent, inferred=inferred),
    )


def classify(
    path: Path | str | PurePath, install: Install, *, is_dir: bool | None = None
) -> Classified | Unclassified:
    """The file-map entry for any path inside `install`: absolute, or relative
    to the install root. Flavor folders are the ones discovery reported
    (`install.flavors`), never recognised by name (L6). `is_dir` overrides the
    `lstat` used to tell a folder from a file. A symlink matches rows of
    either kind. A path that does not exist matches file rows and `**` rows
    only, unless it ends in a separator (then folder rows and `**` rows), and with
    no row it is `Unclassified` with a "not found" reason (M13-29)."""
    p = Path(path)
    absolute = p if p.is_absolute() else Path(install.root) / p
    folders = {f.folder for f in install.flavors}
    return _classify(
        absolute, Path(install.root), folders, _dir_hint(path, is_dir), probe=is_dir is None
    )


def _name_key(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def named_paths(folder: Path, parts: Sequence[str]) -> list[str]:
    """Every path under `folder` (relative to it, `/`-separated, sorted)
    whose last segments are `parts`, compared case-insensitively and in
    NFC (M16-18: `explain config-cache.wtf` finds the files by that name),
    shallowest first.
    Files, folders and links count; a link is never followed and a folder
    that cannot be listed is skipped. Reads only."""
    want = tuple(_name_key(p) for p in parts)
    if not want:
        return []
    found: list[str] = []
    stack: list[tuple[Path, tuple[str, ...]]] = [(folder, ())]
    while stack:
        here, rel = stack.pop()
        try:
            listed = longpath.entries(here)
        except (OSError, ValueError):
            continue
        for entry in listed:
            path = (*rel, entry.name)
            if len(path) >= len(want) and tuple(_name_key(p) for p in path[-len(want) :]) == want:
                found.append("/".join(path))
            try:
                if entry.is_dir(follow_symlinks=False) and not is_link(
                    here / entry.name, entry.stat(follow_symlinks=False)
                ):
                    stack.append((here / entry.name, path))
            except OSError:
                continue
    return sorted(found, key=lambda p: (p.count("/"), p))


def layouts(install: Install, limits: Limits | None = None) -> tuple[Layout, ...]:
    """One `Layout` per discovered flavor, in `install.flavors` order."""
    return tuple(Layout.for_flavor(f, install.root, limits) for f in install.flavors)


def has_second_names(lay: Layout) -> bool:
    """Whether a flavor names its characters by first and second name
    (M21-02): a digits-only folder of one of its accounts holds a
    `<First>-<Second>` character folder. The client then reports a player's
    second name where retail reports the realm (a crew key is
    `<First>-<Second>`), and its combat log writes four-part unit names.
    Read from the folders, never from the flavor's name (L6); a walk that
    cannot be made says no."""
    try:
        accounts = lay.wtf_walk().accounts
    except (OSError, ValueError):
        return False
    return any(
        c.second_name is not None
        for acct in accounts
        for realm in acct.realms
        if realm.kind == "numeric"
        for c in realm.characters
    )
