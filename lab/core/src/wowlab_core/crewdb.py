"""crewdb: wowlab's own database of the crew book (docs/LAB_PLAN.md §21.3,
ADR-0039, M20-01).

The crew book in the game's `WowLab.lua` is bounded and drops its oldest
unrated players when full; this database keeps everything a sync has seen,
for good. One SQLite file per book, at
`<user data>/wowlab/crew/<flavor folder>/<account folder>.sqlite`, made on
the first sync, never inside an install (L1) and never in the repository.
It is primary data, not a cache: nothing here is shared with `db2lake`,
whose tables can always be fetched again.

What holds it (§21.3):

- **The file.** `STRICT` tables, a fixed `application_id`, `secure_delete`
  on and the rollback journal (no write-ahead log). The folder is 0700 and
  every file 0600 whatever the umask (POSIX; on Windows the user's folder
  is private by its inherited access list). The path is built from the
  discovered folder names only, each a single path component, and must
  resolve under wowlab's `crew/` folder.
- **SQL.** Every statement is a module-level constant string (or a value of
  a module-level dict of constant strings) with bound parameters; nothing
  read from a book or typed by the player is ever part of a statement. A
  static test reads this file and fails on a statement built any other way.
- **The sync** (rules 1 to 6): a player in the saved file is added or
  updated, a player only in the database stays; rating and note come from
  the saved file; `first` takes the earlier time and `last` the later; each
  counter is added to by the difference from the value the saved file
  showed at the last sync, or by the whole value when the saved file's is
  lower (the game dropped the player and started again); one transaction;
  an unreadable book syncs nothing (the caller never gets this far); a copy
  is kept before the database's own schema changes.
- **What a sync will not take.** The book is checked whole first
  (`check_book`), and a book that is not the one the database knows, or
  that wowlab's own journal shows was put back (`snap restore`, `undo`,
  `sv merge`) since the last sync, is held: synced only by hand, after a
  plan and a yes.
- **Copies.** The three newest daily copies are kept beside the file.
- **Two syncs at once** are settled by SQLite's lock: the second waits
  `LOCK_WAIT_SECONDS` and then answers from the database as it is.

It reads the install only through the bytes its caller hands it, reads
`guard`'s journal through `guard.history()` (never writing it) and imports
no network module (ADR-0036 term 1).
"""

from __future__ import annotations

import bisect
import contextlib
import dataclasses
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from wowlab_core import (
    charname,
    combatlog,
    crewbook,
    crewchat,
    crewedit,
    guard,
    layout,
    links,
    nemesis,
    snapshot,
    spy,
    worldpvp,
)
from wowlab_core.errors import WowlabError
from wowlab_core.region import Region, region_of

# ─── constants ───────────────────────────────────────────────────────────────

SCHEMA = 11
"""The database's own schema (`PRAGMA user_version`)."""
APPLICATION_ID = 0x574C4342  # "WLCB": wowlab crew book
"""`PRAGMA application_id` of every crew database; `_SQL_SET_APP_ID` holds
the same number, which a test checks."""
FOLDER = "crew"
SUFFIX = ".sqlite"
LOCK_WAIT_SECONDS = 5.0
"""How long a sync waits for another one's lock before it answers from the
database as it is."""
DAILY_COPIES = 3

# What a sync will take (§21.3, "The book is checked whole").
MAX_PLAYERS = 20_000
MAX_MATCHES = 500
MATCH_SIDE_MAX = 100
"""At most this many keys on each side of one match: the largest
battleground side is 40 players, with room to spare."""
ROWS_UNKEYED_MAX = 2 * MATCH_SIDE_MAX
"""At most this many scoreboard rows of one match counted as not kept
(`rows_unkeyed`, M24-02): both sides' limit together."""
KEY_MAX_BYTES = 256
TEXT_MAX_BYTES = 256  # class, role, guild, instance name
NOTE_MAX_BYTES = 2000  # §20.1 (2,000 since 2026-11-20), as `crewedit.NOTE_MAX_BYTES`
COUNTER_MAX = 10_000_000
LEVEL_MAX = 1_000
TIME_MIN = 1_072_915_200  # 2004-01-01 00:00 UTC
TIME_MAX = 4_102_444_800  # 2100-01-01 00:00 UTC
TIME_AHEAD = 30 * 86_400
"""How far past this computer's clock a time in a book may be: a later one
would pin a row's `last` for good, so its entry is left out."""
# What M20-11 records of each player (§21.2, as built; M20-12).
GUID_MAX_BYTES = 128
"""The game's id of a character is about 20 characters of ASCII."""


def guid_kept(guid: str | None) -> bool:
    """Whether a GUID is one a sync keeps and links by: in the client's
    shape (`crewbook.GUID_SHAPE`) and within `GUID_MAX_BYTES`. Any other is
    dropped (the rest of the player synced) and counted (§21.3)."""
    return crewbook.guid_shaped(guid) and guid is not None and len(guid) <= GUID_MAX_BYTES


HONOR_LEVEL_MAX = 100_000
SCORE_FIELDS_MAX = 64
"""At most this many fields in one player's scoreboard line (the client's
row has about 20)."""
SCORE_NAME_MAX_BYTES = 64
SCORE_NUMBER_MAX = 10**15
"""The largest number, either sign, a scoreboard field may hold (damage
done in one long match stays far below it)."""

_PRIVATE_MODES = os.name == "posix"
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)
_DAILY = re.compile(r"\.daily-([0-9]{4}-[0-9]{2}-[0-9]{2})\Z")
_BEFORE_SCHEMA = re.compile(r"\.before-schema-[0-9]+\Z")
# The labels the crew write commands give their write-gate changes:
# "crew forget (3 players)", "crew rate (1 player)", "crew note (1 player)".
# Also `crew send` with its count (M22-04), which writes only the
# records for the game's tooltip beside the book and leaves the book as it is.
_CREW_WRITE = re.compile(r"crew (forget|rate|note|send) \([0-9]+ players?\)\Z")
# The label of `crew send` alone: its undo takes out only the records it
# wrote beside the book, so that undo leaves the book as the last sync saw
# it, when nothing changed the file between the send and the undo (guard's
# undo does not check that: `_wrote_book` compares the hashes).
_CREW_SEND = re.compile(r"crew send \([0-9]+ players?\)\Z")

# ─── SQL: constant strings only ──────────────────────────────────────────────

_SQL_READ_APP_ID = "PRAGMA application_id"
_SQL_READ_VERSION = "PRAGMA user_version"
_SQL_COUNT_OBJECTS = "SELECT count(*) FROM sqlite_master"
_SQL_SECURE_DELETE = "PRAGMA secure_delete = ON"
_SQL_JOURNAL_MODE = "PRAGMA journal_mode = DELETE"
_SQL_FOREIGN_KEYS = "PRAGMA foreign_keys = ON"
_SQL_TRUSTED_SCHEMA = "PRAGMA trusted_schema = OFF"
_SQL_SET_APP_ID = "PRAGMA application_id = 1464615746"
_SQL_SET_VERSION: dict[int, str] = {
    1: "PRAGMA user_version = 1",
    2: "PRAGMA user_version = 2",
    3: "PRAGMA user_version = 3",
    4: "PRAGMA user_version = 4",
    5: "PRAGMA user_version = 5",
    6: "PRAGMA user_version = 6",
    7: "PRAGMA user_version = 7",
    8: "PRAGMA user_version = 8",
    9: "PRAGMA user_version = 9",
    10: "PRAGMA user_version = 10",
    11: "PRAGMA user_version = 11",
}
_SQL_BEGIN = "BEGIN IMMEDIATE"
_SQL_COMMIT = "COMMIT"
_SQL_ROLLBACK = "ROLLBACK"

_SQL_CREATE: tuple[str, ...] = (
    "CREATE TABLE players ("
    " player_key TEXT PRIMARY KEY NOT NULL,"
    " name TEXT NOT NULL,"
    " realm TEXT NOT NULL,"
    " class TEXT,"
    " level INTEGER,"
    " role TEXT,"
    " guild TEXT,"
    " met INTEGER NOT NULL DEFAULT 0,"
    " first_at INTEGER,"
    " last_at INTEGER,"
    " where_name TEXT,"
    " where_id INTEGER,"
    " rating TEXT CHECK (rating IN ('good', 'bad')),"
    " note TEXT,"
    " allied INTEGER NOT NULL DEFAULT 0,"
    " faced INTEGER NOT NULL DEFAULT 0,"
    " allied_won INTEGER NOT NULL DEFAULT 0,"
    " faced_won INTEGER NOT NULL DEFAULT 0,"
    " pvp_last INTEGER,"
    " pvp_map TEXT,"
    " pvp_side TEXT CHECK (pvp_side IN ('with', 'against')),"
    " met_seen INTEGER NOT NULL DEFAULT 0,"
    " allied_seen INTEGER NOT NULL DEFAULT 0,"
    " faced_seen INTEGER NOT NULL DEFAULT 0,"
    " allied_won_seen INTEGER NOT NULL DEFAULT 0,"
    " faced_won_seen INTEGER NOT NULL DEFAULT 0,"
    " in_book INTEGER NOT NULL DEFAULT 0,"
    " marks_changed INTEGER NOT NULL,"
    " marks_agreed INTEGER NOT NULL,"
    " rating_own INTEGER NOT NULL DEFAULT 0 CHECK (rating_own IN (0, 1)),"
    " note_own INTEGER NOT NULL DEFAULT 0 CHECK (note_own IN (0, 1)),"
    " guid TEXT,"
    " race TEXT,"
    " faction TEXT,"
    " spec TEXT,"
    " honor_level INTEGER,"
    " score TEXT,"
    " score_at INTEGER,"
    " resolved_name TEXT,"
    " resolved_realm TEXT,"
    " resolved_eighth INTEGER,"
    " resolved_at INTEGER"
    ") STRICT",
    "CREATE INDEX players_last ON players (last_at)",
    "CREATE INDEX players_rating ON players (rating)",
    "CREATE INDEX players_faced ON players (faced)",
    "CREATE INDEX players_allied ON players (allied)",
    "CREATE INDEX players_guid ON players (guid)",
    "CREATE TABLE matches ("
    " match_id INTEGER PRIMARY KEY,"
    " at INTEGER NOT NULL,"
    " map TEXT,"
    " map_id INTEGER NOT NULL,"
    " kind TEXT NOT NULL CHECK (kind IN ('bg', 'arena')),"
    " won INTEGER CHECK (won IN (0, 1)),"
    " shuffle INTEGER NOT NULL DEFAULT 0 CHECK (shuffle IN (0, 1)),"
    " rows_unkeyed INTEGER CHECK (rows_unkeyed >= 0)"
    ") STRICT",
    "CREATE UNIQUE INDEX matches_at_map ON matches (at, map_id)",
    "CREATE TABLE match_players ("
    " match_id INTEGER NOT NULL REFERENCES matches (match_id) ON DELETE CASCADE,"
    " player_key TEXT NOT NULL,"
    " side TEXT NOT NULL CHECK (side IN ('team', 'foes')),"
    " PRIMARY KEY (match_id, player_key)"
    ") STRICT",
    "CREATE INDEX match_players_match ON match_players (match_id)",
    "CREATE INDEX match_players_key ON match_players (player_key)",
    "CREATE TABLE meta (name TEXT PRIMARY KEY NOT NULL, value ANY) STRICT",
    "CREATE TABLE world_logs ("
    " log_id INTEGER PRIMARY KEY,"
    " path TEXT NOT NULL,"
    " head_sha256 TEXT NOT NULL,"
    " size INTEGER NOT NULL,"
    " read_to INTEGER NOT NULL,"
    " state TEXT,"
    " scanned_at INTEGER NOT NULL"
    ") STRICT",
    "CREATE UNIQUE INDEX world_logs_path ON world_logs (path)",
    "CREATE INDEX world_logs_head ON world_logs (head_sha256)",
    "CREATE TABLE world_encounters ("
    " encounter_id INTEGER PRIMARY KEY,"
    " log_id INTEGER,"
    " owner_guid TEXT NOT NULL,"
    " start_at INTEGER NOT NULL,"
    " end_at INTEGER NOT NULL,"
    " zone TEXT,"
    " instance_id INTEGER,"
    " died INTEGER NOT NULL CHECK (died IN (0, 1)),"
    " by_map INTEGER NOT NULL DEFAULT 0 CHECK (by_map IN (0, 1, 2))"
    ") STRICT",
    "CREATE INDEX world_encounters_start ON world_encounters (start_at)",
    "CREATE TABLE world_encounter_players ("
    " encounter_id INTEGER NOT NULL"
    " REFERENCES world_encounters (encounter_id) ON DELETE CASCADE,"
    " player_key TEXT NOT NULL,"
    " guid TEXT,"
    " side TEXT NOT NULL CHECK (side IN ('foe', 'ally')),"
    " hits INTEGER NOT NULL,"
    " killed_by_you INTEGER NOT NULL CHECK (killed_by_you IN (0, 1)),"
    " killed_you INTEGER NOT NULL CHECK (killed_you IN (0, 1)),"
    " PRIMARY KEY (encounter_id, player_key)"
    ") STRICT",
    "CREATE INDEX world_encounter_players_key ON world_encounter_players (player_key)",
    "CREATE TABLE log_names ("
    " player_key TEXT PRIMARY KEY NOT NULL,"
    " second_name TEXT,"
    " realm TEXT,"
    " region TEXT"
    ") STRICT",
    "CREATE TABLE spy_sightings ("
    " player_key TEXT NOT NULL,"
    " seen_by TEXT NOT NULL,"
    " at INTEGER NOT NULL,"
    " zone TEXT,"
    " sub_zone TEXT,"
    " map_id INTEGER,"
    " map_x REAL,"
    " map_y REAL,"
    " level INTEGER,"
    " level_guessed INTEGER CHECK (level_guessed IN (0, 1)),"
    " class TEXT,"
    " race TEXT,"
    " faction TEXT,"
    " guild TEXT,"
    " is_enemy INTEGER CHECK (is_enemy IN (0, 1)),"
    " PRIMARY KEY (player_key, seen_by, at)"
    ") STRICT",
    "CREATE INDEX spy_sightings_key_at ON spy_sightings (player_key, at)",
    "CREATE TABLE spy_players ("
    " player_key TEXT NOT NULL,"
    " seen_by TEXT NOT NULL,"
    " in_spy INTEGER NOT NULL CHECK (in_spy IN (0, 1)),"
    " kos INTEGER NOT NULL DEFAULT 0 CHECK (kos IN (0, 1)),"
    " kos_added INTEGER,"
    " wins INTEGER NOT NULL DEFAULT 0,"
    " losses INTEGER NOT NULL DEFAULT 0,"
    " wins_seen INTEGER NOT NULL DEFAULT 0,"
    " losses_seen INTEGER NOT NULL DEFAULT 0,"
    " PRIMARY KEY (player_key, seen_by)"
    ") STRICT",
    "CREATE TABLE spy_fights ("
    " fight_id INTEGER PRIMARY KEY,"
    " player_key TEXT NOT NULL,"
    " seen_by TEXT NOT NULL,"
    " at INTEGER NOT NULL,"
    " result TEXT NOT NULL CHECK (result IN ('win', 'loss', 'probable_win')),"
    " how TEXT,"
    " map_id INTEGER,"
    " x REAL,"
    " y REAL"
    ") STRICT",
    "CREATE UNIQUE INDEX spy_fights_one ON spy_fights (seen_by, at, player_key, result)",
    "CREATE INDEX spy_fights_key ON spy_fights (player_key)",
    "CREATE TABLE bg_kills ("
    " kill_id INTEGER PRIMARY KEY,"
    " log_id INTEGER NOT NULL,"
    " line_offset INTEGER NOT NULL,"
    " line_time TEXT NOT NULL,"
    " owner_guid TEXT NOT NULL,"
    " at INTEGER NOT NULL,"
    " kind TEXT NOT NULL CHECK (kind IN ('kill', 'death')),"
    " player_key TEXT NOT NULL,"
    " guid TEXT,"
    " zone TEXT,"
    " instance_id INTEGER,"
    " arena INTEGER NOT NULL CHECK (arena IN (0, 1)),"
    " credit TEXT CHECK (credit IN ('killing_hit', 'last_hit')),"
    " credit_offset INTEGER,"
    " credit_at INTEGER,"
    " segment_start INTEGER,"
    " segment_end INTEGER"
    ") STRICT",
    "CREATE INDEX bg_kills_key ON bg_kills (player_key)",
    "CREATE TABLE bg_unknown_deaths ("
    " death_id INTEGER PRIMARY KEY,"
    " log_id INTEGER NOT NULL,"
    " line_offset INTEGER NOT NULL,"
    " owner_guid TEXT NOT NULL,"
    " at INTEGER NOT NULL"
    ") STRICT",
    "CREATE TABLE chat_whispers ("
    " whisper_id INTEGER PRIMARY KEY,"
    " at INTEGER NOT NULL,"
    " dir TEXT NOT NULL CHECK (dir IN ('in', 'out')),"
    " player_key TEXT NOT NULL,"
    " guid TEXT,"
    " text TEXT NOT NULL"
    ") STRICT",
    "CREATE UNIQUE INDEX chat_whispers_one ON chat_whispers (at, dir, player_key, text)",
    "CREATE INDEX chat_whispers_key ON chat_whispers (player_key)",
    "CREATE TABLE chat_invites ("
    " at INTEGER NOT NULL,"
    " player_key TEXT NOT NULL,"
    " guid TEXT,"
    " PRIMARY KEY (at, player_key)"
    ") STRICT",
    "CREATE INDEX chat_invites_key ON chat_invites (player_key)",
    "CREATE TABLE chat_trades ("
    " trade_id INTEGER PRIMARY KEY,"
    " player_key TEXT NOT NULL,"
    " guid TEXT,"
    " first_at INTEGER NOT NULL,"
    " last_at INTEGER NOT NULL,"
    " times INTEGER NOT NULL,"
    " text TEXT NOT NULL,"
    " items TEXT NOT NULL"
    ") STRICT",
    "CREATE UNIQUE INDEX chat_trades_one ON chat_trades (player_key, text)",
    "CREATE INDEX chat_trades_last ON chat_trades (last_at)",
)

# Statements that move the database from schema n to n + 1, after a copy of
# it is kept beside it (rule 6, `_migrate`).
#
# 1 -> 2 (M20-02, fix round 2): whether the rating, and separately the note,
# is the database's own (given at the desk, not yet agreed with the saved
# file). Schema 1 knew it for the row only (`marks_changed > marks_agreed`):
# such a row's two fields both start as its own, and the next sync gives up
# each one that equals the saved file's value (`_merged`); a row that agreed
# keeps neither.
#
#
# 2 -> 3 (M20-12): what M20-11 records of each player (the GUID, race,
# faction, spec, honor level and the latest scoreboard line, kept as JSON
# text with its time), an index on the GUID (one player met under two
# names, §21.3), and whether a match is a solo shuffle. A shuffle is an
# arena, so it is kept as `kind` `arena` with `shuffle` 1: a CHECK cannot be
# widened in place, and rebuilding `matches` would cascade into
# `match_players`. Every new column starts empty (0 for `shuffle`).
#
# 3 -> 4 (M20-18): world PvP from the combat log, in tables of its own,
# never in `matches` or the four counters: the logs read (by path, the hash
# of the first line, the size, and the offset read to, with where the log
# was at that offset), the encounters, and each player's part in one. The
# statements are `_SQL_CREATE`'s own, which a test checks.
#
# 4 -> 5 (M21-02): what a combat log's four-part unit name gives besides
# the key (`<First>-<Second>-<Realm>-<Region>`, the launch client's): the
# second name, the realm and the region as written, one row per key the
# log named so, in a table of its own (`log_names`). A row of the beta's
# three-part names has none, so its key's second part stays a realm.
#
# 5 -> 6 (M22-22): how an open-world encounter's place was judged
# (`by_map`): 0 by the zone line's difficulty, which a dungeon's line can
# share (no map table yet); 1 the open world by the game's map table; 2 set
# aside: its map is not in the table that was read, so it is kept but
# counted nowhere (likely a map a hotfix added, which the published table
# lacks: once its log is gone nothing could rebuild it). Every stored
# encounter starts as 0: the database cannot read the table, which is
# build-keyed and fetched by the caller, so the step only adds the column,
# after the `.before-schema-5` copy. `recheck_world`, run by `crew
# scan-log` once the table is read, judges each 0 and 2 again: the open
# world is marked 1, a map the table does not hold 2, and only a map the
# table names as an instance is deleted. Running it again changes nothing. An encounter a read keeps while the table is missing is
# marked the same way, so it is checked once the table is there.
#
# 6 -> 7 (M21-12): what the lab-addon's book (schema 3) asked the game for a
# player's GUID: the name in the in-game form, the realm with it, the eighth
# value (probably the level, not yet confirmed) and when it was asked. Every
# new column starts empty. The book's region is a `meta` row, not a column.
#
# 7 -> 8 (M22-02): what the Spy addon saw, in three tables of its own,
# each keyed by the player and the character whose Spy file it came from
# (`seen_by`: `<realm or digits folder>/<character folder>`), every value
# Spy's own:
#
# - `spy_sightings`: one row per sighting Spy kept, by its time (`at`,
#   Spy's `time`): the place it recorded (zone, subzone, map and position,
#   where the recording character stood), the level (and whether Spy only
#   guessed it), class, race, faction, guild and whether the game called
#   them hostile. Spy keeps one row per player and moves its time at each
#   sighting, so each sync that finds a new time adds a row.
# - `spy_players`: per player and character, whether Spy's list holds them
#   now (`in_spy`), whether they are on its kill-on-sight list (`kos`, with
#   when they were added), and Spy's own counts of your killing blows on
#   them (`wins`) and your deaths it put down to them (`losses`), each added up
#   across syncs beside the value Spy showed at the last one (`*_seen`), as
#   the crew book's counters are.
# - `spy_fights`: one row per fight Spy's `Encounters` list kept (its time,
#   result, how it was counted, and where the recording character stood),
#   one more source of the record against each player (`nemesis`).
#
# Every table starts empty, filled by the next sync. The statements are
# `_SQL_CREATE`'s own, which a test checks.
#
# 8 -> 9 (M22-15): your killing blows and deaths between you and other
# players in battlegrounds and arenas, read from the combat log by `crew
# scan-log` (`bg_kills`, one row per log line): the log (`log_id`, a
# `world_logs` row), the line's byte offset and its time as the log wrote
# it (so each one is traced to its line), which of your characters, when,
# `kill` (yours on them) or `death` (theirs on you), the player and the
# place; for a death, how it was credited (`killing_hit` or `last_hit`)
# and the crediting hit's offset and time; and the stay in the battleground
# it was read in (its start and end, which decide the match it joins).
# `bg_unknown_deaths` keeps the time and line of each death there that no
# player was credited with (a guard, a fall), names no one, and only stops
# a Spy guess at that death being counted as one. Never in `matches` or the four counters: which kept match one
# belongs to is found when the record is read (`_bg_split`), by map and
# time, so a match synced later still takes it. The table starts empty; a
# log read before is not read again, so only what later reads find is
# kept. The statements are `_SQL_CREATE`'s own, which a test checks.
#
# 9 -> 10 (M22-12): the chat the crew book keeps from its schema 4, each
# kind behind its own in-game switch: `chat_whispers` (each whisper in or
# out: its time, direction, the other player and the text, unique by all
# four, so a sync that reads it again adds nothing), `chat_invites` (each
# group invite: its time and the inviter) and `chat_trades` (each
# Trade-channel line that named an item link, one row per player and text:
# the first and last time it was said, how often, and its items as JSON
# text, `[[id, name], ...]`). Each value was checked against the addon's
# bounds when the book was read (`crewchat`). The tables start empty; the
# next sync fills them. Each keeps at most its `MAX_CHAT_*`, the oldest
# dropped first. The statements are `_SQL_CREATE`'s own, which a test
# checks.
#
# 10 -> 11 (M24-02): how many of a match's scoreboard rows the lab-addon
# kept no key for (`rows_unkeyed`, the book's own count, the player's own
# row left out), so `crew matches` can tell a match whose sides are empty
# because no row could be keyed from one with no one in it. A match synced
# before has none (NULL) until a later sync reads the same match in the
# book again and fills it (`_write`); a stored count is never changed.
#
# Keyed by (schema it starts from, order within the step); each value one
# constant statement, so the static check reads every one.
_MIGRATIONS: dict[tuple[int, int], str] = {
    (1, 1): "ALTER TABLE players ADD COLUMN rating_own INTEGER NOT NULL DEFAULT 0"
    " CHECK (rating_own IN (0, 1))",
    (1, 2): "ALTER TABLE players ADD COLUMN note_own INTEGER NOT NULL DEFAULT 0"
    " CHECK (note_own IN (0, 1))",
    (1, 3): "UPDATE players SET rating_own = (marks_changed > marks_agreed),"
    " note_own = (marks_changed > marks_agreed)",
    (2, 1): "ALTER TABLE players ADD COLUMN guid TEXT",
    (2, 2): "ALTER TABLE players ADD COLUMN race TEXT",
    (2, 3): "ALTER TABLE players ADD COLUMN faction TEXT",
    (2, 4): "ALTER TABLE players ADD COLUMN spec TEXT",
    (2, 5): "ALTER TABLE players ADD COLUMN honor_level INTEGER",
    (2, 6): "ALTER TABLE players ADD COLUMN score TEXT",
    (2, 7): "ALTER TABLE players ADD COLUMN score_at INTEGER",
    (2, 8): "CREATE INDEX players_guid ON players (guid)",
    (2, 9): "ALTER TABLE matches ADD COLUMN shuffle INTEGER NOT NULL DEFAULT 0"
    " CHECK (shuffle IN (0, 1))",
    (3, 1): "CREATE TABLE world_logs ("
    " log_id INTEGER PRIMARY KEY,"
    " path TEXT NOT NULL,"
    " head_sha256 TEXT NOT NULL,"
    " size INTEGER NOT NULL,"
    " read_to INTEGER NOT NULL,"
    " state TEXT,"
    " scanned_at INTEGER NOT NULL"
    ") STRICT",
    (3, 2): "CREATE UNIQUE INDEX world_logs_path ON world_logs (path)",
    (3, 3): "CREATE INDEX world_logs_head ON world_logs (head_sha256)",
    (3, 4): "CREATE TABLE world_encounters ("
    " encounter_id INTEGER PRIMARY KEY,"
    " log_id INTEGER,"
    " owner_guid TEXT NOT NULL,"
    " start_at INTEGER NOT NULL,"
    " end_at INTEGER NOT NULL,"
    " zone TEXT,"
    " instance_id INTEGER,"
    " died INTEGER NOT NULL CHECK (died IN (0, 1))"
    ") STRICT",
    (3, 5): "CREATE INDEX world_encounters_start ON world_encounters (start_at)",
    (3, 6): "CREATE TABLE world_encounter_players ("
    " encounter_id INTEGER NOT NULL"
    " REFERENCES world_encounters (encounter_id) ON DELETE CASCADE,"
    " player_key TEXT NOT NULL,"
    " guid TEXT,"
    " side TEXT NOT NULL CHECK (side IN ('foe', 'ally')),"
    " hits INTEGER NOT NULL,"
    " killed_by_you INTEGER NOT NULL CHECK (killed_by_you IN (0, 1)),"
    " killed_you INTEGER NOT NULL CHECK (killed_you IN (0, 1)),"
    " PRIMARY KEY (encounter_id, player_key)"
    ") STRICT",
    (3, 7): "CREATE INDEX world_encounter_players_key ON world_encounter_players (player_key)",
    (4, 1): "CREATE TABLE log_names ("
    " player_key TEXT PRIMARY KEY NOT NULL,"
    " second_name TEXT,"
    " realm TEXT,"
    " region TEXT"
    ") STRICT",
    (5, 1): "ALTER TABLE world_encounters ADD COLUMN by_map INTEGER NOT NULL DEFAULT 0"
    " CHECK (by_map IN (0, 1, 2))",
    (6, 1): "ALTER TABLE players ADD COLUMN resolved_name TEXT",
    (6, 2): "ALTER TABLE players ADD COLUMN resolved_realm TEXT",
    (6, 3): "ALTER TABLE players ADD COLUMN resolved_eighth INTEGER",
    (6, 4): "ALTER TABLE players ADD COLUMN resolved_at INTEGER",
    (7, 1): "CREATE TABLE spy_sightings ("
    " player_key TEXT NOT NULL,"
    " seen_by TEXT NOT NULL,"
    " at INTEGER NOT NULL,"
    " zone TEXT,"
    " sub_zone TEXT,"
    " map_id INTEGER,"
    " map_x REAL,"
    " map_y REAL,"
    " level INTEGER,"
    " level_guessed INTEGER CHECK (level_guessed IN (0, 1)),"
    " class TEXT,"
    " race TEXT,"
    " faction TEXT,"
    " guild TEXT,"
    " is_enemy INTEGER CHECK (is_enemy IN (0, 1)),"
    " PRIMARY KEY (player_key, seen_by, at)"
    ") STRICT",
    (7, 2): "CREATE INDEX spy_sightings_key_at ON spy_sightings (player_key, at)",
    (7, 3): "CREATE TABLE spy_players ("
    " player_key TEXT NOT NULL,"
    " seen_by TEXT NOT NULL,"
    " in_spy INTEGER NOT NULL CHECK (in_spy IN (0, 1)),"
    " kos INTEGER NOT NULL DEFAULT 0 CHECK (kos IN (0, 1)),"
    " kos_added INTEGER,"
    " wins INTEGER NOT NULL DEFAULT 0,"
    " losses INTEGER NOT NULL DEFAULT 0,"
    " wins_seen INTEGER NOT NULL DEFAULT 0,"
    " losses_seen INTEGER NOT NULL DEFAULT 0,"
    " PRIMARY KEY (player_key, seen_by)"
    ") STRICT",
    (7, 4): "CREATE TABLE spy_fights ("
    " fight_id INTEGER PRIMARY KEY,"
    " player_key TEXT NOT NULL,"
    " seen_by TEXT NOT NULL,"
    " at INTEGER NOT NULL,"
    " result TEXT NOT NULL CHECK (result IN ('win', 'loss', 'probable_win')),"
    " how TEXT,"
    " map_id INTEGER,"
    " x REAL,"
    " y REAL"
    ") STRICT",
    (7, 5): "CREATE UNIQUE INDEX spy_fights_one ON spy_fights (seen_by, at, player_key, result)",
    (7, 6): "CREATE INDEX spy_fights_key ON spy_fights (player_key)",
    (8, 1): "CREATE TABLE bg_kills ("
    " kill_id INTEGER PRIMARY KEY,"
    " log_id INTEGER NOT NULL,"
    " line_offset INTEGER NOT NULL,"
    " line_time TEXT NOT NULL,"
    " owner_guid TEXT NOT NULL,"
    " at INTEGER NOT NULL,"
    " kind TEXT NOT NULL CHECK (kind IN ('kill', 'death')),"
    " player_key TEXT NOT NULL,"
    " guid TEXT,"
    " zone TEXT,"
    " instance_id INTEGER,"
    " arena INTEGER NOT NULL CHECK (arena IN (0, 1)),"
    " credit TEXT CHECK (credit IN ('killing_hit', 'last_hit')),"
    " credit_offset INTEGER,"
    " credit_at INTEGER,"
    " segment_start INTEGER,"
    " segment_end INTEGER"
    ") STRICT",
    (8, 2): "CREATE INDEX bg_kills_key ON bg_kills (player_key)",
    (8, 3): "CREATE TABLE bg_unknown_deaths ("
    " death_id INTEGER PRIMARY KEY,"
    " log_id INTEGER NOT NULL,"
    " line_offset INTEGER NOT NULL,"
    " owner_guid TEXT NOT NULL,"
    " at INTEGER NOT NULL"
    ") STRICT",
    (9, 1): "CREATE TABLE chat_whispers ("
    " whisper_id INTEGER PRIMARY KEY,"
    " at INTEGER NOT NULL,"
    " dir TEXT NOT NULL CHECK (dir IN ('in', 'out')),"
    " player_key TEXT NOT NULL,"
    " guid TEXT,"
    " text TEXT NOT NULL"
    ") STRICT",
    (9, 2): "CREATE UNIQUE INDEX chat_whispers_one ON chat_whispers (at, dir, player_key, text)",
    (9, 3): "CREATE INDEX chat_whispers_key ON chat_whispers (player_key)",
    (9, 4): "CREATE TABLE chat_invites ("
    " at INTEGER NOT NULL,"
    " player_key TEXT NOT NULL,"
    " guid TEXT,"
    " PRIMARY KEY (at, player_key)"
    ") STRICT",
    (9, 5): "CREATE INDEX chat_invites_key ON chat_invites (player_key)",
    (9, 6): "CREATE TABLE chat_trades ("
    " trade_id INTEGER PRIMARY KEY,"
    " player_key TEXT NOT NULL,"
    " guid TEXT,"
    " first_at INTEGER NOT NULL,"
    " last_at INTEGER NOT NULL,"
    " times INTEGER NOT NULL,"
    " text TEXT NOT NULL,"
    " items TEXT NOT NULL"
    ") STRICT",
    (9, 7): "CREATE UNIQUE INDEX chat_trades_one ON chat_trades (player_key, text)",
    (9, 8): "CREATE INDEX chat_trades_last ON chat_trades (last_at)",
    (10, 1): "ALTER TABLE matches ADD COLUMN rows_unkeyed INTEGER CHECK (rows_unkeyed >= 0)",
}

_SQL_META_ALL = "SELECT name, value FROM meta"
_SQL_META_SET = (
    "INSERT INTO meta (name, value) VALUES (?, ?) "
    "ON CONFLICT (name) DO UPDATE SET value = excluded.value"
)
_SQL_PLAYERS_ALL = (
    "SELECT player_key, name, realm, class, level, role, guild, met, first_at, last_at,"
    " where_name, where_id, rating, note, met_seen, in_book, marks_changed, marks_agreed,"
    " rating_own, note_own, allied, faced, allied_won, faced_won, pvp_last, pvp_map,"
    " pvp_side, allied_seen, faced_seen, allied_won_seen, faced_won_seen, guid, race,"
    " faction, spec, honor_level, score, score_at, resolved_name, resolved_realm,"
    " resolved_eighth, resolved_at"
    " FROM players"
)
_SQL_PLAYER_INSERT = (
    "INSERT INTO players (player_key, name, realm, class, level, role, guild, met, first_at,"
    " last_at, where_name, where_id, rating, note, met_seen, in_book, marks_changed,"
    " marks_agreed, rating_own, note_own, allied, faced, allied_won, faced_won, pvp_last,"
    " pvp_map, pvp_side, allied_seen, faced_seen, allied_won_seen, faced_won_seen, guid,"
    " race, faction, spec, honor_level, score, score_at, resolved_name, resolved_realm,"
    " resolved_eighth, resolved_at)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,"
    " ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_SQL_PLAYER_UPDATE = (
    "UPDATE players SET name = ?, realm = ?, class = ?, level = ?, role = ?, guild = ?,"
    " met = ?, first_at = ?, last_at = ?, where_name = ?, where_id = ?, rating = ?,"
    " note = ?, met_seen = ?, in_book = ?, marks_changed = ?, marks_agreed = ?,"
    " rating_own = ?, note_own = ?, allied = ?, faced = ?, allied_won = ?, faced_won = ?,"
    " pvp_last = ?, pvp_map = ?, pvp_side = ?, allied_seen = ?, faced_seen = ?,"
    " allied_won_seen = ?, faced_won_seen = ?, guid = ?, race = ?, faction = ?, spec = ?,"
    " honor_level = ?, score = ?, score_at = ?, resolved_name = ?, resolved_realm = ?,"
    " resolved_eighth = ?, resolved_at = ?"
    " WHERE player_key = ?"
)
# Matches (§21.3 rule 3, M20-09): one row per match, told apart by `at` and
# `map_id` (a unique index), and one row per player in it.
_SQL_MATCH_IDS = "SELECT at, map_id FROM matches"
_SQL_MATCH_INSERT = (
    "INSERT INTO matches (at, map, map_id, kind, won, shuffle, rows_unkeyed)"
    " VALUES (?, ?, ?, ?, ?, ?, ?)"
)
# Schema 11: a match synced before it gets the book's count of the
# scoreboard rows not kept when a later sync reads the same match again
# (`_write`); a count already stored is never changed.
_SQL_MATCH_UNKEYED_FILL = (
    "UPDATE matches SET rows_unkeyed = ? WHERE at = ? AND map_id = ? AND rows_unkeyed IS NULL"
)
_SQL_MATCH_PLAYER_INSERT = "INSERT INTO match_players (match_id, player_key, side) VALUES (?, ?, ?)"
_SQL_MATCHES_ALL = (
    "SELECT match_id, at, map, map_id, kind, won, shuffle, rows_unkeyed FROM matches"
    " ORDER BY at DESC, match_id DESC"
)
_SQL_MATCHES_OF = (
    "SELECT match_id, at, map, map_id, kind, won, shuffle, rows_unkeyed FROM matches"
    " WHERE match_id IN"
    " (SELECT match_id FROM match_players WHERE player_key = ?)"
    " ORDER BY at DESC, match_id DESC"
)
_SQL_MATCH_PLAYERS_OF = (
    "SELECT match_id, player_key, side FROM match_players WHERE match_id IN"
    " (SELECT match_id FROM match_players WHERE player_key = ?)"
    " ORDER BY match_id, rowid"
)
_SQL_MATCH_PLAYERS_ALL = (
    "SELECT match_id, player_key, side FROM match_players ORDER BY match_id, rowid"
)
_SQL_MATCH_KEYS = "SELECT DISTINCT player_key FROM match_players"
# `crew list --map`: a `LIKE` with `\` as its escape, the text's own `\`,
# `%` and `_` escaped (`_like`).
_SQL_KEYS_ON_MAP = (
    "SELECT DISTINCT match_players.player_key FROM match_players"
    " JOIN matches ON matches.match_id = match_players.match_id"
    " WHERE matches.map LIKE ? ESCAPE '\\'"
)

# The `meta` row that keeps the region the lab-addon's book recorded (M21-12).
BOOK_REGION_META = "book_region"
# ... and when the book first recorded it (fix round 1).
BOOK_REGION_AT_META = "book_region_at"

# ─── errors and models ───────────────────────────────────────────────────────


class CrewDbError(WowlabError):
    """The crew database cannot be used: a path outside wowlab's `crew/`
    folder, a file that is not a crew database, one written by a newer
    wowlab. The message is in the player's words and quotes nothing from a
    book."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Target(_Model):
    """The book a sync reads and the database it fills: the install root
    (resolved), the flavor folder and its path, the game account folder, and
    `WowLab.lua`'s path relative to the flavor folder."""

    install_root: str
    flavor_folder: str
    flavor_path: str
    account: str
    file: str


NamesFrom = Literal["game", "log", "borrowed", "spy", "key"]
RegionFrom = Literal["log", "book", "borrowed", "settings"]

# One profile link of a player (M21-05): an address, or why there is none.
type ProfileLink = links.Link | links.NoLink


class CrewSpy(_Model):
    """What the Spy addon saw of a player (M22-02), every value Spy's own
    (`source` is always `spy`), from the `Spy.lua` of each of the account's
    characters that a sync read.

    The latest sighting: when Spy last saw them (`last_seen`, Spy's `time`),
    which character's Spy saw them (`seen_by`, `<realm or digits
    folder>/<character folder>`), and what Spy kept with that time: the
    place it recorded (`zone`, `sub_zone`, `map_id` and the position on
    that map, `map_x` and `map_y`, from 0 to 1), which is where *your*
    character stood, never theirs, and can be older than `last_seen` (Spy
    writes it only when it first notices the player after losing sight of
    them, and inside an instance names the instance as the zone and keeps
    the map and position it had); their level (`level_guessed`: Spy only
    guessed it), class, race, faction and guild; and whether the game
    called them hostile to that character (`is_enemy`, not a faction).
    `sightings` counts the sightings the database keeps, one for each time
    a sync found Spy's time moved.

    Across the account's characters: `kos`, on a kill-on-sight list in Spy
    at the last sync (`kos_added`, the earliest time one of them was
    added); `wins` and `losses`, Spy's own counts of your killing blows on
    them and of your deaths it put down to them (some guessed from who had you
    targeted), added up across syncs and never lowered; `in_spy`, whether
    a Spy list read at the last sync still holds them (Spy drops a player
    not seen for 90 days by default, and one seen as friendly). `fights`:
    the fights Spy's lists kept with them (some only in that list, with no
    sighting); `losses_guessed`: the losses among them that Spy only
    guessed, from who had you targeted when you died; `fights_in_matches`:
    those within a kept battleground or arena match against them whose
    killing blows count in that match's fight; `fights_in_logged_matches`
    (M22-15): those within a kept match whose combat log wowlab read, whose
    killing blows the log's replace."""

    source: Literal["spy"] = "spy"
    last_seen: int | None = None
    seen_by: str | None = None
    zone: str | None = None
    sub_zone: str | None = None
    map_id: int | None = None
    map_x: float | None = None
    map_y: float | None = None
    level: int | None = None
    level_guessed: bool | None = None
    class_token: str | None = None
    race: str | None = None
    faction: str | None = None
    guild: str | None = None
    is_enemy: bool | None = None
    sightings: int = 0
    kos: bool = False
    kos_added: int | None = None
    wins: int = 0
    losses: int = 0
    in_spy: bool = False
    fights: int = 0
    losses_guessed: int = 0
    # Of `fights`, those in a battleground or arena match wowlab keeps with
    # them on the other side: counted in that match's fight, as its killing
    # blows, not as fights of their own.
    fights_in_matches: int = 0
    # M22-15: of `fights`, those in a kept match whose combat log wowlab
    # read: part of that match's fight, whose killing blows come from the
    # log instead, so these are not counted (and not in `fights_in_matches`).
    fights_in_logged_matches: int = 0


class CrewRow(crewbook.CrewPlayer):
    """One player as wowlab's crew database keeps them: the fields of the
    book's record (`CrewPlayer`), and whether the game's list held them at
    the last sync (`in_game_list`; false: the game dropped or forgot them,
    and only the database keeps them)."""

    in_game_list: bool = True
    # Whether the game's list never gave them (M22-02): no group, no match,
    # never in the list; only a combat log or the Spy addon named them.
    never_in_game_list: bool = False
    # One player met under two names (§21.3, M20-12): the other stored keys
    # the database keeps with the same GUID, the game's id of a character
    # (a rename or a realm move gives a new key, not a new id). Rows are not
    # merged; each lists the others.
    also_known_as: list[str] = Field(default_factory=list)
    # The record against them (M22-03, `nemesis`): fights, first and latest
    # fight, the fights per source, and two parts kept apart: `personal`
    # (killing blows each way, nemesis) and `team` (match wins and losses
    # against their side, rival team); added up from the matches and
    # open-world encounters the database keeps (`fights` lists the rows).
    # None (`null` in JSON) for a player with no fight.
    record: nemesis.Record | None = None
    # The record with and against (§21.2, §21.3): matches on your side and
    # against you, and of each the ones your side won, as the database adds
    # them up across syncs; and the latest match the saved file named.
    allied: int = 0
    faced: int = 0
    allied_won: int = 0
    faced_won: int = 0
    pvp_last: int | None = None
    pvp_map: str | None = None
    pvp_side: crewbook.PvpSide | None = None
    # The open world (§21.3, M20-18), from the combat log and never in the
    # counts above: the encounters they fought you in (`world_faced`) and
    # fought beside you in (`world_allied`), your killing blows on them and
    # theirs on you, the first and latest of those encounters and the
    # latest one's zone. An encounter on a map wowlab keeps a battleground
    # or arena match on is left out.
    world_faced: int = 0
    world_allied: int = 0
    world_kills: int = 0
    world_deaths: int = 0
    world_first: int | None = None
    world_last: int | None = None
    world_zone: str | None = None
    # Links out (M21-02): the player's names and region, from the key
    # (`charname.key_names`). The client reports a Forever character's
    # second name in the slot where retail reports the realm, so on a
    # flavor whose characters have second names the key is
    # `<First>-<Second>`: `first_name` and `second_name` are its two parts
    # and `realm` is None. Elsewhere the key is `<Name>-<Realm>`:
    # `first_name` is the name, `second_name` None and `realm` the realm
    # part as stored. A name part that already holds a space is split
    # there. `game_name` is the in-game form, `<First> <Second>` or the name.
    # `region` (`us`, `eu`, `kr`, `tw` or `cn`; None when there is none) is
    # the region the flavor's Config.wtf names (its `portal` setting as the
    # client last wrote it; the report's `region_absent` says why it is
    # None): wowlab assumes every player is in your region (not yet
    # confirmed). A player a combat log named in four parts (the launch
    # client's `<First>-<Second>-<Realm>-<Region>`) takes the region and
    # realm that name gave, kept in `log_names` (`region_from` `log`); the
    # beta's three-part names left the region empty.
    game_name: str = ""
    realm: str | None = None
    first_name: str = ""
    second_name: str | None = None
    region: Region | None = None
    # Where `region` came from (M21-02, M21-12), first that gives one:
    # `log`, a combat log's unit name for this player (the launch client's
    # writes one); `book`, the region the lab-addon's crew book recorded
    # from the game (`GetCurrentRegionName()`), for a player the game's
    # list gave or the Spy addon saw (M22-02); `borrowed`, a
    # combat-log-only player's, from the row with the same GUID that the
    # game's list gave (`borrowed_from`); `settings`, the flavor's
    # Config.wtf; None when there is no region.
    region_from: RegionFrom | None = None
    # Where `first_name`, `second_name` and `game_name` came from (M21-12),
    # first that gives them: `game`, the name the game gave for the
    # player's GUID when the lab-addon asked (`resolved_name`, the in-game
    # form; `realm` is then `resolved_realm` when not empty); `log`, a
    # combat log's four-part unit name; `borrowed`, a combat-log-only
    # player's, from the row with the same GUID that the game's list gave
    # (`borrowed_from`; `realm` stays the one this row's own key gave);
    # `spy`, the two parts of the key the Spy addon keeps the player under
    # (`<First>-<Second>` on a flavor whose characters have second names),
    # for a player the game's list never gave whom Spy saw (M22-02); `key`,
    # the stored key's two parts.
    names_from: NamesFrom = "key"
    # The stored key the names or the region were borrowed from (M21-12);
    # None when nothing was borrowed.
    borrowed_from: str | None = None
    # When the crew book first recorded the region (fix round 1), for a
    # region from the book or borrowed from it; None otherwise.
    region_recorded_at: int | None = None
    # The book's region and the settings' region when they differ (fix
    # round 1): then `region` is None for a row whose region would come from
    # either, since wowlab cannot tell which is right. Empty otherwise.
    region_conflict: list[Region] = Field(default_factory=list)
    # Links out (M21-05): the player's profile pages, as `links.profiles`
    # builds them from `first_name`, `second_name` and `region` for the
    # flavor's game version: the armory, the Journey Companion and
    # Raider.IO, in that order, each an address or why there is none. Built
    # by the crew commands, which know the game version; empty in a row
    # read without one, and in `crew list --json --no-links`. Never a ForeverTwinking link: those are the
    # player's own, pasted for their own characters (M21-03).
    links: list[ProfileLink] = Field(default_factory=list)
    # What the Spy addon saw of them (M22-02, `CrewSpy`): the latest
    # sighting and its place, the kill-on-sight mark, Spy's own counts.
    # None for a player Spy never saw.
    spy: CrewSpy | None = None
    # The player's portrait (M22-10): an address on Blizzard's render host
    # that a saved Blizzard profile of this player holds (`bnet`, fetched
    # only on the player's click), checked by `pictures.portrait_url`; None
    # when no profile is saved or it holds no portrait. Never made up from
    # a name. Set by the crew commands, with `links`.
    portrait: str | None = None


class CrewMatchRow(_Model):
    """One match wowlab's crew database keeps (§21.3): `at` (time() of the
    game's read), the map's name and id as the client gave them, `kind`
    (`bg`, `arena` or `shuffle`), `won` (whether your side won; None when
    the client gave no winner, and always for a shuffle), and the stored
    keys on your side (`team`) and against you (`foes`) that the database
    still holds. A solo shuffle has no sides: everyone in it is in `team`
    and `foes` is empty."""

    at: int
    map: str | None
    map_id: int
    kind: crewbook.MatchKind
    won: bool | None
    team: list[str]
    foes: list[str]
    # M24-02: the book's count of this match's scoreboard rows the lab-addon
    # dropped for an incomplete name (no second part and no realm to add),
    # the player's own row left out. It covers those rows only: a row with
    # no name, an empty one or the client's unknown-object text is dropped
    # without being counted. None when the book gave no count: the lab-addon
    # leaves it out when every row was kept, a match recorded before the
    # addon counted (M21-11) has none, and a match synced by a wowlab older
    # than schema 11 has none until a later sync reads it again.
    rows_unkeyed: int | None = None


SyncState = Literal[
    "synced", "unchanged", "held", "declined", "skipped", "refused", "elsewhere", "not_run"
]
HoldReason = Literal["other_book", "put_back", "journal_unreadable", "journal_record_gone"]


class SyncPlan(_Model):
    """What a sync would change: players added and updated, ratings and
    notes changed on players the database already keeps (of those, the ones
    removed: `ratings_removed`, `notes_removed`), players the game's list no
    longer holds, and matches added (none from a schema 1 book).
    `ratings_kept` and `notes_kept` count the players the game's list had
    dropped and holds again whose rating (note) given at the desk the
    database kept, the saved file having none (M20-02)."""

    players_added: int
    players_updated: int
    ratings_changed: int
    notes_changed: int
    left_game_list: int
    matches_added: int = 0
    ratings_removed: int = 0
    notes_removed: int = 0
    ratings_kept: int = 0
    notes_kept: int = 0
    # M22-12: whispers, invites and Trade lines new to the database.
    messages_added: int = 0


class SyncOutcome(_Model):
    """What a sync did. `state`: `synced` (written), `unchanged` (nothing
    new), `held` (not run: see `held`), `declined` (held, shown by hand and
    not confirmed), `skipped` (another sync held the lock), `refused` (the
    book failed the whole-book check), `elsewhere` (a database for this book
    exists for another install root or flavor folder: `crew sync --adopt`),
    `not_run` (no book to sync). `words` is one sentence in the player's
    words; `plan` what it changed or would change; `database` the file."""

    state: SyncState
    words: str
    held: list[HoldReason] = Field(default_factory=list)
    plan: SyncPlan | None = None
    database: str | None = None
    left_out: int = 0
    """Entries of the book not synced because they could not be read or are
    outside what a sync takes (each listed as unread); every other entry is
    synced."""
    matches_left_out: int = 0
    """Entries of the book's `matches` not synced because they could not be
    read or are outside what a sync takes; every other match is synced."""
    ids_left_out: int = 0
    """Synced players whose GUID was not in the client's shape: the GUID
    was not kept (nor used to link names), the rest of the player was."""


class AdoptOutcome(_Model):
    """What `crew sync --adopt` did: the database it took (`moved_from`,
    None when it stayed where it was) and the install root and flavor folder
    it was filled from before (`was_root`, `was_flavor_folder`)."""

    database: str
    moved_from: str | None
    was_root: str | None
    was_flavor_folder: str | None
    words: str


# ─── the path ────────────────────────────────────────────────────────────────


def crew_root() -> Path:
    """`<user data>/wowlab/crew`, read at call time. On Windows the local,
    not the roaming, application data folder (`platformdirs`' default)."""
    return snapshot.user_data_dir() / FOLDER


def _component(name: str, what: str) -> str:
    bad = (
        not name
        or name in (".", "..")
        or "\x00" in name
        or "/" in name
        or "\\" in name
        or (os.altsep is not None and os.altsep in name)
    )
    if bad:
        raise CrewDbError(
            f"The {what} folder's name cannot be part of a path in wowlab's crew folder, so "
            "wowlab keeps no crew database for it. Nothing was written."
        )
    return name


def _under_crew(path: Path, *, depth: int) -> Path:
    """`path`, refused unless it resolves to exactly `depth` folders below
    the resolved `crew/` folder (a link anywhere on the way is refused)."""
    root = Path(os.path.realpath(crew_root()))
    real = Path(os.path.realpath(path))
    try:
        rel = real.relative_to(root)
    except ValueError:
        rel = None
    if rel is None or len(rel.parts) != depth or real != root.joinpath(*path.parts[-depth:]):
        raise CrewDbError(
            f"{path} would lead outside wowlab's crew folder ({crew_root()}), so wowlab does "
            "not use it. Nothing was written."
        )
    return path


def database_path(flavor_folder: str, account: str) -> Path:
    """The crew database of one game account in one flavor folder, built
    from the two discovered folder names only and checked to resolve under
    `crew/` (§21.3)."""
    path = (
        crew_root()
        / _component(flavor_folder, "flavor")
        / (_component(account, "game account") + SUFFIX)
    )
    return _under_crew(path, depth=2)


def _private_folder(folder: Path) -> None:
    """Make `crew/` and `folder` (one below it) 0700 whatever the umask."""
    snapshot.make_private_dirs(folder)
    if _PRIVATE_MODES:
        for f in (crew_root(), folder):
            st = os.lstat(f)
            if not stat.S_ISDIR(st.st_mode):
                raise CrewDbError(f"{f} is not a folder. Nothing was written.")
            if stat.S_IMODE(st.st_mode) != 0o700:
                f.chmod(0o700)


def _private_file(path: Path) -> None:
    """Make a new, empty file at `path` with mode 0600 whatever the umask;
    one already there is set to 0600."""
    with contextlib.suppress(FileExistsError):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_BINARY, 0o600)
        os.close(fd)
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode):
        raise CrewDbError(f"{path} is not a regular file. Nothing was written.")
    if _PRIVATE_MODES and stat.S_IMODE(st.st_mode) != 0o600:
        path.chmod(0o600)


# ─── opening ─────────────────────────────────────────────────────────────────


def _newer(path: Path, version: int) -> CrewDbError:
    return CrewDbError(
        f"The crew database {path} was written by a newer wowlab (its version {version}; this "
        f"wowlab reads version {SCHEMA}). Nothing was read or written: update wowlab to use it."
    )


def _not_ours(path: Path) -> CrewDbError:
    return CrewDbError(
        f"{path} is not a crew database wowlab made, so wowlab does not read or change it. "
        "Nothing was written."
    )


def _connect(path: Path) -> sqlite3.Connection:
    try:
        conn = sqlite3.connect(path, timeout=LOCK_WAIT_SECONDS, isolation_level=None)
    except sqlite3.Error as exc:
        raise CrewDbError(f"The crew database {path} cannot be opened ({exc}).") from exc
    return conn


def _check(conn: sqlite3.Connection, path: Path) -> int:
    """The database's schema, after its `application_id` is checked; 0 for
    an empty file. Reads only."""
    try:
        app_id = conn.execute(_SQL_READ_APP_ID).fetchone()[0]
        version = conn.execute(_SQL_READ_VERSION).fetchone()[0]
        objects = conn.execute(_SQL_COUNT_OBJECTS).fetchone()[0]
    except sqlite3.DatabaseError as exc:
        if "locked" in str(exc):
            raise
        raise _not_ours(path) from exc
    if app_id == 0 and version == 0 and objects == 0:
        return 0
    if app_id != APPLICATION_ID:
        raise _not_ours(path)
    if version > SCHEMA:
        raise _newer(path, version)
    return int(version)


def _settings(conn: sqlite3.Connection) -> None:
    conn.execute(_SQL_SECURE_DELETE)
    conn.execute(_SQL_JOURNAL_MODE).fetchall()
    conn.execute(_SQL_FOREIGN_KEYS)
    conn.execute(_SQL_TRUSTED_SCHEMA)


@contextlib.contextmanager
def _transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """One transaction under the write lock (`BEGIN IMMEDIATE`): committed
    when the block ends, rolled back on any error."""
    conn.execute(_SQL_BEGIN)
    try:
        yield
    except BaseException:
        with contextlib.suppress(sqlite3.Error):
            conn.execute(_SQL_ROLLBACK)
        raise
    conn.execute(_SQL_COMMIT)


def _copy(conn: sqlite3.Connection, dest: Path) -> None:
    """A whole copy of the database at `dest`, 0600, put in place at once."""
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
    with contextlib.suppress(FileNotFoundError):
        tmp.unlink()
    _private_file(tmp)
    try:
        out = sqlite3.connect(tmp, isolation_level=None)
        try:
            conn.backup(out)
        finally:
            out.close()
        if _PRIVATE_MODES:
            tmp.chmod(0o600)
        tmp.replace(dest)
    except FileNotFoundError:
        # Another run cleared it as a leftover: no copy this time, made at
        # the next sync instead.
        with contextlib.suppress(OSError):
            tmp.unlink()
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


def _migrate(conn: sqlite3.Connection, path: Path, version: int) -> None:
    """Bring a database of an older schema up to `SCHEMA`, after a copy of
    it is kept beside it (rule 6)."""
    if version >= SCHEMA:
        return
    _copy(conn, path.with_name(f"{path.name}.before-schema-{version}"))
    with _transaction(conn):
        for step in range(version, SCHEMA):
            for name in sorted(k for k in _MIGRATIONS if k[0] == step):
                conn.execute(_MIGRATIONS[name])
            if step == 4:
                _requeue_launch_logs(conn)
            conn.execute(_SQL_SET_VERSION[step + 1])


def _requeue_launch_logs(conn: sqlite3.Connection) -> int:
    """4 -> 5 (M21-02): queue for a new read every combat log an earlier
    wowlab read in the launch client's four-part name form, whose players
    it keyed `<First>-<Second><Realm>` (the second name and the realm run
    together). A log is of that form when a unit name its stored read state
    remembers (`ZoneState.names`, the latest hostile players' names) has
    four or more parts and its flavor folder (the log's `Logs/` folder's
    parent) names characters by second name (`layout.has_second_names`,
    the signal `crew scan-log` uses; L6). A beta log's three-part names, and
    any log of another flavor, are left as they are.

    A queued log must still be the same file: one at its stored path whose
    first line hashes to the stored `head_sha256`. Its encounters and their
    players' parts are then deleted, and its row kept (path and first line)
    with offset 0, no state and `scanned_at` 0, so the next `crew scan-log`
    reads it from its start under the new keys and says so
    (`WorldOutcome.read_again`). Of the players its parts named, a row no
    longer held by anything (never in the game's list, no group, no match,
    no rating or note, no other encounter) is deleted; no other row is
    touched. A launch-form log that is gone from its path or is no longer
    the same log is not read again: nothing of it is deleted, its row is
    marked (`scanned_at` -1) and the next scan says once that its players
    keep the old key. Run inside the migration's transaction, after the
    `.before-schema-4` copy; running it again changes nothing. Returns how
    many logs it queued."""
    queued = 0
    held: set[str] = set()
    flavors: dict[Path, bool] = {}
    for log_id, path, head_sha, text in conn.execute(_SQL_REQUEUE_LOG_STATES).fetchall():
        state = _state_of(text)
        if state is None or not isinstance(path, str):
            continue
        if not any(len(n.split("-")) >= 4 for n in state.names.values()):
            continue
        log_path = Path(path)
        flavor = log_path.parent.parent
        if flavor not in flavors:
            flavors[flavor] = _names_by_second_name(flavor)
        if not flavors[flavor]:
            continue
        if not _same_log(log_path, head_sha):
            conn.execute(_SQL_REQUEUE_MARK_NOT_REREAD, (log_id,))
            continue
        held.update(str(k) for (k,) in conn.execute(_SQL_REQUEUE_PART_KEYS, (log_id,)))
        conn.execute(_SQL_REQUEUE_DROP_PARTS, (log_id,))
        conn.execute(_SQL_REQUEUE_DROP_ENCOUNTERS, (log_id,))
        conn.execute(_SQL_REQUEUE_RESET_LOG, (log_id,))
        queued += 1
    for key in sorted(held):
        conn.execute(_SQL_REQUEUE_DROP_LOG_ONLY_PLAYER, (key,))
    return queued


def _carry_marks(
    conn: sqlite3.Connection,
    rows: dict[str, _Row],
    seen: dict[str, tuple[worldpvp.WorldPlayer, str]],
) -> tuple[int, int]:
    """(carried, not carried): for each player this read named in four
    parts (`seen`: key to the player and their GUID), the rating and note
    an earlier wowlab kept under their old launch-log key,
    `<First>-<Second><Realm>` (second name and realm run together, spaces
    and hyphens dropped), moved onto the full-name key (M21-02). Only from
    an old row the game's list never gave, with a rating or a note and the
    same GUID, and only when that GUID names exactly one other key, this
    one, which has no rating or note of its own; the old row is then
    deleted unless an encounter or a match still holds it. Any other such
    old row stays as it is and is counted as not carried."""
    carried = not_carried = 0
    for key, (p, guid) in seen.items():
        second = p.second_name or ""
        old_key = f"{p.name}-{worldpvp.normalize_realm(second + (p.log_realm or ''))}"
        old = rows.get(old_key)
        new = rows.get(key)
        if old_key == key or old is None or new is None or _from_book(old):
            continue
        if old.rating is None and old.note is None:
            continue
        if old.guid != guid:
            continue
        others = [str(k) for (k,) in conn.execute(_SQL_KEYS_OF_GUID, (guid, old_key))]
        if others != [key] or new.rating is not None or new.note is not None:
            not_carried += 1
            continue
        conn.execute(
            _SQL_CARRY_MARKS,
            (
                old.rating,
                old.note,
                old.rating_own,
                old.note_own,
                old.marks_changed,
                old.marks_agreed,
                key,
            ),
        )
        rows[key] = dataclasses.replace(
            new,
            rating=old.rating,
            note=old.note,
            rating_own=old.rating_own,
            note_own=old.note_own,
            marks_changed=old.marks_changed,
            marks_agreed=old.marks_agreed,
        )
        if not conn.execute(_SQL_HELD_ELSEWHERE, (old_key, old_key)).fetchone()[0]:
            conn.execute(_SQL_FORGET_PLAYER, (old_key,))
            conn.execute(_SQL_FORGET_LOG_NAMES, (old_key,))
            del rows[old_key]
        carried += 1
    return carried, not_carried


def _names_by_second_name(flavor: Path) -> bool:
    """Whether the flavor folder at `flavor` names its characters by first
    and second name, read from its folders; no when it cannot be read."""
    try:
        return layout.has_second_names(layout.Layout(flavor))
    except (OSError, ValueError, WowlabError):
        return False


def _same_log(path: Path, head_sha: object) -> bool:
    """Whether the file at `path` is the log a row records: its first line
    hashes to `head_sha`. No when it is gone or cannot be read."""
    try:
        _, head = combatlog.head(path)
    except (OSError, ValueError, WowlabError):
        return False
    return isinstance(head_sha, str) and hashlib.sha256(head).hexdigest() == head_sha


def _create(conn: sqlite3.Connection) -> None:
    with _transaction(conn):
        if conn.execute(_SQL_COUNT_OBJECTS).fetchone()[0]:
            return  # another wowlab made it meanwhile
        conn.execute(_SQL_SET_APP_ID)
        for statement in _SQL_CREATE:
            conn.execute(statement)
        conn.execute(_SQL_SET_VERSION[SCHEMA])


def _open(path: Path, *, create: bool) -> sqlite3.Connection | None:
    """The database at `path`, checked and at `SCHEMA`; None when there is
    none and `create` is false. A newer or foreign file is refused before
    anything is written."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        st = None
    if st is not None and (not stat.S_ISREG(st.st_mode) or st.st_nlink > 1):
        # SQLite writes the file in place: a second hard link could be
        # anyone's file, so it is never opened.
        raise _not_ours(path)
    if st is None and not create:
        return None
    if create:
        # Made private, or set back to private when something widened it.
        _private_folder(path.parent)
        _private_file(path)
        _clear_temps(path)
    conn = _connect(path)
    try:
        version = _check(conn, path)
        _settings(conn)
        if version == 0:
            _create(conn)
        else:
            _migrate(conn, path, version)
    except BaseException:
        conn.close()
        raise
    return conn


# ─── reading ─────────────────────────────────────────────────────────────────


@dataclasses.dataclass
class _Row:
    key: str
    name: str
    realm: str
    class_token: str | None
    level: int | None
    role: str | None
    guild: str | None
    met: int
    first: int | None
    last: int | None
    where: str | None
    where_id: int | None
    rating: str | None
    note: str | None
    met_seen: int
    in_book: int
    marks_changed: int
    marks_agreed: int
    # Whether the rating, and the note, is the database's own: given at the
    # desk to a player the game's list had dropped, not since agreed with the
    # saved file (§21.3, decision 20). A field written through the saved
    # file is never the database's own.
    rating_own: int = 0
    note_own: int = 0
    # The four counters of §21.2 (each added up across syncs as `met` is,
    # beside the value the saved file showed at the last sync) and the
    # latest match the saved file named.
    allied: int = 0
    faced: int = 0
    allied_won: int = 0
    faced_won: int = 0
    pvp_last: int | None = None
    pvp_map: str | None = None
    pvp_side: str | None = None
    allied_seen: int = 0
    faced_seen: int = 0
    allied_won_seen: int = 0
    faced_won_seen: int = 0
    # What M20-11 records (M20-12): each as of the latest group or match
    # that gave it, and the latest scoreboard line as JSON text with its
    # time.
    guid: str | None = None
    race: str | None = None
    faction: str | None = None
    spec: str | None = None
    honor_level: int | None = None
    score: str | None = None
    score_at: int | None = None
    # What the lab-addon asked the game for the player's GUID (M21-12, book
    # schema 3): the latest answer the saved file gave.
    resolved_name: str | None = None
    resolved_realm: str | None = None
    resolved_eighth: int | None = None
    resolved_at: int | None = None

    def values(self) -> tuple[object, ...]:
        return (
            self.name,
            self.realm,
            self.class_token,
            self.level,
            self.role,
            self.guild,
            self.met,
            self.first,
            self.last,
            self.where,
            self.where_id,
            self.rating,
            self.note,
            self.met_seen,
            self.in_book,
            self.marks_changed,
            self.marks_agreed,
            self.rating_own,
            self.note_own,
            self.allied,
            self.faced,
            self.allied_won,
            self.faced_won,
            self.pvp_last,
            self.pvp_map,
            self.pvp_side,
            self.allied_seen,
            self.faced_seen,
            self.allied_won_seen,
            self.faced_won_seen,
            self.guid,
            self.race,
            self.faction,
            self.spec,
            self.honor_level,
            self.score,
            self.score_at,
            self.resolved_name,
            self.resolved_realm,
            self.resolved_eighth,
            self.resolved_at,
        )


def _rows(conn: sqlite3.Connection) -> dict[str, _Row]:
    return {r[0]: _Row(*r) for r in conn.execute(_SQL_PLAYERS_ALL)}


def _meta(conn: sqlite3.Connection) -> dict[str, object]:
    return {str(name): value for name, value in conn.execute(_SQL_META_ALL)}


def _score_text(score: crewbook.CrewScore | None) -> str | None:
    """A scoreboard line's fields as the database keeps them: JSON text, in
    the order the client gave them; None for no line."""
    if score is None:
        return None
    return json.dumps(score.values, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _score_of(text: str | None, at: int | None) -> crewbook.CrewScore | None:
    """The line a row keeps, read back; None for none, and for text that is
    not the JSON object a sync wrote (never raised: a row stays readable)."""
    if text is None:
        return None
    try:
        loaded = json.loads(text)
    except ValueError:
        return None
    if not isinstance(loaded, dict):
        return None
    values = {
        str(k): v
        for k, v in loaded.items()
        if isinstance(v, (bool, int, str)) or (isinstance(v, float) and math.isfinite(v))
    }
    return crewbook.CrewScore(at=at, values=values)


def _aliases(rows: Sequence[_Row]) -> dict[str, list[str]]:
    """For each stored key, the other keys with the same GUID (§21.3: one
    player met under two names), in the order of the keys."""
    by_guid: dict[str, list[str]] = {}
    for r in sorted(rows, key=lambda r: r.key):
        if guid_kept(r.guid):
            assert r.guid is not None
            by_guid.setdefault(r.guid, []).append(r.key)
    out: dict[str, list[str]] = {}
    for r in rows:
        if r.guid is not None and r.guid in by_guid:
            out[r.key] = [k for k in by_guid[r.guid] if k != r.key]
    return out


@dataclasses.dataclass(frozen=True)
class _Naming:
    """A row's names and region, and where each came from (M21-12)."""

    names: charname.KeyNames
    names_from: NamesFrom = "key"
    region: Region | None = None
    region_from: RegionFrom | None = None
    borrowed_from: str | None = None
    region_recorded_at: int | None = None
    region_conflict: tuple[Region, ...] = ()


def _own_names(
    row: _Row, second_names: bool, logged: _LogName | None, spied: bool = False
) -> tuple[charname.KeyNames, NamesFrom]:
    """A row's names from what it holds itself: the game's answer for its
    GUID, else a four-part log name, else its key: the key the Spy addon
    keeps (`spied`: Spy saw a player the game's list never gave, M22-02),
    else the stored key."""
    if row.resolved_name:
        # The in-game form the game gave (`<First> <Second>` on Forever).
        first, second = charname.split_game_name(row.resolved_name)
        realm = row.resolved_realm or None
        if realm is None and logged is not None and logged.second_name:
            realm = logged.realm
        if realm is None and second is None:
            # A name with no second part: the key's other part is a realm.
            realm = row.realm or None
        return charname.KeyNames(first, second, charname.game_name(first, second), realm), "game"
    if logged is not None and logged.second_name:
        # A four-part unit name gave the second name and the realm.
        names = charname.KeyNames(
            row.name,
            logged.second_name,
            charname.game_name(row.name, logged.second_name),
            logged.realm,
        )
        return names, "log"
    # A key's second part is a second name only where the lab-addon or the
    # Spy addon wrote the key on a second-name flavor (both write
    # `<First>-<Second>` there); a key only a three-part (beta) unit name
    # gave keeps it as a realm.
    if spied and not _from_book(row):
        return charname.key_names(row.name, row.realm, second_names=second_names), "spy"
    names = charname.key_names(row.name, row.realm, second_names=second_names and _from_book(row))
    return names, "key"


def _lender(row: _Row, by_key: dict[str, _Row], aliases: dict[str, list[str]]) -> _Row | None:
    """For a player only a combat log named, the row with the same GUID
    that the game's list gave (the GUID aliases of §21.3), to borrow names
    and region from: one the game named by GUID first, then the latest
    seen, then the first key. None for a row the game's list gave, or with
    no such row."""
    if _from_book(row):
        return None
    found = [by_key[k] for k in aliases.get(row.key, []) if k in by_key and _from_book(by_key[k])]
    if not found:
        return None

    def rank(r: _Row) -> tuple[int, int, str]:
        seen = _newest(r.last, r.pvp_last) or 0
        return (0 if r.resolved_name else 1, -seen, r.key)

    return min(found, key=rank)


def _namings(
    rows: Sequence[_Row],
    aliases: dict[str, list[str]],
    log_names: dict[str, _LogName],
    region: Region | None,
    book_region: Region | None,
    second_names: bool,
    book_region_at: int | None = None,
    spied: frozenset[str] = frozenset(),
) -> dict[str, _Naming]:
    """Each row's names and region with their sources (M21-12): its own
    (`_own_names`; the region from a log name, else the book's for a player
    the game's list gave or the Spy addon saw, `spied`, M22-02), then, for
    a combat-log-only player whose own names are only a key's, what the row
    with the same GUID has (`_lender`), then the flavor's settings for the
    region. When the book's
    region and the settings' both name a region and differ (fix round 1),
    a row whose region would come from either has none, and says both
    (`region_conflict`): wowlab cannot tell which is right."""
    conflict: tuple[Region, ...] = ()
    if book_region is not None and region is not None and book_region != region:
        conflict = (book_region, region)
    by_key = {r.key: r for r in rows}
    own: dict[str, tuple[charname.KeyNames, NamesFrom, Region | None, RegionFrom | None]] = {}
    for r in rows:
        logged = log_names.get(r.key)
        names, names_from = _own_names(r, second_names, logged, r.key in spied)
        from_log = region_of(logged.region) if logged is not None else None
        got: Region | None = from_log
        got_from: RegionFrom | None = "log" if from_log else None
        if got is None and book_region is not None and (_from_book(r) or r.key in spied):
            got, got_from = book_region, "book"
        own[r.key] = (names, names_from, got, got_from)
    out: dict[str, _Naming] = {}
    for r in rows:
        names, names_from, got, got_from = own[r.key]
        lender = _lender(r, by_key, aliases)
        borrowed_from = None
        if lender is not None:
            lent_names, _, lent_region, _ = own[lender.key]
            if names_from in ("key", "spy") and lent_names.second_name is not None:
                # The lender's first and second name; this row's own realm
                # (the one its log name gave).
                names = charname.KeyNames(
                    lent_names.first_name,
                    lent_names.second_name,
                    lent_names.game_name,
                    names.realm,
                )
                names_from = "borrowed"
                borrowed_from = lender.key
            if got is None and lent_region is not None:
                got, got_from = lent_region, "borrowed"
                borrowed_from = lender.key
        if got is None and region is not None:
            got, got_from = region, "settings"
        if conflict and got_from != "log":
            out[r.key] = _Naming(
                names, names_from, None, None, borrowed_from, book_region_at, conflict
            )
            continue
        at = book_region_at if got_from in ("book", "borrowed") else None
        out[r.key] = _Naming(names, names_from, got, got_from, borrowed_from, at)
    return out


def _public(
    row: _Row,
    book: crewbook.CrewBook | None,
    aliases: dict[str, list[str]] | None = None,
    world: dict[str, _WorldPart] | None = None,
    naming: _Naming | None = None,
    records: dict[str, nemesis.Record] | None = None,
    spied: dict[str, CrewSpy] | None = None,
) -> CrewRow:
    kept = {p.key: p for p in book.players} if book is not None else {}
    held = kept.get(row.key)
    part = (world or {}).get(row.key) or _WorldPart()
    if naming is None:
        naming = _Naming(charname.key_names(row.name, row.realm, second_names=False))
    names = naming.names
    return CrewRow(
        key=row.key,
        class_token=row.class_token,
        level=row.level,
        role=row.role,
        guild=row.guild,
        met=row.met,
        first=row.first,
        last=row.last,
        where=row.where,
        where_id=row.where_id,
        rating="good" if row.rating == "good" else "bad" if row.rating == "bad" else None,
        note=row.note,
        guid=row.guid,
        race=row.race,
        faction=row.faction,
        spec=row.spec,
        honor_level=row.honor_level,
        score=_score_of(row.score, row.score_at),
        in_current_group=held.in_current_group if held is not None else False,
        other_keys=list(held.other_keys) if held is not None else [],
        in_game_list=bool(row.in_book),
        never_in_game_list=not _from_book(row),
        also_known_as=list((aliases or {}).get(row.key, [])),
        allied=row.allied,
        faced=row.faced,
        allied_won=row.allied_won,
        faced_won=row.faced_won,
        pvp_last=row.pvp_last,
        pvp_map=row.pvp_map,
        pvp_side="with"
        if row.pvp_side == "with"
        else "against"
        if row.pvp_side == "against"
        else None,
        world_faced=part.faced,
        world_allied=part.allied,
        world_kills=part.kills,
        world_deaths=part.deaths,
        world_first=part.first,
        world_last=part.last,
        world_zone=part.zone,
        record=(records or {}).get(row.key),
        resolved_name=row.resolved_name,
        resolved_realm=row.resolved_realm,
        resolved_eighth=row.resolved_eighth,
        resolved_at=row.resolved_at,
        resolve_tried_at=held.resolve_tried_at if held is not None else None,
        game_name=names.game_name,
        realm=names.realm,
        first_name=names.first_name,
        second_name=names.second_name,
        region=naming.region,
        region_from=naming.region_from,
        names_from=naming.names_from,
        borrowed_from=naming.borrowed_from,
        region_recorded_at=naming.region_recorded_at,
        region_conflict=list(naming.region_conflict),
        spy=(spied or {}).get(row.key),
    )


def _from_book(row: _Row) -> bool:
    """Whether the game's list ever gave this row (a group, a match, or
    the list itself), as against a player only a combat log named."""
    return bool(
        row.in_book
        or row.met
        or row.met_seen
        or row.allied
        or row.faced
        or row.allied_seen
        or row.faced_seen
        or row.pvp_last is not None
    )


def read(
    flavor_folder: str,
    account: str,
    book: crewbook.CrewBook | None = None,
    *,
    region: Region | None = None,
    second_names: bool = False,
) -> list[CrewRow]:
    """Every player wowlab's crew database keeps for this book; empty when
    there is no database yet. Writes nothing but what SQLite itself needs
    to finish a change an earlier run left half done. `book`, when given,
    lends each player still in it its saved-file-only facts (in the group
    at the last save, unknown fields). `region` is the flavor's region from
    its settings, the last fallback for every row's, and `second_names` says
    the flavor's characters have second names, so a key's second part is
    one (M21-02). Each row's names and region say where they came from
    (M21-12, `_namings`), and a player the Spy addon saw carries what it
    saw (`CrewRow.spy`, M22-02)."""
    path = database_path(flavor_folder, account)
    try:
        conn = _open(path, create=False)
    except sqlite3.OperationalError as exc:
        raise CrewDbError(f"The crew database {path} cannot be read now ({exc}).") from exc
    if conn is None:
        return []
    try:
        # M22-22: a player only set-aside encounters hold is not listed.
        aside = {str(k) for (k,) in conn.execute(_SQL_ASIDE_ONLY_KEYS)}
        rows = [r for r in _rows(conn).values() if r.key not in aside]
        aliases = _aliases(rows)
        world = _world_parts(conn)
        meta = _meta(conn)
        book_region = region_of(_text(meta.get(BOOK_REGION_META)))
        book_region_at = _number(meta.get(BOOK_REGION_AT_META))
        spied = _spy_facts(conn)
        namings = _namings(
            rows,
            aliases,
            _log_names(conn),
            region,
            book_region,
            second_names,
            book_region_at,
            frozenset(spied),
        )
        bg = _bg_split(conn)
        split = _spy_split(conn, None, bg)
        records = _records(conn, world, split, bg)
        for who, n in split.in_matches().items():
            if who in spied:
                spied[who] = spied[who].model_copy(update={"fights_in_matches": n})
        for who, n in split.replaced.items():  # M22-15
            if who in spied:
                spied[who] = spied[who].model_copy(update={"fights_in_logged_matches": n})
        return [_public(r, book, aliases, world, namings[r.key], records, spied) for r in rows]
    except sqlite3.Error as exc:
        raise CrewDbError(f"The crew database {path} cannot be read ({exc}).") from exc
    finally:
        conn.close()


def pending_faced(
    flavor_folder: str, account: str, book: crewbook.CrewBook
) -> dict[str, tuple[int, int]]:
    """For each player of `book` with match counters, the `faced` and
    `faced_won` the next sync would store (M25-10): the database's totals
    plus what the saved file added since the last sync, by the rule a sync
    adds counters by (`_added`), so a view between two syncs shows the
    count the book already holds. A book that is not the one last synced
    (another start or account) adds its whole counts. A book put back by
    `snap restore`, `undo` or `sv merge`, whose sync waits for the player,
    is counted as the usual case, so until that held sync is confirmed this
    can count more than the sync then stores (it takes the larger of the
    two). That is on purpose: telling a put-back book needs the guard's
    journal, which a read for the Live view does not open. A player the
    database does not hold yet: the book's counts.
    Reads only; empty when there is no database (the caller takes the
    book's own counts then)."""

    def use(conn: sqlite3.Connection) -> dict[str, tuple[int, int]]:
        rows = _rows(conn)
        meta = _meta(conn)
        other = "install_root" in meta and (meta.get("book_started"), meta.get("account")) != (
            book.started,
            account,
        )
        mode: Mode = "new_book" if other else "normal"
        out: dict[str, tuple[int, int]] = {}
        for p in book.players:
            pvp = book.pvp.get(p.key) or crewbook.CrewPvp()
            faced, won = pvp.faced or 0, pvp.faced_won or 0
            row = rows.get(p.key)
            if row is not None:
                faced = _added(row.faced, row.faced_seen, faced, mode)
                won = _added(row.faced_won, row.faced_won_seen, won, mode)
            out[p.key] = (faced, won)
        return out

    got = _read_with(flavor_folder, account, use)
    return got if isinstance(got, dict) else {}


def _read_with(
    flavor_folder: str, account: str, use: Callable[[sqlite3.Connection], object]
) -> object:
    """`use(conn)` on the database, or None when there is none."""
    path = database_path(flavor_folder, account)
    try:
        conn = _open(path, create=False)
    except sqlite3.OperationalError as exc:
        raise CrewDbError(f"The crew database {path} cannot be read now ({exc}).") from exc
    if conn is None:
        return None
    try:
        return use(conn)
    except sqlite3.Error as exc:
        raise CrewDbError(f"The crew database {path} cannot be read ({exc}).") from exc
    finally:
        conn.close()


def matches(flavor_folder: str, account: str, key: str | None = None) -> list[CrewMatchRow]:
    """The matches wowlab's crew database keeps for this book, newest first
    (`key`: only those the player was in, by stored key); empty when there
    is no database yet. Each names the stored keys the database still holds
    in it: a forgotten player is in none."""

    def use(conn: sqlite3.Connection) -> list[CrewMatchRow]:
        found = (
            conn.execute(_SQL_MATCHES_ALL).fetchall()
            if key is None
            else conn.execute(_SQL_MATCHES_OF, (key,)).fetchall()
        )
        sides: dict[int, tuple[list[str], list[str]]] = {r[0]: ([], []) for r in found}
        players = (
            conn.execute(_SQL_MATCH_PLAYERS_ALL)
            if key is None
            else conn.execute(_SQL_MATCH_PLAYERS_OF, (key,))
        )
        for match_id, player_key, side in players:
            if match_id in sides:
                sides[match_id][0 if side == "team" else 1].append(str(player_key))
        return [
            CrewMatchRow(
                at=int(at),
                map=_text(map_name),
                map_id=int(map_id),
                kind="shuffle" if shuffle else "arena" if kind == "arena" else "bg",
                won=None if won is None or shuffle else bool(won),
                team=sides[match_id][0],
                foes=sides[match_id][1],
                rows_unkeyed=_unkeyed(unkeyed),
            )
            for match_id, at, map_name, map_id, kind, won, shuffle, unkeyed in found
        ]

    got = _read_with(flavor_folder, account, use)
    return got if isinstance(got, list) else []


def _unkeyed(value: object) -> int | None:
    """A stored `rows_unkeyed` as `crew matches` gives it: a whole number
    from 0 to `ROWS_UNKEYED_MAX`; None for none or anything else (a
    hand-edited database is never trusted)."""
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= ROWS_UNKEYED_MAX:
        return value
    return None


def _like(text: str) -> str:
    """`text` as a `LIKE` pattern that finds it anywhere, with `\\`, `%` and
    `_` in it escaped (§21.3, "SQL")."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def keys_on_map(flavor_folder: str, account: str, text: str) -> set[str]:
    """The stored keys of every player the database keeps in a match on a
    map whose name holds `text` (ASCII letters in any case)."""

    def use(conn: sqlite3.Connection) -> set[str]:
        return {str(r[0]) for r in conn.execute(_SQL_KEYS_ON_MAP, (_like(text),))}

    got = _read_with(flavor_folder, account, use)
    return got if isinstance(got, set) else set()


# ─── the whole-book check ────────────────────────────────────────────────────


def _bytes_of(text: str) -> int | None:
    """UTF-8 length, or None for text that is not valid Unicode."""
    try:
        return len(text.encode("utf-8"))
    except UnicodeEncodeError:
        return None


def key_ok(key: str) -> bool:
    """`Name-Realm`: a `-` with text after it (§20.1: a key ending in `-` is
    never written), within `KEY_MAX_BYTES`. The key is otherwise opaque and
    kept as stored (§20.2)."""
    size = _bytes_of(key)
    return "-" in key and not key.endswith("-") and size is not None and size <= KEY_MAX_BYTES


_TEXTS = (
    ("class_token", "class", TEXT_MAX_BYTES),
    ("role", "role", TEXT_MAX_BYTES),
    ("guild", "guild", TEXT_MAX_BYTES),
    ("where", "instance name", TEXT_MAX_BYTES),
    ("note", "note", NOTE_MAX_BYTES),
    ("race", "race", TEXT_MAX_BYTES),
    ("faction", "faction", TEXT_MAX_BYTES),
    ("spec", "specialization", TEXT_MAX_BYTES),
    ("resolved_name", "name the game gave for the character's id", TEXT_MAX_BYTES),
    ("resolved_realm", "realm the game gave for the character's id", TEXT_MAX_BYTES),
)
_TIMES = (
    ("first", "first-grouped time"),
    ("last", "last-grouped time"),
    ("resolved_at", "time the game was asked for the name"),
    ("resolve_tried_at", "time the game was last asked for a name it did not give"),
)


def _refused(kind: str, rule: str) -> str:
    return (
        f"The crew book was not synced into wowlab's crew database: {kind} is outside what "
        f"wowlab accepts ({rule}). Nothing was synced; the database is as it was."
    )


def check_book(book: crewbook.CrewBook) -> str | None:
    """Why this book may not be synced at all, in the player's words naming
    the kind of field and never its content; None when the book itself is
    within bounds (§21.3, "The book is checked whole", as ruled on
    2026-11-19: a violation inside one player's entry makes only that entry
    unread, `entry_problems`)."""
    if len(book.players) + len(book.unread) > MAX_PLAYERS:
        return _refused("the number of players", f"at most {MAX_PLAYERS:,}")
    if len(book.matches) + len(book.matches_unread) > MAX_MATCHES:
        return _refused("the number of matches", f"at most {MAX_MATCHES:,}")
    if book.started is not None and not TIME_MIN <= book.started <= _latest():
        return _refused(
            "the book's start time",
            f"a date from 2004 to {TIME_AHEAD // 86_400} days after this computer's clock",
        )
    for name, value in (
        ("count of skipped reads", book.skipped),
        ("count of reads skipped for no second name or realm", book.no_second),
        ("load count", book.probe_loads),
    ):
        if value is not None and not 0 <= value <= COUNTER_MAX:
            return _refused(f"the book's {name}", f"a whole number from 0 to {COUNTER_MAX:,}")
    return None


def _latest() -> int:
    """The latest time a sync takes: this computer's clock plus `TIME_AHEAD`."""
    return min(int(time.time()) + TIME_AHEAD, TIME_MAX)


_PVP_COUNTERS = (
    ("allied", "count of matches with you"),
    ("faced", "count of matches against you"),
    ("allied_won", "count of matches won with you"),
    ("faced_won", "count of matches you won against them"),
)


def _pvp_problem(pvp: crewbook.CrewPvp | None) -> str | None:
    """Why a player's match counters and latest match are outside what a
    sync takes (§21.3: each counter a whole number from 0 to
    `COUNTER_MAX`, the time within range, the map's name within its
    length), never quoting them."""
    if pvp is None:
        return None
    for field, kind in _PVP_COUNTERS:
        value = getattr(pvp, field)
        if value is not None and not 0 <= value <= COUNTER_MAX:
            return f"the {kind} is over {COUNTER_MAX:,}, so it is not synced"
    if pvp.pvp_last is not None and not TIME_MIN <= pvp.pvp_last <= _latest():
        return (
            f"the latest match's time is before 2004 or more than {TIME_AHEAD // 86_400} days "
            "after this computer's clock, so it is not synced"
        )
    if pvp.pvp_map is not None:
        size = _bytes_of(pvp.pvp_map)
        if size is None or size > TEXT_MAX_BYTES:
            return (
                f"the latest match's map is not text of at most {TEXT_MAX_BYTES} bytes, so it "
                "is not synced"
            )
    return None


def _entry_problem(p: crewbook.CrewPlayer, pvp: crewbook.CrewPvp | None = None) -> str | None:
    """Why one player's entry is outside what a sync takes, in wowlab's
    words (as the reader gives its reasons), never quoting the entry."""
    if not key_ok(p.key):
        return (
            f"the key is not Name-Realm within {KEY_MAX_BYTES} bytes of text, so it is not synced"
        )
    for field, kind, limit in _TEXTS:
        text = getattr(p, field)
        if text is None:
            continue
        size = _bytes_of(text)
        if size is None or size > limit:
            return f"the {kind} is not text of at most {limit} bytes, so it is not synced"
    if p.met is not None and not 0 <= p.met <= COUNTER_MAX:
        return f"the count of groups is over {COUNTER_MAX:,}, so it is not synced"
    if p.level is not None and not 1 <= p.level <= LEVEL_MAX:
        return f"the level is over {LEVEL_MAX:,}, so it is not synced"
    for field, kind in _TIMES:
        value = getattr(p, field)
        if value is not None and not TIME_MIN <= value <= _latest():
            return (
                f"the {kind} is before 2004 or more than {TIME_AHEAD // 86_400} days after "
                "this computer's clock, so it is not synced"
            )
    if p.honor_level is not None and not 0 <= p.honor_level <= HONOR_LEVEL_MAX:
        return f"the honor level is over {HONOR_LEVEL_MAX:,}, so it is not synced"
    return _pvp_problem(pvp) or _score_problem(p.score)


def _score_problem(score: crewbook.CrewScore | None) -> str | None:
    """Why a player's scoreboard line is outside what a sync takes (its
    time, how many fields, each field's name, text and number), never
    quoting it."""
    if score is None:
        return None
    if score.at is not None and not TIME_MIN <= score.at <= _latest():
        return (
            f"the scoreboard line's time is before 2004 or more than {TIME_AHEAD // 86_400} "
            "days after this computer's clock, so it is not synced"
        )
    if len(score.values) > SCORE_FIELDS_MAX:
        return f"the scoreboard line holds more than {SCORE_FIELDS_MAX} fields, so it is not synced"
    for name, value in score.values.items():
        size = _bytes_of(name)
        if size is None or size > SCORE_NAME_MAX_BYTES:
            return (
                f"a scoreboard field's name is not text of at most {SCORE_NAME_MAX_BYTES} "
                "bytes, so it is not synced"
            )
        if isinstance(value, str):
            size = _bytes_of(value)
            if size is None or size > TEXT_MAX_BYTES:
                return (
                    f"a scoreboard field is not text of at most {TEXT_MAX_BYTES} bytes, so it "
                    "is not synced"
                )
        elif not isinstance(value, bool) and not -SCORE_NUMBER_MAX <= value <= SCORE_NUMBER_MAX:
            return (
                f"a scoreboard number is beyond {SCORE_NUMBER_MAX:,} either way, so it is not "
                "synced"
            )
    return None


def entry_problems(book: crewbook.CrewBook) -> list[crewbook.UnreadEntry]:
    """The entries the reader read but a sync does not take, each with its
    stored key and why. With the reader's own `unread`, they are what
    `crew list` lists as entries that could not be read."""
    out = []
    for p in book.players:
        why = _entry_problem(p, book.pvp.get(p.key))
        if why is not None:
            out.append(crewbook.UnreadEntry(key=p.key, reason=why))
    return out


def _match_problem(m: crewbook.CrewMatch) -> str | None:
    """Why one entry of `matches` is outside what a sync takes, in wowlab's
    words, never quoting it: its time, its map id (which tells it apart),
    its map's name, and every key in `team` and `foes` (Name-Realm, each
    once, on one side)."""
    if not TIME_MIN <= m.at <= _latest():
        return (
            f"its time is before 2004 or more than {TIME_AHEAD // 86_400} days after this "
            "computer's clock, so it is not synced"
        )
    if m.map_id is None:
        return "it has no map id, so it is not synced"
    if m.map is not None:
        size = _bytes_of(m.map)
        if size is None or size > TEXT_MAX_BYTES:
            return f"its map is not text of at most {TEXT_MAX_BYTES} bytes, so it is not synced"
    if len(m.team) > MATCH_SIDE_MAX or len(m.foes) > MATCH_SIDE_MAX:
        return f"a side of it lists more than {MATCH_SIDE_MAX} names, so it is not synced"
    keys = [*m.team, *m.foes]
    if not all(key_ok(k) for k in keys):
        return (
            f"a name in it is not Name-Realm within {KEY_MAX_BYTES} bytes of text, so it is "
            "not synced"
        )
    if len(set(keys)) != len(keys):
        return "a name in it is listed twice, so it is not synced"
    if m.kind == "shuffle" and (m.foes or m.won is not None):
        return "it is a solo shuffle with sides or a result, so it is not synced"
    if m.rows_unkeyed is not None and m.rows_unkeyed > ROWS_UNKEYED_MAX:
        return (
            f"it counts more than {ROWS_UNKEYED_MAX} scoreboard players not kept, so it is "
            "not synced"
        )
    return None


def match_problems(book: crewbook.CrewBook) -> list[crewbook.UnreadMatch]:
    """The entries of `matches` the reader read but a sync does not take,
    each with its place in the list and why. With the reader's own
    `matches_unread`, they are the matches a sync leaves out."""
    out = []
    for m in book.matches:
        why = _match_problem(m)
        if why is not None:
            out.append(crewbook.UnreadMatch(position=m.position, reason=why))
    return out


def _unsynced(book: crewbook.CrewBook) -> frozenset[str]:
    """The keys of the entries the saved file holds that a sync does not
    take: the reader's unread ones and those outside a sync's bounds."""
    return frozenset([u.key for u in book.unread] + [u.key for u in entry_problems(book)])


def _usable(book: crewbook.CrewBook) -> tuple[crewbook.CrewBook, int, int, int]:
    """The book with only the entries and matches a sync takes, how many
    of each it left out (the reader's unread ones included), and how many
    synced players' GUIDs it dropped for being out of the client's shape
    (the rest of each player is synced)."""
    taken = [p for p in book.players if _entry_problem(p, book.pvp.get(p.key)) is None]
    odd = {p.key for p in taken if p.guid is not None and not guid_kept(p.guid)}
    kept = [p.model_copy(update={"guid": None}) if p.key in odd else p for p in taken]
    left_out = len(book.players) - len(kept) + len(book.unread)
    games = [m for m in book.matches if _match_problem(m) is None]
    games_out = len(book.matches) - len(games) + len(book.matches_unread)
    new = book.model_copy(update={"players": kept, "matches": games})
    return new, left_out, games_out, len(odd)


# ─── the hold ────────────────────────────────────────────────────────────────

_HOLD_WORDS: dict[HoldReason, str] = {
    "other_book": (
        "the crew book in WowLab.lua is not the one wowlab's crew database was filled from "
        "(it was started at another time, or is another game account's)"
    ),
    "put_back": (
        "wowlab put WowLab.lua back since the last sync (a snapshot restore, an undo or a "
        "merge), so the book may be older than the database"
    ),
    "journal_unreadable": (
        "wowlab cannot read its own record of changes, so it cannot tell whether WowLab.lua "
        "was put back since the last sync"
    ),
    "journal_record_gone": (
        "wowlab's record of changes no longer holds the change it saw at the last sync, so it "
        "cannot tell whether WowLab.lua was put back since then"
    ),
}


def _held_words(reasons: Sequence[HoldReason]) -> str:
    why = "; and ".join(_HOLD_WORDS[r] for r in reasons)
    return (
        f"The crew book was not synced into wowlab's crew database: {why}. The database is as "
        "it was; run `wowlab crew sync` to see what a sync would change and choose."
    )


def _same_folder(a: str, b: str) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def _wrote_book(
    record: guard.HistoryRecord,
    target: Target,
    by_id: Mapping[str, guard.HistoryRecord] | None = None,
) -> bool:
    """Whether a journal record changed this account's `WowLab.lua` and is
    not a crew write command's own. An undo counts whatever it undoes, but
    the undo of a `crew send` that found the file exactly as the send left
    it (its `before` for the file is the send's `after`): that undo only
    takes out the records the send wrote beside the book. An undo of a send
    after the game saved over it (a rating set in game, say) puts the older
    book back, and counts. `by_id` maps each record's id to the record."""
    if record.rolled_back:
        return False
    if record.undoes is None and _CREW_WRITE.fullmatch(record.label):
        return False
    if not _same_folder(record.flavor_path, target.flavor_path):
        return False
    want = target.file.replace("\\", "/").casefold()
    undone = (by_id or {}).get(record.undoes) if record.undoes is not None else None
    if undone is not None and _CREW_SEND.fullmatch(undone.label):
        sent = {c.after for c in undone.paths if c.path.replace("\\", "/").casefold() == want}
        found = {c.before for c in record.paths if c.path.replace("\\", "/").casefold() == want}
        if found and found == sent:
            return False
    return any(
        c.path.replace("\\", "/").casefold() == want and c.before != c.after for c in record.paths
    )


def _journal(
    target: Target, since: str | None, synced_before: bool
) -> tuple[list[HoldReason], str | None]:
    """Hold reasons from `guard`'s journal, and its newest record's id."""
    try:
        records = guard.history()
    except (guard.GuardError, OSError, ValueError):
        return (["journal_unreadable"] if synced_before else []), None
    newest = records[-1].id if records else None
    if not synced_before:
        return [], newest
    later: Sequence[guard.HistoryRecord] = records
    if since is not None:
        ids = [r.id for r in records]
        if since not in ids:
            return ["journal_record_gone"], newest
        later = records[ids.index(since) + 1 :]
    by_id = {r.id: r for r in records}
    if any(_wrote_book(r, target, by_id) for r in later):
        return ["put_back"], newest
    return [], newest


# ─── the sync ────────────────────────────────────────────────────────────────

Mode = Literal["normal", "restored", "new_book"]


def _text(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _number(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _added(total: int, before: int, seen: int, mode: Mode) -> int:
    """A counter's total after a sync (rule 2): added to by the difference
    from the value the saved file showed at the last sync (`before`), or by
    the whole new value when that is lower (the game dropped the player and
    started again) or the book is another one; from a book put back, the
    larger of the two, never counting twice."""
    if mode == "restored":
        return max(total, seen)
    if mode == "new_book" or seen < before:
        return total + seen
    return total + seen - before


def _with_pvp(new: _Row, row: _Row | None, pvp: crewbook.CrewPvp | None, mode: Mode) -> _Row:
    """`new` with the four match counters of §21.2 synced by rule 2 (each
    beside the value the saved file showed, as `met` is) and the latest
    match taken from the saved file when it is not older."""
    pvp = pvp or crewbook.CrewPvp()
    for field in ("allied", "faced", "allied_won", "faced_won"):
        value = getattr(pvp, field)
        seen = value if value is not None else 0
        total = getattr(row, field) if row is not None else 0
        before = getattr(row, field + "_seen") if row is not None else 0
        setattr(new, field, _added(total, before, seen, mode) if row is not None else seen)
        setattr(new, field + "_seen", seen)
    newer = pvp.pvp_last is not None and (new.pvp_last is None or pvp.pvp_last >= new.pvp_last)
    if row is None or newer:
        new.pvp_last = pvp.pvp_last if pvp.pvp_last is not None else new.pvp_last
        new.pvp_map = pvp.pvp_map if pvp.pvp_map is not None else new.pvp_map
        new.pvp_side = pvp.pvp_side if pvp.pvp_side is not None else new.pvp_side
    return new


_SEEN_FIELDS = ("guid", "race", "faction", "spec", "honor_level")


def _newest(*times: int | None) -> int | None:
    found = [t for t in times if t is not None]
    return max(found) if found else None


def _with_seen(
    new: _Row, row: _Row | None, p: crewbook.CrewPlayer, pvp: crewbook.CrewPvp | None
) -> _Row:
    """`new` with what M20-11 records of the player (§21.3, as built by
    M20-12): the latest value wins. The GUID, race, faction, spec and honor
    level come from the saved file where it holds them and its entry is not
    older than the row (by the later of its latest group and latest match);
    the scoreboard line where its time is not older than the row's. A field
    the saved file leaves out keeps the row's value."""
    pvp_last = pvp.pvp_last if pvp is not None else None
    file_newest = _newest(p.last, pvp_last)
    row_newest = _newest(row.last, row.pvp_last) if row is not None else None
    if row is None or row_newest is None or (file_newest is not None and file_newest >= row_newest):
        for field in _SEEN_FIELDS:
            value = getattr(p, field)
            if value is not None:
                setattr(new, field, value)
    score = p.score
    if score is not None and (
        row is None
        or row.score is None
        or row.score_at is None
        or (score.at is not None and score.at >= row.score_at)
    ):
        new.score = _score_text(score)
        new.score_at = score.at
    # M21-12: the name the game gave by GUID, all four together, from the
    # saved file when it holds one asked no earlier than the row's.
    if p.resolved_name is not None and (
        row is None
        or row.resolved_name is None
        or row.resolved_at is None
        or (p.resolved_at is not None and p.resolved_at >= row.resolved_at)
    ):
        new.resolved_name = p.resolved_name
        new.resolved_realm = p.resolved_realm
        new.resolved_eighth = p.resolved_eighth
        new.resolved_at = p.resolved_at
    return new


def _merged(
    row: _Row | None,
    p: crewbook.CrewPlayer,
    mode: Mode,
    now: int,
    pvp: crewbook.CrewPvp | None = None,
) -> _Row:
    """The row after one player of the saved file (and their match
    counters, `pvp`) is synced into it."""
    seen = p.met if p.met is not None else 0
    name, _, realm = p.key.partition("-")
    if row is None:
        first = _Row(
            p.key,
            name,
            realm,
            p.class_token,
            p.level,
            p.role,
            p.guild,
            seen,
            p.first,
            p.last,
            p.where,
            p.where_id,
            p.rating,
            p.note,
            seen,
            1,
            now,
            now,
        )
        return _with_seen(_with_pvp(first, None, pvp, mode), None, p, pvp)
    new = dataclasses.replace(row, in_book=1, met_seen=seen)
    new = _with_seen(new, row, p, pvp)
    # Rule 2: counters are added to, never replaced.
    new.met = _added(row.met, row.met_seen, seen, mode)
    new = _with_pvp(new, row, pvp, mode)
    firsts = [t for t in (row.first, p.first) if t is not None]
    lasts = [t for t in (row.last, p.last) if t is not None]
    new.first = min(firsts) if firsts else None
    new.last = max(lasts) if lasts else None
    if row.last is None or (p.last is not None and p.last >= row.last):
        for field in ("class_token", "level", "role", "guild", "where", "where_id"):
            value = getattr(p, field)
            if value is not None:
                setattr(new, field, value)
    marks = (p.rating, p.note)
    new.rating, new.rating_own = _mark(row.rating, row.rating_own, p.rating, mode)
    new.note, new.note_own = _mark(row.note, row.note_own, p.note, mode)
    if (new.rating, new.note) != (row.rating, row.note):
        new.marks_changed = now
    if (new.rating, new.note) == marks:
        new.marks_agreed = now
    return new


def _mark(kept: str | None, own: int, given: str | None, mode: Mode) -> tuple[str | None, int]:
    """One field (the rating or the note) after a sync: its value and whether
    it is still the database's own. Rule 2, the saved file's value (`given`),
    except a field the database holds as its own (decision 20): that one
    agrees again, and stops being its own, when the file says the same;
    from a held book it is kept (§21.3); in a normal sync it is kept where
    the file has none and gives way to the file's where it has one (rated or
    noted again in game)."""
    if own and given == kept:
        return kept, 0
    if own and (mode != "normal" or given is None):
        return kept, 1
    return given, 0


def _kept_on_return(old: _Row, new: _Row, p: crewbook.CrewPlayer) -> tuple[bool, bool]:
    """Whether a sync kept the database's own rating, and its own note, for
    a player the game's list had dropped and now holds again."""
    if old.in_book:
        return False, False
    return (
        bool(new.rating_own) and new.rating is not None and p.rating is None,
        bool(new.note_own) and new.note is not None and p.note is None,
    )


def _left(row: _Row) -> _Row:
    """A row whose player the saved file no longer holds."""
    return dataclasses.replace(
        row,
        in_book=0,
        met_seen=0,
        allied_seen=0,
        faced_seen=0,
        allied_won_seen=0,
        faced_won_seen=0,
    )


def _changes(
    rows: dict[str, _Row],
    book: crewbook.CrewBook,
    mode: Mode,
    now: int,
    unsynced: frozenset[str] = frozenset(),
) -> tuple[list[_Row], list[_Row], SyncPlan]:
    """(rows to insert, rows to update, the plan). `unsynced`: the keys of
    entries the saved file holds but this sync does not take (unread, or
    outside its bounds); such a player is still in the game's list, so
    nothing about their row changes, and above all their last shown counts
    are not reset (rule 2 adds the whole value only when the game dropped
    the player)."""
    added: list[_Row] = []
    updated: list[_Row] = []
    ratings = notes = left = ratings_gone = notes_gone = ratings_kept = notes_kept = 0
    keys = set()
    for p in book.players:
        keys.add(p.key)
        old = rows.get(p.key)
        new = _merged(old, p, mode, now, book.pvp.get(p.key))
        if old is None:
            added.append(new)
            continue
        rating_kept, note_kept = _kept_on_return(old, new, p)
        ratings_kept += rating_kept
        notes_kept += note_kept
        if _same(old, new):
            continue
        updated.append(new)
        ratings += old.rating != new.rating
        notes += old.note != new.note
        ratings_gone += old.rating is not None and new.rating is None
        notes_gone += old.note is not None and new.note is None
    for key, row in rows.items():
        seen = row.met_seen or row.allied_seen or row.faced_seen
        if key in unsynced:
            continue
        if key not in keys and (row.in_book or seen or row.allied_won_seen or row.faced_won_seen):
            updated.append(_left(row))
            left += bool(row.in_book)
    plan = SyncPlan(
        players_added=len(added),
        players_updated=sum(1 for r in updated if r.in_book),
        ratings_changed=ratings,
        notes_changed=notes,
        ratings_removed=ratings_gone,
        notes_removed=notes_gone,
        left_game_list=left,
        ratings_kept=ratings_kept,
        notes_kept=notes_kept,
    )
    return added, updated, plan


def kept_words(plan: SyncPlan) -> str:
    """The sentence a sync adds when it kept ratings or notes given at the
    desk to players the game's list had dropped and holds again (with a
    leading space; empty when it kept none). Counts only, never a name."""

    def players(n: int) -> str:
        return f"{n} player" if n == 1 else f"{n} players"

    parts = []
    if plan.ratings_kept:
        parts.append(f"your rating for {players(plan.ratings_kept)}")
    if plan.notes_kept:
        parts.append(f"your note for {players(plan.notes_kept)}")
    if not parts:
        return ""
    return (
        f" It kept {' and '.join(parts)} the game's list had dropped and holds again, "
        "which the game itself does not show."
    )


def _matches_words(n: int) -> str:
    """The sync sentence's count of matches added (with a leading comma;
    empty when none was)."""
    if not n:
        return ""
    return f", {n} {'match' if n == 1 else 'matches'} added"


def _messages_words(n: int) -> str:
    """The sync sentence's count of chat lines added (M22-12; with a
    leading comma; empty when none was)."""
    if not n:
        return ""
    return f", {n} {'message' if n == 1 else 'messages'} added"


def _same(a: _Row, b: _Row) -> bool:
    """Equal but for the agreement time, which every sync moves."""
    return dataclasses.replace(a, marks_agreed=0) == dataclasses.replace(b, marks_agreed=0)


def _identity(book: crewbook.CrewBook, target: Target) -> tuple[object, object]:
    return (book.started, target.account)


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.localtime())


def _daily_copy(conn: sqlite3.Connection, path: Path) -> None:
    """Keep today's copy of the database (made once a day, before the first
    change), and the newest `DAILY_COPIES` in all. Called under `conn`'s
    write lock, before it changes anything: the copy is read through a
    second connection, which may read while the lock is held (a backup from
    the locking connection itself would wait on its own lock)."""
    del conn
    dest = path.with_name(f"{path.name}.daily-{_today()}")
    if not os.path.lexists(dest):
        reader = _connect(path)
        try:
            _copy(reader, dest)
        finally:
            reader.close()
    dated = sorted(
        (m.group(1), f)
        for f in path.parent.iterdir()
        if f.name.startswith(path.name) and (m := _DAILY.search(f.name[len(path.name) :]))
    )
    for _, old in dated[:-DAILY_COPIES]:
        with contextlib.suppress(FileNotFoundError):
            old.unlink()


def _new_matches(conn: sqlite3.Connection, book: crewbook.CrewBook) -> list[crewbook.CrewMatch]:
    """The book's matches the database does not keep yet, each once (rule 3:
    told apart by `at` and `map_id`, so a match the game's list dropped and
    named again, or that a book lists twice, is not added again)."""
    held = {(int(at), int(map_id)) for at, map_id in conn.execute(_SQL_MATCH_IDS)}
    out: list[crewbook.CrewMatch] = []
    for m in book.matches:
        if m.map_id is None or (m.at, m.map_id) in held:
            continue
        held.add((m.at, m.map_id))
        out.append(m)
    return out


def _write(
    conn: sqlite3.Connection,
    added: list[_Row],
    updated: list[_Row],
    meta: dict[str, object],
    games: Sequence[crewbook.CrewMatch] = (),
    kept: Sequence[crewbook.CrewMatch] = (),
) -> None:
    """Players added and updated, the new matches (`games`) and `meta`;
    and, of the book's matches the database already holds (`kept`, all the
    book's matches a sync takes), the count of scoreboard rows not kept
    where the database has none yet (schema 11)."""
    conn.executemany(_SQL_PLAYER_INSERT, [(r.key, *r.values()) for r in added])
    conn.executemany(_SQL_PLAYER_UPDATE, [(*r.values(), r.key) for r in updated])
    for m in games:
        won = None if m.won is None else int(m.won)
        # A solo shuffle is an arena, marked as one (schema 3, `_MIGRATIONS`).
        shuffle = m.kind == "shuffle"
        kind = "arena" if shuffle else m.kind
        cursor = conn.execute(
            _SQL_MATCH_INSERT, (m.at, m.map, m.map_id, kind, won, int(shuffle), m.rows_unkeyed)
        )
        match_id = cursor.lastrowid
        conn.executemany(
            _SQL_MATCH_PLAYER_INSERT,
            [(match_id, k, "team") for k in m.team] + [(match_id, k, "foes") for k in m.foes],
        )
    conn.executemany(
        _SQL_MATCH_UNKEYED_FILL,
        [(m.rows_unkeyed, m.at, m.map_id) for m in kept if m.rows_unkeyed is not None],
    )
    conn.executemany(_SQL_META_SET, list(meta.items()))


def _locked(exc: sqlite3.OperationalError) -> bool:
    return "locked" in str(exc) or "busy" in str(exc)


def _skipped(path: Path) -> SyncOutcome:
    return SyncOutcome(
        state="skipped",
        words=(
            f"Another wowlab was syncing the crew database, so this one did not sync after "
            f"waiting {LOCK_WAIT_SECONDS:g} seconds and answers from the database as it is."
        ),
        database=str(path),
    )


def _elsewhere(path: Path, root: object, flavor_folder: object, account: str) -> SyncOutcome:
    return SyncOutcome(
        state="elsewhere",
        words=(
            f"wowlab already keeps a crew database for game account {account}, filled from "
            f"flavor folder {flavor_folder} of the install at {root} ({path}). It does not sync "
            "this book into it or start a second one: run `wowlab crew sync --adopt` to make it "
            "this install's. Nothing was synced."
        ),
        database=str(path),
    )


def _meta_rows(
    target: Target,
    book: crewbook.CrewBook,
    data: bytes,
    journal: str | None,
    kept: dict[str, object] | None = None,
) -> dict[str, object]:
    rows: dict[str, object] = {
        "schema": SCHEMA,
        "last_sync": int(time.time()),
        "book_sha256": hashlib.sha256(data).hexdigest(),
        "book_started": book.started,
        "account": target.account,
        "flavor_folder": target.flavor_folder,
        "install_root": target.install_root,
        "journal_record": journal,
    }
    # M21-12: the region the book recorded (`GetCurrentRegionName()`), when
    # it is a region wowlab knows; a book with none leaves the one kept.
    book_region = region_of(book.region)
    if book_region is not None:
        rows[BOOK_REGION_META] = book_region
        # When the book recorded it; a book from before fix round 1 names no
        # time, so the first sync that saw this region stands for it.
        before = kept or {}
        same = before.get(BOOK_REGION_META) == book_region
        kept_at = _number(before.get(BOOK_REGION_AT_META)) if same else None
        rows[BOOK_REGION_AT_META] = book.region_at or kept_at or rows["last_sync"]
    return rows


def sync(
    target: Target,
    data: bytes,
    book: crewbook.CrewBook,
    *,
    by_hand: bool = False,
    confirm: Callable[[SyncPlan, str], bool] | None = None,
    reread: Callable[[], bytes] | None = None,
) -> SyncOutcome:
    """Sync the crew book (`book`, parsed from the saved file's `data`)
    into wowlab's crew database (§21.3). Never raises for a held, refused,
    skipped or misplaced sync: the outcome says why. `by_hand` is
    `wowlab crew sync`: a held book is then shown as a plan to `confirm`
    (with the hold's sentence) and synced only on a yes. `reread` reads the
    saved file again: under the database's write lock, a sync whose saved
    file changed since `data` was read, or that the journal shows was
    written since, is skipped (a forget may have written it meanwhile)."""
    path = database_path(target.flavor_folder, target.account)
    if book.state == "not_turned_on":
        return SyncOutcome(
            state="not_run",
            words="The crew book is not turned on, so nothing was synced.",
            database=str(path),
        )
    why = check_book(book)
    if why is not None:
        return SyncOutcome(state="refused", words=why, database=str(path))
    unsynced = _unsynced(book)
    # A GUID out of the client's shape is dropped and the player synced
    # without it (§21.3, M20-12 fix round 2): counted, never quoted.
    book, left_out, matches_out, ids_out = _usable(book)
    exists = os.path.lexists(path)
    if not exists:
        orphan = _orphans(target)
        if orphan:
            root, folder, found = orphan[0]
            return _elsewhere(found, root, folder, target.account)
    try:
        conn = _open(path, create=True)
    except sqlite3.OperationalError as exc:
        if _locked(exc):
            return _skipped(path)
        raise CrewDbError(f"The crew database {path} cannot be opened ({exc}).") from exc
    assert conn is not None
    try:
        ident = _ident(path)
        outcome = _sync_open(
            conn,
            path,
            target,
            data,
            book,
            by_hand=by_hand,
            confirm=confirm,
            reread=reread,
            ident=ident,
            unsynced=unsynced,
        )
        if not (left_out or matches_out or ids_out) or outcome.state not in (
            "synced",
            "unchanged",
        ):
            return outcome
        words = outcome.words
        if ids_out:
            ids = "id of 1 player was" if ids_out == 1 else f"ids of {ids_out} players were"
            verb = "was" if ids_out == 1 else "were"
            words += (
                f" The game's {ids} not in the game's shape and {verb} not kept; the rest "
                "was synced."
            )
        if left_out:
            entries = "1 entry" if left_out == 1 else f"{left_out} entries"
            verb = "was" if left_out == 1 else "were"
            words += f" {entries} of the book could not be read and {verb} not synced."
        if matches_out:
            games = "1 match" if matches_out == 1 else f"{matches_out} matches"
            verb = "was" if matches_out == 1 else "were"
            words += f" {games} of the book could not be read and {verb} not synced."
        return outcome.model_copy(
            update={
                "left_out": left_out,
                "matches_left_out": matches_out,
                "ids_left_out": ids_out,
                "words": words,
            }
        )
    except (_Replaced, FileNotFoundError):
        return SyncOutcome(
            state="skipped",
            words=(
                "wowlab's crew database was deleted or replaced while this sync ran (a forget "
                "of every player does that), so nothing was synced or made again; run the "
                "command again."
            ),
            database=str(path),
        )
    except _StaleBook:
        return SyncOutcome(
            state="skipped",
            words=(
                "The crew book changed while wowlab was syncing it (another wowlab command "
                "wrote it), so this sync was skipped and answers from the database as it is."
            ),
            database=str(path),
        )
    except sqlite3.OperationalError as exc:
        if _locked(exc):
            return _skipped(path)
        raise CrewDbError(f"The crew database {path} could not be synced ({exc}).") from exc
    except sqlite3.Error as exc:
        raise CrewDbError(f"The crew database {path} could not be synced ({exc}).") from exc
    finally:
        conn.close()


class _StaleBook(Exception):  # noqa: N818 - a signal, not an error
    """The saved file was written after this sync read it."""


class _Replaced(Exception):  # noqa: N818 - a signal, not an error
    """The database at the path is no longer the file this sync opened."""


def _ident(path: Path) -> tuple[int, int]:
    st = path.stat()
    return (st.st_dev, st.st_ino)


def _still(path: Path, ident: tuple[int, int] | None) -> None:
    """Under the lock: the file at `path` is still the one opened."""
    if ident is None:
        return
    try:
        now = _ident(path)
    except FileNotFoundError:
        raise _Replaced from None
    if now != ident:
        raise _Replaced


def _written_since(
    target: Target, data: bytes, newest: str | None, reread: Callable[[], bytes] | None
) -> bool:
    """Whether the saved file changed since `data` was read, or the journal
    holds a record after `newest` that wrote it (read under the lock)."""
    if reread is not None:
        try:
            if reread() != data:
                return True
        except (OSError, WowlabError):
            return True
    try:
        records = guard.history()
    except (guard.GuardError, OSError, ValueError):
        # Held already, and confirmed by hand: the bytes decide.
        return False
    ids = [r.id for r in records]
    later = records[ids.index(newest) + 1 :] if newest in ids else records
    if newest is not None and newest not in ids:
        return True
    want = target.file.replace("\\", "/").casefold()
    return any(
        not r.rolled_back
        and _same_folder(r.flavor_path, target.flavor_path)
        and any(c.path.replace("\\", "/").casefold() == want for c in r.paths)
        for r in later
    )


def _sync_open(
    conn: sqlite3.Connection,
    path: Path,
    target: Target,
    data: bytes,
    book: crewbook.CrewBook,
    *,
    by_hand: bool,
    confirm: Callable[[SyncPlan, str], bool] | None,
    reread: Callable[[], bytes] | None = None,
    ident: tuple[int, int] | None = None,
    unsynced: frozenset[str] = frozenset(),
) -> SyncOutcome:
    meta = _meta(conn)
    synced_before = "install_root" in meta
    if synced_before and meta.get("install_root") != target.install_root:
        return _elsewhere(path, meta.get("install_root"), meta.get("flavor_folder"), target.account)
    reasons, newest = _journal(target, _text(meta.get("journal_record")), synced_before)
    if synced_before and (meta.get("book_started"), meta.get("account")) != _identity(book, target):
        reasons = ["other_book", *reasons]
    sha = hashlib.sha256(data).hexdigest()
    if not reasons and meta.get("book_sha256") == sha:
        if meta.get("journal_record") != newest:
            with _transaction(conn):
                _still(path, ident)
                conn.execute(_SQL_META_SET, ("journal_record", newest))
        return SyncOutcome(
            state="unchanged",
            words="wowlab's crew database already holds everything in the crew book.",
            database=str(path),
        )
    mode: Mode = "new_book" if "other_book" in reasons else "restored" if reasons else "normal"
    now = time.time_ns()
    if reasons:
        _, _, plan = _changes(_rows(conn), book, mode, now, unsynced)
        plan = plan.model_copy(update={"matches_added": len(_new_matches(conn, book))})
        words = _held_words(reasons)
        if not by_hand:
            return SyncOutcome(
                state="held", words=words, held=reasons, plan=plan, database=str(path)
            )
        if confirm is None or not confirm(plan, words):
            return SyncOutcome(
                state="declined",
                words="Nothing was synced; the crew database is as it was.",
                held=reasons,
                plan=plan,
                database=str(path),
            )
    with _transaction(conn):
        # Under the write lock: the file is still the one opened, the book
        # was not written since it was read, and only then today's copy is
        # made, of the state this lock protects.
        _still(path, ident)
        if _written_since(target, data, newest, reread):
            raise _StaleBook
        if synced_before:
            _daily_copy(conn, path)
        rows = _rows(conn)
        added, updated, plan = _changes(rows, book, mode, now, unsynced)
        games = _new_matches(conn, book)
        plan = plan.model_copy(update={"matches_added": len(games)})
        _write(
            conn, added, updated, _meta_rows(target, book, data, newest, meta), games, book.matches
        )
        plan = plan.model_copy(update={"messages_added": _write_chat(conn, book.chat)})
    total = len(rows) + len(added)
    return SyncOutcome(
        state="synced",
        words=(
            f"Synced the crew book into wowlab's crew database: {plan.players_added} added, "
            f"{plan.players_updated} updated{_matches_words(plan.matches_added)}"
            f"{_messages_words(plan.messages_added)}; it keeps "
            f"{total:,} {'player' if total == 1 else 'players'}.{kept_words(plan)}"
        ),
        held=reasons,
        plan=plan,
        database=str(path),
    )


# ─── another root, a renamed flavor folder: --adopt ─────────────────────────


def _peek(path: Path) -> dict[str, object] | None:
    """`meta` of a crew database, read-only; None when it is not one."""
    try:
        conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=LOCK_WAIT_SECONDS)
    except sqlite3.Error:
        return None
    try:
        if conn.execute(_SQL_READ_APP_ID).fetchone()[0] != APPLICATION_ID:
            return None
        return _meta(conn)
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _orphans(target: Target) -> list[tuple[object, object, Path]]:
    """Crew databases of this game account under another flavor folder
    whose own install folder (the root and flavor folder they were filled
    from) is gone: a flavor folder renamed, or an install moved. Each is
    (install root, flavor folder, path)."""
    root = crew_root()
    try:
        folders = sorted(root.iterdir())
    except OSError:
        return []
    found: list[tuple[object, object, Path]] = []
    for folder in folders:
        if folder.name == target.flavor_folder or not stat.S_ISDIR(os.lstat(folder).st_mode):
            continue
        candidate = folder / (target.account + SUFFIX)
        try:
            if not stat.S_ISREG(os.lstat(candidate).st_mode):
                continue
        except OSError:
            continue
        meta = _peek(candidate)
        if meta is None:
            continue
        was_root, was_folder = meta.get("install_root"), meta.get("flavor_folder")
        if not isinstance(was_root, str) or not isinstance(was_folder, str):
            continue
        if not Path(was_root, was_folder).is_dir():
            found.append((was_root, was_folder, candidate))
    return found


def _move_with_copies(source: Path, dest: Path) -> None:
    """Move a database and every copy wowlab keeps of it; nothing is left
    behind and nothing at `dest` is replaced."""
    _private_folder(dest.parent)
    _clear_temps(source)
    moves = [(source, dest)]
    journal = source.with_name(source.name + "-journal")
    if os.path.lexists(journal):  # a hot journal travels with its database
        moves.append((journal, dest.with_name(dest.name + "-journal")))
    for f in _copies_of(source):
        moves.append((f, dest.with_name(dest.name + f.name[len(source.name) :])))
    for _, to in moves:
        if os.path.lexists(to):
            raise CrewDbError(f"{to} is already there, so nothing was moved.")
    for frm, to in moves:
        frm.replace(to)


def adopt(target: Target) -> AdoptOutcome:
    """`wowlab crew sync --adopt`: make the crew database of this book's
    game account, filled from another install root or from a flavor folder
    since renamed, this install's. Takes only a file from wowlab's own
    `crew/` folder carrying the `application_id`; moves it (no copy is left
    behind); never merges two databases."""
    path = database_path(target.flavor_folder, target.account)
    moved_from: Path | None = None
    if os.path.lexists(path):
        meta = _peek(path)
        if meta is None:
            raise _not_ours(path)
        was_root, was_folder = meta.get("install_root"), meta.get("flavor_folder")
        if was_root == target.install_root:
            raise CrewDbError(
                f"The crew database {path} is already this install's, so there is nothing to "
                "adopt. Nothing was changed."
            )
    else:
        orphans = _orphans(target)
        if not orphans:
            raise CrewDbError(
                f"wowlab keeps no other crew database for game account {target.account}, so "
                "there is nothing to adopt. Nothing was changed."
            )
        if len(orphans) > 1:
            listed = "; ".join(str(p) for _, _, p in orphans)
            raise CrewDbError(
                f"{len(orphans)} crew databases could be this book's ({listed}); wowlab never "
                "merges two, so it adopts none. Nothing was changed."
            )
        was_root, was_folder, moved_from = orphans[0]
        _under_crew(moved_from, depth=2)
        _move_with_copies(moved_from, path)
    conn = _open(path, create=False)
    assert conn is not None
    try:
        with _transaction(conn):
            conn.executemany(
                _SQL_META_SET,
                [("install_root", target.install_root), ("flavor_folder", target.flavor_folder)],
            )
    except sqlite3.OperationalError as exc:
        raise CrewDbError(f"The crew database {path} could not be adopted ({exc}).") from exc
    finally:
        conn.close()
    return AdoptOutcome(
        database=str(path),
        moved_from=str(moved_from) if moved_from is not None else None,
        was_root=_text(was_root),
        was_flavor_folder=_text(was_folder),
        words=(
            f"wowlab's crew database for game account {target.account} is now this install's "
            f"({path})" + (f", moved from {moved_from}" if moved_from is not None else "") + "."
        ),
    )


def _copies_of(path: Path) -> list[Path]:
    """The copies wowlab keeps beside the database at `path`: daily ones
    and the one kept before a schema change."""
    try:
        entries = list(path.parent.iterdir())
    except OSError:
        return []
    return sorted(
        f
        for f in entries
        if f.name.startswith(path.name)
        and (
            _DAILY.search(f.name[len(path.name) :])
            or _BEFORE_SCHEMA.search(f.name[len(path.name) :])
        )
    )


def _temps_of(path: Path) -> list[Path]:
    """Temporary files a copy of the database at `path` is made in
    (`.<name>….tmp`, and SQLite's `-journal` of one): a run killed while it
    made a copy leaves a whole copy of the database there."""
    try:
        entries = list(path.parent.iterdir())
    except OSError:
        return []
    return sorted(
        f
        for f in entries
        if f.name.startswith("." + path.name)
        and (f.name.endswith(".tmp") or f.name.endswith(".tmp-journal"))
    )


def _clear_temps(path: Path) -> None:
    """Delete every temporary copy left beside the database (a run in
    progress that loses its own is told by `_copy`, and makes none)."""
    for f in _temps_of(path):
        with contextlib.suppress(FileNotFoundError):
            f.unlink()


_SQL_COUNT_PLAYERS = "SELECT count(*), coalesce(sum(in_book), 0) FROM players"
# M22-22: a player only a set-aside encounter holds (`by_map` 2: its map not
# in the game's map table) is kept, for a later table, but neither counted
# nor listed: never in the game's list, no group, no match, no rating or
# note, and no encounter that is not set aside.
# M22-02: nor a player the Spy addon saw (any of its three tables).
_SQL_ASIDE_ONLY_KEYS = (
    "SELECT player_key FROM players WHERE in_book = 0 AND met = 0 AND met_seen = 0"
    " AND allied = 0 AND faced = 0 AND allied_seen = 0 AND faced_seen = 0"
    " AND pvp_last IS NULL AND rating IS NULL AND note IS NULL"
    " AND player_key NOT IN (SELECT player_key FROM match_players)"
    " AND player_key IN (SELECT p.player_key FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id WHERE e.by_map = 2)"
    " AND player_key NOT IN (SELECT p.player_key FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id WHERE e.by_map != 2)"
    " AND player_key NOT IN (SELECT player_key FROM spy_sightings)"
    " AND player_key NOT IN (SELECT player_key FROM spy_players)"
    " AND player_key NOT IN (SELECT player_key FROM spy_fights)"
    " AND player_key NOT IN (SELECT player_key FROM bg_kills)"
)
_SQL_COUNT_PLAYERS_6 = (
    "SELECT count(*), coalesce(sum(in_book), 0) FROM players WHERE player_key NOT IN"
    " (SELECT player_key FROM players WHERE in_book = 0 AND met = 0 AND met_seen = 0"
    " AND allied = 0 AND faced = 0 AND allied_seen = 0 AND faced_seen = 0"
    " AND pvp_last IS NULL AND rating IS NULL AND note IS NULL"
    " AND player_key NOT IN (SELECT player_key FROM match_players)"
    " AND player_key IN (SELECT p.player_key FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id WHERE e.by_map = 2)"
    " AND player_key NOT IN (SELECT p.player_key FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id WHERE e.by_map != 2))"
)
# The same from schema 8 on (M22-02): a player the Spy addon saw counts.
_SQL_COUNT_PLAYERS_8 = (
    "SELECT count(*), coalesce(sum(in_book), 0) FROM players WHERE player_key NOT IN"
    " (SELECT player_key FROM players WHERE in_book = 0 AND met = 0 AND met_seen = 0"
    " AND allied = 0 AND faced = 0 AND allied_seen = 0 AND faced_seen = 0"
    " AND pvp_last IS NULL AND rating IS NULL AND note IS NULL"
    " AND player_key NOT IN (SELECT player_key FROM match_players)"
    " AND player_key IN (SELECT p.player_key FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id WHERE e.by_map = 2)"
    " AND player_key NOT IN (SELECT p.player_key FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id WHERE e.by_map != 2)"
    " AND player_key NOT IN (SELECT player_key FROM spy_sightings)"
    " AND player_key NOT IN (SELECT player_key FROM spy_players)"
    " AND player_key NOT IN (SELECT player_key FROM spy_fights))"
)
# The same from schema 9 on (M22-15): a player a battleground killing blow
# or death names counts.
_SQL_COUNT_PLAYERS_9 = (
    "SELECT count(*), coalesce(sum(in_book), 0) FROM players WHERE player_key NOT IN"
    " (SELECT player_key FROM players WHERE in_book = 0 AND met = 0 AND met_seen = 0"
    " AND allied = 0 AND faced = 0 AND allied_seen = 0 AND faced_seen = 0"
    " AND pvp_last IS NULL AND rating IS NULL AND note IS NULL"
    " AND player_key NOT IN (SELECT player_key FROM match_players)"
    " AND player_key IN (SELECT p.player_key FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id WHERE e.by_map = 2)"
    " AND player_key NOT IN (SELECT p.player_key FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id WHERE e.by_map != 2)"
    " AND player_key NOT IN (SELECT player_key FROM spy_sightings)"
    " AND player_key NOT IN (SELECT player_key FROM spy_players)"
    " AND player_key NOT IN (SELECT player_key FROM spy_fights)"
    " AND player_key NOT IN (SELECT player_key FROM bg_kills))"
)
_SQL_COUNT_MATCHES = "SELECT count(*) FROM matches"


class DatabaseSummary(_Model):
    """One crew database as `doctor` reports it (ADR-0036 term 4, §21.4):
    the game account folder it is for, its path, its size in bytes, how
    many copies wowlab keeps beside it, and how many players and matches it
    keeps (None, with `reason`, when it cannot be read). Never a row, and
    never `meta`'s install root."""

    account: str
    path: str
    size: int
    copies: int
    players: int | None
    not_in_game_list: int | None
    matches: int | None
    reason: str | None = None
    # M20-18: open-world encounters, the opponents in them and the combat
    # logs read; counts only.
    world_encounters: int | None = None
    world_opponents: int | None = None
    world_logs: int | None = None


def _counts(path: Path) -> tuple[int, int, int, tuple[int, int, int] | None] | str:
    """(players, of them not in the game's list, matches, and the world
    counts or None before schema 4), read-only; or why they could not be
    read, in wowlab's words."""
    try:
        conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=LOCK_WAIT_SECONDS)
    except sqlite3.Error:
        return "wowlab could not open it"
    try:
        if conn.execute(_SQL_READ_APP_ID).fetchone()[0] != APPLICATION_ID:
            return "it is not a crew database wowlab made"
        version = conn.execute(_SQL_READ_VERSION).fetchone()[0]
        if version > SCHEMA:
            return "a newer wowlab wrote it; update wowlab to read it"
        if version >= 9:
            players, in_book = conn.execute(_SQL_COUNT_PLAYERS_9).fetchone()
        elif version >= 8:
            players, in_book = conn.execute(_SQL_COUNT_PLAYERS_8).fetchone()
        elif version >= 6:
            players, in_book = conn.execute(_SQL_COUNT_PLAYERS_6).fetchone()
        else:
            players, in_book = conn.execute(_SQL_COUNT_PLAYERS).fetchone()
        (matches,) = conn.execute(_SQL_COUNT_MATCHES).fetchone()
        world: tuple[int, int, int] | None = None
        if _has_world(conn):
            if version >= 6:
                encounters, opponents, logs = conn.execute(_SQL_COUNT_WORLD_6).fetchone()
            else:
                encounters, opponents, logs = conn.execute(_SQL_COUNT_WORLD).fetchone()
            world = (int(encounters), int(opponents), int(logs))
    except sqlite3.Error:
        return "wowlab could not read it now"
    finally:
        conn.close()
    return int(players), int(players) - int(in_book), int(matches), world


def summaries(flavor_folder: str) -> list[DatabaseSummary]:
    """Every crew database wowlab keeps for this flavor folder, one per game
    account, as `doctor` reports them: read-only, never a row (§21.3, "It is
    the only copy"). Empty when there is none."""
    try:
        folder = _under_crew(crew_root() / _component(flavor_folder, "flavor"), depth=1)
        entries = sorted(folder.iterdir())
    except (CrewDbError, OSError):
        return []
    out: list[DatabaseSummary] = []
    for f in entries:
        if not f.name.endswith(SUFFIX) or f.name.startswith("."):
            continue
        try:
            st = os.lstat(f)
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode):
            continue
        counts = _counts(f)
        read = not isinstance(counts, str)
        world = counts[3] if not isinstance(counts, str) else None
        out.append(
            DatabaseSummary(
                account=f.name[: -len(SUFFIX)],
                path=str(f),
                size=st.st_size,
                copies=len(_copies_of(f)),
                players=counts[0] if not isinstance(counts, str) else None,
                not_in_game_list=counts[1] if not isinstance(counts, str) else None,
                matches=counts[2] if not isinstance(counts, str) else None,
                reason=None if read else str(counts),
                world_encounters=world[0] if world else None,
                world_opponents=world[1] if world else None,
                world_logs=world[2] if world else None,
            )
        )
    return out


def copies(flavor_folder: str, account: str) -> list[Path]:
    """The copies wowlab keeps beside the database: daily ones and the one
    kept before a schema change."""
    return _copies_of(database_path(flavor_folder, account))


# ─── forget (§21.3, "Writing"; brought forward from M20-02 on 2026-11-19) ───

_SQL_FORGET_PLAYER = "DELETE FROM players WHERE player_key = ?"
_SQL_FORGET_IN_MATCHES = "DELETE FROM match_players WHERE player_key = ?"
_SQL_PLAYER_COLUMNS = "PRAGMA table_info(players)"
_SQL_SCORES = "SELECT player_key, score FROM players WHERE score IS NOT NULL"
_SQL_DROP_SCORE = "UPDATE players SET score = NULL, score_at = NULL WHERE player_key = ?"
# M22-02: a player's rows of what the Spy addon saw (never Spy's own file).
_SQL_FORGET_IN_SPY = (
    "DELETE FROM spy_sightings WHERE player_key = ?",
    "DELETE FROM spy_players WHERE player_key = ?",
    "DELETE FROM spy_fights WHERE player_key = ?",
)
# M22-15: their battleground killing blows and deaths from the combat log.
_SQL_FORGET_IN_BG = "DELETE FROM bg_kills WHERE player_key = ?"
_SQL_BG_KEYS = "SELECT DISTINCT player_key FROM bg_kills"
_SQL_HAS_BG = "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = 'bg_kills'"


def _has_bg(conn: sqlite3.Connection) -> bool:
    """Whether this file has `bg_kills` (a copy kept before schema 9 does
    not)."""
    return bool(conn.execute(_SQL_HAS_BG).fetchone()[0])


def _gone(path: Path) -> None:
    """Remove a file and SQLite's rollback journal beside it."""
    for f in (path, path.with_name(path.name + "-journal")):
        with contextlib.suppress(FileNotFoundError):
            f.unlink()


def _has_score(conn: sqlite3.Connection) -> bool:
    """Whether this file's players table has the scoreboard line (a copy
    kept before schema 3 does not)."""
    return any(r[1] == "score" for r in conn.execute(_SQL_PLAYER_COLUMNS))


def _forget_rows(conn: sqlite3.Connection, keys: Sequence[str]) -> None:
    """Delete the players `keys` (those keys only: a GUID never adds one,
    §21.3) and take them out of every match; then drop, from every other
    player, a kept scoreboard line whose text holds one of them (the line,
    not the row), so no copy of the name stays in another player's data."""
    world = _has_world(conn)
    names = _has_log_names(conn)
    spied = _has_spy(conn)
    fought = _has_bg(conn)
    if _has_chat(conn):  # M22-12: their whispers, invites and Trade lines
        _forget_chat(conn, keys)
    for key in keys:
        conn.execute(_SQL_FORGET_PLAYER, (key,))
        if fought:  # M22-15: their battleground killing blows and deaths
            conn.execute(_SQL_FORGET_IN_BG, (key,))
        conn.execute(_SQL_FORGET_IN_MATCHES, (key,))
        if world:  # M20-18: their part in every open-world encounter
            conn.execute(_SQL_FORGET_IN_WORLD, (key,))
        if names:  # M21-02: what a log's unit name gave besides the key
            conn.execute(_SQL_FORGET_LOG_NAMES, (key,))
        if spied:  # M22-02: what the Spy addon saw of them
            for statement in _SQL_FORGET_IN_SPY:
                conn.execute(statement, (key,))
    if spied:
        # The next sync reads Spy's files again, as the forget says it will.
        conn.execute(_SQL_FORGET_SPY_FILES)
    if world:
        _forget_in_log_states(conn, keys)
    if not _has_score(conn):
        return
    wanted = [crewbook.fold(k) for k in keys if crewbook.fold(k)]
    held = [(str(k), s) for k, s in conn.execute(_SQL_SCORES).fetchall()]
    for key, score in held:
        if any(w in text for w in wanted for text in _score_texts(score)):
            conn.execute(_SQL_DROP_SCORE, (key,))


def _state_of(text: object) -> worldpvp.ZoneState | None:
    if not isinstance(text, str):
        return None
    try:
        return worldpvp.ZoneState.model_validate_json(text)
    except ValueError:
        return None


def _state_keys(state: worldpvp.ZoneState) -> dict[str, set[str]]:
    """Each saved name's keys, by GUID: the key it makes on any realm the
    state knows (a name with no realm part is on yours), read both with and
    without second names (M21-02: a four-part name is `<First>-<Second>` on
    a flavor that has them), so a forget finds it either way."""
    homes: list[str | None] = [None, *state.homes.values()]
    out: dict[str, set[str]] = {}
    for guid, name in state.names.items():
        made = (
            worldpvp.player_key(name, home, second_names=second)
            for home in homes
            for second in (False, True)
        )
        out[guid] = {m[0] for m in made if m is not None}
    return out


def _forget_in_log_states(conn: sqlite3.Connection, keys: Sequence[str]) -> None:
    """Drop the forgotten keys' names and GUIDs from what each read log
    keeps with its offset (`ZoneState.names`, for naming a pet's owner): a
    name is theirs when it makes their key on any realm the state knows, or
    folds to it."""
    wanted = {crewbook.fold(k) for k in keys}
    for log_id, text in conn.execute(_SQL_WORLD_LOG_STATES).fetchall():
        if not isinstance(text, str):
            continue
        try:
            state = worldpvp.ZoneState.model_validate_json(text)
        except ValueError:
            conn.execute(_SQL_WORLD_LOG_SET_STATE, (None, log_id))  # unreadable: dropped
            continue
        made = _state_keys(state)
        kept = {
            guid: name
            for guid, name in state.names.items()
            if not any(crewbook.fold(k) in wanted for k in made.get(guid, ()))
        }
        # M22-15: the last second's swings name GUIDs only; a forget drops
        # them all (at worst one swing's second line counts once more).
        if len(kept) != len(state.names) or state.swings:
            new = state.model_copy(update={"names": kept, "swings": []}).model_dump_json()
            conn.execute(_SQL_WORLD_LOG_SET_STATE, (new, log_id))


def _score_texts(score: object) -> list[str]:
    """A kept scoreboard line as the texts a name could hide in, folded as
    names are compared (§20.2): the stored JSON as it is, and each field
    name and text value it decodes to (an escaped spelling included). Text
    that is not JSON is searched as it is."""
    if not isinstance(score, str):
        return []
    out = [crewbook.fold(score)]
    try:
        loaded = json.loads(score)
    except ValueError:
        return out
    if isinstance(loaded, dict):
        for k, v in loaded.items():
            out.append(crewbook.fold(str(k)))
            if isinstance(v, str):
                out.append(crewbook.fold(v))
    return out


def _forget_in(path: Path, keys: Sequence[str]) -> None:
    """Delete the players `keys` from one copy, with `secure_delete` on, in
    one transaction, and leave no rollback journal."""
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
        raise _not_ours(path)
    conn = _connect(path)
    try:
        if conn.execute(_SQL_READ_APP_ID).fetchone()[0] != APPLICATION_ID:
            raise _not_ours(path)
        _settings(conn)
        with _transaction(conn):
            _forget_rows(conn, keys)
    finally:
        conn.close()


def holds(flavor_folder: str, account: str) -> list[str]:
    """The keys of every player wowlab's crew database keeps for this book:
    its players, any key a match it keeps names (a player the game's list
    dropped before a sync saw them may be in a match only), any key in an
    open-world encounter, any key a read log's saved state names (M20-18: a
    hostile player kept to name a pet's owner), and any key the Spy addon's
    rows name (M22-02), and any key a battleground killing blow or death
    names (M22-15)."""
    keys = [r.key for r in read(flavor_folder, account)]

    def use(conn: sqlite3.Connection) -> list[str]:
        held = [str(r[0]) for r in conn.execute(_SQL_MATCH_KEYS)]
        if _has_spy(conn):  # M22-02
            held += [str(r[0]) for r in conn.execute(_SQL_SPY_KEYS)]
        if _has_bg(conn):  # M22-15
            held += [str(r[0]) for r in conn.execute(_SQL_BG_KEYS)]
        if _has_chat(conn):  # M22-12
            held += [str(r[0]) for r in conn.execute(_SQL_CHAT_KEYS)]
        if _has_world(conn):
            held += [str(r[0]) for r in conn.execute(_SQL_WORLD_KEYS)]
            for _, text in conn.execute(_SQL_WORLD_LOG_STATES).fetchall():
                state = _state_of(text)
                if state is not None:
                    held += sorted({k for ks in _state_keys(state).values() for k in ks})
        return held

    in_matches = _read_with(flavor_folder, account, use)
    more = in_matches if isinstance(in_matches, list) else []
    return list(dict.fromkeys([*keys, *sorted(more)]))


class _Holding:
    """A change to wowlab's crew database made in the same command as a
    write of the saved file: `hold()` opens the database and takes its write
    lock before the saved file is written, so no sync can commit what it
    read before that write; `release()` lets go of it. Without a database
    there is nothing to hold."""

    _verb = "change"

    def __init__(self, flavor_folder: str, account: str) -> None:
        self.path = database_path(flavor_folder, account)
        self._conn: sqlite3.Connection | None = None

    def hold(self) -> None:
        """Open the database and take its write lock; a lock another wowlab
        holds past `LOCK_WAIT_SECONDS` is refused before anything is written."""
        try:
            conn = _open(self.path, create=False)
        except sqlite3.OperationalError as exc:
            raise self._busy(exc) from exc
        if conn is None:
            return
        try:
            conn.execute(_SQL_BEGIN)
        except sqlite3.OperationalError as exc:
            conn.close()
            raise self._busy(exc) from exc
        self._conn = conn

    def _busy(self, exc: Exception) -> CrewDbError:
        return CrewDbError(
            f"Another wowlab is using the crew database {self.path} ({exc}), so the "
            f"{self._verb} did not start. Nothing was changed; run it again."
        )

    def release(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            with contextlib.suppress(sqlite3.Error):
                conn.execute(_SQL_ROLLBACK)
            conn.close()


class Forgetting(_Holding):
    """A forget of players (`keys`; None: every one) from wowlab's crew
    database and every copy it keeps. `hold()` takes the database's write
    lock before the saved file is written, so no sync can commit what it
    read before that write; `finish()` removes the players under that lock
    (or, for every player, deletes the database and its copies) and then
    rewrites each copy, listed only now, after the database was opened (and
    so after any copy a schema change made); `release()` lets go. Not
    undoable: snapshots do not cover the database."""

    _verb = "forget"

    def __init__(self, flavor_folder: str, account: str, keys: Sequence[str] | None) -> None:
        super().__init__(flavor_folder, account)
        self.keys = None if keys is None else list(keys)

    def finish(self) -> int:
        """Remove the players (or everything) and return how many files
        were rewritten or deleted. All of it happens while the database's
        write lock is held, so no sync copies or recreates what is being
        removed."""
        conn, self._conn = self._conn, None
        if self.keys is None:
            files = [self.path, *_copies_of(self.path), *_temps_of(self.path)]
            held_open: list[Path] = []
            for f in files:
                try:
                    _gone(f)
                except PermissionError:  # an open file on Windows: after the close
                    held_open.append(f)
            if conn is not None:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute(_SQL_ROLLBACK)
                conn.close()
            for f in held_open:
                _gone(f)
            return len(files)
        done = 0
        try:
            if conn is not None:
                _forget_rows(conn, self.keys)
                done += 1
            _clear_temps(self.path)
            for f in _copies_of(self.path):
                try:
                    _forget_in(f, self.keys)
                except (sqlite3.DatabaseError, CrewDbError, OSError):
                    _gone(f)  # a copy wowlab cannot open still may hold them: deleted
                done += 1
            if conn is not None:
                conn.execute(_SQL_COMMIT)
        except sqlite3.Error as exc:
            if conn is not None:
                with contextlib.suppress(sqlite3.Error):
                    conn.execute(_SQL_ROLLBACK)
            raise CrewDbError(f"The crew database {self.path} was not changed ({exc}).") from exc
        finally:
            if conn is not None:
                conn.close()
        return done


def forget(flavor_folder: str, account: str, keys: Sequence[str] | None) -> int:
    """`Forgetting` in one step, for a forget that writes no game file."""
    forgetting = Forgetting(flavor_folder, account, keys)
    forgetting.hold()
    try:
        return forgetting.finish()
    finally:
        forgetting.release()


# ─── rate and note (§21.3, "Writing"; M20-02) ────────────────────────────────

_SQL_PLAYER_MARKS = "SELECT rating, note FROM players WHERE player_key = ?"
_SQL_SET_MARK: dict[str, str] = {
    "rating": "UPDATE players SET rating = ?, rating_own = ?, marks_changed = ?"
    " WHERE player_key = ?",
    "note": "UPDATE players SET note = ?, note_own = ?, marks_changed = ? WHERE player_key = ?",
}

MarkField = Literal["rating", "note"]


class RowChanged(CrewDbError):  # noqa: N818 - the player's words: the row changed
    """The player's row is not as the plan read it: nothing was written."""


def _mark_value(field: MarkField, value: str | None) -> str | None:
    """`value`, refused unless it is what the desk may store in `field`:
    good, bad or none for a rating; for a note, text that passes the same
    rule as a note in the saved file (`crewedit.check_note`)."""
    if field == "rating":
        if value not in (None, "good", "bad"):
            raise CrewDbError("A rating is good, bad or none. Nothing was changed.")
        return value
    if value is not None and crewedit.check_note(value) != value:
        raise CrewDbError("The note is not one wowlab stores as it is. Nothing was changed.")
    return value


def _set_mark(
    conn: sqlite3.Connection, key: str, field: MarkField, value: str | None, *, own: bool
) -> bool:
    """Set the player's rating or note, whether it is the database's own
    (a sync then keeps it, §21.3, decision 20), and the time it changed.
    Whether the database holds the player."""
    done = conn.execute(_SQL_SET_MARK[field], (value, int(own), time.time_ns(), key))
    return done.rowcount > 0


class Marking(_Holding):
    """A rating or note (`field`, `value`) on one player, written to wowlab's
    crew database after the saved file, in the same command. `hold()` takes
    the database's write lock before the saved file is written; `finish()`
    sets the row's field under that lock (a player the database does not
    keep yet is added by the next sync, from the saved file); `release()`
    lets go. The field it sets was written through the saved file, so it is
    never the database's own: a later sync of a book put back (an `undo` of
    this write) takes the file's value again. The other field is left as it
    is, its own or not (§21.3)."""

    def __init__(
        self,
        flavor_folder: str,
        account: str,
        key: str,
        field: MarkField,
        value: str | None,
    ) -> None:
        super().__init__(flavor_folder, account)
        self._verb = "rate" if field == "rating" else "note"
        self.key = key
        self.field: MarkField = field
        self.value = _mark_value(field, value)

    def finish(self) -> bool:
        """Set the field; whether the database held the player."""
        conn, self._conn = self._conn, None
        if conn is None:
            return False
        try:
            held = _set_mark(conn, self.key, self.field, self.value, own=False)
            conn.execute(_SQL_COMMIT)
        except sqlite3.Error as exc:
            with contextlib.suppress(sqlite3.Error):
                conn.execute(_SQL_ROLLBACK)
            raise CrewDbError(f"The crew database {self.path} was not changed ({exc}).") from exc
        finally:
            conn.close()
        return held


def marks(flavor_folder: str, account: str, key: str) -> tuple[str | None, str | None] | None:
    """The player's rating and note as wowlab's crew database keeps them;
    None when it does not keep the player (or there is no database)."""
    path = database_path(flavor_folder, account)
    try:
        conn = _open(path, create=False)
    except sqlite3.OperationalError as exc:
        raise CrewDbError(f"The crew database {path} cannot be read now ({exc}).") from exc
    if conn is None:
        return None
    try:
        row = conn.execute(_SQL_PLAYER_MARKS, (key,)).fetchone()
    except sqlite3.Error as exc:
        raise CrewDbError(f"The crew database {path} cannot be read ({exc}).") from exc
    finally:
        conn.close()
    return None if row is None else (_text(row[0]), _text(row[1]))


def mark_only(
    flavor_folder: str,
    account: str,
    key: str,
    field: MarkField,
    value: str | None,
    *,
    expect: tuple[str | None, str | None],
    file_value: str | None = None,
    in_file: bool = False,
) -> None:
    """Set a rating or note on a player only wowlab's crew database keeps
    (the game's list dropped them): no game file is written and nothing is
    journaled, so it cannot be undone. Refused (`RowChanged`) when the row's
    rating and note are no longer `expect`, as the plan read them.
    The value is the database's own (a sync keeps it, decision 20) unless
    the saved file holds the player (`in_file`) with the same value in that
    field (`file_value`): it then agrees with the file again."""
    value = _mark_value(field, value)
    path = database_path(flavor_folder, account)
    try:
        conn = _open(path, create=False)
    except sqlite3.OperationalError as exc:
        raise CrewDbError(
            f"Another wowlab is using the crew database {path} ({exc}). Nothing was changed; "
            "run it again."
        ) from exc
    if conn is None:
        raise RowChanged(
            f"wowlab keeps no crew database at {path} now, so nothing was changed; run the "
            "command again to see the new plan."
        )
    try:
        with _transaction(conn):
            row = conn.execute(_SQL_PLAYER_MARKS, (key,)).fetchone()
            if row is None or (_text(row[0]), _text(row[1])) != expect:
                raise RowChanged(
                    "The player's rating or note in wowlab's crew database changed after the "
                    "plan was made, or the player was forgotten, so nothing was written; run "
                    "the command again to see the new plan."
                )
            _set_mark(conn, key, field, value, own=not (in_file and value == file_value))
    except sqlite3.OperationalError as exc:
        raise CrewDbError(
            f"The crew database {path} was not changed ({exc}); run the command again."
        ) from exc
    finally:
        conn.close()


# ─── the open world, from the combat log (§21.3, M20-18) ─────────────────────

MAX_WORLD_ENCOUNTERS = 20_000
"""At most this many open-world encounters are kept; a scan past it keeps
none of the rest, and says how many."""

_SQL_HAS_WORLD = (
    "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = 'world_encounter_players'"
)
_SQL_HAS_LOG_NAMES = (
    "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = 'log_names'"
)
_SQL_LOG_NAMES_ALL = "SELECT player_key, second_name, realm, region FROM log_names"
_SQL_LOG_NAMES_SET = (
    "INSERT INTO log_names (player_key, second_name, realm, region) VALUES (?, ?, ?, ?)"
    " ON CONFLICT (player_key) DO UPDATE SET second_name = excluded.second_name,"
    " realm = excluded.realm, region = excluded.region"
)
_SQL_FORGET_LOG_NAMES = "DELETE FROM log_names WHERE player_key = ?"
# The 4 -> 5 re-read of launch-form logs (`_requeue_launch_logs`).
_SQL_REQUEUE_LOG_STATES = "SELECT log_id, path, head_sha256, state FROM world_logs ORDER BY log_id"
_SQL_REQUEUE_PART_KEYS = (
    "SELECT DISTINCT player_key FROM world_encounter_players WHERE encounter_id IN"
    " (SELECT encounter_id FROM world_encounters WHERE log_id = ?)"
)
_SQL_REQUEUE_MARK_NOT_REREAD = "UPDATE world_logs SET scanned_at = -1 WHERE log_id = ?"
_SQL_REQUEUE_DROP_PARTS = (
    "DELETE FROM world_encounter_players WHERE encounter_id IN"
    " (SELECT encounter_id FROM world_encounters WHERE log_id = ?)"
)
_SQL_REQUEUE_DROP_ENCOUNTERS = "DELETE FROM world_encounters WHERE log_id = ?"
_SQL_REQUEUE_RESET_LOG = (
    "UPDATE world_logs SET size = 0, read_to = 0, state = NULL, scanned_at = 0 WHERE log_id = ?"
)
_SQL_REQUEUE_DROP_LOG_ONLY_PLAYER = (
    "DELETE FROM players WHERE player_key = ? AND in_book = 0 AND met = 0 AND met_seen = 0"
    " AND allied = 0 AND faced = 0 AND allied_seen = 0 AND faced_seen = 0"
    " AND pvp_last IS NULL AND rating IS NULL AND note IS NULL"
    " AND player_key NOT IN (SELECT player_key FROM world_encounter_players)"
    " AND player_key NOT IN (SELECT player_key FROM match_players)"
)
# The same for `recheck_world`, which runs on a database at this schema
# (M22-02): nor a player the Spy addon saw, nor (M22-15) one a battleground
# killing blow or death names. The 4 -> 5 step above runs before those
# tables exist, and keeps its own.
_SQL_DROP_LOG_ONLY_PLAYER_9 = (
    "DELETE FROM players WHERE player_key = ? AND in_book = 0 AND met = 0 AND met_seen = 0"
    " AND allied = 0 AND faced = 0 AND allied_seen = 0 AND faced_seen = 0"
    " AND pvp_last IS NULL AND rating IS NULL AND note IS NULL"
    " AND player_key NOT IN (SELECT player_key FROM world_encounter_players)"
    " AND player_key NOT IN (SELECT player_key FROM match_players)"
    " AND player_key NOT IN (SELECT player_key FROM spy_sightings)"
    " AND player_key NOT IN (SELECT player_key FROM spy_players)"
    " AND player_key NOT IN (SELECT player_key FROM spy_fights)"
    " AND player_key NOT IN (SELECT player_key FROM bg_kills)"
)
# What a scan says once (M21-02): logs the 4 -> 5 step could not read again.
_SQL_NOT_REREAD_COUNT = "SELECT count(*) FROM world_logs WHERE scanned_at = -1"
_SQL_NOT_REREAD_SAID = "UPDATE world_logs SET scanned_at = 1 WHERE scanned_at = -1"
# A rating or note kept on an old launch-log key follows the player (M21-02).
_SQL_KEYS_OF_GUID = "SELECT player_key FROM players WHERE guid = ? AND player_key != ?"
_SQL_CARRY_MARKS = (
    "UPDATE players SET rating = ?, note = ?, rating_own = ?, note_own = ?,"
    " marks_changed = ?, marks_agreed = ? WHERE player_key = ?"
)
_SQL_HELD_ELSEWHERE = (
    "SELECT (SELECT count(*) FROM world_encounter_players WHERE player_key = ?)"
    " + (SELECT count(*) FROM match_players WHERE player_key = ?)"
)
_SQL_WORLD_LOG_SCANNED_AT = "SELECT scanned_at FROM world_logs WHERE log_id = ?"
# An encounter on a map the database keeps a battleground or arena match on
# is not the open world, whenever that match was synced (`map_id` is the
# client's instance id, as `ZONE_CHANGE`'s first field is).
_SQL_WORLD_PARTS = (
    "SELECT p.player_key, p.side, p.killed_by_you, p.killed_you, e.start_at, e.end_at, e.zone"
    " FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id"
    " WHERE (e.instance_id IS NULL OR e.instance_id NOT IN (SELECT map_id FROM matches))"
    " AND e.by_map != 2"
    " ORDER BY e.end_at, e.encounter_id"
)
_SQL_WORLD_LOG_BY_PATH = (
    "SELECT log_id, path, head_sha256, size, read_to, state FROM world_logs WHERE path = ?"
)
_SQL_WORLD_LOG_BY_HEAD = (
    "SELECT log_id, path, head_sha256, size, read_to, state FROM world_logs"
    " WHERE head_sha256 = ? ORDER BY read_to DESC, log_id"
)
_SQL_WORLD_LOG_INSERT = (
    "INSERT INTO world_logs (path, head_sha256, size, read_to, state, scanned_at)"
    " VALUES (?, ?, ?, ?, ?, ?)"
)
_SQL_WORLD_LOG_UPDATE = (
    "UPDATE world_logs SET path = ?, head_sha256 = ?, size = ?, read_to = ?, state = ?,"
    " scanned_at = ? WHERE log_id = ?"
)
_SQL_WORLD_LOG_DROP = "DELETE FROM world_logs WHERE path = ? AND log_id != ?"
_SQL_WORLD_COUNT = "SELECT count(*) FROM world_encounters"
_SQL_WORLD_INSERT = (
    "INSERT INTO world_encounters"
    " (log_id, owner_guid, start_at, end_at, zone, instance_id, died, by_map)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
)
# The 5 -> 6 re-check of stored encounters against the map table
# (`recheck_world`, M22-22).
_SQL_RECHECK_PENDING = (
    "SELECT encounter_id, instance_id, by_map FROM world_encounters"
    " WHERE by_map IN (0, 2) ORDER BY encounter_id"
)
_SQL_RECHECK_PART_KEYS = (
    "SELECT DISTINCT player_key FROM world_encounter_players WHERE encounter_id = ?"
)
_SQL_RECHECK_DROP_PARTS = "DELETE FROM world_encounter_players WHERE encounter_id = ?"
_SQL_RECHECK_DROP_ENCOUNTER = "DELETE FROM world_encounters WHERE encounter_id = ?"
_SQL_RECHECK_MARK = "UPDATE world_encounters SET by_map = 1 WHERE encounter_id = ?"
_SQL_RECHECK_SET_ASIDE = "UPDATE world_encounters SET by_map = 2 WHERE encounter_id = ?"
_SQL_RECHECK_DROP_ORPHAN_NAMES = (
    "DELETE FROM log_names WHERE player_key = ?"
    " AND player_key NOT IN (SELECT player_key FROM players)"
)
_SQL_WORLD_PLAYER_INSERT = (
    "INSERT INTO world_encounter_players"
    " (encounter_id, player_key, guid, side, hits, killed_by_you, killed_you)"
    " VALUES (?, ?, ?, ?, ?, ?, ?)"
)
_SQL_SET_GUID_IF_NONE = "UPDATE players SET guid = ? WHERE player_key = ? AND guid IS NULL"
_SQL_WORLD_ENCOUNTERS_ALL = (
    "SELECT encounter_id, owner_guid, start_at, end_at, zone, instance_id, died"
    " FROM world_encounters"
    " WHERE (instance_id IS NULL OR instance_id NOT IN (SELECT map_id FROM matches))"
    " AND by_map != 2"
    " ORDER BY start_at DESC, encounter_id DESC"
)
_SQL_WORLD_ENCOUNTERS_OF = (
    "SELECT encounter_id, owner_guid, start_at, end_at, zone, instance_id, died"
    " FROM world_encounters"
    " WHERE (instance_id IS NULL OR instance_id NOT IN (SELECT map_id FROM matches))"
    " AND by_map != 2 AND encounter_id IN"
    " (SELECT encounter_id FROM world_encounter_players WHERE player_key = ?)"
    " ORDER BY start_at DESC, encounter_id DESC"
)
_SQL_WORLD_PLAYERS_ALL = (
    "SELECT encounter_id, player_key, side, killed_by_you, killed_you"
    " FROM world_encounter_players ORDER BY encounter_id, player_key"
)
_SQL_WORLD_KEYS = "SELECT DISTINCT player_key FROM world_encounter_players"
_SQL_FORGET_IN_WORLD = "DELETE FROM world_encounter_players WHERE player_key = ?"
_SQL_WORLD_LOG_STATES = "SELECT log_id, state FROM world_logs WHERE state IS NOT NULL"
_SQL_WORLD_LOG_SET_STATE = "UPDATE world_logs SET state = ? WHERE log_id = ?"
_SQL_COUNT_WORLD = (
    "SELECT"
    " (SELECT count(*) FROM world_encounters"
    " WHERE instance_id IS NULL OR instance_id NOT IN (SELECT map_id FROM matches)),"
    " (SELECT count(DISTINCT p.player_key) FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id"
    " WHERE p.side = 'foe'"
    " AND (e.instance_id IS NULL OR e.instance_id NOT IN (SELECT map_id FROM matches))),"
    " (SELECT count(*) FROM world_logs)"
)
# The same from schema 6 on (M22-22): an encounter set aside (`by_map` 2,
# its map not in the game's map table) counts nowhere.
_SQL_COUNT_WORLD_6 = (
    "SELECT"
    " (SELECT count(*) FROM world_encounters WHERE by_map != 2"
    " AND (instance_id IS NULL OR instance_id NOT IN (SELECT map_id FROM matches))),"
    " (SELECT count(DISTINCT p.player_key) FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id"
    " WHERE p.side = 'foe' AND e.by_map != 2"
    " AND (e.instance_id IS NULL OR e.instance_id NOT IN (SELECT map_id FROM matches))),"
    " (SELECT count(*) FROM world_logs)"
)
_SQL_MATCH_MAPS = "SELECT DISTINCT map_id FROM matches"


@dataclasses.dataclass
class _WorldPart:
    faced: int = 0
    allied: int = 0
    kills: int = 0
    deaths: int = 0
    first: int | None = None
    last: int | None = None
    zone: str | None = None
    # As a foe only (M22-03): the killing blows each way and the start of
    # the first and latest encounter, the open world's part of the record.
    foe_kills: int = 0
    foe_deaths: int = 0
    foe_first: int | None = None
    foe_last: int | None = None


def _log_name_values(p: worldpvp.WorldPlayer) -> tuple[str | None, str | None, str | None] | None:
    """(second name, realm, region) a player's unit name gave besides the
    key, each kept only when it is valid UTF-8 within TEXT_MAX_BYTES; None
    when it gave none of them."""

    def kept(text: str | None) -> str | None:
        size = None if text is None else _bytes_of(text)
        return text if size is not None and 0 < size <= TEXT_MAX_BYTES else None

    values = (kept(p.second_name), kept(p.log_realm), kept(p.region))
    return None if values == (None, None, None) else values


def _has_log_names(conn: sqlite3.Connection) -> bool:
    """Whether this file has `log_names` (a copy kept before schema 5
    does not)."""
    return bool(conn.execute(_SQL_HAS_LOG_NAMES).fetchone()[0])


@dataclasses.dataclass(frozen=True)
class _LogName:
    """What a four-part unit name gave besides its key (M21-02)."""

    second_name: str | None
    realm: str | None
    region: str | None


def _log_names(conn: sqlite3.Connection) -> dict[str, _LogName]:
    """Each key's `log_names` row; empty in a file without the table."""
    if not _has_log_names(conn):
        return {}
    return {
        str(k): _LogName(_text(a), _text(b), _text(c))
        for k, a, b, c in conn.execute(_SQL_LOG_NAMES_ALL).fetchall()
    }


def _has_world(conn: sqlite3.Connection) -> bool:
    """Whether this file has the world tables (a copy kept before schema 4
    does not)."""
    return bool(conn.execute(_SQL_HAS_WORLD).fetchone()[0])


def _world_parts(conn: sqlite3.Connection) -> dict[str, _WorldPart]:
    """Each stored key's part in the open-world encounters the database
    keeps, added up."""
    out: dict[str, _WorldPart] = {}
    if not _has_world(conn):
        return out
    for key, side, killed_by_you, killed_you, start, end, zone in conn.execute(_SQL_WORLD_PARTS):
        part = out.setdefault(str(key), _WorldPart())
        if side == "foe":
            part.faced += 1
            at = int(start)
            part.foe_kills += int(killed_by_you)
            part.foe_deaths += int(killed_you)
            part.foe_first = at if part.foe_first is None else min(part.foe_first, at)
            part.foe_last = at if part.foe_last is None else max(part.foe_last, at)
        else:
            part.allied += 1
        part.kills += int(killed_by_you)
        part.deaths += int(killed_you)
        part.first = int(start) if part.first is None else min(part.first, int(start))
        part.last = int(end)  # in the order of the encounters' ends
        part.zone = _text(zone)
    return out


Resume = Literal["new", "continued", "moved", "restarted", "already_read"]


class WorldResume(_Model):
    """Where a scan of one log starts (§21.3, M20-18): `start`, the offset
    read to before, and `state`, where the log was there. `how`: `new` (a
    log not read before), `continued` (the same log, grown or not), `moved`
    (a log read before under another path: the same first line, and at
    least as long), `restarted` (a log at a path read before, now with
    another first line: a new log, read from its start), `already_read` (a
    file with a known first line, shorter than what was read of it: an
    earlier copy of that log, so nothing is read or kept). `log_id`
    is the database's row of the log, None for a new one."""

    start: int
    state: worldpvp.ZoneState | None = None
    how: Resume
    log_id: int | None = None


class WorldOutcome(_Model):
    """What `crew scan-log` did. `state`: `scanned` (written), `unchanged`
    (nothing new in the log), `skipped` (another wowlab was writing the
    database, or read the same log meanwhile), `elsewhere` (a database for
    this book exists for another install root or flavor folder: `crew sync
    --adopt`). `read_from` and `read_to` are the log's offsets; the counts
    are of this scan: fights counted, fights in a battleground, arena or
    instance (`outside_world`), on a map the game's map table does not
    hold (`unknown_map`, not counted; `unknown_maps` their instance ids, at
    most `worldpvp.MAX_UNKNOWN_MAPS`), before the log's first zone line
    (`no_zone`) or with a time that could not be read (`no_time`); the
    encounters kept and left out (past the cap, or a time out of range);
    the opponents and allies in them, the players added to the database,
    and players not kept (past an encounter's side limit, a name that is
    not Name-Realm, or past `MAX_PLAYERS` in the database); lines whose
    fields could not be read (`bad_lines`), hits from a hostile pet whose
    owner the log does not name (`pet_hits_no_owner`), and how many parts
    the read was kept in (`parts`: a long log is read and kept a bounded
    part at a time). The opponents and allies of a read in parts are
    counted per part."""

    state: Literal["scanned", "unchanged", "skipped", "elsewhere"]
    words: str
    database: str
    how: Resume
    read_from: int
    read_to: int
    fights: int = 0
    outside_world: int = 0
    unknown_map: int = 0
    unknown_maps: list[int] = Field(default_factory=list)
    no_zone: int = 0
    no_time: int = 0
    bad_lines: int = 0
    pet_hits_no_owner: int = 0
    parts: int = 1
    encounters_added: int = 0
    # M22-22: encounters kept but set aside: on a map the game's map table
    # does not hold (`by_map` 2), counted nowhere until a later table names it.
    encounters_set_aside: int = 0
    encounters_left_out: int = 0
    opponents: int = 0
    allies: int = 0
    players_added: int = 0
    players_left_out: int = 0
    # M21-02: this read started a log over that the schema-5 migration
    # queued (a launch-client log an earlier wowlab keyed the old way);
    # how many such logs the migration could not read again (moved,
    # deleted or changed), said once; and how many players' rating or note,
    # kept under such an old key, now sit under their full name, and how
    # many could not be moved because the match was not unambiguous.
    read_again: bool = False
    logs_kept_old_keys: int = 0
    marks_carried: int = 0
    marks_not_carried: int = 0
    # M22-15: in battlegrounds and arenas, your killing blows on other
    # players and your deaths to them kept from this read, your deaths there
    # no hostile player could be credited with, the opponents they name, and
    # those not kept (past `MAX_BG_KILLS`, `worldpvp.MAX_BATTLEGROUND`, a
    # time out of range or a name that is not a key).
    battleground_kills: int = 0
    battleground_deaths: int = 0
    battleground_deaths_uncredited: int = 0
    battleground_opponents: int = 0
    battleground_left_out: int = 0


class CrewWorldEncounterRow(_Model):
    """One open-world encounter wowlab's crew database keeps (§21.3,
    M20-18): when it started and ended (`start`, `end`, seconds since the
    epoch), the zone and the client's instance id, which of your characters
    (`owner_guid`, the game's id the lab-addon stored), whether you died
    (`died`), and by stored key the players who fought you (`foes`), fought
    beside you (`allies`), took your killing blow (`your_kills`) and dealt
    you yours (`killed_you`), as far as the log showed. A forgotten player
    is in none."""

    start: int
    end: int
    zone: str | None
    instance_id: int | None
    owner_guid: str
    died: bool
    foes: list[str]
    allies: list[str]
    your_kills: list[str]
    killed_you: list[str]


_LogRow = tuple[int, str, str, int, int, "worldpvp.ZoneState | None"]


def _log_row(row: tuple[object, ...] | None) -> _LogRow | None:
    if row is None:
        return None
    log_id, path, head, size, read_to, state = row
    zone: worldpvp.ZoneState | None = None
    if isinstance(state, str):
        try:
            zone = worldpvp.ZoneState.model_validate_json(state)
        except ValueError:
            zone = None
    return int(str(log_id)), str(path), str(head), int(str(size)), int(str(read_to)), zone


def _resume(conn: sqlite3.Connection, log: str, size: int, head: str) -> WorldResume:
    if not _has_world(conn):
        return WorldResume(start=0, how="new")
    by_path = _log_row(conn.execute(_SQL_WORLD_LOG_BY_PATH, (log,)).fetchone())
    if by_path is not None:
        log_id, _, was_head, _, read_to, state = by_path
        if was_head == head and size >= read_to:
            return WorldResume(start=read_to, state=state, how="continued", log_id=log_id)
        if was_head == head:  # the same session's log, shorter: a part already read
            return WorldResume(start=size, state=state, how="already_read", log_id=log_id)
        return WorldResume(start=0, how="restarted", log_id=log_id)
    # The first line holds the session's start to the millisecond, so a file
    # elsewhere with a known first line is that log: moved, or a copy. One
    # shorter than what was read is a part already read, and adds nothing.
    known = [_log_row(r) for r in conn.execute(_SQL_WORLD_LOG_BY_HEAD, (head,)).fetchall()]
    for moved in known:
        assert moved is not None
        log_id, _, _, _, read_to, state = moved
        if size >= read_to:
            return WorldResume(start=read_to, state=state, how="moved", log_id=log_id)
    if known:
        first = known[0]
        assert first is not None
        return WorldResume(start=size, state=first[5], how="already_read", log_id=first[0])
    return WorldResume(start=0, how="new")


def world_resume(flavor_folder: str, account: str, log: str, size: int, head: str) -> WorldResume:
    """Where a scan of the log at `log` (its size and the SHA-256 of its
    first line, `head`) starts: a log is told apart by its path, size and
    first line, and read once, resuming at the offset an earlier scan read
    to. Writes nothing but what opening the database needs; with no
    database yet, the log is new."""

    def use(conn: sqlite3.Connection) -> WorldResume:
        return _resume(conn, log, size, head)

    got = _read_with(flavor_folder, account, use)
    return got if isinstance(got, WorldResume) else WorldResume(start=0, how="new")


def world_maps(flavor_folder: str, account: str) -> set[int]:
    """The instance ids of the battlegrounds and arenas the database keeps
    a match on: a fight there is not the open world."""

    def use(conn: sqlite3.Connection) -> set[int]:
        return {int(r[0]) for r in conn.execute(_SQL_MATCH_MAPS)}

    got = _read_with(flavor_folder, account, use)
    return got if isinstance(got, set) else set()


def _world_players(e: worldpvp.WorldEncounter) -> tuple[list[worldpvp.WorldPlayer], int]:
    """An encounter's players, one per stored key (two GUIDs giving one key
    are one row, a foe once a foe), and how many were not kept (a name not
    Name-Realm, or past `MATCH_SIDE_MAX` on a side)."""
    by_key: dict[str, worldpvp.WorldPlayer] = {}
    left_out = e.players_left_out
    sides = {"foe": 0, "ally": 0}
    for p in e.players:
        if not key_ok(p.key):
            left_out += 1
            continue
        held = by_key.get(p.key)
        if held is None:
            if sides[p.side] >= MATCH_SIDE_MAX:
                left_out += 1
                continue
            sides[p.side] += 1
            by_key[p.key] = p
            continue
        by_key[p.key] = held.model_copy(
            update={
                "side": "foe" if "foe" in (held.side, p.side) else "ally",
                "hits": min(held.hits + p.hits, COUNTER_MAX),
                "killed_by_you": held.killed_by_you or p.killed_by_you,
                "killed_you": held.killed_you or p.killed_you,
            }
        )
    return list(by_key.values()), left_out


def _time_ok(t: int) -> bool:
    return TIME_MIN <= t <= int(time.time()) + TIME_AHEAD


def scanned_words(outcome: WorldOutcome) -> str:
    def n(count: int, one: str, many: str) -> str:
        return f"{count:,} {one if count == 1 else many}"

    bg = ""
    if outcome.battleground_kills or outcome.battleground_deaths:
        # M22-15: what the log showed in battlegrounds and arenas.
        bg = (
            ", and from battlegrounds and arenas "
            f"{n(outcome.battleground_kills, 'killing blow', 'killing blows')} of yours on "
            f"players and {n(outcome.battleground_deaths, 'death', 'deaths')} of yours to them"
        )
    return (
        "Read the combat log into wowlab's crew database: "
        f"{n(outcome.encounters_added, 'open-world encounter', 'open-world encounters')} "
        f"with {n(outcome.opponents, 'opponent', 'opponents')} and "
        f"{n(outcome.allies, 'ally', 'allies')}{bg} "
        f"({n(outcome.players_added, 'player', 'players')} new to the database)."
    )


def _world_outcome(state: WorldState, words: str, base: dict[str, object]) -> WorldOutcome:
    return WorldOutcome.model_validate({"state": state, "words": words, **base})


WorldState = Literal["scanned", "unchanged", "skipped", "elsewhere"]


def record_world(
    target: Target,
    log: str,
    size: int,
    head: str,
    resume: WorldResume,
    scan: worldpvp.WorldScan,
) -> WorldOutcome:
    """Keep what one scan of a log found (§21.3, M20-18): its encounters, a
    row for each player the database does not keep yet (name and realm as
    the log gave them, the GUID when it is in the client's shape), and the
    offset read to with where the log was there. One transaction under the
    write lock, after today's copy; the log's row must still be as `resume`
    read it (else another scan read it meanwhile, and this one keeps
    nothing). Never `matches` or the four counters. Never raises for a
    skipped or misplaced scan: the outcome says why."""
    path = database_path(target.flavor_folder, target.account)
    base: dict[str, object] = {
        "database": str(path),
        "how": resume.how,
        "read_from": resume.start,
        "read_to": scan.end,
        "fights": scan.fights,
        "outside_world": scan.outside_world,
        "unknown_map": scan.unknown_map,
        "unknown_maps": scan.unknown_maps,
        "no_zone": scan.no_zone,
        "no_time": scan.no_time,
        "bad_lines": scan.bad_lines,
        "pet_hits_no_owner": scan.pet_hits_no_owner,
        "battleground_deaths_uncredited": scan.battleground_deaths_uncredited,
    }
    exists = os.path.lexists(path)
    if not exists:
        orphan = _orphans(target)
        if orphan:
            root, folder, found = orphan[0]
            words = _elsewhere(found, root, folder, target.account).words
            return _world_outcome("elsewhere", words, base)
    try:
        conn = _open(path, create=True)
    except sqlite3.OperationalError as exc:
        if _locked(exc):
            return _world_outcome("skipped", _skipped(path).words, base)
        raise CrewDbError(f"The crew database {path} cannot be opened ({exc}).") from exc
    assert conn is not None
    try:
        meta = _meta(conn)
        if "install_root" in meta and meta.get("install_root") != target.install_root:
            words = _elsewhere(
                path, meta.get("install_root"), meta.get("flavor_folder"), target.account
            ).words
            return _world_outcome("elsewhere", words, base)
        if resume.how == "already_read":
            return _world_outcome(
                "unchanged",
                "This combat log is an earlier copy of one wowlab has already read, so nothing "
                "was added.",
                base,
            )
        if (
            not scan.encounters
            and not scan.battleground
            and not scan.battleground_uncredited
            and scan.end == resume.start
            and resume.how == "continued"
        ):
            return _world_outcome(
                "unchanged",
                "wowlab's crew database already holds everything in this combat log.",
                base,
            )
        return _record_open(conn, path, exists, (log, size, head), resume, scan, base)
    except _Replaced:
        words = (
            "wowlab's crew database was deleted or replaced while the log was read (a forget "
            "of every player does that), so nothing was kept; run the command again."
        )
        return _world_outcome("skipped", words, base)
    except _ReadMeanwhile:
        words = (
            "Another wowlab read this combat log into the crew database meanwhile, so this "
            "scan kept nothing; run the command again to read what is new."
        )
        return _world_outcome("skipped", words, base)
    except sqlite3.OperationalError as exc:
        if _locked(exc):
            return _world_outcome("skipped", _skipped(path).words, base)
        raise CrewDbError(f"The crew database {path} could not be written ({exc}).") from exc
    except sqlite3.Error as exc:
        raise CrewDbError(f"The crew database {path} could not be written ({exc}).") from exc
    finally:
        conn.close()


class _ReadMeanwhile(Exception):  # noqa: N818 - a signal, not an error
    """Another scan moved the log's row after this one read it."""


def _record_open(
    conn: sqlite3.Connection,
    path: Path,
    existed: bool,
    seen: tuple[str, int, str],
    resume: WorldResume,
    scan: worldpvp.WorldScan,
    base: dict[str, object],
) -> WorldOutcome:
    log, size, head = seen
    ident = _ident(path)
    now_ns = time.time_ns()
    added = left_out = players_left_out = set_aside = 0
    inserted: set[str] = set()  # the players this read added a row for
    foes: set[str] = set()
    allies: set[str] = set()
    with _transaction(conn):
        _still(path, ident)
        if _resume(conn, log, size, head) != resume:
            raise _ReadMeanwhile
        if existed:
            _daily_copy(conn, path)
        rows = _rows(conn)
        kept = int(conn.execute(_SQL_WORLD_COUNT).fetchone()[0])
        state = scan.state.model_dump_json()
        at = int(time.time())
        read_again = False
        # Counted before this log's row is written: it may be one of them.
        kept_old = int(conn.execute(_SQL_NOT_REREAD_COUNT).fetchone()[0])
        if kept_old:
            conn.execute(_SQL_NOT_REREAD_SAID)
        if resume.log_id is None:
            cursor = conn.execute(_SQL_WORLD_LOG_INSERT, (log, head, size, scan.end, state, at))
            log_id = cursor.lastrowid
        else:
            log_id = resume.log_id
            was = conn.execute(_SQL_WORLD_LOG_SCANNED_AT, (log_id,)).fetchone()
            read_again = was is not None and was[0] == 0  # queued by the 4 -> 5 step
            conn.execute(_SQL_WORLD_LOG_DROP, (log, log_id))
            conn.execute(_SQL_WORLD_LOG_UPDATE, (log, head, size, scan.end, state, at, log_id))
        seen_full: dict[str, tuple[worldpvp.WorldPlayer, str]] = {}
        for e in scan.encounters:
            if kept >= MAX_WORLD_ENCOUNTERS or not (_time_ok(e.start) and _time_ok(e.end)):
                left_out += 1
                continue
            players, out = _world_players(e)
            players_left_out += out
            values = (
                log_id,
                e.owner_guid,
                e.start,
                e.end,
                e.zone,
                e.instance_id,
                int(e.died),
                2 if e.unknown_map else int(e.by_map),
            )
            encounter_id = conn.execute(_SQL_WORLD_INSERT, values).lastrowid
            kept += 1
            if e.unknown_map:
                set_aside += 1
            else:
                added += 1
            for p in players:
                if p.key not in rows and len(rows) >= MAX_PLAYERS:
                    # A player only the log names counts against the
                    # database's bound as a sync's do: past it, not kept.
                    players_left_out += 1
                    continue
                guid = p.guid if guid_kept(p.guid) else None
                conn.execute(
                    _SQL_WORLD_PLAYER_INSERT,
                    (
                        encounter_id,
                        p.key,
                        guid,
                        p.side,
                        min(p.hits, COUNTER_MAX),
                        int(p.killed_by_you),
                        int(p.killed_you),
                    ),
                )
                if not e.unknown_map:
                    (foes if p.side == "foe" else allies).add(p.key)
                logged = _log_name_values(p)
                if logged is not None:  # M21-02: a four-part unit name
                    conn.execute(_SQL_LOG_NAMES_SET, (p.key, *logged))
                if p.second_name is not None and guid is not None:
                    seen_full[p.key] = (p, guid)
                if p.key in rows:
                    if guid is not None:
                        conn.execute(_SQL_SET_GUID_IF_NONE, (guid, p.key))
                    continue
                # A player only the log names: a row of their own, in no
                # group and no match, never in the game's list.
                row = _Row(
                    p.key, p.name, p.realm, None, None, None, None, 0, None, None, None, None,
                    None, None, 0, 0, now_ns, now_ns, guid=guid,
                )  # fmt: skip
                conn.execute(_SQL_PLAYER_INSERT, (row.key, *row.values()))
                rows[p.key] = row
                inserted.add(p.key)
        bg = _record_battleground(conn, log_id, scan, rows, now_ns, inserted, seen_full)
        carried, not_carried = _carry_marks(conn, rows, seen_full)
    outcome = _world_outcome("scanned", "", base).model_copy(
        update={
            "encounters_added": added,
            "encounters_set_aside": set_aside,
            "encounters_left_out": left_out + scan.left_out,
            "opponents": len(foes),
            "allies": len(allies - foes),
            "players_added": len(inserted & (foes | allies | bg.opponents)),
            "battleground_kills": bg.kills,
            "battleground_deaths": bg.deaths,
            "battleground_opponents": len(bg.opponents),
            "battleground_left_out": bg.left_out + scan.battleground_left_out,
            "players_left_out": players_left_out,
            "read_again": read_again,
            "logs_kept_old_keys": kept_old,
            "marks_carried": carried,
            "marks_not_carried": not_carried,
        }
    )
    return outcome.model_copy(update={"words": scanned_words(outcome)})


MAX_BG_KILLS = 100_000
"""At most this many battleground killing blows and deaths are kept (M22-15);
a scan past it keeps none of the rest, and says how many."""
_SQL_BG_COUNT = "SELECT count(*) FROM bg_kills"
_SQL_BG_UNKNOWN_COUNT = "SELECT count(*) FROM bg_unknown_deaths"
_SQL_BG_UNKNOWN_INSERT = (
    "INSERT INTO bg_unknown_deaths (log_id, line_offset, owner_guid, at) VALUES (?, ?, ?, ?)"
)
_SQL_BG_UNKNOWN_TIMES = "SELECT at FROM bg_unknown_deaths"
_SQL_BG_INSERT = (
    "INSERT INTO bg_kills (log_id, line_offset, line_time, owner_guid, at, kind, player_key,"
    " guid, zone, instance_id, arena, credit, credit_offset, credit_at, segment_start,"
    " segment_end) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)


@dataclasses.dataclass
class _BgKept:
    kills: int = 0
    deaths: int = 0
    left_out: int = 0
    opponents: set[str] = dataclasses.field(default_factory=set)


def _record_battleground(
    conn: sqlite3.Connection,
    log_id: object,
    scan: worldpvp.WorldScan,
    rows: dict[str, _Row],
    now_ns: int,
    inserted: set[str],
    seen_full: dict[str, tuple[worldpvp.WorldPlayer, str]],
) -> _BgKept:
    """Keep a read's battleground killing blows and deaths (M22-15), inside
    `_record_open`'s transaction: one `bg_kills` row each, with its log line,
    and a players row for a player only the log names, as an open-world
    encounter's players get one."""
    kept = _BgKept()
    if scan.battleground_uncredited:
        unknown = int(conn.execute(_SQL_BG_UNKNOWN_COUNT).fetchone()[0])
        for d in scan.battleground_uncredited:
            if unknown >= MAX_BG_KILLS or not _time_ok(d.at):
                continue
            conn.execute(_SQL_BG_UNKNOWN_INSERT, (log_id, d.offset, d.owner_guid, d.at))
            unknown += 1
    if not scan.battleground:
        return kept
    held = int(conn.execute(_SQL_BG_COUNT).fetchone()[0])
    for k in scan.battleground:
        text = _bytes_of(k.stamp)
        if (
            held >= MAX_BG_KILLS
            or not _time_ok(k.at)
            or not key_ok(k.key)
            or text is None
            or text > TEXT_MAX_BYTES
        ):
            kept.left_out += 1
            continue
        if k.key not in rows and len(rows) >= MAX_PLAYERS:
            kept.left_out += 1
            continue
        guid = k.guid if guid_kept(k.guid) else None
        zone = k.zone if k.zone is not None and (_bytes_of(k.zone) or 0) <= TEXT_MAX_BYTES else None
        conn.execute(
            _SQL_BG_INSERT,
            (
                log_id,
                k.offset,
                k.stamp,
                k.owner_guid,
                k.at,
                k.kind,
                k.key,
                guid,
                zone,
                k.instance_id,
                int(k.arena),
                k.credit,
                k.credit_offset,
                k.credit_at,
                k.segment_start,
                k.segment_end,
            ),
        )
        held += 1
        if k.kind == "kill":
            kept.kills += 1
        else:
            kept.deaths += 1
        kept.opponents.add(k.key)
        player = worldpvp.WorldPlayer(
            key=k.key,
            name=k.name,
            realm=k.realm,
            guid=k.guid,
            side="foe",
            hits=0,
            second_name=k.second_name,
            log_realm=k.log_realm,
            region=k.region,
        )
        logged = _log_name_values(player)
        if logged is not None:  # M21-02: a four-part unit name
            conn.execute(_SQL_LOG_NAMES_SET, (k.key, *logged))
        if k.second_name is not None and guid is not None:
            seen_full.setdefault(k.key, (player, guid))
        if k.key in rows:
            if guid is not None:
                conn.execute(_SQL_SET_GUID_IF_NONE, (guid, k.key))
            continue
        row = _Row(
            k.key, k.name, k.realm, None, None, None, None, 0, None, None, None, None,
            None, None, 0, 0, now_ns, now_ns, guid=guid,
        )  # fmt: skip
        conn.execute(_SQL_PLAYER_INSERT, (row.key, *row.values()))
        rows[k.key] = row
        inserted.add(k.key)
    return kept


class WorldRecheck(_Model):
    """What `recheck_world` did (M22-22): how many stored encounters it
    judged against the game's map table (`checked`), how many of them it
    removed because the table names their map as an instance (`removed`:
    a dungeon, raid or battleground, or another type that is not the open
    world; that 4 is an arena is not yet confirmed), how many it set aside
    because the table does not hold their map (`set_aside`: kept, counted
    nowhere, judged again by a later table), how many set aside before it
    brought back because a later table names their map as the open world
    (`brought_back`), and how many players it removed with the removed ones
    (`players_removed`: held by nothing else). `skipped`: another wowlab
    was writing the database, so nothing was judged (the next read does
    it)."""

    checked: int = 0
    removed: int = 0
    set_aside: int = 0
    brought_back: int = 0
    players_removed: int = 0
    skipped: bool = False


def _rejudged(maps: Mapping[int, int], instance_id: object, by_map: object) -> str | None:
    """What the re-check does with one stored encounter: `world`, `aside`
    or `remove`, or None when nothing would change (one already set aside
    whose map this table does not hold either, or one whose zone line gave
    no instance id: the difficulty decided it, and still does)."""
    if not isinstance(instance_id, int):
        return None  # no map to look up: the difficulty decided it, and stays
    state = worldpvp.ZoneState(instance_id=instance_id)
    if worldpvp.in_open_world(state, maps=maps):
        return "world"
    if worldpvp.unknown_map(state, maps):
        return None if by_map == 2 else "aside"
    return "remove"


def recheck_world(target: Target, maps: Mapping[int, int]) -> WorldRecheck:
    """The 5 -> 6 step's re-check (M22-22): each stored encounter not yet
    judged by the game's map table (`by_map` 0) or set aside before
    (`by_map` 2) is judged by `worldpvp.in_open_world`'s rule with the table
    (`maps`, `worldpvp.map_types`). The open world is marked 1. A map the
    table does not hold is set aside (2): kept, but counted nowhere, since
    it is likely a map a hotfix added that the published table lacks, and
    once its log is gone nothing could rebuild it. Only a map the table
    names as an instance is removed, with its players' parts, and so is
    each of those players' rows that nothing else holds (never in the
    game's list, no group, no match, no rating or note, no other encounter)
    and its `log_names` row; no other row is touched, so a player in the
    crew book, rated or noted is never removed. One transaction under the
    write lock, after today's copy, and only when something would change;
    the `.before-schema-5` copy the migration kept holds every encounter as
    it was. Running it again changes nothing. No database, a database for
    another install root, or nothing to change: nothing is written."""
    path = database_path(target.flavor_folder, target.account)
    if not os.path.lexists(path):
        return WorldRecheck()
    try:
        conn = _open(path, create=False)
    except sqlite3.OperationalError as exc:
        if _locked(exc):
            return WorldRecheck(skipped=True)
        raise CrewDbError(f"The crew database {path} cannot be opened ({exc}).") from exc
    if conn is None:
        return WorldRecheck()
    try:
        meta = _meta(conn)
        if "install_root" in meta and meta.get("install_root") != target.install_root:
            return WorldRecheck()
        if not any(
            _rejudged(maps, i, b) is not None for _, i, b in conn.execute(_SQL_RECHECK_PENDING)
        ):
            return WorldRecheck()
        ident = _ident(path)
        checked = removed = aside = back = players_removed = 0
        with _transaction(conn):
            _still(path, ident)
            pending = [
                (e, i, b, _rejudged(maps, i, b))
                for e, i, b in conn.execute(_SQL_RECHECK_PENDING).fetchall()
            ]
            if any(what is not None for *_, what in pending):
                _daily_copy(conn, path)
            held: set[str] = set()
            for encounter_id, _instance, was, what in pending:
                if what is None:
                    continue
                checked += 1
                if what == "world":
                    conn.execute(_SQL_RECHECK_MARK, (encounter_id,))
                    back += was == 2
                elif what == "aside":
                    conn.execute(_SQL_RECHECK_SET_ASIDE, (encounter_id,))
                    aside += 1
                else:
                    held.update(
                        str(k) for (k,) in conn.execute(_SQL_RECHECK_PART_KEYS, (encounter_id,))
                    )
                    conn.execute(_SQL_RECHECK_DROP_PARTS, (encounter_id,))
                    conn.execute(_SQL_RECHECK_DROP_ENCOUNTER, (encounter_id,))
                    removed += 1
            for key in sorted(held):
                players_removed += conn.execute(_SQL_DROP_LOG_ONLY_PLAYER_9, (key,)).rowcount
                conn.execute(_SQL_RECHECK_DROP_ORPHAN_NAMES, (key,))
        return WorldRecheck(
            checked=checked,
            removed=removed,
            set_aside=aside,
            brought_back=back,
            players_removed=players_removed,
        )
    except _Replaced:
        return WorldRecheck(skipped=True)
    except sqlite3.OperationalError as exc:
        if _locked(exc):
            return WorldRecheck(skipped=True)
        raise CrewDbError(f"The crew database {path} could not be written ({exc}).") from exc
    except sqlite3.Error as exc:
        raise CrewDbError(f"The crew database {path} could not be written ({exc}).") from exc
    finally:
        conn.close()


def world_encounters(
    flavor_folder: str, account: str, key: str | None = None
) -> list[CrewWorldEncounterRow]:
    """The open-world encounters wowlab's crew database keeps, newest first
    (`key`: only those the player was in, by stored key); empty when there
    is no database yet."""

    def use(conn: sqlite3.Connection) -> list[CrewWorldEncounterRow]:
        if not _has_world(conn):
            return []
        found = (
            conn.execute(_SQL_WORLD_ENCOUNTERS_ALL).fetchall()
            if key is None
            else conn.execute(_SQL_WORLD_ENCOUNTERS_OF, (key,)).fetchall()
        )
        parts: dict[int, tuple[list[str], list[str], list[str], list[str]]] = {
            int(r[0]): ([], [], [], []) for r in found
        }
        for encounter_id, player_key, side, killed_by_you, killed_you in conn.execute(
            _SQL_WORLD_PLAYERS_ALL
        ):
            held = parts.get(int(encounter_id))
            if held is None:
                continue
            k = str(player_key)
            held[0 if side == "foe" else 1].append(k)
            if killed_by_you:
                held[2].append(k)
            if killed_you:
                held[3].append(k)
        return [
            CrewWorldEncounterRow(
                start=int(start),
                end=int(end),
                zone=_text(zone),
                instance_id=None if instance_id is None else int(instance_id),
                owner_guid=str(owner),
                died=bool(died),
                foes=parts[int(encounter_id)][0],
                allies=parts[int(encounter_id)][1],
                your_kills=parts[int(encounter_id)][2],
                killed_you=parts[int(encounter_id)][3],
            )
            for encounter_id, owner, start, end, zone, instance_id, died in found
        ]

    got = _read_with(flavor_folder, account, use)
    return got if isinstance(got, list) else []


# ─── what the Spy addon saw (M22-02) ─────────────────────────────────────────

SPY_SAME_FIGHT_SECONDS = 60
"""A fight Spy counted is the same fight as an open-world encounter a
combat log gave with that player as a foe when Spy's time falls within the
encounter, or this many seconds before or after it: the record then counts
it once, from the log."""
SPY_MATCH_SECONDS = 3600
"""A fight Spy counted is part of a battleground or arena match when the
player was on the other side of a match wowlab keeps and Spy's time falls
in this many seconds before the match's `at` (when its end was read), or
`SPY_SAME_FIGHT_SECONDS` after it: Spy runs in battlegrounds by default.
It is then not a fight of its own: its killing blow (yours or theirs)
folds into that match's fight, as the combat log's battleground killing
blows do, so the match stays one fight and the killing blow is kept; a
match the combat log gave any killing blow for counts the log's instead
(M22-15, `_blows`).
Only the player and the time are compared, never a map id (Spy's is the UI
map, a match's the instance). A match keeps no start time, so the window
is a bound, an hour: that a Forever battleground ends within it is **[verify]**,
and an open-world fight with the same player in the hour before a match
against them folds into it too."""
SPY_KILL_HOWS = ("kill", "pet")
"""The ways Spy counts a win that are your killing blow: your own kill and
your pet's. A win Spy credits to your group (`group`: a party or raid
member's kill, every one in a battleground) or only guesses (`probable`) is
a fight with no killing blow."""
SPY_GUESSED_HOW = "targeting"
"""How Spy counts a loss it only guessed: it puts your death down to the one
enemy who had you targeted. A loss from the death recap (`recap`) names who
dealt the killing blow."""
SPY_FILES_META = "spy_files"
"""The `meta` row that keeps, at the last Spy sync, each Spy file's path,
size and change time: the same again, the next sync has nothing to read."""

_SQL_HAS_SPY = "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = 'spy_players'"
_SQL_PLAYER_KEYS = "SELECT player_key FROM players"
_SQL_SPY_SIGHTING_OF = (
    "SELECT zone, sub_zone, map_id, map_x, map_y, level, level_guessed, class, race, faction,"
    " guild, is_enemy FROM spy_sightings WHERE player_key = ? AND seen_by = ? AND at = ?"
)
_SQL_SPY_SIGHTING_INSERT = (
    "INSERT INTO spy_sightings (zone, sub_zone, map_id, map_x, map_y, level, level_guessed,"
    " class, race, faction, guild, is_enemy, player_key, seen_by, at)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_SQL_SPY_SIGHTING_UPDATE = (
    "UPDATE spy_sightings SET zone = ?, sub_zone = ?, map_id = ?, map_x = ?, map_y = ?,"
    " level = ?, level_guessed = ?, class = ?, race = ?, faction = ?, guild = ?, is_enemy = ?"
    " WHERE player_key = ? AND seen_by = ? AND at = ?"
)
_SQL_SPY_PLAYERS_ALL = (
    "SELECT player_key, seen_by, in_spy, kos, kos_added, wins, losses, wins_seen, losses_seen"
    " FROM spy_players"
)
_SQL_SPY_PLAYER_SET = (
    "INSERT INTO spy_players (player_key, seen_by, in_spy, kos, kos_added, wins, losses,"
    " wins_seen, losses_seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
    " ON CONFLICT (player_key, seen_by) DO UPDATE SET in_spy = excluded.in_spy,"
    " kos = excluded.kos, kos_added = excluded.kos_added, wins = excluded.wins,"
    " losses = excluded.losses, wins_seen = excluded.wins_seen,"
    " losses_seen = excluded.losses_seen"
)
_SQL_SPY_FIGHT_HELD = (
    "SELECT count(*) FROM spy_fights WHERE seen_by = ? AND at = ? AND player_key = ? AND result = ?"
)
_SQL_SPY_FIGHT_INSERT = (
    "INSERT INTO spy_fights (player_key, seen_by, at, result, how, map_id, x, y)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
)
# The latest sighting of each player (ties: by character), and how many
# the database keeps.
_SQL_SPY_LATEST = (
    "SELECT s.player_key, s.seen_by, s.at, s.zone, s.sub_zone, s.map_id, s.map_x, s.map_y,"
    " s.level, s.level_guessed, s.class, s.race, s.faction, s.guild, s.is_enemy"
    " FROM spy_sightings AS s JOIN"
    " (SELECT player_key, max(at) AS at FROM spy_sightings GROUP BY player_key) AS m"
    " ON m.player_key = s.player_key AND m.at = s.at"
    " ORDER BY s.player_key, s.seen_by"
)
_SQL_SPY_COUNTS = "SELECT player_key, count(*) FROM spy_sightings GROUP BY player_key"
_SQL_SPY_KEYS = (
    "SELECT player_key FROM spy_players UNION SELECT player_key FROM spy_sightings"
    " UNION SELECT player_key FROM spy_fights"
)
# The record's Spy source (M22-03's `nemesis`): each fight Spy's list kept,
# and the open-world encounters a combat log gave with each foe, counted as
# `_SQL_FIGHTS_WORLD_*` counts them, to leave out a fight the log also kept.
_SQL_SPY_FIGHTS_ALL = (
    "SELECT fight_id, player_key, at, result, how FROM spy_fights ORDER BY at, fight_id"
)
_SQL_SPY_FIGHTS_OF = (
    "SELECT fight_id, player_key, at, result, how FROM spy_fights WHERE player_key = ?"
    " ORDER BY at, fight_id"
)
# Each player's fights in Spy's lists, and of them the losses Spy guessed.
_SQL_SPY_FIGHT_COUNTS = (
    "SELECT player_key, count(*), coalesce(sum(result = 'loss' AND how = 'targeting'), 0)"
    " FROM spy_fights GROUP BY player_key"
)
# The players on the other side of each kept match, with the match's time.
_SQL_MATCH_FOE_TIMES_ALL = (
    "SELECT mp.player_key, m.match_id, m.at FROM match_players AS mp"
    " JOIN matches AS m ON m.match_id = mp.match_id WHERE mp.side = 'foes'"
)
_SQL_MATCH_FOE_TIMES_OF = (
    "SELECT mp.player_key, m.match_id, m.at FROM match_players AS mp"
    " JOIN matches AS m ON m.match_id = mp.match_id"
    " WHERE mp.side = 'foes' AND mp.player_key = ?"
)
_SQL_SPY_FILES_HELD = "SELECT value FROM meta WHERE name = 'spy_files'"
_SQL_SPY_FILES_SET = (
    "INSERT INTO meta (name, value) VALUES ('spy_files', ?)"
    " ON CONFLICT (name) DO UPDATE SET value = excluded.value"
)
_SQL_FORGET_SPY_FILES = "DELETE FROM meta WHERE name = 'spy_files'"
_SQL_WORLD_FOE_SPANS_ALL = (
    "SELECT p.player_key, e.start_at, e.end_at FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id"
    " WHERE p.side = 'foe'"
    " AND (e.instance_id IS NULL OR e.instance_id NOT IN (SELECT map_id FROM matches))"
    " AND e.by_map != 2"
)
_SQL_WORLD_FOE_SPANS_OF = (
    "SELECT p.player_key, e.start_at, e.end_at FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id"
    " WHERE p.side = 'foe' AND p.player_key = ?"
    " AND (e.instance_id IS NULL OR e.instance_id NOT IN (SELECT map_id FROM matches))"
    " AND e.by_map != 2"
)


def _has_spy(conn: sqlite3.Connection) -> bool:
    """Whether this file has the Spy tables (a copy kept before schema 8
    does not)."""
    return bool(conn.execute(_SQL_HAS_SPY).fetchone()[0])


SpyState = Literal["synced", "unchanged", "none", "skipped", "elsewhere"]


class SpySyncOutcome(_Model):
    """What a sync took from the Spy addon's saved data (M22-02). `state`:
    `synced` (written), `unchanged` (the database already held it all),
    `none` (no character of the game account has Spy data: nothing read,
    nothing written), `skipped` (another wowlab held the database), or
    `elsewhere` (the database is another install's: `crew sync --adopt`).
    `words` is one sentence in the player's words. `characters`: the
    characters whose Spy data was read; `files_unread`: Spy files that could
    not be read (the others were). The counts are of this sync: sightings
    added (`sightings_added`; one changed in place, `sightings_updated`),
    fights added, players new to the database, players whose kill-on-sight
    mark or Spy's counts changed (`marks_changed`), entries of Spy's data
    left out (`left_out`: a name that is not First-Second, text or a number
    outside what a sync takes, a fight with no time or result) and players
    left out past the database's bound (`players_left_out`)."""

    state: SpyState
    words: str
    database: str | None = None
    characters: int = 0
    files_unread: int = 0
    sightings_added: int = 0
    sightings_updated: int = 0
    fights_added: int = 0
    players_added: int = 0
    marks_changed: int = 0
    left_out: int = 0
    players_left_out: int = 0


@dataclasses.dataclass(frozen=True)
class _SpySight:
    """One sighting as `spy_sightings` keeps it."""

    key: str
    seen_by: str
    at: int
    zone: str | None
    sub_zone: str | None
    map_id: int | None
    map_x: float | None
    map_y: float | None
    level: int | None
    level_guessed: int | None
    class_token: str | None
    race: str | None
    faction: str | None
    guild: str | None
    is_enemy: int | None

    def values(self) -> tuple[object, ...]:
        """The columns after the key: what a sighting's row holds."""
        return (
            self.zone,
            self.sub_zone,
            self.map_id,
            self.map_x,
            self.map_y,
            self.level,
            self.level_guessed,
            self.class_token,
            self.race,
            self.faction,
            self.guild,
            self.is_enemy,
        )


@dataclasses.dataclass(frozen=True)
class _SpyMark:
    """What Spy's list shows of one player for one character now: the
    kill-on-sight mark and Spy's two counts."""

    key: str
    seen_by: str
    kos: int
    kos_added: int | None
    wins: int
    losses: int


@dataclasses.dataclass(frozen=True)
class _SpyFight:
    """One entry of Spy's `Encounters` list, as `spy_fights` keeps it."""

    key: str
    seen_by: str
    at: int
    result: str
    how: str | None
    map_id: int | None
    x: float | None
    y: float | None


@dataclasses.dataclass
class _SpyTaken:
    """What a sync takes from Spy's saved data: the characters whose data
    was read (`read`), each one's keys Spy holds (`held`, the ones left out
    too), and the sightings, marks and fights within bounds."""

    read: set[str] = dataclasses.field(default_factory=set)
    held: set[tuple[str, str]] = dataclasses.field(default_factory=set)
    sights: list[_SpySight] = dataclasses.field(default_factory=list)
    marks: dict[tuple[str, str], _SpyMark] = dataclasses.field(default_factory=dict)
    fights: list[_SpyFight] = dataclasses.field(default_factory=list)
    left_out: int = 0


def _text_ok(text: str | None) -> bool:
    if text is None:
        return True
    size = _bytes_of(text)
    return size is not None and size <= TEXT_MAX_BYTES


def _spy_time_ok(t: int | None) -> bool:
    return t is None or TIME_MIN <= t <= _latest()


def _spy_row_ok(key: str, p: spy.SpyPlayer) -> bool:
    """Whether one of Spy's `PlayerData` rows is within what a sync takes:
    a First-Second key, each text within `TEXT_MAX_BYTES`, the level from 0
    to `LEVEL_MAX`, the time within the sync's range, and each count from
    0 to `COUNTER_MAX`. Never quotes the row."""
    texts = (p.zone, p.sub_zone, p.guild, p.class_token, p.race, p.faction)
    return (
        key_ok(key)
        and all(_text_ok(t) for t in texts)
        and (p.level is None or 0 <= p.level <= LEVEL_MAX)
        and _spy_time_ok(p.time)
        and all(n is None or 0 <= n <= COUNTER_MAX for n in (p.wins, p.loses))
    )


def _spy_taken(survey: spy.SpySurvey) -> _SpyTaken:
    """What a sync takes from every character's Spy data (`SpyPerCharDB`)
    the survey read. The player's key is the row's `name` (Spy's own,
    `<First>-<Second>` on Forever), else its table key. A row with no time
    gives no sighting, only its mark and counts. A player on the
    kill-on-sight list (`KOSData`) whom `PlayerData` does not hold still
    gets a mark."""
    taken = _SpyTaken()
    for c in survey.characters:
        seen_by = c.source.character
        if not c.present or seen_by is None:
            continue
        taken.read.add(seen_by)
        taken.left_out += sum(1 for u in c.unread if u.table in ("PlayerData", "Encounters"))
        kos = {k.key: k.added for k in c.kos}
        in_rows = {p.key for p in c.players}
        for p in c.players:
            key = p.name or p.key
            taken.held.add((key, seen_by))
            if not _spy_row_ok(key, p):
                taken.left_out += 1
                continue
            if p.time is not None:
                taken.sights.append(
                    _SpySight(
                        key,
                        seen_by,
                        p.time,
                        p.zone,
                        p.sub_zone,
                        p.map_id,
                        p.map_x,
                        p.map_y,
                        p.level,
                        None if p.is_guess is None else int(p.is_guess),
                        p.class_token,
                        p.race,
                        p.faction,
                        p.guild,
                        None if p.is_enemy is None else int(p.is_enemy),
                    )
                )
            listed = p.key in kos or key in kos
            added = kos.get(p.key, kos.get(key)) if listed else None
            taken.marks[(key, seen_by)] = _SpyMark(
                key,
                seen_by,
                int(listed),
                added if _spy_time_ok(added) else None,
                p.wins or 0,
                p.loses or 0,
            )
        for k, added in kos.items():
            taken.held.add((k, seen_by))
            if k in in_rows or (k, seen_by) in taken.marks:
                continue  # its row was taken, or left out, above
            if not key_ok(k):
                taken.left_out += 1
                continue
            taken.marks[(k, seen_by)] = _SpyMark(
                k, seen_by, 1, added if _spy_time_ok(added) else None, 0, 0
            )
        for e in c.encounters:
            name = e.name
            if (
                name is None
                or not key_ok(name)
                or e.time is None
                or not _spy_time_ok(e.time)
                or e.result is None
                or not _text_ok(e.how)
            ):
                taken.left_out += 1
                continue
            taken.held.add((name, seen_by))
            taken.fights.append(
                _SpyFight(name, seen_by, e.time, e.result, e.how, e.map_id, e.x, e.y)
            )
    return taken


@dataclasses.dataclass
class _SpyPlan:
    """What a sync of Spy's data would write."""

    new_players: list[str] = dataclasses.field(default_factory=list)
    sight_inserts: list[_SpySight] = dataclasses.field(default_factory=list)
    sight_updates: list[_SpySight] = dataclasses.field(default_factory=list)
    marks: list[tuple[object, ...]] = dataclasses.field(default_factory=list)
    fights: list[_SpyFight] = dataclasses.field(default_factory=list)
    players_left_out: int = 0

    def empty(self) -> bool:
        return not (
            self.new_players
            or self.sight_inserts
            or self.sight_updates
            or self.marks
            or self.fights
        )


def _spy_plan(conn: sqlite3.Connection, taken: _SpyTaken) -> _SpyPlan:
    """What taking `taken` into the database would change: each player new
    to the database (within `MAX_PLAYERS`; one past it is left out with all
    Spy saw of them), each sighting not kept yet or kept with other values,
    each player's mark and counts that differ (the counts added up as the
    crew book's are, `_added`: by the difference from what Spy showed at
    the last sync, or the whole value when Spy's is lower), each player a
    read character's list no longer holds (off its list, so off its
    kill-on-sight list too; the counts kept), and each fight not kept yet."""
    plan = _SpyPlan()
    known = {str(k) for (k,) in conn.execute(_SQL_PLAYER_KEYS)}
    wanted = sorted(
        {s.key for s in taken.sights} | {k for k, _ in taken.marks} | {f.key for f in taken.fights}
    )
    room = MAX_PLAYERS - len(known)
    out: set[str] = set()
    for key in wanted:
        if key in known:
            continue
        if room <= 0:
            out.add(key)
            continue
        plan.new_players.append(key)
        room -= 1
    plan.players_left_out = len(out)
    planned: set[tuple[str, str, int]] = set()
    for sight in taken.sights:
        one = (sight.key, sight.seen_by, sight.at)
        if sight.key in out or one in planned:
            continue  # two of Spy's rows giving one key and time: the first is kept
        planned.add(one)
        held = conn.execute(_SQL_SPY_SIGHTING_OF, (sight.key, sight.seen_by, sight.at)).fetchone()
        if held is None:
            plan.sight_inserts.append(sight)
        elif tuple(held) != sight.values():
            plan.sight_updates.append(sight)
    kept = {
        (str(r[0]), str(r[1])): tuple(int(v) if v is not None else None for v in r[2:])
        for r in conn.execute(_SQL_SPY_PLAYERS_ALL).fetchall()
    }
    for (key, seen_by), m in sorted(taken.marks.items()):
        if key in out:
            continue
        old = kept.get((key, seen_by))
        if old is None:
            new: tuple[int | None, ...] = (
                1,
                m.kos,
                m.kos_added,
                m.wins,
                m.losses,
                m.wins,
                m.losses,
            )
        else:
            wins, losses, wins_seen, losses_seen = (int(v or 0) for v in old[3:])
            new = (
                1,
                m.kos,
                m.kos_added,
                min(_added(wins, wins_seen, m.wins, "normal"), COUNTER_MAX),
                min(_added(losses, losses_seen, m.losses, "normal"), COUNTER_MAX),
                m.wins,
                m.losses,
            )
        if new != old:
            plan.marks.append((key, seen_by, *new))
    for (key, seen_by), old in sorted(kept.items()):
        if seen_by not in taken.read or (key, seen_by) in taken.held:
            continue
        gone = (0, 0, None, old[3], old[4], 0, 0)
        if gone != old:
            plan.marks.append((key, seen_by, *gone))
    seen: set[tuple[str, int, str, str]] = set()
    for f in taken.fights:
        fight = (f.seen_by, f.at, f.key, f.result)
        if f.key in out or fight in seen:
            continue
        seen.add(fight)
        if not conn.execute(_SQL_SPY_FIGHT_HELD, fight).fetchone()[0]:
            plan.fights.append(f)
    return plan


def _spy_write(conn: sqlite3.Connection, plan: _SpyPlan) -> None:
    now = time.time_ns()
    for key in plan.new_players:
        # A player only Spy saw: a row of their own, in no group and no
        # match, never in the game's list (as one a combat log named).
        name, _, realm = key.partition("-")
        row = _Row(
            key, name, realm, None, None, None, None, 0, None, None, None, None, None, None,
            0, 0, now, now,
        )  # fmt: skip
        conn.execute(_SQL_PLAYER_INSERT, (row.key, *row.values()))
    conn.executemany(
        _SQL_SPY_SIGHTING_INSERT,
        [(*s.values(), s.key, s.seen_by, s.at) for s in plan.sight_inserts],
    )
    conn.executemany(
        _SQL_SPY_SIGHTING_UPDATE,
        [(*s.values(), s.key, s.seen_by, s.at) for s in plan.sight_updates],
    )
    conn.executemany(_SQL_SPY_PLAYER_SET, plan.marks)
    conn.executemany(
        _SQL_SPY_FIGHT_INSERT,
        [(f.key, f.seen_by, f.at, f.result, f.how, f.map_id, f.x, f.y) for f in plan.fights],
    )


def _spy_words(outcome: SpySyncOutcome) -> str:
    """The sentence a Spy sync says: counts only, never a name."""

    def n(count: int, one: str, many: str) -> str:
        return f"{count:,} {one if count == 1 else many}"

    if outcome.state == "none" and outcome.files_unread:
        files = n(outcome.files_unread, "Spy file", "Spy files")
        return f"{files} could not be read, so nothing was taken from Spy."
    if outcome.state == "none":
        return "No character of this game account has Spy data, so nothing was taken from Spy."
    if outcome.state == "unchanged":
        words = "wowlab's crew database already holds everything in Spy's saved data."
    else:
        words = (
            "Took Spy's saved data into wowlab's crew database: "
            f"{n(outcome.sightings_added, 'new sighting', 'new sightings')}, "
            f"{n(outcome.fights_added, 'fight', 'fights')}, and "
            f"{n(outcome.players_added, 'player', 'players')} new to the database."
        )
    left = outcome.left_out + outcome.players_left_out
    if left:
        verb = "was" if left == 1 else "were"
        words += f" {n(left, 'entry', 'entries')} of Spy's data {verb} outside what wowlab takes."
    if outcome.files_unread:
        files = n(outcome.files_unread, "Spy file", "Spy files")
        words += f" {files} could not be read; the others were."
    return words


def spy_files_held(flavor_folder: str, account: str) -> str | None:
    """The Spy files' paths, sizes and change times as the last Spy sync
    saw them (`stamps` of `sync_spy`); None with no database or none kept.
    Read-only."""

    def use(conn: sqlite3.Connection) -> str | None:
        row = conn.execute(_SQL_SPY_FILES_HELD).fetchone()
        return _text(row[0]) if row is not None else None

    got = _read_with(flavor_folder, account, use)
    return got if isinstance(got, str) else None


def spy_already_held(target: Target) -> SpySyncOutcome:
    """The outcome of a Spy sync a caller skipped because Spy's files are as
    the last sync saw them (`spy_files_held`): unchanged, nothing read."""
    path = database_path(target.flavor_folder, target.account)
    made = SpySyncOutcome(state="unchanged", words="", database=str(path))
    return made.model_copy(update={"words": _spy_words(made)})


def sync_spy(target: Target, survey: spy.SpySurvey, stamps: str | None = None) -> SpySyncOutcome:
    """Take what the Spy addon saw (`survey`: the game account's Spy files,
    read read-only by `spy.survey`) into wowlab's crew database (M22-02),
    every value kept as Spy's own: each sighting (when, where, level, guild,
    hostile or not), each player's kill-on-sight mark and Spy's counts, and
    each fight Spy's list kept. A player only Spy saw gets a players row.
    Spy's files are never written. Run again, it changes nothing, and a sync
    that would change nothing writes nothing. One transaction under the
    write lock, after today's copy. Never raises for a skipped or misplaced
    sync: the outcome says why. With no character's Spy data, no database
    is made. `stamps` (the Spy files' paths, sizes and change times, as the
    caller listed them before reading) is kept with a sync in which every
    Spy file was read, so a caller can skip the next one when the files are
    the same (`spy_files_held`); after a file that could not be read the
    stamps are not kept, and the next sync reads every file again."""
    path = database_path(target.flavor_folder, target.account)
    taken = _spy_taken(survey)
    base: dict[str, object] = {
        "database": str(path),
        "characters": len(taken.read),
        "files_unread": len(survey.errors),
        "left_out": taken.left_out,
    }

    def outcome(state: SpyState, words: str | None = None, **counts: int) -> SpySyncOutcome:
        made = SpySyncOutcome.model_validate({"state": state, "words": "", **base, **counts})
        return made.model_copy(update={"words": words or _spy_words(made)})

    if not taken.read:
        return outcome("none")
    exists = os.path.lexists(path)
    if not exists:
        orphan = _orphans(target)
        if orphan:
            root, folder, found = orphan[0]
            return outcome("elsewhere", _elsewhere(found, root, folder, target.account).words)
    try:
        conn = _open(path, create=True)
    except sqlite3.OperationalError as exc:
        if _locked(exc):
            return outcome("skipped", _skipped(path).words)
        raise CrewDbError(f"The crew database {path} cannot be opened ({exc}).") from exc
    assert conn is not None
    try:
        meta = _meta(conn)
        if "install_root" in meta and meta.get("install_root") != target.install_root:
            words = _elsewhere(
                path, meta.get("install_root"), meta.get("flavor_folder"), target.account
            ).words
            return outcome("elsewhere", words)
        held = conn.execute(_SQL_SPY_FILES_HELD).fetchone()
        # Kept only when every Spy file was read: one that could not be read
        # (a passing lock, a permission put back) is read again next time.
        keep = stamps is not None and not survey.errors
        new_stamps = keep and (held is None or held[0] != stamps)
        if _spy_plan(conn, taken).empty():
            if new_stamps:
                with _transaction(conn):
                    conn.execute(_SQL_SPY_FILES_SET, (stamps,))
            return outcome("unchanged")
        ident = _ident(path)
        with _transaction(conn):
            _still(path, ident)
            if exists:
                _daily_copy(conn, path)
            plan = _spy_plan(conn, taken)
            _spy_write(conn, plan)
            if keep:
                conn.execute(_SQL_SPY_FILES_SET, (stamps,))
        return outcome(
            "synced",
            sightings_added=len(plan.sight_inserts),
            sightings_updated=len(plan.sight_updates),
            fights_added=len(plan.fights),
            players_added=len(plan.new_players),
            marks_changed=len(plan.marks),
            players_left_out=plan.players_left_out,
        )
    except _Replaced:
        return outcome(
            "skipped",
            "wowlab's crew database was deleted or replaced while Spy's data was taken (a "
            "forget of every player does that), so nothing was kept; run the command again.",
        )
    except sqlite3.OperationalError as exc:
        if _locked(exc):
            return outcome("skipped", _skipped(path).words)
        raise CrewDbError(f"The crew database {path} could not be synced ({exc}).") from exc
    except sqlite3.Error as exc:
        raise CrewDbError(f"The crew database {path} could not be synced ({exc}).") from exc
    finally:
        conn.close()


def _spy_facts(conn: sqlite3.Connection) -> dict[str, CrewSpy]:
    """What the Spy addon saw of each player any of its three tables names:
    the latest sighting, how many it keeps, across the characters the
    kill-on-sight mark and Spy's counts, and the fights its lists kept
    (`CrewSpy`). A player only Spy's fights list names has one too, with no
    sighting."""
    if not _has_spy(conn):
        return {}
    latest: dict[str, tuple[object, ...]] = {}
    for row in conn.execute(_SQL_SPY_LATEST):
        latest.setdefault(str(row[0]), tuple(row))
    counts = {str(k): int(n) for k, n in conn.execute(_SQL_SPY_COUNTS)}
    marks: dict[str, list[tuple[object, ...]]] = {}
    for row in conn.execute(_SQL_SPY_PLAYERS_ALL):
        marks.setdefault(str(row[0]), []).append(tuple(row))
    fought = {str(k): (int(n), int(g)) for k, n, g in conn.execute(_SQL_SPY_FIGHT_COUNTS)}
    out: dict[str, CrewSpy] = {}
    for key in sorted(set(latest) | set(marks) | set(fought)):
        fight_count, losses_guessed = fought.get(key, (0, 0))
        fields: dict[str, object] = {
            "sightings": counts.get(key, 0),
            "fights": fight_count,
            "losses_guessed": losses_guessed,
        }
        seen = latest.get(key)
        if seen is not None:
            (_, by, at, zone, sub, map_id, x, y, level, guessed, cls, race, fac, guild, enemy) = (
                seen
            )
            fields.update(
                last_seen=at,
                seen_by=by,
                zone=zone,
                sub_zone=sub,
                map_id=map_id,
                map_x=x,
                map_y=y,
                level=level,
                level_guessed=None if guessed is None else bool(guessed),
                class_token=cls,
                race=race,
                faction=fac,
                guild=guild,
                is_enemy=None if enemy is None else bool(enemy),
            )
        held = marks.get(key, [])
        added = [_number(m[4]) for m in held if m[3]]
        fields.update(
            kos=any(bool(m[3]) for m in held),
            kos_added=min((a for a in added if a is not None), default=None),
            wins=sum(_number(m[5]) or 0 for m in held),
            losses=sum(_number(m[6]) or 0 for m in held),
            in_spy=any(bool(m[2]) for m in held),
        )
        out[key] = CrewSpy.model_validate(fields)
    return out


@dataclasses.dataclass
class _SpySplit:
    """Spy's fights as the record takes them: `fights`, the ones that are
    fights of their own (the record's `spy` source), and `folded`, the
    killing blows of the ones within a kept match against that player, by
    (player, match id): [your killing blows, theirs, how many fights]."""

    fights: list[nemesis.Fight] = dataclasses.field(default_factory=list)
    folded: dict[tuple[str, int], list[int]] = dataclasses.field(default_factory=dict)
    # M22-15: by player, the Spy fights within a kept match whose combat log
    # wowlab read: the log's killing blows count for that match instead.
    replaced: dict[str, int] = dataclasses.field(default_factory=dict)

    def in_matches(self) -> dict[str, int]:
        """How many of each player's Spy fights folded into matches."""
        out: dict[str, int] = {}
        for (key, _), (_, _, n) in self.folded.items():
            out[key] = out.get(key, 0) + n
        return out


def _spy_split(conn: sqlite3.Connection, key: str | None, bg: _BgSplit | None = None) -> _SpySplit:
    """The fights Spy's lists kept (`key`: one player's), as the record
    takes them. A win Spy counted as your own kill or your pet's
    (`SPY_KILL_HOWS`) is your killing blow on them; a win it credits to
    your group (a party or raid member's kill) or only guesses (a probable
    win) has no killing blow; a loss is theirs on you, whether from the
    death recap or guessed from who had you targeted (`CrewSpy.losses_guessed`
    counts those). A fight within `SPY_SAME_FIGHT_SECONDS` of an open-world
    encounter a combat log gave with that player as a foe is that encounter,
    already counted, and is left out. A fight within `SPY_MATCH_SECONDS`
    before a kept match with that player on the other side (the nearest
    such match) is part of it: its killing blows fold into that match's
    fight (`_SpySplit.folded`), unless the combat log gave that match
    killing blows (`bg`, `_bg_split`, M22-15) and Spy's fight is at or after
    the first line of the log's stay there: then the log's count for it
    instead and Spy's drops out (`_SpySplit.replaced`), so none is counted
    twice; one before the log covered the match still folds in. A fight
    within `SPY_SAME_FIGHT_SECONDS` of a battleground fight of its own the
    log gave with that player (no kept match took it) is that fight and is
    left out too, and so is a Spy loss within `SPY_SAME_FIGHT_SECONDS` of
    any death of yours a combat log kept (an open-world encounter you died
    in, or a battleground death), whoever the log credited: a death is one
    event. Every other is a fight of its own."""
    split = _SpySplit()
    if not _has_spy(conn):
        return split
    bg = bg if bg is not None else _bg_split(conn)
    spans: dict[str, list[tuple[int, int]]] = {}
    if _has_world(conn):
        found = (
            conn.execute(_SQL_WORLD_FOE_SPANS_ALL)
            if key is None
            else conn.execute(_SQL_WORLD_FOE_SPANS_OF, (key,))
        )
        for k, start, end in found:
            spans.setdefault(str(k), []).append((int(start), int(end)))
    for k, held_spans in bg.spans.items():
        spans.setdefault(k, []).extend(held_spans)
    # Every death of yours a combat log kept, whoever it was credited to: a
    # Spy loss at that time is that death, counted once, from the log.
    died: list[tuple[int, int]] = [(t, t) for t in bg.deaths]
    if _has_world(conn):
        died += [(int(a), int(b)) for a, b in conn.execute(_SQL_WORLD_DEATH_SPANS)]
    in_matches = (
        conn.execute(_SQL_MATCH_FOE_TIMES_ALL)
        if key is None
        else conn.execute(_SQL_MATCH_FOE_TIMES_OF, (key,))
    )
    matched: dict[str, list[tuple[int, int]]] = {}
    for k, match_id, at in in_matches:
        matched.setdefault(str(k), []).append((int(match_id), int(at)))
    rows = (
        conn.execute(_SQL_SPY_FIGHTS_ALL)
        if key is None
        else conn.execute(_SQL_SPY_FIGHTS_OF, (key,))
    )
    near = SPY_SAME_FIGHT_SECONDS
    before = SPY_MATCH_SECONDS
    for fight_id, k, at, result, how in rows:
        who, when = str(k), int(at)
        kills = int(result == "win" and how in SPY_KILL_HOWS)
        deaths = int(result == "loss")
        if any(s - near <= when <= e + near for s, e in spans.get(who, ())):
            continue
        if deaths and any(s - near <= when <= e + near for s, e in died):
            continue
        around = [(m, t) for m, t in matched.get(who, ()) if t - before <= when <= t + near]
        if around:
            # The nearest match that ended at or after Spy's time, else the
            # one that ended just before it. M22-15: a match the combat log
            # gave killing blows for counts the log's instead of Spy's, so
            # a killing blow is not counted twice.
            match_id, _ = min(around, key=lambda m: (m[1] < when, abs(m[1] - when)))
            covered = bg.logged.get(match_id)
            if covered is not None and when >= covered:
                # From the stay's first line on, the log counts that match.
                split.replaced[who] = split.replaced.get(who, 0) + 1
                continue
            held = split.folded.setdefault((who, match_id), [0, 0, 0])
            held[0] += kills
            held[1] += deaths
            held[2] += 1
            continue
        split.fights.append(
            nemesis.Fight(
                key=who, source="spy", row=int(fight_id), at=when, kills=kills, deaths=deaths
            )
        )
    return split


# ─── battleground killing blows from the combat log (M22-15) ─────────────────

BG_MATCH_SECONDS = SPY_MATCH_SECONDS
"""With no stay recorded for it (a read that began inside a battleground
before the match was kept), a battleground killing blow or death the
combat log gave belongs to a kept match on the same map when its time falls
in this many seconds before the match's `at` (when its end was read), or
`SPY_SAME_FIGHT_SECONDS` after it; the nearest such match, as for Spy's
fights. That a Forever battleground ends within the hour is **[verify]**,
as there. A row with its stay joins only a match whose end falls within
that stay: from the line that began it to `SPY_SAME_FIGHT_SECONDS` after
the line that ended it, or to `BG_MATCH_SECONDS` after its start when no
read saw it end (`_bg_split`)."""

_SQL_BG_ALL = (
    "SELECT kill_id, player_key, at, kind, zone, instance_id, log_id, segment_start,"
    " segment_end FROM bg_kills ORDER BY at, kill_id"
)
_SQL_BG_MATCHES = "SELECT match_id, at, map_id, map FROM matches"
_SQL_BG_TRACE_ALL = (
    "SELECT b.kill_id, b.player_key, b.at, b.kind, b.owner_guid, b.zone, b.instance_id,"
    " b.arena, w.path, b.line_offset, b.line_time, b.credit, b.credit_offset, b.credit_at"
    " FROM bg_kills AS b LEFT JOIN world_logs AS w ON w.log_id = b.log_id"
    " ORDER BY b.at, b.kill_id"
)
_SQL_BG_TRACE_OF = (
    "SELECT b.kill_id, b.player_key, b.at, b.kind, b.owner_guid, b.zone, b.instance_id,"
    " b.arena, w.path, b.line_offset, b.line_time, b.credit, b.credit_offset, b.credit_at"
    " FROM bg_kills AS b LEFT JOIN world_logs AS w ON w.log_id = b.log_id"
    " WHERE b.player_key = ? ORDER BY b.at, b.kill_id"
)
# Your deaths the database keeps, whoever they were credited to: each one
# event, so a Spy loss at that time is the same death (M22-15 review).
_SQL_WORLD_DEATH_SPANS = (
    "SELECT start_at, end_at FROM world_encounters WHERE died = 1 AND by_map != 2"
    " AND (instance_id IS NULL OR instance_id NOT IN (SELECT map_id FROM matches))"
)


@dataclasses.dataclass
class _BgSplit:
    """The combat log's battleground killing blows and deaths as the record
    takes them: `folded`, those within a kept match against that player, by
    (player, match id): [your killing blows, theirs, the `bg_kills` ids];
    `fights`, the others, as battleground fights of their own (source
    `battleground`); `logged`, every kept match the log gave one for (any
    player's), with the earliest time the log covered it from (the start of
    the stay), from which on its Spy fights are replaced by the log's;
    `joined`, the match each row was joined to (by map and time), by row id;
    `spans`, by player, the first and last time of each fight of their own;
    `deaths`, the time of every death of yours the log kept, credited to a
    player or to no one (`bg_unknown_deaths`)."""

    fights: list[nemesis.Fight] = dataclasses.field(default_factory=list)
    folded: dict[tuple[str, int], tuple[int, int, list[int]]] = dataclasses.field(
        default_factory=dict
    )
    logged: dict[int, int] = dataclasses.field(default_factory=dict)
    joined: dict[int, int] = dataclasses.field(default_factory=dict)
    in_match: set[int] = dataclasses.field(default_factory=set)
    spans: dict[str, list[tuple[int, int]]] = dataclasses.field(default_factory=dict)
    deaths: list[int] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class _BgFight:
    """A battleground fight of its own being added up: its first row and
    time, its last time, the zone, the killing blows each way, the rows."""

    first: int
    start: int
    last: int
    zone: str | None
    kills: int = 0
    deaths: int = 0
    ids: list[int] = dataclasses.field(default_factory=list)


def _bg_place(instance_id: object, zone: object) -> tuple[str, str] | None:
    if isinstance(instance_id, int):
        return ("id", str(instance_id))
    if isinstance(zone, str) and zone:
        return ("name", zone.casefold())
    return None


def _bg_nearest(
    ends: list[tuple[int, int]], low: int, high: int, when: int
) -> tuple[int, int] | None:
    """The kept match (id, end) on one map, `ends` sorted by end, whose end
    falls in `low`..`high`: the nearest that ended at or after `when`, else
    the nearest before it."""
    lo = bisect.bisect_left(ends, (low, -1))
    hi = bisect.bisect_right(ends, (high, 2**62))
    found = [(m, t) for t, m in ends[lo:hi]]
    if not found:
        return None
    return min(found, key=lambda m: (m[1] < when, abs(m[1] - when)))


def _bg_split(conn: sqlite3.Connection, key: str | None = None) -> _BgSplit:
    """The combat log's battleground killing blows and deaths (`bg_kills`;
    `key`: one player's fights, though every row is joined, so `logged` is
    always whole). Each row is joined to a kept match on its map: one whose
    end falls within the row's stay in the battleground (from its zone line
    to `SPY_SAME_FIGHT_SECONDS` after the line that left it, the latest any
    row of that stay recorded; `BG_MATCH_SECONDS` after its start when no
    read saw it end), else, with no stay recorded, the nearest
    within `BG_MATCH_SECONDS` before the match's end and
    `SPY_SAME_FIGHT_SECONDS` after it. With the player on that match's
    other side it folds into that match's fight; else it is a battleground
    fight of its own: one per player and place (and match, when one was
    joined) for the rows within `BG_MATCH_SECONDS` of its first."""
    split = _BgSplit()
    if not _has_bg(conn):
        return split
    # Deaths no player was credited with: a Spy guess at one is that death.
    split.deaths += [int(t) for (t,) in conn.execute(_SQL_BG_UNKNOWN_TIMES)]
    rows = conn.execute(_SQL_BG_ALL).fetchall()
    if not rows:
        return split
    places: dict[tuple[str, str], list[tuple[int, int]]] = {}
    for kept_id, kept_at, map_id, map_name in conn.execute(_SQL_BG_MATCHES):
        for kept_place in (_bg_place(map_id, None), _bg_place(None, map_name)):
            if kept_place is not None:
                places.setdefault(kept_place, []).append((int(kept_at), int(kept_id)))
    for ends in places.values():
        ends.sort()
    foes: dict[int, set[str]] = {}
    for kept_id, k in conn.execute(_SQL_TALLY_MATCH_FOES):
        foes.setdefault(int(kept_id), set()).add(str(k))
    # A stay read in two parts: each row holds the end its part saw.
    stay_end: dict[tuple[object, object, object], int] = {}
    for *_, instance_id, log_id, seg_start, seg_end in rows:
        if seg_start is not None and seg_end is not None:
            stay = (log_id, seg_start, instance_id)
            stay_end[stay] = max(stay_end.get(stay, int(seg_end)), int(seg_end))
    near, before = SPY_SAME_FIGHT_SECONDS, BG_MATCH_SECONDS
    # (player, match id or None, place) -> the fights of their own there.
    own: dict[tuple[str, int | None, tuple[str, str] | None], list[_BgFight]] = {}
    for kill_id, k, at, kind, zone, instance_id, log_id, seg_start, _ in rows:
        row, who, when = int(kill_id), str(k), int(at)
        place = _bg_place(instance_id, zone)
        ends = places.get(place, []) if place is not None else []
        seg_end = stay_end.get((log_id, seg_start, instance_id))
        if seg_start is not None:
            # With no end known (every read stopped inside the stay), the
            # hour after its start bounds it.
            high = seg_end + near if seg_end is not None else int(seg_start) + before
            found = _bg_nearest(ends, int(seg_start), high, when)
            covered = int(seg_start)
        else:
            found = _bg_nearest(ends, when - near, when + before, when)
            covered = when
        match_id: int | None = None
        if found is not None:
            match_id = found[0]
            split.logged[match_id] = min(split.logged.get(match_id, covered), covered)
            split.joined[row] = match_id
        if kind == "death":
            split.deaths.append(when)
        if key is not None and who != key:
            continue
        kills, deaths = int(kind == "kill"), int(kind == "death")
        if match_id is not None and who in foes.get(match_id, set()):
            held = split.folded.get((who, match_id), (0, 0, []))
            split.folded[(who, match_id)] = (held[0] + kills, held[1] + deaths, [*held[2], row])
            split.in_match.add(row)
            continue
        groups = own.setdefault((who, match_id, place), [])
        if not groups or when - groups[-1].start > before:
            groups.append(_BgFight(row, when, when, _text(zone)))
        group = groups[-1]
        group.last = when
        group.kills += kills
        group.deaths += deaths
        group.ids.append(row)
    for (who, _, _), groups in own.items():
        for g in groups:
            split.fights.append(
                nemesis.Fight(
                    key=who,
                    source="battleground",
                    row=g.first,
                    at=g.start,
                    place=g.zone,
                    kills=g.kills,
                    deaths=g.deaths,
                    log_lines=g.ids,
                )
            )
            split.spans.setdefault(who, []).append((g.start, g.last))
    split.fights.sort(key=lambda f: (f.at, f.row))
    return split


class CrewBattlegroundKillRow(_Model):
    """One battleground or arena killing blow between you and another player
    that wowlab's crew database keeps from a combat log (M22-15), traced to
    its log line: `kill` (yours on them) or `death` (theirs on you), when
    (`at`), the player's stored key, which of your characters
    (`owner_guid`), the zone and instance id, whether an arena match was
    under way, and the line: the log's file name (`log`, None when wowlab
    no longer keeps a row of that log), the line's byte offset in it
    (`line_offset`) and its time as the log wrote it (`line_time`). Where it
    counts: `counted_in` `match`, in the fight of the kept match `match_id`
    (they were on its other side), or `battleground`, a battleground fight
    of its own; `match_id` is the match it was joined to by map and time,
    when one was."""

    kill_id: int
    kind: worldpvp.KillKind
    at: int
    key: str
    owner_guid: str
    zone: str | None
    instance_id: int | None
    arena: bool
    log: str | None
    line_offset: int
    line_time: str
    counted_in: Literal["match", "battleground"]
    match_id: int | None = None
    # How a death was credited: `killing_hit`, their hit killed you;
    # `last_hit`, the log wrote no killing hit and they hit you last, at
    # most 30 s before. The crediting hit's line offset and time. None on a
    # kill.
    credit: worldpvp.Credit | None = None
    credit_offset: int | None = None
    credit_at: int | None = None


def battleground_kills(
    flavor_folder: str, account: str, key: str | None = None
) -> list[CrewBattlegroundKillRow]:
    """The battleground and arena killing blows and deaths wowlab's crew
    database keeps from combat logs (`key`: only that player's), oldest
    first, each traced to its log line and to where it counts. Empty when
    there is no database yet."""

    def use(conn: sqlite3.Connection) -> list[CrewBattlegroundKillRow]:
        if not _has_bg(conn):
            return []
        split = _bg_split(conn, key)
        found = (
            conn.execute(_SQL_BG_TRACE_ALL)
            if key is None
            else conn.execute(_SQL_BG_TRACE_OF, (key,))
        )
        out: list[CrewBattlegroundKillRow] = []
        for row in found.fetchall():
            (kill_id, k, at, kind, owner, zone, instance_id, arena, path, offset, stamp) = row[:11]
            credit, credit_offset, credit_at = row[11:]
            out.append(
                CrewBattlegroundKillRow(
                    kill_id=int(kill_id),
                    kind="kill" if kind == "kill" else "death",
                    at=int(at),
                    key=str(k),
                    owner_guid=str(owner),
                    zone=_text(zone),
                    instance_id=None if instance_id is None else int(instance_id),
                    arena=bool(arena),
                    log=Path(str(path)).name if path is not None else None,
                    line_offset=int(offset),
                    line_time=str(stamp),
                    counted_in="match" if int(kill_id) in split.in_match else "battleground",
                    match_id=split.joined.get(int(kill_id)),
                    credit=(
                        "killing_hit"
                        if credit == "killing_hit"
                        else "last_hit"
                        if credit == "last_hit"
                        else None
                    ),
                    credit_offset=None if credit_offset is None else int(credit_offset),
                    credit_at=None if credit_at is None else int(credit_at),
                )
            )
        return out

    got = _read_with(flavor_folder, account, use)
    return got if isinstance(got, list) else []


# ─── the record against each opponent (M22-03) ───────────────────────────────

# A source's fights, one per player in a row: a kept match with the player
# on the other side gives its team result and no killing blows (a solo
# shuffle lists no one on the other side, so it is in no fight); a kept
# open-world encounter in which they fought you gives the killing blows
# between you and no team result, leaving out an encounter on a map the
# database keeps a match on, as `_SQL_WORLD_PARTS`. Each source is read two
# ways from the same rows: totalled per player on every read (matches by
# `_SQL_TALLY_MATCH_*`, the open world from `_SQL_WORLD_PARTS`'s own scan),
# and one fight per row for one player (`_SQL_FIGHTS_*_OF`, `fights`) or for
# all (`_SQL_FIGHTS_*_ALL`).
_SQL_TALLY_MATCH_RESULTS = "SELECT match_id, at, won FROM matches"
_SQL_TALLY_MATCH_FOES = "SELECT match_id, player_key FROM match_players WHERE side = 'foes'"
_SQL_FIGHTS_MATCHES_ALL = (
    "SELECT mp.player_key, m.match_id, m.at, m.map, m.won"
    " FROM match_players AS mp JOIN matches AS m ON m.match_id = mp.match_id"
    " WHERE mp.side = 'foes'"
    " ORDER BY m.at, m.match_id, mp.player_key"
)
_SQL_FIGHTS_MATCHES_OF = (
    "SELECT mp.player_key, m.match_id, m.at, m.map, m.won"
    " FROM match_players AS mp JOIN matches AS m ON m.match_id = mp.match_id"
    " WHERE mp.side = 'foes' AND mp.player_key = ?"
    " ORDER BY m.at, m.match_id"
)
_SQL_FIGHTS_WORLD_ALL = (
    "SELECT p.player_key, e.encounter_id, e.start_at, e.zone, p.killed_by_you, p.killed_you"
    " FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id"
    " WHERE p.side = 'foe'"
    " AND (e.instance_id IS NULL OR e.instance_id NOT IN (SELECT map_id FROM matches))"
    " AND e.by_map != 2"
    " ORDER BY e.start_at, e.encounter_id, p.player_key"
)
_SQL_FIGHTS_WORLD_OF = (
    "SELECT p.player_key, e.encounter_id, e.start_at, e.zone, p.killed_by_you, p.killed_you"
    " FROM world_encounter_players AS p"
    " JOIN world_encounters AS e ON e.encounter_id = p.encounter_id"
    " WHERE p.side = 'foe' AND p.player_key = ?"
    " AND (e.instance_id IS NULL OR e.instance_id NOT IN (SELECT map_id FROM matches))"
    " AND e.by_map != 2"
    " ORDER BY e.start_at, e.encounter_id"
)


def _match_tallies(
    conn: sqlite3.Connection,
    folded: Mapping[tuple[str, int], Sequence[int]] | None = None,
) -> list[nemesis.Tally]:
    """Each player's match fights, totalled: the rows `_SQL_FIGHTS_MATCHES_*`
    list, read as two plain scans (the matches, then every player on the
    other side) and added up here, which measured faster than a `GROUP BY`
    joining the two. `folded`: the killing blows within a match, by
    (player, match id), each (yours, theirs) (`_blows`: the combat log's
    for a match it gave any, else Spy's), counted in it."""
    blows: dict[str, list[int]] = {}
    for (who, _), held_folded in (folded or {}).items():
        held_blows = blows.setdefault(who, [0, 0])
        held_blows[0] += held_folded[0]
        held_blows[1] += held_folded[1]
    results = {
        int(match_id): (int(at), won)
        for match_id, at, won in conn.execute(_SQL_TALLY_MATCH_RESULTS)
    }
    sums: dict[str, list[int]] = {}
    for match_id, key in conn.execute(_SQL_TALLY_MATCH_FOES):
        at, won = results[int(match_id)]
        held = sums.get(key)
        if held is None:
            sums[key] = [1, won == 1, won == 0, at, at]
            continue
        held[0] += 1
        held[1] += won == 1
        held[2] += won == 0
        held[3] = min(held[3], at)
        held[4] = max(held[4], at)
    return [
        nemesis.Tally(
            str(key),
            "match",
            n,
            blows.get(str(key), [0, 0])[0],
            blows.get(str(key), [0, 0])[1],
            int(wins),
            int(losses),
            first,
            last,
        )
        for key, (n, wins, losses, first, last) in sums.items()
    ]


def _world_tallies(world: dict[str, _WorldPart]) -> list[nemesis.Tally]:
    """Each player's open-world fights, totalled from the scan `_world_parts`
    already made (`_SQL_WORLD_PARTS`: the rows `_SQL_FIGHTS_WORLD_*` list,
    as a foe)."""
    return [
        nemesis.Tally(
            key, "world", p.faced, p.foe_kills, p.foe_deaths, 0, 0, p.foe_first, p.foe_last
        )
        for key, p in world.items()
        if p.faced and p.foe_first is not None and p.foe_last is not None
    ]


def _blows(split: _SpySplit, bg: _BgSplit) -> dict[tuple[str, int], tuple[int, int]]:
    """The killing blows each kept match's fight counts, by (player, match
    id): yours on them and theirs on you. The combat log's (M22-15), and
    the Spy fights within the match that it did not cover (`_spy_split`
    leaves out Spy's from the log's stay on), added, so none is counted
    twice."""
    out = {k: (v[0], v[1]) for k, v in split.folded.items()}
    for k, (kills, deaths, _) in bg.folded.items():
        held = out.get(k, (0, 0))
        out[k] = (held[0] + kills, held[1] + deaths)
    return out


def _records(
    conn: sqlite3.Connection,
    world: dict[str, _WorldPart],
    split: _SpySplit | None = None,
    bg: _BgSplit | None = None,
) -> dict[str, nemesis.Record]:
    """Each player's record against you, by stored key, from every source's
    tallies; a player with no fight has none. Spy's fights (M22-02) and the
    combat log's battleground killing blows (M22-15) are few and each one is
    checked against the kept matches, so they are totalled from their rows
    (`_spy_split`, `_bg_split`); the ones within a match fold into that
    match's fight (`_blows`)."""
    bg = bg if bg is not None else _bg_split(conn)
    split = split if split is not None else _spy_split(conn, None, bg)
    spied = nemesis.tally_of(split.fights)
    logged = nemesis.tally_of(bg.fights)
    tallies = [
        *_match_tallies(conn, _blows(split, bg)),
        *_world_tallies(world),
        *logged,
        *spied,
    ]
    return nemesis.records_from(tallies)


def _fights(conn: sqlite3.Connection, key: str | None) -> list[nemesis.Fight]:
    """The fights the database keeps (`key`: one player's), one per source
    row, oldest first within each source: the rows `_records` totals, the
    combat log's battleground fights of their own (M22-15) after the open
    world's, Spy's fights of their own (M22-02) last. The killing blows
    within a kept match fold into that match's fight, as its `kills` and
    `deaths` (and, from the combat log, its `log_lines`), in both places:
    the log's for a match it gave any, else Spy's (`_blows`)."""
    bg = _bg_split(conn, key)
    split = _spy_split(conn, key, bg)
    blows = _blows(split, bg)
    in_matches = (
        conn.execute(_SQL_FIGHTS_MATCHES_ALL)
        if key is None
        else conn.execute(_SQL_FIGHTS_MATCHES_OF, (key,))
    )
    out = [
        nemesis.Fight(
            key=str(k),
            source="match",
            row=int(match_id),
            at=int(at),
            place=_text(map_name),
            team=nemesis.team_result(None if won is None else bool(won)),
            kills=blows.get((str(k), int(match_id)), (0, 0))[0],
            deaths=blows.get((str(k), int(match_id)), (0, 0))[1],
            log_lines=bg.folded.get((str(k), int(match_id)), (0, 0, []))[2],
        )
        for k, match_id, at, map_name, won in in_matches
    ]
    if not _has_world(conn):
        return out + bg.fights + split.fights
    in_world = (
        conn.execute(_SQL_FIGHTS_WORLD_ALL)
        if key is None
        else conn.execute(_SQL_FIGHTS_WORLD_OF, (key,))
    )
    out += [
        nemesis.Fight(
            key=str(k),
            source="world",
            row=int(encounter_id),
            at=int(start),
            place=_text(zone),
            kills=int(killed_by_you),
            deaths=int(killed_you),
        )
        for k, encounter_id, start, zone, killed_by_you, killed_you in in_world
    ]
    return out + bg.fights + split.fights


def fights(flavor_folder: str, account: str, key: str | None = None) -> list[nemesis.Fight]:
    """The fights wowlab's crew database keeps (`key`: only that player's,
    by stored key), each one source row: a kept match with the player on the
    other side (with the killing blows within it: the combat log's, else
    those of the Spy fights within it), a kept open-world encounter in which
    they fought you, a battleground fight from the combat log that no kept
    match took (M22-15), or a fight the Spy addon counted that none already
    holds.
    Their record (`CrewRow.record`) is these added up. Empty when there is
    no database yet."""

    def use(conn: sqlite3.Connection) -> list[nemesis.Fight]:
        return _fights(conn, key)

    got = _read_with(flavor_folder, account, use)
    return got if isinstance(got, list) else []


# ─── chat: whispers, invites and Trade lines (M22-12, schema 10) ────────────

# At most this many of each the database keeps, the oldest dropped first
# (the book keeps far fewer: `crewchat.MAX_*`).
MAX_CHAT_WHISPERS = 100_000
MAX_CHAT_INVITES = 20_000
MAX_CHAT_TRADES = 50_000

_SQL_HAS_CHAT = "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = 'chat_whispers'"
_SQL_CHAT_WHISPER_INSERT = (
    "INSERT OR IGNORE INTO chat_whispers (at, dir, player_key, guid, text) VALUES (?, ?, ?, ?, ?)"
)
_SQL_CHAT_INVITE_INSERT = (
    "INSERT OR IGNORE INTO chat_invites (at, player_key, guid) VALUES (?, ?, ?)"
)
_SQL_CHAT_TRADE_HELD = "SELECT count(*) FROM chat_trades WHERE player_key = ? AND text = ?"
_SQL_CHAT_TRADE_SET = (
    "INSERT INTO chat_trades (player_key, guid, first_at, last_at, times, text, items)"
    " VALUES (?, ?, ?, ?, ?, ?, ?)"
    " ON CONFLICT (player_key, text) DO UPDATE SET"
    " first_at = min(first_at, excluded.first_at),"
    " last_at = max(last_at, excluded.last_at),"
    " times = max(times, excluded.times),"
    " guid = coalesce(excluded.guid, guid),"
    " items = excluded.items"
)
_SQL_CHAT_WHISPERS_TRIM = (
    "DELETE FROM chat_whispers WHERE whisper_id IN (SELECT whisper_id FROM chat_whispers"
    " ORDER BY at DESC, whisper_id DESC LIMIT -1 OFFSET ?)"
)
_SQL_CHAT_INVITES_TRIM = (
    "DELETE FROM chat_invites WHERE rowid IN (SELECT rowid FROM chat_invites"
    " ORDER BY at DESC, rowid DESC LIMIT -1 OFFSET ?)"
)
_SQL_CHAT_TRADES_TRIM = (
    "DELETE FROM chat_trades WHERE trade_id IN (SELECT trade_id FROM chat_trades"
    " ORDER BY last_at DESC, trade_id DESC LIMIT -1 OFFSET ?)"
)
_SQL_CHAT_WHISPERS_OF = (
    "SELECT at, dir, player_key, guid, text FROM chat_whispers WHERE player_key = ?"
    " ORDER BY at DESC, whisper_id DESC LIMIT ?"
)
_SQL_CHAT_WHISPERS_COUNT = "SELECT count(*) FROM chat_whispers WHERE player_key = ?"
_SQL_CHAT_INVITES_OF = (
    "SELECT at, player_key, guid FROM chat_invites WHERE player_key = ? ORDER BY at DESC LIMIT ?"
)
_SQL_CHAT_INVITES_COUNT = "SELECT count(*) FROM chat_invites WHERE player_key = ?"
_SQL_CHAT_TRADES_OF = (
    "SELECT player_key, guid, first_at, last_at, times, text, items FROM chat_trades"
    " WHERE player_key = ? ORDER BY last_at DESC, trade_id DESC LIMIT ?"
)
_SQL_CHAT_TRADES_COUNT = "SELECT count(*) FROM chat_trades WHERE player_key = ?"
_SQL_CHAT_TRADES_ALL = (
    "SELECT player_key, guid, first_at, last_at, times, text, items FROM chat_trades"
    " ORDER BY last_at DESC, trade_id DESC"
)
_SQL_CHAT_KEYS = (
    "SELECT player_key FROM chat_whispers UNION SELECT player_key FROM chat_invites"
    " UNION SELECT player_key FROM chat_trades"
)
_SQL_FORGET_IN_CHAT = (
    "DELETE FROM chat_whispers WHERE player_key = ?",
    "DELETE FROM chat_invites WHERE player_key = ?",
    "DELETE FROM chat_trades WHERE player_key = ?",
)
_SQL_CHAT_TEXTS = (
    "SELECT 'w', whisper_id, text FROM chat_whispers"
    " UNION ALL SELECT 't', trade_id, text FROM chat_trades"
)
_SQL_DROP_WHISPER = "DELETE FROM chat_whispers WHERE whisper_id = ?"
_SQL_DROP_TRADE = "DELETE FROM chat_trades WHERE trade_id = ?"


def _has_chat(conn: sqlite3.Connection) -> bool:
    """Whether this file has the chat tables (a copy kept before schema 10
    does not)."""
    return bool(conn.execute(_SQL_HAS_CHAT).fetchone()[0])


def _items_text(items: Sequence[crewchat.CrewTradeItem]) -> str:
    return json.dumps([[i.id, i.name] for i in items], ensure_ascii=False)


# The longest `items` text read (8 items of 255-byte names, as JSON, fit in
# far less); a longer one is left out unread.
ITEMS_TEXT_MAX = 4096


def _items_of(text: object) -> list[crewchat.CrewTradeItem]:
    """A row's items as kept (JSON `[[id, name], ...]`); an entry out of the
    addon's bounds is left out, and so is a text over ITEMS_TEXT_MAX or one
    nested too deep to read."""
    if not isinstance(text, str) or len(text) > ITEMS_TEXT_MAX:
        return []
    try:
        loaded = json.loads(text)
    except (ValueError, RecursionError):
        return []
    out: list[crewchat.CrewTradeItem] = []
    for entry in loaded if isinstance(loaded, list) else []:
        if (
            isinstance(entry, list)
            and len(entry) == 2
            and isinstance(entry[0], int)
            and not isinstance(entry[0], bool)
            and 1 <= entry[0] <= crewchat.ITEM_ID_MAX
            and crewchat.text_ok(entry[1])
            and entry[1]
        ):
            out.append(crewchat.CrewTradeItem(id=entry[0], name=entry[1]))
    return out[: crewchat.TRADE_MAX_ITEMS]


def _write_chat(conn: sqlite3.Connection, chat: crewchat.CrewChat | None) -> int:
    """The book's chat into the chat tables (inside the sync's transaction):
    a whisper or an invite once (by every value), a Trade line once per
    player and text, its times and last time raised. Each table then keeps
    at most its `MAX_CHAT_*`, the oldest dropped. How many entries were new."""
    if chat is None or not _has_chat(conn):
        return 0
    before = conn.total_changes
    for w in chat.whispers:
        if key_ok(w.who):
            conn.execute(_SQL_CHAT_WHISPER_INSERT, (w.at, w.dir, w.who, w.guid, w.text))
    for i in chat.invites:
        if key_ok(i.who):
            conn.execute(_SQL_CHAT_INVITE_INSERT, (i.at, i.who, i.guid))
    added = conn.total_changes - before
    for t in chat.trades:
        if not key_ok(t.who):
            continue
        held = conn.execute(_SQL_CHAT_TRADE_HELD, (t.who, t.text)).fetchone()[0]
        first = t.first if t.first is not None and t.first <= t.at else t.at
        conn.execute(
            _SQL_CHAT_TRADE_SET,
            (t.who, t.guid, first, t.at, t.times, t.text, _items_text(t.items)),
        )
        added += 0 if held else 1
    conn.execute(_SQL_CHAT_WHISPERS_TRIM, (MAX_CHAT_WHISPERS,))
    conn.execute(_SQL_CHAT_INVITES_TRIM, (MAX_CHAT_INVITES,))
    conn.execute(_SQL_CHAT_TRADES_TRIM, (MAX_CHAT_TRADES,))
    return added


def _forget_chat(conn: sqlite3.Connection, keys: Sequence[str]) -> None:
    """A player's whispers, invites and Trade lines, and every other kept
    whisper or Trade line whose text names one of `keys` (as a forget looks
    for a name), so no copy of the name stays in another player's chat."""
    for key in keys:
        for statement in _SQL_FORGET_IN_CHAT:
            conn.execute(statement, (key,))
    folded = [f for f in (crewchat.name_fold(k) for k in keys) if f]
    for kind, row_id, text in conn.execute(_SQL_CHAT_TEXTS).fetchall():
        if not isinstance(text, str):
            continue
        # The cheap test first (code review): most texts hold no form of a name.
        plain = crewchat.name_fold(text)
        if not any(f in plain for f in folded) or not crewchat.names(text, keys):
            continue
        if kind == "w":
            conn.execute(_SQL_DROP_WHISPER, (row_id,))
        else:
            conn.execute(_SQL_DROP_TRADE, (row_id,))


class ChatTradeRow(_Model):
    """One Trade-channel line the database keeps: who wrote it, when first
    and last, how often, its text (each link as `[name]`), its items, what
    it asks for each (`crewchat.asked`), and whether it sells or buys."""

    who: str
    guid: str | None = None
    first_at: int
    last_at: int
    times: int
    text: str
    items: list[crewchat.CrewTradeItem] = Field(default_factory=list)
    asked: list[crewchat.Asked] = Field(default_factory=list)
    side: crewchat.Side | None = None


class CrewChatRows(_Model):
    """A player's chat as wowlab's crew database keeps it, newest first, at
    most `limit` of each list; the `*_total` fields count all it keeps."""

    whispers: list[crewchat.CrewWhisper] = Field(default_factory=list)
    invites: list[crewchat.CrewInvite] = Field(default_factory=list)
    trades: list[ChatTradeRow] = Field(default_factory=list)
    whispers_total: int = 0
    invites_total: int = 0
    trades_total: int = 0


def _chat_time(value: object) -> int | None:
    return crewchat.whole(value, 0, crewchat.TIME_MAX)


def _trade_row(row: Sequence[object], *, priced: bool = True) -> ChatTradeRow | None:
    """A `chat_trades` row as read, held to the book's bounds again (a
    database edited by hand): None when its key, text or a time is out of
    them; a GUID out of the client's shape is left out. `priced`: with what
    it asks (`crewchat.asked`), which costs a read of the text."""
    who, guid, first_at, last_at, times, text, items_text = row
    first, last = _chat_time(first_at), _chat_time(last_at)
    count = crewchat.whole(times, 1, crewchat.TIMES_MAX)
    if not crewchat.key_ok(who) or not crewchat.text_ok(text):
        return None
    if first is None or last is None or count is None:
        return None
    assert isinstance(who, str) and isinstance(text, str)
    items = _items_of(items_text)
    return ChatTradeRow(
        who=who,
        guid=crewchat.guid_of(guid),
        first_at=first,
        last_at=last,
        times=count,
        text=text,
        items=items,
        asked=crewchat.asked(text, items) if priced else [],
        side=crewchat.side(text),
    )


def _whisper_row(row: Sequence[object]) -> crewchat.CrewWhisper | None:
    at, direction, who, guid, text = row
    when = _chat_time(at)
    if when is None or direction not in ("in", "out"):
        return None
    if not crewchat.key_ok(who) or not crewchat.text_ok(text):
        return None
    assert isinstance(who, str) and isinstance(text, str)
    return crewchat.CrewWhisper(
        at=when,
        dir="out" if direction == "out" else "in",
        who=who,
        guid=crewchat.guid_of(guid),
        text=text,
    )


def _invite_row(row: Sequence[object]) -> crewchat.CrewInvite | None:
    at, who, guid = row
    when = _chat_time(at)
    if when is None or not crewchat.key_ok(who):
        return None
    assert isinstance(who, str)
    return crewchat.CrewInvite(at=when, who=who, guid=crewchat.guid_of(guid))


def chat_of(flavor_folder: str, account: str, key: str, limit: int = 200) -> CrewChatRows:
    """The whispers, invites and Trade lines wowlab's crew database keeps
    for the player `key` (stored key), newest first, at most `limit` of
    each. Empty when there is no database or it keeps none."""

    def use(conn: sqlite3.Connection) -> CrewChatRows:
        if not _has_chat(conn):
            return CrewChatRows()
        whispers = [
            w
            for w in (
                _whisper_row(row)
                for row in conn.execute(_SQL_CHAT_WHISPERS_OF, (key, limit)).fetchall()
            )
            if w is not None
        ]
        invites = [
            i
            for i in (
                _invite_row(row)
                for row in conn.execute(_SQL_CHAT_INVITES_OF, (key, limit)).fetchall()
            )
            if i is not None
        ]
        trades = [
            r
            for r in (
                _trade_row(row)
                for row in conn.execute(_SQL_CHAT_TRADES_OF, (key, limit)).fetchall()
            )
            if r is not None
        ]
        return CrewChatRows(
            whispers=whispers,
            invites=invites,
            trades=trades,
            whispers_total=int(conn.execute(_SQL_CHAT_WHISPERS_COUNT, (key,)).fetchone()[0]),
            invites_total=int(conn.execute(_SQL_CHAT_INVITES_COUNT, (key,)).fetchone()[0]),
            trades_total=int(conn.execute(_SQL_CHAT_TRADES_COUNT, (key,)).fetchone()[0]),
        )

    got = _read_with(flavor_folder, account, use)
    return got if isinstance(got, CrewChatRows) else CrewChatRows()


class TradeLines(_Model):
    """`trade_lines`' answer: the newest lines (at most the limit asked),
    how many match, and how many the database keeps in all."""

    lines: list[ChatTradeRow] = Field(default_factory=list)
    matched: int = 0
    kept: int = 0


def trade_lines(
    flavor_folder: str,
    account: str,
    limit: int,
    keep: Callable[[ChatTradeRow], bool] | None = None,
) -> TradeLines:
    """The Trade-channel lines wowlab's crew database keeps, newest first:
    at most `limit` of those `keep` takes (every one without it), each with
    what it asks; `matched` counts every line `keep` takes, `kept` every
    line read. Empty when there is none."""

    def use(conn: sqlite3.Connection) -> TradeLines:
        if not _has_chat(conn):
            return TradeLines()
        shown: list[ChatTradeRow] = []
        matched = kept = 0
        for row in conn.execute(_SQL_CHAT_TRADES_ALL).fetchall():
            line = _trade_row(row, priced=False)
            if line is None:
                continue
            kept += 1
            if keep is not None and not keep(line):
                continue
            matched += 1
            if len(shown) < limit:
                asked = crewchat.asked(line.text, line.items)
                shown.append(line.model_copy(update={"asked": asked}))
        return TradeLines(lines=shown, matched=matched, kept=kept)

    got = _read_with(flavor_folder, account, use)
    return got if isinstance(got, TradeLines) else TradeLines()


__all__ = [
    "APPLICATION_ID",
    "BG_MATCH_SECONDS",
    "COUNTER_MAX",
    "DAILY_COPIES",
    "LOCK_WAIT_SECONDS",
    "MATCH_SIDE_MAX",
    "MAX_BG_KILLS",
    "MAX_MATCHES",
    "MAX_PLAYERS",
    "MAX_WORLD_ENCOUNTERS",
    "SCHEMA",
    "SPY_FILES_META",
    "SPY_GUESSED_HOW",
    "SPY_KILL_HOWS",
    "SPY_MATCH_SECONDS",
    "SPY_SAME_FIGHT_SECONDS",
    "AdoptOutcome",
    "CrewBattlegroundKillRow",
    "CrewDbError",
    "CrewMatchRow",
    "CrewRow",
    "CrewSpy",
    "CrewWorldEncounterRow",
    "DatabaseSummary",
    "Forgetting",
    "MarkField",
    "Marking",
    "RowChanged",
    "SpySyncOutcome",
    "SyncOutcome",
    "SyncPlan",
    "Target",
    "TradeLines",
    "WorldOutcome",
    "WorldRecheck",
    "WorldResume",
    "adopt",
    "battleground_kills",
    "chat_of",
    "check_book",
    "copies",
    "crew_root",
    "database_path",
    "entry_problems",
    "fights",
    "forget",
    "holds",
    "kept_words",
    "keys_on_map",
    "mark_only",
    "marks",
    "match_problems",
    "matches",
    "pending_faced",
    "read",
    "recheck_world",
    "record_world",
    "scanned_words",
    "spy_already_held",
    "spy_files_held",
    "summaries",
    "sync",
    "sync_spy",
    "trade_lines",
    "world_encounters",
    "world_maps",
    "world_resume",
]
