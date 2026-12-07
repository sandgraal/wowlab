"""`wowlab crew list` and `crew show` (docs/LAB_PLAN.md §20.2, M19-02);
`crew forget`, `crew rate` and `crew note` (§20.3, M19-03); `crew matches`
and the match filters of `crew list` (§21.3, "Reading", M20-09); `crew
scan-log`, `crew list --world` and `crew matches --world` (§21.3, M20-18).

`list` and `show` read the crew book (`crewbook`) from a game account's
`WowLab.lua` and write nothing anywhere. `forget`, `rate` and `note` change
it only through the write gate (`guard`): the bytes they write are a
targeted edit of the parsed file (`crewedit`), shown as a plan, confirmed,
and pinned with `--expect`. Each takes `--flavor` and `--account` as `char`
does; with several books to choose from and none named, the candidates are
listed and the command exits 2. Every name, realm, guild, instance name and
note in the book is other people's text (or the player's own note): it is
printed only through `_say`, which escapes C0, C1 and bidi controls, never
through the player-copy rewriting wowlab's own sentences go through; `--json`
is ASCII-escaped as everywhere.
"""

import contextlib
import hashlib
import json
import os
import re
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal, NoReturn

import pydantic
import typer

from wowlab_core import (
    bnet,
    combatlog,
    crewbook,
    crewchat,
    crewdb,
    crewedit,
    desktable,
    guard,
    install,
    labaddon,
    layout,
    links,
    luadata,
    nemesis,
    pictures,
    region,
    snapshot,
    spy,
    worldpvp,
)

if TYPE_CHECKING:
    from wowlab_core import maptable
from wowlab_core.cli._common import (
    CREW_BOOK_SENTENCE,
    EXIT_ERROR,
    EXIT_REFUSED,
    EXIT_USAGE,
    AccountOpt,
    CliError,
    FlavorOpt,
    JsonOpt,
    NotesOpt,
    RootOpt,
    YesOpt,
    _bytes,
    _confirm,
    _discover,
    _emit,
    _given_flavor,
    _handled,
    _is_lab_file,
    _listed,
    _map_table,
    _map_table_line,
    _Out,
    _plural,
    _region_fields,
    _region_text,
    _Report,
    _say,
    _say_err,
    _say_notes,
    _select_account,
    _select_flavor,
    crew_app,
)
from wowlab_core.errors import WowlabError
from wowlab_core.region import Region

# ─── crew ────────────────────────────────────────────────────────────────────

_AS_OF = "as of your last logout or /reload"
_NOT_LISTED = "not in the game's list"
_TURN_ON = "Turn it on in game with /wowlab crew on."
_CREW_NOTES = [
    "The book knows names, not people: a player who renames or moves realm appears as a new "
    "entry, and someone else may later take a name you rated.",
    "Each game account has its own book, and so does each flavor folder.",
    "The role is the last one a group gave them; which roles this game version reports is "
    "not yet confirmed.",
    "The class is the game's internal name for it (MAGE, PRIEST, ...), as the game gave it.",
    "Dates are in this computer's time zone.",
    nemesis.HOW_COUNTED,
    "What the Spy addon saw is Spy's own, and wowlab takes it only while the crew book is on. "
    "The place is where your character was when Spy last placed the player, which can be "
    "earlier than when it last saw them; inside a dungeon Spy names the dungeon but keeps its "
    "last outdoor map position. With Spy's option to take rows other Spy users share, a row's "
    "time and place may be another user's. A sighting is kept for each sync that found Spy had "
    "seen them again. wowlab reads Spy's files and never changes them.",
    "How wowlab reads Spy's kill-on-sight list, counts and fights has not yet been checked "
    "against a real Spy file. Some of the losses Spy records are guesses from who had you "
    "targeted. A fight Spy recorded within, or in the hour before the end of, a battleground "
    "or arena match wowlab keeps against that player counts in that match, its killing blow "
    "kept, unless wowlab read that match's combat log: then the log's killing blows count for "
    "it instead of Spy's; that a battleground is over within the hour is a guess wowlab has not "
    "checked yet.",
]
_MATCH_NOTE = (
    "A match is kept only when you stayed in it until the scoreboard showed its end. With you "
    "and against you are the teams of that match, not factions."
)
_MATCH_NOTES = [*_CREW_NOTES, _MATCH_NOTE]
# `crew show`'s profile links (M21-05), said once behind --notes.
_LINKS_NOTE = (
    "The profile links are addresses to open in your browser; wowlab itself requests nothing "
    "from those sites. Each uses the region a combat log gave the player, or else the one "
    "your game's settings name, which wowlab assumes is theirs."
)
_SHOW_NOTES = [*_CREW_NOTES, _LINKS_NOTE]
# `crew list --sort`: the book's own orders (`last`, `met`, `name`) and the
# database's: `faced` and `allied` (M20-09), `world`, latest open-world
# encounter first (M20-18), and `deaths` and `team_losses`, most killed by
# them and most team losses to them first (M22-03).
# M22-02 adds `spy`, the latest sighting by the Spy addon first.
# M25-09 adds `meetings` (most times met first, as `--min-met` counts them),
# `seen` (latest seen anywhere first: a group, a match, an open-world fight
# or a Spy sighting) and `record` (most fights against them first).
CrewSort = Literal[
    "last",
    "met",
    "name",
    "faced",
    "allied",
    "world",
    "deaths",
    "team_losses",
    "spy",
    "meetings",
    "seen",
    "record",
]


class CrewPlace(_Out):
    """One game account folder a crew command looked in: its flavor folder,
    the account folder, the account `WowLab.lua` (relative to the flavor
    folder; None when there is none), and whether the file holds a crew
    book (True), holds none (False), or could not be read (None)."""

    flavor_folder: str
    account: str
    file: str | None
    holds_book: bool | None


class CrewReport(_Out):
    """`wowlab crew list --json`: the crew book of one game account, as of
    the last logout or /reload. `state` is `not_turned_on`, `off` (kept,
    not recording) or `on`. `players` are the ones shown, filtered and in
    the order the text lists them; `total` counts every player the book
    holds; `unread` lists each entry that could not be read, with its key
    and why. With no book in any account looked in, `flavor_folder`,
    `account` and `file` are None and `places` lists where wowlab looked.
    `words` is the sentence the text output opens with (the book's state,
    or that it was never turned on and how to turn it on in game); `keeps`
    is what the crew book keeps and where, as `crew --help` says it.

    The players are read from wowlab's crew database after a sync of the
    book (`sync`: what the sync did and, when it did not run, why; None when
    there was no book to sync). Each player's `in_game_list` is false for
    one the game's list no longer holds, whom only the database keeps.
    `total` counts the players the database keeps and the book's unread
    entries."""

    flavor_folder: str | None
    account: str | None
    file: str | None
    state: crewbook.State
    schema_number: int | None
    started: int | None
    probe_loads: int | None
    skipped: int | None
    current_count: int
    # M21-11: reads of a group member skipped for no second name or realm,
    # since the book was started (the book's count; reads, not players).
    no_second: int | None = None
    total: int
    # The order in use: the --sort given, else the view's own (M22-03).
    sort: CrewSort
    rated: crewbook.RatedFilter | None
    noted: bool
    search: str | None
    players: list[crewdb.CrewRow]
    unread: list[crewbook.UnreadEntry]
    places: list[CrewPlace]
    words: str
    keeps: str
    notes: list[str]
    # M22-03: only your nemeses (`nemeses`, most killed by them first) and
    # only rival teams (`rivals`, most team losses to them first), unless
    # `sort` says otherwise; `nemesis_rule` and `rival_rule` are the two
    # rules in words, as `--nemeses` and `--rivals` name them. Each player's
    # record is its `record`, with `personal` and `team` kept apart, or
    # null for a player with no fight.
    nemeses: bool = False
    rivals: bool = False
    nemesis_rule: str = nemesis.NEMESIS_RULE
    rival_rule: str = nemesis.RIVAL_RULE
    sync: crewdb.SyncOutcome | None = None
    # M22-02: what taking the Spy addon's saved data did (None when it did
    # not run: no book, or a book not on), and the filter `spy`:
    # only players Spy saw, latest sighting first unless `sort` says
    # otherwise. Each player's `spy` is what Spy saw of them, or null.
    spy_sync: crewdb.SpySyncOutcome | None = None
    spy: bool = False
    # The match filters (§21.3, "Reading", M20-09): only players who were
    # against you (`faced`) or with you (`allied`) in a match the database
    # counts, in a match on a map whose name holds `map`, and whose latest
    # group or match is on or after the date `since` (YYYY-MM-DD).
    faced: bool = False
    allied: bool = False
    map: str | None = None
    since: str | None = None
    # M20-18: only players met in the open world (from a combat log `crew
    # scan-log` read), latest open-world encounter first.
    world: bool = False
    # M21-02: the region the flavor's Config.wtf names (its `portal`
    # setting as the client last wrote it: `us`, `eu`, `kr`, `tw` or `cn`),
    # which every player row carries as `region`, since wowlab assumes every
    # player is in your region (not yet confirmed); when
    # it is None, `region_absent` says why. Both None when no book was
    # chosen.
    region: Region | None = None
    region_absent: str | None = None
    # M22-12 fix round 1: what the book says of the chat lines it did not
    # keep (a sender's name that gave no key, by shape; a value the game
    # marked secret), as the text output prints it; empty when none.
    chat_not_kept: list[str] = pydantic.Field(default_factory=list)
    # M25-09, a list in pages: `matched` counts the players every filter
    # passes (before `offset` and `limit`), so `players` is the page of them
    # from `offset` on, at most `limit` long (None: no limit). With
    # `min_met`, only players met at least that many times (as the
    # `meetings` order counts them), or rated, noted or marked (a nemesis,
    # a rival team, on Spy's kill-on-sight list); `below_min_met` counts the
    # players every other filter passes whom `min_met` leaves out (0
    # without it). `seen_since`, `class_token`, `min_level` and `max_level`
    # are the last-seen, class and level filters as given (`seen_since`:
    # last seen anywhere on or after that date, YYYY-MM-DD, as the `seen`
    # order counts it).
    matched: int = 0
    offset: int = 0
    limit: int | None = None
    min_met: int | None = None
    below_min_met: int = 0
    seen_since: str | None = None
    class_token: str | None = None
    min_level: int | None = None
    max_level: int | None = None


class CrewShowReport(_Out):
    """`wowlab crew show --json`: everything the book keeps about one
    player (`player`, None when the book was never turned on), and the key
    as typed (`typed`). `lines` are the lines the text output prints:
    the player and every field kept, or the one sentence of a book never
    turned on. The player is read from wowlab's crew database after a sync
    (`sync`, as in `CrewReport`). Their record against you is
    `player.record`; `fights` are the rows it is added up from, oldest
    first within each source; `nemesis_rule` and `rival_rule` say when
    they are a nemesis and a rival team."""

    flavor_folder: str | None
    account: str | None
    file: str | None
    state: crewbook.State
    typed: str
    player: crewdb.CrewRow | None
    places: list[CrewPlace]
    lines: list[str]
    notes: list[str]
    # M22-03: the fights `player.record` adds up, and the two rules.
    fights: list[nemesis.Fight] = pydantic.Field(default_factory=list)
    # M22-15: their battleground killing blows from combat logs, each traced
    # to its log line (`fights`' `log_lines` name them by `kill_id`).
    battleground_kills: list[crewdb.CrewBattlegroundKillRow] = pydantic.Field(default_factory=list)
    # M22-12: their whispers, group invites and Trade-channel lines as
    # wowlab's crew database keeps them (each kept only while its switch in
    # the game was on), newest first; empty without a player.
    messages: crewdb.CrewChatRows = pydantic.Field(default_factory=crewdb.CrewChatRows)
    # M22-12 fix round 1: the lines the text output prints for `messages`
    # (kept out of `lines`, which the page draws apart from its Messages
    # panel), and what the book says of the chat lines it did not keep.
    message_lines: list[str] = pydantic.Field(default_factory=list)
    chat_not_kept: list[str] = pydantic.Field(default_factory=list)
    nemesis_rule: str = nemesis.NEMESIS_RULE
    rival_rule: str = nemesis.RIVAL_RULE
    sync: crewdb.SyncOutcome | None = None
    # M22-02: as in `CrewReport`; what Spy saw of them is `player.spy`.
    spy_sync: crewdb.SpySyncOutcome | None = None
    # M21-02: as in `CrewReport`.
    region: Region | None = None
    region_absent: str | None = None


class _Opened:
    """The book a crew command reads, and where it looked."""

    def __init__(
        self,
        place: CrewPlace | None,
        book: crewbook.CrewBook,
        places: list[CrewPlace],
        where: tuple[install.Flavor, layout.Layout] | None = None,
        data: bytes | None = None,
    ) -> None:
        self.place = place
        self.book = book
        self.places = places
        # The flavor and its layout the chosen book is in, for a write.
        self.where = where
        # The bytes of the chosen book's WowLab.lua, as read (None: no file).
        self.data = data
        # What the sync of the Spy addon's data did (M22-02); None when it
        # did not run.
        self.spy_sync: crewdb.SpySyncOutcome | None = None


_READ_ERRORS = (WowlabError, luadata.LuaDataError, OSError)


def _flavors(inst: install.Install, flavor: str | None) -> list[install.Flavor]:
    """The flavor named (`--flavor`, `$WOWLAB_FLAVOR`), the only one, or
    every one when several are installed and none is named."""
    if _given_flavor(flavor) is not None or len(inst.flavors) <= 1:
        return [_select_flavor(inst, flavor)]
    return list(inst.flavors)


def _accounts(lay: layout.Layout, account: str | None, alone: bool) -> list[layout.Account]:
    if account is not None:
        if alone:
            return [_select_account(lay, account)]
        try:
            return [_select_account(lay, account)]
        except CliError:
            return []
    return list(lay.wtf_walk().accounts)


def _open_book(root: Path | None, flavor: str | None, account: str | None) -> _Opened:
    """The one crew book the options name, or the only one there is.

    Every account folder of every flavor in reach is looked in: the flavor
    named (else every one) and the account named (else every one). Only one
    place: its book, whatever it holds. Several: the one whose `WowLab.lua`
    holds a book or could not be read; with more than one, the candidates
    are listed and the command exits 2; with none, the never-turned-on
    answer for every place looked in."""
    inst, _ = _discover(root)
    flavors = _flavors(inst, flavor)
    found: list[tuple[CrewPlace, crewbook.CrewBook | None, BaseException | None]] = []
    datas: list[bytes | None] = []
    where: dict[int, tuple[install.Flavor, layout.Layout]] = {}
    for f in flavors:
        lay = layout.Layout.for_flavor(f, inst.root)
        accounts = _accounts(lay, account, alone=len(flavors) == 1)
        if not accounts and account is None and len(flavors) == 1:
            raise CliError(f"no account folders under WTF/Account/ in {lay.flavor_path}")
        files = [sv for sv in lay.saved_variables("account") if _is_lab_file(sv)]
        for acct in accounts:
            mine = [sv for sv in files if sv.account == acct.folder]
            rel = mine[0].path if mine else None
            book: crewbook.CrewBook | None = crewbook.CrewBook(state="not_turned_on")
            error: BaseException | None = None
            data: bytes | None = None
            if rel is not None:
                try:
                    data = _listed(labaddon.read_file_bytes, lay, rel)
                    book = crewbook.parse_book(data)
                except _READ_ERRORS as exc:
                    book, error = None, exc
            holds = None if book is None else book.state != "not_turned_on"
            place = CrewPlace(
                flavor_folder=f.folder, account=acct.folder, file=rel, holds_book=holds
            )
            where[len(found)] = (f, lay)
            found.append((place, book, error))
            datas.append(data)
    if not found and account is None:
        raise CliError(
            "no account folders under WTF/Account/ in any flavor folder "
            f"({', '.join(f.folder for f in flavors)})"
        )
    if not found:
        raise CliError(
            f"no account folder {account!r} in any flavor folder "
            f"({', '.join(f.folder for f in flavors)})",
            EXIT_USAGE,
        )
    places = [p for p, _, _ in found]
    at = 0
    if len(found) == 1:
        chosen = found[0]
    else:
        holding = [x for x in found if x[0].holds_book is not False]
        if not holding:
            return _Opened(None, crewbook.CrewBook(state="not_turned_on"), places)
        if len(holding) > 1:
            listed = "; ".join(_place_words(p) for p, _, _ in holding)
            raise CliError(
                f"{len(holding)} crew books to choose from ({listed}); choose one with "
                "--account, and --flavor when the install has several",
                EXIT_USAGE,
            )
        chosen = holding[0]
        at = found.index(chosen)
    place, book, error = chosen
    if isinstance(error, crewbook.CrewBookError):
        # The player's words; a `--json` run's message adds the field.
        words = f"{error} ({error.detail})" if _Report.json else str(error)
        raise CliError(words) from None
    if error is not None:
        raise error
    assert book is not None
    return _Opened(place, book, places, where[at], datas[at])


def _place_words(p: CrewPlace) -> str:
    return f"game account {p.account} in {p.flavor_folder}"


# ─── wowlab's crew database (§21.3, M20-01) ──────────────────────────────────


def _target(opened: _Opened) -> crewdb.Target | None:
    """The book's place as the crew database knows it; None when no one
    book was chosen."""
    place = opened.place
    if place is None or opened.where is None:
        return None
    _, lay = opened.where
    return crewdb.Target(
        install_root=os.path.realpath(lay.install_root),
        flavor_folder=place.flavor_folder,
        flavor_path=str(lay.flavor_path),
        account=place.account,
        file=place.file or "",
    )


def _crew_region(opened: _Opened) -> region.RegionReading | None:
    """The chosen book's region (M21-02): its flavor's `portal` setting,
    read from the flavor's Config.wtf; None when no one book was chosen."""
    if opened.place is None or opened.where is None:
        return None
    _, lay = opened.where
    return region.read(lay.flavor_path, root=lay.install_root)


_CREW_REGION_SOURCE = (
    "from your game's settings at its last exit; wowlab assumes every player is in your region"
)


def _crew_region_line(reading: region.RegionReading | None, *, unconfirmed: bool) -> str | None:
    """The text line that names the book's region, as `crew list`, `crew
    show` and `crew matches` print it; None without a book. It says the
    assumption is not yet confirmed (`unconfirmed`) unless the run prints
    the standing notes, which already say "not yet confirmed" once (the
    role): a report says it at most once."""
    if reading is None:
        return None
    source = _CREW_REGION_SOURCE + (", not yet confirmed" if unconfirmed else "")
    return _region_text(reading.region, reading.absent, source)


def _names_words(p: crewdb.CrewRow) -> str:
    """Where a crew row's names came from (M21-12), in the player's words;
    a name the game gave is dated, since it is not asked again (fix round 1)."""
    if p.names_from == "game":
        return f"as the game gave it for the character's id on {_date(p.resolved_at)}"
    if p.names_from == "log":
        return "from a combat log's name for them"
    if p.names_from == "borrowed":
        return f"from {p.borrowed_from}, the same character by the game's id"
    if p.names_from == "spy":
        return "from the name the Spy addon keeps them under"
    return "from the name the crew book keeps"


def _crew_names_line(p: crewdb.CrewRow, *, second_names: bool) -> str:
    """`crew show`'s line naming the player's first and second name and
    where they came from (M21-12). On a flavor whose characters have no
    second name, a row with none says "name", not "first name" (fix round 1)."""
    plain = p.second_name is None and not second_names
    parts = [f"name {p.first_name}" if plain else f"first name {p.first_name}"]
    if p.second_name is not None:
        parts.append(f"second name {p.second_name}")
    if p.realm is not None:
        parts.append(f"realm {p.realm}")
    return f"  Name in game: {p.game_name} ({', '.join(parts)}; {_names_words(p)})"


# Said of a region the crew book recorded (fix round 1): it is your
# connection's region, given to the other player by an assumption.
_CREW_BOOK_REGION_SOURCE = "your region as the game gave it to the crew book on {date}"
_CREW_ASSUMED = "wowlab assumes every player is in your region"


def _crew_player_region_line(
    p: crewdb.CrewRow, reading: region.RegionReading | None, *, unconfirmed: bool
) -> str | None:
    """`crew show`'s region line (M21-12): the player's own region and where
    it came from; the book's line (`_crew_region_line`) when it is the
    flavor's settings or there is none. A region from the crew book keeps
    the assumption and its date, and a book and settings that name
    different regions are both said, with no region (fix round 1)."""
    if p.region_conflict:
        book, settings = (r.upper() for r in p.region_conflict)
        return (
            f"Region: not known: the crew book recorded {book} as your region on "
            f"{_date(p.region_recorded_at)}, but your game's settings name {settings}"
        )
    if p.region is None or p.region_from in (None, "settings"):
        return _crew_region_line(reading, unconfirmed=unconfirmed)
    caveat = ", not yet confirmed" if unconfirmed else ""
    if p.region_from == "log":
        source = "from a combat log's name for them"
    elif p.region_from == "book":
        source = (
            _CREW_BOOK_REGION_SOURCE.format(date=_date(p.region_recorded_at))
            + f"; {_CREW_ASSUMED}{caveat}"
        )
    else:
        source = (
            f"from {p.borrowed_from}, the same character by the game's id: "
            + _CREW_BOOK_REGION_SOURCE.format(date=_date(p.region_recorded_at))
            + f"; {_CREW_ASSUMED}{caveat}"
        )
    return _region_text(p.region, None, source)


def _crew_second_names(opened: _Opened) -> bool:
    """Whether the chosen book's flavor names characters by first and
    second name (M21-02): a digits-only folder of one of its accounts holds
    a `<First>-<Second>` character folder, as `layout` reads it. The client
    then reports a player's second name where retail reports the realm, so
    a crew key is `<First>-<Second>`. Read from the folders, never from the
    flavor's name (L6)."""
    if opened.place is None or opened.where is None:
        return False
    _, lay = opened.where
    return layout.has_second_names(lay)


def _from_database(
    opened: _Opened, reading: region.RegionReading | None = None
) -> tuple[crewdb.SyncOutcome | None, list[crewdb.CrewRow]]:
    """Sync the chosen book into wowlab's crew database, then every player
    the database keeps (§21.3, "Reading"), each with the book's region
    (`reading`). A sync that did not run says why in its outcome; the
    players are then the database's as they were."""
    target = _target(opened)
    if target is None:
        return None, []
    outcome: crewdb.SyncOutcome | None = None
    if opened.book.state != "not_turned_on" and opened.data is not None:
        outcome = crewdb.sync(target, opened.data, opened.book, reread=_rereader(opened))
    opened.spy_sync = _crew_sync_spy(opened, target)
    return outcome, crewdb.read(
        target.flavor_folder,
        target.account,
        opened.book,
        region=reading.region if reading is not None else None,
        second_names=_crew_second_names(opened),
    )


def _crew_sync_spy(
    opened: _Opened, target: crewdb.Target, *, by_hand: bool = False
) -> crewdb.SpySyncOutcome | None:
    """Take what the Spy addon saved for the chosen book's game account
    (every character's `Spy.lua`, read read-only) into wowlab's crew
    database (M22-02). Only while the crew book is on: nothing is recorded
    before it is turned on, and turning it off stops the taking too. None
    when it did not run. When Spy's files have the same paths, sizes and
    change times as at the last sync, there is nothing new to read and they
    are not read again (`crew sync` run by hand always reads them)."""
    if opened.book.state != "on" or opened.where is None or opened.place is None:
        return None
    _, lay = opened.where
    account = opened.place.account
    files = spy.spy_files(lay.saved_variables(), account)
    stamps = json.dumps(sorted([f.path, f.size, f.mtime_ns] for f in files))
    if not by_hand and crewdb.spy_files_held(target.flavor_folder, target.account) == stamps:
        return crewdb.spy_already_held(target)
    return crewdb.sync_spy(target, spy.survey(lay, account=account), stamps)


def _crew_spy_shared(opened: _Opened) -> set[str]:
    """The characters of the chosen book's game account whose Spy profile
    takes the rows other Spy users share (Spy's `UseData`, off by default),
    as `seen_by` names them; read read-only from the account's `Spy.lua`.
    Such a character's row may carry another user's place and time."""
    if opened.where is None or opened.place is None:
        return set()
    _, lay = opened.where
    files = spy.spy_files(lay.saved_variables(), opened.place.account)
    accounts: list[spy.SpyAccountData] = []
    for f in files:
        if f.scope != "account":
            continue
        source = spy.source_of(f, lay.flavor_folder)
        with contextlib.suppress(*_READ_ERRORS):
            accounts.append(
                spy.read_account(lay.flavor_path / f.path, source, root=lay.install_root)
            )
    shared: set[str] = set()
    for f in files:
        source = spy.source_of(f, lay.flavor_folder)
        if source.character is not None and spy.uses_shared_data(accounts, source):
            shared.add(source.character)
    return shared


def _crew_version(opened: _Opened) -> str | None:
    """The game version of the chosen book's flavor (its `.build.info`
    row), which picks the pages a profile link points at (M21-05)."""
    return opened.where[0].version if opened.where is not None else None


def _crew_profile_links(p: crewdb.CrewRow, version: str | None) -> list[crewdb.ProfileLink]:
    """A player's profile links (M21-05): the armory, the Journey Companion
    and Raider.IO, each an address or why there is none, from the names and
    region the row holds. A row with no second name (a key whose second part
    is a realm) or no region gets no armory link, and says why."""
    return list(links.profiles(p.first_name or None, p.second_name, p.region, version=version))


def _crew_portrait(p: crewdb.CrewRow, game: bnet.Game | None, saved: frozenset[str]) -> str | None:
    """The player's portrait (M22-10): the address a saved Blizzard profile
    of this player holds, or None when none is saved (nothing is fetched).
    `saved` is `bnet.saved_profile_keys()`, read once for the whole list. A
    row with no second name or no region has no saved profile."""
    if not saved or game is None or p.second_name is None or p.region is None:
        return None
    if not p.first_name:
        return None
    try:
        name = bnet.parse_name(f"{p.first_name}-{p.second_name}")
        if bnet.profile_key(game.label, p.region, name) not in saved:
            return None
        profile, _ = bnet.load_profile(game.label, p.region, name)
    except (bnet.BnetError, OSError, ValueError):
        return None
    return pictures.portrait_of(profile.portrait) if profile is not None else None


def _linked(
    rows: Sequence[crewdb.CrewRow],
    opened: _Opened,
    *,
    links: bool = True,
    portraits: bool = True,
) -> list[crewdb.CrewRow]:
    """The rows a report shows, each, unless `portraits` is False, with its
    portrait from a saved Blizzard profile (M22-10) and, unless `links` is
    False (`--no-links`), its profile links (M21-05). Built for those rows
    only, and only for output that shows them: about a third of a
    millisecond a player for the links, and one folder look-up for the
    portraits of the whole list."""
    version = _crew_version(opened)
    game = bnet.game_for_version(version) if portraits else None
    saved = bnet.saved_profile_keys() if game is not None and rows else frozenset()
    out: list[crewdb.CrewRow] = []
    for r in rows:
        update: dict[str, object] = {}
        if portraits:
            update["portrait"] = _crew_portrait(r, game, saved)
        if links:
            update["links"] = _crew_profile_links(r, version)
        out.append(r.model_copy(update=update))
    return out


def _rereader(opened: _Opened) -> Callable[[], bytes] | None:
    """Read the chosen book's WowLab.lua again, as it was first read."""
    place = opened.place
    if place is None or place.file is None or opened.where is None:
        return None
    _, lay = opened.where
    rel = place.file
    return lambda: _listed(labaddon.read_file_bytes, lay, rel)


def _sync_caveat(outcome: crewdb.SyncOutcome | None) -> str | None:
    """The one line a list or show adds when its sync did not run, or when
    it kept ratings or notes given at the desk to players the game's list
    holds again."""
    if outcome is not None and outcome.state == "synced" and outcome.plan is not None:
        return crewdb.kept_words(outcome.plan).strip() or None
    if outcome is None or outcome.state in ("synced", "unchanged", "not_run"):
        return None
    return outcome.words


def _date(seconds: int | None) -> str:
    """A time the addon stored, as a local date; "not recorded" for none."""
    if seconds is None:
        return "not recorded"
    try:
        return time.strftime("%Y-%m-%d", time.localtime(seconds))
    except (OverflowError, OSError, ValueError):
        return "a date this computer cannot show"


def _never_on(places: Sequence[CrewPlace]) -> str:
    """The one sentence for a book never turned on, naming where it looked."""
    if len(places) == 1:
        where = _place_words(places[0])
        return f"The crew book is not turned on for {where} ({_AS_OF}). {_TURN_ON}"
    where = ", ".join(_place_words(p) for p in places)
    return f"The crew book is not turned on in any game account wowlab read ({where}). {_TURN_ON}"


def _header(opened: _Opened, kept: int) -> str:
    book, place = opened.book, opened.place
    assert place is not None
    where = _place_words(place)
    n = kept + len(_unread(book))
    started = f"started {_date(book.started)}"
    if book.state == "off":
        return (
            f"The crew book of {where} is turned off ({_AS_OF}): it is not recording, and it "
            f"keeps {_plural(n, 'player')} ({started})."
        )
    if n == 0 and not book.players:
        return (
            f"The crew book of {where} is on and holds no player yet ({_AS_OF}; {started}). "
            "Each game account and each flavor folder has its own book."
        )
    return f"Crew book of {where}, {_AS_OF}: {_plural(n, 'player')}, {started}."


def _row(p: crewbook.CrewPlayer) -> str:
    """One player's line in `crew list`."""
    level = str(p.level) if p.level is not None else None
    who = " ".join(x for x in (p.class_token, level, p.spec) if x)
    if not who and isinstance(p, crewdb.CrewRow) and p.spy is not None:
        # A player only the Spy addon saw: what Spy saw, said as Spy's.
        seen = p.spy
        level = None
        if seen.level is not None:
            level = str(seen.level) + (" (a guess)" if seen.level_guessed else "")
        who = " ".join(x for x in (seen.class_token, level) if x)
        who = f"{who}, as Spy saw them" if who else ""
    parts = [who or "class not recorded"]
    if p.met is not None:
        parts.append(f"grouped {p.met} {'time' if p.met == 1 else 'times'}")
    parts.append(f"last {_date(p.last)}")
    if p.where:
        parts.append(f"last instance recorded: {p.where}")
    if p.rating:
        parts.append(f"rated {p.rating}")
    if p.note:
        parts.append("has a note")
    if isinstance(p, crewdb.CrewRow):
        if p.allied or p.faced:
            parts.append(f"in matches with you {p.allied}, against you {p.faced}")
        if p.record is not None:
            parts.append(_record_words(p.record))
        world = _world_row(p)
        if world is not None:
            parts.append(world)
        if p.spy is not None:
            parts.append(_crew_spy_row(p.spy))
        if not p.in_game_list:
            parts.append(_NOT_LISTED)
        if p.also_known_as:
            parts.append(_also_seen(p.also_known_as))
    return f"  {p.key}: " + "; ".join(parts)


def _crew_spy_place(seen: crewdb.CrewSpy, *, with_map: bool = True) -> str | None:
    """Where your character was when Spy last placed the player, in words:
    the zone and subzone and, with `with_map`, Spy's last outdoor placement
    (the map and the position on it, Spy's 0 to 1 as percent of the map).
    Inside a dungeon Spy names the dungeon as the zone but keeps the map
    position it had, so the two can be from different moments. None for
    none."""
    where = ", ".join(x for x in (seen.zone, seen.sub_zone) if x)
    if with_map and seen.map_id is not None:
        at = ""
        if seen.map_x is not None and seen.map_y is not None:
            at = f" at {seen.map_x * 100:.0f}, {seen.map_y * 100:.0f}"
        spot = f"Spy's last outdoor placement: map {seen.map_id}{at}"
        where = f"{where}; {spot}" if where else spot
    return where or None


def _crew_spy_row(seen: crewdb.CrewSpy) -> str:
    """What the Spy addon saw, in `crew list`'s line (M22-02): when it last
    saw them and, apart, where you were when it last placed them."""
    words = "known to Spy"
    if seen.last_seen is not None:
        place = _crew_spy_place(seen, with_map=False)
        words = f"seen by Spy {_date(seen.last_seen)}" + (
            f"; you were in {place} when Spy last placed them" if place else ""
        )
    return words + ("; kill on sight in Spy" if seen.kos else "")


def _record_words(r: nemesis.Record) -> str:
    """A player's record against you in one phrase (M22-03): the fights,
    the killing blows each way, the team results, and the two marks."""
    me, team = r.personal, r.team
    words = (
        f"record against them: {_plural(r.fights, 'fight')}; they killed you {me.deaths}, "
        f"you killed them {me.kills}; team won {team.wins}, lost {team.losses}"
    )
    return words + ("; your nemesis" if me.nemesis else "") + ("; rival team" if team.rival else "")


def _also_seen(keys: Sequence[str]) -> str:
    """One player met under other names (the same character by the game's
    id): the names, never the id alone."""
    return "also seen as " + ", ".join(keys)


def _unread(book: crewbook.CrewBook) -> list[crewbook.UnreadEntry]:
    """The entries not read: the reader's, and those a sync into wowlab's
    crew database does not take (each is left out; the rest are synced)."""
    return [*book.unread, *crewdb.entry_problems(book)]


def _unread_lines(book: crewbook.CrewBook) -> list[str]:
    unread = _unread(book)
    if not unread:
        return []
    n = len(unread)
    lines = [f"{n} {'entry' if n == 1 else 'entries'} could not be read:"]
    lines += [f"  {u.key}: {u.reason}" for u in unread]
    return lines


def _since(text: str | None, flag: str = "--since") -> int | None:
    """`--since DATE` (or `flag`) as the time() of that day's start in this
    computer's time zone; None without it. Anything but YYYY-MM-DD is
    refused."""
    if text is None:
        return None
    try:
        day = time.strptime(text, "%Y-%m-%d")
        return int(time.mktime(day))
    except (ValueError, OverflowError) as exc:
        raise CliError(f"{flag} {text!r} is not a date; give it as YYYY-MM-DD", EXIT_USAGE) from exc


def _latest_meeting(p: crewdb.CrewRow) -> int:
    """The time of the player's latest group or match (-1 for neither)."""
    return max(t for t in (p.last, p.pvp_last, -1) if t is not None)


def _sorted(players: Sequence[crewdb.CrewRow], by: CrewSort) -> list[crewdb.CrewRow]:
    """`faced`: most matches against you first; `allied`: most with you
    first (ties by the stored key); the book's own orders otherwise."""
    if by == "faced":
        return sorted(players, key=lambda p: (-p.faced, p.key))
    if by == "allied":
        return sorted(players, key=lambda p: (-p.allied, p.key))
    if by == "world":
        return sorted(players, key=lambda p: (-(p.world_last or -1), p.key))
    if by == "deaths":
        return sorted(players, key=lambda p: nemesis.nemesis_order(p.record, p.key))
    if by == "team_losses":
        return sorted(players, key=lambda p: nemesis.rival_order(p.record, p.key))
    if by == "spy":
        return sorted(players, key=lambda p: (-_crew_spy_last(p), p.key))
    if by == "meetings":
        return sorted(players, key=lambda p: (-_meetings(p), p.key))
    if by == "seen":
        return sorted(players, key=lambda p: (-_last_seen(p), p.key))
    if by == "record":
        return sorted(players, key=lambda p: (-(p.record.fights if p.record else 0), p.key))
    return crewbook.ordered(players, by)


def _meetings(p: crewdb.CrewRow) -> int:
    """How many times the player was met, as `--min-met` and the `meetings`
    order count it: groups (or matches on your side, whichever is more) and
    open-world fights on your side, plus the meetings against you. Those
    are counted two ways that can describe the same meeting: fights (or,
    with no fight kept, matches and open-world encounters against you), and
    the Spy addon's sightings, which a fight Spy recorded or a match it saw
    them in is counted in too; so the larger of the two is taken, never
    their sum."""
    friends = max(p.met or 0, p.allied) + p.world_allied
    fights = p.record.fights if p.record is not None else 0
    against = fights or p.faced + p.world_faced
    return friends + max(against, p.spy.sightings if p.spy is not None else 0)


def _last_seen(p: crewdb.CrewRow) -> int:
    """The latest time the player was seen anywhere: a group, a match, an
    open-world fight or a Spy sighting (-1 for never)."""
    return max(
        t for t in (p.last, p.pvp_last, p.world_last, _crew_spy_last(p), -1) if t is not None
    )


def _kept_anyway(p: crewdb.CrewRow) -> bool:
    """Whether `--min-met` keeps the player however rarely met: rated,
    noted, or marked (a nemesis, a rival team, on Spy's kill-on-sight list)."""
    r = p.record
    return (
        p.rating is not None
        or bool(p.note)
        or (r is not None and (r.personal.nemesis or r.team.rival))
        or (p.spy is not None and p.spy.kos)
    )


def _class_of(p: crewdb.CrewRow) -> str | None:
    """The class token the book gave, else the Spy addon's."""
    return p.class_token or (p.spy.class_token if p.spy is not None else None)


def _level_of(p: crewdb.CrewRow) -> int | None:
    """The level the book gave, else the Spy addon's."""
    if p.level is not None:
        return p.level
    return p.spy.level if p.spy is not None else None


RatedOpt = Annotated[
    crewbook.RatedFilter | None,
    typer.Option("--rated", help="Only players you rated good, bad, or either (any)."),
]
SortOpt = Annotated[
    CrewSort | None,
    typer.Option(
        "--sort",
        help="last: newest group first (the default, except with --nemeses, --rivals, "
        "--world or --spy, which have their own); met: most groups first; name: by name; faced: most "
        "matches against you first; allied: most matches with you first; world: latest "
        "open-world encounter first; deaths: most killed by them first; team_losses: most "
        "team losses to them first; spy: latest seen by the Spy addon first; meetings: most "
        "times met first, as --min-met counts them; seen: latest seen anywhere first (a group, "
        "a match, an open-world fight or the Spy addon); record: most fights against them first.",
    ),
]


def _crew_spy_last(p: crewdb.CrewRow) -> int:
    """When the Spy addon last saw the player (-1 for never)."""
    return p.spy.last_seen if p.spy is not None and p.spy.last_seen is not None else -1


def _default_sort(*, nemeses: bool, rivals: bool, world: bool, spied: bool = False) -> CrewSort:
    """The order `crew list` uses when no --sort is given: a view's own
    (nemeses, then rival teams, then the open world, then Spy's), else
    newest group first."""
    if nemeses:
        return "deaths"
    if rivals:
        return "team_losses"
    if world:
        return "world"
    if spied:
        return "spy"
    return "last"


NoLinksOpt = Annotated[
    bool,
    typer.Option(
        "--no-links",
        help="With --json, leave out each player's profile links (a shorter list; crew show "
        "still gives them).",
    ),
]


@crew_app.command("list", short_help="The players in the crew book, newest group first.")
@_handled
def crew_list(
    rated: RatedOpt = None,
    noted: Annotated[
        bool, typer.Option("--noted", help="Only players you wrote a note about.")
    ] = False,
    search: Annotated[
        str | None,
        typer.Option(
            "--search",
            help="Only players whose name, realm, guild or note holds this text (case, "
            "spaces and apostrophes ignored).",
        ),
    ] = None,
    faced: Annotated[
        bool, typer.Option("--faced", help="Only players who were against you in a match.")
    ] = False,
    allied: Annotated[
        bool, typer.Option("--allied", help="Only players who were with you in a match.")
    ] = False,
    map_text: Annotated[
        str | None,
        typer.Option(
            "--map",
            metavar="TEXT",
            help="Only players in a match on a map whose name holds this text.",
        ),
    ] = None,
    since: Annotated[
        str | None,
        typer.Option(
            "--since",
            metavar="DATE",
            help="Only players you last grouped with or met in a match on or after this date "
            "(YYYY-MM-DD, this computer's time zone).",
        ),
    ] = None,
    world: Annotated[
        bool,
        typer.Option(
            "--world",
            help="Only players met in the open world, from the combat logs crew scan-log "
            "read; latest encounter first unless --sort says otherwise.",
        ),
    ] = False,
    nemeses: Annotated[
        bool,
        typer.Option(
            "--nemeses",
            help="Only your nemeses, most killed by them first unless --sort says "
            f"otherwise. {nemesis.NEMESIS_RULE}",
        ),
    ] = False,
    rivals: Annotated[
        bool,
        typer.Option(
            "--rivals",
            help="Only rival teams, most team losses to them first unless --sort says "
            f"otherwise. {nemesis.RIVAL_RULE}",
        ),
    ] = False,
    spied: Annotated[
        bool,
        typer.Option(
            "--spy",
            help="Only players the Spy addon saw, latest seen first unless --sort says otherwise.",
        ),
    ] = False,
    seen_since: Annotated[
        str | None,
        typer.Option(
            "--seen-since",
            metavar="DATE",
            help="Only players last seen on or after this date (YYYY-MM-DD, this computer's "
            "time zone): in a group, a match, an open-world fight or by the Spy addon.",
        ),
    ] = None,
    class_text: Annotated[
        str | None,
        typer.Option(
            "--class",
            metavar="CLASS",
            help="Only players of this class (MAGE or Mage; Death Knight as DEATHKNIGHT or "
            "Death Knight).",
        ),
    ] = None,
    min_level: Annotated[
        int | None,
        typer.Option("--min-level", min=1, help="Only players of this level or higher."),
    ] = None,
    max_level: Annotated[
        int | None,
        typer.Option("--max-level", min=1, help="Only players of this level or lower."),
    ] = None,
    min_met: Annotated[
        int | None,
        typer.Option(
            "--min-met",
            min=1,
            metavar="N",
            help="Only players met at least N times (groups, matches, open-world fights and "
            "the Spy addon's sightings), or rated, noted, a nemesis, a rival team or on Spy's "
            "kill-on-sight list.",
        ),
    ] = None,
    limit: Annotated[
        int | None,
        typer.Option("--limit", min=1, metavar="N", help="List at most N players."),
    ] = None,
    offset: Annotated[
        int,
        typer.Option(
            "--offset",
            min=0,
            metavar="N",
            help="Skip the first N players that match, in the order shown.",
        ),
    ] = 0,
    sort: SortOpt = None,
    no_links: NoLinksOpt = False,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """The players the crew book keeps, one line each, newest group first,
    as of your last logout or /reload. Nothing is changed.

    \f
    JSON: CrewReport."""
    if search is not None and not crewbook.fold(search):
        raise CliError(
            "--search holds only spaces and apostrophes, which a search ignores; "
            "give some letters of a name, realm, guild or note",
            EXIT_USAGE,
        )
    if map_text is not None and not map_text.strip():
        raise CliError("--map is empty; give some letters of a map's name", EXIT_USAGE)
    since_at = _since(since)
    seen_at = _since(seen_since, "--seen-since")
    want_class = crewbook.fold(class_text) if class_text is not None else None
    if want_class == "":
        raise CliError("--class is empty; give a class, such as Mage", EXIT_USAGE)
    if min_level is not None and max_level is not None and min_level > max_level:
        raise CliError(
            f"--min-level {min_level} is above --max-level {max_level}; give the lower one first",
            EXIT_USAGE,
        )
    # With no --sort, a view's own order; an explicit --sort always wins.
    if sort is None:
        sort = _default_sort(nemeses=nemeses, rivals=rivals, world=world, spied=spied)
    opened = _open_book(root, flavor, account)
    book = opened.book
    reading = _crew_region(opened)
    outcome, kept = _from_database(opened, reading)
    on_map: set[str] | None = None
    target = _target(opened)
    if map_text is not None:
        on_map = (
            crewdb.keys_on_map(target.flavor_folder, target.account, map_text)
            if target is not None
            else set()
        )
    picked = [
        p
        for p in crewbook.select(kept, rated=rated, noted=noted, search=search)
        if (not faced or p.faced > 0)
        and (not allied or p.allied > 0)
        and (on_map is None or p.key in on_map)
        and (since_at is None or _latest_meeting(p) >= since_at)
        and (seen_at is None or _last_seen(p) >= seen_at)
        and (not world or p.world_faced > 0 or p.world_allied > 0)
        and (not nemeses or (p.record is not None and p.record.personal.nemesis))
        and (not rivals or (p.record is not None and p.record.team.rival))
        and (not spied or p.spy is not None)
        and (want_class is None or crewbook.fold(_class_of(p) or "") == want_class)
        and (min_level is None or (_level_of(p) or 0) >= min_level)
        and (max_level is None or (_level_of(p) or max_level + 1) <= max_level)
    ]
    # M25-09: the players met fewer than --min-met times, unless rated,
    # noted or marked, are counted and left out; then one page of the rest.
    below = 0
    if min_met is not None:
        often = [p for p in picked if _meetings(p) >= min_met or _kept_anyway(p)]
        below = len(picked) - len(often)
        picked = often
    matched = len(picked)
    shown = _sorted(picked, sort)[offset : None if limit is None else offset + limit]
    place = opened.place
    if book.state == "not_turned_on":
        words = _never_on(opened.places if place is None else [place])
    else:
        words = _header(opened, len(kept))
    report = CrewReport(
        flavor_folder=place.flavor_folder if place else None,
        account=place.account if place else None,
        file=place.file if place else None,
        state=book.state,
        schema_number=book.schema_number,
        started=book.started,
        probe_loads=book.probe_loads,
        skipped=book.skipped,
        current_count=book.current_count,
        no_second=book.no_second,
        total=len(kept) + len(_unread(book)),
        sort=sort,
        rated=rated,
        noted=noted,
        search=search,
        # The text lists no link, so only the JSON pays for building them;
        # the Crew tab's list asks for none (`--no-links`: it shows them only
        # for the player opened, from crew show).
        players=_linked(shown, opened, links=not no_links) if json_out else shown,
        unread=_unread(book),
        places=opened.places,
        words=words,
        keeps=CREW_BOOK_SENTENCE,
        notes=_CREW_NOTES,
        nemeses=nemeses,
        rivals=rivals,
        sync=outcome,
        spy_sync=opened.spy_sync,
        spy=spied,
        faced=faced,
        allied=allied,
        map=map_text,
        since=since,
        world=world,
        region=_region_fields(reading)[0],
        region_absent=_region_fields(reading)[1],
        chat_not_kept=crewchat.not_kept_lines(book.chat),
        matched=matched,
        offset=offset,
        limit=limit,
        min_met=min_met,
        below_min_met=below,
        seen_since=seen_since,
        class_token=class_text,
        min_level=min_level,
        max_level=max_level,
    )
    if json_out:
        _emit(report)
        return
    _say(words)
    caveat = _sync_caveat(outcome)
    if caveat is not None:
        _say(caveat)
    if book.state == "not_turned_on" and not kept:
        return
    filtered = (
        rated is not None
        or noted
        or bool(search)
        or faced
        or allied
        or map_text is not None
        or since is not None
        or world
        or nemeses
        or rivals
        or spied
        or seen_since is not None
        or class_text is not None
        or min_level is not None
        or max_level is not None
        or min_met is not None
    )
    if filtered:
        _say(f"{matched} of {_plural(len(kept), 'player')} match.")
    if below:
        _say(f"{_plural(below, 'player')} met fewer than {min_met} times not listed.")
    if limit is not None or offset:
        _say(_page_line(offset, len(shown), matched))
    for p in shown:
        _say(_row(p))
    for line in _unread_lines(book):
        _say(line)
    for line in report.chat_not_kept:
        _say(line)
    region_line = _crew_region_line(reading, unconfirmed=not notes)
    if region_line is not None:
        _say(region_line)
    _say_notes(_CREW_NOTES, notes)


def _page_line(offset: int, count: int, matched: int) -> str:
    """Which of the matching players a page lists, and how to see the next."""
    if count == 0:
        return f"None listed: {_plural(matched, 'player')} match, all before --offset {offset}."
    words = f"Players {offset + 1} to {offset + count} of {matched}."
    if offset + count < matched:
        words += f" --offset {offset + count} lists the next."
    return words


def _record_lines(p: crewdb.CrewRow) -> list[str]:
    """The record with and against (§21.3, "Reading"): the matches the
    database counts on each side, of them the ones your side won, and the
    latest match the game's list named."""
    lines = [
        f"  Matches with you: {p.allied} (your side won {p.allied_won})",
        f"  Matches against you: {p.faced} (your side won {p.faced_won})",
    ]
    if p.pvp_last is not None:
        side = {"with": ", with you", "against": ", against you"}.get(p.pvp_side or "", "")
        where = f" on {p.pvp_map}" if p.pvp_map else ""
        lines.append(f"  Latest match: {_date(p.pvp_last)}{where}{side}")
    if p.score is not None and p.score.values:
        lines.append(
            f"  Their scoreboard line in that match ({_date(p.score.at)}, the game's own field "
            "names): " + ", ".join(f"{k} {_score_value(v)}" for k, v in p.score.values.items())
        )
    return lines + _against_lines(p.record)


def _fights_of(opened: _Opened, player: crewdb.CrewRow | None) -> list[nemesis.Fight]:
    """The fights the player's record adds up (M22-03), from the crew
    database the record was read from; none without a player."""
    target = _target(opened)
    if player is None or target is None:
        return []
    return crewdb.fights(target.flavor_folder, target.account, player.key)


def _battleground_kills_of(
    opened: _Opened, player: crewdb.CrewRow | None
) -> list[crewdb.CrewBattlegroundKillRow]:
    """The player's battleground killing blows from combat logs (M22-15),
    each traced to its log line; none without a player."""
    target = _target(opened)
    if player is None or target is None:
        return []
    return crewdb.battleground_kills(target.flavor_folder, target.account, player.key)


_BG_SHOWN = 10
"""`crew show` prints at most this many battleground killing blows, the
latest; `--json` lists them all."""

_MESSAGES_SHOWN = 5
"""`crew show` prints at most this many of a player's whispers and Trade
lines each, the latest; `--json` lists up to `_MESSAGES_KEPT`."""
_MESSAGES_KEPT = 200


def _messages_of(opened: _Opened, player: crewdb.CrewRow | None) -> crewdb.CrewChatRows:
    """The player's whispers, invites and Trade lines in wowlab's crew
    database (M22-12); none without a player."""
    target = _target(opened)
    if player is None or target is None:
        return crewdb.CrewChatRows()
    return crewdb.chat_of(target.flavor_folder, target.account, player.key, _MESSAGES_KEPT)


def _asked_words(asked: Sequence[crewchat.Asked]) -> str:
    """What a Trade line asks, as `crew show` and `crew prices` say it."""
    parts = [
        f"{a.item_name} {crewchat.money_words(a.copper)}" for a in asked if a.copper is not None
    ]
    return "asks " + ", ".join(parts) if parts else "names no price"


def _message_lines(messages: crewdb.CrewChatRows) -> list[str]:
    """`crew show`'s lines for a player's chat (M22-12): how many whispers,
    invites and Trade lines wowlab keeps, then the latest of each. The text
    is other players' (or the player's own): `_say` escapes it."""
    lines: list[str] = []
    if not (messages.whispers_total or messages.invites_total or messages.trades_total):
        return [
            "  Messages: none kept. The crew book keeps them only while its chat switches were "
            "on in game (/wowlab crew whispers on, invites on, trade on)."
        ]
    if messages.whispers_total:
        lines.append(f"  Whispers: {messages.whispers_total:,} kept")
        for w in messages.whispers[:_MESSAGES_SHOWN]:
            who = "they wrote" if w.dir == "in" else "you wrote"
            lines.append(f"    {_date(w.at)} {_hour_minute(w.at)} {who}: {w.text}")
    if messages.invites_total:
        latest = messages.invites[0].at if messages.invites else None
        lines.append(
            f"  Group invites from them: {messages.invites_total:,}, the latest {_date(latest)}"
        )
    if messages.trades_total:
        lines.append(f"  Trade-channel lines: {messages.trades_total:,} kept")
        for t in messages.trades[:_MESSAGES_SHOWN]:
            times = f", said {t.times:,} times" if t.times > 1 else ""
            lines.append(
                f"    {_date(t.last_at)} {_hour_minute(t.last_at)}{times}: {t.text} "
                f"({_asked_words(t.asked)})"
            )
    return lines


def _battleground_lines(kills: Sequence[crewdb.CrewBattlegroundKillRow]) -> list[str]:
    """The battleground killing blows between you from combat logs (M22-15),
    in `crew show`: the count each way, then the latest, each with where it
    counts and the log line it was read from."""
    if not kills:
        return []
    yours = sum(1 for k in kills if k.kind == "kill")
    last = sum(1 for k in kills if k.credit == "last_hit")
    also = f" ({last} of those deaths: they hit you last)" if last else ""
    lines = [
        "  Battleground and arena killing blows from your combat logs: yours on them "
        f"{yours}, theirs on you {len(kills) - yours}{also}",
        "  No battleground's combat log has been checked yet, so how the game writes killing "
        "blows and deaths there has not been confirmed",
    ]
    for k in kills[-_BG_SHOWN:]:
        what = "your killing blow on them"
        if k.kind == "death" and k.credit == "last_hit" and k.credit_at is not None:
            what = f"you died; they hit you last, {max(k.at - k.credit_at, 0)} s before"
        elif k.kind == "death":
            what = "their killing blow on you"
        where = k.zone or "zone not recorded"
        counted = (
            "counted in that match"
            if k.counted_in == "match"
            else "a battleground fight of its own (no kept match against them there)"
        )
        log = k.log or "a log wowlab no longer keeps a record of"
        lines.append(
            f"    {_date(k.at)} {_hour_minute(k.at)} {where}: {what}, {counted}; "
            f"from {log}, the line at byte {k.line_offset:,} ({k.line_time})"
        )
    if len(kills) > _BG_SHOWN:
        lines.append(f"    and {len(kills) - _BG_SHOWN} earlier: crew show --json lists them all")
    return lines


# Where a fight came from, in words (M22-03); a source not named here is
# shown by its name.
_SOURCE_WORDS = {
    "match": "in matches",
    "world": "in the open world",
    "battleground": "in battlegrounds with no kept match",
    "spy": "counted by Spy",
}


def _against_lines(r: nemesis.Record | None) -> list[str]:
    """The record against them (M22-03): the fights and where they came
    from, the first and latest fight, then its two parts apart: killing
    blows each way and the nemesis mark; team results and the rival-team
    mark; each mark with its rule."""
    if r is None:
        return ["  Record against them: no fight kept"]
    where = ", ".join(f"{n} {_SOURCE_WORDS.get(s, s)}" for s, n in r.sources.items())
    me, team = r.personal, r.team
    return [
        f"  Record against them: {_plural(r.fights, 'fight')} ({where}); first "
        f"{_date(r.first)}, latest {_date(r.last)}",
        f"  Killing blows: theirs on you {me.deaths}, yours on them {me.kills}",
        f"  Your nemesis: {'yes' if me.nemesis else 'no'} ({nemesis.NEMESIS_RULE})",
        f"  Team results in matches against them: your side won {team.wins}, their side won "
        f"{team.losses}",
        f"  Rival team: {'yes' if team.rival else 'no'} ({nemesis.RIVAL_RULE})",
    ]


def _crew_spy_lines(seen: crewdb.CrewSpy | None, shared: set[str] | None = None) -> list[str]:
    """What the Spy addon saw of the player, in `crew show` (M22-02): the
    latest sighting, the place Spy recorded (where your character was),
    what Spy saw of them, its kill-on-sight mark, the fights its list kept
    and its counts. None for a player Spy never saw. `shared`: the
    characters whose Spy takes rows other Spy users share."""
    if seen is None:
        return []
    lines: list[str] = []
    if seen.last_seen is not None:
        by = (seen.seen_by or "").rsplit("/", 1)[-1]
        kept = _plural(seen.sightings, "sighting")
        lines.append(
            f"  Seen by Spy: last on {_date(seen.last_seen)} {_hour_minute(seen.last_seen)}"
            + (f", by your character {by}" if by else "")
            + f" ({kept} kept, one for each sync that found Spy had seen them again)"
        )
        if seen.seen_by is not None and seen.seen_by in (shared or set()):
            lines.append(
                "  That character's Spy takes the rows other Spy users share, so this time and "
                "place may be another user's"
            )
        place = _crew_spy_place(seen)
        lines.append(f"  Where you were when Spy last placed them: {place or 'not recorded'}")
        level = None
        if seen.level is not None:
            level = f"level {seen.level}" + (" (a guess)" if seen.level_guessed else "")
        what = [level, seen.class_token, seen.race, seen.faction]
        if seen.guild:
            what.append(f"guild {seen.guild}")
        hostile = {True: "yes", False: "no", None: "not recorded"}[seen.is_enemy]
        lines.append(
            "  As Spy last saw them: "
            + (", ".join(x for x in what if x) or "nothing recorded")
            + f"; hostile to you: {hostile}"
        )
    kos = "no"
    if seen.kos:
        kos = "yes" + (f", since {_date(seen.kos_added)}" if seen.kos_added is not None else "")
    lines.append(f"  On Spy's kill-on-sight list: {kos}")
    if seen.fights:
        guessed = (
            f"; {seen.losses_guessed} of its losses guessed from who had you targeted"
            if seen.losses_guessed
            else ""
        )
        in_matches = (
            f"; {seen.fights_in_matches} of them in the hour before a kept match against them "
            "ended, counted in that match (taken as part of it, a guess wowlab has not checked "
            "yet)"
            if seen.fights_in_matches
            else ""
        )
        if seen.fights_in_logged_matches:
            # M22-15: the combat log's killing blows count for those matches.
            in_matches += (
                f"; {seen.fights_in_logged_matches} in a match whose combat log wowlab read, "
                "which counts the log's killing blows instead"
            )
        lines.append(f"  Fights Spy recorded: {seen.fights}{in_matches}{guessed}")
    if seen.wins or seen.losses:
        lines.append(
            "  Spy's counts, added up across syncs and your characters: your killing blows on "
            f"them {seen.wins}, your deaths it put down to them {seen.losses}"
        )
    if seen.kos or seen.fights or seen.wins or seen.losses:
        lines.append(
            "  How wowlab reads Spy's kill-on-sight list, counts and fights has not yet been "
            "checked against a real Spy file"
        )
    if not seen.in_spy and seen.sightings:
        lines.append("  In Spy's list now: no; Spy dropped them, and wowlab keeps what it saw")
    return lines


def _hour_minute(seconds: int) -> str:
    """A time's hour and minute in this computer's time zone."""
    try:
        return time.strftime("%H:%M", time.localtime(seconds))
    except (OverflowError, OSError, ValueError):
        return ""


def _score_value(value: crewbook.ScoreValue) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _field_lines(p: crewbook.CrewPlayer) -> list[str]:
    def said(value: object) -> str:
        return "not recorded" if value is None or value == "" else str(value)

    # `where` is left out in the open world and kept when a later read was
    # refused (§20.1), so it can be from an earlier group than `last`.
    where = f"{p.where} (instance id {said(p.where_id)})" if p.where else "none"
    # `current` holds every key counted since the group formed, so a player
    # who left it before the save still counts.
    counted = "yes" if p.in_current_group else "no"
    return [
        f"  Class (the game's internal name): {said(p.class_token)}",
        f"  Level when last grouped: {said(p.level)}",
        f"  Last role a group gave them: {said(p.role)}",
        f"  Guild last seen (kept if they left it): {said(p.guild)}",
        f"  Groups shared: {said(p.met)}",
        f"  First grouped: {_date(p.first)}",
        f"  Last grouped: {_date(p.last)}",
        f"  Last instance recorded: {where}",
        f"  Your rating: {p.rating or 'none'}",
        f"  Your note: {p.note or 'none'}",
        f"  Counted in the group you were in at the last save: {counted}",
        f"  Race: {said(p.race)}",
        f"  Faction: {said(p.faction)}",
        f"  Specialization in their latest match: {said(p.spec)}",
        f"  Honor level: {said(p.honor_level)}",
        f"  The game's id for the character: {said(p.guid)}",
    ]


@crew_app.command("show", short_help="Everything the crew book keeps about one player.")
@_handled
def crew_show(
    name: Annotated[
        str,
        typer.Argument(
            metavar="NAME-REALM",
            help="The player as crew list shows them. Case, spaces and apostrophes are "
            "ignored when no stored name matches exactly.",
        ),
    ],
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """Everything the crew book keeps about one player, as of your last
    logout or /reload, with their whispers, group invites and Trade-channel
    lines when those switches are on in the game (/wowlab crew whispers on,
    invites on, trade on). Nothing is changed.

    \f
    JSON: CrewShowReport."""
    opened = _open_book(root, flavor, account)
    book, place = opened.book, opened.place
    reading = _crew_region(opened)
    outcome, kept = _from_database(opened, reading)
    caveat = _sync_caveat(outcome)
    player: crewdb.CrewRow | None = None
    if book.state != "not_turned_on" or kept:
        assert place is not None
        found = crewbook.match(kept, name)
        if not found:
            unread = [u.key for u in _unread(book) if crewbook.fold(u.key) == crewbook.fold(name)]
            why = " (its entry could not be read)" if unread else ""
            also = f" {caveat}" if caveat is not None else ""
            raise CliError(
                f"no player {name!r} in the crew book of {_place_words(place)}{why}{also}"
            )
        if len(found) > 1:
            keys = ", ".join(p.key for p in found)
            raise CliError(
                f"{name!r} matches {len(found)} players ({keys}); type the name as crew list "
                "shows it",
                EXIT_USAGE,
            )
        (player,) = _linked(found, opened)
    bg_kills: list[crewdb.CrewBattlegroundKillRow] = []
    messages = crewdb.CrewChatRows()
    # M22-12 fix round 1: the messages are printed after `lines`, never in
    # them: the page draws `lines` and draws the messages in a panel of its
    # own, so they would show twice.
    message_lines: list[str] = []
    if player is None:
        lines = [_never_on(opened.places if place is None else [place])]
    else:
        assert place is not None
        lines = [f"{player.key}, from the crew book of {_place_words(place)}, {_AS_OF}:"]
        lines += _field_lines(player)
        lines.append(_crew_names_line(player, second_names=_crew_second_names(opened)))
        region_line = _crew_player_region_line(player, reading, unconfirmed=not notes)
        if region_line is not None:
            lines.append(f"  {region_line}")
        if player.also_known_as:
            lines.append(
                "  Also seen as: "
                + ", ".join(player.also_known_as)
                + " (the same character by the game's id: renamed or moved realm)"
            )
        lines += _record_lines(player)
        lines += _world_lines(player)
        bg_kills = _battleground_kills_of(opened, player)
        lines += _battleground_lines(bg_kills)
        lines += _crew_spy_lines(
            player.spy, _crew_spy_shared(opened) if player.spy is not None else None
        )
        messages = _messages_of(opened, player)
        message_lines = _message_lines(messages)
        if player.never_in_game_list:
            # Only a combat log or the Spy addon named them (M22-02).
            named = [
                "what Spy saw" if player.spy is not None else "",
                "a combat log" if player.world_faced or player.world_allied or bg_kills else "",
            ]
            source = " and ".join(x for x in named if x) or "a combat log"
            lines.append(f"  In the game's list: never; wowlab keeps them from {source}")
        elif not player.in_game_list:
            lines.append(
                "  In the game's list: no; only wowlab's crew database keeps them now "
                "(the game dropped or forgot them)"
            )
        if book.state == "off":
            lines.append("The crew book is turned off: it is not recording.")
        elif book.state == "not_turned_on":
            lines.append("The crew book is not turned on in game: this is what wowlab kept.")
        if caveat is not None:
            lines.append(caveat)
    report = CrewShowReport(
        flavor_folder=place.flavor_folder if place else None,
        account=place.account if place else None,
        file=place.file if place else None,
        state=book.state,
        typed=name,
        player=player,
        places=opened.places,
        lines=lines,
        notes=_SHOW_NOTES,
        fights=_fights_of(opened, player),
        battleground_kills=bg_kills,
        messages=messages,
        message_lines=message_lines,
        chat_not_kept=crewchat.not_kept_lines(book.chat),
        sync=outcome,
        spy_sync=opened.spy_sync,
        region=_region_fields(reading)[0],
        region_absent=_region_fields(reading)[1],
    )
    if json_out:
        _emit(report)
        return
    for line in [*lines, *message_lines]:
        _say(line)
    if player is not None:
        for line in report.chat_not_kept:
            _say(line)
        for line in _profile_lines(player.links):
            _say(line)
        _say_notes(_SHOW_NOTES, notes)


def _profile_lines(made: Sequence[crewdb.ProfileLink]) -> list[str]:
    """A player's profile links as `crew show` prints them (M21-05): each
    site's name and address, or why there is no link."""
    if not made:
        return []
    lines = ["Profiles:"]
    for made_link in made:
        label = made_link.label or "Profile"  # no label: the list of sites cannot be used
        if isinstance(made_link, links.Link):
            lines.append(f"  {label}: {made_link.url}")
        else:
            lines.append(f"  {label}: no link: {made_link.why}")
    return lines


# ─── matches (§21.3, "Reading", M20-09) ──────────────────────────────────────


class CrewProfile(_Out):
    """One player a listed match or open-world encounter names (M21-05):
    their stored key, their in-game name, the region their links use and
    their profile links (`crewdb.CrewRow.links`), each an address or why
    there is none."""

    key: str
    game_name: str
    region: Region | None
    links: list[crewdb.ProfileLink]


class CrewMatchesReport(_Out):
    """`wowlab crew matches --json`: the matches wowlab's crew database
    keeps for one game account's crew book, newest first, after a sync
    (`sync`, as in `CrewReport`). With a player named, only the matches
    they were in: `typed` is the name as typed and `player` their stored
    key (both None without one). Each match has its time (`at`), map name
    and id, `kind` (`bg`, `arena` or `shuffle`), `won` (whether your side
    won; null when the game gave no winner, and always for a shuffle), and
    the stored keys `team` (with you) and `foes` (against you); a solo
    shuffle has no sides, so everyone in it is in `team` and `foes` is
    empty. `rows_unkeyed` counts the players on its scoreboard that were
    dropped because the game gave only part of their names (a row with no
    name at all is dropped without being counted); null when the book gave
    no count, which is so when every row was kept (the lab-addon then
    leaves it out), for a match recorded before the lab-addon counted, and
    for a match synced before wowlab kept the count. `total` counts the
    matches listed. `lines`
    are the lines the text output prints, `words` the one it opens with."""

    flavor_folder: str | None
    account: str | None
    file: str | None
    state: crewbook.State
    typed: str | None
    player: str | None
    total: int
    matches: list[crewdb.CrewMatchRow]
    places: list[CrewPlace]
    words: str
    lines: list[str]
    notes: list[str]
    sync: crewdb.SyncOutcome | None = None
    # M20-18, `--world`: the open-world encounters instead of the matches
    # (`matches` is then empty and `total` counts the encounters), newest
    # first, each with its time, zone, how it ended as far as the log
    # showed, and the stored keys against you and with you.
    world: bool = False
    encounters: list[crewdb.CrewWorldEncounterRow] = pydantic.Field(default_factory=list)
    # M21-02: the region of every stored key in `matches` and `encounters`,
    # as in `CrewReport`.
    region: Region | None = None
    region_absent: str | None = None
    # Links out (M21-05): every player the listed matches or encounters
    # name, with you and against you, once each in the order first named,
    # with their profile links (empty with `--no-links`). A key the database
    # no longer keeps is in no match, so every one listed has its row.
    profiles: list[CrewProfile] = pydantic.Field(default_factory=list)


_MATCH_KIND_WORDS = {"bg": "battleground", "arena": "arena", "shuffle": "solo shuffle"}


def _unkeyed_line(m: crewdb.CrewMatchRow) -> list[str]:
    """The line under a match's sides that says how many players on its
    scoreboard were dropped for an incomplete name (M24-02), so a match
    whose sides are empty for that reason is told from one with no one in
    it. Nothing when the book gave no count (every row kept, or a match
    recorded or synced before the count was kept) or a count of 0."""
    n = m.rows_unkeyed
    if not n:
        return []
    if n == 1:
        who, names = "1 player on the scoreboard was", "only part of their name"
    else:
        who, names = f"{n} players on the scoreboard were", "only part of their names"
    return [f"    {who} not kept: the game gave {names}, too little for wowlab to keep them by"]


def _match_lines(m: crewdb.CrewMatchRow) -> list[str]:
    """One match as `crew matches` prints it: when, where, the result, the
    players on each side by stored key, and how many players on the
    scoreboard were not kept. A solo shuffle has no sides and no result:
    its players change sides each round."""
    where = m.map if m.map else "map not recorded"
    if m.kind == "shuffle":
        return [
            f"  {_date(m.at)} {where} ({_MATCH_KIND_WORDS[m.kind]}): sides change each round, "
            "so there is no one result",
            "    In it with you: " + (", ".join(m.team) if m.team else "none kept"),
            *_unkeyed_line(m),
        ]
    result = (
        "no winner recorded" if m.won is None else "your side won" if m.won else "your side lost"
    )
    return [
        f"  {_date(m.at)} {where} ({_MATCH_KIND_WORDS[m.kind]}): {result}",
        "    With you: " + (", ".join(m.team) if m.team else "none kept"),
        "    Against you: " + (", ".join(m.foes) if m.foes else "none kept"),
        *_unkeyed_line(m),
    ]


def _one_of(keys: Sequence[str], typed: str) -> list[str]:
    """The stored keys `typed` names, as `crew show` finds a player: the
    exact key, else every key equal to it folded."""
    if typed in keys:
        return [typed]
    want = crewbook.fold(typed)
    return [k for k in keys if crewbook.fold(k) == want]


@crew_app.command("matches", short_help="The battlegrounds and arenas wowlab keeps, newest first.")
@_handled
def crew_matches(
    name: Annotated[
        str | None,
        typer.Argument(
            metavar="[NAME-REALM]",
            help="Only the matches this player was in, as crew list shows them. Case, spaces "
            "and apostrophes are ignored when no stored name matches exactly.",
            show_default=False,
        ),
    ] = None,
    world: Annotated[
        bool,
        typer.Option(
            "--world",
            help="The fights in the open world instead, from the combat logs crew scan-log "
            "read: when, where, who was against you and with you, and how each ended.",
        ),
    ] = False,
    no_links: NoLinksOpt = False,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """The battlegrounds and arenas wowlab's crew database keeps, newest
    first: when, on which map, whether your side won, and who was with you
    and against you. Name a player to list only the matches they were in.
    With --world, the open-world encounters read from combat logs instead.
    Nothing is changed.

    \f
    JSON: CrewMatchesReport."""
    opened = _open_book(root, flavor, account)
    book, place = opened.book, opened.place
    reading = _crew_region(opened)
    outcome, kept = _from_database(opened, reading)
    target = _target(opened)
    caveat = _sync_caveat(outcome)
    key: str | None = None
    found: list[crewdb.CrewMatchRow] = []
    encounters: list[crewdb.CrewWorldEncounterRow] = []
    never_on = target is None or (book.state == "not_turned_on" and not kept)
    if target is not None and not never_on:
        assert place is not None
        if name is not None:
            held = crewdb.holds(target.flavor_folder, target.account)
            known = list(dict.fromkeys([*(p.key for p in kept), *held]))
            keys = _one_of(known, name)
            if not keys:
                also = f" {caveat}" if caveat is not None else ""
                raise CliError(
                    f"no player {name!r} in the crew book of {_place_words(place)}{also}"
                )
            if len(keys) > 1:
                raise CliError(
                    f"{name!r} matches {len(keys)} players ({', '.join(keys)}); type the name "
                    "as crew list shows it",
                    EXIT_USAGE,
                )
            key = keys[0]
        if world:
            encounters = crewdb.world_encounters(target.flavor_folder, target.account, key)
        else:
            found = crewdb.matches(target.flavor_folder, target.account, key)
    if never_on:
        words = _never_on(opened.places if place is None else [place])
        lines: list[str] = []
    else:
        assert place is not None
        whose = f" with {key} in them" if key is not None else ""
        if world:
            n = "1 encounter" if len(encounters) == 1 else f"{len(encounters)} encounters"
            words = (
                f"Open-world encounters{whose} wowlab keeps for the crew book of "
                f"{_place_words(place)}, newest first: {n}."
            )
            lines = [line for e in encounters for line in _encounter_lines(e)]
        else:
            n = "1 match" if len(found) == 1 else f"{len(found)} matches"
            words = (
                f"Matches{whose} wowlab keeps for the crew book of {_place_words(place)}, "
                f"newest first: {n}."
            )
            lines = [line for m in found for line in _match_lines(m)]
    named = (
        [k for e in encounters for k in (*e.foes, *e.allies, *e.your_kills, *e.killed_you)]
        if world
        else [k for m in found for k in (*m.team, *m.foes)]
    )
    rows = {p.key: p for p in kept}
    picked = [rows[k] for k in dict.fromkeys(named) if k in rows]
    profiles = (
        [
            CrewProfile(key=r.key, game_name=r.game_name, region=r.region, links=r.links)
            # `CrewProfile` carries no portrait: none is looked up.
            for r in (_linked(picked, opened, portraits=False) if not no_links else picked)
        ]
        if json_out  # the text lists no link
        else []
    )
    report = CrewMatchesReport(
        flavor_folder=place.flavor_folder if place else None,
        account=place.account if place else None,
        file=place.file if place else None,
        state=book.state,
        typed=name,
        player=key,
        total=len(encounters) if world else len(found),
        matches=found,
        places=opened.places,
        words=words,
        lines=lines,
        notes=_WORLD_NOTES if world else _MATCH_NOTES,
        sync=outcome,
        world=world,
        encounters=encounters,
        region=_region_fields(reading)[0],
        region_absent=_region_fields(reading)[1],
        profiles=profiles,
    )
    if json_out:
        _emit(report)
        return
    _say(words)
    if caveat is not None:
        _say(caveat)
    for line in lines:
        _say(line)
    # The notes are printed only under listed matches, so only then do they
    # carry the caveat.
    shown_notes = notes and bool(lines)
    region_line = None if never_on else _crew_region_line(reading, unconfirmed=not shown_notes)
    if region_line is not None:
        _say(region_line)
    if lines:
        _say_notes(_WORLD_NOTES if world else _MATCH_NOTES, notes)


# ─── Trade-channel prices (M22-12) ───────────────────────────────────────────

PRICES_SHOWN = 500
"""`crew prices` shows at most this many Trade lines, the newest, in its
text and its `--json` (`lines_matched` counts them all)."""

# Said under every answer (domain review): what these prices are.
_PRICE_CAVEAT = (
    "These are what players typed in the Trade channel, not an auction-house or market "
    "price; whether a price is for one or for a stack is not read."
)
_PRICE_NOTES = [
    "Each price is read from what a player typed in the Trade channel: the first amount of "
    "money written after an item's link and before the next one (50g, 1.5k, 5g 50s). A "
    "line that names no amount after an item shows no price for it. A line that says WTB, "
    "buying or LF offers its amount; one that says WTS or selling asks it.",
    "The crew book keeps Trade-channel lines only while its Trade switch is on in the game "
    "(/wowlab crew trade on, with the crew book on), and only out of combat; wowlab's crew "
    "database keeps them after the game's list drops them.",
]


class CrewPriceLine(_Out):
    """One Trade-channel line `crew prices` shows: who wrote it, when first
    and last, how often, whether it sells or buys, and the line itself
    (each link as `[name]`), given once however many items it names."""

    who: str
    first_at: int
    last_at: int
    times: int
    side: crewchat.Side | None
    text: str


class CrewPriceRow(_Out):
    """One price a shown Trade line asked (or, for a line that buys,
    offered) for one item: the item's number and name, the price in copper
    and as it was written (None when the line names none for it), whether
    the line sells or buys, who wrote it, when it was last said and how
    often, and `line`, the place of its line in `lines` (from 0)."""

    item_id: int
    item_name: str
    copper: int | None
    written: str | None
    side: crewchat.Side | None
    who: str
    last_at: int
    times: int
    line: int


class CrewPricesReport(_Out):
    """`wowlab crew prices --json`: the prices Trade-channel lines asked,
    from wowlab's crew database after a sync (`sync`, as in `CrewReport`),
    newest line first; with an item named (`item`, as typed: a name or a
    number), only that item's. `lines` holds at most `limit` lines (the
    newest), `rows` one per item of each; `lines_matched` counts every line
    that names the item (every line without one), `lines_kept` every Trade
    line the database keeps. `caveat` is the sentence the text output
    always ends with."""

    flavor_folder: str | None
    account: str | None
    file: str | None
    state: crewbook.State
    item: str | None
    lines: list[CrewPriceLine]
    rows: list[CrewPriceRow]
    lines_matched: int
    lines_kept: int
    limit: int
    caveat: str
    notes: list[str]
    sync: crewdb.SyncOutcome | None = None


def _item_number(item: str) -> int | None:
    """`item` as an item number: ASCII digits only (a superscript or another
    script's digit is a name), else None."""
    text = item.strip()
    if not (text.isascii() and text.isdecimal()) or len(text) > 10:
        return None
    return int(text)


def _wants(item: str | None) -> Callable[[crewdb.ChatTradeRow], bool] | None:
    """Whether a line names `item` (its number, or a name that folds the
    same); None takes every line."""
    if not item:
        return None
    want = crewbook.fold(item)
    number = _item_number(item)
    return lambda line: any(i.id == number or crewbook.fold(i.name) == want for i in line.items)


def _price_report_rows(
    lines: Sequence[crewdb.ChatTradeRow], item: str | None
) -> tuple[list[CrewPriceLine], list[CrewPriceRow]]:
    """The shown lines, and each of their items (with `item`, only that
    item's) as a row naming its line."""
    want = crewbook.fold(item) if item else ""
    number = _item_number(item) if item else None
    shown: list[CrewPriceLine] = []
    rows: list[CrewPriceRow] = []
    for n, line in enumerate(lines):
        shown.append(
            CrewPriceLine(
                who=line.who,
                first_at=line.first_at,
                last_at=line.last_at,
                times=line.times,
                side=line.side,
                text=line.text,
            )
        )
        for a in line.asked:
            if item and a.item_id != number and crewbook.fold(a.item_name) != want:
                continue
            rows.append(
                CrewPriceRow(
                    item_id=a.item_id,
                    item_name=a.item_name,
                    copper=a.copper,
                    written=a.written,
                    side=line.side,
                    who=line.who,
                    last_at=line.last_at,
                    times=line.times,
                    line=n,
                )
            )
    return shown, rows


# A price a line that buys names is offered, not asked (domain review).
_SIDE_WORDS = {"sell": "asked, selling", "buy": "offered, buying", None: "asked"}


@crew_app.command("prices", short_help="The prices players asked in the Trade channel.")
@_handled
def crew_prices(
    item: Annotated[
        str | None,
        typer.Argument(
            metavar="[ITEM]",
            help="Only this item: its name as the link showed it (case and spaces ignored) "
            "or its number.",
            show_default=False,
        ),
    ] = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """The prices players asked (or offered) in the Trade channel for the
    items they linked, the newest 500 lines: the item, the price, who wrote
    it and when. These are what players typed, not an auction-house price.
    The crew book keeps Trade lines only while its Trade switch is on in the
    game (/wowlab crew trade on). Nothing is changed.

    \f
    JSON: CrewPricesReport."""
    opened = _open_book(root, flavor, account)
    book, place = opened.book, opened.place
    outcome, _ = _from_database(opened, _crew_region(opened))
    target = _target(opened)
    got = (
        crewdb.trade_lines(target.flavor_folder, target.account, PRICES_SHOWN, _wants(item))
        if target
        else crewdb.TradeLines()
    )
    lines, rows = _price_report_rows(got.lines, item)
    report = CrewPricesReport(
        flavor_folder=place.flavor_folder if place else None,
        account=place.account if place else None,
        file=place.file if place else None,
        state=book.state,
        item=item,
        lines=lines,
        rows=rows,
        lines_matched=got.matched,
        lines_kept=got.kept,
        limit=PRICES_SHOWN,
        caveat=_PRICE_CAVEAT,
        notes=_PRICE_NOTES,
        sync=outcome,
    )
    if json_out:
        _emit(report)
        return
    caveat = _sync_caveat(outcome)
    if target is None or (book.state == "not_turned_on" and not got.kept):
        _say(_never_on(opened.places if place is None else [place]))
        return
    priced = [r for r in rows if r.copper is not None]
    which = f" for {item}" if item else ""
    newest = (
        f"; the newest {len(lines):,} of the {got.matched:,} shown"
        if got.matched > len(lines)
        else ""
    )
    _say(
        f"Trade-channel prices{which}: {len(priced):,} in {got.kept:,} Trade "
        f"{'line' if got.kept == 1 else 'lines'} wowlab keeps ({_AS_OF}){newest}."
    )
    if caveat is not None:
        _say(caveat)
    for r in rows:
        times = f", said {r.times:,} times" if r.times > 1 else ""
        price = (
            "no price"
            if r.copper is None
            else f"{crewchat.money_words(r.copper)} {_SIDE_WORDS[r.side]}"
        )
        _say(
            f"  {r.item_name} (item {r.item_id}): {price}, {r.who}, "
            f"{_date(r.last_at)} {_hour_minute(r.last_at)}{times}"
        )
    _say(_PRICE_CAVEAT)
    if rows:
        _say_notes(_PRICE_NOTES, notes)


# ─── sync (§21.3, M20-01) ────────────────────────────────────────────────────


# Said by `crew sync` when the book is off (M22-02): off stops the taking.
_SPY_OFF = "The crew book is turned off, so nothing was taken from the Spy addon's saved data."


class CrewSyncReport(_Out):
    """`wowlab crew sync --json`: what a sync of one game account's crew book
    into wowlab's crew database did (`sync`; None when the book was never
    turned on), what `--adopt` did first (`adopted`; None without it), and
    how many players the database keeps afterwards (`total`). `words` is
    the sentence the text output opens with; `spy`, what the same run took
    from the Spy addon's saved data."""

    flavor_folder: str | None
    account: str | None
    file: str | None
    state: crewbook.State
    sync: crewdb.SyncOutcome | None
    adopted: crewdb.AdoptOutcome | None
    total: int
    words: str
    # M22-02: what taking the Spy addon's saved data did; None when it did
    # not run (a book not on, or a held sync declined).
    spy: crewdb.SpySyncOutcome | None = None
    # M22-07: the pin of a held sync, which `--expect` takes back: the saved
    # file's SHA-256 as read, and the SHA-256 of the plan shown (its counts,
    # `_sync_plan_sha256`). None when the sync was not held.
    target_sha256: str | None = None
    plan_sha256: str | None = None


def _sync_plan_sha256(plan: crewdb.SyncPlan) -> str:
    """The SHA-256 of a held sync's plan, as `--expect` pins it: its counts
    in one canonical JSON encoding."""
    text = json.dumps(plan.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _sync_plan_line(plan: crewdb.SyncPlan) -> str:
    matches = f"{plan.matches_added} {'match' if plan.matches_added == 1 else 'matches'}"
    ratings = plan.ratings_changed - plan.ratings_removed
    notes = plan.notes_changed - plan.notes_removed
    return (
        f"A sync would add {_plural(plan.players_added, 'player')} and {matches}, update "
        f"{_plural(plan.players_updated, 'player')} (changing {_plural(ratings, 'rating')} "
        f"and {_plural(notes, 'note')}, and removing "
        f"{_plural(plan.ratings_removed, 'rating')} and {_plural(plan.notes_removed, 'note')}), "
        f"and mark {_plural(plan.left_game_list, 'player')} as no longer in the game's list. "
        "It never lowers a count the database keeps."
    )


@crew_app.command(
    "sync", short_help="Copy what is new in the crew book into wowlab's crew database."
)
@_handled
def crew_sync(
    adopt: Annotated[
        bool,
        typer.Option(
            "--adopt",
            help="First make this game account's crew database, kept for a flavor folder "
            "since renamed or for another install folder, this install's. It is moved, never "
            "merged with another.",
        ),
    ] = False,
    expect: Annotated[
        str | None,
        typer.Option(
            "--expect",
            metavar="PIN",
            help="Sync a held book only if WowLab.lua is still as an earlier run's --json read "
            "it and the sync would change the same counts (its target_sha256 and plan_sha256, "
            "joined by ':'): else refused, exit 3, nothing synced. For a plan shown by one run "
            "and confirmed by another.",
        ),
    ] = None,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="Do not ask before syncing a held book.")
    ] = False,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Copy what is new in the crew book (WowLab.lua, as of your last logout
    or /reload) into wowlab's own crew database, which keeps every player
    for good, even once the game's list has dropped them, and with it what
    the Spy addon saved for each of the account's characters: each sighting
    (when, where, level, guild, hostile or not), its kill-on-sight list and
    its counts, while the book is on. Nothing in the game folder is
    changed, Spy's files included. crew list and crew show do this first.

    When the book is not the one the database was filled from, or wowlab put
    WowLab.lua back since the last sync (a snapshot restore, an undo or a
    merge), the sync shows what it would change and asks first (type y to
    sync, or give --yes), and it never lowers a count. A book that is not
    held syncs as crew list's does, --yes or not.

    \f
    JSON: CrewSyncReport."""
    pin = _pin(expect, "sync")
    opened = _open_book(root, flavor, account)
    book, place = opened.book, opened.place
    target = _target(opened)
    if target is None or book.state == "not_turned_on" or opened.data is None:
        words = _never_on(opened.places if place is None else [place])
        if json_out:
            _emit(
                CrewSyncReport(
                    flavor_folder=place.flavor_folder if place else None,
                    account=place.account if place else None,
                    file=place.file if place else None,
                    state=book.state,
                    sync=None,
                    adopted=None,
                    total=0,
                    words=words,
                )
            )
            return
        _say(words)
        return
    adopted = crewdb.adopt(target) if adopt else None
    show = _say_err if json_out else _say
    if adopted is not None:
        show(adopted.words)

    data = opened.data
    stale = False

    def ask(plan: crewdb.SyncPlan, why: str) -> bool:
        nonlocal stale
        show(why)
        show(_sync_plan_line(plan))
        if pin is not None and pin != [_sha(data), _sync_plan_sha256(plan)]:
            stale = True
            return False
        try:
            _confirm("Sync this crew book into wowlab's crew database?", yes)
        except typer.Exit:
            return False
        return True

    outcome = crewdb.sync(target, data, book, by_hand=True, confirm=ask, reread=_rereader(opened))
    if stale:
        raise CliError(
            "WowLab.lua is not as the plan read it, or the sync would now change other counts: "
            "it changed after the plan was made, so nothing was synced; run crew sync again "
            "to see the new plan",
            EXIT_REFUSED,
        )
    spied = _crew_sync_spy(opened, target, by_hand=True) if outcome.state != "declined" else None
    total = len(crewdb.read(target.flavor_folder, target.account))
    words = f"{outcome.words} ({_place_words(place)}, {_AS_OF})" if place else outcome.words
    pinned = bool(outcome.held) and outcome.plan is not None
    report = CrewSyncReport(
        flavor_folder=target.flavor_folder,
        account=target.account,
        file=target.file,
        state=book.state,
        sync=outcome,
        adopted=adopted,
        total=total,
        words=words,
        spy=spied,
        target_sha256=_sha(data) if pinned else None,
        plan_sha256=_sync_plan_sha256(outcome.plan)
        if outcome.plan is not None and pinned
        else None,
    )
    failed = outcome.state in ("declined", "skipped", "refused", "elsewhere")
    if json_out:
        _emit(report)
    elif outcome.state == "declined":
        pass  # the confirm step said so
    elif failed:
        _say_err(words)
    else:
        _say(words)
    # The same refusal as the book's is said once.
    repeated = (
        spied is not None
        and spied.state in ("skipped", "elsewhere")
        and spied.state == outcome.state
    )
    if not json_out and spied is not None and spied.state != "none" and not repeated:
        (_say_err if spied.state in ("skipped", "elsewhere") else _say)(spied.words)
    if not json_out and book.state == "off":
        _say(_SPY_OFF)
    if failed:
        raise typer.Exit(EXIT_ERROR)


# ─── the open world, from the combat log (§21.3, M20-18) ─────────────────────

_WORLD_NOTES = [
    "The log holds only what the game wrote while /combatlog was on, and only what it showed "
    "you: your own hits always, other players' only near you. The game writes it in chunks, so "
    "a read while you play lags behind.",
    "Only damage counts: a player who only stunned, feared or missed you is not counted yet.",
    "Dungeons, raids and battlegrounds are left out by the game's map table. A fight on a map "
    "it does not hold is kept but set aside, with its players: counted and listed nowhere until "
    "a later table names the map. An arena is left out by the log's arena-match lines or a "
    "match wowlab keeps on its map; how the table classes this game's arenas is not yet "
    "confirmed. Without the table, the zone line decides, and a dungeon's, raid's or "
    "battleground's can look like the open world's; then, unless wowlab keeps a match on that "
    "battleground's map, its killing blows and deaths are not read as a battleground's: "
    "download the map table (wowlab db2 fetch Map). A match is kept once the game saves it, "
    "at /reload or logout.",
    "The map table is the one for the game version installed now; a log written before a patch "
    "is judged by it too.",
    "A duel cannot be told from the log, so one fought in the open world counts as a fight.",
    "In a battleground or arena only your killing blows on players and your deaths to them are "
    "read: a death goes to the player whose hit killed you, else, when the log shows no killing "
    "hit and nothing but a player hit you just before, to the one who last hurt you in the 30 "
    "seconds before; a creature's, a guard's or a fall's death goes to no one. Each joins the "
    "match the game's scoreboard recorded on that map while you were there, and counts in it "
    "when that player was on its other side; otherwise it is a battleground fight of its own. "
    "No battleground's combat log has been checked yet, so how the game writes killing blows "
    "and deaths there, and a player's melee on another player, is not yet confirmed.",
    "Which flags the game writes for a hostile player, a group member, a pet and a guardian is "
    "not yet confirmed.",
    "A player's name is kept as Name-Realm, the realm without spaces or hyphens as the crew "
    "book keeps players of your own realm; how the book keeps another realm's names is not yet "
    "confirmed, and the game's id links the same character under another name.",
    "Times are in this computer's time zone.",
]
_NO_OWNER = (
    "wowlab does not know which characters are yours: no character of game account {account} "
    "has its game id in the lab-addon's saved file yet. Log in once on each character with the "
    "lab-addon on, then log out or /reload, and run this again."
)
_MAX_PARTS = 10_000
"""A log is read and kept a bounded part at a time (`worldpvp.MAX_READ_PLAYERS`);
at most this many parts in one run."""
_MAX_LOGS = 1_000
"""`crew scan-log` with no PATH looks at most at this many logs, the newest
of the Logs folder, oldest first (M20-19: the lab-addon's switch starts a new
log at each switch-on [verify])."""


class CrewScanLogFile(_Out):
    """One log a `crew scan-log` with no PATH looked at: its name (relative
    to the flavor folder) and what its read did (`state` `unchanged` when it
    was read before and has not grown); or, for a log that could not be
    read, no `scan` and `unreadable`, the reason (the other logs are read
    all the same)."""

    log: str
    scan: crewdb.WorldOutcome | None = None
    unreadable: str | None = None

    def unreadable_text(self) -> str:
        return self.unreadable or "not read"


MapTableState = Literal["read", "missing", "unreadable", "no_version"]
"""As `maptable.MapTableState` (kept here: `crew` loads the game-data
client only when a combat log is read)."""


class CrewScanLogReport(_Out):
    """`wowlab crew scan-log --json`: one combat log read for the players
    who fought you in the open world, into one game account's crew
    database. `log` is the file read (relative to the flavor folder when it
    is in it; with no PATH, the last log looked at), `scan` what that read
    did; with no PATH (M20-19) every log of the Logs folder not read before
    is read, oldest first, each once (the newest 1,000), and `logs` lists
    each log looked at, `logs_read` how many had something new,
    `logs_already_read` how many had nothing new, `logs_unreadable` how many
    could not be read (skipped) and `logs_not_looked_at` how many older logs
    were past the newest 1,000; `characters` how many of the account's
    characters wowlab
    knows by their game id (the lab-addon's) and `characters_without_id`
    how many it has a lab-addon record of with no game id (their fights
    are not read), `scan` what the read found and kept (`state`, offsets,
    counts; never a name), `words` the sentence the text output opens with
    and `lines` the lines after it."""

    flavor_folder: str
    account: str
    log: str
    characters: int
    scan: crewdb.WorldOutcome
    words: str
    lines: list[str]
    notes: list[str]
    characters_without_id: int = 0
    logs: list[CrewScanLogFile] = pydantic.Field(default_factory=list)
    logs_read: int = 0
    logs_already_read: int = 0
    logs_unreadable: int = 0
    logs_not_looked_at: int = 0
    # M21-02: logs read again from their start because an earlier wowlab
    # keyed their launch-client players the old way (the schema-5 step).
    logs_read_again: int = 0
    # M21-02: logs the schema-5 step could not read again (their players
    # keep the old key; said once), and ratings and notes moved from an old
    # launch-log key to the full name, or left because the match was not
    # unambiguous.
    logs_kept_old_keys: int = 0
    marks_carried: int = 0
    marks_not_carried: int = 0
    # M22-22: the game's map table for the flavor's version: `map_table`
    # true when it was read (`map_table_state` `read`; `missing`: not
    # downloaded; `unreadable`: downloaded but it cannot be read, so
    # downloading it again changes nothing; `no_version`), `map_version`
    # the game version whose table was looked for (None when unknown),
    # `map_lines` the lines the text says about it, and what the re-check of
    # earlier reads against it did.
    map_table: bool = False
    map_table_state: MapTableState = "no_version"
    map_version: str | None = None
    map_lines: list[str] = pydantic.Field(default_factory=list)
    recheck: crewdb.WorldRecheck = pydantic.Field(default_factory=crewdb.WorldRecheck)
    # M22-15 (review): the sync of the book run first, so its matches are kept.
    sync: crewdb.SyncOutcome | None = None


def _recheck_line(recheck: crewdb.WorldRecheck) -> str | None:
    """What the re-check of earlier reads against the map table did, or
    None when it changed nothing."""
    if recheck.skipped:
        return (
            "The open-world encounters an earlier read kept were not checked against the game's "
            "map table: another wowlab was writing the crew database; the next read checks them."
        )
    if not recheck.checked:
        return None
    parts: list[str] = []
    if recheck.removed:
        removed = (
            f"removed {recheck.removed:,} that {'was' if recheck.removed == 1 else 'were'} in a "
            "dungeon, raid, battleground or arena"
        )
        if recheck.players_removed:
            removed += f", and {_plural(recheck.players_removed, 'player')} only those fights held"
        parts.append(removed)
    if recheck.set_aside:
        parts.append(
            f"set aside {recheck.set_aside:,} on a map the table does not know: kept, with "
            "their players, but counted and listed nowhere until a later table names the map"
        )
    if recheck.brought_back:
        parts.append(
            f"brought back {recheck.brought_back:,} set aside before, whose map the table now "
            "names as the open world"
        )
    if not parts:
        parts.append("all are the open world")
    tail = ""
    if recheck.removed or recheck.set_aside:
        which = (
            "removed and set aside"
            if recheck.removed and recheck.set_aside
            else "removed"
            if recheck.removed
            else "set aside"
        )
        tail = (
            f". The ones {which} no longer count toward the open-world record or Nemesis; the "
            "copies wowlab keeps beside its crew database still hold them"
        )
    return (
        f"Checked {_plural(recheck.checked, 'open-world encounter')} an earlier read kept "
        f"against the game's map table: {'; '.join(parts)}{tail}."
    )


def _map_lines(
    table: "maptable.MapTable",
    folder: str,
    recheck: crewdb.WorldRecheck,
    unknown: list[int],
    count: int,
) -> list[str]:
    """What the text says about the map table: why it was not used, the
    fights on maps it does not hold, and what the re-check removed."""
    lines: list[str] = []
    said = _map_table_line(table, folder)
    if said is not None:
        lines.append(f"  {said}")
    if count:
        ids = ", ".join(str(i) for i in unknown)
        lines.append(
            f"  Set aside: {_plural(count, 'fight')} on a map the game's map table does not hold "
            f"({'id' if len(unknown) == 1 else 'ids'} {ids}), so wowlab cannot tell whether "
            f"{'it was' if count == 1 else 'they were'} in the open world: kept, with "
            f"{'its' if count == 1 else 'their'} players, but counted and listed nowhere until "
            "a later table names the map."
        )
    done = _recheck_line(recheck)
    if done is not None:
        lines.append(f"  {done}")
    return lines


def _owner_guids(lay: layout.Layout, account: str) -> tuple[dict[str, str | None], int]:
    """Your characters' game ids (the lab-addon's schema 5 record), each
    with its realm as stored, and how many characters have a record with no
    game id; the GUID is the only way a log names you."""
    owners: dict[str, str | None] = {}
    without = 0
    for c in labaddon.read_all(lay, account=account):
        record = c.record
        guid = None
        if isinstance(record, labaddon.CharDBV5) and isinstance(
            record.identity, labaddon.IdentityV5
        ):
            guid = record.identity.guid
            if isinstance(guid, str) and crewbook.guid_shaped(guid):
                # M21-11: an older addon's `realm_from = "full_name"` holds the
                # full name's second value, very likely the second name on
                # Forever, never a home realm for a log name without one.
                realm = record.identity.realm
                if record.identity.realm_from == "full_name":
                    realm = None
                owners[guid] = realm
                continue
        if record is not None:
            without += 1
    return owners, without


def _log_label(lay: layout.Layout, path: Path) -> str:
    try:
        return path.relative_to(lay.flavor_path).as_posix()
    except ValueError:
        return str(path)


def _scan_lines(out: crewdb.WorldOutcome, without: int) -> list[str]:
    how = {
        "new": "the whole log",
        "continued": "from where the last read stopped",
        "moved": "from where a read of the same log under another name stopped",
        "restarted": "from its start: the file began differently, so it is a new log",
        "already_read": "nothing: it is an earlier copy of a log already read",
    }[out.how]
    parts = f", in {out.parts:,} parts" if out.parts > 1 else ""
    lines = [f"  Read {how} (bytes {out.read_from:,} to {out.read_to:,}{parts})."]
    lines.append(
        f"  Fights with players in the open world: {out.fights:,}; in a dungeon, raid, "
        f"battleground or arena, not counted: {out.outside_world:,}."
    )
    if out.battleground_kills or out.battleground_deaths or out.battleground_deaths_uncredited:
        # M22-15: what the log showed in battlegrounds and arenas.
        uncredited = (
            f"; {_plural(out.battleground_deaths_uncredited, 'death')} no player could be "
            "credited with"
            if out.battleground_deaths_uncredited
            else ""
        )
        lines.append(
            f"  In battlegrounds and arenas: your killing blows on players "
            f"{out.battleground_kills:,}, your deaths to them {out.battleground_deaths:,}"
            f"{uncredited}."
        )
    if out.battleground_left_out:
        lines.append(
            f"  Not kept: {_plural(out.battleground_left_out, 'battleground killing blow')} (past "
            f"{crewdb.MAX_BG_KILLS:,}, at an impossible time, or not a name wowlab can key)."
        )
    if out.no_zone or out.no_time or out.bad_lines or out.pet_hits_no_owner:
        lines.append(
            f"  Not counted: {out.no_zone:,} before the log named a zone, {out.no_time:,} with a "
            f"time wowlab could not read, {out.bad_lines:,} lines wowlab could not read, "
            f"{out.pet_hits_no_owner:,} hits from pets with no owner in the log."
        )
    if out.encounters_left_out or out.players_left_out:
        lines.append(
            f"  Not kept: {out.encounters_left_out:,} encounters (past "
            f"{crewdb.MAX_WORLD_ENCOUNTERS:,} or at an impossible time) and "
            f"{out.players_left_out:,} players (a name not Name-Realm, more than "
            f"{crewdb.MATCH_SIDE_MAX} on one side, or past {crewdb.MAX_PLAYERS:,} in the "
            "database)."
        )
    if without:
        lines.append(
            f"  {_plural(without, 'character')} of this game account "
            f"{'has' if without == 1 else 'have'} no game id stored yet, so "
            f"{'its' if without == 1 else 'their'} fights were not read: log in once on each "
            "with the lab-addon on."
        )
    return lines


_SUMMED = (
    "fights",
    "outside_world",
    "unknown_map",
    "no_zone",
    "no_time",
    "bad_lines",
    "pet_hits_no_owner",
    "encounters_added",
    "encounters_set_aside",
    "encounters_left_out",
    "opponents",
    "allies",
    "players_added",
    "players_left_out",
    "battleground_kills",
    "battleground_deaths",
    "battleground_deaths_uncredited",
    "battleground_opponents",
    "battleground_left_out",
)


def _ids_joined(*lists: list[int]) -> list[int]:
    """The instance ids of several reads, each once, in order, at most
    `worldpvp.MAX_UNKNOWN_MAPS`."""
    out: list[int] = []
    for ids in lists:
        out += [i for i in ids if i not in out]
    return out[: worldpvp.MAX_UNKNOWN_MAPS]


def _joined(first: crewdb.WorldOutcome, later: crewdb.WorldOutcome) -> crewdb.WorldOutcome:
    """Two parts of one read as one outcome: counts added up, from the
    first part's start to the later part's end."""
    update: dict[str, object] = {k: getattr(first, k) + getattr(later, k) for k in _SUMMED}
    update["unknown_maps"] = _ids_joined(first.unknown_maps, later.unknown_maps)
    state = later.state
    if state == "unchanged" and first.state == "scanned":
        state = "scanned"
    update.update(read_to=later.read_to, parts=first.parts + later.parts, state=state)
    return first.model_copy(update=update)


def _read_log_parts(
    target: crewdb.Target,
    path: Path,
    owners: dict[str, str | None],
    second_names: bool = False,
    maps: dict[int, int] | None = None,
) -> crewdb.WorldOutcome:
    """Read the log and keep what it holds, a bounded part at a time: each
    part is read from where the last stopped and kept in its own write."""
    key = os.path.realpath(path)
    outcome: crewdb.WorldOutcome | None = None
    for _ in range(_MAX_PARTS):
        try:
            size, head = combatlog.head(path)
        except OSError as exc:
            raise CliError(f"cannot read the combat log {path}: {exc.strerror or exc}") from exc
        head_sha = hashlib.sha256(head).hexdigest()
        pvp_maps = crewdb.world_maps(target.flavor_folder, target.account)
        resume = crewdb.world_resume(target.flavor_folder, target.account, key, size, head_sha)
        try:
            scan = worldpvp.read_world(
                path,
                owners,
                start=resume.start,
                state=resume.state,
                pvp_maps=pvp_maps,
                second_names=second_names,
                maps=maps,
            )
        except OSError as exc:
            raise CliError(f"cannot read the combat log {path}: {exc.strerror or exc}") from exc
        part = crewdb.record_world(target, key, size, head_sha, resume, scan)
        outcome = part if outcome is None else _joined(outcome, part)
        if not scan.more or part.state != "scanned":
            break
    assert outcome is not None
    if outcome.parts > 1 and outcome.state == "scanned":
        outcome = outcome.model_copy(update={"words": crewdb.scanned_words(outcome)})
    return outcome


@crew_app.command(
    "scan-log",
    short_help="Read combat logs for PvP fights in the open world and battlegrounds.",
)
@_handled
def crew_scan_log(
    path: Annotated[
        Path | None,
        typer.Argument(
            metavar="[PATH]",
            help="The combat log to read; when not given, every log in the game's Logs folder "
            "not read before (the newest 1,000), oldest first.",
            show_default=False,
        ),
    ] = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes: NotesOpt = False,
) -> None:
    """Read a combat log (turn it on in game with /combatlog; the lab-addon
    turns it on in the open world, battlegrounds and arenas) for the players
    who fought you outside dungeons, raids, battlegrounds and arenas, and
    keep them in wowlab's own crew database with who fought beside you and
    how each fight ended; in battlegrounds and arenas, your killing blows on
    players and your deaths to them, each counted in the match the game's
    scoreboard recorded there when that player was on its other side, else
    as a battleground fight of its own. No battleground's combat log has
    been checked yet, so how the game writes killing blows and deaths there
    is not yet confirmed. Which maps are instances comes from the game's
    map table, once downloaded (wowlab db2 fetch Map). The log holds only
    what the game showed you while logging was on. Each log is read once; a
    log that grew is read on from where the last read stopped. Without PATH
    every log in the Logs folder not read before is read (the newest
    1,000), oldest first; one that cannot be read is skipped and named.
    Nothing in the game folder is changed.

    \f
    JSON: CrewScanLogReport."""
    opened = _open_book(root, flavor, account)
    target = _target(opened)
    if target is None or opened.where is None:
        raise CliError(
            "several game accounts and no crew book to choose by; choose one with --account",
            EXIT_USAGE,
        )
    chosen_flavor, lay = opened.where
    owners, without = _owner_guids(lay, target.account)
    if not owners:
        raise CliError(_NO_OWNER.format(account=target.account))
    # M22-15 (review): the book is synced first, so the matches the saved
    # file holds (the game saves a match at /reload or logout) are kept and
    # their maps known (`world_maps`): a battleground saved since the last
    # sync is read as one even without the game's map table. One played
    # since the last save is not in the file yet.
    synced: crewdb.SyncOutcome | None = None
    if opened.book.state != "not_turned_on" and opened.data is not None:
        synced = crewdb.sync(target, opened.data, opened.book, reread=_rereader(opened))
    # M22-22: the open world is told from the instances by the game's map
    # table for this flavor's version, when it is cached; the encounters an
    # earlier read kept are checked against it once a log is found to read
    # (`_recheck`), and what that removed is said whatever the read does.
    table = _map_table(chosen_flavor.version)
    maps = table.usable()
    rechecked: list[crewdb.WorldRecheck] = []

    def recheck() -> None:
        if maps is not None and not rechecked:
            rechecked.append(crewdb.recheck_world(target, maps))

    def said_if_failed(exc: CliError) -> NoReturn:
        line = _recheck_line(rechecked[0]) if rechecked else None
        if line is not None:
            _say_err(line)
        raise exc

    # M21-02: four-part unit names are first and second name only where the
    # flavor's characters have second names (read from the folders, L6).
    second_names = layout.has_second_names(lay)
    assert opened.place is not None
    place = _place_words(opened.place)
    if path is not None:
        recheck()
        try:
            outcome = _read_log_parts(target, path, owners, second_names, maps)
        except CliError as exc:
            said_if_failed(exc)
        label = _log_label(lay, path)
        words = f"{outcome.words} ({place}, {label})"
        lines = _scan_lines(outcome, without) if outcome.state in ("scanned", "unchanged") else []
        files = [CrewScanLogFile(log=label, scan=outcome)]
        older = 0
    else:
        # Imported here: `crew` loads no other command's module until a log is needed.
        from wowlab_core.cli._cmd_log import _logs_dir

        logs = _logs_dir(lay)
        every = combatlog.find_logs(logs) if logs is not None else []
        found = every[-_MAX_LOGS:]
        if not found:
            raise CliError(
                f"no combat log in {lay.flavor_path}: turn logging on in game with /combatlog, "
                "fight, then run this again"
            )
        recheck()
        if len(found) == 1:
            try:
                outcome = _read_log_parts(target, found[0], owners, second_names, maps)
            except CliError as exc:
                said_if_failed(exc)
            label = _log_label(lay, found[0])
            files = [CrewScanLogFile(log=label, scan=outcome)]
            words = f"{outcome.words} ({place}, {label})"
            lines = (
                _scan_lines(outcome, without) if outcome.state in ("scanned", "unchanged") else []
            )
        else:
            files = []
            for each in found:
                try:
                    got = _read_log_parts(target, each, owners, second_names, maps)
                except CliError as exc:
                    # One log that cannot be read does not hold the others.
                    cause = exc.__cause__
                    why = (
                        f"the file could not be opened: {cause.strerror or cause}"
                        if isinstance(cause, OSError)
                        else str(exc)
                    )
                    files.append(CrewScanLogFile(log=_log_label(lay, each), unreadable=why))
                    continue
                files.append(CrewScanLogFile(log=_log_label(lay, each), scan=got))
                if got.state in ("skipped", "elsewhere"):
                    break
            read_any = [f for f in files if f.scan is not None]
            if not read_any:
                said_if_failed(
                    CliError(
                        f"none of the {len(found)} combat logs in the Logs folder could be read: "
                        + files[-1].unreadable_text()
                    )
                )
            last = read_any[-1]
            assert last.scan is not None
            outcome, label = last.scan, last.log
            words, lines = _many_logs_text(files, len(found), place, without)
        older = len(every) - len(found)
        if older:
            lines.append(
                f"  {_plural(older, 'older log')} not looked at: only the newest {_MAX_LOGS:,} are."
            )
    states = [f.scan.state for f in files if f.scan is not None]
    again = sum(1 for f in files if f.scan is not None and f.scan.read_again)
    if again:
        lines.append(
            f"  {_plural(again, 'combat log')} an earlier wowlab read "
            f"{'was' if again == 1 else 'were'} read again from the start, so each player "
            "in them is now kept under their first and second name."
        )
    scans = [f.scan for f in files if f.scan is not None]
    kept_old = sum(o.logs_kept_old_keys for o in scans)
    carried = sum(o.marks_carried for o in scans)
    not_carried = sum(o.marks_not_carried for o in scans)
    if kept_old:
        lines.append(
            f"  {_plural(kept_old, 'combat log')} an earlier wowlab read could not be read "
            "again (moved, deleted or changed since): "
            f"{'its' if kept_old == 1 else 'their'} players keep the old key, the second name "
            "and the realm run together; crew forget removes one."
        )
    if carried:
        lines.append(
            f"  Kept your rating or note on {_plural(carried, 'player')} under their full name."
        )
    if not_carried:
        lines.append(
            f"  {_plural(not_carried, 'player')} rated or noted under an old key "
            f"{'was' if not_carried == 1 else 'were'} left as they were: their game id names "
            "more than one player, or the full name already has a rating or note; both rows "
            "are kept."
        )
    done = rechecked[0] if rechecked else crewdb.WorldRecheck()
    unknown = _ids_joined(*(o.unknown_maps for o in scans))
    map_lines = _map_lines(
        table, target.flavor_folder, done, unknown, sum(o.unknown_map for o in scans)
    )
    lines += map_lines
    caveat = _sync_caveat(synced)  # as `crew list` and `crew show` say it
    if caveat is not None:
        lines.append(f"  {caveat}")
    report = CrewScanLogReport(
        flavor_folder=target.flavor_folder,
        account=target.account,
        log=label,
        characters=len(owners),
        characters_without_id=without,
        scan=outcome,
        words=words,
        lines=lines,
        notes=_WORLD_NOTES,
        logs=files,
        logs_read=states.count("scanned"),
        logs_already_read=states.count("unchanged"),
        logs_unreadable=sum(1 for f in files if f.unreadable is not None),
        logs_not_looked_at=0 if path is not None else older,
        logs_read_again=again,
        logs_kept_old_keys=kept_old,
        marks_carried=carried,
        marks_not_carried=not_carried,
        map_table=table.state == "read",
        map_table_state=table.state,
        map_version=table.version,
        map_lines=[line.strip() for line in map_lines],
        recheck=done,
        sync=synced,
    )
    failed = outcome.state in ("skipped", "elsewhere")
    if json_out:
        _emit(report)
    elif failed:
        _say_err(words)
        for line in map_lines:  # what the re-check removed is said all the same
            _say_err(line.strip())
    else:
        _say(words)
        for line in lines:
            _say(line)
        _say_notes(_WORLD_NOTES, notes)
    if failed:
        raise typer.Exit(EXIT_ERROR)


def _many_logs_text(
    files: list[CrewScanLogFile], found: int, place: str, without: int
) -> tuple[str, list[str]]:
    """The text of a scan of several logs: how many were read, how many had
    nothing new and how many could not be read, then each log read with what
    it held and each log that could not be read with why."""
    scans = [f.scan for f in files if f.scan is not None]
    last = scans[-1]
    if last.state in ("skipped", "elsewhere"):
        named = next(f for f in files if f.scan is last)
        return f"{last.words} ({place}, {named.log})", []
    read = [f for f in files if f.scan is not None and f.scan.state == "scanned"]
    old = sum(1 for s in scans if s.state == "unchanged")
    bad = [f for f in files if f.unreadable is not None]
    encounters = sum(f.scan.encounters_added for f in read if f.scan is not None)
    unread = f"; {len(bad)} could not be read" if bad else ""
    words = (
        f"Read {_plural(len(read), 'combat log')} of {found} in the Logs folder "
        f"({old} read before, nothing new{unread}): "
        f"{_plural(encounters, 'open-world encounter')} added ({place})"
    )
    lines: list[str] = []
    for f in read:
        assert f.scan is not None
        lines.append(f"  {f.log}: {f.scan.words}")
        lines += ["  " + line for line in _scan_lines(f.scan, 0)]
    for f in bad:
        lines.append(f"  {f.log}: not read, skipped ({f.unreadable_text()})")
    if without:
        lines += _scan_lines(last, without)[-1:]
    return words, lines


_WORLD_KILL_WORDS = "your killing blow on"


def _when(seconds: int) -> str:
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(seconds))
    except (OverflowError, OSError, ValueError):
        return "a time this computer cannot show"


def _encounter_lines(e: crewdb.CrewWorldEncounterRow) -> list[str]:
    """One open-world encounter as `crew matches --world` prints it."""
    where = e.zone or "zone not recorded"
    ends: list[str] = []
    if e.your_kills:
        ends.append(f"{_WORLD_KILL_WORDS} " + ", ".join(e.your_kills))
    if e.died:
        ends.append("you died" + (" to " + ", ".join(e.killed_you) if e.killed_you else ""))
    result = "; ".join(ends) if ends else "no death or killing blow in the log"
    lines = [
        f"  {_when(e.start)} {where} (open world): {result}",
        "    Against you: " + (", ".join(e.foes) if e.foes else "none kept"),
    ]
    if e.allies:
        lines.append("    With you: " + ", ".join(e.allies))
    return lines


def _world_row(p: crewdb.CrewRow) -> str | None:
    if not (p.world_faced or p.world_allied):
        return None
    return f"in the open world against you {p.world_faced}, with you {p.world_allied}"


def _world_lines(p: crewdb.CrewRow) -> list[str]:
    """The open-world record (§21.3, M20-18), when there is one."""
    if not (p.world_faced or p.world_allied):
        return []
    lines = [
        f"  Open-world encounters against you: {p.world_faced} (your killing blows on them "
        f"{p.world_kills}, theirs on you {p.world_deaths})",
        f"  Open-world encounters with you: {p.world_allied}",
    ]
    if p.world_last is not None:
        where = f" in {p.world_zone}" if p.world_zone else ""
        first = _date(p.world_first)
        lines.append(f"  First and latest in the open world: {first}, {_date(p.world_last)}{where}")
    return lines


# ─── forget, rate, note (§20.3, M19-03) ──────────────────────────────────────

_SHA256_TEXT = re.compile(r"[0-9a-f]{64}")
# The pin part that stands for a backup file there is none of.
ABSENT = "absent"
_BACKUP_NAME = labaddon.LAB_FILE_NAME + ".bak"

CrewCommand = Literal["forget", "rate", "note"]
BackupOutcome = Literal["absent", "left_alone", "changed"]


class CrewEditReport(_Out):
    """`wowlab crew forget|rate|note --json`: the change to one game
    account's crew book, and whether it was written.

    `players` are the stored keys the change acts on. For `rate` and `note`,
    `field` is `rating` or `note`, with its value as stored (`before`) and as
    it would be (`after`; None: taken out). For `forget`, `backup` says what
    happens to the game's backup `WowLab.lua.bak` (`absent`; `left_alone`:
    it does not hold them; `changed`), and `not_reached` says what a forget
    does not reach. `changed` is false when there is nothing to change.

    The pin `--expect` takes: `target_sha256` (WowLab.lua as read) and
    `written_sha256` (the bytes it would write; None with nothing to
    change), and for `forget` also `backup_sha256` and
    `backup_written_sha256` (the backup as read and as it would be: the same
    when it is left alone, `absent` when there is none).

    `database_forgotten` (forget only) is true once the players were removed
    from wowlab's crew database and every copy it keeps (with `--all`: the
    database and its copies deleted).

    For `rate` and `note`, `database_only` is true for a player only wowlab's
    crew database keeps (the game's list dropped them): the change is made
    to the database alone, no file is written (`written_sha256` is `absent`,
    `transaction` None) and it cannot be undone. `row_sha256` is the third
    part of their pin: the SHA-256 of the player's row (key, rating and note)
    as read from the database for such a player, else `absent`.
    `database_updated` is true once the database holds the new value (for a
    player it already kept; one it does not keep yet is added by the next
    sync).

    `also_known_as` (forget of one name): the other stored keys wowlab
    keeps for the same character by the game's id, which the plan and the
    result name; they are not forgotten with it. `spy_keeps` (forget): the
    players forgotten whom the Spy addon's own saved data still holds, which
    wowlab never changes."""

    command: CrewCommand
    flavor_folder: str
    account: str
    file: str
    backup_file: str | None
    players: list[str]
    field: crewedit.Field | None
    before: str | None
    after: str | None
    backup: BackupOutcome | None
    changed: bool
    written: bool
    transaction: str | None
    target_sha256: str
    written_sha256: str | None
    backup_sha256: str | None
    backup_written_sha256: str | None
    not_reached: str | None
    notes: list[str]
    database_forgotten: bool = False
    database_only: bool = False
    row_sha256: str | None = None
    database_updated: bool = False
    # `forget` of one name: the other stored keys wowlab keeps for the same
    # character by the game's id (§21.3). Named in the plan and the result;
    # never forgotten with it.
    also_known_as: list[str] = pydantic.Field(default_factory=list)
    # `forget` (M22-02): the players forgotten whom the Spy addon's saved
    # data still holds. wowlab never changes Spy's files, so the next sync
    # takes what Spy holds of them again; the plan and the result say so.
    spy_keeps: list[str] = pydantic.Field(default_factory=list)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


_EXPECT_FIELDS_OF: dict[str, tuple[str, ...]] = {
    "forget": ("target_sha256", "written_sha256", "backup_sha256", "backup_written_sha256"),
    "rate": ("target_sha256", "written_sha256", "row_sha256"),
    "note": ("target_sha256", "written_sha256", "row_sha256"),
    # M22-07: a held `crew sync`.
    "sync": ("target_sha256", "plan_sha256"),
}
# From which part on a pin part may be `absent` rather than a SHA-256.
_ABSENT_FROM = {"forget": 2, "rate": 1, "note": 1, "sync": 2}


def _pin(expect: str | None, command: str) -> list[str] | None:
    """`--expect`, split into its parts; a usage error when it is not the
    pin an earlier run's --json gives."""
    if expect is None:
        return None
    fields = _EXPECT_FIELDS_OF[command]
    got = expect.split(":")
    ok = len(got) == len(fields) and all(
        _SHA256_TEXT.fullmatch(p) or (i >= _ABSENT_FROM[command] and p == ABSENT)
        for i, p in enumerate(got)
    )
    if not ok:
        raise CliError(
            f"--expect {expect!r} is not {':'.join(fields)}, the values an earlier run's "
            "--json gives",
            EXIT_USAGE,
        )
    return got


_EXPECT_HELP = (
    "Write only if the files are still as an earlier run's --json read them and the change "
    "would write the same bytes (its {fields}, joined by ':'): else refused, exit 3, nothing "
    "written. For a plan shown by one run and confirmed by another."
)


class _Edit:
    """A crew book a write command changes: where it is, its bytes as read,
    and the game's backup beside it."""

    def __init__(self, opened: _Opened, command: str) -> None:
        place = opened.place
        if opened.book.state == "not_turned_on" or place is None or place.file is None:
            where = _place_words(place) if place is not None else "any game account wowlab read"
            raise CliError(
                f"The crew book is not turned on for {where} ({_AS_OF}), so there is nothing "
                f"to {command}; wowlab never starts a crew book. Nothing was changed."
            )
        assert opened.where is not None
        self.flavor, self.lay = opened.where
        self.place = place
        self.rel: str = place.file
        # Read again: the bytes this run plans from are the bytes it writes from.
        self.data = _listed(labaddon.read_file_bytes, self.lay, self.rel)
        self.book = _parse_book(self.data)
        if self.book.state == "not_turned_on":
            raise CliError(
                f"The crew book of {self.words()} is gone since wowlab looked; nothing was changed."
            )
        self.backup_error: str | None = None
        self.backup_rel = self._backup()
        self.backup_data: bytes | None = None
        if self.backup_rel is not None and self.backup_error is None:
            try:
                self.backup_data = _listed(labaddon.read_file_bytes, self.lay, self.backup_rel)
                crewbook.parse_book(self.backup_data)
            except crewbook.CrewBookError as exc:
                self.backup_error = str(exc)
            except luadata.LuaDataError as exc:
                self.backup_error = (
                    f"it is not data wowlab can read (line {exc.line}, column {exc.column})"
                )
            except (WowlabError, OSError) as exc:
                self.backup_error = f"it cannot be read ({exc})"

    def _backup(self) -> str | None:
        """The game's `WowLab.lua.bak` beside the file, as the listing found
        it; None when there is none."""
        mine = [
            sv
            for sv in self.lay.saved_variables("account")
            if sv.backup
            and sv.account == self.place.account
            and sv.path.rsplit("/", 1)[-1].casefold() == _BACKUP_NAME.casefold()
        ]
        # The listing takes regular files only: anything else there under the
        # backup's name (a link, a folder) could still lead to an old book,
        # so it is refused rather than taken for no backup (looked at, never
        # followed or opened).
        folder = self.lay.flavor_path / self.rel.rsplit("/", 1)[0]
        try:
            with os.scandir(folder) as entries:
                odd = [
                    e.name
                    for e in entries
                    if e.name.casefold() == _BACKUP_NAME.casefold()
                    and not e.is_file(follow_symlinks=False)
                ]
        except OSError:
            odd = []
        if odd:
            # Only a forget needs the backup; it refuses on this.
            self.backup_error = "it is a link or a folder, not a file"
            return self.rel.rsplit("/", 1)[0] + "/" + odd[0]
        exact = [sv for sv in mine if sv.path == self.rel + ".bak"]
        if exact:
            return exact[0].path
        if len(mine) > 1:
            raise CliError(
                f"{len(mine)} files named like {_BACKUP_NAME} sit beside {self.rel}, so wowlab "
                "cannot tell which one is the game's backup. Nothing was changed."
            )
        return mine[0].path if mine else None

    def words(self) -> str:
        return _place_words(self.place)


def _parse_book(data: bytes) -> crewbook.CrewBook:
    try:
        return crewbook.parse_book(data)
    except crewbook.CrewBookError as exc:
        words = f"{exc} ({exc.detail})" if _Report.json else str(exc)
        raise CliError(words) from None


def _one_key(keys: Sequence[str], typed: str, edit: _Edit) -> str:
    """The stored key `typed` names: exact, else the only folded match
    (§20.2's rule); more than one lists the stored keys, exit 2."""
    if typed in keys:
        return typed
    want = crewbook.fold(typed)
    found = [k for k in keys if crewbook.fold(k) == want]
    if not found:
        raise CliError(
            f"no player {typed!r} in the crew book of {edit.words()}. Nothing was changed."
        )
    if len(found) > 1:
        raise CliError(
            f"{typed!r} matches {len(found)} players ({', '.join(found)}); type the name as "
            "crew list shows it. Nothing was changed.",
            EXIT_USAGE,
        )
    return found[0]


def _other_names(chosen: str, edit: _Edit) -> list[str]:
    """The other stored keys wowlab keeps for the same character as
    `chosen`, by the game's id in its shape (§21.3, one player met under
    two names): in the saved file and the game's backup of it, read from
    the entries as they are (one the reader could not read included), and
    in wowlab's crew database. For a sentence only: a forget never takes
    them."""
    held: list[tuple[str, str | None]] = list(crewedit.guids_held(edit.data).items())
    if edit.backup_data is not None:
        # A backup wowlab cannot read was refused before the forget got here.
        with contextlib.suppress(*_READ_ERRORS):
            held += list(crewedit.guids_held(edit.backup_data).items())
    held += [(r.key, r.guid) for r in crewdb.read(edit.place.flavor_folder, edit.place.account)]
    ids = {g for k, g in held if k == chosen and crewdb.guid_kept(g)}
    return sorted({k for k, g in held if k != chosen and g in ids})


def _crew_spy_keeps(edit: _Edit, keys: Sequence[str]) -> list[str]:
    """Which of `keys` the Spy addon's saved data for the account holds
    (M22-02): a player row, a kill-on-sight entry or a fight naming them,
    in any character's `Spy.lua`, read read-only. A file that cannot be
    read holds none."""
    held: set[str] = set()
    for c in spy.survey(edit.lay, account=edit.place.account).characters:
        held.update(p.name or p.key for p in c.players)
        held.update(k.key for k in c.kos)
        held.update(e.name for e in c.encounters if e.name is not None)
    return [k for k in keys if k in held]


def _crew_spy_keeps_words(keys: Sequence[str], *, one: bool) -> str | None:
    """The sentence a forget adds when the Spy addon still keeps some of
    the players (M22-02); None when it keeps none."""
    if not keys:
        return None
    who = "this player" if one else f"{len(keys)} of these players"
    return (
        f"The Spy addon still keeps {who} in its own saved data, which wowlab never changes, so "
        "the next sync takes what Spy holds of them into wowlab's crew database again; remove "
        "them in Spy to keep them out."
    )


def _not_reached(store: snapshot.SnapshotStore, n: int, *, done: bool, one: bool) -> str:
    """What a forget does not reach (§20.3), in its plan and its result:
    the snapshots, until the player removes them with `snap rm` and runs
    `snap gc` (M19-09), and exported archives."""
    them = "this player" if n == 1 else "these players"
    saves = "saved" if done else "saves"
    return (
        f"This command first {saves} a copy that still holds {them}, so `wowlab undo` can "
        "bring them back into WowLab.lua, and a sync by hand would add them to wowlab's crew "
        "database again; the history the database held (counts from before the game's list "
        "dropped them) is gone for good. That copy and every earlier snapshot stay in "
        f"wowlab's snapshot folder ({store.path}) until you remove them with `wowlab snap rm` "
        "and run `wowlab snap gc`; files stored in the last hour stay until a `snap gc` run "
        "after that hour. Archives you made with `snap export` keep theirs. Backups your "
        "system made of wowlab's folder (Time Machine, File History, a cloud-synced folder) "
        "keep theirs too."
    ) + (
        " The character's name alone, without the realm, may still be in your notes about "
        "other players: forget looks for the whole name."
        if one
        else ""
    )


_FIELD_WORDS = {"note": "note", "guild": "guild name", "where": "instance name"}


def _still_there(spot: crewedit.NameSpot, rel: str) -> str:
    """Why a forget refuses when the name would still be in a file: where,
    in the player's words (the text itself is never quoted), and what to do."""
    then = "then run the forget again. Nothing was changed."
    if spot.player is not None and spot.field == "note":
        return (
            f"The name is also in your note about {spot.player!r} in {rel}, so the forget "
            "would not remove every copy of it. Change or clear that note with `wowlab crew "
            f"note`, {then}"
        )
    if spot.player is not None and spot.field == "key":
        return (
            f"{spot.player!r} in {rel} is the same name in another spelling, so the forget "
            f"would not remove every copy of it. Forget that entry too, {then}"
        )
    if spot.player is not None:
        what = _FIELD_WORDS.get(spot.field or "", "record")
        return (
            f"The name is also in the {what} kept for {spot.player!r} in {rel}, which wowlab "
            "does not change, so the forget would not remove every copy of it. Forget that "
            f"player too, {then}"
        )
    return (
        f"The name is also elsewhere in {rel}, outside the crew book's players, so the forget "
        "would not remove every copy of it. Nothing was changed."
    )


def _check_pin(pin: list[str] | None, got: Sequence[str | None], rel: str) -> None:
    """Refuse (exit 3) when this run's pin is not the plan's."""
    if pin is None or list(pin) == list(got):
        return
    raise CliError(
        f"{rel} or its backup is not as the plan read it, or the change would now write other "
        "bytes: it changed after the plan was made, so nothing was written; run the command "
        "again to see the new plan",
        EXIT_REFUSED,
    )


def _write(
    edit: _Edit,
    *,
    new: bytes,
    new_backup: bytes | None,
    pin: list[str] | None,
    label: str,
    store: snapshot.SnapshotStore,
) -> str:
    """Write the change through the write gate and return its journal
    record. The pin, when given, is checked again under the gate's locks: a
    file that changed since the plan rolls the whole change back."""
    # (path, bytes as read, bytes to write, the pin's two parts for it):
    # only a file whose bytes change is written.
    writes: list[tuple[str, bytes, bytes, list[str]]] = []
    if new != edit.data:
        writes.append((edit.rel, edit.data, new, pin[0:2] if pin else []))
    if new_backup is not None:
        assert edit.backup_rel is not None and edit.backup_data is not None
        writes.append((edit.backup_rel, edit.backup_data, new_backup, pin[2:4] if pin else []))
    with guard.transaction(edit.flavor, label=label, store=store.path) as tx:
        for rel, _, data, _ in writes:
            tx.write(rel, data)
        befores = [item.before for item in tx.plan]
        afters = [item.after for item in tx.plan]
        if pin is not None and [[b, a] for b, a in zip(befores, afters, strict=True)] != [
            w[3] for w in writes
        ]:
            raise CliError(
                f"{edit.rel} or its backup changed after the plan was made, so the change was "
                "rolled back; run the command again to see the new plan",
                EXIT_REFUSED,
            )
        if befores != [_sha(before) for _, before, _, _ in writes]:
            raise CliError(
                f"{edit.rel} or its backup changed after it was read, so the change was rolled "
                "back; run the command again"
            )
    # The record this transaction journaled: the newest one with this label
    # and exactly these paths and hashes (another process's write, journaled
    # after it, is never taken for it).
    mine = [(rel, _sha(before), _sha(data)) for rel, before, data, _ in writes]
    for record in reversed(guard.history(store=store.path)):
        if record.label == label and [(c.path, c.before, c.after) for c in record.paths] == mine:
            return record.id
    raise CliError(  # pragma: no cover - the gate journals every committed write
        "the change was written but its journal record was not found; `wowlab undo` lists it"
    )


def _apply(
    edit: _Edit,
    report: Callable[..., CrewEditReport],
    *,
    new: bytes,
    new_backup: bytes | None,
    pin: list[str] | None,
    got: Sequence[str | None],
    label: str,
    question: str,
    plan: Callable[[Callable[[str], None]], None],
    done: Callable[[CrewEditReport], None],
    store: snapshot.SnapshotStore,
    yes: bool,
    json_out: bool,
    database: crewdb.Forgetting | crewdb.Marking | None = None,
    unfinished: Callable[[str, WowlabError], str] | None = None,
) -> None:
    """Show the plan, ask, write through the gate, say what was done. With
    `database` (a forget, a rating, a note), wowlab's crew database is
    locked before the write and changed after it, under the same lock; when
    that step fails after the file was written, `unfinished(record, error)`
    is the sentence that says so, and the report says the database was not
    changed (`report(database=False)`)."""
    _check_pin(pin, got, edit.rel)
    show = _say if not json_out else _say_err
    if not yes:
        plan(show)
    try:
        _confirm(question, yes)
    except typer.Exit:
        if json_out:
            _emit(report(written=False))
        raise
    reached: bool | None = None
    if database is not None:
        database.hold()  # before the write: no sync commits what it read before it
    try:
        record = _write(edit, new=new, new_backup=new_backup, pin=pin, label=label, store=store)
        if database is not None:
            try:
                reached = bool(database.finish())
            except WowlabError as exc:
                if json_out:
                    _emit(report(written=True, transaction=record, database=False))
                assert unfinished is not None
                raise CliError(unfinished(record, exc)) from None
    finally:
        if database is not None:
            database.release()
    finished = report(written=True, transaction=record, database=reached)
    if json_out:
        _emit(finished)
        return
    if yes:
        plan(_say)
    done(finished)


CrewExpectForgetOpt = Annotated[
    str | None,
    typer.Option(
        "--expect",
        metavar="PIN",
        help=_EXPECT_HELP.format(fields=", ".join(_EXPECT_FIELDS_OF["forget"])),
    ),
]
CrewExpectOneOpt = Annotated[
    str | None,
    typer.Option(
        "--expect",
        metavar="PIN",
        help=_EXPECT_HELP.format(fields=", ".join(_EXPECT_FIELDS_OF["rate"])),
    ),
]
_NAME_HELP = (
    "The player as crew list shows them. Case, spaces and apostrophes are ignored when no "
    "stored name matches exactly; with several matches nothing is changed."
)
CrewNameArg = Annotated[str, typer.Argument(metavar="NAME-REALM", help=_NAME_HELP)]


@crew_app.command(
    "forget", short_help="Remove one player, or every player, from the crew book (asks first)."
)
@_handled
def crew_forget(
    name: Annotated[
        str | None,
        typer.Argument(metavar="NAME-REALM", help=_NAME_HELP, show_default=False),
    ] = None,
    all_players: Annotated[
        bool,
        typer.Option("--all", help="Forget every player; the book stays on or off as it is."),
    ] = False,
    expect: CrewExpectForgetOpt = None,
    account: AccountOpt = None,
    yes: YesOpt = False,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Remove a player (or every player, with --all) from the crew book: from
    WowLab.lua and from the game's backup of it, WowLab.lua.bak, and from the
    records crew send wrote there for the in-game tooltip, so the name is in
    neither file afterwards. It also removes their whispers, group invites
    and Trade-channel lines, and any kept whisper or Trade line of another
    player that names them, from the book and wowlab's crew database.
    Whether the book is on, and when it was started, stay as they are.

    Shows the plan and asks first, then writes through the write gate: the
    game must be closed, a snapshot is taken first, and `wowlab undo` brings
    the player back. That snapshot and the earlier ones still hold the player
    until you remove them with snap rm and run snap gc; archives made with
    snap export keep theirs.

    \f
    JSON: CrewEditReport."""
    if (name is None) != all_players:
        raise CliError("name one player, or give --all (not both)", EXIT_USAGE)
    pin = _pin(expect, "forget")
    store = snapshot.SnapshotStore()
    edit = _Edit(_open_book(root, flavor, account), "forget")
    if edit.backup_error is not None:
        raise CliError(
            f"The game's backup of the crew book, {edit.backup_rel}, cannot be used: "
            f"{edit.backup_error}. A forget must clear it too, so nothing was changed."
        )
    live_keys = crewedit.keys_held(edit.data)
    backup_keys = crewedit.keys_held(edit.backup_data) if edit.backup_data is not None else []
    in_db = crewdb.holds(edit.place.flavor_folder, edit.place.account)
    # M22-04: and the players `crew send` wrote beside the book for the
    # in-game tooltip (`WowLabDeskDB`), in either file: a forget takes them
    # out of that table too, in the same change.
    sent = [
        *desktable.keys_held(edit.data),
        *(desktable.keys_held(edit.backup_data) if edit.backup_data is not None else []),
    ]
    known = list(dict.fromkeys([*live_keys, *backup_keys, *in_db, *sent]))
    others: list[str] = []
    try:
        if name is None:
            keys = known
            new = desktable.without(crewedit.forget_all(edit.data), None)
            new_backup = (
                desktable.without(crewedit.forget_all(edit.backup_data), None)
                if edit.backup_data is not None
                else None
            )
        else:
            keys = [_one_key(known, name, edit)]
            others = _other_names(keys[0], edit)
            new = desktable.without(crewedit.forget(edit.data, keys), keys)
            new_backup = (
                desktable.without(crewedit.forget(edit.backup_data, keys), keys)
                if edit.backup_data is not None
                else None
            )
    except (crewedit.CrewEditError, desktable.DeskTableError) as exc:
        raise CliError(str(exc)) from None
    folded = {crewbook.fold(k) for k in keys}
    sent_left = any(crewbook.fold(k) in folded for k in sent)
    for rel, after in ((edit.rel, new), (edit.backup_rel, new_backup)):
        left = crewedit.names_left(after, keys) if after is not None and rel else []
        if left:
            raise CliError(_still_there(left[0], rel or edit.rel))
    backup_changed = new_backup is not None and new_backup != edit.backup_data
    outcome: BackupOutcome = (
        "absent" if edit.backup_data is None else "changed" if backup_changed else "left_alone"
    )
    changed = new != edit.data or backup_changed
    target_sha = _sha(edit.data)
    backup_sha = _sha(edit.backup_data) if edit.backup_data is not None else ABSENT
    backup_after = _sha(new_backup) if new_backup is not None and backup_changed else backup_sha
    written_sha = _sha(new) if changed else None
    count = max(len(keys), 1)
    # Whenever wowlab keeps a crew database for this book, a forget goes
    # through it (and takes its lock), whether or not it holds the player.
    db_has = crewdb.database_path(edit.place.flavor_folder, edit.place.account).exists() or bool(
        crewdb.copies(edit.place.flavor_folder, edit.place.account)
    )

    def forget_db() -> int:
        return crewdb.forget(
            edit.place.flavor_folder, edit.place.account, None if name is None else keys
        )

    def report(
        *, written: bool = False, transaction: str | None = None, database: bool | None = None
    ) -> CrewEditReport:
        return CrewEditReport(
            command="forget",
            flavor_folder=edit.flavor.folder,
            account=edit.place.account,
            file=edit.rel,
            backup_file=edit.backup_rel,
            players=keys,
            field=None,
            before=None,
            after=None,
            backup=outcome,
            changed=changed,
            written=written,
            transaction=transaction,
            target_sha256=target_sha,
            written_sha256=written_sha,
            backup_sha256=backup_sha,
            backup_written_sha256=backup_after if changed else None,
            not_reached=_not_reached(store, count, done=written, one=name is not None)
            if changed
            else None,
            notes=[],
            database_forgotten=(written and db_has) if database is None else database,
            also_known_as=others,
            spy_keeps=in_spy,
        )

    # The same character under other names (§21.3): said, never taken.
    also_seen = (
        f"wowlab also keeps the same character, by the game's id, as {', '.join(others)}; "
        "forgetting those names too removes the character."
        if others
        else None
    )
    named = ", ".join(keys)
    in_spy = _crew_spy_keeps(edit, keys)
    spy_words = _crew_spy_keeps_words(in_spy, one=name is not None)

    if not changed and db_has and (name is None or keys[0] in in_db):
        # Only wowlab's crew database (and its copies) hold them: no file of
        # the game is written, and nothing of this can be undone.
        _check_pin(pin, [target_sha, None, backup_sha, None], edit.rel)
        show = _say if not json_out else _say_err
        who = named if name is not None else "every player"
        show(
            f"Forget {who} from wowlab's crew database for {edit.words()}: neither "
            f"{labaddon.LAB_FILE_NAME} nor {_BACKUP_NAME} holds them. The database and every "
            "copy wowlab keeps of it are rewritten, and this cannot be undone; backups your "
            "system made of wowlab's folder (Time Machine, File History, a cloud-synced "
            "folder) keep theirs."
        )
        if also_seen is not None:
            show(also_seen)
        if spy_words is not None:
            show(spy_words)
        try:
            _confirm("Forget this player?" if name is not None else "Forget every player?", yes)
        except typer.Exit:
            if json_out:
                _emit(report())
            raise
        forget_db()
        if json_out:
            _emit(report(written=True))
            return
        _say(f"Forgot {who}: wowlab's crew database and its copies no longer hold them.")
        if also_seen is not None:
            _say(also_seen)
        if spy_words is not None:
            _say(spy_words)
        return

    if not changed:
        _check_pin(pin, [target_sha, None, backup_sha, None], edit.rel)
        if json_out:
            _emit(report())
            return
        _say(f"The crew book of {edit.words()} holds no player ({_AS_OF}): nothing to forget.")
        return

    def plan(show: Callable[[str], None]) -> None:
        who = named if name is not None else f"every player ({len(keys)})"
        them = "this player" if name is not None else "any player"
        show(f"Forget {who} from the crew book of {edit.words()} ({_AS_OF}):")
        if new != edit.data:
            show(f"  replace  {edit.rel}  ({_bytes(len(new))})")
        else:
            show(f"  {edit.rel} does not hold {them}: left alone")
        if outcome == "changed":
            assert new_backup is not None
            show(f"  replace  {edit.backup_rel}  ({_bytes(len(new_backup))}), the game's backup")
        elif outcome == "left_alone":
            show(f"  {edit.backup_rel}, the game's backup, does not hold {them}: left alone")
        else:
            show(f"  There is no {_BACKUP_NAME} beside it.")
        if db_has:
            show("  remove them from wowlab's crew database and every copy it keeps")
        if sent_left:
            show("  take them out of the records wowlab sent for the in-game tooltip too")
        if also_seen is not None:
            show(also_seen)
        if spy_words is not None:
            show(spy_words)
        show(_not_reached(store, count, done=False, one=name is not None))

    def done(finished: CrewEditReport) -> None:
        who = named if name is not None else _plural(len(keys), "player")
        names = "the name" if name is not None else "their names"
        also = ", nor wowlab's crew database or its copies," if db_has else ""
        _say(
            f"Forgot {who}: neither {labaddon.LAB_FILE_NAME} nor {_BACKUP_NAME}{also} holds "
            f"{names} now."
        )
        if also_seen is not None:
            _say(also_seen)
        if spy_words is not None:
            _say(spy_words)
        assert finished.not_reached is not None
        _say(finished.not_reached)

    _apply(
        edit,
        report,
        new=new,
        new_backup=new_backup if backup_changed else None,
        pin=pin,
        got=[target_sha, written_sha, backup_sha, backup_after],
        label=f"crew forget ({_plural(len(keys), 'player')})",
        question="Forget this player?" if name is not None else "Forget every player?",
        plan=plan,
        done=done,
        store=store,
        yes=yes,
        json_out=json_out,
        database=crewdb.Forgetting(
            edit.place.flavor_folder, edit.place.account, None if name is None else keys
        )
        if db_has
        else None,
        unfinished=lambda record, exc: (
            f"{edit.rel} was changed and journaled as {record}, but wowlab's crew database "
            f"still holds them: {exc} Run the forget again to finish it."
        ),
    )


def _set(
    command: Literal["rate", "note"],
    field: crewedit.Field,
    name: str,
    value: str | None,
    *,
    expect: str | None,
    account: str | None,
    yes: bool,
    root: Path | None,
    flavor: str | None,
    json_out: bool,
) -> None:
    """`crew rate` and `crew note`: one field of one player's entry, in the
    saved file through the write gate and then in wowlab's crew database
    (§21.3, "Writing"); for a player only the database keeps, the database
    alone (`_set_database_only`)."""
    pin = _pin(expect, command)
    store = snapshot.SnapshotStore()
    edit = _Edit(_open_book(root, flavor, account), command)
    readable = [p.key for p in edit.book.players]
    unread = [u.key for u in edit.book.unread]
    folder, acct = edit.place.flavor_folder, edit.place.account
    in_db = crewdb.holds(folder, acct)
    key = _one_key(list(dict.fromkeys([*readable, *unread, *in_db])), name, edit)
    if key not in readable and key not in unread:
        _set_database_only(edit, command, field, key, value, pin=pin, yes=yes, json_out=json_out)
        return
    if key not in readable:
        raise CliError(
            f"the entry of {key!r} in the crew book of {edit.words()} could not be read, so "
            "wowlab does not change it. Nothing was changed."
        )
    player = next(p for p in edit.book.players if p.key == key)
    before = player.rating if field == "rating" else player.note
    try:
        new = crewedit.set_field(edit.data, key, field, value)
    except crewedit.CrewEditError as exc:
        raise CliError(str(exc)) from None
    changed = new != edit.data
    target_sha = _sha(edit.data)
    written_sha = _sha(new) if changed else None

    # Whenever wowlab keeps a crew database for this book, the change goes
    # through it too, its lock taken before the file is written.
    db_has = crewdb.database_path(folder, acct).exists()

    def report(
        *, written: bool = False, transaction: str | None = None, database: bool | None = None
    ) -> CrewEditReport:
        return CrewEditReport(
            command=command,
            flavor_folder=edit.flavor.folder,
            account=edit.place.account,
            file=edit.rel,
            backup_file=None,
            players=[key],
            field=field,
            before=before,
            after=value,
            backup=None,
            changed=changed,
            written=written,
            transaction=transaction,
            target_sha256=target_sha,
            written_sha256=written_sha,
            backup_sha256=None,
            backup_written_sha256=None,
            not_reached=None,
            notes=[],
            row_sha256=ABSENT,
            database_updated=bool(database),
        )

    def said(text: str | None) -> str:
        return _said(field, text)

    if not changed and db_has:
        # The saved file already says it, but the database keeps a rating or
        # note of its own (given at the desk while the game's list had
        # dropped the player, kept on their return): the database alone.
        kept = crewdb.marks(folder, acct, key)
        if kept is not None and (kept[0] if field == "rating" else kept[1]) != value:
            _set_database_only(
                edit, command, field, key, value, pin=pin, yes=yes, json_out=json_out, listed=True
            )
            return
    if not changed:
        _check_pin(pin, [target_sha, None, ABSENT], edit.rel)
        if json_out:
            _emit(report())
            return
        _say(f"{key}'s {field} is already {said(value)}: nothing was changed.")
        return

    def plan(show: Callable[[str], None]) -> None:
        show(
            f"Change {key}'s {field} in the crew book of {edit.words()} ({_AS_OF}): "
            f"{said(before)} -> {said(value)}"
        )
        show(f"  replace  {edit.rel}  ({_bytes(len(new))})")
        if db_has:
            show("  set it in wowlab's crew database too")

    def done(finished: CrewEditReport) -> None:
        _say(f"Changed {key}'s {field} to {said(value)}. `wowlab undo` puts back what was there.")

    _apply(
        edit,
        report,
        new=new,
        new_backup=None,
        pin=pin,
        got=[target_sha, written_sha, ABSENT],
        label=f"crew {command} (1 player)",
        question=f"Write the {field}?",
        plan=plan,
        done=done,
        store=store,
        yes=yes,
        json_out=json_out,
        database=crewdb.Marking(folder, acct, key, field, value) if db_has else None,
        unfinished=lambda record, exc: (
            f"{edit.rel} was changed and journaled as {record}, but wowlab's crew database "
            f"still holds the old {field}: {exc} `wowlab crew sync` brings the new one in."
        ),
    )


def _said(field: crewedit.Field, text: str | None) -> str:
    """A rating or note as a plan shows it: "none" for none, a note quoted."""
    if text is None:
        return "none"
    return f'"{text}"' if field == "note" else text


def _row_sha(key: str, marks: tuple[str | None, str | None]) -> str:
    """The pin part of a player's row in wowlab's crew database: the SHA-256
    of its key, rating and note as read."""
    return _sha(json.dumps([key, *marks], ensure_ascii=True).encode("ascii"))


def _set_database_only(
    edit: _Edit,
    command: Literal["rate", "note"],
    field: crewedit.Field,
    key: str,
    value: str | None,
    *,
    pin: list[str] | None,
    yes: bool,
    json_out: bool,
    listed: bool = False,
) -> None:
    """A rating or note on a player only wowlab's crew database keeps: the
    database alone is changed, after the plan and a yes; no game file is
    written and nothing is journaled, so it cannot be undone (§21.3,
    "Writing"). Pinned by the file as read (it must still not hold them)
    and the row's rating and note as read; refused, exit 3, when either
    changed. `listed`: the game's list holds the player, and the saved file
    already says `value`, but the database keeps a rating or note of its own
    from when the list had dropped them (§21.3, ruled 2026-11-20)."""
    folder, acct = edit.place.flavor_folder, edit.place.account
    marks = crewdb.marks(folder, acct, key)
    if marks is None:
        raise CliError(
            f"wowlab's crew database no longer keeps {key!r}, so there is nothing to {command}. "
            "Nothing was changed."
        )
    before = marks[0] if field == "rating" else marks[1]
    changed = before != value
    target_sha = _sha(edit.data)
    row_sha = _row_sha(key, marks)
    got: list[str | None] = [target_sha, ABSENT if changed else None, row_sha]

    def report(*, written: bool = False) -> CrewEditReport:
        return CrewEditReport(
            command=command,
            flavor_folder=edit.flavor.folder,
            account=acct,
            file=edit.rel,
            backup_file=None,
            players=[key],
            field=field,
            before=before,
            after=value,
            backup=None,
            changed=changed,
            written=written,
            transaction=None,
            target_sha256=target_sha,
            written_sha256=got[1],
            backup_sha256=None,
            backup_written_sha256=None,
            not_reached=None,
            notes=[],
            database_only=True,
            row_sha256=row_sha,
            database_updated=written,
        )

    if pin is not None and list(pin) != got:
        raise CliError(
            f"{edit.rel}, or the player's rating and note in wowlab's crew database, is not as "
            "the plan read it: it changed after the plan was made, so nothing was written; run "
            "the command again to see the new plan",
            EXIT_REFUSED,
        )
    if not changed:
        if json_out:
            _emit(report())
            return
        _say(f"{key}'s {field} is already {_said(field, value)}: nothing was changed.")
        return
    show = _say if not json_out else _say_err
    if not yes:
        show(
            f"Change {key}'s {field} in wowlab's crew database for {edit.words()}: "
            f"{_said(field, before)} -> {_said(field, value)}"
        )
        show(_ONLY_IN_DATABASE if not listed else _KEPT_IN_DATABASE)
    try:
        _confirm(f"Write the {field}?", yes)
    except typer.Exit:
        if json_out:
            _emit(report())
        raise
    try:
        in_file = next((p for p in edit.book.players if p.key == key), None) if listed else None
        crewdb.mark_only(
            folder,
            acct,
            key,
            field,
            value,
            expect=marks,
            file_value=None
            if in_file is None
            else (in_file.rating if field == "rating" else in_file.note),
            in_file=in_file is not None,
        )
    except crewdb.RowChanged as exc:
        raise CliError(str(exc), EXIT_REFUSED) from None
    if json_out:
        _emit(report(written=True))
        return
    if yes:
        _say(
            f"Change {key}'s {field} in wowlab's crew database for {edit.words()}: "
            f"{_said(field, before)} -> {_said(field, value)}"
        )
        _say(_ONLY_IN_DATABASE if not listed else _KEPT_IN_DATABASE)
    _say(
        f"Changed {key}'s {field} to {_said(field, value)} in wowlab's crew database. "
        "This cannot be undone."
    )


_KEPT_IN_DATABASE = (
    "  The game's list holds this player again, but the rating or note you gave them while it "
    "had dropped them is kept only in wowlab's crew database, so only the database is "
    "changed: no game file is written, and this cannot be undone."
)
_ONLY_IN_DATABASE = (
    "  The game's list no longer holds this player, so only wowlab's crew database is changed: "
    "no game file is written, and this cannot be undone. The game will not warn you about a "
    "player it no longer lists."
)


@crew_app.command("rate", short_help="Rate one player good or bad, or clear it (asks first).")
@_handled
def crew_rate(
    name: CrewNameArg,
    rating: Annotated[
        str,
        typer.Argument(metavar="RATING", help="good, bad, or none to take the rating away."),
    ],
    expect: CrewExpectOneOpt = None,
    account: AccountOpt = None,
    yes: YesOpt = False,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Rate a player in the crew book good or bad, or take the rating away
    with none: the same change /wowlab crew good, bad and clear make in
    game. Nothing else in the file changes.

    Shows the plan and asks first, then writes through the write gate: the
    game must be closed, a snapshot is taken first, and `wowlab undo` puts
    the old rating back. wowlab's crew database gets the new rating in the
    same command. For a player the game's list no longer holds, only the
    database is changed, after the plan and a yes, and that cannot be undone.

    \f
    JSON: CrewEditReport."""
    if rating not in ("good", "bad", "none"):
        raise CliError(f"the rating is good, bad or none, not {rating!r}", EXIT_USAGE)
    _set(
        "rate",
        "rating",
        name,
        None if rating == "none" else rating,
        expect=expect,
        account=account,
        yes=yes,
        root=root,
        flavor=flavor,
        json_out=json_out,
    )


@crew_app.command("note", short_help="Write your note about one player (asks first).")
@_handled
def crew_note(
    name: CrewNameArg,
    text: Annotated[
        str,
        typer.Argument(
            metavar="TEXT",
            help=f"At most {crewedit.NOTE_MAX_BYTES} bytes after trimming spaces, with no "
            "control character and no |. Empty text takes the note away.",
        ),
    ],
    expect: CrewExpectOneOpt = None,
    account: AccountOpt = None,
    yes: YesOpt = False,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Write your note about a player in the crew book, or take it away with
    empty text: the same change /wowlab crew note makes in game. A note over
    2,000 bytes, or holding a control character or |, is refused rather than
    cut. Nothing else in the file changes.

    Shows the plan and asks first, then writes through the write gate: the
    game must be closed, a snapshot is taken first, and `wowlab undo` puts
    the old note back. wowlab's crew database gets the new note in the same
    command. For a player the game's list no longer holds, only the
    database is changed, after the plan and a yes, and that cannot be undone.

    \f
    JSON: CrewEditReport."""
    try:
        note = crewedit.check_note(text)
    except crewedit.CrewEditError as exc:
        raise CliError(str(exc), EXIT_USAGE) from None
    _set(
        "note",
        "note",
        name,
        note,
        expect=expect,
        account=account,
        yes=yes,
        root=root,
        flavor=flavor,
        json_out=json_out,
    )
