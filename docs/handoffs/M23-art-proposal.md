# M23 — Art and theming: the plan

The conductor wrote this on 2026-11-30, with a planning agent working
through the architecture, domain and security questions. The owner asked
that day:

> i want to leverage the world of warcraft assets in https://www.steamgriddb.com/
> in our UI … heroes, logos icons, etc are chosen based on your race, class
> etc as much as possible … if the char is alliance, have a fitting alliance
> background for the entire ui … much more artistic and image focused and
> dynamic and beautiful and still meeting best practices and fast.

The owner made three choices in the same session:
- **Sources:** the player's own install and SteamGridDB, both.
- **SteamGridDB** runs whenever the player has set a key, with no separate switch.
- **Wave:** this is a wave of its own, M23.

The owner approved the plan. The decision is ADR-0041, which the owner
accepted on 2026-11-30.

**This file is the plan; the tickets live in `docs/BACKLOG.md`** under
"Milestone M23". On 2026-11-30 the owner said to run M23 now, alongside
M22's open tickets, an exception to ADR-0024's one-wave rule for this wave
only.

## What the player gets

- **The page takes on the character's side.** Open an Alliance character
  and the whole UI sits on Alliance art: a loading screen from your own
  install, or a blurred SteamGridDB hero. A Horde character gets Horde art.
  A Pandaren who has not chosen a side gets neutral art. The accent colours
  follow the side too.
- **A hero banner on the character page.** It carries the race, the class
  and a crest. Class and spec icons appear on every character card.
- **You choose the art.** "Choose art" shows the SteamGridDB pictures for
  the game, with each author's name. Pin one to a character or to a whole
  faction.
- **It works without any of this.** With no key, offline, or with art
  turned off, the page shows faction gradients and original motifs. It
  looks intentional, not broken.
- **Fast.** First paint does not wait for art. Images come from a local
  cache and load into fixed-size boxes, so nothing jumps.

## What is already there to build on

- **Install readers:**
  - `casc.py` and `cascfiles.py` read files from the install, cached under
    `<user data>/casc/…`.
  - `blp.py` and `png.py` decode a texture to PNG; `charmodel.py:521-530`
    already does this.
- **The fetcher to copy:** `bnet.py` is a reviewed stdlib-`urllib`
  https-only opener. It keeps credentials in `user_config_path`, mode 0600.
- **Character facts:**
  - `char list --summary` gives class, race, spec, level and build
    (`_cmd_char.py:570-597`).
  - Faction comes from `ChrRaces.Alliance` in `looks.Race`
    (`looks.py:155-170`).
  - The page's current character is `character` (`page.js:1307`).
- **Styling:** class colour tokens and `.cls-*` rules (`page.css`),
  `CLASS_TOKENS` (`page.js`), and the contrast grader
  (`test_ui_contrast.py`).
- **Pictures from outside hosts:** M22-10 (merged) shows item and spell
  icons and portraits from the two ADR-0040 image hosts. M23 adds no
  `img-src` host.

## How it works

1. **Resolver.** `wowlab_core.art` is a pure function. It takes a slot and
   the character's facts, and returns candidates in this order: pins,
   install art, `art_picks.toml`, then the game's top SteamGridDB asset,
   then a CSS gradient.
   - The background tries the install's loading-screen art first, then a
     SteamGridDB blurred hero.
2. **CLI first** (ADR-0029):
   - `wowlab art show [--all] --json` reads the cache only.
   - `art fill --character …` does all network and CASC work.
   - The rest: `art choices`, `art pin`, `art unpin` and
     `art level full|install|off`.
   - `art key set` and `art key remove` run only in a terminal.
3. **The server proxies the art.** The Lab downloads each image once into
   `<user data>/art/`, by content hash. The page loads
   `/api/art/<sha256>.<ext>`, a read-only route that needs no session key, like the favicon (ADR-0041 (4)). The browser never contacts
   SteamGridDB, and the CSP is unchanged.
4. **Safety:**
   - Hosts are allowlisted, and the key is sent to the API host only.
   - Redirects must stay on the same host.
   - Replies and images have size caps.
   - The image bytes are sniffed: PNG, JPEG or still WebP only, never SVG
     or animation.
   - Requests ask for nsfw, humor and epilepsy off.
   - ADR-0041 sets the fetch trigger and the request budget.
5. **Install art comes from the game tables, not hard-coded ids.**
   Candidate sources, all **[verify]** in M23-02:

   | Art | Candidate source |
   |---|---|
   | Class icon | `ChrClasses.IconFileDataID`, or a sprite sheet and crop on Classic |
   | Spec icon | `ChrSpecialization.SpellIconFileID`; none on Classic Era |
   | Race icon | `UiTextureAtlasMember` `raceicon128-*` with its atlas crop |
   | Faction crest | the faction logos, by file id |
   | Background | `LoadingScreens.WideScreen169FileDataID` rows, chosen per faction |
   | Expansion logo | the expansion logos |

   Whatever the tables cannot give goes in `art_install.toml`, keyed by
   client-version range with provenance, like `bnet_games.toml`.

   *Settled 2026-11-30 (M23-02)* on the owner's install, Forever
   1.60.1.71139 (its only flavor), with Classic Era, Anniversary and Mists
   Classic from wago.tools' tables alone. Evidence:
   `docs/DATA_SOURCES.md` ("Local game install", note of 2026-11-30) and
   `lab/core/tests/fixtures/macos-71139/derived/install-art.json`.

   | Art | Settled source |
   |---|---|
   | Class icon | `ChrClasses.IconFileDataID` on every build read; no sprite sheet needed |
   | Spec icon | Forever: `ChrSpecialization.SpellIconFileID`, one row per class, the class icon (ClassID 0 skipped). Classic Era and Anniversary: dropped (wago.tools serves no `ChrSpecialization` for 1.15.9.70576 or 2.5.6.70577, HTTP 400, 2026-11-30; the client's own tables are unchecked) |
   | Race icon | `UiTextureAtlasMember` `raceicon128-*`, crop from the client's own build; the race-to-name map is in `art_install.toml`. Classic builds: only 64 x 64 `raceicon-*` |
   | Faction crest | by file id or atlas member in `art_install.toml`; of the tables read, only `FactionGroup.HonorCurrencyTextureFileID` ties a faction to a picture (64 x 64), kept as the last fallback |
   | Background | `LoadingScreens.MainImageFileDataID` (`WideScreen169FileDataID` is 0 in every row); the row per faction is in `art_install.toml`, chosen by file name for the owner to review |
   | Expansion logo | answered as the **game's** logo, not an expansion's: the slot shows the game's logo, and the only `logo-wow-*` atlas member named for Forever is the shop's `logo-wow-forever` (`-2x`, 640 x 640, first), named in `art_install.toml` |

## Visual design

- `<html data-faction="alliance|horde|neutral">` sets `--faction-accent`,
  `--faction-ground` and `--faction-scrim`. They sit beside the class
  tokens, and `COMPANION.md` gains an Art section.
- **Background layer.** A fixed `.art-ground` holds two stacked `<img>`
  elements: `decoding="async"`, `fetchpriority="low"`, `alt=""`,
  `object-fit: cover`.
  - The swap waits for `img.decode()`, then crossfades over 400 ms. Under
    `prefers-reduced-motion` the swap is instant.
- **Text never sits on raw art.** Panels over art are at least 0.92 opaque.
  `test_ui_contrast.py` grades each `[data-faction]` block as a scheme at
  4.5:1.
- **No layout shift.** The hero banner is `aspect-ratio: 1920/620`. Logos
  and crests sit in fixed boxes, and icons in 1:1 tiles.
- **Picker.** A thumbnail grid. Authors are set through `textContent`, each
  picture links out to its SteamGridDB page, and there is a pin and an unpin
  per character or per faction.

## Budgets

- **Shell size.** No image bytes. The shell grows by at most 6 KB of CSS and
  15 KB of JS, and a test pins this.
- **First paint** shows the gradient only. One `art show --all` covers the
  character list.
- **The art route** answers in under 20 ms at p95 from the cache.
- **A fill** takes at most 10 s cold per character and nothing when warm.
- **Dependencies.** No new runtime dependency; small slots use
  SteamGridDB's `thumb`, so no Pillow.

## Tickets

Every branch gets `code-reviewer`; the table names any extra reviewer. No
ticket needs a `[TEST]`/`[IMPL]` split, because none touches `luadata.py`,
`guard.py` or `proposal.py`, and nothing writes into an install.

| Id | Size | Title | Deps | Extra reviewer |
|---|---|---|---|---|
| M23-01 | XS | ADR-0041 and this plan (this PR) | – | – |
| M23-O1 | Owner | Create a SteamGridDB key, review the drafted `art_picks.toml`, settle the defaults below (ADR-0041 was accepted on 2026-11-30) | 01 | – |
| M23-02 | S | Spike: install art sources across flavors | – | domain |
| M23-03 | S | `httpsget.py`, the fetcher taken out of `bnet.py` | – | security |
| M23-04 | S | `imagesniff.py` | – | security |
| M23-05 | S | `artstore.py`: store, `art.json`, cache cap | – | security |
| M23-06 | M | `artsgdb.py`: SteamGridDB client | 03, 04, 05, 08 | security |
| M23-07 | M | `artinstall.py`: tables and atlas to CASC to BLP to PNG | 02, 05 | domain |
| M23-08 | M | `art.py` resolver, the picks schema and the `art` CLI | 05 | domain |
| M23-09 | S | The `/api/art/<hash>` route | 05 | security |
| M23-10 | M | Faction tokens, art layer, gradients, contrast grader | – | – |
| M23-11 | M | Art in `page.js` | 08, 09, 10 | security |
| M23-12 | M | Picker, pins, level control, attribution | 06, 11 | security |
| M23-13 | S | README, the `doctor` trust sentence, COMPANION.md | 06 | security |
| M23-14 | S | Performance check | 11 | – |
| M23-15 | S | Wave review | all | – |

Order of work:
1. In parallel at the start: 02, 03, 04, 05 and 10.
2. Then 06, 07, 08 and 09.
3. Then 11, 12, 13 and 14.

### Acceptance sketches

- **M23-02:**
  - Settles or drops every **[verify]** in the install-art table, for each
    flavor on the owner's machine.
  - Output is derived JSON (file id, size, crop, table row) and a draft
    `art_install.toml` with provenance rows.
  - Confirms that wago.tools serves `UiTextureAtlas*` for the Classic
    flavors.
- **M23-03:** `bnet` tests pass unchanged. New tests cover:
  - a host outside the allowlist;
  - `Authorization` never sent to a second host, and dropped on a redirect;
  - a cross-host redirect refused;
  - the size cap;
  - http refused.
- **M23-04:** a constructed, labelled hostile set covering SVG, APNG,
  animated WebP, truncated files, a header claiming 100000², and a polyglot
  file. Only PNG, JPEG and still WebP pass.
- **M23-05:**
  - Writes are atomic.
  - A store inside an install is refused, and so are links.
  - Eviction is oldest first and never takes a pinned image.
  - L5 holds: a cached install image is never overwritten.
- **M23-06:**
  - Recorded API replies, scrubbed of author Steam ids and avatars, with
    provenance rows.
  - The image-address validator is graded with hostile addresses.
  - The 12-request and one-a-second budget is enforced.
  - The key is never sent to the CDN and never logged.
  - An `@live` test runs by hand.
- **M23-07:** ADR-0033's three layers: constructed BLPs and atlases, the
  derived JSON from M23-02, and an `@live` test on the owner's install.
- **M23-08:**
  - Resolver order and fall-through, including a stale pick id.
  - Faction derivation, including Pandaren race 24 as neutral.
  - Parity: every `art` leaf has `--json`, and `key set` and `key remove`
    are refused in the UI.
- **M23-09:**
  - Path-shape, query, link, directory and extension refusals.
  - No session key is needed, the Host and Origin checks and CORP `same-origin` apply, and no other route loses the key.
  - The CSP and `no-store` are byte-identical to today.
- **M23-10:** the contrast grader passes for every faction scheme and
  refuses text colour in rules that paint art.
- **M23-11:** Node vm harness tests cover:
  - `data-faction` switching;
  - the fill trigger rules (no fill at start, none off screen, none
    without a key or at level `off`);
  - reduced motion;
  - offline and no-key rendering.
- **M23-12:**
  - A pin goes only through the CLI.
  - Author text is set through `textContent`, and hostile author names are
    tested.
  - Thumbnails are fetched only on the picker's click.
- **M23-13:**
  - `doctor` shows whether a key is set and the cache size, never the key.
  - The README trust sentence names SteamGridDB.
  - The changes are listed for the wiki.
- **M23-14:** the shell-size test, plus a timing script for the route and a
  warm and cold fill.

## Defaults to settle at M23-O1

These are the plan's choices. The owner changes any of them by saying so.

- SteamGridDB asset ids (ids only, never bytes) ship in `art_picks.toml`. A
  stale id falls through to the next candidate.
- The background tries install loading-screen art first, then a SteamGridDB
  blurred hero.
- The cache cap is 200 MB, and a cached list reply is refreshed after 30
  days.
- `sex` joins `char list --summary` so race icons can be exact. Until then
  the male icon is shown.
- Forever's SteamGridDB game and its install tables are **[verify]**, in
  M23-02 and M23-06.

## Verification for the wave

- **Per ticket:** `make lint` and `make test` green; `make test-parser` for
  the BLP and atlas work.
- **In CI:** recorded SteamGridDB fixtures are replayed.
- **By the owner:** an `@live` run of SteamGridDB and of the install art.
- **By hand:** run `uv run wowlab ui` with an Alliance character and a Horde
  character, with and without a key, and offline. The background, banner
  and icons should change per character, nothing should shift, and the
  browser's network panel should show no request to any outside host for
  art.
