# Companion — the M18 design of `wowlab ui`

*Owner decision, 2026-11-14, in session ("mockup approved"), on the conductor's mockup made from the owner's own characters (claude.ai artifact "wowlab companion redesign", private to the owner).* This book replaces `WELLSPRING.md` as the spec for `wowlab ui` once M18-03 merges. Until then `main` draws Wellspring. Tickets M18-03 to M18-06 build it; ADR-0035's amendment of 2026-11-14 decides how its fonts ship.

## The idea

A player opens wowlab to see their characters and to know their UI is safe. Every screen answers one of those two questions first, in plain words, and keeps everything else (where a figure came from, which command produced it, which file it read) one click away under **About this data** or in the **Advanced** section. (*Amended 2026-12-01, M25-01:* on All characters that disclosure is **Where this comes from** and lists the files, not the command.) Nothing on the first screen of a section is a file path, a folder name, a numeric id, a `[verify]` mark, a CLI command or a paragraph of caveats.

## Sections

The header has the mark, the name and five sections, in this order:

| Section | Holds |
|---|---|
| **Characters** (home) | Status cards, then character cards (M18-04); a character page per character (M18-05) |
| **Backups** | The backup list per game version, take one, restore one (today's Backup card and `snap` views) |
| **Addons** | The patch-day check (today's patch-day card), grouped so expected noise is one line |
| **Keybinds** | Today's Keys table and the keybind coach |
| **Advanced** | Today's Explorer, Gaps, Commands and Looks tabs, unchanged in behaviour |

On the right of the header: a dot and the game being read, named for people ("WoW Forever · 1.60.1"), never a folder name like `_forever_`. With more than one game version installed, it is a picker.

## Tokens (one dark theme)

| Token | Value | Use |
|---|---|---|
| `bg` | `#0d1015` | Page |
| `bar` | `#11151c` | Header, inset rows |
| `surface` | `#151a22` | Cards and panels |
| `line` | `#222a35` | Card borders, dividers, bar tracks |
| `line-strong` | `#2c3644` | Secondary button borders, dashed "missing" card |
| `text` | `#e7eaee` | Body text |
| `muted` | `#9aa4b1` | Secondary text (passes 4.5:1 on `surface`) |
| `faint` | `#8a94a1` | Labels at 12 px and up (passes 4.5:1 on `bar`) |
| `accent` | `#f4c15d` | The one primary button per screen ("Back up now"), the mark, key labels |
| `ok` | `#4ade80` | Good status, gains ("+6 levels") |
| `link` | `#7cc4ff` | Links |
| `prof` | `#6ee7b7` | Profession bars (main professions); `#93a3b8` for secondary skills |

Radii: cards 14 px, buttons and rows 10 px, icon tiles 12 px. Spacing: 16 px between cards, 22 px card padding, 28–36 px between page blocks. Content is centred at 1240 px max with 32 px gutters; at phone width cards stack and the nav wraps. Buttons are at least 44 px tall.

**Class colours** (WoW's own): Warrior `#C69B6D`, Paladin `#F48CBA`, Hunter `#AAD372`, Rogue `#FFF468`, Priest `#FFFFFF`, Death Knight `#C41E3A`, Shaman `#0070DD`, Mage `#3FC7EB`, Warlock `#8788EE`, Monk `#00FF98`, Druid `#FF7C0A`, Demon Hunter `#A330C9`, Evoker `#33937F`. A character card has a 6 px stripe and a level tile in the class colour; class names in text use a lighter tint where the colour fails 4.5:1 on `surface`.

**Item quality colours**, tuned for the dark surface (the game's own blues and purples are too dark to read here): Poor `#9d9d9d`, Common `#e7eaee`, Uncommon `#3ddc68`, Rare `#4da3ff`, Epic `#b970f7`, Legendary `#ff9a2e`; an empty slot's border `#5b6573` (a decoration) and the word "Empty" in `faint` `#8a94a1`.

**Type:** Sora (600, 700) for headings, names and big numbers; Inter (400, 500, 600) for everything else; IBM Plex Mono only in Advanced. Body 15 px, card titles 18 px, page titles 26–34 px.

## Art

Added 2026-11-30 (M23-10, ADR-0041). The page can wear the current character's faction, and pictures sit behind and beside the text, never under it.

**Faction tokens.** `<html data-faction="alliance|horde|neutral">` sets four tokens beside the class colours. With no `data-faction` the page keeps the colours it had before M23. Each view's padding (16 px, 8 px in a narrow window) is the same with or without a side, so a side arriving after the first paint moves nothing (M23-11).

| Faction | `faction-accent` | `faction-ground` | `faction-scrim` | `faction-motif` |
|---|---|---|---|---|
| Alliance | `#8fb8ff` | `#0e1a2e` | `#0c1322` at 0.92 | `#8fb8ff` at 0.08 |
| Horde | `#ff9b7a` | `#2a1210` | `#1a0e0d` at 0.92 | `#ff9b7a` at 0.08 |
| Neutral (Pandaren before they choose) | `#8fd6bf` | `#10221e` | `#0e1715` at 0.92 | `#8fd6bf` at 0.07 |

- `faction-accent` is the header's bottom rule. It passes 4.5:1 on its ground and on a scrim over any picture, so words may be drawn in it.
- `faction-ground` is the top of the page's gradient. The gradient fades to `bg`.
- `faction-scrim` is the ground of the header, the tab strip, each view (a pane with the card radius; its padding does not depend on the side), the panels, the detail pane and the character cards while a faction is set.

**The look with no art.** Each faction has a gradient and its own motif, drawn in CSS from lines and rings: a square diamond lattice for the Alliance, a slanted rhombus lattice (lines at 60° and 120°) for the Horde, and rings for neutral. They are original geometry. No Blizzard emblem, crest or logo is redrawn.

**The background layer.** A fixed `.art-ground` sits behind the page and holds two stacked `<img>` elements (`alt=""`, `decoding="async"`, `fetchpriority="low"`, `object-fit: cover`). A picture shows when it has the class `on`. The swap crossfades over 400 ms, and is instant under `prefers-reduced-motion`. While a faction is set, the page's own ground is transparent, so the layer shows in the gutters around the view and between the header, the tab strip and the view.

**Text never sits on a picture.** Every text block of the page sits in a scrim at least 0.92 opaque: page titles, intros and the About this data disclosures are inside their view's pane. No rule that styles an art box or anything inside one sets a text colour. `test_ui_contrast.py` grades each faction as a colour scheme of its own at 4.5:1, with every scrim laid over white and over black. It also walks the page shell and fails any element whose own text would be drawn on the bare page ground.

**No layout shift.** Each box keeps its shape before its picture arrives:

| Box | Size |
|---|---|
| `.art-hero` (the character page's banner) | full width, `aspect-ratio: 1920 / 620` (at least 16rem tall while the band is over it); the banner around it has the card radius |
| `.art-mark` (the banner's one mark) | 72 px square, 56 px below 40rem; a crest `contain`, a class icon or portrait `cover` |
| `.art-icon` | a 40 px square tile with a 12 px radius |

The hero shows the faction gradient until its picture arrives.

**The character banner** (2026-12-01, M25-03). The hero's floating crest, logo and race, class and spec tiles are gone. The banner shows the hero art, else the background (a pin first in each pair), full width. Over its foot, or under it below 60rem, one band on `faction-scrim` with a class-colour stripe holds the framed mark (a saved portrait after Show or Fetch, else the crest, else the class icon, a pin first; else the level in the class colours), the name, "Level N Race Class · game", the item level and last played, and Choose art. `test_ui_contrast.py` grades every word on the band over white and black in each scheme. The page shows no logo, and the picker no longer offers that slot.

**The character page's clean-up** (2026-12-06, M25-07). Professions are chips: the profession's icon, its name and `133/150`, with no bar, on the page and on the cards. The Action bar section is gone (Keybinds has the keys). The Blizzard profile section is gone: the saved profile is read once the page's other reads are done, with no click and no request to the armory; its portrait is the mark's (the "after Show or Fetch" above no longer applies), and when its gear differs from the last save one line under the gear says how many slots and opens to them. The line names Blizzard's armory, says the comparison is by item id only (a different suffix or enchant of the same item is not counted), pairs leftover items within a slot family so a ring swap counts once, says "not on the armory" or "not in your last save" for a one-sided slot, and adds "from a fetch made before your last save" when the fetch is older than the file. A record with no guild shows the armory's guild, as text with no link. "Fetch from Blizzard" is a link-style button in its own row under the profile links, shown only when an API client is kept. About this data became **Where this comes from**, as on the roster: the file's path and when the game wrote it, what the save leaves out, the armory's fetch times (with a sentence that the armory shows the character as the server last published it, usually after a logout, and may lag **[verify]**), then the notes, See it dressed's notes and every save.

**Choose art** (M23-12, ADR-0041 (2, 5)). A link-style button on the banner's band (under the hero until M25-03) opens the picker; nothing about it is read or fetched before that click. The click runs `art choices` for the character and, at art level `full`, when SteamGridDB's cached lists name a picture the store lacks, one `art fill` for that character a page session, never while the page's own fill runs; its report is taken as the page's fill is. The picker holds:

- the art level (full; your game folder and your own pictures; off), set with `art level`;
- the slot a pin is for (background, banner, crest, class icon, spec icon; logo until M25-03);
- "Use my image" (M25-04, ADR-0046): a button that opens the file dialog, in a dashed drop area (`.art-drop`, a 2 px `faction-accent` outline while a file is dragged over it) that takes a dropped file too. The file, unread by the page, goes as the body of `POST /api/art/add` for the slot select's slot and this character; `art add` checks it (PNG, JPEG or still WebP, at most 4096 × 4096 and 6 MiB), keeps it and pins it. A file over 6 MB is not sent; a refusal shows as text in the picker's note;
- a grid of the stored images, each a tile with its picture in a 16 / 9 box (`.art-thumb`) and, under it, "By <author>" as text for a SteamGridDB picture ("From SteamGridDB" when it names no author), "Yours" for the player's own picture, or "Your game folder" for install art; the label follows where the store says the picture came from. The chosen tile has a 2 px outline in `faction-accent`;
- for the chosen tile, one static link "See it on SteamGridDB" to `https://www.steamgriddb.com/<hero|grid|logo|icon>/<id>`, opening in a new tab; an image with no SteamGridDB id has none;
- Pin for this character, Pin for its side, Unpin for this character and Unpin for its side (the side's two hidden while the character's side is unknown), run through `art pin` and `art unpin`.

After any change the art is read again (`art show --all`, then the character's `art show`). Picking another character closes the picker. The picker has no motion of its own.

## Words

- Names, never ids: "Undead Warlock", "Tailoring 51/150". When a name table is not cached, the screen says once, at the top, "Names need a one-time download" with a button (M18-02), and shows the id meanwhile.
- Times as people say them: "18 hours ago", "Nov 12", "last played".
- One reassurance per status, not a policy: "Your UI is backed up", "17 of 21 addons load on this version. 4 are Deadly Boss Mods raid packs for retail. Nothing to fix."
- Every caveat that the current screens print (modification time versus recorded time, `[verify]` marks, which command ran) moves under **About this data**, a closed disclosure at the bottom of the screen. Nothing is deleted; it moves.
  *Amended 2026-12-01 (M25-01):* on All characters the disclosure is **Where this comes from**, and the intro that repeated the cards is deleted, not moved: one sentence on how old the data is, when the page read it, and one line per file (its path from the game folder, a Copy button, when the game wrote it). It names no command. The table under the cards is gone too.
