"""L2, repository-wide: nothing under `lab/` writes files except the gate (M10-11).

`wowlab_core.guard` is the only code that writes into an install (ADR-0021).
Two other modules write, and only under the user data directory: `snapshot`
(its store) and `gamedata` (its cache). Tests write their synthetic trees in
`tmp_path`. Everywhere else under `lab/`, a write site is a finding unless it
is listed in `ALLOWED` below with the reason it cannot reach an install.

A write site is:

- a reference to `write_text`, `write_bytes`, `unlink`, `rmtree`, `os.replace`,
  `os.rename`, `os.remove`, `shutil.copy*` or `shutil.move` in code (comments
  and strings do not count, and a reference counts even when it is not
  called, so passing `os.unlink` as a callback is caught);
- a name imported from `os` or `shutil` that writes (`from os import replace`);
- an `open(...)`, `io.open`, `os.fdopen` or `Path.open(...)` whose mode writes
  (`w`, `a`, `x` or `+`), or whose mode is not a literal; an `os.open` whose
  flags write (`O_WRONLY`, `O_RDWR`, `O_CREAT`, `O_APPEND`, `O_TRUNC`) or are
  not spelled with `os.O_*` names;
- an aliased or star import of `os` or `shutil`, a `getattr(os, ...)` or
  `getattr(shutil, ...)`, and `__import__` / `importlib.import_module` of a
  writing module (each hides the names above from a reader);
- any import of a module whose job is writing files or running programs
  (`tempfile`, `subprocess`, `sqlite3`, `zipfile`, `tarfile`, `shelve`, `dbm`,
  `logging.handlers`), and `logging.FileHandler`, `io.FileIO`, `extractall`,
  `unpack_archive` and `make_archive` referenced anywhere;
- `make_private_dirs`, imported or referenced anywhere (M16-78): `snapshot`'s
  folder maker, which creates folders wherever it is pointed, so each use
  outside the exempt modules needs its own reason here;
- `.replace(target)` or `.rename(target)` with one argument, positional or
  keyword (Path's forms; `str.replace` takes two);
- the same `os` writers reached through `posix` or `nt` (what `os`
  re-exports), and the `os` functions that start programs (`system`, `popen`,
  `spawn*`, `exec*`, `posix_spawn*`, `fork`) or write otherwise (`write`,
  `chflags`, `setxattr`, `removexattr`, ...);
- `open`, `builtins.open` or `io.open` referenced without being called
  (`f = open`), `from io import open` and `from builtins import open`, calls
  to `exec`, `eval` and `compile`, and imports of `mmap` and `ctypes` (the
  latter is also the no-FFI rule, L7).

The scanner is graded first on constructed inline sources (writers it must
find, reads it must pass) and on the exempt modules, which are full of real
write sites, so an empty result on the rest of the tree means something.
"""

from __future__ import annotations

import ast
import io
import tokenize
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
LAB = REPO / "lab"

# Files that write on purpose, and where.
EXEMPT_FILES: dict[str, str] = {
    "lab/core/src/wowlab_core/guard.py": "the write gate into an install (ADR-0021)",
    "lab/core/src/wowlab_core/snapshot.py": "its own store under the user data directory (§6.9)",
    "lab/core/src/wowlab_core/gamedata.py": "its own cache under the user data directory (§6.6)",
}

# (repo-relative file, the offending source line stripped) -> why it is safe.
# An entry that no longer matches a hit fails the test too.
_LOOKSTORE = "lab/core/src/wowlab_core/lookstore.py"
_LOOKS_DIR = (
    "saved looks (§13.2, M11-06): only inside LookStore.root, the user data directory's "
    "looks/ folder, which save() refuses before and after creating it when it or any "
    "folder above it holds .build.info or .flavor.info"
)
_TALENTSTORE = "lab/core/src/wowlab_core/talentstore.py"
_PLANS_DIR = (
    "saved talent plans (§14.3, M25-45): only inside PlanStore.root, the user data "
    "directory's talents/ folder, which save() refuses before and after creating it when it "
    "or any folder above it holds .build.info or .flavor.info"
)
_MARKETSTORE = "lab/core/src/wowlab_core/marketstore.py"
_MARKET_FILE = (
    "the price history (M25-35): only market/prices.json in the user data directory (or the "
    "path a test gives), whose folder write() refuses, before and after creating it, when it or "
    "any folder above it holds .build.info or .flavor.info"
)
_LINKSTORE = "lab/core/src/wowlab_core/linkstore.py"
_LINKS_FILE = (
    "saved links (M21-03): only links.json in the user data directory (or the path a test "
    "gives), whose folder write() refuses, before and after creating it, when it or any "
    "folder above it holds .build.info or .flavor.info"
)
_NOTESTORE = "lab/core/src/wowlab_core/notestore.py"
_NOTES_FILE = (
    "saved notes (M25-15): only notes.json in the user data directory (or the path a test "
    "gives), whose folder write() refuses, before and after creating it, when it or any "
    "folder above it holds .build.info or .flavor.info"
)
_PRACTICESTORE = "lab/core/src/wowlab_core/practicestore.py"
_PRACTICE_FILE = (
    "practice sessions and goals (M25-48): only practice.json in the user data directory (or "
    "the path a test gives), whose folder write() refuses, before and after creating it, when "
    "it or any folder above it holds .build.info or .flavor.info"
)
_DESIREDSTATE = "lab/core/src/wowlab_core/desiredstate.py"
_STATE_FILE = (
    "desired-state files (M25-37): only the one .toml file `state import` writes, under the "
    "user data directory's state/ folder or at the --out path the player names, which write() "
    "refuses, before and after creating its folder, when it or any folder above it holds "
    ".build.info or .flavor.info"
)
_ARTSTORE = "lab/core/src/wowlab_core/artstore.py"
_ART_DIR = (
    "the art store (ADR-0041 (4), M23-05): only inside ArtStore.root, the user data "
    "directory's art/ folder (or the folder a test gives), refused before and after it is "
    "made when it or any folder above it holds .build.info or .flavor.info, and when it or "
    "its images/ folder is a link"
)
_LOOKSPAGE = "lab/core/src/wowlab_core/lookspage.py"
_PAGE_FILE = (
    "the looks page (§13.2, ADR-0027, M11-07): only at the file `wowlab looks page` "
    "was given with --out, or pages/looks.html under the user data directory; "
    "write_page runs lookstore.refuse_install on the file and on its folder before and "
    "after creating it, refusing when it or any folder above it holds .build.info or "
    ".flavor.info, and the command runs it before doing any work"
)
_CASCFILES = "lab/core/src/wowlab_core/cascfiles.py"
_CASC_FILE = (
    "`wowlab casc cat` (§17.1, M15-06): only inside casc/<product>-<version>/ under the "
    "user data directory, both parts checked as safe folder names; check_out refuses a "
    "path outside that folder as written or resolved, in an install "
    "(lookstore.refuse_install), through a link below casc/, or in characters/, before "
    "the folder is made and again after; an existing file is never replaced"
)
_CHAR_FILE = (
    "`wowlab char model` (§17.1's one exemption, §17.6, M15-11): only inside "
    "casc/<product>-<version>/characters/ under the user data directory, the account, realm "
    "and character parts checked by safe_name; check_character refuses a path outside "
    "characters/ as written or resolved, in an install (lookstore.refuse_install), through a "
    "link or a file anywhere below casc/, or that is a link or not a regular file, before the "
    "folder is made and again after"
)
_BOTH = " (casc cat's write_new, and char model's replace_derived: " + _CHAR_FILE + ")"
_DB2LAKE = "lab/core/src/wowlab_core/db2lake.py"
_LAKE_DIR = (
    "the db2lake (§14.2, ADR-0028, M12-03): only the lake directory (default the user data "
    "directory's db2lake/ folder) and <build>.sqlite in it (with SQLite's -journal beside "
    "it); the directory is refused before and after it is created, and the database file "
    "with every symlink resolved before every connection, when it or any folder above it "
    "holds .build.info or .flavor.info; the file and any -journal, -wal or -shm beside it "
    "are refused when hard-linked (or, for the three, a symlink), since SQLite writes them "
    "in place; the connection's authorizer refuses every ATTACH (and so VACUUM INTO), "
    "DETACH and PRAGMA but the module's own (table_info aside), so no statement run "
    "through the lake opens another file; another build's file is attached read-only (mode=ro)"
)
_UI = "lab/core/src/wowlab_core/ui/__init__.py"
_UI_RUN = (
    "`wowlab ui` (ADR-0029, M13-24): starts only the same `wowlab` (this interpreter by "
    "absolute path, `-P -m wowlab_core`) with an argv list and no shell, built from the "
    "Click leaf's declared parameters; every leaf that declares --yes, `ui`, `log tail "
    "--follow`, `looks page --out`, `casc cat --out` and `snap export` are refused, so the child writes "
    "only what the CLI "
    "itself writes, never into an install outside the gate; the server writes no file"
)
_CLI = "lab/core/src/wowlab_core/cli/_common.py"
_CLI_UI = "lab/core/src/wowlab_core/cli/_cmd_ui.py"
_BROWSER = (
    "`wowlab ui` (ADR-0029, M13-24): webbrowser.open takes a URL, not a file mode; it "
    "opens the owner's browser at the server's loopback URL and writes no file"
)
_WINJOB = "lab/core/src/wowlab_core/ui/_winjob.py"
_JOB = (
    "`wowlab ui` (ADR-0029, M13-24, fix round 1): Windows only, a Job Object around the "
    "server's own run (kernel32 CreateJobObjectW, SetInformationJobObject, "
    "AssignProcessToJobObject, TerminateJobObject, CloseHandle; ntdll NtResumeProcess), "
    "all on handles the module created; it opens no other process and writes no file (L7)"
)
_SNAPARCHIVE = "lab/core/src/wowlab_core/snaparchive.py"
_EXPORT_FILE = (
    "`wowlab snap export` (M16-04): only the one new file the player named, created with "
    "O_CREAT | O_EXCL | O_NOFOLLOW (an existing file or a link is never written through) "
    "through a descriptor on its folder, held to be the folder guard's inside-any-install "
    "rule and an inside-the-store check examined (POSIX); both checks run again once the "
    "file exists, before a byte is written. Import reads an archive only and extracts "
    "nothing to a path; what it adds goes through the store"
)
_EXPORT_CLEANUP = (
    _EXPORT_FILE + "; after a failure, only while its name (in the held folder, POSIX; by "
    "path elsewhere) still names the file this export created, by device and inode, and "
    "is not a link: an install's file reached through a swapped folder is never removed"
)
_CREWDB = "lab/core/src/wowlab_core/crewdb.py"
_CREW_DB = (
    "wowlab's crew database (§21.3, ADR-0039, M20-01): only <user data>/wowlab/crew/<flavor "
    "folder>/<account folder>.sqlite, its daily copies and the copy kept before a schema "
    "change beside it (and SQLite's -journal); each name is one discovered folder name, "
    "never a separator or '..', and the path is refused unless it resolves under the "
    "resolved crew/ folder with no link on the way, and when the file is a link, not a "
    "regular file, or has a second hard link; folders 0700 and files 0600; --adopt moves "
    "a file only from one crew/ folder to another"
)
_SIMEXPORT = "lab/core/src/wowlab_core/simexport.py"
_SIM_FILE = (
    "`wowlab char sim-export --out` (M21-08) and `wowlab char simc --out` (M25-36): only "
    "<user data>/wowlab/sim-exports/<name>, "
    "<name> a plain file name (letters, digits, '.', '_' and '-', no separator, no '..'); "
    "the folder is refused before and after it is made when it or any folder above it holds "
    ".build.info or .flavor.info, and when it is a link; the file is refused when it is a "
    "link or not a regular file; `wowlab ui` refuses --out"
)
_BNET = "lab/core/src/wowlab_core/bnet.py"
_HTTPSGET = "lab/core/src/wowlab_core/httpsget.py"
_BNET_FILES = (
    "Blizzard profiles (M22-11, ADR-0040 (2)): only <user config>/wowlab/blizzard/client.json "
    "(the player's API client, 0600) and <user data>/wowlab/blizzard/profiles/"
    "<32 hex>/<stamp>-<8 hex>.json (saved fetches); every folder is refused before and after "
    "it is made, and before anything in it is removed, when it or any folder above it holds "
    ".build.info or .flavor.info, and when it is a link; the file is refused when it is a link "
    "or not a regular file"
)
_ARTSGDB = "lab/core/src/wowlab_core/artsgdb.py"
_ARTSGDB_FILES = (
    "SteamGridDB (M23-06, ADR-0041 (2)): only <user config>/wowlab/steamgriddb-key/key.json "
    "(the player's key, 0600, in a folder of its own since M24-05; moved there from "
    "<user config>/wowlab/steamgriddb/key.json) and <user data>/wowlab/steamgriddb/games.json, "
    "failed.json, "
    "requests.lock and lists/<id>-<kind>.json (the kept search, failures, request lock and "
    "lists); every folder is refused before and after it is made, and "
    "before the key is removed, when it or any folder above it holds .build.info or "
    ".flavor.info, and when it is a link; the file is refused when it is a link or not a "
    "regular file"
)
_ADDONFETCH = "lab/core/src/wowlab_core/addonfetch.py"
_ADDONFETCH_FILES = (
    "addon site keys (M25-24, ADR-0043 (1)): only <user config>/wowlab/addon-keys/<site>.json "
    "(the player's key, 0600, the folder 0700), <site> a lower-case word from the packaged "
    "addon_sources.toml; the folder is refused before and after it is made, and before a key "
    "is removed, when it or any folder above it holds .build.info or .flavor.info, and when "
    "it is a link; the file is refused when it is a link or not a regular file"
)
_ADDONARCHIVE = "lab/core/src/wowlab_core/addonarchive.py"
_ADDONARCHIVE_FILES = (
    "downloaded addon archives (M25-25, ADR-0043 (5)): only <user data>/wowlab/addon-archives/"
    "<sha256>.zip (0600, the folder 0700), named by the bytes' own SHA-256; the folder is "
    "refused before and after it is made when it or any folder above it holds .build.info or "
    ".flavor.info, and when it is a link; never the install, which only guard writes"
)
_ADDONMANAGER = "lab/core/src/wowlab_core/addonmanager.py"
_ADDONMANAGER_FILES = (
    "wowlab's record of addons (M25-25): only <user data>/wowlab/addons-state.json (0600), "
    "its pins and install records; the folder is refused when it or any folder above it holds "
    ".build.info or .flavor.info, and the file when it is a link; the addon files themselves "
    "are written only through guard"
)
_SHARE = "lab/core/src/wowlab_core/sharestring.py"
_SHARE_FILES = (
    "saved share strings (M22-19): only <user data>/wowlab/shares/<date>-<kind>-<12 hex>.txt "
    "(or the folder a test gives), whose folder save() refuses, before and after creating it, "
    "when it or any folder above it holds .build.info or .flavor.info"
)
_ADVICE = "lab/core/src/wowlab_core/advice.py"
_ADVICE_FILES = (
    "advice packets (M25-20, ADR-0032 stage one): only <user data>/wowlab/advice/<flavor>/"
    "<account>/<realm>/<character>.txt (or the folder a test gives), each part one folder "
    "name checked by packet_path, whose folder save() refuses, before and after creating "
    "it, when it or any folder above it holds .build.info or .flavor.info"
)
_MCP = "lab/core/src/wowlab_core/mcp.py"
_MCP_FILES = (
    "`wowlab mcp` (M25-40, ADR-0049): only <user data>/wowlab/mcp/calls.jsonl and "
    "calls.1.jsonl (the call log, 0600), <user config>/wowlab/mcp/switches.json (the crew "
    "switch, 0600, written only by `wowlab mcp allow|deny`) and <user data>/wowlab/"
    "proposals/<UTC time>-<12 hex>.toml (a proposal the validator accepted, never "
    "replacing one); every folder is refused before and after it is made when it or any "
    "folder above it holds .build.info or .flavor.info, and when it is a link; the file is "
    "refused when it is a link or not a regular file"
)
_MCP_RUN = (
    "`wowlab mcp` (M25-40, ADR-0049): starts only the same `wowlab` (this interpreter by "
    "absolute path, `-P -m wowlab_core`) with an argv list and no shell, built from a fixed "
    "table of read-only reports (`--json`) and the tool's declared arguments (no value "
    "starting with '-', positionals after `--`), its input closed; the child writes only "
    "what those read commands write, never into an install"
)
ALLOWED: dict[tuple[str, str], str] = {
    (_ADVICE, "from wowlab_core.snapshot import make_private_dirs"): _ADVICE_FILES
    + "; imports the folder maker for the advice folder only",
    (_ADVICE, "make_private_dirs(where)"): _ADVICE_FILES
    + "; the packet's folder and its missing parents (0700 under the user data directory)",
    (_ADVICE, 'with temporary.open("xb") as handle:'): _ADVICE_FILES
    + "; a new temp name beside the packet (x mode)",
    (_ADVICE, "temporary.replace(target)"): _ADVICE_FILES + "; the temp file onto it, whole",
    (_ADVICE, "temporary.unlink(missing_ok=True)"): _ADVICE_FILES + "; its own temp file",
    (_MCP, "import subprocess"): _MCP_RUN,
    (_MCP, "from wowlab_core.snapshot import make_private_dirs"): _MCP_FILES
    + "; imports the folder maker for the mcp and proposals folders only",
    (_MCP, "make_private_dirs(folder, outside=outside)"): _MCP_FILES
    + "; the mcp and proposals folders and their missing parents (0700, the config "
    "folder's too)",
    (
        _MCP,
        "fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_BINARY, 0o600)",
    ): _MCP_FILES + "; a new temp name beside the file (O_EXCL, no link followed, 0600)",
    (_MCP, 'with os.fdopen(fd, "wb") as handle:'): _MCP_FILES + "; that temp file",
    (_MCP, "tmp.replace(path)"): _MCP_FILES + "; the temp file onto the file, whole",
    (_MCP, "tmp.unlink(missing_ok=True)"): _MCP_FILES + "; its own temp file",
    (_MCP, "path.unlink(missing_ok=True)"): _MCP_FILES
    + "; a proposal this call kept, removed when the call could not be logged",
    (_MCP, "fd = os.open(path, os.O_RDONLY | _O_NOFOLLOW | _O_BINARY | _O_NONBLOCK)"): (
        _MCP_FILES + "; this opens a file read-only (O_RDONLY, no link followed, no wait on a "
        "pipe) and writes nothing"
    ),
    (_MCP, "self.path.replace(folder / _LOG_PREVIOUS)"): _MCP_FILES
    + "; the full call log moved aside as calls.1.jsonl, in its own folder",
    (_MCP, "fd = os.open(self.path, _LOG_FLAGS, 0o600)"): _MCP_FILES
    + "; the call log, appended to (O_APPEND, created 0600, no link followed)",
    (_MCP, 'with os.fdopen(fd, "ab") as handle:'): _MCP_FILES + "; the call log",
    (_SHARE, "from wowlab_core.snapshot import make_private_dirs"): _SHARE_FILES
    + "; imports the folder maker for the shares folder only",
    (_SHARE, "make_private_dirs(folder)"): _SHARE_FILES
    + "; the shares folder and its missing parents (0700 under the user data directory)",
    (_SHARE, 'with temporary.open("xb") as handle:'): _SHARE_FILES
    + "; a new temp name beside the file (x mode)",
    (_SHARE, "temporary.replace(target)"): _SHARE_FILES + "; the temp file onto it, whole",
    (_SHARE, "temporary.unlink(missing_ok=True)"): _SHARE_FILES + "; its own temp file",
    (_BNET, "from wowlab_core.snapshot import make_private_dirs"): _BNET_FILES
    + "; imports the folder maker for the blizzard folder only",
    (_BNET, "make_private_dirs(folder, outside=outside)  # 0700 (M16-78)"): (
        _BNET_FILES + "; the blizzard folders and their missing parents (0700, the config "
        "folder's too)"
    ),
    (
        _BNET,
        "fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_BINARY, 0o600)",
    ): _BNET_FILES + "; a new temp name beside the file (O_EXCL, no link followed, 0600)",
    (_BNET, 'with os.fdopen(fd, "wb") as handle:'): _BNET_FILES + "; that temp file",
    (_BNET, "tmp.replace(path)"): _BNET_FILES + "; the temp file onto the file, whole",
    (_BNET, "tmp.unlink(missing_ok=True)"): _BNET_FILES + "; its own temp file",
    (_BNET, "fd = os.open(path, os.O_RDONLY | _O_NOFOLLOW | _O_BINARY | _O_NONBLOCK)"): (
        _BNET_FILES + "; this opens a file read-only (O_RDONLY, no link followed, no wait on a "
        "pipe) and writes nothing"
    ),
    (_BNET, "path.unlink()"): _BNET_FILES + "; `blizzard logout`: client.json only",
    (_BNET, "old.unlink(missing_ok=True)"): _BNET_FILES
    + "; a saved fetch older than the newest KEEP_FETCHES of its character",
    (_ADDONFETCH, "from wowlab_core.snapshot import make_private_dirs"): _ADDONFETCH_FILES
    + "; imports the folder maker for the addon-keys folder only",
    (_ADDONFETCH, "make_private_dirs(folder, outside=True)"): _ADDONFETCH_FILES
    + "; the addon-keys folder and its missing parents (0700)",
    (_ADDONFETCH, "folder.chmod(0o700)"): _ADDONFETCH_FILES
    + "; an addon-keys folder already there narrowed to 0700 (POSIX)",
    (
        _ADDONFETCH,
        "fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_BINARY, 0o600)",
    ): _ADDONFETCH_FILES + "; a new temp name beside the key file (O_EXCL, no link followed, 0600)",
    (_ADDONFETCH, 'with os.fdopen(fd, "wb") as handle:'): _ADDONFETCH_FILES + "; that temp file",
    (_ADDONFETCH, "tmp.replace(path)"): _ADDONFETCH_FILES + "; the temp file onto the key, whole",
    (_ADDONFETCH, "tmp.unlink(missing_ok=True)"): _ADDONFETCH_FILES + "; its own temp file",
    (_ADDONFETCH, "fd = os.open(path, os.O_RDONLY | _O_NOFOLLOW | _O_BINARY | _O_NONBLOCK)"): (
        _ADDONFETCH_FILES + "; this opens a key file read-only (O_RDONLY, no link followed, "
        "no wait on a pipe) and writes nothing"
    ),
    (_ADDONFETCH, "path.unlink()"): _ADDONFETCH_FILES
    + "; `addons key remove <site>`: that site's key file only",
    # M25-25: an addon's release archive, kept by its hash, and the record
    # of pins and installs, both in wowlab's own data folder.
    (_ADDONARCHIVE, "import zipfile"): _ADDONARCHIVE_FILES
    + "; zipfile only reads an archive from memory here (io.BytesIO), never a file",
    (_ADDONARCHIVE, "with zf.open(info) as handle:"): _ADDONARCHIVE_FILES
    + "; this reads one archive member from memory, read mode, and writes nothing",
    (_ADDONARCHIVE, "from wowlab_core.snapshot import make_private_dirs"): _ADDONARCHIVE_FILES
    + "; imports the folder maker for the addon-archives folder only",
    (_ADDONARCHIVE, "make_private_dirs(folder)"): _ADDONARCHIVE_FILES
    + "; the addon-archives folder and its missing parents (0700)",
    (
        _ADDONARCHIVE,
        "fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_BINARY, 0o600)",
    ): _ADDONARCHIVE_FILES + "; a new temp file beside the archive, never one already there",
    (_ADDONARCHIVE, 'with os.fdopen(fd, "wb") as handle:'): _ADDONARCHIVE_FILES
    + "; that temp file",
    (_ADDONARCHIVE, "tmp.replace(path)"): _ADDONARCHIVE_FILES
    + "; the temp file onto the archive's name, whole",
    (_ADDONARCHIVE, "tmp.unlink(missing_ok=True)"): _ADDONARCHIVE_FILES + "; its own temp file",
    (_ADDONARCHIVE, "fd = os.open(path, os.O_RDONLY | _O_NOFOLLOW | _O_BINARY | _O_NONBLOCK)"): (
        _ADDONARCHIVE_FILES + "; this opens a kept archive read-only (O_RDONLY, no link "
        "followed, no wait on a pipe) and writes nothing"
    ),
    (_ADDONMANAGER, "from wowlab_core.snapshot import make_private_dirs"): _ADDONMANAGER_FILES
    + "; imports the folder maker for the user data folder only",
    (_ADDONMANAGER, "make_private_dirs(folder)"): _ADDONMANAGER_FILES
    + "; the user data folder and its missing parents (0700)",
    (
        _ADDONMANAGER,
        "fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_BINARY, 0o600)",
    ): _ADDONMANAGER_FILES + "; a new temp file beside the record, never one already there",
    (_ADDONMANAGER, 'with os.fdopen(fd, "wb") as handle:'): _ADDONMANAGER_FILES
    + "; that temp file",
    (_ADDONMANAGER, "tmp.replace(path)"): _ADDONMANAGER_FILES
    + "; the temp file onto the record, whole",
    (_ADDONMANAGER, "tmp.unlink(missing_ok=True)"): _ADDONMANAGER_FILES + "; its own temp file",
    (_ADDONMANAGER, "fd = os.open(path, os.O_RDONLY | _O_NOFOLLOW | _O_BINARY | _O_NONBLOCK)"): (
        _ADDONMANAGER_FILES + "; this opens the record read-only and writes nothing"
    ),
    (_ADDONMANAGER, "fd = os.open(longpath.extended(path), os.O_RDONLY | flags)"): (
        _ADDONMANAGER_FILES + "; this opens an installed addon file read-only (`flags` is "
        "O_RDONLY with O_BINARY, O_NOFOLLOW, O_NONBLOCK and O_CLOEXEC: no link followed, no "
        "wait on a pipe), checked by fstat to be the file lstat saw, and writes nothing"
    ),
    (_ARTSGDB, "from wowlab_core.snapshot import make_private_dirs"): _ARTSGDB_FILES
    + "; imports the folder maker for the steamgriddb folders only",
    (_ARTSGDB, "make_private_dirs(folder, outside=outside)"): _ARTSGDB_FILES
    + "; the steamgriddb folders and their missing parents (0700, the config folder's too)",
    (
        _ARTSGDB,
        "fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_BINARY, 0o600)",
    ): _ARTSGDB_FILES + "; a new temp name beside the file (O_EXCL, no link followed, 0600)",
    (_ARTSGDB, 'with os.fdopen(fd, "wb") as handle:'): _ARTSGDB_FILES + "; that temp file",
    (_ARTSGDB, "tmp.replace(path)"): _ARTSGDB_FILES + "; the temp file onto the file, whole",
    (_ARTSGDB, "tmp.unlink(missing_ok=True)"): _ARTSGDB_FILES + "; its own temp file",
    (_ARTSGDB, "fd = os.open(path, os.O_RDONLY | _O_NOFOLLOW | _O_BINARY | _O_NONBLOCK)"): (
        _ARTSGDB_FILES + "; this opens a file read-only (O_RDONLY, no link followed, no wait on "
        "a pipe) and writes nothing"
    ),
    (_ARTSGDB, "path.unlink()"): _ARTSGDB_FILES + "; `art key remove`: key.json only",
    (_ARTSGDB, "old.rename(new)"): _ARTSGDB_FILES
    + "; M24-05: <user config>/wowlab/steamgriddb/key.json renamed to "
    "<user config>/wowlab/steamgriddb-key/key.json, both folders refused first (Windows, or "
    "a POSIX file system without hard links)",
    (_ARTSGDB, "os.link(old, new, follow_symlinks=False)  # linkat(2): a link is not followed"): (
        _ARTSGDB_FILES + "; M24-05: <user config>/wowlab/steamgriddb/key.json hard-linked as "
        "<user config>/wowlab/steamgriddb-key/key.json, never replacing one there, both "
        "folders refused first"
    ),
    (_ARTSGDB, "old.unlink()"): _ARTSGDB_FILES
    + "; M24-05: the old <user config>/wowlab/steamgriddb/key.json, once hard-linked into "
    "the key's own folder",
    (_ARTSGDB, "old.unlink(missing_ok=True)"): _ARTSGDB_FILES
    + "; M24-05: the old <user config>/wowlab/steamgriddb/key.json only, when the key's own "
    "folder already holds one",
    (_ARTSGDB, "folder.chmod(0o700)"): _ARTSGDB_FILES
    + "; the steamgriddb folder or the steamgriddb-key folder itself, made 0700 when it was "
    "there already (POSIX)",
    (
        _ARTSGDB,
        "fd = os.open(path, os.O_RDWR | os.O_CREAT | _O_NOFOLLOW | _O_BINARY, 0o600)",
    ): _ARTSGDB_FILES + "; requests.lock, the request lock beside the kept lists (0600, no "
    "link followed, its folder refused first)",
    (_ARTSGDB, "os.ftruncate(fd, 0)"): _ARTSGDB_FILES + "; requests.lock only",
    (_ARTSGDB, 'os.write(fd, f"{when:.6f}\\n".encode("ascii"))'): _ARTSGDB_FILES
    + "; requests.lock only: the time the last request began",
    (_HTTPSGET, "with opener.open(req, timeout=timeout) as answer:"): (
        "not a file: urllib's OpenerDirector.open sends one https request (Blizzard's API for "
        "bnet, M22-11; SteamGridDB for the art client, M23-03) and opens nothing on disk"
    ),
    (_SIMEXPORT, "from wowlab_core.snapshot import make_private_dirs"): _SIM_FILE
    + "; imports the folder maker for the sim-exports folder only",
    (_SIMEXPORT, "make_private_dirs(folder)  # 0700 under the user data directory (M16-78)"): (
        _SIM_FILE + "; the sim-exports folder and its missing parents (0700)"
    ),
    (_SIMEXPORT, 'with tmp.open("xb") as handle:'): _SIM_FILE
    + "; a new temp name beside the export (x mode)",
    (_SIMEXPORT, "tmp.replace(target)"): _SIM_FILE + "; the temp file onto the export, whole",
    (_SIMEXPORT, "tmp.unlink(missing_ok=True)"): _SIM_FILE + "; its own temp file",
    (_CREWDB, "import sqlite3"): _CREW_DB,
    (_CREWDB, "snapshot.make_private_dirs(folder)"): _CREW_DB,
    (_CREWDB, "f.chmod(0o700)"): _CREW_DB,
    (
        _CREWDB,
        "fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_BINARY, 0o600)",
    ): _CREW_DB,
    (_CREWDB, "path.chmod(0o600)"): _CREW_DB,
    (_CREWDB, "tmp.unlink()"): _CREW_DB + "; a copy's temporary file only",
    (_CREWDB, "tmp.chmod(0o600)"): _CREW_DB,
    (_CREWDB, "tmp.replace(dest)"): _CREW_DB + "; a copy put in place",
    (_CREWDB, "old.unlink()"): _CREW_DB + "; a daily copy older than the three newest",
    (_CREWDB, "f.unlink()"): _CREW_DB
    + "; crew forget: the database, a copy and their -journal, all from database_path's folder",
    (_CREWDB, "frm.replace(to)"): _CREW_DB + "; --adopt's move",
    (_SNAPARCHIVE, "import zipfile"): _EXPORT_FILE,
    (_SNAPARCHIVE, "fd = os.open(target.name, _CREATE_FLAGS, _ARCHIVE_MODE, dir_fd=dir_fd)"): (
        _EXPORT_FILE
    ),
    (_SNAPARCHIVE, "fd = os.open(target, _CREATE_FLAGS, _ARCHIVE_MODE)"): _EXPORT_FILE
    + "; where there are no folder descriptors (Windows)",
    (_SNAPARCHIVE, 'with os.fdopen(fd, "wb") as out:'): _EXPORT_FILE,
    (
        _SNAPARCHIVE,
        '_BY_DIR_FD = hasattr(os, "O_DIRECTORY") and {os.open, os.stat, os.unlink} '
        "<= os.supports_dir_fd",
    ): _EXPORT_CLEANUP + "; this line only asks whether the platform can",
    (_SNAPARCHIVE, "os.unlink(target.name, dir_fd=dir_fd)"): _EXPORT_CLEANUP,
    (
        _SNAPARCHIVE,
        "dir_fd = os.open(resolved.parent, os.O_RDONLY | os.O_DIRECTORY | _O_NOFOLLOW)",
    ): _EXPORT_FILE + "; this opens the export's folder read-only (O_RDONLY | O_DIRECTORY), "
    "without following a link, and writes nothing",
    (_SNAPARCHIVE, 'parent = os.open("..", _WALK_FLAGS, dir_fd=fd)'): _EXPORT_FILE
    + "; this opens each folder above the export's read-only (O_PATH, or O_RDONLY, with "
    "O_DIRECTORY) to examine it for install markers, and writes nothing",
    (_SNAPARCHIVE, "target.unlink()"): _EXPORT_CLEANUP,
    (_UI, "import subprocess"): _UI_RUN,
    (_WINJOB, "import ctypes"): _JOB,
    (_WINJOB, "from ctypes import wintypes"): _JOB,
    (_CLI_UI, "opened = bool(webbrowser.open(server.url))"): _BROWSER,
    (_CLI, "devnull = os.open(os.devnull, os.O_WRONLY)"): (
        "a closed pipe on stdout (M16-14): the null device, opened to stand in for "
        "stdout once its reader has gone; it is a device, never a file in an install"
    ),
    (_CLI, 'importlib.import_module(f"{__package__}.{name}")'): (
        "a command's module imported when the command is looked up (M15-22): only a "
        "module of the `wowlab_core.cli` package itself, by a name `_PART_NAMES` lists "
        "(`_import_parts` sorts by that tuple's index first, so any other name raises "
        "before an import); the modules are the CLI's own, already scanned here"
    ),
    (_DB2LAKE, "import sqlite3"): _LAKE_DIR,
    (_DB2LAKE, "from wowlab_core.snapshot import make_private_dirs"): _LAKE_DIR
    + "; imports the folder maker for the lake directory only (M16-78)",
    (_DB2LAKE, "make_private_dirs(path)  # 0700 under the user data directory (M16-78)"): (
        _LAKE_DIR + "; the lake directory and its missing parents (M16-78: 0700 under the "
        "user data directory, the default mode elsewhere)"
    ),
    (_LOOKSTORE, "from wowlab_core.snapshot import make_private_dirs"): _LOOKS_DIR
    + "; imports the folder maker for LookStore.root only (M16-78)",
    (
        _LOOKSTORE,
        "make_private_dirs(self._root)  # 0700 under the user data directory (M16-78)",
    ): _LOOKS_DIR + "; LookStore.root and its missing parents (M16-78: 0700 under the user "
    "data directory, the default mode elsewhere)",
    (_LOOKSPAGE, "from wowlab_core.snapshot import default_store_path, make_private_dirs"): (
        _PAGE_FILE + "; imports the folder maker for the page's folder only (M16-78)"
    ),
    (
        _LOOKSPAGE,
        "make_private_dirs(folder)  # 0700 only under the user data directory (M16-78)",
    ): _PAGE_FILE + "; the page's folder and its missing parents, which for --out may be "
    "anywhere the player names outside an install (M16-78: 0700 under the user data "
    "directory, the default mode elsewhere)",
    (_LINKSTORE, "from wowlab_core.snapshot import make_private_dirs"): _LINKS_FILE
    + "; imports the folder maker for that file's folder only",
    (_LINKSTORE, "make_private_dirs(folder)"): _LINKS_FILE
    + "; the file's folder and its missing parents (0700 under the user data directory)",
    (_LINKSTORE, 'with temporary.open("xb") as out:'): _LINKS_FILE
    + "; a new temp name beside the file (x mode)",
    (_LINKSTORE, "temporary.replace(path)"): _LINKS_FILE + "; the temp file onto it, whole",
    (_LINKSTORE, "temporary.unlink(missing_ok=True)"): _LINKS_FILE + "; its own temp file",
    (_NOTESTORE, "from wowlab_core.snapshot import make_private_dirs"): _NOTES_FILE
    + "; imports the folder maker for that file's folder only",
    (_NOTESTORE, "make_private_dirs(folder)"): _NOTES_FILE
    + "; the file's folder and its missing parents (0700 under the user data directory)",
    (_NOTESTORE, 'with temporary.open("xb") as out:'): _NOTES_FILE
    + "; a new temp name beside the file (x mode)",
    (_NOTESTORE, "temporary.replace(path)"): _NOTES_FILE + "; the temp file onto it, whole",
    (_NOTESTORE, "temporary.unlink(missing_ok=True)"): _NOTES_FILE + "; its own temp file",
    (_MARKETSTORE, "from wowlab_core.snapshot import make_private_dirs"): _MARKET_FILE
    + "; imports the folder maker for that file's folder only",
    (_MARKETSTORE, "make_private_dirs(folder)"): _MARKET_FILE
    + "; the file's folder and its missing parents (0700 under the user data directory)",
    (_MARKETSTORE, 'with temporary.open("xb") as out:'): _MARKET_FILE
    + "; a new temp name beside the file (x mode)",
    (_MARKETSTORE, "temporary.replace(path)"): _MARKET_FILE + "; the temp file onto it, whole",
    (_MARKETSTORE, "temporary.unlink(missing_ok=True)"): _MARKET_FILE + "; its own temp file",
    (_PRACTICESTORE, "from wowlab_core.snapshot import make_private_dirs"): _PRACTICE_FILE
    + "; imports the folder maker for that file's folder only",
    (_PRACTICESTORE, "make_private_dirs(folder)"): _PRACTICE_FILE
    + "; the file's folder and its missing parents (0700 under the user data directory)",
    (_PRACTICESTORE, 'with temporary.open("xb") as out:'): _PRACTICE_FILE
    + "; a new temp name beside the file (x mode)",
    (_PRACTICESTORE, "temporary.replace(path)"): _PRACTICE_FILE + "; the temp file onto it, whole",
    (_PRACTICESTORE, "temporary.unlink(missing_ok=True)"): _PRACTICE_FILE + "; its own temp file",
    (_DESIREDSTATE, "from wowlab_core.snapshot import make_private_dirs"): _STATE_FILE
    + "; imports the folder maker for that file's folder only",
    (_DESIREDSTATE, "make_private_dirs(folder)"): _STATE_FILE
    + "; the file's folder and its missing parents (0700 under the user data directory)",
    (_DESIREDSTATE, 'with temporary.open("xb") as out:'): _STATE_FILE
    + "; a new temp name beside the file (x mode)",
    (_DESIREDSTATE, "temporary.replace(path)"): _STATE_FILE + "; the temp file onto it, whole",
    (_DESIREDSTATE, "temporary.unlink(missing_ok=True)"): _STATE_FILE + "; its own temp file",
    (_DESIREDSTATE, "path.hardlink_to(temporary)"): _STATE_FILE + "; publishes without replacing",
    (_ARTSTORE, "from wowlab_core.snapshot import make_private_dirs"): _ART_DIR
    + "; imports the folder maker for the art folder only",
    (_ARTSTORE, "make_private_dirs(self.images_dir)"): _ART_DIR
    + "; the art folder, its images/ folder and missing parents (0700 under the user data "
    "directory)",
    (_ARTSTORE, 'with temporary.open("xb") as out:'): _ART_DIR
    + "; a new temp name beside index.json, art.json or an image (x mode)",
    (_ARTSTORE, "temporary.replace(path)"): _ART_DIR
    + "; index.json or art.json, the temp file onto it, whole",
    (_ARTSTORE, "temporary.unlink(missing_ok=True)"): _ART_DIR + "; its own temp file",
    (_ARTSTORE, "temporary.rename(path)  # refuses an existing name on Windows"): _ART_DIR
    + "; publishes an image under its hash name on Windows, where rename refuses an "
    "existing name (L5: never replaces one)",
    (_ARTSTORE, "os.link(temporary, path)  # refuses an existing name"): _ART_DIR
    + "; publishes an image under its hash name by a hard link, which refuses an existing "
    "name (L5: never replaces one)",
    (_ARTSTORE, "path.unlink(missing_ok=True)"): _ART_DIR
    + "; evicts or sweeps a file in images/ (or a stale temp file in art/), or removes an "
    "image its exclusive create could not finish",
    (_ARTSTORE, "fd = os.open("): _ART_DIR
    + "; creates or opens the store's advisory lock file, art/.lock (O_NOFOLLOW), which "
    "is never written to",
    (_ARTSTORE, "temporary.rename(path)  # onto an absent name, under the lock"): _ART_DIR
    + "; publishes a whole image under its hash name on a volume without hard links, only "
    "when lstat finds the name absent, under the store's lock",
    (_ARTSTORE, "os.unlink(name, dir_fd=fd)"): _ART_DIR
    + "; the sweep: one of the store's own names in images/ or art/ (an unlisted image or a "
    "stale temporary file), unlinked through a descriptor of the folder it checked",
    (_LOOKSTORE, 'with tmp.open("xb") as handle:'): _LOOKS_DIR + "; a new temp name (x mode)",
    (_LOOKSTORE, "tmp.replace(final)"): _LOOKS_DIR + "; the temp file onto <name>.json",
    (_LOOKSTORE, "tmp.unlink(missing_ok=True)"): _LOOKS_DIR + "; its own temp file",
    (_LOOKSTORE, "final.hardlink_to(tmp)"): _LOOKS_DIR + "; publishes without replacing",
    (_TALENTSTORE, "from wowlab_core.snapshot import make_private_dirs"): _PLANS_DIR
    + "; imports the folder maker for PlanStore.root only",
    (_TALENTSTORE, "make_private_dirs(self._root)  # 0700 under the user data directory"): (
        _PLANS_DIR + "; PlanStore.root and its missing parents (0700 under the user data "
        "directory, the default mode elsewhere)"
    ),
    (_TALENTSTORE, 'with tmp.open("xb") as handle:'): _PLANS_DIR + "; a new temp name (x mode)",
    (_TALENTSTORE, "tmp.replace(final)"): _PLANS_DIR + "; the temp file onto <name>.json",
    (_TALENTSTORE, "tmp.unlink(missing_ok=True)"): _PLANS_DIR + "; its own temp file",
    (_TALENTSTORE, "final.hardlink_to(tmp)"): _PLANS_DIR + "; publishes without replacing",
    (_LOOKSPAGE, 'with tmp.open("xb") as handle:'): _PAGE_FILE
    + "; a new temp name beside the page (x mode)",
    (_LOOKSPAGE, "tmp.replace(final)"): _PAGE_FILE + "; the temp file onto the page, whole",
    (_LOOKSPAGE, "tmp.unlink(missing_ok=True)"): _PAGE_FILE + "; its own temp file",
    (_CASCFILES, "from wowlab_core.snapshot import make_private_dirs, user_data_dir"): (
        _CASC_FILE + "; imports the folder maker for the build folder's subfolders only"
    ),
    (_CASCFILES, "make_private_dirs(parent)  # 0700 under the user data directory (M16-78)"): (
        _CASC_FILE + "; the file's folder and its missing parents, all under casc/ in the "
        "user data directory (M16-78: 0700)" + _BOTH
    ),
    (_CASCFILES, 'with tmp.open("xb") as handle:'): _CASC_FILE
    + "; a new temp name beside the file (x mode)"
    + _BOTH,
    (_CASCFILES, "target.hardlink_to(tmp)"): _CASC_FILE + "; publishes without replacing",
    (_CASCFILES, "tmp.unlink(missing_ok=True)"): _CASC_FILE + "; its own temp file" + _BOTH,
    (_CASCFILES, "tmp.replace(target)"): _CHAR_FILE
    + "; replace_derived: the whole temp file moved over the character's own .glb or PNG, "
    "which characters/ re-makes on request (os.replace replaces a link there, never writes "
    "through it)",
    (_CASCFILES, "target.unlink()"): _CHAR_FILE
    + "; remove_derived: a regular file named <character>.<body|hair|eyes|texture<n>>"
    ".png beside the character's .glb that this run no longer makes",
    (_CASCFILES, "tmp.rename(target)"): _CASC_FILE
    + "; where no hard link can be made, the whole temp file renamed onto a name checked "
    "free (Windows' rename refuses an existing one)",
    (_CASCFILES, "path.unlink()"): _CASC_FILE
    + "; the sweep: only a regular file (not a link) named as this module names its temp "
    "files, in the folder it writes into, last changed over a day ago",
}

REFERENCED_NAMES = frozenset({"write_text", "write_bytes", "unlink", "rmtree"})
OS_WRITERS = frozenset(
    {
        "replace",
        "rename",
        "renames",
        "remove",
        "removedirs",
        "rmdir",
        "unlink",
        "mkdir",
        "makedirs",
        "link",
        "symlink",
        "truncate",
        "ftruncate",
        "chmod",
        "lchmod",
        "fchmod",
        "chown",
        "lchown",
        "utime",
        "mkfifo",
        "mknod",
        "chflags",
        "lchflags",
        "setxattr",
        "removexattr",
        "write",
        "writev",
        "pwrite",
        "pwritev",
        # Launchers: a program started from here can write anything.
        "system",
        "popen",
        "posix_spawn",
        "posix_spawnp",
        "fork",
        "forkpty",
    }
)
# `posix` (POSIX) and `nt` (Windows) are what `os` re-exports; same writers.
OS_OWNERS = ("os", "posix", "nt")


def _os_writer(name: str) -> bool:
    """An `os` function that writes, or starts a program (`spawn*`, `exec*`)."""
    return name in OS_WRITERS or name.startswith(("spawn", "exec"))


SHUTIL_WRITERS = frozenset(
    {
        "copy",
        "copy2",
        "copyfile",
        "copyfileobj",
        "copymode",
        "copystat",
        "copytree",
        "move",
        "rmtree",
    }
)
WRITE_FLAGS = frozenset({"O_WRONLY", "O_RDWR", "O_CREAT", "O_APPEND", "O_TRUNC"})
# Modules whose job is writing files (or running programs that do).
WRITING_MODULES = frozenset(
    {
        "tempfile",
        "subprocess",
        "sqlite3",
        "zipfile",
        "tarfile",
        "shelve",
        "dbm",
        "logging.handlers",
        "mmap",
        "ctypes",  # also the no-FFI rule (L7)
    }
)
# Builtins that run code built at run time, which no scanner can read.
CODE_RUNNERS = frozenset({"exec", "eval", "compile"})
# Names that write wherever they appear; `make_private_dirs` is `snapshot`'s
# folder maker (M16-78), a `mkdir` by another name.
WRITING_NAMES = frozenset(
    {"FileHandler", "FileIO", "extractall", "unpack_archive", "make_archive", "make_private_dirs"}
)
HIDING_OWNERS = (*OS_OWNERS, "shutil", "io", "builtins")


def _writing_module(name: str) -> bool:
    return any(name == m or name.startswith(m + ".") for m in WRITING_MODULES)


def _code_tokens(source: str) -> list[tokenize.TokenInfo]:
    return [
        t
        for t in tokenize.generate_tokens(io.StringIO(source).readline)
        if t.type not in (tokenize.COMMENT, tokenize.STRING, tokenize.NL, tokenize.NEWLINE)
    ]


def _token_hits(source: str) -> list[tuple[int, str]]:
    """Referenced names from the ticket's list, in code only."""
    hits: list[tuple[int, str]] = []
    tokens = _code_tokens(source)
    for i, tok in enumerate(tokens):
        if tok.type != tokenize.NAME:
            continue
        before = tokens[i - 2].string if i >= 2 and tokens[i - 1].string == "." else None
        if tok.string in REFERENCED_NAMES or tok.string in WRITING_NAMES:
            hits.append((tok.start[0], tok.string))
        elif before == "logging" and tok.string == "handlers":
            hits.append((tok.start[0], "logging.handlers"))
        elif before in OS_OWNERS and _os_writer(tok.string):
            hits.append((tok.start[0], f"{before}.{tok.string}"))
        elif before == "shutil" and (tok.string in SHUTIL_WRITERS or tok.string.startswith("copy")):
            hits.append((tok.start[0], f"shutil.{tok.string}"))
    return hits


def _mode_writes(node: ast.expr | None) -> bool:
    if node is None:
        return False
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return any(c in node.value for c in "wax+")
    return True  # not a literal: cannot be shown to be read-only


def _flags_write(node: ast.expr) -> bool:
    names: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute) and isinstance(sub.value, ast.Name):
            if sub.value.id != "os":
                return True
            names.add(sub.attr)
        elif isinstance(sub, ast.Name) and sub.id not in ("os", "getattr"):
            return True
    return bool(names & WRITE_FLAGS)


def _call_mode(call: ast.Call, position: int) -> ast.expr | None:
    for kw in call.keywords:
        if kw.arg == "mode":
            return kw.value
    return call.args[position] if len(call.args) > position else None


def _import_hits(node: ast.Import) -> list[tuple[int, str]]:
    hits: list[tuple[int, str]] = []
    for alias in node.names:
        if _writing_module(alias.name):
            hits.append((node.lineno, f"import {alias.name}"))
        elif alias.name in (*OS_OWNERS, "shutil", "io", "builtins") and alias.asname:
            hits.append((node.lineno, f"import {alias.name} as {alias.asname}"))
    return hits


def _import_from_hits(node: ast.ImportFrom) -> list[tuple[int, str]]:
    module = node.module or ""
    if _writing_module(module):
        return [(node.lineno, f"from {module} import ...")]
    hits: list[tuple[int, str]] = []
    for alias in node.names:
        name = alias.name
        if module in OS_OWNERS:
            flagged = name == "*" or _os_writer(name)
        elif module == "shutil":
            flagged = name == "*" or name in SHUTIL_WRITERS or name.startswith("copy")
        elif module == "logging":
            flagged = name in ("*", "handlers") or name.endswith("Handler")
        elif module == "io":
            flagged = name in ("*", "FileIO", "open")
        elif module == "builtins":
            flagged = name in ("*", "open") or name in CODE_RUNNERS
        else:
            flagged = False
        if flagged:
            hits.append((node.lineno, f"from {module} import {name}"))
    return hits


def _ast_hits(source: str) -> list[tuple[int, str]]:
    hits: list[tuple[int, str]] = []
    tree = ast.parse(source)
    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    for node in ast.walk(tree):
        # `open` or `builtins.open` handed around instead of called (`f = open`)
        # escapes the mode check below.
        if (
            isinstance(node, ast.Name)
            and node.id == "open"
            and isinstance(node.ctx, ast.Load)
            and id(node) not in called
        ):
            hits.append((node.lineno, "open referenced, not called"))
            continue
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "open"
            and isinstance(node.value, ast.Name)
            and node.value.id in ("builtins", "io")
            and id(node) not in called
        ):
            hits.append((node.lineno, f"{node.value.id}.open referenced, not called"))
            continue
        if isinstance(node, ast.Import):
            hits.extend(_import_hits(node))
            continue
        if isinstance(node, ast.ImportFrom):
            hits.extend(_import_from_hits(node))
            continue
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        first = node.args[0] if node.args else None
        if isinstance(func, ast.Name) and func.id in CODE_RUNNERS:
            hits.append((node.lineno, f"{func.id}(...)"))
            continue
        if isinstance(func, ast.Name) and func.id == "getattr":
            # A literal name that does not write (`getattr(os, "O_BINARY", 0)`)
            # is a read; any other name, or one that is not a literal, is not.
            name = node.args[1] if len(node.args) > 1 else None
            literal = name.value if isinstance(name, ast.Constant) else None
            writes = not isinstance(literal, str) or (
                _os_writer(literal)
                or literal in SHUTIL_WRITERS | REFERENCED_NAMES | WRITING_NAMES | CODE_RUNNERS
                or literal.startswith("copy")
                or literal in ("open", "fdopen")
            )
            if isinstance(first, ast.Name) and first.id in HIDING_OWNERS and writes:
                hits.append((node.lineno, f"getattr({first.id}, ...)"))
            continue
        if (isinstance(func, ast.Name) and func.id == "__import__") or (
            isinstance(func, ast.Attribute) and func.attr == "import_module"
        ):
            literal = first.value if isinstance(first, ast.Constant) else None
            if not isinstance(literal, str) or literal in HIDING_OWNERS or _writing_module(literal):
                hits.append((node.lineno, "dynamic import"))
            continue
        if isinstance(func, ast.Name) and func.id == "open":
            if _mode_writes(_call_mode(node, 1)):
                hits.append((node.lineno, "open(write mode)"))
        elif isinstance(func, ast.Attribute):
            owner = func.value.id if isinstance(func.value, ast.Name) else None
            if owner in OS_OWNERS and func.attr == "open":
                flags = node.args[1] if len(node.args) > 1 else None
                if flags is None or _flags_write(flags):
                    hits.append((node.lineno, f"{owner}.open(write flags)"))
            elif owner in OS_OWNERS and func.attr == "fdopen":
                if _mode_writes(_call_mode(node, 1)):
                    hits.append((node.lineno, "os.fdopen(write mode)"))
            elif owner in ("io", "builtins") and func.attr == "open":
                if _mode_writes(_call_mode(node, 1)):
                    hits.append((node.lineno, f"{owner}.open(write mode)"))
            elif func.attr == "open" and owner not in ("os", "io", "builtins"):
                if _mode_writes(_call_mode(node, 0)):
                    hits.append((node.lineno, ".open(write mode)"))
            elif (
                func.attr in ("replace", "rename")
                and owner not in ("os",)
                and len(node.args) + len(node.keywords) == 1
            ):
                # Path.replace / Path.rename take one argument; str.replace takes two.
                hits.append((node.lineno, f".{func.attr}(target)"))
            elif func.attr in (
                "touch",
                "mkdir",
                "rmdir",
                "symlink_to",
                "hardlink_to",
                "chmod",
            ) and owner not in ("os",):
                hits.append((node.lineno, f".{func.attr}()"))
    return hits


def scan(source: str) -> list[tuple[int, str]]:
    """Every write site in one module's source: (line, what)."""
    return sorted(set(_token_hits(source)) | set(_ast_hits(source)))


# ─── the scanner, on constructed sources ─────────────────────────────────────

CONSTRUCTED_WRITERS: tuple[tuple[str, str], ...] = (
    ("write-text", "p.write_text('x')\n"),
    ("write-bytes", "p.write_bytes(b'x')\n"),
    ("unlink", "p.unlink()\n"),
    ("unlink-as-callback", "cleanup(os.unlink)\n"),
    ("rmtree", "shutil.rmtree(d)\n"),
    ("os-replace", "os.replace(a, b)\n"),
    ("os-rename", "os.rename(a, b)\n"),
    ("os-remove", "os.remove(a)\n"),
    ("shutil-copy", "shutil.copy(a, b)\n"),
    ("shutil-copy2", "shutil.copy2(a, b)\n"),
    ("shutil-copytree", "shutil.copytree(a, b)\n"),
    ("shutil-move", "shutil.move(a, b)\n"),
    ("from-os-import", "from os import replace\n"),
    ("from-shutil-import", "from shutil import copyfile\n"),
    ("open-w", "open(p, 'w')\n"),
    ("open-ab", "open(p, mode='ab')\n"),
    ("open-plus", "open(p, 'r+b')\n"),
    ("open-x", "open(p, 'x')\n"),
    ("open-variable-mode", "open(p, m)\n"),
    ("io-open-w", "io.open(p, 'w')\n"),
    ("path-open-wb", "p.open('wb')\n"),
    ("path-open-mode-kw", "p.open(mode='a')\n"),
    ("os-open-creat", "os.open(p, os.O_WRONLY | os.O_CREAT)\n"),
    ("os-open-variable-flags", "os.open(p, flags)\n"),
    ("os-fdopen-w", "os.fdopen(fd, 'w')\n"),
    ("path-replace", "tmp.replace(target)\n"),
    ("path-rename", "tmp.rename(target)\n"),
    ("path-touch", "p.touch()\n"),
    ("path-mkdir", "p.mkdir(parents=True)\n"),
    (
        "make-private-dirs",
        "from wowlab_core.snapshot import make_private_dirs\n"
        "make_private_dirs(install / 'Interface' / 'AddOns' / 'x')\n",
    ),
    ("make-private-dirs-import", "from wowlab_core.snapshot import make_private_dirs\n"),
    ("make-private-dirs-attribute", "snapshot.make_private_dirs(p)\n"),
    ("path-symlink-to", "p.symlink_to(q)\n"),
    ("import-os-as", "import os as o\no.replace(a, b)\n"),
    ("import-shutil-as", "import shutil as sh\n"),
    ("from-os-import-star", "from os import *\n"),
    ("from-shutil-import-star", "from shutil import *\n"),
    ("getattr-os", "getattr(os, 'rep' + 'lace')(a, b)\n"),
    ("getattr-shutil", "getattr(shutil, name)(a, b)\n"),
    ("getattr-os-literal-writer", "getattr(os, 'unlink')(p)\n"),
    ("dunder-import", "__import__('shutil').move(a, b)\n"),
    ("import-module", "importlib.import_module('os')\n"),
    ("import-tempfile", "import tempfile\n"),
    ("from-tempfile", "from tempfile import NamedTemporaryFile\n"),
    ("import-subprocess", "import " + "subprocess\n"),
    ("import-sqlite3", "import sqlite3\n"),
    ("import-zipfile", "import zipfile\n"),
    ("import-tarfile", "import tarfile\n"),
    ("import-shelve", "import shelve\n"),
    ("import-dbm", "import dbm.dumb\n"),
    ("import-logging-handlers", "import logging.handlers\n"),
    ("from-logging-handlers", "from logging.handlers import RotatingFileHandler\n"),
    ("from-logging-import-handlers", "from logging import handlers\n"),
    ("logging-filehandler", "logging.FileHandler(p)\n"),
    ("from-logging-filehandler", "from logging import FileHandler\n"),
    ("io-fileio", "io.FileIO(p, 'w')\n"),
    ("from-io-fileio", "from io import FileIO\n"),
    ("extractall", "archive.extractall(d)\n"),
    ("unpack-archive", "unpack_archive(a, d)\n"),
    ("path-replace-keyword", "tmp.replace(target=t)\n"),
    ("path-rename-keyword", "tmp.rename(target=t)\n"),
    ("os-system", "os.system(command)\n"),
    ("os-popen", "os.popen(command)\n"),
    ("os-spawnv", "os.spawnv(os.P_WAIT, program, args)\n"),
    ("os-execv", "os.execv(program, args)\n"),
    ("os-posix-spawn", "os.posix_spawn(program, args, env)\n"),
    ("os-fork", "pid = os.fork()\n"),
    ("from-io-import-open-as", "from io import open as o\no(p, m)\n"),
    ("from-io-import-open", "from io import open\n"),
    ("from-builtins-import-open", "from builtins import open as o\n"),
    ("open-referenced", "f = open\nf(p, 'w')\n"),
    ("builtins-open-via-variable", "f = builtins.open\nf(p, 'w')\n"),
    ("builtins-open-call", "builtins.open(p, 'w')\n"),
    ("nt-remove", "import nt\nnt.remove(p)\n"),
    ("posix-unlink-imported", "from posix import unlink\n"),
    ("nt-open-flags", "nt.open(p, nt.O_WRONLY)\n"),
    ("os-chflags", "os.chflags(p, 0)\n"),
    ("os-setxattr", "os.setxattr(p, 'user.x', b'1')\n"),
    ("os-removexattr", "os.removexattr(p, 'user.x')\n"),
    ("os-write", "os.write(fd, data)\n"),
    ("import-mmap", "import mmap\n"),
    ("exec-call", "exec(source)\n"),
    ("eval-call", "eval(source)\n"),
    ("compile-call", "compile(source, name, 'exec')\n"),
    ("import-ctypes", "import ctypes\n"),
    ("from-ctypes", "from ctypes import windll\n"),
)

CONSTRUCTED_READERS: tuple[tuple[str, str], ...] = (
    ("open-default", "open(p)\n"),
    ("open-rb", "open(p, 'rb')\n"),
    ("path-open-rb", "p.open('rb')\n"),
    ("path-open-default", "p.open()\n"),
    ("os-open-rdonly", "os.open(p, os.O_RDONLY | getattr(os, 'O_BINARY', 0))\n"),
    ("str-replace", "s.replace('a', 'b')\n"),
    ("str-replace-count", "s.replace('a', 'b', 1)\n"),
    ("import-os", "import os\n"),
    ("import-logging", "import logging\nlog = logging.getLogger(__name__)\n"),
    ("getattr-other", "getattr(st, 'st_file_attributes', 0)\n"),
    ("getattr-os-flag", "getattr(os, 'O_NOFOLLOW', 0)\n"),
    ("getattr-os-binary", 'getattr(os, "O_BINARY", 0)\n'),
    ("getattr-os-listdrives", 'listdrives = getattr(os, "listdrives", None)\n'),
    ("re-compile", "pattern = re.compile(r'x')\n"),
    ("path-open-read-method", "handle = path.open\n"),
    ("os-read", "os.read(fd, 1024)\n"),
    ("import-module-other", "importlib.import_module('wowlab_core.snapshot')\n"),
    ("read-bytes", "p.read_bytes()\n"),
    ("comment", "# p.unlink() would be wrong here\n"),
    ("docstring", "'''write_text, unlink and rmtree are not called here'''\n"),
)


@pytest.mark.parametrize(
    "source", [pytest.param(s, id=f"constructed-{name}") for name, s in CONSTRUCTED_WRITERS]
)
def test_constructed_scanner_finds_a_write_site(source: str) -> None:
    assert scan(source), f"missed: {source!r}"


@pytest.mark.parametrize(
    "source", [pytest.param(s, id=f"constructed-{name}") for name, s in CONSTRUCTED_READERS]
)
def test_constructed_scanner_passes_a_read(source: str) -> None:
    assert scan(source) == []


def test_scanner_sees_the_gates_own_writes() -> None:
    """Positive control on real code: the exempt modules are full of hits."""
    for rel in EXEMPT_FILES:
        assert scan((REPO / rel).read_text(encoding="utf-8")), rel


# ─── the tree ────────────────────────────────────────────────────────────────


def _library_files() -> list[Path]:
    return sorted(
        p
        for p in LAB.rglob("*.py")
        if "tests" not in p.relative_to(LAB).parts
        and p.relative_to(REPO).as_posix() not in EXEMPT_FILES
    )


def test_nothing_under_lab_writes_outside_the_gate() -> None:
    """L2: every write site outside guard, snapshot, gamedata and tests is
    allowlisted with a reason, and every allowlist entry is still needed."""
    assert _library_files(), "positive control: there is library code to scan"
    for rel in EXEMPT_FILES:
        assert (REPO / rel).is_file(), f"exempt file {rel} no longer exists"

    found: dict[tuple[str, str], list[str]] = {}
    for path in _library_files():
        source = path.read_text(encoding="utf-8")
        lines = source.splitlines()
        rel = path.relative_to(REPO).as_posix()
        for lineno, what in scan(source):
            found.setdefault((rel, lines[lineno - 1].strip()), []).append(f"{lineno}: {what}")

    unexplained = {key: sites for key, sites in found.items() if key not in ALLOWED}
    assert unexplained == {}, (
        "write sites outside guard.py (L2, ADR-0021); route the write through "
        "`wowlab_core.guard` or allowlist it here with the reason it cannot "
        f"reach an install: {unexplained}"
    )
    stale = sorted(set(ALLOWED) - set(found))
    assert stale == [], f"allowlist entries that match nothing: {stale}"
    assert all(reason.strip() for reason in ALLOWED.values()), "every entry needs a reason"
