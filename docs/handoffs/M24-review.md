# M24 review

Written by the conductor on 2026-12-01 from the M24-09 wave review (code-reviewer, read-only, at `origin/main` 95d34253, with M16-87's branch at 90b092f6 merged in a scratch tree), under ADR-0024. The owner picked this wave on 2026-11-30 after going through every open item in session: the two bugs that session found, the M23 review's follow-ups, and M16-87T/87.

**Verdict: close with follow-ups.** Every M24 ticket meets its acceptance on main, and M16-87 does as merged. The two findings were docs for this PR: the release notes, carried into the v0.6.0 release PR, and the ADR-0041 location note, added here. M24-O1 stays open for the owner, and M20-06 closes with it.

## What shipped (on main after the v0.5.0 tag; next: v0.6)

| Ticket | PR | What a player gets |
|---|---|---|
| (backlog) | #783 | The M24 tickets; the frontier reads owner items and ranges |
| M24-07 | #784 | The PyPI page names all three network uses; LAB_PLAN §1–§3 brought up to date |
| M16-87T | #785 | (no surface) Graders for M16-87 |
| M24-01 | #786 (its last code-review round asked for one README phrase, deleted; not re-reviewed) | The lab-addon keeps both teams of a Forever battleground, keyed by GUID (reinstall the addon) |
| M24-03 | #787 | The Raider.IO link for Forever profiles, from the ruleset's id or English name; saved profiles gain it |
| M24-02 | #788 | `crew matches`, the Crew tab and `--json` say how many scoreboard players were not kept and why; crew database schema 11; `doctor` names the 22 scoreboard fields seen |
| M24-04 | #789 | The User-Agent disclosed; "1 more picture"; a note when a pin's fill is skipped; one `art fill` at a time; a pinned thumbnail's full size kept |
| M24-06 | #790 | (no surface) The owner's schema-5 capture; M20-15's facts settled |
| M24-05 | #791 | The SteamGridDB key in a folder of its own, moved once; `doctor` and `art key set` name it |
| M24-08 | #792 | (no surface) The test audit hooks report early and late opens and every change near the real key folders |
| M16-87 | #793 | A whole `snap restore` or `profile apply` never writes back a leftover temp the journal names; it is listed as skipped |

## Cross-ticket checks (all hold)

- **Lint and tests.** `make lint` and `make lint-lua` are green. On the merged tree, 11,339 tests passed across the standing set and every suite the wave touches. #793's full suite is green on CI.
- **L1/L2.** The only new write sites are the key move in `artsgdb` (user config folder, refused into an install or through a link, allowlisted). M16-87 stays inside `guard.py` and only removes writes.
- **L4/L8.** The M24-06 fixtures round-trip byte for byte and were made through the scrub tool, with placeholders for GUIDs and the account folder. M24-03's Blizzard replies are constructed and labelled.
- **L6.** `bnet`'s `("us", 15)` is a realm-type id taken from a reply, not a flavor constant.
- **CSP** unchanged. Shell growth since d3fa8125: CSS +0, JS +223 bytes.
- **Disclosure and SECURITY.md** agree on the User-Agent; INSTALL.md regenerated. UI parity green.
- **Crew database:** schema 11, one migration with its `.before-schema-10` copy; a stored count is never overwritten.

## Findings

1. **Medium: the release notes' "Since v0.5.0" was missing most changes since the tag.** These are listed below; the v0.6.0 release PR carries them.
2. **Low: ADR-0041 named the old key folder.** Fixed in this PR with a dated note.

## Not built, or partial

- **M24-O1 (owner).** M24-01's GUID path, the empty seventh value and a row name's shape stay [verify] until one battleground is played with the reinstalled addon.
- **M24-06.** Whether `GetBinding` lists a direct SPELL, MACRO, ITEM or CLICK bind needs a session that binds a key straight to one; the 2026-11-30 setup's keys were on action buttons. Alt-F4 was not tried.

## Owed by the owner (M24-O1)

- Run `wowlab addon install lab`, then play one battleground to its end. On the scoreboard, run `/dump C_PvP.GetScoreInfo(1)` and stay 30 s out of combat; then log out. Then run `wowlab crew sync` and `crew matches`.
- Click the Raider.IO link on Sandgraal's page. On 2026-11-30 the conductor checked that it is there: `forever.raider.io/characters/us/pvp-rp/Sandgraal%20Rizzen`.
- When convenient: bind a key directly to a spell and to a macro, for the `GetBinding` question.
- The v0.6.0 release: push the tag and approve the two `release` steps; the hook keeps agents from both (ADR-0031).

## Follow-ups (for the owner's next wave pick)

- `macrocheck` gives up whenever a macro slot has a subtype. The owner's real file has five, so the stored-macro check never judges anything on their data. The M24-06 capture shows the subtype is the shown spell, so subtyped slots can be set aside and the rest judged. This one changes what the player sees.
- The `labaddon.py` `ActionSlot` [verify] strings: the account-macro and subtype cases are settled by the capture; the character-macro case is not.
- `scripts/lab_capture.py` numbers its GUID placeholders per file, so one placeholder can name two players across a run's files. It should number per capture.
- M16-87 test gaps: a dry run with a damaged journal, and a CLI `--into-flavor` with a renamed account plus another skipped file. Probes showed both behave correctly.
- M24-08: an early SteamGridDB open is reported on the next test, not the one that made it.

## Quality notes (no tickets)

- `doctor` performs the one-time key move on its first run after the upgrade, a write in wowlab's own config folder from a command players think of as a check. It says nothing about the move.
- M24-01 asks the game before the book's key (the reverse of the ticket's order), so a renamed player gets their current name. §21.2 records why.

## For the v0.6.0 release notes

**Text:**
- the addon keeps both battleground teams (reinstall);
- the `crew matches` line and the schema 11 upgrade with its copy;
- doctor's 22-field wording;
- the Raider.IO link;
- the key's new folder;
- no Mac or Windows app any more (M22-31, #774): v0.6.0 is the first release that is PyPI and the wheel only, so a v0.5 app user needs telling how to install;
- held-back temps in `snap restore` and `profile apply`;
- from before M24: `char twink` item sources, capped `lookup` lists, the first art picks, the plainer `names fetch` and `art show --all` lines, and one doctor line per scoreboard check.

**`--json`:**
- `CrewMatchesReport` `matches[].rows_unkeyed`;
- `DoctorReport` `art.key_folder`;
- `RestoreReport` and the `profile apply` report: `skipped` may hold a journaled temp, and the whole plan no longer holds one (a value change);
- `blizzard fetch` and saved profiles: `character.ruleset_slug` filled for Forever (a value change).

## Next

M24 dispatch stops here, apart from the v0.6.0 release PR and M24-O1. Ticking M20-15 makes M16-46 (the schema-5 reader and bar-addon binds) show as ready, but its build-or-drop question, whether `GetBinding` lists a direct bind, is still open: it waits for the owner's direct-bind check and the next wave pick, and is not dispatched. The follow-ups wait for the owner's next wave pick (ADR-0024).
