"""addonmanager: install or update addons from a release archive, through guard (M25-25, ADR-0043 (6)).

`addonarchive` gets, keeps and reads an archive; this module turns the
folders it keeps into one change to `Interface/AddOns/`, shows it, and makes
it through the write gate.

**The plan** (`plan`), made before anything is written, from a dry run of
the gate (the same checks under the same locks; nothing is written): for
each source, the archive and its sizes, every folder it keeps with the
version change (the installed TOC's `## Version:` and the archive's), whether
the folder is added, updated, unchanged or removed, and every file added,
replaced or deleted, with its SHA-256 before and after. A
file that already holds the archive's bytes is left alone. Inside an
updated folder, a file the archive no longer holds is deleted. A folder an
earlier install from the same repository put in and the new archive no
longer holds is removed (its files deleted). An installed folder or file
spelled in another case than the archive's keeps the spelling on disk, so a
case-insensitive disk never gets two names for one file. A link, or
anything that is not a regular file or a folder, inside a folder the plan
would change refuses the plan: wowlab never writes through a link.

**Changed since wowlab installed it.** Each install is recorded in
wowlab's own data folder (`addons-state.json`), never in the install: the
source, the version, the journal record, and every file's SHA-256 as
written. A folder whose files no longer hold those bytes (a patch, an edit,
another app) is *changed locally*, and the plan names each such file before
it is replaced (ADR-0043 (6), ADR-0044 (4)). A record whose change was
undone (`wowlab undo`) no longer counts. M25-26's patch ledger joins this
when it lands; until then "patched" means changed locally since wowlab
installed it.

**Which game version.** Records and pins are kept per game version, by
the install's folder and the product code `.flavor.info` gives (from
discovery, L6), with the flavor folder's path as a fallback, so they are
kept across a folder rename that keeps the product code; a beta's launch
has changed both its folder and its product code, and then records and
pins start empty. A flavor with no product code is keyed by its folder's path.

**Pins.** `pin` keeps a folder's installed version in the same file;
`addons update` (Update all) skips a pinned folder, one changed locally,
and one wowlab has no record of installing (by hand or another app) unless
the player names it, each with a note. Pins change nothing in the install.

**A folder a newer release dropped** is removed only when no other
installed addon requires it: the remaining folders' TOCs (and the new
release's) are read as text for `## Dependencies:`, `## RequiredDeps:`, any
`## Dep…:` (required) and `## OptionalDeps:` (optional), and the singular
`## RequiredDep:` and `## OptionalDep:`, which the client is not yet
confirmed to read. A required
folder is kept, naming who requires it; one only named as optional is
removed, naming who named it.

**The install** (`apply`) is one guard transaction (ADR-0021): the client
closed, `Interface/AddOns/` only, the pre-write snapshot first, journaled,
undoable as a whole by `wowlab undo`, which restores the previous code and
deletes what was added. SavedVariables are never part of it. With the
gate's locks held, every folder is listed and every file the plan left
alone is read again; any difference, or a gate plan that is not the plan
shown, raises `AddonPlanChangedError`, and the gate rolls back.

Reads of the install go through a descriptor opened without following a
link (L1). Nothing is run (L3).
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import stat
import uuid
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Literal, Protocol

import platformdirs
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from wowlab_core import addonarchive, guard, longpath
from wowlab_core.addonarchive import ArchiveFolder, DroppedEntry, Unpacked
from wowlab_core.errors import WowlabError
from wowlab_core.lookstore import LookLocationError, refuse_install
from wowlab_core.snapshot import make_private_dirs
from wowlab_core.toc import TocDocument, parse_toc, parse_toc_header

__all__ = [
    "ADDONS_DIR",
    "MAX_RECORDS",
    "MAX_STATE_BYTES",
    "STATE_FILE",
    "AddonManagerError",
    "AddonPlanChangedError",
    "FileChange",
    "FlavorRef",
    "FlavorState",
    "FolderChange",
    "InstallPlan",
    "InstallRecord",
    "Pin",
    "Source",
    "SourcePlan",
    "StateFile",
    "apply",
    "changed_locally",
    "effective_records",
    "folder_state",
    "has_records",
    "installed_version",
    "pin",
    "pins_of",
    "plan",
    "read_state",
    "state_path",
    "unpin",
]

ADDONS_DIR = "Interface/AddOns"
STATE_FILE = "addons-state.json"
MAX_STATE_BYTES = 64 * 1024 * 1024
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_O_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_MAX_INSTALLED_FILE = addonarchive.MAX_UNPACKED_BYTES
_PIECE = 1024 * 1024


class AddonManagerError(WowlabError):
    """An install or update that could not be planned or made."""


class AddonPlanChangedError(AddonManagerError):
    """The install changed after the plan; the gate rolled back."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ─── wowlab's own record: pins and installs ──────────────────────────────────


class Pin(_Model):
    folder: str
    version: str | None  # the installed version when it was pinned
    pinned_at: str


class InstallRecord(_Model):
    folder: str
    repo: str | None  # `owner/repo` on GitHub; None for an archive file
    tag: str | None
    asset: str | None
    archive_sha256: str
    version: str | None
    transaction: str  # the guard journal record that wrote it
    installed_at: str
    files: dict[str, str]  # folder-relative path -> SHA-256 written
    # True for the record of a change that removed the folder's files (a
    # newer release that no longer ships it): while that change is in
    # effect, the folder has no install record.
    removed: bool = False


MAX_RECORDS = 20
"""Install records kept per folder, newest first (one per change)."""


class FlavorState(_Model):
    pins: dict[str, Pin] = Field(default_factory=dict)  # by folded folder name
    # By folded folder name: every change wowlab made to the folder, newest
    # first, at most `MAX_RECORDS`; the newest whose change is still in
    # effect (not undone) is the folder's record, so undoing an update puts
    # the earlier install's record back.
    installs: dict[str, list[InstallRecord]] = Field(default_factory=dict)


class StateFile(_Model):
    format: Literal[1] = 1
    flavors: dict[str, FlavorState] = Field(default_factory=dict)  # by flavor path


def state_path() -> Path:
    """`<user data dir>/wowlab/addons-state.json`, read at call time."""
    return platformdirs.user_data_path("wowlab") / STATE_FILE


def _fold(name: str) -> str:
    return name.casefold()


def _refuse_place(folder: Path) -> None:
    try:
        refuse_install(folder, "wowlab's record of addons")
    except LookLocationError as exc:
        raise AddonManagerError(f"refused: {exc}; nothing was written") from None


def read_state(path: Path | None = None) -> StateFile:
    """The record; none yet is an empty one. A file that is not one raises
    `AddonManagerError`."""
    path = state_path() if path is None else path
    _refuse_place(path.parent)
    try:
        fd = os.open(path, os.O_RDONLY | _O_NOFOLLOW | _O_BINARY | _O_NONBLOCK)
    except FileNotFoundError:
        return StateFile()
    except OSError as exc:
        raise AddonManagerError(f"{path} could not be read ({exc.strerror or exc})") from None
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise AddonManagerError(f"{path} is not a plain file")
        data = handle.read(MAX_STATE_BYTES + 1)
    if len(data) > MAX_STATE_BYTES:
        raise AddonManagerError(f"{path} is over its limit of {MAX_STATE_BYTES:,} bytes")
    try:
        return StateFile.model_validate_json(data)
    except ValidationError:
        raise AddonManagerError(
            f"{path} is not wowlab's record of addons; move it aside to start a new one"
        ) from None


def _write_state(state: StateFile, path: Path | None = None) -> None:
    path = state_path() if path is None else path
    folder = path.parent
    _refuse_place(folder)
    make_private_dirs(folder)
    if path.is_symlink():
        raise AddonManagerError(f"{path} is a link; nothing was written")
    body = (json.dumps(state.model_dump(mode="json"), indent=1, sort_keys=True) + "\n").encode()
    tmp = folder / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_BINARY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(body)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


FlavorRef = Path | object
"""A flavor: an `install.Flavor` (its `path` and `product`), or its folder's path."""


def _flavor_path(flavor: FlavorRef) -> Path:
    return flavor if isinstance(flavor, Path) else Path(getattr(flavor, "path"))  # noqa: B009


def _flavor_keys(flavor: FlavorRef) -> list[str]:
    """The record's keys for `flavor`, the one written first: the install's
    folder and the product code (from discovery) when there is one, then
    the flavor folder's path."""
    path = _flavor_path(flavor)
    product = "" if isinstance(flavor, Path) else str(getattr(flavor, "product", "") or "")
    keys = [f"{path.parent}::{product}"] if product else []
    return [*keys, str(path)]


def _flavor_state(state: StateFile, flavor: FlavorRef) -> FlavorState:
    for key in _flavor_keys(flavor):
        found = state.flavors.get(key)
        if found is not None:
            return found
    return FlavorState()


def has_records(flavor: FlavorRef, *, path: Path | None = None) -> bool:
    """Whether wowlab keeps any pin or install record for `flavor`."""
    mine = _flavor_state(read_state(path), flavor)
    return bool(mine.pins or mine.installs)


def _with_flavor(state: StateFile, flavor: FlavorRef, mine: FlavorState) -> StateFile:
    """`state` with `mine` kept under `flavor`'s first key, its other keys
    dropped (a record kept by path moves to the product's key)."""
    keys = _flavor_keys(flavor)
    flavors = {k: v for k, v in state.flavors.items() if k not in keys[1:]}
    flavors[keys[0]] = mine
    return state.model_copy(update={"flavors": flavors})


def _now() -> str:
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")


def pin(
    flavor: FlavorRef, folder: str, version: str | None, *, path: Path | None = None
) -> tuple[Pin, bool]:
    """Pin `folder` at `version`; the pin, and whether it was new."""
    state = read_state(path)
    mine = _flavor_state(state, flavor)
    old = mine.pins.get(_fold(folder))
    if old is not None and old.version == version:
        return old, False
    made = Pin(folder=folder, version=version, pinned_at=_now())
    mine = mine.model_copy(update={"pins": {**mine.pins, _fold(folder): made}})
    _write_state(_with_flavor(state, flavor, mine), path)
    return made, True


def unpin(flavor: FlavorRef, folder: str, *, path: Path | None = None) -> bool:
    """Drop `folder`'s pin; whether there was one."""
    state = read_state(path)
    mine = _flavor_state(state, flavor)
    if _fold(folder) not in mine.pins:
        return False
    pins = {k: v for k, v in mine.pins.items() if k != _fold(folder)}
    _write_state(_with_flavor(state, flavor, mine.model_copy(update={"pins": pins})), path)
    return True


def pins_of(flavor: FlavorRef, *, path: Path | None = None) -> dict[str, Pin]:
    return dict(_flavor_state(read_state(path), flavor).pins)


def _undone(tx_id: str, history: Sequence[guard.HistoryRecord]) -> bool:
    """Whether the journal record `tx_id` is undone: an undo of it that is
    not itself undone."""
    seen: set[str] = set()

    def undone(rid: str) -> bool:
        if rid in seen:
            return False
        seen.add(rid)
        return any(r.undoes == rid and not undone(r.id) for r in history)

    return undone(tx_id)


def effective_records(
    state: FlavorState, history: Sequence[guard.HistoryRecord]
) -> dict[str, InstallRecord]:
    """Each folder's record: the newest of its records whose change is in
    effect (journaled and not undone), by folded folder name. A folder whose
    newest such record is a removal has none."""
    known = {r.id for r in history}
    out: dict[str, InstallRecord] = {}
    for key, records in state.installs.items():
        for rec in records:
            if rec.transaction in known and not _undone(rec.transaction, history):
                if not rec.removed:
                    out[key] = rec
                break
    return out


# ─── reading the install, without following a link ──────────────────────────


def _is_link(path: Path, st: os.stat_result) -> bool:
    if stat.S_ISLNK(st.st_mode):
        return True
    try:
        return stat.S_ISDIR(st.st_mode) and longpath.is_junction(path)
    except OSError:
        return True


def _read_regular(path: Path, limit: int) -> bytes:
    """The whole regular file at `path`, read without following a link;
    refused when it is larger than `limit`."""
    data, more = _read_head(path, limit)
    if more:
        raise AddonManagerError(f"{path} is larger than {limit:,} bytes")
    return data


def _read_head(path: Path, limit: int) -> tuple[bytes, bool]:
    """The first `limit` bytes of the regular file at `path`, and whether
    there is more: opened without following a link, checked by `fstat` to
    be the file `lstat` saw, and never read past `limit + 1` bytes."""
    try:
        seen = longpath.lstat(path)
    except OSError as exc:
        raise AddonManagerError(f"{path} cannot be read: {exc}") from exc
    if not stat.S_ISREG(seen.st_mode):
        raise AddonManagerError(f"{path} is not a regular file")
    try:
        with longpath.plain_errors():
            flags = os.O_RDONLY | _O_BINARY | _O_NOFOLLOW | _O_NONBLOCK | _O_CLOEXEC
            fd = os.open(longpath.extended(path), os.O_RDONLY | flags)
    except OSError as exc:
        raise AddonManagerError(f"{path} cannot be opened without following a link: {exc}") from exc
    with os.fdopen(fd, "rb") as handle:
        st = os.fstat(handle.fileno())
        if not stat.S_ISREG(st.st_mode) or (st.st_dev, st.st_ino) != (seen.st_dev, seen.st_ino):
            raise AddonManagerError(f"{path} changed while it was opened")
        data = handle.read(limit + 1)
    return data[:limit], len(data) > limit


def _sha_of(path: Path) -> str:
    return hashlib.sha256(_read_regular(path, _MAX_INSTALLED_FILE)).hexdigest()


def _addon_folders(flavor_dir: Path) -> dict[str, str]:
    """Every entry directly under `Interface/AddOns/`, folded name ->
    spelling on disk. A link on the way there is refused."""
    current = flavor_dir
    for part in ADDONS_DIR.split("/"):
        current = current / part
        try:
            st = longpath.lstat(current)
        except FileNotFoundError:
            return {}
        if _is_link(current, st):
            raise AddonManagerError(
                f"{current} is a link; wowlab never writes through one, so nothing was changed"
            )
        if not stat.S_ISDIR(st.st_mode):
            raise AddonManagerError(f"{current} is not a folder; nothing was changed")
    return {_fold(e.name): e.name for e in longpath.entries(current)}


def _list_folder(folder: Path) -> list[str]:
    """Every regular file under `folder`, folder-relative, sorted. A link or
    any other entry that is not a file or a folder refuses."""
    try:
        st = longpath.lstat(folder)
    except FileNotFoundError:
        return []
    if _is_link(folder, st) or not stat.S_ISDIR(st.st_mode):
        raise AddonManagerError(
            f"{folder} is a link or not a folder; wowlab never writes through one, so nothing "
            "was changed"
        )
    found: list[str] = []
    pending = [folder]
    while pending:
        here = pending.pop()
        for entry in sorted(longpath.entries(here), key=lambda e: e.name):
            path = here / entry.name
            st = longpath.lstat(path)
            rel = path.relative_to(folder).as_posix()
            if _is_link(path, st):
                raise AddonManagerError(
                    f"{path} is a link; wowlab never writes through one, so nothing was changed"
                )
            if stat.S_ISDIR(st.st_mode):
                pending.append(path)
            elif stat.S_ISREG(st.st_mode):
                found.append(rel)
            else:
                raise AddonManagerError(f"{path} is not a file or a folder; nothing was changed")
            if len(found) > addonarchive.MAX_FILES * 2:
                raise AddonManagerError(f"{folder} holds too many files to plan a change")
    return sorted(found)


def installed_version(folder: Path) -> str | None:
    """The first `## Version:` of the folder's TOCs named after it, in name
    order; None when none gives one."""
    try:
        names = sorted(e.name for e in longpath.entries(folder))
    except OSError:
        return None
    for name in names:
        if not addonarchive.toc_matches(folder.name, name):
            continue
        try:
            doc = parse_toc(_read_regular(folder / name, addonarchive.MAX_TOC_BYTES))
        except AddonManagerError:
            continue
        value = doc.get("Version")
        if value and value.strip():
            return value.strip()
    return None


def _toc_doc(path: Path) -> TocDocument | None:
    """An installed TOC, read as text: whole, or its header past
    `MAX_TOC_BYTES`; None when it cannot be read."""
    try:
        data, more = _read_head(path, addonarchive.MAX_TOC_BYTES)
    except AddonManagerError:
        return None
    return parse_toc_header(data) if more else parse_toc(data)


def _installed_dependencies(folder: Path) -> tuple[list[str], list[str]]:
    """What the TOCs named after `folder` require and name as optional."""
    required: list[str] = []
    optional: list[str] = []
    try:
        names = sorted(e.name for e in longpath.entries(folder))
    except OSError:
        return required, optional
    for name in names:
        if not addonarchive.toc_matches(folder.name, name):
            continue
        doc = _toc_doc(folder / name)
        if doc is None:
            continue
        needs, maybe = addonarchive.dependency_names(doc)
        required += [n for n in needs if n not in required]
        optional += [n for n in maybe if n not in optional]
    return required, optional


def changed_locally(
    folder: Path, record: InstallRecord | None, present: Sequence[str] | None = None
) -> tuple[str, ...]:
    """The files of `folder` that do not hold what wowlab installed, by the
    record (folder-relative): changed, added or gone. None recorded: none."""
    if record is None:
        return ()
    listed = _list_folder(folder) if present is None else list(present)
    out: list[str] = []
    for rel in listed:
        want = record.files.get(rel)
        if want is None or _sha_of(folder / rel) != want:
            out.append(rel)
    out += [rel for rel in record.files if rel not in set(listed)]
    return tuple(sorted(out))


# ─── the plan ────────────────────────────────────────────────────────────────


class Source(_Model):
    """Where one archive came from."""

    repo: str | None = None  # `owner/repo` on GitHub
    tag: str | None = None
    asset: str | None = None
    file: str | None = None  # a local archive the player named (CLI only)
    url: str | None = None


class FileChange(_Model):
    path: str  # flavor-relative
    change: Literal["add", "replace", "delete"]
    size: int | None
    before_sha256: str | None
    after_sha256: str | None
    changed_locally: bool = False


class FolderChange(_Model):
    folder: str  # as it is, or will be, spelled on disk
    # `kept`: a folder a newer release dropped, left in place because an
    # installed addon requires it (`needed_by`).
    change: Literal["add", "update", "remove", "unchanged", "kept"]
    installed_version: str | None
    new_version: str | None
    added: int
    replaced: int
    deleted: int
    unchanged: int
    # Files that do not hold what wowlab installed there (folder-relative);
    # always empty for a folder wowlab has no record of (`tracked` False).
    changed_locally: tuple[str, ...] = ()
    pinned: bool = False
    # Whether wowlab installed the folder there (its record is in effect);
    # a folder installed by hand or by another app is not tracked, and
    # wowlab cannot tell whether its files were changed. True for a new one.
    tracked: bool = True
    tocs: tuple[str, ...] = ()  # the release's TOC files named after the folder
    needed_by: tuple[str, ...] = ()  # installed addons that require a dropped folder
    optional_for: tuple[str, ...] = ()  # those that name a removed folder as optional


class SourcePlan(_Model):
    source: Source
    archive_sha256: str
    archive_bytes: int
    files: int
    unpacked_bytes: int
    folders: tuple[FolderChange, ...]
    dropped: tuple[DroppedEntry, ...]


class InstallPlan(_Model):
    flavor_path: str
    sources: tuple[SourcePlan, ...]
    changes: tuple[FileChange, ...]
    # Each changed folder's files as listed, and the SHA-256 of each file
    # the plan leaves alone: what the change checks again under the locks.
    listed: dict[str, tuple[str, ...]]
    kept: dict[str, str]
    plan_sha256: str


class _FlavorLike(Protocol):
    @property
    def path(self) -> Path: ...


class _Tx(Protocol):
    @property
    def plan(self) -> tuple[guard.PlanItem, ...]: ...

    def write(self, rel_path: str, data: bytes) -> None: ...

    def delete(self, rel_path: str) -> None: ...


def _respell(rel: str, dirs: Mapping[str, str], files: Mapping[str, str]) -> str:
    """`rel` (folder-relative) in the spelling the disk has for it, or for
    the deepest folder of it the disk has."""
    hit = files.get(_fold(rel))
    if hit is not None:
        return hit
    parts = rel.split("/")
    for i in range(len(parts) - 1, 0, -1):
        known = dirs.get(_fold("/".join(parts[:i])))
        if known is not None:
            return "/".join([known, *parts[i:]])
    return rel


def _dirs_of(files: Iterable[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for rel in files:
        parts = rel.split("/")
        for i in range(1, len(parts)):
            spelled = "/".join(parts[:i])
            out.setdefault(_fold(spelled), spelled)
    return out


def _plan_sha(sources: Sequence[SourcePlan], changes: Sequence[FileChange]) -> str:
    body = json.dumps(
        {
            "archives": [s.archive_sha256 for s in sources],
            "changes": [[c.path, c.before_sha256, c.after_sha256] for c in changes],
        },
        sort_keys=True,
    )
    return hashlib.sha256(body.encode()).hexdigest()


class _Ingredient(_Model):
    source: Source
    unpacked: Unpacked


def _label(sources: Sequence[SourcePlan]) -> str:
    words: list[str] = []
    for s in sources:
        for f in s.folders:
            if f.change in ("add", "update"):
                words.append(f.folder + (f" {f.new_version}" if f.new_version else ""))
    shown = ", ".join(words[:5]) + (f" and {len(words) - 5} more" if len(words) > 5 else "")
    return f"addons install {shown}" if shown else "addons install"


def _walk(
    flavor: _FlavorLike,
    tx: _Tx,
    archives: Sequence[tuple[Source, bytes, Unpacked]],
    state: FlavorState,
    records: Mapping[str, InstallRecord],
    pins: Mapping[str, Pin],
) -> tuple[list[SourcePlan], list[FileChange], dict[str, tuple[str, ...]], dict[str, str]]:
    """Plan (or make, in a real transaction) the change: every write and
    delete goes to `tx`."""
    base = flavor.path
    on_disk = _addon_folders(base)
    sources: list[SourcePlan] = []
    changes: list[FileChange] = []
    listed: dict[str, tuple[str, ...]] = {}
    kept: dict[str, str] = {}
    claimed: dict[str, str] = {}
    for source, data, unpacked in archives:
        folder_changes: list[FolderChange] = []
        names = {_fold(f.name) for f in unpacked.folders}
        for af in unpacked.folders:
            key = _fold(af.name)
            if key in claimed:
                raise AddonManagerError(
                    f"two archives hold the folder {af.name} ({claimed[key]} and "
                    f"{source.repo or source.file}); install them one at a time"
                )
            claimed[key] = source.repo or source.file or af.name
            spelled = on_disk.get(key, af.name)
            folder_dir = base / ADDONS_DIR / spelled
            present = _list_folder(folder_dir) if key in on_disk else []
            listed[f"{ADDONS_DIR}/{spelled}"] = tuple(present)
            pres_files = {_fold(p): p for p in present}
            pres_dirs = _dirs_of(present)
            local = (
                set(changed_locally(folder_dir, records.get(key), present)) if present else set()
            )
            was = installed_version(folder_dir) if key in on_disk else None
            counts = {"add": 0, "replace": 0, "delete": 0, "same": 0}
            wanted: set[str] = set()
            for rel, body in addonarchive.folder_files(data, af):
                disk_rel = _respell(rel, pres_dirs, pres_files)
                if _fold(disk_rel) in wanted:
                    raise AddonManagerError(f"{af.name}/{rel} lands on a file already planned")
                wanted.add(_fold(disk_rel))
                path = f"{ADDONS_DIR}/{spelled}/{disk_rel}"
                after = hashlib.sha256(body).hexdigest()
                if disk_rel in present:
                    before = _sha_of(folder_dir / disk_rel)
                    if before == after:
                        kept[path] = before
                        counts["same"] += 1
                        continue
                    kind: Literal["add", "replace"] = "replace"
                else:
                    before, kind = None, "add"
                _write(tx, path, body)
                counts[kind] += 1
                changes.append(
                    FileChange(
                        path=path,
                        change=kind,
                        size=len(body),
                        before_sha256=before,
                        after_sha256=after,
                        changed_locally=disk_rel in local,
                    )
                )
            for rel in present:
                if _fold(rel) in wanted:
                    continue
                path = f"{ADDONS_DIR}/{spelled}/{rel}"
                gone = _sha_of(folder_dir / rel)
                _delete(tx, path)
                counts["delete"] += 1
                changes.append(
                    FileChange(
                        path=path,
                        change="delete",
                        size=None,
                        before_sha256=gone,
                        after_sha256=None,
                        changed_locally=rel in local,
                    )
                )
            moved = counts["add"] + counts["replace"] + counts["delete"]
            folder_changes.append(
                FolderChange(
                    folder=spelled,
                    change="add" if key not in on_disk else ("update" if moved else "unchanged"),
                    installed_version=was,
                    new_version=af.version,
                    added=counts["add"],
                    replaced=counts["replace"],
                    deleted=counts["delete"],
                    unchanged=counts["same"],
                    changed_locally=tuple(sorted(local)),
                    pinned=key in pins,
                    tracked=key in records or key not in on_disk,
                    tocs=af.tocs,
                )
            )
        # Folders an earlier install from this repository put in, which the
        # new archive no longer holds: removed, unless an addon requires one.
        dropped_keys: list[str] = []
        if source.repo is not None:
            dropped_keys = [
                key
                for key, rec in sorted(records.items())
                if rec.repo is not None
                and _fold(rec.repo) == _fold(source.repo)
                and key not in names
                and key in on_disk
                and key not in claimed
            ]
        needs: dict[str, list[str]] = {}
        maybe: dict[str, list[str]] = {}
        if dropped_keys:
            needs, maybe = _dependents(base, on_disk, set(dropped_keys), archives)
        for key in dropped_keys:
            rec = records[key]
            spelled = on_disk[key]
            if needs.get(key):
                folder_changes.append(
                    FolderChange(
                        folder=spelled,
                        change="kept",
                        installed_version=installed_version(base / ADDONS_DIR / spelled),
                        new_version=None,
                        added=0,
                        replaced=0,
                        deleted=0,
                        unchanged=0,
                        pinned=key in pins,
                        needed_by=tuple(needs[key]),
                    )
                )
                continue
            folder_dir = base / ADDONS_DIR / spelled
            present = _list_folder(folder_dir)
            listed[f"{ADDONS_DIR}/{spelled}"] = tuple(present)
            local = set(changed_locally(folder_dir, rec, present))
            was_there = installed_version(folder_dir)
            for rel in present:
                path = f"{ADDONS_DIR}/{spelled}/{rel}"
                gone = _sha_of(folder_dir / rel)
                _delete(tx, path)
                changes.append(
                    FileChange(
                        path=path,
                        change="delete",
                        size=None,
                        before_sha256=gone,
                        after_sha256=None,
                        changed_locally=rel in local,
                    )
                )
            folder_changes.append(
                FolderChange(
                    folder=spelled,
                    change="remove",
                    installed_version=was_there,
                    new_version=None,
                    added=0,
                    replaced=0,
                    deleted=len(present),
                    unchanged=0,
                    changed_locally=tuple(sorted(local)),
                    pinned=key in pins,
                    optional_for=tuple(maybe.get(key, ())),
                )
            )
        sources.append(
            SourcePlan(
                source=source,
                archive_sha256=unpacked.sha256,
                archive_bytes=unpacked.archive_bytes,
                files=unpacked.files,
                unpacked_bytes=unpacked.unpacked_bytes,
                folders=tuple(folder_changes),
                dropped=unpacked.dropped,
            )
        )
    del state
    return sources, changes, listed, kept


def _dependents(
    base: Path,
    on_disk: Mapping[str, str],
    dropped: set[str],
    archives: Sequence[tuple[Source, bytes, Unpacked]],
) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """For each folder in `dropped` (folded): the addons that will remain,
    installed or in a release being installed, whose TOCs require it, and
    those that name it as optional. Read as text; nothing is run."""
    needs: dict[str, list[str]] = {}
    maybe: dict[str, list[str]] = {}

    def note(who: str, required: Sequence[str], optional: Sequence[str]) -> None:
        for name in required:
            if _fold(name) in dropped and who not in needs.setdefault(_fold(name), []):
                needs[_fold(name)].append(who)
        for name in optional:
            if _fold(name) in dropped and who not in maybe.setdefault(_fold(name), []):
                maybe[_fold(name)].append(who)

    in_archives: set[str] = set()
    for _, _, unpacked in archives:
        for af in unpacked.folders:
            in_archives.add(_fold(af.name))
            note(af.name, af.requires, af.optional)
    for key, spelled in sorted(on_disk.items()):
        if key in dropped or key in in_archives:
            continue
        folder = base / ADDONS_DIR / spelled
        try:
            if not stat.S_ISDIR(longpath.lstat(folder).st_mode):
                continue
        except OSError:
            continue
        required, optional = _installed_dependencies(folder)
        note(spelled, required, optional)
    return needs, maybe


def _write(tx: _Tx, path: str, body: bytes) -> None:
    try:
        tx.write(path, body)
    except guard.PathNotAllowedError as exc:
        raise addonarchive.ArchiveRefusedError(
            f"the archive holds {path.removeprefix(ADDONS_DIR + '/')}, which wowlab never "
            f"writes ({exc}); nothing was changed"
        ) from None


def _delete(tx: _Tx, path: str) -> None:
    try:
        tx.delete(path)
    except guard.PathNotAllowedError as exc:
        raise AddonManagerError(f"{path} cannot be deleted through the gate ({exc})") from None


def plan(
    flavor: _FlavorLike,
    archives: Sequence[tuple[Source, bytes]],
    *,
    store: Path | None = None,
    state_file: Path | None = None,
) -> InstallPlan:
    """What installing `archives` (each a source and its kept bytes) would
    change, from a dry run of the gate. Raises `ArchiveRefusedError` for an
    archive refused whole, `guard.GuardError` when the gate refuses (the
    client running, a path it does not write), `AddonManagerError`
    otherwise."""
    read = [(src, data, addonarchive.unpack(data)) for src, data in archives]
    mine = _flavor_state(read_state(state_file), flavor)
    records = effective_records(mine, guard.history(store=store) if _has_store(store) else ())
    with guard.transaction(flavor, label="addons install (plan)", store=store, dry_run=True) as tx:
        sources, changes, listed, kept = _walk(flavor, tx, read, mine, records, mine.pins)
    return InstallPlan(
        flavor_path=str(flavor.path),
        sources=tuple(sources),
        changes=tuple(changes),
        listed=listed,
        kept=kept,
        plan_sha256=_plan_sha(sources, changes),
    )


def _has_store(store: Path | None) -> bool:
    try:
        guard.history(store=store)
    except guard.GuardError:
        return False
    return True


def apply(
    plan_made: InstallPlan,
    flavor: _FlavorLike,
    archives: Sequence[tuple[Source, bytes]],
    *,
    store: Path | None = None,
    state_file: Path | None = None,
) -> str:
    """Make exactly `plan_made`, in one gate transaction; its journal record
    id (`wowlab undo` reverses it). The install is recorded in wowlab's own
    data folder after the gate commits."""
    read = [(src, data, addonarchive.unpack(data)) for src, data in archives]
    if [u.sha256 for _, _, u in read] != [s.archive_sha256 for s in plan_made.sources]:
        raise AddonPlanChangedError("the archives are not the plan's; nothing was changed")
    mine = _flavor_state(read_state(state_file), flavor)
    changed = AddonPlanChangedError(
        "the addon folders changed after the plan was made, so nothing was changed; run the "
        "command again to see the new plan"
    )
    label = _label(plan_made.sources)
    with guard.transaction(flavor, label=label, store=store) as tx:
        for folder, files in plan_made.listed.items():
            if tuple(_list_folder(flavor.path / folder)) != files:
                raise changed
        for path, sha in plan_made.kept.items():
            try:
                if _sha_of(flavor.path / path) != sha:
                    raise changed
            except AddonManagerError:
                raise changed from None
        records = effective_records(mine, guard.history(store=store))
        sources, changes, _, _ = _walk(flavor, tx, read, mine, records, mine.pins)
        made = tuple((i.path, i.before, i.after) for i in tx.plan)
        want = tuple((c.path, c.before_sha256, c.after_sha256) for c in plan_made.changes)
        if made != want or _plan_sha(sources, changes) != plan_made.plan_sha256:
            raise changed
    record_id = _committed_record(flavor, label, plan_made, store)
    _record(flavor, plan_made, read, record_id, state_file)
    return record_id


def _committed_record(
    flavor: _FlavorLike, label: str, made: InstallPlan, store: Path | None
) -> str:
    """The journal record the transaction just committed: the newest one,
    checked to be this change (its label, flavor, state and paths). Anything
    else fails closed: the change is in the journal, but wowlab keeps no
    install record for it, so it is never taken for another change's."""
    newest = guard.history(store=store)[-1]
    if (
        newest.label != label
        or newest.flavor_path != str(flavor.path)
        or newest.state != "committed"
        or {c.path for c in newest.paths} != {c.path for c in made.changes}
    ):
        raise AddonManagerError(
            "the change was written, but the newest journal record is not it (another change "
            "was journaled at the same moment), so wowlab kept no record of this install; "
            "`wowlab undo --help` shows how to see what undo would reverse"
        )
    return newest.id


def _record(
    flavor: FlavorRef,
    made: InstallPlan,
    read: Sequence[tuple[Source, bytes, Unpacked]],
    record_id: str,
    state_file: Path | None,
) -> None:
    state = read_state(state_file)
    mine = _flavor_state(state, flavor)
    installs = {k: list(v) for k, v in mine.installs.items()}
    now = _now()

    def add(key: str, rec: InstallRecord) -> None:
        installs[key] = [rec, *installs.get(key, [])][:MAX_RECORDS]

    for (source, _, unpacked), splan in zip(read, made.sources, strict=True):
        by_name = {_fold(f.name): f for f in unpacked.folders}
        for fc in splan.folders:
            key = _fold(fc.folder)
            if fc.change == "remove":
                add(
                    key,
                    InstallRecord(
                        folder=fc.folder,
                        repo=source.repo,
                        tag=source.tag,
                        asset=source.asset,
                        archive_sha256=unpacked.sha256,
                        version=None,
                        transaction=record_id,
                        installed_at=now,
                        files={},
                        removed=True,
                    ),
                )
                continue
            if fc.change == "kept":
                continue
            af: ArchiveFolder = by_name[key]
            prefix = f"{ADDONS_DIR}/{fc.folder}/"
            files: dict[str, str] = {}
            for path, sha in made.kept.items():
                if path.startswith(prefix):
                    files[path.removeprefix(prefix)] = sha
            for c in made.changes:
                if c.path.startswith(prefix) and c.after_sha256 is not None:
                    files[c.path.removeprefix(prefix)] = c.after_sha256
            add(
                key,
                InstallRecord(
                    folder=fc.folder,
                    repo=source.repo,
                    tag=source.tag,
                    asset=source.asset,
                    archive_sha256=unpacked.sha256,
                    version=af.version,
                    transaction=record_id,
                    installed_at=now,
                    files=dict(sorted(files.items())),
                ),
            )
    mine = mine.model_copy(update={"installs": installs})
    _write_state(_with_flavor(state, flavor, mine), state_file)


def folder_state(
    flavor: FlavorRef, folder: str, *, store: Path | None = None, state_file: Path | None = None
) -> tuple[InstallRecord | None, Pin | None, tuple[str, ...]]:
    """What wowlab knows of one installed folder: its install record (in
    effect), its pin, and the files changed locally since that install."""
    flavor_path = _flavor_path(flavor)
    mine = _flavor_state(read_state(state_file), flavor)
    records = effective_records(mine, guard.history(store=store) if _has_store(store) else ())
    key = _fold(folder)
    record = records.get(key)
    on_disk = _addon_folders(flavor_path)
    spelled = on_disk.get(key)
    local = (
        changed_locally(flavor_path / ADDONS_DIR / spelled, record)
        if record is not None and spelled is not None
        else ()
    )
    return record, mine.pins.get(key), local
