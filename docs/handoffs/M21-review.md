# M21 review: Links out

Written by the conductor on 2026-11-29 from the M21-10 wave review (code-reviewer, read-only, on `origin/main` at fb7047e7), under ADR-0024. M21-O2, the owner's click-and-confirm, is still open; nothing here replaces it.

**Verdict: close with follow-ups.** Main meets every merged M21 ticket's acceptance and amendments, apart from the clauses named in "Not built" below. The wave closes fully once M21-O2 is done, in the same session as M22-O1.

## What shipped

v0.4.0 (tag 65f12495, published 2026-11-29) carries all of M21.

| Ticket | PR | What a player gets |
|---|---|---|
| M21-01 | #689 | The name limits are gone: links may carry character, realm, region and guild names; the disclosure says what links carry. |
| M21-02 | #698 | The region, from `portal` in `Config.wtf`, on character and crew rows. |
| M21-03 | #711 | One link builder (`links.py`, `link_sites.toml`): every outside link built from a TOML template, checked (https, exact origin, no userinfo, round trip) and pinned by a recorded example; the page's origin allowlist is generated from the TOML. |
| M21-04 | #714 | The Character tab's Profiles row (armory, Journey Companion, Raider.IO, ForeverTwinking), guild link, Wowhead item links on gear rows, and the player's own saved links. |
| M21-05 | #721 | The same profile links on crew, match, open-world and Spy rows, and in `--json`. |
| M21-06 | #713 | "See my look" on Purist. |
| M21-07 | #715 | "Open my talents" on WoW Forever Builds (TraitNode tables). |
| M21-08 | #693 | "Copy for WoWSims" (`char sim-export`). |
| M21-09 | #691 | The lab-addon's API reference regenerated at the launch build. |
| M21-11 | #707 | Addon fixes from the launch-build API list. |
| M21-12 | #720 | Full names and region for every player met. |
| M21-O1 | owner | Two forevertwinking.com example addresses. |

## Cross-ticket checks (all hold)

- **One builder, with one exception.** Every `href` the page draws goes through `outsideAddress` then `pointLink`, and every anchor carries `rel="noopener noreferrer"`. The exception is the twink panel's "Plan on ForeverTwinking" (`twink.py:836-858`, M22-06), built from `twink.toml` with no recorded example. Its origin is pinned to `links.origins()` and the page re-checks it, so it is safe; it is a follow-up ticket (M22-28).
- **The allowlist comes from the TOML** (`ui/__init__.py`, `links.origins()`).
- **The CSP** was unchanged by M21 (M22-10's `img-src` change is separate).
- **ADR-0019 as amended 2026-11-23.** Links carry names, region, guild and ids only, never a path, the session token, an account folder, an email or a BattleTag.
- **forevertwinking.com is never fetched** by code, scripts or workflows. Its terms bar AI agents; links only.

## Not built

- **The spellbook clause of M21-04**: no spellbook view exists; recorded in the M21-04 amendment.
- **The Keystone.guru link** (M21-03 amendment, "beside a Questie dungeon or NPC lookup result"): `links.keystone_dungeon` and its template with four examples exist, but nothing calls it. Follow-up ticket M22-29.
- **`wowhead_spell`** has no caller (acknowledged in the M21-04 amendment).

## Fixed after the review (#740)

- `docs/LAB_PLAN.md` §16.5 now says `char advise --send` redacts account-level identifiers only, matching ADR-0032 as amended 2026-11-23.
- The release checklist in `docs/AGENT_WORKFLOW.md` gains `gen_network_block.py --write --readme` before the tag.
- Five backlog separators that rendered as headings.

## Still [verify]

**M21-O2 (owner, click and confirm):** the armory, Journey and Raider.IO links on one of your characters and on one opponent; the ForeverTwinking saved links; the Wowhead item and spell addresses and `?bonus=` (still off); the talents check (after load the address still reads `b=022`, with 2/5 Suppression and 2/5 Improved Corruption); the Purist look; the WoWSims import and the M22-17 sim-link oracle; one open-world opponent's name resolving (M21-12); a real Warcraft Logs report code.

**M22-O1 (batched in-game check):** the crew-book cold-start check; `/dump UnitFullName("player")` and `GetNormalizedRealmName()`; the `C_PvP.GetScoreInfo` and `UnitName("party1")` name forms; `C_GameRules` for the Raider.IO ruleset (the combat log's "Roleplay PvP" realm field may also be it); the MacroConsts, BindingSet and logging calls; `GetPlayerInfoByGUID`'s eighth value.

**Research:** cross-region play on Forever; whether a first-and-second name is unique per region; the legacy talent system id; Purist's format on each update; the twink planner's class and race words; the slug rules per site (Wowhead and Warcraft Logs refused automated requests, so their examples are shapes only).

## Quality notes (no tickets, under the 2026-11-12 rule)

- `cli/_cmd_char.py:422-423` still says Raider.IO waits because "no report gives it yet"; M22-11's saved ruleset now supplies it. `page.html:246`'s Profiles list leaves out Raider.IO.
- `char` drops the Raider.IO no-link when there is no ruleset, but crew rows keep it with a reason: two JSON shapes for one link.
- Three origin checks of different strictness (`links.py`, `dressing.py`, `twink.py`), two cached resource loaders of the same shape, and two hand-written fragment checks (`purist_look`, `wowsims_sim`) that one fragment-aware check would replace.
- The Wowhead, talents, look, sim and Warcraft Logs examples, and the sim-export snapshot, are wowlab's own output marked [verify]: until M21-O2 they pin against regressions, not against the sites.
- `link_sites.toml`'s examples carry a build string (test-only, as `dressing_sites.toml` does; borderline for L6).

## Wiki and docs

The wiki's Character, Crew and Safety pages describe M21 as main has it (wiki commits e9e0b35 and f65a92e). The README and INSTALL describe v0.4.0.

## Next

M22 is in progress; M22-14 is its wave review. M21 closes with M21-O2.
