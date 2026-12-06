"""Point every per-user folder a test touches at a stand-in (M18-14).

Tests that must not reach the real user data directory (the snapshot store,
the looks store, the game-data cache) redirect it through environment
variables. Which variable counts depends on the platform: macOS follows
`HOME`, Linux `XDG_DATA_HOME` then `HOME`, but on Windows `platformdirs` asks
the system for the known folder and ignores `HOME`, `USERPROFILE`, `APPDATA`
and `LOCALAPPDATA` alike. Only its own override variables,
`WIN_PD_OVERRIDE_APPDATA` and `WIN_PD_OVERRIDE_LOCAL_APPDATA`, move it. A
fixture that set only the plain variables sent every snapshot into the
runner's real `%LOCALAPPDATA%\\wowlab`, where parallel tests taking
different snapshots at the same fixed `now` collided
(`SnapshotExistsError`, `lab (windows)` on #583).

`redirect_user_dirs` sets the plain variables and the overrides together, so
a fixture cannot set one without the other. The root `conftest.py` checks, for
every test, that a plain variable pointing into the test's temporary folder
has its override pointing there too, and that the user data directory then
resolves inside it.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Callable
from pathlib import Path

import pytest

# platformdirs' own override variable for each Windows folder variable.
WINDOWS_OVERRIDES: dict[str, str] = {
    "APPDATA": "WIN_PD_OVERRIDE_APPDATA",
    "LOCALAPPDATA": "WIN_PD_OVERRIDE_LOCAL_APPDATA",
}

_FOLDER_VARIABLES = (
    "APPDATA",
    "LOCALAPPDATA",
    "XDG_DATA_HOME",
    "XDG_CONFIG_HOME",
    "XDG_CACHE_HOME",
)


def redirect_user_dirs(
    monkeypatch: pytest.MonkeyPatch, home: Path, *, separate: bool = True
) -> None:
    """Make `home` the user's home and keep every per-user folder inside it.

    With `separate` (the default) each folder variable gets its own
    subfolder named after it in lower case (`home / "localappdata"`); without
    it, every variable points at `home` itself.
    """
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    for name in _FOLDER_VARIABLES:
        monkeypatch.setenv(name, str(home / name.lower() if separate else home))
    for plain, override in WINDOWS_OVERRIDES.items():
        monkeypatch.setenv(override, str(home / plain.lower() if separate else home))


def no_wowup_list(monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
    """Make `folder` (inside the test's `tmp_path`, and empty) WowUp's
    user-data folder, and `folder / "CurseForge"` the CurseForge app's, so
    `wowlab addons list` never reads the machine's own WowUp or CurseForge
    list (M22-16, M22-25). A test that moves the home folder with
    `redirect_user_dirs` needs no more; one that leaves the home as it is
    calls this."""
    from wowlab_core import addonsource

    monkeypatch.setattr(addonsource, "wowup_folder", lambda platform=None: folder)
    monkeypatch.setattr(
        addonsource, "curseforge_folder", lambda platform=None: folder / "CurseForge"
    )


# ─── the audit hooks' shared check (M22-25, M23-13, M24-08) ──────────────────

# The audit events, besides `open`, that change something at a path, and the
# positions of their path arguments (Python's audit events table). `os.rename`
# is also raised by `os.replace` and `os.renames`, `os.remove` by `os.unlink`.
# A relative path is placed against the working folder; one relative to a
# `dir_fd` cannot be placed, so it is checked only as written.
WATCHED_EVENTS: dict[str, tuple[int, ...]] = {
    "os.rename": (0, 1),
    "os.remove": (0,),
    "os.rmdir": (0,),
    "os.mkdir": (0,),
    "os.chmod": (0,),
    "os.link": (0, 1),
    "os.symlink": (0, 1),
    "shutil.rmtree": (0,),
    "os.truncate": (0,),
    "os.utime": (0,),
    "os.chown": (0,),
    "os.chflags": (0,),
    "os.setxattr": (0,),
    "os.removexattr": (0,),
}

# The path arguments that also count when they name a folder a real one
# lies in: renaming, removing or changing the mode of a parent moves or
# loses the folder inside it, and opening a parent is how a `dir_fd` route
# (`shutil.rmtree`'s own walk, `os.unlink(name, dir_fd=...)`) starts. For an
# open only the parent folders themselves count, which ordinary opens of
# other files never name.
PARENT_EVENTS: dict[str, tuple[int, ...]] = {
    "open": (0,),
    "os.rename": (0,),
    "os.rmdir": (0,),
    "shutil.rmtree": (0,),
    "os.chmod": (0,),
}


def _under(child: str, parent: str) -> bool:
    """`child` is `parent` or a path inside it."""
    return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)


def _inside(path: object, folders: list[str], *, parents: bool = False) -> str | None:
    """`path` as text when it names one of `folders` or a path inside one,
    or, with `parents`, a folder one of them lies in."""
    if not isinstance(path, (str, bytes, os.PathLike)):
        return None  # a descriptor, or nothing
    text = os.fsdecode(path)
    candidates = [text]
    # Not `Path.resolve`: inside an audit hook, only string work and
    # `os.getcwd`. An exception here would fail the audited call, so a working
    # folder that is gone leaves the path as written.
    with contextlib.suppress(OSError):
        candidates.append(os.path.abspath(text))  # noqa: PTH100
    for candidate in candidates:
        if not candidate:
            continue
        for real in folders:
            if _under(candidate, real) or (parents and _under(real, candidate)):
                return text
    return None


# Where the run was when a hook first recorded each entry (M25-29), set by
# the root `conftest.py` around every test's setup, call and teardown: a
# report names it, so an open made outside any test's own check is
# attributed to the test (or the collection) that made it.
_PHASE = ["while the test modules were collected"]
WHERE: dict[str, str] = {}


def set_phase(text: str) -> None:
    """Name where the run is now, for what the hooks record from here on."""
    _PHASE[0] = text


def describe(found: list[str]) -> str:
    """`found` (sorted, once each) joined for a failure message, each entry
    with where it was first recorded when that is known; the entries are
    forgotten once described."""
    return "; ".join(f"{p} ({WHERE.pop(p)})" if p in WHERE else p for p in found)


def take(seen: list[str]) -> list[str]:
    """What `seen` holds, sorted and once each; `seen` is emptied."""
    found = sorted(set(seen))
    del seen[:]
    return found


def _record(event: str, args: tuple[object, ...], folders: list[str], seen: list[str]) -> None:
    """Add to `seen` each path argument of `event` that reaches one of
    `folders`: an open as its bare path, a change as `<event> <path>`; and
    to `WHERE` where the run was the first time it was seen."""
    watched = (0,) if event == "open" else WATCHED_EVENTS.get(event, ())
    if not watched:
        return
    parents = PARENT_EVENTS.get(event, ())
    for index in watched:
        if index >= len(args):
            continue
        text = _inside(args[index], folders, parents=index in parents)
        if text is not None:
            entry = text if event == "open" else f"{event} {text}"
            if entry not in seen:  # a stale place from an emptied record is replaced
                WHERE[entry] = _PHASE[0]
            seen.append(entry)


def leftover() -> list[str]:
    """What either hook still holds (after the last test: nothing should),
    emptied once read."""
    found = sorted(set(take(SGDB_OPENS)) | set(take(MANAGER_OPENS)))
    return [describe([entry]) for entry in found]


# ─── the addon managers' own folders (M22-25) ────────────────────────────────

# `wowlab addons list` reads WowUp's and the CurseForge app's records from
# their user-data folders. The root `conftest.py` keeps every test out of the
# real ones, whatever the test itself does: `keep_manager_folders_out`
# (autouse) answers each folder rule with a folder that does not exist
# whenever the rule would name the real folder of the user running the tests,
# and `audit_manager_opens` (an audit hook) records any open of a path inside
# one, or a change there (`WATCHED_EVENTS`), which fails the test. Only an `@live` test, run by hand, is exempt.

_REAL_MANAGER_FOLDERS: list[str] = []
MANAGER_OPENS: list[str] = []
_MANAGER_RULES = ("wowup_folder", "curseforge_folder")


def note_real_manager_folders() -> tuple[str, ...]:
    """The real WowUp and CurseForge folders, as this process found them
    before any test ran (the root `conftest.py` calls this at start). Empty
    where `wowlab_core` is not installed (the hook tests' Python 3.9)."""
    if not _REAL_MANAGER_FOLDERS:
        try:
            from wowlab_core import addonsource
        except ImportError:
            return ()
        for name in _MANAGER_RULES:
            found = getattr(addonsource, name)()
            for text in (str(found), os.path.realpath(found)):
                if text not in _REAL_MANAGER_FOLDERS:
                    _REAL_MANAGER_FOLDERS.append(text)
    return tuple(_REAL_MANAGER_FOLDERS)


def audit_manager_opens(event: str, args: tuple[object, ...]) -> None:
    """An audit hook: record an open, or a change listed in `WATCHED_EVENTS`,
    of any path inside a real manager folder."""
    if _REAL_MANAGER_FOLDERS:
        _record(event, args, _REAL_MANAGER_FOLDERS, MANAGER_OPENS)


def keep_manager_folders_out(monkeypatch: pytest.MonkeyPatch, blocked: Path) -> None:
    """Wrap each manager folder rule so that where it would name the real
    folder it names `blocked / <rule>` instead (a folder that does not
    exist: the list is "missing"). A test that moved the home folder still
    gets its own folder, as the rule gives it."""
    try:
        from wowlab_core import addonsource
    except ImportError:
        return
    real = set(_REAL_MANAGER_FOLDERS)
    for name in _MANAGER_RULES:
        rule = getattr(addonsource, name)

        def folder(platform: str | None = None, _rule: object = rule, _name: str = name) -> Path:
            found: Path = _rule(platform)  # type: ignore[operator]
            if str(found) in real or os.path.realpath(found) in real:
                return blocked / _name
            return found

        folder.__wrapped__ = rule  # type: ignore[attr-defined]
        monkeypatch.setattr(addonsource, name, folder)


# ─── the SteamGridDB key's folders (M23-13, M24-05) ──────────────────────────

# `wowlab doctor` reports whether a SteamGridDB key is kept, through
# `artsgdb.read_key`, which reads `<user config>/wowlab/steamgriddb-key/` and
# first moves a key still kept in the folder used before M24-05,
# `<user config>/wowlab/steamgriddb/`. Most tests move only the user data
# directory, so without this every `doctor` run in the suite would read (and
# move) the real key of the user running the tests. `keep_sgdb_key_out`
# (autouse, from the root `conftest.py`) answers `artsgdb.config_dir` and
# `artsgdb.old_key_dir` each with a folder that does not exist whenever it
# would name the real one; a test that moved the config folder gets its own.

_REAL_SGDB_FOLDERS: list[str] = []
SGDB_OPENS: list[str] = []
# The folder rules kept out of the real folders, and the name each answers
# instead under `blocked`.
_SGDB_RULES = (("config_dir", "steamgriddb-key"), ("old_key_dir", "steamgriddb"))


def note_real_sgdb_folder() -> tuple[str, ...]:
    """The real SteamGridDB key folders, the key's own and the one used
    before M24-05, as this process found them before any test ran. Empty
    where `wowlab_core` is not installed."""
    if not _REAL_SGDB_FOLDERS:
        try:
            from wowlab_core import artsgdb
        except ImportError:
            return ()
        for name, _ in _SGDB_RULES:
            found = getattr(artsgdb, name)()
            for text in (str(found), os.path.realpath(found)):
                if text not in _REAL_SGDB_FOLDERS:
                    _REAL_SGDB_FOLDERS.append(text)
    return tuple(_REAL_SGDB_FOLDERS)


def keep_sgdb_key_out(monkeypatch: pytest.MonkeyPatch, blocked: Path) -> None:
    """Wrap `artsgdb.config_dir` and `artsgdb.old_key_dir` so that where
    either would name a real key folder it names a folder under `blocked`
    instead (one that does not exist: no key is kept, none is moved)."""
    try:
        from wowlab_core import artsgdb
    except ImportError:
        return
    real = set(_REAL_SGDB_FOLDERS)

    def wrapped(rule: Callable[[], Path], instead: Path) -> Callable[[], Path]:
        def folder() -> Path:
            found = rule()
            if str(found) in real or os.path.realpath(found) in real:
                return instead
            return found

        folder.__wrapped__ = rule  # type: ignore[attr-defined]
        return folder

    for name, instead in _SGDB_RULES:
        monkeypatch.setattr(artsgdb, name, wrapped(getattr(artsgdb, name), blocked / instead))


def audit_sgdb_opens(event: str, args: tuple[object, ...]) -> None:
    """An audit hook: record an open, or a change listed in `WATCHED_EVENTS`,
    of any path inside either real SteamGridDB key folder (the root
    `conftest.py` fails the test that made it)."""
    if _REAL_SGDB_FOLDERS:
        _record(event, args, _REAL_SGDB_FOLDERS, SGDB_OPENS)


def early_opens(seen: list[str]) -> str | None:
    """What an audit hook recorded before a test's own fixture began (at
    import, at collection, in another test's teardown or between tests), as
    a failure message for the test about to run, or None. The record is
    emptied once reported, so one stray open fails one test, not every test
    after it. Before M24-08 the fixtures emptied it without a word."""
    if not seen:
        return None
    return (
        "before this test began, this test process opened or changed a path in "
        "a real user folder that no test may touch: " + describe(take(seen))
    )
