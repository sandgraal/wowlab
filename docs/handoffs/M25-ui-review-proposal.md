# M25 proposal: the UI review of 2026-12-01

The owner reviewed `wowlab ui` on v0.6.0 and asked for a rework of every page,
plus a list of what was discussed and never built. This is the conductor's
proposal. Nothing here is a ticket until the owner picks it; tickets go into
`docs/BACKLOG.md` as M25-nn once picked (ADR-0024).

The UI is one page (`ui/templates/page.html`, `page.js`, `page.css`) drawing
the `--json` output of CLI commands, so most items below are template work
on data that already exists. Items marked **ADR** need an owner decision
first; they are listed together at the end.

## What is causing the problems you saw

- **Doubled class icon.** Not a rendering bug. Each card draws a class tile
  and a spec tile (`page.js` `artTiles`, `ART_PAGE`). On Forever each class
  has one spec, and that spec's icon *is* the class icon
  (`art_install.toml:51-56`), so you get the same picture twice.
- **Icons "stuck randomly" on the hero.** The hero places five slots (crest,
  logo, race, class, spec) as a flex row along the bottom of the art,
  sized by width (`page.css:986-1001`). They are laid out on their own,
  not composed with the picture, which is why they look placed at random.
- **"Splat of words".** Crew rows, the Addons patch-day list and the Live
  recap are text: the class shows as a token, and the Live page draws the
  text lines (`cli/_cmd_live.py:241`) although `--json` carries the match
  structured (without class, race or record per opponent).
- **Install addon.** The button only pre-fills `addon install` in the
  Commands tab and sends you there.

## Page by page

### All characters
1. Remove the hub table under the cards (`drawHub`).
2. One icon per meaning: class, race and faction, never the spec tile
   when it resolves to the class icon's file (compare file ids, not names,
   so a flavor with real specs still shows them).
3. "About this data" becomes a short "Where this comes from" list:
   source, last read, and the file's path, with no repeated prose.
4. Install the addon in place: a dialog that finds the install itself,
   shows what it will copy and where, asks only what it can't know (which
   flavor if more than one; "WoW is running, close it first"), then runs
   the plan and confirm in the dialog. Same guard path as today.

### Character
1. **Art direction.** The hero becomes one composed banner: your pinned or
   chosen art full-bleed, a single crest/class mark in a fixed frame, name
   and level on a readable band. No floating tiles. Pins come first, so
   your own images lead. Add "Use my image": drop a file, it goes into the
   art store (user data dir, never the install) and is pinned.
2. **Links.** One row of site buttons, each with the site's icon and a
   tooltip, grouped: Profiles (Armory, Raider.IO, ForeverTwinking, Journey
   Companion), Tools (Wowhead dressing, Purist, WoWSims, talents). Your
   saved links move into an "Edit links" menu. Site icons are vendored
   small images (**ADR** item A5).
3. **Paperdoll.** Gear around the character as in game: slots in the
   left, right and bottom columns, each slot the item icon with a quality
   border, hover for the tooltip, the character render or art in the
   middle. Data exists (`char gear --json`: slot, icon, quality, ilvl,
   enchant, gems).
4. **Twink gaps on the paperdoll.** "Show the gaps" lights the slots that
   have a better bracket item. Click a slot: a side panel lists the
   suggestions ranked, each with icon, stats against what you wear, where
   it drops or who sells it, required level, and its Wowhead/Planner
   links. Uses `char twink` data.
5. **Progress and What changed.** One timeline: level and item level as a
   line, changes as markers on it (new item with its icon, profession
   jumps, level-ups). Click a marker to see that save's diff.
6. **Professions.** Compact chips: profession icon, name, `133/150`. No
   bars.
7. **Action bar.** Removed (Keybinds owns it).
8. **Blizzard profile.** Its only unique data is the armory's view: a
   portrait, and gear as Blizzard last saw it. Proposal: drop the section;
   use the portrait in the banner when you have one, and show a single
   line "Armory differs from your files: 2 slots" only when it does.
9. **About this data.** Same as the roster: a short source list, no
   repetition.
10. **What else on this page.** A "Today" strip (rested XP, bags almost
    full, profession next skill-up target), notes on the character, and a
    "Back up this character" button (profiles already do the copy).

### Crew
1. Landing becomes two cards, **Enemies** and **Friends**, each with
   counts and the top five (most met), plus your Nemesis and Rivals.
2. Click either to open its list: portrait where one is saved, class and
   race icons from install art (already decoded), name, guild, record
   ("4 fights, 1-3"), last seen. Row actions: mark Nemesis, Kill on sight,
   rate, note, look up (Armory, Raider.IO).
3. Scale: default view shows people met 2+ times or rated or noted; a
   "Seen once (1,284)" row expands the rest. Search, sort and filters
   (class, guild, bracket, last seen). Paged, so thousands stay usable.
4. Portraits for strangers need a Blizzard profile fetch per person
   (ADR-0040 (2), on click). Proposal: a "Fetch portraits for this page"
   button, never automatic.

### Practice
Today it summarises one combat-log segment. To make it worth opening:
1. **Compare attempts.** Pick two segments (or your best on a dummy) and
   see casts, GCD gaps and cooldown drift side by side.
2. **Gaps on a timeline.** A strip per segment with idle GCDs marked, so
   you see *where* you lost time.
3. **Trends.** Same numbers across sessions: is GCD use going up?
4. **Goals.** "Keep Corruption up 95%": the page grades each segment.
5. **From PvP.** Open a battleground segment from Live and see what you
   cast and what killed you.

### Addons: towards a full addon manager
1. **Layout.** A table of addons: icon, name, version, source (CurseForge,
   WowUp, GitHub, unknown), status chip (OK, out of date, error, made for
   another version), size, last changed. Issues as cards with a "Fix"
   button.
2. **Backup and restore.** Per addon and all at once, code plus its
   SavedVariables, through profiles (the copy already exists). Undo of
   any change.
3. **Resolve issues in the UI.** Each issue gets its fix action:
   "disable" (per-character AddOns.txt), "remove orphan SavedVariables",
   "install missing dependency", "mark for this version" — all through
   guard with plan and confirm.
4. **Errors.** The lab-addon records Lua errors and their stack in its
   SavedVariables (the addon API's error handler, not memory reads);
   the page groups them per addon with the file and line. Also parse the
   client's `Errors/` crash files (idea crash-forensics).
5. **Resource use.** The lab-addon samples the game's own per-addon memory
   and CPU counters (`GetAddOnMemoryUsage`, `GetAddOnCPUUsage`, the latter
   only with the `scriptProfile` CVar on) and saves them; the page ranks
   the heavy ones.
6. **Suspicious or poorly coded.** A static scan of each addon's files,
   reading only: `loadstring`/`RunScript`, obfuscated or very long lines,
   hidden frames sending addon messages, global namespace pollution,
   deprecated API for this build, timers firing every frame. Flags, not
   verdicts.
7. **Update when the author is slow.** **ADR** (A1): needs network fetch
   from addon hosts.
8. **Fix addon errors.** **ADR** (A2): writing into another author's
   addon code.

### Keybinds and macros
1. **Own tab**, not the reused character view: a keyboard map showing
   every key coloured by what's on it, with modifiers as layers; click a
   key to rebind.
2. **Editing offline.** Bind, unbind, swap; create and edit macros. Writes
   go through guard (LAB_PLAN §16.5 F2 bindings writer, persistence already
   proven) with plan and confirm, and refuse while WoW runs.
3. **Bad placements.** The existing `binds coach` rules in the UI: core
   abilities on hard reaches, duplicates, important spells unbound,
   conflicts with movement keys, modifier overload.
4. **AI suggestions.** The Coach (M22-13, deferred) scoped to binds and
   macros: it reads your spells, binds and macros, proposes changes as a
   proposal file, and the validator refuses `/run`, `/script` and
   `/console` lines (F3). You accept per item. **ADR** item A3 confirms
   reviving it.
5. **More:** copy a layout from one character to another, a per-spec
   preset, a printable cheat sheet, and "unused macros" cleanup.

### Live
1. **Structured match card.** Score, map art, result, duration; your
   kills and deaths; each opponent as a row with class icon, record
   against you, and a Nemesis badge. The match is in `live recap --json`
   already; class, race and record come from joining the crew book.
2. **Links.** Each opponent links to their Crew entry (and from there to
   Armory). Armory links only appear when the realm is known.
3. **Session strip.** Matches this session, win rate, honor, and "new
   nemesis" moments.
4. **Motion.** The card animates in after a match; the page keeps a
   ticker of the last few events between matches.

## Discussed and not built

Open tickets:
- **M16-46** bar-addon binds in the keybind views (waits on your
  `GetBinding` check).
- **M22-13** Coach in the UI (deferred by you on 2026-11-29).
- **M22-17** "Open in WoWSims" without pasting (waits on your oracle).
- **M22-19** share-string decoders (waits on real export strings).
- Owner checks: **M19-07** crew book in game, **M20-06**/**M24-O1** one
  battleground, **M21-O2** link clicks, **M22-O1** batched in-game check.
- Reviews: **M16-47**, **M20-10**.
- **M16-32/M16-33** README first screen and announcement (on hold: private
  for now).

Accepted, not built:
- **ADR-0032** `char advise` packet and the proposal validator (F3), and
  the bindings writer (F2). Keybinds item 2 and 4 build these.
- **ADR-0034** the 3D character viewer (three.js). `charmodel.py` and
  `gltf.py` can already build the model; the page never shows it. This
  would be the paperdoll's centre.

Deferred Wave 3: talents model, CLI and loadout decoder (M12-05 to 08),
the alt dashboard (M12-10).

Follow-ups from M21 to M24 reviews: macro check gives up on subtyped slots
(your file has five), the `ActionSlot` character-macro check, the capture
tool's per-file GUID numbering, no spellbook view, M23 art picks waiting on
your review, and a few wording fixes.

Ideas menu items close to this review: addon-manager, crash-forensics,
addon-audit, keybind-coach apply, macro-doctor proposals, wow-as-code.

## Decisions needed from the owner

- **A1 Addon updates from the internet.** Amend ADR-0019 to allow fetches
  from addon hosts on a click: GitHub releases first (no key), Wago and
  CurseForge with your own key. Downloads land in the user data dir, are
  shown and diffed, then installed through guard with a snapshot. No
  auto-update, no timer.
- **A2 Editing other authors' addon code.** Allow a patch to a third-party
  addon's Lua file through guard: shown as a diff, snapshotted, undoable,
  and marked "patched locally" so an update can warn before replacing it.
  wowlab never runs the Lua (L3 stands).
- **A3 Revive the Coach** (M22-13) for binds and macros first, through the
  local Claude Code CLI as amended.
- **A4 Drop the Blizzard profile section** as proposed in Character 8.
- **A5 Vendor site icons** (small favicons for Armory, Raider.IO, Wowhead
  and the rest) as data in the package, like the fonts under ADR-0035.

### Owner answers, 2026-12-01

- A1: GitHub, Wago and CurseForge all in the first set (Wago and
  CurseForge with the owner's own keys). Needs a new ADR, `Proposed` until
  the owner accepts it.
- A2: allow guarded patches to third-party addon files, as an approved
  diff, snapshotted, undoable, marked "patched locally". New ADR.
- A3: revive the Coach (M22-13) for binds and macros first, on top of the
  bindings writer and the proposal validator.
- Start with M25a, the look.
- A4 and A5 not asked; proceed as proposed unless the owner objects.
- The owner then accepted the ADRs ("i accept all adrs"): A1 is ADR-0043
  and A2 is ADR-0044, both Accepted. A5 is ADR-0045, accepted
  separately ("Accept ADR-0045"), and its revised text by "A5 yes do it".
  The owner confirmed all five in session: "A1 yes do it. A2 yes allow it.
  A3 yes revive it. A4 yes drop it. A5 yes do it". ADR-0046 (the upload
  route for "Use my image") is Proposed. The first part's tickets are M25-01 to
  M25-11 in `docs/BACKLOG.md`.

## Suggested order

1. M25a, the look (template work, one reviewer each): roster fixes,
   character banner and links, paperdoll, professions, remove action bar,
   Crew lists, Live card.
2. M25b, Twink gap panel on the paperdoll, Progress timeline, Practice
   compare.
3. M25c, Keybinds tab and bindings/macro writer (F2, F3), then the Coach.
4. M25d, Addon manager: layout, backup/restore, fix buttons, error and
   resource capture in the lab-addon, static scan; then A1/A2 if accepted.

## Filed 2026-12-01

After the owner asked to "address the open and accepted discussed but not
built tickets", "and deferred and follow up", every item in "Discussed and
not built" above is now a ticket or a named carry in `docs/BACKLOG.md`,
"M25, later parts": character depth (M25-12 to M25-16, including the
ADR-0034 viewer), keybinds, macros and the Coach (M25-17T to M25-20 and
M22-13 revived), the addon manager (M25-21 to M25-26, with ADR-0047
Proposed for error and resource records), deferred and follow-ups
(M25-27 to M25-31), one batched owner session (M25-O1) and the wave review
(M25-32).

Later the same day the owner accepted ADR-0046, ADR-0047 and ADR-0048
("i accept ADR-0046, ADR-0047 and ADR-0048"), and picked eight ideas from
the menu (M25-33 to M25-40). ADR-0049 (lab-mcp) is Proposed and gates
M25-40.
