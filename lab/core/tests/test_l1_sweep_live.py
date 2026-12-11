"""The L1 sweep: every read command and the UI's read endpoints, run against
the owner's install, change nothing in it (M16-38). Never run in CI
(ADR-0012); the owner runs it before each release:

    WOWLAB_WOW_ROOT="/path/to/World of Warcraft" uv run pytest -m live lab/core/tests/test_l1_sweep_live.py -s -p no:cacheprovider

Quit the game client and the Battle.net app first: both write into the
install (the client at logout and `/reload`, the Battle.net app on an update
or a repair), and either would show here as a change wowlab did not make.
The test fails at once, before reading anything else, when wowlab cannot
tell that the client is closed.

What it does, in order:

1. Fingerprints the install: every directory, file and link, with its mode,
   size and modification time (directories included), and the SHA-256 of
   every file's contents except under the install root's `Data/` folder and
   inside an executable (a path with a component guard treats as one:
   `.app`, `.exe`, `.dll`, ...). Those are tens of GB the Lab never opens
   (L7); their sizes, modes and times are still compared. It also takes the
   sizes, modes and times (no contents) of wowlab's own user data
   directory, where the snapshot store and the caches live.
2. Runs every read command, as a player would (`python -m wowlab_core`, no
   `--yes` anywhere, stdin closed so nothing can be asked), for every flavor
   folder, every account folder, and one character per flavor; `snap show`,
   `snap diff`, `snap verify`, `profile show` and `cvar get` on what the
   store and the install hold; `crew list` for every account and `crew show`
   for the first player of each crew book (M19-02); `lookup` for every flavor,
   never with `--fetch` (M22-08); `spy list` for every flavor and `spy show`
   for its first player (M22-01). Three groups read game tables that they
   download when missing, so each runs only when every table it reads is
   already cached, and is otherwise listed as skipped with that reason:
   `names fetch`, `looks races/options/show/compare` and `db2 head`.
   Nothing else goes online. The commands that write, and `db2 builds`
   (which always asks wago.tools), never run; `EXCLUDED` names each with
   its reason, and the summary lists them. A constructed test checks that
   every command of the CLI is run, skipped with a reason, or excluded.
3. Starts the `wowlab ui` server in this process and makes its read
   requests with the session key: the page shell, `/api/commands`,
   `/api/looks-page`, `/api/live` (M22-05), and `POST /api/run` for read commands only, never with
   a confirm token.
4. Fingerprints again and fails on any difference in the install, then on
   any difference in the user data directory, printing the first ones. Then
   it fails if a command crashed, exited with something other than 0 or 1
   (0 ok, 1 error; §6's exit codes: 2 is a usage mistake in this test, 3 a
   refusal by the write gate, which no read reaches; the one plan run, of
   `binds coach --proposal`, may also end refused, exit 3), or printed something
   other than JSON under `--json`. A failure prints the end of the run's
   stderr, except for the runs that can print other players' names or the
   player's notes (`QUIET_RUNS`: the crew commands, `sv dump` and `snap
   diff`), which print their exit code only (docs/LAB_PLAN.md §20.5).

With `-s` it prints one block for the release record: the verdicts, every
command's exit code and every skip, with `account#N`, `character#N`,
`<root>`, `<home>` and `<login>` in place of the account and character
folders and the paths of this machine (ADR-0019 amendment of 2026-10-17).
That block is all it prints. A failure's message names the real paths, for
the owner's terminal only.

The constructed tests below it (not `live`, so CI runs them) check the
comparison on a constructed tree; check, with stand-in commands, that the
sweep fails when a command writes into the install or the data folder or
exits badly, and that a running or unknown client fails rather than skips;
and run its command groups as independent cases on copies of the captured install
`fixtures/macos-70888/` in `tmp_path`, with the user data directory
redirected there, recorded game tables planted in its cache, and a dead
proxy, so the gated commands run and any request would fail. Nothing in
this file writes into a real install. The live test's 3600 s timeout is in
`conftest.py` (`TIMEOUT_OVERRIDES`).
"""

from __future__ import annotations

import contextlib
import dataclasses
import getpass
import hashlib
import http.client
import importlib.metadata
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import _share_build
import platformdirs
import pytest

from wowlab_core import gamedata, guard, install, looks, process, snapshot, twink, ui

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CAPTURE = FIXTURES / "macos-70888"  # a whole captured flavor, with its .build.info
LOG_CAPTURE = FIXTURES / "macos" / "forever" / "Logs"
# The Spy addon's captured files (M22-01), dropped into the copied install.
# Only its account tree: macos-71037's Config.wtf (M21-02) must not
# replace the copied install's.
SPY_CAPTURE = FIXTURES / "macos-71037" / "forever" / "WTF" / "Account"
WAGO = FIXTURES / "wago"
FLAVOR = "_forever_"  # the provenance row's flavor folder; tests may name it (L6)
ACCOUNT = "LABACCOUNTA"
CHARACTER = "Sandgraal-Rizzen"
KEPT = "Keptchar-Rizzen"  # constructed: a copy of CHARACTER, kept only in a backup

# §6: 0 ok, 1 error. 2 (usage) would be a mistake in this test's argv; 3 is
# a refusal by the write gate, which a read never reaches.
ALLOWED_EXITS = frozenset({0, 1})
RUN_TIMEOUT_S = 600.0
SHOWN_DIFFERENCES = 40
_CHUNK = 1 << 20


# Every command the sweep never runs, with why; a test checks that every
# command of the CLI is run, skipped with a reason, or listed here.
# Constructed share strings (M22-19, `_share_build.py`): an ElvUI profile
# and a GRIP-EMS CVar profile, built here, copied from nowhere.
_SHARE_PROFILE = _share_build.elvui({"general": {"fontSize": 12}}, "profile", "Sweep")
_LOADOUT_STRING = "CIdBa0K/6fjlwoPQnhZ43PxtUAAAAAAAA4EA"  # the macos-70058 capture's export
_NO_TABLES_BUILD = "0.0.0.1"  # constructed: a build string no game version has
_SHARE_CVARS = _share_build.grip_cvar({"lodObjectCullSize": 14}, label="Sweep")

EXCLUDED: dict[str, str] = {
    "undo": "writes into the install",
    "sv merge": "writes into the install",
    "macros fix": "writes into the install",
    # M25-41: the addon fixes.
    "addons disable": "writes into the install",
    "addons enable": "writes into the install",
    "cvar set": "writes into the install",
    "sv remove-orphans": "writes into the install",
    # M25-25: an addon's release archive; and a pin, kept in wowlab's data.
    "addons install": "writes into the install",
    "addons update": "writes into the install",
    "addons pin": "writes wowlab's own data",
    # M19-03: the crew book's write commands.
    "crew forget": "writes into the install",
    "crew rate": "writes into the install",
    "crew note": "writes into the install",
    "crew send": "writes into the install",
    "crew sync": "writes into wowlab's crew database, and with --adopt moves one",
    # M20-18: reads a combat log read-only; test_crew_world.py grades it.
    "crew scan-log": "writes into wowlab's crew database",
    "snap restore": "writes into the install",
    "profile apply": "writes into the install",
    "addon install": "writes into the install",
    "addon remove": "writes into the install",
    "snap create": "writes into wowlab's store",
    "snap gc": "writes into wowlab's store",
    "snap rm": "writes into wowlab's store",  # M19-09
    "snap import": "writes into wowlab's store",
    "profile save": "writes into wowlab's store",
    "profile delete": "writes into wowlab's store",
    "looks save": "writes into wowlab's user data directory",
    "looks import-char": "writes into wowlab's user data directory",
    "looks page": "writes a page into wowlab's user data directory",
    "casc cat": "writes an extracted file into wowlab's user data directory",
    "char model": "writes a model into wowlab's user data directory and downloads tables",
    # M21-03: the addresses a player pastes, kept in wowlab's links.json.
    "char link set": "writes into wowlab's user data directory",
    "char link forget": "writes into wowlab's user data directory",
    # M25-15: the note a player keeps, in wowlab's notes.json (show runs).
    "char note set": "writes into wowlab's user data directory",
    "char note clear": "writes into wowlab's user data directory",
    # M25-48: practice sessions and goals, kept in wowlab's practice.json.
    "log practice-save": "writes into wowlab's user data directory",
    "log practice-goal set": "writes into wowlab's user data directory",
    "log practice-goal remove": "writes into wowlab's user data directory",
    # M25-20: the packet is saved under <user data>/advice; `char proposal` runs.
    "char advise": "writes a packet into wowlab's user data directory",
    "snap export": "writes a file outside the install",
    "db2 fetch": "downloads a table into wowlab's cache",
    "db2 builds": "asks wago.tools for its list of versions",
    "ui": "its server is started in this process instead, and its read requests made",
    # M22-11: the Blizzard API client and profiles (status and show run).
    "blizzard login": "asks for the API client's secret and writes wowlab's data folder",
    "blizzard logout": "removes the API client from wowlab's data folder",
    "blizzard fetch": "asks Blizzard's API and writes wowlab's data folder",
    # M22-19: show and diff run (on constructed strings); save keeps a copy.
    "share save": "writes a copy into wowlab's user data directory",
    # M25-45: the talent commands read the tables through wowlab's table
    # database in its user data directory, which they create and fill.
    "talents trees": "builds wowlab's table database in its user data directory",
    "talents tree": "builds wowlab's table database in its user data directory",
    "talents show": "builds wowlab's table database in its user data directory",
    "talents compare": "builds wowlab's table database in its user data directory",
    "talents save": "writes into wowlab's user data directory",
    "talents import-char": "writes into wowlab's user data directory",
    # M25-37: `state plan` runs; with no desired-state file kept it reads none.
    "state import": "writes into wowlab's user data directory",
    # M23-08: show, choices, list and level (no argument) run.
    "art fill": "fills wowlab's art folder and, with a key kept, asks SteamGridDB",
    "art pin": "writes wowlab's art folder",
    "art unpin": "writes wowlab's art folder",
    "art clear": "removes from wowlab's art folder",
    # M25-04: the player's own picture.
    "art add": "writes the player's picture into wowlab's art folder",
    # M23-06: the SteamGridDB key.
    "art key set": "asks for the SteamGridDB key and writes wowlab's settings folder",
    "art key remove": "removes the SteamGridDB key from wowlab's settings folder",
    # M25-24: the addon sites.
    "addons updates": "asks GitHub about addon releases",
    "addons key set": "asks for an addon site's key and writes wowlab's settings folder",
    "addons key remove": "removes an addon site's key from wowlab's settings folder",
    # M25-35: the price history; `market history` runs, reading it only.
    "market sync": "writes wowlab's price history in its user data directory",
    # M25-40: lab-mcp (test_mcp.py grades these and `wowlab mcp` itself).
    "mcp allow": "needs a terminal and writes wowlab's settings folder",
    "mcp deny": "writes wowlab's settings folder",
    "mcp log": "reads wowlab's MCP call log, which only `wowlab mcp` writes; test_mcp.py grades it",
}


# The one named exemption of the data directory check (M20-01, docs/LAB_PLAN.md
# §21.3): `crew list` and `crew show` (and the UI's `crew list`) sync the crew
# book into wowlab's crew database before they answer. Under `crew/` only the
# files the database is made of may change: a database, its `-journal`, and
# its daily and pre-schema-change copies, one flavor folder down; the `crew/`
# folder, a flavor folder in it and the folders on the way may be made and
# their time and size (a folder's size counts its entries on some systems)
# may move. Anything else under `crew/`, or anywhere else under the data
# directory, fails; and every command that is not a crew read is checked on
# its own to leave `crew/` as it was (`Sweep.cli`, `_ui_run`).
CREW_FOLDER = "crew"
CREW_FILE_RE = re.compile(
    r"[^/]+\.sqlite(-journal|\.daily-[0-9]{4}-[0-9]{2}-[0-9]{2}|\.before-schema-[0-9]+)?\Z"
)


def _crew_key(data_dir: Path) -> str | None:
    """The `crew/` folder as a fingerprint key relative to `data_dir`."""
    base = Path(os.path.realpath(data_dir))
    folder = Path(os.path.realpath(snapshot.user_data_dir() / CREW_FOLDER))
    try:
        return folder.relative_to(base).as_posix()
    except ValueError:
        return None


def _crew_state() -> dict[str, Entry]:
    """`crew/` as `store_fingerprint` sees it, to check a command left it as it was."""
    return store_fingerprint(snapshot.user_data_dir() / CREW_FOLDER)


def data_differences(
    before: dict[str, Entry], after: dict[str, Entry], data_dir: Path
) -> list[str]:
    """`differences` of the user data directory, but for the crew database's
    own files (see `CREW_FILE_RE`) and the folders that hold them."""
    crew = _crew_key(data_dir)
    if crew is None:
        return differences(before, after)
    on_the_way = {"."} | {"/".join(crew.split("/")[:i]) for i in range(1, crew.count("/") + 2)}

    def database_file(key: str) -> bool:
        if not key.startswith(crew + "/"):
            return False
        rest = key[len(crew) + 1 :].split("/")
        return len(rest) == 2 and bool(CREW_FILE_RE.fullmatch(rest[1]))

    def a_folder_of_crew(key: str) -> bool:
        rest = key[len(crew) + 1 :].split("/") if key.startswith(crew + "/") else []
        return key in on_the_way or len(rest) == 1

    old = {k: v for k, v in before.items() if not database_file(k)}
    new = {k: v for k, v in after.items() if not database_file(k)}
    for key in sorted(set(old) | set(new)):
        if not a_folder_of_crew(key):
            continue
        a, b = old.get(key), new.get(key)
        if (
            b is not None
            and b.kind == "dir"
            and (
                a is None
                or dataclasses.replace(a, mtime_ns=0, size=0)
                == dataclasses.replace(b, mtime_ns=0, size=0)
            )
        ):
            old.pop(key, None)
            new.pop(key, None)
    return differences(old, new)


# ─── the fingerprint ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Entry:
    """One path as `fingerprint` saw it. `sha256` is None for a directory, a
    link, and a file whose contents are not hashed; `target` is a link's."""

    kind: str  # "dir", "file", "link", "other", or "unreadable" (with `error`)
    mode: int = 0
    size: int = 0
    mtime_ns: int = 0
    sha256: str | None = None
    target: str | None = None
    error: str | None = None


def contents_skipped(parts: tuple[str, ...]) -> bool:
    """Whether a file's contents are left unhashed: under the install root's
    `Data/` (any case), or at or under a path component guard treats as an
    executable. Their size, mode and time are still compared."""
    if parts and parts[0].casefold() == "data":
        return True
    return any(guard._is_executable(part) for part in parts)


def _hash(path: str) -> str:
    """SHA-256 of a regular file, opened read-only and without following a
    link."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags)
    try:
        digest = hashlib.sha256()
        while chunk := os.read(fd, _CHUNK):
            digest.update(chunk)
        return digest.hexdigest()
    finally:
        os.close(fd)


def _entry(st: os.stat_result, kind: str) -> Entry:
    return Entry(kind=kind, mode=st.st_mode, size=st.st_size, mtime_ns=st.st_mtime_ns)


def fingerprint(
    root: Path, *, hash_file: Callable[[tuple[str, ...]], bool] = lambda p: True
) -> dict[str, Entry]:
    """Every path at and under `root`, keyed by its `/`-joined parts relative
    to `root` (`"."` is `root` itself). Lists, stats and reads only: links
    are recorded, never followed; a file is hashed when `hash_file(parts)`.
    A missing `root` is an empty fingerprint, so one created later shows as
    added. A folder that cannot be listed keeps its own entry with the error;
    a path that cannot be stat'ed is `unreadable`, and a file that cannot be
    read has no hash and the error: each compares equal to itself."""
    found: dict[str, Entry] = {}
    try:
        top = root.lstat()
    except FileNotFoundError:
        return found
    found["."] = _entry(top, "dir")
    stack: list[tuple[str, tuple[str, ...]]] = [(str(root), ())]
    while stack:
        folder, parts = stack.pop()
        try:
            with os.scandir(folder) as it:
                children = sorted(it, key=lambda e: e.name)
        except OSError as exc:
            key = "/".join(parts) or "."
            error = f"{type(exc).__name__}: {exc.strerror}"
            found[key] = dataclasses.replace(found[key], error=f"not listed: {error}")
            continue
        for child in children:
            sub = (*parts, child.name)
            key = "/".join(sub)
            # `os.lstat`, not `child.stat()`: on Windows a DirEntry's stat is
            # the copy of the times NTFS keeps in the parent folder's listing,
            # which it refreshes lazily (a folder's copy only once the folder
            # itself is opened and closed, as listing it here does), so two
            # looks a moment apart saw a folder's time move with nothing
            # written (M15-19; shown on windows-latest in run 44409573297,
            # where os.lstat was stable across three looks). `os.lstat` reads the path's own record, as
            # the root's `lstat` above does. On POSIX both are lstat(2).
            try:
                st = os.lstat(child.path)
            except OSError as exc:
                found[key] = Entry(kind="unreadable", error=f"{type(exc).__name__}: {exc.strerror}")
                continue
            if stat.S_ISLNK(st.st_mode):
                try:
                    target: str | None = str(Path(child.path).readlink())
                except OSError:
                    target = None
                found[key] = Entry(
                    kind="link",
                    mode=st.st_mode,
                    size=st.st_size,
                    mtime_ns=st.st_mtime_ns,
                    target=target,
                )
            elif stat.S_ISDIR(st.st_mode):
                found[key] = _entry(st, "dir")
                stack.append((child.path, sub))
            elif stat.S_ISREG(st.st_mode):
                digest: str | None = None
                error: str | None = None
                if hash_file(sub):
                    try:
                        digest = _hash(child.path)
                    except OSError as exc:
                        error = f"{type(exc).__name__}: {exc.strerror}"
                found[key] = Entry(
                    kind="file",
                    mode=st.st_mode,
                    size=st.st_size,
                    mtime_ns=st.st_mtime_ns,
                    sha256=digest,
                    error=error,
                )
            else:
                found[key] = _entry(st, "other")
    return found


def install_fingerprint(root: Path) -> dict[str, Entry]:
    """The install: contents hashed except under `Data/` and executables."""
    return fingerprint(root, hash_file=lambda parts: not contents_skipped(parts))


def store_fingerprint(path: Path) -> dict[str, Entry]:
    """wowlab's user data directory: sizes, modes and times, no contents."""
    return fingerprint(path, hash_file=lambda parts: False)


_FIELDS = ("kind", "mode", "size", "mtime_ns", "sha256", "target", "error")


def differences(
    before: dict[str, Entry], after: dict[str, Entry], limit: int = SHOWN_DIFFERENCES
) -> list[str]:
    """What changed from `before` to `after`, one line per path, sorted by
    path, at most `limit` lines and then one line counting the rest."""
    lines: list[str] = []
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key), after.get(key)
        if old == new:
            continue
        if old is None:
            lines.append(f"added    {key} ({new.kind if new else '?'})")
        elif new is None:
            lines.append(f"removed  {key} ({old.kind})")
        else:
            changed = []
            for name in _FIELDS:
                a, b = getattr(old, name), getattr(new, name)
                if a != b:
                    shown = (oct(a), oct(b)) if name == "mode" else (a, b)
                    changed.append(f"{name} {shown[0]!r} -> {shown[1]!r}")
            lines.append(f"changed  {key}: " + "; ".join(changed))
    if len(lines) > limit:
        rest = len(lines) - limit
        lines = [*lines[:limit], f"... and {rest} more"]
    return lines


# ─── the read commands ───────────────────────────────────────────────────────


@dataclass
class Ran:
    """One command's run, or one UI request."""

    what: str
    exit_code: int
    json_out: bool = True
    stdout: str = ""
    stderr: str = ""
    problem: str | None = None

    def check(self) -> None:
        """Set `problem` when the run is not what a read may end with."""
        if self.exit_code not in ALLOWED_EXITS:
            self.problem = f"exit {self.exit_code}"
        elif "Traceback (most recent call last)" in self.stderr:
            self.problem = "a traceback on stderr"
        elif self.json_out and self.stdout.strip():
            try:
                json.loads(self.stdout)
            except ValueError:
                self.problem = "stdout is not JSON"
        elif self.json_out and self.exit_code == 0:
            self.problem = "no JSON on stdout"


def _cli(*args: str) -> Ran:
    """`wowlab <args>` as a player runs it: this interpreter, the working
    directory off the import path, stdin closed, never `--yes`."""
    assert "--yes" not in args and "-y" not in args, args
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    done = subprocess.run(
        [sys.executable, "-P", "-m", "wowlab_core", *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        env=env,
        timeout=RUN_TIMEOUT_S,
        check=False,
    )
    ran = Ran(
        what="wowlab " + " ".join(args),
        exit_code=done.returncode,
        json_out="--json" in args,
        stdout=done.stdout.decode("utf-8", "replace"),
        stderr=done.stderr.decode("utf-8", "replace"),
    )
    ran.check()
    return ran


def _report(ran: Ran) -> dict[str, Any] | None:
    try:
        value = json.loads(ran.stdout)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _accounts(flavor_dir: Path) -> list[str]:
    folder = flavor_dir / "WTF" / "Account"
    try:
        with os.scandir(folder) as it:
            return sorted(
                e.name
                for e in it
                if e.is_dir(follow_symlinks=False) and e.name.casefold() != "savedvariables"
            )
    except OSError:
        return []


def _has_combat_log(flavor_dir: Path) -> bool:
    try:
        with os.scandir(flavor_dir / "Logs") as it:
            return any(e.name.startswith("WoWCombatLog") for e in it)
    except OSError:
        return False


def _names_cached(inst: install.Install) -> bool:
    """Whether `names fetch` would download nothing: every flavor with a
    version has every name table and art table cached for it (a flavor with no version is
    passed over without a request)."""
    for f in inst.flavors:
        if f.version is None:
            continue
        try:
            # M23-06: names fetch downloads the art tables too.
            wanted = (*gamedata.NAME_TABLES, *gamedata.ART_TABLES)
            if gamedata.missing_tables(wanted, f.version):
                return False
        except (ValueError, OSError):
            return False
    return True


def _character(report: dict[str, Any] | None) -> dict[str, Any] | None:
    """One character row of `char list --json`: one with a readable
    lab-addon record when there is one, else the first folder."""
    rows = [r for r in (report or {}).get("characters", []) if isinstance(r, dict)]
    with_record = [r for r in rows if r.get("place") == "file" and not r.get("error")]
    pick = with_record or rows
    return pick[0] if pick else None


@dataclass
class Sweep:
    ran: list[Ran] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    # Account and character folders seen, each with its placeholder, so the
    # summary for the release record names none of them (ADR-0019 amendment
    # of 2026-10-17: the account folder stays scrubbed).
    hidden: dict[str, str] = field(default_factory=dict)
    summary: list[str] = field(default_factory=list)

    def cli(self, *args: str, refused_ok: bool = False) -> Ran:
        """One run; with `refused_ok`, a plan the command refuses (exit 3,
        before the write gate) ends as a read may too: the fingerprints
        still prove it wrote nothing."""
        crew_read = args[:1] == ("crew",)
        before = None if crew_read else _crew_state()
        ran = _cli(*args)
        if refused_ok and ran.exit_code == 3 and ran.problem == "exit 3":
            ran.problem = None
        if before is not None and _crew_state() != before and ran.problem is None:
            ran.problem = "changed wowlab's crew database (only the crew commands may)"
        self.ran.append(ran)
        return ran

    def hide(self, kind: str, value: object) -> None:
        """Give `value` (an account or character folder) a placeholder."""
        text = str(value or "")
        if text and text not in self.hidden:
            n = sum(1 for v in self.hidden.values() if v.startswith(kind + "#")) + 1
            self.hidden[text] = f"{kind}#{n}"

    def hide_rows(self, report: dict[str, Any] | None, key: str, label: str) -> None:
        """Every account and character folder a report's rows name."""
        for r in (report or {}).get(key, []):
            if not isinstance(r, dict):
                continue
            self.hide("account", r.get("account"))
            name = r.get(label)
            if name:
                self.hide("character", name)
                if r.get("realm_folder"):  # the same placeholder, with its folder
                    self.hidden.setdefault(f"{r['realm_folder']}/{name}", self.hidden[str(name)])


def _version() -> str:
    try:
        return importlib.metadata.version("wowlab")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _login() -> str | None:
    try:
        return getpass.getuser() or None
    except (OSError, KeyError, ImportError):
        return None


def _scrubber(sweep: Sweep, root: Path) -> Callable[[str], str]:
    """Text with the install root as `<root>`, the home folder as `<home>`,
    the login as `<login>`, and every account and character folder and
    crew-book key the sweep met as `account#N` / `character#N` /
    `player#N`."""
    swaps: list[tuple[str, str]] = [(str(root), "<root>")]
    with contextlib.suppress(RuntimeError, KeyError, OSError):
        swaps.append((str(Path.home()), "<home>"))
    swaps += sorted(sweep.hidden.items(), key=lambda kv: -len(kv[0]))
    login = _login()
    if login and len(login) >= 3:
        swaps.append((login, "<login>"))

    def scrub(text: str) -> str:
        for old, new in swaps:
            text = text.replace(old, new)
        return text

    return scrub


# The runs whose output can hold other players' names or the player's notes
# (the crew book, docs/LAB_PLAN.md §20.5, "No real name through process"):
# a failure of one prints its exit code only, never its output (M19-02).
QUIET_RUNS = (
    "wowlab crew ",
    "wowlab spy ",
    "wowlab sv dump ",
    "wowlab snap diff ",
    "ui POST /api/run crew ",
    "ui POST /api/run spy ",
)


def failure_lines(sweep: Sweep, root: Path) -> list[str]:
    """One entry per run that did not end as a read may: the command and
    what went wrong, then the end of its stderr; for a run in `QUIET_RUNS`,
    the command (scrubbed as the release record is) and its exit code only."""
    scrub = _scrubber(sweep, root)
    lines: list[str] = []
    for r in sweep.ran:
        if not r.problem:
            continue
        if r.what.startswith(QUIET_RUNS):
            lines.append(f"{scrub(r.what)}: exit {r.exit_code} (output not shown)")
        else:
            lines.append(f"{r.what}: {r.problem}\n{r.stderr[-2000:]}")
    return lines


def record_summary(sweep: Sweep, root: Path, verdicts: list[str]) -> list[str]:
    """The lines for the release record: the verdicts, each run's exit code
    and command, and each skip, with the install root as `<root>`, the home
    folder as `<home>`, the login as `<login>`, and every account and
    character folder and crew-book key as `account#N` / `character#N` /
    `player#N`. It is all the sweep prints; only a failure's message names
    real paths, so it can be read on the terminal and is never pasted into
    the record (and a failure of a run in `QUIET_RUNS` prints no output)."""
    scrub = _scrubber(sweep, root)
    lines = ["--- L1 sweep, for the release record ---"]
    lines += [scrub(v) for v in verdicts]
    for ran in sweep.ran:
        flag = f"  !! {ran.problem}" if ran.problem else ""
        lines.append(scrub(f"exit {ran.exit_code:>3}  {ran.what}{flag}"))
    lines += [scrub(f"skipped  {note}") for note in sweep.skipped]
    lines += [f"excluded {name}: {why}" for name, why in EXCLUDED.items()]
    lines.append("--- end ---")
    return lines


def _cached(names: tuple[str, ...], version: str | None) -> bool:
    """Whether every table in `names` is cached for `version`, so a command
    that reads them downloads nothing."""
    if version is None:
        return False
    try:
        return not gamedata.missing_tables(names, version)
    except (ValueError, OSError):
        return False


def _offline_tables(f: install.Flavor, sweep: Sweep) -> None:
    """`looks races/options/show/compare` and `db2 head`, which download a
    table that is not cached: run only when every table they read is."""
    fl = ("--flavor", f.folder)
    if _cached(looks.REQUIRED_TABLES, f.version):
        races = _report(sweep.cli("looks", "races", *fl, "--json"))
        race = [r for r in (races or {}).get("races", []) if isinstance(r, dict)]
        if race:
            sweep.cli("looks", "options", *fl, "--json", "--", str(race[0]["id"]))
        else:
            sweep.skipped.append(f"looks options: no race in {f.folder}'s tables")
        saved = _report(sweep.cli("looks", "show", *fl, "--json"))
        named = [x["name"] for x in (saved or {}).get("looks", []) if isinstance(x, dict)]
        if len(named) >= 2:
            sweep.cli("looks", "compare", *fl, "--json", "--", str(named[0]), str(named[1]))
        else:
            sweep.skipped.append("looks compare: fewer than two saved looks")
    else:
        why = f"{f.folder}'s customization tables are not all cached, so it would go online"
        for leaf in ("races", "options", "show", "compare"):
            sweep.skipped.append(f"looks {leaf}: {why}")
    if _cached(("ChrClasses",), f.version):
        sweep.cli("db2", "head", "ChrClasses", "-n", "3", *fl, "--json")
    else:
        sweep.skipped.append(
            f"db2 head: ChrClasses is not cached for {f.folder}, so it would go online"
        )


def _crew(sweep: Sweep, ac: tuple[str, ...], where: str) -> None:
    """`crew list` for one account and `crew show` of its first player, the
    key hidden as `player#N` in everything the sweep prints (M19-02); and
    `crew matches`, whole and for that player (M20-09); and `crew prices`,
    whole and for one item (M22-12)."""
    listed = _report(sweep.cli("crew", "list", *ac, "--json"))
    keys = [
        str(p.get("key"))
        for p in (listed or {}).get("players", [])
        if isinstance(p, dict) and p.get("key")
    ]
    for key in keys:
        sweep.hide("player", key)
    # M25-09: one page, as the Crew tab reads it, with the new filters.
    sweep.cli(
        "crew",
        "list",
        *ac,
        *("--min-met", "2", "--limit", "100", "--offset", "100", "--sort", "seen"),
        *("--class", "mage", "--min-level", "1", "--max-level", "80", "--seen-since", "2020-01-01"),
        "--json",
    )
    sweep.cli("crew", "matches", *ac, "--json")
    sweep.cli("crew", "prices", *ac, "--json")
    sweep.cli("crew", "prices", *ac, "--json", "--", "2091")
    if keys:
        sweep.cli("crew", "show", *ac, "--json", "--", keys[0])
        sweep.cli("crew", "matches", *ac, "--json", "--", keys[0])
    else:
        sweep.skipped.append(f"crew show: {where} has no player in a crew book")


def _spy(sweep: Sweep, fl: tuple[str, ...], where: str) -> None:
    """`spy list` for one flavor and `spy show` of its first player, the
    key hidden as `player#N` in everything the sweep prints (M22-01)."""
    listed = _report(sweep.cli("spy", "list", *fl, "--json"))
    keys = [
        str(p.get("key"))
        for p in (listed or {}).get("players", [])
        if isinstance(p, dict) and p.get("key")
    ]
    for key in keys:
        sweep.hide("player", key)
    if keys:
        sweep.cli("spy", "show", *fl, "--json", "--", keys[0])
    else:
        sweep.skipped.append(f"spy show: {where} has no player Spy saw")


def run_install(inst: install.Install, sweep: Sweep) -> None:
    root = inst.root
    sweep.cli("doctor", "--json")
    sweep.cli("install", "show", "--json")
    # M22-11: reads wowlab's data folder only; asks Blizzard nothing.
    sweep.cli("blizzard", "status", "--json")
    # M23-08: wowlab's art folder, read only (no argument to `level`).
    sweep.cli("art", "list", "--json")
    sweep.cli("art", "level", "--json")
    # M22-19: a pasted share string is read as data; nothing of the install.
    sweep.cli("share", "show", "--json", "--", _SHARE_PROFILE)
    sweep.cli("share", "diff", "--json", "--", _SHARE_PROFILE, _SHARE_PROFILE)
    # M25-46: a loadout string (the macos-70058 capture's) read as data; no
    # --tree, so no table and nothing of the install.
    sweep.cli("talents", "decode", "--json", "--", _LOADOUT_STRING)
    sweep.cli("filemap", "gaps", "--json")
    sweep.cli("tree", "--install", "--json")
    sweep.hide_rows(_report(sweep.cli("char", "list", "--json")), "characters", "label")
    sweep.cli("char", "list", "--summary", "--json")
    sweep.cli("char", "link", "list", "--json")  # M21-03: every saved address
    # M25-48: the kept practice sessions and goals, from wowlab's practice.json.
    sweep.cli("log", "practice-trends", "--json")
    # M25-37: every desired-state file in wowlab's data folder, against the install.
    sweep.cli("state", "plan", "--json")
    sweep.cli("log", "practice-goal", "list", "--json")
    kept = _report(sweep.cli("char", "kept", "--json"))
    sweep.hide_rows(kept, "kept", "label")
    rows = [r for r in (kept or {}).get("kept", []) if isinstance(r, dict)]
    if rows:
        k = rows[0]
        kf = ("--flavor", str(k["flavor"])) if k.get("flavor") else ()
        who = ("--account", str(k["account"]), "--character", f"{k['realm_folder']}/{k['label']}")
        sweep.cli("char", "kept", *kf, *who, "--json")
    else:
        sweep.skipped.append("char kept --character: no character is kept only in a backup")
    profiles = _report(sweep.cli("profile", "list", "--json"))
    names = [p.get("name") for p in (profiles or {}).get("profiles", []) if isinstance(p, dict)]
    if names and names[0]:
        sweep.cli("profile", "show", "--json", "--", str(names[-1]))
    else:
        sweep.skipped.append("profile show: there is no profile")
    snaps = _report(sweep.cli("snap", "list", "--json"))
    count = len((snaps or {}).get("snapshots", []))
    if count:
        sweep.cli("snap", "show", "latest", "--json")
    else:
        sweep.skipped.append("snap show: the store holds no snapshot")
    if count >= 2:
        sweep.cli("snap", "diff", "--json", "--", "~1", "latest")
    else:
        sweep.skipped.append("snap diff: the store holds fewer than two snapshots")
    sweep.cli("snap", "verify", "--json")
    if _names_cached(inst):
        sweep.cli("names", "fetch", "--json")
    else:
        sweep.skipped.append("names fetch: a name table is not cached, so it would go online")
    for explained in (root / ".build.info", root / "Data"):
        sweep.cli("explain", "--json", "--", str(explained))


def run_flavors(inst: install.Install, sweep: Sweep) -> None:
    for f in inst.flavors:
        fl = ("--flavor", f.folder)
        sweep.cli("tree", *fl, "--json")
        sweep.cli("tree", "--explain", *fl, "--json")
        for rel in ("WTF/Config.wtf", "WTF/Account", "Interface/AddOns", "Logs"):
            sweep.cli("explain", *fl, "--verbose", "--json", "--", str(f.path / rel))
        cvars = _report(sweep.cli("cvar", "list", *fl, "--json"))
        items = [c for c in (cvars or {}).get("cvars", []) if isinstance(c, dict)]
        if items:
            sweep.cli("cvar", "get", *fl, "--json", "--", str(items[0]["name"]))
        else:
            sweep.skipped.append(f"cvar get: {f.folder} sets no CVar in Config.wtf")
        _offline_tables(f, sweep)
        sweep.cli("addons", "list", *fl, "--json")
        sweep.cli("addons", "check", *fl, "--json")
        # Reads every addon's Lua files and the game's API documentation in
        # the archives (M25-22).
        sweep.cli("addons", "scan", *fl, "--json")
        sweep.cli("addons", "crashes", *fl, "--json")
        # Reads only wowlab's own price history (M25-35).
        sweep.cli("market", "history", *fl, "--json")
        # Reads the flavor's QuestieDB and the cached item and zone tables
        # (M22-08); never `--fetch`, so it never goes online. Exit 1 where
        # there is nothing to search.
        sweep.cli("lookup", *fl, "--kind", "item", "--limit", "3", "--json", "--", "claw")
        sweep.cli("lookup", *fl, "--json", "--", "a")
        # Reads the game-data archives (M15-06); exit 1 where there are none.
        sweep.cli("casc", "stat", "--fdid", "1", *fl, "--json")
        sweep.cli("char", "kept", *fl, "--json")
        # M22-19: a CVar profile against the flavor's Config.wtf, read only.
        sweep.cli("share", "diff", "--config", *fl, "--json", "--", _SHARE_CVARS)
        if _has_combat_log(f.path):
            sweep.cli("log", "tail", "-n", "20", *fl, "--json")
            sweep.cli("log", "practice", *fl, "--json")
            sweep.cli("log", "practice", "--segment", "1", *fl, "--json")
            # M25-14: a segment compared with itself, and a window, read only.
            sweep.cli("log", "practice", "--segment", "1", "--with", "1", *fl, "--json")
            sweep.cli("log", "practice", "--since", "0", "--until", "4000000000", *fl, "--json")
        else:
            sweep.skipped.append(f"log tail: {f.folder} has no combat log")
            sweep.skipped.append(f"log practice: {f.folder} has no combat log")


def run_accounts(inst: install.Install, sweep: Sweep) -> None:
    for f in inst.flavors:
        fl = ("--flavor", f.folder)
        accounts = _accounts(f.path)
        for account in accounts:
            sweep.hide("account", account)
        if not accounts:
            sweep.skipped.append(f"account commands: {f.folder} has no account folder")
        for account in accounts:
            ac = (*fl, "--account", account)
            sweep.cli("cvar", "list", "--scope", "account", *ac, "--json")
            sweep.cli("binds", "list", *ac, "--json")
            sweep.cli("macros", "list", *ac, "--json")
            sweep.cli("macros", "check", *ac, "--json")
            listing = _report(sweep.cli("sv", "list", *ac, "--json"))
            sweep.hide_rows(listing, "files", "character_folder")
            sweep.cli("sv", "list", "--orphans", *ac, "--json")
            sweep.cli("sv", "list", "--unreadable", *ac, "--json")
            files = [
                x
                for x in (listing or {}).get("files", [])
                if isinstance(x, dict) and not x.get("backup")
            ]
            if files:
                smallest = min(files, key=lambda x: int(x.get("size", 0)))
                path = f.path / str(smallest["path"])
                sweep.cli("sv", "dump", "--install-only", *ac, "--json", "--", str(path))
            else:
                sweep.skipped.append(f"sv dump: {f.folder} {account} has no SavedVariables file")
            _crew(sweep, ac, f"{f.folder} {account}")
        _spy(sweep, fl, f.folder)


def run_characters(inst: install.Install, sweep: Sweep) -> None:
    for f in inst.flavors:
        fl = ("--flavor", f.folder)
        chars = _report(sweep.cli("char", "list", *fl, "--brief", "--json"))
        sweep.hide_rows(chars, "characters", "label")
        sweep.cli("char", "list", "--summary", *fl, "--json")
        row = _character(chars)
        if row is None:
            sweep.skipped.append(f"character commands: {f.folder} has no character folder")
            continue
        ch = (*fl, "--account", str(row["account"]), "--character")
        ch = (*ch, f"{row['realm_folder']}/{row['label']}")
        sweep.cli("cvar", "list", "--scope", "character", *ch, "--json")
        sweep.cli("binds", "list", *ch, "--json")
        sweep.cli("macros", "list", *ch, "--json")
        sweep.cli("macros", "check", *ch, "--json")
        sweep.cli("sv", "list", *ch, "--json")
        # M21-08: `char sim-export` reads only without --out, which the sweep never passes.
        # M25-36: `char simc` reads without --out, which the sweep never passes.
        # M25-39: `char pvp` reads wowlab's crew database and never syncs into it.
        for sub in (
            "show",
            "gear",
            "binds",
            "macros",
            "history",
            "sim-export",
            "simc",
            "pvp",
        ):
            sweep.cli("char", sub, *ch, "--json")
        # M25-31: the spellbook; icons from the cached tables only, never fetched.
        sweep.cli("char", "spells", *ch, "--json")
        # M21-03: the addresses saved for this character, from wowlab's links.json.
        sweep.cli("char", "link", "list", *ch, "--json")
        # M25-15: the note kept for this character, from wowlab's notes.json.
        sweep.cli("char", "note", "show", *ch, "--json")
        # M25-20: a proposal is checked against the character and the AddOns
        # folder, read only; nothing is planned or written.
        proposal = f'character = "{row["label"]}"\n[[change]]\nop = "unbind"\nkey = "CTRL-F"\n'
        sweep.cli("char", "proposal", *ch, "--json", "--", proposal)
        # M25-19: the plan run the Keybinds view makes of the same proposal,
        # as text: stdin closed and no --yes, so it plans and writes nothing
        # (exit 1, the plan declined), or refuses it (exit 3: a record that
        # cannot say which bindings file is in use, as the captures' can't).
        sweep.cli("binds", "coach", *ch, "--proposal", proposal, "--json", refused_ok=True)

        # M25-47: the character's recorded talents, read for a build no table
        # is cached for, so nothing is downloaded and wowlab's table database
        # is not built (with the tables there it would be, as `talents tree`'s).
        sweep.cli("talents", "char", *ch, "--build", _NO_TABLES_BUILD, "--json")
        # M22-05: the Live view's recap reads the logs, the store and the book.
        sweep.cli("live", "recap", *ch, "--json")
        # M22-11: what earlier fetches saved for this name; asks Blizzard nothing.
        sweep.cli("blizzard", "show", *fl, "--json", "--", str(row["label"]))
        # M25-33: the same name's saved gear against itself; with nothing
        # saved it says so (`absent`) and writes nothing; asks Blizzard nothing.
        label = str(row["label"])
        sweep.cli("blizzard", "compare", *fl, "--json", "--", label, label)
        # M23-08: the art resolver reads wowlab's art folder and the cache only.
        sweep.cli("art", "show", *ch, "--json")
        sweep.cli("art", "show", "--all", *fl, "--json")
        sweep.cli("art", "icons", *fl, "--json")
        sweep.cli("art", "choices", *ch, "--json")
        # M22-06: `char twink` downloads its game tables on a first run, so it
        # runs only when every one is already cached for this version.
        if _cached(twink.TABLES, f.version):
            sweep.cli("char", "twink", *ch, "--json")
        else:
            sweep.skipped.append(
                f"char twink: {f.folder}'s item tables are not cached, so it would go online"
            )
        if _has_combat_log(f.path):
            sweep.cli("binds", "coach", *ch, "--json")
        else:
            sweep.skipped.append(f"binds coach: {f.folder} has no combat log")


# ─── the UI's read endpoints ─────────────────────────────────────────────────


@dataclass
class _Ui:
    port: int
    token: str = field(repr=False)
    boot: str = field(repr=False)

    def request(
        self, method: str, path: str, body: dict[str, Any] | None = None, *, key: bool = True
    ) -> tuple[int, bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=RUN_TIMEOUT_S)
        try:
            headers = {"X-Wowlab-Session": self.token} if key else {}
            data = None
            if body is not None:
                data = json.dumps(body).encode("utf-8")
                headers["Content-Type"] = "application/json"
            conn.request(method, path, body=data, headers=headers)
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()


def _serving() -> Iterator[_Ui]:
    server = ui.make_server(timeout_s=RUN_TIMEOUT_S)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield _Ui(server.port, server.token, server.boot)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=30)


def _ui_get(sweep: Sweep, what: str, status: int, ok: bool) -> None:
    ran = Ran(f"{what} (HTTP {status})", 0, json_out=False)
    if not ok:
        ran.problem = f"HTTP {status}"
    sweep.ran.append(ran)


def _ui_run(client: _Ui, sweep: Sweep, command: list[str], params: dict[str, Any]) -> None:
    what = "ui POST /api/run " + " ".join(command) + (f" {params}" if params else "")
    crew_before = None if command[:1] == ["crew"] else _crew_state()
    status, body = client.request("POST", "/api/run", {"command": command, "params": params})
    if crew_before is not None and _crew_state() != crew_before:
        sweep.ran.append(Ran(what, -1, json_out=False, problem="changed wowlab's crew database"))
        return
    if status != 200:
        sweep.ran.append(Ran(what, -1, json_out=False, problem=f"HTTP {status}: {body[:200]!r}"))
        return
    answer = json.loads(body)
    ran = Ran(
        what,
        int(answer["exit_code"]),
        stdout=str(answer.get("stdout", "")),
        stderr=str(answer.get("stderr", "")),
    )
    ran.check()
    if answer.get("timed_out") or answer.get("truncated"):
        ran.problem = ran.problem or "timed out or cut"
    sweep.ran.append(ran)


def run_ui(inst: install.Install, sweep: Sweep) -> None:
    """The UI server's read requests, all with the session key, none with a
    confirm token."""
    for client in _serving():
        status, page = client.request("GET", f"/?boot={client.boot}", key=False)
        _ui_get(sweep, "ui GET /?boot=", status, status == 200 and b"wowlab-session" in page)
        status, _ = client.request("GET", "/", key=False)
        _ui_get(sweep, "ui GET /", status, status == 200)
        status, body = client.request("GET", "/api/commands")
        _ui_get(sweep, "ui GET /api/commands", status, status == 200)
        listed = json.loads(body) if status == 200 else {}
        leaves = {tuple(c["path"]): c for c in listed.get("commands", [])}
        status, body = client.request("GET", "/api/looks-page")
        # 200 with the page `looks page` wrote; 404 `no_page` without one;
        # 403 `not_a_page` for a file there that is not one. Never `token`.
        _ui_get(
            sweep,
            "ui GET /api/looks-page",
            status,
            status == 200 or (status in (403, 404) and b"page" in body),
        )
        # M22-05: the Live view's poll, answered in the server's own process.
        status, body = client.request("GET", "/api/live")
        _ui_get(sweep, "ui GET /api/live", status, status == 200 and b'"found"' in body)
        runs: list[tuple[list[str], dict[str, Any]]] = [
            (["doctor"], {}),
            (["install", "show"], {}),
            (["filemap", "gaps"], {}),
            (["tree"], {"whole_install": True}),
            (["snap", "list"], {}),
            (["char", "list"], {"brief": True}),
            (["char", "kept"], {}),
        ]
        for f in inst.flavors:
            fl = {"flavor": f.folder}
            runs += [
                (["tree"], fl),
                (["addons", "list"], fl),
                (["addons", "check"], fl),
                (["addons", "scan"], fl),
                (["addons", "crashes"], fl),
                (["cvar", "list"], fl),
                (["sv", "list"], fl),
                (["char", "list"], {**fl, "summary": True}),
                (["lookup"], {**fl, "query": "claw", "limit": "3"}),
                (["live", "recap"], fl),
            ]
            accounts = _accounts(f.path)
            for account in accounts:
                sweep.hide("account", account)
            runs += [(["crew", "list"], {**fl, "account": a}) for a in accounts]
            # M25-09: the page the Crew tab reads first.
            runs += [
                (["crew", "list"], {**fl, "account": a, "limit": 100, "min_met": 2})
                for a in accounts
            ]
            runs.append((["spy", "list"], fl))
        for command, params in runs:
            leaf = leaves.get(tuple(command))
            if leaves and leaf is None:
                sweep.ran.append(Ran("ui " + " ".join(command), -1, problem="not listed"))
                continue
            _ui_run(client, sweep, command, params)


# ─── the sweep ───────────────────────────────────────────────────────────────


# Each named group runs under the same fingerprint check on its own fixture copy.
def _groups() -> dict[str, Callable[[install.Install, Sweep], None]]:
    return {
        "install": run_install,
        "flavors": run_flavors,
        "accounts": run_accounts,
        "characters": run_characters,
        "ui": run_ui,
    }


def sweep_and_compare(root: Path, data_dir: Path, *, group: str | None = None) -> Sweep:
    """Fingerprint, run every read, fingerprint again; fail on a change in
    the install, then in `data_dir`, then on a run that ended badly."""
    inst = install.discover(root)
    before = install_fingerprint(inst.root)
    data_before = store_fingerprint(data_dir)
    sweep = Sweep()
    try:
        groups = _groups()
        for run in groups.values() if group is None else [groups[group]]:
            run(inst, sweep)
    finally:
        after = install_fingerprint(inst.root)
        data_after = store_fingerprint(data_dir)
    hashed = sum(1 for e in before.values() if e.sha256 is not None)
    changed = differences(before, after)
    data_changed = data_differences(data_before, data_after, data_dir)
    flagged = [r for r in sweep.ran if r.problem]
    verdicts = [
        f"wowlab {_version()}; flavors: "
        + ", ".join(f"{f.folder} {f.version}" for f in inst.flavors),
        f"install: {len(before)} paths, {hashed} files hashed; "
        + ("unchanged" if not changed else f"CHANGED ({len(changed)} lines in the failure)"),
        "user data directory: " + ("unchanged" if not data_changed else "CHANGED"),
        f"runs: {len(sweep.ran)}, flagged: {len(flagged)}",
    ]
    sweep.summary = record_summary(sweep, inst.root, verdicts)
    print("\n" + "\n".join(sweep.summary))
    assert not changed, "the install changed (L1):\n" + "\n".join(changed)
    assert not data_changed, f"wowlab's user data directory {data_dir} changed:\n" + "\n".join(
        data_changed
    )
    bad = failure_lines(sweep, inst.root)
    assert not bad, "runs that did not end as a read may:\n" + "\n".join(bad)
    return sweep


# ─── live ────────────────────────────────────────────────────────────────────


def live_root() -> Path:
    """The install `WOWLAB_WOW_ROOT` names; skips when it is unset or is not
    an install wowlab can read."""
    value = os.environ.get(install.ENV_ROOT, "")
    if not value.strip():
        pytest.skip(f"set {install.ENV_ROOT} to the install to run the L1 sweep")
    try:
        inst = install.discover(Path(value))
    except install.InstallError as exc:
        pytest.skip(f"{install.ENV_ROOT} is not an install wowlab can read: {exc}")
    if not inst.flavors:
        pytest.skip(f"{install.ENV_ROOT} names an install with no flavor folder")
    return inst.root


def _client_closed(inst: install.Install) -> None:
    names: list[str] = []
    for f in inst.flavors:
        names += guard._client_names(f.path)
    state = process.client_state(
        [inst.root], flavor_folders=[f.folder for f in inst.flavors], extra_names=names
    )
    if state is not process.ClientState.NOT_RUNNING:
        pytest.fail(f"the game client is {state.value}: quit it (and the Battle.net app) first")


@pytest.mark.live
def test_live_l1_sweep_changes_nothing_in_the_install() -> None:
    root = live_root()
    _client_closed(install.discover(root))
    sweep_and_compare(root, snapshot.user_data_dir())


# ─── constructed ─────────────────────────────────────────────────────────────


def test_live_root_skips_without_the_variable_constructed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(install.ENV_ROOT, raising=False)
    with pytest.raises(pytest.skip.Exception, match="set WOWLAB_WOW_ROOT"):
        live_root()
    monkeypatch.setenv(install.ENV_ROOT, "   ")
    with pytest.raises(pytest.skip.Exception, match="set WOWLAB_WOW_ROOT"):
        live_root()


def test_live_root_skips_on_a_folder_that_is_not_an_install_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(install.ENV_ROOT, str(tmp_path))
    with pytest.raises(pytest.skip.Exception, match="not an install"):
        live_root()
    monkeypatch.setenv(install.ENV_ROOT, str(tmp_path / "missing"))
    with pytest.raises(pytest.skip.Exception, match="not an install"):
        live_root()


def _tree(tmp_path: Path) -> Path:
    """A constructed install-shaped tree: a flavor with WTF, an executable
    bundle and a Data/ folder."""
    root = tmp_path / "World of Warcraft"
    (root / FLAVOR / "WTF").mkdir(parents=True)
    (root / FLAVOR / "WTF" / "Config.wtf").write_bytes(b'SET a "1"\n')
    app = root / FLAVOR / "World of Warcraft.app" / "Contents" / "MacOS"
    app.mkdir(parents=True)
    (app / "World of Warcraft").write_bytes(b"constructed")
    (root / "Data" / "data").mkdir(parents=True)
    (root / "Data" / "data" / "data.000").write_bytes(b"0123456789")
    (root / ".build.info").write_bytes(b"constructed\n")
    return root


def _same_times(path: Path, st: os.stat_result) -> None:
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


def test_fingerprint_is_stable_and_hashes_only_what_it_should_constructed(
    tmp_path: Path,
) -> None:
    root = _tree(tmp_path)
    first = install_fingerprint(root)
    assert differences(first, install_fingerprint(root)) == []
    config = first[f"{FLAVOR}/WTF/Config.wtf"]
    assert config.sha256 == hashlib.sha256(b'SET a "1"\n').hexdigest()
    assert first["Data/data/data.000"].sha256 is None
    assert first["Data/data/data.000"].size == 10
    assert first[f"{FLAVOR}/World of Warcraft.app/Contents/MacOS/World of Warcraft"].sha256 is None
    assert first[".build.info"].sha256 is not None
    assert first["."].kind == "dir" and first[f"{FLAVOR}/WTF"].kind == "dir"


def test_same_size_same_time_content_change_is_found_constructed(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    target = root / FLAVOR / "WTF" / "Config.wtf"
    folder_st = target.parent.stat()
    st = target.stat()
    before = install_fingerprint(root)
    target.write_bytes(b'SET a "2"\n')  # same size
    _same_times(target, st)
    _same_times(target.parent, folder_st)
    lines = differences(before, install_fingerprint(root))
    assert len(lines) == 1
    assert lines[0].startswith(f"changed  {FLAVOR}/WTF/Config.wtf: sha256 ")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_mode_change_is_found_constructed(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    target = root / FLAVOR / "WTF" / "Config.wtf"
    before = install_fingerprint(root)
    target.chmod(0o600 if (target.stat().st_mode & 0o777) != 0o600 else 0o644)
    lines = differences(before, install_fingerprint(root))
    assert len(lines) == 1 and "mode " in lines[0] and "sha256" not in lines[0]


def test_directory_time_change_is_found_constructed(tmp_path: Path) -> None:
    """A temp file made and removed again leaves only the folder's mtime."""
    root = _tree(tmp_path)
    folder = root / FLAVOR / "WTF"
    before = install_fingerprint(root)
    st = folder.stat()
    os.utime(folder, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    lines = differences(before, install_fingerprint(root))
    assert lines == [
        f"changed  {FLAVOR}/WTF: mtime_ns {st.st_mtime_ns!r} -> {st.st_mtime_ns + 1_000_000_000!r}"
    ]


def test_added_and_removed_paths_are_found_constructed(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    folder = root / FLAVOR / "WTF"
    folder_st = folder.stat()
    before = install_fingerprint(root)
    (folder / "Config.wtf").unlink()
    (folder / "Config.wtf.lock").write_bytes(b"")
    _same_times(folder, folder_st)
    lines = differences(before, install_fingerprint(root))
    assert lines == [
        f"removed  {FLAVOR}/WTF/Config.wtf (file)",
        f"added    {FLAVOR}/WTF/Config.wtf.lock (file)",
    ]


def _tree_over_ticks(tmp_path: Path) -> Path:
    """`_tree`, but each step a clock tick after the one before, as on a
    loaded runner: each folder's time is then a later child's, not its own
    creation's (M15-19)."""
    root = tmp_path / "World of Warcraft"
    steps: list[Callable[[], object]] = [
        lambda: (root / FLAVOR / "WTF").mkdir(parents=True),
        lambda: (root / FLAVOR / "WTF" / "Config.wtf").write_bytes(b'SET a "1"\n'),
        lambda: (root / FLAVOR / "World of Warcraft.app" / "Contents" / "MacOS").mkdir(
            parents=True
        ),
        lambda: (
            root / FLAVOR / "World of Warcraft.app" / "Contents" / "MacOS" / "World of Warcraft"
        ).write_bytes(b"constructed"),
        lambda: (root / "Data" / "data").mkdir(parents=True),
        lambda: (root / "Data" / "data" / "data.000").write_bytes(b"0123456789"),
        lambda: (root / ".build.info").write_bytes(b"constructed\n"),
    ]
    for step in steps:
        step()
        time.sleep(0.03)
    return root


def test_two_looks_at_a_tree_built_over_several_ticks_agree_constructed(
    tmp_path: Path,
) -> None:
    """On Windows a DirEntry's stat of a folder is the parent listing's copy
    of its times, refreshed only once the folder itself is listed, so the
    sweep's first look saw older folder times than its second (M15-19, run
    44409573297). Each path's own record is read instead."""
    root = _tree_over_ticks(tmp_path)
    first = install_fingerprint(root)
    for key, entry in first.items():
        assert entry.mtime_ns == (root / key).lstat().st_mtime_ns, key
    assert differences(first, install_fingerprint(root)) == []


def test_a_file_created_removed_or_rewritten_is_found_constructed(tmp_path: Path) -> None:
    """The three writes the sweep exists to catch, with no folder time put
    back, on a tree whose folder times the M15-19 change reads differently."""
    root = _tree_over_ticks(tmp_path)
    wtf = root / FLAVOR / "WTF"
    for write, expected in [
        (lambda: (wtf / "new.txt").write_bytes(b"x"), f"added    {FLAVOR}/WTF/new.txt (file)"),
        (lambda: (wtf / "new.txt").unlink(), f"removed  {FLAVOR}/WTF/new.txt (file)"),
        (lambda: (wtf / "Config.wtf").write_bytes(b'SET a "22"\n'), f"{FLAVOR}/WTF/Config.wtf: "),
    ]:
        before = install_fingerprint(root)
        write()
        lines = differences(before, install_fingerprint(root))
        assert any(expected in line for line in lines), (expected, lines)


def test_data_and_executables_compare_by_size_and_time_constructed(tmp_path: Path) -> None:
    """Contents under Data/ and in an executable are not hashed (documented):
    a same-size, same-time rewrite there is not seen, a size change is."""
    root = _tree(tmp_path)
    blob = root / "Data" / "data" / "data.000"
    st = blob.stat()
    before = install_fingerprint(root)
    blob.write_bytes(b"9876543210")
    _same_times(blob, st)
    assert differences(before, install_fingerprint(root)) == []
    blob.write_bytes(b"01234567890")
    _same_times(blob, st)
    lines = differences(before, install_fingerprint(root))
    assert lines == ["changed  Data/data/data.000: size 10 -> 11"]


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_links_are_recorded_not_followed_constructed(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "big").write_bytes(b"x")
    (root / FLAVOR / "Interface").symlink_to(outside, target_is_directory=True)
    first = install_fingerprint(root)
    link = first[f"{FLAVOR}/Interface"]
    assert link.kind == "link" and link.target == str(outside)
    assert not any(k.startswith(f"{FLAVOR}/Interface/") for k in first)


@pytest.mark.skipif(
    sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="POSIX permissions, and not as root",
)
def test_a_folder_that_cannot_be_listed_keeps_its_entry_constructed(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    locked = root / FLAVOR / "WTF"
    locked.chmod(0)
    try:
        first = install_fingerprint(root)
        assert differences(first, install_fingerprint(root)) == []
    finally:
        locked.chmod(0o755)
    entry = first[f"{FLAVOR}/WTF"]
    assert entry.kind == "dir" and entry.error is not None and "not listed" in entry.error
    assert f"{FLAVOR}/WTF/Config.wtf" not in first


def test_missing_root_is_empty_and_its_creation_is_found_constructed(tmp_path: Path) -> None:
    data = tmp_path / "data"
    before = store_fingerprint(data)
    assert before == {}
    (data / "store").mkdir(parents=True)
    (data / "store" / "x").write_bytes(b"1")
    lines = differences(before, store_fingerprint(data))
    assert lines == ["added    . (dir)", "added    store (dir)", "added    store/x (file)"]
    assert store_fingerprint(data)["store/x"].sha256 is None


def test_differences_are_capped_constructed() -> None:
    before = {f"f{i:03}": Entry(kind="file", size=i) for i in range(50)}
    lines = differences(before, {}, limit=5)
    assert lines[:5] == [f"removed  f{i:03} (file)" for i in range(5)]
    assert lines[5] == "... and 45 more"


def test_a_run_that_ends_badly_is_flagged_constructed() -> None:
    cases = [
        (Ran("a", 0, stdout='{"x": 1}'), None),
        (Ran("b", 1, stdout='{"error": "x"}'), None),
        (Ran("c", 2, stdout=""), "exit 2"),
        (Ran("d", 3, stdout="{}"), "exit 3"),
        (Ran("e", 0, stdout="not json"), "stdout is not JSON"),
        (Ran("f", 0, stdout=""), "no JSON on stdout"),
        (Ran("g", 1, stderr="Traceback (most recent call last):\n"), "a traceback on stderr"),
        (Ran("h", 0, json_out=False, stdout="text"), None),
    ]
    for ran, problem in cases:
        ran.check()
        assert ran.problem == problem, ran.what


def _crew_build() -> Any:
    """`parser/_crew_build.py`, the constructed crew books (M19-02)."""
    parser = str(Path(__file__).resolve().parent / "parser")
    if parser not in sys.path:
        sys.path.insert(0, parser)
    import _crew_build

    return _crew_build


def _copy_install(tmp_path: Path) -> Path:
    """The captured flavor `macos-70888` copied into `tmp_path` as an
    install, with a captured combat log and the captured Spy files (M22-01)
    beside it and a constructed Data/
    and executable bundle."""
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FLAVOR)
    shutil.copytree(LOG_CAPTURE, root / FLAVOR / "Logs")
    shutil.copytree(SPY_CAPTURE, root / FLAVOR / "WTF" / "Account", dirs_exist_ok=True)
    app = root / FLAVOR / "World of Warcraft.app" / "Contents" / "MacOS"
    app.mkdir(parents=True)
    (app / "World of Warcraft").write_bytes(b"constructed")
    (root / "Data" / "data").mkdir(parents=True)
    (root / "Data" / "data" / "data.000").write_bytes(b"constructed")
    return root


# The tables planted in the redirected cache for the capture's version
# (constructed: real recorded tables, filed under a build key they were not
# recorded for), so `names fetch`, `looks` and `db2 head` run with nothing
# to download.
PLANTED: dict[str, str] = {
    "ChrRaces": "ChrRaces.1.60.1.70058.csv",
    "ChrClasses": "ChrClasses.1.60.1.70058.csv",
    "ChrSpecialization": "ChrSpecialization.1.60.1.70058.subset.csv",
    "SkillLine": "SkillLine.1.60.1.70058.subset.csv",
    **{
        name: f"{name}.1.60.1.70009.csv"
        for name in looks.REQUIRED_TABLES
        if name not in ("ChrRaces", "ChrClasses")
    },
}
DEAD_PROXY = "http://127.0.0.1:9"  # nothing listens: any request fails at once


@pytest.fixture
def captured_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """`_copy_install`, with HOME and every user data variable pointing into
    `tmp_path`, so the children's user data directory is there too, and
    this process's (which `_names_cached` and `_cached` read) is the same
    one. Every proxy variable names a dead proxy, so a command that went
    online would fail rather than reach wago.tools."""
    home = tmp_path / "home"
    home.mkdir()
    for name in (
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "XDG_DATA_HOME",
        # On Windows platformdirs asks the shell for the folder (not the
        # variables above) unless one of these overrides is set.
        "WIN_PD_OVERRIDE_LOCAL_APPDATA",
        "WIN_PD_OVERRIDE_APPDATA",
    ):
        monkeypatch.setenv(name, str(home))
    for name in (
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "ALL_PROXY",
        "https_proxy",
        "http_proxy",
        "all_proxy",
    ):
        monkeypatch.setenv(name, DEAD_PROXY)
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    # The children's user data directory is under tmp_path, or nothing runs:
    # `snap create` below would otherwise write into the real store.
    probe = subprocess.run(
        [
            sys.executable,
            "-P",
            "-c",
            "import platformdirs; print(platformdirs.user_data_path('wowlab'))",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        timeout=60,
        text=True,
    )
    child_data = Path(probe.stdout.strip())
    if tmp_path.resolve() not in child_data.resolve().parents:
        pytest.skip(f"the user data directory does not follow the redirect here: {child_data}")
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: child_data)
    monkeypatch.delenv(install.ENV_FLAVOR, raising=False)
    root = _copy_install(tmp_path)
    # A constructed crew book in the account's WowLab.lua (M19-02; ADR-0036
    # term 3: built at run time, invented keys only), so `crew show` runs.
    book = _crew_build()
    sv = root / FLAVOR / "WTF" / "Account" / ACCOUNT / "SavedVariables" / "WowLab.lua"
    sv.write_bytes(book.account_file(book.book({book.KEY_A: book.player(note=book.NOTE)})))
    version = install.discover(root).flavors[0].version
    assert version is not None
    tables = child_data / "gamedata" / "tables" / version
    tables.mkdir(parents=True)
    for name, recorded in PLANTED.items():
        shutil.copy2(WAGO / recorded, tables / f"{name}.csv")
    # M23-06: the art tables `names fetch` also downloads, constructed (no
    # recording of them is committed for this version).
    for name in gamedata.ART_TABLES:
        (tables / f"{name}.csv").write_bytes(f"ID,{name}Column\n1,2\n".encode())
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.chdir(tmp_path)
    # A character kept only in a backup (constructed): a copy of the captured
    # character folder, snapshotted into the redirected store, then removed,
    # so `snap show`, `char history` and `char kept --character` have data.
    # A profile adds a second snapshot, for `snap diff` and `profile show`.
    characters = root / FLAVOR / "WTF" / "Account" / ACCOUNT / "1"
    shutil.copytree(characters / CHARACTER, characters / KEPT)
    took = _cli("snap", "create", "--flavor", FLAVOR, "--json")
    assert took.exit_code == 0, took.stderr
    shutil.rmtree(characters / KEPT)
    saved = _cli("profile", "save", "--preset", "ui", "--flavor", FLAVOR, "--json", "--", "l1sweep")
    assert saved.exit_code == 0, saved.stderr
    return root, home


def _leaves() -> list[str]:
    """Every command of the CLI, as `"snap show"`."""
    import typer

    from wowlab_core import cli

    return [" ".join(path) for path in ui._read_tree(typer.main.get_command(cli.app))]


# The independent cases verify that their declared CLI leaves actually ran
# or were skipped for the documented reason. Some commands run in several
# groups with different scopes (for example, cvar list).
GROUP_LEAVES = {
    "install": {
        "doctor",
        "install show",
        "blizzard status",
        "art list",
        "art level",
        "share show",
        "share diff",
        "talents decode",
        "filemap gaps",
        "tree",
        "char list",
        "char link list",
        "log practice-trends",
        "state plan",
        "log practice-goal list",
        "char kept",
        "profile list",
        "profile show",
        "snap list",
        "snap show",
        "snap diff",
        "snap verify",
        "names fetch",
        "explain",
    },
    "flavors": {
        "tree",
        "explain",
        "cvar list",
        "cvar get",
        "looks races",
        "looks options",
        "looks show",
        "looks compare",
        "db2 head",
        "addons list",
        "addons check",
        "addons scan",
        "addons crashes",
        "market history",
        "lookup",
        "casc stat",
        "char kept",
        "share diff",
        "log tail",
        "log practice",
    },
    "accounts": {
        "cvar list",
        "binds list",
        "macros list",
        "macros check",
        "sv list",
        "sv dump",
        "crew list",
        "crew matches",
        "crew prices",
        "crew show",
        "spy list",
        "spy show",
    },
    "characters": {
        "char list",
        "cvar list",
        "binds list",
        "macros list",
        "macros check",
        "sv list",
        "char show",
        "char gear",
        "char binds",
        "char macros",
        "char history",
        "char sim-export",
        "char simc",
        "char pvp",
        "char spells",
        "char link list",
        "char note show",
        "char proposal",
        "binds coach",
        "talents char",
        "live recap",
        "blizzard show",
        "blizzard compare",
        "art show",
        "art icons",
        "art choices",
        "char twink",
    },
    "ui": set(),
}


def test_every_cli_leaf_has_a_sweep_group_or_exclusion_constructed() -> None:
    assert GROUP_LEAVES.keys() == _groups().keys()
    assert set(_leaves()) == set(EXCLUDED).union(*GROUP_LEAVES.values())


@pytest.mark.parametrize("with_questiedb", [False, True], ids=["capture", "questiedb"])
@pytest.mark.parametrize("group", GROUP_LEAVES)
def test_sweep_group_changes_nothing_constructed(
    captured_install: tuple[Path, Path],
    group: str,
    with_questiedb: bool,
) -> None:
    """Each fixture variant gets every group, including the UI, independently."""
    from _questie_build import place, slice_toc

    root, home = captured_install
    if with_questiedb:
        place(root / FLAVOR, slice_toc())
    if group == "characters":
        # As in the live sweep, char pvp reads an already synced crew book.
        seeded = _cli("crew", "list", "--flavor", FLAVOR, "--account", ACCOUNT, "--json")
        assert seeded.exit_code == 0, seeded.stderr
    sweep = sweep_and_compare(root, home, group=group)
    ran = {r.what: r for r in sweep.ran}
    skipped = {reason.split(":", 1)[0] for reason in sweep.skipped}
    for leaf in GROUP_LEAVES[group]:
        if leaf not in skipped:
            assert any(w == f"wowlab {leaf}" or w.startswith(f"wowlab {leaf} ") for w in ran), leaf

    summary = "\n".join(sweep.summary)
    for secret in (ACCOUNT, CHARACTER, KEPT, str(root), str(home), str(root.parent)):
        assert secret not in summary, secret
    assert len([x for x in sweep.summary if x.startswith("exit ")]) == len(sweep.ran)
    assert "install: " in summary and "; unchanged" in summary
    assert "excluded db2 builds: " in summary

    # Only these leaves are expected to skip on a fully populated capture.
    assert skipped <= {"looks compare", "char twink"}
    if group == "install":
        assert f"--character 1/{KEPT}" in " ".join(
            w for w in ran if w.startswith("wowlab char kept")
        )
        assert "account#1" in summary and sweep.hidden[KEPT] in summary and "<root>" in summary
        (fetch,) = [r for w, r in ran.items() if w.startswith("wowlab names fetch")]
        assert fetch.exit_code == 0, fetch.stderr
        report = json.loads(fetch.stdout)
        assert report["fetched"] == 0
        assert {t["status"] for f in report["flavors"] for t in f["tables"]} == {"cached"}
    if group == "accounts":
        key = _crew_build().KEY_A
        (shown,) = [r for w, r in ran.items() if w.startswith("wowlab crew show ")]
        assert shown.exit_code == 0 and key in shown.what
        assert key not in summary and "player#1" in summary
    if group == "flavors" and with_questiedb:
        lookups = [r for w, r in ran.items() if w.startswith("wowlab lookup ")]
        assert lookups and all(r.exit_code == 0 for r in lookups)
        claw = json.loads(lookups[0].stdout)
        assert claw["questiedb"]["state"] == "read" and claw["total"] >= 1
    if group == "ui":
        for started in (
            "ui GET /api/live",
            "ui POST /api/run live recap",
            "ui POST /api/run char list",
            "ui POST /api/run crew list",
            "ui POST /api/run lookup",
            "ui POST /api/run spy list",
        ):
            assert any(w.startswith(started) for w in ran), started
        if with_questiedb:
            assert all(
                r.exit_code == 0 for w, r in ran.items() if w.startswith("ui POST /api/run lookup")
            )


# ─── graders of the sweep's own checks (stand-in commands) ───────────────────


@pytest.fixture
def stand_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Path, Path, dict[str, Callable[[tuple[str, ...]], int]]]]:
    """A copied install, a data folder, and stand-ins for the commands and
    the UI: each command only records its argv and runs the effect named
    for its first word, if any, which returns its exit code."""
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: tmp_path / "data")
    root = _copy_install(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    effects: dict[str, Callable[[tuple[str, ...]], int]] = {}

    def command(*args: str) -> Ran:
        effect = effects.get(args[0])
        ran = Ran("wowlab " + " ".join(args), effect(args) if effect else 0, json_out=False)
        ran.check()
        return ran

    module = sys.modules[__name__]
    monkeypatch.setattr(module, "_cli", command)
    monkeypatch.setattr(module, "run_ui", lambda inst, sweep: None)
    yield root, data, effects


def test_stand_in_sweep_passes_when_nothing_changes_constructed(
    stand_in: tuple[Path, Path, dict[str, Callable[[tuple[str, ...]], int]]],
) -> None:
    root, data, _ = stand_in
    assert sweep_and_compare(root, data).ran


def test_names_fetch_does_not_run_when_a_name_table_is_missing_constructed(
    stand_in: tuple[Path, Path, dict[str, Callable[[tuple[str, ...]], int]]],
) -> None:
    """The data folder's cache is empty: `names fetch` would download, so it
    is not run, and the skip says why."""
    root, data, _ = stand_in
    sweep = sweep_and_compare(root, data)
    assert not [r.what for r in sweep.ran if r.what.startswith("wowlab names fetch")]
    assert [s for s in sweep.skipped if s.startswith("names fetch:")] == [
        "names fetch: a name table is not cached, so it would go online"
    ]


def test_names_fetch_runs_when_every_name_table_is_cached_constructed(
    stand_in: tuple[Path, Path, dict[str, Callable[[tuple[str, ...]], int]]],
) -> None:
    """Every name table is in the data folder's cache (constructed: empty
    files, which is all the gate looks at): `names fetch` runs once."""
    root, data, _ = stand_in
    version = install.discover(root).flavors[0].version
    assert version is not None
    tables = data / "gamedata" / "tables" / version
    tables.mkdir(parents=True)
    for name in (*gamedata.NAME_TABLES, *gamedata.ART_TABLES):
        (tables / f"{name}.csv").write_bytes(b"")
    sweep = sweep_and_compare(root, data)
    assert [r.what for r in sweep.ran if r.what.startswith("wowlab names fetch")] == [
        "wowlab names fetch --json"
    ]
    assert not [s for s in sweep.skipped if s.startswith("names fetch:")]


def test_a_command_that_writes_into_the_install_fails_the_sweep_constructed(
    stand_in: tuple[Path, Path, dict[str, Callable[[tuple[str, ...]], int]]],
) -> None:
    root, data, effects = stand_in
    config = root / FLAVOR / "WTF" / "Config.wtf"

    def write(args: tuple[str, ...]) -> int:
        with config.open("ab") as f:
            f.write(b"\n")
        return 0

    effects["cvar"] = write
    with pytest.raises(AssertionError, match=r"the install changed \(L1\)"):
        sweep_and_compare(root, data)


def test_a_command_that_writes_into_the_data_folder_fails_the_sweep_constructed(
    stand_in: tuple[Path, Path, dict[str, Callable[[tuple[str, ...]], int]]],
) -> None:
    root, data, effects = stand_in

    def touch(args: tuple[str, ...]) -> int:
        (data / "store").mkdir(exist_ok=True)
        return 0

    effects["doctor"] = touch
    with pytest.raises(AssertionError, match=r"user data directory .* changed"):
        sweep_and_compare(root, data)


@pytest.mark.parametrize("code", [2, 3, -9])
def test_a_command_that_exits_badly_fails_the_sweep_constructed(
    stand_in: tuple[Path, Path, dict[str, Callable[[tuple[str, ...]], int]]], code: int
) -> None:
    root, data, effects = stand_in
    effects["doctor"] = lambda args: code
    with pytest.raises(
        AssertionError, match=rf"did not end as a read may:\n\s*wowlab doctor --json: exit {code}"
    ):
        sweep_and_compare(root, data)


@pytest.mark.parametrize("state", [process.ClientState.RUNNING, process.ClientState.UNKNOWN])
def test_a_running_or_unknown_client_fails_not_skips_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: process.ClientState
) -> None:
    inst = install.discover(_copy_install(tmp_path))
    monkeypatch.setattr(process, "client_state", lambda *a, **k: state)
    try:
        with pytest.raises(pytest.fail.Exception, match=f"the game client is {state.value}"):
            _client_closed(inst)
    except pytest.skip.Exception as skipped:
        # A skip would read as "not run" in the release record, not as a
        # failure: it must fail.
        pytest.fail(f"a {state.value} client skipped the sweep instead of failing it: {skipped}")


def test_a_closed_client_lets_the_sweep_go_on_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inst = install.discover(_copy_install(tmp_path))
    seen: list[tuple[Any, ...]] = []

    def probe(*args: Any, **kwargs: Any) -> process.ClientState:
        seen.append((args, kwargs))
        return process.ClientState.NOT_RUNNING

    monkeypatch.setattr(process, "client_state", probe)
    _client_closed(inst)
    ((args, kwargs),) = seen
    assert list(args[0]) == [inst.root]
    assert kwargs["flavor_folders"] == [FLAVOR]
    assert "World of Warcraft" in kwargs["extra_names"]


def test_names_cached_is_false_on_an_empty_cache_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: tmp_path / "data")
    inst = install.discover(_copy_install(tmp_path))
    assert not _names_cached(inst)
    assert not _cached(looks.REQUIRED_TABLES, inst.flavors[0].version)
    sweep = Sweep()
    monkeypatch.setattr(sys.modules[__name__], "_cli", lambda *a: pytest.fail(f"ran {a}"))
    _offline_tables(inst.flavors[0], sweep)
    assert [s.split(":")[0] for s in sweep.skipped] == [
        "looks races",
        "looks options",
        "looks show",
        "looks compare",
        "db2 head",
    ]


def test_record_summary_holds_no_folder_or_path_constructed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Constructed names: an account folder, a character folder with its
    realm folder, a home folder holding the install, and a login."""
    home = Path("/Users/labloginz") if os.sep == "/" else Path("C:\\Users\\labloginz")
    root = home / "Games" / "World of Warcraft"
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(getpass, "getuser", lambda: "labloginz")
    account, character, realm = "90000001#6", "Labchard-Labrealmg", "1"
    sweep = Sweep()
    sweep.hide("account", account)
    sweep.hide_rows(
        {"characters": [{"account": account, "realm_folder": realm, "label": character}]},
        "characters",
        "label",
    )
    sv = (
        root / FLAVOR / "WTF" / "Account" / account / realm / character / "SavedVariables" / "X.lua"
    )
    sweep.ran += [
        Ran(f"wowlab binds list --account {account} --character {realm}/{character} --json", 0),
        Ran(f"wowlab sv dump --install-only --account {account} --json -- {sv}", 1),
        Ran(f"wowlab explain --json -- {root / 'Data'}", 0),
        Ran("wowlab char list --json", 2, problem="exit 2"),
    ]
    sweep.skipped.append(f"sv dump: {FLAVOR} {account} has no SavedVariables file")
    lines = record_summary(sweep, root, [f"install {root} by labloginz"])
    text = "\n".join(lines)
    for secret in (account, character, str(root), str(home), "labloginz"):
        assert secret not in text, secret
    assert "--account account#1 --character character#1 --json" in text
    assert "<root>" in text and "<login>" in text
    assert "exit   2  wowlab char list --json  !! exit 2" in text
    assert f"skipped  sv dump: {FLAVOR} account#1 has no SavedVariables file" in text


def test_a_failed_crew_dump_or_diff_run_prints_its_exit_code_only_constructed() -> None:
    """M19-02 (§20.5, "No real name through process"): a failure of a crew
    command, `sv dump` or `snap diff` prints the exit code and the scrubbed
    command, never its stdout or stderr; any other failure keeps its stderr."""
    root = Path("/constructed/World of Warcraft")
    secret = "constructed player text"
    sweep = Sweep()
    sweep.hide("player", "Inventeda-Fakerealm")
    sweep.ran += [
        Ran("wowlab crew list --json", 1, stdout=secret, stderr=secret, problem="exit 1"),
        Ran(
            "wowlab crew show --json -- Inventeda-Fakerealm",
            2,
            stdout=secret,
            stderr=f"wowlab: no player {secret}",
            problem="exit 2",
        ),
        Ran(
            f"wowlab sv dump --install-only --json -- {root}/x.lua",
            3,
            stderr=secret,
            problem="exit 3",
        ),
        Ran("wowlab snap diff --json -- ~1 latest", 0, stdout=secret, problem="stdout is not JSON"),
        Ran("ui POST /api/run crew list {}", 1, stderr=secret, problem="exit 1"),
        Ran("wowlab doctor --json", 2, stderr="doctor's own error", problem="exit 2"),
        Ran("wowlab crew list --json", 0),
    ]
    lines = failure_lines(sweep, root)
    text = "\n".join(lines)
    assert secret not in text and "Inventeda-Fakerealm" not in text
    assert lines[:5] == [
        "wowlab crew list --json: exit 1 (output not shown)",
        "wowlab crew show --json -- player#1: exit 2 (output not shown)",
        "wowlab sv dump --install-only --json -- <root>/x.lua: exit 3 (output not shown)",
        "wowlab snap diff --json -- ~1 latest: exit 0 (output not shown)",
        "ui POST /api/run crew list {}: exit 1 (output not shown)",
    ]
    assert lines[5] == "wowlab doctor --json: exit 2\ndoctor's own error"
    assert len(lines) == 6


def test_only_the_crew_database_may_change_under_the_data_directory_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one exemption of the data directory check (M20-01): what a crew
    read writes under `crew/`, and the folders made on the way, pass; any
    other change under the data directory is still found."""
    data = tmp_path / "data"
    monkeypatch.setattr(snapshot, "user_data_dir", lambda: data / "wowlab")
    (data / "wowlab" / "store").mkdir(parents=True)
    (data / "wowlab" / "store" / "kept").write_bytes(b"x")
    before = store_fingerprint(data)
    time.sleep(0.01)
    crew = data / "wowlab" / "crew" / "_flavor_"
    crew.mkdir(parents=True)
    (crew / "ACCOUNT.sqlite").write_bytes(b"constructed")
    after = store_fingerprint(data)
    assert differences(before, after) != []
    assert data_differences(before, after, data) == []
    (data / "wowlab" / "store" / "added").write_bytes(b"y")
    found = data_differences(before, store_fingerprint(data), data)
    assert any("store/added" in line for line in found)
    assert not [line for line in found if "crew" in line]
    # The database's copies and journal pass; a stray file under crew/ fails.
    (crew / "ACCOUNT.sqlite.daily-2026-11-19").write_bytes(b"copy")
    (crew / "ACCOUNT.sqlite-journal").write_bytes(b"")
    found = data_differences(before, store_fingerprint(data), data)
    assert found and all("crew" not in line for line in found)  # only store/ is found
    (crew / "stray.txt").write_bytes(b"z")
    (data / "wowlab" / "crew" / "stray.sqlite").write_bytes(b"z")
    found = data_differences(before, store_fingerprint(data), data)
    assert any("stray.txt" in line for line in found)
    assert any("crew/stray.sqlite" in line for line in found)


def test_a_command_other_than_a_crew_read_may_not_touch_the_crew_database_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Outside the crew reads, `crew/` must stay as it was: the sweep flags
    a command that changes it (a stand-in command, constructed)."""
    data = tmp_path / "data"
    monkeypatch.setattr(snapshot, "user_data_dir", lambda: data / "wowlab")
    crew = data / "wowlab" / "crew" / "_flavor_"
    crew.mkdir(parents=True)

    def touching(*args: str) -> Ran:
        (crew / "ACCOUNT.sqlite").write_bytes(b"changed by " + " ".join(args).encode())
        return Ran("wowlab " + " ".join(args), 0)

    monkeypatch.setattr(sys.modules[__name__], "_cli", touching)
    sweep = Sweep()
    assert sweep.cli("char", "list").problem == (
        "changed wowlab's crew database (only the crew commands may)"
    )
    assert sweep.cli("crew", "list").problem is None
