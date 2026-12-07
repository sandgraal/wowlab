# M25-11 — The look: part review

Written by the conductor on 2026-12-07, when M25-01 to M25-10 had all
merged. The owner asked (2026-12-06) to keep going past this review without
waiting for it, so part 2 is already under way; this note is the record and
the list of what the look left behind.

## What shipped

| Ticket | What the player sees | PR |
|---|---|---|
| M25-01 | All characters: no hub table, one class icon per card, a race icon, "Where this comes from" with each file and when the game wrote it | #805 |
| M25-02 | "Install the wowlab addon" as a dialog on the roster: which game, each file new/replaced/unchanged, Install, Undo; refuses while WoW runs | #814 |
| M25-03 | The character banner: art across the width, one framed mark, a dark band with name, level, race, class, item level, last played, Choose art | #809 |
| M25-04 | "Use my image" in Choose art, and `wowlab art add` (ADR-0046's one write route) | #823 |
| M25-05 | Outbound links as one row of square site buttons, Profiles and Tools, with five sites' own icons (ADR-0045) and a keyless `/site-icon/` route; guild link in the banner; "Your links" under Edit links | #830 |
| M25-06 | Gear on a paperdoll, slots around the figure, tips on hover and focus | #821 |
| M25-07 | Character clean-up: profession chips, no action bar or Blizzard profile sections, one armory diff line, "Where this comes from" | #822 |
| M25-08 | Crew: Enemies and Friends cards and lists, with badges, records and actions | #816 |
| M25-09 | Crew lists that stay fast: 100 a page, met-twice by default, "Seen once (N)", class, level and last-seen filters, three new orders, and "Fetch portraits for this page" | #828 |
| M25-10 | Live: the match as a card with a won/lost banner and a row per opponent | #818 |

Beside the look, in the same days: M25-17/17T (the proposal checker), M25-18
(the keybind and macro writer), M25-20 (the advice packet), M25-24 (GitHub
addon updates), M25-27/45/46 (talents model, CLI, string decoder), M25-28,
M25-29, M25-30, M25-40 (lab-mcp) and M25-41 (addon fix commands).

## Screenshots

The ticket asked for a screenshot of each page. None are attached: the
owner tests each page on their own install as it merges, from the testing
guide (`docs/handoffs/M25-testing-while-away.md`, untracked). By the
owner's word on 2026-12-06 that covers M25-01, 02, 03, 06, 07, 08 and 10;
M25-04, 05 and 09 merged later and are still in the guide to test.
Screenshots from a constructed install would show less than the owner's
own data does.

## Decisions the owner made during the look

- 2026-12-06: page size does not matter ("i want to cram what i can into
  them"). The shell size budgets were raised twice (#824, #826) and then
  dropped (#827); UI tickets are built in full. The no-image-bytes checks
  stay.
- 2026-12-06: the ADR-0043 download cap is 200 MiB; no wowlab nemesis
  mark; match history readable over lab-mcp without the crew switch.

## What went wrong, and what changed

- Two PRs that passed CI alone turned main red together (#819 and #823,
  then #825's lost release-notes lines). #829 fixed main. #825 was merged
  before its suite had finished on the head it merged, by a merge that did
  not come from its shepherd (which merge path did it is not established:
  every merge here shows the owner's account). The shepherds wait for
  `Lint, typecheck, tests` by name, which is what caught it.
- The 55-minute suite and a shared release-notes block make every merge
  touch the same lines; shepherds now regenerate UI_PARITY.md with `--out`
  and keep one "Since v0.6.0" block on every merge of main.

## Follow-ups

Filed as M25-52 (small items from the look's reviews, one ticket, split if
it grows) and M25-53 (the crew book keeps race and sex by their
language-independent names). Both are in `docs/BACKLOG.md`.

## The next part

The tickets for part 2 were drafted in the backlog on 2026-12-01 and the
owner's "full force" stands, so the conductor dispatched the first batch at
once: M25-47 (talents on the character page), M25-13 (one timeline),
M25-21 (the Addons table), M25-22 (addon health scan), M25-16 (three.js and
a viewer) and M25-19 (the Keybinds tab). The rest follow as these land.
