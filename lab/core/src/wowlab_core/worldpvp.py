"""worldpvp: the players who fought you in the open world, read from the
client's combat log (docs/LAB_PLAN.md §21.3, as built by M20-18).

Pure and read-only (L1): the log is read through `combatlog.read_log`,
which opens it read-only, one chunk at a time; nothing is written anywhere
and no database is touched. `crewdb` keeps what this finds.

**What the log can see.** Only what the client wrote while `/combatlog` was
on, and only what it showed you: your own hits always, other players' only
within the client's range (not yet confirmed how far). The client writes in
chunks, so a read while you play lags behind it. Only damage is read:
players who only stunned, feared or missed you are not counted.

**Who you are.** The GUIDs the lab-addon stored for your characters
(`owners`, one per character that has one). Never a guess from the flags
when a GUID is known; a caller with no GUID does not call this. Who is
writing the log (`ZoneState.logging`) is the latest of your GUIDs to appear
with flags "mine" and "player"; it is kept with the log's offset, so a read
that continues knows it.

**A fight** is one damage line (`SWING_DAMAGE`, `SWING_DAMAGE_LANDED`,
`RANGE_DAMAGE`, `SPELL_DAMAGE`, `SPELL_PERIODIC_DAMAGE`) between you, or
your pet or guardian, and a hostile player or that player's pet or
guardian. One swing is one line: the beta wrote a swing twice, as
`SWING_DAMAGE` and as `SWING_DAMAGE_LANDED` (the same attacker, target and
amount; the advanced block describes the attacker on one and the unit hit
on the other). A launch-client slice of build 71037 wrote a creature's
swing on another player as `SWING_DAMAGE_LANDED` alone (docs/LAB_FORMATS.md
§8, 2026-11-24); the build-71139 slices write a player's swing on another
player, a pet's on a player and a creature's on the logging player as the
pair again, and a fully absorbed swing as `SWING_DAMAGE_LANDED` alone
(§8, 2026-11-30; why the 71037 slice differed is not yet confirmed). So a
`SWING_DAMAGE_LANDED` is counted as the target's damage taken, and the
second line of a pair (the
same attacker, target and amount, in either order, at most
`SWING_REPEAT_SECONDS` apart) is not counted again; its killing-hit field
is still read:

- *you*: a unit whose GUID is one of `owners`;
- *your pet or guardian*: a unit whose flags say affiliation "mine" and type
  pet or guardian while one of your characters is the one logging, or whose
  advanced block names one of your GUIDs as its owner (the block's first
  field is the unit, its second the owner; the real log shows the block
  describing the source of a swing and the target of a spell);
- *a hostile player*: a GUID in the client's player shape
  (`Player-<digits>-<8 hex digits>`) whose flags say reaction hostile and
  type player, and not affiliation party or raid (a charmed or
  mind-controlled member of your group is no opponent);
- *their pet or guardian*: a hostile unit of type pet or guardian hitting
  you or your pet whose advanced block names its owner (a swing), when the
  log has named that owner on another line; a hit whose owner the log does
  not name is counted in `pet_hits_no_owner`, never guessed.

The flags describe a unit as the logging player sees it (docs/LAB_FORMATS.md
§8); the bits for hostile, party, raid, pet and guardian are community
documentation that no fixture shows (not yet confirmed).

**Where** (`in_open_world`, the one place the rule lives). Only a fight in
the open world counts. The open world is a stay (from one `ZONE_CHANGE` to
the next) whose instance id, the zone line's first field, is a map whose
`InstanceType` in the game's build-keyed `Map` table (`maps`, read from the
`gamedata` cache by the caller, `map_types`) is `WORLD_INSTANCE_TYPE` (0);
a dungeon (1), raid (2), battleground (3) or any other type is not; that
4 is an arena is community documentation, and no map of the recorded
build has it (not yet confirmed) (M22-22, owner decision of 2026-11-23).
The difficulty cannot decide it: the launch client writes
`ZONE_CHANGE,33,"Shadowfang Keep",0`, a dungeon with difficulty 0, as it
writes `ZONE_CHANGE,0,"Tirisfal Glades",0` for the open world. With the
table read, a map it does not hold is not the open world either: its
fights are counted apart (`unknown_map`, the ids in `unknown_maps`) and
their encounters kept apart (`WorldEncounter.unknown_map`), never counted
and never joined with an open-world one, so a later table that names the
map can still judge them (likely maps a hotfix added, which the
published table lacks). With no table (`maps` None), the rule falls
back to the difficulty: 0 is taken for the open world, which counts a
dungeon, raid or battleground whose zone line says 0 too, and the caller
says so. Either way a fight is never the open world inside an
`ARENA_MATCH_START` .. `ARENA_MATCH_END` span or on a map that the crew
database keeps a battleground or arena match on (`pvp_maps`: the match's
`map_id` is the instance id the client gives). The arena lines themselves
are not yet confirmed. A caller's `place` decides instead of all of this
where a fight counts (M22-05's match recap). A fight before the log's
first zone line is not counted (`no_zone`). A duel cannot be told from the
log, so a duel in the open world is counted.

**An encounter.** A fight joins the open encounter of the same character of
yours that already holds the same opponent, when its last fight was at most
`ENCOUNTER_GAP_SECONDS` before; else the one whose last fight was at most
`JOIN_SECONDS` before (several players at once); else it starts one. An
encounter holds the opponents (`foe`), the friendly players who damaged one
of its opponents while it was open (`ally`), its start, end and zone, your
death and your killing blows (`PARTY_KILL` by you or your pet on an
opponent; that the client writes it for a player is not yet confirmed).

**Your death** is a `UNIT_DIED` of your GUID. Its killing hit is the hit
on you, at most `KILLING_HIT_SECONDS` before, that left you at 0 health:
on a line whose advanced block describes you (a spell, a
`SWING_DAMAGE_LANDED`, an `ENVIRONMENTAL_DAMAGE`) the block's current
health is 0, whatever the overkill field says; on a `SWING_DAMAGE`, whose
block describes the attacker, the overkill field (the third after the
block) is 0 or more. The beta's killing swing writes overkill 0 on its
`SWING_DAMAGE` and -1, with health 0, on its `SWING_DAMAGE_LANDED`, and
the launch client's fall writes overkill 0 on a hit that did not kill
(LAB_FORMATS §8, 2026-11-29); which field the launch client's killing
`LANDED` sets is not yet confirmed. A killing hit from an opponent in the
encounter credits them and marks the encounter `died`; one from anything
else (a creature, a guard, a fall: `ENVIRONMENTAL_DAMAGE` is read as a hit
no player dealt) credits no one. With no killing hit in the log, the
hostile player who last damaged you at most `DEATH_WINDOW_SECONDS` before
is credited, unless the last hit on you, at most `KILLING_HIT_SECONDS`
before, was not a player's: then no one is. A death later than that, with
no killing hit from an opponent, is not the encounter's. Whether a
hunter's Feign Death writes `UNIT_DIED` is not yet confirmed.

**Names.** The beta's log (build 1.60.1.70009) wrote a unit name
`"<Name>-<Realm>-<Region>"`, the region empty and the realm without its
spaces. The launch client's log (1.60.1.71037, M21-02) writes another player
`"<First>-<Second>-<Realm>-<Region>"`, the realm with its spaces (`Roleplay
PvP`) and the region set (`US`): on a flavor whose characters have second
names (`second_names`, which the caller finds from the folders, L6) a name
of four or more parts is keyed `<First>-<Second>`, as the lab-addon keys a Forever player (the client
reports the second name where retail reports the realm), and its realm and
region are kept beside the key as written (`unit_parts`). A shorter name's key is
`<Name>-<Realm>` with the realm part normalized in one place
(`normalize_realm`: spaces and hyphens removed), as the lab-addon builds the
key of a player on your own realm. For a player on another realm the addon
keeps the realm the client gives, and whether that holds spaces or hyphens
is not yet confirmed, so the GUID is kept beside the key for linking. A
name with two parts is taken as `<Name>-<Realm>` and one with one part as
on your own realm (both not yet confirmed).

**In a battleground or arena** (`in_match`, M22-15): an
`ARENA_MATCH_START` .. `ARENA_MATCH_END` span, a map the crew database
keeps a match on (`pvp_maps`), or, with the game's map table, a map whose
`InstanceType` is a battleground (3) or an arena (4, not yet confirmed),
the read keeps no encounter but your killing blows and your deaths there
(`BattlegroundKill`, in `WorldScan.battleground`), each with the byte
offset of its log line: a `PARTY_KILL` by you or your pet on a hostile
player, and a `UNIT_DIED` of your GUID, credited as in the open world (the
killing hit's hostile player, else the hostile player who last damaged you
at most `DEATH_WINDOW_SECONDS` before; a killing hit from anything else, or
no such hit, credits no one, `battleground_deaths_uncredited`). Which match
of the crew book's scoreboard a kill belongs to is `crewdb`'s to say, by
map and time. With no map table and no kept match on the map, a
battleground whose zone line says difficulty 0 is read as the open world,
as before (not yet confirmed: no committed log enters a battleground).

**Bounds.** A line over 1 MiB is the truncated `Unparsed` the reader always
gives, never read as a fight. A line whose fields cannot be read is skipped
and counted (`bad_lines`): nothing in a line's content stops a read. At
most `MAX_OPEN` encounters are open at once (the oldest is closed first),
and `SIDE_MAX` players on each side of one. Once a read holds `MAX_ENCOUNTERS`
encounters or `MAX_READ_PLAYERS` players it stops at the first line with no
encounter open (`more`), so a caller keeps them and reads on from `end`
and no encounter is cut in two; at twice either bound (encounters going on
without a pause) it stops before the next line that would start one; memory is bounded
by those whatever the log's size. At most `MAX_NAMES` player names are
remembered for naming a pet's owner, and the latest `SAVED_NAMES` of them
are kept with the offset (`ZoneState.names`). At most `MAX_BATTLEGROUND`
battleground kills and deaths are kept per read (`battleground_left_out`
counts the rest), and the last `SWING_MEMORY` swings are remembered for
pairing a swing's two lines.
"""

from __future__ import annotations

import calendar
import collections
import dataclasses
import re
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field

from wowlab_core import combatlog
from wowlab_core.combatlog import Quoted, Record, Skipped, Unparsed

__all__ = [
    "DAMAGE_EVENTS",
    "DEATH_WINDOW_SECONDS",
    "ENCOUNTER_GAP_SECONDS",
    "JOIN_SECONDS",
    "KILLING_HIT_SECONDS",
    "MAP_TABLE",
    "MAX_BATTLEGROUND",
    "MAX_ENCOUNTERS",
    "MAX_NAMES",
    "MAX_OPEN",
    "MAX_READ_PLAYERS",
    "PVP_INSTANCE_TYPES",
    "SAVED_NAMES",
    "SIDE_MAX",
    "SWING_EVENTS",
    "SWING_MEMORY",
    "SWING_REPEAT_SECONDS",
    "WORLD_EVENTS",
    "WORLD_INSTANCE_TYPE",
    "BattlegroundKill",
    "Credit",
    "KillKind",
    "Side",
    "UncreditedDeath",
    "UnitParts",
    "Who",
    "WorldEncounter",
    "WorldPlayer",
    "WorldScan",
    "ZoneState",
    "decided_by_map",
    "in_match",
    "in_open_world",
    "map_types",
    "normalize_realm",
    "player_key",
    "read_world",
    "scan_entries",
    "seconds_of",
    "unit_parts",
    "unknown_map",
]

ENCOUNTER_GAP_SECONDS = 300
"""Fights with the same player at most this far apart are one encounter."""
JOIN_SECONDS = 60
"""A fight with another player this soon after an encounter's last joins it."""
KILLING_HIT_SECONDS = 5
"""A killing hit (overkill 0 or more) at most this long before your death is
its cause."""
DEATH_WINDOW_SECONDS = 30
"""With no killing hit in the log, your death is credited to the hostile
player who last damaged you at most this long before it."""
MAX_OPEN = 64
MAX_ENCOUNTERS = 20_000
MAX_READ_PLAYERS = 20_000
"""A read stops when its encounters hold this many players (one per player
per encounter); the caller keeps them and reads on."""
MAX_NAMES = 50_000
SAVED_NAMES = 2_000
"""At most this many other players' names (the latest seen) are kept with a
log's offset, for naming a pet's owner on a read that continues."""
SIDE_MAX = 100
"""At most this many players on each side of one encounter (as a match's)."""
KEY_MAX_BYTES = 256
ZONE_MAX_BYTES = 256
MAP_TABLE = "Map"
"""The game table whose `InstanceType` tells the open world from an
instance (fetched through `gamedata`, keyed by build). A table name, not
game data and nothing about a flavor (L6)."""
WORLD_INSTANCE_TYPE = 0
"""`Map.InstanceType` of the open world (the recorded table of build
1.60.1.71037: 0 on Eastern Kingdoms and Kalimdor, 1 on dungeons such as
Shadowfang Keep, 2 on raids, 3 on battlegrounds; that 4 is an arena is
community documentation, and no map of that build has it: not yet
confirmed)."""
MAX_MAPS = 100_000
"""At most this many maps are read from the table (the recorded one has 78)."""
MAX_UNKNOWN_MAPS = 20
"""At most this many instance ids the map table does not hold are named
in one read (`WorldScan.unknown_maps`)."""

PVP_INSTANCE_TYPES = frozenset({3, 4})
"""`Map.InstanceType` of a battleground (3, the recorded table's Warsong
Gulch and the rest) and of an arena (4, community documentation; no map of
the recorded build has it: not yet confirmed)."""
MAX_BATTLEGROUND = 20_000
"""At most this many battleground kills and deaths are kept from one read."""
SWING_REPEAT_SECONDS = 1
"""A `SWING_DAMAGE` and a `SWING_DAMAGE_LANDED` with the same attacker,
target and amount at most this far apart are one swing (the beta wrote
both, at most a few lines apart)."""
SWING_MEMORY = 64
"""The swings remembered for that pairing."""

SWING_EVENTS = frozenset({"SWING_DAMAGE", "SWING_DAMAGE_LANDED"})
"""The two lines a swing may be written as; the advanced block starts at
the same field on both."""
DAMAGE_EVENTS = frozenset({*SWING_EVENTS, "RANGE_DAMAGE", "SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE"})
WORLD_EVENTS = frozenset(
    {
        "COMBAT_LOG_VERSION",
        "ZONE_CHANGE",
        "ARENA_MATCH_START",
        "ARENA_MATCH_END",
        "UNIT_DIED",
        "PARTY_KILL",
        "ENVIRONMENTAL_DAMAGE",
        *DAMAGE_EVENTS,
    }
)
"""The events read (`events=` on `combatlog.read_log`): every other line is
not tokenized."""

# Unit-flag fields (the client's COMBATLOG_OBJECT_* values, community
# documentation; the real log shows the owner 0x511 and an NPC 0x10a48).
_AFFILIATION_PARTY = 0x00000002
_AFFILIATION_RAID = 0x00000004
_REACTION_MASK = 0x000000F0
_REACTION_FRIENDLY = 0x00000010
_REACTION_HOSTILE = 0x00000040
_TYPE_PET = 0x00001000
_TYPE_GUARDIAN = 0x00002000
_SWING_ADVANCED = 8  # the advanced block's first field on a swing
_SPELL_ADVANCED = 11  # and on a spell or ranged line (after id, name, school)
_ADVANCED_FIELDS = 19  # as the real log shows on every line that has the block
_PLAYER_GUID = re.compile(r"Player-[0-9]+-[0-9A-Fa-f]{8}", re.ASCII)
_INT = re.compile(r"-?[0-9]{1,12}", re.ASCII)
_HEX = re.compile(r"0x[0-9A-Fa-f]{1,8}", re.ASCII)
_TIME = re.compile(
    r"([0-9]{1,2})/([0-9]{1,2})(?:/([0-9]{4}))? ([0-9]{1,2}):([0-9]{2}):([0-9]{2})(?:\.[0-9]+)?"
    r"(?:([+-])([0-9]{1,2})(?::?([0-9]{2}))?)?",
    re.ASCII,
)
_REALM_DROPPED = re.compile(r"[ \t\n\r\f\v-]")

Side = Literal["foe", "ally"]
KillKind = Literal["kill", "death"]
Credit = Literal["killing_hit", "last_hit"]


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ZoneState(_Model):
    """Where the log was as of the last line read: the latest
    `ZONE_CHANGE`'s zone name, instance id and difficulty (None before any),
    whether an arena match is under way, which of your GUIDs is writing the
    log (`logging`, as the reader compares them: upper case), and the realm
    each of your characters' own unit names gave (`homes`), and the latest
    `SAVED_NAMES` hostile players' unit names by GUID (`names`; a line's
    flags said hostile), so a pet's owner named before the offset is still
    known. Kept with a log's offset,
    so a read that continues knows where the log was.

    M22-15: `entered`, in a battleground or arena (`in_match`), the time of
    the line that began the stay there (its zone line, or the arena's start
    line); None elsewhere. `swings`, the swings naming another player read in
    the last `SWING_REPEAT_SECONDS` before the offset (at most
    `SWING_MEMORY`; each its event, attacker and target GUIDs, amount and
    time), so a swing's second line read by the next read is not counted
    again."""

    zone: str | None = None
    instance_id: int | None = None
    difficulty: int | None = None
    arena: bool = False
    logging: str | None = None
    homes: dict[str, str] = Field(default_factory=dict)
    names: dict[str, str] = Field(default_factory=dict)
    entered: int | None = None
    swings: list[tuple[str, str, str, str | None, int]] = Field(default_factory=list)


class WorldPlayer(_Model):
    """One player in one encounter: the key (`Name-Realm`), the name and
    realm it was built from, the GUID the log gave, the side (`foe`: fought
    you; `ally`: a friendly player who damaged one of your opponents), the
    damage lines between them (or their pet) and you (a foe) or them and
    your opponents (an ally), and whether you killed them or they killed
    you."""

    key: str
    name: str
    realm: str
    guid: str
    side: Side
    hits: int
    killed_by_you: bool = False
    killed_you: bool = False
    # From a four-part unit name (`<First>-<Second>-<Realm>-<Region>`, the
    # launch client's, M21-02): the second name (also the key's second
    # part), the realm and the region as the log wrote them. A shorter name
    # gives no second name and no realm here; its region, when not empty.
    second_name: str | None = None
    log_realm: str | None = None
    region: str | None = None


class WorldEncounter(_Model):
    """One encounter: which of your characters (`owner_guid`), when it
    started and ended (seconds since the epoch, UTC), the zone and instance
    id, whether you died in it, and its players. `by_map`: its place was
    found to be the open world by the game's map table (M22-22); else by the
    zone line's difficulty, which a dungeon's line can share. `unknown_map`:
    its map is not in the table that was read, so it is not the open world
    as far as wowlab can tell: kept apart (a crew database stores it set
    aside), never counted, and judged again by a later table that names
    the map."""

    owner_guid: str
    start: int
    end: int
    zone: str | None
    instance_id: int | None
    died: bool
    players: list[WorldPlayer]
    players_left_out: int = 0
    by_map: bool = False
    unknown_map: bool = False


class BattlegroundKill(_Model):
    """One killing blow between you and another player in a battleground
    or arena (M22-15): which of your characters (`owner_guid`), when
    (`at`, seconds since the epoch, UTC), `kill` (yours on them: a
    `PARTY_KILL` by you or your pet) or `death` (theirs on you: a
    `UNIT_DIED` of your GUID credited to them), the player as a read keys
    them (as `WorldPlayer`), the zone, instance id and whether an arena
    match was under way, and the log line it was read from: its byte
    offset (`offset`) and its time as the log wrote it (`stamp`)."""

    owner_guid: str
    at: int
    kind: KillKind
    key: str
    name: str
    realm: str
    guid: str
    zone: str | None
    instance_id: int | None
    arena: bool = False
    offset: int
    stamp: str
    second_name: str | None = None
    log_realm: str | None = None
    region: str | None = None
    # How a death was credited (None on a kill): `killing_hit`, their hit
    # was the one that killed you; `last_hit`, the log wrote no killing hit,
    # and they were the hostile player who hit you last, at most
    # `DEATH_WINDOW_SECONDS` before. The crediting hit's line: its byte
    # offset (`credit_offset`) and time (`credit_at`).
    credit: Credit | None = None
    credit_offset: int | None = None
    credit_at: int | None = None
    # The stay in the battleground or arena it was read in: when it began
    # (its zone line, or the arena's start line; `ZoneState.entered`) and
    # when it ended (the line leaving it; None when the read stopped inside
    # it, so its end is not known).
    segment_start: int | None = None
    segment_end: int | None = None


class UncreditedDeath(_Model):
    """Your death in a battleground or arena that no hostile player is
    credited with (a creature, a guard, a fall, or no player's hit in the
    log; M22-15 review): which of your characters, when, and its
    `UNIT_DIED` line's byte offset and time as written. Kept so a guess
    elsewhere (Spy's) at that death is not counted as one."""

    owner_guid: str
    at: int
    offset: int
    stamp: str


class WorldScan(_Model):
    """What one read of a log found: the encounters (oldest first), where
    the read started and the offset just past the last whole line it read
    (`end`; a line still being written is left for the next read), where
    the log was at that point (`state`), whether it stopped at a bound with
    more to read (`more`), and counts: lines read, lines the tokenizer could
    not read, lines whose fields could not be read (`bad_lines`), fights
    counted, fights outside the open world (`outside_world`), fights on a
    map the game's map table does not hold (`unknown_map`, not counted;
    `unknown_maps` the first `MAX_UNKNOWN_MAPS` of those instance ids), fights before
    the log's first zone line (`no_zone`), fights whose time could not be
    read (`no_time`), hits on you from a hostile pet whose owner the log
    does not name (`pet_hits_no_owner`), and encounters not kept
    (`left_out`). M22-15: `battleground`, your killing blows and deaths
    between you and other players in battlegrounds and arenas (oldest
    first); `battleground_deaths_uncredited`, your deaths there no hostile
    player could be credited with; `battleground_left_out`, those past
    `MAX_BATTLEGROUND`."""

    start: int
    end: int
    state: ZoneState
    encounters: list[WorldEncounter] = Field(default_factory=list)
    battleground: list[BattlegroundKill] = Field(default_factory=list)
    battleground_deaths_uncredited: int = 0
    battleground_uncredited: list[UncreditedDeath] = Field(default_factory=list)
    battleground_left_out: int = 0
    more: bool = False
    lines: int = 0
    unparsed: int = 0
    bad_lines: int = 0
    fights: int = 0
    outside_world: int = 0
    unknown_map: int = 0
    unknown_maps: list[int] = Field(default_factory=list)
    no_zone: int = 0
    no_time: int = 0
    pet_hits_no_owner: int = 0
    left_out: int = 0


# ─── small readers ───────────────────────────────────────────────────────────


def seconds_of(timestamp: str) -> int | None:
    """A log timestamp as seconds since the epoch (UTC); None when it has no
    year or cannot be a time. With an offset (`-4`, the real log's shape)
    the time is local time at that offset; without one, this computer's
    local time (not yet confirmed: no real log lacks it)."""
    m = _TIME.fullmatch(timestamp)
    if m is None or m.group(3) is None:
        return None
    month, day, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hour, minute, second = int(m.group(4)), int(m.group(5)), int(m.group(6))
    if not (1 <= month <= 12 and 1 <= day <= 31 and hour <= 24 and minute <= 59 and second <= 61):
        return None
    fields = (year, month, day, hour, minute, second, 0, 0, -1)
    try:
        if m.group(7) is None:
            return int(time.mktime(fields))
        shift = int(m.group(8)) * 3600 + int(m.group(9) or 0) * 60
        utc = calendar.timegm(fields)
    except (OverflowError, ValueError):
        return None
    return utc - shift if m.group(7) == "+" else utc + shift


def _int(value: object) -> int | None:
    """A bare decimal field (ASCII digits, an optional `-`, at most 12
    digits), or None."""
    if isinstance(value, str) and _INT.fullmatch(value):
        return int(value)
    return None


def _flags(value: object) -> int | None:
    if isinstance(value, str) and _HEX.fullmatch(value):
        return int(value, 16)
    return None


def _bytes(text: str) -> int | None:
    try:
        return len(text.encode("utf-8"))
    except UnicodeEncodeError:
        return None


def _name_ok(text: str) -> bool:
    """A unit name worth remembering: valid UTF-8 within a key's length."""
    size = _bytes(text)
    return size is not None and size <= KEY_MAX_BYTES


def normalize_realm(text: str) -> str:
    """A realm as wowlab keys it: spaces and hyphens removed, as the
    lab-addon keys a player on your own realm (`homeRealm` in Crew.lua).
    The one place a realm from the log, or your own stored realm, is
    normalized."""
    return _REALM_DROPPED.sub("", text)


class UnitParts(NamedTuple):
    """A player's unit name split as the log writes it (M21-02). On a
    flavor whose characters have second names (`second_names`, the caller's
    finding from the folders, L6), four or more parts are the launch
    client's `<First>-<Second>-<Realm>-<Region>` (`second` set, `realm` the
    parts between the second name and the region, joined by `-`, as
    written). Otherwise, and for fewer parts, a name is `<Name>-<Realm>`
    with an optional last `-<Region>`: three or more parts give the name,
    the parts between joined by `-` as the realm, and the region; two
    `<Name>-<Realm>`; one a name alone (`second` None, and `realm` and
    `region` empty when not given)."""

    name: str
    second: str | None
    realm: str
    region: str


def unit_parts(unit_name: str, *, second_names: bool = False) -> UnitParts:
    """The parts of a unit name, nothing normalized (see `UnitParts`)."""
    parts = unit_name.split("-")
    if second_names and len(parts) >= 4:
        return UnitParts(parts[0], parts[1], "-".join(parts[2:-1]), parts[-1])
    if len(parts) >= 3:
        return UnitParts(parts[0], None, "-".join(parts[1:-1]), parts[-1])
    if len(parts) == 2:
        return UnitParts(parts[0], None, parts[1], "")
    return UnitParts(parts[0], None, "", "")


def _parts(unit_name: str, second_names: bool = False) -> tuple[str, str]:
    """(name, realm normalized) of a unit name as the log writes it; the
    realm empty when the name has no realm part. With `second_names`, a
    four-part name's realm is its realm part, not its second name."""
    got = unit_parts(unit_name, second_names=second_names)
    return got.name, normalize_realm(got.realm)


def _who(unit_name: str, home_realm: str | None, second_names: bool = False) -> Who | None:
    """The key of a player's unit name and what the log gave besides
    (M21-02); None when no key can be made of it. A four-part name is
    keyed `<First>-<Second>`, as the lab-addon keys a Forever player, so
    one player is one key across the log and the crew book; the realm and
    region parts are kept beside it as written. That reading is used only
    with `second_names` (a flavor whose characters have them). Any other
    name is keyed `<Name>-<Realm>` with the realm normalized, a name with
    no realm part on `home_realm` (not yet confirmed)."""
    if any(ord(c) < 0x20 or ord(c) == 0x7F for c in unit_name):
        return None
    got = unit_parts(unit_name, second_names=second_names)
    if got.second is not None:
        if not got.name or not got.second:
            return None
        key = f"{got.name}-{got.second}"
        size = _bytes(key)
        if size is None or size > KEY_MAX_BYTES:
            return None
        return Who(key, got.name, got.second, got.second, got.realm or None, got.region or None)
    name, realm = got.name, normalize_realm(got.realm)
    if not realm and home_realm:
        realm = normalize_realm(home_realm)
    if not name or not realm:
        return None
    key = f"{name}-{realm}"
    size = _bytes(key)
    if size is None or size > KEY_MAX_BYTES:
        return None
    return Who(key, name, realm, None, None, got.region or None)


def player_key(
    unit_name: str, home_realm: str | None, *, second_names: bool = False
) -> tuple[str, str, str] | None:
    """(key, name, the key's second part) of a player's unit name as the
    log writes it; None when no key can be made of it. With
    `second_names`, a four-part name (`<First>-<Second>-<Realm>-<Region>`)
    gives `<First>-<Second>`; any other `<Name>-<Realm>` (see `_who`)."""
    who = _who(unit_name, home_realm, second_names)
    return None if who is None else (who.key, who.name, who.realm)


def map_types(rows: Iterable[Mapping[str, str]]) -> dict[int, int]:
    """Each map's `InstanceType` by its id (`ID`), from the rows of the
    game's `Map` table (`gamedata.cached_rows(MAP_TABLE, build)`). A row
    whose id or type is not a bare decimal is left out; at most `MAX_MAPS`
    maps are read."""
    found: dict[int, int] = {}
    for row in rows:
        if len(found) >= MAX_MAPS:
            break
        map_id, kind = _int(row.get("ID")), _int(row.get("InstanceType"))
        if map_id is not None and kind is not None:
            found[map_id] = kind
    return found


def in_open_world(
    state: ZoneState,
    pvp_maps: Iterable[int] | frozenset[int] = (),
    *,
    maps: Mapping[int, int] | None = None,
) -> bool:
    """Whether the log is in the open world at `state` (the one place this
    rule lives): outside an arena match, on no instance id of `pvp_maps`
    (the battlegrounds and arenas a match is kept on), and, with the game's
    map table (`maps`, `map_types`), on a map whose `InstanceType` there is
    `WORLD_INSTANCE_TYPE`. A map the table does not hold is not the open
    world (`unknown_map`: the zone line's difficulty cannot tell, so it is
    not taken for one). With no table, or a zone line that gave no instance
    id (nothing to look up), a zone line whose difficulty is 0 is taken for
    the open world: the rule before the map table, which counts a dungeon,
    raid or battleground whose zone line says 0 too."""
    if state.arena:
        return False
    if state.instance_id is not None and state.instance_id in pvp_maps:
        return False
    if maps is not None and state.instance_id is not None:
        return maps.get(state.instance_id) == WORLD_INSTANCE_TYPE
    return state.difficulty == 0


def in_match(
    state: ZoneState,
    pvp_maps: Iterable[int] | frozenset[int] = (),
    *,
    maps: Mapping[int, int] | None = None,
) -> bool:
    """Whether the log is in a battleground or arena at `state` (M22-15):
    inside an arena match, on an instance id of `pvp_maps` (a map the crew
    database keeps a match on), or, with the game's map table, on a map
    whose `InstanceType` is one of `PVP_INSTANCE_TYPES`. Never the open
    world (`in_open_world` says False for each of these)."""
    if state.arena:
        return True
    if state.instance_id is None:
        return False
    if state.instance_id in pvp_maps:
        return True
    return maps is not None and maps.get(state.instance_id) in PVP_INSTANCE_TYPES


def decided_by_map(state: ZoneState, maps: Mapping[int, int] | None) -> bool:
    """Whether `in_open_world` decides `state` by the map table: `maps`
    holds its instance id."""
    return maps is not None and state.instance_id is not None and state.instance_id in maps


def unknown_map(state: ZoneState, maps: Mapping[int, int] | None) -> bool:
    """Whether the map table was read (`maps`) and does not hold the
    instance id `state` is on: such a stay is not the open world, and says
    so as unknown rather than as an instance. A zone line with no instance
    id is not unknown: the difficulty decides it, as with no table."""
    return maps is not None and state.instance_id is not None and state.instance_id not in maps


# ─── encounters being built ──────────────────────────────────────────────────


@dataclasses.dataclass
class _Player:
    key: str
    name: str
    realm: str
    guid: str
    side: Side
    hits: int = 0
    killed_by_you: bool = False
    killed_you: bool = False
    second_name: str | None = None
    log_realm: str | None = None
    region: str | None = None


@dataclasses.dataclass
class _Open:
    owner: str
    start: int
    last: int
    zone: str | None
    instance_id: int | None
    by_map: bool = False
    unknown_map: bool = False
    players: dict[str, _Player] = dataclasses.field(default_factory=dict)  # by GUID
    sides: dict[str, int] = dataclasses.field(default_factory=lambda: {"foe": 0, "ally": 0})
    left_out: int = 0
    died: bool = False
    # (time, foe GUID) of the latest hostile player damage to you.
    last_hit: tuple[int, str] | None = None

    def done(self, owner_guid: str) -> WorldEncounter:
        return WorldEncounter(
            owner_guid=owner_guid,
            start=self.start,
            end=self.last,
            zone=self.zone,
            instance_id=self.instance_id,
            died=self.died,
            players=[
                WorldPlayer(
                    key=p.key,
                    name=p.name,
                    realm=p.realm,
                    guid=p.guid,
                    side=p.side,
                    hits=p.hits,
                    killed_by_you=p.killed_by_you,
                    killed_you=p.killed_you,
                    second_name=p.second_name,
                    log_realm=p.log_realm,
                    region=p.region,
                )
                for p in sorted(self.players.values(), key=lambda p: (p.side != "foe", p.key))
            ],
            players_left_out=self.left_out,
            by_map=self.by_map,
            unknown_map=self.unknown_map,
        )


class Who(NamedTuple):
    """A player as a read keys them: the key, its two parts (`name`, and
    `realm`: the realm, or a Forever player's second name), and from a
    four-part unit name the second name, the realm and the region as the
    log wrote them (M21-02)."""

    key: str
    name: str
    realm: str
    second_name: str | None = None
    log_realm: str | None = None
    region: str | None = None


class _Hit(NamedTuple):
    """A hit on you as the death rule keeps it: when, the hostile player's
    GUID and how a read keys them (None for anything else: a creature, a
    guard, a fall), and the line's byte offset."""

    at: int
    guid: str | None
    who: Who | None
    offset: int


class _Full(Exception):  # noqa: N818 - a signal, not an error
    """The read holds its bound: a line that would start an encounter is
    left for the next part, so no encounter is cut in two."""


class _Reader:
    def __init__(
        self,
        owners: Mapping[str, str | None],
        state: ZoneState | None,
        pvp_maps: frozenset[int],
        second_names: bool = False,
        maps: Mapping[int, int] | None = None,
        place: Callable[[ZoneState], bool | None] | None = None,
    ) -> None:
        self.second_names = second_names
        self.maps = maps
        self.place = place
        self.owners = {
            g.upper(): (normalize_realm(r) or None if r else None) for g, r in owners.items()
        }
        self.spelled = {g.upper(): g for g in owners}  # each GUID as the lab-addon stored it
        start = state or ZoneState()
        self.state = start.model_copy(update={"logging": None, "homes": {}, "swings": []})
        self.pvp_maps = pvp_maps
        held = start.logging.upper() if start.logging else None
        self.logging: str | None = held if held in self.owners else None
        self.homes: dict[str, str] = {
            g.upper(): r for g, r in start.homes.items() if g.upper() in self.owners
        }
        # Another player's GUID -> unit name, for a pet's owner; latest last.
        self.names: dict[str, str] = {
            g: n for g, n in start.names.items() if _PLAYER_GUID.fullmatch(g) and _name_ok(n)
        }
        self.open: list[_Open] = []
        self.out: list[WorldEncounter] = []
        self.held = 0  # players in the encounters kept and open
        self.left_out = 0
        self.fights = self.outside = self.no_zone = self.no_time = self.pet_no_owner = 0
        self.unknown = 0
        self.unknown_ids: list[int] = []
        # Your killing hit, by your GUID: (time, the opponent's GUID or None,
        # how a read keys them, the line's offset).
        self.killing: dict[str, _Hit] = {}
        # M22-15: the latest hit on you from anything (a player, a creature,
        # a fall), by your GUID, as `killing`.
        self.hit_any: dict[str, _Hit] = {}
        # In a battleground or arena, the latest hostile player's damage to
        # you, by your GUID; your killing blows and deaths there, and which
        # of them were read in the stay under way (`seg_rows`) with the time
        # of its last line read (`seg_last`).
        self.bg_hit: dict[str, _Hit] = {}
        self.bg: list[BattlegroundKill] = []
        self.bg_uncredited = 0
        self.bg_unknown: list[UncreditedDeath] = []
        self.bg_left_out = 0
        self.seg_rows: list[int] = []
        self.seg_last: int | None = None
        # The latest swings naming another player: (event, attacker, target,
        # amount, time); those of the last read's last seconds carried in.
        self.swings: collections.deque[tuple[str, str, str, str | None, int]] = collections.deque(
            start.swings, maxlen=SWING_MEMORY
        )

    def full(self) -> bool:
        """At the bound: the read stops at the next line with no encounter
        open."""
        return len(self.out) >= MAX_ENCOUNTERS or self.held >= MAX_READ_PLAYERS

    def hard(self) -> bool:
        """Twice the bound (encounters started while others stayed open):
        the read stops before the next line that starts one, whatever is
        open."""
        return len(self.out) >= 2 * MAX_ENCOUNTERS or self.held >= 2 * MAX_READ_PLAYERS

    def final_state(self) -> ZoneState:
        spelled = self.spelled.get
        latest = max((w[4] for w in self.swings), default=0)
        return self.state.model_copy(
            update={
                "logging": spelled(self.logging, self.logging) if self.logging else None,
                "homes": {spelled(g, g): r for g, r in self.homes.items()},
                "names": dict(list(self.names.items())[-SAVED_NAMES:]),
                "swings": [w for w in self.swings if latest - w[4] <= SWING_REPEAT_SECONDS],
            }
        )

    # where -------------------------------------------------------------------

    def zone(self, fields: tuple[object, ...], now: int | None = None) -> None:
        name = fields[1] if len(fields) > 1 else None
        text = name.text if isinstance(name, Quoted) else None
        if text is not None and (_bytes(text) or ZONE_MAX_BYTES + 1) > ZONE_MAX_BYTES:
            text = None
        instance = _int(fields[0]) if fields else None
        # The launch client writes zone lines in pairs, 40 ms apart, and
        # again within a stay (LAB_FORMATS §8, the 20:04 slice): a zone line
        # naming the instance of the battleground or arena stay under way
        # goes on with that stay (M22-15 review).
        held = self.state
        same = held.entered is not None and instance is not None and instance == held.instance_id
        if not same:
            self.leave(now)
        state = ZoneState(
            zone=text,
            instance_id=instance,
            difficulty=_int(fields[2]) if len(fields) > 2 else None,
            arena=held.arena if same else False,
        )
        if same:
            state = state.model_copy(update={"entered": held.entered})
        elif self.place is None and in_match(state, self.pvp_maps, maps=self.maps):
            state = state.model_copy(update={"entered": now})
        self.state = state

    def leave(self, now: int | None, *, left: bool = True) -> None:
        """The stay in a battleground or arena ends (a zone line, the arena's
        end line), or the read does (`left` False): each killing blow and
        death read in it gets the stay's end, the leaving line's time (its
        last line's when the leaving line's time cannot be read), or None
        when the read stopped inside the stay and its end is not known."""
        end = (now if now is not None else self.seg_last) if left else None
        for i in self.seg_rows:
            self.bg[i] = self.bg[i].model_copy(update={"segment_end": end})
        self.seg_rows = []
        self.seg_last = None

    def in_world(self) -> bool | None:
        """Whether a fight here counts: the open world, or what `place`
        says when the caller gave one (`live`'s match recap counts the
        battleground's own fights); None before any zone line."""
        s = self.state
        if s.difficulty is None and s.instance_id is None and s.zone is None:
            return None
        if self.place is not None:
            return self.place(s)
        return in_open_world(s, self.pvp_maps, maps=self.maps)

    def in_match_now(self) -> bool:
        """Whether the log is in a battleground or arena (`in_match`), so
        your killing blows and deaths are kept as `BattlegroundKill`s; never
        when the caller's `place` decides (M22-05's match recap counts its
        own)."""
        if self.place is not None:
            return False
        return in_match(self.state, self.pvp_maps, maps=self.maps)

    def battleground(
        self,
        rec: Record,
        owner: str,
        now: int,
        kind: KillKind,
        guid: str,
        who: Who,
        credit: tuple[Credit, _Hit] | None = None,
    ) -> None:
        if len(self.bg) >= MAX_BATTLEGROUND:
            self.bg_left_out += 1
            return
        s = self.state
        self.seg_rows.append(len(self.bg))
        self.bg.append(
            BattlegroundKill(
                owner_guid=self.spelled.get(owner, owner),
                at=now,
                kind=kind,
                key=who.key,
                name=who.name,
                realm=who.realm,
                guid=guid,
                zone=s.zone,
                instance_id=s.instance_id,
                arena=s.arena,
                offset=rec.offset,
                stamp=rec.timestamp,
                second_name=who.second_name,
                log_realm=who.log_realm,
                region=who.region,
                credit=credit[0] if credit is not None else None,
                credit_offset=credit[1].offset if credit is not None else None,
                credit_at=credit[1].at if credit is not None else None,
                segment_start=s.entered,
                segment_end=now,
            )
        )

    def repeated(self, rec: Record, f: tuple[object, ...], src: str, dst: str, now: int) -> bool:
        """Whether this swing line is the second line of a swing already
        read (the beta writes a swing as `SWING_DAMAGE` and again as
        `SWING_DAMAGE_LANDED`): the other event, the same attacker, target
        and amount, at most `SWING_REPEAT_SECONDS` apart. That earlier line
        is then forgotten, so a third is counted. Only a swing naming another
        player can count, so only those are remembered (and carried to the
        next read in `ZoneState.swings`)."""
        if not any(_PLAYER_GUID.fullmatch(g) and g.upper() not in self.owners for g in (src, dst)):
            return False
        block = len(f) >= _SWING_ADVANCED + _ADVANCED_FIELDS and f[_SWING_ADVANCED] in (src, dst)
        at = _SWING_ADVANCED + (_ADVANCED_FIELDS if block else 0)
        held_amount = f[at] if len(f) > at else None
        amount = held_amount if isinstance(held_amount, str) else None
        for held in self.swings:
            event, a, b, value, when = held
            if (
                event != rec.event
                and (a, b, value) == (src, dst, amount)
                and abs(now - when) <= SWING_REPEAT_SECONDS
            ):
                self.swings.remove(held)
                return True
        self.swings.append((rec.event, src, dst, amount, now))
        return False

    # who ---------------------------------------------------------------------

    def owner_of(
        self, guid: str, flags: int | None, fields: tuple[object, ...], adv: int
    ) -> str | None:
        """The owner GUID this unit is (you) or belongs to (your pet or
        guardian), or None."""
        up = guid.upper()
        if up in self.owners:
            return up
        if flags is not None and flags & combatlog.AFFILIATION_MASK == combatlog.AFFILIATION_MINE:
            kind = flags & combatlog.TYPE_MASK
            if kind in (_TYPE_PET, _TYPE_GUARDIAN) and self.logging is not None:
                return self.logging
        owner = self.adv_owner(guid, fields, adv)
        if owner is not None and owner.upper() in self.owners:
            return owner.upper()
        return None

    @staticmethod
    def adv_owner(guid: str, fields: tuple[object, ...], adv: int) -> str | None:
        """The owner field of the advanced block when the block describes
        `guid`."""
        if len(fields) > adv + 1 and fields[adv] == guid:
            owner = fields[adv + 1]
            if isinstance(owner, str):
                return owner
        return None

    def home_of(self, owner: str) -> str | None:
        return self.homes.get(owner) or self.owners.get(owner)

    def foe(self, guid: object, name: object, flags: int | None, owner: str) -> Who | None:
        """A hostile player as a key, or None."""
        if not isinstance(guid, str) or not _PLAYER_GUID.fullmatch(guid):
            return None
        if guid.upper() in self.owners or not isinstance(name, Quoted) or flags is None:
            return None
        if flags & combatlog.TYPE_MASK != combatlog.TYPE_PLAYER:
            return None
        if flags & combatlog.AFFILIATION_MASK in (_AFFILIATION_PARTY, _AFFILIATION_RAID):
            return None  # in your group: charmed or mind-controlled, not an opponent
        return _who(name.text, self.home_of(owner), self.second_names)

    def friend(self, guid: object, name: object, flags: int | None, owner: str) -> Who | None:
        if not isinstance(guid, str) or not _PLAYER_GUID.fullmatch(guid):
            return None
        if guid.upper() in self.owners or not isinstance(name, Quoted) or flags is None:
            return None
        if flags & combatlog.TYPE_MASK != combatlog.TYPE_PLAYER:
            return None
        if flags & _REACTION_MASK != _REACTION_FRIENDLY:
            return None
        return _who(name.text, self.home_of(owner), self.second_names)

    def note_unit(self, guid: object, name: object, flags: int | None) -> None:
        if not isinstance(guid, str):
            return
        up = guid.upper()
        if up not in self.owners:
            # Only a hostile player's pet can be an opponent, so only hostile
            # players' names are remembered (and kept with the offset).
            if (
                isinstance(name, Quoted)
                and flags is not None
                and flags & _REACTION_MASK == _REACTION_HOSTILE
                and _PLAYER_GUID.fullmatch(guid)
                and _name_ok(name.text)
                and (guid in self.names or len(self.names) < MAX_NAMES)
            ):
                self.names.pop(guid, None)  # the latest seen goes last
                self.names[guid] = name.text
            return
        if (
            flags is not None
            and flags & combatlog.AFFILIATION_MASK == combatlog.AFFILIATION_MINE
            and flags & combatlog.TYPE_MASK == combatlog.TYPE_PLAYER
        ):
            self.logging = up
        if up not in self.homes and isinstance(name, Quoted):
            _, realm = _parts(name.text, self.second_names)
            if realm:
                self.homes[up] = realm

    # encounters --------------------------------------------------------------

    def close_before(self, now: int) -> None:
        keep: list[_Open] = []
        for e in self.open:
            if now - e.last > ENCOUNTER_GAP_SECONDS:
                self.finish(e)
            else:
                keep.append(e)
        self.open = keep

    def finish(self, e: _Open) -> None:
        if len(self.out) >= 2 * MAX_ENCOUNTERS:
            self.left_out += 1
            return
        self.out.append(e.done(self.spelled.get(e.owner, e.owner)))

    def encounter(self, owner: str, foe: str, now: int, aside: bool = False) -> _Open:
        # An encounter set aside (on a map the table does not hold) and an
        # open-world one are never joined.
        mine = [e for e in self.open if e.owner == owner and e.unknown_map == aside]
        for e in mine:
            if foe in e.players and e.players[foe].side == "foe":
                return e
        for e in mine:
            if now - e.last <= JOIN_SECONDS:
                return e
        if self.hard() or (self.full() and not self.open):
            raise _Full  # a new encounter waits for the next part
        if len(self.open) >= MAX_OPEN:
            oldest = min(self.open, key=lambda e: e.last)
            self.open.remove(oldest)
            self.finish(oldest)
        e = _Open(
            owner=owner,
            start=now,
            last=now,
            zone=self.state.zone,
            instance_id=self.state.instance_id,
            by_map=decided_by_map(self.state, self.maps),
            unknown_map=aside,
        )
        self.open.append(e)
        return e

    def add(self, e: _Open, guid: str, who: Who, side: Side) -> _Player | None:
        held = e.players.get(guid)
        if held is not None:
            if held.side == "ally" and side == "foe":  # a foe once is a foe
                e.sides["ally"] -= 1
                e.sides["foe"] += 1
                held.side = "foe"
            return held
        if e.sides[side] >= SIDE_MAX:
            e.left_out += 1
            return None
        player = _Player(
            key=who.key,
            name=who.name,
            realm=who.realm,
            guid=guid,
            side=side,
            second_name=who.second_name,
            log_realm=who.log_realm,
            region=who.region,
        )
        e.players[guid] = player
        e.sides[side] += 1
        self.held += 1
        return player

    def damage(self, rec: Record, now: int | None) -> None:
        f = rec.fields
        if len(f) < 8:
            return
        swing = rec.event in SWING_EVENTS
        adv = _SWING_ADVANCED if swing else _SPELL_ADVANCED
        src, src_name, src_flags = f[0], f[1], _flags(f[2])
        dst, dst_name, dst_flags = f[4], f[5], _flags(f[6])
        self.note_unit(src, src_name, src_flags)
        self.note_unit(dst, dst_name, dst_flags)
        if not isinstance(src, str) or not isinstance(dst, str):
            return
        # The second line of one swing: its killing-hit field is read below,
        # its hit is not counted again.
        again = swing and now is not None and self.repeated(rec, f, src, dst, now)
        src_owner = self.owner_of(src, src_flags, f, adv)
        dst_owner = self.owner_of(dst, dst_flags, f, adv)
        hostile_src = src_flags is not None and src_flags & _REACTION_MASK == _REACTION_HOSTILE
        hostile_dst = dst_flags is not None and dst_flags & _REACTION_MASK == _REACTION_HOSTILE
        fight: tuple[str, str, Who] | None = None
        pet_unnamed = False
        if src_owner is not None and dst_owner is None and hostile_dst:
            who = self.foe(dst, dst_name, dst_flags, src_owner)
            if who is not None:
                fight = (src_owner, dst, who)
        elif dst_owner is not None and src_owner is None and hostile_src:
            who = self.foe(src, src_name, src_flags, dst_owner)
            if who is not None:
                fight = (dst_owner, src, who)
            elif src_flags is not None and src_flags & combatlog.TYPE_MASK in (
                _TYPE_PET,
                _TYPE_GUARDIAN,
            ):
                fight, pet_unnamed = self.pets_owner(src, f, adv, dst_owner)
        you_hit = dst_owner is not None and dst.upper() == dst_owner and src_owner is None
        if you_hit and now is not None:
            hit = _Hit(
                now,
                fight[1] if fight is not None else None,
                fight[2] if fight is not None else None,
                rec.offset,
            )
            self.hit_any[dst_owner or ""] = hit
            if self.killing_hit(f, adv, src, dst):
                self.killing[dst_owner or ""] = hit
            if fight is not None and not again and self.in_match_now():
                # M22-15: who last hurt you in a battleground or arena.
                self.bg_hit[fight[0]] = hit
        if again:
            return
        if fight is None:
            if pet_unnamed and self.in_world():
                self.pet_no_owner += 1
            self.ally(src, src_name, src_flags, dst, now)
            return
        owner, foe, who = fight
        if now is None:
            self.no_time += 1
            return
        world = self.in_world()
        if world is None:
            self.no_zone += 1
            return
        aside = False
        if not world:
            s = self.state
            if not (
                self.place is None
                and not s.arena
                and (s.instance_id is None or s.instance_id not in self.pvp_maps)
                and unknown_map(s, self.maps)
            ):
                self.outside += 1
                return
            aside = True  # on a map the table does not hold: kept apart, not counted
        self.close_before(now)
        e = self.encounter(owner, foe, now, aside)  # may stop the part: count after it
        if aside:
            self.unknown += 1
            held = self.state.instance_id
            if (
                held is not None
                and held not in self.unknown_ids
                and len(self.unknown_ids) < MAX_UNKNOWN_MAPS
            ):
                self.unknown_ids.append(held)
        else:
            self.fights += 1
        e.last = max(e.last, now)
        p = self.add(e, foe, who, "foe")
        if p is not None:
            p.hits += 1
        if you_hit:
            e.last_hit = (now, foe)

    def pets_owner(
        self, pet: str, f: tuple[object, ...], adv: int, you: str
    ) -> tuple[tuple[str, str, Who] | None, bool]:
        """A hostile pet's or guardian's hit on you or your pet as a fight
        with its owner, when the advanced block names the owner and the log
        has named that player; else (None, True): not guessed."""
        owner = self.adv_owner(pet, f, adv)
        if owner is None or not _PLAYER_GUID.fullmatch(owner) or owner.upper() in self.owners:
            return None, True
        name = self.names.get(owner)
        if name is None:
            return None, True
        who = _who(name, self.home_of(you), self.second_names)
        if who is None:
            return None, True
        return (you, owner, who), False

    @staticmethod
    def killing_hit(f: tuple[object, ...], adv: int, src: str, dst: str) -> bool:
        """Whether a hit on you killed you. When the line's advanced block
        describes you (a spell, `SWING_DAMAGE_LANDED`, an environmental
        hit), its current health (the block's third field) is 0, whatever
        the overkill field says: the beta's killing `LANDED` writes -1 there
        and the launch client's fall writes 0 on a hit that did not kill
        (LAB_FORMATS §8, 2026-11-29). Otherwise (a `SWING_DAMAGE`, whose
        block describes the attacker, or no block) the overkill field is 0
        or more."""
        block = len(f) >= adv + _ADVANCED_FIELDS and f[adv] in (src, dst)
        if block and f[adv] == dst:
            return _int(f[adv + 2]) == 0
        overkill = _Reader.overkill(f, adv, src, dst)
        return overkill is not None and overkill >= 0

    def environment(self, rec: Record, now: int | None) -> None:
        """`ENVIRONMENTAL_DAMAGE` on you (a fall, lava, drowning): a hit no
        player dealt. Its advanced block describes you, and the kind of harm
        follows it, so its health field tells a killing one."""
        f = rec.fields
        if now is None or len(f) < 8 or not isinstance(f[4], str):
            return
        you = f[4].upper()
        if you not in self.owners:
            return
        hit = _Hit(now, None, None, rec.offset)
        self.hit_any[you] = hit
        block = len(f) >= _SWING_ADVANCED + _ADVANCED_FIELDS and f[_SWING_ADVANCED] == f[4]
        if block and _int(f[_SWING_ADVANCED + 2]) == 0:
            self.killing[you] = hit

    def other_killed(self, you: str, now: int, killing: _Hit | None) -> bool:
        """With no killing hit in the log: whether the last hit on you, at
        most `KILLING_HIT_SECONDS` before, was not a hostile player's (a
        creature, a guard, a fall), so no player is credited."""
        if killing is not None:
            return False
        last = self.hit_any.get(you)
        return last is not None and 0 <= now - last.at <= KILLING_HIT_SECONDS and last.guid is None

    @staticmethod
    def overkill(f: tuple[object, ...], adv: int, src: str, dst: str) -> int | None:
        """The damage line's overkill field: the third after the advanced
        block (or after the spell fields, with no block)."""
        block = len(f) >= adv + _ADVANCED_FIELDS and f[adv] in (src, dst)
        at = adv + (_ADVANCED_FIELDS if block else 0) + 2
        return _int(f[at]) if len(f) > at else None

    def ally(
        self, src: object, src_name: object, src_flags: int | None, dst: object, now: int | None
    ) -> None:
        """A friendly player's damage on an opponent of an open encounter."""
        if now is None or not self.open or not isinstance(dst, str):
            return
        for e in self.open:
            held = e.players.get(dst)
            if held is None or held.side != "foe" or now - e.last > ENCOUNTER_GAP_SECONDS:
                continue
            who = self.friend(src, src_name, src_flags, e.owner)
            if who is None or not isinstance(src, str):
                return
            p = self.add(e, src, who, "ally")
            if p is not None:
                p.hits += 1
            return

    def died(self, rec: Record, now: int | None) -> None:
        f = rec.fields
        if len(f) < 5 or now is None or not isinstance(f[4], str):
            return
        up = f[4].upper()
        if up not in self.owners:
            return
        hit = self.killing.pop(up, None)
        killing = hit if hit is not None and 0 <= now - hit.at <= KILLING_HIT_SECONDS else None
        other = self.other_killed(up, now, killing)
        self.hit_any.pop(up, None)
        if self.in_match_now():
            self.died_in_match(rec, up, now, killing, other)
            return
        for e in self.open:
            if e.owner != up or now - e.last > ENCOUNTER_GAP_SECONDS:
                continue
            recent = e.last_hit is not None and now - e.last_hit[0] <= DEATH_WINDOW_SECONDS
            killer: _Player | None = None
            if killing is not None:
                if killing.guid is not None:
                    killer = e.players.get(killing.guid)
                    if killer is not None and killer.side != "foe":
                        killer = None
                e.died = killer is not None or recent
            elif other:
                # Something else hit you last, just before: no player killed you.
                e.died = recent
            elif recent:
                assert e.last_hit is not None
                killer = e.players.get(e.last_hit[1])
                e.died = True
            if killer is not None:
                killer.killed_you = True
            if e.died:
                e.last = max(e.last, now)
            e.last_hit = None
            return

    def died_in_match(
        self,
        rec: Record,
        you: str,
        now: int,
        killing: _Hit | None,
        other: bool,
    ) -> None:
        """Your death in a battleground or arena (M22-15), credited as in the
        open world: to the hostile player whose hit was the killing one
        (`killing_hit`), else, when the log wrote no killing hit and nothing
        but a player hit you in the last `KILLING_HIT_SECONDS`, to the
        hostile player who last damaged you at most `DEATH_WINDOW_SECONDS`
        before (`last_hit`). A killing hit from anything else, or a
        creature's, a guard's or a fall's hit just before, credits no one."""
        last = self.bg_hit.pop(you, None)
        credited: tuple[Credit, _Hit] | None = None
        if killing is not None:
            if killing.guid is not None and killing.who is not None:
                credited = ("killing_hit", killing)
        elif not other and last is not None and 0 <= now - last.at <= DEATH_WINDOW_SECONDS:
            credited = ("last_hit", last)
        if credited is None or credited[1].guid is None or credited[1].who is None:
            self.bg_uncredited += 1
            if len(self.bg_unknown) < MAX_BATTLEGROUND:
                self.bg_unknown.append(
                    UncreditedDeath(
                        owner_guid=self.spelled.get(you, you),
                        at=now,
                        offset=rec.offset,
                        stamp=rec.timestamp,
                    )
                )
            return
        hit = credited[1]
        assert hit.guid is not None and hit.who is not None
        self.battleground(rec, you, now, "death", hit.guid, hit.who, credited)

    def kill(self, rec: Record, now: int | None) -> None:
        f = rec.fields
        if len(f) < 8 or now is None or not isinstance(f[0], str) or not isinstance(f[4], str):
            return
        owner = self.owner_of(f[0], _flags(f[2]), f, len(f))
        if owner is None:
            return
        if self.in_match_now():
            # M22-15: your killing blow on a hostile player there.
            flags = _flags(f[6])
            if flags is not None and flags & _REACTION_MASK == _REACTION_HOSTILE:
                who = self.foe(f[4], f[5], flags, owner)
                if who is not None:
                    self.battleground(rec, owner, now, "kill", f[4], who)
            return
        for e in self.open:
            held = e.players.get(f[4])
            if e.owner == owner and held is not None and held.side == "foe":
                held.killed_by_you = True
                e.last = max(e.last, now)
                return

    # the whole read ----------------------------------------------------------

    def entry(self, entry: Record) -> None:
        event = entry.event
        now = seconds_of(entry.timestamp)
        if event == "ZONE_CHANGE":
            self.zone(entry.fields, now)
            return
        if event == "ARENA_MATCH_START":
            entered = self.state.entered if self.state.entered is not None else now
            if self.place is not None:
                entered = None
            self.state = self.state.model_copy(update={"arena": True, "entered": entered})
            return
        if event == "ARENA_MATCH_END":
            self.leave(now)
            state = self.state.model_copy(update={"arena": False})
            if not in_match(state, self.pvp_maps, maps=self.maps):
                state = state.model_copy(update={"entered": None})
            self.state = state
            return
        if event in DAMAGE_EVENTS:
            self.damage(entry, now)
        elif event == "ENVIRONMENTAL_DAMAGE":
            self.environment(entry, now)
        elif event == "UNIT_DIED":
            self.died(entry, now)
        elif event == "PARTY_KILL":
            self.kill(entry, now)
        if now is not None and self.seg_rows and self.in_match_now():
            self.seg_last = now if self.seg_last is None else max(self.seg_last, now)

    def end(self) -> None:
        self.leave(None, left=False)
        for e in sorted(self.open, key=lambda e: e.start):
            self.finish(e)
        self.open = []
        self.out.sort(key=lambda e: (e.start, e.owner_guid))


def _length(entry: Record | Unparsed | Skipped) -> int:
    if isinstance(entry, Unparsed):
        return entry.length + len(entry.ending)
    raw = entry.raw
    try:
        size = len(raw.encode("utf-8", "surrogateescape"))
    except UnicodeEncodeError:
        size = len(raw.encode("utf-8", "surrogatepass"))
    return size + len(entry.ending)


def scan_entries(
    entries: Iterable[Record | Unparsed | Skipped],
    owners: Mapping[str, str | None],
    *,
    start: int = 0,
    state: ZoneState | None = None,
    pvp_maps: Iterable[int] = (),
    second_names: bool = False,
    maps: Mapping[int, int] | None = None,
    place: Callable[[ZoneState], bool | None] | None = None,
) -> WorldScan:
    """The open-world encounters in a log's lines (as `combatlog.read_log`
    yields them, from `start`), and your killing blows and deaths in
    battlegrounds and arenas (M22-15), for your characters' GUIDs `owners` (each
    with its realm as the lab-addon stored it, or None). `state` is where
    the log was at `start` (a read that continues); `pvp_maps` the instance
    ids of the battlegrounds and arenas the crew database keeps matches on;
    `maps` each map's `InstanceType` from the game's map table (`map_types`;
    None when it is not cached: `in_open_world` falls back to the
    difficulty).
    A last line with no line break (still being written) is not read, and
    `end` is its offset, so the next read takes it whole. A read that
    holds `MAX_ENCOUNTERS` or `MAX_READ_PLAYERS` stops at the first line
    with no encounter open, and at twice either bound before the line that
    would start one (`more`, `end` that line's offset). `place`, when
    given, decides instead of the open-world rule where a fight counts,
    from where the log is (`ZoneState`); a fight it answers False for is
    counted in `outside_world` (M22-05: a battleground's own fights)."""
    reader = _Reader(owners, state, frozenset(pvp_maps), second_names, maps, place)
    lines = unparsed = bad = 0
    end = start
    more = False
    for entry in entries:
        if entry.ending == "":
            end = entry.offset  # still being written: the next read takes it
            break
        if reader.full() and not reader.open:
            end, more = entry.offset, True
            break
        if isinstance(entry, Record):
            try:
                reader.entry(entry)
            except _Full:
                end, more = entry.offset, True  # this line starts the next part
                break
            except Exception:  # a line's content never stops a read
                bad += 1
        elif isinstance(entry, Unparsed):
            unparsed += 1
        lines += 1
        end = entry.offset + _length(entry)
    reader.end()
    return WorldScan(
        start=start,
        end=end,
        state=reader.final_state(),
        encounters=reader.out,
        battleground=reader.bg,
        battleground_deaths_uncredited=reader.bg_uncredited,
        battleground_uncredited=reader.bg_unknown,
        battleground_left_out=reader.bg_left_out,
        more=more,
        lines=lines,
        unparsed=unparsed,
        bad_lines=bad,
        fights=reader.fights,
        outside_world=reader.outside,
        unknown_map=reader.unknown,
        unknown_maps=reader.unknown_ids,
        no_zone=reader.no_zone,
        no_time=reader.no_time,
        pet_hits_no_owner=reader.pet_no_owner,
        left_out=reader.left_out,
    )


# ─── the byte test (`skip=`) ─────────────────────────────────────────────────

_DAMAGE_BYTES = frozenset(e.encode("ascii") for e in DAMAGE_EVENTS)
_PLAYER = b"Player-"
_HEX_BYTES = re.compile(rb"0x[0-9A-Fa-f]{1,8}")
_MINE_PLAYER = (combatlog.AFFILIATION_MASK | combatlog.TYPE_MASK, 0x1 | 0x400)


class _Skipper:
    """Which damage lines can be left untokenized: every `Player-` in the
    line is one of your GUIDs (so it names no other player and can be no
    fight and no ally's damage), the line is not a hit on you (your killing
    hit is read from those), and reading it would teach the reader nothing:
    it does not change who is logging, and it is not the first line naming
    one of your characters with a realm. The skipper follows those two
    facts line by line in the order the reader sees them; a line it cannot
    split for sure (a quoted name holding a comma) is read, and makes who
    is logging unknown to it until the next line that says, so that line
    is read too."""

    def __init__(self, owners: Iterable[str], state: ZoneState | None) -> None:
        # As the reader starts from `state` (`_Reader.__init__`).
        self.mine = frozenset(g.upper().encode("ascii", "replace") for g in owners)
        held = state.logging.upper().encode("ascii", "replace") if state and state.logging else None
        self.logging = held if held in self.mine else None
        homes = state.homes if state else {}
        self.named = {g.upper().encode("ascii", "replace") for g in homes} & self.mine

    def _learns(self, guid: bytes, name: bytes, flags: bytes) -> bool:
        up = guid.upper()
        if up not in self.mine:
            return False
        learned = False
        if up not in self.named and b"-" in name and name.split(b"-")[1].strip(b'"'):
            self.named.add(up)
            learned = True
        value = int(flags, 16) if _HEX_BYTES.fullmatch(flags) else None
        if value is not None and value & _MINE_PLAYER[0] == _MINE_PLAYER[1] and up != self.logging:
            self.logging = up
            learned = True
        return learned

    def __call__(self, event: bytes, data: bytes) -> bool:
        if event not in _DAMAGE_BYTES:
            return False
        sep = data.find(b"  ")
        f = data[sep + 2 :].split(b",", 9)
        if len(f) < 9 or not (_quoted(f[2]) and _quoted(f[6])):
            self.logging = None
            return False
        learned = self._learns(f[1], f[2], f[3])
        learned = self._learns(f[5], f[6], f[7]) or learned
        if learned or f[5].upper() in self.mine:
            return False
        at = data.find(_PLAYER)
        while at != -1:
            end = data.find(b",", at)
            if data[at : len(data) if end == -1 else end].upper() not in self.mine:
                return False
            at = data.find(_PLAYER, at + len(_PLAYER))
        return True


def _quoted(field: bytes) -> bool:
    return field == b"nil" or (len(field) >= 2 and field[:1] == b'"' and field[-1:] == b'"')


def read_world(
    path: Path | str,
    owners: Mapping[str, str | None],
    *,
    start: int = 0,
    state: ZoneState | None = None,
    pvp_maps: Iterable[int] = (),
    second_names: bool = False,
    maps: Mapping[int, int] | None = None,
    place: Callable[[ZoneState], bool | None] | None = None,
) -> WorldScan:
    """`scan_entries` on the log at `path`, read-only from `start`, with
    only `WORLD_EVENTS` tokenized, and of their damage lines only those
    `_Skipper` cannot leave out. It finds what a read of every line finds."""
    skip: Callable[[bytes, bytes], bool] = _Skipper(owners, state)
    return scan_entries(
        combatlog.read_log(path, events=WORLD_EVENTS, start=start, skip=skip),
        owners,
        start=start,
        state=state,
        pvp_maps=pvp_maps,
        second_names=second_names,
        maps=maps,
        place=place,
    )
