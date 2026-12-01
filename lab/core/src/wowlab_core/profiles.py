"""Profiles: named sets of the client's local UI files (docs/LAB_PLAN.md §13.3, M11-08).

A profile is a labelled snapshot restricted to its subtrees, taken by
`snapshot` and put back by `guard`. This module reads the install and the
store; it writes nothing itself. `save` asks `snapshot` to store the
snapshot, `delete` asks it to relabel one, and `apply` hands every change to
`guard.transaction` (L1, L2, ADR-0021).

Which files a preset holds is data, in `profile_presets.toml` next to this
module; which accounts and characters exist is found by `layout` when the
profile is saved (L6). Action-bar contents and talents are not in these
files, so no profile holds them.

Identity: a profile is a snapshot taken with `purpose="profile"` whose label
is `profile:<name>`, optionally followed by ` presets=<p>,<p>`. Names are
unique in the store. `delete` relabels the snapshot `deleted-profile:<name>`:
snapshots are immutable and the relabel is the one change `snapshot` allows,
so the snapshot stays in the store (`wowlab snap list` shows it).

`apply` (owner decisions 2026-09-28, §13.3): it returns each of the
profile's subtrees to the saved bytes. A file the profile holds is written
back when it differs, and a regular file found under one of its subtrees
that it does not hold (added since the save) is deleted. A preset profile's
subtrees are the files and folders it joined to every account and character
folder found at save time, so a character folder created later is not
touched; an explicit `--subtree` is a whole folder, and files added anywhere
under it are deleted, including every file in a character folder created
under it since. Left alone, and reported: file-map Edit `no` files (as a
whole `snap restore` leaves them), the lab-addon (`[exclude]` in the data
file: never saved, restored or deleted by a profile), anything that is not a
regular file, anything the gate will not write or delete (an executable),
and an entry behind a symlinked or junctioned folder, which is never read. Every change is in the plan and `wowlab undo` reverses the
whole apply from the gate's pre-write snapshot. Folders emptied by a
deletion stay (the gate deletes files only).
"""

from __future__ import annotations

import contextlib
import fnmatch
import hashlib
import os
import re
import stat
import tomllib
from collections.abc import Iterable, Mapping, Sequence
from functools import cache
from importlib import resources
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from wowlab_core import guard, layout, longpath
from wowlab_core.errors import WowlabError
from wowlab_core.snapshot import Entry, InvalidManifest, Manifest, SnapshotStore

__all__ = [
    "BEHIND_LINK_REASON",
    "DELETED_PREFIX",
    "LABEL_PREFIX",
    "LAB_ADDON_REASON",
    "LINKED_ROOT_NOTE",
    "LOGIN_NOTE",
    "LOGIN_NOTE_BOTH",
    "LOGIN_NOTE_CONFIG",
    "LOGIN_NOTE_PLAIN",
    "MACROS_NOTE",
    "MAX_DELETES",
    "PRESETS_FILE",
    "PRESET_SCOPE_NOTE",
    "RESERVED_LABEL_PREFIXES",
    "SERVER_DELETE_NOTE",
    "SERVER_NOTE",
    "SERVER_SIDE_NOTE",
    "SUBTREE_SCOPE_NOTE",
    "ApplyPlan",
    "CacheFile",
    "DiskState",
    "Exclude",
    "LeftPath",
    "Preset",
    "PresetData",
    "Profile",
    "ProfileChangedError",
    "ProfileError",
    "ProfileExistsError",
    "ProfileListing",
    "ProfileNotFoundError",
    "Selection",
    "SkippedPath",
    "always_excluded",
    "apply",
    "check_name",
    "delete",
    "disk_state",
    "find",
    "is_always_excluded",
    "label_for",
    "linked_root_notes",
    "linked_roots",
    "listing",
    "login_files",
    "login_note",
    "parse_label",
    "parse_presets",
    "plan_apply",
    "presets",
    "save",
    "select",
]

PRESETS_FILE = "profile_presets.toml"
LABEL_PREFIX = "profile:"
DELETED_PREFIX = "deleted-profile:"
RESERVED_LABEL_PREFIXES = (LABEL_PREFIX, DELETED_PREFIX)
"""Labels only `profiles` writes; `wowlab snap create -m` refuses them."""
_PRESETS_TAG = " presets="
_NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_CACHE_GLOB = "*-cache*"
_MACROS_FILE = "macros-cache.txt"
_TOO_BROAD = frozenset({"wtf", "wtf/account", "interface", "fonts"})

MAX_DELETES = 2000
"""The most files one apply may delete; above it the apply is refused with
the count. Guard's write-ahead journal rewrites its whole record on every
delete, so the cost grows with the square of the count (M16-23: about 16 s
CPU at 2,000, 243 s at 8,000); an incremental journal is the follow-up."""

SERVER_NOTE = (
    "the server may replace this at your next login (synchronize* CVars; see `wowlab doctor`)"
)
SERVER_DELETE_NOTE = (
    "the server may write this file again at your next login (synchronize* CVars; "
    "see `wowlab doctor`)"
)
# The login note leads with the files the plan lists (M16-103). Whether the
# client reads Config.wtf again at login, or only when it starts, is
# unconfirmed (docs/LAB_FILE_MAP.md, its timing rules), so the notes tie it
# to the next start. The file map lists no server replacement for Config.wtf
# (its row and the Timing rules; it holds machine-scope settings), so its
# note names no server.
LOGIN_NOTE = (
    "The result is proven only by starting the client and logging in: it reads the *-cache "
    "files at login, and the server may replace them then."
)
LOGIN_NOTE_PLAIN = "The result is proven only by starting the client and logging in."
"""The note when the plan lists neither Config.wtf nor a *-cache file under
WTF/ (a SavedVariables-only or AddOns.txt-only apply)."""
LOGIN_NOTE_CONFIG = (
    "The result is proven only by starting the client and logging in: it reads Config.wtf "
    "again the next time you start it."
)
LOGIN_NOTE_BOTH = (
    "The result is proven only by starting the client and logging in: it reads Config.wtf "
    "again the next time you start it and the other files at login, and the server may "
    "replace *-cache files at login."
)
SERVER_SIDE_NOTE = (
    "Action-bar contents and talents are not in these files (the server keeps them; not yet "
    "verified on this client), so no profile saves or restores them."
)
MACROS_NOTE = (
    "Action buttons are kept on the server and may point at a macro by its place in the list, "
    "so restoring macros can change what a button runs or leave it empty (not verified on this "
    "client); check your action bars after logging in."
)
PRESET_SCOPE_NOTE = (
    "A profile covers every account and every character folder that existed when it was "
    "saved, not only the character you play: files created in those places since the save "
    "are deleted. Character folders created since are not touched."
)
SUBTREE_SCOPE_NOTE = (
    "An explicit subtree: files added anywhere under it since the save are deleted, "
    "including every file in a character folder created under it since."
)
INTO_SCOPE_NOTE = (
    "Applied to another flavor folder: under the profile's folders, files that are in the "
    "target folder but not in the profile are deleted. Per-character settings go only to the "
    "character folder of the same realm and character name; a character the target has under "
    "another realm or name gets nothing from them."
)
BEHIND_LINK_REASON = (
    "it sits behind a link (a folder on its path is a symlink or junction); wowlab never "
    "reads or writes through one"
)
LAB_ADDON_REASON = (
    "the lab-addon; a profile never saves, restores or deletes it (only `wowlab addon "
    "install|remove lab` changes it)"
)
LINKED_ROOT_NOTE = "{path} is a link; this profile holds the link, not what is behind it"
"""`str.format` with `path`, a subtree as the manifest records it (install-relative)."""


class ProfileError(WowlabError):
    """Base class for every error this module raises (the CLI's exit 1)."""


class ProfileNotFoundError(ProfileError):
    """No profile, or more than one snapshot, carries the name."""


class ProfileExistsError(ProfileError):
    """`save` under a name a profile already has."""


class ProfileChangedError(ProfileError):
    """The files changed between the plan and the apply; the gate rolled back."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ─── presets ─────────────────────────────────────────────────────────────────


class Exclude(_Frozen):
    """Paths never captured: relative to the flavor folder, to each account
    folder, and to each character folder."""

    flavor: tuple[str, ...] = ()
    account: tuple[str, ...] = ()
    character: tuple[str, ...] = ()


class Preset(_Frozen):
    """One preset as `profile_presets.toml` states it."""

    name: str
    summary: str
    flavor: tuple[str, ...] = ()
    """Paths relative to the flavor folder."""
    account: tuple[str, ...] = ()
    """Names inside each `WTF/Account/<ACCOUNT>/`."""
    character: tuple[str, ...] = ()
    """Names inside each character folder, of either shape."""
    exclude: Exclude = Field(default_factory=Exclude)


class PresetData(_Frozen):
    presets: dict[str, Preset]
    exclude: Exclude
    """Left out of every profile, presets and `--subtree` alike."""


def _check_relative(value: str, where: str) -> None:
    if (
        not value
        or value.startswith("/")
        or "\\" in value
        or any(p in ("", ".", "..") for p in value.split("/"))
    ):
        raise ValueError(f"{where}: {value!r} is not a plain relative path")


def _exclude_paths(exclude: Exclude) -> tuple[str, ...]:
    return (*exclude.flavor, *exclude.account, *exclude.character)


def parse_presets(text: str) -> PresetData:
    """Presets and the global exclusions from TOML text; every path is held
    to a plain relative path."""
    data = tomllib.loads(text)
    table = data.get("presets")
    if not isinstance(table, dict) or not table:
        raise ValueError("no [presets.<name>] tables")
    found: dict[str, Preset] = {}
    for name, body in table.items():
        if not isinstance(body, dict):
            raise ValueError(f"preset {name!r} is not a table")
        try:
            preset = Preset(name=name, **body)
        except ValidationError as exc:
            raise ValueError(f"preset {name!r}: {exc}") from exc
        for value in (
            *preset.flavor,
            *preset.account,
            *preset.character,
            *_exclude_paths(preset.exclude),
        ):
            _check_relative(value, f"preset {name!r}")
        found[name] = preset
    try:
        exclude = Exclude(**data.get("exclude", {}))
    except (TypeError, ValidationError) as exc:
        raise ValueError(f"[exclude]: {exc}") from exc
    for value in _exclude_paths(exclude):
        _check_relative(value, "[exclude]")
    return PresetData(presets=found, exclude=exclude)


@cache
def _data() -> PresetData:
    text = resources.files("wowlab_core").joinpath(PRESETS_FILE).read_text(encoding="utf-8")
    return parse_presets(text)


def presets() -> Mapping[str, Preset]:
    """The packaged presets (`profile_presets.toml`), parsed once per process."""
    return _data().presets


def always_excluded() -> Exclude:
    """What every profile leaves out: the lab-addon's code and its SavedVariables."""
    return _data().exclude


def _is_under(rel: str, ancestor: str) -> bool:
    return rel == ancestor or rel.startswith(ancestor + "/")


def is_always_excluded(rel: str) -> bool:
    """True when a flavor-relative path is one no profile ever touches: under
    an `[exclude].flavor` path, or under `WTF/Account/…` and ending in an
    `[exclude].account` or `.character` path (compared with case folded)."""
    folded = rel.casefold()
    exclude = always_excluded()
    if any(_is_under(folded, p.casefold()) for p in exclude.flavor):
        return True
    parts = folded.split("/")
    if len(parts) < 4 or parts[0] != "wtf" or parts[1] != "account":
        return False
    return any(folded.endswith("/" + p.casefold()) for p in (*exclude.account, *exclude.character))


# ─── selection ───────────────────────────────────────────────────────────────


class Selection(_Frozen):
    """What a profile captures, relative to the flavor folder."""

    subtrees: tuple[str, ...]
    excluded: tuple[str, ...]


class _Speller:
    """Spell a flavor-relative path as the disk does, one listing per folder.

    Each part is matched exactly, else by case-folded name when exactly one
    entry matches; a part below a folder that does not exist keeps the
    spelling given. Lists folders only; opens no file."""

    def __init__(self, flavor_path: Path) -> None:
        self._base = flavor_path
        self._listings: dict[Path, tuple[str, ...] | None] = {}

    def _names(self, folder: Path) -> tuple[str, ...] | None:
        if folder not in self._listings:
            try:
                self._listings[folder] = tuple(p.name for p in longpath.iterdir(folder))
            except OSError:
                self._listings[folder] = None
        return self._listings[folder]

    def __call__(self, rel: str) -> str:
        parts = rel.split("/")
        out: list[str] = []
        folder: Path | None = self._base
        for part in parts:
            names = None if folder is None else self._names(folder)
            chosen = part
            if names is not None and part not in names:
                folded = [n for n in names if n.casefold() == part.casefold()]
                if len(folded) == 1:
                    chosen = folded[0]
            out.append(chosen)
            folder = None if folder is None or names is None else folder / chosen
        return "/".join(out)


def _excluded_paths(
    spell: _Speller, accounts: Sequence[layout.Account], exclude: Exclude
) -> set[str]:
    found = {spell(p) for p in exclude.flavor}
    for acct in accounts:
        found.update(spell(f"{acct.path}/{n}") for n in exclude.account)
        for realm in acct.realms:
            for char in realm.characters:
                found.update(spell(f"{char.path}/{n}") for n in exclude.character)
    return found


def select(
    lay: layout.Layout, *, preset_names: Sequence[str] = (), subtrees: Sequence[str] = ()
) -> Selection:
    """Resolve presets (by name) and explicit subtrees against the install.

    A preset's account and character names are joined to every account and
    character folder `layout` finds now, present or not, so a file created
    there later is one added since the save. An explicit subtree is relative
    to the flavor folder, must lie under one of the snapshot subtrees
    (`WTF/`, `Interface/`, `Fonts/`) and be narrower than `WTF/Account/`
    (whole areas are `snap restore`'s job). The lab-addon is excluded from
    every selection. Reads directory listings only.
    """
    known = presets()
    unknown = [p for p in preset_names if p not in known]
    if unknown:
        raise ProfileError(f"no preset {unknown[0]!r} (presets: {', '.join(sorted(known))})")
    spell = _Speller(lay.flavor_path)
    wanted: set[str] = set()
    accounts = lay.accounts()
    excluded = _excluded_paths(spell, accounts, always_excluded())
    for name in dict.fromkeys(preset_names):
        preset = known[name]
        wanted.update(spell(p) for p in preset.flavor)
        excluded.update(_excluded_paths(spell, accounts, preset.exclude))
        for acct in accounts:
            wanted.update(spell(f"{acct.path}/{n}") for n in preset.account)
            for realm in acct.realms:
                for char in realm.characters:
                    wanted.update(spell(f"{char.path}/{n}") for n in preset.character)
    roots = {r.casefold() for r in lay.snapshot_subtrees()}
    for raw in subtrees:
        text = raw.replace("\\", "/").strip("/")
        try:
            _check_relative(text, "--subtree")
        except ValueError as exc:
            raise ProfileError(str(exc)) from exc
        if text.split("/", 1)[0].casefold() not in roots:
            raise ProfileError(
                f"--subtree {raw!r} is outside {', '.join(sorted(lay.snapshot_subtrees()))}"
            )
        if text.casefold() in _TOO_BROAD:
            raise ProfileError(
                f"--subtree {raw!r} is broader than one account folder; a profile is for "
                "named sets of files. For a whole area use `wowlab snap create` and "
                "`wowlab snap restore`"
            )
        if is_always_excluded(text):
            raise ProfileError(f"--subtree {raw!r} is {LAB_ADDON_REASON}")
        wanted.add(spell(text))
    if not wanted:
        raise ProfileError("a profile needs at least one preset or subtree")
    return Selection(subtrees=tuple(sorted(wanted)), excluded=tuple(sorted(excluded)))


# ─── identity ────────────────────────────────────────────────────────────────


def check_name(name: str) -> str:
    """A profile name: a letter or digit, then letters, digits, `.`, `_`, `-`; 64 at most."""
    if not _NAME_RE.match(name):
        raise ProfileError(
            f"{name!r} is not a profile name (a letter or digit, then letters, digits, "
            "'.', '_' or '-'; 64 characters at most)"
        )
    return name


def label_for(name: str, preset_names: Sequence[str] = ()) -> str:
    label = LABEL_PREFIX + check_name(name)
    if preset_names:
        label += _PRESETS_TAG + ",".join(dict.fromkeys(preset_names))
    return label


def parse_label(label: str) -> tuple[str, tuple[str, ...]] | None:
    """`(name, presets)` for a profile label, else None."""
    if not label.startswith(LABEL_PREFIX):
        return None
    rest = label.removeprefix(LABEL_PREFIX)
    name, sep, tail = rest.partition(" ")
    if not _NAME_RE.match(name):
        return None
    named: tuple[str, ...] = ()
    if sep:
        tag = _PRESETS_TAG.lstrip()
        if not tail.startswith(tag):
            return None
        named = tuple(p for p in tail.removeprefix(tag).split(",") if p)
    return name, named


class Profile(_Frozen):
    name: str
    presets: tuple[str, ...]
    """Empty for a profile saved with `--subtree`."""
    manifest: Manifest


class ProfileListing(_Frozen):
    """Every profile in the store, oldest first, and every manifest that did not load."""

    profiles: tuple[Profile, ...]
    invalid: tuple[InvalidManifest, ...]


def listing(store: SnapshotStore) -> ProfileListing:
    """Reads only; a store that does not exist has no profiles. A snapshot is
    a profile only when `save` made it: its manifest carries
    `purpose="profile"` and a profile label."""
    found = store.list_lenient()
    profiles: list[Profile] = []
    for m in found.manifests:
        parsed = parse_label(m.label)
        if parsed is not None and m.purpose == "profile":
            profiles.append(Profile(name=parsed[0], presets=parsed[1], manifest=m))
    return ProfileListing(profiles=tuple(profiles), invalid=found.invalid)


def _named(store: SnapshotStore, name: str) -> list[Profile]:
    matches = [p for p in listing(store).profiles if p.name == name]
    if not matches:
        raise ProfileNotFoundError(f"no profile named {name!r}")
    return matches


def find(store: SnapshotStore, name: str) -> Profile:
    """The one profile named `name`; none, or more than one, is `ProfileNotFoundError`."""
    matches = _named(store, name)
    if len(matches) > 1:
        ids = ", ".join(p.manifest.id for p in matches)
        raise ProfileNotFoundError(
            f"{len(matches)} snapshots are labelled as profile {name!r} ({ids}); "
            "`wowlab profile delete` relabels them all; then save the profile again"
        )
    return matches[0]


class _FlavorLike(Protocol):
    @property
    def folder(self) -> str: ...
    @property
    def path(self) -> Path: ...
    @property
    def version(self) -> str | None: ...


def save(
    store: SnapshotStore,
    install_root: Path,
    flavor: _FlavorLike,
    name: str,
    selection: Selection,
    *,
    preset_names: Sequence[str] = (),
    client_running: bool | None = None,
) -> Profile:
    """Snapshot the selection with `purpose="profile"` under the label
    `profile:<name>`.

    Refused when a profile of that name exists. Holds the store lock for
    the check and the create, as `wowlab snap create` does; reads the
    install only."""
    label = label_for(name, preset_names)
    root = Path(install_root)
    store.refuse_holding(root)
    with guard.store_lock(store.path, create=True):
        existing = [p for p in listing(store).profiles if p.name == name]
        if existing:
            raise ProfileExistsError(
                f"a profile named {name!r} exists (snapshot {existing[0].manifest.id}); "
                "delete it first or choose another name"
            )
        manifest = store.create(
            root,
            [f"{flavor.folder}/{s}" for s in selection.subtrees],
            exclude=[f"{flavor.folder}/{x}" for x in selection.excluded],
            label=label,
            flavor_folder=flavor.folder,
            flavor_version=flavor.version,
            client_running=client_running,
            purpose="profile",
            kind="profile",
        )
    return Profile(name=name, presets=tuple(dict.fromkeys(preset_names)), manifest=manifest)


def linked_roots(manifest: Manifest) -> tuple[str, ...]:
    """The subtrees `manifest` holds as a link: a subtree root that was a
    symlink (on Windows also a junction or other directory link) when the
    snapshot was taken, recorded as one `symlink` entry at the subtree's own
    path and never followed, so nothing behind it is in the profile.

    Read from the manifest, not the disk: the note is about what the profile
    holds, and the snapshot's own capture decided that (`_is_link`'s test,
    S_ISLNK or a junction, plus any other name-surrogate reparse point the
    snapshot records as a link). A root reached through a linked folder
    (`WTF` itself a link) never gets here: the snapshot refuses the save."""
    links = {e.path for e in manifest.entries if e.kind == "symlink"}
    return tuple(s for s in manifest.subtrees if s in links)


def linked_root_notes(manifest: Manifest) -> tuple[str, ...]:
    """One `LINKED_ROOT_NOTE` per `linked_roots(manifest)`."""
    return tuple(LINKED_ROOT_NOTE.format(path=p) for p in linked_roots(manifest))


def delete(store: SnapshotStore, name: str) -> tuple[Manifest, ...]:
    """Relabel the profile's snapshot `deleted-profile:<name>`; the snapshot stays.

    Every profile snapshot named `name` is relabelled: `save` never makes a
    second one, but a library caller could."""
    _named(store, name)  # a missing store or name is "not found", never a lock error
    with guard.store_lock(store.path):
        return tuple(
            store.set_label(
                p.manifest.id, DELETED_PREFIX + p.manifest.label.removeprefix(LABEL_PREFIX)
            )
            for p in _named(store, name)
        )


# ─── apply ───────────────────────────────────────────────────────────────────


class SkippedPath(_Frozen):
    """A file the apply leaves alone because its file-map Edit is `no`."""

    path: str  # relative to the flavor folder
    action: Literal["write", "delete"]  # what the apply would otherwise have done
    entry_id: str
    what: str


class LeftPath(_Frozen):
    """A path the apply leaves alone for another reason, and the reason: the
    lab-addon, not a regular file, or refused by the gate (an executable)."""

    path: str  # relative to the flavor folder
    reason: str


class CacheFile(_Frozen):
    """A `*-cache*` file the apply writes or deletes, with its §13.3 note."""

    path: str
    action: Literal["write", "delete"]
    note: str


class ApplyPlan(_Frozen):
    profile: str
    snapshot_id: str
    flavor_path: str
    plan: tuple[guard.PlanItem, ...]
    """What the gate will change, in order: writes, then deletes."""
    added: tuple[str, ...]
    """The deletes in `plan`: files under the profile's subtrees that it does not hold
    (added since the save; with a target named, files of the target folder)."""
    skipped: tuple[SkippedPath, ...]
    left: tuple[LeftPath, ...]
    cache_files: tuple[CacheFile, ...]
    notes: tuple[str, ...]
    """The scope of the profile, and the macros caveat when macros change."""
    source_flavor_path: str | None = None
    """With a target named (`into`): the flavor folder the profile was saved
    from, as its manifest names it. None for an apply to that same folder."""
    accounts: tuple[tuple[str, str], ...] = ()
    """With a target named: the account folders mapped, the profile's to the
    target's."""


def _plain(markdown: str) -> str:
    return markdown.replace("`", "").replace("**", "")


def login_files(paths: Iterable[str]) -> tuple[bool, bool]:
    """Whether `paths` (relative to the flavor folder) name `Config.wtf`, and
    whether they name a `*-cache` file, under `WTF/` and outside a
    SavedVariables folder. A file in a SavedVariables folder, or outside
    `WTF/` (an addon's own file), is neither, whatever its name (M16-97,
    M16-103)."""
    config = cache_file = False
    for path in paths:
        parts = [p.casefold() for p in path.replace("\\", "/").split("/")]
        if parts[0] != "wtf" or "savedvariables" in parts[:-1]:
            continue
        name = parts[-1]
        if name == "config.wtf":
            config = True
        elif "-cache" in name:
            cache_file = True
    return config, cache_file


def login_note(paths: Iterable[str]) -> str:
    """`profile apply`'s login note for a plan listing `paths`: `LOGIN_NOTE`
    for *-cache files only, `LOGIN_NOTE_CONFIG` for Config.wtf only,
    `LOGIN_NOTE_BOTH` for both and `LOGIN_NOTE_PLAIN` for neither. It names
    Config.wtf only when the plan lists it, and the server only when the plan
    lists a *-cache file (M16-103)."""
    config, cache_file = login_files(paths)
    if config and cache_file:
        return LOGIN_NOTE_BOTH
    if config:
        return LOGIN_NOTE_CONFIG
    if cache_file:
        return LOGIN_NOTE
    return LOGIN_NOTE_PLAIN


def _base_name(path: str) -> str:
    return path.rsplit("/", 1)[-1].casefold()


def _edit_no(lay: layout.Layout, rel: str) -> layout.Classified | None:
    found = lay.classify(rel, is_dir=False)
    if isinstance(found, layout.Classified) and found.entry.edit == "no":
        return found
    return None


_Disk = Literal["same", "differs", "behind_link"]

_DIR_FD_WALK = (
    os.open in os.supports_dir_fd
    and os.stat in os.supports_dir_fd
    and os.readlink in os.supports_dir_fd
    and os.stat in os.supports_follow_symlinks
    and hasattr(os, "O_DIRECTORY")
    and hasattr(os, "O_NOFOLLOW")
)
"""True where `_differs` walks by directory descriptor (POSIX); False on
Windows, where `os.open` takes no `dir_fd` and the `lstat` walk is used."""


def _is_link(path: Path, st: os.stat_result) -> bool:
    """A symlink, or on Windows a junction or other directory link."""
    if stat.S_ISLNK(st.st_mode):
        return True
    try:
        return stat.S_ISDIR(st.st_mode) and longpath.is_junction(path)
    except OSError:
        return True


_UNSAFE_IN_PART = frozenset("/\\:\x00")
"""Characters no path part may hold, on every platform: a separator (`/`, and
`\\` which Windows also reads as one), `:` (a drive or stream on Windows), NUL.
A crafted manifest must not turn a part into a UNC, drive or rooted path."""


def _entry_parts(flavor_folder: str, entry: Entry) -> list[str] | None:
    """The folders from the install root to `entry` (the flavor folder first)
    and its name last; None (the entry is then `differs`, and nothing is read)
    for an empty, `.` or `..` part or a part holding `/`, `\\`, `:` or NUL, on
    every platform, so no part can leave the folder it is opened from or
    become a UNC, drive or rooted path on Windows."""
    parts = [flavor_folder, *entry.path.removeprefix(flavor_folder + "/").split("/")]
    if any(p in ("", ".", "..") or not _UNSAFE_IN_PART.isdisjoint(p) for p in parts):
        return None
    return parts


def _hash_fd(fd: int, entry: Entry) -> _Disk:
    """`differs` unless `fd` is a regular file (by `fstat`, before any read)
    with the entry's size and content. Always closes `fd`, whatever happens."""
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return "differs"  # swapped for a folder or a FIFO since its lstat
        if st.st_size != entry.size:
            return "differs"  # the size decides it; nothing is read
        digest = hashlib.sha256()
        while chunk := os.read(fd, 1 << 20):
            digest.update(chunk)
    except OSError:
        return "differs"
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)
    return "same" if digest.hexdigest() == entry.sha256 else "differs"


def _differs(root: Path, flavor_folder: str, entry: Entry) -> _Disk:
    """Whether the disk still holds `entry`: `same`, `differs`, or
    `behind_link` when the flavor folder or a folder between it and the entry
    is a link (or a junction), in which case nothing is read there.

    Reads only, and never through a link. On POSIX (`_DIR_FD_WALK`) the walk
    goes by directory descriptor: the install root is opened, then each
    folder from the flavor folder down is checked (`lstat` relative to the
    one before: a link is `behind_link` and is not opened) and opened
    relative to the one before with `O_DIRECTORY | O_NOFOLLOW`, and the entry
    is `lstat`ed, read (`readlink`) or opened (`O_NOFOLLOW | O_NONBLOCK`)
    relative to its folder's descriptor. Every component is opened as the last one of its path, so
    `O_NOFOLLOW` covers all of them: a folder swapped for a link after it was
    looked at is either refused at its open or, if the swap comes after the
    open, the descriptor still names the folder that was checked. Where
    `os.open` takes no `dir_fd` (Windows) the `lstat` walk is kept: each
    folder is `lstat`ed and checked for a symlink or junction (`_is_link`),
    then the file is opened by its full path with `O_NOFOLLOW` where the
    platform has it; a folder swapped for a junction between that check and
    the open is not caught there. Either way a file must be a regular file by
    `fstat` before any byte is read, every descriptor is closed on every
    path, and a symlink entry is compared by its link text. An entry whose
    path has a part holding `\\`, `:` or NUL (valid in a manifest, but a
    drive, UNC or rooted path on Windows) is `differs` on every platform, and
    nothing is touched for it (`_entry_parts`)."""
    parts = _entry_parts(flavor_folder, entry)
    if parts is None:
        return "differs"
    if _DIR_FD_WALK:
        return _differs_at(root, parts, entry)
    return _differs_lstat(root, parts, entry)


def _differs_at(root: Path, parts: list[str], entry: Entry) -> _Disk:
    """`_differs` by directory descriptor (POSIX)."""
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        return "differs"
    try:
        for part in parts[:-1]:
            try:
                st = os.stat(part, dir_fd=fd, follow_symlinks=False)
            except OSError:
                return "differs"  # the entry's folder is gone
            if stat.S_ISLNK(st.st_mode):
                return "behind_link"  # checked: not even opened
            if not stat.S_ISDIR(st.st_mode):
                return "differs"
            try:
                child = os.open(
                    part,
                    os.O_RDONLY
                    | getattr(os, "O_DIRECTORY", 0)
                    | getattr(os, "O_NOFOLLOW", 0)
                    | getattr(os, "O_NONBLOCK", 0)
                    | getattr(os, "O_CLOEXEC", 0),
                    dir_fd=fd,
                )
            except OSError:
                # Swapped since the check: O_NOFOLLOW refuses a link (ELOOP on
                # Linux and macOS, EMLINK on FreeBSD); say which, following
                # nothing.
                try:
                    st = os.stat(part, dir_fd=fd, follow_symlinks=False)
                except OSError:
                    return "differs"
                return "behind_link" if stat.S_ISLNK(st.st_mode) else "differs"
            parent, fd = fd, child
            try:
                os.close(parent)
            except OSError:
                return "differs"
        name = parts[-1]
        try:
            st = os.stat(name, dir_fd=fd, follow_symlinks=False)
        except OSError:
            return "differs"
        if entry.kind == "symlink":
            try:
                same = stat.S_ISLNK(st.st_mode) and os.readlink(name, dir_fd=fd) == entry.target
            except OSError:
                return "differs"
            return "same" if same else "differs"
        if not stat.S_ISREG(st.st_mode):
            return "differs"
        try:
            file_fd = os.open(
                name,
                os.O_RDONLY
                | getattr(os, "O_BINARY", 0)
                | getattr(os, "O_NOFOLLOW", 0)
                | getattr(os, "O_NONBLOCK", 0)
                | getattr(os, "O_CLOEXEC", 0),
                dir_fd=fd,
            )
        except OSError:
            return "differs"
        return _hash_fd(file_fd, entry)
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)


def _differs_lstat(root: Path, parts: list[str], entry: Entry) -> _Disk:
    """`_differs` by `lstat` walk, where `os.open` takes no `dir_fd` (Windows).
    A path past the plain limit is looked at and opened by its extended-length
    spelling (`longpath`, M13-44)."""
    current = root
    for part in parts[:-1]:
        current = current / part
        try:
            st = longpath.lstat(current)
        except OSError:
            return "differs"  # the entry's folder is gone
        if _is_link(current, st):
            return "behind_link"
    path = current / parts[-1]
    try:
        st = longpath.lstat(path)
    except OSError:
        return "differs"
    if entry.kind == "symlink":
        # A junction lstats as a folder; it is a link here as it is to the
        # gate (`guard._same_link`) and to the snapshot that recorded it.
        try:
            same = _is_link(path, st) and str(longpath.readlink(path)) == entry.target
        except OSError:
            return "differs"
        return "same" if same else "differs"
    if not stat.S_ISREG(st.st_mode):
        return "differs"
    try:
        fd = os.open(
            longpath.extended(path),
            os.O_RDONLY
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
            | getattr(os, "O_CLOEXEC", 0),
        )
    except OSError:
        return "differs"
    return _hash_fd(fd, entry)


DiskState = Literal["same", "differs", "missing", "behind_link"]


def disk_state(install_root: Path, flavor_folder: str, entry: Entry) -> DiskState:
    """Whether the disk still holds a snapshot `entry` of `flavor_folder`
    under `install_root`: `same`, `differs`, `missing` (nothing is there, or
    a folder on its way is gone), or `behind_link` (a folder on its way is a
    link or junction, and nothing is read behind it).

    Reads only and follows no link (the walk `_differs` describes). A file
    is compared by size first and read only when the size matches; a link
    entry (a symlink, or on Windows a junction) by its link text. `missing`
    is told from `differs` by an `lstat` of each part in turn, stopping at
    the first link."""
    found = _differs(install_root, flavor_folder, entry)
    if found != "differs":
        return found
    parts = _entry_parts(flavor_folder, entry)
    if parts is None:
        return "differs"
    current = install_root
    for n, part in enumerate(parts):
        current = current / part
        try:
            st = longpath.lstat(current)  # extended-length past the plain limit (M13-44)
        except FileNotFoundError:
            return "missing"
        except OSError:
            return "differs"
        if n < len(parts) - 1 and _is_link(current, st):
            return "differs"
    return "differs"


def map_account(rel: str, accounts: Mapping[str, str]) -> str:
    """`rel` (flavor-relative) with the account folder under `WTF/Account/`
    it lies below renamed as `accounts` maps it, the way the gate maps a
    restore into another target (`guard.Target`). Pass the inverted mapping
    to go back from the target's spelling to the snapshot's."""
    parts = rel.split("/")
    if (
        len(parts) >= 4
        and parts[0] == "WTF"
        and parts[1].casefold() == "account"
        and parts[2] in accounts
    ):
        return "/".join((*parts[:2], accounts[parts[2]], *parts[3:]))
    return rel


def mapped_view(
    manifest: Manifest, folder: str, install_root: Path, accounts: Mapping[str, str]
) -> Manifest:
    """`manifest` as it would read had it been taken of `folder` in
    `install_root`, its account folders renamed as `accounts` maps them: what
    a restore into that target writes, for planning and display only. The
    gate always reads the real manifest by its id. Entries outside the
    snapshot's own flavor folder are kept as they are (the gate refuses
    them). Built without validation from a validated manifest."""
    source = manifest.flavor_folder
    if source is None:
        return manifest
    prefix = source + "/"

    def move(path: str, *, tree: bool = False) -> str:
        if path == source:
            return folder
        if not path.startswith(prefix):
            return path
        rel = path.removeprefix(prefix)
        if tree:
            # A subtree may be an account folder itself: map it as the
            # files below it are mapped.
            rel = map_account(rel + "/-", accounts).removesuffix("/-")
        else:
            rel = map_account(rel, accounts)
        return f"{folder}/{rel}"

    return manifest.model_copy(
        update={
            "install_root": str(install_root),
            "flavor_folder": folder,
            "subtrees": tuple(move(s, tree=True) for s in manifest.subtrees),
            "excluded": tuple(move(s, tree=True) for s in manifest.excluded),
            "entries": tuple(e.model_copy(update={"path": move(e.path)}) for e in manifest.entries),
        }
    )


def unmapped_folders(manifest: Manifest, accounts: Mapping[str, str]) -> tuple[str, ...]:
    """The folders under the snapshot's `WTF/Account/` that a restore into
    another target does not map (they are no account folder: an old account
    name with no character folder in it, say) and so puts back under their own
    name. The client's own `SavedVariables/` is left out."""
    source = manifest.flavor_folder
    if source is None:
        return ()
    found: set[str] = set()
    for entry in manifest.entries:
        if not entry.path.startswith(source + "/"):
            continue
        parts = entry.path.removeprefix(source + "/").split("/")
        if len(parts) >= 4 and parts[0] == "WTF" and parts[1].casefold() == "account":
            name = parts[2]
            if name not in accounts and name.casefold() != "savedvariables":
                found.add(name)
    return tuple(sorted(found))


class _Restorer(Protocol):
    def restore(
        self,
        snapshot_id: str,
        paths: Iterable[str] | None = None,
        *,
        into: guard.Target | None = None,
    ) -> tuple[tuple[str, str], ...]: ...


def _restore_split(
    tx: _Restorer,
    snapshot_id: str,
    paths: list[str],
    left: list[LeftPath],
    *,
    into: guard.Target | None = None,
    back: Mapping[str, str] | None = None,
) -> None:
    """Restore `paths` in a dry run, setting aside each one the gate refuses.

    A refused restore changes nothing (the gate checks every entry before it
    plans any), so the batch is halved until each refusal names one path.
    With `into`, `paths` are the target's spelling and `back` maps their
    account folders back to the snapshot's for the gate."""
    if not paths:
        return
    try:
        if into is None:
            tx.restore(snapshot_id, paths)
        else:
            tx.restore(snapshot_id, [map_account(p, back or {}) for p in paths], into=into)
    except guard.PathNotAllowedError as exc:
        if len(paths) == 1:
            left.append(LeftPath(path=paths[0], reason=str(exc)))
            return
        mid = len(paths) // 2
        _restore_split(tx, snapshot_id, paths[:mid], left, into=into, back=back)
        _restore_split(tx, snapshot_id, paths[mid:], left, into=into, back=back)


def plan_apply(
    profile: Profile,
    flavor: _FlavorLike,
    install_root: Path,
    *,
    store: SnapshotStore,
    into: guard.Target | None = None,
) -> ApplyPlan:
    """What `apply` would change, from a dry run of the gate (same checks,
    same locks, nothing written in the install).

    With `into` (a `guard.Target` naming `flavor`) a profile saved from
    another flavor folder or install root is applied to `flavor`, its
    account folders mapped as the gate maps them; the plan's paths are
    the target's.

    Raises `guard.GuardError` when the gate refuses the apply as a whole
    (the client running or unknown, a snapshot of another install), and
    `ProfileError` when more than `MAX_DELETES` files would be deleted. A
    single path the gate will not write or delete (an executable) does not
    stop the apply: it is left alone and listed in `left`."""
    real = profile.manifest
    prefix = flavor.folder + "/"
    root = Path(install_root)
    accounts: tuple[tuple[str, str], ...] = ()
    if into is not None:
        # The gate resolves the account folders (and refuses what it would
        # refuse) before anything here reads the target.
        with guard.transaction(
            flavor, label=f"profile apply {profile.name}", store=store.path, dry_run=True
        ) as tx:
            accounts = tx.restore(real.id, [], into=into)
    back = {target: source for source, target in accounts}
    manifest = real if into is None else mapped_view(real, flavor.folder, root, dict(accounts))
    lay = layout.Layout(flavor.path, install_root=root)
    saved = {e.path for e in manifest.entries}
    left: list[LeftPath] = []
    skipped: list[SkippedPath] = []
    to_delete: list[str] = []
    for rel, kind in store.list_tree(root, manifest.subtrees, exclude=manifest.excluded):
        if rel in saved or not rel.startswith(prefix):
            continue
        frel = rel.removeprefix(prefix)
        if is_always_excluded(frel):
            left.append(LeftPath(path=frel, reason=LAB_ADDON_REASON))
        elif kind != "file":
            left.append(LeftPath(path=frel, reason="not a regular file; wowlab never removes it"))
        elif (found := _edit_no(lay, frel)) is not None:
            skipped.append(
                SkippedPath(
                    path=frel,
                    action="delete",
                    entry_id=found.entry.id,
                    what=_plain(found.entry.what),
                )
            )
        else:
            to_delete.append(frel)
    if len(to_delete) > MAX_DELETES:
        what = (
            "files added since it was saved"
            if into is None
            else f"files that are in {flavor.folder} but not in the profile"
        )
        raise ProfileError(
            f"applying profile {profile.name} would delete {len(to_delete)} {what}, more than "
            f"{MAX_DELETES}; nothing was changed. For a whole area use `wowlab snap restore`, "
            "or save a narrower profile"
        )
    with guard.transaction(
        flavor, label=f"profile apply {profile.name}", store=store.path, dry_run=True
    ) as tx:
        try:
            tx.restore(manifest.id, into=into)
        except guard.PathNotAllowedError:
            # One entry the gate will not write (a changed executable or link):
            # restore the rest by name and set that one aside. An entry behind
            # a link is not read and not named; it is left alone.
            changed: list[str] = []
            for e in manifest.entries:
                if not e.path.startswith(prefix):
                    continue
                disk = _differs(root, flavor.folder, e)
                if disk == "behind_link":
                    left.append(
                        LeftPath(path=e.path.removeprefix(prefix), reason=BEHIND_LINK_REASON)
                    )
                elif disk == "differs":
                    changed.append(e.path.removeprefix(prefix))
            _restore_split(tx, manifest.id, changed, left, into=into, back=back)
        # The temps the journal names, which a whole restore never writes
        # (guard's `held_back`, §6.10 as amended 2026-12-01, M16-87): as this
        # flavor spells them, as `manifest` does.
        held_back = tx.held_back
        for frel in to_delete:
            try:
                tx.delete(frel)
            except guard.PathNotAllowedError as exc:
                left.append(LeftPath(path=frel, reason=str(exc)))
        whole = tx.plan
    kept: list[guard.PlanItem] = []
    for item in whole:
        if is_always_excluded(item.path):
            left.append(LeftPath(path=item.path, reason=LAB_ADDON_REASON))
        elif item.after is not None and (found := _edit_no(lay, item.path)) is not None:
            skipped.append(
                SkippedPath(
                    path=item.path,
                    action="write",
                    entry_id=found.entry.id,
                    what=_plain(found.entry.what),
                )
            )
        else:
            kept.append(item)
    # A held-back temp the disk does not hold as the snapshot does is skipped
    # by its Edit "no" row, as before the gate held it back (M16-87).
    listed = {s.path for s in skipped} | {i.path for i in kept}
    for frel in held_back:
        entry = manifest.entry(prefix + frel)
        if frel in listed or entry is None or _differs(root, flavor.folder, entry) == "same":
            continue
        if (found := _edit_no(lay, frel)) is not None:
            skipped.append(
                SkippedPath(
                    path=frel,
                    action="write",
                    entry_id=found.entry.id,
                    what=_plain(found.entry.what),
                )
            )
    if into is not None:
        notes = [INTO_SCOPE_NOTE]
    else:
        notes = [SUBTREE_SCOPE_NOTE if not profile.presets else PRESET_SCOPE_NOTE]
    if any(_base_name(i.path) == _MACROS_FILE for i in kept):
        notes.append(MACROS_NOTE)
    return ApplyPlan(
        profile=profile.name,
        snapshot_id=manifest.id,
        flavor_path=str(flavor.path),
        plan=tuple(kept),
        added=tuple(i.path for i in kept if i.after is None),
        skipped=tuple(skipped),
        left=tuple(left),
        cache_files=tuple(
            CacheFile(
                path=i.path,
                action="delete" if i.after is None else "write",
                note=SERVER_DELETE_NOTE if i.after is None else SERVER_NOTE,
            )
            for i in kept
            if fnmatch.fnmatchcase(_base_name(i.path), _CACHE_GLOB)
        ),
        notes=tuple(notes),
        source_flavor_path=(
            None if into is None else str(Path(real.install_root) / (real.flavor_folder or ""))
        ),
        accounts=accounts,
    )


def apply(plan: ApplyPlan, flavor: _FlavorLike, *, store: SnapshotStore) -> str:
    """Make exactly the changes `plan` lists, in one gate transaction, and
    return its journal record id (`wowlab undo` reverses it).

    If the gate's own plan differs from `plan` (a file changed after the
    plan was made), `ProfileChangedError` is raised inside the transaction,
    so the gate rolls it back."""
    writes = [i.path for i in plan.plan if i.after is not None]
    deletes = [i.path for i in plan.plan if i.after is None]
    into = None
    if plan.source_flavor_path is not None:
        # The mapping the plan was made with, given in full; the gate checks
        # it again against the snapshot and the target.
        into = guard.Target(flavor=flavor, accounts=dict(plan.accounts) or None)
        back = {target: source for source, target in plan.accounts}
        writes = [map_account(w, back) for w in writes]
    with guard.transaction(flavor, label=f"profile apply {plan.profile}", store=store.path) as tx:
        if writes:
            tx.restore(plan.snapshot_id, writes, into=into)
        for rel in deletes:
            tx.delete(rel)
        if tx.plan != plan.plan:
            raise ProfileChangedError(
                "the files changed after the plan was made, so the apply was rolled back; "
                "run the command again to see the new plan"
            )
    return guard.history(store=store.path)[-1].id
