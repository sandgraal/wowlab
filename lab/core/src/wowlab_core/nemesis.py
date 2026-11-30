"""nemesis: the record against each opponent, who is a nemesis and who is
a rival team (docs/LAB_PLAN.md §21.3, M22-03).

Pure: no database, no install, no clock. The input is a list of fights,
one for each source row that put a player against you; the output is each
player's record, added up from those fights and nothing else, so every
count can be traced back to the rows it came from (`Fight.source` and
`Fight.row`).

The record keeps two parts apart (owner ruling, 2026-11-23):

- **Personal**: killing blows between the two of you, yours on them
  (`kills`) and theirs on you (`deaths`). It decides the **nemesis**
  (`is_nemesis`, `NEMESIS_RULE`).
- **Team**: battleground and arena results, your side's wins and losses in
  the matches you played against them. It decides the **rival team**
  (`is_rival`, `RIVAL_RULE`), and never the nemesis.

Four sources feed it today; each is read by `crewdb` from wowlab's own
crew database:

- **A battleground or arena match** (`match`), from the game's scoreboard:
  one fight with every player on the other side, carrying only its team
  result (your side's win or loss; none when the client gave no winner). A
  solo shuffle has no sides, so it puts no one against you.
- **An open-world encounter** (`world`), from a combat log `crew scan-log`
  read: one fight with each player who fought you in it, carrying only
  killing blows: yours on them and theirs on you. A trade counts both.

- **A fight the Spy addon recorded** (`spy`, M22-02), from its saved
  `Encounters` list: one fight with the player Spy named, carrying at most
  a killing blow. A win Spy counted as your own kill or your pet's is yours
  on them; a win it credits to your group (a party or raid member's kill:
  every one in a battleground) or only guesses (a probable win) is
  neither; a loss is theirs on you, whether Spy read it from the death
  recap or guessed it from who had you targeted. Spy's own running counts
  (`wins`, `loses`) are not fights and are never added. `crewdb` leaves out
  a Spy fight that falls within an open-world encounter a combat log gave
  with that player, so the same fight is not counted twice; one in the
  window before a kept match with them on the other side is part of that
  match, and its killing blow folds into the match's fight, unless the
  combat log gave that match killing blows (below): then Spy's for it drop
  out and the log's count instead.
- **A battleground's combat log** (M22-15), read by `crew scan-log`: your
  killing blows on players there (a `PARTY_KILL` by you or your pet) and
  your deaths to them (a `UNIT_DIED` of your GUID credited to the hostile
  player whose hit killed you, else who last damaged you within 30 s).
  `crewdb` joins each to the kept match on the same map nearest in time;
  with the player on that match's other side it is not a fight of its own
  but folds into that match's fight (`kills`, `deaths`, `log_lines`), so the
  match stays one fight; any other is a `battleground` fight of its own,
  carrying only killing blows. Each traces to its log line (`log_lines`,
  `crewdb.battleground_kills`).

A further source plugs in as one more list of fights: a reader that turns
its rows into `Fight`s with a new `Source` value, handed to `records` with
the others. A fight carries killing blows, a team result, or both. Nothing
else here changes for them.

Both rules, and their words, live here and nowhere else, so changing a
rule is one edit.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# ─── the rules ───────────────────────────────────────────────────────────────

# How many times a player must have killed you to be a nemesis.
NEMESIS_DEATHS = 3
# How many matches their side must have won against yours to be a rival team.
RIVAL_LOSSES = 3

# Each rule in words, for every help text, report and page that names it.
NEMESIS_RULE = (
    f"A nemesis is a player who has killed you at least {NEMESIS_DEATHS} times, and more "
    "often than you have killed them."
)
RIVAL_RULE = (
    f"A rival team is a player whose side has beaten yours in at least {RIVAL_LOSSES} "
    "battleground or arena matches, and more often than your side has beaten theirs."
)


def is_nemesis(kills: int, deaths: int) -> bool:
    """The nemesis rule (`NEMESIS_RULE`): their killing blows on you
    (`deaths`) at least `NEMESIS_DEATHS`, and more than yours on them
    (`kills`)."""
    return deaths >= NEMESIS_DEATHS and deaths > kills


def is_rival(wins: int, losses: int) -> bool:
    """The rival-team rule (`RIVAL_RULE`): your side's losses to theirs at
    least `RIVAL_LOSSES`, and more than its wins."""
    return losses >= RIVAL_LOSSES and losses > wins


# What counts, in words, for the notes that explain a record.
HOW_COUNTED = (
    "A fight is a battleground or arena match with them on the other side, an open-world "
    "encounter from a combat log in which they fought you, killing blows a combat log showed "
    "between you in a battleground or arena with no kept match against them, or a fight the "
    "Spy addon recorded (one a combat log also kept counts once, and one within a kept match "
    "counts in that match, its killing blow kept). In a match whose combat log wowlab read, "
    "the killing blows count from the log and Spy's from then on are not added, and a Spy loss "
    "at the time of a death a combat log kept is that death, counted once. A death the log "
    "credits to the player who hit you last within 30 seconds, when it shows no killing hit, "
    "counts as their killing blow on you, as in the open world; no battleground's combat log "
    "has been checked yet, so how the game writes killing blows and deaths there has not been "
    "confirmed. Killing blows between the two of you decide a nemesis: a fight Spy recorded as "
    "your own or your pet's kill counts "
    "as your killing blow, and one recorded as your death as theirs, though Spy guesses some "
    "of those from who had you targeted; a kill Spy credits to your group, and a win it only "
    "guesses, count as neither. Spy's own running counts are shown apart and never added. The "
    "matches your side won or lost against theirs decide a rival team, and never a nemesis."
)

# ─── the input ───────────────────────────────────────────────────────────────

# Where a fight came from. A new source adds a value here and a reader.
# The killing blows of a battleground's combat log (M22-15) within a kept
# match against that player are not a new fight: they fold into that
# match's fight (its `kills` and `deaths` beside its `team`), so a match
# stays one fight per player; only those no kept match took are
# `battleground` fights.
Source = Literal["match", "world", "battleground", "spy"]
Result = Literal["win", "loss"]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Fight(_Model):
    """One player against you in one source row: the player's stored key,
    the source (`match`, `world`, `battleground` or `spy`), the row's id in
    that source (a match's, an open-world encounter's, the first battleground
    killing blow's or a Spy fight's id in wowlab's crew database), when it
    started (`at`, seconds since the epoch), the map or zone as the client
    named it (none for a Spy fight); the personal part, your killing blows on
    them (`kills`) and theirs on you (`deaths`); and the team part, your
    side's result against theirs (`team`: `win`, `loss`, or None when the
    row has no team result or the client gave no winner). `log_lines`
    (M22-15): the ids of the battleground killing blows read from a combat
    log that `kills` and `deaths` count, each traced to its log line by
    `crewdb.battleground_kills`; empty when none came from a log."""

    key: str
    source: Source
    row: int
    at: int
    place: str | None = None
    kills: int = 0
    deaths: int = 0
    team: Result | None = None
    log_lines: list[int] = Field(default_factory=list)


def team_result(won: bool | None) -> Result | None:
    """A match's result against each player on the other side: your side's
    win or loss; None when the client gave no winner."""
    if won is None:
        return None
    return "win" if won else "loss"


# ─── the record ──────────────────────────────────────────────────────────────


class Personal(_Model):
    """Killing blows between the two of you: yours on them (`kills`),
    theirs on you (`deaths`), and whether they are your nemesis."""

    kills: int = 0
    deaths: int = 0
    nemesis: bool = False


class Team(_Model):
    """The matches you played against them that had a winner: your side's
    wins and losses against theirs, and whether they are a rival team."""

    wins: int = 0
    losses: int = 0
    rival: bool = False


class Record(_Model):
    """One player's record against you, for a player with at least one
    fight (a player with none has no record: None, `null` in JSON): the
    fights, the start of the first and of the latest (`first`, `last`), how many fights
    each source gave (`sources`, by source name: `match`, `world`, `battleground`,
    `spy`), and the
    two parts, `personal` and `team`, kept apart."""

    fights: int = 0
    first: int | None = None
    last: int | None = None
    sources: dict[str, int] = Field(default_factory=dict)
    personal: Personal = Field(default_factory=Personal)
    team: Team = Field(default_factory=Team)


@dataclasses.dataclass(frozen=True, slots=True)
class Tally:
    """One player's fights from one source, already added up: what a
    database reader totals with one `GROUP BY` per source, and what
    `tally_of` totals from `Fight`s. `first` and `last` are the start of
    the first and of the latest fight."""

    key: str
    source: str
    fights: int
    kills: int
    deaths: int
    wins: int
    losses: int
    first: int
    last: int


def tally_of(fights: Iterable[Fight]) -> list[Tally]:
    """The fights given, added up by player and source."""
    sums: dict[tuple[str, str], list[int]] = {}
    for f in fights:
        held = sums.get((f.key, f.source))
        if held is None:
            sums[(f.key, f.source)] = [
                1,
                f.kills,
                f.deaths,
                f.team == "win",
                f.team == "loss",
                f.at,
                f.at,
            ]
            continue
        held[0] += 1
        held[1] += f.kills
        held[2] += f.deaths
        held[3] += f.team == "win"
        held[4] += f.team == "loss"
        held[5] = min(held[5], f.at)
        held[6] = max(held[6], f.at)
    return [Tally(key, source, *map(int, v)) for (key, source), v in sums.items()]


def record_from(tallies: Iterable[Tally]) -> Record | None:
    """The record one player's tallies add up to (one per source); None for
    none: a player with no fight has no record."""
    n = kills = deaths = wins = losses = 0
    first: int | None = None
    last: int | None = None
    sources: dict[str, int] = {}
    for t in tallies:
        n += t.fights
        kills += t.kills
        deaths += t.deaths
        wins += t.wins
        losses += t.losses
        first = t.first if first is None else min(first, t.first)
        last = t.last if last is None else max(last, t.last)
        sources[t.source] = sources.get(t.source, 0) + t.fights
    if n == 0:
        return None
    # One validation of the whole nested record (a crew read builds one per
    # player, 20,000 at the cap): measured faster than building the three
    # models one by one.
    return Record.model_validate(
        {
            "fights": n,
            "first": first,
            "last": last,
            "sources": dict(sorted(sources.items())),
            "personal": {"kills": kills, "deaths": deaths, "nemesis": is_nemesis(kills, deaths)},
            "team": {"wins": wins, "losses": losses, "rival": is_rival(wins, losses)},
        }
    )


def records_from(tallies: Iterable[Tally]) -> dict[str, Record]:
    """Each player's record, by stored key, from every source's tallies
    together. A player with no fight has no entry."""
    by_key: dict[str, list[Tally]] = {}
    for t in tallies:
        by_key.setdefault(t.key, []).append(t)
    out: dict[str, Record] = {}
    for key, found in by_key.items():
        record = record_from(found)
        if record is not None:
            out[key] = record
    return out


def record_of(fights: Iterable[Fight]) -> Record | None:
    """The record the fights given add up to (all of one player's); None
    for no fight."""
    return record_from(tally_of(fights))


def records(*sources: Iterable[Fight]) -> dict[str, Record]:
    """Each player's record, by stored key, from every source's fights
    together. A player with no fight has no entry."""
    return records_from(t for fights in sources for t in tally_of(fights))


def nemesis_order(record: Record | None, key: str) -> tuple[int, int, str]:
    """Most killed by them first, then the fewest of your killing blows on
    them, then by stored key; no record counts as none of either."""
    if record is None:
        return (0, 0, key)
    return (-record.personal.deaths, record.personal.kills, key)


def rival_order(record: Record | None, key: str) -> tuple[int, int, str]:
    """Most team losses to them first, then the fewest team wins over them,
    then by stored key; no record counts as none of either."""
    if record is None:
        return (0, 0, key)
    return (-record.team.losses, record.team.wins, key)
