# M22 review

Written by the conductor on 2026-11-30 from the M22-14 wave review (code-reviewer, read-only, at `origin/main` 0b73e23f), under ADR-0024. M22-13 (Coach) is deferred by the owner and is not part of this wave.

**Verdict: close with follow-ups.** Every merged M22 ticket meets its acceptance on main except one M22-06 clause (item sources), now M22-30. Three tickets stay open only for owner items: M22-17 (the sim-link oracle), M22-19 (real share strings) and M22-O1 (the batched in-game check). M22-09 (the Blizzard API client) stays the owner's.

## What shipped

**In v0.4.0:** M22-01 (Spy's saved data), M22-03 (Nemesis), M22-05 (Live), M22-06 (twink gaps, without item sources), M22-08 (lookups), M22-11 (Blizzard profiles), M22-16, M22-18, M22-21 to M22-25.

**For v0.5 (on main after the v0.4.0 tag):**

| Ticket | PR | What a player gets |
|---|---|---|
| M22-20 | #725 | `log practice` and the Practice tab: a training-dummy session summary |
| M22-04 | #728 | The record on the in-game tooltip: `crew send` writes it while the game is closed; needs the addon reinstalled |
| M22-02 | #730 | Spy feeds the PvP book: Seen by Spy, last seen, KOS, Spy's fights in Nemesis |
| M22-26 | #731 | `explain` names the CurseForge app's addon sync as a possible writer of SavedVariables |
| M22-H1 | #732 | Table downloads work again (wago.tools' bare `filename=` header) |
| M22-17 | #733 | Open in WoWSims, carrying only the gear and talents the export has |
| M22-19 | #734 | Share strings: `share show|diff|save` and the Addons panel; GSE's protected content never shown |
| M22-07 | #735 | The UI reaches every command (`docs/UI_PARITY.md`); a held crew sync confirms from the page; Undo on Backups |
| M22-15 | #737 | The combat log turns on in battlegrounds and arenas; battleground killing blows and deaths count toward Nemesis |
| M22-27 | #738 | The CurseForge restore hint, `ui --help` scan-log wording, every table download named, Windows "Paused" |
| M22-10 | #739 | Item icons and character portraits (two image hosts, CSP `img-src` only) |
| M22-29 | #742 | The unused Keystone.guru builder removed (no lookup result says what a dungeon is) |
| M22-28 | #744 | The twink planner link through the one link builder; old `twink.toml` address keys ignored with a note |
| M22-12 | #745 | Whispers, invites and Trade asks, each behind its own `/wowlab crew` switch, off by default; `crew prices`; the Messages panel |

## Cross-ticket checks (all hold)

- **L1/L2.** `crew send` writes through `guard.transaction` with its pin checked under the locks; the crew-chat forget goes through the existing guarded `crew forget`. The only new write outside an install is `share save`, into user data with `refuse_install` before and after.
- **CSP.** Only `img-src` changed, adding `https://wow.zamimg.com` and `https://render.worldofwarcraft.com`.
- **Disclosure.** The five rows match every outbound request: the wago tables (item, icon, talent, map and spell-timing), Blizzard's sign-in and API, and the two image hosts the browser loads. Links open only on a click.
- **UI parity** is green for every command.
- **crewdb 7→10.** One `_migrate` keeps a `.before-schema-N` copy before each step.
- **Capture tool.** It refuses a crew book holding whispers or Trade lines in any key spelling, behind comments or a BOM, in bounded time; SQLite files stay refused.
- **L6.** No flavor, build or interface number in the new library code.

## Not built

- M22-06's item sources (now M22-30).
- M22-29's Keystone link, dropped by amendment to M21-03.
- M22-13, deferred.

## Owed

**Done by the conductor on 2026-11-30** (read-only, or in its own browser): `WowLabDeskDB` survives logout; the armory, guild, talents (`b=` kept, 21 Affliction matching the armory), Wowhead, Journey and Purist links land; open-world player melee is written as a pair, and players' spell, ranged and periodic damage and deaths are written (real slices captured under `fixtures/macos-71139`).

**M22-O1 and M21-O2 (owner):** the Raider.IO click (its bot check bars the conductor); the WoWSims oracle; one real export string per addon; a kill or death inside a battleground match; the M22-12 chat events with `/etrace`; the cold-start check and the `UnitFullName`, `GetNormalizedRealmName`, `C_PvP.GetScoreInfo`, `UnitName("party1")` and `C_GameRules` dumps.

**Research:** cross-region play; name uniqueness per region; which values Forever passes with each chat event; which reads are safe in combat; how the map table classes Forever's arenas; what caused the earlier one-sided `SWING_DAMAGE_LANDED` (who is in the swing, or the 71037 build).

## Follow-ups

- The v0.5 release notes, being written now: bullets for every ticket above, the missing `--json` entries, the picture hosts in the network sentence, "What is in it" brought to v0.5.
- `Core.lua`'s in-game help still says the combat log is off in instances (being fixed with the LAB_PLAN note).
- M22-30, the twink item sources.

## Quality notes (no tickets)

- `_whole` copied three times (`spy.py`, `crewbook.py`, `crewchat.py`).
- `pictures.spell_icons` has no caller outside tests.
- `cli/_cmd_char.py:424` still says Raider.IO waits because "no report gives it yet".
- `UI_PARITY.md` says `macros check` has "no panel yet"; the released text describes the Macros panel's marks.
- The M22-17 and M22-19 tests pin wowlab's own output until the oracle and real strings arrive.

## Wiki and docs

The wiki covers main through #745 (wiki commit 6e03ea2), with each new item marked "On main, not yet in a release (next: v0.5)". Those marks come off when v0.5 ships.

## Next

Dispatch for M22 stops here, apart from the v0.5 release, M22-30 and the owner items. M23 (art and theming, ADR-0041) is running in another session by the owner's choice.
