"""`wowlab char pvp` (M25-39): one character's PvP record and notable
fights, for the Character page's Codex.

It reads what wowlab's crew database already keeps (`crewdb`, under the
user data directory). It never syncs the book; when the database is older
than this version of wowlab, opening it brings it up to the current schema
(a copy is kept first). It reads the battleground and arena results of the
game account's
crew book (the book is the game account's, and does not say which
character played a match, so these are every character's), and this
character's open-world encounters and battleground killing blows, which a
combat log ties to the character by its game id (the lab-addon's record of
it). The game id is only compared; it is never printed or returned. A
notable fight is an open-world encounter with a killing blow by a player
either way; the first kill on record is read over all of them.
"""

import time
from collections.abc import Sequence
from typing import TYPE_CHECKING, Literal

from wowlab_core import labaddon
from wowlab_core.cli._cmd_char import _picked_words
from wowlab_core.cli._common import (
    AccountOpt,
    CharacterOpt,
    FlavorOpt,
    JsonOpt,
    NotesOpt,
    RootOpt,
    _account_words,
    _emit,
    _handled,
    _is_lab_file,
    _lab_char_file,
    _listed,
    _open_char,
    _Out,
    _plural,
    _say,
    _say_notes,
    _say_prose,
    _select_account,
    char_app,
)

if TYPE_CHECKING:
    # The crew reader is imported only when `char pvp` runs, so no other
    # command loads it (test_cli_crew.py, test_crewdb.py).
    from wowlab_core import crewdb

PVP_FIGHTS_SHOWN = 25
"""`char pvp` lists at most this many notable fights, the newest
(`fights_total` counts them all)."""

PvpDatabase = Literal["read", "none", "unreadable"]
PvpKind = Literal["bg", "arena", "shuffle"]


class PvpMatchTally(_Out):
    """The matches of one kind wowlab's crew database keeps for the game
    account: how many, how many your side won and lost, and how many have no
    winner recorded (every solo shuffle: its sides change each round)."""

    kind: PvpKind
    played: int
    won: int
    lost: int
    no_winner: int


class PvpFight(_Out):
    """One notable fight of this character: an open-world encounter with a
    killing blow either way, from a combat log `crew scan-log` read. `at` and
    `end` are seconds since the epoch; the players are stored keys
    (`Name-Realm`): those who fought you (`foes`), those you killed
    (`your_kills`) and those who killed you (`killed_you`). `words` is the
    line the text output prints, without its date."""

    at: int
    end: int
    zone: str | None
    died: bool
    foes: list[str]
    your_kills: list[str]
    killed_you: list[str]
    words: str


class PvpFirstKill(_Out):
    """The earliest killing blow of this character's on another player in
    the open world that wowlab keeps, over every notable fight (not only
    those `fights` lists): when the encounter began (`at`, seconds since the
    epoch), its zone, and the stored key of the player killed (`foe`; the
    first of them when the encounter holds several)."""

    at: int
    zone: str | None
    foe: str


class CharPvpReport(_Out):
    """`wowlab char pvp --json` (M25-39): one character's PvP record from
    wowlab's crew database, read without a sync.

    `matches` counts the game account's battlegrounds, arenas and solo
    shuffles by kind (`matches_scope` is always `account`: the crew book does
    not say which character played a match). `world_encounters`,
    `world_kills` and `world_deaths` are this character's open-world
    encounters and the killing blows in them, yours and theirs;
    `battleground_kills` and `battleground_deaths` the killing blows its
    battleground and arena combat logs show. Those five are null when the
    record holds no game id for the character (`character_absent` says why).
    `fights` are its notable fights, newest first, at most 25
    (`fights_total` counts them); `first_kill` is its first killing blow on
    a player over all of them, null with none. `database` is `read`, `none` (no crew
    database yet) or `unreadable` (`database_words` says why); without a
    database every count is 0. `words` is the line the text output opens
    with and `lines` the lines under it."""

    flavor_folder: str
    account: str
    character: str  # "<realm folder>/<character folder>"
    chosen_by: Literal["--character", "latest"]
    file: str
    database: PvpDatabase
    database_words: str | None
    matches_scope: Literal["account"] = "account"
    matches: list[PvpMatchTally]
    character_absent: str | None
    world_encounters: int | None
    world_kills: int | None
    world_deaths: int | None
    battleground_kills: int | None
    battleground_deaths: int | None
    fights: list[PvpFight]
    fights_total: int
    first_kill: PvpFirstKill | None = None
    words: str
    lines: list[str]
    notes: list[str]


_PVP_NOTES = [
    "The battleground and arena results are those of every character of this game account: "
    "the crew book keeps the account's matches and does not say which character played.",
    "Open-world fights and battleground killing blows come from the combat logs `wowlab crew "
    "scan-log` read, tied to this character by its game id; turn on combat logging in the "
    "game and run it after you play.",
    "This reads wowlab's crew database as the last `wowlab crew list` or `crew sync` left it; "
    "run one of them to add the matches the game saved since.",
]

_PVP_NO_GUID = (
    "this record does not hold the character's game id, so its own fights cannot be told "
    "apart; log in and out on it with a current lab-addon (wowlab addon install lab updates it)"
)


def _pvp_guid_of(record: labaddon.CharDB) -> tuple[str | None, str | None]:
    """The character's game id from its record, or None and why."""
    if isinstance(record, labaddon.CharDBV5) and isinstance(record.identity, labaddon.IdentityV5):
        guid = record.identity.guid
        from wowlab_core import crewbook

        if isinstance(guid, str) and crewbook.guid_shaped(guid):
            return guid, None
    return None, _PVP_NO_GUID


def _pvp_date(seconds: int) -> str:
    try:
        return time.strftime("%Y-%m-%d", time.localtime(seconds))
    except (OverflowError, OSError, ValueError):
        return "a date this computer cannot show"


def _pvp_names(keys: Sequence[str]) -> str:
    if len(keys) <= 1:
        return "".join(keys)
    return ", ".join(keys[:-1]) + " and " + keys[-1]


def _pvp_fight_words(e: "crewdb.CrewWorldEncounterRow") -> str:
    where = e.zone if e.zone else "a zone not recorded"
    parts = []
    if e.your_kills:
        parts.append(f"you killed {_pvp_names(e.your_kills)}")
    if e.killed_you:
        parts.append(f"{_pvp_names(e.killed_you)} killed you")
    elif e.died:
        parts.append("you died")
    return f"In {where}: " + "; ".join(parts)


def _pvp_tallies(found: "Sequence[crewdb.CrewMatchRow]") -> list[PvpMatchTally]:
    out: list[PvpMatchTally] = []
    for kind in ("bg", "arena", "shuffle"):
        mine = [m for m in found if m.kind == kind]
        if not mine:
            continue
        won = sum(1 for m in mine if m.won is True)
        lost = sum(1 for m in mine if m.won is False)
        out.append(
            PvpMatchTally(
                kind=kind,
                played=len(mine),
                won=won,
                lost=lost,
                no_winner=len(mine) - won - lost,
            )
        )
    return out


_PVP_KIND_WORDS = {
    "bg": ("battleground", "battlegrounds"),
    "arena": ("arena match", "arena matches"),
    "shuffle": ("solo shuffle", "solo shuffles"),
}


def _pvp_tally_line(t: PvpMatchTally) -> str:
    one, many = _PVP_KIND_WORDS[t.kind]
    head = f"{t.played} {one if t.played == 1 else many}"
    if t.kind == "shuffle":
        return f"  {head}: no one result, the sides change each round"
    rest = f"{t.won} won, {t.lost} lost"
    if t.no_winner:
        rest += f", {t.no_winner} with no winner recorded"
    return f"  {head}: {rest}"


@char_app.command("pvp", short_help="One character's PvP record and notable fights.")
@_handled
def char_pvp(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """One character's PvP record from wowlab's crew database: the game
    account's battleground and arena results, and this character's
    open-world fights and battleground killing blows from the combat logs
    `crew scan-log` read, with its notable fights, newest first. Without
    --character, the character whose WowLab.lua was written last. It never
    syncs the book; when the database is older than this version of wowlab,
    opening it brings it up to the current schema (a copy is kept first).

    \f
    JSON: CharPvpReport."""
    _, chosen, lay = _open_char(root, flavor, account)
    acct = _select_account(lay, account)
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    target, how, tie = _lab_char_file(acct, files, character)
    record = _listed(labaddon.read_char, lay, target.path)
    guid, absent = _pvp_guid_of(record)

    database: PvpDatabase = "read"
    database_words: str | None = None
    from wowlab_core import crewdb

    found: list[crewdb.CrewMatchRow] = []
    encounters: list[crewdb.CrewWorldEncounterRow] = []
    blows: list[crewdb.CrewBattlegroundKillRow] = []
    try:
        if not crewdb.database_path(chosen.folder, acct.folder).is_file():
            database = "none"
            database_words = (
                "wowlab keeps no crew database for this game account yet; turn on the crew "
                "book in the game, then run wowlab crew list"
            )
        else:
            found = crewdb.matches(chosen.folder, acct.folder)
            if guid is not None:
                encounters = [
                    e
                    for e in crewdb.world_encounters(chosen.folder, acct.folder)
                    if e.owner_guid == guid
                ]
                blows = [
                    b
                    for b in crewdb.battleground_kills(chosen.folder, acct.folder)
                    if b.owner_guid == guid
                ]
    except crewdb.CrewDbError as exc:
        database, database_words = "unreadable", str(exc)
        found, encounters, blows = [], [], []

    # A notable fight has a killing blow by a player either way: a death no
    # player is credited with is not one.
    notable = [e for e in encounters if e.your_kills or e.killed_you]
    notable.sort(key=lambda e: e.start, reverse=True)
    killed = [e for e in notable if e.your_kills]
    first = min(killed, key=lambda e: e.start) if killed else None
    first_kill = (
        PvpFirstKill(at=first.start, zone=first.zone, foe=first.your_kills[0])
        if first is not None
        else None
    )
    fights = [
        PvpFight(
            at=e.start,
            end=e.end,
            zone=e.zone,
            died=e.died,
            foes=e.foes,
            your_kills=e.your_kills,
            killed_you=e.killed_you,
            words=_pvp_fight_words(e),
        )
        for e in notable[:PVP_FIGHTS_SHOWN]
    ]
    own = guid is not None
    tallies = _pvp_tallies(found)
    who = f"{target.realm_folder}/{target.character_folder}"
    words = f"PvP record of {who}" + (
        f", from wowlab's crew database: {len(found)} "
        f"{'match' if len(found) == 1 else 'matches'} for the game account."
        if database == "read"
        else "."
    )
    lines: list[str] = []
    if database != "read":
        lines.append(f"No PvP record: {database_words}.")
    else:
        lines.append("Battlegrounds and arenas, every character of this game account:")
        lines += [_pvp_tally_line(t) for t in tallies] or ["  none kept"]
        if not own:
            lines.append(f"This character's own fights: not known: {absent}.")
        else:
            kills = sum(len(e.your_kills) for e in encounters)
            deaths = sum(len(e.killed_you) for e in encounters)
            lines.append(
                f"This character in the open world: {_plural(len(encounters), 'encounter')}, "
                f"{_plural(kills, 'killing blow')} yours, {_plural(deaths, 'death')} to players."
            )
            bg_kills = sum(1 for b in blows if b.kind == "kill")
            lines.append(
                f"This character in battlegrounds and arenas, from its combat logs: "
                f"{_plural(bg_kills, 'killing blow')} yours, "
                f"{_plural(len(blows) - bg_kills, 'death')} to players."
            )
            if fights:
                more = len(notable) - len(fights)
                lines.append(
                    "Notable fights, newest first"
                    + (f" ({len(fights)} of {len(notable)}):" if more else ":")
                )
                lines += [f"  {_pvp_date(f.at)} {f.words}" for f in fights]
            if first_kill is not None:
                where = first_kill.zone if first_kill.zone else "a zone not recorded"
                lines.append(
                    f"First killing blow on record: {_pvp_date(first_kill.at)} in {where}, "
                    f"on {first_kill.foe}."
                )
    report = CharPvpReport(
        flavor_folder=chosen.folder,
        account=acct.folder,
        character=who,
        chosen_by=how,
        file=target.path,
        database=database,
        database_words=database_words,
        matches=tallies,
        character_absent=absent,
        world_encounters=len(encounters) if own else None,
        world_kills=sum(len(e.your_kills) for e in encounters) if own else None,
        world_deaths=sum(len(e.killed_you) for e in encounters) if own else None,
        battleground_kills=sum(1 for b in blows if b.kind == "kill") if own else None,
        battleground_deaths=sum(1 for b in blows if b.kind != "kill") if own else None,
        fights=fights,
        fights_total=len(notable),
        first_kill=first_kill,
        words=words,
        lines=lines,
        notes=list(_PVP_NOTES),
    )
    if json_out:
        _emit(report)
        return
    held = [*_account_words(acct), target.path]
    _say_prose(
        f"Character: {who} in account {acct.folder}{_picked_words(how, tie)}",
        keep=held,
    )
    _say_prose(words, keep=held)
    for line in lines:
        _say(line)
    _say_notes(report.notes, notes_out, keep=held)
