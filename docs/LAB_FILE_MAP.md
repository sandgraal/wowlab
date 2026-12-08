# Lab — What is in a WoW install

Reference for `wowlab_core.layout.classify()` and `wowlab explain`. One row
per path pattern: what it is, who writes it and when, whether editing it is
sensible, and which module reads it. `<flavor>` is a flavor folder
(`_retail_`, `_classic_`, the Forever folder, …) found by discovery, never a
constant (LAB_PLAN L6).

**Edit column:** `gate` = writable through `guard` only, with the client
closed. `no` = the Lab never writes it. `n/a` = not a file the Lab touches.
`gate (server may replace)` = as `gate`, and the server may replace the file
at login (Timing rules). `gate (CurseForge sync may restore)` = as `gate`,
and the CurseForge app's addon sync (its SavedVariables backup), when it is
on, may write its own copy over the file (Timing rules; added 2026-11-29,
M22-26).

**Tier column** (ADR-0023): `A` reading it or writing it as intended is
ordinary addon-user behaviour. `B` works, unsupported by Blizzard, can be
reset by a patch. Nothing in tier `C` appears in this table because the Lab
does not do it.

**What and Notes columns (M16-17, 2026-11-09):** *What* is the player's
text: `wowlab explain`, `tree --explain` and the Explorer print it, so it
names no ticket, decision, invariant, doc or module, and says what is unknown
in a player's terms with at most one **[verify]** (shown to a player as "(not
yet confirmed)"). *Notes* is the spec's: evidence, dates, open questions and
pointers. It is rendered here and carried in `--json`, never in text output.
*Written by* is shown to players too; "Battle.net app" is Blizzard's
launcher and updater (until 2026-11-09 these tables said "Agent", the
Battle.net agent process that does its installing and patching).

**[verify]** marks a claim no real capture has confirmed yet. It is resolved
when a capture with a provenance row in `lab/core/tests/fixtures/README.md`
confirms or corrects it; the row then gets a dated amendment (see
`.claude/rules/docs.md`). It stays until then.

**Where the tables come from (M10-06, 2026-09-22):** the two tables below are
generated from `lab/core/src/wowlab_core/filemap.toml`, which is also what
`classify()` reads; that file carries each row's match patterns as well.
Edit the TOML and run `uv run python scripts/gen_file_map.py --write`; never
edit the rows between the `filemap:begin` / `filemap:end` markers by hand.
`lab/core/tests/test_filemap.py` fails when the doc and the data drift.
Prose outside the markers is written by hand.

**Where the map is thin (M13-22, 2026-10-16):** `wowlab filemap gaps` walks
an install (the root and every flavor folder, read only, links never
followed, bounded). It lists every path no row below matches, and every
path only a catch-all row matches (`catch_all = true` in `filemap.toml`:
`Cache/` and `Logs/` leftovers, "not described here yet"). Both are grouped
by the parent folder's row and the path's own name, so one unknown file in
every character folder is one group, and ranked by file count, then bytes.
The install root itself has no row and is not a gap. Folders a row covers
whole (a `…/**` row: `Data/`, each `Interface/AddOns/<Addon>/`, the rest of
`Interface/`) are labelled by that row and not checked inside; the report
lists them as not entered. So an addon zip extracted one folder too deep
(`Interface/AddOns/Foo-main/Foo/Foo.toc`) still reads as an addon, and
stray files under `Interface/` (`Interface/Backup/`) still read as
overrides. A gap is where a new row may belong; the owner decides whether
to add one.

## Install root

<!-- filemap:begin root -->
| Path | What | Notes | Written by / when | Edit | Tier | Module |
|---|---|---|---|---|---|---|
| `.build.info` | Which game versions this install holds, with each one's version and build | Installed products, versions, build keys: a pipe-separated table with `Name!TYPE:n` headers, one row per product | Battle.net app, on install and patch | no | A (read) | `install` |
| `.product.db`, `.patch.result`, `Launcher.db` | Files the Battle.net app keeps for itself about this install; wowlab does not read them | Battle.net app state; not parsed, contents not described here | Battle.net app | no | — | none |
| `Data/config/`, `Data/data/`, `Data/indices/` | The game's data store: build configs, data archives and their indexes. wowlab only reads it; a patch, or Scan and Repair in the Battle.net app, restores it | CASC storage: build/CDN configs, archive blobs (`data.NNN`), index files (`*.idx`). Never edited: out of scope permanently (L7) | Battle.net app; the game streams into it | no | A (read) | `casc` (the build config, `Data/data/*.idx`, and one record's range of a `data.NNN` archive per read, read-only; never `shmem` or `index.lock.0`) |
| `Data/`, anything under it not in the row above | Game data the Battle.net app keeps, shared by every game version installed here; wowlab never changes anything in it | Shared by every flavor. Editing anything under `Data/` is out of scope permanently (LAB_PLAN L7) | Battle.net app; the game streams into it | no | — | none |
| `World of Warcraft Launcher.exe` / `.app` | The game's launcher, which opens the Battle.net app | — | Battle.net app | no | — | none |
| `.DS_Store`, `._*`, `Thumbs.db`, `desktop.ini` (anywhere) | Files your computer's operating system leaves beside the game's files (folder view settings, thumbnail caches, macOS attribute copies); not the game's | `._*` are macOS AppleDouble files on volumes without extended attributes **[verify]**. `layout` lists them apart from everything else | Finder (macOS), File Explorer (Windows) | no | — | none |
<!-- filemap:end root -->

Everything under `Data/` is shared by all flavors. Modifying it is out of
scope permanently (LAB_PLAN L7).

## Flavor folder `<flavor>/`

<!-- filemap:begin flavor -->
| Path | What | Notes | Written by / when | Edit | Tier | Module |
|---|---|---|---|---|---|---|
| `<flavor>/` (the folder itself) | One installed game version: its client, its `WTF/` settings, its `Interface/` addons, caches and logs. The folder's name can change, for example when a beta launches | The name is as found on disk and changes between beta and launch; discovery takes a folder whose name starts and ends with `_` and that holds a regular `.flavor.info` file | Battle.net app | — | — | `install`, `layout` |
| `.flavor.info` | Which game version this folder holds, as the Battle.net app's internal code for it (not the name the app shows) | The flavor's product code; discovery takes a folder as a flavor only when it holds a regular `.flavor.info` | Battle.net app | no | A (read) | `install` |
| `Wow.exe`, `WowClassic.exe`, `World of Warcraft.app`, … | The game itself | `process` matches the name only, to tell whether the client is running | Battle.net app | no | — | `process` (name only) |
| `.wowlab-<32 hex>.tmp` (in any folder under `WTF/`, `Interface/` or `Fonts/`) | Left by a wowlab change that was interrupted (the computer stopped, or wowlab was closed mid-write). The file beside it is either as it was or fully changed, never half-written. The next change wowlab makes to this game version, or `wowlab undo`, removes it | The write gate's temp file (§6.10): bytes written and fsynced beside the target, then renamed over it. A write's temp holds the new bytes; a rollback writes the before bytes back through a temp of its own, so a process killed mid-rollback leaves one holding the old bytes, which the snapshot and the journal's `before` also hold. Its name is journaled before it exists; on entering, the next transaction on this flavor (an undo included) removes the temps the journal names. Only the exact lowercase name matches this row, as only it is ever made or removed; a temp the journal does not name (another store) is left in place. A whole `snap restore` or `profile apply` skips one a snapshot holds, as for any Edit no row (qa:F3, 2026-11-10) | wowlab, while it writes a change | no | — | `guard` (creates and removes it) |
| `WTF/` | This game version's settings and the data addons save | — | The game | — | — | `layout` |
| `WTF/Config.wtf` | Settings saved for this computer (CVars): graphics, sound, language, the last account used. On the Forever launch client, in one test, a change made here with the game closed was kept after the game was started again | Machine-wide CVars, `SET <name> "<value>"` lines. Forever launch client (product `wowf`, 1.60.1.70888, macOS, 2026-11-12, M16-05; LAB_FORMATS §5): an edit made with the client closed (`farclip "8000"` → `"7999"`) survived one login (`synchronizeConfig` read `"1"` at the time; that CVar covers the synced `config-cache.wtf` files, and whether it bears on this file is **[verify]**). One test on one client; when the client reads this file is still open (Timing rules) | The game, on exit and on some setting changes | gate | A | `wtfconfig` |
| `WTF/Account/` | Holds one folder per game account | — | The game | — | — | `layout` |
| `WTF/Account/SavedVariables/` | Not an account folder: the game keeps some of its own saved data here, outside any account | Seen 2026-10-18 on the owner's Forever beta install (directory listing, not captured): the client writes Blizzard SavedVariables here (`Blizzard_GamepadSmartNavigation.lua`, `Blizzard_PTRFeedbackGlue.lua`, `Blizzard_SavedSets.lua`, `Blizzard_SettingsDefinitions_Shared.lua`), each with a `.lua.bak`, at times that do not match the account folder's latest saves; when it writes them and whether it reads them back are **[verify]** | The game | — | — | `layout` |
| `WTF/Account/SavedVariables/<Addon>.lua` | Saved data of the game's own interface, kept outside any account; when the game writes it, and whether it reads it back, is not known yet | Blizzard saved state that belongs to no account (see `WTF/Account/SavedVariables/`); when the client writes it is **[verify]**. The CurseForge app's addon sync (its SavedVariables backup) is another possible writer (M22-26, 2026-11-29, from M22-25's capture, LAB_FORMATS §17: `syncProfile` with `PreferenceEnabled`, `PreferenceAutoSync` and `PreferenceBackupSavedVariables` true; that the backup option is the switch that matters is **[verify]**): the app may write its cloud copy of these files into the install. Which files it writes, and when (at its start, on a schedule, while the client runs, or only when you ask it to), is **[verify]**; an edit made through the gate may be undone by it (Timing rules), and whether it covers this folder at all is **[verify]** | The game; the CurseForge app may also write it, if its addon sync backs up SavedVariables | gate (CurseForge sync may restore) | A | `luadata` |
| `WTF/Account/SavedVariables/<Addon>.lua.bak` | The previous copy of the same file **[verify]** | Believed to be the client's previous write of the file | The game | no | A (read) | `luadata` |
| `WTF/Account/<ACCOUNT>/` | One game account that has logged in on this computer. Its name identifies the account | The `#<n>` suffix numbers the game accounts under one Battle.net account **[verify]**. Folder name identifies the account; scrub in fixtures | The game | — | — | `layout` |
| `WTF/Account/<ACCOUNT>/SavedVariables.lua` | Account-wide saved data of the game's own interface | The CurseForge app's addon sync (its SavedVariables backup) may write this file too, as it may the `<Addon>.lua` files (M22-26, 2026-11-29; see the `WTF/Account/<ACCOUNT>/SavedVariables/<Addon>.lua` row and Timing rules); whether its copy covers this file, which sits outside the `SavedVariables/` folder, is **[verify]** | The game, on logout or `/reload`; the CurseForge app may also write it, if its addon sync backs up SavedVariables | gate (CurseForge sync may restore) | A | `luadata` |
| `WTF/Account/<ACCOUNT>/SavedVariables/`, `…/<Character>/SavedVariables/` | One file per addon that saves data, each with a `.lua.bak` backup; for the whole account or for one character, depending on where the folder sits | Account-wide for an addon's `## SavedVariables:`, per character for its `## SavedVariablesPerCharacter:`. The CurseForge app's addon sync (its SavedVariables backup) may also write the files in it (M22-26, 2026-11-29; see the `<Addon>.lua` rows) | The game | — | — | `layout` |
| `WTF/Account/<ACCOUNT>/SavedVariables/<Addon>.lua` | An addon's saved data for the whole account | Declared by `## SavedVariables:` in the addon's TOC. The lab-addon's `WowLab.lua` here holds the crew book once the player turns it on in game (LAB_PLAN §20); wowlab can edit the crew book, only through the gate: `wowlab crew forget` (one player, or `--all`), `crew rate` and `crew note` (M19-03, 2026-11-19). Besides `WowLabDB`, it holds, once the player types `/wowlab crew on`, other players' names, realms and guilds and the player's ratings and notes (M19-10); and, once `wowlab crew send` has run, `WowLabDeskDB`, the records wowlab writes there through the gate for the addon's tooltip line, keyed by other players' names, which `crew forget` takes a player out of too (M22-04, 2026-11-24). The CurseForge app's addon sync (its SavedVariables backup) is another possible writer (M22-26, 2026-11-29, from M22-25's capture, LAB_FORMATS §17: `syncProfile` with `PreferenceEnabled`, `PreferenceAutoSync` and `PreferenceBackupSavedVariables` true; that the backup option is the switch that matters is **[verify]**): the app may write its cloud copy of these files into the install. Which files it writes, and when (at its start, on a schedule, while the client runs, or only when you ask it to), is **[verify]**; an edit made through the gate may be undone by it (Timing rules). A file no installed addon declares (an orphan, `wowlab sv list --orphans`) can be deleted with `wowlab sv remove-orphans`, through the gate; `wowlab undo` restores it, and the CurseForge app's sync may put it back (M25-41, 2026-12-01) | The game, on logout or `/reload`; the CurseForge app may also write it, if its addon sync backs up SavedVariables | gate (CurseForge sync may restore) | A | `luadata` |
| `…/SavedVariables/<Addon>.lua.bak`, `WTF/Account/<ACCOUNT>/SavedVariables.lua.bak` | A backup the game keeps of the same file, believed to be the copy from the save before; it can be identical to the current file **[verify]** | Previous write of the same file (the Blizzard file's `.bak` **[verify]**). One exception to Edit `no` (M19-03, 2026-11-19): `wowlab crew forget` also removes the player from the lab-addon's account `WowLab.lua.bak`, through the gate, so the name is in neither file; it changes nothing else there, and refuses when it cannot read the file. A second exception (M25-41, 2026-12-01): `wowlab sv remove-orphans` deletes the `.lua.bak` of an orphan (a file no installed addon declares) with its `.lua`, through the gate; `wowlab undo` restores both. The lab-addon's `WowLab.lua.bak` probably holds the crew book too, when it is on (**[verify]**, M19-07). Whether the CurseForge app's addon sync (its SavedVariables backup, `PreferenceBackupSavedVariables`, on in M22-25's capture) writes, restores or reads the `.lua.bak` files is **[verify]** (M22-26, 2026-11-29) | The game | no | A (read) | `luadata` |
| `WTF/Account/<ACCOUNT>/config-cache.wtf` | Settings saved for this account (CVars). On the Forever launch client, in one test, a change made here with the game closed was kept at the next login, with `synchronizeConfig` on (on by default there) | Account-scoped CVars. Forever launch client (1.60.1.70888, macOS, 2026-11-12, M16-05; LAB_FORMATS §5): an edit made with the client closed (`showTargetOfTarget "1"` → `"0"`) survived one login with `synchronizeConfig` at its default, `"1"`; at logout the client removed the line instead of writing `"0"` (why is **[verify]**). Sync off was not tested, and the server may still replace the file at login in cases not tested (Timing rules) | The game | gate (server may replace) | A | `wtfconfig` |
| `WTF/Account/<ACCOUNT>/bindings-cache.wtf` | Your key bindings for this account | The server may replace the file at login (Timing rules) | The game | gate (server may replace) | A | `wtfconfig` |
| `WTF/Account/<ACCOUNT>/macros-cache.txt` | Your account-wide macros (the General macros tab) | The server may replace the file at login (Timing rules) | The game | gate (server may replace) | A | `wtfconfig` |
| `WTF/Account/<ACCOUNT>/edit-mode-cache-account.txt` | Your Edit Mode HUD layouts for this account | One line of space-separated tokens ending in a NUL byte; layout names are typed by the owner and length-prefixed; server may replace (Timing rules) | The game | gate (server may replace) | A | none in Wave 1 (kept by `snapshot`) |
| `WTF/Account/<ACCOUNT>/chat-frontend-cache.txt` | A game file whose purpose wowlab does not know yet | Unknown; 0 bytes on the Forever beta (2026-09-22) **[verify]** | The game | gate (server may replace) | A | none (kept by `snapshot`; empty kept as empty) |
| `WTF/Account/<ACCOUNT>/flagged-cache-account.txt`, `…/<Character>/flagged-cache-character.txt` | A small game file whose purpose wowlab does not know yet | Unknown; on the Forever beta exactly `2` then a NUL **[verify purpose]** | The game | gate (server may replace) | A | none (kept by `snapshot`) |
| `WTF/Account/<ACCOUNT>/tts-cache-account.txt`, `…/<Character>/tts-cache-character.txt` | Text-to-speech settings **[verify]** | Mixed LF and CRLF within the file | The game | gate (server may replace) | A | none (kept by `snapshot`) |
| `WTF/Account/<ACCOUNT>/character-list-order.txt` | The order of your characters on the character select screen **[verify]** | On the Forever launch client (1.60.1.70888, 2026-11-12) its lines hold a character GUID without the `Player-` prefix (`<realm-id>-<hex>`); the capture tool rewrites it to a bare pseudonym (M16-126), as in fixture `macos-70888/` | The game | gate | A | none (kept by `snapshot`) |
| `…/<Character>/edit-mode-cache-character.txt` | This character's Edit Mode HUD layouts | Same encoding as the account file | The game | gate (server may replace) | A | none (kept by `snapshot`) |
| `…/<Character>/click-bindings-cache.txt` | This character's Click Casting bindings on unit frames | LF, ends `END` | The game | gate (server may replace) | A | none (kept by `snapshot`) |
| `WTF/Account/<ACCOUNT>/edit-mode-cache-account.old` | The previous copy of this account's Edit Mode layouts | Previous write of `edit-mode-cache-account.txt` | The game | no | A (read) | none (kept by `snapshot`) |
| `WTF/Account/<ACCOUNT>/<Realm>/` | One realm where a character of this account has logged in on this computer, named after the realm. It stays behind when the character moves | Stays after the character moves (GLOSSARY) or is deleted **[verify]**. On the Forever beta it holds only the `<First>/` folders described in the rows below | The game | — | — | `layout` |
| `WTF/Account/<ACCOUNT>/<digits>/` | A folder named by a number that holds character folders; probably the realm's number **[verify]** | Forever beta (2026-09-22): a digits-only folder holding the `<First>-<Second>/` character folders; probably the realm's numeric id **[verify]** (the scrubbed fixtures give it a pseudonym). Not a realm name | The game | — | — | `layout` |
| `WTF/Account/<ACCOUNT>/<Realm>/<Character>/` | One character's folder on this computer. It stays behind after the character is renamed or transferred. On some installs it holds only the addon list, and characters who share a first name may share it **[verify]** | Created at its first login on this machine **[verify]** and left behind by a rename or transfer (and by deletion **[verify]**). On the Forever beta a `<Realm>/<First>/` twin of a `<digits>/<First>-<Second>/` folder, holding only `AddOns.txt` (on 70009 the `<digits>/<First>-<Second>/` folder may hold its own `AddOns.txt` as well); which realm name pairs with which digits folder is **[verify]**; one such folder can stand for several `<First>-<Second>` characters **[verify]** | The game | — | — | `layout` |
| `WTF/Account/<ACCOUNT>/<digits>/<First>-<Second>/` | One character's folder, named by its first and second name joined by a hyphen. Holds that character's settings and saved data | Forever (2026-09-22): the second name is not a realm. The 2026-09-22 listing (up to 1.60.1.69977) showed no `AddOns.txt` here; on 1.60.1.70009 (M11-03, 2026-09-28, staged capture, not committed) it holds an `AddOns.txt` as well as the one in the `<Realm>/<First>/` twin. What makes the client write it here, whether the two lists can differ, and which one the client reads are **[verify]** | The game | — | — | `layout` |
| `WTF/Account/<ACCOUNT>/<Realm>/<Character>/SavedVariables/<Addon>.lua` | An addon's saved data for this character | Declared by `## SavedVariablesPerCharacter:` in the addon's TOC. The CurseForge app's addon sync (its SavedVariables backup) is another possible writer (M22-26, 2026-11-29, from M22-25's capture, LAB_FORMATS §17: `syncProfile` with `PreferenceEnabled`, `PreferenceAutoSync` and `PreferenceBackupSavedVariables` true; that the backup option is the switch that matters is **[verify]**): the app may write its cloud copy of these files into the install. Which files it writes, and when (at its start, on a schedule, while the client runs, or only when you ask it to), is **[verify]**; an edit made through the gate may be undone by it (Timing rules). A file no installed addon declares (an orphan, `wowlab sv list --orphans`) can be deleted with `wowlab sv remove-orphans`, through the gate; `wowlab undo` restores it, and the CurseForge app's sync may put it back (M25-41, 2026-12-01) | The game, on logout or `/reload`; the CurseForge app may also write it, if its addon sync backs up SavedVariables | gate (CurseForge sync may restore) | A | `luadata` |
| `…/<Character>/config-cache.wtf`, `bindings-cache.wtf`, `macros-cache.txt` | This character's settings (CVars), key bindings and macros. The key bindings file is there when the character uses its own key bindings; whether it is removed when that is turned off is **[verify]**. On the Forever launch client, in one test, key bindings and macros changed here with the game closed were kept after the next login | `bindings-cache.wtf` exists when character-specific key bindings are on; whether it is removed when they are turned off is **[verify]** (Forever launch client, 1.60.1.70888, macOS, 2026-11-12, M16-05; LAB_FORMATS §6; the account file was 0 bytes; fixture `macos-70888/`). On that client an edit to the character `bindings-cache.wtf` made with the client closed survived login with `synchronizeBindings` on (`"1"`, the default; the file was not rewritten at logout) and off (`"0"`; rewritten unchanged at logout). Two edits to the character `macros-cache.txt` made with the client closed, each kept at its login; the client rewrote the file at logout; `synchronizeMacros` does not answer `GetCVar` there (LAB_FORMATS §7). The character `config-cache.wtf` was not tested, nor a binding changed in game on another machine with sync on: the server may still replace these files at login in cases not tested (Timing rules) | The game | gate (server may replace) | A | `wtfconfig` |
| `…/<Character>/AddOns.txt` | Which addons are turned on for this character, or for every character sharing this folder. Some installs hold two copies of it, and wowlab cannot tell which one the game reads | On the Forever beta a copy sits in the `<Realm>/<First>/` folder, which is named by first name only, so characters that share a first name may share that copy **[verify]**; on 1.60.1.70009 the `<digits>/<First>-<Second>/` folder holds one too (M11-03, not committed). Which of the two the client reads is **[verify]**, so neither is "the" list | The game | gate | A | `layout`, `wtfconfig` |
| `…/<Character>/layout-local.txt` | Old-style interface panel positions; on the one install wowlab has seen, an empty stub | On the Forever beta (2026-09-22) a stub, `Version: 1` and nothing else | The game | gate | A | none (kept by `snapshot`) |
| `…/<Character>/chat-cache.txt` | This character's chat windows and channels | — | The game | gate (server may replace) | A | none (kept by `snapshot`) |
| `Interface/` | Your addons, and any files that replace the game's interface art | Addons and loose-file overrides (the rows below) | You, or an addon manager | — | — | `layout` |
| `Interface/AddOns/` | One folder per installed addon | — | You, or an addon manager | — | — | `layout` |
| `Interface/AddOns/…`, any part of the path ending, in any letter case, in `.exe`, `.dll`, `.dylib`, `.so` (or `.so.<n>`, as in `libfoo.so.1`), `.scr`, `.com`, `.bat`, `.cmd`, `.ps1`, `.sh`, `.command`, `.app`, `.bundle`, `.plugin`, `.framework`, `.vbs`, `.js`, `.wsf`, `.hta`, `.msi`, `.lnk`, `.cpl` or `.jar` | A program, script, shortcut or app in the addons folder, or a file inside one. The game does not run these, so one here usually came with an addon's download or was left behind; if you did not expect it, find out where it came from | A program, script, shortcut, shared library or app bundle, or a file inside one (or inside a folder named like one). The game loads only what an addon's TOC lists (Lua and XML) and the media those files use **[verify]**. wowlab never writes, restores or deletes an executable: changing executables is permanently out of its scope (LAB_PLAN L7) | You, or an addon manager | no | A (read) | none (kept by `snapshot` and `profile save`; never restored) |
| `Interface/AddOns/<Addon>/` | An addon you installed: its `.toc`, Lua, XML and media | Third-party addon. `wowlab addons install` and `addons update` replace its files with a release archive's, through the gate, after showing the plan; `wowlab undo` puts the old files back (M25-25, 2026-12-07) | You, or an addon manager | gate | A | `layout`, `toc` |
| `Interface/AddOns/Blizzard_*` | A folder named like one of the game's own addons. The game loads its own addons from its data, not from here, so this one was most likely copied in **[verify]** | The client loads its own addons from game data, not from here **[verify]**; an interface export writes under `BlizzardInterfaceCode/` instead **[verify]**; who writes it is **[verify]** | You (copied in, most likely) | no | A (read) | `layout` (flagged) |
| `BlizzardInterfaceCode/`, `BlizzardInterfaceArt/` | A copy of the game's interface code or art, for reading, made by the `ExportInterfaceFiles code` or `ExportInterfaceFiles art` console command | Blizzard's Lua/XML and UI textures. Written inside the flavor folder **[verify]** | The game, on a console command | no | A (read) | `layout` (flagged) |
| `Interface/<anything outside AddOns>` | Files that replace the game's own interface textures. Only textures the game has can be replaced; sound and model overrides no longer work | Loose-file overrides of base-game UI textures. Sound overrides and world/model overrides no longer work in modern clients | You | gate | B | `layout` (flagged) |
| `Fonts/` | Fonts that replace the game's: `FRIZQT__.TTF` (main interface), `ARIALN.TTF` (chat, numbers), `skurri.ttf` (combat text), `MORPHEUS.ttf` (headers), plus versions for other languages | Font overrides | You | gate | B | `layout` |
| `Cache/ADB/<locale>/DBCache.bin` | Game-table rows the server sent: fixes, and rows for items the game showed | Rows the server sent over the shipped DB2 tables, at login or when the game first needed one; wowlab reads its item and talent rows, never a key | The game | no | A (read) | `hotfix` (read-only; only the Item, ItemSparse and TraitNodeEntry records are kept, laid over the game tables of the same build by `gamedata`) |
| `Cache/WDB/<locale>/*.wdb` | What the server told the game about creatures, items, quests and more, kept so it need not ask again | Cached server responses | The game | no | A (read, later wave) | none |
| `Cache/`, anything under it not in the two rows above | Other game caches; wowlab does not describe what they hold yet. The game rebuilds them, and deleting them is a common troubleshooting step **[verify]** | What they hold is not described here yet **[verify]**. The client rebuilds it; deleting it is ordinary troubleshooting **[verify]** | The game | no | — | none |
| `Logs/WoWCombatLog*.txt` | The combat log, written while `/combatlog` is on, or while an addon such as the lab-addon has turned it on | Written in batches, not line by line | The game, in batches | no | A (read) | `combatlog` |
| `Logs/*.log` (`Client.log`, `gx.log`, `Sound.log`, `FrameXML.log`, `taint.log` when enabled) | The game's diagnostic logs | — | The game | no | A (read) | none |
| `Logs/`, anything under it not in the two rows above | Other game logs; wowlab does not describe them yet | Other client logs; not described here yet **[verify]** | The game | no | — | none |
| `Screenshots/` | Your screenshots (`WoWScrnShot_MMDDYY_HHMMSS.jpg`, or `.tga` or `.png` depending on a setting) | The format follows a CVar | The game, when you take a screenshot (Print Screen by default) | n/a | A | `layout` |
| `Errors/` | Reports the game writes here when it stops abnormally. The two captured so far are of the game being stopped while marked as hung (`SIGTERM [HANG]`). A report names the folder the game runs from, which can hold your computer's login name, so take care where you share one | Named `<YYYY-MM-DD>_<HH.MM.SS>_Crash_<pid>.txt` (Forever on macOS, seen 2026-11-20; corrected 2026-12-07 from the `_Error_` noted on 2026-09-28). The two real reports captured name no character, account, BattleTag, guild or addon, only the client's path, the exception and the process and thread ids (docs/LAB_FORMATS.md §19). Other files here are listed, not read. Whether every real crash writes a file here, and whether macOS keeps its own report (e.g. `~/Library/Logs/DiagnosticReports/`), is **[verify]**; what a report of another kind holds is **[verify]**. The capture tool takes one only when `--crash` names it, refuses any line outside the shape above, and rewrites the home folder on its `App:` line | The game | no | A (read) | `crashreport` |
| `Utils/`, `*.dll`, `*.dylib` | Programs and libraries the game uses | Client support binaries | Battle.net app | no | — | none |
<!-- filemap:end flavor -->

Seen on the owner's install but not captured, no row yet: `cache.md5` and
`*.old` next to cache files (handoff M10-03). Expected but not yet seen, no
row **[verify]**: a per-character `SavedVariables.lua`, `WTF/SavedVariables/`
(`## SavedVariablesMachine`), Battle.net helpers. All of these are reported
as unclassified. (Added 2026-09-22, M10-06.)

## Timing rules every tool must respect

- SavedVariables are written on logout, on `/reload`, and on clean exit. A
  crash writes nothing. While the client runs, the files on disk describe
  the previous session.
- The client reads SavedVariables, `Config.wtf`, binds and macros at login or
  `/reload` and overwrites them on the next write. Editing them while the
  client runs is lost work; that is one reason `guard` refuses.
  *Amended 2026-11-11 (M16-97 domain review):* when `Config.wtf` is read is
  **[verify]**. This line says at login or `/reload`; `profiles.LOGIN_NOTE`
  says the client reads it when it starts, which fits graphics, language and
  the last account used being set before any login. (Since M16-103,
  2026-11-11: `profiles.LOGIN_NOTE_CONFIG`, `profiles.LOGIN_NOTE_BOTH`,
  `cli._RESTART` and `cli._RESTART_RELOGIN` carry the `Config.wtf`
  sentence; `profiles.LOGIN_NOTE` and `cli._RELOGIN` are the
  `*-cache`-only notes.) No capture settles it
  yet, so player-facing text should not state either timing for it as fact;
  "restart the client so it reads it again" is safe under both, since a
  start always comes before a login (logging out and back in may not be
  enough, and the client may save over the file on exit). M16-97 (#468,
  merged 2026-11-11) reworded `profiles.LOGIN_NOTE` and `cli._RELOGIN` to
  tie the read to the next start of the client.
- **The CurseForge app's addon sync, its SavedVariables backup (2026-11-29,
  M22-26, from M22-25's capture; `docs/LAB_FORMATS.md` §17).** From its
  setting names, the app can keep a cloud copy of a game folder's
  SavedVariables **[verify]**: its `AddonGameInstance.json` carries a
  `syncProfile` per game folder, and in the owner's capture
  `PreferenceEnabled`, `PreferenceAutoSync` and
  `PreferenceBackupSavedVariables` are all `true` (that the backup option is
  the switch that matters is **[verify]**). Nothing in the capture shows a
  backup having been made: its `SavedVariablesProfile` has
  `currentFingerprint` `0` and an empty `cachedScans`, and `LastSyncDate`
  (2026-11-08T20:55:35Z) is six minutes after the game folder was added
  (`installDate` 2026-11-08T20:49:45Z) and fifteen days before
  `AddonGameInstance.json` was last written (2026-11-23). If the app restores from that copy, it is
  another writer of the addons' `WTF/Account/<ACCOUNT>/SavedVariables/*.lua`
  and `…/<Character>/SavedVariables/*.lua`, besides the game, so an edit made
  through the gate, with the client closed, can still be written over by it.
  The rows of the SavedVariables files wowlab can edit say so (Edit
  `gate (CurseForge sync may restore)`, and *Written by*): those two, the
  account's `SavedVariables.lua` and the game's own
  `WTF/Account/SavedVariables/*.lua`, whose coverage by the backup is
  **[verify]** for the last two. What it writes and when (at its own start,
  on a schedule, while the client runs, or only when the player asks it to),
  whether it also covers the `.lua.bak` files, and whether the backup
  setting alone, with the sync off, ever writes into the install, are all
  **[verify]**: no capture has shown the app writing into an install. The
  game folder's `preferenceDeleteSavedVariables` (`false` in the capture)
  suggests the app can also delete an addon's SavedVariables, presumably
  when it removes the addon **[verify]**. wowlab does not read the setting,
  so these rows name the app for every player, whether or not it is
  installed.
- On Windows the client can hold files open; a read can fail with a sharing
  violation. Readers retry briefly and then report, they do not loop.
- Macros and binds may be synced server-side depending on the
  `synchronizeBindings` / `synchronizeMacros` / `synchronizeConfig` CVars; a
  local edit can be overwritten from the server at login when sync is on.
  `wowlab doctor` reports these CVars. The Forever beta capture (2026-09-22)
  writes none of them: absent means the client default, reported as "not set
  (client default)", never "off"; the default itself is **[verify]**. The
  server may replace any `*-cache*` file at login (edit-mode layouts and
  click bindings are believed to follow the account on retail); which ones,
  and under which setting, is **[verify]**, so every `*-cache*` row above
  carries that caveat. A `cache.md5` next to the cache files may be a factor
  in what the client decides to replace **[verify]**.
  *Amended 2026-11-12 (M16-125, from M16-05; `docs/LAB_FORMATS.md` §5–§7):*
  on the Forever launch client (1.60.1.70888, macOS) the defaults are
  observed: with no line in any file, `synchronizeBindings` and
  `synchronizeConfig` read `"1"`, and `synchronizeMacros` does not answer
  `GetCVar` there. Offline edits kept at login there, in one test each: the
  character `bindings-cache.wtf` (sync on and off), the character
  `macros-cache.txt` (two edits, each kept at its login), the account
  `config-cache.wtf` (one login, `synchronizeConfig` on) and `Config.wtf`
  (one start of the game; whether `synchronizeConfig` bears on it is
  **[verify]**). Whether the character `bindings-cache.wtf` is removed when
  character-specific key bindings are turned off is **[verify]**. Not tested: the account
  `bindings-cache.wtf` and `macros-cache.txt`, the character
  `config-cache.wtf`, and a change made in game on another machine with sync
  on. The Edit column keeps "server may replace" on every `*-cache*` row.
- **Folder shape under `WTF/Account/<ACCOUNT>/` on the Forever beta
  (2026-09-22, observed; the name rule confirmed by the owner):**
  `<ACCOUNT>/<digits>/<First>-<Second>/`. Forever characters have a first
  and a second name, both chosen by the player, and the folder joins them
  with a hyphen (character names cannot contain one, **[verify]**). The digits folder is
  probably the numeric id of the realm **[verify]** (the scrubbed fixtures
  give digits folders a pseudonym, so they cannot show it): every character in it also
  has a retail-style twin `<ACCOUNT>/<Realm>/<First>/` under one realm
  display name, holding only `AddOns.txt` (**[verify]** the id). Everything
  else per character — config, bindings, click bindings, macros, chat,
  edit-mode, flagged and text-to-speech caches, `SavedVariables/` — lives in
  the `<First>-<Second>` folder (owner's directory listing). `layout` must
  handle both shapes and must not read the second name as a realm. The same
  first name recurs with different second names in the owner's listing.
  On 1.60.1.70009 (M11-03, 2026-09-28) the `<First>-<Second>` folder holds
  an `AddOns.txt` as well (staged capture, not committed, **[verify]**);
  `layout` must expect `AddOns.txt` in either folder or both.
- **Which folders under `WTF/Account/` are accounts (2026-10-18, M13-50):**
  `layout` takes a folder as an account when its name has the `<digits>#<n>`
  shape of a current client's account folder, or when it holds a realm or
  digits folder with a character folder inside (an account folder under an
  old account name). Any other folder is reported as not taken as an
  account, and the files below it belong to no account.
  `WTF/Account/SavedVariables/` is one such folder, and the client writes it
  itself (row above).
- A patch can reset `Interface/` overrides' effect and can change any format
  here. `snapshot` manifests record the flavor version so a diff across a
  patch says so.

## Useful console and slash commands (run by the owner, not by the Lab)

| Command | Where | Effect |
|---|---|---|
| `ExportInterfaceFiles code` / `art` | Login-screen console (launch with `-console`, press `` ` ``) | Dumps Blizzard UI source / art inside or next to the flavor folder **[verify]** |
| `/reload` | In game | Flushes SavedVariables, reloads the UI |
| `/combatlog` | In game | Toggles combat logging |
| `/console <cvar> <value>` | In game | Sets a CVar |
| `/api` , `/fstack`, `/etrace`, `/tinspect` | In game | API browser, frame stack, event trace, table inspector |
| `/dump <expr>` | In game | Prints a Lua value |
