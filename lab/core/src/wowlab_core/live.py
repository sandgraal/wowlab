"""live: what the Live view of `wowlab ui` watches and recaps (M22-05).

Reads only (L1). Nothing here writes a file, a cache or a lock, in the
install or anywhere else; the watcher keeps what it learned in memory.

**Watching.** `Watcher.poll` answers, cheaply, whether anything the Live
view shows can have changed:

- the account's SavedVariables: the newest modification time of a `.lua`
  file in an account's `SavedVariables/` or a character's (the game writes
  them at `/reload` and logout, never while you play);
- the newest combat log in the flavor's `Logs/` folder (the game writes it
  as you play, in chunks), its size, and the lines that change where the log
  is: `ZONE_CHANGE` and the arena's start and end lines. Only the bytes
  added since the last poll are read, at most `WATCH_TAIL_BYTES`; a log that
  grew by more than that is read from that far before its end, and a new or
  rewritten log the same way. Every other line is passed over by its event
  name, never tokenized.

The page polls the server, never the game files, and the server polls these
files only when the page asks (`/api/live`).

**The match recap** (`match_recap`): the latest stay in a place that is not
the open world (the rule `worldpvp.in_open_world` keeps) in the newest
combat logs, taken as a match when it shows an arena line, its instance id
is a map a match was kept on, or a player fought you there. Who you fought
is read by `worldpvp`'s own fight rule, counted inside that place
(`place=`); your killing blows are the `PARTY_KILL` lines by you or a unit
the log marks as yours whose target is a player, your deaths the
`UNIT_DIED` lines of your GUID; both are unknown (None) when the stay
holds no line but its zone and header lines (the log was off). A zone line
right after a `COMBAT_LOG_VERSION` header that names the same place again
is the log switched back on there, not a new stay, when the header came
at most `REJOIN_SECONDS` after the line before it: the stay goes on, and
its `log_gaps` count those. The match is over when the log left the place
(a later zone line, or a newer log), or showed the arena's end line. It is
shown ending at its last line in the log; the line that ended it (which may
be the next day's log) only says it was over by then at the latest. The
result comes from the arena's end line (the winning team against your team
on its start line, not yet confirmed), else from the crew book's match on
the same map nearest the match's last line (nearest that latest end when
the log was off there), from `_RESULT_BEFORE` before its start to
`_RESULT_AFTER` after that latest end; the
lab-addon saves the book only at `/reload` or logout. Which places are the
open world is `worldpvp.in_open_world`'s to decide; which lines end a
battleground is not yet confirmed.

**The session recap** (`session_recap`): the character's lab-addon record
against the save before it (`charhistory`: gear, currencies, level), the
items Syndicator lists for the character against the copy in the snapshot
that holds that earlier save (not yet confirmed: Syndicator's layout is read
from one capture), the crew book's matches since the earlier save, and the
players who fought you in the open world since then, from the combat logs
written since (`worldpvp`).

**The crew join** (`join_crew`, M25-10): each opponent of the match and of
the session, by stored key, joined to what the crew book and wowlab's crew
database hold of them (`OpponentCrew`: class token, race, matches against
you and the ones you won, nemesis and rival team), None for one not in them.
Nothing is added that the combat log does not hold: no damage or healing.
"""

from __future__ import annotations

import contextlib
import dataclasses
import os
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from wowlab_core import charhistory, combatlog, crewbook, itemlink, luadata, worldpvp
from wowlab_core.combatlog import Quoted, Record, Skipped, Unparsed

__all__ = [
    "POLL_SECONDS",
    "RECAP_LOGS",
    "RECAP_MAX_BYTES",
    "REJOIN_SECONDS",
    "SESSION_LOG_BYTES",
    "WATCH_MAX_FILES",
    "WATCH_TAIL_BYTES",
    "BagSpace",
    "ItemCount",
    "LiveWatch",
    "LogWatch",
    "MatchOpponent",
    "MatchRecap",
    "NewItem",
    "OpponentCrew",
    "SavedWatch",
    "SessionMatch",
    "SessionOpponent",
    "SessionRecap",
    "Watcher",
    "earlier_row",
    "join_crew",
    "logs_folder",
    "match_recap",
    "new_items",
    "saved_watch",
    "session_recap",
    "syndicator_bags",
    "syndicator_items",
    "world_since",
]

POLL_SECONDS = 3
"""How often the Live view asks the server (`/api/live`), in seconds."""
WATCH_TAIL_BYTES = 4 * 1024 * 1024
"""The most bytes of the newest log one poll reads."""
WATCH_MAX_FILES = 4000
"""The most SavedVariables files one poll looks at."""
RECAP_LOGS = 3
"""The newest combat logs a match recap looks in."""
RECAP_MAX_BYTES = 256 * 1024 * 1024
"""The most bytes of combat log a match recap reads; older logs past it are
not read."""
SESSION_LOG_BYTES = 256 * 1024 * 1024
"""The most bytes of combat log a session recap reads for the players who
fought you in the open world."""
REJOIN_SECONDS = 600
"""A header and a zone line naming the stay's own place continue the stay
only when the header came at most this long after the line before it; a
longer silence is another visit (two matches on one map)."""
_MAX_STAYS = 8  # places not the open world a match recap looks at, newest first
_RESULT_BEFORE = 120  # seconds before a stay's start a book match may be from
_RESULT_AFTER = 900  # and after its end (the addon reads the scoreboard at the end)
_ZONE_EVENTS = frozenset({"ZONE_CHANGE", "ARENA_MATCH_START", "ARENA_MATCH_END"})
_HEADER = "COMBAT_LOG_VERSION"
_STAY_EVENTS = _ZONE_EVENTS | {_HEADER}
# Lines that say nothing of a fight: a stay holding only these was not logged.
_NOT_LOGGED = frozenset({"ZONE_CHANGE", "MAP_CHANGE", _HEADER})
_MATCH_EVENTS = worldpvp.WORLD_EVENTS
_SV_SUFFIX = ".lua"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ─── watching ────────────────────────────────────────────────────────────────


class SavedWatch(_Model):
    """The SavedVariables the game writes at `/reload` and logout: how many
    `.lua` files were looked at, the newest one (relative to the flavor
    folder) and its modification time, and how many were not looked at
    (past `WATCH_MAX_FILES`)."""

    files: int = 0
    newest: str | None = None
    newest_ns: int | None = None
    left_out: int = 0


class LogWatch(_Model):
    """The newest combat log: its name, size and modification time; where
    it is as of the last line read (the latest zone line's name, instance
    id and difficulty, None before any), whether an arena match is under
    way, and how many zone lines and arena end lines were read since the
    watch began on this log (`zone_changes`, `match_ends`; a log read from
    a point before its end counts from there). `in_world` is the open-world
    rule on where the log is, with the game's map table when the poll was
    given it and without the maps a match was kept on (None before any zone
    line); `zone_at` when that zone line was written."""

    name: str
    size: int
    mtime_ns: int
    zone: str | None = None
    instance_id: int | None = None
    difficulty: int | None = None
    arena: bool = False
    in_world: bool | None = None
    zone_changes: int = 0
    match_ends: int = 0
    zone_at: int | None = None  # seconds since the epoch of that zone line


class LiveWatch(_Model):
    """One poll: the flavor folder, its SavedVariables and its newest log
    (None when it has none), and what the poll cost: microseconds and the
    bytes of log read. `map_table` is the state of the game's map table the
    caller read for the open-world rule (`read`, `missing`, `unreadable`,
    `no_version`; None when the caller gave none), and `map_words` what to
    say when it was not read (M22-22)."""

    flavor_folder: str
    saved: SavedWatch
    log: LogWatch | None
    cost_us: int
    log_bytes_read: int
    map_table: str | None = None
    map_words: str | None = None


def _child(folder: Path, name: str) -> Path | None:
    """The sub-folder of `folder` called `name` in any case, never a link."""
    want = name.casefold()
    try:
        with os.scandir(folder) as it:
            for entry in it:
                if entry.name.casefold() == want and entry.is_dir(follow_symlinks=False):
                    return Path(entry.path)
    except OSError:
        return None
    return None


def _dirs(folder: Path) -> list[Path]:
    try:
        with os.scandir(folder) as it:
            return sorted(Path(e.path) for e in it if e.is_dir(follow_symlinks=False))
    except OSError:
        return []


def saved_watch(flavor_path: Path, *, max_files: int = WATCH_MAX_FILES) -> SavedWatch:
    """The SavedVariables `.lua` files of every account of the flavor
    folder (the account's and each character's), by modification time,
    stat'ed and never opened. Links are not followed."""
    wtf = _child(flavor_path, "WTF")
    accounts = _child(wtf, "Account") if wtf is not None else None
    if accounts is None:
        return SavedWatch()
    folders: list[Path] = []
    for acct in _dirs(accounts):
        for sub in _dirs(acct):
            if sub.name.casefold() == "savedvariables":
                folders.append(sub)
                continue
            for char in _dirs(sub):
                sv = _child(char, "SavedVariables")
                if sv is not None:
                    folders.append(sv)
    seen = left = 0
    newest: tuple[int, str] | None = None
    for folder in folders:
        try:
            with os.scandir(folder) as it:
                for entry in it:
                    if not entry.name.casefold().endswith(_SV_SUFFIX):
                        continue
                    if seen >= max_files:
                        left += 1
                        continue
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    seen += 1
                    rel = Path(entry.path).relative_to(flavor_path).as_posix()
                    if newest is None or (st.st_mtime_ns, rel) > newest:
                        newest = (st.st_mtime_ns, rel)
        except OSError:
            continue
    return SavedWatch(
        files=seen,
        newest=newest[1] if newest else None,
        newest_ns=newest[0] if newest else None,
        left_out=left,
    )


def logs_folder(flavor_path: Path) -> Path | None:
    """The flavor's `Logs/` folder, in any case, or None."""
    return _child(flavor_path, "Logs")


@dataclasses.dataclass
class _LogState:
    path: Path
    head: bytes
    offset: int
    state: worldpvp.ZoneState
    zone_changes: int = 0
    match_ends: int = 0
    zone_at: int | None = None


def _zone_state(fields: tuple[object, ...]) -> worldpvp.ZoneState:
    name = fields[1] if len(fields) > 1 else None
    text = name.text if isinstance(name, Quoted) else None
    if text is not None and len(text.encode("utf-8", "surrogatepass")) > worldpvp.ZONE_MAX_BYTES:
        text = None
    return worldpvp.ZoneState(
        zone=text,
        instance_id=_int(fields[0]) if fields else None,
        difficulty=_int(fields[2]) if len(fields) > 2 else None,
    )


def _int(value: object) -> int | None:
    if isinstance(value, str) and 0 < len(value) <= 13:
        body = value[1:] if value.startswith("-") else value
        if body.isascii() and body.isdigit():
            return int(value)
    return None


class Watcher:
    """What the Live view polls: one per server, its memory the only
    state. `poll` is safe from several threads at once; they take turns."""

    def __init__(self, *, tail_bytes: int = WATCH_TAIL_BYTES) -> None:
        self._lock = threading.Lock()
        self._log: _LogState | None = None
        self._tail = tail_bytes

    def poll(
        self,
        flavor_path: Path,
        flavor_folder: str,
        *,
        maps: Mapping[int, int] | None = None,
        map_table: str | None = None,
        map_words: str | None = None,
    ) -> LiveWatch:
        """One poll. `maps`: the game's map table (`worldpvp.map_types`),
        for the open-world rule (M22-22); `map_table` and `map_words` its
        state and what to say when it was not read, passed through."""
        with self._lock:
            began = time.perf_counter_ns()
            saved = saved_watch(flavor_path)
            log, read = self._log_watch(flavor_path, maps)
            cost = (time.perf_counter_ns() - began) // 1000
            return LiveWatch(
                flavor_folder=flavor_folder,
                saved=saved,
                log=log,
                cost_us=cost,
                log_bytes_read=read,
                map_table=map_table,
                map_words=map_words,
            )

    def _log_watch(
        self, flavor_path: Path, maps: Mapping[int, int] | None = None
    ) -> tuple[LogWatch | None, int]:
        folder = logs_folder(flavor_path)
        newest = combatlog.newest_log(folder) if folder is not None else None
        if newest is None:
            self._log = None
            return None, 0
        try:
            size, head = combatlog.head(newest)
            mtime = newest.stat(follow_symlinks=False).st_mtime_ns
        except OSError:
            return None, 0
        held = self._log
        if held is None or held.path != newest or held.head != head or size < held.offset:
            held = _LogState(
                path=newest, head=head, offset=max(0, size - self._tail), state=worldpvp.ZoneState()
            )
            self._log = held
        elif size - held.offset > self._tail:
            held.offset = size - self._tail
        read = 0
        if size > held.offset:
            read = self._read_on(held, size)
        s = held.state
        known = s.zone is not None or s.instance_id is not None or s.difficulty is not None
        return (
            LogWatch(
                name=newest.name,
                size=size,
                mtime_ns=mtime,
                zone=s.zone,
                instance_id=s.instance_id,
                difficulty=s.difficulty,
                arena=s.arena,
                in_world=worldpvp.in_open_world(s, maps=maps) if known else None,
                zone_changes=held.zone_changes,
                match_ends=held.match_ends,
                zone_at=held.zone_at,
            ),
            read,
        )

    @staticmethod
    def _read_on(held: _LogState, size: int) -> int:
        """Read the lines added since `held.offset`: only the zone and
        arena lines are tokenized. A start inside a line (a read from
        before the end) passes that line over; a last line with no break
        waits for the next poll."""
        start = held.offset
        aligned = start == 0
        if not aligned:
            # Is `start` the beginning of a line? It is when the byte before it ends one.
            try:
                with held.path.open("rb") as f:
                    f.seek(start - 1)
                    aligned = f.read(1) == b"\n"
            except OSError:
                return 0
        end = start
        first = True
        try:
            for entry in combatlog.read_log(held.path, events=_ZONE_EVENTS, start=start):
                if entry.ending == "":
                    break  # still being written
                end = entry.offset + _length(entry)
                if first and not aligned:
                    first = False
                    continue
                first = False
                if isinstance(entry, Record):
                    _watch_line(held, entry)
                if end >= size:
                    break
        except OSError:
            return 0
        held.offset = max(held.offset, end)
        return end - start


def _watch_line(held: _LogState, rec: Record) -> None:
    if rec.event == "ZONE_CHANGE":
        held.state = _zone_state(rec.fields)
        held.zone_changes += 1
        held.zone_at = worldpvp.seconds_of(rec.timestamp)
    elif rec.event == "ARENA_MATCH_START":
        held.state = held.state.model_copy(update={"arena": True})
    elif rec.event == "ARENA_MATCH_END":
        held.state = held.state.model_copy(update={"arena": False})
        held.match_ends += 1


def _length(entry: Record | Unparsed | Skipped) -> int:
    if isinstance(entry, Unparsed):
        return entry.length + len(entry.ending)
    try:
        size = len(entry.raw.encode("utf-8", "surrogateescape"))
    except UnicodeEncodeError:
        size = len(entry.raw.encode("utf-8", "surrogatepass"))
    return size + len(entry.ending)


# ─── the match recap ─────────────────────────────────────────────────────────


class OpponentCrew(_Model):
    """What the crew book and wowlab's crew database hold of one opponent
    (M25-10): the class token as the client gives it (`class_token`, e.g.
    `WARRIOR`) and the race, None when not recorded; the matches against
    you (`faced`) and of those the ones your side won (`faced_won`); and
    whether the database's record makes them your nemesis (`nemesis`) or
    their team a rival team (`rival`), both false for a player only the
    saved book holds yet (no record is added up before a sync)."""

    class_token: str | None = None
    race: str | None = None
    faced: int = 0
    faced_won: int = 0
    nemesis: bool = False
    rival: bool = False


class MatchOpponent(_Model):
    """One player who fought you in the match, by `worldpvp`'s fight rule:
    the crew key and the name and realm it was made of, the unit name as
    the log wrote it, the damage lines between you, and whether you killed
    them or they killed you (in any of the match's encounters). `crew`:
    what the crew book holds of them (M25-10, `join_crew`), None for one
    not in it."""

    key: str
    name: str
    realm: str
    unit_name: str | None
    hits: int
    killed_by_you: bool
    killed_you: bool
    crew: OpponentCrew | None = None


class MatchRecap(_Model):
    """The latest match the combat logs show.

    `log`: the log's file name. `zone`, `instance_id`, `difficulty`: from
    the zone line that began it. `start`: seconds since the epoch of that
    line; `end`: of its last line in the log (the zone line itself when the
    log was off); `end_at_latest`: of the line that ended it (the next zone
    line, or the newer log's first line, which may be a day later), so the
    match was over by then at the latest. `over`: the log left
    the place, or showed the arena's end line; `ended_by` says which
    (`left`, `match_end`, `new_log`, or None while the log shows no end).
    `arena`: an arena start line was read. `opponents`: who fought you, most
    hits first. `killing_blows`, `deaths`: yours, from the log; None when
    the stay holds no line but zone and header lines (`logged` is 0: the log
    was off). `log_gaps`: how many times the log was switched on again
    inside the stay. `result` (`won`, `lost` or None) and `result_from`
    (`log`, `crew_book`, or None). `book_foes`: the crew book's scoreboard
    of that match, when it was found. `fights`: damage lines between you
    and a player there; `lines`: lines read. `unknown_map`: the place is on
    a map the game's map table does not hold (M22-22), so it is not known to
    be a match: a place the table does not know, shown as such."""

    log: str
    zone: str | None
    instance_id: int | None
    difficulty: int | None
    start: int | None
    end: int | None
    end_at_latest: int | None = None
    over: bool
    ended_by: Literal["left", "match_end", "new_log"] | None
    arena: bool
    opponents: list[MatchOpponent]
    killing_blows: int | None
    deaths: int | None
    logged: int = 0
    log_gaps: int = 0
    result: Literal["won", "lost"] | None
    result_from: Literal["log", "crew_book"] | None
    book_map: str | None = None
    book_foes: list[str] = Field(default_factory=list)
    fights: int
    lines: int
    unknown_map: bool = False


@dataclasses.dataclass
class _Stay:
    log: Path
    begin: int  # offset of the zone line
    stop: int  # offset where the next zone line begins, or the end read
    state: worldpvp.ZoneState
    start: int | None
    end: int | None = None
    arena: bool = False
    team: int | None = None  # ARENA_MATCH_START's team field
    winner: int | None = None  # ARENA_MATCH_END's winning team
    match_end: bool = False
    left: bool = False
    ended_at: int | None = None  # the time of the line that ended it
    gaps: int = 0  # the log switched on again inside it


def _time_of(entry: Record | Unparsed | Skipped) -> int | None:
    """The time of any line, from the text before its two spaces."""
    if isinstance(entry, Record):
        return worldpvp.seconds_of(entry.timestamp)
    return worldpvp.seconds_of(entry.raw.split("  ", 1)[0])


def _same_place(a: worldpvp.ZoneState, b: worldpvp.ZoneState) -> bool:
    return (a.instance_id, a.zone, a.difficulty) == (b.instance_id, b.zone, b.difficulty)


def _stays(log: Path) -> list[_Stay]:
    """Every zone stay of a log, oldest first, read from its header, zone
    and arena lines only. A zone line right after a header that names the
    stay's own place is the log switched on again there: the stay goes on."""
    stays: list[_Stay] = []
    open_: _Stay | None = None
    last_end = 0
    after_header = False
    previous: Record | Unparsed | Skipped | None = None
    # Seconds from the line before a header to the header, when both are known.
    header_gap: int | None = None
    for entry in combatlog.read_log(log, events=_STAY_EVENTS):
        if entry.ending == "":
            break
        last_end = entry.offset + _length(entry)
        before, previous = previous, entry
        if not isinstance(entry, Record):
            after_header = False
            continue
        when = worldpvp.seconds_of(entry.timestamp)
        header = after_header
        after_header = entry.event == _HEADER
        if after_header:
            earlier = _time_of(before) if before is not None else None
            header_gap = when - earlier if when is not None and earlier is not None else None
        if entry.event == "ZONE_CHANGE":
            place = _zone_state(entry.fields)
            if (
                open_ is not None
                and header
                and _same_place(open_.state, place)
                and header_gap is not None
                and 0 <= header_gap <= REJOIN_SECONDS
            ):
                open_.gaps += 1
                open_.stop = last_end
                continue
            if open_ is not None:
                open_.stop = entry.offset
                open_.left = True
                open_.ended_at = when
            open_ = _Stay(
                log=log,
                begin=entry.offset,
                stop=last_end,
                state=place,
                start=when,
            )
            stays.append(open_)
        elif open_ is not None and entry.event == "ARENA_MATCH_START":
            open_.arena = True
            open_.team = _int(entry.fields[3]) if len(entry.fields) > 3 else None
        elif open_ is not None and entry.event == "ARENA_MATCH_END":
            open_.match_end = True
            open_.winner = _int(entry.fields[0]) if entry.fields else None
        if open_ is not None and not open_.left:
            open_.stop = last_end
    if open_ is not None and not open_.left:
        open_.stop = last_end
    return stays


def _span(log: Path, begin: int, stop: int) -> Iterator[Record | Unparsed | Skipped]:
    for entry in combatlog.read_log(log, events=_MATCH_EVENTS, start=begin):
        if entry.offset >= stop:
            return
        yield entry


@dataclasses.dataclass
class _Tally:
    owners: frozenset[str]
    names: dict[str, str] = dataclasses.field(default_factory=dict)  # player GUID -> unit name
    killing_blows: int = 0
    deaths: int = 0
    last: int | None = None
    lines: int = 0
    logged: int = 0  # lines other than zone, map and header lines

    def see(
        self, entries: Iterable[Record | Unparsed | Skipped]
    ) -> Iterator[Record | Unparsed | Skipped]:
        for entry in entries:
            self.lines += 1
            if isinstance(entry, Unparsed) or entry.event not in _NOT_LOGGED:
                self.logged += 1
            if isinstance(entry, Record):
                when = worldpvp.seconds_of(entry.timestamp)
                if when is not None:
                    self.last = when if self.last is None else max(self.last, when)
                self._record(entry)
            yield entry

    def _record(self, rec: Record) -> None:
        f = rec.fields
        if len(f) < 6:
            return
        for guid, name in ((f[0], f[1]), (f[4], f[5])):
            if (
                isinstance(guid, str)
                and isinstance(name, Quoted)
                and guid.startswith("Player-")
                and (len(self.names) < worldpvp.MAX_NAMES or guid in self.names)
            ):
                self.names[guid] = name.text
        if rec.event == "PARTY_KILL" and len(f) >= 7:
            src, dst = f[0], f[4]
            flags = f[2]
            mine = isinstance(src, str) and src.upper() in self.owners
            if not mine and isinstance(flags, str) and flags.startswith("0x"):
                try:
                    value = int(flags, 16)
                except ValueError:
                    value = 0
                mine = value & combatlog.AFFILIATION_MASK == combatlog.AFFILIATION_MINE
            if (
                mine
                and isinstance(dst, str)
                and dst.startswith("Player-")
                and dst.upper() not in self.owners
            ):
                self.killing_blows += 1
        elif rec.event == "UNIT_DIED":
            dst = f[4]
            if isinstance(dst, str) and dst.upper() in self.owners:
                self.deaths += 1


def _book_match(
    stay: _Stay,
    near: int | None,
    latest: int | None,
    book: Sequence[crewbook.CrewMatch],
) -> crewbook.CrewMatch | None:
    """The crew book's match on the stay's map whose time is nearest
    `near`, within `_RESULT_BEFORE` before the stay's start and
    `_RESULT_AFTER` after `latest` (the match was over by then at the
    latest; `near` when not known)."""
    if stay.start is None:
        return None
    end = near if near is not None else stay.start
    low = stay.start - _RESULT_BEFORE
    high = (latest if latest is not None else end) + _RESULT_AFTER
    best: crewbook.CrewMatch | None = None
    for m in book:
        if not low <= m.at <= high:
            continue
        if stay.state.instance_id is not None and m.map_id is not None:
            if m.map_id != stay.state.instance_id:
                continue
        elif (
            stay.state.zone is None
            or m.map is None
            or m.map.casefold() != stay.state.zone.casefold()
        ):
            continue
        if best is None or abs(m.at - end) < abs(best.at - end):
            best = m
    return best


def _first_time(log: Path) -> int | None:
    """The time of a log's first line, or None."""
    try:
        _, head = combatlog.head(log)
    except OSError:
        return None
    stamp = head.split(b"  ", 1)[0].decode("ascii", "replace")
    return worldpvp.seconds_of(stamp)


def match_recap(
    logs: Sequence[Path],
    owners: Mapping[str, str | None],
    *,
    pvp_maps: Iterable[int] = (),
    book: Sequence[crewbook.CrewMatch] = (),
    max_bytes: int = RECAP_MAX_BYTES,
    notes: list[str] | None = None,
    second_names: bool = False,
    maps: Mapping[int, int] | None = None,
) -> MatchRecap | None:
    """The latest match in `logs` (oldest first, as `combatlog.find_logs`
    gives them; the newest `RECAP_LOGS` are read, within `max_bytes`) for
    your characters' GUIDs `owners`, or None when they show none.
    `pvp_maps`: the instance ids a match was kept on; `book`: the crew
    book's matches, for the result of a battleground. A log not read
    because it is past `max_bytes` is said in `notes`, when given.
    `second_names`: the flavor's characters have second names, so a
    player's key is `First-Second` (`worldpvp`). `maps`: the game's map
    table (`worldpvp.map_types`), so a stay is the open world as `crew
    scan-log` judges it (M22-22); None decides by the difficulty."""
    pvp = frozenset(pvp_maps)
    upper = frozenset(g.upper() for g in owners)
    chosen = list(logs)[-RECAP_LOGS:]
    budget = max_bytes
    looked = 0
    for index in range(len(chosen) - 1, -1, -1):
        log = chosen[index]
        try:
            size = log.stat().st_size
        except OSError:
            continue
        if size > budget:
            if notes is not None:
                which = "newest" if index == len(chosen) - 1 else "next older"
                notes.append(
                    f"the {which} combat log ({size // (1024 * 1024):,} MiB) is too large to "
                    f"read for a match recap (more than {max_bytes // (1024 * 1024):,} MiB "
                    "in all)"
                )
            break
        budget -= size
        try:
            stays = _stays(log)
        except OSError:
            continue
        for stay in reversed(stays):
            if worldpvp.in_open_world(stay.state, pvp, maps=maps) and not stay.arena:
                continue
            looked += 1
            if looked > _MAX_STAYS:
                return None
            newer = chosen[index + 1] if index < len(chosen) - 1 else None
            recap = _recap(stay, owners, upper, pvp, book, newer=newer, second_names=second_names)
            if recap is not None:
                if worldpvp.unknown_map(stay.state, maps):
                    recap = recap.model_copy(update={"unknown_map": True})
                return recap
    return None


def _recap(
    stay: _Stay,
    owners: Mapping[str, str | None],
    upper: frozenset[str],
    maps: frozenset[int],
    book: Sequence[crewbook.CrewMatch],
    *,
    newer: Path | None,
    second_names: bool = False,
) -> MatchRecap | None:
    tally = _Tally(upper)
    here = stay.state

    def place(s: worldpvp.ZoneState) -> bool:
        return s.instance_id == here.instance_id and s.zone == here.zone

    try:
        scan = worldpvp.scan_entries(
            tally.see(_span(stay.log, stay.begin, stay.stop)),
            owners,
            start=stay.begin,
            second_names=second_names,
            place=place,
        )
    except OSError:
        return None
    pvp_map = here.instance_id is not None and here.instance_id in maps
    if not (stay.arena or pvp_map or scan.fights):
        return None  # a dungeon or raid with no player in it
    by_key: dict[str, MatchOpponent] = {}
    for e in scan.encounters:
        for p in e.players:
            if p.side != "foe":
                continue
            held = by_key.get(p.key)
            if held is None:
                by_key[p.key] = MatchOpponent(
                    key=p.key,
                    name=p.name,
                    realm=p.realm,
                    unit_name=tally.names.get(p.guid),
                    hits=p.hits,
                    killed_by_you=p.killed_by_you,
                    killed_you=p.killed_you,
                )
            else:
                by_key[p.key] = held.model_copy(
                    update={
                        "hits": held.hits + p.hits,
                        "killed_by_you": held.killed_by_you or p.killed_by_you,
                        "killed_you": held.killed_you or p.killed_you,
                    }
                )
    opponents = sorted(by_key.values(), key=lambda o: (-o.hits, o.key))
    ended_by: Literal["left", "match_end", "new_log"] | None
    if stay.match_end:
        ended_by = "match_end"
    elif stay.left:
        ended_by = "left"
    elif newer is not None:
        ended_by = "new_log"
    else:
        ended_by = None
    result: Literal["won", "lost"] | None = None
    result_from: Literal["log", "crew_book"] | None = None
    if stay.match_end and stay.winner is not None and stay.team is not None:
        result, result_from = ("won" if stay.winner == stay.team else "lost"), "log"
    end = tally.last if tally.last is not None else stay.start
    latest: int | None = None
    if ended_by == "left":
        latest = stay.ended_at
    elif ended_by == "new_log" and newer is not None:
        latest = _first_time(newer)
    # With the log off there, the last line is the zone line in: the book's
    # match nearest the latest end is the one.
    near = end if tally.logged else (latest if latest is not None else end)
    found = _book_match(stay, near, latest, book) if ended_by is not None else None
    if found is not None and result is None and found.won is not None:
        result, result_from = ("won" if found.won else "lost"), "crew_book"
    return MatchRecap(
        log=stay.log.name,
        zone=here.zone,
        instance_id=here.instance_id,
        difficulty=here.difficulty,
        start=stay.start,
        end=end,
        end_at_latest=latest,
        over=ended_by is not None,
        ended_by=ended_by,
        arena=stay.arena,
        opponents=opponents,
        killing_blows=tally.killing_blows if tally.logged else None,
        deaths=tally.deaths if tally.logged else None,
        logged=tally.logged,
        log_gaps=stay.gaps,
        result=result,
        result_from=result_from,
        book_map=found.map if found is not None else None,
        book_foes=list(found.foes) if found is not None else [],
        fights=scan.fights,
        lines=tally.lines,
    )


# ─── the session recap ───────────────────────────────────────────────────────


class ItemCount(_Model):
    """One item a character holds, as Syndicator lists it: the item id, its
    name from the link, and how many across every place Syndicator lists
    (bags, bank, equipped, mail and the rest)."""

    item_id: int
    name: str | None
    count: int


class NewItem(_Model):
    """An item the character holds more of than at the earlier save."""

    item_id: int
    name: str | None
    before: int
    after: int


class SessionMatch(_Model):
    """A crew book match since the earlier save."""

    at: int
    map: str | None
    kind: crewbook.MatchKind
    won: bool | None
    foes: list[str]


class SessionOpponent(_Model):
    """A player met since the earlier save: in how many of the book's
    matches they were on the other team, in how many open-world encounters
    they fought you, whether you killed them or they killed you there, and
    what the crew book holds of them (`crew`, M25-10)."""

    key: str
    matches: int = 0
    encounters: int = 0
    killed_by_you: bool = False
    killed_you: bool = False
    crew: OpponentCrew | None = None  # M25-10: as `MatchOpponent.crew`


class SessionRecap(_Model):
    """What changed since the earlier save of the character's record.

    `saved_at_ns`: the save shown (the newest); `since_ns`: the earlier save
    it is compared with, None when wowlab has none (`not_compared` says
    why); `since_snapshot`: the snapshot holding it. Level before and after;
    the gear and currency changes `charhistory` reads. `new_items` from
    Syndicator (`items_note` says why there are none to show, when so).
    `matches`: the crew book's since then; `opponents`: who you met, from
    those matches and the open world (`world_note` says what was not read).
    """

    saved_at_ns: int
    since_ns: int | None
    since_snapshot: str | None
    not_compared: str | None
    level_before: int | None = None
    level_after: int | None = None
    gear_changes: list[charhistory.GearChange] = Field(default_factory=list)
    gear_not_compared: str | None = None
    currency_changes: list[charhistory.CurrencyChange] = Field(default_factory=list)
    currencies_not_compared: str | None = None
    new_items: list[NewItem] = Field(default_factory=list)
    items_note: str | None = None
    matches: list[SessionMatch] = Field(default_factory=list)
    opponents: list[SessionOpponent] = Field(default_factory=list)
    world_note: str | None = None


def _syndicator_data(data: bytes) -> object:
    """`SYNDICATOR_DATA` as plain values (`luadata`: data, never code)."""
    return luadata.parse(data).to_python().get("SYNDICATOR_DATA")


@dataclasses.dataclass
class _Held:
    count: int = 0
    name: str | None = None


def _walk_items(value: object, found: dict[int, _Held], depth: int = 0) -> None:
    """Every table under `value` with an `itemID`, as one stack each."""
    if depth > luadata.MAX_DEPTH:
        return
    if isinstance(value, dict):
        item = value.get("itemID")
        if isinstance(item, int) and not isinstance(item, bool):
            count = value.get("itemCount")
            n = count if isinstance(count, int) and not isinstance(count, bool) else 1
            held = found.setdefault(item, _Held())
            held.count += max(0, n)
            link = value.get("itemLink")
            if held.name is None and isinstance(link, str):
                with contextlib.suppress(ValueError):
                    held.name = itemlink.parse(link).name
            return
        for v in value.values():
            _walk_items(v, found, depth + 1)
    elif isinstance(value, list):
        for v in value:
            _walk_items(v, found, depth + 1)


def _syndicator_character(data: bytes, names: Iterable[str]) -> dict[Any, Any] | str:
    """The entry Syndicator's saved file keeps for the character named by
    one of `names` (compared without case), or why there is none: the file
    cannot be read, or holds no such character, or more than one. An entry
    whose key is one of `names` comes first; then one whose details' name
    and realm, joined by `-`, are; then, only when no other entry has it,
    one whose key before its last `-`, or its details' name, is."""
    try:
        root = _syndicator_data(data)
    except luadata.LuaDataError as exc:
        return f"Syndicator's file could not be read: {exc}"
    chars = root.get("Characters") if isinstance(root, dict) else None
    if not isinstance(chars, dict):
        return "Syndicator's file lists no characters"
    wanted = {n.casefold() for n in names}
    entries = [(k, v) for k, v in chars.items() if isinstance(k, str) and isinstance(v, dict)]
    picked: object = None
    # 1. The key itself, as Syndicator writes it (`Name-Realm`, or on Forever
    # `First Second-<realm>`).
    for key, value in entries:
        if key.casefold() in wanted:
            picked = value
            break
    # 2. The name and realm its details give, joined as a key would be.
    if picked is None:
        for _key, value in entries:
            details = value.get("details")
            if not isinstance(details, dict):
                continue
            named = details.get("character")
            realms = {details.get("realm"), details.get("realmNormalized")}
            if isinstance(named, str) and any(
                isinstance(r, str) and r and f"{named}-{r}".casefold() in wanted for r in realms
            ):
                picked = value
                break
    # 3. The name alone (a realm wowlab cannot tell): only when one entry has it.
    if picked is None:
        alike = []
        for key, value in entries:
            details = value.get("details")
            named = details.get("character") if isinstance(details, dict) else None
            short = key.rsplit("-", 1)[0] if "-" in key else key
            if short.casefold() in wanted or (
                isinstance(named, str) and named.casefold() in wanted
            ):
                alike.append(value)
        if len(alike) > 1:
            return "Syndicator lists more than one character of this name"
        if alike:
            picked = alike[0]
    if not isinstance(picked, dict):
        return "Syndicator lists no character of this name"
    return picked


def syndicator_items(data: bytes, names: Iterable[str]) -> list[ItemCount] | str:
    """The items Syndicator's saved file lists for the character named by
    one of `names`, or why there are none (`_syndicator_character` finds the
    character). Every table under the character that has an `itemID` counts
    as one stack (`itemCount`, 1 when absent); the layout is read from one
    capture (not yet confirmed)."""
    picked = _syndicator_character(data, names)
    if isinstance(picked, str):
        return picked
    found: dict[int, _Held] = {}
    for part, value in picked.items():
        if part != "details":
            _walk_items(value, found)
    return [ItemCount(item_id=i, name=h.name, count=h.count) for i, h in sorted(found.items())]


class BagSpace(_Model):
    """How full a character's bags were when Syndicator last saved them
    (M25-15): `slots` in every bag it lists and `free` of them empty,
    profession bags included; and the same for the general bags only
    (`general_slots`, `general_free`: the backpack and each bag `bag_kind`
    calls general), None when a bag's kind could not be told."""

    slots: int
    free: int
    general_slots: int | None = None
    general_free: int | None = None


def _count(bag: list[Any]) -> tuple[int, int]:
    """A bag's slots and its empty ones (a slot without an `itemID`)."""
    free = 0
    for slot in bag:
        item = slot.get("itemID") if isinstance(slot, dict) else None
        if not isinstance(item, int) or isinstance(item, bool):
            free += 1
    return len(bag), free


def _bag_item(entry: object) -> int | None:
    item = entry.get("itemID") if isinstance(entry, dict) else None
    return item if isinstance(item, int) and not isinstance(item, bool) else None


def syndicator_bags(
    data: bytes, names: Iterable[str], bag_kind: Callable[[int], bool | None] | None = None
) -> BagSpace | str:
    """The bag space Syndicator's saved file lists for the character named
    by one of `names`, or why there is none.

    As the `macos` capture holds it (one capture, not yet confirmed):
    `bags` is one list per bag place, the backpack first, each a list of its
    slots, an empty slot an empty table and a place with no bag an empty
    table too; `containerInfo.bags` lists the bag item in each place after
    the backpack, in the same order (an empty table where there is none).
    A slot is filled when it holds an `itemID`.

    `bag_kind(item_id)` says whether a bag item is a general bag (True), a
    profession or other special bag (False), or cannot tell (None); without
    it, or when it cannot tell for a bag in use, `general_slots` and
    `general_free` are None."""
    picked = _syndicator_character(data, names)
    if isinstance(picked, str):
        return picked
    bags = picked.get("bags")
    if isinstance(bags, dict) and not bags:
        bags = []
    if not isinstance(bags, list):
        return "Syndicator lists no bags for this character"
    info = picked.get("containerInfo")
    held = info.get("bags") if isinstance(info, dict) else None
    if isinstance(held, dict) and not held:
        held = []
    slots = free = 0
    general_slots: int | None = 0
    general_free: int | None = 0
    for place, bag in enumerate(bags):
        if not isinstance(bag, list):
            continue  # a place with no bag: an empty table
        n, empty = _count(bag)
        slots += n
        free += empty
        if general_slots is None or general_free is None:
            continue
        if place == 0:
            general = True  # the backpack
        elif bag_kind is None or not isinstance(held, list) or place - 1 >= len(held):
            general = None
        else:
            item = _bag_item(held[place - 1])
            general = bag_kind(item) if item is not None else None
        if general is None:
            general_slots = general_free = None
        elif general:
            general_slots += n
            general_free += empty
    if slots == 0:
        return "Syndicator lists no bag slots for this character"
    return BagSpace(slots=slots, free=free, general_slots=general_slots, general_free=general_free)


def new_items(before: Sequence[ItemCount], after: Sequence[ItemCount]) -> list[NewItem]:
    """The items `after` holds more of than `before`, most gained first."""
    had = {i.item_id: i.count for i in before}
    out = [
        NewItem(item_id=i.item_id, name=i.name, before=had.get(i.item_id, 0), after=i.count)
        for i in after
        if i.count > had.get(i.item_id, 0)
    ]
    return sorted(out, key=lambda n: (-(n.after - n.before), n.item_id))


def earlier_row(history: charhistory.CharHistory) -> charhistory.HistoryRow | None:
    """The save the newest row of `history` was compared with, or None."""
    if not history.rows:
        return None
    now = history.rows[-1]
    if now.changed_from_ns is None:
        return None
    return next((r for r in history.rows if r.saved_at_ns == now.changed_from_ns), None)


def session_recap(
    history: charhistory.CharHistory,
    *,
    items_before: Sequence[ItemCount] | str | None = None,
    items_after: Sequence[ItemCount] | str | None = None,
    book: Sequence[crewbook.CrewMatch] = (),
    world: Sequence[worldpvp.WorldEncounter] = (),
    world_note: str | None = None,
) -> SessionRecap | None:
    """The newest save of `history` against the one before it, with the
    Syndicator item lists of the two (`items_before`, `items_after`, or why
    one could not be read), the crew book's matches and the open-world
    encounters (`world`, already read); those older than the earlier save
    are left out. None when `history` has no row."""
    if not history.rows:
        return None
    now = history.rows[-1]
    before = earlier_row(history)
    if before is None:
        return SessionRecap(
            saved_at_ns=now.saved_at_ns,
            since_ns=None,
            since_snapshot=None,
            not_compared="wowlab has no earlier save of this character to compare with",
            level_after=now.level,
            world_note=world_note,
        )
    since_s = before.saved_at_ns // 1_000_000_000
    now_s = now.saved_at_ns // 1_000_000_000
    matches = [
        SessionMatch(at=m.at, map=m.map, kind=m.kind, won=m.won, foes=list(m.foes))
        for m in sorted(book, key=lambda m: m.at)
        if since_s < m.at <= now_s
    ]
    met: dict[str, SessionOpponent] = {}
    for m in matches:
        for key in dict.fromkeys(m.foes):
            held = met.get(key) or SessionOpponent(key=key)
            met[key] = held.model_copy(update={"matches": held.matches + 1})
    for e in world:
        if not since_s < e.start <= now_s:
            continue
        for p in e.players:
            if p.side != "foe":
                continue
            held = met.get(p.key) or SessionOpponent(key=p.key)
            met[p.key] = held.model_copy(
                update={
                    "encounters": held.encounters + 1,
                    "killed_by_you": held.killed_by_you or p.killed_by_you,
                    "killed_you": held.killed_you or p.killed_you,
                }
            )
    items: list[NewItem] = []
    items_note: str | None = None
    if isinstance(items_after, str):
        items_note = items_after
    elif isinstance(items_before, str):
        items_note = items_before
    elif items_after is None:
        items_note = "Syndicator's saved file is not in this game account"
    elif items_before is None:
        items_note = "the snapshot with the earlier save holds no copy of Syndicator's file"
    else:
        items = new_items(items_before, items_after)
    return SessionRecap(
        saved_at_ns=now.saved_at_ns,
        since_ns=before.saved_at_ns,
        since_snapshot=before.snapshots[-1] if before.snapshots else None,
        not_compared=None,
        level_before=before.level,
        level_after=now.level,
        gear_changes=list(now.gear_changes),
        gear_not_compared=now.gear_not_compared,
        currency_changes=list(now.currency_changes),
        currencies_not_compared=now.currencies_not_compared,
        new_items=items,
        items_note=items_note,
        matches=matches,
        opponents=sorted(met.values(), key=lambda o: (-(o.matches + o.encounters), o.key)),
        world_note=world_note,
    )


def world_since(
    logs: Sequence[Path],
    owners: Mapping[str, str | None],
    since_ns: int,
    *,
    pvp_maps: Iterable[int] = (),
    max_bytes: int = SESSION_LOG_BYTES,
    second_names: bool = False,
    maps: Mapping[int, int] | None = None,
    set_aside: list[worldpvp.WorldEncounter] | None = None,
) -> tuple[list[worldpvp.WorldEncounter], str | None]:
    """The open-world encounters of the logs written since `since_ns`
    (oldest first), within `max_bytes` (the newest first), and what was
    not read, in words, or None. `maps`: the game's map table, as `crew
    scan-log` reads with it (M22-22); an encounter on a map the table does
    not hold is not the open world and is left out, and appended to
    `set_aside` when given, so the caller can say so."""
    budget = max_bytes
    picked: list[Path] = []
    skipped = 0
    for log in reversed(logs):
        try:
            st = log.stat()
        except OSError:
            continue
        if st.st_mtime_ns < since_ns:
            break
        if st.st_size > budget:
            skipped += 1
            continue
        budget -= st.st_size
        picked.append(log)
    found: list[worldpvp.WorldEncounter] = []
    unreadable = 0
    pvp = list(pvp_maps)
    for log in reversed(picked):
        try:
            read = worldpvp.read_world(
                log, owners, pvp_maps=pvp, second_names=second_names, maps=maps
            ).encounters
            # One set aside (its map not in the table) is not the open world.
            found.extend(e for e in read if not e.unknown_map)
            if set_aside is not None:
                set_aside.extend(e for e in read if e.unknown_map)
        except OSError:
            unreadable += 1
    words = []
    if skipped:
        words.append(f"{skipped} larger combat log{'s' if skipped != 1 else ''} not read")
    if unreadable:
        words.append(f"{unreadable} combat log{'s' if unreadable != 1 else ''} could not be read")
    return found, "; ".join(words) or None


# ─── the crew join (M25-10) ──────────────────────────────────────────────────


def join_crew(
    match: MatchRecap | None,
    session: SessionRecap | None,
    crew: Mapping[str, OpponentCrew],
) -> tuple[MatchRecap | None, SessionRecap | None]:
    """`match` and `session` with each opponent's `crew` set from `crew`,
    by stored key as the log and the book both make it (`worldpvp`), None
    for one `crew` does not hold. Pure: the caller reads the book and the
    database."""
    if match is not None:
        opponents = [o.model_copy(update={"crew": crew.get(o.key)}) for o in match.opponents]
        match = match.model_copy(update={"opponents": opponents})
    if session is not None:
        met = [o.model_copy(update={"crew": crew.get(o.key)}) for o in session.opponents]
        session = session.model_copy(update={"opponents": met})
    return match, session
