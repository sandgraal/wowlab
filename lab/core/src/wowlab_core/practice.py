"""practice: one stretch of your own play, read from the combat log (M22-20).

For a training-dummy session or any fight: how often you cast each spell,
how much of the time your global cooldown was running, how often you used
each spell with a cooldown out of the times you could have, how long each
buff was on you, and the damage you and your companions did. It feeds the
keybind coach and the coach's combat-log route.

Pure and read-only (L1): the log is read through `combatlog.read_log`, which
opens it read-only, one chunk at a time; nothing is written anywhere.

**The field readers** carry four traps that each produced a wrong number in
Sparxx947/gse-makrowerkstatt (MIT), recorded in the headers of its
`werkzeug/puppe-messen.py`, `log-casts.py` and `log-sequenz.py` (commit
c60d296, read 2026-11-23; cited, not vendored). Each is graded on a real
Forever log slice (`test_practice_traps.py`):

1. *A swing has no spell fields.* `SWING_DAMAGE` writes no spell id, name or
   school, so its amount is three fields earlier than a spell's: after the
   event name, field 27 on a swing and 30 on `SPELL_DAMAGE`,
   `SPELL_PERIODIC_DAMAGE` and `RANGE_DAMAGE` when the advanced block is
   there (`damage_amount`). Reading 30 everywhere reads a swing's school.
2. *A companion is found two ways* (`Companions`): a `SPELL_SUMMON` whose
   source is the player names the unit summoned, which may never act and so
   never names its owner (the real slice's Campfire Marker; a totem that
   casts names its owner on its casts, as the owner's 2026-11-23 13:30 log
   shows for a Searing Totem); the advanced block's owner
   slot names a pet that was out before the log began, for which there is
   no `SPELL_SUMMON`. Either alone misses companions. GUIDs only, never
   names: other players summon units of the same name.
3. *The advanced block does not always describe the source.* It describes
   the target on `SPELL_DAMAGE`, `SPELL_PERIODIC_DAMAGE` and
   `SWING_DAMAGE_LANDED` (and on `RANGE_DAMAGE` too, by the source's
   account; no committed slice holds one **[verify]**), and the source on
   `SPELL_CAST_SUCCESS` and `SWING_DAMAGE`. So an owner is read only from a block whose unit field is
   the line's source (`owner_named`): read from a damage line, a creature
   hitting your pet would become your companion.
4. *Other players hit the same target.* Damage counts only when its source
   is the player or one of the player's companions; what others did to the
   same targets is counted apart (`others_on_targets`) and never added.

The advanced block is found by its shape, not by the header's
`ADVANCED_LOG_ENABLED`: the launch client writes `0` there and still writes
the block on every line that has one (two real logs of build 1.60.1.71037).

**Who you are.** A unit whose flags say affiliation "mine", controller
"player" and type "player", as `combatlog.cast_counts` reads them.

**A segment** is a run of your activity (your cast starts and casts, and
your or your companions' damage) with no pause longer than `gap` seconds
(`DEFAULT_GAP_SECONDS`, the source's 10 s), ended early by a new
`COMBAT_LOG_VERSION` line (a new log header: logging switched off and on,
or a relog or reload, the cause **[verify]**) or by another of your
characters acting. Your pets' and summons' hits keep a segment open too. Each keeps the line numbers it spans, so the summary
reads exactly those lines.

**The global cooldown.** A cast with a cast time keeps you busy from the
start of the cast to its success; every cast also starts the global
cooldown, which is the spell's `StartRecoveryTime` in the build's
`SpellCooldowns` table when that table is cached, and is assumed to be 1.5 s
for every cast when it is not. A spell with no row in the table is counted
as not on the global cooldown (`no_gcd_data`): auto-repeat shots, food and
bandages have none. Haste and talents that shorten it are not read (not yet
confirmed whether Forever applies any). wowlab counts only the global
cooldown of a channelled spell: it reads no channel's end.

**Cooldown use.** For a spell whose cooldown (the larger of `RecoveryTime`
and `CategoryRecoveryTime`) is longer than its global cooldown, the casts
in the segment out of at most what the segment allowed (its length over
the cooldown, plus one for the first cast). That bound is an upper one:
a category cooldown several spells share, a cooldown already running when
the segment starts, and a cooldown that starts only when the effect ends
each allow fewer. Talents that shorten a cooldown are not read. Spells you cast elsewhere in the log and not in this segment are
listed with no casts.

**Buff uptime.** The share of the segment each buff on you was up, from its
applied, refreshed, dose and removed lines, read on past the segment's
end up to the next log header. A buff refreshed, dosed or removed with no
earlier applied line since the log header was on you when logging began
(`on_before_log`), and counts from the segment's start; a buff still on
at the segment's end counts to its end.

**Times** are read from the timestamp to the millisecond, with its UTC
offset; a line with no year in its timestamp is not read (`no_time`).

**A window** (`find_segments(since=, until=)`, M25-14) reads only your
activity between two times, as `live` gives a match's, as one segment: a
battleground opened from the Live card.

**The timeline** (M25-14, a summary's `timeline`) is each cast kept, with
the stretch it kept you busy, and each idle stretch long enough for a whole
global cooldown (`IDLE_GCD_SECONDS`, the base 1.5 s), with the spells cast
just before and after it: where the time went.

A cast that fails while being cast (`SPELL_CAST_FAILED` after its start)
is busy from its start to the failure. Each idle stretch names what the
log shows inside it: failures and their reasons, debuffs put on you, your
death, casts that took no time as read, and whether the cast before it
has no row in the table (a wand or auto-repeat shot whose time is not
known); a channelled spell is counted for its global cooldown only.
Neighbours and contents are found by bisection, so the strip costs
n log n in the casts kept.

**Cooldown drift** (M25-14) reads each cooldown as ready when the segment
began, unless your last cast of it earlier in the log was less than its
cooldown before (`ready_from`): how long into the segment it was first
used, how late on average a cast came after it was ready again, and how
long in all it sat ready. A shared cooldown, one used before the log began
and one that starts when its effect ends still read as ready too soon.

**Comparing** (`compare`, M25-14) puts two summaries side by side, of one
log or of two: casts a minute per spell, global-cooldown busy share, the
pauses, cooldown use and drift, buff uptime and damage a second, each with
its change and a mark where the change is large enough to look at
(`MARK_SHARE` and its neighbours).

**Bounds.** At most `MAX_SEGMENTS` segments are listed (`segments_left_out`
counts the rest), `MAX_COMPANIONS` companions and as many of your own
GUIDs are remembered (`players_left_out`), `MAX_SPELLS` spells and buffs
and `MAX_SEGMENT_CASTS` casts are kept in a summary, and one cast start
is pending at a time; memory does not grow with the log beyond these.
"""

from __future__ import annotations

import bisect
import calendar
import heapq
import itertools
import math
import re
import statistics
from collections.abc import Iterable, Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict

from wowlab_core import combatlog, worldpvp
from wowlab_core.combatlog import Quoted, Record, Skipped, Unparsed

__all__ = [
    "ADVANCED_FIELDS",
    "ASSUMED_GCD_MS",
    "DAMAGE_EVENTS",
    "DEFAULT_GAP_SECONDS",
    "IDLE_GCD_SECONDS",
    "MARK_COUNT",
    "MARK_RATE",
    "MARK_RATE_FLOOR",
    "MARK_SECONDS",
    "MARK_SHARE",
    "MAX_COMPANIONS",
    "MAX_IDLE_NOTES",
    "MAX_SEGMENTS",
    "MAX_SEGMENT_CASTS",
    "MAX_SPELLS",
    "PAUSE_SECONDS",
    "PRACTICE_EVENTS",
    "TIMING_TABLE",
    "BuffCompared",
    "BuffUptime",
    "Companions",
    "Compared",
    "CooldownCompared",
    "CooldownUse",
    "DamageDone",
    "DamageSource",
    "GcdUse",
    "IdleStretch",
    "PracticeComparison",
    "PracticeSegment",
    "PracticeSummary",
    "SegmentScan",
    "SpellCompared",
    "SpellTiming",
    "SpellUse",
    "Timeline",
    "TimelineCast",
    "TimelineFail",
    "advanced_at",
    "compare",
    "damage_amount",
    "damage_done",
    "find_segments",
    "moment",
    "owner_named",
    "summarize",
    "timings_from_rows",
]

DEFAULT_GAP_SECONDS = 10.0
"""A pause in your activity longer than this ends a segment (the source's
`LUECKE`)."""
PAUSE_SECONDS = 3.0
"""Time off the global cooldown and not casting, longer than this, is a
pause (the source's "Pausen über 3 s")."""
ASSUMED_GCD_MS = 1500
"""The global cooldown assumed for every cast when the build's cooldown
table is not cached."""
TIMING_TABLE = "SpellCooldowns"
"""The build-keyed table the global cooldown and cooldowns are read from."""
MAX_SEGMENTS = 2_000
MAX_COMPANIONS = 10_000
MAX_SPELLS = 500
MAX_SEGMENT_CASTS = 50_000
"""At most this many casts of one segment are kept for its summary
(`casts_left_out` counts the rest)."""
MAX_TARGET_NAMES = 5
ADVANCED_FIELDS = 19
"""The advanced block's width on every real line that carries it."""

# After the event name: source GUID, name, flags, raid flags; target GUID,
# name, flags, raid flags; then the prefix (spell id, name, school on a
# SPELL_ or RANGE_ line; nothing on a swing); then the advanced block; then
# the suffix, whose first field on a damage line is the amount.
_SOURCE, _SOURCE_NAME, _SOURCE_FLAGS = 0, 1, 2
_TARGET, _TARGET_NAME = 4, 5
_BASE = 8
_SPELL_ID, _SPELL_NAME = 8, 9
_AURA_TYPE = 11
_PREFIX: dict[str, int] = {"SWING": 0, "SPELL": 3, "RANGE": 3, "ENVIRONMENTAL": 1}

DAMAGE_EVENTS = frozenset({"SWING_DAMAGE", "RANGE_DAMAGE", "SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE"})
"""The damage lines totalled. Melee is `SWING_DAMAGE` only, as logged:
the beta client writes a `SWING_DAMAGE_LANDED` after each swing with the
same amount (counting both would count it twice), and the launch client
writes a player's or pet's swing on a creature as `SWING_DAMAGE` with no
`LANDED`, and a creature's swing on a player as `LANDED` with no
`SWING_DAMAGE` (LAB_FORMATS §8, 2026-11-24). Whether the logging player's
own swings are written as `SWING_DAMAGE` on the launch client is **[verify]**."""
_CAST_SUCCESS = "SPELL_CAST_SUCCESS"
_CAST_START = "SPELL_CAST_START"
_CAST_FAILED = "SPELL_CAST_FAILED"
_SUMMON = "SPELL_SUMMON"
_AURA_APPLIED = "SPELL_AURA_APPLIED"
# Lines that show a buff already on: a refresh or a dose change.
_AURA_STILL_ON = frozenset(
    {"SPELL_AURA_REFRESH", "SPELL_AURA_APPLIED_DOSE", "SPELL_AURA_REMOVED_DOSE"}
)
_AURA_ON = frozenset({_AURA_APPLIED, *_AURA_STILL_ON})
_AURA_OFF = "SPELL_AURA_REMOVED"
_HEADER = "COMBAT_LOG_VERSION"
_DIED = "UNIT_DIED"
PRACTICE_EVENTS = frozenset(
    {
        _HEADER,
        _CAST_SUCCESS,
        _CAST_START,
        _CAST_FAILED,
        _SUMMON,
        _AURA_OFF,
        _DIED,
        *_AURA_ON,
        *DAMAGE_EVENTS,
    }
)
"""The events read (`events=` on `combatlog.read_log`): every other line is
not tokenized."""

_ZERO_GUID = "0000000000000000"
_GUID = re.compile(r"[A-Za-z]+(?:-[0-9A-Fa-f]+)+|0{16}", re.ASCII)
_INT = re.compile(r"-?[0-9]{1,12}", re.ASCII)
_SPELL = re.compile(r"[0-9]{1,10}", re.ASCII)
_HEX = re.compile(r"0x[0-9A-Fa-f]{1,8}", re.ASCII)
_TIME = re.compile(
    r"([0-9]{1,2})/([0-9]{1,2})/([0-9]{4}) ([0-9]{1,2}):([0-9]{2}):([0-9]{2})(\.[0-9]{1,6})?"
    r"(?:([+-])([0-9]{1,2})(?::?([0-9]{2}))?)?",
    re.ASCII,
)
_LONGEST_CAST = 10.0  # a start more than this before its success is not its cast
_EPSILON = 1e-6
_FAIL_REASON = 11  # a SPELL_CAST_FAILED line's reason, after the spell prefix
MAX_IDLE_NOTES = 5
"""At most this many failures and debuffs are named per idle stretch; the
counts say how many there were."""
IDLE_GCD_SECONDS = ASSUMED_GCD_MS / 1000
"""One global cooldown, for counting the idle ones on a timeline: the
base 1.5 s, as no haste is read."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ─── field readers (the four traps) ──────────────────────────────────────────


def moment(timestamp: str) -> float | None:
    """A log timestamp as seconds since the epoch (UTC), to the millisecond;
    None with no year or a time that cannot be. With no UTC offset the time is
    read as UTC: only differences within one log are used."""
    m = _TIME.fullmatch(timestamp)
    if m is None:
        return None
    month, day, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hour, minute, second = int(m.group(4)), int(m.group(5)), int(m.group(6))
    if not (1 <= month <= 12 and 1 <= day <= 31 and hour <= 23 and minute <= 59 and second <= 60):
        return None
    try:
        whole = calendar.timegm((year, month, day, hour, minute, second, 0, 0, -1))
    except (OverflowError, ValueError):
        return None
    fraction = float(m.group(7)) if m.group(7) else 0.0
    shift = 0
    if m.group(8) is not None:
        shift = int(m.group(9)) * 3600 + int(m.group(10) or 0) * 60
        shift = -shift if m.group(8) == "+" else shift
    return whole + fraction + shift


def _prefix(event: str) -> int | None:
    head = event.split("_", 1)[0]
    return _PREFIX.get(head)


def advanced_at(rec: Record) -> int | None:
    """Where the record's advanced block starts in `fields`, or None when the
    record has none. Found by shape: two GUID-shaped fields (the unit and its
    owner) where the block would start, and room for the whole block."""
    prefix = _prefix(rec.event)
    if prefix is None:
        return None
    at = _BASE + prefix
    f = rec.fields
    if len(f) < at + ADVANCED_FIELDS:
        return None
    unit, owner = f[at], f[at + 1]
    if not isinstance(unit, str) or not isinstance(owner, str):
        return None
    if not _GUID.fullmatch(unit) or not _GUID.fullmatch(owner):
        return None
    return at


def damage_amount(rec: Record) -> int | None:
    """The amount of a damage line (`DAMAGE_EVENTS`): the first field after
    the advanced block, or after the prefix when the line has no block. A
    swing has no spell prefix, so its amount is three fields earlier than a
    spell's (trap 1). None for any other line or an amount that is not a
    whole number."""
    if rec.event not in DAMAGE_EVENTS:
        return None
    prefix = _prefix(rec.event)
    if prefix is None:  # pragma: no cover - every damage event has a prefix
        return None
    adv = advanced_at(rec)
    at = adv + ADVANCED_FIELDS if adv is not None else _BASE + prefix
    if len(rec.fields) <= at:
        return None
    value = rec.fields[at]
    if not isinstance(value, str) or not _INT.fullmatch(value):
        return None
    return int(value)


def owner_named(rec: Record) -> tuple[str, str] | None:
    """(unit, owner) when the record's advanced block describes its source
    and names an owner: the source is the owner's pet or guardian. A block
    describing the target (every spell-damage line) is never read for an
    owner (trap 3)."""
    adv = advanced_at(rec)
    if adv is None:
        return None
    f = rec.fields
    source, unit, owner = f[_SOURCE], f[adv], f[adv + 1]
    if not isinstance(source, str) or unit != source or not isinstance(owner, str):
        return None
    if owner == _ZERO_GUID or owner.upper() == source.upper():
        return None
    return source, owner


class Companions:
    """The units that belong to a player, by GUID (trap 2): those a
    `SPELL_SUMMON` of theirs names, and those whose own advanced block names
    them as owner. Feed it every record, in order (`see`); at most
    `MAX_COMPANIONS` are remembered (`left_out` counts the rest)."""

    def __init__(self) -> None:
        self._owner: dict[str, str] = {}
        self.by_summon: dict[str, str] = {}  # unit -> owner, as SPELL_SUMMON named it
        self.by_owner_slot: dict[str, str] = {}  # unit -> owner, as an advanced block named it
        self.left_out = 0

    def _keep(self, table: dict[str, str], unit: str, owner: str) -> None:
        u, o = unit.upper(), owner.upper()
        if u not in self._owner and len(self._owner) >= MAX_COMPANIONS:
            self.left_out += 1
            return
        self._owner[u] = o
        table.setdefault(u, o)

    def see(self, rec: Record) -> None:
        f = rec.fields
        if rec.event == _SUMMON and len(f) > _TARGET:
            owner, unit = f[_SOURCE], f[_TARGET]
            if isinstance(owner, str) and isinstance(unit, str) and unit != _ZERO_GUID:
                self._keep(self.by_summon, unit, owner)
            return
        named = owner_named(rec)
        if named is not None:
            self._keep(self.by_owner_slot, *named)

    def owner_of(self, guid: str) -> str | None:
        """The owner GUID (upper case) of a companion, or None."""
        return self._owner.get(guid.upper())

    def of(self, owner: str) -> set[str]:
        """Every unit known to belong to `owner` (upper case GUIDs)."""
        up = owner.upper()
        return {u for u, o in self._owner.items() if o == up}


class DamageSource(_Model):
    """One unit's damage in a total: you, or a companion of yours."""

    guid: str
    name: str | None
    you: bool
    amount: int
    share: float  # of the total, 0 to 1


class DamageDone(_Model):
    """The damage one player and their companions did (`damage_done`, and a
    summary's `damage`): the total, per source, and what other units did to
    the same targets, never added (trap 4)."""

    total: int = 0
    lines: int = 0
    by_source: tuple[DamageSource, ...] = ()
    targets: int = 0  # distinct units hit
    others_on_targets: int = 0  # other units' damage on those targets, left out
    others_lines: int = 0


class _Tally:
    """Damage by one player and their companions, while lines are fed."""

    def __init__(self, guid: str, companions: Companions) -> None:
        self.guid = guid.upper()
        self.companions = companions
        self.total = self.lines = 0
        self.by: dict[str, int] = {}
        self.names: dict[str, tuple[str, str | None]] = {}  # as written, unit name
        self.targets: set[str] = set()
        self.others: dict[str, int] = {}  # target -> other units' damage on it
        self.others_lines: dict[str, int] = {}

    def mine(self, guid: str) -> bool:
        up = guid.upper()
        return up == self.guid or self.companions.owner_of(up) == self.guid

    def feed(self, rec: Record) -> bool:
        """Count one damage line; True when it was the player's or a
        companion's."""
        amount = damage_amount(rec)
        f = rec.fields
        if amount is None or len(f) <= _TARGET:
            return False
        source, target = f[_SOURCE], f[_TARGET]
        if not isinstance(source, str) or not isinstance(target, str):
            return False
        tgt = target.upper()
        if not self.mine(source):
            if tgt in self.others or len(self.others) < MAX_COMPANIONS:
                self.others[tgt] = self.others.get(tgt, 0) + amount
                self.others_lines[tgt] = self.others_lines.get(tgt, 0) + 1
            return False
        if self.mine(target):  # your pet's hit on you, or yours on it: not damage done
            return False
        up = source.upper()
        self.total += amount
        self.lines += 1
        self.by[up] = self.by.get(up, 0) + amount
        if up not in self.names:
            name = f[_SOURCE_NAME]
            self.names[up] = (source, name.text if isinstance(name, Quoted) else None)
        if len(self.targets) < MAX_COMPANIONS:
            self.targets.add(tgt)
        return True

    def done(self) -> DamageDone:
        total = self.total
        sources = sorted(self.by.items(), key=lambda kv: (-kv[1], kv[0]))
        return DamageDone(
            total=total,
            lines=self.lines,
            by_source=tuple(
                DamageSource(
                    guid=self.names[g][0],
                    name=self.names[g][1],
                    you=g == self.guid,
                    amount=a,
                    share=round(a / total, 4) if total else 0.0,
                )
                for g, a in sources[:MAX_SPELLS]
            ),
            targets=len(self.targets),
            others_on_targets=sum(self.others.get(t, 0) for t in self.targets),
            others_lines=sum(self.others_lines.get(t, 0) for t in self.targets),
        )


def damage_done(entries: Iterable[combatlog.Entry | Skipped], guid: str) -> DamageDone:
    """The damage `guid` and its companions did over `entries` (a log's
    lines in order): the four traps' reader in one call. Companions are
    found over all of `entries` first, so a pet's damage written before the
    line that names its owner counts too (the summary, which reads one line
    at a time, counts a companion from that line on). Holds the records in
    memory: for a slice, not a whole raid night."""
    companions = Companions()
    records = [e for e in entries if isinstance(e, Record)]
    for rec in records:
        companions.see(rec)
    tally = _Tally(guid, companions)
    for rec in records:
        if rec.event in DAMAGE_EVENTS:
            tally.feed(rec)
    return tally.done()


# ─── segments ────────────────────────────────────────────────────────────────


def _flags(value: object) -> int | None:
    if isinstance(value, str) and _HEX.fullmatch(value):
        return int(value, 16)
    return None


def _is_player(flags: int | None) -> bool:
    return (
        flags is not None
        and flags & combatlog.AFFILIATION_MASK == combatlog.AFFILIATION_MINE
        and flags & combatlog.CONTROL_MASK == combatlog.CONTROL_PLAYER
        and flags & combatlog.TYPE_MASK == combatlog.TYPE_PLAYER
    )


class PracticeSegment(_Model):
    """One run of your activity: its number in the log (from 1), whose it
    is (the GUID and the unit name as written), its first and last active
    lines (1-based line numbers) and times (as written), its length in
    seconds, your casts, your and your companions' damage, and the names of
    up to `MAX_TARGET_NAMES` units it hit, in order of first hit."""

    index: int
    guid: str
    name: str | None
    first_line: int
    last_line: int
    start: str
    end: str
    seconds: float
    casts: int
    damage: int
    targets: tuple[str, ...] = ()


class SegmentScan(_Model):
    """The segments of a log (`find_segments`), oldest first, and counts:
    lines read, lines that would not tokenize, lines whose time could not be
    read, segments past `MAX_SEGMENTS`, and companions and GUIDs of yours
    past `MAX_COMPANIONS`."""

    segments: tuple[PracticeSegment, ...] = ()
    lines: int = 0
    unparsed: int = 0
    no_time: int = 0
    segments_left_out: int = 0
    companions_left_out: int = 0
    players_left_out: int = 0
    gap: float = DEFAULT_GAP_SECONDS
    since: int | None = None
    until: int | None = None


class _Open:
    def __init__(self, guid: str, name: str | None, line: int, ts: str, t: float) -> None:
        self.guid = guid
        self.name = name
        self.first_line = self.last_line = line
        self.start = self.end = ts
        self.t0 = self.t1 = t
        self.casts = 0
        self.damage = 0
        self.targets: dict[str, None] = {}


def _source_name(rec: Record) -> str | None:
    name = rec.fields[_SOURCE_NAME] if len(rec.fields) > _SOURCE_NAME else None
    return name.text if isinstance(name, Quoted) else None


def find_segments(
    entries: Iterable[combatlog.Entry | Skipped],
    gap: float = DEFAULT_GAP_SECONDS,
    guids: Iterable[str] | None = None,
    since: int | None = None,
    until: int | None = None,
) -> SegmentScan:
    """The segments of your activity in a log (`entries`: its lines in
    order, as `combatlog.read_log` yields them, with or without
    `events=PRACTICE_EVENTS`). Reads one line at a time. `guids`: read the
    activity of these units instead of the player's own (found by the
    flags); a test reads another player's in a real log this way.

    `since`, `until`: a window, in whole seconds since the epoch as
    `worldpvp.seconds_of` reads a line's time (the times `live` gives a
    match's start and end), both ends included. Only your activity inside
    it counts, and no pause ends a segment inside it (`gap` is not used): a
    battleground with its quiet stretches is one segment, unless a new log
    header or another of your characters splits it. Companions and your
    characters are still found on every line, so a pet summoned before the
    window counts inside it."""
    companions = Companions()
    fixed = guids is not None
    windowed = since is not None or until is not None
    # upper GUID -> as written, for the players whose activity counts
    players: dict[str, str] = {g.upper(): g for g in guids or ()}
    done: list[PracticeSegment] = []
    left_out = lines = unparsed = no_time = players_left_out = 0
    cur: _Open | None = None

    def close() -> None:
        nonlocal cur, left_out
        if cur is None:
            return
        if len(done) >= MAX_SEGMENTS:
            left_out += 1
        else:
            done.append(
                PracticeSegment(
                    index=len(done) + 1,
                    guid=cur.guid,
                    name=cur.name,
                    first_line=cur.first_line,
                    last_line=cur.last_line,
                    start=cur.start,
                    end=cur.end,
                    seconds=round(cur.t1 - cur.t0, 3),
                    casts=cur.casts,
                    damage=cur.damage,
                    targets=tuple(cur.targets),
                )
            )
        cur = None

    for line, entry in enumerate(entries, 1):
        lines += 1
        if isinstance(entry, Skipped):
            continue
        if isinstance(entry, Unparsed):
            unparsed += 1
            continue
        rec = entry
        if rec.event == _HEADER:
            close()
            continue
        companions.see(rec)
        f = rec.fields
        if len(f) <= _TARGET_NAME:
            continue
        source = f[_SOURCE]
        if not isinstance(source, str):
            continue
        if not fixed and source.upper() not in players and _is_player(_flags(f[_SOURCE_FLAGS])):
            if len(players) < MAX_COMPANIONS:
                players[source.upper()] = source
            else:
                players_left_out += 1
        who: str | None = None
        cast = rec.event == _CAST_SUCCESS
        amount: int | None = None
        if (cast or rec.event == _CAST_START) and source.upper() in players:
            who = source.upper()
        elif rec.event in DAMAGE_EVENTS:
            amount = damage_amount(rec)
            owner = source.upper() if source.upper() in players else companions.owner_of(source)
            target = f[_TARGET]
            hits_own = isinstance(target, str) and (
                target.upper() == owner or companions.owner_of(target) == owner
            )
            if amount is not None and owner in players and not hits_own:
                who = owner
        if who is None:
            continue
        if windowed:
            when = worldpvp.seconds_of(rec.timestamp)
            if when is None:
                no_time += 1
                continue
            if (since is not None and when < since) or (until is not None and when > until):
                continue
        t = moment(rec.timestamp)
        if t is None:
            no_time += 1
            continue
        paused = not windowed and t - cur.t1 > gap if cur is not None else False
        if cur is not None and (cur.guid.upper() != who or paused or t < cur.t1):
            close()
        if cur is None:
            name = _source_name(rec) if source.upper() == who else None
            cur = _Open(players[who], name, line, rec.timestamp, t)
        if cur.name is None and source.upper() == who:
            cur.name = _source_name(rec)
        cur.last_line, cur.end, cur.t1 = line, rec.timestamp, t
        if cast:
            cur.casts += 1
        elif amount is not None:
            cur.damage += amount
            target_name = f[_TARGET_NAME]
            if isinstance(target_name, Quoted) and len(cur.targets) < MAX_TARGET_NAMES:
                cur.targets.setdefault(target_name.text, None)
    close()
    return SegmentScan(
        segments=tuple(done),
        lines=lines,
        unparsed=unparsed,
        no_time=no_time,
        segments_left_out=left_out,
        companions_left_out=companions.left_out,
        players_left_out=players_left_out,
        gap=gap,
        since=since,
        until=until,
    )


# ─── the summary ─────────────────────────────────────────────────────────────


class SpellTiming(_Model):
    """A spell's global cooldown and cooldown, in milliseconds, from the
    build's `SpellCooldowns` row."""

    gcd_ms: int
    cooldown_ms: int


def timings_from_rows(rows: Iterable[Mapping[str, str]]) -> dict[int, SpellTiming]:
    """Spell id -> timing, from `SpellCooldowns` rows. A spell with several
    rows takes the one for difficulty 0, else its first. A row whose numbers
    do not read is skipped."""
    out: dict[int, SpellTiming] = {}
    base: set[int] = set()
    for row in rows:
        try:
            spell = int(row.get("SpellID") or "")
            gcd = int(row.get("StartRecoveryTime") or "0")
            cd = max(
                int(row.get("RecoveryTime") or "0"), int(row.get("CategoryRecoveryTime") or "0")
            )
            difficulty = int(row.get("DifficultyID") or "0")
        except ValueError:
            continue
        if spell <= 0 or gcd < 0 or cd < 0:
            continue
        if spell in base or (spell in out and difficulty != 0):
            continue
        out[spell] = SpellTiming(gcd_ms=gcd, cooldown_ms=cd)
        if difficulty == 0:
            base.add(spell)
    return out


class SpellUse(_Model):
    """Your casts of one spell in the segment: how many, per minute, the
    median time between two of them (None under two casts), its global
    cooldown in milliseconds (None when not known), and, for a spell with a
    cooldown longer than its global cooldown, the cooldown and its use."""

    spell_id: int
    spell_name: str
    casts: int
    per_minute: float
    median_gap: float | None = None
    gcd_ms: int | None = None
    cooldown_ms: int | None = None


class CooldownUse(_Model):
    """One spell with a cooldown: casts out of the most the segment allowed
    (its length over the cooldown, plus one), and its drift (M25-14).
    `ready_from`: the seconds into the segment the cooldown was ready, 0
    unless your last cast of it earlier in the log was less than its
    cooldown before the segment began (then it may be past the end);
    otherwise it is taken as ready when the segment began. `first_use`, the
    seconds from the segment's start to the first cast (None with none);
    `drift`, the mean seconds a cast came after the cooldown was ready again
    (None under two casts); `ready_unused`, the seconds in all it was ready
    and not used, from `ready_from`, the stretch after the last cast's
    cooldown ran out to the segment's end included, and
    `ready_unused_share`, that over the segment's length."""

    spell_id: int
    spell_name: str
    cooldown_ms: int
    casts: int
    possible: int
    share: float  # casts / possible, at most 1
    first_use: float | None = None
    drift: float | None = None
    ready_unused: float = 0.0
    ready_unused_share: float = 0.0
    ready_from: float = 0.0


class GcdUse(_Model):
    """How much of the segment you were casting or on the global cooldown
    (`busy_seconds`, `share`), the casts that started it, those with no
    global cooldown (`off_gcd`), those whose spell has no row in the table
    (`no_gcd_data`), the pauses longer than `PAUSE_SECONDS` and the longest,
    and whether every cast was assumed to start a 1.5 s global cooldown
    (`assumed`: the build's table is not cached)."""

    busy_seconds: float
    share: float
    on_gcd: int
    off_gcd: int
    no_gcd_data: int
    pauses: int
    longest_pause: float
    assumed: bool


class BuffUptime(_Model):
    """One buff on you: the seconds it was up in the segment and the share
    of the segment, and whether it was on you before the log began."""

    spell_id: int
    spell_name: str
    seconds: float
    share: float
    on_before_log: bool = False


class TimelineCast(_Model):
    """One cast on a segment's timeline (M25-14), in seconds from the
    segment's start: when it succeeded (`at`), and the stretch it kept you
    busy, casting and then on the global cooldown (`start` to `end`, cut to
    the segment; equal for a cast with no global cooldown). `no_row`: the
    spell has no row in the spell table, so the time it took (an auto-repeat
    shot, a wand) is not known and counted as none; a channelled spell is
    counted for its global cooldown only."""

    spell_id: int
    spell_name: str
    at: float
    start: float
    end: float
    no_row: bool = False


class TimelineFail(_Model):
    """A cast of yours the log shows failing (`SPELL_CAST_FAILED`), in
    seconds from the segment's start: `at` the failure line, `start` the
    cast's start when it was being cast (busy from then to `at`), else
    equal to `at`, and the reason as the client wrote it ("Interrupted",
    "Can't do that while stunned", "Out of range")."""

    spell_id: int
    spell_name: str
    at: float
    start: float
    reason: str | None = None


class IdleStretch(_Model):
    """A stretch of a segment off the global cooldown and not casting, long
    enough for at least one global cooldown (`IDLE_GCD_SECONDS`): from
    `start` to `end` seconds into the segment, how many whole global
    cooldowns fit in it (`gcds`), and the spells cast just before and just
    after it (None at the segment's start or end). What the log shows inside
    it, so the player can tell lost time from time they could not act:
    `failed`, the reasons of casts that failed in it ("Can't do that while
    stunned"; the first `MAX_IDLE_NOTES`, `failed_count` all of them);
    `debuffs`, debuffs put on you in it (likewise, `debuffs_count`); `died`,
    you died in it; `casts_inside`, casts of yours in it that took no time
    as read (no row in the table, or no global cooldown); `after_no_row`,
    the cast just before it has no row in the table, so how long it really
    kept you busy (a wand or auto-repeat shot) is not known; a channelled
    spell is counted for its global cooldown only."""

    start: float
    end: float
    seconds: float
    gcds: int
    after: str | None = None
    before: str | None = None
    failed: tuple[str, ...] = ()
    failed_count: int = 0
    debuffs: tuple[str, ...] = ()
    debuffs_count: int = 0
    died: bool = False
    casts_inside: int = 0
    after_no_row: bool = False


class Timeline(_Model):
    """A segment as a strip (M25-14): its true length in seconds (`seconds`,
    which may be 0), each cast kept, and each idle stretch of a global
    cooldown or more; `idle_gcds` sums their `gcds`, `idle_seconds` their
    length, and `short_idle_seconds` is the idle time in stretches shorter
    than one global cooldown, left off the strip. `fails`: your casts that
    failed; one that was being cast counts as busy from its start to its
    failure."""

    seconds: float
    casts: tuple[TimelineCast, ...] = ()
    fails: tuple[TimelineFail, ...] = ()
    idle: tuple[IdleStretch, ...] = ()
    idle_gcds: int = 0
    idle_seconds: float = 0.0
    short_idle_seconds: float = 0.0


class PracticeSummary(_Model):
    """One segment, summarized (`summarize`), with its timeline (M25-14),
    and the game version the log's header before it names (`log_patch`,
    the patch only, as the client writes it)."""

    segment: PracticeSegment
    seconds: float  # the length the rates use: the segment's, at least 1 s
    casts: int
    spells: tuple[SpellUse, ...]
    gcd: GcdUse
    cooldowns: tuple[CooldownUse, ...]
    buffs: tuple[BuffUptime, ...]
    damage: DamageDone
    dps: float
    timings: Literal["table", "assumed"]
    spells_left_out: int = 0
    casts_left_out: int = 0  # casts past MAX_SEGMENT_CASTS, not kept
    no_time: int = 0
    timeline: Timeline | None = None
    log_patch: str | None = None  # BUILD_VERSION of the log header before the segment
    # M25-48: your debuffs on other units, each the share of the segment at
    # least one unit had it (`on_before_log`: on a unit when logging began).
    debuffs: tuple[BuffUptime, ...] = ()


def _union(intervals: list[tuple[float, float]], lo: float, hi: float) -> list[tuple[float, float]]:
    """The intervals clipped to [lo, hi] and merged, in order."""
    out: list[tuple[float, float]] = []
    for a, b in sorted((max(a, lo), min(b, hi)) for a, b in intervals):
        if b <= a:
            continue
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


class _Aura:
    def __init__(self, name: str) -> None:
        self.name = name
        self.known = False  # a line of it was seen since the log header
        self.since: float | None = None
        self.up = 0.0
        self.before = False


class _Casts:
    """Your casts while lines are fed: per spell, the global cooldown and the
    time each cast kept you busy. One cast start is pending at a time: you
    cast one spell at a time."""

    def __init__(self, timings: Mapping[int, SpellTiming] | None) -> None:
        self.timings = timings
        self.times: dict[tuple[int, str], list[float]] = {}
        self.elsewhere: dict[tuple[int, str], None] = {}
        self.busy: list[tuple[float, float]] = []
        self.on_gcd = self.off_gcd = self.no_data = self.left_out = self.casts_left_out = 0
        self.kept = 0
        self.pending: tuple[int, float] | None = None  # the latest cast start: spell, time
        # Each cast kept, in order: success time, busy start and end, spell,
        # and whether the spell has no row in the table.
        self.order: list[tuple[float, float, float, int, str, bool]] = []
        # Each failure kept, in order: time, cast start, spell, reason.
        self.fails: list[tuple[float, float, int, str, str | None]] = []
        # The latest cast of each spell before the segment (C1).
        self.before: dict[int, float] = {}
        # A failure of the spell being cast, held until what follows says
        # whether it ended the cast (no success of it follows) or was the
        # key pressed again mid-cast (its success follows): time, spell,
        # name, reason, inside the segment.
        self.held: tuple[float, int, str, str | None, bool] | None = None

    def start(self, spell: int, t: float) -> None:
        self.settle()
        self.pending = (spell, t)

    def _fail(
        self, t: float, start: float, spell: int, name: str, reason: str | None, keep: bool
    ) -> None:
        if not keep:
            return
        if t > start:
            self.busy.append((start, t))
        if len(self.fails) < MAX_SEGMENT_CASTS:
            self.fails.append((t, start, spell, name, reason))

    def failed(self, spell: int, name: str, t: float, reason: str | None, keep: bool) -> None:
        """A failure line (D1). Of the spell being cast, it is held: when
        no success of that cast follows, it ended the cast, busy from the
        cast's start to here (`settle`); when one follows, it was the key
        pressed again mid-cast and the cast runs on. Any other failure
        took no time. `keep`: inside the segment."""
        pending = self.pending
        if pending is not None and pending[0] == spell and 0 < t - pending[1] <= _LONGEST_CAST:
            if self.held is not None:  # an earlier press of it was a re-press
                held_t, h_spell, h_name, h_reason, h_keep = self.held
                self._fail(held_t, held_t, h_spell, h_name, h_reason, h_keep)
            self.held = (t, spell, name, reason, keep)
            return
        # Another key pressed mid-cast took no time and ends nothing: a held
        # failure waits on for a start, a header, a success or the end.
        self._fail(t, t, spell, name, reason, keep)

    def settle(self) -> None:
        """A held failure that no success of its cast followed ended the
        cast: busy from the cast's start to the failure."""
        if self.held is None:
            return
        t, spell, name, reason, keep = self.held
        self.held = None
        start = self.pending[1] if self.pending is not None and self.pending[0] == spell else t
        if self.pending is not None and self.pending[0] == spell:
            self.pending = None
        self._fail(t, start, spell, name, reason, keep)

    def _repressed(self, spell: int) -> None:
        """A success of the cast a held failure belongs to: the failure was a
        re-press, which took no time."""
        if self.held is not None and self.held[1] == spell:
            t, h_spell, name, reason, keep = self.held
            self.held = None
            self._fail(t, t, h_spell, name, reason, keep)
        else:
            self.settle()

    def _began(self, spell: int) -> float | None:
        if self.pending is None or self.pending[0] != spell:
            return None
        began = self.pending[1]
        self.pending = None
        return began

    def gcd(self, spell: int) -> float:
        if self.timings is None:
            self.on_gcd += 1
            return ASSUMED_GCD_MS / 1000
        timing = self.timings.get(spell)
        if timing is None:
            self.no_data += 1
            return 0.0
        if timing.gcd_ms > 0:
            self.on_gcd += 1
        else:
            self.off_gcd += 1
        return timing.gcd_ms / 1000

    def success(self, key: tuple[int, str], t: float) -> None:
        self._repressed(key[0])
        began = self._began(key[0])
        if self.kept >= MAX_SEGMENT_CASTS:
            self.casts_left_out += 1
            return
        if key not in self.times and len(self.times) >= MAX_SPELLS:
            self.left_out += 1
            return
        self.kept += 1
        self.times.setdefault(key, []).append(t)
        cast_time = t - began if began is not None and 0 < t - began <= _LONGEST_CAST else 0.0
        start = t - cast_time
        no_row = self.timings is not None and key[0] not in self.timings
        end = max(t, start + self.gcd(key[0]))
        if end > start:
            self.busy.append((start, end))
        self.order.append((t, start, end, key[0], key[1], no_row))

    def seen_elsewhere(self, key: tuple[int, str]) -> None:
        self._repressed(key[0])
        self._began(key[0])
        if key not in self.times and len(self.elsewhere) < MAX_SPELLS:
            self.elsewhere.setdefault(key, None)


_AuraLine = Literal["applied", "still_on", "removed"]


class _Buffs:
    """The buffs on you while lines are fed, and how long each was up
    between `t0` and `t1`. Fed past `t1` too, up to the next log header, so
    a buff removed after the segment, or one only refreshed, counts."""

    def __init__(self, t0: float, t1: float) -> None:
        self.t0, self.t1 = t0, t1
        self.auras: dict[int, _Aura] = {}
        self.log_start: float | None = None
        self.left_out = 0

    def restart(self) -> None:
        """A new log header: what was on before it is not known."""
        for aura in self.auras.values():
            aura.since = None
            aura.known = False
        self.log_start = None

    def add(self, aura: _Aura, a: float, b: float) -> None:
        lo, hi = max(a, self.t0), min(b, self.t1)
        if hi > lo:
            aura.up += hi - lo

    def feed(self, spell: int, name: str, line: _AuraLine, t: float) -> None:
        aura = self.auras.get(spell)
        if aura is None:
            if len(self.auras) >= MAX_SPELLS:
                self.left_out += 1
                return
            aura = self.auras[spell] = _Aura(name)
        carried = not aura.known and line != "applied"
        aura.known = True
        if carried:
            # Refreshed, dosed or removed with no applied line since the log
            # header: it was on you when logging began.
            aura.before = True
            since = self.log_start if self.log_start is not None else t
            if line == "removed":
                self.add(aura, since, t)
            else:
                aura.since = since
            return
        if line != "removed":
            if aura.since is None:
                aura.since = t
            return
        if aura.since is not None:
            self.add(aura, aura.since, t)
        aura.since = None

    def done(self) -> tuple[BuffUptime, ...]:
        length = self.t1 - self.t0
        for aura in self.auras.values():
            if aura.since is not None:
                self.add(aura, aura.since, self.t1)
                aura.since = None
        return tuple(
            sorted(
                (
                    BuffUptime(
                        spell_id=sid,
                        spell_name=a.name,
                        seconds=round(a.up, 3),
                        share=round(min(1.0, a.up / length), 4) if length > 0 else 0.0,
                        on_before_log=a.before,
                    )
                    for sid, a in self.auras.items()
                    if a.up > 0
                ),
                key=lambda b: (-b.seconds, b.spell_id),
            )
        )


class _Debuff:
    def __init__(self, spell: int, name: str) -> None:
        self.spell = spell  # the first spell id seen for this name
        self.name = name
        self.on: dict[tuple[str, int], None] = {}  # (unit, spell id) it is on now
        self.since: float | None = None  # when it went on its first unit
        self.spans: list[list[float]] = []  # covered stretches, cut to the segment
        self.folded = 0.0  # seconds of spans folded away past the bound
        self.before = False


class _Debuffs:
    """Your debuffs on other units while lines are fed (M25-48): per spell
    name, the time at least one unit had it between `t0` and `t1`; ranks of
    one name (several spell ids) are one debuff, so two ranks on two units
    at once count once. A unit's death
    takes its debuffs off. Fed past `t1` too, up to the next log header, as
    `_Buffs` is. A debuff first seen refreshed, dosed or removed on a unit,
    with no applied line since the log header, was on that unit when logging
    began. At most `MAX_SPELLS` names and `MAX_COMPANIONS` spell and unit
    pairs are followed, and `MAX_SEGMENT_CASTS` stretches kept per name."""

    def __init__(self, t0: float, t1: float) -> None:
        self.t0, self.t1 = t0, t1
        self.debuffs: dict[str, _Debuff] = {}
        self.known: dict[tuple[int, str], None] = {}
        self.by_unit: dict[str, dict[tuple[str, int], None]] = {}
        self.log_start: float | None = None
        self.left_out = 0

    def restart(self) -> None:
        """A new log header: what was on before it is not known."""
        for debuff in self.debuffs.values():
            debuff.on.clear()
            debuff.since = None
        self.known.clear()
        self.by_unit.clear()
        self.log_start = None

    def _span(self, debuff: _Debuff, a: float, b: float) -> None:
        lo, hi = max(a, self.t0), min(b, self.t1)
        if hi <= lo:
            return
        spans = debuff.spans
        if spans and lo <= spans[-1][1] + _EPSILON:
            spans[-1][1] = max(spans[-1][1], hi)
            return
        if len(spans) >= MAX_SEGMENT_CASTS:
            debuff.folded += sum(s[1] - s[0] for s in spans)
            spans.clear()
        spans.append([lo, hi])

    def _off(self, debuff: _Debuff, holder: tuple[str, int], t: float) -> None:
        if holder not in debuff.on:
            return
        del debuff.on[holder]
        if not debuff.on and debuff.since is not None:
            self._span(debuff, debuff.since, t)
            debuff.since = None

    def feed(self, spell: int, name: str, unit: str, line: _AuraLine, t: float) -> None:
        debuff = self.debuffs.get(name)
        if debuff is None:
            if len(self.debuffs) >= MAX_SPELLS:
                self.left_out += 1
                return
            debuff = self.debuffs[name] = _Debuff(spell, name)
        key = (spell, unit)
        holder = (unit, spell)
        if key not in self.known:
            if len(self.known) >= MAX_COMPANIONS:
                self.left_out += 1
                return
            self.known[key] = None
            if line != "applied":
                # On this unit since logging began: everything kept from
                # then on is inside that one stretch.
                debuff.before = True
                start = self.log_start if self.log_start is not None else t
                while debuff.spans and debuff.spans[-1][0] >= max(start, self.t0) - _EPSILON:
                    debuff.spans.pop()
                if debuff.on and debuff.since is not None:
                    debuff.since = min(debuff.since, start)
                elif line == "removed":
                    self._span(debuff, start, t)
                    return
                else:
                    debuff.since = start
                debuff.on[holder] = None
                self.by_unit.setdefault(unit, {})[(name, spell)] = None
                if line == "removed":
                    self._off(debuff, holder, t)
                return
        if line == "removed":
            self._off(debuff, holder, t)
            return
        if holder not in debuff.on:
            if not debuff.on:
                debuff.since = t
            debuff.on[holder] = None
            self.by_unit.setdefault(unit, {})[(name, spell)] = None

    def died(self, unit: str, t: float) -> None:
        """`unit` died: its debuffs are off."""
        for name, spell in self.by_unit.pop(unit, {}):
            self._off(self.debuffs[name], (unit, spell), t)

    def done(self) -> tuple[BuffUptime, ...]:
        length = self.t1 - self.t0
        out: list[BuffUptime] = []
        for debuff in self.debuffs.values():
            if debuff.since is not None:
                self._span(debuff, debuff.since, self.t1)
                debuff.since = None
            up = debuff.folded + sum(s[1] - s[0] for s in debuff.spans)
            if up <= 0:
                continue
            out.append(
                BuffUptime(
                    spell_id=debuff.spell,
                    spell_name=debuff.name,
                    seconds=round(up, 3),
                    share=round(min(1.0, up / length), 4) if length > 0 else 0.0,
                    on_before_log=debuff.before,
                )
            )
        return tuple(sorted(out, key=lambda b: (-b.seconds, b.spell_id)))


def _aura_state(event: str) -> _AuraLine:
    if event == _AURA_OFF:
        return "removed"
    return "applied" if event == _AURA_APPLIED else "still_on"


def _spell(rec: Record) -> tuple[int, str] | None:
    f = rec.fields
    if len(f) <= _SPELL_NAME:
        return None
    sid, name = f[_SPELL_ID], f[_SPELL_NAME]
    if not isinstance(sid, str) or not _SPELL.fullmatch(sid) or not isinstance(name, Quoted):
        return None
    return int(sid), name.text


def _gcd_use(casts: _Casts, t0: float, t1: float, rate: float) -> GcdUse:
    merged = _union(casts.busy, t0, t1)
    busy = sum(b - a for a, b in merged)
    idle = [b - a for a, b in _idle(merged, t0, t1)]
    return GcdUse(
        busy_seconds=round(busy, 3),
        share=round(min(1.0, busy / rate), 4),
        on_gcd=casts.on_gcd,
        off_gcd=casts.off_gcd,
        no_gcd_data=casts.no_data,
        pauses=sum(1 for g in idle if g > PAUSE_SECONDS),
        longest_pause=round(max(idle, default=0.0), 3),
        assumed=casts.timings is None,
    )


def _idle(merged: list[tuple[float, float]], t0: float, t1: float) -> list[tuple[float, float]]:
    """The stretches of [t0, t1] outside `merged` (from `_union`), in order,
    empty ones included (where a busy stretch touches an end or another)."""
    edges = [t0, *(x for ab in merged for x in ab), t1]
    return [(edges[i], edges[i + 1]) for i in range(0, len(edges) - 1, 2)]


class _Inside:
    """What the log shows in the segment besides casts, for the idle
    stretches: debuffs put on you, each from its applied line to its
    removed line (`inf` while no removal is read), and your deaths."""

    def __init__(self) -> None:
        self.applied: list[float] = []
        self.removed: list[float] = []
        self.names: list[str] = []
        # (source GUID, spell id) -> index of its open debuff: the same
        # debuff from two units is two debuffs, each closed by its own
        # removed line (round 3).
        self.open: dict[tuple[str, int], int] = {}
        self.deaths: list[float] = []

    def debuff(self, t: float, spell: int, name: str, source: str = "") -> None:
        key = (source.upper(), spell)
        earlier = self.open.get(key)
        if earlier is not None:  # applied again with no removal read: the first ended here
            self.removed[earlier] = t
        if len(self.names) < MAX_SEGMENT_CASTS:
            self.open[key] = len(self.names)
            self.applied.append(t)
            self.removed.append(math.inf)
            self.names.append(name)
        else:
            self.open.pop(key, None)

    def debuff_off(self, t: float, spell: int, source: str = "") -> None:
        at = self.open.pop((source.upper(), spell), None)
        if at is not None:
            self.removed[at] = t

    def died(self, t: float) -> None:
        if len(self.deaths) < MAX_SEGMENT_CASTS:
            self.deaths.append(t)


def _between(times: list[float], lo: float, hi: float) -> tuple[int, int]:
    """The index range of sorted `times` inside [lo, hi]."""
    return bisect.bisect_left(times, lo - _EPSILON), bisect.bisect_right(times, hi + _EPSILON)


def _timeline(casts: _Casts, inside: _Inside, t0: float, t1: float) -> Timeline:
    """The strip: each cast, each failure, and each idle stretch of a global
    cooldown or more with what the log shows in it. Neighbours and contents
    are found by bisection over lists sorted once, so the cost grows as
    n log n with the casts kept (S1)."""
    merged = _union(casts.busy, t0, t1)

    def rel(x: float) -> float:
        return round(min(max(x, t0), t1) - t0, 3)

    order = sorted(casts.order, key=lambda c: c[0])
    kept = [
        TimelineCast(
            spell_id=sid,
            spell_name=name,
            at=round(t - t0, 3),
            start=rel(a),
            end=rel(b),
            no_row=no_row,
        )
        for t, a, b, sid, name, no_row in order
    ]
    fails = sorted(casts.fails, key=lambda f: f[0])
    at_times = [c[0] for c in order]
    starts = [c[1] for c in order]
    # The first cast whose busy stretch starts at or after a time: starts
    # are not sorted when a cast time runs over a quicker cast, so a
    # suffix minimum of each start's index finds the first in log order.
    by_start = sorted(range(len(order)), key=lambda i: starts[i])
    sorted_starts = [starts[i] for i in by_start]
    first_after = [0] * (len(by_start) + 1)
    first_after[len(by_start)] = len(order)
    for j in range(len(by_start) - 1, -1, -1):
        first_after[j] = min(by_start[j], first_after[j + 1])
    fail_times = [f[0] for f in fails]
    # Debuffs by when they were applied. A sweep over the stretches, in
    # order, keeps the ones on you, updated as it goes (round 3): each is
    # added once when its application is passed and dropped once when its
    # removal is, a count kept alongside; a heap of their places in
    # application order gives the first names, its removed entries dropped
    # lazily. Each stretch reads at most `MAX_IDLE_NOTES` of them.
    by_applied = sorted(range(len(inside.names)), key=lambda k: inside.applied[k])
    debuff_times = [inside.applied[k] for k in by_applied]
    debuff_names = [inside.names[k] for k in by_applied]
    debuff_off = [inside.removed[k] for k in by_applied]
    on_now: list[int] = []  # places (in `by_applied` order) maybe on
    ending: list[tuple[float, int]] = []  # (removed, place) of those on
    gone = [False] * len(by_applied)
    on_count = 0
    swept = 0
    deaths = sorted(inside.deaths)
    idle: list[IdleStretch] = []
    short = 0.0
    for a, b in _idle(merged, t0, t1):
        length = b - a
        gcds = int(length // IDLE_GCD_SECONDS)
        if gcds < 1:
            short += max(0.0, length)
            continue
        i = bisect.bisect_right(at_times, a + _EPSILON) - 1
        j = first_after[bisect.bisect_left(sorted_starts, b - _EPSILON)]
        lo, hi = _between(at_times, a, b)
        inside_casts = sum(1 for k in range(lo, hi) if a + _EPSILON < at_times[k] < b - _EPSILON)
        f_lo, f_hi = _between(fail_times, a, b)
        reasons = [fails[k][4] or "no reason written" for k in range(f_lo, f_hi)]
        # On you when the stretch began: applied before it, not removed
        # before it (a stun that began during the busy run before it).
        while swept < len(by_applied) and debuff_times[swept] < a - _EPSILON:
            heapq.heappush(on_now, swept)
            heapq.heappush(ending, (debuff_off[swept], swept))
            on_count += 1
            swept += 1
        while ending and ending[0][0] < a - _EPSILON:
            _, place = heapq.heappop(ending)
            gone[place] = True
            on_count -= 1
        first: list[int] = []
        while on_now and len(first) < MAX_IDLE_NOTES:
            place = heapq.heappop(on_now)
            if not gone[place]:
                first.append(place)
        for place in first:
            heapq.heappush(on_now, place)
        d_lo, d_hi = _between(debuff_times, a, b)
        news = range(d_lo, min(d_hi, d_lo + MAX_IDLE_NOTES))
        debuffs = [debuff_names[k] for k in (*first, *news)]
        debuff_count = on_count + (d_hi - d_lo)
        # A death after the cast before the stretch succeeded counts too: it
        # may fall in the busy run the cast's global cooldown made.
        since = min(a, order[i][0]) if i >= 0 else a
        x_lo, x_hi = _between(deaths, since, b)
        died = x_hi > x_lo
        idle.append(
            IdleStretch(
                start=round(a - t0, 3),
                end=round(b - t0, 3),
                seconds=round(length, 3),
                gcds=gcds,
                after=order[i][4] if i >= 0 else None,
                before=order[j][4] if j < len(order) else None,
                failed=tuple(dict.fromkeys(reasons))[:MAX_IDLE_NOTES],
                failed_count=len(reasons),
                debuffs=tuple(dict.fromkeys(debuffs))[:MAX_IDLE_NOTES],
                debuffs_count=debuff_count,
                died=died,
                casts_inside=inside_casts,
                after_no_row=order[i][5] if i >= 0 else False,
            )
        )
    return Timeline(
        seconds=round(t1 - t0, 3),
        casts=tuple(kept),
        fails=tuple(
            TimelineFail(spell_id=sid, spell_name=name, at=rel(t), start=rel(began), reason=reason)
            for t, began, sid, name, reason in fails
        ),
        idle=tuple(idle),
        idle_gcds=sum(x.gcds for x in idle),
        idle_seconds=round(sum(x.seconds for x in idle), 3),
        short_idle_seconds=round(short, 3),
    )


def _drift(
    times: list[float], cooldown: float, t0: float, t1: float, ready: float
) -> tuple[float | None, float]:
    """(mean drift, seconds ready and unused) of one cooldown's casts in
    [t0, t1], ready from `ready` (t0, or when an earlier cast's cooldown
    ran out)."""
    unused = 0.0
    drifts: list[float] = []
    for i, t in enumerate(times):
        late = max(0.0, t - ready)
        unused += late
        if i:
            drifts.append(late)
        ready = t + cooldown
    if ready < t1:
        unused += t1 - ready
    mean = round(statistics.fmean(drifts), 3) if drifts else None
    return mean, round(min(unused, max(0.0, t1 - t0)), 3)


def _spell_uses(
    casts: _Casts, t0: float, t1: float, rate: float
) -> tuple[list[SpellUse], list[CooldownUse]]:
    length = t1 - t0
    timings = casts.timings
    spells: list[SpellUse] = []
    cooldowns: list[CooldownUse] = []
    for sid, name in [*casts.times, *(k for k in casts.elsewhere if k not in casts.times)]:
        times = casts.times.get((sid, name), [])
        timing = timings.get(sid) if timings is not None else None
        cooldown = (
            timing.cooldown_ms
            if timing is not None and timing.cooldown_ms > timing.gcd_ms
            else None
        )
        if times:
            gaps = [b - a for a, b in itertools.pairwise(times)]
            gcd_ms = timing.gcd_ms if timing is not None else None
            spells.append(
                SpellUse(
                    spell_id=sid,
                    spell_name=name,
                    casts=len(times),
                    per_minute=round(len(times) * 60 / rate, 2),
                    median_gap=round(statistics.median(gaps), 3) if gaps else None,
                    gcd_ms=ASSUMED_GCD_MS if timings is None else gcd_ms,
                    cooldown_ms=cooldown,
                )
            )
        if cooldown is not None:
            possible = int(length * 1000 // cooldown) + 1
            earlier = casts.before.get(sid)
            ready = max(t0, earlier + cooldown / 1000) if earlier is not None else t0
            drift, unused = _drift(times, cooldown / 1000, t0, t1, ready)
            cooldowns.append(
                CooldownUse(
                    spell_id=sid,
                    spell_name=name,
                    cooldown_ms=cooldown,
                    casts=len(times),
                    possible=possible,
                    share=round(min(1.0, len(times) / possible), 4),
                    first_use=round(times[0] - t0, 3) if times else None,
                    drift=drift,
                    ready_unused=unused,
                    ready_unused_share=round(min(1.0, unused / length), 4) if length > 0 else 0.0,
                    ready_from=round(ready - t0, 3),
                )
            )
    spells.sort(key=lambda s: (-s.casts, s.spell_id, s.spell_name))
    cooldowns.sort(key=lambda c: (c.share, c.spell_id))
    return spells, cooldowns


def summarize(
    entries: Iterable[combatlog.Entry | Skipped],
    segment: PracticeSegment,
    timings: Mapping[int, SpellTiming] | None = None,
) -> PracticeSummary:
    """The summary of `segment` (from `find_segments` on the same log),
    reading `entries` (the whole log again, in order, with or without
    `events=PRACTICE_EVENTS`) one line at a time. `timings`: spell id ->
    timing from the build's `SpellCooldowns` (`timings_from_rows`), or None
    when it is not cached: every cast then starts a 1.5 s global cooldown
    and no cooldown use is given."""
    guid = segment.guid.upper()
    t0 = moment(segment.start)
    t1 = moment(segment.end)
    if t0 is None or t1 is None or t1 < t0:
        raise ValueError("the segment's start and end are not times of one log")
    companions = Companions()
    tally = _Tally(guid, companions)
    casts = _Casts(timings)
    buffs = _Buffs(t0, t1)
    debuffs = _Debuffs(t0, t1)
    seen = _Inside()
    patch: str | None = None
    no_time = 0
    buffs_open = True  # past the segment, buffs are read up to the next header
    for line, entry in enumerate(entries, 1):
        if not isinstance(entry, Record):
            continue
        rec = entry
        inside = segment.first_line <= line <= segment.last_line
        after = line > segment.last_line
        if rec.event == _HEADER:
            if after:
                buffs_open = False
            else:
                buffs.restart()
                debuffs.restart()
                casts.settle()
                casts.pending = None
                patch = _patch(rec) or patch
            continue
        f = rec.fields
        if len(f) <= _TARGET_NAME:
            continue
        source, target = f[_SOURCE], f[_TARGET]
        mine = isinstance(source, str) and source.upper() == guid
        aura_line = rec.event in _AURA_ON or rec.event == _AURA_OFF
        if after and not (aura_line and buffs_open):
            spell = _spell(rec) if mine and rec.event == _CAST_SUCCESS else None
            if spell is not None:
                casts.seen_elsewhere(spell)
            continue
        if not after:
            companions.see(rec)
        t = moment(rec.timestamp)
        if t is None:
            no_time += 1 if inside else 0
            continue
        if buffs.log_start is None:
            buffs.log_start = t
        if debuffs.log_start is None:
            debuffs.log_start = t
        if rec.event in DAMAGE_EVENTS:
            if inside:
                tally.feed(rec)
            continue
        on_me = isinstance(target, str) and target.upper() == guid
        if rec.event == _DIED:
            if inside and on_me:
                seen.died(t)
            elif isinstance(target, str) and not on_me:
                debuffs.died(target.upper(), t)
            continue
        spell = _spell(rec)
        if spell is None:
            continue
        if aura_line:
            kind = f[_AURA_TYPE] if len(f) > _AURA_TYPE else None
            if on_me and kind == "DEBUFF":
                from_unit = source if isinstance(source, str) else ""
                if inside and rec.event == _AURA_APPLIED:
                    seen.debuff(t, spell[0], spell[1], from_unit)
                elif rec.event == _AURA_OFF:
                    seen.debuff_off(t, spell[0], from_unit)
            if on_me and kind == "BUFF":
                buffs.feed(spell[0], spell[1], _aura_state(rec.event), t)
            elif mine and not on_me and kind == "DEBUFF" and isinstance(target, str):
                debuffs.feed(spell[0], spell[1], target.upper(), _aura_state(rec.event), t)
        elif not mine:
            continue
        elif rec.event == _CAST_START:
            casts.start(spell[0], t)
        elif rec.event == _CAST_FAILED:
            why = f[_FAIL_REASON] if len(f) > _FAIL_REASON else None
            reason = why.text if isinstance(why, Quoted) else None
            casts.failed(spell[0], spell[1], t, reason, inside)
        elif rec.event == _CAST_SUCCESS:
            if inside:
                casts.success(spell, t)
            else:
                if line < segment.first_line:
                    casts.before[spell[0]] = t
                casts.seen_elsewhere(spell)
    casts.settle()
    length = t1 - t0
    rate = max(length, 1.0)
    spells, cooldowns = _spell_uses(casts, t0, t1, rate)
    damage = tally.done()
    return PracticeSummary(
        segment=segment,
        seconds=round(rate, 3),
        casts=sum(len(v) for v in casts.times.values()),
        spells=tuple(spells),
        gcd=_gcd_use(casts, t0, t1, rate),
        cooldowns=tuple(cooldowns),
        buffs=buffs.done(),
        debuffs=debuffs.done(),
        damage=damage,
        dps=round(damage.total / rate, 1),
        timings="assumed" if timings is None else "table",
        spells_left_out=casts.left_out + buffs.left_out + debuffs.left_out,
        casts_left_out=casts.casts_left_out,
        no_time=no_time,
        timeline=_timeline(casts, seen, t0, t1),
        log_patch=patch,
    )


def _patch(rec: Record) -> str | None:
    """The `BUILD_VERSION` a log header names (the patch, such as 1.60.1)."""
    f = rec.fields
    for i in range(len(f) - 1):
        value = f[i + 1]
        if f[i] == "BUILD_VERSION" and isinstance(value, str):
            return value
    return None


# ─── comparing two segments (M25-14) ─────────────────────────────────────────

MARK_SHARE = 0.05
"""A share (global-cooldown busy, buff uptime, cooldown use) that moved by
at least this much, five points, is marked."""
MARK_RATE = 0.1
"""A rate (casts a minute, damage a second) that moved by at least this
share of the base is marked ..."""
MARK_RATE_FLOOR = 0.5
"""... and by at least this much in its own unit."""
MARK_SECONDS = 1.0
"""Seconds (cooldown drift, time a cooldown sat ready, the longest pause,
idle time) that moved by at least this much are marked."""
MARK_COUNT = 1
"""A count (pauses, idle global cooldowns) that moved by at least this
much is marked."""

_Kind = Literal["share", "rate", "seconds", "count"]


class Compared(_Model):
    """One number in two segments: the one compared against (`base`), the
    other (`attempt`), `change` (attempt minus base; None when either is not
    known), and `marked`, when the change is large enough to look at (see
    `MARK_SHARE` and its neighbours) or the number is known on one side
    only."""

    kind: _Kind
    base: float | None
    attempt: float | None
    change: float | None
    marked: bool


def _compared(base: float | None, attempt: float | None, kind: _Kind) -> Compared:
    if base is None or attempt is None:
        return Compared(kind=kind, base=base, attempt=attempt, change=None, marked=base != attempt)
    change = attempt - base
    size = abs(change)
    if kind == "share":
        marked = size >= MARK_SHARE - _EPSILON
    elif kind == "rate":
        marked = size >= MARK_RATE_FLOOR - _EPSILON and size >= (MARK_RATE * abs(base) - _EPSILON)
    elif kind == "seconds":
        marked = size >= MARK_SECONDS - _EPSILON
    else:
        marked = size >= MARK_COUNT
    return Compared(kind=kind, base=base, attempt=attempt, change=round(change, 4), marked=marked)


class SpellCompared(_Model):
    """One spell's casts in both segments, by name, and its casts a minute
    compared: segments of different lengths compare by the rate. Ranks of a
    spell (one name, several spell ids, `spell_ids`) count as one."""

    spell_ids: tuple[int, ...]
    spell_name: str
    base_casts: int
    attempt_casts: int
    per_minute: Compared


class CooldownCompared(_Model):
    """One spell with a cooldown in both segments, by name: its casts on
    each side, its use (casts out of at most possible), and, when either
    side cast it, its drift and its time ready and unused as a share of
    each segment (both None when neither side cast it: a cooldown never
    used says nothing about lateness). Of several ranks in one segment, the
    most cast one is compared."""

    spell_ids: tuple[int, ...]
    spell_name: str
    cooldown_ms: int
    base_casts: int | None
    attempt_casts: int | None
    use: Compared
    drift: Compared | None = None
    ready_unused: Compared | None = None


class BuffCompared(_Model):
    """One buff's uptime share in both segments, by name (0 where it was not
    up; ranks added, at most 1). `on_before_log`: on either side it was on
    you when logging began, so its uptime counts from the segment's start."""

    spell_ids: tuple[int, ...]
    spell_name: str
    uptime: Compared
    on_before_log: bool = False


class PracticeComparison(_Model):
    """Two segments side by side (`compare`): the length, damage a second,
    global-cooldown busy share, pauses over `PAUSE_SECONDS` a minute, the
    longest pause, the share of the segment idle for a global cooldown or
    more, the casts of spells with no row in the spell table on each side
    (`no_gcd_data`, never marked: their time is counted as none, so idle
    time is overstated on a side with many), and per spell, cooldown and
    buff, each `Compared`; `marked` counts the marked numbers. A spell or
    buff in one segment only is listed with 0 on the other side; a cooldown
    known in one only with None there. Counts are compared as rates and
    shares, so segments of different lengths compare."""

    seconds: Compared
    dps: Compared
    gcd_busy: Compared
    pauses_per_minute: Compared
    longest_pause: Compared
    idle_share: Compared
    no_gcd_data: Compared
    spells: tuple[SpellCompared, ...] = ()
    cooldowns: tuple[CooldownCompared, ...] = ()
    buffs: tuple[BuffCompared, ...] = ()
    marked: int = 0


def _ids(*groups: Iterable[int]) -> tuple[int, ...]:
    return tuple(dict.fromkeys(i for g in groups for i in g))


def _unmarked(c: Compared) -> Compared:
    return c.model_copy(update={"marked": False})


def compare(base: PracticeSummary, attempt: PracticeSummary) -> PracticeComparison:
    """`attempt` against `base`: two summaries, of one log or of two. Spells,
    cooldowns and buffs are matched by name, so a spell's ranks, and the
    same spell under another id in another build, line up."""
    sides = (base, attempt)
    uses: dict[str, list[list[SpellUse]]] = {}  # name -> each side's uses (ranks)
    for side, summary in enumerate(sides):
        for use in summary.spells:
            uses.setdefault(use.spell_name, [[], []])[side].append(use)
    spell_rows = [
        SpellCompared(
            spell_ids=_ids((u.spell_id for u in b), (u.spell_id for u in a)),
            spell_name=name,
            base_casts=sum(u.casts for u in b),
            attempt_casts=sum(u.casts for u in a),
            per_minute=_compared(
                round(sum(u.per_minute for u in b), 2),
                round(sum(u.per_minute for u in a), 2),
                "rate",
            ),
        )
        for name, (b, a) in uses.items()
    ]
    spell_rows.sort(key=lambda r: (-max(r.base_casts, r.attempt_casts), r.spell_name))
    cds: dict[str, list[list[CooldownUse]]] = {}
    for side, summary in enumerate(sides):
        for cd in summary.cooldowns:
            cds.setdefault(cd.spell_name, [[], []])[side].append(cd)

    def most(group: list[CooldownUse]) -> CooldownUse | None:
        return max(group, key=lambda c: (c.casts, -c.spell_id)) if group else None

    cd_rows: list[CooldownCompared] = []
    for name, (b_group, a_group) in cds.items():
        bc, ac = most(b_group), most(a_group)
        named = ac or bc
        if named is None:  # pragma: no cover - every entry has a side
            continue
        used = bool((bc and bc.casts) or (ac and ac.casts))
        cd_rows.append(
            CooldownCompared(
                spell_ids=_ids((c.spell_id for c in b_group), (c.spell_id for c in a_group)),
                spell_name=name,
                cooldown_ms=named.cooldown_ms,
                base_casts=bc.casts if bc else None,
                attempt_casts=ac.casts if ac else None,
                use=_compared(bc.share if bc else None, ac.share if ac else None, "share"),
                drift=(
                    _compared(bc.drift if bc else None, ac.drift if ac else None, "seconds")
                    if used
                    else None
                ),
                ready_unused=(
                    _compared(
                        bc.ready_unused_share if bc else None,
                        ac.ready_unused_share if ac else None,
                        "share",
                    )
                    if used
                    else None
                ),
            )
        )
    cd_rows.sort(key=lambda r: r.spell_name)
    ups: dict[str, list[float]] = {}
    buff_ids: dict[str, list[list[int]]] = {}
    carried: set[str] = set()
    for side, summary in enumerate(sides):
        for buff in summary.buffs:
            ups.setdefault(buff.spell_name, [0.0, 0.0])[side] += buff.share
            buff_ids.setdefault(buff.spell_name, [[], []])[side].append(buff.spell_id)
            if buff.on_before_log:
                carried.add(buff.spell_name)
    buff_rows = [
        BuffCompared(
            spell_ids=_ids(*buff_ids[name]),
            spell_name=name,
            uptime=_compared(round(min(1.0, b), 4), round(min(1.0, a), 4), "share"),
            on_before_log=name in carried,
        )
        for name, (b, a) in ups.items()
    ]
    buff_rows.sort(
        key=lambda r: (-max(r.uptime.base or 0.0, r.uptime.attempt or 0.0), r.spell_name)
    )

    def idle(s: PracticeSummary) -> float | None:
        t = s.timeline
        if t is None:
            return None
        return round(t.idle_seconds / t.seconds, 4) if t.seconds > 0 else 0.0

    def pauses(s: PracticeSummary) -> float:
        return round(s.gcd.pauses * 60 / s.seconds, 2)

    # The length is context, not a result, and the casts with no row are a
    # caveat on the others: never marked.
    seconds = _unmarked(_compared(base.seconds, attempt.seconds, "seconds"))
    no_gcd_data = _unmarked(_compared(base.gcd.no_gcd_data, attempt.gcd.no_gcd_data, "count"))
    dps = _compared(base.dps, attempt.dps, "rate")
    gcd_busy = _compared(base.gcd.share, attempt.gcd.share, "share")
    pauses_per_minute = _compared(pauses(base), pauses(attempt), "rate")
    longest = _compared(base.gcd.longest_pause, attempt.gcd.longest_pause, "seconds")
    idle_share = _compared(idle(base), idle(attempt), "share")
    marked = sum(c.marked for c in (dps, gcd_busy, pauses_per_minute, longest, idle_share))
    marked += sum(r.per_minute.marked for r in spell_rows)
    for r in cd_rows:
        marked += r.use.marked
        marked += sum(c.marked for c in (r.drift, r.ready_unused) if c is not None)
    marked += sum(r.uptime.marked for r in buff_rows)
    return PracticeComparison(
        seconds=seconds,
        dps=dps,
        gcd_busy=gcd_busy,
        pauses_per_minute=pauses_per_minute,
        longest_pause=longest,
        idle_share=idle_share,
        no_gcd_data=no_gcd_data,
        spells=tuple(spell_rows),
        cooldowns=tuple(cd_rows),
        buffs=tuple(buff_rows),
        marked=marked,
    )
