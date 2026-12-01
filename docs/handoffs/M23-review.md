# M23 review

Written by the conductor on 2026-11-30 from the M23-15 wave review (code-reviewer, read-only, at `origin/main` d3fa8125), under ADR-0024. M23 ran alongside M22 by the owner's choice (ADR-0041).

**Verdict: close with follow-ups.** Every merged M23 ticket meets its acceptance on main, with one gap. M23-14's "a fill takes at most 10 s cold" was measured only for install art (3.81 s cold, under 0.9 s warm). A SteamGridDB fill that uses its whole budget of 12 requests at one a second takes at least 11 s, before any download. That is a performance target missed on paper, so per AGENTS.md it goes to the owner (see Owed). M23-O1 stays open for the owner.

## What shipped

**In v0.5.0** (tag c3c8552d):

| Ticket | PR | What a player gets |
|---|---|---|
| M23-01 | #743 | ADR-0041 and the plan |
| M23-02 | #748 | (no surface) Where the install keeps art: derived JSON and `art_install.toml` |
| M23-03 | #746 | (no surface) One https fetcher, `httpsget`, shared with `bnet` |
| M23-04 | #747 | (no surface) Only still PNG, JPEG or WebP up to 4096² is kept |
| M23-05 | #753 | (no surface) The art store: by content hash, `art.json`, 200 MB cap, pins never evicted |
| M23-06 | #761 | `wowlab art key set` and `remove`; SteamGridDB fills, at most 12 requests, one a second |
| M23-07 | #758 | Class, spec and race icons, crests, logo and backgrounds read from the player's own install |
| M23-08 | #759 | `wowlab art show`, `fill`, `choices`, `pin`, `unpin`, `level`, `list` and `clear`, each with `--json` |
| M23-09 | #756 | (no surface) `/api/art/<sha>.<ext>`: no key, Host and Origin checked, same-origin only |
| M23-10 | #754 | Alliance, Horde and neutral looks; the art layer; the contrast grader per faction |
| M23-11 | #762 | Art in the page: card icons, the hero banner, a crossfading background |

**For v0.6 (on main after the v0.5.0 tag):**

| Ticket | PR | What a player gets |
|---|---|---|
| M23-12 | #776 | Choose art: the picker, authors named, pins per character or side, the art level |
| M23-13 | #764, #779 | `doctor` reports the key and the art store; the trust sentence names SteamGridDB |
| M23-14 | #766, #763 | (no surface) Shell budget test, `art_timing.py`, browser tests in CI (ADR-0042) |
| M23-16 | #768 | First picks (three factions and the game), `User-Agent: wowlab/<version>`, recorded replies |
| M23-17 | #781 | Browse SteamGridDB in Choose art: 20 thumbnails a click, More, slot filter, pin fill |
| M22-32 | #780 | The art client follows no redirect, same host included |
| — | #767, #771 | Plainer `names fetch` and `art show --all` lines; `doctor` reads one line per scoreboard check |

## Cross-ticket checks (all hold)

- **Lint and tests.** `make lint` is green. The art, UI, doctor, disclosure, release and repo tests pass: 1,212, plus 526 in neighbouring suites (2 skipped locally for lack of Playwright, which CI has).
- **L1/L2.** The art store, the SteamGridDB cache and the key (0600, folder 0700) live under user data or config. Each is refused inside an install before and after the write, and links are refused. A probe with the folders pointed into a tree holding `.build.info` wrote nothing there. No new write site exists in `art.py`, `artinstall.py` or `_cmd_art.py`. Both `httpsget.fetch` sites pass `follow_redirects=False`.
- **CSP.** Unchanged since M22-10 apart from hashes. No SteamGridDB origin; the browser never contacts it.
- **Disclosure.** The SteamGridDB row covers the fill (12), each Choose art and More click (20), the pin fill, one a second, and no redirect. SECURITY.md and the code agree, except finding 2 below. The README keeps v0.5.0's text until the next release PR.
- **UI parity.** `art key set` and `art key remove` stay terminal-only; `art clear --pins` is refused from the page.
- **L6.** No flavor, product, build, interface or file id in the new modules. File ids sit in `art_install.toml` with provenance; picks key on the discovered game.
- **L8.** Eight recorded SteamGridDB replies, with Steam ids and avatars scrubbed. Install art is derived JSON only. The sniffer is graded on the project's own images. No Blizzard or SteamGridDB byte is in the repository.
- **Budgets.** CSS grew 4,458 of 6,000 bytes; JS 18,415 of 20,000 (M22-30's #777 included: 130 and 574). This close moves the baseline to d3fa8125, and the budgets carry on until a wave sets its own.
- **Browser tests.** Run in CI with `WOWLAB_REQUIRE_BROWSER=1`; Chromium launches and no browser test skips.

## Findings

1. **Medium: the cold SteamGridDB fill was never timed** (above). A typical character with install art needs about three requests (search, one list, one image), but that is unmeasured with a real key.
2. **Low: the disclosure's "only".** The SteamGridDB row (`disclosure.py`, so INSTALL.md) and SECURITY.md say a picture request sends "only" its address. Since M23-16 every request also sends `User-Agent: wowlab/<version>`. Needs "and wowlab's version" or no "only"; `disclosure.py` is library code, so an implementer ticket.
3. **Low: a release-notes bullet** said the pin fill runs only for "this character"; it also runs for "Pin for its side". Fixed in this PR.

## Not built, or partial

- The cold SteamGridDB timing (finding 1).
- `sex` was not added to `char list --summary`; `art fill` reads it from the character's identity instead, so race icons follow it anyway.
- Picks exist only for the factions and the game; race, class and spec picks wait on the owner's review.
- "Since v0.5.0" in the release notes lacks bullets for the M23-16 picks and User-Agent, M22-30's item sources, #771 and #767. The next release PR adds them.

## Owed by the owner (M23-O1)

- Review `art_picks.toml`: three slots for each faction and two (hero, logo) for the game, each with a reason. Swap any.
- Review the per-faction loading screens in `art_install.toml` (chosen by file name) and the background picks.
- Decide whether Forever picks should outrank faction picks (asked in session, no answer yet).
- Run by hand: `test_artsgdb_live`, `test_artinstall_live`, and `scripts/art_timing.py` with the key for a cold SteamGridDB fill; then rule whether the 10 s target applies to the 12-request worst case.

## Follow-ups

Code (an implementer ticket each, or one batch):
- The disclosure's "only" (finding 2), and the same for the wago row, which also sends a User-Agent.
- "1 more pictures": no singular in `page.js`'s browse line.
- A pin's fill is skipped without a word while another fill runs.
- No server-side limit on `art fill` from the page; only the page's flag and the one-a-second lock bound a loop.
- The trim gap: a pinned thumbnail is kept, but the full-size picture its fill downloaded can be evicted, so the slot reads "missing" until the next fill.
- Deep-page picks: a pick on page 5 or later with cold lists spends most of a fill's budget; past item 500 it reads as gone. Every packaged pick is on page 0.
- The key sits in the same `steamgriddb/` folder as the cache on macOS and Windows (platformdirs gives one folder for config and data). Nothing deletes the folder wholesale, but a player clearing "the cache" by hand loses the key.
- The test audit hooks for manager folders and the key (`conftest.py`) clear opens recorded before the fixture runs.

Docs:
- `lab/core/README.md` still says the only traffic is public game tables.
- LAB_PLAN §2 (Forever "launch announced") and §3 (GitHub releases; the browse trigger) are stale.
- `crewbook.py:775` and LAB_PLAN §21.2 still mark the scoreboard field list [verify].
- `_cmd_doctor.py:458` says `bnet` is the only other network client.

## Quality notes (no tickets)

- JS headroom was 1.5 KB at the close; the moved baseline resets it.
- `ArtBrowseReport` is the one `--json` model in the release notes without a version tag.
- The SteamGridDB disclosure row is about 1,700 characters in one paragraph.

## Also in this PR

- M23-12, M23-17 and M23-15 ticked.
- The v0.4 `CharTwinkReport` entry in the release notes restored to the tagged text (M22-30 had edited it; the change stays under "Since v0.5.0").
- The shell budget's baseline moved to d3fa8125.

## Next

M23 dispatch stops here, apart from the owner items in M23-O1. The follow-ups above wait for the owner to pick the next wave (ADR-0024).
