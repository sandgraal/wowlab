"""guard: the one write gate into a game install (docs/LAB_PLAN.md §6.10, M10-11).

Every byte the Lab writes inside an install goes through this module (L2,
ADR-0021). A write happens inside a transaction::

    with guard.transaction(flavor, label="try new keybinds") as tx:
        tx.write("WTF/Config.wtf", data)
        tx.delete("WTF/Account/ACCT/bindings-cache.wtf")
        tx.restore(snapshot_id, paths=["WTF/Config.wtf"])

What entering a transaction does, in this order, before the body runs:

1. The flavor is validated: an absolute path to a directory that is not a
   link, holding a regular `.flavor.info`, whose parent (the install root)
   holds a regular `.build.info` (§6.1). A flavor path read back from the
   journal by `undo()` is validated the same way; it is untrusted. A flavor
   spelled in extended-length form (`\\\\?\\C:\\...`) is taken by its plain
   spelling, and one that resolves to anything but a local absolute path (a
   network path, a volume with no drive letter) is refused, since `undo()`
   and restore could not reach it (M13-15). So is one whose resolved path
   (the `flavor_path` that would be journaled, install root included) holds
   a C0 control, DEL, a C1 control, a character of the pinned table
   `svmerge._FORMAT_CHARACTERS` or a lone surrogate (§6.10 as amended
   2026-11-11, (e)); a dry run and `undo()` refuse it too.
2. The store (a directory path; `None` means `snapshot.default_store_path()`)
   must not overlap the install in either direction (L1), and neither may
   the two lock files nor `locks/` (below), compared after resolving. None
   of the store, `<store>/lock`, `locks/` and the install lock may be inside
   any install at all (§6.10 as amended 2026-09-23): each is resolved, and it
   and every existing ancestor are examined; a directory holding an entry
   named `.build.info` or `.flavor.info` is an install, and so is one that
   cannot be examined. All of this runs before anything is created.
3. One writer at a time (§6.10 as amended 2026-09-22, item 1): the store
   lock `<store>/lock` is taken, then the install lock
   `<user data dir>/locks/<key>.lock`, `<key>` the SHA-256 hex of
   `"<st_dev>:<st_ino>"` of the validated install root, so every spelling of
   one install (a symlink, a case or Unicode variant, a junction) maps to one
   lock. Both are exclusive and non-blocking: `fcntl.flock(LOCK_EX |
   LOCK_NB)` on POSIX; on Windows `msvcrt.locking(LK_NBLCK, 1)` on the one
   byte at offset 2^30, far past the end of the empty file, because Windows
   byte-range locks are mandatory and a lock at offset 0 would fail every
   read of the file (the same offset unlocks; nothing is written through the
   descriptor).
   A lock this process already holds is refused without asking the system,
   so a nested transaction is refused too. A held lock is `GuardBusyError`;
   any other failure to open or lock is a plain `GuardError`; nothing ever
   proceeds unlocked. Lock files are opened `O_CREAT | O_RDWR | O_NOFOLLOW`
   (on Windows a link or other reparse point is refused before the open and
   the opened file checked against the path after it), must be regular files
   by `fstat` with one link (a hard link is refused), and are never
   truncated, written or deleted. They are held until the transaction exits,
   whatever way it exits, and the system drops them when the process ends. A
   forked child that unwinds the parent's `with` neither unlocks, rolls back
   nor journals: it only closes its copies of the descriptors. The exclusion
   covers the processes of one OS user that share one user data directory on
   one machine.
4. `wowlab_core.process` is asked, with its default probe, about the install
   root, the flavor folder and the executable names found in the flavor
   folder. `running`, `unknown`, and any exception count as running (§6.7 as
   amended).
5. The journal is read in full, under the locks and before anything is
   written: one that cannot be (an I/O error, a damaged record) is a
   `GuardError` with nothing written, since `undo()` could not reverse the
   change. A path read from a journal record or a manifest is looked up
   only when it is a local absolute path (absolute, not `\\\\` or `//`, a
   drive letter on Windows); anything else names another install. From it
   come the leftover temp paths to consider (item 2): those named by this
   flavor's earlier records, from the most recent one whose cleanup
   finished, that one included.
6. With no leftover to consider: a pre-write snapshot of the flavor's
   `WTF/`, `Interface/` and `Fonts/` is taken (§6.9 defaults; `Interface/`
   holds `AddOns/` and the loose overrides), then a journal record naming it
   is written under the store, in `journal/`, and fsynced (journal format 2;
   format-1 records still read).
7. With leftovers (§6.10 as amended 2026-11-11, (a)): the journal record is
   written first, naming no snapshot yet (`snapshot_id` is the empty
   string), then the leftovers are cleaned up, then the pre-write snapshot
   is taken and the record rewritten to name it. So the snapshot never holds
   a leftover the cleanup removed; temp names are not filtered out of it. A
   leftover is removed if the name is exactly guard's temp pattern, the path
   passes the write rules below and the walk finds a regular file there. A
   path that fails a lexical rule is never looked up. Each removal is
   journaled and fsynced before the unlink; a path left alone is listed in
   the record's `temps_left`; an absent one nowhere. A record whose
   `snapshot_id` is empty changed no player file: the model refuses one
   that journals a path, a folder or a temp of its own. If the snapshot
   fails, the record is closed `rolled_back` (nothing was written) and the
   transaction raises; if the process is killed first, the record stays
   `open` until `undo()` closes it without restoring anything.

A dry run takes the locks (the lock files and their directories are the only
things it writes) and skips 6 and 7.

Each operation then checks the path lexically (the allowlist, executables,
Windows spellings), walks it on disk without following any link, junction or
other reparse point, refuses a name that differs only in case or Unicode form
from one on disk, and refuses a name the file system resolves to something it
does not list (an 8.3 short name). The directory listings that walk reads
come from a per-transaction memo (§18.1 item 6, M16-23): a listing is kept
under the directory's (dev, ino, mtime_ns), with its ctime_ns on POSIX
(amended 2026-11-11), read before the listing and again after it, used only
while a fresh `lstat` still shows that key, forgotten for every directory on
the path of the transaction's own write, delete or directory removal, and
never kept when the listing failed; the target itself is `lstat`ed on every
lookup, and the re-checks below never use the memo, so a whole restore lists
each directory once instead of once per file in it. A path whose disk state
differs from what guard expects there is refused with
`ChangedSinceSnapshotError` (item 3): at its first touch the pre-write
snapshot's entry (content hash and kind, or absent against present), later
guard's own record of the path (the hash of its last write there that
landed, else the hash read at first touch). The path, its `before` hash
and the name of the temp file about to be created are written to the journal
and fsynced before the install is touched (write-ahead), so a process killed
at any point can still be undone, and its temp file found, from the journal
alone. The new bytes go to that temp file in
the same directory, which is fsynced; the target is then read again and must
still hash to what guard expects (for a create: still be absent), and as the
last step before the call its identity, size and mtime (by `lstat`) must be
what the walk found. Only then is the temp file `os.replace`d over the target
(a create on Windows uses `os.rename`, which never replaces). A delete makes
the same re-check before its unlink. The chain of directories from the
install root down is re-checked (identity, and not a link) before the temp
file is opened, after it is opened (and the temp file must be where it was
created), and again before the rename or unlink.

Every read guard makes of a file (a target, a journal record, a store object,
and the pre-write snapshot's capture) goes through
`snapshot.open_regular_file` (M11-11): opened `O_RDONLY | O_NOFOLLOW |
O_NONBLOCK | O_NOCTTY` where the platform has each (on Windows a link is
refused by `lstat` before the open and the path compared with the opened file
after it), then held by `fstat` to a regular file, for a target or a journal
record the one `lstat` found, before a byte is read. A FIFO swapped in never
blocks the gate while it holds its locks. A journal record is read to at most
one byte past its size cap.

After a `ChangedSinceSnapshotError` nothing more is written for that path,
every later operation raises `GuardError` without touching the disk, and the
transaction rolls back on exit and cannot commit, even if the caller caught
the error. A path whose only operation was refused is not journaled as
changed, keeps what is on disk, and is left alone by `undo()`.

Mutations are made by absolute path, on every platform, so the same code runs
on Windows (where there are no directory descriptors). On Windows a path past
the plain limit (the target, its temp file, a folder on the way) is spelled
in extended-length form only as the argument of the system call
(`wowlab_core.longpath`, M13-15), so a long path is reached with
`LongPathsEnabled` off; the journal, the manifest and every message name the
plain path. The residual window is
the moment between the last re-check and the rename or unlink; a process of
the same user that swaps a directory for a link in exactly that moment can
redirect one rename (whose unguessable temp-file source then does not exist,
so it fails) or one unlink, and a process that rewrites the target in exactly
that moment has its bytes replaced. Such a process can already write the
install directly; the checks exist so links planted in advance, ordinary
races and edits made while a transaction is open never carry a write out of
the install or overwrite bytes no snapshot holds.

On an exception of any kind inside the body, every touched path whose disk
content is still guard's own record of it is put back to the bytes its
journaled `before` hash names, and every directory the transaction created
is removed again. Those bytes come from the pre-write snapshot's object
store, looked up by that hash (the store checks content against the name, so
a manifest cannot substitute other bytes). A path that already holds its
pre-transaction bytes needs nothing; a path someone else changed is left as
it is, named in the record's note and in the error, and the record ends
`rollback_incomplete`. The record also lists those paths in `paths_left`
(M16-84), flavor-relative and spelled as `paths` spells them: a path the
rollback could not put back, or a refused path whose disk moved since guard
read it; never a directory it could not remove. Paths whose only operation
was refused are journaled under `paths_refused`, so a `paths_left` entry
that `paths` does not name is vouched for by that key alone, never by the
note, which is not parsed. Rollback therefore never overwrites content that no
snapshot holds and this transaction did not write. The record says
`rolled_back` only if all of that succeeded. A `restore` that fails after
changing a path leaves the transaction unable to commit: it rolls back on
exit even if the caller catches the error.

`undo()` is itself a transaction, under the same two locks: it reads the
undo target without a lock only to find its flavor, takes the
store lock (never creating the store), reads the journal again and plans only
from that, takes the install lock of the flavor that record names, and then
restores only the paths the record journaled from its pre-write snapshot. It
refuses before writing anything if a journaled path is not allowed, if the
snapshot holds a link there, or if the snapshot entry disagrees with the
journal's `before`. Snapshot manifests and the journal are untrusted input
at rollback, undo, restore and cleanup time: every path is checked again on
the restoring platform and a link is never created. Restored and undone files
never gain permission bits: an existing file keeps no more than its current
bits and the recorded bits; a recreated one gets its recorded bits less the
umask and never an execute bit.

`undo()` acts on the undo target (§6.10 as amended 2026-11-11, (a1), (a2)):
the newest record that is not passed over. A record is passed over when it
is closed, never took a pre-write snapshot (`snapshot_id` empty; a snapshot
id whose manifest is missing counts as taken) and lists no path and no
created folder, whether a `transaction` or an `undo`, with or without
`undoes`, however many in a row. Such a record changed no player file. A
record that closes one is passed over only on the same terms, so an undo
that completed normally, which always took a snapshot, never is. Every record `undo()`
writes names the record it undoes in `undoes`; `history()` refuses, as
damaged, an `undoes` that is not the id of an earlier record of the same
flavor. It refuses as damaged, too, a record whose `paths`, `created_dirs`,
`temps`, `temps_removed` or `temps_left` holds a path the write rules below
refuse, or whose `flavor_path` holds a character the gate refuses in a
flavor (M16-90), so it never hands on a planted path. A target that never
took a snapshot and lists no path and no created folder changed no player
file: `undo()` closes it in place (`rolled_back`, nothing restored, no record appended,
no removed temp brought back), and does nothing for one already closed.

`undo(expected_id=...)` compares the id of the record the caller approved
with the undo target it reads under the store lock, exactly, and refuses
with nothing changed when they differ (§6.10 as amended 2026-09-28): a
newer record that is not passed over, or an id that names a passed-over
record or none, is a mismatch.

`store_lock()` takes the store lock alone, for a caller that must keep
transactions off a store while it works on it. With `create=True` it makes a
missing store (and its parents) first, after the inside-any-install check has
passed, so the first `snap create` is locked like every later one.

This module never lists processes itself, never reads the environment, and
has no switch that skips the locks, the client check, the snapshot or the
allowlist.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime
import errno
import hashlib
import json
import logging
import os
import re
import stat
import sys
import threading
import unicodedata
import uuid
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from types import TracebackType
from typing import Literal, NoReturn, Protocol

from pydantic import BaseModel, ConfigDict, StrictStr, field_validator, model_validator

from wowlab_core import longpath, process, svmerge
from wowlab_core import snapshot as _snapshots
from wowlab_core.snapshot import (
    Entry,
    Manifest,
    SnapshotError,
    SnapshotStore,
)

__all__ = [
    "ChangedSinceSnapshotError",
    "ClientRunningError",
    "GuardBusyError",
    "GuardError",
    "HistoryRecord",
    "PathChange",
    "PathNotAllowedError",
    "PlanItem",
    "Target",
    "history",
    "store_lock",
    "transaction",
    "undo",
]

_log = logging.getLogger(__name__)

# ─── the allowlist ───────────────────────────────────────────────────────────

# Subtrees of a flavor folder the client treats as user configuration
# (ADR-0023). Spelled as the client spells them; a respelling is refused.
_ROOTS = ("WTF", "Interface", "Fonts")
_ADDONS = "AddOns"


def _allowlisted_trees(paths: Iterable[str], folder: str) -> tuple[str, ...]:
    """`paths` (install-relative, `/`-separated, as a manifest names its
    subtrees or excluded paths) held to the allowlist roots of the flavor
    `folder`: `folder` itself stands for each root, a path below a root is
    kept, and every other path is dropped. Sorted, once each. The rule a
    whole restore's left-alone list is walked by, shared with the CLI so its
    own list matches the gate's."""
    here = folder + "/"
    out: set[str] = set()
    for path in paths:
        if path == folder:
            out.update(here + root for root in _ROOTS)
        elif path.startswith(here) and _in_allowlist_root(path.removeprefix(here)):
            out.add(path)
    return tuple(sorted(out))


def _in_allowlist_root(rel: str) -> bool:
    """Whether `rel` (flavor-relative, `/`-separated) lies under, or is, one
    of the allowlist roots, spelled as the client spells them."""
    return rel.split("/", 1)[0] in _ROOTS


# Account folders under `WTF/Account/`, for a restore into another target
# (§6.10 as amended 2026-10-22). The rule is `layout`'s (M13-50): a folder
# is an account folder when its name has the `<digits>#<n>` shape, or when
# it holds a character folder (a realm folder other than `SavedVariables/`
# with a folder inside other than `SavedVariables/`). `SavedVariables/`
# directly under `WTF/Account/` is the client's own and no account.
_ACCOUNT_PARTS = ("WTF", "Account")
_ACCOUNT_SAVED_VARIABLES = "SavedVariables"
_ACCOUNT_NAME = re.compile(r"[0-9]+#[0-9]+")

# A path with any component ending in one of these, compared
# case-insensitively, is an executable and is never written (L7).
_EXECUTABLE_SUFFIXES = (
    ".exe",
    ".dll",
    ".dylib",
    ".so",
    ".scr",
    ".com",
    ".bat",
    ".cmd",
    ".ps1",
    ".sh",
    ".command",
    ".app",
    ".bundle",
    ".plugin",
    ".framework",
    ".vbs",
    ".js",
    ".wsf",
    ".hta",
    ".msi",
    ".lnk",
    ".cpl",
    ".jar",
)
_VERSIONED_SHARED_LIBRARY = re.compile(r"\.so(\.\d+)+\Z", re.IGNORECASE)

# Device names Windows reserves in every directory, with or without an
# extension. Refused on every platform so a path means the same thing on each.
_RESERVED_NAMES = frozenset(
    {"con", "prn", "aux", "nul", "conin$", "conout$"}
    | {f"{device}{n}" for device in ("com", "lpt") for n in (*"0123456789", "¹", "²", "³")}
)

# Characters that are not part of a plain name on Windows (`:` is a drive or
# an alternate data stream, `\\` a separator), refused on every platform.
_FORBIDDEN_CHARACTERS = frozenset('<>:"|?*\\\x7f') | frozenset(chr(n) for n in range(32))
_MAX_NAME_BYTES = 255

# What a flavor path may not hold (§6.10 as amended 2026-11-11, (e)): every
# C0 control, DEL, every C1 control, the Unicode format and separator
# characters of the one pinned table the CLI's escaping uses
# (`svmerge._FORMAT_CHARACTERS`), and every lone surrogate. The gate refuses
# such a flavor and `history()` such a record, from this one pattern, so
# the two never disagree.
_UNSAFE_FLAVOR_CHARACTER = re.compile(
    "[\x00-\x1f\x7f-\x9f\ud800-\udfff"
    + "".join(f"{chr(lo)}-{chr(hi)}" for lo, hi in svmerge._FORMAT_CHARACTERS)
    + "]"
)

# ─── the journal ─────────────────────────────────────────────────────────────

_JOURNAL_DIR = "journal"
_JOURNAL_FORMAT = 2
# Format 1 is what the M10-11 gate wrote: no temp paths, no cleanup.
# Format 2 gained `paths_left` and `paths_refused` (M16-84) without a new
# number: each is written only when it is not empty, so a record with nothing
# left alone or refused is byte for byte what the M16-71 gate wrote, and a
# gate from before M16-84 refuses a record that carries either key as damaged
# (its records forbid unknown keys) rather than reading it without the list.
_READABLE_FORMATS = frozenset({1, _JOURNAL_FORMAT})
_RECORD_NAME = re.compile(r"\A([0-9]{8})-[0-9a-f]{8}\.json\Z")
_MAX_RECORD_BYTES = 64 << 20
_SHA256 = re.compile(r"\A[0-9a-f]{64}\Z")
_TEMP_PREFIX = ".wowlab-"
# The only name the leftover cleanup ever removes (§6.10 amended, item 2):
# what `_temp_name` makes, matched against the name as the directory lists it.
_TEMP_NAME = re.compile(r"\.wowlab-[0-9a-f]{32}\.tmp")

# ─── the locks ───────────────────────────────────────────────────────────────

_STORE_LOCK = "lock"
_LOCKS_DIR = "locks"

_State = Literal["open", "committed", "rolled_back", "rollback_incomplete"]
# How a written file gets its permission bits: "keep" the current file's (a
# caller's write), "exact" the recorded ones (rollback, from what this
# transaction read), or "clamp" to the recorded ones (restore and undo, from
# an untrusted snapshot).
_ModeRule = tuple[Literal["keep", "exact", "clamp"], int]
_Identity = tuple[int, int]
# A change restore or undo makes: path, its parts, the content hash to put
# there (None deletes), the recorded mode the result is clamped to, and the
# recorded size of that content (0 for a delete), which caps how far the
# store inflates the object (M11-15).
_Op = tuple[str, tuple[str, ...], str | None, int, int]


# ─── errors ──────────────────────────────────────────────────────────────────


class GuardError(Exception):
    """Base of every error this module raises on purpose."""


class ClientRunningError(GuardError):
    """The client is running, or whether it is could not be determined."""


class PathNotAllowedError(GuardError):
    """The path is outside the allowlist, or reaches outside it on disk."""


class GuardBusyError(GuardError):
    """Another wowlab call holds the store or the install (one writer at a
    time). Nothing was written or journaled; try again once it has finished."""


class ChangedSinceSnapshotError(GuardError):
    """A file changed after the pre-write snapshot, or after this transaction
    last read or wrote it. Nothing was written for it, the transaction cannot
    commit, and the caller should retry it."""


class _ChangedUnderneathError(GuardError):
    """A directory on the path changed while a rename or unlink ran: the
    change may have landed somewhere else, so the transaction cannot commit."""


# ─── public data ─────────────────────────────────────────────────────────────


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PathChange(_Frozen):
    """One path a transaction touched: SHA-256 hex before and after, `None`
    for absent. `path` is relative to the flavor folder, as the caller spelled it."""

    path: str
    before: str | None
    after: str | None


class HistoryRecord(_Frozen):
    """One transaction as the journal holds it."""

    id: str
    created_at: str
    label: str
    snapshot_id: str
    """The pre-write snapshot: what `undo()` restores from."""
    flavor_path: str
    state: _State
    """`open` for a transaction that is running or was killed."""
    rolled_back: bool
    """True only when every touched path holds its pre-transaction bytes again."""
    paths: tuple[PathChange, ...]
    created_dirs: tuple[str, ...]
    temps_removed: tuple[str, ...]
    """Leftover temp files of earlier transactions this one removed on enter
    (flavor-relative, as the journal named them)."""
    temps_left: tuple[str, ...]
    """Temp paths earlier records name that this one left alone: they failed a
    check, or their removal failed."""
    paths_left: tuple[str, ...] = ()
    """Files the rollback of this record left as they are (M16-84): changed
    by another program, refused by the system, or refused before anything
    was written and changed since guard read them. Flavor-relative, spelled
    as `paths` spells them; empty unless `state` is `rollback_incomplete`,
    and empty for a record written before M16-84 (its note is not parsed).
    A directory the rollback could not remove is not listed."""
    undoes: str | None = None
    """For a record `undo()` wrote, the id of the record it undoes (§6.10 as
    amended 2026-11-11, (a1)); None for every other record. `snapshot_id`
    is the empty string for a record whose pre-write snapshot was never
    taken (killed between the leftover cleanup and the snapshot, or the
    snapshot failed); with no `paths` and no `created_dirs`, it changed no
    player file (§6.10 as amended 2026-11-11, (a2))."""


class PlanItem(_Frozen):
    """One path a transaction changes (or, in a dry run, would change)."""

    path: str
    before: str | None
    after: str | None
    size: int | None
    """Bytes written; `None` for a delete."""


def _plain_folder_name(name: object, what: str) -> str:
    """`name` as one plain folder name the gate would write under `WTF/`
    (`_check_rel`'s rules for one part: no separator, `.`, `..`, drive, data
    stream, reserved device name, trailing dot or space, executable suffix,
    NUL or other control character). Raises `PathNotAllowedError`."""
    if not isinstance(name, str):
        raise PathNotAllowedError(f"{what} is a str, not {type(name).__name__}")
    if "/" in name or name in ("", ".", ".."):
        raise PathNotAllowedError(f"{what} {name!r} is not one plain folder name")
    try:
        _check_rel(f"WTF/{name}")
    except PathNotAllowedError as exc:
        raise PathNotAllowedError(f"{what} {name!r} is not one plain folder name: {exc}") from exc
    return name


class Target(_Frozen):
    """Where `tx.restore(..., into=Target(...))` puts a snapshot of another
    flavor folder or another install root (§6.10 as amended 2026-10-22,
    §18.1 item 1). `flavor` is the transaction's own flavor (anything with
    a `path`); `accounts` maps account folders under `WTF/Account/`, the
    snapshot's name to the target's. Each name is one plain folder name and
    no two source folders go to one target folder; the restore checks the
    rest (and these again) against the snapshot and the target."""

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    flavor: object
    accounts: dict[str, str] | None = None

    @field_validator("flavor")
    @classmethod
    def _has_path(cls, value: object) -> object:
        if not isinstance(getattr(value, "path", None), str | os.PathLike):
            raise ValueError("a target flavor needs a path (the flavor folder)")
        return value

    @field_validator("accounts")
    @classmethod
    def _plain_accounts(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is None:
            return None
        try:
            _check_account_mapping(value)
        except PathNotAllowedError as exc:
            raise ValueError(str(exc)) from exc
        return dict(value)


def _check_account_mapping(mapping: dict[str, str]) -> None:
    """Every name plain, and no two source account folders sent to one target
    folder (compared as the file system may: case and Unicode form folded)."""
    seen: dict[str, str] = {}
    for source, target in mapping.items():
        _plain_folder_name(source, "the source account folder")
        _plain_folder_name(target, f"the account folder {source!r} maps to,")
        if _fold(target) == _fold(_ACCOUNT_SAVED_VARIABLES):
            raise PathNotAllowedError(
                f"account folder {source!r} cannot map to {target!r}: that is the client's "
                "own folder of SavedVariables that belong to no account"
            )
        other = seen.get(_fold(target))
        if other is not None:
            raise PathNotAllowedError(
                f"account folders {other!r} and {source!r} both map to {target!r}; "
                "each source account folder needs a target folder of its own"
            )
        seen[_fold(target)] = source


# ─── the journal on disk ─────────────────────────────────────────────────────


def _hash_or_none(value: str | None) -> str | None:
    if value is not None and not _SHA256.match(value):
        raise ValueError(f"not a SHA-256 hex digest: {value!r}")
    return value


class _JournalPath(_Frozen):
    path: str
    before: str | None
    after: str | None

    @field_validator("before", "after")
    @classmethod
    def _hex(cls, value: str | None) -> str | None:
        return _hash_or_none(value)


class _JournalRecord(_Frozen):
    format: int
    id: str
    created_at: str
    label: str
    snapshot_id: str
    install_root: str
    flavor_path: str
    flavor_version: str | None
    state: _State
    paths: tuple[_JournalPath, ...]
    created_dirs: tuple[str, ...]
    note: str | None
    # Format 2. `temps` names every temp file this transaction created (each
    # written here and fsynced before the file existed); the other three are
    # the cleanup it ran on enter.
    temps: tuple[str, ...] = ()
    temps_removed: tuple[str, ...] = ()
    temps_left: tuple[str, ...] = ()
    cleanup_finished: bool = False
    # M16-84, format 2. `paths_refused` names each path whose only operation
    # was refused (not in `paths`); `paths_left` the paths the rollback left
    # as they are. Written only when not empty (`_write_record`).
    paths_refused: tuple[StrictStr, ...] = ()
    paths_left: tuple[StrictStr, ...] = ()
    # §6.10 as amended 2026-11-11 (a1): the id of the record an `undo()`
    # record undoes. Written only by `undo()`, and then always; absent on
    # every other record, never null. That it names an earlier record of the
    # same flavor is checked across the journal (`_load_journal`).
    undoes: StrictStr | None = None
    # M16-69: on an undo's record only, and only when the record it undoes
    # spells its install root and flavor path otherwise than this record
    # (the install was moved and a link left at the old name): that record's
    # spelling, `[install_root, flavor_path]`. Used for nothing but the
    # same-flavor check on `undoes` (`_load_journal`); this record itself
    # journals the place guard resolved, as every record does. Never null.
    undone_as: tuple[StrictStr, StrictStr] | None = None

    @model_validator(mode="before")
    @classmethod
    def _undoes_is_never_null(cls, data: object) -> object:
        for key in ("undoes", "undone_as"):
            if isinstance(data, dict) and key in data and data[key] is None:
                raise ValueError(f"{key} is never null")
        return data

    @model_validator(mode="after")
    def _undone_as_only_with_undoes(self) -> _JournalRecord:
        if self.undone_as is not None and self.undoes is None:
            raise ValueError("undone_as is written only with undoes")
        return self

    @field_validator("format")
    @classmethod
    def _known_format(cls, value: int) -> int:
        if value not in _READABLE_FORMATS:
            raise ValueError(f"journal format {value}, expected one of {sorted(_READABLE_FORMATS)}")
        return value

    @model_validator(mode="after")
    def _format_1_ran_no_cleanup(self) -> _JournalRecord:
        if self.format == 1 and (
            self.temps or self.temps_removed or self.temps_left or self.cleanup_finished
        ):
            raise ValueError("a format-1 record names no temp paths and ran no cleanup")
        return self

    @model_validator(mode="after")
    def _left_alone_is_journaled(self) -> _JournalRecord:
        """`paths_refused` and `paths_left` hold plain allowlisted paths, each
        once; `paths_left` only on a `rollback_incomplete` record, and only
        paths the record journals (`paths` or `paths_refused`). The note
        vouches for nothing."""
        if self.format == 1 and (self.paths_refused or self.paths_left):
            raise ValueError("a format-1 record names no refused or left-alone paths")
        for key, values in (("paths_refused", self.paths_refused), ("paths_left", self.paths_left)):
            if len(set(values)) != len(values):
                raise ValueError(f"{key} names a path twice")
            for rel in values:
                try:
                    _check_rel(rel)
                except PathNotAllowedError as exc:
                    raise ValueError(f"{key}: {exc}") from None
        if self.paths_left:
            if self.state != "rollback_incomplete":
                raise ValueError("only a rollback_incomplete record names paths left alone")
            journaled = {p.path for p in self.paths} | set(self.paths_refused)
            if not set(self.paths_left) <= journaled:
                raise ValueError("paths_left names a path the record does not journal")
        return self

    @model_validator(mode="after")
    def _no_snapshot_changed_nothing(self) -> _JournalRecord:
        """A record that names no snapshot was written before its pre-write
        snapshot (§6.10 as amended 2026-11-11, (a)): it may journal the
        leftover cleanup and nothing else. It changed no player file, made
        no folder and no temp of its own, and it is `open` (killed, or
        running) or closed `rolled_back` (its snapshot failed, or `undo()`
        closed it)."""
        if self.snapshot_id:
            return self
        if self.format == 1:
            raise ValueError("a record that names no snapshot is format 2")
        if self.paths or self.created_dirs or self.temps or self.paths_refused:
            raise ValueError("a record that names no snapshot changed no file")
        if self.state not in ("open", "rolled_back"):
            raise ValueError(f"a record that names no snapshot is never {self.state}")
        return self


def _snapshot_taken(record: _JournalRecord | HistoryRecord) -> bool:
    """Whether the record's pre-write snapshot was ever taken. The gate
    writes the answer into the record itself: a record written before its
    snapshot names none (`snapshot_id` is the empty string, §6.10 as amended
    2026-11-11, (a)). A snapshot id whose manifest is missing from the store
    counts as taken ((a2), "what never took a snapshot means")."""
    return bool(record.snapshot_id)


def _passed_over(records: Sequence[_JournalRecord | HistoryRecord]) -> frozenset[str]:
    """The ids `undo()` passes over (§6.10 as amended 2026-11-11, (a1), (a2)):
    every closed record that never took a pre-write
    snapshot and lists no path and no created folder, with or without
    `undoes`, however many in a row. Such a record changed no player file
    (at most it removed leftover temps). A record that closes one is passed
    over only on the same terms, so an undo that completed normally, which
    always took a snapshot, never is."""
    return frozenset(
        r.id
        for r in records
        if r.state != "open" and not _snapshot_taken(r) and not r.paths and not r.created_dirs
    )


def _target_index(records: Sequence[_JournalRecord | HistoryRecord]) -> int | None:
    """The index of the undo target: the newest record not passed over."""
    passed = _passed_over(records)
    for i in range(len(records) - 1, -1, -1):
        if records[i].id not in passed:
            return i
    return None


def _undo_target(records: Sequence[HistoryRecord]) -> HistoryRecord | None:
    """The record `undo()` acts on, from `history()`: the newest one that is
    not passed over (§6.10 as amended 2026-11-11, (a1), (a2)); None when
    there is none."""
    i = _target_index(records)
    return None if i is None else records[i]


def _passed_over_after_target(records: Sequence[HistoryRecord]) -> tuple[HistoryRecord, ...]:
    """The records newer than the undo target, oldest first: each passed
    over, so each stopped before it changed any file and is closed (killed
    between its cleanup and its snapshot and closed by `undo`, or closed by
    the gate when its snapshot failed). Empty when the target is the newest."""
    i = _target_index(records)
    return tuple(records[(-1 if i is None else i) + 1 :])


def _journal_dir(store_path: Path) -> Path:
    return store_path / _JOURNAL_DIR


def _load_journal(store_path: Path) -> list[_JournalRecord]:
    """Every record under the store, oldest first. Reads only; a missing store
    or journal is an empty history. A damaged record anywhere is an error
    for the whole history, never skipped: `undo()` picks its undo target
    (§6.10 as amended 2026-11-11, (a1), (a2)) only from a journal read in
    full."""
    directory = _journal_dir(store_path)
    try:
        names = sorted(p.name for p in directory.iterdir())
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise GuardError(f"cannot read the journal in {directory}: {exc}") from exc
    records: list[_JournalRecord] = []
    earlier: dict[str, _JournalRecord] = {}
    for name in names:
        if not _RECORD_NAME.match(name):
            continue  # a temp file of an interrupted journal write
        path = directory / name
        try:
            st = path.lstat()
            if not stat.S_ISREG(st.st_mode) or st.st_size > _MAX_RECORD_BYTES:
                raise GuardError("not a regular file of a sane size")
            # The record the lstat saw, and no other (M11-11): opened without
            # blocking or following a link, held by fstat to that regular
            # file, and read to at most one byte past the cap.
            body = _snapshots.read_regular_file(path, limit=_MAX_RECORD_BYTES, expect=st)
            raw = json.loads(body.decode("ascii"))
            record = _JournalRecord.model_validate(raw)
        except (OSError, ValueError, GuardError) as exc:  # ValidationError is a ValueError
            raise GuardError(f"journal record {path} is damaged: {exc}") from exc
        if record.id != name.removesuffix(".json"):
            raise GuardError(f"journal record {path} carries the id {record.id!r}")
        _refuse_unplain_paths(record, path)
        undone = None if record.undoes is None else earlier.get(record.undoes)
        if record.undoes is not None and (undone is None or not _undoes_its_flavor(undone, record)):
            # Records are read oldest first, so `earlier` holds exactly the
            # earlier ones (§6.10 as amended 2026-11-11, (a1)).
            raise GuardError(
                f"journal record {path} is damaged: its undoes names no earlier record of "
                "its flavor"
            )
        records.append(record)
        earlier[record.id] = record
    return records


def _refuse_unplain_paths(record: _JournalRecord, path: Path) -> None:
    """M16-90: every flavor-relative path a record holds passes the write
    rules (`_check_rel`; `created_dirs` as directories, so an allowlist root
    is accepted), and its `flavor_path` holds no character the gate refuses
    in a flavor (§6.10 as amended 2026-11-11, (e)). Otherwise the record is
    damaged, never skipped."""
    checks: list[tuple[str, str, bool]] = [("paths", p.path, False) for p in record.paths]
    checks += [("created_dirs", rel, True) for rel in record.created_dirs]
    for key in ("temps", "temps_removed", "temps_left"):
        checks += [(key, rel, False) for rel in getattr(record, key)]
    for key, rel, directory in checks:
        try:
            _check_rel(rel, directory=directory)
        except PathNotAllowedError as exc:
            raise GuardError(f"journal record {path} is damaged: {key}: {exc}") from None
    unsafe = _unsafe_flavor_characters(record.flavor_path)
    if unsafe:
        raise GuardError(
            f"journal record {path} is damaged: its flavor_path holds {', '.join(unsafe)}, "
            "a control or format character"
        )


def _undoes_its_flavor(undone: _JournalRecord, record: _JournalRecord) -> bool:
    """Whether `record` names the flavor of the record it undoes: by its own
    (resolved) spelling, or, after the install was moved behind a link, by
    the undone record's spelling it keeps in `undone_as`."""
    if _same_flavor(undone, record):
        return True
    if record.undone_as is None:
        return False
    root, flavor_path = record.undone_as
    return _same_flavor(
        undone, record.model_copy(update={"install_root": root, "flavor_path": flavor_path})
    )


def _same_flavor(a: _JournalRecord, b: _JournalRecord) -> bool:
    """Whether two records name the same flavor of the same install, as
    journaled (guard writes the paths it resolved, so one flavor is one
    spelling). Reads nothing from disk; a case or separator difference that
    only the platform ignores is ignored too."""

    def norm(text: str) -> str:
        return os.path.normcase(os.path.normpath(text))

    return norm(a.flavor_path) == norm(b.flavor_path) and norm(a.install_root) == norm(
        b.install_root
    )


def _next_record_id(store_path: Path) -> str:
    directory = _journal_dir(store_path)
    try:
        numbers = [
            int(m.group(1)) for p in directory.iterdir() if (m := _RECORD_NAME.match(p.name))
        ]
    except FileNotFoundError:
        numbers = []
    except OSError as exc:
        raise GuardError(f"cannot read the journal in {directory}: {exc}") from exc
    return f"{max(numbers, default=0) + 1:08d}-{uuid.uuid4().hex[:8]}"


def _write_record(store_path: Path, record: _JournalRecord) -> None:
    """Replace the record's file atomically; the bytes are fsynced before the
    rename and the directory after it, so what the journal says is on disk."""
    directory = _journal_dir(store_path)
    raw = record.model_dump()
    # M16-84's keys only when they say something: a record with neither is
    # what a gate from before M16-84 reads.
    for key in ("paths_refused", "paths_left"):
        if not raw[key]:
            del raw[key]
    # `undoes` only on a record `undo()` wrote (2026-11-11 (a1)): never null.
    for key in ("undoes", "undone_as"):
        if raw[key] is None:
            del raw[key]
    text = json.dumps(raw, ensure_ascii=True, sort_keys=True, indent=1)
    data = (text + "\n").encode("ascii")
    try:
        # 0700 (M16-66, M16-78); mode 0700 on Windows too, as before M16-78.
        _snapshots.make_private_dirs(directory, outside=True, private_on_windows=True)
        tmp = directory / f".{record.id}.{uuid.uuid4().hex}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        fd = os.open(tmp, flags, 0o600)
        done = False
        try:
            try:
                _write_all(fd, data)
                os.fsync(fd)
            finally:
                os.close(fd)
            tmp.replace(directory / f"{record.id}.json")
            done = True
        finally:
            if not done:
                with contextlib.suppress(OSError):
                    tmp.unlink()
    except OSError as exc:
        raise GuardError(f"cannot write the journal in {directory}: {exc}") from exc
    _fsync_dir(directory)


def _public(record: _JournalRecord) -> HistoryRecord:
    return HistoryRecord(
        id=record.id,
        created_at=record.created_at,
        label=record.label,
        snapshot_id=record.snapshot_id,
        flavor_path=record.flavor_path,
        state=record.state,
        rolled_back=record.state == "rolled_back",
        paths=tuple(PathChange(path=p.path, before=p.before, after=p.after) for p in record.paths),
        created_dirs=record.created_dirs,
        temps_removed=record.temps_removed,
        temps_left=record.temps_left,
        paths_left=record.paths_left,
        undoes=record.undoes,
    )


# ─── small helpers ───────────────────────────────────────────────────────────


def _now() -> str:
    when = datetime.datetime.now(datetime.UTC)
    return f"{when:%Y-%m-%dT%H:%M:%S}.{when.microsecond:06d}Z"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fold(text: str) -> str:
    """Comparison key: blind to case and to Unicode normalisation form."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold())


def _identity(st: os.stat_result) -> _Identity:
    return (st.st_dev, st.st_ino)


def _is_link(st: os.stat_result) -> bool:
    """A symbolic link, or on Windows any reparse point (junctions included:
    `S_ISLNK` is false for those)."""
    attributes = int(getattr(st, "st_file_attributes", 0))
    return stat.S_ISLNK(st.st_mode) or bool(attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        view = view[written:]


def _fsync_dir(directory: Path) -> None:
    """Make a rename or unlink in `directory` durable. POSIX only; Windows has
    no directory handles to fsync through `os`."""
    if os.name != "posix":
        return
    with contextlib.suppress(OSError):
        fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _store_path(store: object) -> Path:
    if store is None:
        return _snapshots.default_store_path().absolute()
    if not isinstance(store, Path):
        raise GuardError(
            f"store is a directory path, not a {type(store).__name__}; "
            "guard builds its own SnapshotStore"
        )
    return store.absolute()


# ─── one writer at a time ────────────────────────────────────────────────────

# The lock files this process holds, by identity: a lock already held here is
# refused without asking the system (a nested transaction, a second thread).
_HELD_LOCKS: set[_Identity] = set()
_HELD_LOCKS_MUTEX = threading.Lock()

# Windows byte-range locks are mandatory: a lock on a byte a reader asks for
# fails the read. So the one locked byte sits far past the end of the empty
# lock file (the technique SQLite uses). Fixed: guards locking different
# offsets would not exclude each other (§6.10 as reworded 2026-09-23).
_WINDOWS_LOCK_OFFSET = 1 << 30
_INSTALL_MARKERS = (".build.info", ".flavor.info")


def _install_lock_path(place: _Place) -> Path:
    """`<user data dir>/locks/<key>.lock`, the key from the install root's
    identity as guard validated it, never its spelling. The user data
    directory is `wowlab_core.snapshot`'s, read at call time."""
    device, inode = place.root_id
    key = hashlib.sha256(f"{device}:{inode}".encode("ascii")).hexdigest()
    user_data = _snapshots.default_store_path().absolute().parent
    return user_data / _LOCKS_DIR / f"{key}.lock"


def _refuse_inside_any_install(path: Path, what: str) -> Path:
    """§6.10 as amended 2026-09-23: `path` (resolved, following links and
    junctions) and every existing ancestor are examined; a directory holding
    an entry named `.build.info` or `.flavor.info` (of any kind) is an
    install, and so is one that cannot be examined. Runs before anything at
    `path` is created. Returns the resolved path it examined.

    A `..` after a link or junction has two readings: POSIX applies it to
    the link's target, Windows removes it with the component before it, as
    text, before the file system sees the path. Where `path` has a `..`,
    both readings are examined, and either one inside an install refuses it;
    the one returned is `resolve()`'s, the place this platform would create.

    The one copy of the rule: `snapshot` calls it for its store too."""
    try:
        resolved = path.resolve()
        readings = [resolved]
        if ".." in path.parts:
            readings.append(_resolved_link_first(path))
    except (OSError, RuntimeError, ValueError) as exc:
        raise GuardError(f"cannot resolve {what} {path}: {exc}; refusing it") from exc
    for reading in readings:
        _refuse_marked_chain(reading, path, what)
    return resolved


def _resolved_link_first(path: Path) -> Path:
    """`path` resolved one component at a time, following each link or
    junction before the next component is applied, so a `..` goes up from
    the link's target (the POSIX reading, on every platform)."""
    current = Path(path.absolute().anchor)
    for part in path.absolute().parts[1:]:
        current = current.parent if part == ".." else (current / part).resolve()
    return current


def _refuse_marked_chain(resolved: Path, path: Path, what: str) -> None:
    """Refuse when `resolved` or an existing ancestor holds an install marker
    or cannot be examined."""
    for candidate in (resolved, *resolved.parents):
        try:
            st = candidate.lstat()
        except FileNotFoundError:
            continue  # not created yet
        except (OSError, ValueError) as exc:
            raise GuardError(
                f"{what} {path}: cannot examine {candidate} ({exc}); it counts as an install"
            ) from exc
        if not stat.S_ISDIR(st.st_mode):
            continue
        for marker in _INSTALL_MARKERS:
            try:
                (candidate / marker).lstat()
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as exc:
                raise GuardError(
                    f"{what} {path}: cannot examine {candidate} ({exc}); it counts as an install"
                ) from exc
            raise GuardError(
                f"{what} {path} is inside an install ({candidate} holds {marker}); "
                "guard creates nothing there"
            )


@dataclass(frozen=True)
class _HeldLock:
    fd: int
    identity: _Identity
    path: Path
    pid: int
    """The process that took it: a forked child never unlocks the parent's lock."""


def _plain_dir(path: Path) -> None:
    """Make `path` and any missing folder above it, each 0700 in its own
    `mkdir` (LAB_PLAN §6.10, amended 2026-11-11 (b); M16-78), then require a
    real directory there: not a symbolic link, not a junction or any other
    reparse point."""
    try:
        _snapshots.make_private_dirs(path)
        st = path.lstat()
        junction = path.is_junction()
    except OSError as exc:
        raise GuardError(f"cannot make the lock directory {path}: {exc}") from exc
    if junction or _is_link(st) or not stat.S_ISDIR(st.st_mode):
        raise GuardError(f"{path} is not a plain directory (links and junctions are refused)")


def _os_lock(fd: int, path: Path, what: str) -> None:
    """The system lock (§6.10 amended, item 1): exclusive and non-blocking."""
    busy = GuardBusyError(
        f"{what} ({path}) is held by another wowlab call; one writer at a time, "
        "so try again when it has finished"
    )
    if sys.platform == "win32":
        import msvcrt

        try:
            os.lseek(fd, _WINDOWS_LOCK_OFFSET, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            # A byte another handle has locked is refused with EACCES.
            if exc.errno in (errno.EACCES, getattr(errno, "EDEADLOCK", errno.EDEADLK)):
                raise busy from exc
            raise GuardError(f"cannot lock {what} ({path}): {exc}") from exc
    else:
        import fcntl

        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
                raise busy from exc
            raise GuardError(f"cannot lock {what} ({path}): {exc}") from exc


def _os_unlock(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        os.lseek(fd, _WINDOWS_LOCK_OFFSET, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)


def _take_lock(path: Path, what: str) -> _HeldLock:
    """Open the lock file (creating it, never following a link, never
    truncating or writing it) and lock it. `GuardBusyError` when it is held,
    here or elsewhere; `GuardError` for anything else."""
    if os.name == "nt":
        # No O_NOFOLLOW on Windows: refuse a link or reparse point before the
        # open, and check after it that the file opened is the one at the path.
        try:
            before = path.lstat()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise GuardError(f"cannot inspect the lock file {path}: {exc}") from exc
        else:
            if _is_link(before) or not stat.S_ISREG(before.st_mode):
                raise GuardError(f"the lock file {path} is not a regular file")
    flags = (
        os.O_RDWR
        | os.O_CREAT
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)  # a FIFO planted there never blocks the open
        | getattr(os, "O_CLOEXEC", 0)
        | getattr(os, "O_NOINHERIT", 0)
        | getattr(os, "O_BINARY", 0)
    )
    try:
        fd = os.open(path, flags, 0o600)
    except OSError as exc:
        raise GuardError(f"cannot open the lock file {path}: {exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise GuardError(f"the lock file {path} is not a regular file")
        if st.st_nlink != 1:
            raise GuardError(
                f"the lock file {path} has {st.st_nlink} links; a hard link is refused"
            )
        if os.name == "nt":
            after = path.lstat()
            if _is_link(after) or _identity(after) != _identity(st):
                raise GuardError(f"the lock file {path} changed as it was opened")
        identity = _identity(st)
        with _HELD_LOCKS_MUTEX:
            if identity in _HELD_LOCKS:
                raise GuardBusyError(
                    f"{what} ({path}) is already held by this process (a transaction, "
                    "undo or store_lock is open); try again when it has finished"
                )
            _os_lock(fd, path, what)
            _HELD_LOCKS.add(identity)
    except BaseException as exc:
        os.close(fd)
        if isinstance(exc, OSError):
            raise GuardError(f"cannot lock {what} ({path}): {exc}") from exc
        raise
    return _HeldLock(fd=fd, identity=identity, path=path, pid=os.getpid())


def _release_lock(lock: _HeldLock) -> None:
    """Unlock and close. In a forked child only the descriptor is closed: an
    unlock there would release the lock the parent still holds (a `flock`
    lock belongs to the open file description the two share)."""
    if os.getpid() != lock.pid:
        with contextlib.suppress(OSError):
            os.close(lock.fd)
        return
    try:
        _os_unlock(lock.fd)
    except OSError as exc:  # closing the descriptor releases it anyway
        _log.warning("could not unlock %s: %s", lock.path, exc)
    finally:
        with contextlib.suppress(OSError):
            os.close(lock.fd)
        with _HELD_LOCKS_MUTEX:
            _HELD_LOCKS.discard(lock.identity)


class _Locks:
    """The locks one call holds, released together, last taken first."""

    __slots__ = ("_held",)

    def __init__(self) -> None:
        self._held: list[_HeldLock] = []

    def take_store(self, store_path: Path, *, create: bool) -> None:
        """`<store>/lock`. With `create`, a missing store directory (and any
        missing parent) is made first (a transaction's store, or
        `store_lock(create=True)`); otherwise it must exist. Neither the
        store nor its lock file may be inside any install, and both are
        checked before anything is created (§6.10 as amended 2026-09-28).

        The directories are made at the resolved path the check examined, so
        what is created is what was checked; the check runs again after
        creating, as defence in depth, before the lock file is opened. A
        process of the same user that plants a link or a marker between the
        check and the mkdir is out of scope (§6.10, 2026-09-28)."""
        resolved = _refuse_inside_any_install(store_path, "the store")
        _refuse_inside_any_install(store_path / _STORE_LOCK, "the store lock")
        if create:
            try:
                # The store and every missing parent 0700, top-down (M16-78).
                _snapshots.make_private_dirs(resolved, outside=True, private_on_windows=True)
            except OSError as exc:
                raise GuardError(f"cannot make the store {store_path}: {exc}") from exc
            _refuse_inside_any_install(store_path, "the store")
            _refuse_inside_any_install(store_path / _STORE_LOCK, "the store lock")
        self._held.append(_take_lock(store_path / _STORE_LOCK, "the store lock"))

    def take_install(self, place: _Place) -> None:
        path = _install_lock_path(place)
        _refuse_inside_any_install(path.parent, "the lock directory")
        _refuse_inside_any_install(path, "the install lock")
        _plain_dir(path.parent.parent)
        _plain_dir(path.parent)
        self._held.append(_take_lock(path, "the install lock"))

    def cover(self, store_path: Path, place: _Place) -> bool:
        """True when these locks, taken by this process, include this store's
        lock and this install's lock (by the identity of each lock file)."""
        held = {lock.identity for lock in self._held if lock.pid == os.getpid()}
        for path in (store_path / _STORE_LOCK, _install_lock_path(place)):
            try:
                st = path.lstat()
            except OSError:
                return False
            if _is_link(st) or _identity(st) not in held:
                return False
        return True

    def release(self) -> None:
        while self._held:
            _release_lock(self._held.pop())


# ─── the flavor ──────────────────────────────────────────────────────────────


class _FlavorLike(Protocol):
    """What `guard` reads from a flavor (`install.Flavor`, docs/LAB_PLAN.md §6.1)."""

    @property
    def path(self) -> Path: ...


@dataclass(frozen=True)
class _Place:
    """A validated flavor: resolved paths and the identities they had."""

    install_root: Path
    flavor_dir: Path
    folder: str
    given_root: Path
    version: str | None
    root_id: _Identity
    flavor_id: _Identity


def _require_regular_file(path: Path, what: str) -> None:
    try:
        st = longpath.lstat(path)
    except OSError as exc:
        raise GuardError(f"not a flavor of an install: {what} {path} is missing ({exc})") from exc
    if not stat.S_ISREG(st.st_mode) or _is_link(st):
        raise GuardError(f"not a flavor of an install: {what} {path} is not a regular file")


def _disk_name(root: Path, real: Path) -> str:
    """The flavor folder's name as the install root lists it."""
    names = [p.name for p in longpath.iterdir(root)]
    if real.name in names:
        return real.name
    for name in names:
        if _fold(name) == _fold(real.name) and longpath.samefile(root / name, real):
            return name
    raise GuardError(f"{real} is not listed in {root}")


def _refuse_unreachable(given: Path, path: Path) -> None:
    """§6.10: a change `undo()` could not reverse must not be written.
    `undo()` and restore accept only a local absolute root (item 1,
    2026-09-23), so a flavor named by, or resolving to, anything else (a
    network path, `\\\\?\\UNC\\...` included, or a volume with no drive
    letter, which has no plain spelling) is refused on enter (M13-15)."""
    if not _local_absolute(str(path)):
        named = "is" if path == given else f"resolves to {path}, which is"
        raise GuardError(
            f"the flavor {given} {named} not a local absolute path; undo and restore "
            "could not reach it, so nothing is written there"
        )


def _unsafe_flavor_characters(text: str) -> list[str]:
    """The characters of `text` a flavor path may not hold, each once, as
    `U+XXXX`, in order of first appearance; empty when it holds none."""
    found = dict.fromkeys(m.group() for m in _UNSAFE_FLAVOR_CHARACTER.finditer(text))
    return [f"U+{ord(c):04X}" for c in found]


def _place(path_value: object, version: object) -> _Place:
    """Validate a flavor path the way §6.1 defines a flavor. Raises GuardError."""
    if not isinstance(path_value, str | os.PathLike):
        raise GuardError(f"a flavor needs a path, not {type(path_value).__name__}")
    # A flavor spelled `\\?\C:\...` is taken by its plain spelling (M13-15),
    # so the journal and the pre-write manifest name a root that `undo()` and
    # restore accept; every call below reaches a long path all the same.
    given = longpath.plain(Path(path_value))
    if not given.is_absolute():
        raise GuardError(f"a flavor path must be absolute: {given}")
    if os.name == "nt":
        # Before any lookup, so `\\server\share` is never asked anything. On
        # POSIX the spelling proves nothing (`//x` is the local `/x`): the
        # resolved paths are checked below.
        _refuse_unreachable(given, given)
    try:
        st = longpath.lstat(given)
        if _is_link(st) or not stat.S_ISDIR(st.st_mode):
            raise GuardError(f"the flavor folder {given} is not a directory (links are refused)")
        real = longpath.resolve(given, strict=True)
        root = real.parent
        if root == real:
            raise GuardError(f"the flavor folder {given} has no install root above it")
        _require_regular_file(real / ".flavor.info", ".flavor.info")
        _require_regular_file(root / ".build.info", ".build.info")
        folder = _disk_name(root, real)
        flavor_dir = root / folder
        root_st = longpath.lstat(root)
        flavor_st = longpath.lstat(flavor_dir)
    except (OSError, RuntimeError, ValueError) as exc:
        raise GuardError(f"not a flavor of an install: {given} ({exc})") from exc
    for resolved in (root, flavor_dir):
        _refuse_unreachable(given, resolved)
    # The path that would be journaled, install root included, so a clean
    # link to such a folder is refused too (§6.10 as amended 2026-11-11, (e)).
    unsafe = _unsafe_flavor_characters(str(flavor_dir))
    if unsafe:
        raise GuardError(
            f"the flavor {given} resolves to {str(flavor_dir)!r}, which holds "
            f"{', '.join(unsafe)}: a control or format character; guard refuses such a "
            "flavor before it writes or journals anything"
        )
    if (
        _is_link(flavor_st)
        or not stat.S_ISDIR(flavor_st.st_mode)
        or not stat.S_ISDIR(root_st.st_mode)
    ):
        raise GuardError(f"not a flavor of an install: {given}")
    return _Place(
        install_root=root,
        flavor_dir=flavor_dir,
        folder=folder,
        given_root=given.parent,
        version=version if isinstance(version, str) else None,
        root_id=_identity(root_st),
        flavor_id=_identity(flavor_st),
    )


def _same_dir(a: Path, b: Path) -> bool:
    try:
        return longpath.samefile(a, b)
    except (OSError, ValueError):
        return False


def _store_places(store_path: Path) -> list[Path]:
    """Every place under the store that guard or the snapshot store writes
    into, existing or not: the store itself, its lock file, `journal/`,
    `objects/` (and each object shard already in it), `manifests/` and
    `tmp/`. A link at any of them would carry those writes wherever it
    points."""
    places = [store_path, store_path / _STORE_LOCK, _journal_dir(store_path)]
    for name in ("objects", "manifests", "tmp"):
        places.append(store_path / name)
    objects = store_path / "objects"
    with contextlib.suppress(OSError):
        places.extend(sorted(objects.iterdir()))
    return places


def _overlaps(path: Path, root: Path) -> bool:
    """True when `path` (resolved) and `root` contain one another, by spelling
    or by directory identity along either side's ancestors."""
    if path == root or root in path.parents or path in root.parents:
        return True
    if any(_same_dir(p, root) for p in (path, *path.parents)):
        return True
    return any(_same_dir(p, path) for p in (root, *root.parents))


def _refuse_store_overlap(store_path: Path, place: _Place) -> None:
    """L1: the store is never inside the install and never contains it, no
    directory it writes into is a link that reaches the install, and neither
    the lock files nor `locks/` do (§6.10 amended, item 1). Runs before any
    lock file or lock directory is created."""
    root = place.install_root
    install_lock = _install_lock_path(place)
    for candidate in (*_store_places(store_path), install_lock.parent, install_lock):
        try:
            resolved = candidate.resolve()
        except (OSError, RuntimeError) as exc:
            raise GuardError(f"cannot resolve the store path {candidate}: {exc}") from exc
        if _overlaps(resolved, root):
            raise GuardError(
                f"{candidate} reaches the install ({root}); the store ({store_path}), the "
                "lock files and the install must not contain each other"
            )
    # Not inside any install either, whether or not it is this one (§6.10 as
    # amended 2026-09-23): checked for all four before any of them is made.
    for candidate, what in (
        (store_path, "the store"),
        (store_path / _STORE_LOCK, "the store lock"),
        (install_lock.parent, "the lock directory"),
        (install_lock, "the install lock"),
    ):
        _refuse_inside_any_install(candidate, what)


def _local_absolute(text: str) -> bool:
    """A path read from a journal record or a manifest may be looked up only
    when it is a local absolute path: absolute, not `\\\\` or `//` (a UNC or
    device path), and on Windows with a drive letter. Anything else is
    treated as another install, without a lookup."""
    if not text or "\x00" in text or text.startswith(("\\\\", "//")):
        return False
    if os.name == "nt":
        spelled = PureWindowsPath(text)
        return re.fullmatch(r"[A-Za-z]:", spelled.drive) is not None and bool(spelled.root)
    return text.startswith("/")


def _client_names(flavor_dir: Path) -> list[str]:
    """Executable names in the flavor folder, for `process` (`extra_names`)."""
    names: list[str] = []
    for child in sorted(longpath.iterdir(flavor_dir)):
        folded = child.name.casefold()
        if folded.endswith(".exe"):
            names.append(child.name)
        elif folded.endswith(".app"):
            names.append(child.name[: -len(".app")])
            with contextlib.suppress(OSError):
                names.extend(p.name for p in longpath.iterdir(child / "Contents" / "MacOS"))
    return names


def _refuse_if_client_running(place: _Place) -> None:
    """§6.7 as amended: the default probe, given the install root, the flavor
    folder and the executable names found there. Unknown is running, and so
    is any exception on the way to an answer."""
    try:
        roots = list(dict.fromkeys((place.given_root, place.install_root)))
        state = process.client_state(
            roots, flavor_folders=[place.folder], extra_names=_client_names(place.flavor_dir)
        )
    except Exception as exc:
        raise ClientRunningError(
            f"could not tell whether the client is running ({type(exc).__name__}: {exc}); "
            "treating it as running"
        ) from exc
    if state is not process.ClientState.NOT_RUNNING:
        raise ClientRunningError(f"the game client is {state.value}; close it and try again")


# ─── paths ───────────────────────────────────────────────────────────────────


def _is_executable(name: str) -> bool:
    folded = name.casefold()
    return folded.endswith(_EXECUTABLE_SUFFIXES) or bool(_VERSIONED_SHARED_LIBRARY.search(name))


def _check_rel(
    rel: object, *, directory: bool = False, allow_executable: bool = False
) -> tuple[str, ...]:
    """Hold a flavor-relative path to the allowlist, lexically. Returns its parts.

    A file path is `/`-separated, has at least two parts, starts with an
    allowlist root spelled exactly, contains no executable component and no
    name that means something else on Windows. `directory=True` also accepts
    the allowlist roots themselves (for directories a transaction created).
    `allow_executable=True` skips only the executable rule; it is used to
    find an unchanged entry that restore may leave alone, never to write.
    """
    if not isinstance(rel, str):
        raise PathNotAllowedError(f"a path is a str, not {type(rel).__name__}")
    if rel == "":
        raise PathNotAllowedError("the empty path is the flavor folder itself")
    if rel.startswith("/"):
        raise PathNotAllowedError(f"absolute paths are refused: {rel!r}")
    bad = sorted({c for c in rel if c in _FORBIDDEN_CHARACTERS})
    if bad:
        raise PathNotAllowedError(f"{rel!r} holds characters that are not a plain name: {bad!r}")
    try:
        os.fsencode(rel)
    except UnicodeError as exc:
        raise PathNotAllowedError(f"{rel!r} cannot be a file name here: {exc}") from exc
    parts = tuple(rel.split("/"))
    for part in parts:
        if part in ("", ".", ".."):
            raise PathNotAllowedError(f"{rel!r} is not a plain relative path")
        if part != part.rstrip(". "):
            raise PathNotAllowedError(f"{rel!r}: a name may not end in a dot or a space")
        if part.split(".", 1)[0].rstrip(" ").casefold() in _RESERVED_NAMES:
            raise PathNotAllowedError(f"{rel!r}: {part!r} is a reserved device name on Windows")
        if len(part.encode("utf-8", "surrogateescape")) > _MAX_NAME_BYTES:
            raise PathNotAllowedError(f"{rel!r}: a name is longer than {_MAX_NAME_BYTES} bytes")
        if _is_executable(part) and not allow_executable:
            raise PathNotAllowedError(f"{rel!r} is an executable; guard never writes one")
    if parts[0] not in _ROOTS:
        raise PathNotAllowedError(
            f"{rel!r} is outside the allowlist ({', '.join(r + '/' for r in _ROOTS)})"
        )
    if parts[0] == "Interface" and len(parts) > 1:
        if parts[1] != _ADDONS and _fold(parts[1]) == _fold(_ADDONS):
            raise PathNotAllowedError(f"{rel!r}: spell the addon folder {_ADDONS!r}")
        if parts[1] == _ADDONS and len(parts) < 3 and not directory:
            raise PathNotAllowedError(f"{rel!r} is an allowlist root, not a file")
    if len(parts) < 2 and not directory:
        raise PathNotAllowedError(f"{rel!r} is an allowlist root, not a file")
    return parts


@dataclass(frozen=True)
class _Found:
    """Where a path is on disk, from a walk that followed no link."""

    rel: str
    path: Path
    chain: tuple[tuple[Path, _Identity], ...]
    """Every existing directory from the install root down to the parent."""
    missing: tuple[str, ...]
    """Flavor-relative parent directories that do not exist yet, outermost first."""
    st: os.stat_result | None
    """The target, when it exists."""


def _verify(chain: Iterable[tuple[Path, _Identity]], rel: str) -> None:
    """Each directory is still the one the walk found, and still not a link."""
    for path, expected in chain:
        try:
            st = longpath.lstat(path)
        except OSError as exc:
            raise GuardError(f"{rel}: {path} changed during the transaction ({exc})") from exc
        if _is_link(st) or not stat.S_ISDIR(st.st_mode) or _identity(st) != expected:
            raise GuardError(f"{rel}: {path} changed during the transaction")


def _verify_after(chain: Iterable[tuple[Path, _Identity]], rel: str) -> None:
    """`_verify` after a rename or unlink has already happened."""
    try:
        _verify(chain, rel)
    except GuardError as exc:
        raise _ChangedUnderneathError(f"{exc}; the change may have landed elsewhere") from exc


_ListingKey = tuple[int, int, int, int]


def _listing_key(directory: Path) -> _ListingKey | None:
    """What a memoized listing of `directory` is held to: its (dev, ino,
    mtime_ns, ctime_ns) by `lstat`. None for a link or anything not a
    directory, whose listing is never kept. An `OSError` from the `lstat`
    propagates.

    ctime_ns is part of the key on POSIX only (§18.1 item 6, amended
    2026-11-11): there any change to the directory moves it, an mtime put
    back with `utime` included, and user space cannot set it. On Windows
    `st_ctime_ns` is the creation time, which does not move when the
    listing changes, so the field is held at 0 there and the Windows memo
    is the (dev, ino, mtime_ns) one."""
    st = longpath.lstat(directory)
    if _is_link(st) or not stat.S_ISDIR(st.st_mode):
        return None
    ctime_ns = st.st_ctime_ns if os.name == "posix" else 0
    return (st.st_dev, st.st_ino, st.st_mtime_ns, ctime_ns)


@dataclass
class _Listing:
    """One directory listing, as `longpath.entries` returned it."""

    key: _ListingKey | None
    entries: tuple[os.DirEntry[str], ...]
    names: frozenset[str]
    folded: dict[str, list[str]] | None = None

    def clashes(self, name: str) -> list[str]:
        """The listed names that differ from `name` only by case or Unicode
        form, sorted; folded once per listing, not once per lookup."""
        if self.folded is None:
            folded: dict[str, list[str]] = {}
            for listed in sorted(self.names):
                folded.setdefault(_fold(listed), []).append(listed)
            self.folded = folded
        return [n for n in self.folded.get(_fold(name), ()) if n != name]


class _ListingMemo:
    """§18.1 item 6 (M16-23): one transaction's directory listings.

    A listing is kept under the key (`_listing_key`) read before it was
    listed, and only when the key read again after the listing agrees, so a
    change that lands while or right after a directory is listed is never
    kept under the new key. Every lookup reads the key again and lists again
    when it differs: someone else's file added or removed moves the
    directory's mtime (and, on POSIX, its ctime, even when the mtime is
    put back afterwards), and a directory replaced by another has another
    inode. The transaction's own writes, directory creations, deletes and
    removals forget every directory on their path (`forget`), whatever the
    clock did. A listing that fails is never kept: the error propagates and
    the next lookup lists again. The memo answers only which names a
    directory lists; every target is still `lstat`ed per lookup, and the
    commit-time re-check (`_recheck`, `_verify`) never reads the memo.
    On POSIX, someone else's change within one tick of a coarse directory
    clock (both its mtime and its ctime clock) keeps the key as it was. On
    Windows, where the key holds no change time, a change whose mtime is
    put back keeps the key for the rest of the transaction. That residual
    risk is accepted (the M16-23T graders' docstring, 2026-10-22; §18.1
    item 6, amended 2026-11-11): on either platform it can let a
    case-variant sibling name through or leave a name out of the report,
    never a write outside the allowlist or past a link (each directory on a
    write's path is `lstat`ed and `_verify`ed, never taken from a kept
    listing). A stale entry never leads the walk of what a whole restore
    leaves alone through a link (`entries` holds each directory to one by
    its own `lstat`), and a single swap for a link is refused. A swap in and
    back again within one scan can still return names from outside, as a
    walk without the memo can; they are never written or listed."""

    def __init__(self) -> None:
        self._held: dict[str, _Listing] = {}

    def listing(self, directory: Path) -> _Listing:
        """`directory`'s listing: the kept one when its key still holds,
        else a new one. An `OSError` (the `lstat` or the listing) propagates
        and nothing is kept."""
        where = str(directory)
        key = _listing_key(directory)
        held = self._held.get(where)
        if held is not None and key is not None and held.key == key:
            return held
        self._held.pop(where, None)
        entries = tuple(longpath.entries(directory))
        listing = _Listing(key=key, entries=entries, names=frozenset(e.name for e in entries))
        if key is not None:
            try:
                after = _listing_key(directory)
            except OSError:
                after = None
            if after == key:
                self._held[where] = listing
        return listing

    def entries(self, directory: Path) -> list[os.DirEntry[str]]:
        """`longpath.entries(directory)` through the memo (for `list_tree`).

        `list_tree` descends by the entry type the parent's listing showed,
        and that listing may be a kept one: a subdirectory swapped for a
        link within one tick of the parent's clock still shows as a
        directory there. So `directory` is held to a directory by its own
        `lstat` first and is never listed through a link: a link gives no
        entries (a fresh walk does not descend into one either), and
        anything else that is not a directory, or that stops being one
        while it is listed, raises `NotADirectoryError`, which `list_tree`
        turns into `SnapshotError`."""
        st = longpath.lstat(directory)
        if _is_link(st):
            return []
        if not stat.S_ISDIR(st.st_mode):
            raise NotADirectoryError(errno.ENOTDIR, os.strerror(errno.ENOTDIR), str(directory))
        listing = self.listing(directory)
        if listing.key is None or _listing_key(directory) is None:
            raise NotADirectoryError(
                errno.ENOTDIR, "stopped being a directory while it was listed", str(directory)
            )
        return list(listing.entries)

    def forget(self, place: _Place, parts: Sequence[str]) -> None:
        """Drop the listings of the flavor folder and of every directory
        below it on the way to `parts` (`parts` itself included)."""
        current = place.flavor_dir
        self._held.pop(str(current), None)
        for name in parts:
            current = current / name
            self._held.pop(str(current), None)


def _entry(
    directory: Path, name: str, rel: str, memo: _ListingMemo | None = None
) -> os.stat_result | None:
    """`lstat` of `directory/name`, or None when absent. Refuses a link, a
    name that only matches an existing one by case or Unicode form, and a
    name the file system resolves although the directory does not list it.
    With `memo`, the directory's listing comes from it (§18.1 item 6); the
    `lstat` of the target is made every time."""
    listing: _Listing | None = None
    try:
        if memo is None:
            names = frozenset(p.name for p in longpath.iterdir(directory))
        else:
            listing = memo.listing(directory)
            names = listing.names
    except OSError as exc:
        raise GuardError(f"{rel}: cannot list {directory}: {exc}") from exc
    path = directory / name
    if name not in names:
        clash = (
            sorted(n for n in names if _fold(n) == _fold(name))
            if listing is None
            else listing.clashes(name)
        )
        if clash:
            raise PathNotAllowedError(
                f"{rel}: {name!r} collides with {clash[0]!r} already in {directory}"
            )
        try:
            longpath.lstat(path)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise GuardError(f"{rel}: cannot inspect {path}: {exc}") from exc
        raise PathNotAllowedError(f"{rel}: {path} resolves to a file listed under another name")
    try:
        st = longpath.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise GuardError(f"{rel}: cannot inspect {path}: {exc}") from exc
    if _is_link(st):
        raise PathNotAllowedError(f"{rel}: {path} is a link; guard never follows one")
    return st


def _look(
    place: _Place,
    parts: Sequence[str],
    *,
    want_dir: bool = False,
    memo: _ListingMemo | None = None,
) -> _Found:
    """Walk `parts` below the flavor folder, following nothing. With `memo`,
    directory listings come from the transaction's memo."""
    rel = "/".join(parts)
    chain: list[tuple[Path, _Identity]] = [
        (place.install_root, place.root_id),
        (place.flavor_dir, place.flavor_id),
    ]
    _verify(chain, rel)
    current = place.flavor_dir
    missing: list[str] = []
    for depth, name in enumerate(parts[:-1], start=1):
        current = current / name
        if missing:
            missing.append("/".join(parts[:depth]))
            continue
        st = _entry(current.parent, name, rel, memo)
        if st is None:
            missing.append("/".join(parts[:depth]))
        elif stat.S_ISDIR(st.st_mode):
            chain.append((current, _identity(st)))
        else:
            raise PathNotAllowedError(f"{rel}: {'/'.join(parts[:depth])} is not a directory")
    target = current / parts[-1]
    st = None if missing else _entry(current, parts[-1], rel, memo)
    if st is not None:
        if want_dir and not stat.S_ISDIR(st.st_mode):
            raise PathNotAllowedError(f"{rel} is not a directory")
        if not want_dir and not stat.S_ISREG(st.st_mode):
            kind = "a directory" if stat.S_ISDIR(st.st_mode) else "not a regular file"
            raise PathNotAllowedError(f"{rel} is {kind}; the gate writes files")
    return _Found(rel=rel, path=target, chain=tuple(chain), missing=tuple(missing), st=st)


def _read(found: _Found) -> bytes | None:
    """The target's bytes, read through a descriptor that is checked to be the
    file the walk found; None when it does not exist."""
    if found.st is None:
        return None
    # Opened without blocking, adopting a terminal or following a link, and
    # held by fstat to the regular file the walk found before a byte is read
    # (M11-11): a FIFO swapped in never blocks the gate while it holds its locks.
    try:
        return _snapshots.read_regular_file(found.path, expect=found.st)
    except _snapshots.UnsafeReadError as exc:
        raise GuardError(f"{found.rel} changed while it was being read: {exc}") from exc
    except OSError as exc:
        raise GuardError(f"cannot read {found.rel}: {exc}") from exc


def _same_state(a: os.stat_result | None, b: os.stat_result | None) -> bool:
    if a is None or b is None:
        return a is b
    return (_identity(a), a.st_size, a.st_mtime_ns) == (_identity(b), b.st_size, b.st_mtime_ns)


def _modes(rule: _ModeRule, current: os.stat_result | None) -> tuple[int, int | None]:
    """(mode to create the temp file with, mode to fchmod it to or None)."""
    kind, recorded = rule
    if current is None:
        if kind == "keep":
            return 0o666, None  # a new file, as the umask says
        if kind == "exact":
            return 0o600, recorded & 0o777
        return recorded & 0o666, None  # recreated: recorded bits, less umask, never exec
    now = stat.S_IMODE(current.st_mode) & 0o777
    if kind == "keep":
        return 0o600, now
    if kind == "exact":
        return 0o600, recorded & 0o777
    return 0o600, recorded & now


def _temp_name() -> str:
    """A fresh temp-file name: `.wowlab-<32 lowercase hex>.tmp` (`_TEMP_NAME`)."""
    return f"{_TEMP_PREFIX}{uuid.uuid4().hex}.tmp"


def _changed(rel: str, why: str) -> ChangedSinceSnapshotError:
    return ChangedSinceSnapshotError(
        f"{rel} {why}; nothing was written for it and this transaction cannot commit. "
        "Retry the transaction: it will read the file as it is now"
    )


def _stat_or_none(path: Path, rel: str) -> os.stat_result | None:
    try:
        return longpath.lstat(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise GuardError(f"cannot inspect {rel}: {exc}") from exc


def _recheck(
    found: _Found, chain: Sequence[tuple[Path, _Identity]], expect_hash: str | None
) -> None:
    """Item 3, just before a replace or unlink: the target still holds the
    hash guard last read or wrote there (for a create: it is still absent),
    the directory chain is unchanged, and, as the last step, `lstat` shows the
    identity, size and mtime the walk found."""
    rel = found.rel
    now = _stat_or_none(found.path, rel)
    if expect_hash is None:
        if now is not None:
            raise _changed(rel, "appeared after guard found it absent")
    else:
        if now is None:
            raise _changed(rel, "was removed after guard read it")
        if _is_link(now) or not stat.S_ISREG(now.st_mode):
            raise _changed(rel, "is no longer a regular file")
        data = _read(dataclasses.replace(found, st=now))
        if data is None or _sha(data) != expect_hash:
            raise _changed(rel, "changed after guard read it")
    _verify(chain, rel)
    if not _same_state(_stat_or_none(found.path, rel), found.st):
        raise _changed(rel, "was replaced or touched after guard read it")


def _replace(
    found: _Found,
    chain: Sequence[tuple[Path, _Identity]],
    data: bytes,
    rule: _ModeRule,
    tmp_name: str,
    expect_hash: str | None,
) -> None:
    """Temp file `tmp_name` (already journaled) in the same directory, fsync,
    re-check, atomic replace. A create on Windows uses `os.rename`, which
    never replaces: a file that appeared after the re-check is refused."""
    rel = found.rel
    create_mode, chmod_to = _modes(rule, found.st)
    tmp = found.path.parent / tmp_name
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NOINHERIT", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    _verify(chain, rel)
    try:
        with longpath.plain_errors():
            fd = os.open(longpath.extended(tmp), flags, create_mode)
    except OSError as exc:
        raise GuardError(f"cannot write {rel}: {exc}") from exc
    replaced = False
    try:
        try:
            opened = os.fstat(fd)
            # Where the temp file really is: a parent swapped for a link
            # between the check and the open shows here.
            _verify(chain, rel)
            if _identity(longpath.lstat(tmp)) != _identity(opened):
                raise GuardError(f"{rel}: the temp file is not where it was created")
            _write_all(fd, data)
            if chmod_to is not None and os.name == "posix":
                os.fchmod(fd, chmod_to)
            os.fsync(fd)
        finally:
            os.close(fd)
        _recheck(found, chain, expect_hash)
        # Both names by their extended-length spelling past the plain limit
        # (M13-15): the temp name is longer than the target's, so it can be
        # the one past it.
        source, target = longpath.xpath(tmp), longpath.xpath(found.path)
        with longpath.plain_errors():
            if found.st is None and os.name == "nt":
                try:
                    source.rename(target)  # os.rename: never replaces on Windows
                except FileExistsError as exc:
                    raise _changed(rel, "appeared after guard found it absent") from exc
            else:
                source.replace(target)
        replaced = True
        _verify_after(chain, rel)
    except OSError as exc:
        raise GuardError(f"cannot write {rel}: {exc}") from exc
    finally:
        if not replaced:
            with contextlib.suppress(OSError):
                longpath.xpath(tmp).unlink()
    _fsync_dir(found.path.parent)


def _mutate(
    place: _Place,
    parts: Sequence[str],
    data: bytes | None,
    rule: _ModeRule,
    expect: _Found,
    created: list[str],
    *,
    expect_hash: str | None,
    tmp_name: str | None,
    memo: _ListingMemo | None = None,
) -> None:
    """Put `data` at `parts` (None deletes), after walking the path again and
    checking the target is still what `expect` found and still hashes to
    `expect_hash`. A write goes through the temp file `tmp_name`, which the
    caller has already journaled. Directories made on the way are appended
    to `created` as they are made. Whatever happens, `memo` forgets every
    directory on the path afterwards (the transaction's own write)."""
    if _check_rel("/".join(parts)) != tuple(parts):
        raise PathNotAllowedError(f"{'/'.join(parts)!r} is not a path the gate writes")
    try:
        _mutate_walked(
            place,
            parts,
            data,
            rule,
            expect,
            created,
            expect_hash=expect_hash,
            tmp_name=tmp_name,
            memo=memo,
        )
    finally:
        if memo is not None:
            memo.forget(place, parts[:-1])


def _mutate_walked(
    place: _Place,
    parts: Sequence[str],
    data: bytes | None,
    rule: _ModeRule,
    expect: _Found,
    created: list[str],
    *,
    expect_hash: str | None,
    tmp_name: str | None,
    memo: _ListingMemo | None,
) -> None:
    """`_mutate` after its lexical check; see there."""
    found = _look(place, parts, memo=memo)
    rel = found.rel
    if not _same_state(found.st, expect.st):
        raise _changed(rel, "changed between guard's read and its write")
    if data is None:
        if found.st is None:
            return
        _recheck(found, found.chain, expect_hash)
        try:
            with longpath.plain_errors():
                longpath.xpath(found.path).unlink()
        except OSError as exc:
            raise GuardError(f"cannot delete {rel}: {exc}") from exc
        _verify_after(found.chain, rel)
        _fsync_dir(found.path.parent)
        return
    chain = list(found.chain)
    for rel_dir in found.missing:
        directory = place.flavor_dir.joinpath(*rel_dir.split("/"))
        _verify(chain, rel)
        try:
            with longpath.plain_errors():
                longpath.xpath(directory).mkdir()
            st = longpath.lstat(directory)
        except OSError as exc:
            raise GuardError(f"cannot create {rel_dir} for {rel}: {exc}") from exc
        created.append(rel_dir)
        if _is_link(st) or not stat.S_ISDIR(st.st_mode):
            raise GuardError(f"{rel}: {rel_dir} changed as it was created")
        chain.append((directory, _identity(st)))
    if tmp_name is None:
        raise GuardError(f"{rel}: a write needs a journaled temp-file name")
    _replace(found, chain, data, rule, tmp_name, expect_hash)


def _remove_dir(place: _Place, rel_dir: str, memo: _ListingMemo | None = None) -> None:
    """Remove a directory this gate created, if it is still there. Only an
    empty directory is removed; anything else raises GuardError. `memo`
    forgets every directory on the path afterwards, the removed one too."""
    parts = _check_rel(rel_dir, directory=True)
    try:
        found = _look(place, parts, want_dir=True, memo=memo)
        if found.st is None:
            return
        _verify(found.chain, rel_dir)
        try:
            with longpath.plain_errors():
                longpath.xpath(found.path).rmdir()
        except OSError as exc:
            raise GuardError(f"cannot remove {rel_dir}: {exc}") from exc
    finally:
        if memo is not None:
            memo.forget(place, parts)


# ─── the transaction ─────────────────────────────────────────────────────────


class _Transaction:
    """What `transaction()` returns. Dead after exit."""

    __slots__ = (
        "_before",
        "_broken",
        "_cleanup_finished",
        "_created",
        "_dry_run",
        "_flavor",
        "_given_locks",
        "_held_back",
        "_journal",
        "_journal_read",
        "_label",
        "_last",
        "_left_alone",
        "_listings",
        "_order",
        "_overlay",
        "_own_locks",
        "_paths_left",
        "_pid",
        "_place",
        "_plan",
        "_planned_dirs",
        "_pre_entries",
        "_record",
        "_refused",
        "_status",
        "_store_path",
        "_temps",
        "_temps_left",
        "_temps_removed",
        "_undoes",
        "_undone_as",
    )

    def __init__(
        self,
        flavor: object,
        *,
        label: str,
        store_path: Path,
        dry_run: bool,
        place: _Place | None = None,
        locks: _Locks | None = None,
        undoes: str | None = None,
        undone_as: tuple[str, str] | None = None,
    ) -> None:
        self._flavor = flavor
        # The record this one undoes (`undo()` only; 2026-11-11 (a1)).
        self._undoes = undoes
        # `undo()` only: the install root and flavor path the record undone
        # journaled, kept when they are not spelled as this record's place.
        self._undone_as = undone_as
        self._label = label
        self._store_path = store_path
        self._dry_run = dry_run
        self._place = place
        # Locks the caller already holds for this store and install (`undo()`);
        # without them the transaction takes its own on enter.
        self._given_locks = locks
        # The process that opened it: a forked child neither writes, commits
        # nor unlocks through it.
        self._pid = os.getpid()
        self._own_locks: _Locks | None = None
        self._status: Literal["new", "open", "closed"] = "new"
        self._record: _JournalRecord | None = None
        self._order: list[str] = []
        self._journal: dict[str, tuple[str | None, str | None]] = {}
        # First-touch state of each journaled path: its hash (None: absent),
        # its mode, and its size (0 when absent; caps the store's inflation
        # of that object on rollback, M11-15).
        self._before: dict[str, tuple[str | None, int, int]] = {}
        # Guard's own record of each journaled path (item 3 as clarified): the
        # hash of its last write there that landed, else the hash read at its
        # first touch. Two hashes when a mutation's outcome is unknown.
        self._last: dict[str, tuple[str | None, ...]] = {}
        # Paths whose only operation was refused, with what guard read there.
        self._refused: dict[str, str | None] = {}
        # What the rollback left as it is (M16-84): set once, at exit.
        self._paths_left: tuple[str, ...] = ()
        # The pre-write snapshot's entries: flavor-relative path to (kind, hash).
        self._pre_entries: dict[str, tuple[str, str | None]] = {}
        self._created: list[str] = []
        self._planned_dirs: list[str] = []
        self._plan: dict[str, PlanItem] = {}
        # What the last whole restore leaves alone (M16-11); never in the plan.
        self._left_alone: tuple[str, ...] = ()
        self._overlay: dict[str, bytes | None] = {}
        # Directory listings, this transaction's only (§18.1 item 6, M16-23).
        self._listings = _ListingMemo()
        self._broken: str | None = None
        self._temps: list[str] = []
        self._temps_removed: list[str] = []
        self._temps_left: list[str] = []
        self._cleanup_finished = False
        # The journal as read on enter, or by the first restore of a dry run:
        # a whole restore never writes a temp its records name (M16-87).
        self._journal_read: list[_JournalRecord] | None = None
        # What a whole restore of the last snapshot `restore` read holds back.
        self._held_back: tuple[str, ...] = ()

    # -- public surface ----------------------------------------------------

    @property
    def plan(self) -> tuple[PlanItem, ...]:
        """Every path changed so far (in a dry run: that would be changed),
        once each, with its first `before` and its last `after`."""
        return tuple(self._plan.values())

    @property
    def left_alone(self) -> tuple[str, ...]:
        """The files a whole restore leaves alone: every regular file now
        under one of the snapshot's subtrees, outside its excluded paths, that
        the snapshot does not hold (added since it was taken). Flavor-relative,
        `/`-separated, sorted, once each. A whole restore never writes or
        deletes them, and they are not in `plan`. Empty until a whole restore
        fills it; a restore by name, a write or a delete leaves it as it is.
        The listing reads directory entries and `lstat` only: it opens no
        file and follows no link, and a FIFO is never listed."""
        return self._left_alone

    @property
    def held_back(self) -> tuple[str, ...]:
        """The entries of the snapshot the last `restore` call read that a
        whole restore of it leaves out (§6.10 as amended 2026-12-01, M16-87):
        each named like a guard temp (`.wowlab-<32 hex>.tmp`) at a path a
        record of this flavor, or with `into` of the snapshot's own flavor,
        names in `temps`, `temps_removed` or `temps_left`. Flavor-relative as
        this flavor spells them, sorted, once each. Set by every `restore`
        call, whatever its `paths`, so a caller restoring a whole snapshot
        by name can leave them out; a restore by name writes what it is
        named. Empty before the first `restore`."""
        return self._held_back

    def write(self, rel_path: str, data: bytes) -> None:
        """Replace or create the file at `rel_path` (relative to the flavor
        folder, `/`-separated) with `data`. Missing parent directories inside
        the allowlist are created."""
        self._alive()
        parts = _check_rel(rel_path)
        if not isinstance(data, bytes | bytearray | memoryview):
            raise TypeError(f"data is bytes, not {type(data).__name__}")
        self._apply(rel_path, parts, bytes(data), ("keep", 0))

    def delete(self, rel_path: str) -> None:
        """Delete the file at `rel_path`."""
        self._alive()
        parts = _check_rel(rel_path)
        self._apply(rel_path, parts, None, ("keep", 0))

    def restore(
        self,
        snapshot_id: str,
        paths: Iterable[str] | None = None,
        *,
        into: Target | None = None,
    ) -> tuple[tuple[str, str], ...]:
        """Put back the files of a snapshot of this flavor: every file it holds,
        or only `paths` (a named path the snapshot's subtrees cover but that it
        does not hold is deleted). Every entry is checked against the gate
        and the disk before anything is written, so a refused entry leaves
        nothing behind. With `paths=None` any entry the gate refuses stops the
        whole restore, even an unchanged one; an unchanged link is the one
        exception, since leaving it needs no write. With `paths=None` the
        entries in `held_back` are left out: named like a guard temp, at a
        path a record of this flavor (with `into`, also of the snapshot's
        flavor) names as a temp (§6.10 as amended 2026-11-30 and 2026-12-01,
        M16-87).
        A failure after a path has changed makes the transaction roll back
        on exit.

        A snapshot of another flavor folder or another install root restores
        only with `into`, a `Target` naming this transaction's own flavor
        (§6.10 as amended 2026-10-22): every path it holds is mapped by its
        path relative to its flavor folder, and account folders under
        `WTF/Account/` as `Target.accounts` maps them (with no mapping, only
        when the snapshot and this flavor hold exactly one each). `paths`
        are spelled as the snapshot spells them. Returns the account folders
        mapped, as (the snapshot's, this flavor's) pairs; empty without
        `into` or when the snapshot holds no account folder."""
        self._alive()
        if not isinstance(snapshot_id, str):
            raise GuardError(f"a snapshot id is a str, not {type(snapshot_id).__name__}")
        self._held_back = ()
        store = SnapshotStore(self._store_path)
        try:
            manifest = store.show(snapshot_id)
        except SnapshotError as exc:
            raise GuardError(f"cannot read snapshot {snapshot_id!r}: {exc}") from exc
        assert self._place is not None
        place = self._place
        mapping: dict[str, str] = {}
        if into is None:
            _refuse_foreign_snapshot(manifest, place, hint=_INTO_HINT)
            prefix = place.folder + "/"
        else:
            prefix = _into_prefix(manifest, into, place)
            touched: set[str] | None = None
            if paths is not None:
                if isinstance(paths, str | bytes):
                    raise GuardError("paths is an iterable of paths, not a single string")
                paths = list(paths)
                touched = {
                    name
                    for rel in paths
                    if isinstance(rel, str) and (name := _account_of(rel.split("/"))) is not None
                }
            mapping = _account_mapping(manifest, prefix, into, place, touched=touched)
        wanted: list[tuple[str, Entry | None]] = []
        held_back = self._held_back_of(manifest, prefix, mapping, place, source=into is not None)
        self._held_back = tuple(sorted(held_back))
        covered: set[str] = set()
        if paths is None:
            for entry in manifest.entries:
                if not entry.path.startswith(prefix):
                    raise PathNotAllowedError(
                        f"snapshot {manifest.id} holds {entry.path!r}, which is not in this flavor"
                    )
                rel = _mapped(entry.path.removeprefix(prefix), mapping)
                covered.add(rel)
                # A temp the journal names is never brought back: no later
                # cleanup would consider it again (§6.10 as amended
                # 2026-11-30 and 2026-12-01, M16-87). The snapshot keeps it.
                if rel not in held_back:
                    wanted.append((rel, entry))
        else:
            if isinstance(paths, str | bytes):
                raise GuardError("paths is an iterable of paths, not a single string")
            for rel in paths:
                _check_rel(rel)
                if into is not None:
                    _refuse_target_spelling(rel, manifest, prefix, mapping, place)
                named = manifest.entry(prefix + rel)
                if named is None and not _covers(manifest, prefix + rel):
                    raise GuardError(f"{rel!r} is not in snapshot {manifest.id}")
                wanted.append((_mapped(rel, mapping), named))
        ops = self._restore_ops(store, manifest, wanted, named=paths is not None)
        left_alone = (
            None
            if paths is not None
            else self._added_since(store, manifest, prefix, mapping, covered)
        )
        self._run_all(store, ops)
        if left_alone is not None:
            self._left_alone = left_alone
        return tuple(sorted(mapping.items()))

    # -- context manager ---------------------------------------------------

    def __enter__(self) -> _Transaction:
        if self._status != "new":
            raise GuardError("a transaction is entered once")
        self._status = "closed"  # until the gate below has let it open
        place = self._place
        if place is None:
            place = _place(
                getattr(self._flavor, "path", None), getattr(self._flavor, "version", None)
            )
        _refuse_store_overlap(self._store_path, place)
        own: _Locks | None = None
        try:
            if self._given_locks is None:
                own = _Locks()
                own.take_store(self._store_path, create=True)
                own.take_install(place)
            elif not self._given_locks.cover(self._store_path, place):
                raise GuardError(
                    "the locks handed to this transaction are not this store's and this "
                    "install's; guard never proceeds unlocked"
                )
            _refuse_if_client_running(place)
            self._place = place
            if not self._dry_run:
                self._open_record(place)
        except BaseException:
            if own is not None:
                own.release()
            raise
        self._own_locks = own
        self._status = "open"
        return self

    def _open_record(self, place: _Place) -> None:
        """Journal record, leftover cleanup and pre-write snapshot.

        With leftovers to consider, the record comes first (each removal is
        journaled in it and fsynced before its unlink), naming no snapshot;
        the cleanup runs; then the snapshot is taken, so it holds no removed
        leftover, and the record is rewritten to name it (§6.10 as amended
        2026-11-11, (a)). Killed before that, the record stays `open` and
        names no snapshot: the change touched no player file, and `undo()`
        closes it without restoring anything. With nothing to consider, the
        snapshot is taken first and the record written once, naming it."""
        # Read under the store lock, so no other writer's record can appear
        # before this one is written.
        candidates = self._temp_candidates(place)
        # With nothing to consider the cleanup is finished as the record is.
        self._cleanup_finished = not candidates
        record = _JournalRecord(
            format=_JOURNAL_FORMAT,
            id=_next_record_id(self._store_path),
            created_at=_now(),
            label=self._label,
            snapshot_id="",
            install_root=str(place.install_root),
            flavor_path=str(place.flavor_dir),
            flavor_version=place.version,
            state="open",
            paths=(),
            created_dirs=(),
            note=None,
            cleanup_finished=self._cleanup_finished,
        )
        if self._undoes is not None:
            # Only an undo's record has the key: never null (2026-11-11 (a1)).
            record = record.model_copy(update={"undoes": self._undoes})
            if self._undone_as is not None and not _same_flavor(
                record.model_copy(
                    update={"install_root": self._undone_as[0], "flavor_path": self._undone_as[1]}
                ),
                record,
            ):
                # Written only when the spellings differ (a moved install).
                record = record.model_copy(update={"undone_as": self._undone_as})
        if candidates:
            self._record = record
            _write_record(self._store_path, self._record)
            self._clean_up(place, candidates)
            try:
                manifest = self._pre_write_snapshot(place)
            except GuardError as exc:
                # Nothing was written but the cleanup, which is journaled:
                # the record is closed, so it is not left `open`.
                try:
                    self._journal_write("rolled_back", str(exc))
                except GuardError:
                    _log.exception("could not close the record of %r", self._label)
                raise
            self._record = self._record.model_copy(update={"snapshot_id": manifest.id})
            self._journal_write("open")
            return
        manifest = self._pre_write_snapshot(place)
        self._record = record.model_copy(update={"snapshot_id": manifest.id})
        _write_record(self._store_path, self._record)

    def _pre_write_snapshot(self, place: _Place) -> Manifest:
        """Take the pre-write snapshot and keep its entries for the checks
        each operation makes against it."""
        store = SnapshotStore(self._store_path)
        try:
            manifest = store.create(
                place.install_root,
                [f"{place.folder}/{root}" for root in _ROOTS],
                label=f"guard pre-write: {self._label}",
                kind="pre-write",
                flavor_folder=place.folder,
                flavor_version=place.version,
                client_running=False,
            )
        except SnapshotError as exc:
            raise GuardError(f"the pre-write snapshot failed; nothing was written: {exc}") from exc
        prefix = place.folder + "/"
        self._pre_entries = {
            e.path.removeprefix(prefix): (e.kind, e.sha256)
            for e in manifest.entries
            if e.path.startswith(prefix)
        }
        return manifest

    def _temp_candidates(self, place: _Place) -> list[str]:
        """The temp paths item 2 considers: those named by this flavor's
        records (by identity) from the most recent one whose cleanup finished,
        that one included. A journal that cannot be read in full raises
        `GuardError` here, under the locks and before the pre-write snapshot:
        a change `undo()` could not reverse is not written (§6.10 as amended
        2026-09-23)."""
        try:
            records = _load_journal(self._store_path)
        except GuardError as exc:
            raise GuardError(f"{exc}; nothing was written or journaled") from exc
        self._journal_read = records
        mine = [r for r in records if _record_is_of(r, place)]
        start = max((i for i, r in enumerate(mine) if r.cleanup_finished), default=0)
        return list(dict.fromkeys(p for r in mine[start:] for p in (*r.temps, *r.temps_left)))

    def _journal_records(self) -> list[_JournalRecord]:
        """The journal, as read on enter with the leftover candidates; a dry
        run, which skips that, reads it here, under the same locks. A dry run
        whose journal cannot be read in full plans as if no record named a
        temp: it writes nothing, `doctor` offers it when a record is damaged
        (M16-109), and the commit it plans would be refused on enter."""
        if self._journal_read is None:
            try:
                self._journal_read = _load_journal(self._store_path)
            except GuardError:
                if not self._dry_run:  # unreachable: enter read it
                    raise
                self._journal_read = []
        return self._journal_read

    def _held_back_of(
        self,
        manifest: Manifest,
        prefix: str,
        mapping: dict[str, str],
        place: _Place,
        *,
        source: bool,
    ) -> set[str]:
        """The entries a whole restore of `manifest` leaves out (`held_back`),
        mapped into this flavor. An entry is held back when its last component
        is named like a guard temp and its path, as the snapshot spells it or
        as mapped here, is a temp path a record of this flavor names, or with
        `into` (`source`) one of the snapshot's own flavor names. Judged by
        the journal and the name together, never by the name alone (§6.10 as
        amended 2026-12-01, M16-87)."""
        records = self._journal_records()
        temps = _temps_named(r for r in records if _record_is_of(r, place))
        if source:
            temps |= _temps_named(r for r in records if _record_is_of_snapshot(r, manifest))
        held: set[str] = set()
        if not temps:
            return held
        for entry in manifest.entries:
            if not entry.path.startswith(prefix):
                continue  # a whole restore refuses it; a named one never names it
            own = entry.path.removeprefix(prefix)
            if not _TEMP_NAME.fullmatch(own.rsplit("/", 1)[-1]):
                continue
            rel = _mapped(own, mapping)
            if own in temps or rel in temps:
                held.add(rel)
        return held

    def _clean_up(self, place: _Place, candidates: Sequence[str]) -> None:
        """Remove the leftover temp files `candidates` name (item 2). Nothing
        here stops the transaction except a journal that cannot be written."""
        for rel in candidates:
            if not _TEMP_NAME.fullmatch(rel.rsplit("/", 1)[-1]):
                self._temps_left.append(rel)
                continue
            try:
                parts = _check_rel(rel)
            except PathNotAllowedError:
                self._temps_left.append(rel)  # never looked up
                continue
            try:
                found = _look(place, parts)
            except GuardError:
                self._temps_left.append(rel)  # a link, a directory, a collision...
                continue
            if found.st is None:
                continue  # absent: someone else removed it, or its directory
            self._temps_removed.append(rel)
            self._journal_write("open")  # durable before the unlink
            try:
                _verify(found.chain, rel)
                now = _stat_or_none(found.path, rel)
                if (
                    now is None
                    or _is_link(now)
                    or not stat.S_ISREG(now.st_mode)
                    or not _same_state(now, found.st)
                ):
                    raise GuardError(f"{rel} changed before its removal")
                try:
                    with longpath.plain_errors():
                        longpath.xpath(found.path).unlink()
                except OSError as exc:
                    raise GuardError(f"cannot remove {rel}: {exc}") from exc
                _verify_after(found.chain, rel)
            except GuardError as exc:
                _log.warning("leftover temp file left in place: %s", exc)
                self._temps_removed.remove(rel)
                self._temps_left.append(rel)
                self._journal_write("open")
                continue
            _fsync_dir(found.path.parent)
        self._cleanup_finished = True
        self._journal_write("open")

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> Literal[False]:
        if self._status != "open":
            return False
        self._status = "closed"
        try:
            if os.getpid() != self._pid:
                # A forked child unwinding the parent's `with`: the record and
                # the locks are the parent's. Touch neither disk nor journal.
                raise GuardError(
                    "this transaction belongs to process "
                    f"{self._pid}; a forked child cannot commit or roll it back"
                )
            return self._close(exc)
        finally:
            if self._own_locks is not None:
                self._own_locks.release()
                self._own_locks = None

    def _close(self, exc: BaseException | None) -> Literal[False]:
        if self._dry_run:
            return False
        if exc is None and self._broken is None:
            self._journal_write("committed")
            return False
        problems, left = self._rollback()
        self._paths_left = tuple(dict.fromkeys(left))
        state: _State = "rollback_incomplete" if problems else "rolled_back"
        note = "; ".join(problems) if problems else None
        if problems:
            _log.error("rollback of %r did not finish: %s", self._label, note)
        try:
            self._journal_write(state, note)
        except Exception:
            if exc is None:
                raise
            _log.exception("could not record the rollback of %r", self._label)
        if exc is not None:
            if problems:
                exc.add_note(f"wowlab guard: the rollback did not finish: {note}")
            return False
        raise GuardError(
            f"{self._broken}; the transaction was rolled back"
            + (f", but not completely: {note}" if problems else "")
        )

    # -- internals ---------------------------------------------------------

    def _alive(self) -> None:
        """The transaction takes operations: open, and not broken. A broken
        one (a refused or half-done change) touches nothing more."""
        if self._status != "open":
            raise GuardError("this transaction is not open")
        if os.getpid() != self._pid:
            raise GuardError(f"this transaction belongs to process {self._pid}, not this one")
        if self._broken is not None:
            raise GuardError(
                f"this transaction can only roll back ({self._broken}); nothing more is written"
            )

    def _journal_write(self, state: _State, note: str | None = None) -> None:
        assert self._record is not None
        self._record = self._record.model_copy(
            update={
                "state": state,
                "note": note,
                "paths": tuple(
                    _JournalPath(
                        path=rel, before=self._journal[rel][0], after=self._journal[rel][1]
                    )
                    for rel in self._order
                ),
                "created_dirs": tuple(self._planned_dirs),
                "temps": tuple(self._temps),
                "temps_removed": tuple(self._temps_removed),
                "temps_left": tuple(self._temps_left),
                "cleanup_finished": self._cleanup_finished,
                "paths_refused": tuple(self._refused),
                "paths_left": self._paths_left if state == "rollback_incomplete" else (),
            }
        )
        _write_record(self._store_path, self._record)

    def _new_temp(self, parts: Sequence[str]) -> str:
        """Name a temp file beside `parts` and add it to what the next journal
        write records (item 2: journaled and fsynced before it exists)."""
        name = _temp_name()
        self._temps.append("/".join((*parts[:-1], name)))
        return name

    def _matches_snapshot(self, rel: str, digest: str | None) -> bool:
        """The disk (`digest`, None for absent) agrees with the pre-write
        snapshot's entry for `rel`: the same content in a regular file, or
        absent on both sides."""
        entry = self._pre_entries.get(rel)
        if digest is None:
            return entry is None
        return entry == ("file", digest)

    def _refuse(self, rel: str, read: str | None, *, first: bool, why: str) -> NoReturn:
        """Item 3: refuse `rel` before anything is written for it."""
        error = _changed(rel, why)
        if first:
            self._refused[rel] = read
        self._broken = str(error)
        raise error

    def _unjournal(self, rel: str, previous: tuple[str | None, str | None] | None) -> None:
        """A change refused after the write-ahead journal named it: nothing
        landed. The path's first operation is taken out of the record (so
        `undo()` leaves it alone); a later one goes back to its previous
        `after`."""
        if previous is None:
            read = self._before[rel][0]
            self._order.remove(rel)
            del self._journal[rel], self._before[rel], self._last[rel]
            self._refused[rel] = read
        else:
            self._journal[rel] = previous
        with contextlib.suppress(GuardError):
            self._journal_write("open")

    def _current(self, rel: str, parts: Sequence[str]) -> bytes | None:
        """What the path holds now (in a dry run, after the planned changes)."""
        if self._dry_run and rel in self._overlay:
            return self._overlay[rel]
        assert self._place is not None
        return _read(_look(self._place, parts, memo=self._listings))

    def _note_plan(
        self, rel: str, before: str | None, after: str | None, data: bytes | None
    ) -> None:
        size = None if data is None else len(data)
        first = self._plan.get(rel)
        self._plan[rel] = PlanItem(
            path=rel, before=before if first is None else first.before, after=after, size=size
        )

    def _apply(self, rel: str, parts: Sequence[str], data: bytes | None, rule: _ModeRule) -> None:
        """One journaled change: `data` at `rel`, or a delete when it is None."""
        assert self._place is not None
        after = None if data is None else _sha(data)
        if self._dry_run:
            current = self._current(rel, parts)
            if data is None and current is None:
                raise GuardError(f"{rel} does not exist")
            self._note_plan(rel, None if current is None else _sha(current), after, data)
            self._overlay[rel] = data
            return
        found = _look(self._place, parts, memo=self._listings)
        current = _read(found)
        mode = 0 if found.st is None else stat.S_IMODE(found.st.st_mode)
        before = None if current is None else _sha(current)
        previous = self._journal.get(rel)
        # Item 3: the disk must be what guard expects there. At the first
        # touch that is the pre-write snapshot, so rollback and undo only ever
        # need bytes the snapshot holds; later, guard's own record of the path.
        if previous is None:
            if not self._matches_snapshot(rel, before):
                self._refuse(rel, before, first=True, why="changed after the pre-write snapshot")
        elif before not in self._last[rel]:
            self._refuse(
                rel, before, first=False, why="changed after this transaction last read or wrote it"
            )
        if data is None and current is None:
            raise GuardError(f"{rel} does not exist")
        if previous is None:
            self._order.append(rel)
            self._before[rel] = (before, mode, 0 if current is None else len(current))
            self._journal[rel] = (before, after)
            self._last[rel] = (before,)
        else:
            self._journal[rel] = (previous[0], after)
        self._planned_dirs.extend(d for d in found.missing if d not in self._planned_dirs)
        tmp_name = None if data is None else self._new_temp(parts)
        try:
            # Write-ahead: the path, its `before` and the temp file's name are
            # durable before anything in the install changes.
            self._journal_write("open")
            _mutate(
                self._place,
                parts,
                data,
                rule,
                found,
                self._created,
                expect_hash=before,
                tmp_name=tmp_name,
                memo=self._listings,
            )
        except _ChangedUnderneathError as exc:
            # The change happened, but maybe not where it was meant to: the
            # record keeps it, and the transaction can only roll back.
            self._broken = str(exc)
            self._last[rel] = (before, after)
            raise
        except ChangedSinceSnapshotError as exc:
            self._unjournal(rel, previous)
            self._broken = str(exc)
            raise
        except Exception:
            # The path did not change: the record says so again.
            self._journal[rel] = (
                self._journal[rel][0],
                before if previous is None else previous[1],
            )
            with contextlib.suppress(GuardError):
                self._journal_write("open")
            raise
        except BaseException as exc:
            # Interrupted inside the mutation: it may or may not have landed,
            # and a caller that catches this must not commit a guessed `after`.
            self._last[rel] = (before, after)
            self._broken = f"{rel}: interrupted while it changed ({type(exc).__name__})"
            raise
        self._last[rel] = (after,)
        self._note_plan(rel, before, after, data)

    def _restore_ops(
        self,
        store: SnapshotStore,
        manifest: Manifest,
        wanted: Sequence[tuple[str, Entry | None]],
        *,
        named: bool,
    ) -> list[_Op]:
        """Check every entry against the gate and the disk before anything is
        written; return the changes that are needed. Objects are read to
        prove they are sound, one at a time, and not held."""
        ops: list[_Op] = []
        for rel, entry in wanted:
            try:
                parts = _check_rel(rel)
            except PathNotAllowedError:
                # A whole-snapshot restore leaves alone a file the gate never
                # writes (an addon's build.sh) when disk already matches it.
                if named or entry is None or not self._unchanged_executable(rel, entry):
                    raise
                continue
            if entry is not None and entry.kind != "file":
                if not named and self._same_link(parts, entry):
                    continue  # an unchanged link needs no write, and none is made
                raise PathNotAllowedError(
                    f"{rel!r} is a link in snapshot {manifest.id}; restore never creates one"
                )
            current = self._current(rel, parts)
            wanted_hash = None if entry is None else entry.sha256
            if (None if current is None else _sha(current)) == wanted_hash:
                continue
            if entry is not None:
                _object(store, manifest, entry)
            ops.append(
                (
                    rel,
                    parts,
                    wanted_hash,
                    0 if entry is None else entry.mode,
                    0 if entry is None else entry.size,
                )
            )
        return ops

    def _added_since(
        self,
        store: SnapshotStore,
        manifest: Manifest,
        prefix: str,
        mapping: dict[str, str],
        held: set[str],
    ) -> tuple[str, ...]:
        """For a whole restore: the regular files under the snapshot's
        subtrees (mapped into this flavor), outside its excluded paths, that
        it does not hold (`held`, flavor-relative). Walked with `lstat` only
        (`SnapshotStore.list_tree`): no file is opened, no link is followed,
        and a FIFO is reported as `other` and dropped. In a dry run the
        planned changes count as made, so a dry run lists what a commit
        lists."""
        assert self._place is not None
        place = self._place
        here = place.folder + "/"

        def target(path: str) -> str | None:
            # A snapshot path as this flavor spells it; an account folder
            # named as a subtree is mapped as the files below it are.
            if path + "/" == prefix:
                return place.folder
            if not path.startswith(prefix):
                return None  # not this flavor's: the whole restore refused it
            rel = _mapped(path.removeprefix(prefix) + "/-", mapping).removesuffix("/-")
            return here + rel

        # Held to the allowlist roots: a whole restore never names a file
        # outside them, so none is listed as one --paths could delete.
        subtrees = _allowlisted_trees(
            (t for s in manifest.subtrees if (t := target(s)) is not None), place.folder
        )
        excluded = _allowlisted_trees(
            (t for x in manifest.excluded if (t := target(x)) is not None), place.folder
        )
        if not subtrees:
            return ()
        try:
            listed = store.list_tree(
                place.install_root, subtrees, exclude=excluded, entries=self._listings.entries
            )
        except (SnapshotError, ValueError) as exc:
            raise GuardError(
                f"cannot list what the restore of snapshot {manifest.id} leaves alone: {exc}"
            ) from exc
        found = {
            path.removeprefix(here)
            for path, kind in listed
            if kind == "file"
            and path.startswith(here)
            and _in_allowlist_root(path.removeprefix(here))
        }
        if self._dry_run:
            for rel, data in self._overlay.items():
                if data is None:
                    found.discard(rel)
                    continue
                full = here + rel
                if any(full.startswith(s + "/") for s in subtrees) and not any(
                    full == x or full.startswith(x + "/") for x in excluded
                ):
                    found.add(rel)
        return tuple(sorted(found - held))

    def _unchanged_executable(self, rel: str, entry: Entry) -> bool:
        """True when `rel` is refused only as an executable, and a walk that
        follows nothing finds a regular file with the entry's bytes and mode.
        Names refused for any other reason are never opened."""
        assert self._place is not None
        if entry.kind != "file" or entry.sha256 is None:
            return False
        try:
            parts = _check_rel(rel, allow_executable=True)
            found = _look(self._place, parts, memo=self._listings)
            if found.st is None or stat.S_IMODE(found.st.st_mode) != entry.mode:
                return False
            current = _read(found)
        except GuardError:
            return False
        return current is not None and _sha(current) == entry.sha256

    def _same_link(self, parts: Sequence[str], entry: Entry) -> bool:
        """True when the path on disk is already a link (a symlink or a
        junction) with the entry's target. An entry whose target could not be
        read when it was captured (`target=None`) never matches."""
        assert self._place is not None
        if entry.target is None:
            return False
        found = (
            _look(self._place, parts[:-1], want_dir=True, memo=self._listings)
            if len(parts) > 1
            else None
        )
        if found is not None and found.st is None:
            return False
        path = self._place.flavor_dir.joinpath(*parts)
        try:
            linked = longpath.is_symlink(path) or longpath.is_junction(path)
            return linked and str(longpath.readlink(path)) == entry.target
        except OSError:
            return False

    def _run_all(self, store: SnapshotStore, ops: Sequence[_Op]) -> None:
        """Apply `ops` with clamped modes. A failure after one of them has
        landed leaves the transaction unable to commit: it rolls back on exit
        even if the caller catches the error."""
        applied = 0
        try:
            for rel, parts, digest, mode, size in ops:
                data = None if digest is None else _fetch(store, digest, size, rel)
                self._apply(rel, parts, data, ("clamp", mode))
                applied += 1
        except Exception as exc:
            if applied:
                self._broken = f"a restore stopped part way ({type(exc).__name__}: {exc})"
            raise

    def _rollback(self) -> tuple[list[str], list[str]]:
        """Put every touched path back to its pre-transaction bytes (from the
        pre-write snapshot, by hash) where the disk still holds guard's own
        record of it; leave any path someone else changed, and say so; remove
        the directories this transaction created. Returns the problems (the
        note) and the file paths left as they are (`paths_left`, M16-84): a
        directory that could not be removed is a problem, not a path left."""
        assert self._place is not None
        problems: list[str] = []
        left: list[str] = []
        store = SnapshotStore(self._store_path)
        for rel in reversed(self._order):
            before, mode, size = self._before[rel]
            parts = tuple(rel.split("/"))
            try:
                found = _look(self._place, parts, memo=self._listings)
                current = _read(found)
                now = None if current is None else _sha(current)
                if now == before:
                    continue  # already its pre-transaction content
                if now not in self._last[rel]:
                    problems.append(
                        f"{rel}: changed by something else after this transaction last wrote "
                        "it; left as it is"
                    )
                    left.append(rel)
                    continue
                data = None if before is None else _fetch(store, before, size, rel)
                tmp_name = None
                if data is not None:
                    tmp_name = self._new_temp(parts)
                    self._journal_write("open")  # the temp file's name, before it exists
                _mutate(
                    self._place,
                    parts,
                    data,
                    ("exact", mode),
                    found,
                    [],
                    expect_hash=now,
                    tmp_name=tmp_name,
                    memo=self._listings,
                )
            except Exception as exc:
                problems.append(f"{rel}: {exc}")
                left.append(rel)
        for rel, read in self._refused.items():
            # Refused before anything landed: kept as it is, but a disk that
            # moved since guard read it is not "rolled back".
            try:
                current = _read(_look(self._place, tuple(rel.split("/")), memo=self._listings))
                if (None if current is None else _sha(current)) != read:
                    problems.append(
                        f"{rel}: changed by something else while this transaction ran; "
                        "left as it is"
                    )
                    left.append(rel)
            except Exception as exc:
                problems.append(f"{rel}: {exc}")
                left.append(rel)
        for rel_dir in reversed(self._created):
            try:
                _remove_dir(self._place, rel_dir, self._listings)
            except Exception as exc:
                problems.append(f"{rel_dir}/: {exc}")
        return problems, left

    def _undo(self, ops: Sequence[_Op], created_dirs: Sequence[str]) -> None:
        store = SnapshotStore(self._store_path)
        for rel, parts, digest, mode, size in ops:
            current = self._current(rel, parts)
            if (None if current is None else _sha(current)) != digest:
                data = None if digest is None else _fetch(store, digest, size, rel)
                self._apply(rel, parts, data, ("clamp", mode))
        assert self._place is not None
        for rel_dir in reversed(created_dirs):
            with contextlib.suppress(GuardError):
                _remove_dir(self._place, rel_dir, self._listings)  # only if empty: best effort


def _temps_named(records: Iterable[_JournalRecord]) -> frozenset[str]:
    """The temp paths `records` name, in any of their three lists (M16-87)."""
    return frozenset(p for r in records for p in (*r.temps, *r.temps_removed, *r.temps_left))


def _record_is_of_snapshot(record: _JournalRecord, manifest: Manifest) -> bool:
    """The record's install root and flavor folder are those `manifest` was
    taken of: the same spelling once case and separators are normalized as
    the platform does, or, for local absolute paths, the same directory. A
    path that is not local and absolute is never looked up."""
    folder = manifest.flavor_folder
    if not isinstance(folder, str) or not _local_absolute(manifest.install_root):
        return False
    if not (_local_absolute(record.flavor_path) and _local_absolute(record.install_root)):
        return False

    def norm(text: str) -> str:
        return os.path.normcase(os.path.normpath(text))

    root = Path(manifest.install_root)
    if norm(record.install_root) == norm(str(root)) and norm(record.flavor_path) == norm(
        str(root / folder)
    ):
        return True
    return _same_dir(Path(record.install_root), root) and _same_dir(
        Path(record.flavor_path), root / folder
    )


def _record_is_of(record: _JournalRecord, place: _Place) -> bool:
    """The record's install root and flavor folder are `place`'s, by identity
    (a record names both as guard resolved them, so equal spellings are
    the common case and need no lookup). A path that is not local and
    absolute names another install and is never looked up."""
    if not (_local_absolute(record.flavor_path) and _local_absolute(record.install_root)):
        return False
    if record.flavor_path == str(place.flavor_dir) and record.install_root == str(
        place.install_root
    ):
        return True
    return _same_dir(Path(record.flavor_path), place.flavor_dir) and _same_dir(
        Path(record.install_root), place.install_root
    )


def _refuse_foreign_snapshot(manifest: Manifest, place: _Place, *, hint: str = "") -> None:
    """Without a named target a snapshot restores only into the flavor of the
    install it was taken from (and `undo()` always). An install root that is
    not a local absolute path is never looked up."""
    if (
        manifest.flavor_folder != place.folder
        or not _local_absolute(manifest.install_root)
        or not _same_dir(Path(manifest.install_root), place.install_root)
    ):
        raise GuardError(
            f"snapshot {manifest.id} was taken of {manifest.flavor_folder!r} in "
            f"{manifest.install_root}, not of {place.folder!r} in {place.install_root}{hint}"
        )


# What the refusal of a foreign snapshot adds (§18.1 item 1: it names the option).
_INTO_HINT = (
    "; to restore it here, name this flavor as the target to restore into "
    "(--into-flavor FOLDER for another flavor folder, --into-root PATH for another install)"
)


def _into_prefix(manifest: Manifest, into: object, place: _Place) -> str:
    """Hold `into` to this transaction's own flavor and the manifest's flavor
    folder to one path component; return the snapshot's entry prefix."""
    if not isinstance(into, Target):
        raise GuardError(f"into is a guard.Target, not {type(into).__name__}")
    named = _place(getattr(into.flavor, "path", None), None)
    if not (
        _same_dir(named.flavor_dir, place.flavor_dir)
        and _same_dir(named.install_root, place.install_root)
    ):
        raise GuardError(
            f"the target {named.flavor_dir} is not this transaction's flavor "
            f"({place.flavor_dir}); a restore writes only where the gate was opened"
        )
    folder = manifest.flavor_folder
    # Untrusted input (§6.10 as amended 2026-10-22): exactly one plain
    # component, or nothing is mapped at all.
    if (
        not isinstance(folder, str)
        or folder in ("", ".", "..")
        or any(c == "/" or c in _FORBIDDEN_CHARACTERS for c in folder)
    ):
        raise GuardError(
            f"snapshot {manifest.id} names its flavor folder as {folder!r}, which is not one "
            "folder name; it cannot be restored into another target"
        )
    return folder + "/"


def _account_of(parts: Sequence[str]) -> str | None:
    """The folder under `WTF/Account/` that `parts` (flavor-relative, a file)
    lies below, or None."""
    if (
        len(parts) >= 4
        and parts[0] == _ACCOUNT_PARTS[0]
        and _fold(parts[1]) == _fold(_ACCOUNT_PARTS[1])
    ):
        return parts[2]
    return None


def _not_saved_variables(name: str) -> bool:
    return _fold(name) != _fold(_ACCOUNT_SAVED_VARIABLES)


def _source_accounts(manifest: Manifest, prefix: str) -> tuple[set[str], set[str]]:
    """The account folders the snapshot holds entries below, and the other
    folders under `WTF/Account/` it holds entries below."""
    folders: set[str] = set()
    accounts: set[str] = set()
    for entry in manifest.entries:
        if not entry.path.startswith(prefix):
            continue
        parts = entry.path.removeprefix(prefix).split("/")
        name = _account_of(parts)
        if name is None:
            continue
        folders.add(name)
        if _ACCOUNT_NAME.fullmatch(name) or (
            len(parts) >= 6 and _not_saved_variables(parts[3]) and _not_saved_variables(parts[4])
        ):
            accounts.add(name)
    return accounts, folders - accounts


def _real_subdirs(path: Path) -> list[str]:
    """Names of the real folders (no links) directly inside `path`; none when
    it cannot be listed."""
    out: list[str] = []
    try:
        for child in longpath.iterdir(path):
            st = longpath.lstat(child)
            if stat.S_ISDIR(st.st_mode) and not _is_link(st):
                out.append(child.name)
    except OSError:
        return []
    return out


def _target_accounts(place: _Place) -> dict[str, bool]:
    """The account folders under the target's `WTF/Account/`, each with
    whether it is a link. Read without following a link; a link there is
    counted as an account folder, and what it reaches is never looked at."""
    found = _look(place, _ACCOUNT_PARTS, want_dir=True)
    if found.st is None:
        return {}
    out: dict[str, bool] = {}
    try:
        children = sorted(longpath.iterdir(found.path))
    except OSError as exc:
        raise GuardError(f"cannot list {found.path}: {exc}") from exc
    for child in children:
        try:
            st = longpath.lstat(child)
        except OSError as exc:
            raise GuardError(f"cannot inspect {child}: {exc}") from exc
        if _is_link(st):
            out[child.name] = True
        elif stat.S_ISDIR(st.st_mode) and (
            _ACCOUNT_NAME.fullmatch(child.name)
            or any(
                _not_saved_variables(realm)
                and any(_not_saved_variables(c) for c in _real_subdirs(child / realm))
                for realm in _real_subdirs(child)
            )
        ):
            out[child.name] = False
    return out


def _names(names: Iterable[str]) -> str:
    listed = sorted(names)
    return ", ".join(listed) if listed else "none"


def _refuse_others_on_target_accounts(
    manifest: Manifest,
    others: set[str],
    target: dict[str, bool],
    place: _Place,
    touched: set[str] | None,
) -> None:
    """A folder the snapshot holds under `WTF/Account/` that is no account
    goes back under its own name. Where the target has an account folder of
    that name (compared case-folded, whatever the file system does with
    case), that would write into an account no mapping named, or merge two
    source folders into the one the automatic mapping chose: refused. With
    `paths=`, only the folders the named paths lie below (`touched`) count,
    so naming the other files is a way to restore without that folder."""
    target_folded = {_fold(name): name for name in target}
    for other in sorted(others):
        if not _not_saved_variables(other):
            continue  # the client's own folder, never an account
        if touched is not None and other not in touched:
            continue
        hit = target_folded.get(_fold(other))
        if hit is not None:
            raise GuardError(
                f"snapshot {manifest.id} holds {other!r} under WTF/Account/, a folder that is "
                f"no account (an old-style folder with no character folder in it), and "
                f"{place.flavor_dir} has the account folder {hit!r}; restoring it under its "
                "own name would write into that account, so nothing is restored. Restore "
                f"without it by naming the files you want with --paths, or clear {hit!r} "
                "from the target first: rename it, or run `wowlab snap create` and then "
                "remove it"
            )


def _account_mapping(
    manifest: Manifest,
    prefix: str,
    into: Target,
    place: _Place,
    *,
    touched: set[str] | None = None,
) -> dict[str, str]:
    """The account folders a restore into `place` maps (§6.10 as amended
    2026-10-22). Refusals name the accounts; nothing has been written.
    `touched`: with `paths=`, the folders under `WTF/Account/` they name."""
    accounts, others = _source_accounts(manifest, prefix)
    given = None if into.accounts is None else dict(into.accounts)
    if not accounts:
        if given:
            raise GuardError(
                f"snapshot {manifest.id} holds no account folder, but the account mapping "
                f"names {_names(given)}; restore it without a mapping"
            )
        if others:
            _refuse_others_on_target_accounts(
                manifest, others, _target_accounts(place), place, touched
            )
        return {}
    target = _target_accounts(place)
    if given is None:
        if len(accounts) != 1 or len(target) != 1:
            raise GuardError(
                f"snapshot {manifest.id} holds account folder(s) {_names(accounts)} and "
                f"{place.flavor_dir} holds {_names(target)}; account folders are mapped "
                "without being asked only when each side has exactly one, so give the "
                "mapping (--map-account SOURCE=TARGET for each account folder the snapshot holds)"
            )
        mapping = {next(iter(accounts)): next(iter(target))}
    else:
        # Checked again here: the mapping is the caller's dict.
        try:
            _check_account_mapping(given)
        except PathNotAllowedError as exc:
            raise GuardError(f"the account mapping is refused: {exc}") from exc
        extra = set(given) - accounts
        if extra:
            raise GuardError(
                f"the account mapping names {_names(extra)}, which snapshot {manifest.id} "
                f"holds no account folder of (it holds {_names(accounts)})"
            )
        missing = accounts - set(given)
        if missing:
            raise GuardError(
                f"the account mapping leaves out {_names(missing)}; it must map every "
                f"account folder snapshot {manifest.id} holds ({_names(accounts)})"
            )
        clash = {_fold(o) for o in others} & {_fold(v) for v in given.values()}
        if clash:
            raise GuardError(
                f"the account mapping sends an account folder to {_names(clash)}, which the "
                "snapshot holds as a folder that is no account"
            )
        mapping = given
    _refuse_others_on_target_accounts(manifest, others, target, place, touched)
    linked = {_fold(name) for name, is_link in target.items() if is_link}
    for source, dest in mapping.items():
        if _fold(dest) in linked:
            raise PathNotAllowedError(
                f"account folder {source!r} maps to {dest!r}, which is a link in "
                f"{place.flavor_dir}; guard never follows one"
            )
    return mapping


def _mapped(rel: str, mapping: dict[str, str]) -> str:
    """`rel`, spelled as the snapshot spells it, as the target spells it."""
    parts = rel.split("/")
    name = _account_of(parts)
    if name is None or name not in mapping:
        return rel
    return "/".join((*parts[:2], mapping[name], *parts[3:]))


def _refuse_target_spelling(
    rel: str, manifest: Manifest, prefix: str, mapping: dict[str, str], place: _Place
) -> None:
    """`paths=` under `into` names files as the snapshot spells them. A path
    below a folder the snapshot holds no account folder of, when the mapping
    sends one there or it is an account folder (on the target, or by its
    name), is refused, so it is never planned as a delete of the target's
    file (§6.10 as amended 2026-10-22)."""
    name = _account_of(rel.split("/"))
    if name is None or name in mapping:
        return
    accounts, _others = _source_accounts(manifest, prefix)
    if name in accounts:
        return
    if (
        _fold(name) in {_fold(v) for v in mapping.values()}
        or _ACCOUNT_NAME.fullmatch(name)
        or _fold(name) in {_fold(t) for t in _target_accounts(place)}
    ):
        raise GuardError(
            f"{rel!r} is not spelled as snapshot {manifest.id} spells it: name files in its "
            f"account folders ({_names(accounts)}); the mapping puts them into the target's"
        )


def _covers(manifest: Manifest, entry_path: str) -> bool:
    return any(entry_path.startswith(subtree + "/") for subtree in manifest.subtrees)


def _fetch(store: SnapshotStore, digest: str, size: int, rel: str) -> bytes:
    """An object by its hash; the store checks the bytes hash to the name
    and inflates no further than the recorded `size` plus one byte (M11-15)."""
    try:
        return store.read_object(digest, size=size)
    except SnapshotError as exc:
        raise GuardError(f"the store cannot supply the bytes of {rel}: {exc}") from exc


def _object(store: SnapshotStore, manifest: Manifest, entry: Entry) -> bytes:
    if entry.sha256 is None:
        raise GuardError(f"{entry.path!r} in snapshot {manifest.id} has no content")
    try:
        return store.read_object(entry.sha256, size=entry.size)
    except SnapshotError as exc:
        raise GuardError(f"snapshot {manifest.id} cannot supply {entry.path!r}: {exc}") from exc


# ─── the public API ──────────────────────────────────────────────────────────


def transaction(
    flavor: _FlavorLike,
    *,
    label: str = "",
    store: Path | None = None,
    dry_run: bool = False,
) -> _Transaction:
    """A write transaction against one flavor folder; use it with `with`.

    `flavor` is anything with a `path` (the flavor folder; `install.Flavor`).
    `store` is the snapshot store directory; `None` means the default under
    the user data directory. With `dry_run` nothing is written but the lock
    files: the same checks run under the same locks, and `tx.plan` holds what
    would change.

    Entering raises `GuardBusyError` while another transaction, `undo()` or
    `store_lock()` holds this store or this install (in this process too).
    An operation on a file that changed after the pre-write snapshot raises
    `ChangedSinceSnapshotError`; the transaction then cannot commit.
    """
    if not isinstance(label, str):
        raise GuardError(f"label is a str, not {type(label).__name__}")
    if not isinstance(dry_run, bool):
        raise GuardError(f"dry_run is a bool, not {type(dry_run).__name__}")
    return _Transaction(flavor, label=label, store_path=_store_path(store), dry_run=dry_run)


def history(*, store: Path | None = None) -> tuple[HistoryRecord, ...]:
    """Every transaction recorded in the store's journal, oldest first."""
    return tuple(_public(record) for record in _load_journal(_store_path(store)))


def undo(*, store: Path | None = None, expected_id: str | None = None) -> None:
    """Undo the undo target, as a transaction of its own.

    The target is the newest record that is not passed over (§6.10 as
    amended 2026-11-11, (a1), (a2); `_undo_target`): every closed record,
    a `transaction` or an `undo`, with or without `undoes`, that never took
    its pre-write snapshot and lists no path and no created folder is
    skipped, however many in a row.
    Only the paths the target journaled are restored, from its pre-write
    snapshot. A target that never took its snapshot and lists no path and
    no created folder changed no player file:
    it is closed in place (`rolled_back`, with a note), nothing is restored
    and no record is appended; one already closed is left as it is. The
    undo's own record names the target in `undoes`. Everything read from the store is checked first: the flavor it
    names, every path, and every snapshot entry against the journal's
    `before`. The undo is journaled like any transaction, so a second
    `undo()` undoes it. It holds the store lock from before it reads the
    record it plans from, and the install lock of that record's flavor
    (`GuardBusyError` if either is held); a store that does not exist is a
    `GuardError` and is not created.

    With `expected_id` (§6.10 as amended 2026-09-28), the id of the record
    the caller showed its user: once the store lock is held and the journal
    re-read, a target whose id is not exactly `expected_id` (another
    transaction committed meanwhile, or the id names a passed-over record or
    none) is a `GuardError` naming both ids, with nothing changed in the
    store or the install. Without it, the target is undone, whatever it is.
    """
    if expected_id is not None and not isinstance(expected_id, str):
        raise GuardError(f"expected_id is a str, not {type(expected_id).__name__}")
    store_path = _store_path(store)
    # Unlocked, only to find the flavor (and so which install to check).
    # `expected_id` is compared only under the store lock, below: closing a
    # record in place can move the target (2026-11-11 (a2)), so a mismatch
    # read without the lock is not final.
    first = _last_record(store_path)
    place = _record_place(first)
    _refuse_store_overlap(store_path, place)
    locks = _Locks()
    try:
        locks.take_store(store_path, create=False)
        # Under the store lock no other writer can add a record: plan only
        # from what is read now, and compare the id with it.
        last = _last_record(store_path, expected_id)
        place = _record_place(last, install=place)
        _refuse_store_overlap(store_path, place)
        locks.take_install(place)
        _undo_record(store_path, last, place, locks)
    finally:
        locks.release()


def _last_record(store_path: Path, expected_id: str | None = None) -> _JournalRecord:
    """The undo target (§6.10 as amended 2026-11-11, (a1), (a2)): the newest
    record that is not passed over (`_passed_over`); with `expected_id`, it must have exactly
    that id (a whole-string compare, nothing looser)."""
    records = _load_journal(store_path)
    if not records:
        wanted = "" if expected_id is None else f" (expected record {expected_id!r})"
        raise GuardError(f"nothing to undo: the journal in {store_path} is empty{wanted}")
    i = _target_index(records)
    if i is None:
        # Every record is passed over: each stopped before it changed any
        # file and is closed (2026-11-11 (a2)), so there is nothing to undo.
        raise GuardError(
            f"nothing to undo: every record in {store_path} stopped before it changed any file"
        )
    last = records[i]
    if expected_id is not None and last.id != expected_id:
        raise GuardError(
            f"the record to undo is {last.id}, not the expected {expected_id!r}: "
            "another change was journaled after it was read, or that id names no record "
            "to undo; nothing was undone. Look at the history again and retry"
        )
    return last


def _record_place(record: _JournalRecord, *, install: _Place | None = None) -> _Place:
    """The flavor a journal record names, validated like a caller's. With
    `install`, it must be in that install (by identity). Paths that are not
    local and absolute are refused before any lookup."""
    for value in (record.flavor_path, record.install_root):
        if not _local_absolute(value):
            raise GuardError(
                f"journal record {record.id} names {value!r}, which is not a local absolute "
                "path; nothing was undone"
            )
    place = _place(Path(record.flavor_path), record.flavor_version)
    if not _same_dir(Path(record.install_root), place.install_root):
        raise GuardError(
            f"journal record {record.id} names the install {record.install_root}, "
            f"but its flavor is in {place.install_root}"
        )
    if install is not None and place.root_id != install.root_id:
        raise GuardError(
            f"the record to undo changed to {record.id}, which belongs to "
            f"{place.install_root}, not {install.install_root}; nothing was undone"
        )
    return place


def _undo_record(store_path: Path, last: _JournalRecord, place: _Place, locks: _Locks) -> None:
    """Plan the undo of `last` and run it as a transaction, under `locks`.
    A record that never took its snapshot and lists no path and no created
    folder is closed in place instead."""
    if not _snapshot_taken(last) and not last.paths and not last.created_dirs:
        # Passed over once closed ((a2)): the only record closed without
        # restoring. Any other record whose snapshot cannot be read is
        # refused below, as before.
        _close_unsnapshotted(store_path, last, place)
        return
    snapshots = SnapshotStore(store_path)
    try:
        manifest = snapshots.show(last.snapshot_id)
    except SnapshotError as exc:
        raise GuardError(f"cannot read the pre-write snapshot {last.snapshot_id!r}: {exc}") from exc
    _refuse_foreign_snapshot(manifest, place)
    prefix = place.folder + "/"
    ops: list[_Op] = []
    for item in last.paths:
        parts = _check_rel(item.path)
        entry = manifest.entry(prefix + item.path)
        if item.before is None:
            if entry is not None:
                raise GuardError(
                    f"{item.path!r} was created by the transaction, "
                    f"but snapshot {manifest.id} holds it"
                )
            ops.append((item.path, parts, None, 0, 0))
            continue
        if entry is None or entry.kind != "file" or entry.sha256 != item.before:
            raise GuardError(
                f"snapshot {manifest.id} does not hold the bytes the journal names for {item.path!r}"
            )
        _object(snapshots, manifest, entry)  # sound before anything is written
        ops.append((item.path, parts, item.before, entry.mode, entry.size))
    created_dirs = list(last.created_dirs)
    for rel_dir in created_dirs:
        _check_rel(rel_dir, directory=True)
    with _Transaction(
        None,
        label=f"undo: {last.label}",
        store_path=store_path,
        dry_run=False,
        place=place,
        locks=locks,
        undoes=last.id,
        # The record journals `place`, as guard resolved it. When `last`
        # spells its flavor otherwise (an install moved behind a link), that
        # spelling is kept in `undone_as`, for `history()`'s check on `undoes`.
        undone_as=(last.install_root, last.flavor_path),
    ) as tx:
        tx._undo(ops, created_dirs)


def _close_unsnapshotted(store_path: Path, record: _JournalRecord, place: _Place) -> None:
    """Close a record that never took its pre-write snapshot and lists no
    path and no created folder (§6.10 as amended 2026-11-11, (a), (a2); the
    caller, `_undo_record`, checks both): it changed no player file, so nothing is
    restored and no removed leftover is brought back. An `open` one (killed
    between its cleanup and its snapshot) is rewritten `rolled_back` with a
    note; a closed one is left as it is. Under the store and install locks,
    so the process that wrote it is gone; the client check runs as for any
    undo, though nothing in the install is written."""
    if record.state != "open":
        return
    _refuse_if_client_running(place)
    closed = record.model_copy(
        update={
            "state": "rolled_back",
            "note": (
                f"{record.note + '; ' if record.note else ''}stopped before its pre-write "
                f"snapshot, so it changed no file; closed by undo at {_now()}"
            ),
        }
    )
    raw = closed.model_dump()
    for key in ("undoes", "undone_as"):
        if raw[key] is None:
            del raw[key]
    _write_record(store_path, _JournalRecord.model_validate(raw))


@contextlib.contextmanager
def store_lock(store: Path | None = None, create: bool = False) -> Iterator[None]:
    """Hold the store lock alone, for the duration of the `with` block.

    The same lock a transaction or `undo()` takes on `<store>/lock`, with the
    same mechanism and the same in-process refusal: `GuardBusyError` while
    one is open on this store, here or in another process, and transactions
    on the store are busy while this is held. `None` means the default
    store. The store lock has no install to compare with, but a store or
    lock file inside any install is refused.

    Without `create` the store directory must exist, and nothing is ever
    created but the lock file. With `create` (§6.10 as amended 2026-09-28)
    the inside-any-install check runs first, on the store and every
    ancestor, through links and junctions; only then are the store and any
    missing parents created and the lock taken, so a first `snap create`
    holds the store lock like every later one. Nothing is created anywhere
    when it refuses.
    """
    if not isinstance(create, bool):
        raise GuardError(f"create is a bool, not {type(create).__name__}")
    store_path = _store_path(store)
    if not create:
        try:
            st = store_path.stat()
        except FileNotFoundError:
            raise GuardError(
                f"there is no store at {store_path}; store_lock creates one only with create=True"
            ) from None
        except OSError as exc:
            raise GuardError(f"cannot inspect the store {store_path}: {exc}") from exc
        if not stat.S_ISDIR(st.st_mode):
            raise GuardError(f"the store {store_path} is not a directory")
    locks = _Locks()
    locks.take_store(store_path, create=create)
    try:
        yield
    finally:
        locks.release()
