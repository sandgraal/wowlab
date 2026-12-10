# Lab — Plan

**Status:** Wave 1 specified (2026-09-20), revised 2026-09-21 when the Lab
became the whole repository (ADR-0025). Later waves are chosen by the owner
after each wave ships (ADR-0024). Each later wave is specified only once the
owner has picked it, in its own section: Wave 2 in §13, Wave 3 in §14
(re-scoped 2026-10-14, §14.8), Wave 4, the first public release, in §15
(amended 2026-09-30 and 2026-10-14; this line used to say that nothing
beyond Wave 1 is specified here) and Wave 5, `wowlab ui`'s confirm flow
and the character, in §16 (2026-10-18).

The Lab is the application this repository exists for, not a track beside
another product. It is a local toolchain for each player's own machine: it
reads a World of Warcraft install directly, explains what is in it, snapshots
it, and lets the player change things and change them back (ADR-0019). Other
players may install it from PyPI or from a tagged release's wheel on GitHub (ADR-0031; no Mac or Windows app since M22-31, 2026-11-30).

Read `AGENTS.md`, then this, then `docs/LAB_FORMATS.md` (file grammars),
`docs/LAB_FILE_MAP.md` (what every path in an install is), and ADR-0019
through ADR-0025.

## 1. Purpose

Three owner goals drive the work:

1. Know what every file in the install does, and be able to read all of it
   from code.
2. Modify the client's configurable state at will and return to any earlier
   state, without thinking about it.
3. Have a base that character-customization tools, offline character tools
   and addon experiments can be built on in later waves without each one
   re-solving install discovery, parsing and safe writes.

Wave 1 delivers the base: a Python library and a CLI. No web UI, no 3D, no
addon. `docs/LAB_IDEAS.md` is the menu for later waves.

## 2. Target clients

The library is flavor-agnostic (ADR-0020). It must work against any modern
(CASC-era) WoW product installed by Battle.net, and is developed against two:

| Product | Flavor folder | Why it matters |
|---|---|---|
| Retail (Midnight, 12.x) | `_retail_` | The owner's main characters |
| World of Warcraft: Forever (beta from 2026-09-17, launch announced for 2026-11-04) | `_classic_beta_` (`wow_classic_beta`) during beta; `_forever_` (product `wowf`) at launch, first captured at 1.60.1.70888 (M16-05; `docs/DATA_SOURCES.md`, 2026-11-17) | The owner's new focus; character customization and offline tools |

Reported facts about Forever that the code must **not** depend on until
M10-03 verifies them on the owner's machine: beta build `1.60.1.x`, interface
version `16001`, Battle.net product code `wow_classic_beta`, and an addon API
that matches retail 12.1.5 (including secret values in combat). The beta
wipes before launch and the flavor folder will probably change at launch.
*Amended 2026-11-30 (M24-07):* it did: the launch client is `_forever_`,
product `wowf` (`docs/DATA_SOURCES.md`, 2026-11-17).
That is why flavor, product and build always come from discovery and never
from a constant.
*Noted 2026-09-22 (M10-03):* the owner's capture and in-game checks
confirmed `_classic_beta_`, `wow_classic_beta`, build `1.60.1.69913` then
`1.60.1.69977`, and interface `16001` (`docs/DATA_SOURCES.md`, Known
state). The rule above still holds: library code reads all of them from
discovery.

## 3. Trust boundary

- **Local-only.** The Lab runs on the player's own machine, as that player,
  against their own install. Players install it from PyPI or from a tagged release's wheel
  on GitHub (ADR-0031; no app since M22-31, 2026-11-30); it is never deployed as a service (ADR-0019).
- **Never uploads anything.** Nothing read from an install leaves the
  machine. The network traffic is `gamedata` downloading public game tables
  (§6.6), which sends nothing about the install beyond a build string, and,
  since 2026-11-24 (M22-11, ADR-0040 (2)), `bnet` asking Blizzard's profile
  API for one character's public profile, only on a command or a click and
  only with the player's own API client: it names the region, the game and
  the character's names, and sends the client ID and secret only to
  Blizzard's sign-in address. *Amended 2026-11-30 (M23, ADR-0041):* `artsgdb`
  asks SteamGridDB for art with the player's own key, under ADR-0041 (2)'s
  trigger; it sends a game name or number and the kind of picture, never a
  character or anything from the install. Its triggers are a fill when a
  character's art is first shown and a slot is missing, a pin's fill, and
  each Choose art or More click, which makes at most 20 requests in all: the
  game's lookup if it is not kept, the list pages not kept (each after the
  first naming its `page`), and up to 20 thumbnails (M23-17, ADR-0041's
  amendment of 2026-11-30). Every
  request names wowlab's version in its User-Agent, as `gamedata`'s do.
- **The repository is public, so fixtures are scrubbed.** Anything captured
  from a real install passes through the scrub tool before it is committed
  (§8).

## 4. Hard invariants

These are the hard invariants in `AGENTS.md`, restated here because the
module specifications below cite them by number. Violating any of these is a
bug even if tests pass.

**L1 — Reads never write.** Every module except `guard` opens the install
read-only. No temp files, caches or lock files inside the install. Caches
and the snapshot store live under the user data directory (§6.9).

**L2 — One write gate.** Every byte written into an install goes through
`wowlab_core.guard` (ADR-0021): client not running, path inside an
allowlisted subtree, snapshot taken first, operation journaled, atomic
replace. There is no second code path, no `force` that skips the snapshot.

**L3 — No Lua execution.** SavedVariables and every other Lua-syntax file
are parsed as data by a constrained literal parser. No interpreter, no
`load`, no third-party library that evaluates. Functions, metatables, calls,
operators and bare identifiers as values are rejected with a position.

**L4 — Lossless.** Parsers keep what they do not understand. `luadata` keeps
key order, key style, and the original text of every number. The WTF text
parsers keep every line, including ones they cannot classify. For an
unmodified document, `serialize(parse(x)) == x` byte for byte on every real
fixture.

**L5 — Game data is keyed by build and never overwritten.** A cached table
for build A is never replaced by build B (ADR-0022).

**L6 — Nothing is hard-coded about a flavor.** No `_retail_`, no
`_classic_beta_`, no product code, no interface number, no build number in
library code. Tests may name them; the library discovers them (ADR-0020).

**L7 — Out of scope, permanently, in this repository** (ADR-0023): process
memory reads or writes, DLL/dylib injection, packet capture or modification,
input automation, editing anything under `Data/` or any executable, and
bypassing the client's integrity checks. A ticket that seems to need one of
these is mis-specified; stop and report.

**L8 — Real fixtures.** Any parser of an external format is graded against
real captures with a provenance row (ADR-0012). Constructed inputs are
allowed only for hostile-input and boundary tests, and are labelled as such.

## 5. Architecture

```
                     ┌────────────────────────────────────────────┐
                     │ wowlab CLI (typer)                         │
                     └───────────────┬────────────────────────────┘
                                     │
┌──────────┐  ┌────────┐  ┌──────────┴─┐  ┌──────────┐  ┌──────────┐
│ install  │─▶│ layout │─▶│ parsers    │  │ gamedata │  │ snapshot │
│ discovery│  │ walker │  │ luadata    │  │ wago.tools│  │ store    │
└──────────┘  └────────┘  │ wtfconfig  │  │ + cache  │  └────┬─────┘
      ▲                   │ toc        │  └──────────┘       │
      │                   │ combatlog  │                     ▼
┌─────┴────┐              └────────────┘              ┌──────────────┐
│ process  │─────────────────────────────────────────▶│ guard        │
│ detection│                                          │ (write gate) │
└──────────┘                                          └──────┬───────┘
                                                             ▼
                                              install (WTF/, Interface/, Fonts/)
```

Everything left of `guard` is read-only. `guard` is the only arrow pointing
back into the install.

## 6. Module specifications

Package `wowlab_core`, source at `lab/core/src/wowlab_core/`, tests at
`lab/core/tests/`. Python 3.12, `mypy --strict`, Pydantic v2 models for
anything that crosses a module boundary, `pathlib` everywhere. Runtime
dependencies are limited to: `pydantic`, `typer`, `httpx`, `platformdirs`,
`psutil`. Adding one needs a line in the PR body saying why the standard
library does not do.

### 6.1 `install` — discovery (M10-05)

Input: nothing, or an explicit root. Output: `Install` with its `Flavor`s.

Resolution order for the root: explicit argument → `WOWLAB_WOW_ROOT` →
platform defaults (`/Applications/World of Warcraft`,
`C:\Program Files (x86)\World of Warcraft`, `C:\Program Files\World of Warcraft`,
and the same under each fixed drive root on Windows). No registry reads, no
Battle.net database reads in Wave 1. Linux (Wine, Lutris, Proton) is
supported through the explicit root only.

A directory is an install if it contains `.build.info`. Parse it per
`docs/LAB_FORMATS.md` §1: one row per product, with `Product`, `Version`,
`Build Key`, `Branch`, `Active`, `Tags`. A flavor is a child directory whose
name matches `_*_` and which contains `.flavor.info`; its product code comes
from that file (`docs/LAB_FORMATS.md` §2) and is joined to the `.build.info`
row with the same `Product`.

```python
class Flavor(BaseModel, frozen=True):
    folder: str  # "_retail_", as found on disk
    product: str  # "wow", as found in .flavor.info
    version: str | None  # "12.1.5.65432" from .build.info; None if no row matches
    build: int | None  # 65432
    build_key: str | None
    path: Path


class Install(BaseModel, frozen=True):
    root: Path
    flavors: tuple[Flavor, ...]  # sorted by folder
    raw_build_info: str  # preserved (L4)
```

Unknown `.build.info` columns are kept in a `extra: dict[str, str]` per row.
A flavor folder with no matching row is returned with `version=None`, not
dropped. Discovery never raises on a partial install; it raises only when the
root has no `.build.info`.

*Amended 2026-09-22 (M10-05 reviews):*
(1) **Windows default search locations.** For each drive `os.listdrives()` returns, the
search tries `<drive>\World of Warcraft`, then
`<drive>\Program Files (x86)\World of Warcraft`, then
`<drive>\Program Files\World of Warcraft`. The system drive
(`%SystemDrive%`, else `C:`) comes first. Every listed drive is probed,
because telling fixed drives from removable or network ones needs a Win32
call, which is out of scope. (2) **Explicit root and `WOWLAB_WOW_ROOT` are
final.** If either names a directory that is not an install, discovery raises
`NotAnInstallError` and does not fall through to a default. A default
location that is not a directory, or cannot be checked (including a drive
that is not ready), is passed over (wording corrected 2026-09-22 after the
final M10-05 domain review); one that is a directory holding an unusable
`.build.info` (not a regular file, or unreadable) is reported, not skipped. (3) **Frozen and hashable.** Each `.build.info` row is
a `BuildInfoRow` whose `extra` is an immutable tuple of `(name, value)` pairs
in header order (read-only `extra_map` accessor), not a `dict`, so `Install`
is hashable and truly frozen. `Install.products` holds the rows in file
order. (4) **Undecodable bytes.** `Install.raw_build_info` is `bytes`
(lossless, L4), carried in JSON as base64 and validated back, so
`model_validate_json(model_dump_json())` is the identity. Parsed text fields
decode with `errors="replace"`. `Install.decode_errors` is true when
`.build.info` or any `.flavor.info` had bytes that are not UTF-8.
(5) **`Flavor.matching_rows`** counts the rows that name the flavor's
product. When there are several, the first active one wins, else the first.
This is a deterministic tie-break, not client behaviour **[verify]**.
(6) **`Install.other_dirs`** lists children named `_*_` that are not reported
as flavors, because they have no regular `.flavor.info`, their
`.flavor.info` is a symlink, or the folder is a symlink. Symlinks are not
followed, whether the folder or its `.flavor.info`, consistent with M10-06.
(7) **Typed errors.** `NotAnInstallError` carries a `reason` (`missing`,
`not_regular`, `unreadable`); a permission refusal is never reported as
absent. The one error is a root without a readable, regular `.build.info`.
A root that holds a regular `.flavor.info` is called a flavor folder and
gets a pointer to its parent; any other root whose parent holds
`.build.info` is told its parent is an install. A root that does not exist
says so (`reason` stays `missing`). When no
default holds an install, discovery raises `InstallNotFoundError`, which
lists the locations it searched. Executable names are not part of
discovery; `guard` finds them itself (M10-11 amendment).

*Amended 2026-10-17 (M13-37):* the "symlink" of (6) is a link by
`install.is_link`, the one link test discovery shares with `layout`, `tree`,
`filemap gaps` and `explain` (`layout.is_link` and `gaps.is_link` are the
same function; the M13-35 amendment under §6.2): a symlink, a junction, or
any other Windows reparse point with the name-surrogate bit (a WCI link, a
WSL symlink). A child named `_*_` that is such a link, or whose
`.flavor.info` is one, is named in `other_dirs` and nothing is `stat`ed,
listed or read through it, so no command builds a `Layout` for it. A
reparse point without that bit (a cloud placeholder) is taken as before.

*Amended 2026-10-17 (M13-45):* **`Install.not_taken`** names the folders of
`other_dirs`, in the same order, each as a `NotTaken` with why it was not
taken as a flavor folder. `name`. `reason`, one of `link` (the folder is a
link by `is_link`, never followed), `no_flavor_info` (no regular
`.flavor.info`, which covers one that is a link), `not_checked` (its `lstat`
was refused) or `flavor_info_changed` (its `.flavor.info` was regular at the
scan and was refused at the read, M13-46: it became a link or no longer a
regular file, or another file took its place; never worded as a link, since
that file may be regular). `target`, a link's text as stored when it can be
read (read from the link itself with `readlink`, never through it, and on
Windows spelled without the extended-length prefix as `tree` spells it,
M13-43; None for a WCI link or a WSL symlink, and for every other reason).
`note`, the reason in the words the commands print:
`install.NOT_A_FLAVOR` ("not taken as a flavor folder (no regular
.flavor.info file)"); "link to <target>, not followed; " or "link (where it
points is unknown), not followed; " followed by `install.NOT_A_FLAVOR_LINK`
("not taken as a flavor folder"); "not taken as a flavor folder (it could
not be checked: <the operating system's words>)" (`NOT_A_FLAVOR_UNCHECKED`
without them); or `install.NOT_A_FLAVOR_CHANGED` ("not taken as a flavor
folder (its .flavor.info changed as it was read; run the command again)").
The first two constants moved from `gaps`, which re-exports them unchanged.
`other_dirs` stays, for scripts that read it. The field is left out of the
JSON when it is empty and reads back as empty, so the JSON of an install with
no such folder is byte for byte what it was (`Field(exclude_if=...)`, which
needs pydantic 2.12, so the floor is `pydantic>=2.12`). `doctor --json`
carries the same list as `not_taken` (redacted under `--redact`: `reason` as
is, the rest replaced), and `explain --json` carries the one entry a path's
first part names as `not_taken`, left out when there is none.

The words say "not taken", never "is not a flavor": the client reads through
a linked flavor folder like a folder, and only wowlab declines to. `doctor`
and `install show` print "Folders named _..._ not taken as flavors:" and one
line per folder, `<name>: <note>`. `tree --install` and `filemap gaps` give
a folder its own note (`install.folder_note`; `NOT_A_FLAVOR` was given to
every folder before) and a link `NOT_A_FLAVOR_LINK` after their link words,
as before. A `--flavor` that names such a folder is answered with its note
(and, for a link, `install.NOT_TAKEN_LINK`, "wowlab reads a flavor only
from a real folder in the install"), then "; flavors found: ...", instead of
"no flavor folder". When there is no flavor and `not_taken` is not empty,
"<root> has no flavor folders" (literally false of a junctioned `_retail_`)
becomes "<root> has no flavor folder wowlab can read (a real folder named
_..._ holding a regular .flavor.info)" (`install.NO_READABLE_FLAVOR`) in the
refusal of a command that needs a flavor, which then adds "not taken: <name>
(<reason>), ...", in the first run, and in `doctor`'s `problems`; with
`not_taken` empty the old words stay. The first run says a linked folder is
not followed, that its WTF (settings and SavedVariables), Interface and
Fonts are not snapshotted, and to back up the folder it points to.
`explain` reads a relative path whose first part is such a folder at the
install root, not in the one flavor folder (M13-29 reads it there
otherwise); a link there, or a path inside one, prints the verdict's words
first, and any path under such a folder then prints `<name>: <note>`. Every
other link prints as before.

*Amended 2026-10-18 (M13-56):* `doctor`'s no-flavor problem, when
`not_taken` is not empty, is the refusal's words in full, "not taken:
<name> (<reason>), ..." and, for a link, `install.NOT_TAKEN_LINK` included,
so `--json` says why as the text does. Whenever `problems` is not empty, the
text of `doctor` prints "Problems:" and one indented line per entry after
the snapshot-store lines and before any first-run section (a run that skips
the first run, under `--redact` or once a snapshot of the install exists,
exited 1 with no line saying why); with no problem nothing is added. A
failed first snapshot's "first snapshot: <error>" is added to `problems`
after that block is printed, so it is never in it; the first run has
already said "The snapshot could not be taken: ..." (or the write gate's
refusal). A first run that finds a flavor prints, unindented under the
flavor list, one line per folder of `not_taken` that the client may play
from (`firstrun.beside_lines`): for a link, the line the link-only first
run gives it ("<name> is a link to <target>, not followed, so its WTF
(settings and SavedVariables), Interface and Fonts are not snapshotted: ...
Back up the folder it points to yourself."); for `not_checked` and
`flavor_info_changed`, "<name> could not be read as a flavor (<why>), so
nothing in it is snapshotted; " and what to do ("check that you can open
it, run wowlab doctor again", or "run wowlab doctor again"), then ", and
once it is listed as a flavor: wowlab snap create --flavor <name>" (once
`doctor --yes` has snapshotted the readable flavor, the next `doctor` is not
a first run and neither offers a snapshot nor says this folder has none). A
folder with no `.flavor.info` is not repeated there. On Windows, a link
whose target cannot be read (a WCI link or a WSL symlink) adds, in both
first-run cases, "To see where it points: `dir /AL` in the folder that
holds it shows a junction's or symbolic link's target; a link made in WSL
shows its target with `ls -l` inside WSL." `FirstRunReport.not_snapshotted` stays flavor
folders only; `--json` readers find links and the other folders in
`doctor`'s `not_taken`.

*Amended 2026-10-18 (M13-54):* `O_NOFOLLOW` (M13-46) guards only the last
component of a path, so a `_*_` folder swapped for a link to a directory
between the scan and the read of its `.flavor.info` was read through. The
read now holds the folder to the directory the scan `lstat`ed (same device
and inode, a directory, no link by `is_link`): the folder is `lstat`ed again
just before and just after the read. On POSIX it is also opened with
`O_DIRECTORY | O_NOFOLLOW`, for search only where the platform can
(`O_SEARCH` on macOS and the BSDs, `O_PATH` on Linux, so a folder that may
be searched but not listed is held like any other), the descriptor's `fstat`
checked against the scan's `lstat`, and `.flavor.info` `lstat`ed and opened
relative to that descriptor (`snapshot.open_regular_file(..., dir_fd=)`), so
nothing put in the folder's place is ever opened. A refused open is a changed
folder, never a reason to read by path (M13-54 review: a directory with no
permissions put in the folder's place for a moment would otherwise force the
read by path, and a link swapped in next would be read through). Where
neither search flag exists the open is for reading, and a refusal falls back
to the `lstat` floor below only when the scan's own `lstat` already denied
this user read permission on the folder. A folder that fails any of these is named
in `other_dirs` with the new `not_taken` reason **`folder_changed`**, note
`install.NOT_A_FLAVOR_FOLDER_CHANGED` ("not taken as a flavor folder (it
changed as it was read; run the command again)"), never worded as a link:
what took its place may be a real folder. When the folder changed, that
reason is given even if its `.flavor.info` was refused too. The first
run's line for a folder beside a flavor (M13-56, `firstrun.beside_lines`)
treats it as `flavor_info_changed`: "<name> could not be read as a flavor
(it changed as it was read), so nothing in it is snapshotted; run wowlab
doctor again, and once it is listed as a flavor: wowlab snap create
--flavor <name>". On Windows
(no `O_NOFOLLOW`, no `dir_fd`), and in the POSIX case just named, there is
no descriptor and the two `lstat`s are the floor. What that floor leaves
open: a folder swapped for a link (a junction, say), or for another real
directory, and swapped back again, both between the two `lstat`s, i.e.
during the read of one short file. `.flavor.info`'s own `lstat` and open
would then both name the file in what stood there and agree, so up to 4096
bytes of it would be read as the folder's product code. It takes two renames in
the install root inside that window by a process that may already write
there; nothing is written, the folder is reported under its own name, and
every later command (`layout`, `tree`, `filemap`) judges the folder again by
its own `lstat`.

The root `.build.info` was checked by `stat` and then read by a plain open,
so a FIFO or device put there between the two blocked discovery for ever. It
is now read by `snapshot.read_regular_file` with that `stat` as `expect`:
the open never blocks, the descriptor must be a regular file and the file
the check saw. A `.build.info` that is a link to a regular file is still
followed, as the check follows it: the path it resolves to is `lstat`ed
and must name the checked file before it is opened, and the opened file is
held to it again. One that changed between the check and the read
raises `NotAnInstallError` with `reason` `unreadable` and the words "cannot
read .build.info (it changed as it was read; run the command again)". The
discovery output of an unchanged install is byte for byte what it was.

*Amended 2026-11-11 (owner decision in session, M16-112): a wider default search.* The owner keeps his install outside `/Applications`, and discovery did not find it. When no explicit root and no `WOWLAB_WOW_ROOT` is given, the default search is now the following. In each folder listed, discovery looks for a `World of Warcraft` child.

- **macOS**, in this order:
  1. `/Applications`
  2. `/Applications/Games`
  3. `/Games`
  4. `~/Applications`
  5. `~/Games`
  6. `/Users/Shared`
  7. for each entry directly under `/Volumes`, sorted by name: `/Volumes/<name>`, `/Volumes/<name>/Applications` and `/Volumes/<name>/Games`. These are searched only after the first six have failed, so a stalled network share or a sleeping disk costs nothing when the install is found earlier. An entry under `/Volumes` that is a link by `is_link` is skipped, which covers the boot volume's link back to `/`. So is a name that starts with `.`. Each candidate is checked with one `stat`, and a failure is reported as "could not check" (domain review, 2026-11-11).

  `~` is the current user's home directory. If the home cannot be found, the two `~` entries are skipped.
- **Windows:** each drive's list gains `<drive>\Games\World of Warcraft`, after the three existing locations and in the same drive order.
- **Unchanged:**
  - the first location that is an install wins;
  - the explicit root and `WOWLAB_WOW_ROOT` are final, as in amendment (2) of 2026-09-22;
  - a location that is not a directory, or cannot be checked, is passed over;
  - one that holds an unusable `.build.info` is reported, as before.

  The output already names the root it used, so a player with two installs can see which one was taken.
- **When nothing is found**, the error lists every location that was checked, in order. It ends with the two ways to name the install: `--root "<path>"`, and the variable for the current terminal window, `export WOWLAB_WOW_ROOT="<path>"` (macOS), or on Windows both `set WOWLAB_WOW_ROOT=<path>` (cmd) and `$env:WOWLAB_WOW_ROOT = "<path>"` (PowerShell). It also says the path to use is the folder that holds `.build.info`, not `_retail_`.
- **Still out of scope:** reading Battle.net's own records of where it installed the game. That would need an ADR and a real capture.
- **Linux:** still explicit root only.

### 6.2 `layout` — typed walk of a flavor (M10-06)

Pure read. Produces the inventory every later tool starts from:

- `accounts()` → account folders under `WTF/Account/`, each with its realms
  and characters (`WTF/Account/<ACCOUNT>/<Realm>/<Character>/`).
  *Amended 2026-10-18 (M13-50):* a folder there is an account folder when its
  name has the `<digits>#<n>` shape of a current client's account folder, or
  when it holds a realm or digits folder with a character folder inside (an
  old account name). Any other folder (the client's own
  `WTF/Account/SavedVariables/`, `docs/LAB_FILE_MAP.md`) is no account: it is
  named in `Inventory.not_accounts` and `WtfWalk.not_accounts`, the files
  below it are WTF files of scope `other` with no account, and no account
  row of the file map applies to them (`Layout.is_account_folder` judges one
  folder alone).
- `saved_variables(scope=...)` → every SavedVariables file with its scope
  (`account` or `character`), owning addon name, size and mtime. Includes the
  Blizzard-owned `SavedVariables.lua` files and `*.lua.bak` siblings, flagged.
- `addons()` → every directory under `Interface/AddOns/` with its parsed TOC
  files (one addon can carry several: `Foo.toc`, `Foo_Mainline.toc`,
  `Foo_Vanilla.toc`, …), which TOC the running flavor would pick if that can
  be decided from the file names alone, and whether the directory is a
  Blizzard addon.
- `wtf_files()` → `Config.wtf`, per-account and per-character
  `config-cache.wtf`, `bindings-cache.wtf`, `macros-cache.txt`,
  `layout-local.txt`, `chat-cache.txt`, `AddOns.txt`.
- `other()` → `Cache/`, `Logs/`, `Screenshots/`, `Errors/`, `Fonts/`, and
  loose override files under `Interface/` outside `AddOns/`.
- `classify(path)` → the `docs/LAB_FILE_MAP.md` entry for any path inside
  the install: what it is, who writes it, when, whether it is safe to edit,
  which module parses it. The file map's table is the data source; keep them
  in one place (a TOML or JSON data file the doc is generated from, or the
  doc parsed at build time; implementer's choice, stated in the PR).

Symlinks are reported and not followed outside the install. Walk depth and
entry counts are bounded; an `Interface/AddOns` with 400 addons must inventory
in under two seconds on an SSD.

*Amended 2026-10-17 (M13-35):* a "link" here is what `layout.is_link` says,
the one test `filemap gaps` (`gaps.is_link`), `explain` and `tree` share: a
symlink, a junction, or any other Windows reparse point with the
name-surrogate bit (a WCI link, a WSL symlink). Each is reported in
`Inventory.symlinks` and never walked. A WCI link or a WSL symlink has no
link text `os.readlink` can read, so it has no target and no inside or
outside answer: `Symlink.target` and `Symlink.inside_install` are None, and
`tree` says "link (where it points is unknown), not followed". A link whose
text reads but whose resolution fails (a loop) has a target and no inside
or outside answer either: "link to <target> (where it points is unknown),
not followed". `tree` words
a link the same way at the install root and in a flavor folder: "link to
<target> (inside|outside the install), not followed". A flavor folder that
is such a link is listed by `tree` as a link, and nothing in it is listed
(`tree --install` notes it as "flavor folder; link …, not followed; nothing
in it is listed"). Since M13-37 discovery uses the same test, so such a
folder is named in `Install.other_dirs` rather than taken as a flavor, and
`tree --install` notes it as "link …, not followed; not taken as a flavor
folder" (`gaps.NOT_A_FLAVOR_LINK`, worded so since M13-37 so that "not
followed" is said once); the flavor-folder wording above
remains for a folder that becomes a link after discovery. A reparse point
without that bit (a cloud placeholder, a deduplicated file) is walked and
named in `Inventory.reparse_points` (M13-33).
*Amended 2026-11-10 (M16-80):* each `tree` link note above now goes on
after "not followed" in the readers' words (M16-65,
`snapshot.not_read_through`): "…, not followed; wowlab does not read
through links, so it reads this only when the real folder is there". The
link is never followed, so the word comes from the file map: "real file"
where only a file at the link's place gets a row (a linked `WTF/Config.wtf`
or SavedVariables file); "real folder" where only a folder does, or where
one row takes both and the place is the folder that row's subtree hangs
from (`Fonts`, `Interface/AddOns/<addon>`); "real one" otherwise (no row, a
font file or an addon's `.toc` under a row that takes both, or different
rows for each). A flavor folder that is a link is "real folder" always, and `tree`'s stderr line for
one reads "<folder> is a link; wowlab does not read through links, so it
reads this only when the real folder is there. Nothing in it is listed."
`install.NotTaken.note`, `doctor` and the other "not followed" tags are
unchanged.
*Amended 2026-11-11 (M16-91):* one case of "different rows for each" now
says "real file": a file at the link's place has its own row, and the row a
folder there would get is a different one whose `**` subtree hangs from a
folder strictly above the place, never from the place itself (the general
row of the area). This covers `Logs/WoWCombatLog*.txt` and `Logs/*.log`
(under `Logs/**`), and `Cache/ADB/<locale>/DBCache.bin` and
`Cache/WDB/<locale>/*.wdb` (under `Cache/**`). Other pairs of different
rows, and one row for both kinds below the folder it hangs from, still say
"real one".
*Amended 2026-11-11 (M16-95):* a second case of "different rows for each"
says "real file": the file at the link's place has a row that spells out
its name, and the row a folder there would get takes a folder of any name
at that one place (a folder pattern with no `**` whose last segment is a
wildcard or token). This covers the client's files in an account folder,
`WTF/Account/<ACCOUNT>/` `config-cache.wtf`, `bindings-cache.wtf`,
`macros-cache.txt`, `SavedVariables.lua` and its `.bak`,
`edit-mode-cache-account.txt` and `.old`, `chat-frontend-cache.txt`,
`flagged-cache-account.txt`, `tts-cache-account.txt` and
`character-list-order.txt`, whose folder row is `realm-folder`.
`WTF/Account/SavedVariables/<Addon>.lua` and `.lua.bak` name no fixed file
and are left to the M13-50 check: on a walk that folder is no account
folder, so no folder row applies there and the note says "real file";
classified with nothing on disk to judge, it stays "real one".

*Amended 2026-09-22 (M10-06 reviews):* (1) **Symlinks and junctions are never
followed**, whether they point inside the install or outside it. Each is
reported in `Inventory.symlinks` with its link text and `inside_install`,
and left out of the typed lists. `inside_install` uses `Path.resolve()`,
which reads link text and metadata but never lists or reads anything
outside; on Windows, resolving opens a link with no access to read its
final name (wording corrected 2026-10-17, M13-35). (2) **Signatures:** `classify(path, install, *, is_dir=None)`
(flavor folders are the ones discovery reported; the install root and
flavor folder are also matched by their on-disk spelling on a
case-insensitive volume) and `Layout.classify(path, *, is_dir=None)`. Both
return `Classified` or `Unclassified`. (3) **`Layout.inventory()` returns
`Inventory`**, which holds everything the listing methods return plus
symlinks, OS-metadata files, read errors and `truncated`. Bounds are set
with `Limits` (`max_depth`, `max_entries`, `max_toc_bytes`). (4) A TOC over
`max_toc_bytes` is reported with an error and not read. *(Amended
2026-11-23, M22-21: it is read in part instead, its header only, the lines
before its first file line within `max_toc_bytes`, as a read-only summary
marked `partial` that refuses to serialize (`toc.PartialTocError`), never a
document of the file; `addons list`, `addons check`, `tree` and the Addons
page say so, and say each absence as "before its file list",
and `sv list --orphans` does not judge a folder whose partial header
declares no saved data. The limit stays 1 MiB.)* (5) OS-metadata files
(the file map's `os-metadata` row: `.DS_Store`, `._*`, `Thumbs.db`,
`desktop.ini`) met by the walk (the flavor root, everything under `WTF/`,
the area folders and their contents, `Interface/` outside `AddOns/`,
`Interface/AddOns/` itself, and the top level of each addon folder) are
listed in `Inventory.os_metadata`; deeper addon contents are not walked
(item reworded 2026-09-22 after the final M10-06 domain review). They are kept out of the SavedVariables, WTF-file,
override and TOC lists and out of area counts.
(6) The file map's single source is `wowlab_core/filemap.toml`. The doc
tables are generated from it by `scripts/gen_file_map.py`, and a test fails
when the two drift.

*Amended 2026-10-17 (M13-29, #242):* **a path that does not exist is not a
folder.** `classify` with no `is_dir` given probes the disk with `lstat`
(never through a link: the probe walks down from the install root one part
at a time and stops at any symlink, junction or name-surrogate reparse
point, treating the rest as unknown). A missing path is classified from its
shape only where a row says so: file rows (a name of a known shape, such as
`SavedVariables/<x>.lua`) and `**` rows still answer for a missing path;
folder-only rows (`realm-folder`, `numeric-folder` and the like) answer
only when the path ends in a separator or `is_dir=True`. Otherwise the
result is `Unclassified` with the reason "not found; nothing is at this
path", and `explain` says so in plain words and adds "end it with / to see
what a folder by this name would be". "Not found" is said only when nothing
is on disk under every reading of the path: for a path given relative to
the install, at the install root and in the chosen flavor (`--flavor`, or
the only one), or in every flavor folder when several exist and none was
chosen; when any reading finds something, the output is unchanged.
`ExplainReport` gains `absent`; `layout.absent()` is public. A missing path
that a row does describe keeps its row and gets an "on disk: nothing at
this path" line; views are not offered for it. Callers that pass `is_dir`
(`profiles`, the tree builders, `snap restore`) are unaffected.

### 6.3 `toc` — addon manifest parser (M10-06)

Per `docs/LAB_FORMATS.md` §3. Output keeps directive order, unknown
directives, the file list with per-line conditions (`[AllowLoadGameType …]`
and friends) preserved as text, and comments. `## Interface:` parses to a
tuple of ints; a value it cannot parse is kept as text and reported, not
raised. Localized directives (`## Title-deDE:`) are keyed as found.

### 6.4 `luadata` — SavedVariables parser and serializer (M10-04, M10-12) — load-bearing

Grammar and the client's exact output format: `docs/LAB_FORMATS.md` §4.

Parse result is a document: an ordered list of top-level assignments
`name = value`, plus any leading/trailing comment lines. Values are a closed
union: `LuaTable`, `LuaString`, `LuaNumber`, `LuaBool`, `LuaNil`.

- `LuaTable` is an ordered sequence of entries; each entry records its key
  (`positional`, `["string"]`, `[number]`, or bare `name`), the value, and
  the trailing comment the client writes (`-- [1]`). Duplicate keys are kept
  in order and flagged; nothing is merged or dropped.
- `LuaNumber` stores the source text and exposes `as_int()` / `as_float()`.
  Non-finite spellings found in real fixtures are recorded in
  `docs/LAB_FORMATS.md` as they are met; an unknown spelling raises with
  line and column.
- `LuaString` stores the decoded value and the raw source; escapes are
  decoded as the 2026-09-22 amendment below says (item 2); an unknown escape
  raises.
- Convenience: `document.to_python()` returns plain `dict`/`list`/scalars
  for consumers that do not need fidelity; it is one-way and documented as
  lossy (array-like tables become lists only when keys are exactly `1..n`).

Bounds (constructed hostile inputs, L8): nesting depth 200, file size 256 MB
streamed without loading twice, single string 64 MB. Over a bound raises a
typed error; it does not truncate. The parser is iterative or
depth-guarded; a 10 000-deep table must raise, not crash the interpreter.

Rejected with a positioned error, never evaluated: `function`, any call
`f(...)`, `setmetatable`, `..`, arithmetic, comparison, `and`/`or`/`not`,
bare identifiers as values other than `true`/`false`/`nil`, long-bracket
strings unless a real fixture shows the client writing one, and statements
other than a top-level assignment.

Serializer (M10-12): emits the client's own format exactly (indentation,
key style, trailing commas, `-- [n]` comments, line endings as found in the
source document). Property graded on every real fixture:
`serialize(parse(x)) == x`. For a modified document, untouched subtrees
serialize to their original bytes; new entries follow the document's own
detected style (owner decision 2026-09-22): its indentation unit or none,
its array comments or none, its separators and its line endings, so an
unindented Forever file stays unindented and a tab-indented file with
`-- [n]` comments (§4.2's reference form; no client has yet been seen
writing one, **[verify]**) keeps them. A new file with no document to copy
from uses the style detected, at run time, in the other SavedVariables
files under the same flavor folder (never a per-flavor constant, L6); with
none to read, §4.2's. A property the document does not show (indentation
in a file with no table, the form of a `[number]` key, an empty table's
form) falls back as for a new file.
Output is byte-deterministic: same document, same bytes, on every
platform and locale.

*Amended 2026-09-27 (owner decisions after the M10-12T reviews; replaces
"with none to read, §4.2's" above):*

1. **Seam.** `luadata.serialize(document, *, target=None,
   lab_written=frozenset()) -> bytes` writes nothing (L1, L2). A trivia slot
   (`lead`, `eq_lead`, `key_close_lead`, `sep_lead`, `close_lead`, `tail`)
   or `sep` holding `None` is filled from the detected style; bytes are
   written as given. To append to a parsed table the caller sets its
   `close_lead` to `None`; the old last entry's `Entry.comment` is written
   after its separator with one space, and own-line comments that stood
   before the old `}` are dropped by that edit. Identical nodes may be
   shared (M10-04), so edits are never tracked by object identity.
2. **Data only (owner).** `serialize` raises `LuaDataError` when a given
   trivia slot holds anything but whitespace and `--` line comments (no long
   comments, no NUL), or a `raw`, key or name is not a literal §4.1 accepts.
   Its output always parses as data: L3 holds for writes as well as reads.
3. **Siblings.** Style is detected, at run time, in the client-written
   SavedVariables of the flavor folder that holds `target`:
   `WTF/Account/*/SavedVariables.lua`, `WTF/Account/*/SavedVariables/*.lua`
   and `WTF/Account/*/*/*/SavedVariables/*.lua` (the retail
   `<Realm>/<Character>` and the Forever `<digits>/<First>-<Second>` shapes
   alike), account-wide and per-character pooled, since one client binary
   writes both. Never the target itself, never `*.lua.bak`, never another
   flavor folder, never a renamed copy of `WTF`, never `Interface/`, and no
   per-flavor constant (L6). A sibling that cannot be read, does not parse
   or is over a bound is skipped and never makes `serialize` raise;
   detection may read a bounded prefix of a sibling.
4. **Disagreement (owner).** Where siblings disagree on a property, the most
   recently modified sibling that shows it decides, excluding the paths in
   `lab_written` (the caller passes the files the guard journal records as
   last written by the Lab); ties break on the byte-wise path relative to
   the flavor folder, so the output never depends on directory order.
   Listing takes every account's `SavedVariables.lua` and
   `SavedVariables/*.lua` first, since the account-wide file of every addon
   loaded in a session is rewritten at each logout or `/reload` of any
   character, then the character folders, each folder's entries in
   byte-wise name order; past 16384 entries the rest is not listed, so on a
   very large install an older character file may decide where a newer,
   unlisted one would have, and at most the 64 newest siblings are read. (A
   file of an addon not loaded at logout, or of a character not logged in
   since a patch, keeps an older client's layout **[verify]**.)
5. **Pairing (owner).** Indentation and array comments are one pairing: a
   document or sibling that shows either decides both. Every capture shows
   neither; the remembered retail form shows both; no file has been seen
   with one and not the other **[verify]**. The other properties (separator,
   line ending, leading empty line, `[number]` key form, empty-table form)
   are decided one by one in the same order: document, siblings, fallback.
6. **Fallback (owner).** With nothing to read, the layout every captured
   file shows: no indentation, no `-- [n]`, CRLF, a leading empty line, `,`
   after every entry, an empty table as `{` and `}` on two lines (Forever
   beta 1.60.1, macOS, 105 of 105 files). §4.2's tab-indented, commented
   form is the remembered retail layout **[verify]**: it is followed when a
   document or sibling shows it and graded on constructed documents, never
   chosen by default.
7. **Scope of "exactly".** Style preservation gives the smallest diff until
   the client's next write of that file, which re-emits it in the client's
   own layout, key order and number format; the placement of new entries is
   the Lab's own, not the client's.
8. **Clarifications (conductor, 2026-09-27, from the M10-12T fix round).**
   A tie in item 4 goes to the lowest byte-wise relative path. `lab_written`
   paths and the target are matched as the same file (`st_dev`, `st_ino`),
   whatever their spelling; a path that does not exist is compared after
   `Path.resolve()`. With nothing to read, a
   `[number]` key is written `[n] = ` (§4.1, §4.2). A document whose only
   positional entry shares the `{` line shows array comments but not
   indentation, and by item 5 that decides both (tab indentation and
   comments). A `nil` value inside a table is refused under item 2, because
   the parser refuses it (§4.1: `nil` only as a top-level value) and the
   client never writes one; this corrects an earlier wording of this item.
   *Amended 2026-11-14 (M18-01, LAB_FORMATS §4.1 amendment):* this now covers only a keyed `nil` (`["k"] = nil`, `k = nil`) and `nil` as a key. A positional `nil` is a hole the client writes as `nil,`; the parser keeps it, the serializer writes it back as a positional entry at the same index, and `to_python()` leaves its key out, as Lua 5.1 loads it: a hole inside the list part makes the table a `dict`, a trailing hole leaves a `list`.
9. **Data only, precisely (conductor, 2026-09-27, from the M10-12T
   re-review).** Item 2 covers every slot: a `--` comment in any slot but
   the document's `tail` ends with a line break inside that slot; `sep` is
   only `,`, `;` or empty; `Entry.comment` is one line comment with no line
   break; `sep_lead` and `key_close_lead` follow the trivia rule. A slot
   whose text, placed in the output, would comment out or swallow a
   following entry is refused. On refusal, `LuaDataError.line` and
   `.column` give where the refused bytes would start in the output built so
   far, and `.token` holds at most the first 40 bytes of the refused slot.

*Amended 2026-09-28 (M10-18T/M10-18, owner-approved follow-ups from the
M10-12 reviews; conductor rulings on #86):*

10. **Per-folder cap.** During detection, a folder that is listed
    (`WTF/Account` itself, a per-account folder, a `SavedVariables` folder,
    a realm or `<digits>` folder, a character folder) and holds more than
    65,536 entries is skipped whole: at most 65,537 of its entries are read
    from the listing, it is never sorted, and whether it is skipped depends
    only on its entry count, never on listing order. Exactly 65,536 is
    listed. A skipped `WTF/Account` leaves the item 6 fallback.
11. **Scan budget (ruling d).** A skipped folder takes nothing from item 4's
    16,384-entry budget; only entries of folders that are listed count.
12. **Case of a missing path.** Item 8's comparison of a missing target or
    `lab_written` path, after `Path.resolve()`, folds case only where its
    volume is case-insensitive. Case sensitivity is probed read-only: the
    nearest existing name on the resolved path that holds an ASCII letter
    (its parent on the same device) is looked up again in swapped ASCII
    case; the same file (`st_dev`, `st_ino`) means the volume folds case,
    a missing name means it does not. Nothing is written to probe. Where it
    cannot be told, case is folded, which can only drop a style source. So
    on a case-sensitive volume a missing `a.lua` no longer excludes a
    separate sibling `A.lua`.

Performance: a 50 MB SavedVariables file (auction or collection addons get
there) parses in under 10 s and under 1.5 GB RSS on the owner's laptop
(within the `luadata.MAX_COST` budget; see the amendment below).
Measure it in the PR; if pure Python misses the target, report the numbers
and stop. Do not reach for a C extension or a third-party parser without an
ADR.

*Amended 2026-09-22 (M10-04T domain review; conductor decisions within
§4 and L4):* The client's Lua is taken to be Lua 5.1 (community
documentation, warcraft.wiki.gg "Lua"; confirmed for the Forever client on
2026-09-22: `/dump _VERSION` in game printed `"Lua 5.1"`, the client's
version string; the escape set below is still from the 5.1 manual, not
observed). Grammar changes are mirrored in
`docs/LAB_FORMATS.md` §4 amendments.

1. **Strings are bytes.** A Lua 5.1 string is an 8-bit byte string.
   `LuaString.data` is the decoded bytes; `LuaString.value` is `data`
   decoded as UTF-8 with `surrogateescape`, so invalid UTF-8 (reported
   causes: a name cut mid-character, binary an addon stored, **[verify]**)
   parses and rebuilds byte for byte; `LuaString.raw` is the source bytes
   of the literal, quotes included. `\ddd` is
   one byte (0 to 255), so `"\195\169"` is `"é"`. Raw bytes 0x80 and above
   are kept as they are. A `value` holding lone surrogates is not JSON-safe:
   in JSON a string that is valid UTF-8 is carried as text, and one that is
   not is carried as base64 of `data` with a flag saying so; M10-14's output
   models name the fields, and the human output says the same thing.
2. **Escapes are Lua 5.1's.** Accepted, with their Lua 5.1 meanings: `\a`,
   `\b`, `\f`, `\n`, `\r`, `\t`, `\v`, `\\`, `\"`, `\'`, `\ddd` (one to
   three digits, at most 255), and a backslash before a line break (CRLF,
   LFCR, LF or CR counts as one line break, decodes to `"\n"` and advances
   the line count by one). Rejected with a position: `\x`, `\u{…}`, `\z`, a
   `\ddd` above 255, and any other character after a backslash. Which of
   these the client actually writes stays **[verify]** (§4.2 amendment).
3. **Raw control bytes.** Any byte other than CR, LF and NUL inside a
   string literal is accepted and kept (a raw tab, 0x02); a raw CR or LF
   ends the string with an "unterminated string" error; a raw NUL is
   rejected as §4.3 says
   (**[verify]**: the same client writes raw control bytes into other
   files).
4. **`to_python()`.** A top-level `X = nil` is kept as the key with `None`,
   so it differs from a file that never names `X`. An empty table becomes
   `{}`. Every Lua 5.1 number is a double; `int` or `float` in the output
   follows how the number is written, not a client type, and the
   docstrings say so.
5. **Performance.** Until a real file of that size is captured, the M10-04
   PR measures the target on a constructed input and says it is
   constructed.
6. **Positional against bracketed keys.** Lua 5.1 stores pending
   positional entries in batches of 50 (`LFIELDS_PER_FLUSH`): before the
   next field once 50 are pending, and at the closing brace. So in
   `{"x", [1] = "y"}` the client loads `"x"` for key 1, but after 50
   positional entries a following `[1] = "y"` loads `"y"` (**[verify]**,
   from memory of `lparser.c`). The parser flags the later entry in the source
   as the duplicate; `to_python()` takes the value Lua 5.1 would load.
7. **The document alone rebuilds the source.** Every token keeps the exact
   bytes in front of it (whitespace, line breaks, comments) and its
   separator (`,` or `;`), and the document keeps the bytes after the last
   token. Comments therefore have a place wherever they occur: between
   top-level assignments, on their own line inside a table, after a value
   on the same line, after an opening brace. Rebuilding bytes from the
   document, without the source, gives the source exactly. M10-04T grades
   this with a rebuild that uses only the document; M10-12's serializer is
   then this rebuild for unmodified documents, and M10-04 does not need
   reopening for it. A comment the client never writes is still kept (L4). A long-comment
   opener (`--[`, zero or more `=`, `[`) is rejected with a position, as
   long-bracket strings are, unless a fixture shows the client writing one;
   `-- [1]` and `--[1]` are line comments.
8. **Key styles.** Besides `positional`, `["string"]`, `[number]` and bare
   `name`, a `[true]`/`[false]` key (allowed by §4.1) has the style
   `boolean`. Only the later of two equal keys (Lua key equality: `a` and
   `["a"]`, `[1]` and `[1.0]` and the first positional entry) is flagged
   `duplicate`.

*Amended 2026-09-23 (owner decision after the M10-04 reviews: option 1;
rewritten after fix rounds 2 to 4):* two more bounds, each raising
`LuaLimitError` with a position. A number literal longer than 4300
characters is refused, so no conversion is quadratic (the same limit CPython
sets on int parsing). And every document is charged against a parse budget,
`MAX_COST` (a module constant, in bytes): the input buffer, then for each
table entry and each top-level assignment a base cost plus every object
built for it that is not shared (each unshared trivia, lead, comment, key
and value text, counted with its object overhead; a trailing comment twice,
as it is held twice), plus time charges: an entry the fast regex cannot
take, a table, every backslash in a string literal (which bounds the escapes
decoded later), every escaped key, and decoding each distinct escaped key
at parse. An entry or assignment shared whole with an identical earlier one
still costs a fixed amount, for its parse time. A document over the budget
is refused at the entry or assignment that crosses it. The target covers
every document within the budget, whatever its shape. The constants are
calibrated by `lab/core/tests/luadata_bench_constructed.py --at-budget`,
which fills each constructed shape to just under the budget and parses it
in a fresh interpreter. Measured on the owner's M1 (16 GB) on 2026-09-27,
load average 1.8 to 3.7, peak memory as `/usr/bin/time -l` reports it
(which counts compressed memory; `ru_maxrss` can under-report):

| Shape at the budget | Entries | File | Peak memory | Parse |
|---|---|---|---|---|
| Most memory: `[1000000] = 1,` one per CRLF line (distinct number keys) | 2,956,296 | 45.1 MiB | 1,121 MiB | 4.3 s |
| Slowest (±5 %, see below): `  [  "k…"  ]  =  {  }  ,  -- …` (wide trivia, distinct comments) | 1,408,267 | 59.1 MiB | 810 MiB | 6.4 s |
| `["n"]=true;` (one short key, repeated) | 4,771,781 | 50.1 MiB | 764 MiB | 6.0 s |
| `["\1"]=0,` (one escaped key, repeated) | 2,744,626 | 23.6 MiB | 442 MiB | 4.5 s |
| `["\1…"]=0,` (distinct escaped keys) | 1,057,499 | 16.1 MiB | 409 MiB | 4.3 s |
| `["\` line break `"]=0,` (escaped line break key, repeated) | 2,744,626 | 23.6 MiB | 442 MiB | 4.1 s |
| Dense client shape: `0,` one per CRLF line | 6,609,191 | 25.2 MiB | 194 MiB | 5.4 s |
| Dense client shape: `true,` one per CRLF line | 6,497,171 | 43.4 MiB | 210 MiB | 5.1 s |

"Slowest" holds only within about ±5 %, which is the spread machine load
alone produces at the budget. The comment-led `--`-line-break-`0,` list
(3,221,286 entries, 15.4 MiB, 651 MiB) is as slow within that margin: the
M10-04 code review's interleaved rounds measured it at 6.3 s against 6.1 s
for wide trivia. Re-measured on 2026-09-27 on the owner's M1 with
`--at-budget wide-tables` and `--at-budget comment-zeros`, interleaved, three
rounds, load average 1.3 to 2.3: wide trivia 6.04, 6.05 and 6.06 s; the
comment-led list 5.95, 5.96 and 5.99 s.

The bench's other shapes (distinct numbers and strings, string keys, empty
tables, top-level assignments, `0;` and `\v0,` lists, comment-led lists,
§4.2 reference-layout comments with distinct strings, 70-byte distinct
comments) all measured between these rows. *Owner decision 2026-09-24:* the
budget, not the file size, decides what parses. A document over `MAX_COST`
is refused with `LuaLimitError` even when it is smaller than the 50 MB the
performance target names; the target holds for documents within the
budget. Measured refusal points for 50 MiB files in the Forever layout
(`lab/core/tests/luadata_bench_constructed.py --shape ids|zeros`): a flat
positional array of distinct six-digit integers, 5.33 million entries in the
file, is refused at about 3.51 million entries; an array of `0,`, 13.1
million entries, is refused at about 6.46 million. The same holds, sooner,
for the §4.2 reference layout that the retail client writes (tab indentation
and a `-- [n]` comment after each positional entry; each comment is charged
twice, as it is held twice). A 50 MiB array of distinct six-digit integers
in that layout, 2.18 million entries, is refused at about 2.03 million; an
array of `0`, 2.82 million entries, at about 2.62 million. The Forever
client writes no `-- [n]` comments (`docs/LAB_FORMATS.md` §4.2 amendment of
2026-09-22), so this matters only if a retail install's SavedVariables are
read. The auction, collection and `true` shapes at 50 MiB parse in both
layouts. The parse tree uses immutable tuples for speed; Pydantic models
are built at the CLI output boundary (M10-14).

### 6.5 `wtfconfig` — Config.wtf, bindings, macros (M10-07)

Per `docs/LAB_FORMATS.md` §5–§7. Read-only in Wave 1, lossless (L4):

- `Config.wtf`, `config-cache.wtf`: ordered `SET name "value"` entries;
  lookups are case-insensitive on name, original case preserved; duplicate
  names kept in order with the last one reported as effective.
- `bindings-cache.wtf`: ordered `bind KEY ACTION` lines plus anything else
  verbatim.
- `macros-cache.txt`: macro records with id, name, icon, body; body keeps
  its own line endings.

Each parser exposes `lines` (everything, in order, typed or `Unknown`) and a
convenience view. No writer in Wave 1; the document model must be sufficient
for one (that is the reason `Unknown` lines are kept).

*Amended 2026-11-09 (M16-25, §18.1 item 6):* budgets and the BOM.

- **Budgets.** Each file type has a byte budget and a line budget:
  `Config.wtf` and `config-cache.wtf` 4 MiB and 50,000 lines,
  `bindings-cache.wtf` 4 MiB and 50,000 lines, `macros-cache.txt` 4 MiB
  and 50,000 lines. The real files are a few KiB; a full macros file is at
  most about 38,700 lines (150 records of up to 258 lines, the slot counts
  **[verify]**). A file over either budget is refused with `WtfLimitError`
  at the first byte or the first line past it (line, column, byte offset),
  before any line model is built. The readers read at most the budget plus
  one byte. A serial RSS probe parses the densest shapes at each budget,
  two-line macro records included. It measured about 35 to 61 MiB of
  growth on Linux, at most 61 MiB for config, holds Linux under 100 MiB,
  and measured a refusal at none.
- **The BOM.** A leading UTF-8 BOM is the document's `bom`, a prefix token,
  and never part of line 1. `to_bytes()` is `bom` followed by the lines, so
  it stays byte-identical (L4), and a `SET` line right after the BOM is
  line 1 for `cvar get`. Only the first three bytes can be the BOM. Whether
  the client ever writes one is **[verify]**: no capture shows it.

### 6.6 `gamedata` — DB2 tables by build (M10-08)

Source and rationale: ADR-0022, `docs/DATA_SOURCES.md` (wago.tools).

- `builds()` → products and their builds from the wago.tools builds
  endpoint, cached with a short TTL.
- `table(name, build)` → path to a cached CSV for that table at that build.
  Cache key is `(table, full build string)`; an existing file is never
  overwritten (L5); downloads go to a temp name in the cache directory and
  are renamed into place; a sidecar JSON records URL, fetch time, byte
  count and SHA-256.
- `rows(name, build)` → iterator of `dict[str, str]`. No type coercion in
  Wave 1; column typing arrives with whichever wave needs it (it requires
  WoWDBDefs).
- `resolve_build(flavor)` → the wago.tools build matching an installed
  `Flavor.version`, or a typed `BuildNotPublished` error.
- Polite client: one connection, a descriptive `User-Agent` with the repo
  URL, retry with backoff on 429/5xx, no parallel fetches. The exact query
  parameter for the build (`build=` vs `version=`) is decided by the
  recorded fixture, not by this document.

Tests replay recorded responses (small tables only). A `@pytest.mark.live`
test exists for manual verification and never runs in CI.

Local CASC reading (the install's own `Data/`) is deferred to the wave that
needs models or textures. `gamedata` exposes a `Source` protocol so a CASC
source can be added beside the HTTP one without changing callers.

*Amended 2026-09-29 (Wave 3 plan; ADR-0028 accepted by the owner 2026-09-30):* typed columns arrive in Wave 3
as `wowlab_core.db2lake` (§14.2, ADR-0028), inferred from the build's data
rather than from WoWDBDefs, and `gamedata.rows` stays untyped. A table the
build lacks answers `HTTP 400` at wago, which M12-02 maps to
`TableNotPublished`.

### 6.7 `process` — is the client running (M10-09)

`running_clients()` → processes whose executable lives under an install root
or whose name matches the known client names (`Wow.exe`, `WowClassic.exe`,
`WowT.exe`, `WowB.exe`, `World of Warcraft`, `World of Warcraft Classic`, and
whatever M10-03 records for Forever), with pid, exe path and the flavor
folder if derivable. `psutil` only; no process memory access, no handles
opened on the client (L7). Access-denied on a process is reported as
"unknown", and `guard` treats unknown as running.

> **Amendment 2026-09-21 (M10-09 security review; wording by the
> security-reviewer, verified against the merged code at 35f2efc).**
> Two sentences above cannot be met as written, and one allowed call turned
> out to cross ADR-0023 on one platform. They now read as follows.
>
> - **Handles.** The module opens no handle itself and makes no call that
>   requests `PROCESS_VM_*`, `PROCESS_QUERY_INFORMATION`,
>   `PROCESS_DUP_HANDLE` or `PROCESS_CREATE_THREAD` on any process. On
>   Windows, `psutil.process_iter()` opens a
>   `PROCESS_QUERY_LIMITED_INFORMATION` handle on every process while
>   enumerating (the right Task Manager uses); "no handles opened on the
>   client" is unachievable with `psutil` there and is withdrawn.
> - **`cmdline` is never called on Windows.** There `Process.cmdline()` opens
>   the target with `PROCESS_QUERY_INFORMATION | PROCESS_VM_READ` and reads
>   its PEB with `ReadProcessMemory` (psutil 7.2.2,
>   `arch/windows/proc_info.c`), which is a process-memory read (L7). On
>   other platforms it is a kernel listing call (`sysctl`, `/proc`) and stays
>   a fallback for a denied or empty `exe()`. A path taken from `argv[0]` may
>   add a match; it never clears a process.
> - **Unknown.** A process is reported as unknown when neither a name nor an
>   OS-reported executable path could be read, when its only name may be a
>   truncated client name, or when inspecting it raised an error `psutil` did
>   not classify. A process with a readable, non-matching name and a denied
>   `exe()` is not reported: on the owner's Mac one of ~810 processes always
>   denies `exe()`, so the literal rule would make `guard` refuse forever.
>   Consequence: a client with an unlisted executable name *and* a denied
>   `exe()` reads as not running, so callers pass the install root they are
>   writing to and the executable names they find in its flavor folders
>   (`extra_names`); discovery does not report executable names (reworded
>   2026-09-22 after the M10-05 review).
> - **Three routes to `cmdline()` on Windows, all closed.** The module does
>   not call it there; psutil's `name()` on Windows does not use it; and
>   psutil's own `Process.exe()` wrapper, which falls back to `cmdline()` when
>   the platform query is denied or empty, is handled by shadowing `cmdline`
>   on the `psutil.Process` instance for the duration of each `exe()` call
>   and restoring the instance exactly afterwards, so the fallback sees an
>   empty command line. The same shadow guarantees on every platform that a
>   path labelled as OS-reported is not an `argv[0]` guess. This depends on
>   psutil reaching that fallback through the instance's public `cmdline`;
>   tests drive a real `psutil.Process` with the platform layer stubbed and
>   recorded, on every CI platform including Windows, and fail if that
>   routing changes. A psutil upgrade that turns those tests red is not
>   merged until this section is revisited.
> - **Injection and threads.** The shadow applies to real `psutil.Process`
>   objects (and subclasses) only; injected objects are never modified.
>   `process_iter` injection is a test seam: production callers, `guard`
>   included, use the default probe and never wrap psutil objects. The module
>   serialises itself with a lock: one inspection runs at a time per
>   interpreter, and a `process_iter` callable must not call back into the
>   module.
> - **`guard` and the probe.** `guard` treats `unknown`, and any exception
>   raised by the probe, as running (an M10-11T grader).

### 6.8 `combatlog` — tokenizer (M10-13)

Per `docs/LAB_FORMATS.md` §8. A streaming tokenizer: timestamp, event name,
and a list of fields with quoted strings, nested brackets and parentheses
handled. No event semantics in Wave 1. `follow(path)` yields new records as
the client appends, surviving truncation and rotation. Unparseable lines are
yielded as `Unparsed` with the raw text.

Whether Forever writes a useful combat log at all is an open question for
M10-03. If the owner's capture shows it does not, this module ships against
retail fixtures only and says so.

*Amended 2026-09-28 (M10-13 review):* an exception to L4 granted by the
owner on 2026-09-28, recorded in AGENTS.md. A line longer than 1 MiB (`combatlog.MAX_LINE_BYTES`; hostile input, since no real line
comes near it) is yielded as `Unparsed` holding only its first 1 MiB, flagged
`truncated`, with the line's full byte `length` and its real ending. That
keeps memory bounded, and the same line gives the same entry however the file
is read or chunked. Every other line keeps its text, ending and offset, so a
log with no such line is rebuilt byte for byte.

*Amended 2026-10-18 (M13-41):* `read_log` and `tokenize` take `events=`, the
event names a caller reads. The 1 MiB rule comes first and is unchanged: an
over-long line is the truncated `Unparsed` it always was, whatever its event.
A line is then yielded as `Skipped` (its offset, event name, text and ending)
and not tokenized when the text before its first two spaces is a timestamp
and its first comma-separated field after them is a bare event name
(`[A-Za-z0-9_]+`) not among `events`. Every other line, including one whose
first field is quoted, holds a quote or bracket, or is not ASCII, is
tokenized exactly as without `events`. `Skipped` keeps the line's bytes and
ending, so a filtered read still rebuilds the file byte for byte. A
malformed line of an event not asked for is not tokenized, so it is a
`Skipped`, not an `Unparsed`. `wowlab binds coach` reads with
`events=CAST_COUNT_EVENTS` (`COMBAT_LOG_VERSION`, `SPELL_CAST_SUCCESS`), so
its count of lines the tokenizer could not read covers only those events'
lines and lines with no timestamp and bare event name.

### 6.9 `snapshot` — content-addressed store (M10-10)

Store location: `platformdirs.user_data_path("wowlab")/store/`. Never inside
an install (L1), never inside the repository.

- Objects: SHA-256 of file content, stored once, zlib-compressed,
  `objects/ab/cdef…`.
- A snapshot is a manifest: id (UTC timestamp plus short hash), label,
  install root, flavor folder, flavor version at capture, the subtrees
  captured, and a sorted list of `(relative path, sha256, size, mode,
  mtime)`. Manifests are JSON with sorted keys; byte-deterministic for the
  same tree.
- Default subtrees: `WTF/`, `Interface/AddOns/`, `Fonts/`, and loose files
  under `Interface/` outside `AddOns/`. `Cache/`, `Logs/`, `Screenshots/`,
  `Errors/` and everything under `Data/` are excluded by default;
  `Screenshots/` can be opted in; a restore never writes it back (§6.11,
  M13-30).
- `create`, `list`, `show`, `diff(a, b)` (added / removed / changed, with a
  `luadata`-aware structural diff for `.lua` SavedVariables when both sides
  parse), `verify` (re-hash objects), `gc` (unreferenced objects, dry-run
  first).
- Snapshots are immutable. There is no edit; a label change is a new
  manifest field write guarded by id, and nothing else mutates.
- Creating a snapshot while the client runs is allowed and recorded in the
  manifest (`client_running: true`); SavedVariables on disk are then stale
  relative to the session, and `show` says so.

*Amended 2026-09-28 (M10-19, from the M10-17 security review):*
`SnapshotStore.refuse_holding(root)` refuses, reading only, a store that is
an ancestor of `root` (`StoreLocationError`, the message `create` uses).
That is the one overlap a store outside every install can have, so
`wowlab snap create` runs it before `guard.store_lock(create=True)`. That
case is refused with exit 1 and nothing created, not even `<store>/lock`.
A store inside any install, including one that also holds the captured
install, is not `refuse_holding`'s case: the gate still refuses it, with
exit 3.

*Amended 2026-09-28 (M11-08):* `SnapshotStore.list_tree(root, subtrees, *,
exclude=())` returns every path `create` would walk, sorted, with its kind
(`file`, `symlink`, `other`) by `lstat`. It reads listings and `lstat` only,
opens no file and creates nothing. `profiles` uses it to find the files added
under a profile's subtrees since the save (§13.3). A manifest gains an
optional `purpose` field (`"profile"`, set through `create(...,
purpose=...)` by `profiles.save`); when it is `None` it is left out of the
manifest file, so every manifest without one is byte-for-byte as before.
Like the label, it is not in the fingerprint.

*Amended 2026-09-28 (M11-11, #107):* every read of a store file (objects,
manifests, the manifest already at an id) and every file `create` captures
goes through one helper that opens with `O_NOFOLLOW`, `O_NONBLOCK` and
`O_NOCTTY` where the platform has them, requires `fstat` to show a regular
file, and reads a bounded length; a linked or non-regular store file is
refused (a linked object is never reused), and a FIFO swapped in during a
read can no longer block. Capping how far an object inflates is M11-15.

*Amended 2026-09-28 (M11-15, from the #107 security review):* (a) `gc` lists
`objects/` by `lstat` and follows nothing: a shard or item that is a link
(on Windows also a junction or other name-surrogate reparse point) or not a
regular file is never a candidate and never listed into, and is named in a
new `GcReport.skipped`; a delete goes through descriptors on `objects/` and
the shard opened without following a link and checked against the listing
(on Windows, which has no such descriptors, the item is renamed into the
store's `tmp/`, deleted there only if it has the listing's device and inode
and is not a link, and renamed back otherwise; an empty shard is removed the
same way), so nothing is ever deleted through a link, and an object whose
path changed since the listing is skipped, not deleted. `gc` also refuses
outright, as for a manifest that does not load, when `manifests/` is a link
(or junction) or not a directory, or is missing while `objects/` holds
anything: a dangling link or an unmounted volume would otherwise make every
object look unreferenced. `create` makes `manifests/` before it stores its
first object, so a store it wrote always has one. (b) `read_object(sha256, *, size=None)`
takes the manifest entry's recorded size and inflates at most `size + 1`
bytes, refusing an object that would inflate past it; `read_file`, guard's
restore, undo and rollback, and `snap diff` pass it, and `None` (unbounded)
is left for a caller holding a bare digest. (c) `create`'s reuse check
freshens an object's mtime with `os.utime` on the descriptor it re-hashed
where the platform takes one; on Windows it `utime`s the path only after
`lstat` shows it is still that file and not a link, and a path that no
longer names the checked file is rewritten, never reused.

*Amended 2026-09-28 (M11-18, from the #112 security review):* (a) `create`
never writes through a link. A store whose `objects/`, `manifests/` or `tmp/`
is a link (on Windows also a junction), dangling or not, or is not a
directory, is refused (`SnapshotError`) before the walk, and nothing is made
behind it. Every object and manifest is staged in `tmp/` and moved into its
object shard or `manifests/` through descriptors on those directories, each
opened with `O_DIRECTORY | O_NOFOLLOW` relative to its parent, checked against
its `lstat`, and used for `os.replace(..., src_dir_fd=, dst_dir_fd=)` (POSIX);
on Windows each directory is checked by `lstat` and a link refused, then
checked again just before the rename. A shard that is a link refuses the
`create` when it is reached; the reuse check never reuses an object through
one (the object must be the entry of the checked shard). The store root is
opened as named, so a store below a linked directory still works. `set_label`
writes its manifest the same way. *2026-09-29 (M11-18 fix rounds 1 and 2):*
one `create` holds the store root, `objects/`, `manifests/` and `tmp/` open for
its whole run, at most four descriptors, and re-checks each against its path
by `lstat` through its parent's descriptor on every use (one that no longer
matches is reopened, which refuses a link). Object shards are opened per use
and closed after it: holding all 256 would exhaust macOS's default soft limit
of 256 descriptors. A directory that cannot be opened for any reason other
than being a link or not a directory (`EMFILE`, `EACCES`) is reported as
"cannot open", never as a link to move aside. What can still end up outside the store on
Windows, where there are no directory descriptors, if a directory is swapped
for a link after its last check: an empty two-hex shard directory (made by
the `mkdir` through a swapped `objects/`), a staged temp file (removed when
`create` refuses), or the finished object if the shard is swapped between
the re-check (`still_checked()`) and `os.replace`. Directories renamed away,
rather than replaced by a link, after their descriptor is opened are written
into where they now are; one writer per store is assumed. Reads are not
covered: `read_object` opens an object by path with `O_NOFOLLOW` on its last
component only, so restore, undo, rollback and `snap diff` still read
through a linked `objects/` or shard. (b) On Windows, gc's delete-by-rename checks
`tmp/` only before its rename: a `tmp/` swapped for a link at that last moment
moves gc's own, already unreferenced object into the outside directory, where
it is deleted; nothing else is deleted. (c) Parked `tmp/gc-<uuid>` leftovers
get no cleaner: one exists only after a failed move back (which raises naming
it) or a crash mid-delete, and it may be a file a swapped link made the rename
move from outside the store, so deleting it unasked would be the delete
through a link gc refuses; nothing reads `tmp/`, so it costs only space until
the owner removes it. (d) `verify` names a linked `objects/` as `objects/`
(`OBJECTS_DIR_ENTRY`) instead of `.`, and `snap verify` says nothing under it
was checked and that reads still follow it. (e) `GcReport` gains
`removed_bytes`, the size of the objects actually removed; `snap gc` reports
it, not `unreferenced_bytes`, after a real run.

*Amended 2026-10-17 (M13-15, long paths on Windows):* `create` and
`list_tree` reach a path past Windows' plain limit (`MAX_PATH`) whatever
`LongPathsEnabled` says: `wowlab_core.longpath` spells a path whose absolute
form is 240 UTF-16 units or more (the unit Windows counts in; a character
outside the Basic Multilingual Plane counts two) as `\\?\C:\...` (or
`\\?\UNC\server\share\...`) as the argument of the system call only. Paths
are plain everywhere else. A root given relative is made absolute first; a
root given in `\\?\` form is recorded plain in the manifest's
`install_root`, and refused when it has no plain spelling (a volume GUID
path, a `..` component, a trailing dot). A file or folder the walk is told
is missing (`FileNotFoundError`, which Windows also raises for a plain path
past the limit) is skipped as removed only when an extended-length `lstat`
agrees; that `lstat` prefixes the listed path as it is, without normalising
it, so a name such as `foo.` is looked at itself. Otherwise `create` raises
`SnapshotError` and writes no manifest. The same spelling reaches `install`
discovery, `layout`, the first-run survey, `doctor`'s client and config
reads and the readers (`luadata.read`, `wtfconfig.read_*`, `toc.read_toc`,
`combatlog.read_log`). `Install.root` and `doctor`'s output are plain:
discovery reports a `\\?\` root with no plain spelling as not an install
(`unreadable`; the message quotes the root as given).

*Amended 2026-10-18 (M13-44, the readers M13-15 left on plain paths):* the
same spelling reaches `luadata`'s sibling reads for `serialize(...,
target=...)` (the folder listing, each sibling's `lstat`, real-path check and
open), `profiles` (the folder speller and the `lstat` walk `disk_state`
makes on Windows), `pathfacts` (`explain`'s spelling, `stat` and snapshot
facts), `gaps`, `addoninstall` (the source folder and the installed addon
folder), `combatlog.find_logs` and `follow`, and the plain-path lookups in
the CLI (`tree`, `explain`, `sv dump`, `sv merge`, `log tail`, `snap
restore`'s checks). A containment check resolves both sides by
`longpath.realpath` (the extended spelling resolved, then made plain), so a
link past the plain limit is still seen. A path argument typed in `\\?\`
form with a plain spelling (`explain PATH`, `sv dump FILE`, `sv merge FILE`)
is taken by that plain spelling, so `sv dump --json`'s `file` and
`explain`'s `query` name it plainly.

*Amended 2026-10-18 (M13-52, owner decision; M13-58):* a snapshot manifest
keeps a link's target text as `readlink` answered it, `\\?\` prefix
included on Windows, because `guard` and `profiles` compare that text raw
to raw and it is evidence of what the disk said; the two printers that show
a stored target (`snap show` and `profile save`/`profile show`) print it
through `longpath.plain_text` on Windows, relative text as stored, and
every `--json` keeps the raw string. The plain-path readers above also
include `labaddon`'s `WowLab.lua` reads (`char list`, `char show`, the
survey) and `tree PATH` / `tree --install PATH`, which take a `\\?\`
argument with a plain spelling by that spelling.

*Amended 2026-11-09 (M16-04, §18.1 item 1):* a snapshot travels between
computers as one zip archive, `wowlab_core.snaparchive`. It holds
`manifest.json` (the manifest file byte for byte), one `objects/<sha256>`
entry per distinct content (the file's bytes, deflated by the zip), and the
zip comment `wowlab snapshot archive 1`; every entry is dated 1980-01-01,
so one snapshot always exports to the same bytes. `snap export <id> FILE`
reads the store only, checks every object against its name and size as it
reads it, and creates FILE exclusively (`O_EXCL | O_NOFOLLOW`: an existing
file or a link there is refused, never replaced or followed). FILE inside
any install is refused by guard's inside-any-install rule, before FILE is
created and again once it exists, before a byte is written; FILE inside the
store is refused too. `snap import FILE` treats the archive as hostile: it
is opened as a store file is (no link, no FIFO), nothing is extracted to a
path, every entry name must be exactly `manifest.json` or `objects/` and
64 lowercase hex digits, once each (anything else, including `..`, an
absolute path, a directory, a link, encryption or an unknown compression,
refuses the archive), the manifest must load as a store manifest does and be
in the canonical encoding (`snapshot.parse_manifest`), the archive must
hold exactly the objects the manifest names at the sizes it records, and
the sizes are bounded (1 GiB an object, 16 GiB in all, 64 MiB of
manifest, 250,000 entries; amended below). `SnapshotStore.add_snapshot` then streams
each object, at most one byte past its recorded size, into a staged file
under `tmp/` while hashing it; only when every object has verified are they
moved into their shards and the manifest written last, so a corrupt
archive adds nothing. An id already in the store with the same bytes adds
nothing; with other bytes (a relabelled copy) it is refused. The import
holds the store lock. An imported snapshot keeps the install root it was
taken of, so it is restored with `--into-root` (and `--into-flavor` when
the folder has another name there). `wowlab ui` refuses `snap export` whole
(its FILE is required), for the reason it refuses `looks page --out`.
*2026-11-10 (M16-04 review round 1):* (a) On POSIX the export file is
created through a descriptor on its folder, held to be the folder that was
checked; a failed export removes the file only while its name still names
the file it created (device and inode, not a link), so an install's own
file reached through a swapped folder is never removed. (b) An imported
manifest is held to `snapshot.check_foreign_manifest`: `created_at` well
formed, equal to the moment in its id, and no later than this computer's
clock plus ten minutes; `flavor_folder` one folder name; every subtree and
excluded path relative and that folder or under it; every entry under a
subtree and under no excluded path. (c) The store records each imported id
as an empty file `imported/<id>`, written before the manifest; the
manifest's bytes and fingerprint are unchanged. `kind_of` reports such a
snapshot as `imported` (a fifth `SnapshotKind`; a manifest still records
only the four, `RecordedKind`), whatever its manifest claims, so
`latest-user` never names it; `latest` and `~N` still go by date, which
(b) holds to the past. `snap show` prints the kind. (d) Before `zipfile`
reads the central directory, the end record (Zip64 included) is read where
an exported archive has it, right before the comment, and the entry count,
the directory size and the comment are checked.
*2026-11-10 (M16-04 review round 2):* (a) Whenever a Zip64 locator sits
before the end record, both Zip64 records `zipfile` could use (at the
locator's offset, and just before the locator) are read and bounded, as
the classic record is, whatever its fields say. The bounds are now 250,000
entries and a central directory of 250,000 x 210 bytes (about 35 MiB, room
for that many entries as an export writes them); the directory size is the
bound that holds, since `zipfile` reads entries until it runs out (at most
about 793,000 of the shortest). (b) On POSIX the export's folder is opened
as resolved, without following a link, and it and every folder above it
are examined for install markers through descriptors (`..`), so a folder
swapped before or after the open cannot put the file in an install; on
Windows the path checks before and after creation narrow that window
without closing it. (c) `explain`'s snapshot facts and `snap show --json`
report an imported snapshot's kind as `imported`; a `Manifest` accepts
that kind, and `create` never writes it.
*Amended 2026-11-10 (M16-67, M16-76, M16-77; #422, #437, #438):*

(a) On POSIX, `snap export` creates FILE 0600, whatever the umask, and every member of the archive carries mode 0600 in its external attributes. A tool that reads the Unix bits, such as `unzip`, unpacks it owner-only. The export stays deterministic.

(b) A snapshot id, a manifest file name and a manifest's `created_at` are ASCII digits only (`[0-9]`, never `\d`). A name spelled with other Unicode digits is never loaded as a snapshot: `snap list` names it as damaged, as in (c), and no reference resolves to it.

(c) A stored manifest's `created_at` must be the moment its id carries. `create` has always written both from one moment. A manifest that fails this is damaged, as any manifest that does not load is: `snap list` names it and exits 1, `latest`, `~N` and `latest-user` refuse, and `snap gc` will not run. An import is held to the same rule, and to its own check against future dates.

*Amended 2026-11-19 (M19-09; owner decision of 2026-11-19, §20.8 decision 9):*
a snapshot can be removed. "Snapshots are immutable" above still holds of
a snapshot that exists; removing one takes it out whole.
`SnapshotStore.remove(id)` removes exactly one manifest, by full id, and
the empty `imported/<id>` record of an imported one; no object is deleted.
The manifest must load (a damaged one is not removed this way);
`manifests/` is opened as `create` opens it, never through a link; the
file removed is the regular file that was read, checked again by `lstat`
just before the delete; and a store inside any install is refused first,
by `create`'s rule (L1). `wowlab snap rm ID [ID…]` (ids as the other
`snap` commands take them) holds the store lock for the whole run. Under
it, it resolves every ID (one that names no snapshot refuses the run,
nothing removed; an ID given twice counts once), reads the journal, and
refuses a snapshot any journal record names as its pre-write snapshot,
unless `--break-undo` is given. *Corrected 2026-11-19 (M19-09 review):*
the plan then says, for each such snapshot, what is lost, decided from the
journal: for the snapshot of the change `wowlab undo` reverses now (the
undo target, the most recent change), that `undo` will no longer be able
to reverse it; for an older change's snapshot, that `undo` only ever
reverses the most recent change, so it is not affected, and that `snap
restore` from that snapshot will no longer be possible. (This branch first
said "`undo` of that change and of every earlier one becomes impossible",
which is untrue for an older change: undo never reached it.) The refusal
without the flag names the change by its journal label and says the files
can no longer be put back as they were before it. A damaged manifest is
refused in the player's words, pointing at `snap verify`. It shows the plan and asks (`--yes`, `--dry-run`,
`--json`: `SnapRmReport`, whose `plan_lines` are the text plan). The
objects stay until `snap gc` drops the ones nothing refers to.
*2026-11-19 (M19-09 security review):* `snap gc` keeps an unreferenced
object younger than its grace period (an hour, `GC_GRACE_SECONDS`,
unchanged), and a forget's pre-write snapshot usually holds one, so a
forget, `snap rm` and `snap gc` in one sitting can keep the forgotten
player's copy. `GcReport` gains `kept_young` (the count left only for
that reason); `snap gc` says it, after "Removed" and after "Nothing to
collect" alike, and that a run after that hour removes them; `snap rm`'s
last plan line and its result, and the forget sentence of §20.3, say that
files stored in the last hour stay until a `snap gc` run after that hour.
The command
never opens the install and does not go through `guard`'s transaction: it
writes only wowlab's own store, as `snap gc` does. `undo` of a record
whose snapshot was removed refuses and changes nothing, with the message it
gives for any snapshot it cannot read (no new recovery wording, ADR-0037).
`wowlab ui` does not offer `snap rm` (owner, 2026-11-19): the server
excludes it with its own reason, though it declares `--yes`.
*Amended 2026-11-19 (M19-12; owner decision of 2026-11-19, "allow by full
id"):* a damaged snapshot can be removed. `SnapshotStore.remove_damaged(id)`
removes a manifest that is a regular file and does not load, in `remove`'s
order (a store in an install refused first; `manifests/` never through a
link; `lstat`, a read through the directory's descriptor confirming it
still does not load, `lstat` again, unlink through the descriptor), and its
`imported/<id>` record; a link or anything not a regular file in its place
is refused, and so is a manifest that loads. `snap rm` takes that path only
when the ID typed is the complete id: a start or end of one, `latest`,
`latest-user` or `~N` naming a damaged snapshot refuses the whole run as
before, now saying a damaged one goes only by its full id with
`--break-undo`. The flag is required for every damaged snapshot, whether
or not a journal record names it. The plan says it is damaged, that wowlab
cannot tell what it held or whether a change needs it, and, from the
journal (the id is the manifest's file name), which change it was taken
before, as for a readable one, or that the change history does not name
it. Several IDs stay all-or-nothing. `SnapRmItem` gains `damaged`; its
`created_at`, `kind` and `files` are null for a damaged item. `snap gc`
still refuses while a manifest does not load (`DamagedManifestError`, a
`ManifestIntegrityError`), now in the player's words, naming `wowlab snap
verify` and `wowlab snap rm <full id> --break-undo`, never the loader's
text, which quotes the file. A link or anything not a regular file in a
manifest's place is not damaged in this sense (`ManifestNotAFileError`):
`snap gc` and `snap rm` both say something other than a snapshot record
stands there, name the id, and say wowlab leaves it alone and it can be
removed by hand. Nothing else about `snap gc`, `undo`,
`doctor` or recovery changes (ADR-0037).

### 6.10 `guard` — the write gate and restore (M10-11) — load-bearing

The only module that writes into an install (L2, ADR-0021).

This section states the gate as it is on `main`. The text it replaced and every dated amendment, with each owner decision in its own words, are in Appendix A; a date cited below names the amendment there that a rule came from, and Appendix A's key says where an older reference such as "§6.10 item 2" or "§6.10 (a1)" points.

```python
with guard.transaction(flavor, label="try new keybinds") as tx:
    tx.write(rel_path, data)  # bytes
    tx.delete(rel_path)
    tx.restore(snapshot_id, paths=None)
```

**Public surface.** `transaction()`, `undo(*, store=None, expected_id: str | None = None)`, `history()`, `store_lock(store: Path | None = None, create: bool = False)`, `GuardError`, and `GuardBusyError` and `ChangedSinceSnapshotError` (each a `GuardError`) are exported from `wowlab_core.guard` (2026-09-22 item 4, 2026-09-28). `tx.restore` also takes `into=Target` (restore into another target, below). `guard.history()` lists transactions as `HistoryRecord`s. Besides what the base text gave them, they carry `temps_removed` and `temps_left` (flavor-relative paths; 2026-09-22 item 4), `paths_left` (2026-11-10, M16-84 (a)) and `undoes` (2026-11-11 (a1)).

**Dry run.** A dry-run mode returns the plan (paths, before/after hashes, bytes) without touching the install; the CLI prints the plan and asks unless `--yes`. A dry run takes the same locks as a real run; creating the lock files and their directories is the only thing it writes, never inside the install (2026-09-22 item 1). It takes no pre-write snapshot, so it makes no changed-since-snapshot check (item 3), runs no temp cleanup (item 2), does not check that the journal can be read in full (2026-09-23) and writes no journal record. The flavor-character refusal below applies to a dry run too (2026-11-11 (e)).

#### Entering a transaction

`transaction()` validates the flavor and runs the store-overlap check (lock paths included), then takes the store lock, then the install lock, then runs the client check: it refuses if `process` reports the client running or unknown (2026-09-22 item 1). Then, not in a dry run:

1. **The journal must be readable.** A journal that cannot be read in full (an I/O error, or any record `history()` would refuse as damaged) raises `GuardError` under the locks and before the pre-write snapshot, with nothing written or journaled, since a change `undo()` could not reverse must not be written (2026-09-23).
2. **Record, cleanup and snapshot.** The pre-write snapshot is of the default subtrees (deduplicated, so cheap), and the journal entry is opened under the store. With no leftover temp path to consider, the snapshot is taken and then the record naming it is written. When there are leftover temp paths to consider (below), the new journal record is written first, naming no snapshot yet (on `main`, its `snapshot_id` is the empty string), then the leftovers are cleaned up, then the pre-write snapshot is taken (2026-11-11 (a)). The record comes first because each removal is journaled in it and fsynced before its unlink. If the pre-write snapshot then fails in the same run (for example a full disk or an unreadable file), the gate closes that record itself (2026-11-11 (a2)).

**A flavor path with a control or format character is refused.** *Owner decision, 2026-11-11 ("2 yes"); 2026-11-11 (e).* The forbidden characters are exactly the ones the CLI's output escaping covers:
- C0 controls and DEL;
- C1 controls;
- the pinned table `svmerge._FORMAT_CHARACTERS` (Unicode format, line- and paragraph-separator characters as of Unicode 15.0, U+2065 included);
- lone surrogates.

The path checked is the one that would be journaled: the resolved `flavor_path`, which includes the install root. A clean symlink whose target holds such a character is refused too. `transaction()` (a dry run included) and `undo()` refuse a flavor whose resolved path holds any of them, with `GuardError`, before any snapshot, lock-held write or journal record. `history()` refuses a record whose `flavor_path` holds one, as a damaged record. The gate never writes a record that `history()` would refuse, so a player whose install path holds such a character gets the refusal at the first change, never a lockout after it. Relative paths inside the flavor are unchanged: a real file name may hold a bidi mark, and only the output escapes it (`doctor`, below).

**A flavor that is not a local absolute path is refused** (2026-10-17). A flavor handed to `transaction()` in `\\?\C:\...` form is taken by its plain spelling, so `undo()` and restore work on what it journals. A flavor that resolves to anything but a local absolute path (a network path, `\\?\UNC\...` included, or a volume with no drive letter) is refused on enter with nothing written or journaled (on Windows a network spelling is refused before any lookup; on POSIX, where `//x` is the local `/x`, only the resolved path is held to it): `undo()` and restore accept only a local absolute root, and a change `undo()` could not reverse is never written.

#### One writer at a time

*2026-09-22 item 1, with the 2026-09-23 rewording and addition.*

- **The locks.** `transaction()` (and so `tx.restore`) and `undo()` hold two exclusive, non-blocking OS advisory locks for their whole duration: the store lock on `<store>/lock`, and the install lock on `<user data dir>/locks/<key>.lock`, never inside the install (L1). `<key>` is the SHA-256 hex of `"<st_dev>:<st_ino>"` of the install root as guard validated it: the directory's identity, not its spelling, so a symlinked, case-variant, Unicode-variant or firmlinked spelling of one install maps to one lock. guard takes the user data directory from `wowlab_core.snapshot`; it does not import `platformdirs`. The locks are released on exit, including on an exception, and the OS releases them when the process ends.
- **Mechanism.** `fcntl.flock(fd, LOCK_EX | LOCK_NB)` on POSIX and `msvcrt.locking(fd, LK_NBLCK, 1)` on one byte at offset 2^30 (1 GiB) on Windows, far past the end of the empty lock file, so no ordinary read of the file overlaps the mandatory lock (a lock at offset 0 made reads of the store fail with a permission error; SQLite uses the same technique). The same offset is used to unlock, nothing is ever written through the descriptor (so the file stays empty and is never extended), and the offset is fixed, since guards locking different offsets would not exclude each other. `lockf` and `fcntl(F_SETLK)` are not used.
- **Refusals.** A process also refuses, without asking the OS, a lock it already holds, so a nested transaction raises `GuardBusyError`. `undo()`'s own transaction runs under the locks `undo()` already holds; it does not take them again. A held lock raises `GuardBusyError` (a `GuardError`) and nothing is written or journaled; any other failure to open or lock (unsupported on the volume, permission, I/O) raises `GuardError`, never `GuardBusyError`. guard never proceeds unlocked.
- **Lock files.** Opened with `O_CREAT | O_RDWR | O_NOFOLLOW` (on Windows, refused if a reparse point), never truncated, written or deleted; each must be a regular file by `fstat` with a link count of 1 (a hard link to another file is refused). The lock files and `locks/` are part of the store-overlap check.
- **Nothing of the gate's inside any install.** The store directory, `<store>/lock`, `<user data dir>/locks/` and the install lock are each refused, before anything is created, if they are inside any install, not only the one being written. Each is resolved (following links and junctions), and it and every existing ancestor are examined: a directory holding an entry named `.build.info` or `.flavor.info` (of any kind, by `lstat`) is an install, and an error other than not-found while examining one counts as an install.
- **`store_lock()`** takes the store lock alone: the same mechanism, the same in-process refusal and the same lock-file opening rules (`O_NOFOLLOW`, regular file with one link, never truncated, written or deleted); `GuardBusyError` if held. It has no install of its own to compare with, but a store directory inside any install is refused as above (2026-09-23; the earlier wording exempted it and would have let it create a lock file under `Data/`). With `create=False` (the default), a store directory that does not exist raises `GuardError` and nothing is created. With `create=True`, the inside-any-install check runs first, on the store path and every ancestor, through links and junctions (an ancestor that cannot be examined counts as an install); only then are the store and any missing parents created, and the lock taken as above. Nothing is created anywhere when it refuses (2026-09-28). The CLI's first `snap create` holds the store lock like every later one.
- **Scope.** The exclusion covers processes of one OS user sharing one user data directory on one machine. Other OS users, another `XDG_DATA_HOME`, or another machine on a network install are not excluded. Within that scope, journal sequence numbers are unique per store and `undo()`'s undo target is well defined.

#### Each operation

On each operation, guard resolves the path and refuses:
- anything outside the allowlist (`WTF/`, `Interface/AddOns/`, `Fonts/`, loose `Interface/` overrides);
- symlink escapes and case-collision tricks;
- `Data/`, executables, `.build.info`, `.flavor.info`, `.product.db` and anything at the install root.

Before creating a temp file inside the install, guard records its flavor-relative path in the journal, written and fsynced first, like the before-hash (2026-09-22 item 2). It writes to that temp file in the same directory, fsyncs it, and replaces the target atomically.

**A file changed after the pre-write snapshot is refused** (2026-09-22 item 3, as clarified the same day; not in a dry run, which has no pre-write snapshot).
- At the first touch of a path in a transaction (write, delete or restore), guard compares the disk with the pre-write snapshot's entry for that path (content hash and kind, or absent against present). If they differ, the operation raises `ChangedSinceSnapshotError` naming the path and telling the caller to retry.
- After the temp file is written and fsynced, and before each replace or unlink, guard re-reads the target and requires the hash it last read or wrote there (for a create: that it is still absent), then checks identity, size and mtime by `lstat` as the last step before the call; a mismatch raises the same error. "The hash it last read or wrote there" is guard's own record of the path within this transaction (the hash of its last write there that landed, else the hash read at its first touch), not a fresh read at the start of the operation. So a path this transaction already wrote, then changed by something else, then touched again, raises `ChangedSinceSnapshotError`.
- Where the platform offers a rename that does not replace (`os.rename` on Windows), a create uses it, and a create whose rename finds the target present raises `ChangedSinceSnapshotError`.
- After a `ChangedSinceSnapshotError`, nothing is written for that path, every later operation in the transaction raises `GuardError` without touching the disk, and the transaction rolls back on exit and cannot commit, even if the caller catches the error.
- The window between the last check and the call is not closed and is documented like the module's other residual windows (below). Rollback and undo therefore only ever need bytes the pre-write snapshot holds.

**Long paths** (2026-10-17, M13-15, long paths on Windows). Every lookup, read and write the gate makes in an install (the walk, the temp file beside the target, the replace or rename, an unlink, a folder it creates or removes) passes a path past the plain limit to the system in extended-length form (`wowlab_core.longpath`, as in §6.9), so a file deep in an install is written, restored and undone with `LongPathsEnabled` off. That includes a target whose plain path is at the limit, where only the temp file beside it is past it. The journal, the pre-write manifest and every message name the plain path.

#### On exit, and rollback

On exit, guard closes the journal record with the list of paths touched and their before/after hashes. On an exception, it rolls back from the pre-write snapshot and records that it did, as follows (2026-09-22 item 3, as clarified the same day):
- Each touched path is compared with guard's own record of it. A path whose disk matches it is put back to its pre-transaction content. A path whose disk already holds its pre-transaction content needs nothing and counts as rolled back. Any other path is left as it is, named in the record's note and in the error raised at exit, and the record ends `rollback_incomplete`.
- Rollback replaces or removes only content whose hash is guard's own record for that path; it never overwrites content that no snapshot holds and this transaction did not write.
- A path whose only operation was refused (at first touch or at the re-check) is compared the same way with what guard read there: it keeps whatever is on disk, makes the record `rollback_incomplete` only if the disk no longer matches that read, and is left as it is by an `undo()` of the record.
- **The files a rollback left alone** (2026-11-10, M16-84 (a)). `HistoryRecord.paths_left: tuple[str, ...]` lists the files the rollback of a `rollback_incomplete` record left as they are: a path changed by another program, a path the system refused to put back, and a refused path whose disk moved since guard read it. Each is relative to the flavor folder and spelled as `paths[].path` spells it, once; order is not part of the contract. A directory the rollback could not remove is not listed (it stays in the note). The list is empty for every other state, and for a record written before M16-84: the note is never parsed.

#### The journal

- **Record names** (2026-11-10 (a)). A record is `journal/<8 ASCII digits>-<8 lowercase hex>.json` and nothing else (`\A[0-9]{8}-[0-9a-f]{8}\.json\Z`). The loader ignores any other name in `journal/`, including one spelled with other Unicode digits. `doctor` and `undo` never offer it.
- **Format 2** (2026-09-22 item 4). Records carry the temp paths a transaction created and the cleanup it ran (`temps_removed`, `temps_left`). Format-1 records read as naming no temp paths and as having run no cleanup.
- **`paths_left` and `paths_refused`** (2026-11-10, M16-84 (b), (c)). The record file carries the list of files left alone under `paths_left`, and the paths whose only operation was refused (which `paths` does not name) under `paths_refused`. On read, each entry of either must pass the allowlist's lexical check, appear once, and, for `paths_left`, be one of the record's `paths` or `paths_refused`, on a `rollback_incomplete` record only. Anything else is a damaged record: `history()` raises `GuardError`. The format stays 2. Both keys are written only when they are not empty, so a record with nothing left alone or refused is what the M16-71 gate wrote. A format-1 record carries neither.
- **`undoes`** (2026-11-11 (a1)). Every record `undo()` writes carries the field `undoes`, the id of the record it undoes. `history()` refuses, as a damaged record, an `undoes` that is not the id of an earlier record of the same flavor.
- **`undone_as`** (M16-69, #490). Every undo record journals the place guard resolved, as every other record does. When the undone record's own `[install_root, flavor_path]` spelling differs from that place (an install moved behind a link), the undo record also carries `undone_as`, that spelling, so the same-flavor check on `undoes` can still match it. `undone_as` is written only on an undo record and only when the spellings differ, never as null, and it is read for nothing else: it is never a path to change or display.
- **Additive keys and older gates.** `paths_left`, `paths_refused`, `undoes` and `undone_as` are additive. A gate from before them forbids unknown keys, so it refuses a record that carries one as damaged rather than reading it without it, which is accepted (2026-11-10, M16-84 (c); 2026-11-11 (a1)).
- **Paths read from the journal or a manifest are untrusted** (2026-09-23). A path taken from a journal record or a snapshot manifest is looked up (`stat`, `lstat`, `samefile`, `resolve`) only when it is a local absolute path: absolute, not beginning with `\\` or `//`, and on Windows with a drive letter. Anything else is treated as another install without being looked up, and `undo()` refuses an undo target whose flavor or install path is not such a path.
- **A record that names a temp outside the flavor is damaged.** *Owner decision, 2026-11-11 ("A"), from the M16-90 implementation; 2026-11-11 (e1).* `history()` refuses, as damaged, a record whose `temps` or `temps_left` names a path that is not a plain flavor-relative name (outside the allowlist, at the install root, under `Data/`, in another flavor folder, outside the install, absolute or UNC), like any other field that fails the write rules, and every command that reads the journal stops there. Under ADR-0037, `doctor` gives its generic answer: the snapshots are kept, and you can restore one. Only a hand-edited or corrupted journal can hold such a record, because the gate journals only the temps it creates inside the flavor. *Added 2026-11-12 (from the M16-110 reviews; states what M16-90, #498, does):* the fields `history()` holds to the write rules are `paths`, `created_dirs` (as folders), `temps`, `temps_removed` and `temps_left`, and `flavor_path` is checked for the characters (e) refuses; a record failing any of them is damaged in the same way.
- A record whose `flavor_path` holds a forbidden character is damaged (2026-11-11 (e), above). *Accepted risk (owner, 2026-11-12, "accept the risk"; from the M16-90 code review, #498):* a journal written before M16-90 (v0.1 included) may already hold a record whose `flavor_path` has one of these characters, for an install under such a path. After the upgrade that record reads as damaged, so `history()`, `doctor` and `undo` stop on it, and every `transaction()` on any install sharing the store is refused too, because the leftover-temp scan reads the whole journal. There are no outside users yet; this is reviewed with ADR-0037's frozen cases before any are invited.

#### Leftover temp files

*2026-09-22 item 2, with the order of 2026-11-11 (a) and the ruling of 2026-11-11 (e1).*

On enter, after the new journal record is written and before the pre-write snapshot is taken (not in a dry run), `transaction()` and `undo()` consider each temp path named by an earlier record whose install root and flavor folder are this flavor's (by identity), limited to records of this flavor from the most recent one of this flavor whose cleanup finished, that record included (its own temp paths and its `temps_left` are considered again).
- A temp path is removed only if its last component fullmatches `\.wowlab-[0-9a-f]{32}\.tmp` exactly as the directory lists it, the path passes the write rules (allowlist, the walk that follows no link, junction or reparse point, the case/Unicode-collision and short-name refusals), and the target is a regular file; the directory chain is re-checked before and after the unlink as for any delete. So the cleanup removes only regular temp files that match the pattern, that the gate wrote and that sit inside the allowlist.
- Each removal is recorded in the new record and fsynced before the unlink; a removal whose unlink fails is moved from `temps_removed` to `temps_left` in the same record.
- A path that fails any check, or whose removal fails, is left alone and listed in `temps_left`; it does not stop the transaction. A link, a directory, another name or a case variant inside the flavor is left alone and listed this way, and the change carries on. (A path that is not a plain flavor-relative name never reaches the cleanup: the record naming it is damaged, above.)
- A named temp path is looked up only after it passes the write rules, and only by the walk that follows no link, junction or reparse point; a path that fails a rule is listed in `temps_left` without being looked up. A path that passes them and that the walk finds absent (its last component or a parent directory missing) is listed in neither `temps_removed` nor `temps_left`; a link, junction, reparse point or directory at the name is not absent.
- The cleanup never deletes anything else.
- Snapshots stay lossless: a temp is left out of a snapshot because it was removed before the snapshot was taken, never by a name filter.
- *Amended 2026-11-30 (M16-87):* a whole restore (`restore()` with no `paths`, in a commit or a dry run; a dry run whose journal cannot be read in full, which `doctor` offers when a record is damaged, plans as if no record named a temp, since the commit it plans is refused on enter) leaves out every entry whose flavor-relative path, as mapped into this flavor, an earlier record of this flavor (by identity, any record, not only those the cleanup considers) names in `temps`, `temps_removed` or `temps_left`. It writes nothing at that path: a leftover the cleanup already removed stays removed, and one still on disk is left as it is, neither rewritten nor removed by the restore. It is judged by the journal, never by the name: a `.wowlab-*.tmp`-like file no record names is restored like any other entry. The snapshot keeps the entry, and the restore does not list it among the files it leaves alone (M16-11). A restore that names paths is unchanged. Before this, a leftover held by an earlier snapshot came back on a whole restore of it, and no later cleanup considered it again (the M16-69T security review, #444, LOW 3).
- *Amended 2026-12-01 (M16-87, fix round):* an entry is held back only when its last component is named like a guard temp (the pattern above) *and* its path is journaled as above; a record that names any other path (`WTF/Config.wtf`, say) in `temps` or `temps_left` hides nothing from a whole restore. With `into`, the records of the snapshot's own flavor (its install root and flavor folder, by spelling or by identity) count as well as this flavor's, and an entry is checked at the path the snapshot spells and at the account-mapped one, so a temp the source flavor journaled is never written into the target. The transaction exposes what a whole restore of the last snapshot `restore()` read holds back (`held_back`, set by every call), so `snap restore`, when it restores the rest of a whole snapshot by name (around a skipped file), leaves the same entries out. `snap restore` reports a held-back temp that the disk does not hold as the snapshot does as skipped, by its file-map row (Edit no, "wowlab's leftover temp files"), in the text and `--json`, dry run and commit; it is never listed among the files the restore leaves alone.

A `.wowlab-<32 hex>.tmp` file is explained by its own file-map row (`docs/LAB_FILE_MAP.md`).

#### Undo

`guard.undo()` undoes the undo target (below): from its pre-write snapshot it restores the paths that record journaled.

**Order** (2026-09-22 item 1). `undo()` reads the undo target once without a lock only to find the flavor, validates it and runs the store-overlap check, then takes the store lock (never creating `<store>/`), re-reads the journal and plans only from what it reads under the lock, then takes the install lock for the flavor the re-read record names (a different install by identity raises `GuardError`) and runs the client check. `undo()` on a store directory that does not exist raises `GuardError` without creating it. Leftover temps are cleaned up as for any transaction.

**`expected_id`** (2026-09-28). With `expected_id`, the id is compared under the store lock with the undo target's id, and a mismatch (another transaction committed after the caller read the journal, or an id that names no record) raises `GuardError` naming an id, with nothing in the store or the install changed. `--expect` must name the target's id: any record newer than the target that is not passed over is a mismatch and raises (2026-11-11 (a1)). Without `expected_id`, `undo` acts on the target it reads. The CLI's `undo` passes the id of the record it showed the owner.

**A `rollback_incomplete` record** (2026-09-22 item 3, clarified). `undo()` of it restores its other journaled paths from the pre-write snapshot as for any record, replacing what rollback left; its own pre-write snapshot holds those bytes, so a second `undo()` puts them back. A path whose only operation was refused is left as it is.

**The undo target.** *Owner decisions, 2026-11-11: (a1) "1 yes"; (a2) "Skip it" and "Skip all, show D".* The undo target is the newest record that is not passed over. It replaces "the most recent transaction" and "the most recent record" wherever this section or §16 means what `undo` acts on (§16: "undoes the newest journal record at run time"), and it is the record `doctor` reports (below). A record K is passed over when both of these hold:
- no pre-write snapshot of it was ever taken;
- it has been closed.

"Never took a snapshot" is exact (2026-11-11, from the M16-108T security review):
- It is something the gate writes positively into the record: K's own field says that no pre-write snapshot was taken. A snapshot id that names no manifest in the store does not count. A record whose manifest has gone missing (deleted by hand, a damaged disk, a journal restored without `snapshots/`) is not passed over. `undo` keeps refusing it, as before, because its snapshot cannot be read.
- K's `paths` and `created_dirs` must both be empty. A record that lists a path or a created folder is never passed over, whatever it says about snapshots.
- If closing K appends a record, that record names K in `undoes`, changes no file, and is passed over with K. A record that closes K is passed over only if it too has no `paths`, no `created_dirs` and no snapshot.
- Any number of such records in a row are passed over.

It does not matter how K came to be closed. K may be a `transaction` or an `undo` killed between its cleanup and its snapshot, and later closed by `undo`; or its pre-write snapshot may have failed in the same run, and the gate then closed K itself. Such a record changed no player file: at most it removed leftover temps. So skipping it hides no change, and it never locks `undo` out of the changes before it.

What follows:
- **A record killed between the cleanup and its snapshot changed nothing** (2026-11-11 (a)). If wowlab is killed after that cleanup and before the snapshot exists, the record means that the change touched no player file. `undo` closes the record without restoring anything and never brings a removed temp back. `undo` closes a record without restoring anything only when that record would be passed over once closed: no snapshot, no `paths` and no `created_dirs`. Any other record without a readable snapshot is refused as before, and nothing changes.
- **A killed undo leaves the change it was undoing visible** (2026-11-11 (a1)). If the killed change was itself an `undo` of an earlier record D (D `open` or `rollback_incomplete`), closing it does not settle D. After that close, `doctor` reports D again as it did before the undo started, with D's own `wowlab undo --expect <D id>` line, and exits 1 until D is undone. `wowlab undo` offers D again. Nothing about D is lost or hidden because an undo of it was interrupted.
- **A killed transaction** (2026-11-11 (a2)). After its record K is closed, the target is the newest record before K that is not passed over. If that record D is still `open` or `rollback_incomplete`, `doctor` reports D as for a killed undo: it gives D's own `wowlab undo --expect <D id>` line, names K as stopped before it changed anything, and exits 1 until D is undone. If D is settled, `doctor` has no problem.
- **A failed snapshot.** The change before it stays the target, as when a failed snapshot journaled nothing.
- **What is never passed over:** a K that is still `open` is the target, until `undo` closes it; a record that took a pre-write snapshot is never passed over; an undo that completed normally, with or without changing files, is never passed over, which is what stops `undo` from offering D again after D was really undone.

#### Restore into another target

*2026-10-22 (M16-03T review; text from the outside evaluation, 4(a) item 2, with the conductor's rulings on the review's open questions).*

`tx.restore(snapshot_id, paths=None, *, into=Target)` maps every path the snapshot holds by its path relative to the flavor folder, and does so only when the caller names the target. The plan names both folders. The target gets its own pre-write snapshot, and the allowlist, link and client checks apply to it as to any write. Without `into`, a foreign snapshot is refused, and the refusal names the option (`--into-flavor` or `--into-root`). Folder names come from the manifest and from discovery, never from a constant (L6). The manifest's `flavor_folder` is untrusted input. Before it is used to map paths it must be exactly one path component: not empty, `.` or `..`, with no separator, drive or NUL. Otherwise the restore is refused with nothing written.

The account rules below apply only when the snapshot holds at least one account folder. A snapshot with none, such as a CVar-only profile or a flavor captured before its first login, restores without a mapping and creates no account folder. A mapping given for such a snapshot is refused. Account folders are mapped automatically only when each side has exactly one. Otherwise the player gives the mapping, and these mappings are refused with the accounts named and nothing written:
- no mapping, when either side has more than one account folder;
- no mapping, when the target has no account folder;
- two source folders mapped to one target folder;
- a mapping that leaves out a source account folder the snapshot holds. This applies to a `paths=` restore too: the mapping covers every account folder the snapshot holds, not only those the named paths touch.

A mapping may name a target account folder that does not exist yet; the gate creates it like any allowlisted folder. A mapping value must be one plain folder name. A sole target account folder that is a link is refused.

`paths=` names files in the snapshot's own spelling, the one `snap show` lists. A path in the target-side spelling of a mapped account folder is refused, and is never planned as a delete.

The target root must not overlap the snapshot store in either direction (L1). A client running from the target refuses the write, whatever the source install's state.

#### Private folders

*2026-11-10 (b), extended to every module by 2026-11-11 (b).* Every folder wowlab creates under the user data directory is made 0700 in the `mkdir` itself, whatever the umask, so it is never wider than 0700. That covers the store root and `journal/`, the parents made on the way to a missing store, `locks/`, and each module's folder (`gamedata/`, `looks/`, `pages/`, `db2lake/`). The parents wowlab makes on the way to a store given explicitly outside the user data directory are made 0700 too. A system folder above the user data directory (such as `~/.local/share`) is not wowlab's, and this rule does not set its mode.

#### `doctor` and the journal

- **An interrupted change** (2026-11-10 (c), with the undo target of 2026-11-11 (a1)). When the undo target is still `open`, meaning an interrupted change, `doctor` reports it with exit 1 and the exact `wowlab undo --expect <id>` line. When the undo target is D and records newer than it were passed over, `doctor` reports D as the change to undo, and each such K as interrupted before it changed anything (2026-11-11 (a1), (a2)). A record killed between its cleanup and its snapshot: `doctor` says the change stopped before it touched anything (2026-11-11 (a)).
- **The files a rollback left alone** (2026-11-10, M16-84 (d); the paragraphs below are that amendment's words). The `rollback_incomplete` problem (M16-71) names each file in `paths_left`, sorted and relative to the flavor folder, and names that folder once (the last component of the record's `flavor_path`, never a constant). It groups the files by what doctor reads there now. That read is read-only and is made only when the record's flavor is one of the install's discovered flavors, the way a snapshot reads (no link followed); the journal's own path is never opened.

  A file in `paths` holds the change's `after` ("still holds wowlab's change", or "is still deleted, as wowlab's change left it" when the change deleted it), its `before` ("already holds what was there before the change", or "is gone again, as before the change" when the change created it), something else ("another program, such as the game when it saves your settings or addon data, has changed X since wowlab's change", or "has deleted X since wowlab's change"; the wording holds whether the change wrote or deleted X), or could not be read ("wowlab could not put back X, which holds either wowlab's change or what another program, such as the game when it saves your settings or addon data, has written to it since"). No timing is stated: SavedVariables are written at logout or /reload, `Config.wtf` on exit and on some setting changes. A file in `paths_left` but not in `paths` was never written by the change, because its only operation was refused: "wowlab did not write X, which another program changed while wowlab was working, and undo leaves it as it is". Groups are joined with "; ", and no group holds a semicolon of its own.

  The command's clause says what `undo()` does: it puts back every file in the record's `paths` (every file the change wrote or deleted) whose bytes differ from the pre-change bytes, including what the game has saved to them since the failure. It keeps a copy, so running undo again next, before the player plays, brings them back (the wording M16-92 gives undo's plan). `wowlab undo --expect <id>` stays last, with one exception. A record whose `paths` and `created_dirs` are both empty (its only operations were refused before any folder was made) wrote nothing, and `undo` of it records nothing either (it says the change "changed no files" and returns), so offering the command would not clear the problem. Its problem opens "the last change wowlab made failed before it changed any file" and ends "wowlab changed no file, so there is nothing for undo to put back, and undo leaves this record as it is; wowlab doctor stops reporting it after wowlab's next change.", with no command. A record with no `paths` but with `created_dirs` (a write refused after the gate made its folders, whose removal another program's file then blocks) is not that exception: `undo` removes those folders if they are empty and records itself, as M16-86's plan says. Its problem opens "the last change wowlab made failed after it created folders and before it changed any file", names the files as above, and ends "undo removes the folders it created if they are empty and records the undo, and wowlab doctor stops reporting this change: wowlab undo --expect <id>". `--json` gains `store.last_transaction.created_dirs`, a count. A record that lists no file gets the same clauses without names.

  `--json` gains `store.last_transaction.flavor_folder` and `store.last_transaction.paths_left`, a list of `{path, now, exists}`: `now` is one of `wowlab_change`, `before_change`, `changed_since`, `unknown` or `not_written`, and `exists` is whether the file is there now (null when it was not read). The problem and the list hold names as stored, and only the output escapes them. The text output escapes control, format and separator characters as `\xNN` (a real file name may hold a bidi mark), and `--json` is ASCII. So `--redact` sees each name unescaped and replaces account, realm and character folders in those paths like any other. Those names come from the install, the snapshots and the paths of every journal record, since a folder the transaction created is in no snapshot.

#### What the gate does not close

- **The last-check window** (2026-09-22 item 3). The moment between the last re-check and a replace, rename or unlink is not closed.
- **A same-user process inside the user data directory.** *Out of scope (conductor, 2026-09-28, from the M10-17T security review):* a process running as the owner that swaps a link or plants a marker inside the owner's user data directory between the check and the mkdir. It already has the owner's rights, and some window always remains after the last check. The check-before-create order stops every mistake short of that; an implementation may re-check after creating, or create relative to directory handles, as defence in depth.
- **Other users and machines.** The lock scope above: other OS users, another `XDG_DATA_HOME`, or another machine on a network install are not excluded.

### 6.11 CLI — `wowlab` (M10-14)

```
wowlab doctor                       # install(s), flavors, builds, client running?, store health
wowlab install show [--json]
wowlab tree [PATH] [--explain]      # inventory; --explain adds the file-map entry per path
wowlab explain PATH                 # what is this file, who writes it, is it safe to edit
wowlab tree --install               # §15.6 (M13-22): install root and every flavor
wowlab filemap gaps [--json]        # §15.6 (M13-22): paths with no file-map row
wowlab ui                           # §15.6 (M13-24), ADR-0029: local UI, read-only in v0.1
wowlab sv list [--account A] [--character C]
wowlab sv dump FILE [--json] [--path 'Var.key[3].name']   # path grammar: §13.4, M11-25 note
wowlab cvar list|get NAME [--scope global|account|character]
wowlab binds list / wowlab macros list
wowlab addons list [--json]
wowlab addons check [--json] [--notes]               # §18.1 item 8 (M16-34)
wowlab sv list --orphans [--json] [--notes]          # §18.1 item 8 (M16-34)
wowlab sv list --unreadable [--json] [--notes]       # §19 CW-4 (M16-131)
wowlab db2 builds | wowlab db2 fetch TABLE [--build B] | wowlab db2 head TABLE
wowlab log tail [--follow]
wowlab snap create [-m LABEL] | list | show ID | diff A B | verify | gc
wowlab snap restore ID [--paths …] [--dry-run] [--yes]
wowlab undo
wowlab profile save|apply|list|show|delete …         # §13.3 (M11-08)
wowlab addon install|remove lab [--dry-run] [--yes]  # §13.1 (M11-02)
wowlab looks races|options|save|show|compare|page …  # §13.2 (M11-06, M11-07)
wowlab char show [--character C] [--json]           # §13.1 (M11-04)
wowlab char list [--account A] [--json] [--brief]   # §14.4 (M12-09)
wowlab casc stat --fdid N [--json]                  # §17.1 (M15-06)
wowlab casc cat --fdid N [--out PATH|-] [--json]    # §17.1 (M15-06)
```

*Amended 2026-09-28:* the Wave 2 commands above are listed for
completeness; their behaviour is specified in §13.

*Amended 2026-12-01 (M25-41, the addon fix commands):* three write commands,
each through one `guard` transaction (client closed, snapshot first,
journaled, undoable), each showing its plan and asking first unless `--yes`,
each with `--json` and an `--expect` pin, so `wowlab ui` offers them in its
confirm step with the declined shape (§16.1):

```
wowlab addons disable|enable ADDON --character C [--account A] [--expect TARGET:EDITED] [--yes] [--json]
wowlab cvar set NAME VALUE [--expect TARGET:EDITED] [--yes] [--json]
wowlab sv remove-orphans [--addon NAME] [--account A] [--character C] [--expect PLAN] [--yes] [--json]
```

- `addons disable|enable` rewrite the named character folder's `AddOns.txt`
  (`wtfedit.set_addon_state`, over `wtfconfig.parse_addons`, lossless): every
  line naming the addon (ASCII case folded) gets `disabled` or `enabled`,
  keeping its spelling, place and ending; an addon the file does not list
  gets one line appended, in the folder's spelling, with the file's last
  line break (a last line with none is given one first, `added_break`).
  Every other byte is unchanged, which `wtfedit` checks on the bytes it
  would write. The addon must be listed in the file or installed under
  `Interface/AddOns/` (else exit 2); a character with no `AddOns.txt` is
  refused, not created. The plan also names, as notes: a `Blizzard_` name
  with no folder (the game's own interface, whether it honours the line is
  **[verify]**), the out-of-date switch on `enable`, installed addons that
  require it on `disable`, and any other `AddOns.txt` of a character folder
  of the same first name in the account, left unchanged. Only the folder named is changed: which of a
  character's two copies the client reads, and whether it keeps an offline
  edit, stay **[verify]** (LAB_FILE_MAP). JSON: `AddonsStateReport`; pin
  `target_sha256:edited_sha256`.
- `cvar set` writes `WTF/Config.wtf` only, and only the names and values in
  `wtfedit.SETTABLE_CVARS`: for now `checkAddonVersion`, `0` or `1`, which is
  the retail client's CVar behind the AddOns list's "Load out of date
  AddOns" box (`0` ticked); its name, default and machine-wide scope on the
  Forever client, that it reads it from `Config.wtf`, and that it keeps it
  after a patch are **[verify]** (the only evidence is `SET lastAddonVersion
  "16001"` in `macos-70888/forever/WTF/Config.wtf`, line 125). Every `SET` line of that name gets the value,
  or one `SET` line is appended as above; anything else is exit 2. JSON:
  `CVarSetReport`; pin `target_sha256:edited_sha256`.
- `sv remove-orphans` deletes exactly the files `sv list --orphans` lists
  (narrowed by `--addon`, `--account`, `--character`), `.lua.bak` siblings
  included, in one transaction; the lab-addon's `WowLab.lua` and every file
  `sv list --orphans` leaves unjudged are never touched. It is refused (exit
  3, nothing removed) when `Interface/` or `Interface/AddOns/` is missing, a
  link or reparse point, unreadable, not a folder, or past the walk's bound
  (`layout.AddonsScan.problem`; `sv list --orphans` then lists nothing and
  says why), and the saved data of an entry under `Interface/AddOns/` that is
  a link, a reparse point or unreadable is not judged. Under the gate's
  locks the addons are scanned again, and the removal is rolled back if a
  planned file is no longer an orphan. Its pin
  `orphans_sha256` is the SHA-256 of one `<sha256>  <path>` line per file, in
  path order, as read; the transaction recomputes it from the gate's own
  `before` hashes and rolls back on a difference. JSON:
  `SvRemoveOrphansReport`.

*Amended 2026-12-07 (M25-25, installing an addon from its release archive,
ADR-0043 (5) and (6)):* two write commands, through one `guard` transaction
each, with the declined shape of §16.1, and one command that writes only
wowlab's own data:

```
wowlab addons install [ADDON] [--repo OWNER/REPO] [--tag TAG] [--asset NAME] [--file ZIP] [--expect ARCHIVE:PLAN] [--yes] [--json]
wowlab addons update [FOLDERS…] [--all] [--expect PLAN] [--yes] [--json]
wowlab addons pin [ADDON] [--off] [--json]
```

- The archive (`addonarchive`) is fetched from a `download` host of its
  source in `addon_sources.toml` (a redirect only to another of them, no
  key), at most 200 MiB (ADR-0043 (5) as amended 2026-12-06; a listed size
  over it is refused before asking), checked against the SHA-256 GitHub
  lists, and kept by its SHA-256 as `<user data>/addon-archives/<sha>.zip`,
  never in the install. `--file` (the command line only; `wowlab ui` refuses
  it) installs a zip the player downloaded.
- Unpacking refuses the whole archive for more than 50,000 files or 2 GiB
  unpacked (the owner's limits of 2026-12-07, constants in `addonarchive`),
  an absolute path, `..`, an empty or `.` part, a control character, a link,
  a device, a pipe or socket, two names that differ only in case, a file and
  a folder of one name, a name twice, an encrypted entry, a file that
  inflates past what it declares, and a file `guard` never writes. Only
  top-level folders holding `<Folder>.toc`, `<Folder>_<Suffix>.toc` or
  `<Folder>-<Suffix>.toc` (without case, §3) are installed; the rest is
  listed as not installed.
- The plan (`addonmanager.plan`, a dry run of the gate) names, per folder,
  the version change (the installed TOC's `## Version:` and the archive's),
  the release's TOC files for it, whether it is added, updated, unchanged,
  removed or kept, whether it is pinned, and every file added, replaced or
  deleted with its SHA-256 before and after; a file that already holds the
  archive's bytes is left alone, and the disk's spelling of a name is kept.
  A folder with only suffixed TOC files loads only on the game types those
  suffixes name, which the plan says; nothing is inferred from the flavor's
  name (L6). A file changed since wowlab installed the folder (by the record
  in `<user data>/addons-state.json`, not counting an install that was
  undone) is named before it is replaced. A folder wowlab has no record of
  installing (by hand or another app) is marked as such: wowlab cannot tell
  whether its files were changed, and files not in the release are deleted.
  Records and pins are keyed by the install's folder and the flavor's
  product code (from discovery), with the flavor folder's path as a
  fallback: kept across a folder rename that keeps the product code; a
  beta's launch has changed both (wow_classic_beta to wowf), and then
  records and pins start empty.
- A folder an earlier install from the same repository put in, which the
  release no longer holds, is removed, unless another addon that stays
  (installed, or in the release) requires it: the TOCs are read as text for
  `## Dependencies:`, `## RequiredDeps:` and any `## Dep…:` (required) and
  `## OptionalDeps:` (optional); also the singular `## RequiredDep:` and
  `## OptionalDep:`, which the client is **[verify]** to read. Removing a
  folder deletes its files; the empty folder stays, since the gate deletes
  files, not folders (folder removal through the gate is a follow-up
  ticket), and the game lists no addon from a folder without a TOC. A required folder is kept, naming who
  requires it; one named only as optional is removed, naming who named it.
- Under the gate's locks every folder is listed and every unchanged file
  read again; a difference rolls back. The journal record taken as the
  install's is checked to be it (label, flavor, state and paths); otherwise
  wowlab keeps no install record. Each folder keeps its last 20 records,
  newest first, each tied to its journal record (a removal leaves one
  too); the newest whose change is still in effect is the folder's record,
  so undoing an update or a removal puts the earlier install's record back.
  `undo` restores the old files and deletes
  the added ones; SavedVariables are never touched, and if the player has
  played since, the addon may have rewritten its settings in WTF for the
  new version, which undo does not put back.
- `addons update` asks as `addons updates` does and installs each latest
  release whose version differs (not "newer": versions are not compared),
  in one transaction. A release is left out, with a line in the plan, when
  any folder it would change or remove (not only the ones asked about) is
  pinned with `addons pin`, changed since wowlab installed it (ADR-0044's
  patch ledger joins this test when M25-26 lands), or not installed by
  wowlab and not named by the player, so `--all` updates only what wowlab
  installed; and when it is up to date, has no version to compare, or has
  more than one zip. `addons install` ignores pins, and shows them. Pins
  are kept in the same state file.
- JSON: `AddonsInstallReport` (pin `archive_sha256:plan_sha256` for
  `install`, `plan_sha256` for `update`; a confirmed `install` whose archive
  is kept asks GitHub nothing) and `AddonsPinReport`.

*Amended 2026-12-07 (M25-22, addon health, the first slice of §18.1's
addon-audit):* a read command.

```
wowlab addons scan [FOLDERS…] [--json] [--notes]
```

- It reads every `.lua` file below each addon folder (or the folders named)
  as text, bounded, links never followed, and never runs it (L3: a
  tokenizer, `luatokens`, not an interpreter), and each TOC the client may
  read. It flags, with file and line, never as a verdict: a global
  `loadstring`/`load`/`RunScript`; lines over 2,000
  bytes; strings of escaped printable characters and long `string.char`
  calls; long strings in a packed, base64-like form; addon and chat sends
  inside a function handed to a timer or an `OnUpdate` script; `OnUpdate`
  scripts with a loop or heavy calls that never read the time passed;
  globals set (except declared saved variables, `SLASH_*`, `BINDING_*` and
  names holding the addon's folder name); TOC file lines whose file is
  missing; and calls `Namespace.Function()` whose namespace the client's
  own API documentation lists and whose function it does not.
- The documentation is the client's `Blizzard_APIDocumentationGenerated`
  addon in the archives (ADR-0033), found by the root's name hashes and read
  from tokens (`apidocs`; LAB_FORMATS §10, amendment of 2026-12-07). When
  it cannot be read (no archives, another build's layout), the check is
  left out and the answer says so; no hand-kept list stands in for it (L6).
- `addonhealth` holds the checks; JSON: `AddonsScanReport` (`scan.addons`,
  each with `counts` per kind, at most 50 `flags` per kind, `not_scanned`;
  `scan.api`, whether the documentation was read and why not). The Addons
  page's column is a follow-up ticket (M25-21's `ADDON_EXTRA_CHIPS`, run on
  a click: a whole scan took about 37 s on the owner's install).
  *Amended 2026-12-07 (M25-54, after its domain and code reviews):* built.
  The Addons table's "Scan the addons" button (one per flavor) runs `addons
  scan --json --flavor`, never on page load. Each row gains a chip after
  `addons check`'s, which alone decide OK: `N kinds of flag` (kinds, not
  lines: a database addon holds thousands of long lines; very long lines
  and packed data are marked usual in a data or database addon); `Partly
  read` when nothing was flagged but `walk_incomplete` is true or a file
  was not scanned; else `Lua and TOC: nothing flagged`, with `, calls not
  checked` when `scan.api` was not read. A disclosure in the status cell
  lists the flags with file and line, what was not read, and the
  report's note on what the scan reads. The line under the table says when
  the scan ran (`Scanned at HH:MM`), how long it took (measured by the page
  around the run) and one caveat, picked as the text output picks it: the
  API check left out, with `scan.api.reason` in place of "(--json says
  why)"; else, when a call was flagged, why a flagged call may still work;
  else what a flag is. A confirmed restore (`profile apply`), `addon
  install` or its `undo` drops every scan and clears that line. About 20 s
  on the owner's install after M25-22's review fixes.

`--flavor` selects a flavor when more than one is installed; with exactly one
it is implied. Every command that prints data has `--json`. Exit codes:
0 ok, 1 error, 2 usage, 3 refused by guard.

*Amended 2026-11-11 (owner decision in session, M16-114):* the owner's install has two flavors, `_classic_beta_` and `_forever_`. `wowlab ui`'s Character tab then showed only "choose one with --flavor", with no way to choose, and his characters could not be reached. "The app should find my characters if it knows where my wow install is."
- **`WOWLAB_FLAVOR`.** It names the flavor folder when `--flavor` is not given, as `WOWLAB_WOW_ROOT` names the root. `--flavor` wins over it. A value that names no flavor of the install is an error that lists the flavors.
- **`char list` without `--flavor`** on an install with several flavors lists the characters of every flavor, each row labelled with its flavor folder. `--json` gains a `flavor` field per character. The other `char` commands still need one flavor. When only one flavor has any character folder (in `--account`'s account, when it is given), and every other flavor could be read and has none, they use that flavor and print one line saying so: `wowlab: using <folder> (<version>), the only flavor with character folders (--flavor picks another)`. A flavor wowlab could not look inside counts as unknown, and the several-flavors error stands. `CharGearReport` gains `flavor_folder`, just before `dressing` (which stays last), as the other `char` reports carry it (review of 2026-11-11).
- **Write commands.** A command that writes (through `guard`) never picks a flavor by itself. With several flavors and no `--flavor` or `WOWLAB_FLAVOR`, it fails as today. The error now lists each flavor with the exact command line to copy.
- **`wowlab ui`** shows a flavor picker in its header when the install has more than one flavor. Every run from every tab passes the picked flavor as `--flavor`. The picker starts on the only flavor that has characters, else on the first flavor whose `.build.info` row has a version, else on the first flavor. It keeps the choice while the page is open. With one flavor, the picker is not shown.

*Amended 2026-11-12 (owner decision, option (a) of M16-124):* `snap create` with several flavors and no `--flavor` or `WOWLAB_FLAVOR` used to fail with the several-flavors error. A snapshot only reads the install and writes into wowlab's own store, so it now takes one snapshot of each flavor, in the order discovery lists them, and says which flavor each one is.
- **Text.** One line, `<n> flavors in <root>: one snapshot of each.`, then each snapshot's usual block, whose second line names its flavor folder and version. `-m` and `--screenshots` apply to every snapshot. When wowlab cannot confirm a flavor's client was closed, that note starts with the flavor folder.
- **`--json`.** `SnapCreateReport`: `{"snapshots": [<manifest>, ...]}`, one manifest per flavor in the same order, each with its `flavor_folder`. With one flavor, or with one named by `--flavor` or `WOWLAB_FLAVOR`, the command prints the bare manifest, as before.
- **An error** stops the run. Snapshots already taken stay in the store, and the error's note names the flavor that was not snapshotted and each snapshot already taken, or says that none was (`ErrorReport.notes` under `--json`).
- **Everything else is unchanged.** Read commands such as `cvar list` keep the one-flavor rule, the character reads keep their own pick above, and a command that writes into an install still never picks a flavor by itself.


*Amended 2026-09-27 (owner decision after the PR #68 reviews):* a
whole-snapshot `wowlab snap restore` (no `--paths`) skips every file whose
file-map row has Edit `no`: files the client writes (`*.bak`, `.old`),
`Blizzard_*` folders (most likely copied in by the owner **[verify]**) and
file-browser metadata. That covers `*.lua.bak`, `SavedVariables.lua.bak`,
`edit-mode-cache-account.old`, `Interface/AddOns/Blizzard_*`, `.DS_Store`,
`._*`, … and any other `no` row. The plan says how many were skipped and
why. Such a file is restored only when it is named with `--paths`.
`wowlab explain` words that Edit cell, for a path inside the gate's
subtrees, as "no; wowlab leaves it alone (a restore writes it only if you
name it with --paths)". `snap restore` and `undo` also take `--json` (the
plan, and with `--yes` the result).

*Amended 2026-10-17 (M13-30, from the #195 domain review):* a snapshot
taken with `snap create --screenshots` holds `Screenshots/`, whose file-map
row (`screenshots`) has Edit `n/a`; the write gate refuses it. A
whole-snapshot restore of such a snapshot sets aside every entry under a
top-level folder whose row is `screenshots` (only that row; no other row
with Edit `n/a` is a snapshot subtree), and restores the rest. Each
screenshot is listed in `RestoreReport.not_restored` (apart from the Edit
`no` list in `skipped`) with what the disk holds now (`same`, `differs`,
`missing`, or `behind_link` when a folder on its way, `Screenshots/`
itself, is now a link: then nothing behind it is read; read-only, size
first, then content); it stays in the snapshot. The text plan counts them,
counts those that differ or are missing apart from those not read, names
the first ten of either kind with its state, and never offers `--paths`
for them; when every one matches it says the snapshot also holds them and
all still match. Naming one with `--paths` is refused
with the gate's reason (exit 3), followed by one line saying wowlab never
writes `Screenshots/`. Because the gate's whole restore cannot leave
entries out, the rest is restored by name, and every entry a whole restore
would check is named, so the gate refuses what it would refuse there (a
reserved name, a case collision, a changed link or executable) and a file
that changes between the plan and the confirm shows in its plan and rolls
the restore back. The only entries left unnamed are unchanged links and
unchanged executables, which a whole restore leaves alone and a named one
refuses; the CLI finds them by reading the disk (`profiles.disk_state`,
following no link; a Windows junction counts as a link, as it does for the
gate; an executable is unchanged only with the entry's bytes and permission
bits, as `guard` judges it) and reads them again before the commit. A whole restore that skips
an Edit `no` file is restored by name the same way. `guard` is unchanged.

*Amended 2026-10-17 (M13-38, from the #231 reviews):* an executable under
`Interface/AddOns/` has its own file-map row (`addon-executable`, Edit
`no`, M13-28). A whole restore skips a file named like an executable whose
row has Edit `no` (that row, or `os-metadata` for the `._helper.sh` macOS
writes beside `helper.sh`) when the disk holds a plain change of it: a
regular file with other content, every part spelled exactly as in the
snapshot and no link, junction or other reparse point on the way, or
nothing there: the file, or a folder on its way (a deleted addon,
sub-folder or `.app` bundle), absent in every letter case from a real
parent folder's listing. It is listed in `skipped` with its row, and the rest is
restored by name as above; the text plan lists these under their own
"Skipped … executable(s)" header, which does not offer `--paths` but says
to reinstall the addon. Only a regular-file entry the gate would refuse for
being an executable and nothing else is skipped: a reserved name, a link or
a folder where the file was, a name spelled otherwise on disk, one
behind a linked folder, one whose content
matches but whose permission bits do not, and an executable whose row is
not Edit `no` (outside `AddOns/`) still refuse the whole restore as the
gate does. Naming one with `--paths` is refused with the gate's reason,
followed by one line: name the other files with `--paths`, or (for the
`addon-executable` row) reinstall the addon to get its executable back.
`guard` is unchanged.
*Amended 2026-10-18 (M13-48, the owner's option (b)):* the behaviour above
stays, and a whole restore that the gate refuses because its reason names
an executable in this flavor now prints the same advice line after the
gate's line, exit 3, nothing written. That covers an executable whose
content matches but whose permission bits do not, a link or a folder where
the file was, a name spelled otherwise (a case variant), and an executable
outside `AddOns/`, which gets the shorter line without the reinstall advice.
A reserved name is refused for its name, so it gets the gate's line alone.

*Amended 2026-09-29 (M11-30):* text output is terminal-safe. No C0
control (tab and line feed included), no DEL, no C1 control and no Unicode
format or separator character (Cf, Zl, Zp) reaches stdout or stderr raw.
Each is shown as `\xNN` escapes, one per byte of the text as stored: C0 and
DEL as their one byte (`\x09`, `\x0a`, `\x1b`), C1, format and separator
characters as their UTF-8 bytes (U+0085 is `\xc2\x85`, U+202E is
`\xe2\x80\xae`), and a byte that is not UTF-8 as itself (`\x85`), so a C1
character and an invalid byte never print alike. The Cf, Zl and Zp set is
the one table §13.4's printed paths use, pinned to Unicode 15.0 (Python
3.12's database); a test over every code point of the running Python's
database is what catches a newer Unicode version that adds one. Letters,
accented or not, print as they are. A backslash is not escaped (every
Windows path has one), so a name holding the literal text `\x85` prints
like an invalid byte 0x85; that ambiguity is accepted.
This covers every text line: `_say` on stdout; messages on stderr, which
keep only their own line breaks (a value inserted into one, such as a path
or a folder name, fills a `{}` of the message with its line breaks escaped;
there is no other field syntax, so a value holding `{}` or `{:>9}` prints as
it is); errors, always one line, followed by any notes the exception
carries (such as the write gate's "the rollback did not finish"), one line
each; the library's log records (the write gate's warnings), which go to
stderr through the CLI's own handler, escaped and one line each, while a
command runs, instead of Python's fallback handler; and `db2 head`, whose
column names and cells are escaped before the CSV is written. `--json`
output is unaffected (JSON's own escapes, ASCII only). An uncaught
exception's traceback is not covered yet (a follow-up).

*Amended 2026-09-30 (M11-33):* that follow-up is done. Typer's pretty
(Rich) exceptions are off, and an exception nothing caught prints through
`_say_err` like every other line. That covers an exception `_handled` does
not catch in any command body, the `main()` callback and its
`ctx.with_resource`, and the eager `--version` callback. The `wowlab`
console script (`wowlab_core.cli:app`) sets `sys.excepthook` as an
exception leaves the app, because Typer's own `__call__` replaces the hook
on every call. A normal exit puts the hook back as it was. The hook prints
the traceback line by line in Python's layout, with these differences:
- the exception's message and each of its notes are one line each,
  whatever they hold, so text from the install never starts a line;
- a SyntaxError shows its `str()` (message, file, line) instead of the file,
  source and caret lines;
- there is no "Did you mean" for a NameError, AttributeError or ImportError;
- an exception group's sub-exceptions are listed as "sub-exception n of m:"
  with their lines indented instead of in Python's boxes. Python's limits
  still apply: 15 per group, then "and N more exceptions", and a group 10
  deep is one line;
- an exception is printed once. A cycle through `__cause__` or `__context__`
  stops where it meets one already printed, as Python's does. A group
  member already printed elsewhere in the traceback is the one line
  "[printed elsewhere in this traceback]", where Python prints it again.

Python then exits non-zero as usual (1, or by the signal for
KeyboardInterrupt). The hook never raises, not even on Ctrl-C while it
escapes a long message: a hook that raised would make Python print the
original exception itself, raw. Whatever stops it prints one line naming the
exception's type instead. Its last guard makes no call, because Python checks
for a pending signal at a call and a second Ctrl-C could escape it. A
`SystemExit` whose code is text, which Python prints raw without calling a
hook, prints as one escaped line and exits 1. Ctrl-C while that line is
escaped prints nothing more.

A click error (an unknown option, an extra argument, a bad value) prints its
usage and help hint as click does. Its `Error:` line, which can hold the
user's own arguments, prints as one escaped line. That holds also for one
raised as the root context closes. The help that `no_args_is_help` prints is
unchanged.

A library log record that carries a traceback (`_log.exception`, such as the
write gate's "could not record the rollback") or a stack prints its message
as one line and then the traceback line by line, rendered as the hook
renders it. Before this, the whole record printed on one line with `\x0a`
escapes. A record that cannot be formatted prints one escaped line naming it
instead of logging's own error report, which prints the record raw.

### 6.12 Command-level performance budget (M16-27)

*Added 2026-11-10 (M16-27, §18.1 item 6).* Five commands have a cost
target, checked every night by `.github/workflows/perf-nightly.yml` on
GitHub's `ubuntu-latest` (the reference runner) and never on the PR path.
The job runs `scripts/perf_budget.py`; it makes no live call (ADR-0012) and
touches no real install or snapshot store.

- **The sandbox.** The captured `macos/` fixture tree, copied into a
  temporary folder under a flavor folder whose name means nothing
  (discovery reads `.flavor.info`, L6), grown with 20,000 constructed files
  shaped like the M16-23T grader's tree: one in eight a SavedVariables file
  in the account folder, the rest addon files in folders of 40. The home and
  user data directories point into the sandbox, and each command gets
  `--root`.
- **The measure.** Each command runs as its own `python -m wowlab_core`
  process, five times (the whole restore three), and the least child CPU
  time (user plus system) is kept: load only adds time. It is divided by
  the least CPU time of a fixed pure-Python calibration loop measured in
  the same job (dict, string and integer work), so a faster or slower
  runner moves both sides together.
- **The verdict.** A command fails when its ratio is over 1.5 times its
  baseline below.
- **The absolute check (§18.1 item 6).** The gate's whole-restore check of
  the 20,000-file tree with nothing to change takes at most 5 s of
  wall-clock time, best of three runs: `tx.restore(ID)` in a dry-run
  transaction, the snapshot taken of the same tree, timed with
  `perf_counter` in a child process around that call alone, as the
  M16-23T scaling grader times it. The interpreter start, discovery and
  opening the transaction are outside the timer; the manifest is read
  inside `tx.restore`, so it is inside. The `snap restore ID --dry-run`
  command around it (discovery, the check and the printed plan) is timed
  too, and its wall-clock time is printed for information only; its CPU
  time is the `whole-restore` row below.

| Command | What is run | Baseline ratio |
|---|---|---|
| `whole-restore` | `snap restore ID --dry-run --json`, the 20,000-file tree, nothing to change | 13.0 |
| `sv-dump-json` | `sv dump --json` of a captured character `WowLab.lua` (23 KB) | 1.9 |
| `sv-merge` | `sv merge WowLab.lua --into` one captured character `--from` the other `--json` (conflicts listed, nothing written, exit 1) | 6.2 |
| `addons-list` | `addons list --json` | 2.0 |
| `version` | `wowlab --version` | 1.8 |

*Re-recorded 2026-11-13 (M16-88).* The baselines above come from four runs
of the nightly job on `main`, on `ubuntu-latest`: the first, by hand
(run 42904800039, 2026-11-10), and three scheduled ones (42958822653,
2026-11-11; 43154402606, 2026-11-12; 43365102720, 2026-11-13). All four
passed. Each baseline is the highest ratio of the four, rounded up to one
decimal:

| Command | 42904800039 | 42958822653 | 43154402606 | 43365102720 | Baseline |
|---|---|---|---|---|---|
| `whole-restore` | 12.55 | 11.88 | 11.22 | 13.00 | 13.0 |
| `sv-dump-json` | 1.85 | 1.39 | 1.40 | 1.84 | 1.9 |
| `sv-merge` | 6.16 | 5.32 | 5.20 | 6.03 | 6.2 |
| `addons-list` | 1.87 | 1.42 | 1.45 | 1.93 | 2.0 |
| `version` | 1.77 | 1.32 | 1.33 | 1.77 | 1.8 |

The calibration loop took 0.216 to 0.375 s CPU on those runners, and the
gate's check took 2.764, 3.467, 2.438 and 1.993 s of wall-clock time, under
the 5 s limit each time. From one run to the next a ratio moved by up to
about a third (`sv dump --json`: 1.39 to 1.85; `addons list`: 1.42 to 1.93;
`--version`: 1.32 to 1.77). Every table in this section that lists the
commands is checked against `BASELINE` by `tests/scripts/test_perf_budget.py`,
on its last column.

The first baselines, replaced by the ones above, were provisional. They were set
on the development container on 2026-11-10 from five runs of the
20,000-file tree: four at load averages of 10 to 19 from other sessions,
and one on the quiet machine (load average about 1). The calibration loop
took 0.24 to 0.27 s CPU. The ratios measured were 12.9 to 15.6 (whole
restore; 3.2 to 4.0 s CPU), 2.0 to 2.4 (`sv dump --json`), 6.9 to 7.7 (`sv
merge`), 2.0 to 2.4 (`addons list`) and 2.1 to 2.4 (`--version`). Most of
each short command is the interpreter start and the imports, about 0.5 s
CPU. Each baseline is the highest ratio recorded, rounded up to one
decimal, with no padding: the 1.5 times of the verdict is the whole
tolerance. From one run to the next the ratios moved by up to about 20 %,
loaded or quiet (a sixth, checking run on the quiet machine gave 15.5 for
the whole restore and passed every row). Using CPU time rather than
wall-clock time, and the least of several runs, keeps load from moving
them more than that.

The gate's check took 2.48 and 2.64 s of wall-clock time in the two quiet
runs (the `snap restore --dry-run` command around it took 3.22 and
3.71 s). The four loaded runs timed the whole command only, at 4.9 to
8.6 s of wall-clock time.

To re-set a baseline after an intended change, run the workflow by hand,
read the ratios its log prints (`python scripts/perf_budget.py --record`
prints them and checks nothing), and change this table and
`BASELINE` in the script together; `tests/scripts/test_perf_budget.py`
keeps them equal.

## 7. Repository layout

```
lab/
├── README.md
└── core/                         # uv workspace member "wowlab"
    ├── pyproject.toml
    ├── src/wowlab_core/
    │   ├── __init__.py
    │   ├── install.py  layout.py  toc.py
    │   ├── luadata.py            # load-bearing
    │   ├── wtfconfig.py  combatlog.py
    │   ├── gamedata.py  process.py
    │   ├── snapshot.py
    │   ├── guard.py              # load-bearing
    │   ├── filemap.py  filemap.toml
    │   └── cli/                  # one module per command group (M16-111, 2026-11-12)
    └── tests/
        ├── fixtures/             # real captures + README.md index (provenance)
        ├── parser/               # @pytest.mark.parser — runs under make test-parser
        ├── review/               # probes committed by code-reviewer, new files only
        └── …
scripts/lab_capture.py            # M10-02: capture + scrub tool
```

Later waves add siblings of `core/` under `lab/`. Apps depend on
`wowlab`; `wowlab` depends on none of them.

*Amended 2026-11-13 (owner decision, M16-32):* the distribution is `wowlab`, renamed from `wowlab-core` so that `uvx wowlab doctor` works as typed; the import package stays `wowlab_core` and the command `wowlab`.

## 8. Fixtures and scrubbing

*Amended 2026-10-17 (owner decision; ADR-0019 amendment of the same date, accepted):* character names and realm names are not identifiers for this repository and may appear as they are; the scrub keeps rewriting and refusing only the account folder, email addresses and BattleTags, the owner's real name, a home path carrying the owner's login, the owner's own GUIDs, other players' GUIDs in combat logs with the unit name beside each, and the identity CVars on the deny-list. `wowlab doctor --redact` is unchanged. Existing fixtures keep their pseudonyms. M13-49 narrows the tools; the bullet list below carries its dated amendments.

*Amended 2026-09-29 (Wave 3 plan, proposed):* a wago.tools recording of a
large table may be an ID-filtered subset of whole verbatim lines, produced
byte for byte and recorded as such (§14.6).

`lab/core/tests/fixtures/README.md` is the index and states the rules:
every file has a provenance row, consent is recorded, a committed fixture is
never edited. Every capture passes through `scripts/lab_capture.py`, which

- replaces account folder names with stable pseudonyms (same input → same
  pseudonym within a capture set, so cross-file references still line up),
  and each `--extra-name` the owner gives (a real name, a guild name) the
  same way. *Amended 2026-10-17 (M13-49, ADR-0019 amendment):* character
  names, realm names and the second name of a Forever `<First>-<Second>`
  folder are no longer rewritten; they pass through as they are, in paths
  and in contents. The digits-only Forever group folder keeps its path-only
  numeric pseudonym. *Amended 2026-10-18 (M13-55):* the value of every
  `accountName` CVar in a `Config.wtf` or `config-cache.wtf` is rewritten
  the same way, as an account, wherever else it appears (one account per
  casing-folded value; an email address in it is left to the email
  refusal; a value under five letters that has a separator in it stops the
  capture). `accountList` is blanked but its entries are not yet hunted:
  its separator is unconfirmed **[verify]**,
- drops or blanks CVars known to carry identity (`accountName`,
  `accountList`, `lastCharacterGuid`, `portal` stays) per a deny-list kept in
  the tool and extended as found (`realmName` stays on it and is blanked),
- refuses to emit anything matching an email address, a BattleTag, or a
  `Player-<realm>-<hex>` GUID outside the pseudonym map. *Amended
  2026-10-17 (M13-49):* a character or realm name inside a longer word, in
  a SavedVariables file's own name, in an addon file, joined to an own
  realm, or in an account's character list no longer refuses anything; the
  same rules still refuse for the account folder and `--extra-name` strings.
  A home path that carries a login (the shape `wowlab doctor --redact`
  replaces, `/Users/<name>`, `C:\Users\<name>` and the like, and the
  capturing machine's own home) now refuses the file too. The own-realm
  partner checks and their notes, and the `Name-Realm-shaped string` note,
  are retired,
- with `--pseudonymise-other-players`, rewrites another player's GUID in a
  combat log, and the character name of the unit name beside it. *Amended
  2026-10-17 (M13-49):* the realm part of that unit name is left as written
  and is no longer hunted elsewhere in the log; the owner's own unit names
  keep their names, beside a rewritten own GUID,
- records what it rewrote in the provenance row (`identity-rewritten`,
  `cvars-dropped: n`). *Amended 2026-10-17 (M13-49):* `identity-rewritten`
  counts only rewrites of the kept set (account folders, `--extra-name`
  strings, and since 2026-10-18 (M13-55) `accountName` values); a
  path whose only rewrite is the account or group folder still
  reads `identity-rewritten: path only`. Committed fixtures and their rows
  keep their pseudonyms (ADR-0012).

> **Amendment 2026-11-24 (M22-25).** A file from outside an install, such
> as an addon manager's records, is captured by the tool's single-file
> mode: `--file <path> --source <folder>`, written to
> `<out>/<source>/<platform>/<file name>`. The same detectors run, with the
> same refusal on a leftover, and the identity map is the install's when
> `--root` is given (nothing else is read from it). The mode also owns what
> only such a file holds, byte for byte and never parsing it: a per-user
> link token in a URL query (WowUp's `?link=`) is blanked to `REDACTED`, an
> app-install, game-instance or account id under a known JSON key (WowUp's
> `install_id`, CurseForge's `guid`, `gameInstanceID` and `SyncProfileID`)
> gets a stand-in, and the capturing machine's home folder becomes
> `/Volumes/Labdisk`. It refuses a link, a file that is not regular (a FIFO
> before any open), one past `--max-bytes`, a file inside an install and an
> `--out` inside one (links resolved, every folder above checked), one
> whose name or any folder name below the home folder suggests a token,
> cookie, login, credentials, session or browser-storage file (never
> opened), a compressed, NUL-holding or non-UTF-8 file, a JSON `\u` escape
> of a printable character (the detectors read raw bytes), a JSON key that
> names a secret, a JWT, a percent-encoded home path, an id of a shape it
> does not replace, more than 64 distinct text ids (a manager's file holds
> one or two), and two replacements that overlap. The provenance
> row's flavor cell says `n/a (outside an install)` and its notes give the
> source path under `~`, the file time, and the size and SHA-256 before
> the scrub.

> **Amendment 2026-09-21 (M10-02 reviews).** The tool blanks rather than
> drops: the line is kept as `SET name ""`, so the row says
> `cvars-blanked: n`, alongside `guids-rewritten: n` and `embedded: n` (the
> number of replacements that had a word character next to them, for the
> owner to read). A blanked line is a scrub artefact, not evidence that the
> client writes empty values. The deny-list grew to eight names
> (`docs/LAB_FORMATS.md` §5) and stays provisional until the M10-03 capture.
> Pseudonyms are ASCII and keep the real name's separators (space, hyphen,
> apostrophe), so the corpus still shows how a realm's folder spelling
> relates to its spelling inside SavedVariables keys; nothing else about the
> name survives, and a uniquely shaped realm name is, to that extent,
> guessable. The corpus therefore holds no non-ASCII folder or character
> name; M10-06 covers those with a constructed test. CVar names on `SET`
> lines, and TOC keys on the client's closed directive list
> (`docs/LAB_FORMATS.md` §3), are never rewritten, because they are the
> client's vocabulary and M10-03 reads **[verify]** answers from them; a
> CVar name that contains one of the owner's names refuses the file instead,
> and any other TOC key is ordinary text. The refusal list is wider than the
> three cases above: also a `BNetAccount-`, `Guild-` or `ClubFinder-` GUID,
> another player's name joined to one of the owner's realms, an identity
> CVar the blanker could not match, any surviving case variant of an
> identity string, and an install whose identity folders or config files
> cannot all be read (nothing is captured then). What the tool cannot know
> (guild names, friends on other realms, real names in free text) it counts
> and points at; the owner's eye and `--extra-name` are the control
> (`docs/handoffs/M10-03.md`).

> **Amendment 2026-09-23 (M10-02 follow-up 4).** A combat log that names
> other players is refused by default, as above. With the opt-in flag
> `--pseudonymise-other-players` (combat logs only; the owner chose it for a
> log that cannot be recorded again), each other player's GUID becomes an
> invented one (`Player-9998-<n>`, numbered by first appearance, never
> derived from the real value) and the character-name part of their quoted
> unit name an invented pseudonym (`Labother…`), the same for the whole run.
> A later part of that unit name that is one of the owner's realms is
> scrubbed by the owner's rules; an unknown realm gets a realm-style
> pseudonym; a region word stays. The log is still refused, with a count
> only, if one of those real name parts appears anywhere else in the kept
> lines (in any normal form or casing, and an unknown realm also in spaced or
> split spellings), if a part cannot be searched for safely (a format or
> vocabulary word such as `nil`, `True`, `Default`), or if a GUID of theirs
> never stands next to its unit name. The provenance row records the number
> of other players rewritten as `other-players-pseudonymised: N`.

> **Amendment 2026-09-24 (M10-02 follow-up 5, with its review rounds 1 and 2 and
> the owner's decision of the same day).** Four changes to combat logs,
> applied with or without `--pseudonymise-other-players`.
>
> *Unit GUIDs.* Each non-player unit GUID
> `<Type>-0-<serverID>-<instanceID>-<zoneUID>-<ID>-<spawnUID>` (Creature,
> Pet, Vehicle, GameObject and any other type of that shape) keeps its type,
> the leading `0` and the NPC or object `<ID>`, which are game data. The
> server id, instance id and zone UID share one decimal sequence (1, 2, 3, …,
> in order of first appearance, keyed by field and value); of these three, a
> field that is all zeros stays as written. The spawn UID always becomes
> invented upper-case hex of the same width, numbered from 0 in order of
> first appearance (a real zero spawn UID is renumbered too). The mapping is
> one registry per run, so a real value maps to the same invented one in
> every log of the run, and two different real GUIDs never become the same
> one. `0000000000000000` and `nil` stay. The log is refused, with a count
> only, for any other token shaped like a GUID (letters, `-`, digits, `-`, …)
> that is not a Player, BNetAccount, Guild or ClubFinder GUID: a `Cast-`
> GUID, a field short or long, a lower-case spawn UID, a type glued to the
> byte before it. It is also refused for a GUID body with no type or with
> lookalike dashes (five or more dash-separated digit groups ending in six or
> more hex digits, dashes including U+2010 to U+2015, U+2212, U+FE63 and
> U+FF0D). The row records `unit-guids-rewritten: N`, and the per-file
> summary line gives the same count.
>
> *Timestamps.* Every record's timestamp, and the `MMDDYY_HHMMSS` stamp in a
> `WoWCombatLog-MMDDYY_HHMMSS.txt` file name, moves by an offset drawn for
> that log alone: a whole number of seconds from `secrets`, between 60 and
> 400 days either way, never printed, logged or recorded. No two logs share
> an offset by design. So if a log's unshifted original was ever published,
> comparing it with the shifted copy reveals that one log's offset and no
> other's. The shifted timestamp has one fixed shape,
> `M/D/YYYY HH:MM:SS<fraction><suffix>`: the month and day are unpadded, the
> year has four digits, the hour always has two, and the fraction and the
> `-4`-style UTC-offset suffix are copied as written. Verified on 2026-09-24
> against the owner's real logs (count-only check): the hour is always two
> digits, the month is unpadded, the year has four digits; day padding is
> unverified (no real log had a day below 10). The log is refused, with a
> count only, for:
>
> - a source line in any other shape (a zero-padded day, which the owner
>   reports; a padded month; a one-digit hour; a missing or two-digit year);
> - a UTC-offset suffix that changes partway through the log (a
>   daylight-saving change would give the offset away);
> - a line that does not start with a recognised timestamp;
> - a timestamp that is no valid date;
> - a date or time inside a record (`9/21`, `21:15`, `2026-09-21`; no record
>   type is known to carry one).
>
> The output path and the provenance row carry the shifted name, and the row
> records `timestamps-shifted`. `--combat-log` still takes the real name, and
> its messages name the option by position only ("the 2nd --combat-log"),
> never by the name, which encodes the real date.
>
> *What the shift hides, and what it does not.* It hides the time of day and
> the exact date of the session. The date stays bounded. It falls inside the
> live window of the build, which is in the row, in the log's header and in
> the committed wago.tools listing, and it falls before the date of the
> commit. The kept suffix shows whether the session was in daylight-saving
> time. Health, position, damage, healing and gear values stay real, and they
> are the same in any other group member's log of the same fight. Someone who
> already holds such a log can still match it to ours by those values, so a
> group fight stays linkable to that extent. A solo log has nothing to match
> against.
>
> *What is captured.* Only `WoWCombatLog.txt` and
> `WoWCombatLog-MMDDYY_HHMMSS.txt` (exact case) are picked, by default the
> newest non-empty one. `--combat-log NAME` (repeatable) captures only the
> named files, each directly under a flavor's `Logs/`. The newest is then
> not captured unless it is named too. A name of any other shape, or one that
> is not the combat-log kind, stops the run before anything is written, and
> the message names it by position, not by name. A
> log that starts with a gzip, zip, bzip2, xz or zstd signature, holds a NUL
> byte or is not valid UTF-8 is refused unscrubbed. Each captured log gets
> its own row and its own checks.
>
> *Folded spellings.* The owner's own identity strings, other players' names
> (`--pseudonymise-other-players`) and loose second names are also hunted in
> a folded copy of the text. The fold is NFKD, then format characters (Cf)
> and non-spacing marks (Mn) are dropped, then the text is casefolded. So
> full-width letters, added or dropped accents, zero-width spaces and soft
> hyphens are all caught. Between letters, the hunt reads past any run of
> blanks (`\s`: tab, NBSP, doubled spaces), apostrophes and U+2018, U+2019,
> U+02BC, hyphens and U+2010 to U+2015, underscores and `\'`. For the
> owner's names, a hit refuses the file with
> `surviving identity string (folded or separated spelling) xN`. This check
> only detects and refuses. The rewrite itself is unchanged: byte-exact, on
> the spellings listed above.
>
> Why: the unit GUID's location fields were the last real server numbers in
> a captured log. A spawn UID or a real timestamp can tie the log to another
> player's published log of the same fight, and that log names the owner.

> **Amendment 2026-10-16 (M13-34).** In `.build.info`, each row (one per
> installed product) has its own `Tags` cell, and each holds two country
> tokens: `geoip-<CC>?`, the country the client was in when it last updated,
> and `acct-<CCC>?`, the account's country. In every row, the tool replaces
> the geoip letters with `ZZ` and the account letters with `ZZZ` (ISO 3166
> user-assigned codes, so each token keeps its shape). It leaves the region
> token and the `Branch` column as they are. A token is placed by the
> header's `Tags` column, in rows with as many cells as the header, as a
> whole token bounded by the cell's edges, a space or a `:`. Any other
> `geoip` or `acct`, in any casing or shape and in any row, refuses the whole
> file with a count only. The provenance row records
> `geoip-country-replaced: N` and `acct-country-replaced: N`. The two
> `.build.info` fixtures committed before this rule keep their real tokens
> (owner decision, 2026-10-16).

Structure, key order, number text, escapes, line endings and everything else
stay byte-for-byte. The scrubber works at the byte level with targeted
replacements; it does not parse and re-serialize (the parser does not exist
yet, and a fixture produced by the thing under test proves nothing).

## 9. Testing

- `make test-parser` is the parser suite: `pytest -m parser
  lab/core/tests/parser`. It is its own required CI check ("Parser fixtures
  and round-trip") and the gate for any change to `luadata.py` or another
  format parser. Its day-one test holds the fixture index to the files on
  disk, so the check is never an empty job.
- `luadata.py` and `guard.py` follow the `[TEST]` / `[IMPL]` separation: the
  graders land first as `xfail(strict=True)`.
- Asset formats (ADR-0033, L8's exception): `scripts/casc_facts.py`,
  read-only, writes a *derived* fixture per real file as JSON (file data
  id, size, chunk table, counts, section hashes, the decoded values a test
  asserts) with a provenance row in `lab/core/tests/fixtures/README.md`;
  the parsers are graded on those, on labelled constructed files, and on
  `@live` tests against the owner's install that CI never runs.
- `guard` is tested against a synthetic install tree built in `tmp_path`
  (our own format, so constructed input is legitimate) with a fake process
  probe injected. No test writes to a real install. No test needs a real
  install to be present.
- Windows path behaviour (case-insensitive collisions, reserved names, `\\?\`
  long paths, a locked file) is covered with `pytest.mark.skipif` per
  platform and at least one CI run on `windows-latest` for the `lab` suite,
  added in M10-01 as a non-required job.

  *Amended 2026-09-30 (owner decision):* the `windows-latest` job is removed.
  The only install is on macOS. The Windows branches in `guard`, `snapshot`
  and `process` stay in the code, and their `skipif` tests stay in the suite,
  but CI no longer runs them. Before the Lab is ever used against a Windows
  install, the job comes back first; it caught the byte-0 lock bug on PR #59.

  *Amended 2026-10-15 (ADR-0031, M13-02; owner decision):* the job is back.
  It ran on every PR as a required check from #173 until later the same day,
  when the owner took it off the PR path because every PR waited 15 to 30
  minutes on it. It now runs in `.github/workflows/windows.yml` after each
  merge to `main`, nightly, on demand for a branch, and (since 2026-10-17) on
  a pull request that touches `lab/**`, the lockfile, the root `pyproject.toml`,
  `conftest.py` or the workflow itself; it is not required (ADR-0014 amendments). The `skipif` tests run there, so a Windows regression
  is found on the PR when the PR touches those paths and after merge
  otherwise; the conductor checks the latest runs
  (`docs/AGENT_WORKFLOW.md`).

  *Amended 2026-11-17 (owner decision, M18-15):* the Lab test suites on
  Windows and macOS, `lab (windows)` and `lab (macos)`, are off pull
  requests; the app build and smoke jobs (`macos-app.yml`,
  `windows-app.yml`) still run on a pull request that touches packaging or
  dependencies, unchanged. `windows.yml` no longer runs on a pull request touching
  `lab/**` (the 2026-10-17 trigger above is gone), and the macOS `lab`
  suite, until then the `lab-desktop` job of `ci.yml` that ran on every
  pull request, moved to `.github/workflows/macos.yml`. Both run after each
  merge to `main`, nightly and on demand for a branch; neither is required.
  A Windows or macOS regression is now found after merge, by the nightly run
  or by an on-demand run on the branch before it.

  *Amended 2026-11-24 (owner decision, ADR-0031 amendment of 2026-11-24,
  M22-24):* Windows is paused. `windows.yml` has no nightly trigger and
  `windows-app.yml` no pull-request trigger; both run only when started by
  hand, and `release.yml` builds no Windows app (its three Windows jobs
  carry `if: false`). A Windows regression is not looked for until Windows
  resumes; the library keeps its Windows paths and `skipif` tests, and what
  the paused suite last found is in `docs/DATA_SOURCES.md`, "The paused
  Windows suite".

  *Amended 2026-11-30 (owner decision, "drop both apps and ship PyPI only";
  ADR-0031 and ADR-0038 amendments of 2026-11-30, M22-31):* the macOS and
  Windows apps are withdrawn. Their two workflows, `packaging/`, the app
  jobs of `release.yml` and `tests/packaging/` are deleted, so the app
  sentences in the two amendments above are history. A release carries the
  wheel, the sdist and `SHA256SUMS`, and the same wheel and sdist go to
  PyPI. Resuming Windows means the test suite only. `macos.yml`, the Lab
  suite on macOS, is not an app build and is unchanged.

  *Amended 2026-11-18 (owner decisions, M15-21; the measurements are in
  `docs/handoffs/test-time-2026-11.md`):* what runs when.
  - A pull request and a push to `main` run `ci.yml`. Its "Lint,
    typecheck, tests" job runs the parallel pass; on a pull request the
    seventeen lab-addon grader mutation probes (marked `addon_mutation` in
    the root `conftest.py`) are in it only when `lab/addon/**`,
    `tests/addon/**`, `lab/core/src/wowlab_core/toc.py`, one of the probes,
    `conftest.py`, `pyproject.toml` or `uv.lock` changed. A push to `main` is
    never docs-only and always runs the probes, since a newer push now
    cancels a run in progress on `main` as on a pull request, and the newer
    run must grade the whole tree. The serial pass is not run in `ci.yml`,
    except two tests that are serial for what they do to the machine, not
    for a budget, and guard the write gate; they run alone after the
    parallel pass: the `os.fork` test of the gate's lock
    (`test_guard_pins_m10_16.py`) and the perf-budget test that starts a
    process named like the game client and shows the gate's client check
    refuses it (`test_perf_budget.py`, M15-18).
  - What now runs only at night: the serial pass's CPU-time and RSS bounds
    on hostile input, among them the scrub's linear-time tests
    (`tests/scripts/test_lab_capture*.py`), `test_guard_listing_memo.py`'s
    scaling test, and the luadata, WTF, macros and BLP budgets. A
    regression in one of them merges and is found the next morning.
  - Every night at 09:17 UTC, off-hours for the owner, `nightly.yml` runs
    the whole Linux suite, both passes with the mutation probes, and
    `windows.yml` and `macos.yml` run the Lab suite on those platforms
    (no longer after each merge; `windows.yml` paused since 2026-11-24, see
    the amendment of that date below); `perf-nightly.yml` runs at 08:47 UTC.
    The desktop suites and the nightly one also run on demand for a branch.
  - A release tag runs everything in `release.yml`, unchanged.
  - Locally, `make test` runs both passes with the probes, `make test-fast`
    leaves out the review probes and the serial pass, and `make ci` runs
    each test once: it no longer repeats `make test-parser` or the hook
    tests under 3.12, which `make test` has just run; the hook tests under
    3.9 stay. `make test-parser` and `make hooks-test` remain targets.
    `make test-parser` selects with `-m parser`, which replaces the
    `not live` of `addopts`, so it is not strictly a subset of `make test`:
    a parser test marked `live` would run there and never in `make test`
    (none is, 2026-11-18). Its 24 `serial` parser tests run in `make test`'s
    serial pass.
  A budget regression, or a change outside those paths that breaks the
  addon grader, is now found the next morning rather than on the pull
  request.

## 10. Wave 1 tickets

`docs/BACKLOG.md`, milestone `M10`. Dependency shape:

```
M10-01 scaffold ─┬─ M10-02 capture tool ── M10-03 owner capture ─┬─ M10-04T → M10-04 luadata parse ── M10-12T → M10-12 serialize
                 │                                               ├─ M10-05 install ── M10-06 layout + toc
                 │                                               ├─ M10-07 wtfconfig
                 │                                               └─ M10-13 combatlog
                 ├─ M10-08 gamedata
                 ├─ M10-09 process ─┐
                 └─ M10-10 snapshot ┴─ M10-11T → M10-11 guard ── M10-14 CLI ── M10-15 wave review (owner)
```

M10-01 is done: it landed with the repository reset (ADR-0025). M10-03 is the
long pole: it needs ten minutes of the owner's time at the machine with the
game installed. M10-08, M10-09 and M10-10 do not wait on it.

## 11. How waves work (ADR-0024)

1. A wave is one milestone (`M10`, `M11`, …) with its own section in the
   backlog and its own section or document in `docs/`.
2. When a wave's last ticket merges, the conductor writes
   `docs/handoffs/M<n>-review.md`: what shipped, what was learned about the
   client, which `docs/LAB_IDEAS.md` entries are now unblocked, which are
   cheaper or more expensive than estimated, and a recommended next wave of
   at most three ideas with a one-paragraph scope each.
3. The owner picks. The conductor turns the pick into a plan section, ADRs
   if needed (`Proposed`), and tickets, in one docs PR. Nothing from
   `docs/LAB_IDEAS.md` is built before that PR merges.
4. Ideas are never pre-ticketed. An agent that finds itself building
   something from the ideas file without a ticket stops.
5. *Owner decision, 2026-10-21:* at each wave review the conductor folds
   that wave's dated amendments into the body of this plan, so the plan
   reads as the current spec, and moves the amendment history into
   `docs/handoffs/M<n>-plan-history.md`.

## 12. Open questions for the owner

1. Which machine and OS holds the primary install (decides which platform
   the first fixtures come from; the other follows).
2. Whether the Forever beta client is installed yet; if not, Wave 1 proceeds
   on retail fixtures and Forever fixtures are added when it is.
3. Whether the non-required Windows CI job stays (it was added with M10-01)
   or is dropped until `guard` needs it.

*Amended 2026-09-30:* the Wave 1 captures answered 1 and 2 in practice. The
primary install is on macOS, and the Forever beta client is installed; the
committed fixture roots are `macos` and `macos-<build>`. Question 3 was
answered by the owner on 2026-09-30: the Windows job is removed (§9
amendment).
4. ~~Accept or reject ADR-0019 through ADR-0025.~~ Answered 2026-09-21: all
   accepted, together with ADR-0013 and ADR-0014.

## 13. Wave 2 (M11): lab-addon, customization-sandbox, profiles, sv-merge

Owner pick, 2026-09-28 (ADR-0024). Decisions: ADR-0026 (the addon is Lua
for the client only) and ADR-0027 (generated pages are self-contained static
HTML), both accepted by the owner on 2026-09-28. Owner choices of the same date: the addon is installed
by `wowlab` through `guard`; it records everything the idea lists; the
sandbox gets a local page as well as the CLI. L1–L8 apply to every ticket.

### 13.1 lab-addon

- **Addon** `lab/addon/WowLab/`: a TOC template and Lua sources. It gathers
  each section during the session (at entering the world and on that
  section's change events) and writes the tables at `PLAYER_LOGOUT`
  (`/wowlab save` refreshes the tables in memory; the file on disk changes
  only at the next `/reload`, logout or clean exit, and a crash writes
  nothing), as a versioned table (`schema = 1`; schema 2 since M11-29,
  below):
  - equipped gear: item links as strings, so bonus IDs and enchants survive,
    with any player GUID in a link (the crafter field of a crafted item)
    blanked before storing and the slot flagged `crafter_removed`
    (ADR-0026; whether Forever fills the field is **[verify]**); each slot's current item level and the equipped average as the client
    reports them; slots come from the client's own first/last
    equipped-slot constants, not a fixed list (a ranged slot on Forever is
    **[verify]**);
  - talents, as two sections, each a `C_Traits` config dump (config, tree,
    node and entry ids and ranks) and each "absent with reason" when its API
    is missing:
    - `talents.class`: the class talents active at logout
      (`C_ClassTalents.GetActiveConfigID()` then `C_Traits` **[verify]**),
      the id of the last selected saved loadout if there is one, and the
      loadout export string; no loadout names;
    - `talents.legacy`: the Legacy trees, also on `C_Traits` (panel
      `ToggleLegacySystemUI`, unlocked at level 25, with a seasonal point
      cap), and the Legacy points spent and the cap if the client gives them
      **[verify]**; empty below level 25.

    Class talents and the Legacy trees both running on `C_Traits`, the
    Legacy panel and its level-25 unlock and point cap, the absence of
    `GetSpecialization` and related calls, and new spec IDs (paladin =
    1486) were measured on the live Forever client, build 1.60.1.69893, by
    https://github.com/Thunderz96/forever-addon-kit (README "Findings");
    each is re-verified in M11-03;
  - spec: whatever spec identifier Forever exposes, found by testing for the
    API function; `GetSpecialization` is never called unguarded. The field is
    optional in the schema-1 model;
  - customization choices (option id to choice id, mapped from the barber
    shop's choice index to the choice's `id`) for the model the barber shop
    was showing (`chr_model_id`), recorded only at `BARBER_SHOP_OPEN` and
    after an applied change (`BARBER_SHOP_APPEARANCE_APPLIED`; in the 70425
    capture a later `BARBER_SHOP_OPEN` replaced that record, amendment of
    2026-10-16 below),
    never at close after a cancelled preview. Appearance changes only in the
    barber shop or through a paid service at character select, so the last
    record is kept from session to session and describes the character
    until the next visit. It carries `recorded_load`, the `probe.loads`
    value of the session that recorded it; the reader shows it as "as of
    the last barber-shop visit with the addon enabled, N logins or reloads
    ago". The addon drops the record, with a reason, when the race it holds
    no longer matches the character. A paid appearance change that keeps
    the race is invisible to the addon, and the reader says so
    (2026-09-28, conductor ruling on the M11-01 reviews);
  - collections: mounts, toys and pets (by species id and count; no
    battle-pet ids, they are GUIDs), and appearances as collected source
    (item-modified-appearance) ids. Lists read through a filtered journal
    say so, and the addon never changes the owner's filters or collapsed
    headers. Amended 2026-09-28 (M11-20): appearances are not recorded on
    any client. On the first M11-03 login (Forever, build 1.60.1.70009),
    one call, `C_TransmogCollection.GetCategoryAppearances(9)` (9 is Waist
    on Retail), made about 4 s after entering the world, hit the client
    assertion `BC_ASSERT(this->m_has_value)` and crashed the client;
    `pcall` cannot catch a C++ assertion. That is one observation. Whether
    other categories were called before it is not known (the loop walked
    `Enum.TransmogCollectionType` with `pairs`), and the cause is not
    established: the wardrobe data may not have been loaded 4 s after
    login, the data for that slot may be missing, or transmog may be only
    partly built on Forever. The crash was seen on Forever, but the addon
    does not branch on flavor (L6): it calls nothing in
    `C_TransmogCollection` on any client, registers no transmog events,
    and always writes `collections.appearances` as absent with a reason.
    Any later appearance gathering, including the same call at another
    time, needs its own ticket and a live check first;
  - currencies: id and quantity, and the total cap, weekly cap, weekly
    earned and account-wide flag raw where the client gives them
    **[verify]**; weekly values follow the region's reset (GLOSSARY);
  - professions: skill-line id, rank, maximum and modifier as the client
    gives them (Forever's profession model is **[verify]**).

  Each capture records the client's version and build from
  `GetBuildInfo()` and the active spec, since spec and loadout describe a
  moment (GLOSSARY). It records no wall-clock time; the reader uses the
  file's modification time (if a time is ever added, the scrub tool must
  shift it like combat-log times). `WowLabCharDB` also holds
  `probe = { loads = <n> }`: at `ADDON_LOADED` the addon reads the value the
  file held, adds 1 and keeps it; if `WowLabCharDB` loaded as a table
  without a probe, it sets `probe.lost = true` for that load only (a later
  load that finds the probe clears it). The addon cannot tell a first load
  from a whole file that failed to load: both show `loads = 1`, and §13.4's
  two-snapshot check catches the second (amended 2026-09-28, M11-01
  review). The probe, the last customization record and the skip list
  (below) are the only state the addon carries from one session to the
  next; all three are lost if the SavedVariables loader fails (§13.4).
  Amended 2026-09-28 (M11-21): the owner can switch one section off.
  `/wowlab skip <section>` takes it off at once (its event handler removed,
  a pending gather dropped, what it gathered this session forgotten);
  `/wowlab unskip <section>` puts it back from the next `/reload` or login,
  never in the same session; `/wowlab skip` with no section lists the
  switched-off sections; a key that is not a section is refused with a
  chat line listing the valid keys. Section keys: `gear`, `spec`,
  `talents.class`, `talents.legacy`, `customization`,
  `collections.mounts`, `collections.toys`, `collections.pets`,
  `collections.appearances`, `currencies`, `professions` (and, since schema
  3, `spellbook`, `actionbars`, `bindings`; since schema 4, `identity`). The list is
  saved in `WowLabCharDB`, per character, as `skip = { "<section key>", ... }` (strings in
  section order, left out when empty; the reader keeps it as a list of
  strings and ignores a key it does not know) and read at `ADDON_LOADED`,
  before any section is carried, registers an event or is gathered. A
  section in it registers no event, is never carried or gathered (not on
  its events, not at entering the world, not by `/wowlab save`, not at
  `PLAYER_LOGOUT`) and is written as
  `{ absent = "switched off by the owner" }` (`collections.appearances`,
  which has no gather, keeps its own reason). The switch exists because a
  client assertion inside a section crashes the client at every login
  while the addon is enabled, and a crash writes nothing, so the addon
  cannot mark the culprit itself (M11-20); a switch typed before a crash is
  lost too, so it is saved by a `/reload` or logout. It stops only that
  section's own gather: another section may still call the same client API
  (`talents.class` asks for the spec). This is a schema-1 edit made before
  M11-04 starts. Amended 2026-09-29 (M11-21 review): the first on-world
  pass after each `ADDON_LOADED` (login or `/reload`) runs 15 s after
  `PLAYER_ENTERING_WORLD` on its own timer, announced in chat at that
  moment, so the owner can switch a section off before it runs; until then
  change events gather nothing, and after it they keep the 2 s debounce. A
  logout inside the 15 s still records (`PLAYER_LOGOUT` gathers what is
  waiting). Without `C_Timer` the pass runs at once and there is no window.
  The probe exists for
  §13.4's loader check (the sv-health idea in `docs/LAB_IDEAS.md`, cut down
  to what sv-merge needs; the full `doctor` check stays an idea). All
  sections go in
  `SavedVariablesPerCharacter` (`WowLabCharDB`) until the M11-03 capture
  shows which collections are account-wide on Forever; `WowLabDB` then holds
  only data that reads the same from every character, and the reader says
  it reflects whichever character logged out last. Whether a section is
  available is decided by testing for the API function itself, never by
  `WOW_PROJECT_ID`, the interface number or the flavor; a section the
  client cannot provide is written as absent with a reason, never guessed.
  No names, realms, GUIDs, guild or chat of anyone (ADR-0026). No text the
  owner typed (loadout, equipment-set or battle-pet names). No Battle.net
  identity (`BNGetInfo`, `C_BattleNet`). The name fields that
  `C_BarberShop.GetCurrentCharacterData()` returns are never stored
  **[verify]**.

  Amended 2026-09-29 (M11-22, from the M11-03 domain review): three places
  where a capture could not tell "the client returned nothing" from "the
  call failed" or "never ran". (1) A section that registered its events
  this session carries `events_unregistered` on whatever record is written
  for it (a gathered record, a carried customization record, and the
  never-gathered `{ absent = "<not_gathered reason>" }`): the change events
  the client refused, or an empty list when it accepted all of them. An
  empty list is the answer; a record with no key at all was written before
  M11-22 (the M11-03 fixtures, or any file from before the owner
  reinstalled) and says nothing about the client's events. On a carried
  customization record the list is this session's, not the recorded
  visit's: `carry` drops the saved list. A section switched off (at load,
  or by `/wowlab skip` this session) is written with its plain "switched
  off by the owner" reason and nothing else; `collections.appearances` has
  no events, so its reason gets nothing added. (2) `currencies` records
  `rows`, the count `GetCurrencyListSize` gave; it counts header rows and
  leaves out rows under a collapsed header (community documentation,
  **[verify]**). `headers` counts every header row seen, so
  `rows − headers − #list` is the rows the addon could not read an id
  from. `rows` is missing when the call raised an error or returned no
  number, or when the file predates M11-22 (the M11-03 fixtures). (3)
  `talents.class` writes exactly one of `export` and `export_absent` (the
  function missing, raised an error, returned an empty string, or returned
  no string), and exactly one of `last_selected_config` and
  `last_selected_config_absent`: `"the client returned no last-selected
  loadout for this spec"` when the call returned nil (nil is taken, from
  Retail behaviour, to mean no saved loadout is selected for this spec
  **[verify]**), with separate reasons when the function is missing, there
  is no spec id to ask with, the call raised an error, or it returned
  something other than a number. Both calls go through `pcall` directly,
  not `ns.Call`, so an error is told apart from nil. The keys are
  additive: the schema stays 1, and the reader treats each as optional
  (the M11-03 fixtures predate them).

  Amended 2026-09-29 (M11-29, from the M11-23 capture on 1.60.1.70058,
  `docs/LAB_FORMATS.md`): schema 2. After one applied barber-shop change the
  customization record's last write came from an open
  (`recorded_at = "open"`), and it had no `chr_model_id`; the file could not
  say why. Confirmed by that capture: `BARBER_SHOP_OPEN` fires and reaches
  the section; `C_BarberShop.GetAvailableCustomizations`,
  `GetCurrentCharacterData` (`sex` 0) and `UnitRace` ran; no name field was
  stored. Still **[verify]**: that `BARBER_SHOP_APPEARANCE_APPLIED` ever
  reaches the section (the client did not refuse it, yet the record's last
  write came from an open), what `GetViewingChrModel` returns, and
  `currentChoiceIndex` being 1-based (consistent with the tables, not
  proven). The addon changes only so that the next capture can say why, not
  on a guess at the cause, and nothing changes about when the record is
  made. This is the first change to the format after M11-04, so, by the rule
  below, it is schema 2: `WowLabCharDB` and `WowLabDB` are written with
  `schema = 2`, and schema 2 is schema 1 plus two keys on `customization`.
  The reader reads schema 1 files (the M11-03 and M11-23 captures) exactly as
  before: it refuses `chr_model_id_absent` in them (text in an unknown key)
  and keeps `events_received` as an unknown key, as it always did. It
  refuses a schema it does not know. The addon reads the probe, the skip list and the
  carried customization record back by key, never by schema, so a schema-1
  file's `probe.loads` keeps rising across the first schema-2 write, and
  §13.4's loader check (which reads `WowLabCharDB.probe` by key) is
  unaffected. (1) The section writes `events_received`: every event it
  registered this session, with how many times it reached the section's
  handler (0 when it never did). With `recorded_at` it tells "the applied
  event never came" from "an open came after it". It goes on whatever record
  is written for the section, like `events_unregistered`, and is this
  session's: `carry` drops it. (2) The section also registers six
  count-only events, **[verify]** on Forever: `BARBER_SHOP_RESULT`,
  `BARBER_SHOP_CLOSE`, `BARBER_SHOP_FORCE_CUSTOMIZATIONS_UPDATE` and
  `BARBER_SHOP_COST_UPDATE` (Retail names), `BARBER_SHOP_SUCCESS` (the name
  before 9.0), and `WOWLAB_CONTROL_NOT_A_REAL_EVENT`, a made-up control
  whose entry, or its absence, shows whether this client refuses a name it
  does not know. They are counted and nothing else, and no event argument is
  read: the record still comes only from `BARBER_SHOP_OPEN` and
  `BARBER_SHOP_APPEARANCE_APPLIED`, never at close. A count-only event the
  client refuses has no entry and is not in `events_unregistered`, which
  stays the list of refused change events. (3) A gathered record holds
  exactly one of `chr_model_id` and `chr_model_id_absent`, one of
  `"C_BarberShop.GetViewingChrModel missing"`,
  `"C_BarberShop.GetViewingChrModel raised an error"`,
  `"C_BarberShop.GetViewingChrModel returned nil"` and
  `"C_BarberShop.GetViewingChrModel returned no number"`: which outcome the
  call had when the section gathered (the function is not on this client;
  it exists but refused this call; it named no model at that moment; it
  returned something else). None says why the client gave no id: that stays
  **[verify]**, and the reader keeps taking the body type from `sex`. A
  hypothesis only: the function names a model only while the shop shows an
  alternate form, and returns nil for the character's own form;
  forever-addon-kit's 69893 API list (`HasAlteredForm`,
  `IsViewingAlteredForm`, `SetViewingAlteredForm`, `SetViewingChrModel` in
  `C_BarberShop`) is consistent with it and does not prove it. The call
  goes through `pcall` directly, so an error is not taken for nil. `carry`
  keeps only the number, so a carried record may hold neither. Whether the
  applied event reaches the section, and why there was no model id, stays
  open until the owner's capture in `lab/addon/README.md` ("M11-29 capture
  step").

  Amended 2026-10-14 (M13-05, with M11-35 folded in; §15.2): schema 3.
  `WowLabCharDB` and `WowLabDB` are written with `schema = 3`, and schema 3
  is schema 2 plus one pair of keys on `talents.legacy` and three sections.
  The reader reads schema 1 and 2 files exactly as before and refuses a
  schema it does not know. (1) `talents.legacy` holds exactly one of
  `left_out_config`, the active class config id the addon left out of
  `configs` at that gather (a config with that id is never listed), and
  `left_out_config_absent`, why no id was left out
  (`C_ClassTalents.GetActiveConfigID` missing, raised an error, returned
  nil, or returned no number; called through `pcall` directly). (2)
  `spellbook`: the player's spellbook (the bank is the client's
  `Enum.SpellBookSpellBank.Player`), walked by skill line through
  `C_SpellBook`, future (not yet learned) spells included: per item its
  slot, skill line, raw item type, action id, spell id, `spell_name` and
  `subtext` (the subtext is where a rank shows, when the client gives one),
  and the passive and off-spec flags, plus `item_types`, the client's
  `Enum.SpellBookItemType` as a name-to-number map, so a reader names each
  type from the file; skill-line names are not read. Whether a hunter's
  named pet shows in a spell's name or subtext is **[verify]**. (3)
  `actionbars`: slots 1 to 180 (the addon's own bound: fifteen runs of
  twelve, the main bar's pages, the stance and bonus bars and the
  multi-action bars **[verify]**) through `GetActionInfo`, each filled
  slot with its type, its id when the id is a number, and its subtype. A
  macro slot keeps an id only, never the macro's name or body: with no
  subtype the id is the macro index **[verify]**, with one it is the spell
  or item id the macro shows now **[verify]**; `GetMacroInfo` is asked only for a macro
  index (an out-of-range index into a C API is the crash class in
  `docs/DATA_SOURCES.md`, 2026-09-28), only whether it names a macro (its
  count is kept, nothing else); an equipment-set slot, whose id is the set's
  name, keeps no id. (4) `bindings`: per binding command `GetBinding` lists
  that is a plain upper-case name, the keys `GetBindingKey` returns now (to
  cross-check `bindings-cache.wtf`), the raw `GetCurrentBindingSet` value,
  and the client's `ACCOUNT_BINDINGS` and `CHARACTER_BINDINGS` that name it
  **[verify]**; a command that is not a plain upper-case name (text after
  the name, as in `MACRO x`, or other characters; `MACRO <name>` holds text
  the owner typed) is counted, never asked about or stored. Whether
  `GetBinding` lists a key bound straight to a spell, macro, item or click
  at all is **[verify]**. The three new sections read only out of combat
  (ADR-0026, GLOSSARY "Secret value"): each gather asks `InCombatLockdown`
  first and reads nothing when the player is in combat or the client cannot
  say. Such a gather is blocked: the section keeps what it gathered earlier
  in the session, stays dirty, and is written absent with the reason only
  when nothing was gathered for it in that session; `PLAYER_REGEN_ENABLED`
  is each section's retry event, re-gathering it only while it is still
  dirty. Values are read only when `InCombatLockdown` says not in combat;
  whether these values can be secret outside combat in restricted content
  is **[verify]**. Where the client has `issecretvalue` (the name is
  **[verify]**), every value is tested before it is used or stored, and one
  it calls secret (or cannot say about) is dropped and counted. No
  `issecretvalue` means values are not tested, not that none are secret; a
  secret value then makes the gather raise and the section is written as an
  error, unless it was gathered earlier in the session: a section with a
  retry event keeps that record through an error as through a block, and
  stays dirty. `C_Secrets` and `canaccessvalue` (**[verify]**) are looked up,
  never called; their probes say only whether the client has them.
  forever-addon-kit lists the other names for 69893 and presence proves
  nothing, so each of the three records `probes`: per API it asks, whether
  the function was there and how many calls were made, raised an error and
  answered, and how many of its values were dropped as secret (the way
  `spec.api` names the API that answered). Every new call sits in a section
  `/wowlab skip` switches off (section keys `spellbook`, `actionbars`,
  `bindings`), and every new API is **[verify]** until the owner's schema-3
  capture (`docs/handoffs/M13-05.md`).

  Amended 2026-10-16 (M13-05 and M11-29, from the owner's capture on
  1.60.1.70425, fixtures under `lab/core/tests/fixtures/macos-70425/`;
  `docs/LAB_FORMATS.md`, amendment of that date). The reader reads it as
  schema 3 with no unknown key, and the schema-1 captures read as before.

  Confirmed on that build:
  - every API the three sections ask is present and ran with no error and
    no secret value, out of combat;
  - a global `issecretvalue` function was present (the kit's 69893 list
    lacks it) and answered every call. The probe cannot tell the client's
    function from an addon's, so where it comes from is **[verify]**.
    `C_Secrets` and `canaccessvalue` were present too;
  - ranks show as `Rank n` subtexts, one spellbook item per rank, each with
    its own spell id, and there is no "show all ranks" toggle;
  - a flyout has an action id and no spell id;
  - every action slot up to 180 answers nothing or a value, never an error;
  - the eight lines of `bindings-cache.wtf` match the live `GetBindingKey`
    keys. The other 118 bound commands are unexplained;
  - `left_out_config` is the active class config;
  - the new sections' change events are names the client knows;
  - no macro name or body is stored.

  Contradicted:
  - a `#showtooltip` macro slot has no subtype, so its id is not the spell's;
  - `ACCOUNT_BINDINGS` and `CHARACTER_BINDINGS` were not numbers at the
    last gather (nil or another type; the file cannot say which). So
    `binding_set` (2 with character bindings ticked) is not named from the
    file. `Enum.BindingSet` is a **[verify]** candidate for a later schema.

  Still **[verify]**:
  - how macro indices are numbered;
  - whether `GetBinding` lists a spell dragged onto a key;
  - whether the client rewrites `macros-cache.txt` and `bindings-cache.wtf`
    at logout on Forever. The owner's `/say` macro and the dragged spell
    are in neither, so the caches may predate the session;
  - future spells, a hunter's named pet, combat, restricted content and
    hitches.

  For `customization`, `BARBER_SHOP_APPEARANCE_APPLIED` fires and reaches
  the section. With one sit, though, a second `BARBER_SHOP_OPEN` reached it
  after the Accept, and that open's record, holding the new look, replaced
  the applied one. Whether the shop actually reopens, and why, is
  **[verify]**: the owner saw it close. So in this capture the applied
  change ended as `recorded_at = "open"` (M11-29's "reason it cannot").
  `currentChoiceIndex` is consistent with 1-based: the 70058 record's index
  7, for an option with 7 choices, could not come from a 0-based client.
  That the client's list has the table's 7 choices is **[verify]**.
  `GetViewingChrModel` returned nil. M11-29's other question, why, stays
  **[verify]**. The format does not change: the next change is still
  schema 4.

  Schema 1 may change after M11-03. Edits from the capture land before
  M11-04 starts; after M11-04 merges, any change is a new schema (schema 2
  is M11-29's and schema 3 is M13-05's, above; the next change is schema 4).

  Amended 2026-10-19 (M15-01; §16.3's amendment of the same date): schema 4.
  `WowLabCharDB` and `WowLabDB` are written with `schema = 4`, and schema 4
  is schema 3 plus one section, `identity` (`lab/addon/WowLab/Identity.lua`):
  `race_id` (the third return of `UnitRace("player")`), `sex_raw` (the first
  return of `UnitSex("player")` as the client gives it), `class_id` and
  `class_file` (the third and second returns of `UnitClass("player")`), each
  exactly one of the value and `<field>_absent`, a reason. It is gathered on
  entering the world and again on `BARBER_SHOP_APPEARANCE_APPLIED` (the
  event's firing is confirmed by the 70425 capture; that `UnitSex` already
  gives the new body type at that gather is **[verify]**, not tested by the
  M15-01 capture), and can be switched off like any section. The reader derives `sex`, the barber
  shop's `Enum.UnitSex` value, from `sex_raw` (2 to 0, 3 to 1, anything else
  absent with the reason "UnitSex returned <n>"), since
  `C_BarberShop.GetCurrentCharacterData`, which `customization` reads,
  is called only in the barber shop (how it answers outside is untested). All three APIs ran in the
  owner's 70450 captures (`docs/handoffs/M15-01.md`, fixture root
  `macos-70450/`, `docs/LAB_FORMATS.md` amendment of 2026-10-19): `UnitSex`
  2 maps to `Enum.UnitSex` 0 there; `UnitSex` 3 and 1 stay **[verify]**. The reader reads schema 1 to
  3 files exactly as before, with `identity` absent; the next change is
  schema 5. `CharShowReport` (after `record`) and `CharGearReport` (after
  `spec`) gain one field each, `identity` (`labaddon.CharIdentity`:
  `race_id`, `sex`, `sex_raw`, `class_id`, `class_file`, each with its
  `_absent` reason), and `char show` prints one `Identity:` line after the
  spec for a schema-4 record; nothing else in either command's output
  changes.

  *Schema 5, as built (2026-11-20, M20-13; ADR-0026, note of 2026-11-20).*
  Schema 4 plus what the owner's own account shows, kept as the client
  returns it, and a quieter addon (`lab/addon/README.md`, "Schema 5"):
  - `macros` (`Actions.lua`, out of combat, every value cleaned with
    `issecretvalue`): `account`, `character` (`GetNumMacros`),
    `first_character_index` (`MAX_ACCOUNT_MACROS + 1`) and `list = { {
    index, scope = "account"|"character", name, icon | icon_text, body } }`;
  - `bindings`: every command `GetBinding` lists, with its keys;
    `commands_left_out` and `keys_left_out` are gone. Whether that list
    includes `MACRO`, `SPELL`, `ITEM` and `CLICK` commands is **[verify]**
    (believed not; no key-by-key walk is built);
  - `identity` adds `guid`, `name`, `realm` and `guild`, each one of the
    value and `<field>_absent`; `gear` links keep a crafter's GUID and
    `crafter_removed` is gone;
  - top level: `gathered`, a list of `{ section, at }` (`time()` at each
    section's last gather), `written_at` (`time()`) and `written_by` (`"logout"` or
    `"save"`), `announced` (the schema whose first-pass line was printed in
    a session the addon wrote) and `debug = true` (left out when off);
  - `probes` and `events_received` only after `/wowlab debug on`; outside
    a debug session each `Actions.lua` record carries `dropped`, one whole
    number;
  - quieter: the chat line once per schema or after a session whose write
    did not run (once per schema by choice, where §18.1 item 9 says once
    per addon version: the addon does not read its version at run time);
    one gathering pass at most every 30 s, out of combat, and at logout (none in combat); the `Constants` sweep once per session.

  *The owner's first schema-5 run (2026-11-20, Forever 71037; M20-16).*
  After one login and logout `wowlab char show` printed `Macros: absent
  (MAX_ACCOUNT_MACROS is not a number)`, `Character: name …, realm absent
  (the return of GetRealmName was not a non-empty string), guild …`, the
  action-bar line's old "a macro's name and body are never recorded", and
  "128 commands with a key, of 303 listed … 0 macro or click commands among
  those with a key". Under the schema-4 addon the same character's file
  had said 309 listed and "1 command of those listed not a plain upper-case
  name", so the binding list holds at least one command that is not a plain
  name, with no key bound through it. Fixed in M20-16:
  - `MAX_ACCOUNT_MACROS` was nil. The `macros` section no longer depends
    on it: without it the character macros are asked from index 121 (120
    account slots, **[verify]** on this client), and `account_slots_from`
    records `"MAX_ACCOUNT_MACROS"` or `"fallback"`. *Corrected 2026-11-23
    (M21-09, M21-11):* this bullet said the global is defined by the macro
    window's Lua and is nil until that window is opened. It is not: no
    file of the 71037 UI source assigns a global `MAX_ACCOUNT_MACROS`;
    Blizzard_MacroUI reads `Constants.MacroConsts.MAX_ACCOUNT_MACROS`,
    which is 120 in the API list at 70938, so 120 is Blizzard's own value,
    not a community one. Since M21-11 the addon reads that table first
    (`account_slots_from = "MacroConsts"`), then the global, then its own
    120; `char show` no longer gives the window as the reason.
  - `identity.realm` is the first non-empty, non-secret answer of
    `GetRealmName()`, `GetNormalizedRealmName()` and the second return of
    `UnitFullName("player")`, each tested with `issecretvalue`; `realm_from`
    names it and `realm_normalized = true` marks the form without spaces.
    (Since M21-11 the third is kept as the second name, never as the realm:
    see the M21-11 note below.)
    A record with no realm keeps the section due for another gather, so a
    realm found later (at logout at the latest) replaces the absent one.
  - `bindings.commands_not_plain` counts the listed commands, keyed or not,
    that are not a plain upper-case name; `char show` prints that count with
    and without a key, so the next run says what the list holds. Whether
    those commands are `MACRO`, `SPELL`, `ITEM` or `CLICK` stays
    **[verify]**.
  - `char show`'s action-bar line says, for a schema-5 record, that the
    Macros section holds each macro's name and body, or why it is absent;
    a schema-3 or schema-4 record keeps the old words.

  *The owner's second schema-5 run (2026-11-20, Forever 71037, with M20-16
  installed; M20-17).* After one login of about 30 seconds and a logout,
  `wowlab char show` printed `Action bars: 0 of slots 1 to 180 filled (none
  recorded; …); read out of combat` and `dropped: 0 values`, where the
  same character's file from the session before said `27 of slots 1 to 180
  filled (3 item, 8 macro, 15 spell, 1 summonpet)`; nothing had been removed
  from the bars, and the record said `Written: … at logout`. It also printed
  `realm … (written without spaces: taken from the character's full name;
  the game gave no realm name)`, so at that gather both `GetRealmName()` and
  `GetNormalizedRealmName()` gave nothing usable; `Macros: 1 account-wide
  macro and 8 macros of this character's` (the M20-16 fix works); a key
  bindings line with 303 listed and 0 not plain (309 and 1 on 70959); and,
  last, "The addon records no time; the time shown is the file's
  modification time." under a record that carries its time. Fixed in M20-17:
  - The cause, from the code: after the first pass a change event
    (`ACTIONBAR_SLOT_CHANGED`; believed fired as the character leaves the
    world **[verify]**) left `actionbars` dirty, the 30 s timer had not
    run, and the pass at `PLAYER_LOGOUT` read every slot when
    `GetActionInfo` already answered nothing. A read that raises or is
    blocked keeps the earlier record; one that answers empty did not, so
    it replaced the good record. Every on-world section had the same
    hazard (`gear`, `spellbook`, `bindings`, `macros`, `identity`, the
    talents, currencies, professions and collections). Now the pass at
    logout gathers only a dirty section with no record from this session,
    as a last resort, marked `at_logout = true` in its `gathered` entry. A
    section whose record lacks its `again_without` field (identity without
    a realm) is read once more; the session's record and time always stay,
    and only the realm's own keys (`realm`, `realm_absent`, `realm_from`,
    `realm_normalized`, `realm_tried`; the section's `again_fields`) are
    taken from that read when it has a realm, marked `again_at_logout =
    "realm"` in the section's `gathered` entry (fix round 1: a read at
    logout may be emptier in the guild, name or GUID). Every
    other section is written as the session's passes gathered it, with its
    own time in `gathered`. A change in the last 30 s before logout is
    therefore not recorded; `/wowlab save` before logging out takes it.
    The crew book has no pass at logout: its passes run on a timer, which
    does not run after `PLAYER_LOGOUT`.
  - The crew book's home realm (the realm part of a same-realm player's
    key) is `GetNormalizedRealmName()`, else the second return of
    `UnitFullName("player")` (dropped in M21-11: see the note below), each
    tested with `issecretvalue`, with every
    space and hyphen removed from whichever answered (the client's
    normalization as believed, not yet confirmed **[verify]**), so a key is
    the same whichever source answered. It is read when a key needs it and
    kept for the session only once found; `/wowlab crew` says when no home
    realm could be found. Before, a client whose normalized-realm call gave
    nothing skipped every same-realm player without a word.
  - `identity.realm_tried` holds what each source asked before the one
    named in `realm_from` gave, and every reason now names the kind of
    nothing: a secret value, an empty string, or the type (`nil`, a
    number, …).
  - `char show` prints each section's gather time and names the sections
    the pass at logout gathered; its no-time note is printed only for a
    record without a time of its own, and `char list` no longer says the
    addon records no time.

  *Addon fixes from the launch-build API list (2026-11-23, M21-11; schema
  5, no bump: a file without the new keys reads as before).* From the
  M21-09 findings (`lab/addon/README.md`, "The [verify] notes against the
  launch-build list and the field guide") and the owner's in-game check of
  2026-11-23. Every new read is **[verify]** until a capture shows it ran.
  - `macros`: the account's macro slots come from
    `Constants.MacroConsts.MAX_ACCOUNT_MACROS` first, then the global
    `MAX_ACCOUNT_MACROS`, then the addon's own 120, each taken only as a
    whole number of at least 1; `account_slots_from` is `"MacroConsts"`,
    `"MAX_ACCOUNT_MACROS"` or `"fallback"`.
  - The crew book's scoreboard probe takes `GetBattlefieldScore`'s first
    and sixth values as the name and the side only when the first is not
    nil (tested with `type`, never compared): at 71037 the 12.0.1
    deprecation wrapper answers a row `C_PvP.GetScoreInfo` does not have
    with a nil name and side 0, so a `first_side` of 0 with no name was not
    evidence of a side.
  - `bindings` no longer asks for `ACCOUNT_BINDINGS` and
    `CHARACTER_BINDINGS`, which no file of the 71037 UI source defines and
    which were never numbers; it records `binding_sets`, the client's
    `Enum.BindingSet`, member name to number (Default 0, Account 1,
    Character 2, Current 3 in the list at 70938), and `char show` names
    `binding_set` by it ("2 (the character's own bindings)").
  - `combatlog` reads the log's state with the documented
    `C_ChatInfo.IsLoggingCombat` (its first return) before
    `LoggingCombat()`, and Advanced Combat Logging from its second return
    before the `advancedCombatLogging` setting; `state_from`
    (`"IsLoggingCombat"` or `"LoggingCombat"`) and `advanced_from`
    (`"IsLoggingCombat"` or `"setting"`) name the source. `LoggingCombat`
    still does the switching. This is the one name of `C_ChatInfo` the
    addon reads; the table's sends stay refused (`tests/addon`).
  - `customization` no longer registers `BARBER_SHOP_SUCCESS`, which is
    not in the client's event list and never got an entry (70425 capture).
  - On Forever the slot other clients use for the realm in a unit's full
    name holds the character's second name (the owner's
    `UnitName("target")` gave `"Tay", "Soulrend"`; `GetPlayerInfoByGUID`
    gave the name `"Tay Soulrend"` and an empty realm), and both realm
    calls gave nothing on the owner's runs on 71037. So `identity` asks the
    second return of `UnitFullName("player")` only when neither realm call
    gives a realm, and keeps it as `second_name` with `second_name_from =
    "full_name"`, never as the realm (`realm_from = "full_name"` is no
    longer written; a file an earlier addon wrote keeps it, and `char show`
    says that value is probably the second name). The record then has no
    realm, so the section stays due for another gather and the logout pass
    asks the realm calls once more, as M20-16 does for any record without
    a realm. The crew book's home realm is `GetNormalizedRealmName()` only:
    a player the game names without a realm is skipped when it gives none,
    rather than keyed with the owner's second name, and counted (the book's
    `no_second`, one per read since the book was started, so reads, not
    players; a match record's `rows_unkeyed` for scoreboard rows, the
    player's own row left out), and `/wowlab crew` says how many reads only
    when there were some (fix round 1).
    The desk no longer takes an older record's `realm_from = "full_name"`
    value as the home realm for `crew scan-log`. **[verify]** with the
    owner's `/dump UnitFullName("player")` and `/dump
    GetNormalizedRealmName()` (M22-O1).

  The reader reads schema 1 to 4 files as before and refuses a schema it
  does not know. The desk uses the stored text: `char show` prints the
  character's name, realm and guild, the macro counts and when the file was
  written; the keymap views name a macro slot by the stored macro at its
  index; `macros check` judges "on no action bar" by matching each macro of
  `macros-cache.txt` to a stored one by name and body; `binds coach` picks
  the owner's casts in a combat log by the stored GUID. The real schema-5 capture is the owner's, taken after this
  merges; the reader is graded on constructed files until the capture of
  2026-11-30 (below). The capture
  tool replaces the owner's GUID as in every file and gives another
  player's GUID in the file (a crafter's in an item link) an invented one;
  macro text, binding commands, the guild and the times are kept as
  captured (ADR-0026, correction of 2026-11-20).

  *The owner's schema-5 capture (2026-11-30, Forever 1.60.1.71139; M20-15,
  M24-06).* The first real schema-5 files: the account `WowLab.lua`
  (`WowLabDB` and the crew book) and Sandgraal's `WowLabCharDB`, under
  `lab/core/tests/fixtures/macos-71139/forever/WTF/Account/LABACCOUNTA/`,
  graded by `parser/test_labaddon_schema_5_capture_m24_06.py`. The owner's
  session: the setup asked for one `#showtooltip` macro; the capture holds
  two account macros and nine character macros, ten of them `#showtooltip`,
  one of 250 characters, both kinds on bars; keys bound with
  character-specific bindings on; no bar addon; in a guild; a crafted Brown
  Linen Shirt worn; `/wowlab debug on`, `/reload`, a macro changed, an
  Arathi Basin fought (the crew book's last match, won), a normal logout,
  then a login and a normal logout, which wrote both files. Both read with
  no unknown key, and both round-trip byte for byte. Settled, on that build:
  - **`GetBinding`'s list.** 310 commands, 109 with a key. None with a key
    is a `MACRO`, `SPELL`, `ITEM` or `CLICK` command; one listed command is
    not a plain upper-case name and has no key (the record does not store
    the text of an unkeyed command). `Q`, `BUTTON3` and `E` are on
    `MULTIACTIONBAR1BUTTON1` to `3` in the live list. The character's
    `bindings-cache.wtf` (seen on the install, not committed) was last
    written on 2026-11-29, before the session, so it cannot speak for
    binds made in the setup; it already held those three lines, and no
    `SPELL`, `MACRO`, `ITEM` or `CLICK` line (its last change, from its
    `.old` copy, also seen on the install and not committed, bound
    `SHIFT-MOUSEWHEELUP` and `DOWN` to the bonus bar). That the keys the
    setup bound are these action buttons is inferred from the owner's
    account of the session, not shown by the files. Whether `GetBinding`
    lists a `SPELL`, `MACRO`, `ITEM` or `CLICK` command is still
    **[verify]**: a direct-bind check needs another session.
    Those three buttons' slots hold two spells and a macro if
    `MULTIACTIONBAR1` is slots 61 to 72, the guess `keymap.BAR_PAGES`
    makes (`MULTIACTIONBAR1BUTTON` → page 6) from `docs/GLOSSARY.md`,
    "Action slot" (button n of page p is slot (p − 1) × 12 + n)
    **[verify]**.
  - **Macro indices.** Account macros are 1 and 2, the character's 121 to
    129 (`first_character_index` 121, `account_slots_from`
    `"MacroConsts"`): consecutive from the first index of each scope, in
    the order of their names, which is the order the two
    `macros-cache.txt` files (seen on the install, not committed) list
    them in. That the client numbers them by name is inferred from one
    capture; whether case is ignored is **[verify]** (these names sort the
    same in plain ASCII order).
  - **Line breaks.** Every body ends in a line break (11 of 11), the
    one-line `/say` macro included. The account macro changed in the
    session (`/say hello` to `/say hello sucka!`, from the account
    `macros-cache.old` and `.txt` the logout after it wrote, seen on the
    install, not committed) is stored
    changed after the next login.
  - **Icons.** `icon` is not the icon `macros-cache.txt` (seen on the
    install, not committed) stores: the nine `#showtooltip` macros that
    cast a spell have the shown spell's icon
    number, where the cache has `134400` for each. The `/say` macro and a
    `#showtooltip` macro that casts nothing (a `/click`, whose cache icon
    is the text `INV_Misc_QuestionMark`) have `134400`. So `icon` is the
    icon the macro shows now (inferred).
  - **A plain macro's slot.** Slot 52 holds the `/say` macro: type
    `macro`, no subtype, id 1, the account macro at index 1. With no
    subtype the id is the macro index: confirmed for an account macro. A
    character macro (index 121 and up) with no subtype was not on a bar,
    so that case stays **[verify]**.
  - **A `#showtooltip` macro's slot.** Five macro slots have the subtype
    `spell` and the id of the spell the macro casts now, each named by the
    same file's spellbook (Bane of Agony 6217, Will of the Forsaken 7744,
    Health Funnel 3698, Fear 5782, Shoot 5019). This replaces, for 71139,
    the 70425 note above that a `#showtooltip` macro slot has no subtype:
    a `#showtooltip` macro that casts a known spell has one. Which macro
    the 70425 slot held is not known.
    *Amended 2026-12-01 (M25-28):* `macros check` no longer gives up on a
    record with such a slot. Subtyped macro slots are set aside; a macro on
    no slot that holds its index, whose body names (without case) a spell
    one of them shows, is "cannot judge" with the slots named; one that
    names none is "on no action bar", the finding saying it rests on that
    inference. When a set-aside slot's spell cannot be named (an `item`
    subtype, whose id is taken to be the item's **[verify]**, an id the
    spellbook record does not hold, or no spellbook record), every macro
    on no index slot is "cannot judge". A spellbook record whose probes say
    values were dropped still names the ids it holds. That the shown spell
    is always named in the macro's body is inferred from the capture
    **[verify]**.
  - **`identity`.** `guid`, `name` and `guild` (`"Booty Bay Cartel"`) are
    present. Both realm calls gave an empty string, so the record has no
    realm, and the full name's second part is kept as `second_name`
    (`"Rizzen"`), as M21-11 built it.
  - **A `Player-` GUID in a gear link.** Yes: 4 of 17 links end with their
    crafter's GUID, three with the owner's (Brown Linen Shirt among them),
    one with another player's. No `crafter_removed` is written.
  - **Debug.** Every probed section has its `probes`, every API ran with
    no error, and `issecretvalue` answered every call with no secret
    value. `debug = true` and `announced = 5` are written.
  - **`gathered`.** The last session's first pass gathered every section
    at login; `currencies`, `combatlog`, `spellbook`, `actionbars` and
    `identity` again later in it (the last about 14 minutes after the
    first pass). `macros` and `bindings` kept the first pass's record. No
    section was gathered at logout.
  - **`written_at`.** The logout write's time is the file's modification
    time to the minute. Whether it moves when the client is closed with
    Alt-F4 was not tried and stays **[verify]**.
- **Install** `wowlab addon install lab` / `wowlab addon remove lab`: copies
  the addon into `Interface/AddOns/WowLab/` through a `guard` transaction
  (client closed, snapshot first, undoable), filling the TOC's
  `## Interface:` from the discovered version by the patch-number rule
  (GLOSSARY, "Interface version"; L6). A later patch makes the installed TOC
  out of date and the client may stop loading it **[verify]**, so `wowlab
  doctor` reports the mismatch and re-running install fixes it. The addon
  ships one unsuffixed `WowLab.toc`, because Forever's preferred suffix is
  **[verify]** (`LAB_FORMATS.md` §3). `remove` deletes the code only;
  `WowLab.lua` SavedVariables stay (they are the captures), and the client
  does not delete them either **[verify]**.
- **Reader** `wowlab_core.labaddon`: reads `WowLab.lua` through `luadata`
  into Pydantic models, one per section, keyed by schema version; unknown
  keys are kept, not dropped (L4 spirit). CLI `wowlab char show [--json]`
  over the latest capture.
  Amended 2026-09-29 (M11-04), reader behaviour the bullets above left
  open: "the latest capture" is the character `WowLab.lua` with the newest
  modification time in the account, unless `--character` names one (the
  whole folder name, or `<realm folder>/<folder>`, as every other command).
  An unknown key is kept only when its name is a plain name
  (`[A-Za-z_][A-Za-z0-9_]*`, at most 64 characters) and its value holds no
  text anywhere (numbers, booleans, tables of them); otherwise the file is
  refused, and the message names the key path but never echoes a value
  (#97: text passes only in the fields the addon writes as text). A file
  that holds both a value and its `_absent` reason (`export`,
  `last_selected_config`) is refused. A section key missing from the file
  reads "not in the file": the addon's logout write did not run in a
  session that started with no WowLabCharDB (it creates only schema, probe
  and skip at ADDON_LOADED). It is neither nil inside a section nor absent
  with a reason. When an earlier table existed, the same failure instead
  leaves that earlier session's sections under the newer probe count, which
  one file cannot reveal. Also pinned (M11-04 reviews): only the key names
  the addon writes are fields (`schema_`, `list_`, `class_` in a file are
  unknown keys); every integer is bounded to ±2^53 (a Lua double's exact
  range), inside unknown keys too; absent reasons are printable ASCII; an
  empty `export` (written before M11-22) reads as "the client returned an
  empty string", never refused; a Legacy trait currency listed under several
  trees of one config counts once when the trees agree, and is not added up
  when they differ.
  *Amended 2026-09-29 (M11-27):* the file does not say which Legacy
  candidate is the Legacy system, so two candidates are never added
  together. When `talents.legacy.configs` holds exactly one config and it
  has figures, the headline is unchanged ("present, nothing spent, N points
  available (level L)"). Otherwise, when any config has figures, the
  headline names the count and the level once, then gives each config its
  own figures ("config 7: absent with a reason (see below)" for one without
  figures). The line under it then says the addon lists every trait config
  it did not rule out and that which one is the Legacy system is not
  recorded. `collections.appearances` registers no events, so its line
  says nothing about events. Only when the file holds `events_unregistered`
  there, a note says so (the list stays in `--json`). The three reason
  fields (`absent` at every level, `export_absent`,
  `last_selected_config_absent`) are clipped instead of refused. A reason
  longer than 1024 characters, or holding any byte outside printable ASCII
  (a long Lua error the addon stored), is taken as the bytes the file holds.
  If any byte is outside 0x20 to 0x7E, each such byte is shown as `\xHH`
  and each backslash as `\\`. The text is cut to at most 1024 characters,
  never inside an escape. Lengths are counted in bytes. Beside the field,
  the model and `--json` carry `<field>_clipped` =
  `{original_length, escaped, truncated}`, left out when nothing was done.
  A `_clipped` key inside a `WowLab.lua` is refused: only the reader writes
  one. An empty reason is still refused, and every other string limit is
  unchanged. Printable ASCII is still the only text that reaches the
  terminal or the JSON unescaped, and the file itself is never changed.
  *Amended 2026-09-29 (M11-32):* the line under the Legacy headline says
  how the addon found the configs: "the addon lists every trait config it
  found by type (except the types below) or by a client system id, less the
  active class talents when the client gave their id; which of these is the
  Legacy system is not recorded". This replaces both the M11-27 line and
  the ticket's proposed "except the active class talents and the types
  below" (changed in review on the conductor's authority), because the
  addon does less than that wording claims. It leaves the active class
  config out by id, whatever its type, but only when
  `C_ClassTalents.GetActiveConfigID` gave an id. `talents.legacy` does not
  record the id it left out (schema 3 does: the M13-05 amendment above). `talents.class` records the active class
  config as of its own gather, which may be a different moment, so a class
  config missing from the list proves nothing; one whose id is in the list
  shows the addon did not leave it out, a check the reader does not make
  yet. A config
  found through `C_Traits.GetConfigIDBySystemID` is not type-checked, so
  it may have one of the types the next line says were not searched. The
  line is used whenever `talents.legacy.configs` lists more than one
  config, including when every one is absent with a reason. With one
  config, the line still says the Legacy system is inferred by
  elimination; with none, it says "no candidate config listed". Every
  variant ends with the panel opener clause as computed.
  *Amended 2026-09-30 (M11-34):* two cases no capture has shown. (1) With
  one config listed, the reader compares its id with the one
  `talents.class` records (its config's id, present or absent with a
  reason). This is the id check the M11-32 amendment deferred, made for the
  one-config case only; the reader makes it in one place, and the headline
  and the line under it both use the answer. An id is compared only with an
  id: a missing id on either side is never a match. On a match, the M11-27
  one-config
  headline, which gave the lone listed config's figures as the candidate's,
  no longer applies: the figures are the class talents', so the headline
  reads "Legacy candidates: only the active class config listed (config N;
  its figures are under Class talents)" ("Class talents shows it absent with
  a reason" when that section's config is absent), with the level after it
  when the file records one. The line reads "the one config listed is the
  active class config (config N, as Class talents records it), which the
  addon did not leave out, so no config is inferred to be the Legacy
  system". When `talents.class` records no config id (not in the file,
  absent with a reason, or its config absent without an id), or the listed
  config has none, the M11-27 headline stays and only the line under it is
  qualified: "inferred by elimination" gains ", but Class talents records
  no config id, so the config listed may be the active class config" (or
  ", but the config listed has no id, so it may be the active class
  config") " (the addon leaves that out only when the client gave its
  id)". The several-config, no-config and different-id lines are
  unchanged: with a different id, the M11-27 headline and "inferred by
  elimination" stay. (2) The addon leaves `skipped_types` empty when it did
  not search by type at all (`C_Traits.GetConfigsByType` or
  `Enum.TraitConfigType` missing), and also when the search ran and the
  client's enum lists none of Invalid, Combat and Profession. A config
  found by type shows the search ran, and the line keeps "config types not
  searched: none recorded". Without one, it reads "none recorded, and no
  config was found by type, so the type search may not have run (the addon
  records none when C_Traits.GetConfigsByType or Enum.TraitConfigType is
  missing, or when the enum has none of Invalid, Combat and Profession)".
  No line these cases add is longer than the longest `char show` printed
  before (265 characters, the M11-32 several-config line). Every committed
  capture lists one config, found by type, that is not the class config,
  so its output is unchanged.
- **Capture** (owner): install; on each character log in, then log out or
  `/reload` (a crash writes nothing); on at least one character open the
  barber shop and close it without changing anything, then log out. Capture
  `WowLab.lua` in the account's `SavedVariables/` (holds `WowLabDB`) and in
  each character's `SavedVariables/` (holds `WowLabCharDB`) with
  `scripts/lab_capture.py`, plus, for sv-merge, a
  `## SavedVariablesPerCharacter` file from two characters that holds no
  other player's names (or `WowLab.lua` itself).

### 13.2 customization-sandbox (data-only)

- **Data** from `gamedata` for the flavor's full version string (ADR-0022):
  `ChrRaces`, `ChrModel`, `ChrRaceXChrModel` (race and body type to model;
  its `Sex` column is the body type, and one model can serve both),
  `ChrCustomizationOption`, `ChrCustomizationChoice`, `ChrCustomizationReq`,
  `ChrCustomizationReqChoice` (choice depends on choice),
  `ChrCustomizationElement` (how a choice is drawn),
  `ChrCustomizationCategory` (UI grouping; some druid-form categories carry
  a `SpellShapeshiftFormID`, but form options are not found by category: on
  1.60.1.70009 the Bear Form option sits in "Face", and the Bear Form,
  Aquatic Form and Moonkin Form categories hold no option), `ChrClasses`
  (which class ids the build has), and
  `ChrCustomizationConversion`, which maps the old appearance bytes (race,
  sex, legacy slot 1–5 for skin, face, hair style, hair colour and features,
  and the byte value, optionally keyed on the legacy skin byte) to a choice
  id. It is a conversion for characters stored in the old byte format, not
  alternate forms **[verify: when the client or server applies it]**.
  Alternate forms (the Worgen human form, the Dracthyr visage) are linked by
  `ChrRaces.UnalteredVisualCustomizationRaceID` and take their options from
  another race's model. Some options sit on models that no
  `ChrRaceXChrModel` row names. Those with `ChrModel.Sex` 3 are druid forms,
  warlock demons, a pet and dragonriding bodies, gated only by class and
  race masks **[verify]**. The others (Sex 0 or 1; on 70009 models 257–278,
  texture layout 203, most with the original races' display ids) look like
  the original pre-HD character models; what links them to a race is not in
  the recorded tables **[verify]**. The set is **[verify]** against the version's wago listing.
  Recorded as fixtures (ADR-0012). wago may not publish every Forever build
  (69977 was missing, breakage log); `BuildNotPublished` is reported, never
  worked around.
- **Model** `wowlab_core.looks`: per race and body type, the options, their
  choices and the requirements that gate them; a look is a named mapping of
  option to choice. A look is refused only for what the data decides: wrong
  race or body type for the option, a choice mapped to an option it does not
  belong to, a class mask that excludes the class, or a choice it depends on
  that the look sets to something else (a dependency on an option the look
  leaves unset is shown as undecided, since the client always holds some
  choice there; a dependency on an option's own requirement only decides
  whether the barber shop shows that option, and is shown as a condition
  **[verify]**). An unlock requirement (achievement,
  quest, item) is shown as "needs <unlock>", never refused. An imported look
  with a choice id the recorded build does not have is shown as "unknown to
  build <version> (possibly a hotfix)", not refused.
- **CLI** `wowlab looks races | options <race> | save <name> … | show | compare
  <a> <b> | import-char` (the character's choices as of its last recorded
  barber-shop visit, which is stale if it changed since then). Looks are JSON under the user data directory.
- **Page** `wowlab looks page [--out PATH]`: one self-contained HTML file
  (ADR-0027) to browse races and options and view saved looks.

*Amended 2026-09-28 (M11-06):* the looks CLI as built. `import-char` is
M11-04's. A look is `<user data>/wowlab/looks/<name>.json`, a `SavedLook`
(`wowlab_core.lookstore`): format 1, the build it was checked against when it
was saved, and the `Look`. Names follow the profile rule (a letter or digit,
then letters, digits, `.`, `_`, `-`; 64 at most) and are compared without
case. `save` refuses a taken name unless `--replace`, and refuses the folder
when it or a folder above it holds `.build.info` or `.flavor.info`. The build
is `--build`, else the flavor's version from discovery; only when no install
is found at all (no `--root`, no `$WOWLAB_WOW_ROOT`), it is the build the
looks were saved against, or else the one build whose customization tables
are all cached, and the output says which. `races` lists
`playable_races()`. `options <race> [--sex 0|1] [--class C]` lists
`options_for` per body type, each choice with the model's check of a look
that holds only that choice; findings every choice of an option shares are
shown once on the option. `save <name> --race R --sex S [--class C]
[--choice OPTION=CHOICE]…` runs the check: a look the tables refuse is not
written (exit 1), and notes ("needs <unlock>", "unknown to build <version>
(possibly a hotfix)", undecided dependencies) are shown and do not stop it.
A look without `--class` is not refused for a class-restricted choice,
including one whose ClassMask allows no class the build has; that choice is
noted as "no class in build <version> can use this", and any `--class` would
refuse it.
`show [NAME]` checks one look, or lists every look with its verdict and exits
1 after naming a damaged file. `compare <a> <b>` checks both against one
build and lists the options set to the same choice and those that differ.
Every data command takes `--json`.

*Amended 2026-09-28 (M11-07):* the page as built. `wowlab looks page [--out
PATH] [--build V]` picks the build as `show` with no name does (every saved
look's build counts) and writes one file, `<user data>/wowlab/pages/looks.html`
by default (`wowlab_core.lookspage`, ADR-0027). Its JSON block
(`LooksPageData` in `cli`) holds what the commands print, computed by the same
functions: the `races` list, one view per flagged playable race, body type and
class (none, then each `ChrClasses` id) with the options and findings
`options` gives (options stored once and referenced by index), every saved
look as `show NAME --build <that build>` reports it, the damaged files, and
the same caveats (the playable note, the exported-tables-only remark, where
class ids come from, what is refused and what is a note). Race and class are
not checked as a pair: every class is offered with every race, and each class
view says so **[verify]**. Paths on the page show the home directory as `~`.
The script only displays that data, with `textContent`; the CSP is
`default-src 'none'` with the one inline script and the one style allowed by
SHA-256, so the page fetches nothing. `--out` (or the default folder) is
refused before any work, and again before and after creating its folder, when
it or a folder above it holds `.build.info` or `.flavor.info`
(`lookstore.refuse_install`, which also refuses a path that cannot be
resolved), when it is inside the user data directory but outside `pages/`
(compared by NFC-normalized, case-folded text, and by file identity: the
folder's deepest existing folder against the path's existing folders, with
the folder's components that do not exist yet compared as folded text, so a
case, firmlink or Unicode spelling does not get in even before the folder
exists), when it would go into a `pages/` folder that is itself a link (a
symlink or junction), when it is within the `store`, `gamedata` or `looks`
folder by the same identity and text tests, even when that folder is a link
out of the user data directory or a dangling one (M11-17, 2026-09-28), when it
is a directory or not a regular file, and when it is an existing file that
does not begin with the page's own header (the doctype and the CSP meta tag):
exit 1, nothing written. While `pages/` is a link, a path inside the link's
target is refused too, however it is spelled, not only a path through the
link. An existing page there is replaced whole. Damaged
look files are listed on the page and named on stderr, and the command then
exits 1, as `show` does.

*Amended 2026-09-29 (M11-23):* `import-char` as built. `wowlab looks
import-char <name> [--character C] [--account A] [--class C] [--replace]
[--build V] [--json]` reads a character's `WowLab.lua` the same way as `char show`
(the newest by modification time unless `--character` names one; read only)
and turns its customization record into a look
(`labaddon.customization_import`): `race_id` is the race, `sex` (0 or 1) the body type, read as `ChrRaceXChrModel.Sex` (0 confirmed by the M11-23 capture, 1 **[verify]**), each option with a choice id one mapping. An option recorded
without a choice id is left out and named, and a record without a race or
`sex` (or with `sex` other than 0 or 1, an option listed twice, or more
than 256 choices) is not imported. A section absent with a reason gives the addon's reason, and a section
missing from the file gives "not in the file" (a reason the reader clipped
says so). When the file was picked as the newest, the error says so and
names `--character`. Both exit 1, write nothing
and ask for no tables. The look is checked and saved as `save` does it: a
refused look is not written (exit 1). The build is `--build`, else the
flavor's version. The record holds no class, so without `--class`
class-restricted choices are noted. Remarks say when the record was made,
by its own fields: "as of the last barber-shop open" (`recorded_at` "open"),
"as of the last applied barber-shop change" ("applied"), or "as of the last
barber-shop visit" (not recorded), next to `recorded_at`, the addon's
`as_of` and how many logins or reloads ago. They never call the look the
character's appearance now. They also say: a record left at "open" may miss
a change applied during that visit (M11-23 capture, **[verify]**); a paid
change that keeps the race is invisible; only the options the barber shop listed are recorded, for the model it showed, which can be fewer than the tables give that model (7 of 10 on the M11-23 capture); a choice depending on an unlisted option is undecided (the unlisted options are named); a missing `chr_model_id` means the body
type came from `sex`, and a `chr_model_id` that differs from the tables'
model for that race and body type is named; the recording client's build
when it differs from the checked build. A saved look now has `origin`
(`SavedLook`, additive, format stays 1): `typed` (`save`, and every file
written before it) or `imported`; an imported look also keeps
`recorded_client_build`, the recording client's full version (optional,
additive). Every command words an id the build lacks by origin: a typed id
as "is not in build <version>'s tables: check the id …" (as `save` did), an
imported one as "unknown to build <version> (possibly a hotfix)", or, when
the recording client was another build, "(recorded by client <build>, not
the build of these tables: the id may exist only in that build, or come
from a hotfix)"; only option and choice ids from the record get that
ending, not a requirement id the tables name.
`show`, `compare` and `page` of an imported look add a remark naming the
look: it holds the choices the addon had last recorded in the barber shop
before the import, and may miss a change applied during that visit
**[verify]** and any change since; plus the recording client's build.
`LookStore.save` refuses a look whose file would be over `MAX_LOOK_BYTES`,
the limit `read` applies, before creating anything. `char show` adds
"Recorded when the barber shop opened: a change applied during that visit
may not be in it [verify]." to a record with `recorded_at` "open".

*Amended 2026-11-09 (M13-80):* the class. A schema-4 record carries the
character's class in its `identity` section (M15-01), so without `--class`
`import-char` takes the look's class from `identity.class_id` and says so in
one remark ("The class is the one the lab-addon recorded for this character:
<name> (<id>)."), the class named from the build's `ChrClasses` as the class
line names it; that id is checked by the look against the build's
`ChrClasses` exactly as a typed `--class` id is. `--class` still wins when
given; when it names another class than the record's, one remark says so and
that `--class` is used. A record of schema 1 to 3 keeps the "holds no class"
remark unchanged; a schema-4 record whose class is absent says "The record
holds no class: <reason>." before the same advice. The identity is gathered
at every login, while the customization record can be carried from an
earlier session, so the two halves can describe different characters (one
deleted and re-created under the same name, say): when the identity's
`race_id` is not the customization record's, the recorded class is still
used and one remark says the two were recorded in different sessions and
the class may not be that of the character that made the look.
`LooksImportReport` gains `class_from` (`"--class"`, `"record"` or null),
the record's `recorded_class_id`, `recorded_class_file` and
`recorded_class_absent`, and `recorded_race_id` (the identity's race, beside
`record.race_id`). The text output is otherwise unchanged.

### 13.3 profiles

Named sets of the client's local UI files (not the whole UI: action-bar
contents and talents live on the server **[verify]** and are not in any
profile), on top of `snapshot` and `guard`. `wowlab profile save
<name> [--preset P | --subtree S…]` takes a snapshot restricted to the chosen
subtrees and labels it; `profile apply <name>` restores those subtrees
through `guard` (plan, prompt, undo), skipping file-map Edit `no` files as a
whole restore does (owner decision 2026-09-27); `profile list | show |
delete`. Presets are data, not flavor constants: `ui`: `Config.wtf`
(machine scope: it also holds graphics, sound, locale and the last account),
account and character `config-cache.wtf`, the account and character
edit-mode caches, `layout-local.txt`, `chat-cache.txt`. `bindings`: account
and character `bindings-cache.wtf` (a character file overrides the account
one) and `click-bindings-cache.txt`. `macros`: account and character
`macros-cache.txt` (action buttons may refer to macros by slot, so a restore
can change what a button runs **[verify]**). `addons`: `Interface/AddOns/`,
`AddOns.txt` (on Forever in the `<Realm>/<First>/` twin), and addon
SavedVariables except the lab-addon's own `WowLab.lua`. `profile apply`
lists every `*-cache*` file it writes as "the server may replace this at
your next login (synchronize* CVars; see `wowlab doctor`) **[verify]**", and
says the result is proven only by logging in.
Whether `apply` also removes files added since the profile was saved is
decided in the ticket and stated in the plan.

*Decided 2026-09-28 (M11-08), confirmed as owner decisions of 2026-09-28
after the PR #96 reviews:*

- **A profile covers every character folder it recorded** (owner decision
  a). A preset profile records every subtree it considered, present or not:
  each preset name joined to every account and character folder `layout`
  found at save time (both Forever shapes). Applying a profile therefore
  affects every character it recorded, not only the one being played; the
  help and the plan say so (owner decision 2026-09-28). A character folder
  created after a preset save is not a recorded subtree and is not touched.
  An explicit `--subtree` is a whole file or folder: files added anywhere
  under it since the save are deleted, including every file in a character
  folder created under it since, and the plan says so. A `--subtree`
  broader than one account folder (`WTF`, `WTF/Account`, `Interface`,
  `Fonts`) is refused with a pointer to `snap create` and `snap restore`.
- **`apply` removes files added since the profile was saved, and rolls back
  addon updates** (owner decision b). A regular file now under a recorded
  subtree that the profile does not hold is deleted through the same `guard`
  transaction that writes the saved bytes back, so `apply` returns each
  subtree to what was saved (a character `bindings-cache.wtf` created after a
  `bindings` save is believed to mean that character switched to
  character-specific key bindings **[verify]**; deleting it is meant to
  switch it back, and with `synchronizeBindings` on the server may write it
  again at login), and `wowlab undo` puts the deleted files back. With
  `addons`, apply returns `Interface/AddOns/` to the saved code: addons
  installed since are removed with their SavedVariables, and addons updated
  since go back to the saved version, which an addon manager will not know
  about. One apply deletes at most 2,000 files; above that it is refused
  with the count and a pointer to `snap restore` or a narrower profile
  (restated 2026-11-10, M16-23: the gate's directory listings are now
  memoized per transaction, but its write-ahead journal rewrites its whole
  record on every delete, so the cost grows with the square of the count:
  2,000 deletes take about 16 s CPU, 8,000 about 243 s and 20,000 about
  1,570 s on the development container; an incremental journal is the
  follow-up).
- **The lab-addon is always left alone** (owner decision c). The lab-addon's
  code (`Interface/AddOns/WowLab/`) and its SavedVariables (`WowLab.lua`) are
  never saved, restored or deleted by a profile; only `wowlab addon
  install|remove lab` changes them. This holds for presets and `--subtree`
  alike (the `[exclude]` table of the presets file; `WowLab.lua.bak` too).

Also left alone, and listed: file-map Edit `no` files (never written or
deleted, as in a whole `snap restore`), anything added that is not a regular
file, and any path the gate will not write or delete (an executable, changed,
removed or added): the rest of the apply goes ahead. *Note, 2026-10-17
(M13-28):* under `Interface/AddOns/`, an executable added since the save is
skipped by its own file-map row (`addon-executable`, Edit `no`) and listed
under "skipped" with action `delete`, before the gate is asked; a changed or
removed one is still listed as left alone with the gate's reason. The
sentence above still holds for executables outside `AddOns/`. When the gate refuses
the whole restore and `profiles` compares entries with the disk itself, it
reads through no link: every folder from the flavor folder down is checked
with `lstat`, a file is opened with `O_NOFOLLOW` and must be a regular file
by `fstat`, and an entry behind a symlinked or junctioned folder is not read
and is listed as left alone (fix round 2, 2026-09-28). On POSIX that walk
goes by directory descriptor from the install root, each folder checked and
then opened relative to the one before with `O_NOFOLLOW`, so a folder
swapped for a link between the check and the open is never read through;
Windows, where `os.open` takes no `dir_fd`, keeps the `lstat` walk and the
junction check (M11-12, 2026-09-28). `profile save` and `profile show` note
each saved subtree root that is itself a symlink or junction ("<path> is a
link; this profile holds the link, not what is behind it"), in human and
`--json` output; a root reached through a linked folder (`WTF` itself a
link) is refused by the snapshot, so nothing is saved (M11-12, 2026-09-28).
On POSIX a real file whose name holds `:` or `\` always counts as changed in
that fallback comparison, which does not read it. This is harmless, because
the gate never writes or deletes such a name either: `profile apply` leaves
the file alone and lists it with the gate's reason, and applies the rest of
the profile. The cost is that a changed or removed file with such a name is
not put back by `profile apply`, and a whole `snap restore` of a snapshot
holding one is refused outright, as before (M11-14, 2026-09-28).
Folders emptied by a
deletion stay, since the gate deletes files only. Every `*-cache*` file in
the plan is listed, a write with "the server may replace this at your next
login (synchronize* CVars; see `wowlab doctor`)" and a delete with "the
server may write this file again at your next login (…)"; a plan that
touches `macros-cache.txt` also warns that action buttons may point at a
macro by its place in the list **[verify]**.

Presets live in `wowlab_core/profile_presets.toml`. A profile is a snapshot
whose manifest carries `purpose: "profile"` (§6.9, amended 2026-09-28) and whose
label is `profile:<name>` (optionally ` presets=<p>,…`); names are unique in
the store. `wowlab snap create -m` refuses labels starting with `profile:` or
`deleted-profile:` (exit 2). `profile delete` relabels the snapshot
`deleted-profile:<name>`, and the snapshot stays (snapshots are immutable).
`profile apply` also takes `--dry-run`.

### 13.4 sv-merge

`wowlab sv merge <file> --from <character|snapshot> --into <character>
[--key PATH…]`: a three-way structural merge of one SavedVariables document
with `luadata` (base: the same file in a snapshot that holds it for both
sides, i.e. `--from snapshot`; for two different characters there is no
common ancestor, so the merge is two-way: any key whose values differ is a
conflict, keys present on only one side are listed, and `--key` subtrees are
copied as a whole; ours: the target; theirs: the source), by key path. The
file's scope comes from `layout` (account or character,
`docs/LAB_FILE_MAP.md`). `--from/--into <character>` applies only to
per-character files (`## SavedVariablesPerCharacter`), and on Forever it
resolves to `<digits>/<First>-<Second>/SavedVariables/`, never to the
`<Realm>/<First>/` twin. For an account-wide file both characters share one
file, so a character-to-character merge is refused with that reason; the
account-wide case is `--from <snapshot>` (another machine or an earlier
state). Many addons keep per-character settings inside the account file,
keyed by a character string whose Forever spelling varies by addon
(GLOSSARY, "Second name"); copying between those keys is a `--key` copy
within one file, not a merge between files. A key missing from one side is
reported as "absent", not "deleted": many addons leave out values equal to
their defaults when the file is written **[verify]**, and the Lab cannot see
those defaults. A key changed on one
side is taken; changed on both sides the same way is taken once; changed
differently is a conflict, listed, never guessed, and nothing is written
unless `--take ours|theirs` resolves it. `--key` limits the merge to named
subtrees (copy one addon profile). Output goes through the serializer (the
document's own style) and is written by `guard`. The addon reads the
merged file at next login, may migrate it, and rewrites it at logout: the
merge is proven only after one login and logout, and a subtree taken from an
older addon version may be reset by the addon.

Before writing, `sv merge` checks the SavedVariables loader. The Forever beta
had a bug where SavedVariables were written but not loaded back
(https://github.com/nobewayo/ForeverSVFix, now reported fixed); if it
returns, the target addon loads defaults at the next login and saves them at
logout, overwriting the merge, which would look like an sv-merge bug.
`sv merge` reads the target character's `WowLab.lua` first and refuses with
exit 3 and a clear reason when `probe.lost` is true, or when two snapshots
of that file show `loads` not going up. `--force-loader-check` overrides the
refusal. With no capture of `WowLab.lua`, it warns and continues.

Graders come first (`M11-09T`), since it rewrites user data.

*Amended 2026-09-29, M11-09T conductor rulings:* the text above leaves
several choices open. The graders (`lab/core/tests/test_svmerge.py`) fix
them as follows, and M11-09 builds to them.

- **Three-way needs `--base SNAPSHOT`.** `--from <snapshot> --base
  <snapshot>` is the three-way merge: base is the file in the `--base`
  snapshot, theirs is the file in the `--from` snapshot, and ours is the
  target on disk. `--from` alone, whether it names a snapshot or a
  character, is the two-way merge. `--from` is either a snapshot id or a
  character folder; `--into <character>` is always required, because the
  loader check reads that character's `WowLab.lua`.
- **A copy within one file is `--key SRC=DST` with no `--from`.** `SRC` and
  `DST` are paths in `sv dump --path` syntax. `--key PATH` means the same
  path on both sides. In the two-way merge a `--key` subtree is copied
  whole. With `--base`, `--key` limits the three-way merge to that
  subtree: inside it the three-way rules apply, and changes outside it are
  neither taken nor listed as conflicts.
- **FILE is resolved like this.** A bare file name is looked up in the
  `--into` character's `SavedVariables/`, then in the account's. A path is
  taken as `sv dump` takes it (absolute, relative to the current folder,
  or relative to the flavor folder), and `layout` gives its scope. On
  Forever the `--into` character is the `<digits>/<First>-<Second>` folder,
  so the target path never lies in the `<Realm>/<First>/` twin. The graders
  cover this only indirectly.
- **Exit codes.**
  - 1: conflicts left unresolved. The report lists them and nothing is
    written.
  - 2: a character-to-character merge of an account-wide file (usage). The
    message says the file is account-wide.
  - 3: a refusal by the write gate or by the loader check.
- **Conflicts are leaves, keyed by Lua key.** Tables present on both sides
  are merged key by key. A conflict is a scalar, or a key holding a table on
  one side and a scalar on the other. Positional entries are keyed by their
  index (the Lua key they load as). On the M11-03 pair this gives 235
  conflicts, plus class-tree `nodes[53]` and `[54]` on one side only.
- **Keys on one side only.** Such a key is reported as `absent` with the
  side it is missing from, and it is never deleted from ours. In the
  two-way merge it is also never added. In the three-way merge a key theirs
  added (absent from base and ours) is a one-sided change and is taken.
  `--take ours|theirs` resolves conflicts, and resolved conflicts are still
  listed.
- **Paths are spelled as `wowlab sv dump` prints them:**
  `WowLabCharDB["probe"]["loads"]`, with `[n]` for a number key or a
  positional entry.
  *Amended 2026-09-29 (M11-25):* printed string keys are always
  double-quoted; `\a \b \t \n \v \f \r` are named escapes; other C0, DEL,
  C1 (as UTF-8 bytes), Unicode format and separator characters (as UTF-8
  bytes) and non-UTF-8 bytes print as three-digit `\ddd`; number steps are
  spelled as the file holds them; unknown escapes are refused (exit 2);
  whitespace inside brackets is Lua whitespace only; one grammar,
  `svmerge.parse_path`, serves `sv dump --path` and `sv merge --key`.
- **Output style.** Unchanged nodes keep their bytes and keys keep the
  target's order (the client writes in its own hash order; the Lab invents
  none). A taken number keeps its source text. Taken nodes are laid out in
  the target document's style (line endings, indentation, spacing).
- **Loader check.** "Two snapshots" are the two newest snapshots in the
  store that hold the `--into` character's `WowLab.lua`.
  - `loads` lower in the newer snapshot: refused.
  - `loads` equal: refused too, because a loader bug that persists makes
    every session write `loads = 1`, so snapshots read N, 1, 1, 1.
  - Exception: when the two snapshot entries of that file are
    byte-identical, the client did not write in between. The merge goes
    ahead with the note "no login between the two snapshots; the loader
    was not re-checked".
  - `loads` higher: passes.
  - `probe.lost = true`: refused.
  - No `WowLab.lua`: a warning, and the merge goes ahead.
  - *2026-09-29, M11-09 review ruling:* the file on disk is also compared
    with the newest snapshot that holds it. `loads` on disk strictly lower
    than that snapshot's: refused ("loads on disk (n) went down from the
    newest snapshot (m): the last session's SavedVariables did not load").
    Equal `loads` with other bytes passes with no note (the same session,
    the file edited after the snapshot); byte-identical passes. This
    catches a loader reset (N, then 1 on disk) whenever the newest snapshot
    holds N ≥ 2; a reset from a snapshot at 1 cannot be detected this way.
  - *2026-09-29, owner ruling for M11-24 (built in M11-24, as amended below):*
    - **`probe` stays ours.** When `WowLab.lua` itself is merged, the
      `probe` table of the `--into` file is kept whatever `--take` or
      `--key` says. It counts that character's logins, and copying it
      would make the next loader check read a counter the client never
      wrote. This supersedes the M11-09T grader that copies it, through new
      graders from a test-writer.
    - **Walk past identical snapshots.** When the two newest snapshots of
      the file are byte-identical, compare against the newest snapshot
      whose bytes differ from them, not against nothing. The "no login
      between the two snapshots" pass applies only when no older differing
      snapshot exists.
    - **A Lab write is not a loader failure.** A comparison that spans a
      committed guard write to that `WowLab.lua` (a `snap restore`, a
      profile apply, an earlier `sv merge`; the guard journal records each)
      is skipped. The merge prints the note "the Lab wrote WowLab.lua after
      that snapshot; the loader was not re-checked", instead of blaming the
      loader.
  - *2026-09-29, owner ruling amending "A Lab write is not a loader
    failure" (M11-24 security review; built in M11-24):* skipping hid real failures. Guard
    snapshots before it writes, so the comparison after a Lab write
    usually spans the next login too, and a loader failure in that session,
    or one that persists, passed. So a comparison that spans a committed
    guard write to that `WowLab.lua` is **compared from the state the write
    left**, never skipped. W is the latest such write in the span, and
    "after" is the hash the journal records for what W wrote.
    1. **No session since W.** If the newer side of the comparison (the
       disk, or a snapshot) is byte-identical to W's `after`, the client
       has not written since. The merge passes with the note "the Lab wrote
       WowLab.lua after that snapshot; the loader was not re-checked".
    2. **A session since W.** Otherwise the older side becomes W's result:
       the store object whose hash is W's `after`. Its `probe.loads` is
       compared with the newer side under the normal rules (lower: refused;
       equal: refused unless byte-identical; higher: passes). Every Lab
       write to `WowLab.lua` (`snap restore`, profile apply, `sv merge`)
       keeps the bytes it wrote as a store object, so this object exists
       for any write made after M11-24.
    3. **W's result cannot be read** (the object is missing, damaged or
       unparseable, or the write predates this rule): refused, naming the
       journal record, and `--force-loader-check` overrides. Never skipped.
    - A journal record or snapshot dated later than the current time is
      ignored for this check, with a note naming it: a clock that ran ahead
      must not turn the check off.
    - The graders for this amendment come from a test-writer (M11-24T2).
      The M11-24 implementation is not merged until they pass.
    - *Conductor rulings within the amendment, 2026-09-29 (M11-24T2, as
      built in #136):*
      - **Profile apply** never writes `WowLab.lua`: profiles leave out the
        lab-addon's SavedVariables (§13.3), so the "profile apply" in the
        lists above names no real case.
      - **Rule 1 is checked first.** It wins over rule 3: identical bytes
        prove no session ran, so a missing or damaged object does not refuse
        then.
      - **A rule-2 pass** prints no rule-1 note, since the loader was
        re-checked. Rule-1 notes print only when the whole check passes.
      - **Where the result comes from.** `snap restore` and undo write from
        snapshot objects that already exist; `sv merge` stores what it wrote
        with `SnapshotStore.put_object` inside the guard transaction, before
        the write.
      - **gc keeps them.** `snap gc` keeps every `after` a committed journal
        record names. M11-31 narrows this to what the check can need.
    - *Amended 2026-09-30 (M11-31, graded by M11-31T, with the conductor
      ruling on M11-31T of 2026-09-29):* `snap gc` keeps a journal-named
      object only when it is the `after` of a committed write to a
      character's `WowLab.lua`: every such write, not only the latest,
      since the check compares any character's file and walks back over
      older spans. The kept set is decided from the journal record's
      `path` alone (gc takes no install and reads none) by one rule: seven
      parts, `WTF/Account/<account>/<realm or digits>/<character>/SavedVariables/WowLab.lua`,
      with `WTF`, `Account`, `SavedVariables` and `WowLab.lua` compared
      case-folded, since the journal records the spelling on disk, and the
      path split no further than seven separators. That set is a superset
      of what the check's `_character_sv` can return for a character's own
      lab file, which is the safe direction: it also keeps the `after` of
      a few writes the check never reads from (to a path whose realm or
      character folder is named `SavedVariables`, or that has an empty or
      `..` part, and a write whose `before` equals its `after`), which
      costs only space. Every
      other `after` (the account-wide `WowLab.lua`, a `WowLab.lua.bak`,
      any other file a `snap restore` or profile apply wrote from a
      snapshot since deleted) is collected like any object no snapshot
      refers to, through the same link-safe removal (§6.9, M11-15).
      `snap gc --help` says what is kept. `put_object` raises any
      `OSError` on the way (a directory planted at the object's path, for
      one) as `SnapshotError`, naming the object's path and what is in its
      place, so `sv merge` stops with "cannot keep the merged … in the
      snapshot store (…); nothing was written".
  - `--force-loader-check` overrides every refusal.
- **`--json` is required** (§6.11). It prints `SvMergeReport`, holding at
  least `mode` (`two-way` or `three-way`), `conflicts`, `absent` (with
  `missing_from`), `taken`, `written` and `notes`. The report is printed
  when conflicts stop the write, too.
- **The library entry point** is
  `wowlab_core.svmerge.merge(ours, theirs, *, base=None, keys=(),
  take=None)`. It works on `luadata` documents, reads and writes nothing,
  and returns the merged document with its `conflicts`, `taken` and
  `absent` lists.

*Amended 2026-11-04 (M16-12; owner decision of 2026-10-21 on Q8,
`docs/handoffs/outside-evaluation-2026-10.md`, "Owner decisions"; §18.1
item 3):* two of the M11-09T rulings above change, and two disclosures are
added. The M11-09T graders that encoded the old rulings are amended in the
same change.

- **An array part is one value.** The keys 1..n of a table, where n is the
  largest border on any side (ours, theirs, base: the keys 1..n all
  present, whether written positionally or as `[k] =`), are compared as
  one list, by the rules a scalar has. Keys inside list entries are part
  of the list; to merge the entries at one position on both sides, name
  it with `--key …[n]` (a position, not a record: positions can differ
  between characters, so check with `sv dump` first). Two-way, a
  list that differs is one conflict at the table's path; three-way, a list
  changed on one side only is that side's, and changed differently on both
  is one conflict. Two lists that differ never print the same text: when
  their counts match, the conflict says how many entries differ
  (`list (9 entries, 3 differ)`). A list counts only its real entries and
  names a gap (`list (2 entries, a gap at [2])`). `--take theirs` takes the whole list:
  the table then holds exactly theirs' keys 1..n, nothing is merged index
  by index, and a source entry after a gap inside 1..n is written as
  `[k] =`, never renumbered. Keys past every side's border (a sparse
  source's entries after a gap that no side's list reaches) are merged as
  keys. This supersedes "positional entries are keyed by their index" for
  conflicts; paths still spell positional entries `[n]`. The other keys of
  a table are merged key by key as before. On the M11-03 pair the
  conflicts are now the lists that differ and the leaves outside them (12
  in all); the class tree's 52 against 54 nodes sit inside the one-entry
  list at `…["class"]["config"]["trees"]`, which is one conflict, so
  `nodes[53]` and `[54]` are no longer listed as absent.
- **`--key X` merges inside `X`.** Two-way, `--key X` (and `--key
  SRC=DST`) runs the normal two-way merge inside the subtree: differing
  leaves and lists are conflicts, a key on one side only is absent and
  kept. A destination the target does not hold at all, or holds as an
  empty table `{}`, when the source's value is a table, is copied whole,
  since that removes and overrides nothing (conductor's ruling,
  2026-11-05; so a per-character key copied into an account file still
  works). A source that is not a table over `{}` is a conflict. Three-way is unchanged.
- **`--key X --replace`** is the old wholesale copy: theirs' subtree is
  placed whole. `--replace` needs a `--key` and takes no `--base` (exit 2
  for either). The library takes it as `merge(…, replace=True)`.
- **Every removal is listed.** `MergeResult.removed` and the report's
  `removed` (with `path`, the target's `value`, and `entries`) list what
  the merge removes from the target: a list taken from theirs that drops
  or changes any of ours' entries, listed once at the list's path with
  `entries` holding ours' and theirs' counts (the plan prints
  `BarCharDB["tracked"]  list replaced, 3 entries -> 2 (was {…})`;
  appending to a list removes nothing); keys under a table that theirs'
  value replaces; and keys a `--replace` copy lacks. A key is listed at
  the highest key that goes; the keys under it go with it. A key outside a
  list that is on one side only is never deleted. The plan prints them
  before the prompt, under "N entries or settings removed from the
  target". The report also gains `replace`. Both fields are additive to
  `--json`.
- **The notes print before the prompt.** The loader check's notes, and the
  others the run collected, print with the plan before `Write the merge?
  [y/N]`, and are not printed again after it.

### 13.5 Order

```
M10-13, M10-14, M10-18 ── M10-15 Wave 1 review ── M11
M11-01 addon + lint ── M11-02 addon install ── M11-03 owner capture ─┬─ M11-04 labaddon reader + char show
   (critical path)                                                   └─ M11-09T → M11-09 sv-merge
M11-05 customization tables + looks model ── M11-06 looks CLI ── M11-07 looks page
M11-08 profiles
                                                                        all ── M11-10 wave review
```

Wave 1 closes first (§11). M11-01 → M11-02 → M11-03 is the critical path:
it is dispatched first once Wave 1 closes, because the owner's capture
(M11-03) resolves most of §13.1's **[verify]** items and M11-04 (which
also carries `looks import-char`, moved from M11-06 on 2026-09-28) and
M11-09T/M11-09 wait on it. M11-05 and M11-08 run
alongside it. M11-02, M11-04, M11-06 and M11-08 add CLI commands, so they
depend on M10-14.

M11-01 and M11-05 are the only M11 tickets that may run in parallel with
the end of Wave 1: once M10-15's handoff is written and this plan has
merged, they can start while any remaining Wave 1 fix finishes. It is safe
because they add new files only (`lab/addon/WowLab/`, and recorded wago
tables plus a new `wowlab_core.looks` module) and touch no CLI command,
`luadata`, `guard` or other Wave 1 module, so they cannot collide with a
Wave 1 fix.

## 14. Wave 3 (M12): db2lake, char-planner (talents first), alt-dashboard

Owner pick, 2026-09-29 (ADR-0024): **db2lake**, **char-planner with talents
first**, and **alt-dashboard**. Decision: ADR-0028 (Accepted by the owner, 2026-09-30). Every other
choice below is the conductor's proposal, with a default, and §14.5 lists the
ones the owner may want to overrule when reviewing this PR. L1–L8 apply to
every ticket. Nothing here writes into an install: all three are data-only,
like the customization sandbox (§13.2).

### 14.1 What the tables and the captures show (2026-09-29)

Checked by hand with `wowlab db2 head` (one request per table, the polite
client, nothing from a test) against build 1.60.1.70058, which is the owner's
installed build, is listed by wago.tools, and is the build of the
`macos-70058` capture. The tables went into the owner's cache, not into
fixtures.

- **The talent tables exist and are small.** `TraitTree` 17 rows (533 bytes),
  `TraitNode` 558 rows (15,719), `TraitNodeEntry` 655 (13,154),
  `TraitDefinition` 654 (14,907), `TraitNodeXTraitNodeEntry` 561 (14,046),
  `TraitEdge` 96 (2,453), `TraitCond` 172 (8,965), `TraitCurrency` (147),
  `TraitTreeXTraitCurrency` (259). Together under 100 KB, so a whole
  talent dataset fits the repository's 512 KB file limit many times over.
- **Names need spell tables.** `TraitDefinition.SpellID` names the spell;
  `SpellName` (`ID`, `Name_lang`) has 31,716 rows, 832,295 bytes (254,495
  gzipped). `SpellMisc` is 3.0 MB. `CurrencyTypes`, `SkillLine` and
  `ChrSpecialization` exist at this build (the dashboard's name lookups).
- **Some tables the retail client has are not there.** `TraitSubTree`,
  `TraitTreeLoadout`, `TraitTreeLoadoutEntry` and a made-up table name all
  answered `HTTP 400` at this listed build. `gamedata` reports the bare URL
  and `HTTP 400` (M12-02). A table is not "not found" (404) here; the answer
  for an unknown table is 400.
- **Forever has 17 trees.** `TraitSystemID` is 10 for nine trees (1066, 1083,
  1091, 1100, 1111, 1112, 1114, 1116, 1117), 45 for four (1118, 1187, 1188,
  1189) and 0 for four (1058, 1081, 1082, 1089). What each system id means
  is **[verify]** except where a capture says so: the `macos-70058`
  capture's class config (type 4) has one tree, 1116, system 10,
  52 nodes, one node with an active rank, tree currency 3820 (quantity 0,
  maximum 4, spent 4) and a 36-character export string; its one Legacy
  candidate (type 3, found by type) has four trees, 1118 with
  no nodes and 1187 to 1189 with nine each, all at rank 0, all system 45.
  Those four are exactly the four system-45 trees in `TraitTree`, and 1116 is
  in the table as system 10, so the addon's records join to wago's tables.
  Whether system 45 is *the* Legacy system stays **[verify]** (the addon does
  not record which candidate is Legacy). `TraitCurrency.SourcedMax` for 3820
  is 51; what that number caps is **[verify]**.
- **The unnamed columns are a WoWDBDefs gap.** `TraitTree` carries
  `Field_10_0_0_45697_006` and `_007`: wago names what WoWDBDefs knows and
  numbers the rest (`docs/DATA_SOURCES.md`). Types are not in the CSV at all.
- **`looks` has its own coercion.** `wowlab_core.looks` turns cell text into
  numbers row by row (`_Row.number`). db2lake's typed rows are what a second
  consumer should use; moving `looks` onto them is not part of this wave.

*Amended 2026-09-30 (M12-02):* `gamedata` no longer reports the bare URL
and `HTTP 400`. A `400` from the table endpoint is `TableNotPublished` when
the builds listing lists the build, with a message that names the status and
the URL and says the table may not exist in this game version, and
`BuildNotPublished` when it does not, as a `404` is. The status alone
decides (the body is not read); a `400` is never retried and never cached.
The committed listing that lists 1.60.1.70058 is
`wago/builds.2026-09-30.json.gz`.

### 14.2 db2lake

Decision: ADR-0028. The design, so tickets can be graded:

- **Module** `wowlab_core.db2lake`, new; `gamedata` stays the only network
  client. A `Lake` is opened for one full build string and reads tables
  through `GameData.table` (so L5 and the cache location rules already hold).
- **Database.** One SQLite file per build,
  `<user data>/wowlab/db2lake/<build>.sqlite`, refused inside an install (the
  same check `gamedata` makes). A table is loaded on demand, in one
  transaction, from its cached CSV; `_lake_tables` records the table name,
  the CSV's SHA-256 (from the sidecar) and the row count. A loaded table is
  never replaced; a second load is a no-op; a source whose hash differs is an
  error that cites L5. The file is derived: deleting it loses nothing.
- **Types.** Inferred per column as ADR-0028 says (canonical integer, other
  finite number, else text; an empty cell is NULL in a numeric column and the
  empty string in a text column). Names are wago's, unchanged, placeholder
  names included. A header with a repeated name is `MalformedTable`.
- **Rows API.** `Lake.rows(name)` yields dicts of `int | float | str | None`;
  `Lake.schema(name)` gives columns, inferred types and row count. This is
  the read path the talent model uses.
- **Cross-build.** `Lake.attach(build)` attaches another build's file
  read-only under the alias `b<build digits>`; a join across builds is plain
  SQL. The schema output shows each column's type so a build-to-build type
  change is visible.
- **CLI** `wowlab db2 tables [--build V]` (tables the cache holds and whether
  each is loaded), `db2 schema TABLE`, `db2 sql "SELECT …" [--build V]
  [--attach V …] [--max-rows N] [--timeout S] [--offline] [--json]`, and
  `db2 repl` (reads statements from a terminal or a pipe). A table the query
  names but the lake lacks is fetched and loaded once, unless `--offline`,
  and the output says so; the name is checked against `gamedata`'s key rule
  before any request.
- **SQL safety** (the part that needs adversarial review): one statement,
  which must begin with `SELECT`, `WITH` or `VALUES` after comments (so
  `VACUUM INTO 'file'`, which writes a file even from a read-only
  connection, `PRAGMA`, `ATTACH`, `CREATE`, `INSERT` and the rest are
  refused by name); a read-only connection; an authorizer as the second
  layer; extension loading off; `temp_store` in memory; an operation budget
  and a wall-clock deadline (a progress handler); a row cap with truncation
  flagged. Text output goes through the CLI's escaping (M11-30), since game
  strings carry client markup and can carry control characters.

*Amended 2026-09-29:* §6.6's "column typing arrives with whichever wave needs
it (it requires WoWDBDefs)" is replaced, if ADR-0028 is accepted, by this
section: Wave 3 types by inference; WoWDBDefs waits for foreign keys.

*Amended 2026-09-30 (M12-03, what the code settled; ADR-0028 unchanged):*

- **SQLite.** The standard library's `sqlite3`, version 3.37 or later
  (checked on first connection; the bundled one here is 3.49.1), because the
  tables are `STRICT`: a value of the wrong type is an error, so SQLite is a
  second line behind the inference, never a silently mixed column. Also used:
  URI filenames (`mode=ro` for an attached build), the table-valued
  `pragma_table_info` for `schema`, and Python 3.12's `Connection.setconfig`.
  At most 10 builds attach at once (SQLite's default limit).
- **The connection** (security review, 2026-09-30). `query_only` alone does
  not stop a statement opening a file: `ATTACH` creates its file and
  `VACUUM INTO` creates its target before failing. So the lake's connection
  has an authorizer that refuses every `ATTACH` (which is also how
  `VACUUM INTO` opens its file), `DETACH` and `PRAGMA` except the statement
  the module itself is issuing at that moment (`Lake.attach`'s own
  `ATTACH`, `_writing`'s `query_only`), with `table_info` open to all; the
  statement cache is off, so every execution is authorized afresh.
  `query_only` stays on outside a write, as a second layer. A lake file may
  have been planted: triggers and views are switched off on the connection,
  the schema is untrusted (`TRUSTED_SCHEMA` off), `DEFENSIVE` is on and the
  two-argument `fts3_tokenizer` is off. SQLite writes a database and its
  journal in place, so the file (resolved once, and connected to by that
  resolved path) is refused when it has a second hard link, and so is a
  `-journal`, `-wal` or `-shm` beside it that is a hard link or a symlink, at
  connection, before every operation (a read can roll back a hot journal)
  and before every write; an attach target likewise. A progress handler runs
  every 10,000 SQLite steps: Ctrl-C stops any statement (`KeyboardInterrupt`),
  and `Lake.query` stops at a deadline (300 s by default, wall clock from the
  call) or an operation budget (`QueryStopped`).
- **A file the lake did not write** is refused and never written into: an
  empty file gets the metadata tables; any other must hold exactly the two
  metadata tables as this module creates them (their `CREATE` text is
  compared), one `STRICT` table per `_lake_tables` row, and nothing else (no
  view, trigger, index or other table). The messages say what is known:
  damaged or not a database (delete it, it is derived), busy (another process
  is writing it), or refused (the authorizer), naming the file concerned.
- **The rule as coded.** An INTEGER cell is `-?(0|[1-9][0-9]*)` in ASCII
  digits, within signed 64 bits. `-0` fits the ADR's words (an optional minus,
  then `0`) and reads as `0`. "Another finite decimal number" is the same
  integer part with an optional `.digits` fraction, finite as a double:
  decimal notation only, which is what wago writes in every recording
  (fixed-point, up to 11 decimals, trailing zeros stripped). So `007`, `00.5`,
  `+1`, a space, `.5`, `5.`, `1e5`, `inf`, `1_000` and non-ASCII digits are
  text, and one such cell makes its column TEXT, where the numbers keep their
  text. An integer outside 64 bits is a finite decimal number, so its column
  is REAL and the value is the nearest double (exact to 2^53). SQLite stores
  `-0.0` in a REAL column as `0.0`. A column is typed over every row of the
  build's table.
- **An all-empty column** is TEXT and keeps its empty strings: the owner's
  ruling of 2026-09-30 (recorded against ADR-0028 in `docs/DECISIONS.md`),
  where the ADR's words read literally gave INTEGER with NULLs. In the
  recordings there are 20 such columns in 9 recordings of 6 tables, every one
  a `_lang` or other string column (`TraitTree.TitleText_lang`,
  `TraitDefinition.OverrideSubtext_lang` and `OverrideDescription_lang`,
  ChrClasses, ChrRaces, and the ChrSpecialization and SkillLine subsets). A
  column with any non-empty cell is typed as before:
  `TraitDefinition.OverrideName_lang` holds one cell, `16972`, beside 653
  empty ones, so it is INTEGER and its empty cells are NULL (the ADR's
  Consequences).
- **Metadata.** `_lake_tables (name, sha256, row_count)`; `name` compares
  without ASCII case, as SQLite's names do, so `traittree` after `TraitTree`
  is refused, not fetched. `_lake_meta` records the format (1) and the build;
  a file recording another build is refused, opened or attached. Table names
  beginning `_lake_` or `sqlite_` are refused, as is any name `gamedata`'s key
  rule refuses, before anything is asked.
- **The hash.** The SHA-256 recorded is of the bytes loaded, hashed as they
  are read. A cached CSV whose sidecar gives another SHA-256 is not loaded
  (`SourceChanged`, citing L5). `load` on a loaded table hashes the cached CSV
  again: the same, a no-op; different, `SourceChanged`. `rows` and `schema`
  compare once per `Lake` object. If the cache no longer holds the CSV, the
  lake keeps the table and nothing is refetched.
- **Batches and bounds.** Two streaming passes: the first infers the types
  and hashes; the second, inside one `BEGIN IMMEDIATE` transaction, inserts in
  batches and hashes again, and a file that changed between them is refused
  and rolled back. A batch is cut at 5,000 rows (`BATCH_ROWS`), 50,000 cells
  (so a 2,000-column table takes 25 rows) or 4 MiB of CSV, whichever comes
  first. One record (all its physical lines) may be at most 1 MiB
  (`MAX_RECORD_BYTES`), refused before it is decoded; the longest record in
  the recordings is under 2 KB. A header wider than SQLite's column limit
  (2,000) is `MalformedTable` before any per-name check, and repeated names
  are found in linear time. Measured on the owner's M1 (shared with other
  work): a constructed 200,000-row, 10-column CSV (13.3 MB) loads in 1.2 to
  1.8 CPU s; Python's peak allocation during a load is about 2.4 MB, the same
  for a 2.5 MB and a 13.3 MB file, about 0.7 MB for a 2,000-column table and
  about 4.4 MB for 20 KB rows, whatever the row count (SQLite's page cache,
  2 MB by default, is apart).
- **Rows** come back in CSV order: ordered by the row id, under whichever of
  `rowid`, `_rowid_` and `oid` no column shadows. `Lake.query(sql,
  parameters)` runs SQL the library writes, on the connection that holds the
  attachments, under the authorizer, `query_only` and a budget; it is not the
  owner's SQL surface, which M12-04 builds with its own guards.
- **The file** is created by `load`, `rows`, `schema`, `attach` and `query`
  (holding only the metadata until a table is loaded); `tables` never
  creates it.

### 14.3 char-planner, talents first

Class talents only. Legacy talents wait for a level-25+ capture (the owner's
level-25+ characters come after the beta, decision of 2026-09-29); gear, item
levels and SimulationCraft export are a later wave. A plan is data: nothing here reaches the game, and the client keeps
talents on the server, so the owner applies a plan in the game (a loadout
string, once encoding is possible, §14.5 D6).

- **Tables.** `TraitTree` (trees and systems) → `TraitNode` (`TraitTreeID`,
  `PosX`, `PosY`, `Type`, `Flags`) → `TraitNodeXTraitNodeEntry` (`TraitNodeID`,
  `TraitNodeEntryID`, `_Index`) → `TraitNodeEntry` (`TraitDefinitionID`,
  `MaxRanks`, `NodeEntryType`) → `TraitDefinition` (`SpellID`, the
  `Override*_lang` texts) → `SpellName` (`Name_lang`); `TraitEdge`
  (`LeftTraitNodeID`, `RightTraitNodeID`, `Type`); `TraitCond` (`CondType`,
  `TraitTreeID`, `SpentAmountRequired`, `TraitNodeGroupID`, `TraitCurrencyID`,
  `RequiredLevel`, …); `TraitCurrency` and `TraitTreeXTraitCurrency` (the
  point pools). The meaning of every enum column above is community
  documentation and **[verify]**. A node with several entries is a choice
  node (entry type **[verify]**).
- **Which class a tree belongs to** is not a `TraitTree` column in the
  recording. The model labels a tree by id, system and its root nodes' names,
  and by class only where the capture says so (`spec.id` →
  `ChrSpecialization.ClassID`, both real: 1490 in the capture). A tree to
  class map is **[verify]** and is found in M12-05 or left out.
- **Model** `wowlab_core.talents`, new: `TalentTree`, `Node`, `Entry`,
  `Edge`, `Plan` (a name, a tree, the build it was checked against, and per
  node a rank and the chosen entry) and `check(plan)`, on the `looks`
  principle (§13.2): **refuse only what the tables decide** (an unknown node
  or entry, a rank above the entry's `MaxRanks`, an entry that is not on the
  node, more points spent than the tree currency's `SourcedMax` allows);
  **note the rest** (a node with no purchased neighbour along an edge, an
  unmet `TraitCond` gate, a `RequiredLevel`, more points than the character
  currently holds), each note saying what is unverified. An imported plan
  with an id the recorded build lacks is "unknown to build V (possibly a
  hotfix)", not refused.
- **Import from a character.** `import-char` reads `talents.class` through
  the M11-04 reader: the tree, and per node `active_rank` (the committed
  rank; `ranks_purchased` and `current_rank` may include staged changes
  **[verify]**) and `active_entry`. A character whose class talents are
  absent gets the addon's reason (exit 1), as `looks import-char` does.
- **Loadout string.** `wowlab_core.talentstring` decodes the client's export
  string: the header (a serialization version, the spec id, a tree hash) and
  one field group per node in tree order, **[verify]** the layout on Forever.
  It is graded on the strings in the real captures, comparing the decoded
  ranks with the ranks recorded beside the string in the same file. The
  capture's string is 36 characters (216 bits); 8 + 16 + 128 header bits and
  52 node bits is 204, which fits and is a hypothesis to test, not a
  finding. Encoding needs the tree hash, which the Lab cannot compute; it
  waits for a capture that shows how (§14.5 D6).
- **CLI** `wowlab talents trees | tree ID | import-char NAME | save NAME … |
  show [NAME] | compare A B | decode STRING | page`, mirroring `looks`: plans
  are `<user data>/wowlab/talents/<name>.json` (`SavedPlan`, format 1, the
  build and the plan), names follow the profile rule, `save` refuses a taken
  name unless `--replace`, every data command takes `--json`.
- **Page** `wowlab talents page [--out PATH]`: one static HTML file
  (ADR-0027). Version 1 is read-only (§14.5 D3): the tree drawn from
  `PosX`/`PosY` and the edges, the character's recorded build and saved plans
  overlaid, a tooltip per node from the tables. Planning is done with `save
  --rank NODE=RANK`, so every rule stays in graded Python.

*Amended 2026-12-07 (M25-47, carrying M12-08):* the page is the Character
page's **Talents** panel in `wowlab ui`, not a static file, so there is no
`talents page` and no `--out`. Its command is `wowlab talents char
[--character C] [--account A] [--fetch] [--build V]` (`TalentsCharReport`):
the record's class tree from the build's tables (the `talents tree` layout,
`pos_x`/`pos_y` and the edges), the recorded ranks checked as a plan, the
recorded export string and whether it decodes, on the record's own nodes, to
the recorded spec, purchased ranks (`ranks_purchased`, else `active_rank`; a
node the string marks granted is left out) and chosen entries **[verify]**,
and the saved plans on the same tree checked
against the same build. It reads only: no plan is saved, and without
`--fetch` no table is downloaded (the panel's Show the talents runs it so;
its Download the talent tables button adds `--fetch`). The panel draws the
tree as SVG from those places, lists every talent as a button (the keyboard
and screen-reader path), shows a picked talent's tip (name, ranks, entries,
side tree and row, neighbours by name) and marks the talents a picked saved
plan ranks. Every word on it is the report's, set as text; the server's CSP
and the page's text-only rule stand in for the file's own CSP and escaping.

*Amended 2026-12-01 (M25-27, carrying M12-05; the model `wowlab_core.talents`):*
what the recorded tables of 1.60.1.70058 settled, and what stays **[verify]**.

- **Settled by the tables.** `load(lake)` reads the nine `Trait*` tables of
  the Tables bullet and `TraitNodeGroupXTraitNode` (the nodes of each node
  group, recorded at 1.60.1.70058 for this ticket) through `Lake.rows`, and
  `SpellName` for names: 17 trees, 558 nodes, 655 entries, 96 edges, 172
  `TraitCond` rows and 347 node groups (36 on tree 1116), every join closed (no node of an unknown tree, no entry a node names that
  `TraitNodeEntry` lacks, every edge between two nodes of one tree). Tree
  1116, the `macos-70058` capture's class config, has exactly the 52 node
  ids the capture records, and the one ranked node (105924, rank 4, entry
  130654) is under its `MaxRanks` of 5. Every edge joins two nodes of one
  tree. Node 110298 (tree 1188) is the one choice node, with five entries;
  node 104806 (tree 1083) has no entry at all. Ten trees draw on currency
  3820 (`SourcedMax` 51) and three (1187 to 1189) on 4225 (16); 1066, 1081,
  1083 and 1118 have no pool, and the model notes, rather than caps, points
  spent there. The capture spent 4 on one node at rank 4, which fits one
  point per rank.
- **No direct tree-to-class column.** No recorded table has a column that
  joins a tree to a class: `TraitTree` has no class or spec column
  (`TraitTreeID`, `FirstTraitNodeID` and `PlayerConditionID` are 0 on every
  row), `ChrClasses` and `ChrSpecialization` name no tree, and
  `TraitCond.SpecSetID` is 0 on every row. A cross-build join by spell
  through the classic `Talent` and `TalentTab` tables (recorded at
  1.60.1.70888) names one class per class tree (domain review of M25-27);
  it is **[verify]** and not used. A tree is labelled by id, system and the names of its
  top row (`TalentTree.label`, e.g. "tree 1116, system 10: Improved Life Tap,
  Suppression, …"); the class is said only where a capture says so (`spec.id`
  → `ChrSpecialization.ClassID`), which is the CLI's (M25-45).
- **The check.** Refusals: an unknown tree, node or entry, a node of another
  tree, an entry not on its node, a rank above the entry's `MaxRanks` (0 for
  a node with no entry), more points than the pool's `SourcedMax`. Notes, each
  carrying what is unverified: no purchased neighbour along a type-2 edge, an
  unpurchased neighbour along a type-3 edge, a prerequisite ranked below its
  `MaxRanks` (it may need to be fully ranked), an unmet gate (`gate_unmet`),
  a gate the check cannot read (`gate_unread`: a `CondType` other than 0, a
  group the tables do not list, a currency that is not the tree's), a
  `RequiredLevel`, more points than the character held at its last save
  (`points_held`), a ranked choice node with no entry chosen, a tree with no
  pool (or more than one), and a plan made against another build.
  `Plan.imported` (set by `plan_from_config`, which reads `active_rank` and
  `active_entry`) turns an id the build lacks into the note "unknown to
  build V (possibly a hotfix)", or, when the plan was made against another
  build, a note that says so; a plan made by hand with such an id is
  refused, as the Model bullet's refusal list says.
- **Gates.** Forever's class tree is three classic trees in one `C_Traits`
  tree. Of the 172 `TraitCond` rows, 170 name a node group
  (`TraitNodeGroupID`); 43478 and 50974 are zero in every column and ask
  nothing. A gate's group is the group whose points it *counts*, not the
  nodes it locks: on tree 1116 the six gated groups of each classic tree are
  nested tiers from the top row down (3, 6, 10, 13, 15 and 17 nodes for the
  tree of node 105924, asking 5, 10, 15, 20, 25 and 30 points; the same
  nesting at 1.60.1.70888, `TraitNodeGroupXTraitNode.1.60.1.70888.csv`), and
  the 5-point gate's group 12809 is the top row, holding node 105924, which
  the `macos-70058` capture bought to rank 4 with 4 points spent. The tables
  do not say what a gate locks: the model (`gate_scope`) takes the row below
  the counted group's lowest row in the same classic tree (the largest group
  of the tree holding the counted one), or that tree's last row when the
  counted group reaches it (the 30-point gate counts the whole classic tree),
  and the node a gate names (`TraitCond` 50984: node 105709 of tree 1111,
  counted against its group 11576). A gate is noted only when the plan
  ranks a node it locks and spends fewer points inside the counted group,
  less the locked nodes' own. The captured plan, 4 points in a top row, has
  no note. Two nodes sit far off their tree's rows (600 apart, ending at
  `PosY` 5730): 105003 (Improved Serpent Sting, tree 1091, `PosY` 39300) and
  105865 (Holy Specialization, tree 1114, 21300). `stray_nodes` sets aside
  every row more than twice the tree's median row gap below the one above,
  so the 30-point gate still locks the real last row (Sniper Shot, 104997,
  on 1091); a ranked stray node gets `gate_unread`. The inference was
  checked on the class trees (systems 10 and 0), not on system 45: on 1187,
  1188 and 1189 the 5- and 10-point gates name one group and resolve to the
  same one-node last row, leaving rows 1 and 2 locked by none, so gates of
  one tree that resolve to the same locked nodes with different thresholds
  are reported as `gate_unread` and not judged.
- **Edges that point up.** Three type-2 edges run from a lower row to the
  row above (124573 and 124574 on tree 1081, 124700 on 1091, e.g. Bestial
  Wrath → Intimidation, where Intimidation is the prerequisite). They are
  not read as prerequisites; a plan ranking either end gets `edge_unread`.
- **Still [verify].** The cost of a rank (`TraitCost` is not read; one point
  assumed); the meaning of `TraitEdge.Type` (2 "one purchased neighbour is
  enough", 3 "required", 0 visual only: community documentation; 82, 1 and
  13 rows); that `LeftTraitNodeID` (the upper row) is the prerequisite (three
  recorded type-2 edges, 124573, 124574 and 124700, point upward); whether a
  prerequisite must be fully ranked (the classic `Talent` table's
  `PrereqRank` is the prerequisite's maximum less one for the warlock, e.g.
  Intensity → Pyroclasm and Master Summoner → Fel Domination); `CondType` 0
  (every row) as "available when"; which side of a gate its group is; that
  points are counted per classic tree; that a gate locks the next row (read
  from `PosY`); and `active_rank` as the committed rank (it may include
  ranks the client grants; `GrantedRanks` is 0 on every row).
  `RequiredLevel` is 0 on every row, so the level note is graded only on a
  constructed gate. What system 45 is, and what `SourcedMax` caps, stay as
  §14.1 says.

### 14.4 alt-dashboard

A static local page over every character's `WowLab.lua`.

- **Reader.** `labaddon.read_all` (M12-09) walks every character folder the
  layout finds (the digits folder shape and the retail-style twin, both), reads
  each `WowLab.lua`, and returns per character its label (the folder name),
  the file's modification time, and either the parsed record or the reason
  it could not be read. One unreadable file names itself and exits 1 (as
  `looks show` does) and never blocks the others. `wowlab char list` prints
  the table.
  *Amended 2026-09-30 (M12-09), the reader as built:* `labaddon.survey(layout,
  account=None, keep_records=True, budget=MAX_SURVEY_BYTES)` makes one
  walk of `WTF/` (`Layout.wtf_walk`, which also names the folders, links,
  read errors and non-regular entries the typed lists leave out) and
  returns `AllCharacters`: one `CharacterFile` (`label`, `account`,
  `realm_folder`, `shape`, `file`, `place`, `mtime_ns`, and either
  `summary`, with `record` unless the caller asked not to keep it, or
  `error`) per character folder, of either shape, whose `SavedVariables/`
  holds a `WowLab.lua`, and `not_looked_at` (`path`, `reason`, and the
  `account` it is in). `read_all` is `survey(...).characters`. A row is a
  character folder, not proof of a character: a renamed or transferred
  character (and a deleted one **[verify]**, `docs/LAB_FILE_MAP.md`) keeps
  its old folder and last save (GLOSSARY, Identity). `shape` says whether
  the folder above it is a realm name (`realm_name`) or, on Forever, a
  digits folder (`numeric_folder`), which is not a realm name. A folder
  without the file (the `<Realm>/<First>/` twin, a character never saved
  with the addon enabled; a crash writes nothing) is not listed, and
  `.lua.bak` siblings are never read. The rule for which file is the
  character's is `labaddon.choose_lab_file`: the whole name `WowLab.lua`
  exactly, else its one case variant; two with the exact name, or several
  case variants and no exact one, are refused. `char show` and `looks
  import-char` choose by the same rule (they used to take the first such
  file in path order, which changed only for case variants), but they give
  it regular files only, while `survey` also gives it a link, FIFO or
  folder of that name and names a `SavedVariables/` folder it cannot list.
  So there they can still answer differently from `char list`: the client
  opens the exact name and follows links; on a case-sensitive volume (under
  Wine, say) `char show` can read a case variant the client does not; and
  where a character's `SavedVariables/` cannot be listed, `char show
  --character` says the character has no `WowLab.lua` and gives install
  advice (exit 1) and `looks import-char` exits 2, while `char list` says it
  could not look inside that folder (a follow-up makes `char show` take its
  entry from `survey`). **Whatever wowlab could not look
  at is named and makes `char list` exit 1:** a `WowLab.lua` it cannot read
  (the reader's, the parser's or the system's reason, never an absolute
  path), or that is a link (not followed, as wowlab never follows links), a
  FIFO or other non-regular entry (never opened) or a folder; and a
  character folder or its `SavedVariables/` that is a link or cannot be
  listed (`place` says which). Each gives that character an entry with the
  reason (`mtime_ns` None when no regular file was looked at). The flavor
  folder itself when it cannot be listed (named by its own name, so `WTF/`
  is never found), a link or unlistable folder at `WTF/`, `WTF/Account/`,
  an account folder or a realm or digits folder, and a walk that hit its
  bound are in `not_looked_at`. A linked name directly in an account folder
  counts only where the file map would take it for a realm or digits
  folder (a linked `config-cache.wtf` hides nothing), and nothing in the
  account's own `SavedVariables/` counts (a linked `WeakAuras.lua` shared
  between accounts hides no character). A FIFO or folder counts only where
  it carries the file's own name. A file over the per-file bound
  (`luadata.MAX_FILE_BYTES`) is refused on that bound before a byte is read
  ("the file holds N bytes, more than M") and never charged to the total,
  so it blocks nothing after it. One run reads at most `MAX_SURVEY_BYTES`
  (64 MiB) of files in all, and one byte more when a file grows while it is
  read (the read's limit is what is left, and that byte is how the growth
  is noticed); each file is charged the bytes actually read. The bound
  counts bytes, not parse cost: a dense file takes longer and keeps more
  memory per byte than a real one (charging parse cost is a follow-up).
  A file by itself larger than the whole total bound (but under the
  per-file one) is likewise refused alone before a byte is read, never
  charged, and blocks nothing after it: ``not read: the file holds N bytes,
  more than the listing's total size bound (wowlab reads at most 64 MiB of
  WowLab.lua files in one listing); `<command>` reads this one on its
  own`` (round 4 of the review, 2026-10-14). Once a file that fits the
  total would pass what is left, that file and every one after it in the
  order are ``not read: the listing's total size bound was reached (wowlab
  reads at most 64 MiB of WowLab.lua files in one listing, and the files
  before this one used it up); `<command>` reads this one on its own``. A
  file that grows past what is left as it is read stops the run the same
  way (its read may have cost what was left), its own row saying `and this
  file grew past what was left as wowlab read it`. *Amended 2026-10-14
  (round 5 of the review):* `<command>` is `wowlab char show [--root
  <root>] --flavor <flavor folder> --account <A> --character <realm or
  digits folder>/<character folder>`, every argument shell-quoted
  (`shlex.join`), so a realm folder such as `Argent Dawn` or `Kel'Thuzad`,
  or an account folder holding `#`, pastes as one argument: for example
  ``--account '90000001#6' --character 'Kel'"'"'Thuzad Argent
  Dawn/Labcharq'``. `--root` is repeated only when `char list` was given
  `--root`; otherwise `WOWLAB_WOW_ROOT` or discovery finds the install
  again, and no absolute path is printed. Like every line of text output,
  the row goes through the CLI's escaping (M11-30). A file
  already read and parsed in the run (the same device and inode, and an
  inode other than 0, which some file systems report for every file) is not
  read again: its row is `the same file as <realm or digits
  folder>/<character folder> [in account <A>] (a hard link), read once, on
  that character's row` (`same_as` in `--json`), and it is an error (exit
  1), since the row cannot vouch that the record is this character's. A
  link to a file that could not be read or parsed is read on its own and
  reports its own error. Text output keeps each file's summary, not its
  parsed record. The order is account, realm or
  digits folder, character folder, each compared with case folded and then
  as spelled; it never follows modification times. `char list` covers
  every account unless `--account` names one (as `sv list` does; `char
  show` instead needs `--account` when there are several); `--account A`
  where A is, or is behind, a place wowlab could not look inside names that
  place and exits 1 instead of "no account folder" (exit 2). Deciding that
  takes the listing only (`survey(budget=0)` opens no file), and the usage
  error for an account found nowhere lists the "accounts wowlab could look
  inside" (every command that takes `--account`). The heading
  counts character folders (and those wowlab could not look inside); a row
  is `<realm or digits folder>/<character folder>`, the file's modification
  time (the client's last save, unless something wrote the file since: a
  wowlab snap restore, undo or sv merge, or a copy; profiles never hold
  `WowLab.lua`; "time unknown" when none was read), and the schema, the
  client that saved it as its full version (`saved by client
  1.60.1.70009`, which need not be the installed build) and the spec id
  (`labaddon.summary`), or `not read:` and the reason. On stderr, one line
  each: `could not read <file>: <reason>`, `could not look inside <folder>
  (the character folder | the character's SavedVariables folder):
  <reason>`, `<file> is the same file as … (a hard link), read once, on
  that character's row`, and `could not look inside <place>: <reason>`; the
  command exits 1 after
  printing everything, `--json` (`CharListReport`, with `not_looked_at`)
  included. The text then says "wowlab could not look inside N place(s)
  where character folders can be (named on stderr); any character folder
  inside it (them) is not listed", and with nothing listed it says so
  instead of giving install advice.
  *Amended 2026-10-22 (M13-72):* `char list --json --brief` gives every
  entry's `record` as null and keeps the rest of `CharListReport` (label,
  folders, file, time, summary, error, `same_as`, `not_looked_at`, notes) as
  plain `--json` gives it; `survey` is called with `keep_records=False`, so no
  record is held in memory. Plain `--json` is unchanged and still carries
  every record (about 50 KB for a low-level character on the capture), and
  text output is the same with or without the flag. The UI's Character tab
  (§16.3) asks for `--brief`, since its picker needs no record and a large
  roster's records could approach the UI's output cap.
  *Amended 2026-11-04 (M16-35):* `char list` lists every character folder,
  not only those with a `WowLab.lua`; the sentences above that a folder
  without the file "is not listed" no longer hold for `char list`. It calls
  `survey(..., every_folder=True)`; the default (`every_folder=False`) is
  unchanged, so `read_all`, `char show` and every other caller still get
  rows for the file only. A folder whose `SavedVariables/` holds no
  `WowLab.lua` (Forever's `<Realm>/<First>/` twin among them) gets a row in
  the same order, `place` `no_lab_file`, `file` the character folder,
  `mtime_ns`, `summary`, `record` and `error` all null, and `no_lab_record`
  (`labaddon.FolderFacts`): `cvars` (the number of distinct CVar names, case
  folded, set in its `config-cache.wtf`), `macros` (the number of VER
  records in its `macros-cache.txt`), each with a `<count>_absent` reason in
  its place (`no config-cache.wtf`, or `<file> not read: <reason>`),
  `saved_variables` (its addon files, no `.lua.bak`), `twins`
  (`layout.Character.twins` as `<realm or digits folder>/<character
  folder>`: a first-name match, not proof) and `first_name_folder`. That
  last is true for a folder of the realm-name shape that has a twin of the
  digits shape: the shapes the layout found decide it, never the flavor
  (L6). On the Forever beta such a `<Realm>/<First>/` folder holds only
  `AddOns.txt` **[verify]** (`docs/LAB_FILE_MAP.md`) and the lab-addon
  writes nothing there. Every other row has `no_lab_record` null; `--json`
  is otherwise unchanged (additive, as M13-72's decision), `--brief` still
  nulls every `record`, and `notes` gains the counts note below when any
  row shows counts. The two files are read only
  for these rows, each on its own bound (`labaddon.MAX_COUNTED_FILE_BYTES`,
  256 KiB, refused unread above it), all of them in one run within
  `labaddon.MAX_COUNTED_TOTAL_BYTES` (8 MiB; once a file would pass what is
  left, it and every one after it read `<file> not counted: wowlab counts at
  most 8 MiB of these files in one listing, and the folders before this one
  used it up`), never charged to `MAX_SURVEY_BYTES`. The counts take one
  pass over the bytes by `wtfconfig`'s own line split and grammar
  (`wtfconfig.count_cvar_names`, `count_macro_records`, graded equal to the
  full parse on every indexed capture) and build no document, so the cost
  is in proportion to the bytes (security review, 2026-11-04). A
  count that could not be made is shown on the row and is not an error: the
  command's exit code still depends only on the `WowLab.lua` files and the
  places it could not look inside. Text: the heading is `Account <A>: N
  character folder(s): W with a WowLab.lua[, X without][, K that wowlab
  could not look inside][; and T <Realm>/<First> folder(s)]`, where W + X +
  K = N and the `<Realm>/<First>/` folders are counted apart from N. The
  row's time column reads `no lab record`, then `21 CVars, 1 macro, 0
  SavedVariables files` (and `; same first name as <twins>`); a
  `<Realm>/<First>/` folder's row instead reads `a <Realm>/<First> folder:
  on Forever it holds only AddOns.txt [verify], and the lab-addon writes
  nothing here` (its counts follow only when it holds anything counted),
  the marker shown to a player as the CLI shows every `[verify]`. When
  every character folder listed (the `<Realm>/<First>/` folders aside) is
  without the file and no place went unseen, one line after the rows gives
  the install advice. When any row shows counts (every character folder
  without the file, and a `<Realm>/<First>/` folder that holds anything
  counted), the notes end with "Counts are what each file held at the client's last
  exit; with settings sync on, the server may replace these files at
  login." The standing note says "One row per folder" (it said "One row
  per character folder" before), since a `<Realm>/<First>/` folder is listed
  too. With nothing listed the text is `No character folder was found in
  <any account | account A>`, then `, but <the unseen places>.`, or the
  install advice when there are none. A realm-name folder whose digits-shape
  twin could not be seen (its digits folder unlistable) is an ordinary
  character folder without the file in this count. The Character tab lists
  such a row after the saved ones (it has no time), as `<label>: no lab
  record`, or `<label>: <Realm>/<First> folder` when `first_name_folder` is
  set, disabled; it is never picked, so no read is run for it and it gets
  no record panels.
  *Amended 2026-11-10 (M16-31):* each `CharListReport` row gains
  `record_schema`: the schema of its `WowLab.lua` record, or null when there
  is none or it could not be read. It is named `record_schema`, not `schema`,
  because `schema` shadows a pydantic attribute. `--brief` keeps it. The
  Character tab's picker uses it to break a tie between two records written
  at the same `mtime_ns`, taking the newest schema first. Text output is
  unchanged.
- **Page** `wowlab char page [--out PATH] [--anonymize] [--offline]`: one
  static file (ADR-0027), a card per character: when the client last saved the
  file (a time from the file, not from the addon, which records none), the
  client build, spec, equipped gear (item names come from the recorded links'
  bracketed text, never executed or fetched) and the average item levels, the
  class-talent points spent against the tree currency, whether a
  customization record exists, collection counts, currencies and professions
  with names from `CurrencyTypes` and `SkillLine` when the tables are cached
  (ids otherwise; `--offline` never fetches), and every section's `absent`
  reason, so a gap reads as a gap. A comparison table lists one row per
  character and one column per profession and per currency.
- **Names.** The character label is the folder name on the owner's disk. The
  page is personal: it says so in its header, `--anonymize` replaces every
  label with `Character 1…`, and the label, like every string from the
  install or the record, is escaped for HTML and for the embedded JSON
  (a folder named `</script>` must not break out).
- **Freshness.** The page says that each card is the character's last saved
  session (SavedVariables are written at logout, `/reload` or a clean exit).

### 14.5 Decisions for the owner

Each has a default and the work is planned on the default. Say so on this PR
if you want one changed.

- **D1. db2lake engine.** Default: stdlib `sqlite3`, no new dependency
  (ADR-0028). Alternative: DuckDB, which `docs/LAB_IDEAS.md` names; it is
  faster on large tables (ours are small), adds a large compiled dependency,
  and its SQL can read and write files unless external access is disabled.
- **D2. Column types.** Default: inferred from the build's data. Alternative:
  WoWDBDefs, which adds foreign keys and exact widths but a second data source
  to record and keep matching to builds. Wave 3 does not need either.
- **D3. Talent page.** Default: read-only view; planning through the CLI.
  Alternative: click-to-allocate in the page. ADR-0027 grades the embedded
  data and the CSP, not the browser, so allocation rules written in
  JavaScript would be untested by the repository's own standard.
- **D4. Large-table recordings.** Default: ID-filtered subsets (§14.6), so
  the repository holds hundreds of rows of `SpellName`, not 31,716 (the
  source's terms say do not mirror tables publicly). Alternative: whole
  tables, gzipped (`SpellName` would be 254 KB).
- **D5. Names on the dashboard.** Default: folder names shown, `--anonymize`
  to hide them. Alternative: hidden unless `--names`.
- **D6. Loadout strings.** Default: decode in this wave, encode later. Encoding
  needs the tree hash in the header, which comes from the client; a later
  addon change (a new **[verify]** call, a section that can be switched off,
  an owner capture) could record it. Alternative: put that addon change in
  this wave.

### 14.6 Fixtures for Wave 3 (M12-01)

Amends the fixtures rule "small tables only" (`lab/core/tests/fixtures/README.md`).
A recording of a table that is large or that the repository has no reason to
hold whole is an **ID-filtered subset**: the header line and the whole,
verbatim lines whose value in one named column is in a given set, in file
order. `scripts/wago_subset.py` selects lines byte for byte and never parses
and re-serializes (the rule the scrub tool follows); it refuses when the
source's SHA-256 is not the one given, and prints the filter. The provenance
row has kind `wago-csv-subset` and states the full download's SHA-256 and
size, the column, where the id set came from, and the counts. The tables the
talent model reads whole (about 70 KB in all) are recorded whole. The
recordings are made by hand through `GameData.table` (ADR-0012), never from a
test.

### 14.7 Order

```
M12-01 record tables ─┬─ M12-02 gamedata 400
                      ├─ M12-03 db2lake ──┬─ M12-04 db2 SQL surface
                      │                   └─ M12-05 talents model ── M12-06 talents CLI ─┬─ M12-07 loadout decode
                      │                                                                  ├─ M12-08 talents page
                      │                                                                  └─ M12-11 owner capture (optional)
                      └─ M12-10 alt-dashboard page ── (also needs) M12-09 all characters + char list
                                                       all but M12-11 ── M12-12 wave review
```

M12-01 and M12-09 start first and touch nothing in common (fixtures and a
script; `labaddon` and the `char` group). M12-03 onward need ADR-0028
Accepted or amended by the owner; M12-01, M12-02 and M12-09 do not. M12-04,
M12-06, M12-07, M12-08, M12-09 and M12-10 each add commands to `cli.py`; each
puts its logic in its own module and its command bodies beside its group, so
the merges are textual, not semantic, and `pr-shepherd` rebases them. M12-04
needs M11-30 (the escaping it uses) merged first. M12-05 is where a talent
rule the tables cannot settle is found; anything it cannot settle becomes a
note and a **[verify]**, not a refusal, and the owner's capture (M12-11)
settles it later. The wave was planned at ten development tickets; Wave 2's
ten became twenty-five, mostly review hardening, so expect growth.

### 14.8 Re-scope, 2026-10-14 (accepted by the owner, 2026-10-14)

On 2026-10-13 the owner decided that wowlab will be usable by other players
(ADR-0031, accepted 2026-10-14) and asked for Wave 3 to be re-scoped around that. Most
of what is left in it builds things players already have elsewhere: Wowhead
and Forever++ have talent planners, and ForeverGuide and Questie cover
quests. The owner's rule for db2lake: keep M12-03 and M12-04 only if
`wowlab macros check` (M13-06) needs a table it cannot get from the
lab-addon.

| Ticket | State on 2026-10-14 | Recommendation | Why |
|---|---|---|---|
| M12-01, M12-02, M12-13 | merged | stay | done |
| M12-09 `char list` | PR #145, draft, in its last fix round | **keep** | Small, nearly done, and useful to any player with the lab-addon. The owner's message does not name it; keeping it is the conductor's call. |
| M12-14 `wiki-daily` | PR #159, draft | **keep** | Player documentation is part of shipping. |
| M12-03 db2lake, M12-04 `db2` SQL | PR #158 (M12-03) draft, checks green, idle since 2026-09-30; M12-04 not started | **defer** | `macros check` needs no table: macro text comes from `macros-cache.txt`, the spellbook and action bars from the lab-addon (M13-05). `binds coach` (M13-08) takes spell names from the combat log itself. PR #158 stays open as a draft and its branch is kept, so the work comes back with a later wave without being redone. |
| M12-05 to M12-08 talents | not started | **defer** | Incumbents have talent planners. |
| M12-10 alt-dashboard, M12-11 talent capture | not started | **defer** | M12-10 is a page over M12-09's data for one player's alts; M12-11 only serves the talent tickets. |
| M12-12 Wave 3 review | — | **keep, smaller** | It now waits on M12-09 and M12-14 only, and records what was deferred. |

*Note, 2026-11-04 (owner decision: nothing uses the Claude API):* the daily
wiki job M12-14 built (`.github/workflows/wiki-daily.yml`) was deleted, with
the `@claude` responder and the automated PR review, because each ran
Claude in CI. `scripts/check_wiki.py` stays as a local gate for a wiki push;
`scripts/wiki_diagnose.py` (it read only the Claude step's output) and
`scripts/wiki_state.py` (the job's state and model context) were deleted
with it. Since 2026-11-09 (owner ruling) the owner updates the wiki from
`docs/handoffs/wiki-pending.md`, which the conductor keeps.

The deferred tickets move, word for word, to `docs/handoffs/M12-deferred.md`.
They return only through a later wave pick (ADR-0024). §14.1 to §14.7 stay
as the spec for when they do. M11-35 (schema 3, the config id) is folded into
M13-05 at the owner's instruction, so there is one schema 3, not a schema 4.
M11-37 (PR #153) and M11-29 are unaffected.

**Waves overlap once.** The remaining M12 tickets finish alongside Wave 4;
M13 does not wait for M12-12. ADR-0024 normally keeps one wave in the
backlog at a time; the owner asked for this one on 2026-10-13, as Wave 3
already carried the owner's wiki requests.

*Closed 2026-10-15 (M12-12):* the review is `docs/handoffs/M12-review.md`,
and the wave's tickets are archived in `docs/handoffs/M12-backlog.md`.
M12-03 (db2lake) merged from the owner's account as #158 despite the
deferral. It is on `main` as a library with no command, and M12-04 stays
deferred.

## 15. Wave 4 (M13): the first public release

Owner decision, 2026-10-13. Decision record: ADR-0031 (accepted by the owner,
2026-10-14, together with the defaults in §14.8 and §15.3). **Nothing in
this section starts until the owner accepts ADR-0031**: that acceptance is
M13-01, and every other M13 ticket depends on it. L1–L8 apply to every
ticket. ADR-0021, ADR-0023, ADR-0026 and ADR-0027 are unchanged; no ticket
adds telemetry, an account or an upload, and no ticket calls a platform
supported before M13-02's acceptance holds.

**Numbering.** Wave 4 was the name given on 2026-09-30 to `wowlab ui`
(ADR-0029). That wave keeps its scope and becomes Wave 5 (M14), aimed at the
second public release.
*Amended 2026-10-15 (owner decision 2026-10-14):* the read-only first stage
of `wowlab ui` is pulled forward into this wave and into v0.1. Its first
view is the install explorer (§15.6, M13-21 to M13-27). Wave 5 keeps the
confirm flow for the `--yes` commands and the embedded pages.

### 15.1 Tickets

The owner's working names are kept beside the ticket ids.

| Owner | Ticket | What | Who |
|---|---|---|---|
| D-01 | M13-01 | ADR-0031 accepted; the wording that contradicts it | owner, then conductor |
| D-02 | M13-02 | Windows is a first-class CI target | implementer; owner finds a Windows tester |
| D-03 | M13-03 | Release pipeline | implementer |
| D-04 | M13-04 | First-run flow and `docs/INSTALL.md` | implementer |
| D-05 | M13-05 | lab-addon schema 3: spellbook, action bars, bindings (and M11-35) | implementer; owner capture |
| D-06 | M13-06 | `wowlab macros check` | implementer |
| D-07 | M13-07 | `wowlab macros fix`, only after the owner's persistence test | owner test, then implementer |
| D-08 | M13-08 | `wowlab binds coach` | implementer |
| D-09 | M13-09 | Redaction for issue reports | implementer |
| D-10 | M13-10 | Player-facing README | implementer |
| D-11 | M13-11 | First public release, v0.1 | owner (the tag) |
| — | M13-12 | Wave 4 review | conductor |
| — | M13-13 | The 30-day gate (§15.4) | conductor counts, owner decides |
| — | M13-21 | `wowlab_core.verdict`: the safe-to-edit answer in core (§15.6) | implementer |
| — | M13-22 | The whole install, with file-map gaps (§15.6) | implementer |
| — | M13-23 | Per-path detail: snapshot facts, views, hints (§15.6) | implementer |
| — | M13-24T / M13-24 | `wowlab ui` server: graders, then the server (§15.6, ADR-0029) | test-writer, then implementer |
| — | M13-25 | The explorer view, first stage: tree, badges, detail (§15.6) | implementer |
| — | M13-26 | Generic forms for read commands; the parity test (§15.6) | implementer |
| — | M13-27T / M13-27 | The explorer view, second stage: whole install, gaps, snapshot facts, previews (§15.6) | test-writer, then implementer |

**v0.1** contains M13-02 to M13-04, M13-09 and M13-10, M13-21 to M13-27
(*amended 2026-10-15*), and M13-06 if M13-05 has landed. M13-08 ships in v0.2 if it has not landed; v0.1 is not held for
it. M13-07 ships only in the form its owner test allows.
*Amended 2026-10-16 (owner):* v0.1 does not wait for M13-02's human
Windows run. It ships with Windows marked untested (ADR-0031's platform rule),
and the CI job stays on.

### 15.2 What is known, and what is [verify]

- **Macros** (`docs/LAB_FORMATS.md` §7). `macros-cache.txt` holds `VER 3`
  headers (version, macro id in hex, name, icon) and a body up to a line that
  is exactly `END`; account macros live in the account folder, character
  macros in the character folder. The 255 limit is the client's; whether it
  counts characters or UTF-8 bytes is **[verify]**, and `macros check`
  reports which count it used. Whether an explicit rank (`Frostbolt(Rank 3)`)
  goes stale is **[verify]** (`docs/LAB_IDEAS.md`, macro-doctor), so those
  macros are reported as "cannot judge" until a capture settles it. Whether
  an edit to `macros-cache.txt` made with the client closed survives the
  next login, with `synchronizeMacros` on and off, is unknown; M13-07's
  first step settles it. *Amended 2026-11-12 (M16-05):* on the Forever
  launch client, build 70888, offline edits to a character's
  `macros-cache.txt` survived login in two runs, and `synchronizeMacros` does not
  answer on that client (`docs/LAB_FORMATS.md` §7).
- **Bindings.** `bindings-cache.wtf` maps keys to binding commands such as
  `ACTIONBUTTON3`, not to spells, and what sits in an action-bar slot is
  server state (`docs/LAB_IDEAS.md`, keybind-coach). So spell-to-key needs
  M13-05's action-bar record, and M13-05's live `GetBindingKey` results
  cross-check the file.
- **The addon calls.** forever-addon-kit's API list for build 69893 names
  `GetActionInfo`, `GetBindingKey`, `GetMacroInfo`, `C_SpellBook` and
  `GetSpellBookItemInfo`. Presence in the global table does not prove a call
  works, so each is probed and recorded the way `spec.api` is (§13.1). Values
  are read only when `InCombatLockdown` says not in combat (ADR-0026,
  `docs/GLOSSARY.md`); whether these values can be secret outside combat in
  restricted content is **[verify]**, so where the client has
  `issecretvalue` each value is tested before it is used or stored (§13.1,
  M13-05 amendment). Action-bar macro slots carry an id only, never the
  macro's name or body: macro text is player-written (ADR-0026's no-names
  rule). The id is the macro index when the slot has no subtype, and
  otherwise the spell or item id the macro shows now **[verify]**.
- **Cast counts.** `combatlog` has no cast counting today. The player's own
  casts are picked by the source-flags bits (affiliation "mine", type
  "player" and, since M13-08, controller "player": `& 0x300` = `0x100`,
  `docs/LAB_FORMATS.md` §8) rather than by a GUID or a name, since the lab-addon stores no
  GUID (ADR-0026); that this holds for `SPELL_CAST_SUCCESS` in a Forever log,
  and the field layout of those events in format V22, are **[verify]**
  against one real log before the rules are written. The player has to turn
  logging on (`/combatlog`); the command says so.
- **First run.** `wowlab doctor` asks wago.tools whether each installed
  version is listed unless `--offline` is given; the first-run text says so.
  *Amended 2026-11-09 (M16-07, §18.1 item 2):* `doctor` is offline by
  default and asks only with `--check-builds`; `--offline` is a no-op that
  prints one deprecation line. The first-run text ends in the one "What
  leaves your machine" block (`wowlab_core.disclosure`), which README.md and
  docs/INSTALL.md carry between `network:begin`/`network:end` markers.
  A WTF folder under OneDrive, Dropbox or Syncthing may hold placeholder or
  conflict files; snapshots never follow a link (M11-18); a sync folder is
  detected by heuristics and reported as such, never refused.
- **Redaction.** The scrub rules live in `scripts/lab_capture.py`, which is
  not part of the wheel. M13-09 moves the shared identifier patterns into the
  package (default: `wowlab_core.redact`) and the capture tool imports them,
  with its behaviour and its refusal tests unchanged. Redaction for an issue
  replaces with placeholders (`<CHARACTER>`, `<REALM>`, `<ACCOUNT>`,
  `<HOME>`); the capture tool keeps its pseudonyms.

### 15.3 Decisions for the owner

Each has a default and the work is planned on it. *The owner accepted every
default on 2026-10-14.*

- **E1. Wave 3 re-scope.** Default: §14.8 as recommended (M12-09 and M12-14
  kept; M12-03 to M12-08, M12-10 and M12-11 deferred).
- **E2. Linux.** There is no native Linux client, so a Linux install means
  Wine or Proton, and nobody has run the Lab against one. Default: CI keeps
  running on `ubuntu-latest`, and the README says "untested on Linux".
- **E3. macOS.** Default: macOS counts as supported once a macOS CI job runs
  the suite (today CI runs only on Linux); the owner's own first run covers
  the human half. Alternative: say "untested" until then. Adding the job is
  part of M13-02.
- **E4. The redaction entry point.** Default: `wowlab doctor --redact`, as
  named. Alternative: a separate `wowlab report` command.
- **E5. Version and tag.** Default: the tag equals the package version
  (`v0.1.0` for `wowlab-core` 0.1.0; the distribution is `wowlab` since
  2026-11-13), and the release job fails before
  publishing when they differ.

### 15.4 The gate

From ADR-0031, measured without telemetry, from GitHub's own counts:
release-asset downloads (the sum of `download_count` over the releases'
assets), distinct non-owner authors of issues and discussions (bots
excluded), and stars (recorded, not part of the threshold). Thirty days after
v0.1, public work continues only with at least 50 downloads and at least 5
issues or discussions from non-owner accounts; the issue count carries more
weight than downloads. The conductor writes the counts and the commands that
produced them to `docs/handoffs/M13-gate.md`. If the gate fails, the public
surface is frozen: releases stay up, no new public-facing tickets are taken,
and the Lab returns to personal-lab mode. **The owner makes the call.**

### 15.5 Order

```
M13-01 ADR-0031 accepted ─┬─ M13-03 release pipeline ──────────┐
                          ├─ M13-09 redaction ─────────────────┤
                          ├─ M13-10 README (needs 03's line) ───┤
                          ├─ M13-04 first-run ── M13-02 Windows ┼─ M13-11 v0.1 ─┬─ M13-12 review
                          │                      (human run)    │               └─ M13-13 gate (+30 days)
                          └─ M13-05 schema 3 (owner capture) ─┬─ M13-06 macros check ─ (v0.1 if ready)
                                                              ├─ M13-07 macros fix (owner test first)
                                                              └─ M13-08 binds coach ─ (v0.2 if late)
```

*Amended 2026-10-16 (owner):* in the graph above, M13-02's human Windows run no longer gates M13-11. v0.1 ships with Windows untested (§15.1), and M13-02 stays open for a later release.

M13-01 comes first. M13-03, M13-09 and M13-10 run alongside M13-02 and
M13-04. M13-02's CI work starts at once; its human run needs M13-04. M13-05
needs an owner capture and is the critical path for the analysis features,
as M11-03 was in Wave 2, so it starts as soon as M13-01 merges. M13-04 and
M13-09 both touch `wowlab doctor`; each keeps its logic in its own module and
`pr-shepherd` rebases the second. If a Windows fix changes what `guard.py`,
`svmerge.py` or `profiles.py` does, it is split and a `T` grader ticket lands
first (`AGENTS.md`). Wave 2's ten tickets became twenty-five; expect growth.

*Amended 2026-10-15:* the explorer and the first `wowlab ui` (§15.6) are
added to the order:

```
M13-21 verdict  ─┬─ M13-22 whole install + gaps
                 └─ M13-23 per-path detail
M13-24T graders ─── M13-24 ui server ─┬─ M13-26 forms + parity
                                      └─ M13-25 explorer, first stage   (needs M13-21, M13-24)
                                           └─ M13-27 explorer, second stage (needs M13-22, M13-23, M13-25)
M13-25, M13-26, M13-27 ─── M13-11 v0.1
```

M13-21 and M13-24T start at once, alongside the other open M13 work. The
critical path to the owner's first use is M13-24T, M13-24, M13-25; to v0.1 it
continues through M13-27. *Amended 2026-10-15 (owner):* the
explorer is split so the owner can use it sooner. M13-25 (tree, badges, detail)
needs only M13-21 and the server; M13-27 adds the whole install, gaps,
snapshot facts, hints and previews.

### 15.6 The install explorer and the first `wowlab ui` (owner decision 2026-10-14)

The owner wants a GUI over the part of the Lab that says what every file in
an install is and whether it is safe to touch (`wowlab explain`, `wowlab
tree --explain`, §6.2 and §6.11). They want to use it before deciding how far
to take it. They chose to pull `wowlab ui` (ADR-0029) forward from Wave 5,
with the explorer as its first view, and to put it in v0.1. For a stranger,
"what is this file, and can I touch it" is the trust model of ADR-0031 made
visible.

**The data flow.** Data goes from core to the CLI's `--json` output, and from
there to the UI. The UI runs CLI commands as subprocesses, as ADR-0029
decides. Every fact the explorer shows is a field in a CLI JSON model,
computed and tested in Python. The JavaScript lays the data out and holds no
file-map logic or game rules (D3, §14.5).

**What the explorer adds to the CLI.**
- **The verdict, in core (M13-21).** The safe-to-edit wording now lives in
  the CLI (`_edit_words`, `_TIER_WORDS`, `_restorable`). It moves to
  `wowlab_core.verdict` as a model,
  `Verdict{level: gate | no | folder | not_applicable | unclassified, restorable, words}`.
  `explain` and `tree --explain` print from that model, and their text output
  does not change. Every Edit cell in `filemap.toml` maps to exactly one level:
  `gate` and `gate (…)` to `gate`, `no` to `no`, `—` (a folder row) to
  `folder`, `n/a` to `not_applicable`. `unclassified` means only "no file-map
  row", the set `filemap gaps` lists.
- **The whole install (M13-22).**
  - Today `tree` covers one flavor folder. `tree --install` adds the
    install root (the file map's `root` section) and every flavor folder,
    and each item carries `base` and `flavor_folder`.
  - `wowlab filemap gaps` lists the paths with no file-map row. They are
    grouped under their nearest classified parent and ranked by file count
    and bytes.
  - The walk is bounded, read-only (L1), never follows a link, and reports
    `truncated`. The gap report shows the owner where the map is thin, so
    they can decide where to extend it.
- **Per-path detail (M13-23).** `explain --json` gains four fields:
  - `stat`: size and modification time.
  - `snapshot`: the latest snapshot holding the path, and whether the live
    file's hash differs from it.
  - `views`: the argv of an existing read command that decodes this kind of
    file. For example, `sv dump` for SavedVariables, `cvar list` for
    `Config.wtf`, and `binds list`, `macros list` and `addons list` for
    theirs. A table keyed by file-map entry id supplies these, so no new
    decoder is written.
  - `hints`: copyable command text, for example `wowlab snap restore ID
    --paths P`, which `explain` never runs.

**The UI, first stage.**
- **The server (M13-24T, M13-24).** It is built exactly as ADR-0029 decides.
  This stage runs read-only commands only. Every leaf command that declares
  `--yes` is refused, and the set is derived from the Click tree, not from
  a count; on 2026-10-15 that is eight, `doctor` included (its `--yes` takes
  a first snapshot). The ADR-0029 amendment of 2026-10-15 records the
  staging.
- **The explorer view (M13-25, then M13-27).** M13-25 ships the tree,
  the badges and the detail pane on one flavor folder; M13-27 adds the rest
  below.
  - A tree pane with a verdict badge on every item. It filters by verdict,
    by "gaps only", or by text.
  - A detail pane showing what the file is, who writes it, the verdict
    words, the snapshot facts, and the hints with copy buttons.
  - A Preview button that runs the entry's first view and draws the JSON as
    a generic, collapsible, read-only tree.
  - A gaps tab.
  - All rendering uses `textContent`, and home paths are shown as `~`.
- **Generic forms and the parity test (M13-26).** Every other read command
  gets a form drawn from its declared parameters. A parity test in the
  required `quality` job asserts that every leaf command is reachable or
  excluded with a reason.

**Previews show the player's own data** (character names, addon settings) on
their own machine and nowhere else. Nothing is uploaded (ADR-0019). The
server is bound to `127.0.0.1` and checks a token on every request.

*Amended 2026-10-27 (M16-42, security:F3 and F4; the ADR-0029 amendment is the
conductor's to write):* the URL `wowlab ui` opens carries a one-time boot key
(`/?boot=<key>`), not the session key. The boot key opens only the shell and
`POST /api/session`, which answers the session key once, in that response
body, and spends the boot key (a second exchange is refused `boot_spent`, and
the page that lost says so). Every other request carries the session key as
`token`, as before. `page.js` calls `history.replaceState` before its first
request, keeps the session key in memory only and never reads it from its
own URL, so a reload needs a new `wowlab ui`. The player is told in words:
`GET /` with the spent boot key or with no query (a reload) answers 403 with
one plain-text sentence, a page that lost the exchange says the link was
used, and `wowlab ui` prints one line on its terminal the first time the
spent key comes back. From `/api/run`, `sv dump` always runs with
`--install-only` (added by the server, never by the page), which refuses,
with exit 3 and before reading it, a file whose real path is not in the
install wowlab finds by itself, and a `--root` naming another install, so a
refusal quotes none of its bytes and the page cannot plant an install around
a file. The file read is the real path that was checked.

*Amended 2026-11-11 (owner decision in session, M16-113; this supersedes the "works once" part of the 2026-10-27 amendment above):* the owner tested `wowlab ui`, and a reload showed "This wowlab ui link was already used". He ruled it too much: "get rid of this requirement". The link `wowlab ui` opens, and a reload of the page, now keep working for as long as that `wowlab ui` process runs.
- **What stays:** the protection against other web pages and other local programs driving the server.
  - The server is bound to `127.0.0.1` and checks its Host header as before.
  - Every API request must still prove it comes from the browser that opened the link. The design is the implementer's. The default is an `HttpOnly`, `SameSite=Strict`, `Path=/` session cookie set when the link is first opened, which the server accepts in place of the `token` parameter, so a reload or a second tab in that browser works.
  - A request with neither the header nor a valid token is refused, as now.
  - Accepted risk (owner, 2026-11-11): the link is in the browser's process arguments, which another account on the same computer can read, and it opens the session until Ctrl-C; this tool is used on single-user machines, and the risk is revisited before outside users are invited (ADR-0037).
  - *Design chosen (2026-11-11, M16-113, after the owner's security ruling that a cookie on `127.0.0.1` reaches every port):* the cookie default was replaced. The page served for the link holds the session key in one `<meta>` element, which `page.js` removes, keeps in `localStorage` (per origin, port included) and sends in the `X-Wowlab-Session` header on every request; another site's page cannot send that header without a preflight, which is refused. A bare `GET /` serves the shell with no key in it, so a reload and a second tab get the page and send the stored key.
  - Stopping `wowlab ui` (Ctrl-C) ends the session. A new `wowlab ui` makes a new link, and the old one stops working.
- **What goes:**
  - the one-time boot key, and its "already used" page and terminal notice;
  - the rule that a reload needs a new `wowlab ui`.
- **Security review** judges whether the chosen design still stops a cross-site request (CSRF), a DNS-rebinding page, and another local user's process. A finding there goes back to the owner rather than restoring the one-time link.


**What stays in Wave 5 (M14).** The confirm flow for every command that declares
`--yes` (`snap restore`, `undo`, `profile apply`, `addon install`, `addon
remove`, `sv merge`, `snap gc` and `doctor` on 2026-10-15), and the embedded
looks, talents and character pages. *Specified 2026-10-18 in §16, with the
owner's addition of the character view (gear, keys, macros); the talents
page waits for char-planner (§14.8).*

## 16. Wave 5 (M14): `wowlab ui`, the confirm flow and the character

Specified 2026-10-18 at the owner's request, after the Wave 4 review
(`docs/handoffs/M13-review.md`). Wave 5 was already named (`wowlab ui`,
ADR-0029) and owes the confirm flow for the commands that declare `--yes`
and the embedded pages (§15.6, "What stays in Wave 5"). On 2026-10-18 the
owner added the second half: **the player's character in the UI**, with
its equipped gear, its key bindings and its macros, read-only first, and
built so that a later wave can change and optimize them from the UI with a
model's help. This section specifies both halves. The owner's pick of
2026-10-18 holds: the twelve M13 follow-ups merge before any M14 ticket is
dispatched (`docs/BACKLOG.md`, M14-01).

Nothing in M14 changes ADR-0019, ADR-0021, ADR-0023, ADR-0026 or
ADR-0027, and L1 to L8 apply to every ticket; §16.5 F4's second stage
amends ADR-0019 through ADR-0032, accepted 2026-10-18, and is not M14 work. ADR-0029 gets one dated amendment: its
2026-10-15 amendment named an embedded "character page", and §16.3 builds
a native tab instead, drawn from `--json` as the explorer is (F-A); the
amendment is under ADR-0029, accepted by the owner on 2026-10-18. The read-only stage uploads
nothing and writes nothing into an install. The modify and optimize stages
are specified in §16.5 for the owner's next pick; they are not M14 tickets.

### 16.1 The confirm flow (ADR-0029)

Built exactly as ADR-0029 decides. A command that declares `--yes` is run
first without it, as every UI run is made: with `--json`, stdin closed, and
the argv built from the Click tree. The *plan run* has one of three shapes,
chosen by the server (Python, never the page) from what the leaf declares,
and the server offers Confirm only when the run ended with that shape's
marker; every other outcome, a refusal (exit 3) included, is shown as the
CLI printed it with no Confirm:

- a leaf that declares `--dry-run` (`snap gc`, `snap restore`, `profile
  apply`, `addon install`, `addon remove`) is run with `--dry-run --json`;
  the marker is the JSON report with `dry_run: true`, and it is the plan;
- a leaf with no `--dry-run` that confirms through `cli._confirm` (`undo`,
  `sv merge`, and `macros fix` since M13-07, 2026-11-17) is run with `--json` and no `--yes`; the CLI writes the text
  plan to stderr, `_confirm` gets no answer, and the run ends with
  `Nothing was changed.` and exit 1; the marker is that ending, read by a
  constant the CLI exports, and the plan is the stderr text before it;
- `doctor` never reaches `_confirm`: with `--json` it reports
  `first_run.outcome == "not_asked"` when a first snapshot could be
  offered. A plan run without `--yes` never returns `choose_flavor`: on an
  install with several flavors it returns `not_asked` with `flavor` unset
  (`firstrun.run`), and the confirmed `--yes` run would then exit 2. So
  the marker is `not_asked` **with `flavor` set** (exit 0; *corrected
  2026-10-18, M14-02: the report's field is `first_run.chosen`, and the
  marker reads it*); `not_asked`
  without a flavor is shown with a `--flavor` field to fill and no token,
  and any other outcome offers nothing. (Automated review of #265, finding
  2, 2026-10-18.)

After the click the server runs the same argv again with `--yes` appended
(and `--dry-run` removed where the plan run added it); the result shows
only the hint the CLI prints (`wowlab undo` for a `guard` transaction;
`snap gc` and `doctor` print none, and no undo is offered for them).

**The confirmed run applies the plan that was shown, not a newer one.**
The token binds the argv; it cannot bind state that moved between the two
processes (automated review of #265, finding 1). Each command pins its
own plan: `snap restore`, `addon install` and `addon remove` are pinned by
their arguments (a snapshot id and paths, an addon name); `profile apply`
is pinned by a profile name only, and a name can be deleted and saved
again between plan and confirm (`profiles.save` refuses a name only while
it exists), so its drift is captured, not pinned: `guard` snapshots the
live files before any change, so nothing is lost, and the result names
the profile's snapshot id so the player can see what was applied. `snap gc` removes only
what is unreferenced at confirm time, so a snapshot taken in between is
kept; harmless. `doctor --yes` takes a first snapshot; harmless. The two
that can apply a different plan are `undo`, which undoes the newest
journal record at run time (the CLI's own re-read in `undo`, and
`guard.undo(expected_id=…)`, protect one process, not two), and `sv
merge`, which hashes the target at its own start. M14-03 gives both an
`--expect` option: `undo --expect <journal id>` and `sv merge --expect
<sha256 of the target>`, each printed in the plan JSON, each passed back
by the confirmed run, each compared by the CLI under `guard`'s lock and
refused with exit 3 on mismatch. The UI never confirms either without it. The set of commands is derived from the Click tree, not
from a count (on 2026-10-18: `snap restore`, `undo`, `profile apply`,
`addon install`, `addon remove`, `sv merge`, `snap gc` and `doctor`). It
ships in two steps so that the mechanism is proven on the two commands
whose worst case is wowlab's own store before it reaches an install:

- **M14-02, the mechanism on the store-only commands.** `snap gc` and
  `doctor --yes` (the first snapshot). The server keeps the plan run and the
  confirmed run as one pair: the confirm request carries a one-time token
  minted for that plan, bound to the same argv, and spent on use, so a page
  cannot confirm a plan it did not show. The parity test loses the reason
  "confirm flow: M14" for these two and gains the assertion that every
  `--yes` command goes through the confirm step (ADR-0029, "Parity").
- **M14-03, the install writes.** `snap restore`, `undo`, `profile apply`,
  `sv merge`, `addon install` and `addon remove` behind the same mechanism,
  with the plan shown as `guard` prints it and the undo offer after. Every
  one of these reaches `guard`, so `security-reviewer` reviews the ticket.
  The exclusion list then holds `ui` itself alone; the two refused
  parameters, `log tail --follow` and `looks page --out` (owner rulings of
  2026-10-15), stay refused.

The server itself still writes nothing (L2). The UI never adds `--yes` to a
command the player did not confirm, and never runs a confirmed argv other
than the one it showed.

*Amended 2026-10-19 (M14-03, as built):* the server lists no confirm set; it reads each `--yes` leaf's shape from what the leaf declares (`--dry-run` → the first shape; `doctor` → the second; no `--dry-run` with a one-value `--expect` and a report field named in `cli.EXPECT_FIELDS` → the third, `cli.CONFIRM_DECLINED` as the exact last stderr line of an exit-1 run with one JSON object on stdout), so a future `--yes --dry-run --json` leaf joins the step with no UI change. The confirmed argv of the third shape is the plan argv plus `--yes` and `--expect=<pin>`, the pin read from the plan's own report when the token is minted (`undo`: the journal record id `undone`; `sv merge`: `target_sha256`), never from the confirm request; the pin is checked once before `guard`'s lock and again under it. Only those two commands refuse when something changed after the plan: `undo` on a newer journal record, `sv merge` on its target's bytes. The dry-run shape carries no pin: `snap restore` is held to its snapshot id and `--paths` and re-checks its plan inside the transaction, `addon install` and `addon remove` to the addon name, and `profile apply` to a profile name only, so its drift is captured by the pre-write snapshot, not pinned; each applies what is there at confirm time, after that snapshot. `sv merge`'s source is not pinned either (M13-74). A confirmed run killed at the UI's limit (120 s, or the output cap): the lock goes with the process, the snapshot taken before the first change holds every file, and the page says to show `undo`'s plan and confirm it only if the record it names is this command's, in state `open`; `snap gc` and `doctor` get a store-only sentence instead.

*Amended 2026-11-10 (M16-86):* `undo`'s plan says a record's state in words, never by its name, so the killed-run sentence tells the player to confirm only if the record the plan names is this command's and the plan says it did not finish (the words for `open`). The plan also lists only the files the undo will change.

*Amended 2026-10-22 (M13-74, as built):* `sv merge` pins what it writes, not only its target. Its report names `merged_sha256` beside `target_sha256`: the SHA-256 of the bytes `tx.write` receives (null when unresolved conflicts stop the merge). `cli.EXPECT_FIELDS` maps each command to a tuple of report fields, joined by `:` into the pin (`undo`: `undone`; `sv merge`: `target_sha256:merged_sha256`), and `sv merge --expect` takes only that two-part form (anything else exits 2). The confirmed run refuses with exit 3 unless both halves match: the target half before the lock and again against `tx.plan[0].before`, the merged half before the lock and again against `tx.plan[0].after`, the hash the gate took of the bytes it was handed. A source character that logged out between plan and confirm, or a `--from`/`--base` snapshot prefix that now names another snapshot, therefore changes the merged half and is refused. The sentence above that `sv merge`'s source is not pinned no longer holds.

*Amended 2026-11-17 (M13-07, as built):* `macros fix` is a third command of the third shape. Its pin is `target_sha256:fixed_sha256` from its plan report (`cli.EXPECT_FIELDS`), checked before the lock and again against `tx.plan[0].before` and `.after` under it. So the two commands that refuse when something changed after the plan, named in the 2026-10-19 amendment, are now three: `undo`, `sv merge` and `macros fix`.

### 16.2 The character: what the CLI adds

The data flow is §15.6's: core to a CLI `--json` model to the UI, which
lays the data out and holds no game rules (§14.5 D3). Every fact the
character view shows is a field in one of three new models, computed and
tested in Python, each with a text form too. The lab-addon's record is the
source for gear, action bars and spellbook (§13.1, schema 3); the WTF text
files are the source for the bindings and macros on disk (§6.5); the view
is their join. Each command takes `--character`, `--account`, `--root` and
`--flavor` exactly as `char show` does; without `--character` it picks the
latest-written `WowLab.lua`, as `char show` does, and says so.

- **`wowlab char gear` (M14-05).** The equipped gear of one character,
  slot by slot, from `gear` in the addon record. A new parser,
  `wowlab_core.itemlink`, decodes the item-link string losslessly (L4: the
  raw link is kept beside every decoded field): the colour code (named
  `|cnIQn:` or `|cffRRGGBB`, `docs/LAB_FORMATS.md` §4.2 amendments), the
  item id, the enchant, the gem fields, the suffix, the specialization id,
  the bonus-id list and the upgrade fields as the `|Hitem:` payload orders
  them, and the bracketed name. Field meanings are **[verify]** and the
  parser is graded on the links in the committed `WowLab.lua` fixtures
  (L8), with constructed links only for the hostile cases (no closing `|h`,
  a GUID-shaped run where the crafter field is). The name is the bracketed
  text and nothing else; no item name, icon or tooltip is ever fetched
  (§14.4; ADR-0022's fetcher stays for DB2 tables only). The slot's number
  is the client's; its name (`Head`, `Neck`, …, `Main Hand`) comes from a
  data file shipped with the package, keyed by slot number and marked
  **[verify]** on Forever, and the model carries both. Item level and the
  averages are the client's figures as recorded (never derived from bonus
  ids, GLOSSARY "Item level"). Quality is the colour code as decoded; the
  mapping from colour to a quality word is community documentation,
  **[verify]**, and shipped in the same data file so the JavaScript never
  holds it. Model `CharGearReport{character, file, mtime_ns, spec, average,
  slots: [{slot, slot_name, raw_link, item_id, name, colour, quality,
  item_level, item_level_api, enchant_id, gem_ids, suffix_id, spec_id,
  bonus_ids, upgrade, crafter_removed}], empty_slots, notes}`. A record
  without `gear` (switched off with `/wowlab skip gear`, or a schema the
  reader does not know) says so and exits 1, as `char show` does for a
  missing file.
- **`wowlab char binds` (M14-06).** What each key does for one character:
  the join of the bindings (the account and character `bindings-cache.wtf`
  files through `wtfconfig`, and the addon's `bindings` section from
  `GetBindingKey`), the action bars (`actionbars`) and the spellbook
  (`spellbook`). The join exists today inside `bindscoach` (`command_slot`,
  `_spellbook`, the page rule of GLOSSARY "Action slot"); M14-06 lifts it
  into `wowlab_core.keymap`, used by both, with `binds coach` output
  byte-identical before and after. Per key: the command, the slot it
  presses on the default page, what that slot holds (a spell with its name
  and rank subtext from the spellbook, a macro by id, an item by id, a
  flyout, an equipment set), and which source said so: the file, the addon
  record, or both. Where the two sources disagree (a key in the file the
  client did not report, or the reverse) the row says so rather than
  choosing; §15.2 names that cross-check. Also: the filled slots no key
  reaches (the "clicked" ones the coach reports as cast-without-bind), and
  how many commands and keys the addon left out (`commands_left_out` and
  `keys_left_out` are counts, not lists). A character
  without a schema-3 record gets the file rows alone with "cannot place:
  no action-bar record", the two lab-addon rules of `macros check` being
  the precedent. Model `CharBindsReport{character, files, record_file,
  keys: [{key, command, slot, page_note, holds: {type, id, name, subtext}
  | null, sources}], unreached_slots, commands_left_out, keys_left_out,
  notes}`.
- **`wowlab char macros` (M14-07).** The macros of one character: every
  record of the account and character `macros-cache.txt` (`macros list`'s
  `MacroItem`, body kept line by line), each with the action slots that
  hold it and the keys that reach those slots (through `keymap`), and the
  `macros check` findings for it (`MacrosCheckReport`'s rules, unchanged,
  joined by macro). Which action-slot macro id names which file record is
  **[verify]** (§15.2: the macro index when the slot has no subtype,
  otherwise the spell or item id the macro shows now). Placement therefore
  has three states: `unconfirmed`, the slots the candidate rule would give,
  shown as "may sit at slot n (unconfirmed)"; `none`, no candidate slot;
  and `confirmed`, used only once a dated amendment in `docs/LAB_FORMATS.md`
  records the rule a capture confirmed. The ticket writes the owner's
  capture step into `docs/handoffs/`. Model `CharMacrosReport{character,
  files, macros: [{scope, id, name, icon, body_lines, complete, placement:
  {status, slots, keys, reason}, findings}], notes}`.

All three are read commands: no `--yes`, nothing written anywhere (L1), so
the UI's generic forms (M13-26) reach them the day they merge, and the
parity test needs no new exclusion. Each is a new leaf command, so each
ticket names the wiki page that documents it (`docs/AGENT_WORKFLOW.md`, "A
new command and the wiki"). `char show` is unchanged.

*Amended 2026-10-19 (M14-06, the final `CharBindsReport`):* `flavor_folder`, `account`, `character`, `chosen_by`, `files[{scope, path, mtime_ns, bind_lines, unknown_lines, note}]`, `record_file`, `record_mtime_ns`, `record_schema`, `record_error`, `keys[{key, command, slot, page_note, holds{type, id, sub_type, name, subtext} | null, does, sources, agreement ("both" | "file only" | "record only" | "not in a file" | "cleared" | null), disagrees, note}]`, `unreached_slots[{slot, page_note, unfollowed_page, holds, does}]`, `commands_left_out`, `keys_left_out`, `cannot_place`, `cannot_compare`, `notes`. One row per (key, command); a key only the record names and no file line mentions is "not in a file", not a disagreement; a file and the record putting one key on different commands mark both rows as disagreeing and name each other. M14-09's keys panel reads `does`, `agreement`, `disagrees`, `unreached_slots[].unfollowed_page` and `cannot_place`.

*As built, 2026-10-22 (M13-77):* `CharBindsReport` gains `left_out_note` after `keys_left_out`: the sentence `char binds` prints for the two counts, "Left out of the bindings record, counted with no list: N command(s) not named in plain upper case (a key bound straight to a spell, macro, item or click may be one), and N key(s) not printable ASCII.", null when the record has no bindings section. The text form prints the field, and the Keys panel shows it as given instead of rebuilding the sentence from the counts (§14.5 D3). The two counts stay.

*Amended 2026-10-19 (M14-07, the final `CharMacrosReport`):* `flavor_folder`, `account` (the Battle.net account folder name; local output only, ADR-0019), `character`, `chosen_by`, `files[{scope, path, mtime_ns, macros, unknown_lines}]`, `bindings_files` (`CharBindsFile`), `record_file`, `record_mtime_ns`, `record_schema`, `record_error`, `macros[{scope, file, position (1-based, file order), line (the VER header), id (the hex macro id, not the index), name, icon, body_lines, complete, bytes, characters, placement{status ("unconfirmed" | "none" | "confirmed"; no rule in M14 emits "confirmed"), candidate_index (the index the candidate numbering gives the record, not the client's), slots[{slot, page_note, unfollowed_page}], keys (keymap.KeyRow), reason}, findings (macrocheck.Finding), cannot_judge (macrocheck.CannotJudge)}]`, `cannot_judge` (not tied to one macro), `keys_incomplete` (why a bound key may be missing from `keys`; null when the bindings record is complete), `notes`. The candidate numbering is `macroplace.CANDIDATE_RULE`: the 120 offset is Retail's, from memory **[verify]**; counting records in file order is this tool's assumption **[verify]**; a `macros-cache.txt` older than the record moves every candidate. `docs/handoffs/M14-macro-place.md` is the owner's capture step that settles it.

*Amended 2026-11-04 (M16-36, `binds coach`'s inputs and defaults):* `binds coach` no longer picks its character as `char show` does. Without `--character` it judges the character whose `WowLab.lua` has the newest record schema, then, among those, the one written last (ties: the last by folder name, said); every character's record is read to learn its schema, and one that cannot be read ranks below any that can. The text names the reason on the record's line ("its record has the newest schema (4) of the 3 characters' records; 1/X was written later, at schema 3; choose another with --character"), and `BindsCoachReport` carries it as `chosen_because`, with `chosen_by` `"newest schema"` (was `"latest"`). The `char` commands (`char show`, `char gear`, `char binds`, `char macros`) keep the latest-written rule above. The combat log is chosen by the caster: without `--log`, the newest of the 10 newest logs under `Logs/` whose own casts have a source name with the character folder's first name (compared without case, after Unicode NFC; the log writes `<First>-<Realm>-`, a Forever folder `<First>-<Second>`, `docs/GLOSSARY.md` "Second name", so the first name is all the two share); when none has, the newest, with a warning naming whose casts it holds. Older logs are read up to 256 MiB in all: one larger than what is left of that is not read and the scan goes on to the smaller ones, and one that cannot be read is skipped; `scan_note` names those logs in one line and says that `--log FILE` reads one. When another character folder of the account has the same first name (a retail-style `<Realm>/<First>/` twin holding only `AddOns.txt` is the same character and does not count), a match is `"first name shared"` and a warning names the other folders. The character's folder is used even when it has no usable record. `--log` reads the log named and warns the same way on a mismatch. Your casts are still picked by the source flags alone (§15.2); the name only chooses the log. `CoachLog` gains `character_name`, `casters` (`CastCounts.source_names`, at most 16 kept), `caster_match` (`"matches"` | `"first name shared"` | `"does not match"` | `"no casts"` | `"no caster name"` | `"no character"`), `warning` and `scan_note`; its `chosen_by` gains `"caster name"`. Before any finding, the text says how many binding commands the record did not read (whether or not a key is bound to them) and how many keys whose name is not printable ASCII it left out (`commands_unseen`, `keys_unseen`, `unseen`), in `char binds`'s words and naming no addon, and always, also at 0 and 0, that a key bound straight to a spell or to an addon's button may be in neither count **[verify]**. "Bound, never cast" is withheld below a minimum sample of the player's casts in the log, `never_cast_min_casts` in the key-cost table, **200** in the shipped table (a short log leaves out spells cast once a fight or less): the report says "withheld" with the count and the minimum, `never_cast_withheld` is true, and its `cannot_judge` row gives the reason (text and JSON give the same "cannot judge" count). When the report is judged and lists a key, it adds the caveat that a spell cast rarely (a long buff, a resurrection, a long cooldown) can be missing from any log. A player can set it in their own table, from 1 to 100000.

*Amended 2026-11-10 (M16-31, `CharGearReport` in player terms):* `CharGearReport` gains three fields:
- `level`: the character's level, from the record's talent block (`player_level`), the value the dressing address already reads. The schema-4 `identity` carries no level.
- `level_absent`: the reason when there is no level.
- `names`: `{build, spec, race, class_name}`, the spec, race and class names for the installed build. They are read only from the game-data cache through `gamedata.cached_rows`, which never fetches and never writes (L1, ADR-0012), keyed by the installed version (L5), with the female name column used when the identity's sex is 1 and that column is non-empty. A table that is not cached, lacks the row, or is not valid UTF-8 leaves that name null, and the reader shows the id. No name is a constant (L6).

The text header always prints Level, Class, Race and Spec lines. A cached name is shown with its id in parentheses (`Class: Mage (class id 8)`). With an id but no cached name the line gives the id (`Class: MAGE (class id 8)`, `Race: race id 2`, `Spec: spec id 1482 (index 1, from C_SpecializationInfo)`; the Spec line read "Spec: id N" before). With no id it reads `Class: not recorded: <reason>`, and `Race: not recorded: as for Class` when the two reasons are the same. Without a level it reads `Level: not recorded: <level_absent>`. `--notes` gains the standing note "Spec is the client's specialization, not the talent points spent." The reason given when a record has no identity section now reads "this record predates the identity section; log in and out on this character with a current lab-addon (wowlab addon install lab updates it)" in `char show`, `char gear`, `looks import-char` and the dressing note. It names no schema number and no ticket.

### 16.3 The character in the UI

A fourth tab, **Character**, beside Explorer, Gaps and Commands, drawn
from the three models and `char list`. Read-only: it runs only read
commands, through the same `/api/run` as the explorer's previews, and it
offers no edit control in M14. *(Amended 2026-11-24, M21-03: one
exception, the **Your links** row. Its field and its Forget buttons run
`char link set` and `char link forget` through the confirm step; on
Confirm they write only wowlab's own `links.json` in the user data
directory, never the game folder, and the tab's intro says so.)* All rendering uses `textContent`; macro
bodies and item names are player text and are never interpreted as markup.

- **M14-08, the character and its gear.** A character picker from `char
  list --json --brief` (no records, since M13-72; folder labels, the file's time; the latest-written first),
  a header (the character label, spec id, the equipped and overall average
  item level, and the two notes `char show` prints about what the file is),
  and the gear laid out in the client's slot order: slot name, item name in
  its quality colour, item level, and a detail row on click with the item
  id, enchant, gems, bonus ids and the raw link with a copy button. An
  empty slot is drawn empty, and a record with no `gear` shows the
  command's reason. Nothing in the JavaScript knows a slot number's name or
  a colour's quality: both come from the model.
- **M14-09, keys and macros.** Two panels in the same tab. **Keys:** the
  rows of `char binds --json` as a table (key, what it does, source), a
  text filter, a "disagreements only" filter and the unreached-slots list.
  **Macros:** the rows of `char macros --json`, each with its body shown
  as lines, where it sits and which keys reach it, and its findings as the
  checker words them, with a "findings only" filter. Both panels say which
  files and which record they came from, with the file's time.
- **M14-04, the embedded page.** `looks page` shown inside the UI, as
  ADR-0029 names. Three facts of the server constrain the route: every
  response carries `frame-ancestors 'none'` (owner ruling 2026-10-15), the
  token is required on every request and lives only in the opened URL, and
  the UI's CSP allows its own inline script and style by hash, and `data:`
  fonts named by its own hashed code (`font-src data:`, ADR-0035; amended
  2026-10-27, M16-51), and nothing else. So the page is not served as a
  framable document. The default
  route: the page reads the file through the token-checked API (the server
  builds the path under the data directory's `pages/` itself, never from a
  request parameter) and puts the text into an `iframe` with
  `sandbox="allow-scripts"` and `srcdoc`; a `srcdoc` document inherits the
  UI's CSP, so the UI's `script-src` and `style-src` gain the hashes of the
  looks page's static script and style (`lookspage._SCRIPT`, `_STYLE`,
  already hashed by `lookspage` for its own CSP; the data block is
  `type="application/json"` and runs nothing). No header is loosened and no
  ruling changes; a test asserts the hashes match the templates. If the
  security review finds the route unsound, the fallback is the file's path
  with a copy button, which is what the CLI gives today, and the owner is
  asked for a ruling. The talents page is not built in M14: §14.3 is
  deferred (§14.8) and there is no `talents` command to embed; it returns
  with char-planner.

*Amended 2026-10-19 (M15-01 and M15-02, the first Wave 6 tickets, owner's ask of the same day):* the lab-addon records the character's identity (race id, body type, class id and file; schema 4, M15-01), since the gear report carried no race or class and the `customization` record exists only after a barber-shop visit. On that, the Character tab gains one button under the gear table, **See it dressed** (M15-02), which opens, in the player's own browser, an outside dressing room (one per game version on the site, from memory **[verify]**) at an address the CLI builds from the identity and the equipped items' item ids and bonus ids and returns in `char gear --json` as `dressing`. The address holds no name, realm, account, path or token. The Lab makes no request: the page sets the `href` of a static `<a target="_blank" rel="noopener noreferrer">` only when the parsed url is `https:` with exactly the site's origin, the CSP is unchanged, and clicking is the player's act (ADR-0019 and ADR-0031 amendments of 2026-10-19; the README and SECURITY trust-model sentences gain one clause saying so). The site's address grammar is undocumented, so the builder is graded on recorded examples with a provenance row and fails closed: when the identity is absent, no equipped item can be placed, or the site's version label for this client is unknown (chosen by the client's discovered major version, never a product code: L6), the button is replaced by the list of item ids with a Copy button. Whether a Forever-era character's items render there is **[verify]** until the owner tries it.

*As built, 2026-10-19 (M15-02):* the site's address grammar lives in the shipped data file `dressing_sites.toml` (the hash codec's alphabet, delimiters and field order as data, the site's slot table, one room per site version label) and is graded on two recorded examples in the derived fixture `macos-70450/derived/dressing-room.json`: addresses the site's own encoder produced in the conductor's browser for the two real 70450 characters, which the site then decoded into the same identity and items. Three facts the examples settled beyond the grammar as read from the site's script: the site drops the trailing zeros of the encoded fields (both examples end that way, so the builder trims them and the decoder reads an absent final field as 0); the address also carries the character's level (read from the record's talent block, else the site's default of 100 **[verify]**), so ADR-0019's amendment lists it; and the version band is a range at major.minor precision (`1.60` and above, below `2`, is the Forever room), narrower than "major version" on purpose, since a Classic Era client is also a 1.x version and was not tried. An address whose empty slots would need more than 116 compressed pairs is not built (the chained form of that compression is untested against the site: owner question); such a character gets the item-id list. The page's two test exemptions became four: the ticket's constant and `.href` assignment, plus the literal `new URL(value)` the ticket itself requires (its `url(` would otherwise trip the external-url marker) and the same constant in the parity test; each is pinned to exactly one occurrence. Whether the model draws in a real browser is still the owner's check.

*Amended 2026-11-10 (M16-31, the header in player terms):* the M14-08 header now shows Level, Class, Race and Spec. Level comes from `char gear --json`'s `level`. Class and race come from the record's `identity`, and the names come from `names` when a table is cached. Each name carries its id in a `title` tooltip. With no cache, the header shows the identity's `class_file` (for example `MAGE`), "race id N" and "spec id N". With no id, as on every schema 1–3 record, a row reads "not recorded: <reason>" ("as for Class" when race has the same reason), and a missing level reads "Level: not recorded: <reason>". "Spec id" becomes "Spec". The equipped and overall average item levels show one decimal, with the exact recorded value in `title`; a value that is not a number shows "not returned". The picker breaks an `mtime_ns` tie by the newest `record_schema` (§14.4). The JavaScript holds no class, race or spec name: every name comes from the model.

*Amended 2026-11-23 (M21-08, Copy for WoWSims):* `wowlab char sim-export [--out NAME]` writes one character as the JSON WoWSims' (wowsims/forever, MIT) individual sim reads in its Addon Import: `class`, `flavor`, `race`, `level`, `talents` (the sim's positional talent string) and `gear.items` (one `{id, enchant, random_suffix}` per sim slot, in the sim's slot order, `null` for an empty one). It prints the text alone on stdout; `--out` writes it to a plain file name in `<user data>/sim-exports/` (the only file the command writes; `wowlab ui` refuses `--out`). The format was read by hand from the pinned commit named in `simexport`'s docstring and is data in the shipped `wowsims_format.toml`; nothing is fetched at run time. The talent string needs the trait entry → TraitDefinition map, which is the game table `TraitNodeEntry` read from the cache only (`wowlab db2 fetch TraitNodeEntry`); without it the talents are left out and the command says how to get it. On Forever a random suffix is a bonus id, not the link's suffix field (GLOSSARY, "Random suffix"); the sim numbers its suffixes by that bonus list, and the ids it knows ship in the TOML (`[suffixes]`, from its `db.json`): the one bonus id in that set is `random_suffix`. When the record's build has no cached table, the install's is used and the note says so (`record_build` beside `talents_table_build` in `--json`). Of each item link, the item, enchant, suffix, gem and bonus fields are read; what of them the export cannot carry is listed (`left_out`), with the shirt and tabard (no sim slot), gems (the sim's `ItemSpec` has none at the pinned commit), a link suffix field, a bonus id that is not one of the sim's suffixes, and a talent not in the sim's trees. The other link fields (link level, specialization, item context, modifiers) are neither exported nor listed. One note, the same in the text output, `--json` and the page, says where to paste, that the import refuses another class, that WoWSims warns of an out-of-date addon (no `version`) and imports anyway, and, below level 60, that the sim warns and simulates a level 60 character (read from the sim's source at the pinned commit). The Character tab's **Copy for WoWSims** button runs it on a click and shows the text with a Copy button and that note; the page links nowhere and the CSP is unchanged. Whether WoWSims imports the recorded export is **[verify]** until the owner's check (M21-O2).

*Amended 2026-11-29 (M22-17, Open in WoWSims):* `char sim-export` also builds the same export as WoWSims' own share link (`wowlab_core.simlink`): the sim's spec page, `https://www.wowsims.com/forever/<class>/<spec>/` (`https://wowsims.com` answers 301 to it; the sim's pages name it as canonical), then `?i=` and the setting categories the message carries, then `#` and the `IndividualSimSettings` protobuf message in its binary form, zlib-wrapped deflate, standard base64 (`ui/sim/state/sim_links.ts` at the commit `wowsims_format.toml` names; `wowsimcli decodelink` reads the same). A minimal stdlib encoder writes only the player's class (the sim's Class enum, numbered by ChrClasses id), its talent string when the export has one, its equipment when the export has gear (one ItemSpec per sim slot, ItemSlot 0 to 16: item id, random suffix, enchant; an empty slot an empty ItemSpec, as the sim writes it) and both `api_version` fields (2 at the pinned commit; the page reads none from a link), in field-number order; the field numbers, the categories and the spec pages are `[link]` of `wowsims_format.toml`, each cited to the source line it was read from. The page applies exactly the categories `?i=` names and clears an applied one the message does not carry (an empty talent string, new empty gear), so `?i=` names `g` only when the export has gear and `t` only when it has a talent string (an empty one is no points); a category the export lacks is listed with the export's reason and the page keeps its own, and an export with neither gets no link. Applying Gear also resets the page's bonus stats and turns its item swap off, the page saves what it applied over that spec page's saved settings, and an item or enchant the sim does not know is left empty without a warning (the pasted text's import names it); the note says each of these. The race is left out and listed: a link can set it only under the Miscellaneous category, which also resets the spec's options, reaction time, distance from the target, professions and healing model; the pasted text carries it. The level is left out too (the message has no level; the sim models one). The page is the class's spec page of the talent tree with the most points (a tie goes to the first tree; a Discipline priest goes to the healer page, whose presets include a Discipline build; Feral Bear is never picked), or the class's default page without talent points, and the note names the class's other pages. `link_sites.toml` gains the `wowsims` site, so the page's allowlist holds its origin, and a `[sim]` section (`query` the `?i=` prefix, `categories` the letters a link may name, a rebuilt example); `links.wowsims_sim` checks the address as every outside link is checked (https, the exact origin, no user name or password, categories of `[sim] categories` in order, a hash of base64 characters only, which a URL parser keeps in a fragment). `--json` carries it as `link` (`SimLink`: the address or why there is none, what it carries, the page, how it was picked, what it leaves out, and its note); `--link` prints the address alone on stdout instead of the text (refused with `--out`); the text output gains two notes (the link's, and that `--link` prints it). The Copy for WoWSims panel draws **Open in WoWSims**, a static link of `page.html`, given the address only when it passes the page's check for the `wowsims` origin, with the note on one line under it; the CSP is unchanged and nothing is fetched: the settings travel after the `#`, which the browser does not send to the site. The ticket's oracle, a link the sim itself made for the same character, needs the sim: until the owner records one (`lab/core/tests/fixtures/wowsims/sim-link-oracle.toml`, with a provenance row; its test is skipped until then), the encoder is graded on a constructed round trip through a test-only reader written from the same `.proto` files, and the link is **[verify]**.

*Amended 2026-12-08 (M25-36, SimulationCraft profile; owner decision of 2026-12-08, profile export only):* the spike (2026-12-07) found SimulationCraft's Forever work in its own repository, `simulationcraft/simc-forever` (GPL-3.0), whose game data follows the live build (1.60.1.71309 at commit f5b13466e5, with hotfixes) but which publishes no binary (no release, tag, nightly or image: a player clones about 2 GB and builds it with CMake, C++20), and whose class models are early and uneven: at that commit warrior, paladin and druid are the most complete, priest is partial, rogue, shaman and hunter (no pet) minimal, warlock models four spells (Shadow Bolt, Immolate, Corruption, the Imp), and mage is an empty module. Mainline `simulationcraft/simc` does not support Forever. The owner chose to build only the profile: `wowlab char simc [--out NAME]` writes one character as a text profile for simc-forever (`wowlab_core.simcprofile`): `<class>="<name>"`, `level=`, `race=`, `spec=unknown` (as simc-forever's sample profiles, SimC addon exports, carry it), `class_talents=<entry>:<rank>/…` (each node with ranks bought, read with the loadout decoder, `talentstring.decode` and `apply` on the record's own tree, from the record's export string; without one, or when the decoder refuses it, from the record's nodes, `talents_from` saying which), then one line per filled slot, as the SimC addon writes it: `<slot>=,id=<item>` with `enchant_id=`, `gem_id=` (the link's four gem fields by position, an empty one 0, trailing zeros trimmed, `/`-separated), `bonus_id=` (every bonus id, `/`-separated), and, in the link's order, `drop_level=` and `content_tuning=` (the link modifiers of type 9 and 28), each when set. The link's suffix field, a second modifier of either type, other modifiers and ranked legacy talents (no simc-forever option for them was found) are listed in `left_out`, not written. The class, race and slot names and the two modifier types are data in the shipped `simc_format.toml`, read by hand from simc-forever and the SimC addon at the commits it pins (L6). ADR-0048 decision 4: the character's name is the only string from the install in the profile and is written only when it is 1 to 64 letters (`str.isalpha`), else `Unnamed` with the name listed; every other value is a whole number or a checked word from the shipped file; and `check_profile`, an allowlist, refuses before anything is printed or written a control or line-separator character, and any line but a blank, a `#` comment, or an option wowlab writes (a class or slot option of the shipped file, `level`, `race`, `spec`, `class_talents`) whose value is a quoted name of 1 to 64 letters on the class line and only `[A-Za-z0-9_,=:/.-]` on any other (so no space, `$`, quote, `output=`, `input=` or other option). The profile prints alone on stdout (`--json`: `CharSimcReport`, `profile` a `SimcProfile`); `--out` writes it through `simexport.write_export` to a plain file name in `<user data>/sim-exports/`, refused inside an install, and `wowlab ui` refuses `--out`. One note, the same in the text output, `--json` and the page, says that when its source was read (the pinned commit) simc-forever published no ready-made program, so the player builds it, and that some of its class models are early and simulate few spells or none; it names no class. The shipped file also records the game data build of the read commit (`[source] data_build`, 1.60.1.71309, from `client_data_version.inc`); when the record was saved by another build, or names none, the note and the default text output add that items or talents of another build or game version may not load (`data_build` in `--json`). The Character tab's **SimulationCraft profile** button runs it on a click and shows the text with a Copy button, what is left out, and that note. Nothing is fetched, nothing is sent, and no simc runs: the runner, `--set-path`, the result store and the DPS and stat-weights panel are a later ticket, waiting for simc-forever to ship binaries and model more classes.

*Amended 2026-11-24 (M21-07, Open my talents):* `char gear --json` gains `talents` (`TalentsLink`, after `saved_links` and before `flavor_folder`; `dressing` stays last): the address of the character's talents in WoW Forever Builds' talent calculator, `https://wowforeverbuilds.com/talents/<class>?b=<code>&race=<race>`, or no link and why, with the talent code (`ranks`), the build whose tables placed the talents beside the record's, a note when they differ, and, when the tables are not cached, the tables to download (`download`, for `download_build`). The code is, per tree in the order the game draws them (left to right), one rank digit per talent with the talents by row and then column, trailing zeros cut, empty trailing trees dropped, joined with `-` (read from the site's script on 2026-11-24; `link_sites.toml` `[talents]` holds its class and race words and its own check of a code). The ranks are the record's class talent config (`talents.class`, the spec active at the save, as `char sim-export` reads them; `talents.legacy` holds the candidates for Forever's separate Legacy system, whose system id 45 is **[verify]**). Where each talent sits comes from the game tables `TraitNode` (`PosX`, `PosY`), `TraitNodeGroup` and `TraitNodeGroupXTraitNode` (`gamedata.TALENT_TABLES`): wowlab takes the three groups of a class's trait tree that no other group contains as its three trees, an inference checked against the site's layout of all nine classes at 1.60.1.70888 (that these are the talent frame's display groups is **[verify]**). The ticket named `Talent` and `TalentTab`; on Forever those are still the classic tables and do not describe the layout the game draws (docs/DATA_SOURCES.md, 2026-11-24), so they are not read. The tables are read from the cache only, the record's build first, else the install's; `char gear` fetches nothing. A record without class talents, with no points spent, with a talent the tables do not hold or a rank over 9, a class the site does not name, or a client with no room in `dressing_sites.toml`'s band table gets no link and says why; a race the site does not name is left out of the address. The text output prints one line, `Talents on WoW Forever Builds: <address>` or `… no link: <why>`. The Character tab draws **Open my talents** as a static link of `page.html` beside Copy for WoWSims, given the address only when it passes the page's check for the `wowforeverbuilds` origin of `link_sites.toml`; when the tables are missing it shows the reason and a **Download the talent tables** button that runs `wowlab db2 fetch <table> --build <build>` for each table the report names, then `char gear` again. The CSP is unchanged and nothing is fetched from the site. The site does not refuse an address it cannot place: on load it caps ranks, drops talents whose prerequisites or row gate fail and rewrites the address bar, so the owner's check (M21-O2) is that after the page loads the address still reads `b=022` and the panel shows 2/5 Suppression and 2/5 Improved Corruption; until then the address is **[verify]**.

*Amended 2026-11-23 (M22-06, the Twink panel):* `wowlab char twink [--bracket N] [--weights NAME] [--top N]` and the Character tab's **Twink** panel show, for one character and one battleground level bracket, each equipment slot (the shirt and tabard left out) with its worn item, the best items the character could wear there at the bracket's top level, and the gap between the two scores. The brackets (19, 29, 39, 49, 59), each class's armour and weapon types, the stat names, the weight sets (warlock first, affliction its first set; a set is named for a talent build, since Forever's client reports one spec per class), the planner's words and the filters are the shipped `twink.toml`, which a `twink.toml` in the user config folder overrides value by value (a weight set as a whole). The default bracket is the first at or above the record's level. Candidates are items of `Item` with an `ItemSparse` row, of a type the class can use, admitted by the item's class and race masks, with a required level at or below the bracket's top level, uncommon to epic, not a test or retired item by name, not needing standing with a faction the character's race starts at Hated with (`Faction`), and not an item with no required level (0 or 1) more than `no_level_margin` (5) item levels above the bracket (mostly quest rewards, whose quest's level is the real gate; M22-08 gives the quest). An armour type a class learns later (`armor_from`: mail for hunters and shamans and plate for warriors and paladins at 40, **[verify]**) is left out below that level, judged at the bracket's top level; a one-handed weapon also fills the off hand from a class's `dual_wield_from` (rogues 10, warriors and hunters 20, **[verify]**), and an off-hand weapon fills nothing for a class that does not dual wield. A candidate with `Bonding` 1 is marked "binds when picked up". The notes count each kind left out, name where the player's own `twink.toml` goes, and say that items only the other side's quests or vendors give are not yet left out and that a crafted bind-on-pickup item needs its profession (both wait for M22-08's sources). Stat amounts are each stat's budget share (`StatPercentEditor`) of `RandPropPoints` at the item's level, quality and slot type, rounded half away from zero, plus a caster weapon's spell power (`Flags_4`), WoWSims' Forever sim's rules, **[verify]** against tooltips. A random suffix is a bonus list of the item's bonus tree (GLOSSARY, "Random suffix"); an item is scored with each, the best shown and the others listed. A worn item is scored the same way, with the link's bonus id that is a suffix list; one without an `ItemSparse` row (11231 of 19079 at 70888, among them most of the owner's random-suffix items) is listed as not scored: the server sends these items as hotfixes, which wago.tools' copy lacks; wowlab will read them from the client's hotfix cache (M22-23; GLOSSARY, "Hotfix cache"). Each item has a Wowhead address (the room of `dressing_sites.toml`, `/item=<id>`; `?bonus=<suffix>` only once `links.WOWHEAD_BONUS` is turned on after the owner's check, M21-O2; since M21-03 the address is built by `links.wowhead_item`), and the bracket has a planner address, `https://forevertwinking.com/planner?class=<class>&race=<race>&bracket=l<cap>` (the owner's history; the class and race words **[verify]**). Where an item comes from is M22-08's index; until then `twink.item_sources` knows none and the panel says "not known yet". The eight game tables are those of the installed client's version, downloaded once through `gamedata` (ADR-0022); nothing else is fetched. On the page the panel runs `char twink` only on **Show the gaps** or a change of either picker; the planner link and one Wowhead link (for the candidate the reader opens) are static links of `page.html`, given an address only when it parses, is https: and has exactly the origin of its site (since M21-03: the `link_origins` allowlist the server sends from `link_sites.toml`, `forevertwinking` and `wowhead`), through the page's one URL sink; a planner origin in the player's own `twink.toml` that is not `link_sites.toml`'s ForeverTwinking gets no link ("<origin> is not a site wowlab links to"); the CSP is unchanged. A kept character has no Twink panel. Set bonuses, weapon damage and armour are not scored.

*Amended 2026-11-30 (M22-30, item sources):* the M22-06 sentence "until then `twink.item_sources` knows none and the panel says 'not known yet'" is superseded. `twink.item_sources` is gone; `char twink` opens `lookup`'s index over the flavor folder's QuestieDB addon (read-only; nothing fetched) after the panel is built, asks it about every worn and listed item (`twink.item_ids`), and `twink.with_sources` lays the answer over the panel. Each candidate and worn item has `source` (words: the quests that reward it or hand it over, the NPCs that drop it with Questie's chance, the objects and items that hold it, the NPCs that sell it, three named per kind and the rest counted; or "Not known: …" saying why: no QuestieDB addon, one wowlab cannot read, the item not listed, or listed with no source) and `sources` (one `TwinkSource` per place: `kind`, `id`, `name`, `level`, `zone`, `chance`; at most `lookup.LIST_LIMIT`, 50, of each kind, with `source_counts` the true numbers); the panel has `sources_read`, `sources_absent` and `sources_detail`, and its sources note says where they were read or why not. `source` is null only on a panel built without the lookup. Text output puts a `from:` line under each item when QuestieDB was read, else one line for the panel; the page shows a candidate's source under "Where to get it" and a worn item's under its slot when QuestieDB was read. Zones are named only when `AreaTable` is cached for the version (`lookup --fetch`); `char twink` does not download it. From the review (security), `lookup.LookupIndex.item_sources` bounds what a crafted QuestieDB can cost: each source list keeps each id once and at most 50 entries (`ItemSources.totals`, the true numbers of a cut list), each NPC's and object's spawn table at most 20 zones (`places_total`), each NPC and object is built once per index, and the drops are ranked by chance before any NPC is built; `wowlab lookup` counts what it does not show from the true numbers. The detail views (`npc`, `object`, `quest`) cut every id list the same way (`starts`, `ends`, `started_by_*`, `finished_by_*`, `rewards`) and carry `totals`; the text output formats only the lines it shows. The drop tables are sorted once per index and those holding an item found once per item, so an item's drops cost its NPCs times the tables holding it; `questiedb.read_drop_tables` keeps at most `DROP_TABLES_LIMIT` (8) tables, never parsing the rest, and lists them as left out in one line per file.

*Amended 2026-11-24 (M22-23, the hotfix cache; ADR-0033 note of 2026-11-23):* `wowlab_core.hotfix` reads the flavor folder's `Cache/ADB/<locale>/DBCache.bin` (the locale of the game's `textLocale` setting when it has one, **[verify]**, else the newest; no linked `Cache`, `ADB` or locale folder is followed) read-only, from the install root one component at a time, within 32 MiB and 200,000 kept records (`docs/LAB_FORMATS.md` §16), keeps only the records of the tables a caller asks for among those `hotfix_layouts.toml` describes (`Item`, `ItemSparse` and `TraitNodeEntry`, matched by SStrHash of the name), and decodes each row with that file's field layout (read by hand from WoWDBDefs; it names no build). `gamedata.overlay_hotfixes` lays the rows over the cached tables of one build only when the cache's header names that build (the last part of the full build string) and each layout's columns are exactly the cached table's columns; records apply in file order, a later record of a row winning (**[verify]**; wowsims and DBCD sort by push id, which on the owner's file keeps an older copy of 15 rows), status 1 with data adds or replaces a row, 2 and 3 remove one and anything else is left alone (their meanings **[verify]**), a table with more than 50,000 records refuses the overlay, and every row read from the cache carries a source marker. The cache holds the rows the server has sent this game, at login or when it first showed an item, as the game last saved them; an item the game has never shown may be missing. Otherwise nothing is laid over the tables and the reason is kept (another build; a table not cached; columns that differ; a row that does not decode to its exact length; a file that cannot be read). The Twink panel uses it: each candidate and worn item says whether its stats came from the game tables or the hotfix cache (`stats_from` in `--json`, "stats from the hotfix cache" in the text and on the page), a note counts the items read from the cache or says why it was not read, and `hotfix_cache` in `--json` is the overlay's report. `doctor` prints one line per flavor with a cache: its build and how many rows it adds, replaces and removes, or why it is not used (`hotfix_cache` in `--json`), from wowlab's cached tables alone. `char sim-export` lays the cache over its `TraitNodeEntry` table the same way (33 rows in the owner's file at 71037), says ", with your game's hotfix cache's rows over it" beside the table it read the talents with only when the cache changed a row of it (at 71037 its 33 rows equal the table's), prints the reason when a cache is there and not used, and carries the report as `hotfix_cache` in `--json`. No key is read and nothing is decrypted.

*Amended 2026-11-29 (M22-10, pictures; ADR-0040 (1)):* the UI's CSP `img-src` is `'self' https://wow.zamimg.com https://render.worldofwarcraft.com`; every other directive is unchanged. `wowlab_core.pictures` builds every picture address: an item or spell icon as `https://wow.zamimg.com/images/wow/icons/medium/<icon>.jpg`, the icon read from the game tables cached for the client's version (`Item.IconFileDataID`, else the appearance's `ItemAppearance.DefaultIconFileDataID`; `SpellMisc.SpellIconFileDataID`; each named by `ManifestInterfaceData`, `docs/LAB_FORMATS.md` §9), lower-cased with `.blp` dropped and a single inner space as `-`, and only `[a-z0-9_-]` admitted; a portrait only as the render-host address a saved Blizzard profile holds (`bnet`, M22-11), its `avatar` first. Each is checked as `links` checks a link (https, the origin exactly, no user, password, port, query or fragment, no `.` or `..` segment, a URL parser writes it back unchanged); anything else is None. `char gear --json` gains `item_icons` (slot, url) and `icons_absent`, read from the cache only; `char twink` downloads the item icon tables (`pictures.ITEM_ICON_TABLES`) once with its own and gives each worn and candidate item an `icon`; a crew row of `crew list` (with or without `--no-links`) and `crew show` gains `portrait`, set only where a saved profile of that player holds one (`crew matches` looks none up). `char twink --json` gains `icons_absent`; its icon tables get one attempt each with a short deadline (`GameData.single_attempt`), and a failure is said on stderr and leaves the panel whole without icons. The server sends `image_origins` with the command list; the page shows a picture only for an address that passes the same check against those origins, in a box of fixed size drawn whether or not it loads (no network, a refused address, no icon), the picture hidden in its box when it fails; `img` gets an empty `alt`, `referrerPolicy = "no-referrer"` and lazy loading. The page names neither host. Spell icons are built by the library and shown nowhere yet.

*Amended 2026-11-30 (M22-28, the planner link through the one link builder; amends the M22-06 amendment above):*
- The "Plan on ForeverTwinking" address comes from `link_sites.toml`'s `twink_planner` template (site `forevertwinking`, room `forever`, `/planner?class={class_word}&race={race_word}&bracket=l{level}`) and is built by `links.build`, so it gets the same final check as every outside link. `twink.py` formats no address.
- `{level}` is the bracket's top level, from 1 to `[limits] level` (1000).
- The template's one example, `https://forevertwinking.com/planner?class=warlock&race=undead&bracket=l29`, is **[verify]**. Its shape is from the owner's browser history, not one of the owner's two M21-O1 addresses, and wowlab never opens the site: its terms bar automated agents.
- `twink.toml`'s `[planner]` holds only the class and race words, as `[planner.classes]` and `[planner.races]`. At load, `parse_config` takes what v0.4.0 took: 1 to 32 lowercase letters, digits and hyphens, so an older `twink.toml` keeps loading (owner ruling, 2026-11-30). Any other word is refused. `link_sites.toml`'s `planner_word` slug rule is stricter: letters and hyphens only. A word it refuses, such as one with a digit, loads but gets no link, with the builder's reason ("the planner's word for the class holds a character a name never has").
- A player's own `twink.toml` that still sets `[planner] origin` or `path`, as older releases' shipped copy did, is not refused (owner ruling, 2026-11-30). Those keys are ignored. One panel note, in the text's notes and in `--json`, names both keys and says the address is now wowlab's own (`link_sites.toml`).
- The sentence above about a planner origin that is not ForeverTwinking's no longer applies.
- A client with no `forever` room gets no planner link ("ForeverTwinking has no pages wowlab knows for this game version").
- The page's checks (`outsideAddress` against the `forevertwinking` origin, the one URL sink) and the link's text are unchanged.

### 16.4 What is known, and what is [verify]

- **Item links.** `docs/LAB_FORMATS.md` §4.2 and its amendments: the
  committed `WowLab.lua` files carry 38 links in all (nine in each of the
  three 70009 and 70058 files, eleven in the 70425 capture), every one in the named
  colour form `|cnIQn:` and none with a crafter; the `|cffRRGGBB` form is
  unobserved and is covered by a labelled constructed boundary test only.
  The field positions after the item id are **[verify]** against community
  documentation, and the parser keeps every field raw. The specialization
  field matched `spec.id` in the 70009 captures (`docs/LAB_FORMATS.md`,
  M11-23 follow-up table, "Spec found by testing for the API") and again in
  the 70425 capture (`:15:1490:`). Note, 2026-10-18 (M14-05): "none with
  a crafter" holds for the links as stored, but one 70425 slot (15) has
  `crafter_removed = true`: its crafter field is blank because the addon
  removed a GUID-shaped run before storing the link (`docs/LAB_FORMATS.md`,
  item-link entry of that date).
- **Slot names and quality words** are game knowledge the client does not
  write into the record. They ship as a data file with **[verify]** marks,
  overridable from the user config directory as `binds_coach_costs.toml`
  is, and the output says it is a default. A later schema may record the
  client's own slot names; that is not filed.
- **Bindings on disk versus bindings reported.** The account file is the
  one the client keeps; the character file exists only with
  character-specific bindings on (`docs/LAB_FILE_MAP.md`). The addon
  reports what `GetBindingKey` returned at save time. Neither is "the
  truth"; the view shows both and marks disagreement.
- **Macro placement** is **[verify]** (§16.2).
- **Persistence of edits** to `bindings-cache.wtf` and `macros-cache.txt`
  is unknown (the file map says "server may replace"); M13-07's runbook
  settles macros, and §16.5 adds the same test for bindings. Nothing in
  M14 depends on the answer.

### 16.5 The road to modify and optimize (for the owner's next pick)

The owner's intent is that the character view becomes the place where
bindings and macros are changed and improved, with a model's help. That is
not M14 work: it needs two owner tests, the writers, and one new ADR. It is
written here so that the next wave pick is one step, and so that M14 builds
nothing that has to be undone. Each item below is a ticket shape, not a
ticket (ADR-0024, §11).

**F1. Two persistence tests, owner-run.** M13-07's runbook for
`macros-cache.txt`, and a twin for `bindings-cache.wtf`
(`docs/handoffs/M14-binds-persist.md`, written by the conductor in M14):
with the client closed, change one binding in the file, log in, and record
whether the change persists and whether the client rewrote the file, once
with binding sync on and once off. The answers go into
`docs/LAB_FORMATS.md` §6 and §7 as dated amendments. Nothing that writes
these files is built before its answer is in.

**F2. The writers, through `guard`.** If an edit persists, a writer for
`bindings-cache.wtf` and one for `macros-cache.txt` in `wtfconfig`,
lossless (L4: only the lines that change are rewritten, every other byte
kept), each applied by a `guard` transaction with `--yes`, a snapshot
first and `wowlab undo` after (L2, ADR-0021). These are the writers
`docs/LAB_IDEAS.md` says **keybind-coach**, **macro-doctor** and
**wow-as-code** share. The commands are `wowlab binds coach --apply` (the
name the Wave 4 review used) and `wowlab macros fix` (M13-07), each taking
a *proposal file* (F3), each printing
its plan without `--yes`, and each reaching the UI through the confirm
flow of §16.1 with nothing UI-specific added. If the server replaces the
file, no writer is built: the same commands print the corrected text for
the player to apply in game, as M13-07 already provides for.
*Amended 2026-11-17 (M13-07, owner decision in session):* `macros fix` was built before F3, with no proposal file. It fixes only the findings `macros check` marks fixable: a `#showtooltip` or `#show` line that is not first moves to line 1. A proposal-file form waits for F3. It writes, because §7 of `LAB_FORMATS.md` (2026-11-12) saw a character's offline macro edit survive login; account macros were not tested, and its plan says so.

**F3. The proposal format, and its validator.** A proposal is a small
document (TOML, like the Lab's other data files) that names the character
and lists changes: `bind KEY COMMAND`, `unbind KEY`, `macro set NAME body`,
`macro add`, `macro remove`. `wowlab_core.proposal` parses it and validates
it against the character's own data before any plan is made: the key names
the client accepts, the binding commands the record lists, spell names in
the spellbook, the 255 limit (with the count `macros check` uses), no
duplicate names, balanced brackets. A proposal that fails validation is
refused with every reason, and nothing is planned. The validator is Python,
graded on labelled constructed proposals (hostile cases included: a
command with a shell character, a key of a thousand characters, a body
with `|` escape sequences), and it is the only path from any suggestion,
human or model, to a `guard` plan. **A proposal is data, never
instructions**: the same rule ADR-0031 sets for strangers' text.

**F4. The advice packet and the model (ADR-0032, accepted 2026-10-18, both stages).** How a model
gets to see the character's data is the one question the Lab's rules do
not already answer: ADR-0019 and ADR-0031 say nothing read from an install
is ever uploaded, and that sentence is on the README's first screen.
ADR-0032 sets two stages; the owner accepted both on 2026-10-18, and the
second is built after the first:

- *Stage one, no upload:* `wowlab char advise` writes an **advice packet**,
  one self-contained text file under the data directory: the gear, keys
  and macros reports in a compact form, the coach's and the checker's
  findings, the cost table in use, and the proposal grammar of F3 with
  three worked examples. The player gives it to whichever assistant they
  use, in a browser, by hand, and brings a proposal file back; `binds
  coach --apply` and `macros fix` validate it (F3) and plan it. The Lab
  makes no network request and holds no key. The UI shows the packet with a copy
  button and a drop target for the proposal, and the confirm flow does the
  rest. This stage needs no change to any accepted ADR.
- *Stage two, opt-in, if the owner accepts it:* a `wowlab char advise
  --send` that posts the same packet, redacted by `wowlab_core.redact`
  (account-level identifiers only: the account folder, email, BattleTag and
  home path; character, realm and guild names go as they are, ADR-0032 as
  amended 2026-11-23; the packet never held a GUID or a path), to a hosted model the player configured, with the player's
  own key from the user config directory, never from the environment of a
  child run and never logged. It is off until configured, it shows the
  exact bytes before sending, it sends nothing else, ever, and it is never
  run by a test or a workflow (ADR-0012's live-service rule). The reply is
  parsed as a proposal (F3) and validated like any other; a reply that is
  not a valid proposal is shown as text and nothing is planned. The README
  sentence changes to name this one exception and its switch, and so does
  "the only network traffic is fetching public game tables" (ADR-0019,
  ADR-0022, ADR-0031 and `.claude/rules/lab.md`), which gains the same
  exception. This stage is the amendment to ADR-0019 that ADR-0032
  proposes.

*Amended 2026-12-06 (M25-20):* stage one writes the packet to
`<user data>/wowlab/advice/<flavor>/<account>/<realm>/<character>.txt`,
replaced whole on each run, never inside an install; each folder name is
checked and an install folder is refused before and after the folder is
made. `wowlab char proposal` checks a reply and writes nothing.

Why staged this way: F3 is the part that has to be right under L2 and L4
whichever stage the owner picks, and stage one exercises it in full with
the trust model untouched. *The owner accepted both stages on 2026-10-18
(ADR-0032, Accepted).* Stage two is still built after stage one, off until
configured.

**F5. The views become editable.** Only after F2 and F3: the Keys and
Macros panels gain an editor whose output is a proposal file, never a
direct write; the proposal goes through the validator and the confirm flow
like one written by hand. Gear is never edited: the client owns it (ADR-
0023).
*Amended 2026-12-07 (M25-44):* `binds coach` gains three reports judged
from the lab-addon record's bindings alone, with no log: an action button
on more than one key, on a modifier with a key bound to a movement command
(`MOVEFORWARD`, `MOVEBACKWARD`, `STRAFELEFT`, `STRAFERIGHT`, `TURNLEFT`,
`TURNRIGHT`, `JUMP`; `MOVEANDSTEER` waits for a capture that shows it), and
on two or more modifiers. When the record leaves out a bar's worth of
commands (an action-bar addon's keys), no fix moves a button, since no key
can be called free; below that, the report says a key a fix calls free may
be bound through a command the record leaves out. A key the bindings file
the game loads for the character binds (the file `bindings_in_use` names,
read as data) is never free, so an addon's click key the record does not
list is not offered; when that file cannot be read, a schema-5 record's
report says a key a fix calls free may be bound to an action-bar addon's
button. `char macros` marks a
character macro on no bar (`on_no_bar`) and an account macro on none of this
character's bars apart (`shared_on_no_bar`): an account macro is never
offered for removal. Every finding of the coach
carries a fix, the changes of a proposal, or says why it has none: a button
moves to the cheapest key the record shows free that costs less than the
cost table's high-cost mark (never `BUTTON1` or `BUTTON2`, nor a modifier on
a movement key); a duplicate keeps its cheapest key that is itself no
finding; a key bound to a spell never cast is unbound. A spell cast with no
key has no fix, because the validator (F3) accepts only commands the record
lists with a key. The Keybinds view shows the findings, marks their keys on
the map, and its Fix adds the changes to the proposal it checks and
confirms. It also copies another character's keys (one change per key that
differs, for the commands this character's record lists), lists the macros
`char macros` marks `on_no_bar` with a Remove each, and prints a cheat
sheet.

*Amendment (2026-10-21, owner decisions on the outside evaluation; ADR-0032
and ADR-0013 amendments of the same date, accepted):* rules written before
F3 and F4 are ticketed.
- **F1.** The two persistence tests also ask whether the edit-mode cache is
  kept, and whether `Config.wtf` is synced. They run on the launch client
  (M16-05).
- **F3.** Every macro line is classified. `/run`, `/script`, `/console`, and
  `/click` on a frame the record does not list are code. A proposal that
  adds or changes a code line is refused, unless the line is byte-identical
  to one in the player's current macro. Labelled hostile cases cover each
  verb. `wowlab_core.proposal` is load-bearing: a `[TEST]` ticket lands its
  graders first (ADR-0013).
  *Amended 2026-12-01 (conductor ruling during M25-17T, from the real
  `macos-70888` capture; owner to confirm):* the capture holds 26 macros
  named `" "`, so the client allows blank and duplicate names. "No duplicate
  names" above is struck, and so is the `NAME` in `macro set NAME body`. `macro set` and `macro remove` address a macro by
  scope and its `VER` line's id, never by name; an ambiguous or unknown
  address is refused. The spellbook and code-line rules apply only to new or
  changed lines, so a real macro that casts a spell the record does not list
  stays editable. `/dump` and `/tinspect` (client keys `DUMP` and
  `TABLEINSPECT`, every localized spelling, as for the others) are code. A
  patch diff is a plain unified diff: `diff --git`, rename, mode and binary
  headers are refused, and the advice packet (M25-20) says so. The
  byte-identical exception for a code line is read narrowly: the line must
  already be in the *same* macro, so a code line cannot be copied into another
  macro or to another character. Graders: `lab/core/tests/test_proposal.py`.
- **F4, stage two.** The key is stored in the OS keychain, or in a file
  created 0600 in a format `luadata` refuses. Only `https:` endpoints are
  accepted, with no redirects. `char advise --send` is not offered by
  `/api/run` until a confirm shape shows the exact request body. Other
  players' names in macro lines are replaced with placeholders in the sent
  packet.

### 16.6 Decisions for the owner

Each has a default and the work is planned on it. *The owner accepted every
default on 2026-10-18, one by one: F-A (with the ADR-0029 amendment), F-B,
F-C, F-D (strengthened the same day by the `--expect` pin in §16.1, from
the automated review's finding), F-E (ADR-0032, both stages) and F-F
("build regardless").*

- **F-A. Where the character lives.** Default: a Character tab in `wowlab
  ui`, drawn from `--json` models (§16.3), the explorer's pattern.
  Alternative: a static page like `looks page` (ADR-0027), embedded, which
  is what ADR-0029's 2026-10-15 amendment named. The tab is chosen because
  the later editing stage (F5) needs the server, and because a page would
  duplicate the explorer's JSON rendering. The default is a dated
  amendment under ADR-0029 and takes effect with the owner's word on the
  plan PR.
- **F-B. New commands or a wider `char show`.** Default: three new leaf
  commands (§16.2), each small and each with its own model. Alternative:
  new sections on `CharShowReport`. New commands are chosen so that the
  joins are testable alone and `char show --json` stays what it is for
  scripts (ADR-0031: `--json` is an interface).
- **F-C. Slot names and quality words.** Default: a shipped data file with
  **[verify]** marks and a user override (§16.4). Alternative: a schema-4
  addon change recording the client's own slot names and quality names,
  which needs an owner capture first.
- **F-D. The confirm token.** Default: one-time, per plan, bound to the
  argv (§16.1). Alternative: re-running the plan at confirm time and
  comparing; costs a third process per write and still needs a binding.
- **F-E. The model, stage one or both.** ADR-0032 (§16.5 F4). Default:
  stage one in the next wave; stage two only if the owner accepts the ADR
  as a whole. Not an M14 decision; recorded here so it is not forgotten.
- **F-F. The gate and personal mode.** The Wave 4 review tied the apply
  halves to the gate (M13-13). Default: §16.5 is built whether or not the
  gate passes, since it serves the owner's own install first; what the
  gate decides is whether it is released. The owner may rule otherwise.

### 16.7 Tickets and order

| Ticket | What | Who | Size |
|---|---|---|---|
| M14-01 | Wave 5 opens: the M13 follow-ups are on `main` | conductor | XS |
| M14-02 | The confirm flow, on `snap gc` and `doctor --yes` (§16.1) | implementer; `security-reviewer` | M |
| M14-03 | The confirm flow, on the six install writes; `--expect` on `undo` and `sv merge` (§16.1) | implementer; `security-reviewer` | M |
| M14-04 | `looks page` embedded in the UI (§16.3) | implementer; `security-reviewer` | S |
| M14-05 | `wowlab char gear` and `wowlab_core.itemlink` (§16.2) | implementer; `domain-reviewer` | S |
| M14-06 | `wowlab_core.keymap` and `wowlab char binds` (§16.2) | implementer; `domain-reviewer` | M |
| M14-07 | `wowlab char macros` (§16.2) | implementer; `domain-reviewer` | S |
| M14-08 | The Character tab: picker, header, gear (§16.3) | implementer; `security-reviewer` | M |
| M14-09 | The Character tab: keys and macros (§16.3) | implementer; `security-reviewer` | M |
| M14-10 | Wave 5 review | conductor | S |

```
M14-01 ─┬─ M14-02 confirm (store) ─┬─ M14-03 confirm (installs) ──────────────────────┐
        │                          ├─ M14-04 looks page embed ────────────────────────┤
        │                          └──────────────┐                                    │
        ├─ M14-05 char gear ──────────────────────┴─ M14-08 tab: gear ─┐               │
        └─ M14-06 keymap, char binds ─┬─ M14-07 char macros ─┐         │               │
                                      └──────────────────────┴─────────┴─ M14-09 tab: keys, macros ─┴─ M14-10 review
```

*Opened 2026-10-18 at dafd223 (M14-01: the twelve M13 follow-ups merged, #269–#281; the `--yes` set is the eight of §16.1; `lab (windows)` green on `main`).* *Amended 2026-10-18 (owner: "want the gear view sooner"):* the UI queue is M14-02, M14-08, M14-03, M14-04, M14-09, so the Character tab's gear view lands before the install-write confirmations and the looks page; the dependency graph is unchanged.

M14-02, M14-05 and M14-06 are independent and dispatch together. Every
ticket that touches `ui/__init__.py` or the templates (M14-02, M14-03,
M14-04, M14-08, M14-09) edits the same three files, which is the named
collision AGENTS.md allows as a reason to hold one back: the conductor runs
them one at a time, in that order as amended above (2026-10-18), while the CLI tickets run beside them.
`wowlab_core.ui` is no longer in the graders-first set (AGENTS.md, owner
decision 2026-10-17), so no M14 ticket has a `T` twin; `security-reviewer`
reviews every ticket that touches the server or its templates, and
`domain-reviewer` every one that tells the player what a slot, key or macro
is. v0.2 carries all of M14 and the `--json` changes M13-47 guards.

## 17. Wave 6 (M15): character-studio, the data half

Picked by the owner on 2026-10-19 after the Wave 5 review
(`docs/handoffs/M14-review.md`): **character-studio** from
`docs/LAB_IDEAS.md`, the player's character rendered in the browser from
the player's own game files, with its gear. It is size L, so it is two
waves. This wave is the data half: it ends in `wowlab char model`, which
turns a recorded character into a standard glTF file under the data
directory, headless and graded by pytest, with no 3D on screen. Wave 7
(§17.8) puts it in the Character tab. Decisions: ADR-0033 (the archives are
read, read-only, in pure Python; how asset-format parsers are graded) and
ADR-0034 (a vendored three.js for Wave 7), both accepted by the owner on 2026-10-19 after the plan PR's reviews. The owner asked whether `Data/` could also be edited; L7 stands
as written and the reasons are in ADR-0033. L1 to L8 apply to every
ticket, with L8's asset-format exception. The dressing-room link
(M15-01, M15-02; §16.3's 2026-10-19 amendment) opened the wave because it
needs nothing below.

Everything in this section rests on a read-only research pass of
2026-10-19 against the owner's install, then at build 1.60.1.70450 (the Battle.net agent patched the client from 70425 that day), and on the reference wiki
(wowdev.wiki) and the MIT-licensed wow.export as the cross-check. Every
number quoted is measured there; every claim from memory is **[verify]**
(§17.7). Code is written clean-room from the wiki and WoWDBDefs; nothing is
copied from TACT.Net (GPL-3.0) or WoWFormatLib (no licence).

### 17.1 `casc` — the install's archives, read-only (ADR-0033)

`wowlab_core.casc` opens the install's `Data/`, which every product in the
install shares (`docs/LAB_FILE_MAP.md`; only the build config is per
product), and reads a file by its file data id for one flavor's build. The
chain, every step of it already parsed by the research spike with the
stdlib only (`struct`, `zlib`, `hashlib`, `bisect`, `array`):

1. **`.build.info`** (the Lab's `install` module already reads it): the
   flavor's `.flavor.info` gives the product, which picks the `Active` row
   of `.build.info` (a count other than one is reported, never guessed);
   that row's build key names `Data/config/<k[0:2]>/<k[2:4]>/<k>`, the
   build config, `key = value` text, with `root` (a content key) and
   `encoding` (a content key and an encoding key). The Battle.net agent
   writes `.build.info` and the configs; the game client reads them.
2. **The local index**, `Data/data/*.idx`: sixteen buckets, one file
   version per bucket on this install (1,042,994 entries for the whole
   install, every product together, read in 1.0 s); each 18-byte entry
   maps the first nine bytes of an encoding key to archive number, offset
   and size (the five-byte big-endian field: ten bits of archive, thirty
   of offset). The bucket of a key: `x = k[0] ^ … ^ k[8]`,
   `bucket = (x & 0xF) ^ (x >> 4)`. The header's hash and the entries'
   hash are checked, and the `4/5/9/30` spec is read from the header, so a
   half-written file is refused. `shmem` (recreated by the game client at
   start; a template after an agent update) and `index.lock.0` are never
   opened for writing, never created, never locked, and `shmem` is not read
   either: which `.idx` version wins when two of one bucket exist is
   **[verify]** (the spike found one; the reader takes the newest by version
   number, as CascLib does from memory, and says so in its report). The
   index files are read into memory and closed at once.
3. **The archive** `data.NNN` at that offset: a 30-byte record header,
   then **BLTE**: a chunk table and blocks, each with a mode byte: `N` raw,
   `Z` zlib, `4` LZ4, `F` recursive, `E` encrypted. The reader decodes `N`
   and `Z`; `4`, `F` and `E` raise typed errors (`UnsupportedBlockMode`,
   `EncryptedContent(key_name)`) and are reported, never guessed and never
   decrypted (ADR-0033: no key list, no `DBCache.bin` scraping). The spike
   met 4,775 blocks: `N` and `Z` only; a later census found `E` blocks too
   (M15-04, 2026-10-19: 19 Salsa20 blocks in 9 of 4,079 sampled records of
   the install's archives, every product's records the local index lists;
   `docs/LAB_FORMATS.md` §10, amendment of 2026-10-19), and still no `4` or
   `F`. An archive is opened for the length
   of one read and closed; no handle or memory map outlives a command, so
   the agent or the client can replace or extend a file at any time (on
   Windows an open handle or mapping would block that; a Windows `@live`
   check, **[verify]**).
4. **Encoding** (141.6 MB decoded in 0.2 s) maps a content key to its
   encoding keys: one content key may have several (an encrypted and a
   plain copy, for one), and the reader tries each against the index; a
   22-byte header, a page index, 4 KB pages; a lookup is a `bisect` over
   the page index and a scan of one page. No two-million-entry dictionary
   is built.
5. **Root** (50.5 MB, parsed in 0.6 s; **version 2** here, the format of
   11.1.0+) maps file data ids to content keys in blocks with locale and
   content flags; blocks for other locales and platforms are skipped (the
   `0x108` mask on macOS, `0x110` on Windows, and `LowViolence` `0x80`),
   the locale read from `.build.info`'s `Tags` column and the platform from
   the install's own layout (the client bundle on macOS, the executable on
   Windows), never a constant (L6); a file in a block flagged `Encrypted`
   (26 of 916) is tried through its other encoding keys before it is
   reported encrypted. Whether any of the player's own gear is encrypted
   is **[verify]**; none was met.

**Integrity for free.** The root's content key is the MD5 of the decoded
file, so every read is checked against it; on a mismatch the reader
re-opens the index once and reports if it persists, on every read, since
the agent (patches, background downloads, Scan and Repair) and the client
(streaming) both write `.idx` files and archives.

**Performance targets (§6.4, ADR-0020):** the index loaded in at most
2 s; open in at most 5 s; three hundred files read in at most 10 s;
resident memory measured and reported in the ticket (the spike: open 1.9 s
on Python 3.9; the 29.7 MB `humanmale_hd.m2`, its skin and three textures
in under 0.2 s; RSS not measured, expected a few hundred MB from the
encoding bytes and the two indexes; a sorted `array` with `bisect` is the
first optimisation). Missing a target is a stop-and-ask, not a C
extension. Windows is unmeasured: the research ran on macOS only.

**Four states for a file.** A file data id the plan asks for is *local*
(in the root and the index), *not in your client's local files* (in this
product's root but not in the index: content the client has not fetched;
whether and when it would is **[verify]**), *not part of this game
version's files* (a table row for content this product does not ship: not
in the root at all), or *encrypted*. The research sampled 300
`ModelFileData` rows: 178 local, 119 not in the root, 3 in the root but
not local; the 300 `TextureFileData` rows (128 local) were not split that
way, and 73 of the 77 `ChrModel` rows had local models (which races
Forever lets a player choose is not checked). So "the install streams" is
**[verify]** until the middle group is shown to be large; what is settled
is that the player's own gear, which the client has drawn, is expected
local, that the Lab never fetches from Blizzard's CDN (ADR-0033: no
network source is added), and that an outfit designer over arbitrary items
is out of both waves.
*Note, 2026-10-19 (M15-05, `lab/core/tests/fixtures/macos-70450/derived/casc-files.json`):* the reader's
census settles the question for this install at 70450. The middle state
holds 20 of the 1,243,524 ids the root gives for enUS on macOS (16 listed
only in rows with content bit `0x1`, whose content this client had not
fetched; 4 in one block flagged `Install`, meaning **[verify]**), and none of
300 sampled `ModelFileData` ids (157 local, 143 with no row taken for
enUS on macOS). The
spike's "3 in the root but not local" were probably `0x1` rows of ids
whose other row is local, which the reader now tries next. Whether a
partly downloaded install shows more is **[verify]**.
*Note, 2026-11-18 (M15-06 domain review):* the state names stay four, but
an id this product's root lists only in blocks this client skips (another
language or platform, or low violence) is part of this game version, so its
`not_in_build` stat says "not among the files this client loads for your
language and platform", and one listed only for the speech language "listed
only for your speech language, which wowlab does not read"; "not part of
this game version's files" stays for an id the root does not list. Every
*not in your client's local files* stat says the file is part of this game
version but not on this computer, that wowlab never downloads game files,
and that whether the game fetches it later is **[verify]**.

**What it writes:** nothing inside the install (L1). Decoded files go under
the data directory, `casc/<product>-<build>/`, keyed by product and build
(two products may share a version string) and never overwritten (L5): `wowlab casc cat --fdid N` writes `files/<fdid>-<ckey8>.bin` there by default (the content key's first eight hex digits in the name, so a patched file lands beside the old one; a repeat with the same key writes nothing and says so), `--out` may name another path inside the same folder or stdout, and the later modules share the same cache; both parts of the folder name are discovered strings checked as safe folder names. One subfolder is
exempt from never-overwrite: `characters/`, which holds derived output
that `char model` re-makes on request (§17.6).
*Note, 2026-11-17 (M15-06, as built):* the folder is
`casc/<product>-<version>/`, the version string being the build's (GLOSSARY
"Build": the full four-part version string, since the last number alone is
not unique; two products may share it, so the product is in the name); each
part may hold only letters, digits, `_` and `.`, and may not end in `.`. A
relative `--out` is taken inside that folder, an absolute one must be inside
it; refused, with nothing written: a path outside it as written or with
links resolved; a path whose first part is `files` or `characters`, in any
letter case and with trailing dots and spaces ignored, whatever follows
(reserved names of the shared cache: `files/` holds only the default names,
`characters/` is `char model`'s); a path with a part that ends in a dot or
a space or holds a `:` (Windows reads those as another name); a path in an
install; a path through a link or a file below `casc/`; a folder; and
`--out -` with `--json` or when the output is a terminal (binary bytes would
reach it). An existing file is "already extracted" only when its size and
MD5 are the file's; any other file there is refused, never replaced, and a
repeat finds the default file before decoding anything. The final name is
never written directly: a temp file beside it is published by a hard link
or, without hard links, by a rename, which on Windows refuses an existing
name and elsewhere follows a last check that the name is free, so a killed run
leaves only a temp file, and the next write into that folder removes temp
files older than a day.
*Note, 2026-11-19 (M15-25, as built):* `characters/` nests one folder per
part, `characters/<account>/<realm>/<character>.glb` with the PNGs beside it
as `<character>.<part>.png`, replacing M15-11's joined
`characters/<account>/<realm>-<character>.glb`, under which realm `A-B` with
character `C` and realm `A` with character `B-C` shared one name, and one
run replaced and removed the other's files. Each part is still checked as a
safe file name. A name on the way down that differs from the wanted one only
by letter case or Unicode normalisation is refused with nothing written,
rather than written into: APFS folds both case and normalisation (fully, so
`ß` and `ss`, `ς` and `σ` are one name there); NTFS and exFAT fold letter
case only, by a one-to-one uppercase table (so `ı` and `i` are one name
there). Two keys are compared, the full case fold of the canonical form and
the per-character uppercase, and sharing either refuses. On a case-sensitive
volume two folders that differ only by case are refused too, by choice, so
every machine gives the same answer. A listed name that is the wanted one in
another normalisation and is the very entry the wanted name opens is the
volume's own spelling of it (HFS+ keeps names decomposed) and is not a twin;
a folder on the way that exists but cannot be listed is refused. Files a run
of M15-11's layout left at the old joined names are not moved or removed.

**In the UI.** `wowlab ui` offers every command the CLI tree has (§15.6),
so `casc stat` appears in the Commands tab as a plain read when M15-06
merges, and `casc cat` and `char model` appear with their `--out` refused
as `looks page --out` is (owner ruling of 2026-10-15) and binary output to
stdout refused: in the UI they write only to their default place under the
data directory. Each ticket states this and gets `security-reviewer` for
the exposure.

### 17.2 `blp` — textures

BLP2: a 148-byte header (encoding 1 palette, 2 DXT, 3 BGRA; alpha depth 0,
1, 4 or 8; mip offsets and sizes), a 1024-byte palette, then mips. The
decoder returns mip 0 as RGBA rows and a PNG writer (stdlib: `zlib`,
`crc32`) writes it. DXT1 and DXT5 are what every character texture sampled
used (*note, 2026-11-17, M15-07:* not at 1.60.1.70959, where 86 of 300
sampled character customization textures are palette textures;
`macos-70959/derived/blp.json`, `docs/LAB_FORMATS.md` §11, amendment of
2026-11-17). Two sources disagree on the DXT choice: the wiki says the alpha
type alone decides (0 → DXT1, 1 → DXT3, 7 → DXT5), wow.export says the
alpha depth decides first (`alphaDepth > 1 ? (alphaType == 7 ? DXT5 :
DXT3) : DXT1`); they differ for depth 8 with type 0, depth 1 with type 1, depth 4 with type 0, depth 0 with type 1, and depth 0 or 1 with type 7, so the decoder refuses, naming both values, any texture where the
two rules disagree, until a real texture settles it (**[verify]**; the
derived fixtures record both fields). Palette and BGRA are implemented
from the wiki with the 4-bit alpha case **[verify]**; BC5 (alpha type 11)
is refused with a typed error. The header's width and height bound every allocation (a
stated cap; hostile headers are refused). **Target:** a 1024² DXT1 decode
in at most 0.5 s (measured 0.15 s in pure Python).

### 17.3 `m2` — models and skins

The modern chunked M2 (`MD21`, `SFID`, `TXID`, `AFID`, `BFID`, `LDV1`,
`TXAC` and later chunks kept unread): the header's arrays at their fixed
offsets (vertices at 0x3C, 48 bytes each, Z-up; textures at 0x50, type and
flags; attachments at 0xF0), the skin file data ids from `SFID`, the
texture file data ids from `TXID` for type-0 textures. The `.skin` file:
the vertex lookup, the triangle indices, and the sections, whose
`skinSectionId` is the **geoset id** (`group * 100 + value`), with
`Level << 16` added to `indexStart` as wow.export does (the wiki says "to
startTriangle and alike"; at 70450 only the index start overflows, the
vertex lookup having 37,813 entries). The HD body models
on this build are version 272 (inside the wiki's table: MoP/WoD, and the
start of the 272–274 range for Legion to Shadowlands; a version above 274
is read with a note) with their bones and attachments inside the M2 (`humanmale_hd`: 215 bones, 45 attachments, 113 sections, 11 textures
with types 1, 6, 2, 15, 16, 18, 17, 19 and three type-0; no `SKID` chunk,
**[verify]** for every race). **No bones are
read in this wave:** the vertices are stored in the bind pose (the rest
pose, not the in-game stand; the wiki's M2 page, **[verify]**), so a static
render needs none and the player is told the render is the rest pose; a
posed render is a Wave 7 option (§17.8). Texture types 15 to 18 (guild
tabard colours and emblem) are left blank with a note, since the Lab holds
no guild data; type 2 (the cape) comes from the item's model material
resources.

### 17.4 The render plan

`wowlab_core.renderplan` turns a recorded character into the list of files
and rules a renderer needs, through the game tables the Lab already fetches
from wago.tools per build (ADR-0022, §6.6; about twenty tables, 23 MB of
CSV per build, cached by build). Inputs: the lab-addon's `identity`
(M15-01) and `customization` records, and the equipped items' item ids and
bonus ids from `char gear`.

- **Body:** `ChrRaceXChrModel` (race, sex) → `ChrModel` (its texture
  layout, its `DisplayID`) → `CreatureDisplayInfo` → `CreatureModelData`
  → the body M2's file data id.
- **Customization:** the recorded choices → `ChrCustomizationElement` →
  a geoset (`ChrCustomizationGeoset`, `type * 100 + id`) or a material
  (`ChrCustomizationMaterial` → `TextureFileData`, the diffuse row chosen
  by `UsageType` (**[verify]** which value), placed by
  `ChrModelTextureLayer` and `CharComponentTextureSections`), an element
  taken only when its `RelatedChrCustomizationChoiceID` is satisfied (face
  and skin materials depend on another choice). Skinned models, bone sets
  and display-info choices are listed as unsupported, as wow.export lists
  them. `ChrCustomizationCondModel` is not published for this build (HTTP
  400) and is skipped. Without a `customization` record (it exists only
  after a barber-shop visit with the addon on; the shop works on Forever
  since 70058, and `chr_model_id` may be absent because
  `GetViewingChrModel` returned nil, M11-29) the plan uses the model's
  default choices and says so, and a record older than a paid change that
  kept the race is stale without the Lab knowing (the addon README), so the
  report carries the record's date.
- **Gear:** item id and bonus ids → `ItemBonus` type 7 (APPEARANCE:
  `Value[0]` the appearance modifier, `Value[1]` the priority, lowest
  wins; from TrinityCore, **[verify]** against a real link) →
  `ItemModifiedAppearance` (modifier 0 preferred, else the lowest) →
  `ItemAppearance` → `ItemDisplayInfo` (at 70450 `ItemBonus` is 31 KB,
  so most links carry no bonus ids and use modifier 0): geoset groups per
  slot (the wow.export table after WoW Model Viewer: head 27 and 21,
  shoulders 26, shirt 8 and 10, chest 8, 10, 13, 22 and 28, belt 18, legs
  11, 9 and 13, feet 5 and 20, hands 4 and 23, back 15, tabard 12;
  **[verify]**), where a group value `v` selects geoset `group * 100 + 1 +
  v`, feet's `0` selecting `2` (the `+1` and the feet case are **[verify]**
  against wow.export's `calculateEquipmentGeosets`), attachment geoset
  groups, helmet visibility, model resources → `ModelFileData` filtered by
  `ComponentModelFileData` (race, sex, class, position), model textures →
  `TextureFileData`, body-texture pieces → `ItemDisplayInfoMaterialRes`
  (component section 0 to 8) filtered by `ComponentTextureFileData`; both
  filters fall back through `ChrModel`'s `ModelFallbackChrModelID`,
  `TextureFallbackChrModelID` and `HelmVisFallbackChrModelID` and the
  any-race, any-sex rows. Helmets hide hair and ears through
  `HelmetGeosetData`. `HelmetGeosetVisData` is not published for this build
  and is not needed; the appearance modifier is an id, not a table. **Transmog is not rendered:** the addon
  records none (`C_TransmogCollection` crashed Forever, M11-20), so the
  item's own look is drawn.
- **Geosets:** the default set is geoset id 0, every id of 100 or more
  with `id % 100 == 1`, and group 32, with groups 17 and 35 hidden
  (**[verify]**: wow.export compares decimal strings, so its hide rule also
  catches ids 17 and 35 in group 0, the hairstyles; the Lab states the
  rule numerically and does not port the quirk); then the customization
  geosets; then per slot the item's groups (`group * 100 + 1 + v`, the `+1`
  **[verify]**) with the sleeve and trouser priorities (gloves over chest
  over shirt for group 8; chest over shirt for group 10; chest over pants
  for group 13).
- **Attachments:** head → 11, shoulders → 6 and 5, back → 12, main hand →
  1, off hand → 2 or shield 0; the ranged slot (18: bow, gun, crossbow,
  wand, thrown; a relic has no model), which Classic-era characters carry,
  is listed as unsupported in this wave and shown in the report; in the bind pose an attached model sits at
  the attachment's position **[verify]** (*note, 2026-11-18, M15-11:* not for
  the hand points of the fixture body models at 70959; §17.6 note). "Collection" armour models (the
  modern chest, legs, boots and gloves) are skinned to the body and sit at
  the origin in the bind pose **[verify]**.
- **The report** lists every file by id in one of §17.1's four states, so
  the renderer and the player know what is missing, and carries the dates
  it rests on: the gear as of the record's last logout or `/reload`, the
  look as of the last barber visit.

*Conductor's ruling, 2026-11-18 (EV-44, §17.9; not an owner decision: the
owner has been told and may overrule it):* render-plan tables are read
through `gamedata` (`GameData.rows`, behind `RenderTables.from_gamedata`,
the shape `looks` uses), not through `db2lake` (ADR-0028, M12-03), which
is on `main` but adds an SQLite step the render plan does not need; this is
the one path. Geometry and pixels cross module boundaries as `bytes` or
`memoryview` inside a Pydantic metadata model. §17.5's blend-mode cost model
is left to M15-10.

*Note, 2026-11-17 (M15-09, `wowlab_core.renderplan`):* what the recorded
tables at 1.60.1.70959 show: `TextureFileData.UsageType` is 0 or 2 only
(58,615 and 202 rows), and 2,439 material resources have two or more
usage-0 rows, so "usage 0 is the diffuse" is still **[verify]**; the plan
takes the first in table order and lists the rest. `ChrCustomizationCondModel`
still answers 400. `ChrModelTextureTargetID_1` is 0 on every
`ChrModelTextureLayer` row. No model of a playable race (1 to 8, 95, 96 by
`ChrRaces` at 70058, `looks`' rule; `ChrRaces` is not recorded at 70959) has
a fallback id (23 models of other races do). The customization record has
no date of its own: the plan carries its words, its load count, its client
build and the file's last save time when the caller passes it, a
latest-possible date for the record, not the date of the barber visit. A
record's options the barber shop did not list are not defaulted; without a
record, only options with no requirement take their first choice, as a
stand-in, not the character's look.

*Note, 2026-11-18 (M15-13, the gear chain in `wowlab_core.renderplan`):*
what the item tables at 1.60.1.70959 show (recorded 2026-11-18, full
downloads counted, subsets committed). `ItemBonus` (31 KB, recorded
whole) has **no type-7 row**, and every `ItemModifiedAppearance` row has
modifier 0 with one row per item, so on Forever's data today no bonus id
selects a different appearance and the type-7 priority rule is unexercised
(**[verify]**; untestable on Forever while `ItemBonus` has no type-7 row:
re-count the type-7 rows of each recorded `ItemBonus` download, and when
one appears check the link of such an item in game against its base item;
graded on constructed rows only). No `AttachmentGeosetGroup`
cell is non-zero and `GeosetGroupOverride` is 0 everywhere.
`HelmetGeosetVisData` answers 400, as written above. In
`ComponentModelFileData` every race-0 row has `GenderIndex` 2; in
`ComponentTextureFileData` `GenderIndex` 3 (8,276 rows, all race 0) marks
a file for either body type and 2 appears only on 143 rows of named races,
so the plan reads 2 and 3 both as "either body type" (**[verify]**);
`ClassID` is 0 on every row of both. Weapon, shield and belt model files and
their textures have no component row and are drawn as they are. Readings
the plan states (each **[verify]**, in the module docstring): the feet's
"`0` selects `2`" is applied to group 20 (2002, the foot covered by the
shoe), not group 5; where two slots select one group the first slot of
the priority whose value is not 0 takes it; "gloves over chest over shirt
for group 8" is read as gloves whose group-4 value is not 0 leaving group 8
(sleeves) at its default; a shoulder's model n is side `PositionIndex` n,
drawn at 6 then 5; a model with a race and body-type component row and no
attachment of its slot (the few chests with models) is a collection model at
the origin; a model with neither (the belt 244228 at 70959) is listed as not
placed;
`HelmetGeosetVis_<n>` is read by body type n; an item body-texture piece's
component section n is placed in the layout's section type n (sections 0
to 7 occur). The neck, finger and trinket slots are listed as showing
nothing; the ranged slot is listed as unsupported. The lab-addon records
no transmog and no hidden helmet or cloak, so whenever gear is drawn the
plan says each item is drawn with its own look and that the helmet and
cloak are drawn even if hidden in game (whether Forever has transmog or the
hide option is **[verify]**). Each file's state is in
`macos-70959/derived/renderplan-gear-files.json`: all 43 files of the two
fixture characters are local.

### 17.5 The body texture

`wowlab_core.compositor` builds the body texture in Python so pytest grades
it: a canvas of the layout's size (2048×1024 for layout 103), the
customization materials drawn into their section rectangles in layer
order with their blend modes (alpha-over, multiply, overlay, screen as
wow.export's shader does; the full enum is **[verify]**), then the item
pieces over them. Rows are composed as byte slices. Hair and eyes are
separate materials and stay separate textures. **Target:** a 2048×1024
composite in at most 3 s.

*Note, 2026-11-18 (M15-10, `wowlab_core.compositor`; EV-44's cost model):*
what was built and measured. **The enum.** `ChrModelTextureLayer` at
1.60.1.70959 (940 rows, downloaded whole, the 26-row subset committed)
holds blend modes 1, 3, 4, 6, 7, 9, 15, 16 and 17, and on texture type 1
(the body) only 1, 4, 6, 7, 9 and 15. The compositor paints exactly those
six, named and computed as wow.export's character shader and blend state
do: 1 blit (the layer replaces the canvas, alpha included), 15 alpha blend,
9 alpha straight (15 with the alpha channel composited over), 4 multiply, 6
overlay (switched on the layer's value, as wow.export writes it), 7 screen;
every other number is refused with the number named. The names and the
semantics are wow.export's, not the client's (**[verify]**). The two fixture
characters use only 1 and 15. **The order.** Customization layers in
`Layer` order, the plan's; wow.export sorts by texture target id instead,
and the two orders differ in 67 of the table's 87 layouts (**[verify]**);
for both fixture characters the two orders give the same composite. Item
pieces are painted after them, by wow.export's per-slot texture layer
(shirt and legs first, the cloak last), with mode 15 (wow.export turns a
section's blit into 15 for items; every section layer of layouts 105 and
111 is 15). For a layout whose layer for that section is 4, 6, 7 or 9,
wow.export would paint the piece with that mode; the Lab paints 15 (not
met at layouts 105 and 111; **[verify]**). **The stretch.** Every texture
the two fixture composites paint is a half or a quarter of its section
(the 1024×512 skin on the 2048×1024 canvas, 128×64 item pieces
in 512×256 sections; other textures are not measured), so a texture is stretched by whole-pixel repetition;
a texture larger than its section, or one its section is not a whole
multiple of, is refused. wow.export lets the GPU filter linearly, so the
Lab's edges are blockier (how the client filters is **[verify]**). **The
cost model** (CPU time measured idle on the owner's M1, 2026-11-18): a blit row and an opaque
alpha-blend row are one slice copy per canvas row, about 0.01 s for a
whole 2048×1024 canvas; a transparent row, or a row's transparent ends,
cost nothing; any other pixel costs two byte-table lookups per channel for
15 and 9 (the layer's half computed once per texture pixel), about 0.25 s
per 2,097,152 canvas pixels at a 2× stretch, and three for 4, 6 and 7,
about 0.48 s. A composite costs the sum over its layers of their partial
pixels at those rates. Measured: Sangraal-Sett 0.24 s and
Dangling-Participle 0.14 s on the install, reads and decodes included
(`macos-70959/derived/compositor.json`); the busiest recorded body layout
(105: a blit, four whole-canvas layers of modes 4, 6, 6 and 9, six section
layers of mode 15, eleven item pieces) with every pixel partial, 2.6 s measured idle on the
owner's M1, the constructed worst case, inside the target (4.3 to 4.5 s
measured by review under a load average of 121). The work is capped
before anything is allocated: at most 256 layers and pieces, and their
areas summed at most 64 canvases (the fixture characters: 13 and 16 jobs,
about 2.2 canvases); one whole 4096×4096 canvas of mode 4 with every pixel
partial is about 4 s idle by these rates. Memory: the canvas, one texture
file, one decode (about three times the texture's RGBA, which is at most its
section's) and the final copy, at most four canvases plus the file; 32 MiB
measured at 2048×1024 with a full-size base. No three-colour DXT1 block's
transparent pixel was met: the DXT1 inputs of alpha depth 0 decode with no
alpha-0 pixel.

### 17.6 `gltf` and `wowlab char model`

`wowlab_core.gltf` writes glTF 2.0 binary (`.glb`): one node per model
(the body with its collection pieces; each attached model at its
attachment position), POSITION, NORMAL, TEXCOORD_0 as float32, uint32
indices, one PNG material per texture, Y-up (the Z-up swap, axis signs
**[verify]** in the first viewer ticket). Stdlib only, about two hundred
lines; a round-trip parser in the tests checks the structure. `wowlab char
model [--character] [--account] [--root] [--flavor] [--out] [--no-held] [--json]` runs
the whole chain and writes
`<data>/casc/<product>-<build>/characters/<account>/<realm>/<character>.glb` plus its
PNGs, the folder and file names taken from the install's own folder names
and checked as safe names; `characters/` is re-made on request (the L5
exemption of §17.1), so a run after a gear change replaces the file.
`--json` is `CharModelReport` (the plan, every file's state, the sizes,
the timings, and the two as-of dates); the text output says "as of your
last logout or /reload" and "look as of <date>", and that the render is
the rest pose. It is a read of the install and a write of wowlab's own data
(no `guard`, no `--yes`); it appears in the Commands tab when it merges,
with `--out` refused there (§17.1, "In the UI"), and the Wave 7 viewer runs
it the same way.

*Note, 2026-11-18 (M15-11, `wowlab_core.gltf`, `charmodel`, `char model`; as
built):* the `.glb` is self-contained (its images are PNGs in the binary
chunk) and the body, hair and eyes textures are also written beside it as
`<realm>-<character>.<body|hair|eyes>.png` (since 2026-11-19, M15-25:
`<realm>/<character>.<body|hair|eyes>.png`, §17.1). Each folder name is checked as a
safe file name (no dot, no control character, none of `<>:"/\|?*`, no space
at either end, not a Windows device name, at most 100 characters; an account
folder's `#` is admitted). A re-run writes each file to a new temp file
beside the old one and moves it over the name (`os.replace`), removes this
character's PNGs of those names that it no longer makes, and touches nothing
else; `files/` and every `--out` keep never-overwrite (`--out` names a
`.glb` inside the build folder outside `files/` and `characters/`, its PNGs
beside it, and a file there with other bytes is refused). The first run for
a build says on stderr how many tables it will download before it does. The
body texture's budget for a command is 16 canvases of area (the
compositor's own ceiling is 64); past it the body is drawn grey and the
report says why. Only the view skin is read. A section is drawn with its
first batch's texture; type 1 the body texture (opaque), 6 and 19 the
separate hair and eye textures (the first layer by `Layer` when a type has
several, the rest listed), 2 the back item's cape texture, 0 the `TXID`
file, any other type grey; both readings of the M2 material (blending
mode, flag `0x4` for two faces) are wow.export's, **[verify]**.
**Attachments, against the reading above.** Observed
(`macos-70959/derived/charmodel.json`, points 0, 1, 2, 5, 6, 11 and 12 of
both fixture body models at 1.60.1.70959, 959310 and 917116, each with its
bone's pivot): the points for held items (0 shield, 1 main hand, 2 off
hand) are stored at (0, 0, 0), on bones whose pivot is (0, 0, 0) too; the
shoulder (5, 6), head (11) and back (12) points are stored away from the
origin; every point read sits at its bone's pivot, and the held-item
points' bones rest at the origin. Inferred: the hand points are
presumably placed by animation (**[verify]**), so in the rest pose they sit
at the model's feet. `char model` does not place an item at a point stored
at the origin and lists it (both fixture characters' weapons: each `.glb`
holds the body alone). Head, shoulder and back points are used as stored
(**[verify]**: no fixture character wears a model there, so none has been
drawn). Placing weapons needs the bones and the stand animation, the Wave 7
option (§17.8). The axis signs stay **[verify]** until the owner opens a
`.glb` in a viewer.

*Note, 2026-11-19 (M15-24, the held-items probe; no drawing code, the
attachment mapping above is unchanged).* Read by
`scripts/charmodel_facts.py` from the body models 959310 and 917116 at
1.60.1.70959 (`macos-70959/derived/charmodel.json`, rows
`other_attachment_points`, `held_point_parents`, `sheath_point_parents`
and `bones`; game axes, Z up; "point" is an attachment id, "bone" a bone
index).

*Observed.*
- The files hold 45 (959310) and 47 (917116) attachment points. Each one
  sits at its bone's pivot, and seven (points 19, 21, 22 and 35 to 38, on
  both files) are stored at the origin.
- Points 26 to 33 are all present on both files, each stored away from
  the origin at z 1.28 to 1.83 (959310) and 1.39 to 2.04 (917116). Points
  26, 27, 28, 30 and 31 lie at x −0.24 to −0.41, as point 12 (the back
  point §17.4 uses) does (x −0.33 and −0.29). Point 29 alone lies on the
  centre line (y 0) at positive x (0.09 and 0.14). Points 32 and 33 lie at
  x −0.03 (959310) and 0.22 (917116), mirrored in y (±0.21 and ±0.32).
  Point 54 is at (−0.31, −0.17, 1.99) on 959310 and (−0.42, −0.29, 2.13)
  on 917116.
- Each bone under points 26 to 28 and 30 to 33 has key bone id −1 and no
  translation track; its rotation runs on a global sequence (0 on 959310;
  on 917116, 2 for 26 to 28, 30 and 31, and 0 for 32 and 33). Point 29's
  bone is a root (key 23, no parent), with no track on 959310 (bone 157)
  and a rotation on global sequence 0 on 917116 (bone 154). The parent of
  the bones under 26, 27, 28, 30 and 31 is bone 14 on both files (key bone
  id 53), at (−0.15, 0, 1.54) and (−0.02, 0, 1.63). The bones under 32 and
  33 hang from bone 2 (key 51) on 959310 and bone 3 (key 4) on 917116.
- For point 0 (the shield), points 1 and 2 (main and off hand): the bone
  under each (203, 213, 214 on 959310; 200, 206, 207 on 917116) has key
  bone id −1 and no translation track; 203 (959310) and 206, 207
  (917116) carry a rotation on global sequence 0; 213, 214 and 200 carry
  no track. Each one's parent (bones 50, 121, 128;
  49, 100, 107; key bone ids 63, 66, 67 on both) also has its pivot at
  (0, 0, 0). In sequence 0 these parents have one translation key and one
  rotation key each, except bone 49 (key 63) on 917116, which has 75
  translation keys and 18 rotation keys. The bone above each parent rests
  away from the origin.
  - For point 0, that is bone 36 (key 62) at (−0.02, 0.54, 1.47) on
    959310, within 1e-6 of where that file stores point 4, and bone 36
    (key 62) at (−0.12, 0.48, 1.49) on 917116, where point 4 is at
    (−0.36, 0.49, 1.46).
  - For points 1 and 2, those are bones 44 and 47 (keys 64 and 65) at
    (0.04, ∓0.74, 1.25) on 959310, and bones 43 and 46 (keys 64 and 65) at
    (−0.08, ∓0.57, 1.08) on 917116, mirrored in y.
  - On both files, the key-65 bone's parent is the key-62 bone.
  - Keys 62, 64 and 65 have 19 translation and 19 rotation keys in
    sequence 0 on 959310. On 917116, key 62 has 0 translation and 74
    rotation keys, key 64 has 65 and 75, and key 65 has 63 and 72. A
    track with one key is a constant within that sequence, not an absence
    of animation; whether sequence 0 is the stand animation is not read
    here (**[verify]**).
  - Every track with per-sequence keys holds 332 (959310) or 369
    (917116) sequences.
  - Every bone read has flags 0 or 0x200 (meaning **[verify]**).
- The arm line. On 959310: point 4 at (−0.02, 0.54, 1.47), then bone 47
  at (0.04, 0.74, 1.25), then point 74 at (0.07, 0.87, 1.14). Each step
  drops about as far as it moves out, near 45°, and the mirror side
  matches (points 3 and 73, bone 44). On 917116: bone 36 at
  (−0.12, 0.48, 1.49), then bone 46 at (−0.08, 0.57, 1.08), then point 74
  at (−0.09, 0.69, 0.82). The first step is nearly straight down.
- In the recorded 70959 `Item` subset, `SheatheType` is 2 for the staff,
  3 for the one-hand weapons and the off-hand item, 4 for the shield and
  0 for the wand.

*Hypotheses, each **[verify]**.*
- 26 to 28 and 30 to 33 are the community list's sheath points: main hand,
  off hand, shield, large weapon left and right, hip weapon left and right.
  The list gives 29 another use (from memory, **[verify]**), and the files
  agree in so far as 29 alone sits on the centre line in front. The list
  names 54 the bow and crossbow point. Negative x is behind the body,
  consistent with point 12 at negative x on both files; this stays
  **[verify]** until viewed, as does the facing direction itself.
- A weapon could be drawn sheathed at one of these stored positions. That
  needs the item's `SheatheType` mapped to a point (the mapping is
  **[verify]**). Bones store a pivot and no rest rotation, so a weapon
  placed there with no rotation would stand upright or lie level, not
  across the back. "Drawn sheathed" would be an approximation. The sheath
  bones do carry a rotation, on a global sequence. Whether its first key
  holds the carried angle is **[verify]**; it was not read here.
- The bones above the hand points' bones, keys 63, 66 and 67 (pivots at
  the origin), are put in place by the animation: their translation keys
  in sequence 0 presumably move them off the origin. Placing a held item would then mean reading
  that key, which is the bones-and-stand-animation work of Wave 7
  (§17.8).
- Bones 44 and 47 (959310) and 43 and 46 (917116), keys 64 and 65, read as
  the wrists. The rest pose is not arms straight out: on 959310 the arms
  hang about 45° down, and on 917116 the upper arm hangs nearly straight
  down. The key bone ids suggest that these bones play the same role in
  both files (a key bone id is a role shared across models: from memory,
  **[verify]**). They do not name them, and no name is settled here.

Nothing here has been drawn or checked in a viewer, and nothing is decided.
Whether held items are drawn at all, and where, is the owner's call (the
M15-24 acceptance).

*Note, 2026-11-19 (M15-26, the rotation probe; nothing drawn changes).*
Rows `sheath_rotation_keys`, `hand_bone_keys` of the same fixture; the
numbers are there and in `docs/LAB_FORMATS.md` §12 (amendment of
2026-11-19). *Observed:* each sheath bone's rotation is one linear key
array on a global sequence (loops of 688 to 1,079 s); its first key turns
99° to 180°, no later key differs by over 1.5°, and 26/27 and 30/31 are
mirror pairs. Point 29: no track (959310), identity (917116). The hand
points' parents hold one translation key in each array read (arrays 0
and 2 on 959310, 0 on 917116), in the M2; that the rest hold one too is
inferred. On 959310 array 0 is animation 5, not 0. So M15-24's
"sequence 0" figures for 959310 describe animation 5 (Run, by
AnimationData **[verify]**), not the stand. *Inferred, **[verify]**:* the
first key is the sheath bone's orientation relative to its parent (bone
14, or bone 2 or 3 for 32/33), applied about the pivot
(`T(pivot)·T(t)·R(q)·T(−pivot)`, after the parent's transform); M2 bones
store a pivot and no rest rotation, so this track is believed to be the
bone's only orientation. The small movement over the loop is idle motion.
What stays unverified is listed in the §12 amendment.

*Note, 2026-11-19 (M15-27, as built; the owner's decision "draw them now,
labelled"):* `char model` draws a main-hand, off-hand or shield item at a
sheath point, turned by that point's bone's first rotation key, and says
"drawn sheathed, placement approximate (not yet confirmed)" (`--json`: per
item; the text: once). `--no-held` leaves them out as before, the `.glb`
and PNGs byte for byte. An item whose sheathe type, point, bone or key
cannot be resolved is not drawn, as before, with the reason. No animation is
played; the body is unchanged. Every assumption, each **[verify]**, is in
`docs/LAB_FORMATS.md` §12 (amendment of the same date) and in
`charmodel._sheath`. Only the owner's look in a glTF viewer can confirm a
placement.

### 17.7 What is known, and what is [verify]

Measured on the owner's install at 70450: the layout of `Data/`; root
version 2; 1,244,477 file data ids after locale and platform filtering
(*note, 2026-10-19, M15-05, `casc-files.json`:* that count keeps
`LowViolence`; the reader skips it and takes 1,243,524);
encrypted (`E`, Salsa20) blocks met in 9 of 4,079 sampled records of
the install's archives and no LZ4 or `F` block (`docs/LAB_FORMATS.md` §10,
amendment of 2026-10-19); the open and read timings; the streaming
counts; `humanmale_hd` and `humanfemale_hd` version 272 with bones
inside; layout 103's sections; every character texture DXT1 or DXT5 with
mips (*note, 2026-11-17, M15-07, `macos-70959/derived/blp.json`:* at
1.60.1.70959, 86 of 300 sampled character customization textures are
palette textures, beside DXT1 and DXT5, up to 2048×1024; `blp` decodes
all three, `docs/LAB_FORMATS.md` §11, amendment of 2026-11-17). From memory or from another project, **[verify]** until a test on
the install says so: which `.idx` version wins when two exist; whether LZ4
ever appears; whether any player gear is encrypted; the bonus-id
semantics (TrinityCore; *note, 2026-11-18, M15-13:* `ItemBonus` at 70959
has no type-7 row, so nothing on Forever exercises them yet); the `+1` in
the item geoset value; attachment
positions being model-space in the bind pose (*note, 2026-11-18, M15-11:*
not so for the held-item points (0, 1, 2) of the two fixture body models at
70959, stored at the origin and presumably placed by animation, **[verify]**;
§17.6's note); collection models at the
origin; the blend-mode enum; the 4-bit palette alpha; the M2 vertex count
against the skin's (226,301 against 37,813: LOD skins, probably; *note,
2026-11-17, M15-08:* settled for `humanmale_hd` and `humanfemale_hd` at
70959, whose M2 vertices are the seven skins' sets one after another, the
skin's u32 at 0x2C giving each set's start; whether a LOD skin's lookup is
relative to that start, and other models, stay [verify]:
`docs/LAB_FORMATS.md` §12, amendment of 2026-11-17); the
axis signs for Y-up; why the client's `ecache/` folder exists; the DXT
choice enum; the HD body models of every race keeping their bones inside
(no `SKID`); the per-slot geoset-group table and the default geoset rule;
how a browser's CSP admits the vendored modules (Wave 7, ADR-0034);
whether root content flags carry architecture bits (x86_64 `0x40`, arm64
`0x8000`, from memory) and whether an Apple-silicon client skips any root
block beyond the `0x108` mask (*note, 2026-10-22, M15-05 review:*
unchecked);
whether the install streams at all (the middle of §17.1's four states;
*note, 2026-10-19, M15-05:* at 70450 it holds 20 of 1,243,524 ids and 0
of 300 sampled `ModelFileData` ids, so this install does not stream in
any way that matters here; a partly downloaded install is still
**[verify]**);
whether and when the client fetches a file it lacks; the Windows handle
question; the DXT rule conflict; the
`TextureFileData` usage type; whether the tables describe how Forever's
playable races look (the owner's look at the GLB settles it); whether
Forever has transmog in game at all; the rest pose.

*Note, 2026-11-18 (M15-10, `wowlab_core.compositor`, §17.5's note):* the
body texture adds these, each **[verify]**: whether the client draws
`ChrModelTextureLayer` rows in `Layer` order (the Lab's) or texture target
id order (wow.export's; they differ in 67 of the 87 layouts at 70959, not
for the two fixture characters); wow.export's per-slot texture layer table
for item pieces (shirt and legs 10 up to the cloak 23), and whether those
numbers share a number space with `ChrModelTextureLayer.Layer` (layout 105
has type-1 layers at `Layer` 9 to 12, rows 630 and 668 to 670, which the
Lab paints before every item piece); the blend formulas and names, which are
wow.export's (overlay switched on the layer, usually called hard light);
item pieces always painted with mode 15, where wow.export would use the
section layer's mode when it is 4, 6, 7 or 9 (not met at layouts 105 and
111); how the client filters a texture stretched to a larger section (the
Lab repeats whole pixels, wow.export filters linearly); the canvas starting
opaque black (wow.export's); and whether the 918 opaque black pixels of base
skin 959287's mip 0 (colour, not a DXT1 index 3, which `blp` makes
transparent; the compositor copies them as they are) ever show in game.

*Note, 2026-11-19 (the owner's first look at a `.glb`, in a glTF viewer; a
character no fixture covers, an undead in a robe at 1.60.1.70959, front
view, stand-in look):* Y-up is right (the character stands upright, head
up); two shoulder items placed at their stored points sit on the shoulders,
one each side, the first attached models drawn; the body texture lands on
the face, robe, belt, sleeves and gloves, and the robe's skirt is drawn; the
rest pose is arms out and down, hands open. Still **[verify]**: mirroring and which way the
character faces (one front view settles neither), head and back items,
and the real look, which needs a barber-shop record.

### 17.8 Wave 7, sketched (the viewer; not M15 tickets)

ADR-0034: a pinned three.js (r185, the last release with official
minified builds, plus `GLTFLoader`, `OrbitControls` and the loader's two imports, `BufferGeometryUtils` and `SkeletonUtils`, from its `examples/jsm`, about 955 KB) vendored
inside the package and served as ES modules by the UI through an import
map, admitted by the CSP by hash (or by a scoped `'self'` on the owner's
ruling after the browser check, **[verify]**); a
token-checked route that serves the character's `.glb` and PNGs from the
data directory by a path the server builds; a viewer panel on the
Character tab (scene, orbit, lights) that runs `char model` as a plain
run; attachments; collection models and helmet hiding; the four file-state notices of §17.1 and the default-look notice; and, optional, the Stand
pose (bones, `AFID` animation files, skinning), an M of its own. The
outfit designer, transmog and animation stay out of both waves.

*Note, 2026-12-07 (M25-43, as built):* the viewer is the paperdoll's
centre on the Character page. "Show in 3D" under the paperdoll reads the
character's `.glb` from `GET /api/char-model` (session key; the query holds
only the account, realm and character folder names and at most one flavor
folder; the server builds the path from the flavor's product and version,
so another build's model is never served, and reads it through
`cascfiles.open_character`, and copies it to the socket a MiB at a time);
with none yet it runs `char model` once as a
plain run and reads again; "Draw again" runs it again; "Show the art" goes
back. No model, a failed run or a browser that cannot draw leaves the
banner's art with the sentence why. The `.glb` is served whole and its PNGs
are not: the loader reads the embedded textures through `blob:` addresses,
which the CSP allows in `connect-src` and `img-src` only (ADR-0034's
amendment, "Yes, allow blob:"). The choice holds for the page session; the
model is not read at first paint. The page never shows the model without
one caveat from what `char model` said: a run in the default place also
writes `<character>.json` beside the `.glb` (`CharModelFacts`), served by
`GET /api/char-model-facts` with the same query and checks, and the page
shows the stand-in sentence when the look is a stand-in, else "Gear as of
the last logout or /reload (date)", else why no gear was drawn; a model
with no facts file gets "Drawn from the last logout or /reload; not an
exact picture of the character in game." The likeness, rest-pose and
sheathed-items sentences are behind Notes. A run stopped at the page's
two-minute limit says the downloaded tables are kept and that the command
line has no limit.

### 17.9 Tickets and order

*Owner decision, 2026-10-21:* Wave 6 pauses after M15-05 for the
launch edition (§18, M16). M15-06 to M15-13 resume after v0.2 ships,
if the owner says so. Before M15-09, §17.4 names the one table-access
path the render plan uses: `db2lake` (ADR-0028), or a typed
`gamedata.Table` helper. It also states that geometry and pixels cross
module boundaries as `bytes` or `memoryview` inside a Pydantic metadata
model. If the owner wants `cli.py` split into a package, that split comes
before M15-06. Source: `docs/handoffs/outside-evaluation-2026-10.md`,
EV-44 and EV-45.

M15-01 (the identity record) and M15-02 (the dressing-room link) are on
`main`'s backlog already. The rest, in `docs/BACKLOG.md`: M15-03 the
config and index reader, M15-04 BLTE, M15-05 encoding, root and
`CascSource.read` with the performance target, M15-06 `wowlab casc stat`
and `cat`, M15-07 BLP, M15-08 M2 and skin, M15-09 the render plan's body
and customization half, M15-13 its gear half, M15-10 the compositor,
M15-11 glTF and `char model`, M15-12 the wave review.
M15-03 → M15-04 → M15-05 → M15-06 are sequential (each reads through the
last); M15-07 and M15-08 need only M15-05; M15-09 (the body and the
customization) needs M15-01 and M15-05 (for `stat`) and the tables;
M15-13 (the gear chain) needs M15-09; M15-10 needs M15-07, M15-09 and
M15-13; M15-11 needs all of them. M15-02 runs beside the chain. M15-01,
M15-06 and M15-11 all edit `cli.py` and are dispatched so that no two are
in flight at once. Every parser ticket carries the three fixture
layers of ADR-0033, and the live tests are on the owner's list after each
merge.

## 18. M16: v0.2, the launch edition

Picked by the owner on 2026-10-21, after the outside evaluation panel
(`docs/handoffs/outside-evaluation-2026-10.md`). That document holds the
evidence behind every item below and the owner's answers to its thirteen
questions. This wave is put in between the waves already planned:
Wave 6 pauses after M15-05 (§17.9) and resumes after v0.2 if the owner
says so. The goal is a release that still works on the day Forever
launches, and that a player can trust, read and find. L1 to L8 apply to
every ticket. Nothing here moves an invariant. The ADR changes the wave
depends on are dated amendments to ADR-0013, ADR-0026, ADR-0031 and
ADR-0032 of 2026-10-21, which the owner accepted the same day (M16-01).

### 18.1 What the wave fixes

1. **The launch rename.** A snapshot or profile taken of one flavor folder
   can be restored into another flavor folder of the same install, or into
   another install root. This happens only when the player names the target.
   - `tx.restore(snapshot_id, paths=None, into=Target)` maps every path by
     its path relative to the flavor folder, and the plan names both
     folders.
   - Account folders are mapped automatically only when each side has
     exactly one. Otherwise the player gives the mapping.
   - The target gets its own pre-write snapshot. The allowlist, link and
     client checks apply to the target as they do to any write.
   - Without `into`, a foreign snapshot is refused as now, and the refusal
     names the option.
   - Folder names come from the manifest and from discovery (L6).
   - Snapshots also move between machines: `snap export` and `snap import`,
     with every object hash verified before a manifest is added.
2. **One sentence about what can change your files.** It appears
   everywhere the page, the help, INSTALL.md and the wiki say it:
   "Reading never changes anything. Six commands can change game files;
   each shows a plan and runs only when you confirm, after a snapshot."
   *Amended 2026-11-17 (M13-07):* seven commands, with `macros fix` added.
   *Amended 2026-11-19 (M19-03):* ten commands, with `crew forget`, `crew
   rate` and `crew note` added.
   *Amended 2026-11-24 (M22-04):* eleven commands, with `crew send` added.
   *Amended 2026-12-01 (M25-41):* fifteen commands, with `addons disable`,
   `addons enable`, `cvar set` and `sv remove-orphans` added (§6.11).
   *Amended 2026-12-07 (M25-25):* eighteen commands, with `binds coach`
   (M25-18) and `addons install` and `addons update` added (§6.11).
   A test pins it. The network promise is one generated block in the same
   way.
   - `doctor` is **offline by default**.
   - The wago.tools version check is opt-in, with `doctor --check-builds`.
3. **Plans that say what they lose.**
   - Plans and `snap diff` print key, macro and CVar changes by name for
     the WTF text files.
     *Amended 2026-11-09 (M16-10):* under each changed `bindings-cache.wtf`,
     `macros-cache.txt`, `config-cache.wtf` or `Config.wtf` (by file name,
     in any folder) the lines are `key K: old -> new`, `macro "N": added`,
     `removed` or `text`/`icon changed`, and `CVar N: "old" -> "new"`. An
     absent side is `(no line: the client's default binding)` for a key and
     `(no line: set elsewhere or the client default)` for a CVar (`null` in
     `--json`). They come from the `wtfconfig` parsers (module `wtfdiff`):
     CVars by the last line setting the name, compared without ASCII case;
     keys by the last `bind` line (that the client applies the last line is
     believed, not observed **[verify]**). Every `SET` line is shown as a
     CVar whatever it holds, `SET CACHE-…` lines included. Macros are
     matched by name, two of one name compared in file order (`"N" (2)`,
     and one line under the file says an inserted or removed one shifts the
     rest); a blank or whitespace-only name is shown by its place, `macro
     (blank name, 17th)`; a macro's id is not compared. When lines the
     parsers leave `Unknown` differ, one line says so; when nothing differs
     by name, one line says what can still differ (for macros: order or
     ids, so a button that holds a macro may run a different one). Under a
     SavedVariables file, one summary line: `values: R removed, A added, C
     changed; size X -> Y` (`snap diff` then lists each value as before). A
     plan names at most 20 per file and counts the rest; `snap diff` lists
     all. Plan sides are read read-only: the disk when it still hashes to
     the plan's `before`, else the snapshot store; a side over 64 MiB (a
     stored one by its recorded size, before any read) or not readable back
     gets a "not compared" line. `undo` compares what the disk holds now
     with what it puts back, and when that is not what the transaction
     wrote (the client rewrites these files at logout), a line says the
     comparison includes those later changes. A plan that names a change
     in a bindings, macros or CVar file (a SavedVariables summary alone
     does not count) adds one line saying each file is one scope (machine,
     account or character): bindings come from the account or the character
     file as "Character Specific Key Bindings" sets, account and character
     macros are two sets, and each CVar is read from the file of its own
     scope. `snap restore` and `undo` then add the login caveat before the
     prompt and do not repeat it after the write. *Amended 2026-11-11
     (M16-97):* the login caveat no longer waits on that condition. It
     follows the listed paths: a plan that lists `Config.wtf` or a
     `*-cache` file under `WTF/` (not in a SavedVariables folder) gets it,
     whether or not a line names what changes in that file (a file wowlab
     cannot compare, an empty one, a delete or a recreate), by the same
     rule the result uses after the write. The scope line still needs a
     named change. The caveat says the client reads `Config.wtf` again the
     next time it starts (whether a login alone rereads it is unconfirmed,
     and the client may save over it on exit, so a re-login is not
     offered) and the other files at login; that the server may replace
     binds, macros and account or character settings at login when their
     sync setting is on; and that which other `*-cache` files it may
     replace, and under which setting, is not yet known. `profile apply`'s
     own login note says the same of `Config.wtf`. *Amended 2026-11-11
     (M16-103):* both notes now lead with the files the plan lists, by the
     same rule (`Config.wtf` or a `*-cache` file under `WTF/`, not in a
     SavedVariables folder). When only `*-cache` files are listed, the
     caveat says the client reads them at login and the server may replace
     them, and says nothing of `Config.wtf`. When only `Config.wtf` is
     listed, it keeps only the restart sentence (the client reads it again
     the next time it starts) and drops the server-sync sentence: the file
     map lists no server replacement for `Config.wtf` (its row and the
     Timing rules), which holds machine-scope settings. When both are listed, it keeps both
     sentences, as above. `profile apply`'s note, shown for every non-empty
     apply plan, follows the same three cases; when neither is listed (a
     SavedVariables-only or `AddOns.txt`-only apply) it keeps only that the
     result is proven by starting the client and logging in, naming neither
     `Config.wtf` nor sync. No note states when `Config.wtf` is read beyond
     the next start (`docs/LAB_FILE_MAP.md`, its timing rules, **[verify]**).
     *Amended 2026-11-11 (M16-105):* for `undo`, the result follows what
     the undo wrote (its own journal record), not the paths the plan
     listed (M16-102's ruling). The two are the same unless a file changes
     after the plan read it (while the prompt waits, or between the plan
     and the write under `--yes`): the undo then puts it back too, and when
     it is `Config.wtf` or a `*-cache` file the caveat appears after the
     write even when the plan had none, or showed a narrower one (M16-103's
     sets: a `Config.wtf`-only plan's restart sentence becomes both
     sentences when a `*-cache` file is written too). So "do not repeat it
     after the write" holds only for a caveat the plan already showed. A
     file the undo wrote that the plan did not list is named once, after
     "Undone.", before any caveat (`also put back`, `also deleted` or
     `also recreated`, with "it changed after the plan was shown").
     `UndoReport` gains `written_paths`, the paths the undo wrote, from
     that record, and `unlisted_written`, those of them the plan did not
     list (`plan` is the whole record undone, so it cannot tell them
     apart); both are empty when nothing was undone. Additive only.
     `RestoreReport`, `ProfileApplyReport`, `UndoReport` and
     `DiffReport` gain `plan_lines`: the text plan (for `snap diff`, its
     text output), line by line as the terminal shows it (escaped), for the
     UI's confirm step (EV-20). Additive only.
   - A whole restore lists what it leaves alone.
   - `sv merge` lists every key it removes. Its rulings change: an array
     part is merged as one value, and `--key X` merges inside `X`, with the
     wholesale copy behind `--replace` (§13.4 is amended by M16-12).
   - Each manifest records a `kind` (`user`, `first-run`, `profile` or
     `pre-write`). A restore hint never offers a pre-write snapshot without
     saying in words what restoring it means.
   - `latest`, `latest-user` and `~N` resolve to snapshot ids.
4. **Player-output contract (§6.11).** These rules are enforced by a test
   and by `.claude/rules/player-copy.md`. `--json` is unchanged by
   them:
   - text output and `--help` carry no ticket id, ADR id, `L<n>`, doc path,
     module path, constant name or model class name;
   - `[verify]` renders as "(not yet confirmed)", at most once per report;
   - the answer comes first, with at most one caveat for this result, and
     standing caveats print behind `--notes`;
   - `BrokenPipeError` is handled once at the entry point;
   - under `--json`, an error is also an `ErrorReport` on stdout;
   - `explain` of a path that is not there exits 1.
5. **First contact.** `explain` and `sv dump` accept a bare name. Errors
   name the next command to run. Every command shown in the README and
   INSTALL.md runs in CI against the fixture sandbox. `doctor` ends with
   next steps.
6. **The write path at real-install scale (§6.10).** The gate keeps a
   per-transaction directory-listing memo, keyed by the directory's
   identity (dev, ino, mtime_ns) and invalidated by the transaction's own
   writes. The commit-time re-check is unchanged.
   *Amended 2026-11-11 (owner decision; M16-94):* the key also holds the
   directory's ctime_ns. On POSIX a change to the directory that leaves
   its mtime where it was still changes its ctime, so the memo is not
   reused. On Windows `st_ctime_ns` is the creation time and does not move,
   so the extra field adds nothing there and the Windows memo is unchanged.
   - Target: a whole-restore check of 20,000 files with nothing to change
     takes at most 5 s on the reference runner (GitHub's `ubuntu-latest`,
     as M16-27's nightly job measures it; the PR path checks scaling only).
   - `sv dump --json` uses the C encoder.
   - The WTF parsers get byte and line budgets.
   - A leading BOM is kept as its own token (L4).
   - Command-level targets are checked by a nightly job, never on the PR
     path.
7. **The UI's consent moment and accessibility (§16.1, §15.6).** The plan
   is shown above Confirm as lines that Python computes (`plan_lines`),
   and the JSON tree becomes a collapsed "Details".
   - Confirm's accessible name says what it does.
   - Exit codes are shown as words. A plan run that did not end with its
     marker is never labelled "Plan".
   - A live region holds one sentence, never a result. Focus survives a
     redraw.
   - A declared ARIA role brings its keyboard model, or the role is
     dropped.
   - Focus rings are at least 3:1 against every background, and the page
     reflows at 320 CSS px.
   - The Character header uses player terms: level, class and spec names.
8. **Addons and alts.** These are owner picks from `docs/LAB_IDEAS.md`
   (addon-audit, sv-health, alt-dashboard), each the first slice.
   - `wowlab addons check` reports, per addon: the interface against the
     discovered one, missing dependencies, `LoadOnDemand`, the version, and
     which characters enable it.
   - `sv list --orphans` lists SavedVariables that no installed TOC
     declares.
   - *Amended 2026-11-09 (M16-34, as built):* `addons check` checks each
     TOC named after its folder (with suffixed TOCs each one, since which
     loads depends on the game type). The client's interface comes from
     the flavor's version by the patch-number rule, as `addon install`
     fills it; without a version no interface is judged, and the one
     caveat says so. With several TOCs the client loads one by game type:
     an addon is out of date only when its one TOC differs; with several,
     the TOCs that match the client are taken to be the ones it loads
     **[verify]** and are the ones counted (their dependencies alone), and when none matches the addon is reported as
     "with several TOCs, none for this client's interface". A dependency is
     `RequiredDeps` or `Dependencies` (not `OptionalDeps` or other `Dep*`
     directives, which the client may also treat as required **[verify]**);
     it is installed when `Interface/AddOns/` holds a folder of its name
     (ASCII case folded), "installed, but has no TOC the client loads" when
     that folder has none (such an addon is counted in the summary as
     "needing an addon that has no TOC the client loads", JSON
     `unloadable_dependencies`), and a `Blizzard_*` one is taken to be the
     client's own **[verify]** and never counted missing. The characters are those whose `AddOns.txt` (read by
     `wtfconfig.parse_addons`, LAB_FORMATS amendment of 2026-11-09) lists
     the addon, with the state word as written; an unlisted addon is at the
     client's default and is not called disabled. `sv list --orphans` lists
     a file when no folder of its addon's name is installed, or that
     folder's TOCs declare no `SavedVariables` (an account file) or no
     `SavedVariablesPerCharacter` (a character file); a `.lua.bak` follows
     its addon, Blizzard's files are never listed, an addon whose TOC
     could not be read is not judged, and the saved data of a folder with no
     TOC named after it (often an addon unzipped one folder too deep) is
     left out and named apart. The answer line says that an addon installed
     again reads its file again, so deleting one loses those settings. The
     lab-addon's `WowLab.lua` files
     are left out even when the lab-addon is not installed, because wowlab
     reads them; the caveat counts them. Both are read-only and offline,
     answer first, with one caveat at most and the standing notes behind
     `--notes`. JSON: `AddonsCheckReport`, and `SvListReport` gains
     `orphans` (false without the option), an additive change.
   - `char list` lists every character folder, with "no lab record" where
     there is no `WowLab.lua`.
   - The keybind views see addon action bars through stored
     `CLICK <frame>:<button>` commands.
9. **The lab-addon, schema 5 (ADR-0026, amended 2026-10-21).**
   - The chat line prints once per addon version, or after an unclean
     session.
   - Probes sit behind `/wowlab debug`.
   - Gathering is marked dirty, and done out of combat at most once every
     30 to 60 s and at logout.
   - `CLICK` binding commands are stored. *Narrowed 2026-10-22 (ADR-0026 amendment of that date, Accepted 2026-11-11):* only those whose frame is an action-slot button. *Narrowed again 2026-11-11 (ADR-0026 amendment of that date):* the button part is kept only when it is a mouse-button name or a listed bar-addon name.
   - A salted macro hash is added afterwards by M16-48, only if the launch
     session's macro-place answer needs it. `addon install` copies the salt
     from the user data directory into the installed addon; it is never in
     SavedVariables, and `snap export` leaves it out.
   - The reader reads schema 5, and still refuses a schema it does not
     know (§13.1).
   - The installed TOC carries `## Version`. `doctor` says when the
     installed addon's interface is behind the client's.
10. **Trust at rest and in transit.**
    - The store is created 0700, and its files 0600.
    - From the UI, `sv dump` refuses a path outside the install, and the
      token leaves the URL.
    - Releases carry build-provenance attestation, and runtime dependencies
      get major upper bounds.
    - The capture tool flags free text.
    - The wheel also goes to PyPI (ADR-0031, amended 2026-10-21).
11. **Found and measured.**
    - The README's first screen leads with the one job the panel agreed on:
      snapshot before you break it, see what changed, undo.
    - Contributor setup moves to `CONTRIBUTING.md`.
    - `main` reports a `.dev0` version.
    - GitHub Discussions open, and the release is announced where Forever
      UI players and addon authors gather.
    - The 30-day gate starts at v0.2 (ADR-0031, amended 2026-10-21; M13-13
      follows). Its download count adds PyPI's, read from pypistats.org.
12. **Tests the panel asked for.**
    - A seeded mutation test for `luadata` and the WTF parsers (graders
      only).
    - CI enforcement of "graders activated by marker deletion only".
    - An owner-run `@live` L1 sweep before each release.

The panel's suggestions that the owner declined, or left for later:
- retail and Windows volunteer captures (the README states the limit
  instead);
- a frozen binary (ADR-0031);
- an in-game "restore my bars";
- scoping the pre-write snapshot (L2);
- `--allow-unreadable` (L2);
- a browser harness in CI (ADR-0030).

### 18.2 Order

1. M16-01 (the owner's acceptance of the four amendments) gates M16-32's
   PyPI step and M16-45's schema 5. Nothing else waits on it.
2. M16-02 goes first among the code tickets, because seven seats found the
   problem and the fix is the cheapest.
3. The `[TEST]` twins (M16-03T, M16-09T, M16-11T, M16-23T, M16-26T) land before their
   `[IMPL]` tickets (ADR-0013).
4. Tickets that edit `cli.py` heavily (M16-14, M16-15, M16-16, M16-18,
   M16-19, M16-22) are dispatched so that no two are in flight at once.
5. M16-45 and M16-46 land before M16-05, so the launch capture is at
   schema 5; M16-48 follows M16-05 only if its answer needs the hash. M16-05, the owner's launch capture, runs within 48 hours of
   the launch date the owner confirms.
6. v0.2 is tagged when M16-03, M16-05 and the code tickets the conductor
   names in the review are merged.
7. M16-47 is the wave review.

## 19. M17: the companion wave

*Proposed 2026-11-12 by the conductor, from the product review the owner
asked for (`docs/handoffs/review-2026-11-12.md`), in place of resuming M15.
Picked by the owner the same day, in session: "go with the companion wave,
file the tickets". The tickets are M17-01 to M17-12 in `docs/BACKLOG.md`;
the `CW-` ids below are the plan's names for them (CW-1 is M17-01, CW-2 is
M17-02 and M17-03, CW-3 is M17-04, CW-4 is M17-05, CW-5 is M17-07 to
M17-09, CW-6 is M17-06, CW-7 is M13-02 and M17-10).*

**Aim.** Re-aim `wowlab ui` from an explorer of the install's files to a
companion for the player's account: every character in one place, a history
of each, and a UI that cannot be lost. The CLI stays as the power-user
layer. No invariant moves: everything below reads lab-addon records and
snapshots that wowlab already has, and writes only through `guard`.

| Id | What | Builds on | Size |
|---|---|---|---|
| CW-1 | **Account hub** as the UI's home tab: one row per recorded character across flavors (level, class, spec, item level, gold, last played), sortable and filterable, opening the Character tab. §14.4's alt-dashboard spec is the base | `labaddon.survey`, `char list`, `gear` | M |
| CW-2 | **Timeline**: a character's item level, gold, currencies and gear changes over time, from dated lab-addon records kept in the store at each snapshot | `snapshot`, `labaddon` | M |
| CW-3 | **Back up before patch day**: one button on the home tab for a snapshot, its diff against the previous one in player words, and undo | `snapshot`, M16-10 plan lines | S |
| CW-4 | **Patch-day card**: `addons check` and unreadable SavedVariables shown on the home tab | M16-34 | S |
| CW-5 | **Packaging**: a double-click launcher on macOS as a release asset (from the owner's `install-wowlab-app.sh`) and a frozen binary on Windows. Needs an ADR-0031 amendment, Proposed. *Withdrawn 2026-11-30, below.* | release workflow | M |
| CW-6 | Whether the lab-addon records what CW-1 and CW-2 need (gold, last played, item level); a schema change only if it does not | lab-addon, M16-45 | S |
| CW-7 | Owner and volunteers: one retail capture from the owner's own install (M17-10), and one human Windows run (M13-02) recruited through M16-32's announcement | — | owner |

*Amended 2026-11-13 (owner decision, in session):* gold (M17-06) and the retail capture (M17-10) are dropped. The hub and the timeline do not show gold; the README keeps saying retail is untested. CW-7 is now only the Windows run (M13-02).

*Amended 2026-11-12 (M17-01), CW-1 as built.* The Account tab is the
UI's first tab and opens by default; the order is Account, Character,
Explorer, Gaps, Commands, Looks. It is drawn from one run of the new read
command `wowlab char list --summary --json` (`CharSummaryReport`), which the
page runs with no `--flavor` whatever the header's flavor says, so every
flavor's characters are listed; `/api/run` runs it, and the server gains no
endpoint. One row per character folder `char list` lists, the
`<Realm>/<First>/` folders left out (the lab-addon never writes there). A
row is `recorded` (level from `talents.legacy.player_level`, class and race
from `identity` (schema 4 only), spec, `gear.average.equipped`, professions,
the file's modification time), `no_lab_record` (with `advice` and
`fix_command`, `wowlab addon install lab`) or `not_read` (with `error`).
Each value a record leaves out has a `<value>_absent` reason, which the page
shows as "not recorded" with the reason as the cell's title. Class, race,
spec and profession names come only from game tables already cached for the
flavor's installed version (`SkillLine`'s `DisplayName_lang` for
professions); otherwise the ids are shown. Gold is not in the table: no
schema records it (M17-06 was dropped on 2026-11-13). The text form prints three lines per
character, and `--notes` the standing notes. Clicking a recorded row (or its
name, a button) opens the Character tab on that character, moving the
header's flavor to the row's.

*Amended 2026-12-01 (M25-01).* The roster's table is gone: the character
cards are the roster, and they open the Character tab as its rows did. With
the table went its sorting, its Flavor and Class filters (which also
filtered the Backups lines, the patch-day lines and the addon sources; all
three now list every flavor), its "not recorded" cells with their reasons,
and the shown `advice` and `fix_command` of a folder with no lab record
(the card keeps its own note; the "Missing a character?" card keeps the
install button). `char list --summary --json` is unchanged. A card whose
file could not be read gives the report's `error` itself. The tab's
**About this data** became **Where this comes from**: one sentence on how
old the data is, the time the page read the report, and one line per file a
card was read from, its path from the game folder (flavor folder, then
`file`) with a Copy button and its modification time.

*Amended 2026-12-06 (M25-07), the character page.* A profession is a chip
(icon, name, `133/150`) on the page and on the cards; the bars are gone.
`char list --summary --json` gives each profession an `icon`: its address
on the icon host, from `SkillLine.SpellIconFileID` named by
`ManifestInterfaceData`, both cached for the flavor's version
(`pictures.skill_line_icons`; None when either is not cached; nothing is
fetched). The Action bar section is gone and a Character tab pick no longer
runs `char binds`; Keybinds runs it when it is shown, once per pick. The
Blizzard profile section is gone: after the pick's other reads the page runs
`blizzard show` (what earlier fetches saved; no request to the armory). Its
portrait fills the banner's mark (M25-03). When its gear differs from the
files', one line under the gear says how many slots ("Blizzard's armory
shows 2 slots different from your last save", with the fetch time) and
opens to the slots. The comparison is by item id only; a different suffix
or enchant of the same item is not counted, and the page says so. Items
both sides hold are taken out first, whatever their slot, so a swap counts
nothing; what is left is paired by slot, the armory's slot type (else its
slot name) against the report's slot name as the same letters and digits,
then within a slot family (digits dropped, main and off hand one family),
so two rings swapped and one changed is one slot. A one-sided row says "not
on the armory" or "not in your last save", and "nothing" only when that
slot is really empty on that side. That pairing rests on the armory's slot
types (`FINGER_1`, `MAIN_HAND`, `BODY` for the shirt) matching the shipped
`gear_slots.toml` names **[verify]**; a player who renames a slot in their
own copy of that table breaks it, and the slots then list one-sided. When
the gear was fetched before the character file was last written, the line
adds "from a fetch made before your last save". When the record names no
guild, the guild line shows the armory's, as text with no link. The times
of each part, or the setup words when no API client is kept, are a line of
Where this comes from, which adds that the armory shows the character as
the server last published it, usually after a logout, and may lag
**[verify]**. "Fetch from Blizzard" is a button in a row of
its own after the profile links, shown only when an API client is kept, and
runs `blizzard fetch` on its click. **About this data** became **Where this
comes from**, as on the roster: the character file's path from the game
folder with a Copy button and its modification time, one line naming what
the save leaves out with the record's reasons, the armory line, then the
record's notes, See it dressed's notes and every save. What the page no
longer shows: the long intro (which commands the page runs and what each
link sends; INSTALL.md's disclosure table keeps the network facts), the
spec name, the overall average item level, the class, race and spec ids and
the exact item level behind the rounded one, the armory's summary (level,
race, class, spec, faction, ruleset, its two item levels), the guild's
member count (its name stays, as above), the portrait's address as text, and the armory's full gear
list (only the slots that differ are listed).

*Amended 2026-11-13 (M17-04), CW-3 as built.* A *backup* is a snapshot of
one flavor of this install in wowlab's store that is not a saved profile
and was not added by `snap import`: one the player took, the first run's,
or the write gate's pre-write snapshot (`wowlab_core.lastbackup`). The game
*updated* since it when the flavor's version from discovery differs from
the version the newest backup recorded; with either unknown, nothing is
said. `char list --summary --json` carries `backups`, one line per listed
flavor (the client's version, the newest backup's id, time and version, and
`game_updated`), or `backup_error` when the store cannot be listed; the
text output is unchanged. The Account tab draws a Backup panel from it
above the table: per flavor (filtered by the hub's flavor filter), the
newest backup's age and version, "The game updated since your last backup"
when `game_updated`, **Take a backup now** and, with a backup, **Restore this
backup…**. Take a backup now runs `snap create --flavor <that flavor> --json`
(no confirm: it writes only into the store) and then `snap diff <the line's
backup> <the new one> --json`, and shows its `plan_lines`; with no earlier
backup it says there is nothing to compare. A note `snap create` prints
beside its report (that wowlab could not confirm the client was closed) is
shown with the result. After any run from the Commands tab, showing the
Account tab again reads `char list --summary` again, keeping the filters,
so a snapshot taken there or before a confirmed change is the next diff's
base. Restore opens the Commands tab
on `snap restore` with the id filled in and runs nothing; the plan and
Confirm are that tab's (§16.1), unchanged. `doctor`'s next steps gain the
item `backup`, listed only as `stale` when the game updated since the
newest backup of a flavor: "Backup: the game updated since your last
snapshot", both versions, and `wowlab snap create` (with `--flavor` on an
install with several) as the fix.

*Amended 2026-11-13 (M17-03), CW-2's page as built.* The Character tab
gains a History panel under the gear, drawn from `char history --json`
(M17-02) for the character picked, as the fourth read of a pick (after
`char gear`, `char binds` and `char macros`, one run at a time); the tab's
intro names it. A save's time is the file's modification time (when the
game wrote it, or when a restore put it back) and the panel says so; a
save with `same_bytes_as_ns` is marked "likely restored (same as <time>)".
With two saves or more: a line with how many and from when to when, two
small charts (equipped item level, the client's average as recorded, shown
to one decimal; and level; one step per save, not spaced by time, oldest
left, a line broken where a save does not record the value), each with a
caption giving its lowest and highest value in words; then a
table of every save (time, level, equipped item level, spec, where it is
held), the charts' text alternative, in a labelled, focusable region; then
the changes, newest first, in player words: a restore, a level, equipped
item level or spec that differs from the save before (or that only one of
the two records), each gear change by the report's slot name in `char
history`'s own words (another item; same item id, a different instance;
same instance, another item level, the client's figure), a currency with
"not listed" for a side that does not list it, the panel-changed note, and
"not compared" reasons; with no change, "No change in what both saves
record". Copies
that could not be read and snapshots that did not load follow, then the
report's notes behind a closed summary. With one save or none, the panel
says so and what makes history appear (log out or `/reload`, then take a
backup). The charts are SVG the page's own script makes from numbers and
dates only, in a closed set of elements (`svg`, `polyline`, `circle`,
`text`) and attributes, hidden from screen readers; no new library, and
gold is not charted (M17-06 was dropped on 2026-11-13).

*Amended 2026-12-07 (M25-13), the Timeline as built.* The character
page's Progress card and What changed list (M18-05, which replaced the
two small charts above) are one **Timeline** card, drawn from the same
`char history --json`. A range (Week, Month, All; the saves up to 7 or 30
days before the newest, default All) picks the saves shown. It holds the
first and last level and equipped item level of the range in figures; one
SVG chart with the level and the equipped item level as two lines, each
scaled to its own range, one step per save at the centre of its column;
and under it a strip with one column per save and a marker for each save
that changed something, compared with the save before it in the whole
history (so a range starts with that save's real change). A marker shows
an item's icon when a save put on an item and the icon tables are cached,
else a glyph for a level change, a profession's skill or cap rising (or
one learned), a spec switch or talent change, or a restore. A restored
save (`same_bytes_as_ns`) is marked as a restore first, and what changed
with it is said to be as in the save it repeats, never an upgrade or a
level change. A marker is named by its summary (its `aria-label`), and
hovering or focusing it writes the summary into a line under the strip
(for the eye; no live region); clicking it opens that save's changes in place as `char
history`'s text output prints them (the report's `texts`), and a second
click or Close shuts it. `char history --json` gains, per row,
`profession_changes`, `professions_not_compared`, `talents_changed`,
`talents_not_compared`, `spec_changed_from` and `spec_changed_from_name`,
and per report `texts`, `item_icons` and `icons_absent`. A talent change
is a different export string between two saves of the same client build
and spec (the string's header holds the spec id)
(a patch that reshapes a tree changes the string with no choice made),
else a different set of purchased nodes of the active class config by
tree and node. The table of every save and the changes, newest first,
stay under About this data.

*Amended 2026-11-13 (M17-05), CW-4 as built.* The Account tab's
**Patch day** card sits between the Backup panel and the table. Once
the hub's report is read, the page starts, for each flavor in the
report's `flavors`, `addons check --flavor <f> --json` and
`sv list --orphans --flavor <f> --json`, one at a time, and again whenever
the hub's report is read again; nothing waits for them (the Explorer's
tree is asked for beside them). Per flavor (filtered by the hub's flavor
filter):
- when the client's interface is unknown, first: "wowlab cannot tell
  which addons are out of date: it cannot work out this game's interface
  version", whatever else is listed (`addons check`'s other caveat, about
  unreadable `AddOns.txt` files, concerns characters the card does not
  show, and is not shown);
- with the interface known, a count: an addon is current when the client
  loads a TOC of it (`selection` is not `no_toc`) and every TOC in
  `counted_tocs` is `matches`; "All N addons are current for this game
  version", or "N of M addons are current for this game version; K could
  not be checked";
- "Made for another game version" (`out_of_date`, `no_toc_for_client`):
  the interfaces the TOC lists and the game's, with "so the game lists it
  as out of date" when every listed interface is lower, then "The game
  skips these unless "Load out of date AddOns" is ticked in its AddOns
  list" **[verify]** (the card says "(not yet confirmed)" once, on the
  first flavor's list);
- "Needs an addon that will not load" (`missing_dependencies`,
  `unloadable_dependencies`);
- "Could not be checked": no TOC named after the folder, a TOC that could
  not be read (with its error), or no `## Interface:` line;
- "TOC files read in part" (added 2026-11-23, M22-21): an addon one of
  whose counted TOCs `addons check` read in part (`partial`, a TOC larger
  than wowlab reads whole), judged by the lines before its file list; it
  still counts as current when that header's interface matches, and a
  header with no `## Interface:` line is "has no Interface line in the part
  of its TOC file wowlab read";
- "Saved data no installed addon declares": each orphan with its size and
  why (no addon of that name is installed, or it is installed and declares
  no saved data at the file's scope; names matched with ASCII letters
  folded, `wtfconfig.fold_name`'s rule, against `addons check`'s list),
  then the CLI's sentence that deleting such a file loses those settings.

`sv list --orphans --json` does not mark its own caveat, so the page
shows none from it; the folders it leaves out are on the "Could not be
checked" list (no TOC, TOC not read) or on the "TOC files read in part"
list (a TOC read in part whose header declares no saved data; amended
2026-11-23, M22-21). No command reports SavedVariables files
that fail to parse, so the card's last list is the orphans, as the
ticket's acceptance names them. Each line's name opens the Explorer on the
file (the TOC, the addon folder, or the SavedVariables file), once the
tree is read. Read-only.

*Amended 2026-11-13 (M16-131), as built.* The read is an option on the
command that already lists the files, `sv list --unreadable [--json]
[--notes]`, rather than a new command or a field on `addons check` (which
reads TOCs, not saved data): each SavedVariables file `sv list` would list
(Blizzard's, the lab-addon's and `.lua.bak` files included) is read by
`luadata.read` from the install root one folder at a time, as data and
never run (L3), within the parser's own bounds, and nothing is written
(L1). A file that does not read is listed with a kind (`refused`, with the
parser's line and column; `too_large`, past a size, depth, budget, number
or string bound, so not checked; `not_opened`), whether it is a `.lua.bak`
(`backup`), the reason in player words and the parser's or the system's
own message (`detail`).
- Refusal words are those `sv dump` prints, with these additions. A file
  is named as cut off by a crash or a full disk during a save when it ends
  inside a table (the parser reports the table's opening brace), inside a
  string (the parser reports where the string opens; also in `sv dump`), or
  when the refused token runs to the end of the file as the listing sized
  it (a name such as a cut `true`, a number, an operator; `sv dump` does
  not know the size and keeps the parser's words for these). The parser's
  "N-byte token" suffix is never shown. A bare name is "a name where a value
  should be, which the game is not known to write" (also in `sv dump`).
- Bounds in player words: "larger than wowlab reads (over 256 MiB)",
  "tables nested more than 200 deep", "too much data for wowlab to hold in
  memory", a number of more than 4,300 characters, a text value over
  64 MiB; each "so wowlab did not check it".
- A `.lua.bak` row adds: "This is the game's backup copy, which it does
  not load; it is replaced at a later save" **[verify]**.
- The one caveat: when a listed file the game loads (not a `.lua.bak`) was
  refused or could not be opened, "If the game cannot load such a file
  either, whatever saved it (an addon, or the game's own interface) finds
  no saved settings, and most addons then start from their defaults; the
  game saves what it then holds over the file at the next logout or
  /reload **[verify]**. wowlab snap create keeps a copy of each listed file,
  and of its .lua.bak, as it is now." Else, when one is past a bound,
  "wowlab did not check a file past its limits; that says nothing about whether
  the game loads it." Else (only `.lua.bak` files) none.
- The standing note says wowlab is stricter than the game in places: it
  refuses things the game is not known to write (a long comment, a
  long-bracket string, a function) and number spellings not yet seen in a
  real file, such as an infinite value **[verify]**, so a file edited by
  hand, or one holding such a number, may be listed and still load.
- "(not yet confirmed)" is said once per report, and once per card.

A file gone since the listing is not listed. `--unreadable` with
`--orphans` is a usage error. JSON: `SvListReport` gains `unreadable`
(false without the option) and `read_failures` (one `SvReadFailure` per
listed file, in `files`' order), an additive change; the `.lua.bak`
sentence is not in `reason`, `backup` says it. The card runs it per flavor
after `sv list --orphans`, again on every hub read (about 26 s for four
valid 50 MB files, measured in review, against the 120 s run timeout; not
cached), and shows "Saved data wowlab could not read" (each file, opening
the Explorer, with its reason and the `.lua.bak` sentence) before the
orphans, with the caveat under it by the same rule. Every SavedVariables
file of both real captures reads; the failures are graded on constructed
files, some of them a real capture cut short.

*CW-5, amended 2026-11-30 (owner decision, "drop both apps and ship PyPI only"; ADR-0031 and ADR-0038 amendments of that day, M22-31):* both apps are withdrawn. Releases ship the wheel, the sdist and `SHA256SUMS` on GitHub and the same wheel and sdist on PyPI, and nothing else; install is `uv tool install wowlab` or `pipx install --python python3.12 wowlab`. The amendment of 2026-11-12 below is history. Earlier releases keep their app downloads.

*CW-5, amended 2026-11-12 (M17-13):* ADR-0031's amendment of that date and ADR-0038 are accepted. The macOS download is a frozen PyInstaller app, not a launcher over a clone; the owner's `install-wowlab-app.sh` is the model only for what a double-click does. M17-08 and M17-09 carry the details.

**Order.** The wave starts after M16-05 (the launch-client session and
its capture). v0.2 (M16-33, M16-32) ships before the wave's review
(M17-12). *Owner decision, 2026-11-12:* the wave runs before v0.2
ships (ADR-0024).

**Deferred by this pick.** M15-06 to M15-13 and Wave 7 (they
duplicate wow.export and Wowhead and would retire "never reads `Data/`"),
`char advise --send`, crew-book, comp-builder and the db2lake SQL command.

## 20. M19: the crew book

*Proposed 2026-11-18 by the conductor, on the owner's pick. The owner named
the crew book as the companion feature they want most on 2026-11-17 and, on
2026-11-18 in session, picked it as the wave after M15 ("Crew book": write
the plan section and tickets, have them reviewed, then build). ADR-0036
(accepted 2026-11-11) is the decision that lets a feature keep other
players' names; its five terms are quoted by number below. The tickets are
M19-01 to M19-11 in `docs/BACKLOG.md`. The wave starts when M15-12 closes.*

**Aim.** Remember the players you group with: who they were, when and
where you last grouped, and your own rating and note about them; and say so
in your own chat window when one of them joins your group again. Everything
stays on the player's machine. The idea's "warns when they are near"
(`docs/LAB_IDEAS.md` §C) is, in this wave, "is in your group"; a tooltip
line or a nearby-unit check is not built.

**What does not move.** No invariant changes. The addon is still data-
producing Lua the Lab never runs (ADR-0026, L3). The Lab reads the record
read-only (L1) and removes or edits entries only through `guard` (L2).
Nothing uploads (ADR-0019, ADR-0031). comp-builder is not part of this
wave.

### 20.1 What the addon keeps

A new file, `lab/addon/WowLab/Crew.lua`, and a new account-wide saved
variable, `WowLabCrewDB`, declared on the TOC's `## SavedVariables:` line
beside `WowLabDB`. It has its own version number
(`WowLabCrewDB.schema = 1`) and does not change the per-character schema
(4 on `main`, 5 on the parked M16-45 branch), so this wave does not wait
for M16-45.

"Account-wide" is the client's word and is narrower than it sounds: the
file sits in one game account's folder inside one flavor folder. A
Battle.net login with several game accounts has one book per account, each
flavor folder has its own, and when a flavor folder is renamed (GLOSSARY,
flavor folder) the book stays where it was. The README and the empty-state
sentence of `crew list` say so.

```
WowLabCrewDB = {
  schema = 1,
  on = true,                 -- absent or false: nothing is recorded
  started = 1794950000,      -- time() when the book was (last) started
  probe = { loads = 12 },    -- as §13.1's probe, for this file
  skipped = 0,               -- reads skipped, counted per attempt (below)
  current = { ["Inventeda-Fakerealm"] = true },  -- counted in the group the player is in now
  players = {
    ["Inventeda-Fakerealm"] = {  -- the key is the player's Name-Realm
      class = "MAGE",        -- the class token, as UnitClass gives it
      level = 60,            -- only a positive number is stored
      role = "HEALER",       -- the last role other than NONE; left out when never set
      guild = "…",           -- the last one seen; never cleared by a nil
      met = 3,               -- groups shared (below)
      first = 1794950000,    -- time() of the first group
      last = 1795640000,     -- time() of the latest
      where = "…",           -- the instance's name, as the client gives it; left out in the open world
      where_id = 2291,       -- its instance id
      rating = "good",       -- "good" or "bad"; left out when unrated
      note = "…",            -- the player's own text; left out when empty
    },
  },
}
```

(Keys changed from a `Name-Realm` placeholder to a constructed name on
2026-11-19, M19-04: in `docs/` a `WowLabCrewDB` assignment's player keys
must come from the repository test's fixed list of constructed names.)

- **Nothing here is proven on the client.** The repository's captures
  prove only `UnitClass("player")`, `C_Timer.After` and that
  `issecretvalue` can be probed. Every other call this section names is
  from community documentation and is **[verify]** until M19-07:
  `GROUP_ROSTER_UPDATE`, `UNIT_NAME_UPDATE`, `IsInGroup`, `IsInRaid`,
  `UnitName` or `UnitFullName` on `partyN` and `raidN`,
  `GetNormalizedRealmName`, `UnitIsUnit`, `UnitClass` and `UnitLevel` on
  another unit, `UnitGroupRolesAssigned`, `GetGuildInfo(unit)`,
  `GetInstanceInfo`, `time`, `UNKNOWNOBJECT`. Each is tested for before it
  is called, and a missing one gives that field (or, for the name calls
  and the roster event, the whole feature) an `absent` reason that
  `/wowlab crew` prints, as `Identity.lua` does.
- **Off until turned on (term 2).** With `on` absent the addon registers no
  roster event and calls no unit-name API; if `WowLabCrewDB` loaded as
  nil it creates nothing, so a book is never replaced by an empty table
  just by loading. `/wowlab crew on` turns it on, sets `started` if there
  is no book, and prints the notice of §20.5; `/wowlab crew off` stops
  recording and keeps what is stored; `/wowlab crew` alone says whether it
  is on, how many players are kept, when the book was started, and any
  `absent` reason.
- **Said at every login.** Whenever the book is on, the addon prints one
  line after the first on-world pass: "Crew book on: N players. /wowlab
  crew off to stop." A snapshot restore, an undo or an `sv merge` can
  bring `on = true` back (§20.3), and this line is how the player sees it.
- **A failed load.** The Forever beta once wrote SavedVariables and did
  not load them back (§13.4). The account file has had no watcher, so
  `WowLabCrewDB` carries its own `probe = { loads = n }`, raised at
  `ADDON_LOADED` like §13.1's. The addon cannot tell a lost book from a
  first one. So whenever it starts a new book it prints one chat line
  saying so, and `started` lets the player (and `crew list`) see that a
  book is younger than they remember. An earlier snapshot still holds the
  old one.
- **When it records.** On `GROUP_ROSTER_UPDATE` and `UNIT_NAME_UPDATE`
  (debounced by the 2 s the other sections use) and once after the first
  on-world pass, while the player is in a party or raid: `raidN` units in
  a raid, `partyN` otherwise, the player skipped with `UnitIsUnit`, never
  by comparing names. As `Actions.lua` does, nothing is read while
  `InCombatLockdown()` is true or cannot be asked; the pass runs again at
  `PLAYER_REGEN_ENABLED`.
- **`met`.** A member is counted once per group. `current` holds the keys
  already counted in the group the player is in, is saved with the book so
  a `/reload` or relog inside the same group does not count or warn again,
  and is emptied when a pass finds the player in no group. A crash loses
  what was not saved, like everything else here.
  *Limit (2026-11-19, owner decision on M19-10's domain review):* `current`
  is account-wide but a group belongs to one character, so logging out to
  an alt and back while still in a group counts that group again (and
  warns again). The saved shape does not change for it; the README says so.
  Battleground and arena teams count as groups (owner decision, same date):
  the owner wants PvP teammates recorded.
- **The key** is `Name-Realm`. A realm that comes back nil or empty means
  the player's own realm, filled from `GetNormalizedRealmName()`; if that
  is nil too the member is skipped, and a key ending in `-` is never
  written. Whether a cross-realm member's realm arrives already
  normalized is **[verify]**. No GUID is read or stored (ADR-0036).
- **The book knows names, not people.** A player who renames or moves
  realm appears as a new entry and the old entry keeps the note; someone
  else may later take a name that was rated. The warning, the README and
  `wowlab crew --help` say so.
- **Secret values.** In combat or restricted content the client may hand
  addon code a secret value (GLOSSARY). It is believed to refuse use as a
  table key (a hypothesis, **[verify]**). Every value read (name, realm,
  class, level, role, guild, instance name, type and id) goes through the same
  `issecretvalue` test `Actions.lua` uses. A secret name or realm skips
  the member; any other secret value leaves that field as it was. Each
  skip adds one to `skipped`, which counts attempts, not players. Without
  `issecretvalue` each member is read inside its own `pcall`, so one bad
  value cannot end the pass.
- **Names not loaded yet.** A member whose name is nil or equal to the
  client's `UNKNOWNOBJECT` text (compared only after the secret test) is
  skipped without counting and tried again on the next event or pass.
- **Role and guild.** `UnitGroupRolesAssigned` is believed to return
  `NONE` unless the group set roles, and the repository has no evidence
  that Forever has a group finder; so `NONE` never replaces a stored role
  and the Lab labels the field "role (if the group set one)". A nil guild
  can mean "not loaded yet", so it never clears a stored guild.
- **Where.** `GetInstanceInfo()`'s instance type decides: when it is
  `"none"` (the open world) `where` is left out, because the id returned
  there is believed to be the continent's, and 0 is a real one. Otherwise
  `where` is the instance's name as the client gives it (in the client's
  language, with `|` removed) and `where_id` its id. Keeping the name
  means the Lab needs no game table to show it: no `Map` download, and
  nothing changes in `names fetch`, `doctor` or the "What leaves your
  machine" block.
- **Times.** Unlike the per-character record (§13.1, "no wall-clock time"),
  crew records carry `time()`, and the warning formats one with `date()`: "last grouped on a date" is the point of the
  feature, and these records never enter the repository (term 3), so the
  scrub tool has no time to shift. *(History: term 3 was lifted on
  2026-11-23; a captured book keeps its times as the scrub leaves them.)*
- **Limits.** At most 5,000 players. When full, the unrated, un-noted
  player with the oldest `last` is dropped first; a rated or noted player
  is never dropped, and when all 5,000 are rated or noted the addon
  refuses new members and new ratings alike and says so once per session.
  A note is at most 200 bytes after trimming spaces; a longer one is
  refused with one line, never cut, since a cut can split a character
  (200 bytes is about 66 characters of Chinese, Japanese or Korean text,
  and the chat box is believed to cap a whole command near 255 bytes).
  In game, control characters and `|` (the client's escape character) are
  removed before storing and the 200 bytes are measured after that; the
  removal is byte-level and leaves multi-byte text alone. At the desk a
  note holding either is refused (§20.3). The 5,000 drop
  order cannot be exercised in game and is proven only by reading the
  code.
  *Amended 2026-11-20 (M20-14; owner decision, ADR-0036's second note of
  that date):* a note is at most 2,000 bytes, in game and at the desk, and
  still refused rather than cut. The chat box's cap (believed near 255
  bytes) keeps a note typed in game well below it.
- **Rating and note in game.** `/wowlab crew good [Name-Realm]`,
  `/wowlab crew bad [Name-Realm]`, `/wowlab crew clear [Name-Realm]` (drops
  the rating), `/wowlab crew note [Name-Realm] <text>` (empty text drops
  the note). A first word is a name only if it contains `-`; otherwise the
  current target is used when it is a player. Unlike the rest of
  `/wowlab`, the name and the note are not lowercased. A name that is not
  in the book and not in the group is refused with one chat line (the
  target is exempt); a rated or noted player need not have been grouped
  with (`met = 0`). Every reply ends by saying the change is kept at the
  next `/reload` or logout and that a crash loses it, as `/wowlab save`
  does.
- **The warning.** When a member is first counted in a group and already
  has a rating or a note, one line in the player's own chat frame
  (`DEFAULT_CHAT_FRAME:AddMessage`): "a player named X-Realm, whom you
  rated bad", how many groups, the date of the last, and the note. Every
  field printed (name, realm, guild, note) has `|` doubled and line
  breaks removed at the moment it is printed, whatever was done when it
  was stored: a record can also come from a desk edit, a restored
  snapshot or a merge.
  `/wowlab crew who` prints the same line for every known member of the
  current group. The addon never sends a chat message, whisper or addon
  message: the static checks refuse, for the whole addon,
  `SendChatMessage`, `BNSendWhisper`, `ChatFrame_OpenChat`,
  `ChatEdit_InsertLink`, `C_ChatInfo` and `C_Club` (the last two are
  refused on `main` on 2026-11-18; M19-01 adds the rest). Whether a line
  printed this way reaches `Logs/WoWChatLog.txt` when the player has
  `/chatlog` on is **[verify]** (believed not).
- **Static checks.** On `main` on 2026-11-18,
  `tests/addon/test_lab_addon.py` refuses for the whole addon everything
  `Crew.lua` must do: the name-reading calls (`FORBIDDEN_APIS`); `time`
  and `date` (`CLOCK`); `name` and `realm` as keys or locals
  (`NAME_FIELDS`); the declaration of `UnitName`,
  `GetNormalizedRealmName` and `GetGuildInfo` in `wow_client.yml`
  (`STD_PRIVACY`, which is global, not per file); any unit token but
  `"player"`, and a unit call with a non-literal argument
  (`test_every_unit_token_argument_is_player`); an index built by
  concatenation, which `players[name .. "-" .. realm]` is
  (`test_sources_build_no_index_by_concatenation`,
  `test_no_concatenated_value_is_used_as_an_index`); and a TOC with any
  saved variable but `WowLabDB` (`test_toc_saved_variables`). M19-01, a
  tests-only ticket that lands first, builds one per-file relaxation
  mechanism for `Crew.lua`, names each relaxation, adds the chat
  refusals above, and adds a test that every other file still refuses
  all of it. In `Crew.lua` each name call sits behind the `on` test.
  `UnitGUID` stays refused everywhere. Behaviour a source scan cannot
  prove (the drop order, the note rule) is pinned as named constants and
  short functions whose text the scans grade; the byte measure (2,000
  bytes since 2026-11-20, M20-14; 200 before) is mirrored in Python, where M19-03 tests it (the character rule differs
  on purpose: the game removes, the desk refuses).
  *Note (2026-11-19, M19-01, conductor decisions):* `Crew.lua` is not
  section code, and `/wowlab skip` does not reach it; its switch is `on`.
  The M11-37 scan accepts its client calls in functions behind the on and
  combat tests, in the pinned helpers, a `type()` test of a name call
  anywhere, and in `ns.CrewCommand` the typed text, `time` and `date`. It
  may call `ns.On` there only for `GROUP_ROSTER_UPDATE`, `UNIT_NAME_UPDATE`
  and `PLAYER_REGEN_ENABLED`, plus once per event at file level for events
  Core.lua already registers at file level, so nothing new is registered
  while off. Handlers are named local functions that never read the event
  or its payload, except `crewLoaded`, which compares the addon name. A key of `players` or `current` is `name .. "-" .. realm`
  from the name calls, or a key walked from those tables. Those handlers
  are gated, except one pinned `crewLoaded` at
  `ADDON_LOADED`, which raises `probe.loads` whenever a book exists, on or
  off ("like §13.1's"), and creates nothing. `"NONE"` and `"none"` appear
  only after `==` or `~=`. `pairs` may walk `players` and `current`.
  Core.lua's slash handler is the one caller, as `ns.CrewCommand(message)`.
  The M11-13 check is not relaxed. M19-10 inherits these rules and adds no
  relaxation and no test entry. Rating the target and `crew who` do nothing
  while off or in combat. Left to the M11-13 check and review: an entry's
  own fields; a typed NAME-REALM is found by walking `players` and
  comparing. *Added 2026-11-19 (M19-10 security review):* a book whose
  `schema` is not the file's pinned `local CREW_SCHEMA = 1` is left alone:
  `crewOn`, `crewLoaded` and the head of `ns.CrewCommand` test it (the
  handler then prints one fixed line of the addon's wording and returns),
  and no other function writes into any table it did not build.
- **The TOC note** stops saying "No names, realms or GUIDs" without
  qualification: "No GUIDs. No names or realms unless you turn the crew
  book on (`/wowlab crew on`), and then only on this computer."
- *As built (2026-11-19, M19-10).* `lab/addon/WowLab/Crew.lua`, the TOC
  lines above and `/wowlab crew` with `on`, `off`, `good`, `bad`, `clear`,
  `note` and `who`. **Confirmed** on the client only by earlier captures:
  `UnitClass("player")`, `UnitLevel("player")`, `C_Timer.After`,
  `InCombatLockdown` out of combat and that `issecretvalue` can be probed.
  Still **[verify]** until M19-07: every other call and event in the list
  above, plus `UnitIsPlayer` (the target is used only when it is a player);
  the realm parts; roles; `GetInstanceInfo` in the open world and in an
  instance; secret values in instances; `WowLab.lua.bak`; the chat log; the
  account probe across a logout; the drop order. Choices made in building
  it: the name call is `UnitName` (not `UnitFullName`); the walk is
  `raid1`..`raid40` or `party1`..`party4`, a unit that does not exist giving
  a nil name; the first pass waits 15 s after entering the world, like
  Core.lua's, so `/wowlab crew off` can be typed first, and a typed
  `/wowlab crew` command runs a pass at once; `where` is set when a member
  is first counted (left out when that group is in the open world) and
  whenever a later pass finds the group in an instance; the warning gives
  the groups and the date as they stood before this group; a typed name is
  matched exactly, or case-blind when exactly one key matches; ratings and
  notes are refused while the book is off. The roster events are
  registered once per session, at the first `PLAYER_ENTERING_WORLD` the
  book is on and out of combat, or by any `/wowlab crew` command while it
  is on (`/wowlab crew` says when it was waiting). Lines are printed with
  `print`, which writes to the default chat frame, not with
  `DEFAULT_CHAT_FRAME:AddMessage`.
  *Fix round 1 (2026-11-19, M19-10 reviews):* the file's schema is the
  pinned `local CREW_SCHEMA = 1`; a book of any other schema is left wholly
  alone (`crewOn`, `crewLoaded` and the slash handler's first lines test
  it, and every store sits behind the gate, in the slash handler or in the
  pinned probe handler). `good`, `bad` and `clear` given a word without a
  `-` are refused rather than applied to the target; a note given to the
  target names the target in its reply. Printed fields also lose the
  bidirectional embeddings and isolates (U+202A to U+202E, U+2066 to
  U+2069). The warning says "last seen in <guild>", since a guild is never
  cleared. The term-2 notice printed in game says "and probably the game's
  backup of it" (the backup is [verify]) and that battleground and arena
  teams count, as the sentence of §20.5 now does (changed the same day).
  *Fix round 2 (2026-11-19, code review):* `/wowlab crew off`, and `on`
  for a book that was off, empty `current`, so a group joined while the
  book was off is counted and warned about once it is on. Without the
  client's `time` a new book has no `started` and the status says the date
  is unknown. The login line is said even when nothing can be recorded (a
  missing call or event, an unreadable book), with the reason. It cannot be
  said when the world loads in combat: every file-level handler of
  `Crew.lua` but the pinned probe must start with the on and combat tests
  (M19-01's `_crew_on_call_ok` and `_crew_handler_ok`), so nothing runs then;
  the next loading screen or `/wowlab crew` command says it.
  *Not done (2026-11-19):* stripping spaces from a cross-realm member's
  realm (domain review): the key rule of M19-01 accepts only
  `<name> .. "-" .. <realm>` built straight from the name calls' locals, so a
  `string.gsub` of the realm cannot be a key part. One player can therefore
  have two keys (§20.6).

### 20.2 What the Lab reads

A new module `wowlab_core.crewbook`: finds
`WTF/Account/<account>/SavedVariables/WowLab.lua` through `layout`, parses
it with `luadata` and reads `WowLabCrewDB` into Pydantic models
(`CrewBook`, `CrewPlayer`), through the root-anchored read `labaddon`
already uses for the same file. An absent table, `on` absent or false, an
unknown `schema` and a malformed entry each have a stated outcome (not
turned on; turned off with N kept; refused with the number; the entry
listed as unread with its key, the rest read). It writes nothing and
imports no network module. As everywhere, the
file is the previous session's (GLOSSARY): the report says "as of your last
logout or /reload".

`wowlab crew` (a new command group). Every crew command takes `--flavor`
and `--account` as `char` does; with more than one book to choose from and
none named, it lists the candidates and exits 2.

- `crew list [--rated good|bad|any] [--noted] [--search TEXT] [--sort last|met|name]`:
  one line per player, newest first by default. `--json` is `CrewReport`.
- `crew show NAME-REALM`: everything kept about one player.
- The instance is shown by the name the record holds (§20.1, "Where").
- `crew show` matches the typed name after Unicode NFC and case folding,
  ignoring spaces and the apostrophes U+0027 and U+2019, and lists the
  candidates when more than one key matches. The stored key is never
  split or rewritten and is shown as stored.
- Everything read from the file is other people's text. The CLI prints it
  only through the escaping path that neutralises C0, C1 and bidi control
  characters, never through the player-copy rewriting used for wowlab's
  own sentences; `--json` is ASCII-escaped as everywhere.
- `crew list` gives the day the book was started, and its empty-state
  sentence says which game account and flavor folder it read.
- With the feature never turned on, the answer is one sentence saying so
  and how to turn it on in game; exit 0.

### 20.3 What the Lab writes

All through `guard` (L2): refused while the client runs or its state is
unknown, a snapshot first, journaled, and `wowlab undo` after. The `WTF`
root of guard's allowlist covers `WowLab.lua` and `WowLab.lua.bak`.

- `crew forget NAME-REALM` and `crew forget --all` (term 5). A forget
  removes the player from `players` and from `current`, in `WowLab.lua`
  and in the game's backup `WowLab.lua.bak` (the client keeps a `.lua.bak`
  beside every SavedVariables file, believed to be the previous save:
  `docs/LAB_FILE_MAP.md`; left alone, it would hold the forgotten player
  for as long as the addon is disabled or removed). After it the bytes of
  the name are in neither file. `--all` leaves `schema`, `on`, `started`,
  `probe` and `skipped` as they were and empties `players` and `current`.
- What a forget does not reach, said in its plan and in its result: "This
  command first saves a copy that still holds this player, so `wowlab
  undo` can bring them back. That copy and every earlier snapshot stay in
  wowlab's snapshot folder (<path>) until you remove them with `wowlab
  snap rm` and run `wowlab snap gc`. Archives you made with `snap export`
  keep theirs." `snap rm` did not exist on 2026-11-18; M19-09 would
  build it, if the owner agrees (the owner agreed on
  2026-11-19: command line only) (§20.8, decision 9), and until it exists
  the sentence says "wowlab cannot remove a snapshot yet". *2026-11-19
  (M19-09):* `snap rm` exists (§6.9), and the sentence is the one quoted
  above. Removing a
  forget's own snapshot ends `undo` for that change and every earlier
  one, which `snap rm`'s plan must say. *Corrected 2026-11-19 (M19-09
  review):* removing it ends `undo` of that change while it is the most
  recent one; `undo` only ever reverses the most recent change, so it
  never reached an earlier one. `snap rm`'s plan says which case applies
  (§6.9). *2026-11-19 (M19-09 security review):* the sentence
  adds, after `wowlab snap gc`, "; files stored in the last hour stay
  until a `snap gc` run after that hour" (§6.9).
- **The backup's cases.** `WowLab.lua.bak` absent: left absent. It does
  not hold the player: left alone. It cannot be read, or holds a schema
  wowlab does not know: the forget refuses, naming the file, and changes
  nothing.
- `crew rate NAME-REALM good|bad|none` and `crew note NAME-REALM TEXT`:
  the same edits the slash commands make, for a player who would rather
  type a note at the desk. A note over 2,000 bytes (200 until
  2026-11-20, M20-14), or holding a control
  character or `|`, is refused. The edit is a targeted change to the one
  entry, its string written with `svmerge`'s quoting helper (private
  on 2026-11-18; M19-03 makes it shared): every other byte of `WowLab.lua` is kept (L4).
- **Which entry.** A write command acts only on an exact stored key or on
  the single key the matching rule of §20.2 finds; with more than one
  match it refuses and lists the stored keys. The plan shows the stored
  key. The crew write commands declare `--expect`, not `--dry-run`, as
  `sv merge` and `macros fix` do: the pin is each file's SHA-256 as read
  and the SHA-256 of the bytes it would write (`WowLab.lua`, then
  `WowLab.lua.bak` when it is written), joined by `:`, so a file that
  changed between plan and confirm cannot resolve to another entry.
  M19-03 registers them in `cli.EXPECT_FIELDS`; M19-06 adds the UI's
  pin-check sentence. `wowlab ui` passes the exact key from
  `crew list --json`.
  *Amended 2026-11-19 (M19-03, as built):* `crew forget`'s pin always has
  four parts, `target_sha256:written_sha256:backup_sha256:backup_written_sha256`:
  the backup pair is pinned even when `WowLab.lua.bak` is not written (its
  SHA-256 as read, twice, when it is left alone; `absent:absent` when there
  is none), because the UI reads a pin from fixed report fields that must
  each hold a value. A backup that changed between plan and confirm is
  refused. `crew rate` and `crew note` pin two parts,
  `target_sha256:written_sha256`. A forget refuses while the name is still
  in either file: as a player key that folds the same under §20.2's rule
  (the whole key), or in any other loaded string (a note, a guild or
  instance name, an escaped spelling) with no letter or digit directly
  before or after it. Not found, and accepted: a name inside a Lua comment
  in another spelling, or split across two notes; the client writes
  neither.
- **What these commands never do.** They never create `WowLabCrewDB`,
  never change `on`, and refuse a `schema` they do not know. Their guard
  label, which reaches the journal, the snapshot's message, `snap list`,
  `undo` and export archives, names no player and no note text
  ("crew forget (1 player)").
- **Other routes that write the book.** `snap restore`, `undo` and `sv
  merge` on the account `WowLab.lua` can bring back forgotten players and
  `on = true`, and an imported snapshot can bring in a book from another
  machine. Their plans say so when they do ("brings back the crew book:
  on, N players"), and the addon's login line (§20.1) shows the result.

The book is as of the last logout or `/reload`; guard's re-check at
confirm catches a session played in between. These are `luadata` edits of
a SavedVariables file, which `svmerge` already does; no new write path,
and `guard.py` and `luadata.py` are not changed, so no `[TEST]` twin is
needed (ADR-0013). If a ticket finds it must change either file, it stops
and reports.

### 20.4 In `wowlab ui`

A **Crew** tab after "All characters" and "Character": the list with a search box, the
rating filter and the sort, drawn from `crew list --json` through
`/api/run`; a row opens what `crew show` prints. Forget, rate and note run
through the confirm flow (ADR-0029) like every other write in the UI. With
the feature off the tab shows the one sentence and the in-game command.
Names, guilds and notes are other people's text: they reach the page only
as text nodes and through the page's existing `visible()` escaping,
a `title` is set as a property, and no link or URL is ever built from
crew data (an armory link would send a name off the machine). Graded on
constructed hostile names, guilds and notes (markup, ESC and CSI
sequences, U+009B, U+202E).

*As built (2026-11-19, M19-06).* The tab is the third under Characters. Its
search, rating filter and order are `crew list`'s own `--search`, `--rated`
and `--sort`, so every change reads the list again and the page holds no
matching or sorting rule. Its sentences are the CLI's: `CrewReport` gains
`words` (the sentence the text output opens with: the book's state, or
that it was never turned on and how to turn it on in game) and `keeps`
(term 2's sentence, read from the CLI at run time), and `CrewShowReport`
gains `lines`, what the text output prints, which a row opens. Show,
rate, note and forget name the game account and flavor folder the list
read, and the player's stored key, which the server puts after `--`.
Confirm's note gives each pin's check (`ui._PIN_CHECKS`). The one `title`
the tab sets is a fixed sentence; no title, class or id is made from crew
data. No route was added: everything goes through `/api/run`.
A stored note holding a character the page shows as a code goes into the
note field as those codes, with one sentence beside it, before any edit:
it holds characters that cannot be typed, and saving it replaces them with
the codes shown (`crew note` refuses control characters, so the original
cannot be kept). The edit is not refused.

### 20.5 The terms of ADR-0036, each with its proof

| Term | In this wave | Proof |
|---|---|---|
| 1. Local only | Records live in `WowLab.lua`, in the game's own `WowLab.lua.bak` and, as copies, in the snapshot store. No network call is added anywhere | the existing no-network tests still pass; `crewbook` imports no network module |
| 2. Opt-in | `on` absent by default; the in-game notice and `wowlab crew --help` both carry the sentence below | static scan: every name call behind `on`; a help-text test |
| 3. Out of the repository | Tests use constructed records, labelled. `scripts/lab_capture.py` refuses, by content and whatever the file is called, any captured file whose bytes hold `WowLabCrewDB` (any casing), unless every occurrence is a top-level assignment whose whole table matches one strict empty shape (`schema`, `on`, `started`, `probe`, `skipped`, an empty `players`, an empty `current`, nothing else), matched as the client writes it: bracketed string keys in any order, and `{` and `}` on separate lines for an empty table. The refusal names the file and the reason, never a key. There is no emptying flag: the tool cannot empty a table safely without parsing | capture-tool tests on constructed files; a repository test over every tracked file, `.gz` and zip members included, that fails on `WowLabCrewDB` in any tracked file other than the addon and Lab sources, `docs/`, and a fixed list of labelled constructed test files, and on any key in those test files that is not from one fixed list of constructed names |
| 4. Shared output | `doctor --redact` never prints a crew record, from the live file or its `.bak`; it may say on or off and a count, never a key, and an unreadable `WowLab.lua` is reported without quoting the token that failed. `snap export` says, when any object in the archive holds a non-empty crew book (decided from content, not the file name), that it includes it. Profiles never carry `WowLab.lua` (`profile_presets.toml` excludes it), which a test pins. The `char advise --send` packet of ADR-0032, when built, never reads `WowLabCrewDB` | tests of each on constructed records |
| 5. Visible and deletable | `crew list`, `crew show`, `crew forget` (the live file and the game's backup), `snap rm` for the copies in snapshots (M19-09), and the sentence that says what a forget does not reach | §20.3's tests; M19-09's |

The sentence of term 2: "The crew book keeps, for each player in your party or raid and on either
team in a battleground or arena, what the game shows of them: name, realm,
guild, class, race, faction, spec, level, role, honor level and the game's
ID for the character, when you first and last grouped, how many times and
in which instance, how many matches with and against you and how they
ended, their scoreboard line from the latest match, the teams of each
match, and your own rating and note. It keeps them in WowLab.lua
(and probably the game's backup of it, WowLab.lua.bak) in this game
account's SavedVariables folder, in wowlab's snapshots of it, and in
wowlab's own crew database on this computer, which keeps them after the
game's list drops them. While the book is on, that database also keeps
what the Spy addon saved for your characters: each player Spy saw, when
and where, its kill-on-sight list, its counts and its list of fights.
With its chat switches on in game, each off until you turn it on (/wowlab crew whispers on, invites on, trade on), it also keeps the whispers you get and send, the group invites you get and the Trade-channel lines that link an item, each with the time, the other player's name and the game's ID for the character, and what was said. WowLab and wowlab send nothing; an app that backs up SavedVariables (the CurseForge app's addon sync, if it is on) copies this file with the rest. The book knows names, not people: a player who
renames or moves realm appears as a new entry, and someone else may later
take a name you rated."

(Changed 2026-11-19, owner decision: your own side in a battleground or
arena counts (from 2026-11-20 both teams do, below); and whether the game's backup holds the book
is **[verify]** (§20.6), hence "probably". The in-game notice and
`wowlab crew --help` carry this wording, M19-10.)

(Changed 2026-11-19, M20-01, by §21.4 term 2: the sentence names wowlab's
own crew database as a place records are kept. A test keeps the four
copies, `crew --help`, `Crew.lua`'s notice, this quote and the addon
README's, identical.)

(Changed 2026-11-20, M20-11, by the owner's decision of that date: the
sentence names both teams and what the game shows of each player.)

(Changed 2026-11-24, M22-02 fix round 1: the sentence names what the
crew database keeps of the Spy addon's saved data, which it takes only
while the book is on.)

(Changed 2026-11-30, M22-12 fix round 1: the sentence names the chat the
book keeps behind its three switches, each off until turned on.)

(Changed 2026-11-30, M22-12 fix round 2: "Nothing is sent anywhere" became
the chat notices' words, since the CurseForge app's addon sync, when on,
copies the file.)

`sv dump`, `snap diff`, the plans of `undo`, `snap restore` and `sv
merge`, `--json` output and `wowlab ui` showing these records locally is
storage and display under term 1. Term 3 covers crew records only: other
addons' SavedVariables, captured by default or with `--sv`, stay under
ADR-0019's amendment of 2026-10-17, and the sentence of term 2 promises
nothing about them. The bug-report template's warning names the crew
book.

*Amended 2026-11-23 (M21, owner decision; ADR-0036 note of that date):*
term 3 is lifted. A real crew or PvP book record may be captured into the
repository like any other SavedVariables file, the capture tool's crew
rule goes (M21-01), and a reader may be graded on a real capture again.
What this section says below about term 3 is history.

**L8 and the reader.** L8 and ADR-0026 grade the reader of the addon's
record on real captures; ADR-0036 term 3 forbids a real crew record in the
repository. So `crewbook` is graded on constructed files, labelled, plus
one `@live` test the owner runs on their own install: CI never runs it,
and it prints only counts and key shapes (the pattern of ADR-0033). A real
capture whose book is in the allowed empty shape may be committed, as a
real fixture for the empty-book case. AGENTS.md's L8 names this exception
from 2026-11-18.

**No real name through process.** No agent runs `crew list`, `crew show`,
`sv dump` of the account `WowLab.lua`, `snap diff` or an undo, restore or
merge plan against the owner's install; proofs and probes use a
constructed `--root`. The live L1 sweep is run by the owner; for the crew
commands, and for `sv dump` and `snap diff`, a failure prints the exit
code only, never the command's output (M19-02 makes that change). The owner's check
(M19-07) reports the shape of a key, never a key.

*As built (2026-11-19, M19-04).* The capture tool accepts the name once, at
column 0 and depth 0, as the empty shape (`probe` holding §13.1's `loads`,
a number, and `lost`, a boolean) or one `WowLabCrewDB = nil` line. It
refuses the name twice, in another casing, in a string or comment, or below
the top level; `CrewDB` elsewhere; UTF-16; `_G[`, `rawset`, `setglobal` in
code. The repository test unpacks every tracked file (gzip, zip, bzip2, xz,
at most 1000 members; zstd, 7z fail) and fails on the name in UTF-16 or a
compressed member. In plain text the addon's `WowLab/*.lua` and `*.toc`, the
Lab's `src/**/*.py`, `docs/`, the rest of `lab/addon/`, the tool and the
constructed tests may name it; an assignment there is the empty shape, the
nil line, or a table whose every key is a constructed name or a §20.1 field
(never in a `.toc`). Elsewhere only an indexed fixture the tool accepts may.
Not caught: `getfenv()[…]`, a bare Markdown table row, a `["Name"]` key with
a `realm` field, a file not naming the book, `WowLabCrewDB = f` then a table
on the next line, a table hand-written after an accepted empty book, a
comment or line break between the name and a field path, a field
assignment written behind `_G.` (found at the last security check of #624).

*Note (2026-11-20, M20-03).* At schema 2 (§21.2) the empty shape also takes
`matches` and `matched`, each empty, and `warned`, a number. A book whose
`matches` holds an entry is refused, and so is one whose `probe` holds the
scoreboard probe's `pvp` block: it is not part of the empty shape.

### 20.6 What is not known

Every **[verify]** in §20.1 is open until the owner's check (M19-07); the
ones that could change the record or the wording:

- whether unit names (or anything else read) are secret values in
  Forever's instances, and whether a secret value refuses use as a key;
- the realm a same-realm and a cross-realm member come back with;
- whether a roster update arrives before names are loaded, and whether
  `UNIT_NAME_UPDATE` follows;
- what roles come back on a client that may have no group finder;
- what `GetInstanceInfo` gives in the open world and in an instance;
- whether `WowLab.lua.bak` holds the records, and whether a printed line
  reaches `WoWChatLog.txt`;
- whether the account file's probe survives a logout (the §13.4 loader
  bug would wipe a book; a snapshot is the way back);
- the 5,000 drop order, which no in-game check can reach;
- whether one player gets two keys: a same-realm key takes its realm from
  `GetNormalizedRealmName()` (believed to have its spaces removed), a
  cross-realm key from `UnitName`'s realm (believed to keep them, "Argent
  Dawn"), and a realm with a space cannot be typed as one word after
  `/wowlab crew good` (2026-11-19, M19-10 domain review);
- whether `IsInGroup()` and `IsInRaid()` are true in a battleground and an
  arena, where the team counts as a group (owner decision, 2026-11-19).

The reader and the CLI take the key as an opaque string whatever the
answers are.

### 20.7 Tickets and order

| Ticket | What | Reviewers |
|---|---|---|
| M19-01 | The addon's static checks: the per-file relaxation for `Crew.lua` (tests only) | code, security |
| M19-10 | The addon: `Crew.lua`, the TOC, the slash commands, the warning | code, domain, security |
| M19-02 | `crewbook` and `crew list` / `crew show` | code, domain |
| M19-03 | `crew forget`, `crew rate`, `crew note` through `guard` | code, security |
| M19-04 | The capture-tool rule and the repository test (term 3) | code, security |
| M19-05 | `doctor --redact`, the profiles pin, the bug template (term 4) | code, security |
| M19-11 | "Brings back the crew book": `snap export`, `snap restore`, `undo`, `sv merge` | code, security |
| M19-06 | The Crew tab | code, security |
| M19-07 | Owner: the in-game check | owner |
| M19-09 | `wowlab snap rm`, command line only (owner, 2026-11-19) | code, security |
| M19-08 | Wave review | — |

M19-01, M19-02 and M19-04 start together: the reader is graded on
constructed files from this section's record shape and does not need the
addon. M19-10 follows M19-01. M19-03, M19-05 and M19-11 follow M19-02;
M19-05 and M19-02 both touch `doctor`, and M19-11 and M19-09 both touch
`cli/_cmd_snap.py`, so each pair runs one after the other. M19-06 follows
M19-03. M19-07 follows M19-10 and M19-02; a finding from it that changes
the record shape is fixed before M19-08. M19-10 and the parked
`m16/45-addon-schema5` branch both edit `Core.lua`'s slash handler, the
TOC, the README and `test_lab_addon.py`: whichever lands second rebases.

### 20.8 Decisions the conductor took, for the owner to overturn

Each is the smallest thing that does the job; say so and it changes.

1. The rating is `good` or `bad`, not stars.
2. "Near" means "in your group". No tooltip line, no nameplate check.
3. Notes can be written in game and at the desk (the second needs the game
   closed).
4. The book is per game account and flavor folder, not per character.
5. 5,000 players at most, rated and noted ones never dropped; at the cap
   new ratings are refused too.
6. Guild names are kept (ADR-0036 allows them); chat text is never read.
7. `crew forget` clears the game's `WowLab.lua.bak` too (the security
   review's advice: left alone it keeps the record for as long as the
   addon is off).
8. A note over 2,000 bytes is refused, not cut (200 before the 2026-11-20 amendment above).
9. **The owner said yes on 2026-11-19: build it, on the command line only
   (`wowlab ui` does not offer it).** As it was put to the owner: `wowlab snap rm`
   (M19-09). ADR-0036's term 5 speaks of the player removing snapshots and
   wowlab has no command for it. Removing a snapshot a change needs ends
   `undo` for that change and every earlier one (undo always acts on the
   newest record), and a forget's own snapshot is always the newest. On
   `main`, `undo` then refuses with its message for an unreadable
   snapshot; any kinder wording would need an amendment to ADR-0037,
   which lists a missing manifest among the frozen cases. Whether
   `wowlab ui` offers the command is the owner's ruling too. Without
   M19-09 the forget sentence keeps saying wowlab cannot remove a
   snapshot yet. *Corrected 2026-11-19 (M19-09's code review):* "and
   every earlier one" was wrong, and it was said to the owner that way.
   `undo` only ever reverses the most recent change, so removing an older
   change's snapshot does not touch `undo`; it ends `snap restore` from
   that snapshot. The command says which of the two applies (§6.9).
10. The addon uses the clock (`time`, `date`) in `Crew.lua`, which §13.1
    rules out for the per-character record.
11. The instance is kept by name, as the client gives it, so no game
    table is added to anyone's download.

*Overturned by the owner on 2026-11-20 ("Yes, all of them"; M20-14):
decisions 2 and 8.* The tooltip line is built: out of combat, while the
book is on, the game's tooltip for a player the book holds gains one line
with the rating, the matches with and against you ("Battlegrounds: 3 with
you, 1 against.", the owner's wording of 2026-11-21), and the first 60
characters of the note (cut before a character, never inside one); nothing
when the name or realm is a secret value, nothing in combat, and no line
when the book holds none of the three. The hook is
`TooltipDataProcessor.AddTooltipPostCall` for unit tooltips, tested for and
installed through `pcall` once per session while the book is on; the unit
is `mouseover`; the key is built as the roster pass builds it, and found by
one lookup. A note may be 2,000 bytes. All of it is **[verify]** in game:
the hook, the unit, that adding a line taints nothing, and secret names in
instances. No nameplate check is built.

## 21. M20: the PvP book

*Picked by the owner on 2026-11-19, after `docs/handoffs/pvp-book-proposal.md`
and its six answers (recorded there): two stores, a generous in-game list
with a warning, 20,000 players in game, opponents from the scoreboard,
world PvP left out, and M19 finishes first. The owner accepted ADR-0036's
amendment of 2026-11-19 and ADR-0039 in session on 2026-11-19, and ruled
the same day that M20-01, which needs nothing from the game, may start as
soon as M19-10 and M19-06 have merged. On 2026-11-20 the owner let the
other desk tickets (M20-02, M20-03, M20-09) and the addon's schema 2 work
(M20-04, M20-05) start before M19-08 as well, knowing that the in-game
check of M19-07 may send some of the addon work back. M20-06 onward still
waits for the owner.*

**Aim.** The crew book (§20) remembers the players you group with, up to
5,000. This wave removes the limit at the desk, and adds the players you
fight against in battlegrounds and arenas. It rests on two decisions the
owner accepted on 2026-11-19: an amendment to ADR-0036 (opponents may be
recorded) and ADR-0039 (the database).

Every statement here about the Forever client's PvP calls is from memory
of other versions of the game and is **[verify]** until M20-06. What is
known points to the modern client, not the old one: `docs/DATA_SOURCES.md`
records Forever's API as the current mainline surface, and the capture of
2026-10-16 found a global `issecretvalue`. So the newer calls are the
better guess and the older ones are kept as candidates.

### 21.1 Two stores

| | In the game | At the desk |
|---|---|---|
| Where | the account's `WowLab.lua` (§20.1) | a SQLite file under the user data directory (§21.3) |
| Holds | every rated or noted player, the most recent others, and the matches not yet copied | everything, for good |
| Size | at most 20,000 players and 500 matches | unbounded |
| Written by | the addon, at logout | `wowlab`, on a sync |

A **sync** reads the saved file and copies what is new into the database.
It runs at the start of every `crew` command and when the Crew tab opens,
and as `wowlab crew sync`. It reads the install (L1) and writes only
wowlab's own data, so it asks nothing and works while the game runs. It
sees the game's last save, like every read (GLOSSARY, SavedVariables).

**What can be lost (the owner chose option A).** The addon cannot see the
database. When its list is full it drops the unrated, un-noted player with
the oldest `last`, as §20.1 says, and the oldest match. A record dropped
before any sync saw it is gone. Rated and noted players are never dropped.

**The near-full line.** The owner's option A warns "when it is nearly full
and you have not synced". The addon cannot know about a sync, so it says
"open wowlab so nothing is lost" when either list holds 90% of its limit
(every player counts toward the 20,000, rated or not), and not more than
once in seven days, by a time kept in the book as `warned` (`time()` of
the last such line; left out until the first). A list that has reached
its limit stays there, so without the seven days the line would print at
every login for good (§21.7, decision 8).

### 21.2 The saved file, schema 2

*Owner decision, 2026-11-20 (ADR-0036's second note of that date): the
limits on what the book records are lifted. Read this section with that
in mind: wherever it says a value is never read or never stored (a GUID,
race, faction, spec, rating, honor, the scoreboard's totals, `UnitGUID`),
that rule is gone, and so is the probe's "type names only". What the
addon records from here on is M20-11's to fix and to write down below,
as built; M20-07 and M20-08 are dropped for it, and M20-06, the owner's
match, comes after it. The rules that stay are about the client and the
machine, not about privacy: the secret-value test, the combat block, the
gate (off means off), no send of any kind, the limits of 20,000 and 500,
and L4 at the desk. §21.4's terms 1, 3, 4 and 5 stand.*

The book's `schema` becomes 2. What changes from §20.1:

- **The limit** is 20,000 players (a named constant). The drop order and
  the refusal when every player is rated or noted are unchanged.
- **Per player**, four counters and three fields, all left out until the
  first match: `allied` and `faced` (matches on your side, and against),
  `allied_won` and `faced_won` (of those, the ones your side won),
  `pvp_last` (`time()` of the latest match), `pvp_map` (the map's name, as
  the client gives it) and `pvp_side` (`"with"` or `"against"`).
- **`matches`**, a list of at most 500, oldest dropped first. One entry per
  finished match: `at` (`time()`), `map` and `map_id`, `kind` (`"bg"` or
  `"arena"`), `won` (true, false, or left out when the client gives no
  winner), and two lists of keys, `team` and `foes`. A sync copies each
  entry into the database once, told apart by `at` and `map_id`. A match
  the player leaves before its end has no scoreboard read and no entry;
  its teammates were counted by the roster pass as any group's are.
- **`probe.pvp`**, what M20-05's probe found. It runs only while the book
  is on and out of combat, in an instance of type `pvp` or `arena`, twice
  per match: once after entry, and once after a winner is reported. Each
  time it stores, and nothing else:
  - for each candidate call, whether it exists;
  - for a call that returns several values, the Lua type name at each
    position; for one that returns a table (as the newer score call is
    believed to), the table's field names and each field's type name.
    Field names are the game's own vocabulary, not anyone's data;
  - the number of scoreboard rows, and whether a request for the data was
    made first;
  - how many of the candidate events arrived since entry;
  - as plain whole numbers, the side value of the first row, the player's
    own side value, and the winner value;
  - for the first row, three yes-or-no answers: the name is a string, the
    name holds a `-`, the name is a secret value. The answers taken after
    the winner is reported decide M20-08, because that is when the addon
    reads.
  No name, no GUID, no other value and no error text is stored; a row
  table holds a GUID field and the probe never indexes it. `doctor`
  prints the block (M20-03), which is how the owner reads it at M20-06.
  The block is file content like any other, so `doctor` prints only whole
  numbers, true or false, the game's field names checked against a fixed
  list, and type names from Lua's fixed set; anything else is shown as
  `?`.
- **Migration.** The addon of this wave turns a schema 1 book into schema 2
  in one pinned function that adds nothing but the new number and an empty
  `matches`. It runs only for a book that is on: at load when `on` is
  true, and inside `/wowlab crew on` before the book is turned on. A book
  that is off is not touched and stays at schema 1 (off means off, §20.1).
  A book of any other schema is left alone, as now (#631). This amends
  #631's pins, which M20-04 states: `crewLoaded` may call the migration;
  the head of `ns.CrewCommand` lets the word `on` through for a schema 1
  book, which is migrated before the schema refusal is tested, and still
  refuses every other word and every other schema; and the migration is
  one more function allowed to store. The
  desk reads schema 1 and 2 and writes back the schema it read. An addon
  older than this wave that meets a schema 2 book leaves it alone, prints
  its one fixed line and records nothing; the README says so.

The key, the secret-value rule, the combat block, the gate, the note
rules, the warning's flattening and "the book knows names, not people" are
§20.1's, unchanged. The combat log stays unread.

**Opponents, as built (2026-11-20, M20-11; fix round 1).** `recordMatch`,
run by the probe's pass once `GetBattlefieldWinner` gives a value, out of
combat and book on, reads everything first, then writes, with no client
call between, for the desk (M20-12) to read:

- `matched = { map_id, at }`: `map_id` is `GetInstanceInfo`'s eighth
  return, the map's id (the same for every match on that map), `at` the
  `time()`. Read first: the same `map_id` returns at once. Written before
  any counter; emptied by a pass outside a `pvp` or `arena` instance.
  Nothing is written while the scoreboard has no rows (the data is asked
  for once more, `RequestBattlefieldScoreData`, and read at the next score
  event) or while the own side is unknown: the own row's `faction`, the
  own row found by `UnitGUID("player")` or by the own key
  (`UnitName("player")`-home realm); without it, `GetBattlefieldArenaFaction`.
- one `matches` entry `{ at, map, map_id, kind, won, team, foes }`: `kind`
  `"bg"`, `"arena"` or `"shuffle"` (when `C_PvP.IsSoloShuffle()` is true:
  everyone in `team`, `foes` empty, no `won`, no counter raised); `won`
  only when the winner is 0 or 1, true when it is the own side; `team` and
  `foes` lists of keys, the own row left out, and a row with no `faction`
  too except in a shuffle. A key may have no player entry (the book full
  of rated and noted players refused it). Oldest dropped at 500.
- per row player, keyed `name` when it holds a `-`, else
  `name-<GetNormalizedRealmName()>`; *2026-11-30 (M24-01):* when that gives
  no realm (Forever: an empty string in game that day, so every row but the
  own was counted in `rows_unkeyed` and `team` and `foes` stayed empty), by
  the row's `guid`, out of combat: first `GetPlayerInfoByGUID(guid)`'s sixth
  value `"<First> <Second>"` turned into `<First>-<Second>` at its one space
  when its seventh value (the realm) is nil or empty (no space, two spaces,
  another blank, a `-` or a realm: no key; a renamed player gets the name
  they have now); else the key of the book's player with that `guid` (none
  when two hold it), only when its second part is known not to be the
  owner's own (read from `GetPlayerInfoByGUID` for `UnitGUID("player")`;
  unknown: the book is not used), since from M20-17 to M21-11 the addon
  keyed realm-less players `<name>-<the owner's second name>`; either key kept only when the
  row's `name` is `<First>` or `<First> <Second>`; else no key and counted
  in `rows_unkeyed`, as before. Taken only when `UnitGUID("player")` gave
  the own GUID, so the own row never reaches it and no row is keyed with
  the owner's own second name (M21-11). The GUID path is **[verify]** until
  M24-O1, with that the seventh value is empty for scoreboard players and
  which of the two shapes a row's `name` has. Added as §20.1 adds (`{ met = 0 }`;
  the drop order uses `pvp_last` when `last` is unset and never drops a
  player of the match being written; the book is counted once per match):
  `allied` or `faced` +1; `allied_won` or `faced_won` +1 when your side
  won; `pvp_side`, `pvp_last` (= `at`), `pvp_map`; `first` if unset; from
  the row `guid`, `race` (`raceName`), `class` (`classToken`), `spec`
  (`talentSpec`) and `honor_level` (`honorLevel`), each kept as it was when
  the row lacks it, and so as of the latest match.
- `score` on that player's entry: the latest match's row, every field
  whose key is text and value a number, text or boolean, not secret, but
  `name` and `guid` (on the entry already); tables, such as the
  battleground's own columns in `stats`, are not kept; plus `at`. It sits
  in the player's entry so `crew forget` on main removes it; a name in
  `matches` outside `team`/`foes`, or in `probe.pvp`, would make forget
  refuse, so the probe keeps no name.

Group members also get `guid`, `race` (`UnitRace`, first return),
`faction` (`UnitFactionGroup`) and `honor_level`. Not kept: a member's
spec (it needs an inspect). The desk reads a `"shuffle"` match from M20-12
on (§21.3, its note); in a shuffle `pvp_side` is not written. Every row field, `faction`, the winner and
`IsSoloShuffle` are **[verify]** until M20-06.

What is believed, each **[verify]**:

- *The calls.* Newer clients: `C_PvP.GetScoreInfo(i)`, returning one table
  per row. Older ones: `GetNumBattlefieldScores` and `GetBattlefieldScore`.
  Also `RequestBattlefieldScoreData`, `GetBattlefieldWinner`,
  `GetBattlefieldArenaFaction`, `IsActiveBattlefieldArena`, and the events
  `UPDATE_BATTLEFIELD_SCORE` and `PVP_MATCH_COMPLETE`.
- *The data is asked for and arrives later.* A request is answered by an
  event, and until then there may be no rows.
- *Both teams are listed during the match*, not only after it. Reading
  then would usually be in combat, so the addon still reads after the end.
- *A side is a team number, not a faction.* A row carries 0 or 1, the
  player's own number comes from its own call or its own row, and
  `GetBattlefieldWinner` gives nothing while the match runs. The addon
  never infers a side from the player's faction, since a client may let a
  player fight for the other one. What a draw gives is not known.
- *The scoreboard does not last.* The player is moved out about two
  minutes after the end, can leave at once, and leaving empties it.

**Once per match.** The score event fires many times and a `/reload`
after the end would read again, so one marker per match is saved with the
book as `matched` (the `map_id` and the `time()` the match was first seen
ended; emptied when a pass finds the player outside that instance), as
`current` is for a group, and a match is counted once. `at` is
the time of the read. A match the player leaves before the end, or before
being out of combat after it, has no entry.

**`met` and `allied` are different counts.** In a battleground the roster
pass counts teammates in `met`, as in any group; `allied` counts matches.
The warning's "with you N times" is `allied`. Whether queueing as a
premade group empties `current` when the battleground's raid replaces the
party, and so counts a friend's `met` again, is **[verify]**.

**The warning.** As §20.1: one line when a rated player joins your team,
now with "with you N times, against you M". Whether the client lists the
other team before the match ends is **[verify]**; if it does not, there is
no warning about an opponent at the start, and the README says so.

*Seen 2026-11-30 (M20-06, the owner's Arathi Basin played to its end;
written into the code by M24-02; read from the `probe.pvp` block of the
owner's `WowLab.lua`).* The first row read after the winner
held the 21 fields listed in the code (`crewbook.PROBE_SCORE_FIELDS`) and
one more, `gender`, a number, so the list is now 22: `name`, `guid`,
`raceName`, `className`, `classToken` and `talentSpec` are strings, `stats`
is a table and every other field is a number. One row of one match, listed
by `pairs()`, so the list is a lower bound. The scoreboard had 0 rows at
entry, before `RequestBattlefieldScoreData`; 30 after the winner, after the
request and 7 `UPDATE_BATTLEFIELD_SCORE` events. Whether the rows need the
request is **[verify]**. The side values agreed in one match: the player's
row, `GetBattlefieldArenaFaction` and `GetBattlefieldWinner` were all 0
(the owner's Horde side, recorded as a win); what 1 stands for is
**[verify]**. Still **[verify]** too: whether `PVP_MATCH_COMPLETE` fires on
this client (the probe counted 0), the exact form of a row's `name` (on
Forever it has no `-` and `GetNormalizedRealmName()` gives an empty
string, so every row but the player's own was counted in `rows_unkeyed`;
M24-01 is to key such a row by its GUID), and whether the other team is
listed during the match.

*Owner decision, 2026-11-21 (in session, to "what should the next piece of new work be": "World PvP from the combat log"): world PvP is in, read at the desk from the client's own combat-log file, with no addon change. M20-18 builds it; what it builds is written below that ticket's as-built note. The paragraph that follows is history.*

**World PvP is out** (owner, 2026-11-19): no target reading beyond §20.1's
rating of your own target, no nameplates, no combat log.

*Note (2026-11-20, M20-04, the checks M20-05 inherits).* `tests/addon/test_lab_addon.py`
grades a file declaring `local CREW_SCHEMA = 2` with `CREW_PINS_2`; one declaring `= 1`
keeps M19's pins unchanged, and a strict xfail in `TestM2005Activation`, which M20-05
deletes, holds the real file to schema 2. #631's pins changed: `crewLoaded` calls the pinned
`crewMigrate` for a book that is on and raises `probe.loads` in place, so `probe.pvp`
survives a load; the head of `ns.CrewCommand` migrates for the word `on` alone, before
the unchanged schema refusal; `crewMigrate` may store. Also pinned: `MAX_PLAYERS = 20000`,
`MAX_MATCHES = 500`, `NEAR_FULL_PERCENT = 90`, `NEAR_FULL_SECONDS = 604800`; `warned`
stored once, right before the line, under a seven-day and 90% test; `pvpInstance`,
`pvpWon`, `pvpSnapshot` whole; `probe.pvp` written only as `{ pvpSnapshot() }` after
`pvpInstance()` and `[2] = pvpSnapshot()` under `pvpWon()`; `"arena"` only as a comparand;
the two scoreboard events beside the roster's. Refused until M20-07 and M20-08: writing
the per-player counters, `matched`, or a `matches` entry.

*Note (2026-11-20, M20-05, what is confirmed).* `Crew.lua` is at schema 2 and passes the
checks above with no relaxation added. Confirmed from the repository only, by those static
checks and by reading the code: the migration and its two callers, the four limit constants,
the near-full test and `warned`, the probe's two stores and that it keeps nothing but what
this section lists. Still **[verify]** until M20-06, nothing having run in game: every call
and event in "What is believed"; that `GetInstanceInfo`'s second return is `pvp` in a
battleground and `arena` in an arena; that a winner is reported while the player is still
on the scoreboard and out of combat; whether any scoreboard value is a secret value; that
`C_PvP.GetScoreInfo`'s row field `faction` and `GetBattlefieldScore`'s sixth value hold the
side as 0 or 1; and the 20,000 limit at full size (§21.7, decision 18). The probe also runs
at a loading screen and at the end of combat, so a winner reported while the player was in
combat is still read once combat ends. The first snapshot (`probe.pvp[1]`) is taken on entry,
before the data is requested (the request follows its reads), so 0 rows and no fields there
mean the data had not arrived yet, not that a call is missing.

*Note (2026-11-24, M21-12, schema 3, as built).* The book's `schema` becomes 3. At the end
of each roster pass (so only while the book is on and out of combat) the addon records the
game's region once per book (`region`, the text of `GetCurrentRegionName()`, `"US"` on the
owner's launch client), and asks `GetPlayerInfoByGUID` for each kept player with a `guid` and
no `resolved_name`: the sixth value is `resolved_name` (`"<First> <Second>"` on Forever), the
seventh `resolved_realm` (empty for the player checked on 2026-11-23; retail leaves it empty for
your own realm, **[verify]**), the eighth `resolved_eighth` (probably the level, **[verify]**),
with `resolved_at`; the region is kept with `region_at`. *Fix round 1 (2026-11-24, code and
domain review):* the client is believed to name only a player it has met lately, and the 71037
event list has no event for a late answer, so the order is: players met this session (a group
member, a scoreboard row; the scoreboard pass asks too), with no limit; players never asked;
one more ask, at a pass at least `RETRY_SECONDS` (5) later, of a GUID that gave nothing this
session; then earlier sessions' misses, the oldest first. All but the first kind share
`MAX_RESOLVES` (100) asks per pass, and the last kind also 100 per login or `/reload`. A miss
keeps `resolve_tried_at`, the time of the ask, so it goes to the back of the queue; a name
clears it. The pinned migration takes a schema 1 or 2 book that is on to 3
(a schema 1 book also gains its empty `matches`); nothing else is stored. The desk reads
schema 1 to 3. The database (§21.3) keeps the four values per player (its schema 7, after M22-22's 6) and the
book's region as the `meta` row `book_region` (with `book_region_at`, the book's `region_at`
or the first sync that saw it), and fills each row's first and second name and
region with their source: `names_from` (`game`, `log`, `borrowed` or `key`) and `region_from`
(`log`, `book`, `borrowed` or `settings`). A player only a combat log named borrows both from
the row the game's list gave with the same GUID (`borrowed_from`, through the aliases of
§21.3). When the book's region and the `portal` setting name different regions, a row whose
region would come from either has none and says both (`region_conflict`). Whether the client
answers for a GUID it met in an earlier session is **[verify]** (M21-O2).

### 21.3 The database (ADR-0039)

One file per book: `<user data>/wowlab/crew/<flavor folder>/<account
folder>.sqlite`, made on the first sync, never inside an install (L1) and
never in the repository. The standard library's `sqlite3`, `STRICT`
tables, as `db2lake` (ADR-0028); no new dependency. Its `application_id`
is one fixed number, so a test can tell such a file from any other. L5's
"never overwritten" is about game data and does not apply to it. The
database, its daily copies and the copy kept before a schema change are
made readable and writable by the owner only (0600, in a 0700 folder,
whatever the umask, as the snapshot archive is, M16-67). The path is built
only from discovered folder names and is checked to resolve under
`<user data>/wowlab/crew/`; on Windows that is the local, not the roaming,
application data folder.

**SQL.** Every statement is a constant string with bound parameters; no
value from a book, and nothing the player types, is ever made part of a
statement. `--map` is a `LIKE` with `%` and `_` escaped. A static test
fails on any statement built with an f-string, `%` or `+`.

The folder names come from discovery (L6) and are only a label. `meta`
keeps the install root the database was first filled from. A sync from
another root, or a flavor folder that has been renamed (GLOSSARY, flavor
folder), does not write into or quietly start beside an existing
database: it says which database exists and for where, and
`wowlab crew sync --adopt` moves it to the new place. Until then nothing
is synced. `--adopt` takes no path, accepts only a file from wowlab's own
`crew/` folder that carries the `application_id`, moves it (no copy is
left behind), and never merges two databases.

The file is opened with `secure_delete` on and without a write-ahead log,
so a deleted row's bytes do not stay in free pages or a side file. A
database written by a newer wowlab than the one reading it is refused,
nothing is written, and the sentence says to update wowlab. Two syncs at
once (the CLI and the Crew tab) are settled by SQLite's own lock: the
second waits a short, stated time and then answers from the database as
it is, saying the sync was skipped.

| Table | One row per | Indexed by |
|---|---|---|
| `players` | player: the key, name, realm, class, level, role, guild, `met`, first, last, where, rating, note, and the four counters | key; `last`; rating; `faced`; `allied` |
| `matches` | match: `at`, map, `map_id`, kind, won | (`at`, `map_id`), unique |
| `match_players` | player in a match: the match, the key, the side | match; key |
| `meta` | fact: the schema of the database, the last sync, the saved file's hash at that sync, the book's identity, the install root, the journal's newest record at that sync | name |

**Sync rules.** (1) A player in the saved file is added or updated; a
player only in the database stays. (2) Rating and note come from the saved
file whenever the player is in it, since the player may have changed them
in game, except a field the database holds as its own (§21.7, decision 20).
`first` takes the earlier date and `last` the later. Each counter
(`met` and the four of §21.2) is added to, not replaced: the database
keeps, beside its own total, the value the saved file showed at the last
sync, and adds the difference; when the saved file's value is lower than
that, the game dropped the player and started again, and the whole new
value is added. (3) A match is added once. (4) A sync is one
transaction: all or nothing. (5) An unreadable book, or one of an unknown
schema, syncs nothing and says so, as `crew list` does now. (6) Before the
database's own schema is changed by a newer wowlab, a copy is kept beside
it.

**What a sync will not take.** Snapshots do not cover the database, so
what a sync takes in stays. Two guards, both before the transaction:

- *The book is checked whole.* Every key has the shape of §20.2, every
  string is within §20.1's lengths, every counter is a non-negative whole
  number within a stated bound, every time is within a plausible range,
  `kind` is `bg` or `arena`, and there are at most 20,000 players and 500
  matches. One violation and nothing is synced; the sentence says which
  kind of field, never its content.
- *The book is the one the database knows, and was not put back by
  wowlab.* `meta` keeps the book's identity (its `started` and the
  account folder) and the journal record that was newest at the last
  sync. A sync is held, not run, when the identity differs (a book
  imported from someone else, §20.3 "Other routes"; or the player's own
  new book after the old one was lost, §13.4), or when `guard`'s journal
  shows a `snap restore`, `undo`, `sv merge` or import that wrote the
  account's `WowLab.lua` since the last sync. A `crew` write does not
  count; an `undo` counts whatever it undoes, a `crew` write included,
  since undoing a forget brings a player back. A journal wowlab cannot
  read, or that no longer holds `meta`'s record, holds the sync too: no
  record found is not proof that nothing was put back. The `crew` command still answers, from the database as
  it is, and says why the sync was held. `wowlab crew sync` run by hand
  then shows a plan (how many players and matches it would add, how many
  ratings and notes it would change) and asks. From a held book it never
  lowers a counter, and it replaces a rating or note only where the
  database's own row has not changed since it last agreed with the saved
  file (each row keeps when its rating and note last changed). A sync
  confirmed by hand records the book's identity and the journal's newest
  record, so the next sync runs by itself.

  *Ruled 2026-11-19 (M20-01, conductor; §20.2's fourth outcome stands):*
  a violation inside one player's entry (a key of the wrong shape or over
  its bound, a field of the wrong type or out of range) makes that entry
  unread, as the reader lists it: it is not synced, it is counted and said,
  and every other entry syncs. A violation of the book itself (unknown
  schema, unreadable, more than 20,000 players, a top-level field of the
  wrong type or out of range) syncs nothing. Either way no invalid value
  enters the database.

  Not caught: a saved file replaced by hand, outside wowlab, and a
  restore made through a snapshot store kept somewhere other than the
  user data directory, whose journal the sync does not read. Such a book
  syncs like any other.

*As built (2026-11-19, M20-01).* Bounds: a key holds a `-`, not last, in
256 bytes; class, role, guild, instance 256 bytes and a note 200, valid
UTF-8; `met`, `skipped`, loads 0 to 10,000,000; level 1 to 1,000; times
from 2004 to 30 days past this computer's clock (one day would leave out
today's constructed test books, dated up to six days ahead; fix round 1).
Lock wait 5 s. A player not in the
saved file keeps 0 as the value it last showed, so a return adds the whole
new count. Confirmed by hand, another book adds by rule 2; a put-back one
takes the larger of each count, never counting twice. Class, level, role,
guild and instance come from the saved file only when its `last` is not
older. A journal record that changed the account's `WowLab.lua`, not
rolled back, holds, unless labelled `crew forget`, `rate` or `note` and
undoing nothing. Another flavor folder's database is offered to `--adopt`
only when the install folder it was filled from is gone. Copies:
`<account>.sqlite.daily-<date>`, `.before-schema-<n>`. Brought forward
from M20-02 (conductor, 2026-11-19): `crew forget` removes the player from
the database and every copy (a copy it cannot open is deleted), `--all`
deletes them, and a player only in the database is forgotten from it alone,
after a plan and a yes; the plan and result carry the sentences of
"Writing". `crew rate` and `crew note` reach the database at the next sync.
Fix round 1: a forget takes the database's write lock before it writes the
saved file and holds it through the database step; a sync re-reads the
saved file under its lock and is skipped when it changed since it was read;
temporary copies a killed run leaves are deleted when the database is next
opened and by every forget; any held book keeps a rating or note the
database changed.

*As built (2026-11-20, M20-09).* The four counters are bounded as `met` (0
to 10,000,000), `pvp_last` as the other times and `pvp_map` as the other
names (256 bytes); one out of bounds leaves that player's entry unread.
More than 500 matches syncs nothing; a match is left out, counted and
said, when its time is out of range, it has no `map_id`, its map is over
256 bytes, a side lists more than 100 keys (the largest battleground side
is 40), or a key in it is not Name-Realm or is listed twice (or on both
sides). Matches are copied under the sync's write lock, once each by (`at`,
`map_id`); a match the database already keeps takes no player from a later
book. A match it has not yet kept can bring a forgotten player back: a
forget, then a restore of a file holding a match saved before the last sync
saw it, then `crew sync` confirmed by hand adds the player through that
match, as forget's own sentence on a sync by hand warns. A player not in
the saved file keeps 0 as each counter's last shown value; an entry the
saved file holds but a sync does not take (unread, or out of bounds) leaves
its row as it was, still in the game's list (fix round 1). `crew forget`
also reaches a key only a match holds. `crew list --since DATE` takes the
later of the latest group and the latest match, in this computer's time
zone; `--map` matches a kept match's map name. `crew matches` prints each
match with both teams by stored key, the same lines its `--json` carries.
The Crew tab reads the history only when asked (a button), so opening the
tab still runs `crew list` alone.

*As built (2026-11-20, M20-12).* The reader takes what M20-11 records (§21.2,
"Opponents, as built", read against `Crew.lua`): at schema 2 each player's
`guid`, `race`, `faction`, `spec`, `honor_level` and `score` (kept as its
time and its plain fields; the row's `name` and `guid`, should a line hold
them, are left out of it), `kind = "shuffle"`, and a match key with no
player entry; none of these is unread any more. A field of the wrong type
leaves that player's entry unread, as before. Database schema 3, after the
`.before-schema-2` copy: seven player columns (`guid`, `race`, `faction`,
`spec`, `honor_level`, `score` as JSON text, `score_at`), an index on
`guid`, and `matches.shuffle` (0 or 1; a shuffle is kept as an arena with
the mark, since a CHECK cannot be widened in place and rebuilding `matches`
would cascade into `match_players`). Bounds, each leaving that player's
entry unread: race, faction and spec 256, honor level 0
to 100,000; the scoreboard line at most 64 fields, each name 64 bytes, text
256 bytes, a number within 10^15 either way, its time as the other times. A
shuffle with a `foes` list or a `won` is left out. **Sync rule for these
fields: the latest value wins.** The GUID, race, faction, spec and honor
level come from the saved file where it holds them and its entry is not
older than the row (by the later of `last` and `pvp_last`); the scoreboard
line where its time is not older than the row's; a field the saved file
leaves out keeps the row's value.

**One player, two names (M20-12, conductor's preference).** Two stored keys
with the same GUID are one character (a rename or a realm move gives a new
key, not a new id). Rows are not merged: `crew list` adds "also seen as
NAME-REALM" to each, `crew show` an "Also seen as" line, `--json` carries
`also_known_as`, and the Crew tab puts the other names beside the stored
key. A GUID is never the only link shown: the names are. Only a GUID in
the client's shape (`Player-<digits>-<8 hex digits>`, at most 128 bytes) is
stored or used to link. *Ruled 2026-11-20 (fix round 2, conductor):* any
other value is dropped, the rest of the player synced, and the sync says
how many in words that quote nothing ("The game's ids of N players were not
in the game's shape and were not kept"), so a GUID the client writes in an
unexpected shape never stops the book from syncing. The other names a
forget's plan and result name come from the saved file's and the backup's
entries as they are (unread ones included) and from the database; the
forget's `--json` carries them as `also_known_as`.

*Ruled 2026-11-20 (M20-12 fix round 1, conductor):* the link by GUID is for
showing only. `crew forget KEY` forgets the name it was given and nothing
else: no key is added because of a shared GUID, and no row is deleted by
GUID, in the saved file, the backup, the database or any copy. When the
same character is also kept under other names, the plan and the result say
so in one sentence naming them ("wowlab also keeps the same character, by
the game's id, as …; forgetting those names too removes the character").
**What a forget makes complete:** the forgotten key's entry, with its GUID
and every other field on it, is gone from the saved file, the backup, the
database and every copy; and a scoreboard line another player keeps in the
database or a copy whose text holds the forgotten name is removed (the line,
not the row), as the saved file's own refusal covers a name left in it.
Another name of the same character is a separate entry and keeps its own
fields, GUID included, until it is forgotten too. `doctor` and
`doctor --redact` still print counts only.

**It is the only copy** of whatever the game's list has dropped, so it is
not a cache and deleting it loses history. wowlab keeps the three newest
daily copies beside it and `doctor` says where it is and how large.

**Reading.** `crew list` and `crew show` answer from the database after
the sync, so a player the game has dropped is still listed, marked "not
in the game's list". New: `crew list --faced`, `--allied`, `--map TEXT`,
`--since DATE`, `--sort faced|allied`; `crew matches [NAME-REALM]`; and in
`crew show`, the record with and against. `--json` gains fields and
renames none. The Crew tab reads the same reports.

**Writing.** `crew rate` and `crew note` still change the saved file
through `guard` (§20.3), and then the database in the same command. For a
player only in the database they change the database alone, with no
install write, and say that the game will not warn about a player it no
longer lists. `crew forget` removes the player from the saved file, the
game's backup of it and the database, and from every match's `team` and
`foes` in all three (M19-03's forget refuses while the key remains in any
loaded string, so the lists must be cleared with the entry);
`crew forget --all` empties `matches` in the saved file and deletes the
database and its copies. "Copies" means every file wowlab keeps: the
daily copies and the copy kept before a schema change. Forget rewrites
each one, deletes any it cannot open, and leaves no rollback journal
behind. The promise is about files wowlab keeps: its sentence adds
"Backups your system made of this folder (Time Machine, File History, a
cloud-synced folder) keep theirs", beside §20.3's sentence on
snapshots.

What `undo` can and cannot do changes, and the plans say so. Snapshots
cover the saved file, not the database. Undoing a forget brings the
player's saved-file record back and the next sync adds it again, but the
history the database held (matches, totals from before the game's list
dropped them) is gone for good. A rating or note on a player who is only
in the database is not journaled by `guard` and cannot be undone; the
command shows the old and new value and asks first, and its `--expect`
pin is the row's rating and note as read, which the Crew tab checks
before it writes. The sentence on older snapshots is unchanged.

*Ruled 2026-11-20 (M20-02, conductor, for the owner to overturn; §21.7,
decision 20):* the database holds the rating, and separately the note, as
its own or not. A field given at the desk to a player only the database
keeps is its own; a field written through the saved file (`crew rate` and
`crew note` on a player in it, which write the file and the row together)
never is, so an `undo` of such a write, synced by hand, takes the file's
value again. An own field survives the player's return to the game's list:
in a normal sync it is kept where the saved file's entry has none, and the
saved file's wins where it has one (rated or noted again in game), and the
field is then no longer the database's own; so is a field the file gives
the same value. The sync says how many it kept, never whom. Clearing a kept
rating or note in game cannot win: the game never held it, and an empty
field in the saved file reads as nothing new. The way to clear or change
one is at the desk (`crew rate NAME none`, `crew note NAME ""`: the
database alone, asked first, not undoable). Database schema 2 adds the two
flags; a schema 1 database is copied and migrated on its first open, a row
that was its own row-wide starting with both fields its own, each given up
at the next sync where it equals the saved file's value.

A forgotten player can come back: `snap restore`, `undo`, `sv merge` or
an import can put an older book in place. M19-11's sentence in those
plans ("This brings back the crew book") gains "and a sync by hand would
add them to wowlab's database". Because such a book is older than the
database, it is never synced without that step (above).

*As built (2026-11-21, M20-18): world PvP from the combat log.* `worldpvp`
reads a log read-only (`combatlog.read_log`, which gains `start=` and
`skip=`; `combatlog.head`), pure, no database. **You** are the GUIDs the
lab-addon stored (schema 5) for every character of the account; with none,
`crew scan-log` refuses and says to log in once with the addon. **A fight**
is a `SWING_DAMAGE`, `RANGE_DAMAGE`, `SPELL_DAMAGE` or
`SPELL_PERIODIC_DAMAGE` line between you (or your pet or guardian: flags
"mine" and pet or guardian while one of your characters logs, or the
advanced block's owner field naming your GUID) and a `Player-` GUID whose
flags say hostile (`& 0xF0` = `0x40`) and player (`& 0xFC00` = `0x400`).
**Where:** after a `ZONE_CHANGE` whose third field (difficulty) is 0, as the
real log's open-world `ZONE_CHANGE,0,"Tirisfal Glades",0` shows; not between
`ARENA_MATCH_START` and `ARENA_MATCH_END`; not on an instance id (the zone
line's first field) that the database keeps a match on, applied when read,
so a battleground synced later drops what was taken for the open world.
Before any zone line, not counted. A duel cannot be told apart and counts.
**Encounter:** a fight joins your open encounter that holds the same player
if its last fight was at most 5 minutes before, else one whose last fight
was at most 60 s before, else starts one; at most 64 open, 20,000 per read,
100 players a side. Allies: friendly players damaging an opponent of an
open encounter. Your death (`UNIT_DIED` of your GUID) goes to the hostile
player who last damaged you within 30 s; your killing blow is a `PARTY_KILL`
by you or your pet. **Keys:** `"Name-Realm-Region"` gives `Name-Realm` (the
crew book's key: the realm without spaces, as the addon builds it); two
parts are taken as Name-Realm, one part as on your own realm (your unit
name's realm, else the stored one); the GUID is kept for linking. **Store:**
schema 4 after the `.before-schema-3` copy: `world_logs` (path, SHA-256 of
the first line, size, offset read to, the zone state there), and
`world_encounters` with `world_encounter_players` (side `foe` or `ally`,
damage lines, killing blows); never `matches` or the four counters; at most
20,000 encounters. A player only the log names gets a players row (not in
the game's list, no group, no match). **A log** is found by path; the same
first line and at least the offset read continues from there; a shorter
file or another first line is a new log; an unknown path whose first line
is known is that log moved; a last line with no break waits. An encounter
open when a read ends is closed there, so a fight across two reads is two
encounters. A scan writes no `meta` row, so the next sync is not held.
`crew forget` deletes the key's rows in `world_encounter_players` too, in
the database and every copy. Commands: `crew scan-log [PATH]` (no
question, as `crew sync`), `crew list --world`, `crew show`'s open-world
lines, `crew matches --world`; `doctor` counts encounters, opponents and
logs. The Crew tab: a "Met in the open world" filter and two buttons that
run `crew matches --world` and `crew scan-log`. Not yet confirmed (no
fixture shows them): the hostile, pet and guardian flag bits; `RANGE_DAMAGE`;
`PARTY_KILL` for a player; the arena lines; that a battleground's or
dungeon's difficulty is not 0; a name without a realm or region part;
realms with a hyphen or apostrophe. Measured on a constructed log (the
real log's lines repeated, four PvP lines in every 81), the target being
1 GB in under 120 s and under 200 MB: 1,000 MB, 3.34 million lines, read in
15.0 s with a peak resident size of 47 MB (Apple silicon, 2026-11-21); a
damage line naming no other player's GUID is skipped before it is
tokenized (`skip=`), which more than halved the time.

*Fix round 1 (2026-11-21, M20-18; supersedes the note above where they
differ).* **What the log sees:** only what the client wrote while
`/combatlog` was on and showed you (your own hits always, others' within
range); it writes in chunks, so a scan while playing lags; only damage is
read (stuns, fears and misses are not counted yet); duels count. That a
battleground's zone line differs from the open world's is not yet
confirmed. **Who logs** (the latest of your GUIDs with "mine" and "player")
is learned before the byte skip and kept with the offset, with the realm
each of your unit names gave, so your pet's spells count on a resumed read;
the skip reads every hit on you and every line that changes who logs, and a
test checks the skipping and the full read agree from every offset. **Their
pets:** a hostile pet or guardian hitting you or your pet is a fight with
its owner when a swing's advanced block names the owner and the log named
that player elsewhere; else counted as "hits from pets with no owner in the
log". **Group members** (affiliation party `0x2` or raid `0x4`) are never
foes. **Death:** the killing hit is the hit on you whose overkill field
(third after the advanced block; the real log writes 0 on the killing
swing, -1 otherwise) is 0 or more within 5 s before `UNIT_DIED`; it credits
an opponent in the encounter, a non-player's credits no one; with no
killing hit, the last hostile player within 30 s; a death later than that
is not the encounter's. **Keys:** the realm part has spaces and hyphens
removed in one place (`normalize_realm`), as Crew.lua's `homeRealm` keys
your own realm's players; how the book keys another realm (the client's
`UnitName` realm as given) is not yet confirmed. **A log** with a known
first line (it holds the session's start to the millisecond) is that log:
longer than what was read, it continues; shorter, at any path, it is a part
already read and adds nothing; another first line at a known path is a new
log. **Bounds:** a line whose fields cannot be read is counted and skipped,
never raised; numbers are read as `-?[0-9]{1,12}` ASCII. A read stops at the
first line with no encounter open once it holds 20,000 encounters or 20,000
players (at twice that, before the next new one), and `crew scan-log` keeps
each part in its own write and reads on, so no encounter is cut and memory
stays bounded. Players only a log names are not added past the database's
20,000. From the UI `crew scan-log` takes no path. `--json` gains
`characters_without_id`, `bad_lines`, `pet_hits_no_owner` and `parts`.
Measured (`test_worldpvp_bench_constructed.py`, the real lines with a new
encounter every block): 1 GB, 45,159 encounters in 2 parts,
read in 26.0 s, Python's allocations peaking at 120 MB (target 120 s and
200 MB; the default suite reads 16 MB, 708 encounters, in 2.2 s, peak 9 MB).
*Fix round 2:* a fight is counted only once its encounter is taken, so the
line that starts the next part is counted once; a test checks every count
of a read in parts equals the one-part read's. The latest 2,000 hostile
players' names (a line's flags said hostile), by GUID, are kept with the
offset (`ZoneState.names`), so a pet's owner named before a part's seam or
an earlier scan is still known (fix round 3: no friendly or neutral
player's). A key such a state names counts as held, so `crew forget KEY`
reaches a player kept only there, with no players row, and drops their name
and GUID from every state in the database and every copy; `--all` deletes
them with the database.

*As built (2026-11-22, M20-19; ADR-0026, note of 2026-11-22): the lab-addon
switches the combat log.* A new section, `combatlog` (`CombatLog.lua`),
calls `LoggingCombat` by time and place only: **on** in the open world
(`IsInInstance` false) and not in a raid group (`IsInRaid`), checked 15 s
after each loading screen (the first after login waits as the first
recording pass does, so `/wowlab skip combatlog` typed in that window stops
the first call), on `ZONE_CHANGED_NEW_AREA` and `GROUP_ROSTER_UPDATE`;
**off** in an instance, in a raid group, and after the idle time with no
combat (`IDLE_MINUTES`, 10 by default, a saved setting from 1 to 120, from
when the log went on or the last fight ended). After an idle switch-off only
the next fight (`PLAYER_REGEN_DISABLED`) turns it back on, and that is the
one thing it does in combat; a zone or group change in combat is checked
when the fight ends. No PvP flag, no nearby players. It reads the log's
state first and turns off only a log it turned on (`mine`, kept across
`/reload`): a log found on that it did not turn on is the player's, left on
and said once; one it turned on that the player turns off stays off for the
session, said once. It checks each switch took; where `LoggingCombat` is
missing, gives no state or does not switch, the section is dormant for the
session, one line, written absent with the reason. One chat line per switch
("combat log off (entered an instance)."), one line a session when
`advancedCombatLogging` is off (read with `C_CVar.GetCVar`, never set).
`/wowlab combatlog` gives its state; `on` and `off` are the section's
`unskip` and `skip` (default on, saved per character); `idle <minutes>` sets
the idle time. The record `WowLabCharDB.combatlog` (schema 5, no bump: a
file without it reads as before) holds `idle_minutes`, `switches` (kept
across sessions), `last_at`, `last_to`, `last_why`, `mine`, `log_on`,
`hands_off` and `advanced`, never what the log holds; `char show` prints it.
Core gains `ns.Say` and `ns.Wake` (a section's own timer, run out of combat
only, through `gather`, so a skip stops it). The M20-13 rule that only the
barber-shop section gathers on its event now names this section too, with
its in-combat path pinned. The rule is graded on a Python model of the
pinned Lua functions with a stub client (`tests/addon/test_m20_19_combatlog.py`).
Not yet confirmed **[verify]**: that the owner's client gives addons
`LoggingCombat` and lets it switch the log in and out of combat, that it
answers true or false with no argument, that the log stays on across
`/reload`, `IsInInstance` in the open world, the setting's name; the owner's
first run is still to come.

*Fix round 1 (2026-11-22, M20-19; supersedes the note above where they
differ).* **Idle clock:** the idle timer is asked for whenever the addon's
own log is on with no timer that ends in time, so after a `/reload` (the log
still on, `mine` carried) the clock runs from the first check, and an idle
check that finds the time not yet up (a longer `idle` set meanwhile) asks
again; one timer at a time. **On and off:** `/wowlab combatlog off` and `on`
pause and resume the switch at once (`paused` in the record), keeping
`mine`, the count and the last switch; `/wowlab skip combatlog` still stops
it as any section and drops the record. **Dormant:** the record keeps its
shape and what was carried, with `dormant` (the reason); a switch refused in
combat is counted (`refused_in_combat`) and tried again when the fight ends,
and only a refusal out of combat makes the session dormant. **Words:** the
log is the game's, for every character, and `mine` is per character, so the
lines say "not turned on by WowLab" and "turned off outside WowLab", never
who did it. **Limits:** after an idle switch-off the log returns once the
fight has started, so the opening hit is not in it (a longer idle time
avoids that); a log turned off and on by hand within 15 s of a loading
screen cannot be told from WowLab's (do not toggle it then); another addon
that switches the log by itself will fight this one. **Log files:** each
switch-on may start a new `WoWCombatLog-*.txt` [verify], so `crew scan-log`
with no PATH now reads every log in `Logs/` not read before, oldest first,
each once (the newest 1,000 looked at; the each-log-once bookkeeping above;
`logs`, `logs_read` and `logs_already_read` in `--json`), and says how many
it read and how many had nothing new; a PATH reads that log only. Old logs
are the player's to delete. Not yet confirmed **[verify]** in addition:
across a logout to another character, whether a switch-on starts a new
file, a switch in combat. The first run checks the chat lines (login, an
instance, an idle, a fight) and counts the files in `Logs/` after a
session. `doctor` does not show the switch; `char show` does.

*Fix round 2 (2026-11-22, M20-19).* At the end of a fight the owed place
check runs before a retry of a switch refused in combat, so a retry never
turns the log on in an instance or a raid group. `/wowlab combatlog on`
asks for a check at once through Core's `wake` (out of combat; in combat
the end of the fight runs it). A log WowLab had on that is turned off and on
by hand while paused is taken as WowLab's after `on`. The record's
`dormant` is shown as "stopped switching that session", and
`refused_in_combat` as "the game refused N switches in combat (each tried
again after the fight)". `crew scan-log` with no PATH says it looks at the
newest 1,000 logs and how many older ones it did not look at
(`logs_not_looked_at`); a log it cannot open is skipped, named with its
reason (`logs[].unreadable`, `logs_unreadable`) and the newer logs are read;
a PATH that cannot be read is still an error.

*Fix round 3 (2026-11-22, M20-19).* A pause typed in a fight hides the
fight's end from the switch, so `/wowlab combatlog on` asks the client
whether it is in combat (`InCombatLockdown`) before its check. The UI's
Crew tab button now reads "Read the combat logs not read before"; a run
stopped at the page's 120 s limit says that what was read is kept and that
pressing the button again reads on (each part of a read is kept as it is
read), and the UI's refusal of a path says that only the Logs folder is read.

*As built (2026-11-23, M22-05): the Live view and `live recap`.* `wowlab
ui` gains a **Live** section. The page asks the server every
`live.POLL_SECONDS` (3) while it is shown and the browser tab is not
hidden; the server answers `GET /api/live` in its own process
(`live.Watcher`, held in memory, writing nothing): the newest modification
time of the `.lua` files in every account's and character's
`SavedVariables/` of the install wowlab finds by itself (at most 4,000
stat'ed, links not followed, never opened), and the newest combat log's
name and size with the zone and arena lines added since the last poll (at
most 4 MiB read; other lines are passed over by their event name). Its
query holds the token and at most one `flavor`, the exact name of one of
that install's flavor folders. When the save time, the log, its count of
zone lines or of arena end lines changes, the page runs `live recap --json`
through `/api/run`. **The match recap** is the latest stay, in the newest 3
logs (256 MiB at most), in a place the open-world rule does not take
(`worldpvp.in_open_world`, now the one place that rule lives), that shows
an arena line, is on a map a match was kept on (wowlab's crew database or
the book), or holds a fight with a player. Who you fought is `worldpvp`'s
fight rule counted inside that place (`scan_entries(place=)`); killing
blows are `PARTY_KILL` lines by you or a unit flagged yours on a player;
deaths are `UNIT_DIED` lines of your GUID; both are unknown when the stay
holds nothing but zone and header lines (the log was off). A zone line
right after a `COMBAT_LOG_VERSION` header naming the same place is the log
switched on again inside the stay (a switch-on appends a header and zone
lines to the same file, confirmed on the owner's install), not a new stay,
when the header came at most 10 minutes after the line before it (a longer
silence is another visit). It is over when a later zone line, the arena's
end line or a newer log follows. It is shown ending at its last line in the
log; the line that ended it (the next zone line, or the newer log's first
line, perhaps the next day) is only an upper bound, printed as "over by ...
at the latest" when the log was off there. The result is the arena's end
line against the team on its start line, else the crew book's match on
that map nearest the match's last line (nearest the upper bound when the
log was off), from 120 s before its start to 900 s after the upper bound;
the book is saved only at `/reload` or logout, and the view says so. **The
session recap** compares the newest save of the character's `WowLab.lua`
with the one before it (`charhistory`: level, gear, currencies), the items
Syndicator lists for the character (every table under its entry with an
`itemID`, `itemCount` or 1) against the copy in the snapshot holding that
earlier save. Syndicator keys a character `Name-Realm`; on the owner's
launch install `First Second-<realmNormalized>` (`Sandgraal Rizzen-RPPvP`,
2026-11-23), while the committed beta capture keys `First Second` with an
empty realm. The entry is the one whose key is the folder name, `First
Second` or `Name-Realm` (under a realm-name folder); else whose details'
name and realm join to one of those; else, only when one entry alone has
it, whose key before its last `-` or details' name is one of them,
the book's matches since then, and the open-world encounters of the logs
written since (256 MiB at most). Measured: a poll of the owner's install
(83 SavedVariables files, a 1.2 MB log) took 25 ms the first time and
3.4 ms after; a constructed flavor with 402 files and a 4.8 MB log, on the
external test volume, 84 ms and 19 ms (Apple silicon, 2026-11-23). **The
lab-addon switches the log off in an instance** (M20-19), so a battleground
shows its fights only when the player logs it: `/combatlog` is a toggle,
so the advice is to type it after WowLab's chat line says the log is off,
and the game then answers that combat is being logged. That advice changes
when M22-15 lets the addon log battlegrounds itself. *Note (2026-11-30):*
M22-15 has landed: the lab-addon now turns the log on in a battleground
and an arena itself and off in a dungeon or raid, so the `/combatlog`
advice above no longer applies to battlegrounds (`wowlab live` says not to
type it there). Which places are the
open world stays `worldpvp.in_open_world`'s (difficulty 0 is not enough:
Shadowfang Keep logs 0; M22-22 decides it by the Map table). Not yet
confirmed: the lines that end a battleground, the arena lines' fields,
Syndicator's layout beyond these two installs, whether an expired auction
returned by mail counts twice, whether Feign Death logs `UNIT_DIED`.

*M21-11 (2026-11-23).* The switch reads the log's state with the documented
`C_ChatInfo.IsLoggingCombat` (first return) before `LoggingCombat()`, and
Advanced Combat Logging from its second return before the
`advancedCombatLogging` setting; the record's `state_from` and
`advanced_from` name the source. `LoggingCombat(on)` still switches. Both
reads are **[verify]** until a capture shows which answered.

*As built (2026-11-23, M22-03): the record against each opponent; owner
ruling of the same day: two marks, kept apart.* `wowlab_core.nemesis`,
pure, adds up **fights**, one per source row that put a player against
you: a kept match with them on the other side (`foes`; a solo shuffle has
none), and a kept open-world encounter in which they were a foe (an
encounter on a map the database keeps a match on is left out, as above).
A fight carries a personal part, a team part, or both. **Personal:** your
killing blows on them (`killed_by_you`) and theirs on you (`killed_you`),
from the open world today; a trade counts one of each. **Team:** a match's
`won`, a win or a loss against everyone on the other side; with no winner
it decides nothing; a match keeps no killing blows. **The record:**
fights, the start of the first and latest fight, the fights each source
gave, `personal` {kills, deaths, nemesis} and `team` {wins, losses,
rival}; a player with no fight has none (`record: null`). It is counted
from the database's rows only, not from the four counters, which also
count matches the game dropped before a sync saw them. Every read totals
it per player (*fix round 2:* the matches by two plain scans added up in
Python, the open world from the scan the open-world columns already make),
and `crewdb.fights(KEY)` lists one player's rows (`WHERE player_key = ?`);
a test checks the totals equal those rows added up. **A nemesis** has killed you at least 3 times, and more often than
you killed them (`nemesis.is_nemesis`, `NEMESIS_RULE`). **A rival team**
is a player whose side beat yours in at least 3 battleground or arena
matches, and more often than yours beat theirs (`nemesis.is_rival`,
`RIVAL_RULE`). Team results never feed the nemesis rule. Both rules and
their words live in `nemesis.py`; the help of `crew list --nemeses` and
`--rivals`, `crew show` and the Crew tab print them. `crew list` rows and
`--json` carry `record`; `--nemeses` and `--rivals`; `--sort deaths`
(most killed by them first, then the fewest of your killing blows, then
key), `--sort team_losses` (most team losses first, then fewest team wins,
then key) and `--sort world` (latest open-world encounter first). With no
`--sort`, `--nemeses` uses `deaths`, else `--rivals` uses `team_losses`,
else `--world` uses `world`, else `last`; a `--sort` given always wins, and
the report's `sort` is the order used. `crew show` prints both parts with their rules, and its
`--json` adds `fights` (the rows), `nemesis_rule` and `rival_rule`. The
Crew tab: a "Record against them" column, the badges "Nemesis" and "Rival
team", "Your nemeses" and "Rival teams" in the Matches filter (each shows
its rule), and the orders "Most killed by them", "Most team losses to
them" and "Latest open-world fight first"; choosing a view sends no order
and the Order box then shows the one the command used. Not yet sources:
Spy's sightings and any wins and losses it records (M22-02), one more
source of tallies and fights in `crewdb`; and the kill pairs of a
battleground's combat log (M22-15: the addon turns the log on in
battlegrounds and `crew scan-log` reads those segments), which fold into
that match's fight as its killing blows, never a second fight.

*As built (2026-11-23, M22-22; owner decision of 2026-11-23, "Use the map
table"; fix round 1 of 2026-11-24 folded in; supersedes the **Where** rule
above where they differ).* The launch client writes
`ZONE_CHANGE,33,"Shadowfang Keep",0`, a dungeon with difficulty 0, so the
difficulty no longer decides. **Where:** a stay is the open world when its
instance id (the zone line's first field) is a map whose `InstanceType` in
the build-keyed `Map` table is 0; 1 (dungeon), 2 (raid), 3 (battleground)
and any other type are not (4 is an arena by community documentation, not
yet confirmed: no map of build 71037 has it, and 2999 "Ruins of
Lordaeron" is type 1). With the table read, a map it does not hold is not
the open world either: its fights are counted apart (`unknown_map`, with
the first 20 ids in `unknown_maps`), their encounters are kept but set
aside, never joined with an open-world one and counted nowhere (conductor
decision of 2026-11-24: such a map is likely one a hotfix added, which the
published table lacks, and once its log is gone nothing could rebuild the
fights), and one text line names the ids. A player only set-aside
encounters hold keeps a players row, for a later table, but is neither
counted (`players_added`, doctor) nor listed (`crew list`) until one is
brought back. A zone line with no instance id has no map to look up and
stays on the difficulty rule (`by_map` 0), with or without the table. Map
2996 "Warsong Gulch (Winter)" is type 0 and is not special-cased. The rule
lives in one function, `worldpvp.in_open_world(state, pvp_maps=(), *,
maps=None)`; `worldpvp.map_types` reads `ID` and `InstanceType` from the
table's rows; `_Reader`, `scan_entries` and `read_world` take both `maps=`
and M22-05's `place=` (a `place` decides instead of the rule). The arena
span and a map the database keeps a match on stay excluded first. With no
table read, the old reading holds (difficulty 0 is the open world), which
counts a dungeon, raid or battleground whose zone line says 0 too.
**The table** is read by `maptable.load(version)` from the `gamedata`
cache only (`cached_rows`; ADR-0022, L5), for the version of the flavor
being read, never fetched: `read`, `missing`, `unreadable` (cached but it
cannot be read or holds no map: downloading it again would change
nothing, since a cached table is never replaced, so no download is
offered) or `no_version`. `maptable` is its own module so `worldpvp`,
`live` and `crewdb` import no network module. A log read later than a
patch is judged by the current version's table (a log names only the
patch, §8), and `--notes` says so. **Text:** `crew scan-log` and `live
recap` say, in one shared line, why the table was not used: not downloaded
(naming `wowlab db2 fetch Map --flavor F` and wago.tools), downloaded but
unreadable (with the file, and that downloading again does not replace
it), or the version unknown. `crew scan-log --json` gains `map_table`
(the table was read), `map_table_state`, `map_version`, `map_lines` and
`recheck` (`checked`, `removed`, `set_aside`, `brought_back`,
`players_removed`, `skipped`); `scan` gains `unknown_map`, `unknown_maps`
and `encounters_set_aside`; `live recap
--json` gains `map_table`, `map_version` and `map_words`; the Live view's
watch gains `map_table` and `map_words`. **Store:** schema 6, after the
`.before-schema-5` copy: `world_encounters.by_map`: 0 judged by the
difficulty (no table), 1 the open world by the table, 2 set aside (a map
the table does not hold). Every encounter of an older database, and every
one kept while the table is not read, is 0; a read with the table stores
a set-aside encounter as 2. Every open-world read (the record and
Nemesis, `crew list --world`, `crew show`, `crew matches --world`,
`doctor`'s counts, `live`) leaves 2 out. Once the table is read, `crew
scan-log` runs `crewdb.recheck_world` after it has found a log to read:
each stored encounter with `by_map` 0 or 2 is judged by the same rule with
the table. The open world is marked 1 (one set aside before is brought
back); a map the table does not hold is set aside (2); only a map the
table names as an instance is deleted, with its players' parts, and each
of those players' rows held by nothing else (never in the game's list, no
group, no match, no rating or note, no other encounter) with its
`log_names` row, as M21-02's re-read deletes them. One transaction after
today's copy, written only when something changes; running it again
changes nothing. One line says how many it checked, removed, set aside
and brought back, how many players went with the removed ones, that they no longer count in the open-world record
or toward Nemesis (M22-03 reads the kept encounters), and that wowlab's
copies beside the database still hold them; a read that then fails, or is
skipped, says that line all the same. **UI:** the Crew tab shows a read's
map lines after its sentence; after a read that says the table is not
downloaded, it shows "Download the game's map table" with the note that it
downloads from wago.tools, sending the game version; the button runs `db2
fetch` for the read's flavor and then reads again. **Live:** the watcher,
`live.match_recap` and `live.world_since` take `maps=`; `live recap` and
the UI's watch load the table as `crew scan-log` does, so the two keep the
same encounters (a test reads one log both ways). `live recap` says how
many encounters it set aside and on which maps (`world_set_aside`,
`world_set_aside_maps`), and calls the latest place, when its map is not
in the table, "a place the game's map table does not hold", never a match
(`MatchRecap.unknown_map`). Not yet confirmed: a
battleground's and a raid's zone line (no log enters one); `InstanceType`
4; whether map 2996 can be entered.

*As built (2026-11-24, M22-02; with the amendment of 2026-11-24 on Spy-only
rows).* **What a sync takes from Spy.** `crew sync`, and `crew list` and
`crew show`, which sync first, read every character's `Spy.lua` of the
book's game account through `spy.survey` (read-only, L1; Spy's files are
never written) and take it into the database with `crewdb.sync_spy`, after
the book's own sync and only while the book is `on` (ADR-0039: nothing is
recorded before the book is turned on; fix round 1: turning it off stops
the taking too). One
transaction under the write lock, after today's copy; a sync that would
change nothing writes nothing (state `unchanged`), so a re-sync is
idempotent; with no character's Spy data, nothing is read or made (`none`).
**Store:** schema 8, after the `.before-schema-7` copy, three tables, each
keyed by the player and the character whose file it came from (`seen_by`,
`<digits or realm folder>/<character folder>`): `spy_sightings` (one row
per Spy `time` a sync saw: zone, subzone, map id and position, level and
whether Spy guessed it, class, race, faction, guild, `isEnemy`; a new time
adds a row, the same time with other values updates it), `spy_players`
(whether the character's list holds them now, the kill-on-sight mark from
`KOSData` with its time, and Spy's `wins` and `loses`, added up across
syncs beside the value last shown, as the book's counters are, never
lowered; a player a read character's list no longer holds is marked off it
and off its kill-on-sight list, its counts kept), and `spy_fights` (one row
per `Encounters` entry, told apart by character, time, player and result).
**Key:** the row's `name`, else its table key, in the `<First>-<Second>`
form on Forever; a key with no `-` followed by text, text over 256 bytes, a level over 1,000, a time out of range, a
count over 10,000,000, or a fight with no name, time or known result is
left out and counted (`left_out`), and a player past `MAX_PLAYERS` is left
out with all Spy saw of them. **A Spy-only player** gets a players row
(never in the game's list, no group, no match), named by Spy's key
(`names_from` `spy`, after `game`, `log` and `borrowed`; on a second-name
flavor its two parts are the first and second name) and placed in the
book's recorded region (`region_from` `book`), else the settings'. No query
that removes or hides a player "held by nothing else" removes or hides one
Spy saw (`recheck_world`, the set-aside rule, `doctor`'s counts). **The
record:** Spy's fights are a third source, `spy`: a win Spy counted as your
own kill or your pet's (`SPY_KILL_HOWS`) is your killing blow; a win it
credits to your group (a party or raid member's kill, every one in a
battleground, `Forever.lua`) or only guesses (probable) is a fight with no
killing blow; a loss is theirs, from the death recap or guessed from who
had you targeted. A Spy fight within 60 s (`SPY_SAME_FIGHT_SECONDS`) of an
open-world encounter a combat log kept with that player as a foe is that
encounter and is not counted again; one in the hour (`SPY_MATCH_SECONDS`)
before a kept match with that player on the other side is part of that
match (Spy runs in battlegrounds by default, `Spy.lua`): its killing blow
folds into the match's fight (fix round 2).
Spy's `wins` and `loses` are shown as Spy's own counts and are not added to
the record (they count the same fights as `Encounters`, with no time to
tell them apart). **Reading:** each row carries `spy` (`CrewSpy`, `source`
`spy`): the latest sighting and its place, how many sightings are kept,
the kill-on-sight mark, Spy's counts, and whether Spy's list still holds
them. `crew list --spy` (the view's own order is `--sort spy`, latest seen
first); the row's "seen by Spy DATE in PLACE" and "kill on sight in Spy";
`crew show`'s Spy lines; `--json` gains `spy_sync` (list, show) and `spy`
(sync). **Forget:** `crew forget` deletes the key's rows in all three
tables of the database and every copy and, when Spy's own files still hold
the player, says that the next sync takes them again unless they are
removed in Spy (`spy_keeps` in `--json`). **UI:** the Crew tab's Matches
box gains "Seen by Spy", the Order box "Latest seen by Spy first", the
table a "Last seen by Spy" column and a "Kill on sight" badge. Not yet
confirmed: Spy's `wins`, `loses`, `kos`, `reason` and `Encounters` (none
in the capture), read as Spy's code writes them.

*Fix round 1 (2026-11-24, M22-02 code and domain review; supersedes the
note above where they differ).* **When:** only while the book is `on`;
`crew sync` says when an off book took nothing from Spy. **Cost:** the
`meta` row `spy_files` keeps each Spy file's path, size and change time at
the last sync; `crew list` and `crew show` skip reading Spy's files when
they are the same (a 10,000-row file had made each list 2.9 s), `crew
sync` by hand always reads them, and a forget deletes the row so the next
sync reads Spy again. **Battlegrounds:** a match's own `at` is when its
end was read and it keeps no start, so the window is a bound: an
open-world Spy fight with the same player in the hour before a match
against them goes with that match too (fix round 2: folded, not left out). Only the player and the time are compared,
never a map id. **Who Spy saw:** a player any of the three tables names
(its fights list alone included) is one Spy saw: `names_from` `spy`, the
book's region, `CrewRow.spy` with no sighting, listed by `--spy`.
`CrewSpy` gains `fights` and `losses_guessed` (the losses Spy guessed from
targeting, said in `crew show`); `CrewRow` gains `never_in_game_list`,
and `crew show` says "never in the game's list" for a row only a combat
log or Spy named. **Words:** the list row and the Crew tab give the date
and, apart, where you were when Spy last placed them; `crew show` labels
the map position as Spy's last outdoor placement (inside a dungeon Spy
names the dungeon but keeps the old position), says how sightings are
kept, gives Spy's counts as added up across syncs and characters, marks a
guessed level, says when the character's Spy takes rows other Spy users
share (`UseData`: the time and place may be another user's), and adds one
line, when a kill-on-sight mark, count or fight is shown, that these are
read as Spy's code writes them. The term-2 sentence (§20.5) names what
the database keeps of Spy's data.

*Fix round 2 (2026-11-29, M22-02 code and domain re-review; supersedes the
notes above where they differ).* **A Spy fight within a kept match** (in
the `SPY_MATCH_SECONDS` before its `at`, or 60 s after, against a player
on its other side; the nearest such match) is not a fight of its own and
is no longer left out: its killing blow, yours or theirs, folds into that
match's fight (`kills`, `deaths`), so the match stays one fight with its
team result and the killing blow counts toward Nemesis. When M22-15
lands, the combat log's kill pairs of a match replace the Spy fights
folded into it (`crewdb._spy_split`), so none is counted twice. `CrewSpy`
gains `fights_in_matches`, and `crew show` says how many of the Spy fights
count in matches. The hour is a bound on a battleground's length: that a
Forever battleground ends within it is **[verify]**. **Caveat words:** "how
wowlab reads Spy's kill-on-sight list, counts and fights has not yet been
checked against a real Spy file", in the notes and on `crew show`'s line.
**Stamps:** `spy_files` is kept only after a sync in which every Spy file
was read, so a file that could not be read once is read again by the next
`crew list`.

*As built (2026-11-29, M22-15; with the amendment of 2026-11-24 on the
one-sided swing; supersedes the notes above where they differ).* **The
switch.** The lab-addon's combat-log rule (M20-19) also turns the log on in
a battleground and an arena, by `IsInInstance`'s second answer (`pvp`,
`arena`, **[verify]**), whatever the raid group there, with one chat line
("combat log on (entered a battleground)." or "(entered an arena)."); the
idle time leaves it as it is there and asks no further idle check until the
next fight. On leaving, the place arrived in decides (the open world keeps
it on, a raid group or a dungeon turns it off). Dungeons, raids and any
other instance kind stay off. The `/combatlog` advice of M22-05 no longer
applies to battlegrounds. **The read.** `worldpvp.in_match` (an arena span,
a map the database keeps a match on, or by the map table `InstanceType` 3,
or 4 **[verify]**) is where `crew scan-log` keeps no encounter but your
killing blows and deaths (`worldpvp.BattlegroundKill`, `WorldScan.battleground`):
a `PARTY_KILL` by you or your pet on a hostile player, and a `UNIT_DIED` of
your GUID credited as in the open world (the killing hit's hostile player,
else the hostile player who last damaged you within 30 s; else no one,
`battleground_deaths_uncredited`), each with its line's byte offset and
time as written; at most 20,000 per read. With no map table and no kept
match on the map, a battleground whose zone line says difficulty 0 is read
as the open world, as before. **The swing.** `SWING_DAMAGE_LANDED` is in
`worldpvp.DAMAGE_EVENTS`; a `SWING_DAMAGE` and a `SWING_DAMAGE_LANDED` of
the same attacker, target and amount at most 1 s apart, in either order,
are one hit (LAB_FORMATS §8, 2026-11-29); a player's swing on a player is
**[verify]**. *Answered 2026-11-30 (LAB_FORMATS §8, that date): written
as a pair, `SWING_DAMAGE` then `SWING_DAMAGE_LANDED` 0 to 3 ms apart, and
alone as `SWING_DAMAGE_LANDED` with amount 0 after a `SWING_MISSED ...
ABSORB`; each counts once
(`macos-71139/.../WoWCombatLog-080227_122158.txt`)*. **Store:** schema 9, after the `.before-schema-8` copy:
`bg_kills` (the log's `world_logs` row, the line's offset and time, your
character, when, `kill` or `death`, the player, zone, instance id, arena),
at most 100,000; a player only it names gets a players row and is never
dropped as held by nothing else; `crew forget` deletes the key's rows in
the database and every copy. Logs read before schema 9 are not read
again. **The record.** Each row is joined when read (`crewdb._bg_split`) to
the kept match on the same map (by instance id, else map name) nearest in
time within `BG_MATCH_SECONDS` (an hour, **[verify]** as for Spy) before
its `at` and 60 s after, so a match synced later still takes it. With the
player on that match's other side it folds into that match's fight
(`kills`, `deaths`, `Fight.log_lines`), the match staying one fight; any
other is a `battleground` fight of its own, one per player, place and
joined match for the rows within the hour of its first. A match the log
gave any killing blow for counts the log's, and the Spy fights folded into
it drop out (`CrewSpy.fights_in_logged_matches`; `fights_in_matches` now
counts only the Spy fights whose killing blows still count); a match with
none keeps Spy's; a Spy fight within 60 s of a battleground fight of its
own is that fight. Nemesis counts them; Rival team stays the matches'
results. **Text and JSON:** `crew scan-log`'s sentence and a line give the
battleground killing blows and deaths; `WorldOutcome` gains
`battleground_kills`, `battleground_deaths`,
`battleground_deaths_uncredited`, `battleground_opponents` and
`battleground_left_out`; `crew show` prints them, the latest 10 each with
where it counts and its log file, byte offset and line time, and its
`--json` gains `battleground_kills` (`crewdb.CrewBattlegroundKillRow`,
`crewdb.battleground_kills`); `nemesis.Source` gains `battleground` and
`Fight` gains `log_lines`. Not yet confirmed: every battleground line (no
committed log enters one; `test_worldpvp_battleground_slice.py` waits for
M22-O1).
*Amended 2026-11-30 (M22-15 follow-up, M22-O1's captures; LAB_FORMATS §8,
that date).* The open-world items are resolved on a real slice
(`macos-71139/.../WoWCombatLog-080227_122158.txt`): a hostile player's
melee on you is written as a pair, not one-sided, and the read counts it
once; a fully absorbed swing is a `SWING_DAMAGE_LANDED` alone and counts
once; their spell damage on you and your pet, and your damage-over-time
spells on them, count toward the encounter; your death is credited to
them by the killing hit (overkill above 0 on both swing lines, and the
`LANDED` block's health 0); your own wand, spell and periodic damage is
written. A battleground's entry is seen
(`macos-71139/.../WoWCombatLog-060727_055330.txt`): with the log off for the
match, logging back on writes `ZONE_CHANGE,489,"Warsong Gulch",0` with the
time of entering, after the header, then `ZONE_CHANGE,0` with the same
name. Still not confirmed: `PARTY_KILL` and `UNIT_DIED` inside a match
(that slice has no line of the match), so the battleground grader stays
strict-xfail; a hostile player's `RANGE_DAMAGE` on you (no captured log
has one; a duel slice, `WoWCombatLog-081527_132845.txt`, shows how one
player's ranged damage on another is written).

*Fix round 1 (2026-11-29, M22-15 code and domain review; supersedes the
note above where they differ).* **Who killed you.** A hit on you is the
killing hit when the advanced block describes you and its current health
is 0, whatever the overkill field says (the beta's killing `LANDED` writes
-1 there); on a `SWING_DAMAGE` the overkill rule stays.
`ENVIRONMENTAL_DAMAGE` on you is read as a hit no player dealt. With no
killing hit, a death goes to no one when the last hit on you in the 5 s
before was not a player's (a creature, a guard, a fall), in battlegrounds
and the open world alike; else to the hostile player who hit you last
within 30 s. **How a death was credited** is kept (`bg_kills.credit`
`killing_hit` or `last_hit`, with the crediting hit's offset and time;
`BattlegroundKill.credit`, `credit_offset`, `credit_at`;
`CrewBattlegroundKillRow` the same), `crew show` words a last-hit death
"you died; they hit you last, N s before", and `HOW_COUNTED` says it counts
as their killing blow on you, as in the open world. **The join.** Each row
keeps its stay in the battleground (`segment_start`: the zone line into it,
`ZoneState.entered`, carried across reads; `segment_end`: the line leaving
it, None when every read stopped inside it) and joins only a kept match
whose end falls from the stay's start to 60 s after its end (the hour after
its start when no end was read). A logged match replaces only the Spy
fights from the stay's first line on; Spy's earlier ones still fold in,
added to the log's. **One death is one event:** a Spy loss within 60 s of
any death of yours a combat log kept (a battleground death, or an
open-world encounter you died in), whoever the log credited, is left out.
**Swings across reads:** `ZoneState.swings` carries the swings naming
another player from the last second of a read (at most 64), so a pair
split by a read is counted once; a forget empties them. **The scan syncs
first:** `crew scan-log` syncs the crew book it opens before it reads, so a
match the scoreboard just recorded is kept and its map known without the
map table (`CrewScanLogReport.sync`); without the table and with no kept
match on the map a battleground is still read as the open world, and the
notes say to download the table. **Text:** the battleground lines and
notes say no battleground's combat log has been checked yet;
`wowlab live` and the Live view's intro now say the lab-addon turns the log
on in a battleground and not to type `/combatlog` then. Not yet confirmed:
which field the launch client's killing `LANDED` sets, `DAMAGE_SHIELD`
(not read), whether a hunter's Feign Death writes `UNIT_DIED`, and whether
the arena-named map 2999 makes `IsInInstance` answer `arena`.

*As built (2026-11-29, M22-12, ADR-0040 (3)): chat the book keeps.* The
lab-addon's book is schema 4 (`docs/LAB_FORMATS.md`, amendment of
2026-11-29; `lab/addon/README.md`, "Chat the crew book keeps"): with the
book on, each of three switches, off until the owner turns it on in game
(`/wowlab crew whispers on`, `invites on`, `trade on`; term 2 holds for
each), keeps a list with a limit: whispers in and out (1,000), group
invites received (200), and Trade-channel lines that link an item (1,000;
each link kept as its item number and name). A fourth switch,
`/wowlab crew combat on`, is kept and shown and reads nothing until the
owner's batched check (M22-O1) says which reads in combat touch no secret
value. Each event value goes to `secret` before anything else, a secret one
skips the line; nothing is read in combat; the text is held to 255 bytes
with control characters, `|` and bidirectional controls removed. The desk
reads the lists (`crewchat`, which counts and never quotes an entry out of
those bounds) into database schema 10, after the `.before-schema-9` copy:
`chat_whispers` (one row per whisper, unique by time, direction, player and
text), `chat_invites` (by time and player) and `chat_trades` (one row per
player and text, with first and last time and count, the items as JSON
text), each kept to 100,000, 20,000 and 50,000 rows, the oldest dropped.
`crew show` (`CrewShowReport.messages`) and the Crew tab's "Messages" panel
show a player's; `crew prices` (`CrewPricesReport`) and "Show the
Trade-channel prices" list what each line asked for each item: the first
amount of money written after the item's `[name]` and before the next
item's (`50g`, `1.5k`, `5g 50s`), else, for a line of one item, the one
amount before it; whether a line sells or buys is read from WTS/WTB words.
The page draws chat only as text (`make`, `visible`). `crew forget` takes a
player's chat out of the book (and its backup), the database and every
copy, and with it every kept whisper or Trade line whose text names them
(as `names_left` looks for a name), so the name is left nowhere; `--all`
empties the three lists and keeps the switches. Not yet confirmed: that the
Forever client hands addons the four events with the values at their
documented positions, whether a chat sender's name carries a realm or a
second name there, the Trade channel's number, and whether any of these
values is secret.

*Fix round 1 (2026-11-30, M22-12 code, security and domain reviews).*
- `scripts/lab_capture.py` refuses a file whose book holds whispers or
  Trade lines unless `--sv` and `--confirm-free-text` name it.
- A sender name gives a key only with exactly one `-` (`Name-Realm`, or
  `<First>-<Second>` on Forever) or, with no `-` and no space, with the home
  realm; any other is counted with its shape, never the name
  (`chat_names`), and said by `/wowlab crew`, `crew list` and `crew show`
  (`chat_not_kept`); a secret value is counted in `chat_skipped`.
- Trade is the channel number 2 (`ChatChannels` at 71037,
  `docs/DATA_SOURCES.md`), the base name only when the event gives no
  number.
- `crew prices` shows the newest 500 lines, each line's text once
  (`lines`, with `rows` naming their line), says in every answer that these
  are typed asks and not a market price, and words a buying line's amount
  as offered.
- A forget folds format characters away, takes compatibility forms and
  every dash as `-` when it looks for a name, and prefilters with that fold.
- The database rows are held to the book's bounds again when read.
- The term-2 sentence names the chat switches.

*As built (2026-11-30, M24-02): the scoreboard rows not kept.* The book's
`rows_unkeyed` on a match (the scoreboard rows the lab-addon dropped for
an incomplete name: no second part and no realm to add; the player's own
row left out) goes into database schema 11, after the `.before-schema-10`
copy: one column, `matches.rows_unkeyed` (a whole number of 0 or more).
The count covers those rows only: a row with no name, an empty one or the
client's unknown-object text is dropped without being counted. NULL means
the book gave no count: the lab-addon writes it only when it is above 0,
so a match whose every row was kept has none, as has a match recorded
before the addon counted (M21-11); every match synced before schema 11
starts NULL too. A later sync that reads one of those matches in the book
again fills the count; a stored count is never changed. A book match
counting more than 200 (`ROWS_UNKEYED_MAX`, both sides' limit) is not
synced, as other entries out of bounds are; a stored value out of bounds
reads as unknown. `crew matches` adds one line under a match's sides when
the count is above 0 ("29 players on the scoreboard were not kept: the
game gave only part of their names, too little for wowlab to keep them
by"), the Crew tab shows that line, and `--json` gives `rows_unkeyed` on
each match (null when the book gave no count).

### 21.4 The terms of ADR-0036, for the new store

| Term | What holds it | Proof |
|---|---|---|
| 1. Local only | The database is under the user data directory; nothing reads it but `crewdb`; no network module is imported | the no-network tests; an import scan |
| 2. Opt-in | Nothing is recorded, probed or synced until the book is turned on in game. The one sentence of §20.5 term 2 (the turn-on notice, `crew --help`, the README) names wowlab's own database as a place records are kept from M20-01, and, from M20-11, both teams and what is kept of each player | text tests |
| 3. Out of the repository | A repository test refuses any tracked SQLite file (by its file signature, and any `*.sqlite*` name) outside the listed `db2lake` test paths, whatever its `application_id`; the capture tool refuses any SQLite file, and a schema 2 book whose `matches` is not empty (*the book rule was dropped 2026-11-23, M21-01; the SQLite rule stays*); tests build databases at run time from the constructed keys of M19-04 | the tests, shown failing on a planted file, a planted journal and a renamed copy |
| 4. Shared output | `doctor --redact` gives the path with the home-path login and the account folder redacted, a size and row counts, never a row and never `meta`'s install root; `snap export` does not include the database and says so; no command exports it; the bug-report template says not to attach it | tests on constructed rows |
| 5. Visible and deletable | `crew list`, `crew show`, `crew matches`; `crew forget` and `--all` reach the database and its copies | tests that a forgotten key's bytes are in no database file |

### 21.5 What is not known

Beyond §20.6: every item under "What is believed" in §21.2; whether names
on a scoreboard are secret values after a match; whether a premade group
is counted twice; whether arenas exist on Forever at all; and the 20,000
limit itself. 20,000 players is about 5.6 MB of saved file by ADR-0039's
figures, with about 1 MB of matches, and nobody has loaded one that size
on this client (*2026-11-20, M20-14:* notes of up to 2,000 bytes come on
top, on noted players only: about 40 MB more if every one of 20,000 held
the longest, about 5 MB with notes as long as the chat box allows): how long a login takes, and whether the client loads it
at all (older clients are said to have failed on very large saved files),
is not known. M20-06 times a login at the book's real size, which will be
small (§21.7, decision 18).

### 21.6 Tickets and order

| Ticket | What | Reviewers |
|---|---|---|
| M20-01 | `crewdb`: the database, the sync, `crew sync` and `--adopt`; `crew list` and `crew show` answer from it; the L1 sweep; the term-2 sentence | code, security |
| M20-02 | The write commands keep the database in step, with their undo sentences and pins; `doctor`; the repository test (terms 3 to 5) | code, security |
| M20-03 | The desk reads and writes schema 2 of the saved file: reader, writers (forget clears the match lists), capture tool, scan, `doctor`'s probe block | code, security |
| M20-04 | Static checks for the schema 2 addon and the probe (tests only) | code, security |
| M20-05 | The addon, schema 2: 20,000, the near-full line, the migration, the scoreboard probe | code, domain, security |
| M20-06 | Owner: one battleground, and a login timing | owner |
| M20-07 | Static checks for reading the scoreboard, from what the probe found (tests only) | code, security |
| M20-08 | The addon: matches and opponents | code, domain, security |
| M20-09 | Matches at the desk: the sync, `crew matches`, the new filters, the Crew tab | code, security |
| M20-11 | (2026-11-20, replaces M20-07 and M20-08) The addon records matches, opponents and what the client shows of each player; the checks cut to the rules that stay | code, domain |
| M20-12 | (2026-11-20) The desk keeps and shows what M20-11 records; one player under two names is linked by GUID | code, security |
| M20-10 | Wave review | — |

M20-01 needs nothing from the game and starts first; M20-02 follows it.
M20-02 and M20-03 both change `crew forget` and `doctor`, so they run one
after the other, M20-02 first.
M20-03 lands before M20-05 ships, so no released wowlab meets a book it
cannot read. M20-04 comes before M20-05 and M20-07 before M20-08, as
M19-01 came before M19-10: the session that writes the addon does not
write the checks that grade it. M20-09 lands before M20-08, so the desk
can forget a player from a match before the addon writes the first one.
M20-07 and M20-08 are written only after M20-06, because every fact they
rest on is unconfirmed until then: the conductor writes what the owner
saw into §21.2, dated, in the same docs PR that ticks M20-06, and that
text is what M20-07 is built from.

### 21.7 Decisions the conductor took, for the owner to overturn

1. 500 matches at most in the game's list.
2. The addon migrates a schema 1 book itself, at load or at
   `/wowlab crew on`, and only a book that is on.
3. One database per game account and flavor folder, as the book is.
4. Three daily copies of the database are kept; there is no `crew export`
   or `crew import`.
5. A player the game has dropped can still be rated and noted at the
   desk, in the database only.
6. Group meetings keep their counter (`met`); only matches get a row per
   meeting.
7. Level, role and guild are not filled from a scoreboard.
8. The near-full line prints at 90% of either limit, at most once in seven
   days, because the addon cannot know whether wowlab has synced.
9. Counters add up across syncs (§21.3, rule 2); a player the game dropped
   and met again keeps the earlier total.
10. A book that is off is not migrated.
11. A renamed flavor folder or a moved install does not start a second
    database; `crew sync --adopt` moves the old one.
12. `crew forget --all` deletes the database and its copies.
13. The probe runs only while the book is on, twice per match, and stores
    what §21.2 lists and no more: which calls exist, type names or a
    returned table's field names, the row and event counts, three whole
    numbers and three yes-or-no answers.
14. `kind` is `bg` or `arena` only; `crew matches` and the new `crew list`
    options are the conductor's choice of how to ask the database.
15. The warning's added words: "with you N times, against you M".
16. A book that wowlab itself put back (a restore, an undo, a merge, an
    import), or that is another book, is never synced without a plan and a
    yes (the security review's advice: it could otherwise change the
    database for good).
17. Forget's promise covers the files wowlab keeps, and says that system
    backups keep theirs.
18. *Owner decision, 2026-11-19:* the 20,000 limit ships without a test
    at full size (the conductor offered one, a constructed book put into
    the install through the write gate and undone; the owner said to skip
    it). The limit stays **[verify]**, and a snapshot is the way back if a
    large book fails to load.
19. One saved marker per match, so a repeated event or a `/reload` never
    counts a match twice.
20. *2026-11-20, M20-02:* a rating or note given at the desk to a player
    the game had dropped survives that player's return, unless they are
    rated or noted again in game.

## Appendix A. §6.10's earlier text and its dated amendments

*Moved on 2026-11-19, unchanged, to `docs/handoffs/LAB_PLAN-appendix-A.md`: this file had
reached the repository's 512 KB limit. A reference to "Appendix A", "A.1" to "A.8", or to an
older wording of §6.10 resolves there.*

## M26 — Web companion

Owner decision, 2026-12-10. M25 ships as the local release. M26 adds a web companion for WoW Forever while preserving every existing local workflow and previously saved data. The [M26 handoff](handoffs/M26-web-companion.md) records the first player workflows, the continuity checks against the final M25 release, and where implementation should start.
