#!/usr/bin/env python3
"""Capture and scrub real install files into the fixture staging area (M10-02).

    uv run python scripts/lab_capture.py --root <install> \
        --out lab/core/tests/fixtures/incoming [--dry-run]

Copies the capture set of `docs/handoffs/M10-03.md` out of a World of Warcraft
install and scrubs identity from it per `docs/LAB_PLAN.md` §8:

- the account folder (`<digits>#<n>`, or an older account-name folder), the
  value of every `accountName` CVar in a `Config.wtf` or `config-cache.wtf`
  (M13-55; an email address is left to the email refusal below), and
  each `--extra-name` (the owner's real name, a guild name) become stable
  pseudonyms, in paths and in file contents (same input, same pseudonym, whole
  capture set). Character names, realm names and the second name of the
  Forever beta's `<account>/<digits>/<First>-<Second>/` folders are public
  (ADR-0019 amendment, 2026-10-17, M13-49) and pass through as they are, in
  paths and in contents. Both account layouts are still read: the character
  folders' config files hold the owner's `lastCharacterGuid`, and their names
  tell the owner's unit names in a combat log from everyone else's. The
  digits-only folder is a grouping level: never a content token, and given a
  path-only numeric pseudonym (`1`, `2`, ...) in case it is a realm id;
- identity CVars have their value blanked;
- the owner's own `Player-<n>-<hex>` GUIDs become pseudonym GUIDs;
- in a third-party addon file (any `.toc`, anything under `Interface/AddOns/`),
  in AddOns.txt and in an edit-mode cache, an identity match refuses the file
  instead of being replaced: addon text and addon names are public, so a
  pseudonym there would misstate them and give the name away, and edit-mode
  layout names are length-prefixed. Any other file is refused when a match
  lands inside a longer word (frame, button and spell names are public too),
  and a SavedVariables file also when the match is in its own name. In a
  combat log (public game text: creature, spell and NPC names) a match is
  replaced only in a quoted unit name after a player GUID; anywhere else it
  refuses the file. With `--pseudonymise-other-players` (combat logs only),
  another player's GUID becomes an invented GUID and the character-name part
  of their unit name, which stands next to it, an invented pseudonym,
  consistently for the run; their realm part stays as written. The log is
  refused if one of those real character names appears anywhere else, or if
  another player's GUID never stands in a unit pair;
- in every combat log, whatever the flags, each non-player unit GUID
  (`Creature-0-<server>-<instance>-<zone>-<id>-<spawn>`, and Pet, Vehicle,
  GameObject and any other type of that shape) keeps its type and NPC or
  object id and gets invented server, instance, zone and spawn parts,
  consistently for the run (UnitGuids); a GUID-like token of any other shape
  refuses the log. Every timestamp, and the date in the log's file name, moves
  by a secret offset drawn for that log alone (TimeShift); a date or time in a record, or
  a line without a recognised timestamp, refuses the log. Only
  `WoWCombatLog[-MMDDYY_HHMMSS].txt` is captured, and a compressed, NUL-holding
  or non-UTF-8 log is refused. `--combat-log NAME` (repeatable) captures only
  the named logs instead of the newest;
- a crash report (`Errors/<date>_<time>_Crash_<pid>.txt`, M25-42) is
  captured only when `--crash NAME` names it; this machine's home folder on
  its `App:` line becomes `/Volumes/Labdisk`, as `--file` writes it, and a
  home folder anywhere else in it refuses the file, as does any other
  identifier below; a compressed, NUL-holding or non-UTF-8 report is refused,
  and so is one holding any line outside the shapes the real reports hold
  (CRASH_LINE_RE), this machine's login or computer name, a `~name` or a
  percent-encoded home path (crash_problems);
- in `.build.info`, two country tokens of the `Tags` cell lose their letters:
  the geoip country (`geoip-<CC>?`, where the client was when it last
  updated) becomes `ZZ` and the account country (`acct-<CCC>?`) `ZZZ`; the
  region token and the `Branch` column stay. A `geoip` or `acct` anywhere
  else, or in a token of another shape, refuses the file (M13-34);
- a file whose scrubbed bytes or output path still contain an email address,
  a home path that carries a login (`/Users/<name>`, `C:\\Users\\<name>`, and
  this machine's home; since M13-49), a BattleTag, an unmapped player,
  account, guild or community GUID, a
  surviving identity string in any casing or embedding (CVar names included),
  or an unblanked identity CVar is refused: nothing is written for it and the
  exit status is non-zero. So is a file holding other players' chat (M16-126):
  a player link to anyone but the owner's characters, any Battle.net link or
  name token, or a `|Hchannel:` line whose speaker is not the owner's own
  player link (PLAYER_LINK_RE). The email check passes over the
  `x@y` a packed bitfield CVar spells (PACKED_VALUE_RE).

Free text (M16-44): the patterns above cannot see other people's words. So
the automatic SavedVariables selection never picks a chat-log, mail or notes
addon's file (FREE_TEXT_SV_ADDONS, FREE_TEXT_SV_WORDS, matched anywhere in
the folded file name); one is captured only when `--sv` names it and
`--confirm-free-text` names it again, and a `--sv` of one without that stops
the run. Every SavedVariables string, key or value, of FREE_TEXT_MIN_WORDS
words or more, or of FREE_TEXT_MIN_LETTERS non-ASCII letters or more, is
flagged "free text, review by hand", with its place and never its text; the
flag is a note, not a refusal.

The lab-addon's files (M20-13, M21-01): in a file holding `WowLabCharDB`
or `WowLabCrewDB`, a player GUID that is not the owner's (a crafter's in an
item link, a recorded player's `guid`) gets an invented GUID, as another
player's does in a combat log (labaddon_other_guids). Macro text, binding
commands, guild names and times are kept as captured (owner's ruling,
2026-11-20).

The crew book (`WowLabCrewDB`, the crew and PvP records) is captured like
any other lab-addon file: M19-04's refusal was removed by M21-01 when the
owner lifted ADR-0036 term 3 (note of 2026-11-23). Names, realms, guilds,
notes and ratings are kept as captured; only the GUIDs are invented, as
above. From the book's schema 4 (M22-12) a book whose `whispers` or
`trades` list is not empty holds other people's words, which no pattern
finds: it is refused (CREW_CHAT_LABEL, crew_chat_problems) unless `--sv`
and `--confirm-free-text` both name the file.

SQLite files (M20-02, `docs/LAB_PLAN.md` §21.4 term 3): any file, whatever its
name or kind, holding the SQLite database header, or starting with a rollback
journal's header, is refused with one fixed reason (SQLITE_LABEL,
sqlite_problems); wowlab's crew database is one. Nothing in it is quoted.

`Identity` still accepts realms, characters and second names; since M13-49
discovery passes none, and the inputs are kept for the unit tests that grade
the scrub engine through them. The own-realm partner checks and the
`Name-Realm` look note built for them were retired with M13-49.

How it edits: byte-level, targeted replacement only. Every edit is an
(offset, old bytes, new bytes) triple against the original file; every byte
outside an edit is copied through untouched. Nothing here parses a format and
re-serializes it: a fixture produced by the parser under test would prove
nothing about that parser.

What the detectors do not look for, because the client's SavedVariables
writer does not emit them: Lua numeric escapes (`\\64` for `@`), URL escapes
(`%40`), spelled-out forms (`(at)`), and strings assembled by concatenation.

Invariants: the install is opened read-only and nothing is created inside it
(L1); the only writes are regular files under `--out`, and nothing is ever
deleted. Flavor folders, product codes and versions are discovered from
`.flavor.info` and `.build.info`, never named here (L6). Standard library only:
the identifier patterns come from `lab/core/src/wowlab_core/redact.py`, which
is itself standard library only and is loaded from its file (M13-09).
"""

from __future__ import annotations

import argparse
import bisect
import contextlib
import getpass
import hashlib
import importlib.util
import platform
import plistlib
import re
import secrets
import stat
import sys
import unicodedata
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from dataclasses import replace as with_fields
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from types import ModuleType
from xml.parsers.expat import ExpatError

# ─── shared identifier patterns ──────────────────────────────────────────────

# The identifier detectors (email, BattleTag and GUID patterns, the identity
# CVar deny-list, a realm's spellings, the whole-word length rule) live in the
# package, `wowlab_core.redact`, which `wowlab doctor --redact` uses too
# (M13-09, docs/LAB_PLAN.md §15.2). That module imports the standard library
# only, and is loaded here from its file in this repository, so this tool
# still runs on the standard library alone, without the package installed.
REDACT_SOURCE = Path(__file__).resolve().parent.parent / "lab/core/src/wowlab_core/redact.py"


def _load_redact() -> ModuleType:
    spec = importlib.util.spec_from_file_location("_lab_capture_redact", REDACT_SOURCE)
    if spec is None or spec.loader is None:
        raise SystemExit(f"lab_capture.py: cannot load {REDACT_SOURCE}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_redact = _load_redact()

IDENTITY_CVARS: tuple[str, ...] = _redact.IDENTITY_CVARS
EMAIL_RE: re.Pattern[bytes] = _redact.EMAIL_RE
BATTLETAG_RE: re.Pattern[bytes] = _redact.BATTLETAG_RE
GUID_RE: re.Pattern[bytes] = _redact.GUID_RE
# `character-list-order.txt` (M16-126, from the M16-125 review): each line is
# `<n> <realm-id>-<8 hex> <n>`, and the middle field is a Player GUID without
# its `Player-` prefix, which GUID_RE needs. The file lists the account's own
# characters, so discovery takes every such field as an own GUID, and the
# scrub maps it to the bare form of that GUID's pseudonym; any one it cannot
# map refuses the file. Only in that file: elsewhere `<n>-<hex>` is too common.
BARE_GUID_RE = re.compile(rb"(?<![0-9A-Za-z\-])[0-9]+-[0-9A-Fa-f]{8,}(?![0-9A-Za-z\-])")
CHARACTER_LIST_NAME = "character-list-order.txt"
# M16-128: what refuses in that file once the scrub has run: any token of this
# shape, whatever stands around it and however short its hex, that is not
# exactly the bare form of a pseudonym. Discovery still takes only the bounded
# BARE_GUID_RE fields as own GUIDs, so anything it did not take refuses here.
BARE_GUID_TOKEN_RE = re.compile(rb"[0-9]+-[0-9A-Fa-f]{6,}")
BARE_GUID_LABEL = "player GUID without its prefix, not mapped"
# M16-128, after an unprefixed own GUID reached a pushed branch on 2026-11-12:
# each of the owner's own GUIDs (every one discovery collected) is searched
# for in every captured file as its exact text, `<realm-id>-<hex>`, with or
# without the `Player-` prefix, in any case and whatever stands around it,
# and rewritten to its pseudonym (the bare form where the prefix was absent).
# A bare `<n>-<hex>` pattern stays too common to match blindly; an exact own
# GUID is not. One still in the output after the scrub (an edit dropped for
# overlapping a vocabulary span or another edit) refuses the file.
OWN_GUID_LABEL = "the owner's own GUID not replaced"
OWN_GUID_LOW_MIN = 8  # hex digits; a shorter hex part is too common to hunt alone
_PLAYER_PREFIX = b"PLAYER-"


def _guid_bytes(guid: bytes | str) -> bytes:
    """A GUID as bytes (`str` from a caller is ASCII)."""
    return guid.encode("ascii", errors="replace") if isinstance(guid, str) else guid


def _alternation(texts: Iterable[bytes]) -> re.Pattern[bytes] | None:
    """Any of `texts`, any case, longest first; None when there are none."""
    ordered = sorted(texts, key=lambda text: (-len(text), text))
    if not ordered:
        return None
    return re.compile(b"|".join(re.escape(text) for text in ordered), re.IGNORECASE)


def _own_guid_pattern(guids: dict[bytes, bytes]) -> re.Pattern[bytes] | None:
    """Group 1 the optional `Player-` prefix, group 2 the body of one own GUID.

    `guids` is keyed by upper-cased `PLAYER-<realm-id>-<hex>`. Longest body first."""
    bodies = sorted(
        (key[len(_PLAYER_PREFIX) :] for key in guids if key.startswith(_PLAYER_PREFIX)),
        key=lambda body: (-len(body), body),
    )
    if not bodies:
        return None
    alternation = b"|".join(re.escape(body) for body in bodies)
    return re.compile(rb"(Player-)?(%s)" % alternation, re.IGNORECASE)


ACCOUNT_GUID_RE: re.Pattern[bytes] = _redact.ACCOUNT_GUID_RE
GUILD_GUID_RE: re.Pattern[bytes] = _redact.GUILD_GUID_RE
CLUB_GUID_RE: re.Pattern[bytes] = _redact.CLUB_GUID_RE
GUID_NAME_RE: re.Pattern[bytes] = _redact.GUID_NAME_RE
EMBEDDED_MIN_CHARS: int = _redact.EMBEDDED_MIN_CHARS
REALM_TRANSFORMS: tuple[Callable[[str], str], ...] = _redact.REALM_TRANSFORMS
_nfc: Callable[[str], str] = _redact.nfc
_realm_forms: Callable[[str], list[str]] = _redact.realm_forms


def _home_pattern() -> re.Pattern[bytes]:
    """A home folder in a file's text (M13-49): one that carries a login.

    The shape `wowlab doctor --redact` uses (`/Users/<name>`, `/home/<name>`,
    `C:\\Users\\<name>`, XP's `Documents and Settings`, Wine's
    `drive_c/users/<name>`), and this machine's own home in every spelling
    `home_forms` gives, both taken from `wowlab_core.redact` unchanged and
    applied to bytes. A path with no login in it (`/Applications/...`,
    `C:\\Program Files\\...`) matches neither.
    """
    shape: re.Pattern[str] = _redact._HOME_SHAPE_RE
    branches = [shape.pattern.encode("ascii")]
    forms = sorted(_redact.home_forms(str(Path.home())), key=len, reverse=True)
    if forms:
        known = b"|".join(re.escape(f.encode("utf-8", "surrogatepass")) for f in forms)
        branches.append(b"(?:" + known + b")" + _redact._HOME_END.encode("ascii"))
    return re.compile(b"|".join(b"(?:" + b + b")" for b in branches), re.IGNORECASE)


HOME_RE: re.Pattern[bytes] = _home_pattern()

# ─── deny-lists and detectors ────────────────────────────────────────────────

# CVar names worth a look by eye when they are not on IDENTITY_CVARS. Only
# names are ever printed, never values.
REVIEW_CVAR_RE = re.compile(
    r"account|character|guid|realmname|drivername|club|guild|bnet|friend", re.IGNORECASE
)

# An identity string equal to one of these would rewrite format keywords.
RESERVED_WORDS = frozenset({"set", "bind", "end", "ver", "true", "false", "nil", "player"})
# Words the client writes itself as vocabulary (chat-cache.txt channel and
# message types). An `--extra-name` equal to one of them, in any casing, is
# refused: `--extra-name GUILD` would rewrite the client's GUILD token.
CLIENT_VOCABULARY = RESERVED_WORDS | frozenset(
    word.casefold()
    for word in [
        "SAY",
        "PARTY",
        "PARTY_LEADER",
        "RAID",
        "RAID_LEADER",
        "RAID_WARNING",
        "GUILD",
        "OFFICER",
        "WHISPER",
        "WHISPER_INFORM",
        "YELL",
        "EMOTE",
        "TEXT_EMOTE",
        "CHANNEL",
        "SYSTEM",
        "LOOT",
        "MONEY",
        "INSTANCE_CHAT",
        "INSTANCE_CHAT_LEADER",
        "BN_WHISPER",
        "ACHIEVEMENT",
        "GUILD_ACHIEVEMENT",
        "COMBAT_XP_GAIN",
        "COMBAT_HONOR_GAIN",
        "COMBAT_FACTION_CHANGE",
        "SKILL",
        "BG_SYSTEM_NEUTRAL",
        "OPENING",
        "TRADESKILLS",
        "PET_INFO",
        "COMBAT_MISC_INFO",
    ]
)

# Words a name part is never searched for in a combat log, because the log's
# own text holds them (see OtherUnits.leaks): factions, regions, `Default`.
FACTION_WORDS = frozenset({"horde", "alliance", "neutral"})
REGION_WORDS = frozenset({"us", "eu", "kr", "tw", "cn"})
VOCABULARY_PARTNERS = FACTION_WORDS | REGION_WORDS | {"default"}
_LETTERS = rb"A-Za-z\x80-\xff"
_UNIT_TOKENS = (
    "player|target|focus|mouseover|cursor|pet|none|vehicle|npc|softenemy|softfriend|"
    "softinteract|party|raid|arena|boss|nameplate"
)
# Slash commands that take a player's name, `@Name` / `target=Name` unit
# references that are not unit tokens (blanks allowed: `[@ Name]`,
# `[target = Name]`), and a `/run` or `/script` line that calls an API taking
# a name. A macro line starts at a line break, or after a literal `\n` escape
# inside a Lua string (a macro body stored in SavedVariables).
_MACRO_LINE = rb"(?:\A|(?<=[\r\n])|(?<=\\n))[ \t]*/"
SOCIAL_MACRO_RE = re.compile(
    _MACRO_LINE + rb"(?:w|whisper|who|tell|t|invite|inv|ginvite|tar|targetexact"
    rb"|target|friend|ignore|focus|assist|follow|pr|cw"
    # [verify] The commands below are from reviewer memory, not from a capture.
    rb"|guildinvite|promote|gpromote|gdemote|gkick|guildremove|uninvite|kick|unignore"
    rb"|removefriend|inspect|duel|fol)(?=[ \t])"
    rb"|" + _MACRO_LINE + rb"(?:run|script)[ \t][^\r\n]*?"
    rb"(?:SendChatMessage|InviteUnit|TargetUnit|GuildInvite|AddFriend|BNSendWhisper)"
    rb"|(?:@[ \t]*|target[ \t]*=[ \t]*)(?!(?:%s)(?:target|pet)*[0-9]*(?![%s]))[%s]+"
    % (_UNIT_TOKENS.encode(), _LETTERS, _LETTERS),
    re.IGNORECASE,
)
_WORD = rb"A-Za-z0-9\x80-\xff"
_WORD_BYTES = frozenset(
    b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
) | frozenset(range(0x80, 0x100))
_GLUE_BYTES = _WORD_BYTES | {ord("_")}  # what makes an identity edit "embedded"
_LINE_START = rb"(?:\A(?:\xef\xbb\xbf)?|(?<=[\r\n]))[ \t]*"
# Spans the owner does not author and the scrubber therefore never rewrites.
# Only text that is SHAPED like vocabulary qualifies; `## Notes for <name>:`
# or `SET <name>_pos` with stray punctuation is ordinary text and is scrubbed.
#
# - The CVar name of a SET line, when it is an identifier. The set of CVars is
#   open, so identity strings are still hunted inside it (whole words, and
#   anything of EMBEDDED_MIN_CHARS or more): a hit refuses the file.
# - A TOC directive key, when it is one the client defines (the closed list of
#   docs/LAB_FORMATS.md §3, with an optional locale or game-type suffix). Such
#   a key is vocabulary whatever it spells, so it is exempt from the identity
#   hunt. Any other key, `X-` keys included, is ordinary text.
SET_NAME_RE = re.compile(
    _LINE_START + rb"SET[ \t]++([A-Za-z0-9_.]++)(?=[ \t\r\n]|\Z)", re.IGNORECASE
)
TOC_KEY_RE = re.compile(
    _LINE_START + rb"##[ \t]*+((?i:Interface|Title|Notes|Author|Version|SavedVariables"
    rb"|SavedVariablesPerCharacter|SavedVariablesMachine|Dependencies|RequiredDeps|Dep"
    rb"|OptionalDeps|LoadOnDemand|LoadWith|LoadManagers|DefaultState|IconTexture|IconAtlas"
    rb"|AddonCompartmentFunc|AddonCompartmentFuncOnEnter|AddonCompartmentFuncOnLeave"
    rb"|Category|Group|AllowLoad|AllowLoadGameType|OnlyBetaAndPTR"
    # [verify] The six below are spelled from reviewer memory, not yet from a
    # capture or docs/LAB_FORMATS.md §3 (M10-03 confirms).
    rb"|LoadSavedVariablesFirst|UseSecureEnvironment|AllowAddOnTableAccess|LoadFirst"
    rb"|OptionalDep|RequiredDep)"
    # The suffix is a closed list too, and case-sensitive: a free suffix would
    # be a place for a four-letter name to hide. [verify] `-BCC` is the legacy
    # suffix as recalled by the domain reviewer (`## Interface-BCC:`).
    rb"(?:-(?:enUS|enGB|deDE|esES|esMX|frFR|itIT|koKR|ptBR|ptPT|ruRU|zhCN|zhTW"
    rb"|Mainline|Classic|Vanilla|TBC|BCC|Wrath|Cata|Mists))?)[ \t]*+:"
)

SAVED_VARIABLES_DIR = "SavedVariables"
ACCOUNT_FILES = ("SavedVariables.lua", "config-cache.wtf", "bindings-cache.wtf", "macros-cache.txt")
ACCOUNT_GLOBS = ("edit-mode-cache*",)
CHARACTER_FILES = (
    "config-cache.wtf",
    "bindings-cache.wtf",
    "macros-cache.txt",
    "AddOns.txt",
    "layout-local.txt",
    "chat-cache.txt",
)
# More per-account and per-character caches, found on the Forever beta by the
# M10-03 capture. `.old` twins (the previous write) are never captured.
ACCOUNT_CACHE_FILES = (
    "character-list-order.txt",
    "chat-frontend-cache.txt",
    "flagged-cache-account.txt",
    "tts-cache-account.txt",
)
CHARACTER_CACHE_FILES = (
    "click-bindings-cache.txt",
    "flagged-cache-character.txt",
    "tts-cache-character.txt",
    "edit-mode-cache-character.txt",
)

# SavedVariables the automatic selection never picks (M16-44, security:F8):
# addons that keep chat history, mail, roleplay profiles, or notes a player
# typed about other people. Their files are other people's words and names,
# which no identifier pattern finds. Such a file is captured only when `--sv`
# names it AND `--confirm-free-text` names it again. The whole file name is
# folded (NFKC, then case) and held back if it CONTAINS a listed name (so
# `Elephant - Copy.lua`, `Elephant.lua.old` and a fullwidth spelling are
# caught) or one of FREE_TEXT_SV_WORDS (so a module or an unlisted addon,
# `Prat-3.0`, `DataStore_Mail`, `MyGuildNotes`, is caught without an entry),
# or if one of its camel-case or punctuation-separated parts is a roleplay
# tag (FREE_TEXT_SV_RP_RE: `TotalRP3`, `XRP`; a bare `rp` substring would
# hold `WarpDeplete` and `Sharpie`). Holding back a harmless file costs one
# candidate; picking a chat log leaks private conversations into a public
# repository's history, so every rule here leans toward holding back.
FREE_TEXT_SV_ADDONS = (
    # chat history and whispers (ElvUI keeps `ChatHistoryLog` in its own file)
    "Elephant",
    "WIM",
    "Prat-3.0",
    "Chattynator",
    "Chatter",
    "Glass",
    "BasicChatMods",
    "ChatHistory",
    "ElvUI",
    "Listener",
    "BadBoy",
    # mail
    "Postal",
    "DataStore_Mail",
    "TradeSkillMaster_Mailing",
    "Altoholic",
    # roleplay profiles (other players' typed descriptions)
    "TotalRP3",
    "MyRolePlay",
    "XRP",
    # notes about players, rosters, and raid notes naming them
    "MRT",
    "ExRT",
    "AngryAssignments",
    "GlobalIgnoreList",
    "FriendGroups",
    "Guild_Roster_Manager",
    "Spy",
)
FREE_TEXT_SV_WORDS = (
    "chat",
    "mail",
    "note",
    "whisper",
    "message",
    "msg",
    "friend",
    "diary",
    "guild",
    "log",
    "history",
    "roleplay",
)
# A part of the name, split at punctuation and at camel-case and digit
# boundaries, that is `rp` with an optional number (`TotalRP3` -> `RP`, `3`).
FREE_TEXT_SV_RP_RE = re.compile(r"rp", re.IGNORECASE)
_NAME_PART_RE = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")
FREE_TEXT_SV_LABEL = "chat-log, mail or notes addon (free text)"
# A string of this many words or more is flagged in the run's output as free
# text to review by hand (M16-44): it may be a note, a message or a name the
# identifier patterns cannot know. So is one with FREE_TEXT_MIN_LETTERS or
# more non-ASCII letters, since Chinese, Japanese and Korean text has no
# blanks between words. Keys are checked as well as values. A note only;
# nothing is refused.
FREE_TEXT_MIN_WORDS = 5
FREE_TEXT_MIN_LETTERS = 10
FREE_TEXT_LABEL = (
    f"free text, review by hand (string of {FREE_TEXT_MIN_WORDS}+ words "
    f"or {FREE_TEXT_MIN_LETTERS}+ non-ASCII letters)"
)
OLD_SUFFIX = ".old"
# The only combat-log file names captured, by default or with --combat-log:
# `WoWCombatLog.txt` or `WoWCombatLog-MMDDYY_HHMMSS.txt`, in this case. A
# compressed, renamed or otherwise suffixed copy is never picked.
COMBAT_LOG_NAME_RE = re.compile(r"WoWCombatLog(?:-[0-9]{6}_[0-9]{6})?\.txt")
# A crash report in a flavor's `Errors/` (M25-42): `<YYYY-MM-DD>_<HH.MM.SS>_
# Crash_<pid>.txt`, as Forever on macOS writes it (seen 2026-11-20).
# `_Error_` is the marker docs/LAB_FILE_MAP.md recorded on 2026-09-28 and is
# taken too. Captured only when `--crash` names it, never by default.
CRASH_NAME_RE = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}\.[0-9]{2}\.[0-9]{2}_(?:Crash|Error)_[0-9]+\.txt",
    re.IGNORECASE,  # kind_of sees the folded name
)
CRASH_IDENTITY_LABEL = "identity in a crash report (only its App: home folder is rewritten)"
CRASH_REWRITTEN = frozenset({"home-path"})
# The one line of a crash report whose home folder is rewritten (to
# OUTSIDE_HOME, as `--file` does): `App: <path to the client>`. A home folder
# anywhere else in a report, this machine's or another, still refuses it.
CRASH_APP_LINE_RE = re.compile(rb"^App: ([^\r\n]*)", re.MULTILINE)
# The only line shapes a crash report may hold to be captured (M25-42
# security review): the ones the two real reports hold. Any other line, a
# `User:` or `Computer:` line or a module list among them, refuses the
# report, whatever it says: no pattern here could vouch for it.
CRASH_LINE_RE = re.compile(
    rb"(?:App: [^\r\n]*|Exception: [^\r\n]*|ProcessID: [0-9]+|ThreadID: [0-9]+"
    rb"|<Exception\.IssueType> [^\r\n]*|=+|-+|)\r?"
)
CRASH_SHAPE_LABEL = "crash-report line of a shape not proven safe to publish"
# A second layer over what the shape lets through, on the scrubbed bytes:
# this machine's login and computer names as whole words, a `~name` home
# reference, and a percent-encoded home path. Counts only.
CRASH_LOGIN_LABEL = "this computer's login name in a crash report"
CRASH_HOST_LABEL = "this computer's name in a crash report"
CRASH_TILDE_LABEL = "a ~name home reference in a crash report"
_CRASH_TILDE_RE = re.compile(rb"~[A-Za-z0-9_]")
CONFIG_NAMES = frozenset({"config.wtf", "config-cache.wtf"})
# Blizzard's exported interface code is not a fixture (fixtures/README.md).
EXPORTED_ADDON_PREFIX = "blizzard_"
# Files whose text the owner did not write and that are publicly distributed
# (any `.toc`, anything under `<flavor>/Interface/AddOns/`), and edit-mode
# caches, whose layout names are length-prefixed (`6 Priest`). An identity
# match in either is not replaced: it refuses the file. In addon text a
# pseudonym would misstate the addon and, the original being public, reveal
# the name it replaced; in an edit-mode cache a pseudonym of another length
# corrupts the file.
#
# Addon names are public too: AddOns.txt lists them, a SavedVariables file is
# named after its addon, and frame, button and spell names built from them
# turn up in every file kind (`CLICK AnchorQorveyButton`, a combat log's NPC
# and spell names). So in AddOns.txt any identity match refuses; in every
# other file a match inside a longer word refuses (a whole-word match is still
# replaced), and so does a match in a SavedVariables file's own name.
#
# These refusals give a count only: an offset into public text would point at
# the name. Only the edit-mode refusal keeps its offset.
ADDON_TREE = ("interface", "addons")
THIRD_PARTY_LABEL = "identity string inside a third-party addon file"
LAYOUT_NAME_LABEL = "identity string inside a length-prefixed layout name"
ADDON_LIST_LABEL = "identity string inside an addon name"
EMBEDDED_LABEL = "identity string inside a longer word"
ADDON_FILE_NAME_LABEL = "identity string inside an addon's file name"
# A combat log is almost all public game text: creature, spell and NPC names.
# A pseudonym in `"<name>'s Spirit"` is reversed by looking the spell up. So in
# a combat log an identity match is replaced only inside the quoted unit name
# right after one of the owner's own GUIDs (GUID_NAME_RE); any other match
# refuses the file, with a count only. With no own GUIDs every match refuses.
COMBAT_LOG_TEXT_LABEL = "identity string in combat-log game text"
# With --pseudonymise-other-players (combat logs only; see OtherPlayers): a
# real name part of another player found outside every rewritten unit field,
# and another player's GUID that never stands in a GUID+name unit pair
# anywhere in the kept lines. Both give a count only.
OTHER_NAME_LABEL = "other player's name outside a unit field"
OTHER_GUID_LABEL = "other player's GUID without a unit name"
# A name part that is a format or vocabulary word (`nil`, `True`, `Default`)
# or one character long cannot be searched for without matching the log's own
# text: the log is refused rather than written unchecked. Count only.
OTHER_UNCHECKABLE_LABEL = "other player's name cannot be checked"
# Other players' chat, in any file (M16-126). A UI addon's SavedVariables can
# keep chat history: `|Hchannel:GUILD|h[Guild]|h |Hplayer:<Name-Realm>:...|h[<Name>]|h:
# <message>`. The free-text note cannot be trusted to catch it (a short line
# is not "free text"), and the message is someone else's words. So the file is
# refused, as an unmapped GUID is, and the automatic SavedVariables pick
# passes it over with this reason:
# - a player link (`|Hplayer:`, `|HplayerCommunity:`, `|HplayerGM:`) whose
#   target is not one of the owner's characters. The target is `Name` or
#   `Name-Realm` up to the first `:` or `|`; with a realm, name and realm must
#   both match one character folder (any spelling of the folder's realm), so
#   a namesake on another realm is someone else. Case and normal form are
#   ignored. An empty target, or one holding `%` (a format string in addon
#   text), names nobody;
# - any Battle.net link (`|HBNplayer:`, `|HBNplayerCommunity:`) and any
#   Battle.net name token (`|Kq12|k`): a Battle.net friend, never the
#   character captured;
# - a `|Hchannel:` link followed by anything but the owner's own player link
#   (colour codes skipped) or the end of the string or line. The client writes
#   every chat line's speaker as a player link, so a plain-text speaker (in
#   any colour, bracket, spacing, realm or colon) is not the owner's line and
#   refuses, whoever it names. A speaker that is another player's link is
#   counted once, by the first rule.
# The link types beyond `player`, `BNplayer` and `channel` (the `Community`
# and `GM` forms, the `|K` token) were named by a reviewer from memory of the
# client's interface code, not from a capture [verify]. Counts only: an
# offset would point at someone's message. `--pseudonymise-other-players`
# does not apply: it rewrites a name, and a chat line's words stay someone
# else's words whatever the name says.
PLAYER_LINK_RE = re.compile(rb"\|+H(?i:player(?:Community|GM)?):([^:|]*)")
BNET_RE = re.compile(rb"\|+H(?i:BNplayer(?:Community)?):|\|+K[a-zA-Z][0-9]+\|+k")
# M16-128: the label's `[...]` is taken whole (`\[[^\]\r\n]*\]`), so a `|h`
# inside a channel's name does not end the link early, and the closers are
# matched in either case (`|H` as well as `|h`). Each step of the label loop is
# an atomic group and every pipe run is possessive, so a line of `[a][a]...`
# or of `||||...` with no closer fails in linear time instead of trying every
# way to split it (code review of M16-128: exponential before).
# A bracket never spans another `[`, so an unclosed `[` is given up at the next
# one: many unclosed `[` on one long line stay linear.
_LINK_LABEL = rb"(?:(?>\[[^\]\[\r\n]*+\]|[^|\r\n]|\|++(?![hH])))*"
_LINK_DATA = rb"(?:(?>[^|\r\n]++|\|++(?![hH])))*"
CHANNEL_LINK_RE = re.compile(
    rb"\|+H(?i:channel):" + _LINK_DATA + rb"\|++[hH]" + _LINK_LABEL + rb"\|++[hH][ \t]*+"
    rb"(?:\|++[cC](?:[0-9A-Fa-f]{8}|n[A-Za-z0-9_]++:)[ \t]*+)*+"
)
# Any channel link opener: one CHANNEL_LINK_RE cannot read (no closer, or a
# label it cannot take whole) refuses, as a plain-text speaker does.
CHANNEL_OPEN_RE = re.compile(rb"\|+H(?i:channel):")
# The rest of a player link after its target, through its closing `|h`: the
# link data, `|h`, the label (a `[...]` taken whole, colour codes allowed
# around it) and `|h`. Closers in either case.
_LINK_REST_RE = re.compile(_LINK_DATA + rb"\|++[hH]" + _LINK_LABEL + rb"\|++[hH]")
# A speaker link's colon right after it: colour resets and spaces, then `:`.
_SPEAKER_COLON_RE = re.compile(rb"(?:[ \t]|\|++[rR])*+(?::|\xef\xbc\x9a)")
# A link followed by ` <word>:` (`|h says: ...`) is a speaker link too.
_SPEAKER_WORD_RE = re.compile(
    rb"(?:[ \t]|\|++[rR])*+[A-Za-z\x80-\xff]++(?:-[A-Za-z0-9\x80-\xff' ]*+)?"
    rb"(?:\]|\|++[rR])*+[ \t]*+(?::|\xef\xbc\x9a)"
)
# What may stand between the start of a line and a link that starts it: indent,
# a table key, a quote, colour codes, a chat timestamp (`[12:30]`, coloured or not).
_LINE_LEAD_RE = re.compile(
    rb"[ \t{,]*+(?:\[[^\]\r\n]*+\][ \t]*+=[ \t]*+)?[\"']?(?:\|++[cC][0-9A-Fa-f]{8})*+"
    rb"(?:(?:\|++[cC][0-9A-Fa-f]{8})?\[[0-9:. ]++\](?:\|++[rR])?[ \t]*+)?"
    rb"(?:\|++[cC][0-9A-Fa-f]{8})*+"
)
# M16-128: after the owner's own speaker link (one right after a channel link,
# one followed by its colon or by ` <word>:`, or one that starts its line),
# another `Name:` on the same line is someone else's line: a letter (any
# script), an optional `-Realm` (letters, digits, spaces, apostrophes), an
# optional closing bracket or colour reset, optional spaces, then an ASCII or
# full-width colon. Stricter than a name check, as the plain-text speaker rule
# is: the owner's own message holding `word:` (or `says:`) refuses too.
_SECOND_SPEAKER_RE = re.compile(
    rb"[A-Za-z\x80-\xff](?:-[A-Za-z0-9\x80-\xff' ]*+)?(?:\]|\|++[rR])*+[ \t]*+(?::|\xef\xbc\x9a)"
)
_LINE_END_RE = re.compile(rb"[\r\n]|\Z")
# What may follow a channel link when it has no speaker (a channel list, or a
# "joined channel" line ending in the link): the end, a quote, a bracket or a
# line break.
_NO_SPEAKER = frozenset(b"\"']\r\n")
OTHER_CHAT_LABEL = "another player's name or chat line"
BNET_LINK_LABEL = "Battle.net friend link or name"
# A packed bitfield CVar (`closedInfoFrames "@@R@@@@@P@@B@@@@@@APH"`): the
# client writes six bits per byte as `@` (0x40) plus the bits, so the value
# is bytes 0x40..0x7F, and a single `@` between two letters looks like `x@y`
# to EMAIL_RE (M16-126: a launch-client `config-cache.wtf` was refused for
# it). The launch client's value also holds a raw C0 control byte (0x02;
# CVar values may carry them), so C0 bytes are packed bytes too, except the
# line breaks, which end the SET line. An email match is not counted when it
# lies in the quoted value of a `SET` line of a config file, that value is
# made only of packed bytes and holds `@@` (an address holds one `@`), and
# the match touches another `@` on either side. A dotted domain, digits, `-`
# or `+` are outside the packed bytes, so such an address still refuses; so
# does one with no `@@` in its value or standing apart from the `@` runs.
# Known gap, accepted because the real value has this shape: an address of
# letters only with no dot, or with a control byte where its dot would be
# (`"@@@john@gmail\x01com@@"`), glued to the `@` runs of an otherwise
# packed value, is not refused. Chosen over blanking `closedInfoFrames` by
# default: blanking hides a non-identity value from the corpus, and only that
# one CVar, where this covers every packed CVar.
_PACKED_BYTE = rb"[\x00-\x09\x0b\x0c\x0e-\x1f\x40-\x7f]"
PACKED_VALUE_RE = re.compile(
    _LINE_START + rb'SET[ \t]+[A-Za-z0-9_.]+[ \t]+"((?=%s*@@)%s*)"' % (_PACKED_BYTE, _PACKED_BYTE),
    re.IGNORECASE,
)
# Invented GUIDs for other players: a server id no real GUID of the owner's
# pseudonyms uses (theirs are Player-9999-...), numbered in order of first
# appearance, so nothing about the real value survives.
OTHER_GUID_FORMAT = b"Player-9998-%08X"
# Combat log, always (see UnitGuids): every token shaped like a GUID, that is a
# letter run, `-`, a digit run, `-` and whatever GUID characters follow. The
# letter run is maximal to the left (nothing but a letter may not stand before
# it), and the tail takes `_` too, so a glued suffix makes the token
# unclassifiable instead of being cut off and kept.
GUID_LIKE_RE = re.compile(rb"(?<![A-Za-z])[A-Za-z]+-[0-9]+-[0-9A-Za-z_\-]*")
# A non-player unit GUID: `<Type>-0-<serverID>-<instanceID>-<zoneUID>-<ID>-<spawnUID>`
# (Creature, Pet, Vehicle, GameObject, Vignette and any other type of this
# shape). Matched against a whole GUID_LIKE_RE token. The spawnUID is upper-case
# hex; any other spelling of the shape is unclassifiable.
UNIT_GUID_RE = re.compile(rb"([A-Za-z]+)-0-([0-9]+)-([0-9]+)-([0-9]+)-([0-9]+)-([0-9A-F]+)")
# Types whose GUIDs are identity, not location: never rewritten as a unit.
# Player GUIDs have their own rules; the other three families refuse the file.
IDENTITY_GUID_TYPES = frozenset({b"player", b"bnetaccount", b"guild", b"clubfinder"})
# Refuse-only: a GUID body without a (well-formed) type, or with lookalike
# dashes (U+2010 to U+2015, U+2212, U+FE63, U+FF0D in UTF-8): five or more
# dash-separated digit groups ending in six or more hex digits. Counted as
# unclassifiable unless it lies inside a GUID_LIKE_RE token (already handled).
_ANY_DASH = rb"(?:-|\xe2\x80[\x90-\x95]|\xe2\x88\x92|\xef\xb9\xa3|\xef\xbc\x8d)"
BROKEN_GUID_RE = re.compile(
    rb"(?<![0-9])[0-9]+(?:%s[0-9]+){4,}%s[0-9A-Fa-f]{6,}" % (_ANY_DASH, _ANY_DASH)
)
# What may stand right before a unit GUID's type: a field boundary in a log line.
_GUID_BEFORE = frozenset(b',"([{ \t\r\n=')
UNIT_GUID_UNCLASSIFIED_LABEL = "GUID-like token the tool cannot classify"
# An owner's identity string found only once the text is folded (see
# Identity._folded_hits). Count only.
FOLDED_SURVIVOR_LABEL = "surviving identity string (folded or separated spelling)"


Span = tuple[int, int]
_LINE_TEXT_RE = re.compile(rb"[^\r\n]+")


def _fold(word: str) -> str:
    """Comparison key blind to case and normal form. On str: bytes fold ASCII only."""
    return unicodedata.normalize("NFC", word).casefold()


class CaptureError(Exception):
    """A problem with the arguments or the install that stops the whole run."""


# ─── identity map ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Token:
    """One byte string to replace, and how it must be delimited to count."""

    text: bytes
    replacement: bytes
    mode: str  # "substring" | "word" | "number"


@dataclass(frozen=True)
class Edit:
    """One targeted replacement, in offsets of the original bytes."""

    offset: int
    old: bytes
    new: bytes
    # "cvar" | "guid" | "other-guid" | "unit-guid" | "timestamp" | "geoip" | "acct"
    # | "other-name" | "identity"
    reason: str
    embedded: bool = False  # a word character touched it: review by eye

    @property
    def end(self) -> int:
        return self.offset + len(self.old)


@dataclass(frozen=True)
class ScrubResult:
    data: bytes
    edits: tuple[Edit, ...]
    problems: tuple[str, ...]  # non-empty means refuse
    notes: tuple[str, ...] = ()  # non-fatal, for the owner's eye

    def count(self, reason: str) -> int:
        return sum(1 for e in self.edits if e.reason == reason)

    @property
    def embedded(self) -> int:
        return sum(1 for e in self.edits if e.embedded)


def _letters(index: int) -> str:
    """0 -> a, 25 -> z, 26 -> ba: an unbounded, letters-only suffix."""
    out = ""
    n = index + 1
    while n:
        n, rem = divmod(n - 1, 26)
        out = chr(ord("a") + rem) + out
    return out


def _end_assertion(text: bytes, mode: str) -> bytes:
    if mode == "substring":
        return b""
    boundary = _WORD + (rb"." if mode == "number" else b"")
    return b"(?<![" + boundary + b"]" + re.escape(text) + b")(?![" + boundary + b"])"


def _trie_regex(tokens: dict[bytes, str]) -> re.Pattern[bytes] | None:
    """One pattern for many literals: shared prefixes, longest match first.

    A flat alternation of several hundred names is tried branch by branch at
    every byte of an 8 MiB file. A prefix tree lets the engine reject a
    position on its first byte, and puts each token's delimiter rule at the
    point where that token ends.
    """
    if not tokens:
        return None
    root = _TrieNode()
    for text, mode in tokens.items():
        node = root
        for byte in text:
            node = node.next.setdefault(byte, _TrieNode())
        node.end = _end_assertion(text, mode)

    def emit(node: _TrieNode) -> bytes:
        branches = [re.escape(bytes([key])) + emit(node.next[key]) for key in sorted(node.next)]
        if node.end is not None:
            branches.append(node.end)  # last, so a longer token is tried first
        return branches[0] if len(branches) == 1 else b"(?:" + b"|".join(branches) + b")"

    return re.compile(emit(root))


@dataclass
class _TrieNode:
    next: dict[int, _TrieNode] = field(default_factory=dict)
    end: bytes | None = None  # the delimiter rule of the token that ends here


PLAIN_TRANSFORMS: tuple[Callable[[str], str], ...] = (lambda text: text,)


def _shaped(real: str, stem: str, index: int) -> str:
    """A pseudonym that keeps the real name's separators. Always ASCII.

    This reveals the run of spaces, hyphens and apostrophes in the real name
    (so: its word count). Nothing else. A non-ASCII name gets an ASCII
    pseudonym on purpose: the detectors work on bytes, where case folding is
    ASCII-only, so a pseudonym must never need non-ASCII folding to be
    recognised. The corpus gets its non-ASCII coverage from the "non-ASCII
    strings" SavedVariables pick, whose note is recomputed after the scrub.
    """
    real = _nfc(real)
    upper = real.isupper()
    out: list[str] = []
    words = 0
    for position, run in enumerate(re.split(r"([ \-']+)", real)):
        if position % 2:
            out.append(run)
        elif run:
            word = stem + _letters(index) if words == 0 else "Part" + _letters(words)
            out.append(word.upper() if upper else word)
            words += 1
    return "".join(out)


class Identity:
    """Real identity strings, their pseudonyms, and the scrub built from them.

    Pseudonyms are assigned in sorted order of the real names over the whole
    install, so one run maps a name the same way in every file and every path,
    and a dry run followed by a real run agrees with itself.

    Since M13-49 (ADR-0019 amendment, 2026-10-17) `discover_identity` passes
    only accounts, `--extra-name` strings, own GUIDs and group folders. The
    `realms`, `characters`, `realm_aliases` and `loose` inputs are unused by
    discovery and kept for the unit tests that grade the engine through them.
    """

    def __init__(
        self,
        *,
        accounts: Iterable[str] = (),
        realms: Iterable[str] = (),
        characters: Iterable[str] = (),
        extras: Iterable[str] = (),
        guids: Iterable[bytes] = (),
        cvars: Iterable[str] = IDENTITY_CVARS,
        show_names: bool = False,
        realm_aliases: Iterable[str] = (),
        loose: Iterable[str] = (),
        groups: Iterable[str] = (),
        account_names: Iterable[str] = (),
        own_characters: Iterable[str | tuple[str, str | None]] = (),
    ) -> None:
        """`realm_aliases`: other spellings of a realm in `realms` (a grouped
        folder's casing), given that realm's pseudonym. `loose`: second names of
        `<First>-<Second>` folders, hunted with a space, apostrophe or hyphen
        between any two letters. `groups`: digits-only group folders, given
        path-only numeric pseudonyms. `account_names`: `accountName` CVar values
        (M13-55), scrubbed as account folders are; numbered after the folders,
        so adding one never renumbers a folder's pseudonym. One that is a
        folder's name or another value in another casing is an alias of it:
        same pseudonym, counted once.
        `own_characters`: the owner's character folders, as (name, realm
        folder), or (name, None) or a bare name when the realm is unknown (a
        `<First>-<Second>` folder). Not scrubbed (they are public); a player
        link to one of them is the owner's own (M16-126): `Name-Realm` needs
        the realm to match when it is known. `characters` and their
        pseudonyms count as known on any realm.
        """
        self.names: dict[str, str] = {}
        self._show_names = show_names
        self._tokens: dict[bytes, Token] = {}
        self._survivors: dict[bytes, str] = {}  # ASCII-lowered long form -> mode
        self._short_survivors: dict[bytes, str] = {}  # ASCII-lowered short form -> "substring"
        self.counts: Counter[str] = Counter()
        self._fold_sources: list[str] = []  # real spellings for the folded hunt (_folded_hits)
        self._loose_names = {_nfc(name) for name in loose}

        ordered_realms = self._ordered(realms)
        for i, realm in enumerate(ordered_realms):
            self._add_name(realm, _shaped(realm, "Labrealm", i), "realm")
        for alias in self._ordered(realm_aliases):
            self._add_alias(alias, ordered_realms)
        self.groups: dict[str, str] = {
            group: str(i + 1)
            for i, group in enumerate(sorted(set(groups), key=lambda g: (int(g), g)))
        }
        spelled = [p for p in map(_loose_pattern, self._ordered(loose)) if p is not None]
        self._loose = re.compile(b"|".join(spelled), re.IGNORECASE) if spelled else None
        anywhere: set[str] = set()  # own names whose realm is unknown
        pairs: set[tuple[str, str]] = set()  # (name, realm form), folded
        for own in own_characters:
            own_name, own_realm = (own, None) if isinstance(own, str) else own
            if own_realm is None:
                anywhere.add(_fold(own_name))
            else:
                folded = _fold(own_name)
                pairs.update((folded, _fold(form)) for form in _realm_forms(own_realm))
        for i, character in enumerate(self._ordered(characters)):
            self._add_name(character, _shaped(character, "Labchar", i), "character")
            anywhere.update((_fold(character), _fold(self.names[character])))
        self._own_anywhere = frozenset(anywhere)
        self._own_pairs = frozenset(pairs)
        self._own_names = self._own_anywhere | {own_name for own_name, _ in pairs}
        for i, extra in enumerate(self._ordered(extras)):
            self._add_name(extra, _shaped(extra, "Labname", i), "extra name")
        ordered_accounts = self._ordered(accounts)
        for i, account in enumerate(ordered_accounts):
            self._add_account(account, i)
        # One account per casefold: a value that is a folder's name, or an earlier
        # value, in another casing is that account's, and its own spelling is
        # registered with that account's pseudonym.
        first_spelling = {account.casefold(): account for account in ordered_accounts}
        index = len(ordered_accounts)
        for name in self._ordered(account_names):
            self._check_account_value(name)
            first = first_spelling.setdefault(name.casefold(), name)
            if first != name:
                self._add_account_alias(name, first)
            elif name not in self.names:
                self._add_account(name, index)
                index += 1

        # Some older review probes pass `str` GUIDs; take them as their ASCII bytes.
        canonical = sorted({_guid_bytes(guid).upper() for guid in guids})
        self.guids: dict[bytes, bytes] = {
            guid: b"Player-9999-%08X" % (i + 1) for i, guid in enumerate(canonical)
        }
        self._pseudo_guids = frozenset(self.guids.values())
        self._own_guid = _own_guid_pattern(self.guids)
        # Hardening (security review of M16-128): each own GUID's hex part on
        # its own, in any case, anywhere, so an unpadded realm id, a split
        # field, an odd separator, a Unicode dash or percent-encoding around it
        # still loses it. Maps to the pseudonym's hex part.
        self._own_low: dict[bytes, bytes] = {}
        for key, pseudonym in self.guids.items():
            low = key.rpartition(b"-")[2]
            if len(low) >= OWN_GUID_LOW_MIN:
                self._own_low.setdefault(low, pseudonym.rpartition(b"-")[2])
        self._own_low_re = _alternation(self._own_low)

        self.cvars = tuple(dict.fromkeys(cvars))
        names = b"|".join(re.escape(c.encode()) for c in self.cvars)
        self._cvar_value = re.compile(
            _LINE_START + rb'SET[ \t]+(?:%s)[ \t]+"([^"\r\n]*)"' % names, re.IGNORECASE
        )
        # Anchor-free: wherever `SET <identity cvar>` stands, it must be blank.
        self._cvar_unblanked = re.compile(
            rb'SET[ \t]+(?:%s)(?![A-Za-z0-9_])(?![ \t]+""[ \t]*(?:[\r\n]|\Z))' % names,
            re.IGNORECASE,
        )

        self._identity = _trie_regex({t.text: t.mode for t in self._tokens.values()})
        self._survivor = _trie_regex(self._survivors)
        self._short_survivor = _trie_regex(self._short_survivors)
        self._folded_long, self._folded_short = self._folded_forms()

    @staticmethod
    def _ordered(names: Iterable[str]) -> list[str]:
        return sorted({_nfc(n) for n in names}, key=lambda n: (n.casefold(), n))

    def _check(self, real: str, category: str) -> None:
        shown = repr(real) if self._show_names else f"a {category} name ({len(real)} characters)"
        if len(real) < 2:
            raise CaptureError(f"{shown} is too short to replace safely")
        if real.casefold() in RESERVED_WORDS:
            raise CaptureError(f"{shown} is a format keyword; replacing it would corrupt files")
        if category in ("realm", "character") and not any(c.isalpha() for c in real):
            # Replaced as a substring, a name like "70" rewrites 170, -270.0 and 1703.
            raise CaptureError(
                f"{shown} has no letters, so it cannot be told apart from an ordinary number; "
                "nothing is captured"
            )
        if category == "extra name" and real.casefold() in CLIENT_VOCABULARY:
            value = repr(real) if self._show_names else f"a value ({len(real)} characters)"
            raise CaptureError(
                f"--extra-name: {value} is a word the client writes itself (a chat type or "
                "channel token); replacing it would corrupt files"
            )

    def _token(self, text: str, replacement: str, mode: str) -> None:
        raw = text.encode("utf-8")
        if len(text) >= 2:
            self._tokens.setdefault(raw, Token(raw, replacement.encode("utf-8"), mode))

    def _survivor_form(self, text: str, mode: str | None = None) -> None:
        if len(text) < 2:
            return
        lowered = text.encode("utf-8").lower()
        if mode is None and len(text) < EMBEDDED_MIN_CHARS:
            # Found anywhere; whether a hit refuses depends on what it touches.
            self._short_survivors[lowered] = "substring"
        elif self._survivors.get(lowered) != "substring":
            self._survivors[lowered] = mode or "substring"

    def _add_name(self, real: str, pseudonym: str, category: str) -> None:
        if real in self.names:
            return  # e.g. a character named like a realm: the first category wins
        self._check(real, category)
        self.names[real] = pseudonym
        self.counts[category] += 1
        self._fold_sources.append(real)
        transforms = REALM_TRANSFORMS if category == "realm" else PLAIN_TRANSFORMS
        pairs: list[tuple[str, str]] = []
        for transform in transforms:
            for normal in ("NFC", "NFD"):  # a folder listed in NFD, contents written in NFC
                pair = (
                    unicodedata.normalize(normal, transform(real)),
                    unicodedata.normalize(normal, transform(pseudonym)),
                )
                if pair not in pairs:
                    pairs.append(pair)
        self._register(pairs, category)

    def _add_alias(self, alias: str, realms: Sequence[str]) -> None:
        """Another spelling of a known realm, folded case-insensitively: same pseudonym.

        A grouped folder `Vex-Stormrage` next to a twin `Storm Rage/Vex/`
        spells the realm's no-space form in another casing; it is replaced
        with that form's pseudonym, so the path is scrubbed, not refused.
        """
        wanted = _fold(alias)
        self._fold_sources.append(alias)
        for real in realms:
            for transform in REALM_TRANSFORMS:
                if _fold(transform(real)) == wanted:
                    replacement = transform(self.names[real])
                    pairs = [
                        (unicodedata.normalize(n, alias), unicodedata.normalize(n, replacement))
                        for n in ("NFC", "NFD")
                    ]
                    self._register(pairs, "realm")
                    return

    def _folded_forms(self) -> tuple[tuple[str, ...], re.Pattern[str] | None]:
        """(long letter runs, short-name pattern) for `_folded_hits`.

        Each real spelling is folded by `_hunt_fold` and its separators dropped.
        One of EMBEDDED_MIN_CHARS or more letters is hunted as that letter run
        in a copy of the text with every separator dropped: found anywhere, with
        any separators between its letters. A shorter one is hunted as a whole
        word, exactly as folded; a loose second name also with separators
        between its letters. Numbered accounts (`digits#digits`) are left to
        their byte-level number rules.
        """
        long_forms: set[str] = set()
        short: list[str] = []
        for real in self._fold_sources:
            folded = _hunt_fold(real)
            letters = _LOOSE_DROPPED.sub("", folded)
            if len(letters) < 2 or not any(c.isalpha() for c in letters):
                continue
            if len(letters) >= EMBEDDED_MIN_CHARS:
                long_forms.add(letters)
                continue
            if real in self._loose_names:
                body = _HUNT_SEPARATOR.join(re.escape(c) for c in letters)
            else:
                body = re.escape(folded)
            short.append(rf"{_SHORT_BEFORE}(?:{body}){_SHORT_AFTER}")
        pattern = re.compile("|".join(sorted(set(short), key=lambda b: (-len(b), b))))
        return tuple(sorted(long_forms)), pattern if short else None

    def _folded_hits(self, scrubbed: bytes, masked_spans: Iterable[Span]) -> int:
        """Real identity strings left in `scrubbed` in a spelling the byte-level
        checks do not see: full-width or other compatibility letters, accents
        added or dropped, format characters (zero-width space, soft hyphen)
        inside, tabs, NBSPs, lookalike dashes or apostrophes, the other
        separators listed at `_HUNT_SEPARATOR_CHARS`, or doubled separators.
        Detect and refuse only: nothing is rewritten from this.

        `masked_spans` (pseudonyms this scrub wrote, client TOC keys) are
        blanked first. A pure-ASCII text is only lower-cased (its fold); the
        short names are then left to the byte-level checks, which see every
        ASCII spelling of them already.
        """
        if not self._folded_long and self._folded_short is None:
            return 0
        masked = bytearray(scrubbed)
        for start, end in masked_spans:
            masked[start:end] = bytes(end - start)  # NUL: no name contains it
        raw = bytes(masked)
        ascii_only = raw.isascii()
        text = (
            raw.decode("ascii").lower()
            if ascii_only
            else _hunt_fold(raw.decode("utf-8", "replace"))
        )
        joined = _LOOSE_DROPPED.sub("", text)
        hits = sum(joined.count(form) for form in self._folded_long)
        if self._folded_short is not None and not ascii_only:
            hits += sum(1 for _ in self._folded_short.finditer(text))
        return hits

    def _register(self, pairs: Sequence[tuple[str, str]], category: str) -> None:
        """Tokens and survivor forms for (real form, pseudonym form) pairs."""
        # Exact spelling first: replaced wherever it occurs, even inside a
        # longer word. Over-replacing is ugly; under-replacing is a leak.
        for form, replacement in pairs:
            self._token(form, replacement, "substring")
        # Other casings (addons lower-case keys). Short ones only as a whole
        # word, or `true`/`SET` could be hit through a name's case variant.
        for form, replacement in pairs:
            mode = "substring" if len(form) >= EMBEDDED_MIN_CHARS else "word"
            self._token(form.lower(), replacement.lower(), mode)
            self._token(form.upper(), replacement.upper(), mode)
            for cased in (form, form.lower(), form.upper(), form.title(), form.casefold()):
                self._survivor_form(cased)

    def _add_account(self, real: str, index: int) -> None:
        if real in self.names:
            return
        numbered = re.fullmatch(r"([0-9]+)#([0-9]+)", real)
        if not numbered:
            self._add_name(real, _shaped(real, "LABACCOUNT", index), "account")
            return
        number = str(90000001 + index)
        self.names[real] = f"{number}#{numbered.group(2)}"
        self.counts["account"] += 1
        self._token(real, self.names[real], "substring")
        self._survivor_form(real, "substring")
        if len(numbered.group(1)) >= 5:
            # The bare account number, but never inside a longer number.
            self._token(numbered.group(1), number, "number")
            self._survivor_form(numbered.group(1), "number")

    def _check_account_value(self, real: str) -> None:
        """Refuse an `accountName` value whose other spellings nothing hunts.

        A name of EMBEDDED_MIN_CHARS letters or more is hunted with its
        separators dropped, anywhere (`_folded_hits`); a shorter one only as a
        whole word as written. A short one with a separator in it (`Jo Al`)
        would leave `Jo-Al` and `JoAl` unhunted, so it stops the capture.
        """
        folded = _hunt_fold(real)
        letters = _LOOSE_DROPPED.sub("", folded)
        if letters != folded and len(letters) < EMBEDDED_MIN_CHARS:
            shown = (
                repr(real) if self._show_names else f"an accountName value ({len(real)} characters)"
            )
            raise CaptureError(
                f"{shown} is short and has a separator in it, so its other spellings "
                "cannot be hunted safely; nothing is captured"
            )

    def _add_account_alias(self, alias: str, real: str) -> None:
        """`alias`, another casing of the account `real`, gets `real`'s pseudonym."""
        pseudonym = self.names[real]
        self._fold_sources.append(alias)
        pairs: list[tuple[str, str]] = []
        for normal in ("NFC", "NFD"):
            pair = (unicodedata.normalize(normal, alias), unicodedata.normalize(normal, pseudonym))
            if pair not in pairs:
                pairs.append(pair)
        self._register(pairs, "account")

    # ── scrubbing ──

    @staticmethod
    def _vocabulary(data: bytes, *, config: bool, toc: bool) -> tuple[list[Span], list[Span]]:
        """(CVar-name spans, client-defined TOC key spans): never edited. See SET_NAME_RE."""
        cvar_names = sorted(m.span(1) for m in SET_NAME_RE.finditer(data)) if config else []
        toc_keys = sorted(m.span(1) for m in TOC_KEY_RE.finditer(data)) if toc else []
        return cvar_names, toc_keys

    def scrub(
        self,
        data: bytes,
        *,
        blank_cvars: bool = False,
        toc: bool = False,
        others: OtherUnits | None = None,
        unit_guids: Sequence[tuple[int, int, bytes]] = (),
        timestamps: Sequence[tuple[int, int, bytes]] = (),
        country_tags: Sequence[tuple[int, int, bytes, str]] = (),
        bare_guids: bool = False,
        honorbound: Sequence[tuple[int, int, bytes, str]] = (),
        outside: Sequence[tuple[int, int, bytes, str]] = (),
    ) -> ScrubResult:
        """Return `data` with identity replaced, plus every edit and any reason to refuse.

        `blank_cvars` marks a Config.wtf-style file and `toc` a TOC file. `others`
        carries other players' GUIDs and unit-name parts to pseudonymise (a
        combat log under --pseudonymise-other-players); they are claimed after
        the owner's GUIDs and before any identity string. `unit_guids` are a
        combat log's non-player unit GUIDs with their invented replacements
        (UnitGuids), and `timestamps` its shifted timestamps (TimeShift); both are
        claimed with the player GUIDs. `country_tags` are `.build.info`'s geoip and
        account countries replaced by placeholders (country_scan), claimed in the
        same pass. Own GUIDs are rewritten in every file, with or without their
        `Player-` prefix (OWN_GUID_LABEL). `bare_guids` marks
        `character-list-order.txt`, where any `<n>-<hex>` token left unmapped
        refuses (BARE_GUID_TOKEN_RE). `honorbound` are a
        `macros-cache.txt`'s `#HB<n>` hash values replaced by `0`s
        (honorbound_scan), claimed in the same pass. `outside` are a file
        from outside an install's link tokens, app and account ids and home
        folder (outside_scan, `--file`), claimed in a pass of their own after
        the owner's GUIDs and before the identity strings.
        """
        # Three passes over the ORIGINAL bytes, highest priority first. Matches
        # within a pass never overlap each other; a match that overlaps a
        # vocabulary span or an edit from an earlier pass is dropped.
        cvar_names, toc_keys = self._vocabulary(data, config=blank_cvars, toc=toc)
        vocabulary = sorted([*cvar_names, *toc_keys])
        edits: list[Edit] = []
        owned: list[Span] = list(vocabulary)

        def claim(start: int, end: int, new: bytes, reason: str) -> None:
            if start == end or data[start:end] == new:
                return
            if _overlaps(owned, start, end):
                return
            # `_` joins words too (`Bar_Name_Frame`): it counts as touching here.
            touching = (start > 0 and data[start - 1] in _GLUE_BYTES) or (
                end < len(data) and data[end] in _GLUE_BYTES
            )
            edits.append(
                Edit(start, data[start:end], new, reason, reason == "identity" and touching)
            )

        def close_pass() -> None:
            owned[:] = sorted([*vocabulary, *((e.offset, e.end) for e in edits)])

        if blank_cvars:
            for m in self._cvar_value.finditer(data):
                claim(m.start(1), m.end(1), b"", "cvar")
            close_pass()
        # The owner's own GUIDs first, as exact text anywhere (OWN_GUID_LABEL).
        if self._own_guid is not None:
            for m in self._own_guid.finditer(data):
                pseudonym = self.guids[_PLAYER_PREFIX + m.group(2).upper()]
                new = pseudonym if m.group(1) else pseudonym[len(_PLAYER_PREFIX) :]
                claim(m.start(), m.end(), new, "guid")
            close_pass()  # a pass of its own: GUID_RE below matches the same spans
        if self._own_low_re is not None:
            for m in self._own_low_re.finditer(data):
                claim(m.start(), m.end(), self._own_low[m.group(0).upper()], "guid")
            close_pass()
        for m in GUID_RE.finditer(data):
            key = m.group(0).upper()
            if key in self.guids:
                claim(m.start(), m.end(), self.guids[key], "guid")
            elif others is not None and key in others.guids:
                claim(m.start(), m.end(), others.guids[key], "other-guid")
        for start, end, new in unit_guids:
            claim(start, end, new, "unit-guid")
        for start, end, new in timestamps:
            claim(start, end, new, "timestamp")
        for start, end, new, reason in (*country_tags, *honorbound):
            claim(start, end, new, reason)
        close_pass()
        if outside:
            for start, end, new, reason in outside:
                claim(start, end, new, reason)
            close_pass()
        if others is not None:
            for start, end, new in others.edits:
                claim(start, end, new, "other-name")
            close_pass()
        if self._identity is not None:
            for m in self._identity.finditer(data):
                claim(m.start(), m.end(), self._tokens[m.group(0)].replacement, "identity")

        edits.sort(key=lambda e: e.offset)
        out = bytearray()
        written: list[Span] = []  # where each replacement landed, in output offsets
        cursor = 0
        for edit in edits:
            out += data[cursor : edit.offset]
            written.append((len(out), len(out) + len(edit.new)))
            out += edit.new
            cursor = edit.end
        out += data[cursor:]
        scrubbed = bytes(out)
        problems, notes = self.inspect(
            scrubbed, config=blank_cvars, toc=toc, written=written, others=others
        )

        # A short exact-case name replaced inside a longer name in another
        # casing ("Al" in "xtHrAlLx") splits it before the scan above can see
        # it. So the long forms are also hunted in the ORIGINAL bytes: every
        # hit there must lie inside one edit (it was replaced whole) or inside
        # a client-defined TOC key.
        if self._survivor is not None:
            replaced = [(e.offset, e.end) for e in edits]
            split = [
                m
                for m in self._survivor.finditer(data.lower())
                if not _inside(replaced, m.start(), m.end())
                and not _overlaps(toc_keys, m.start(), m.end())
            ]
            if split:
                problems.append(_located("identity string not replaced whole", data, split))
        # A second name known only from its folder ("QuelThalas") may be spelled
        # with a space, apostrophe or hyphen inside a file ("Quel'Thalas"). The
        # derived forms cover some of these; any other one refuses.
        if self._loose is not None:
            replaced = [(e.offset, e.end) for e in edits]
            spelled = [
                m
                for m in self._loose.finditer(data)
                if _LOOSE_SEPARATOR.search(m.group(0))
                and not _inside(replaced, m.start(), m.end())
                and not _overlaps(toc_keys, m.start(), m.end())
            ]
            if spelled:
                label = "surviving identity string (spaced or apostrophe spelling)"
                problems.append(_located(label, data, spelled))
        # The same names in the spellings the byte-level hunts cannot see (full-width,
        # accents, invisible characters, odd or doubled separators): a count only,
        # since offsets in the folded text do not line up with the bytes.
        toc_out = self._vocabulary(scrubbed, config=False, toc=toc)[1]
        folded = self._folded_hits(scrubbed, [*written, *toc_out])
        if folded:
            problems.append(f"{FOLDED_SURVIVOR_LABEL} x{folded}")
        kept = list(self._own_guid.finditer(scrubbed)) if self._own_guid is not None else []
        whole = [m.span() for m in kept]
        if self._own_low_re is not None:
            kept += [
                m
                for m in self._own_low_re.finditer(scrubbed)
                if not _overlaps(whole, m.start(), m.end())
            ]
        if kept:
            kept.sort(key=lambda m: m.start())
            problems.append(_located(OWN_GUID_LABEL, scrubbed, kept))
        if bare_guids:
            mapped = {guid[len(_PLAYER_PREFIX) :] for guid in self._pseudo_guids}
            unmapped = [
                m for m in BARE_GUID_TOKEN_RE.finditer(scrubbed) if m.group(0) not in mapped
            ]
            if unmapped:
                problems.append(_located(BARE_GUID_LABEL, scrubbed, unmapped))
        return ScrubResult(scrubbed, tuple(edits), tuple(problems), tuple(notes))

    def stray_in_combat_log(
        self, data: bytes, edits: Iterable[Edit], other_units: Iterable[Span] = ()
    ) -> int:
        """Whole-word identity edits in `data` (the ORIGINAL bytes of a combat log) that
        lie outside every own unit-name field. Glued ones are counted as embedded instead.

        `other_units`: other players' unit-name fields (--pseudonymise-other-players).
        An identity edit there is in a part the other-player rewrite leaves to the
        identity rules (anything after the character name), so it is allowed.
        """
        own_units = sorted(
            [
                *(
                    m.span(2)
                    for m in GUID_NAME_RE.finditer(data)
                    if m.group(1).upper() in self.guids
                ),
                *other_units,
            ]
        )
        return sum(
            1
            for e in edits
            if e.reason == "identity" and not e.embedded and not _inside(own_units, e.offset, e.end)
        )

    def inspect(
        self,
        scrubbed: bytes,
        *,
        config: bool = False,
        toc: bool = False,
        written: Sequence[Span] = (),
        others: OtherUnits | None = None,
    ) -> tuple[list[str], list[str]]:
        """(reasons these bytes must not be emitted, notes for the eye). Never quotes a match.

        `written` is where this scrub put its replacements, if it made any.
        `others`: other players' pseudonym GUIDs are mapped.
        """
        return self._inspect(
            scrubbed,
            config=config,
            toc=toc,
            written=written,
            pseudo_guids=others.pseudo_guids if others is not None else frozenset(),
        )

    def _other_chat(self, scrubbed: bytes) -> int:
        """Player links naming someone other than the owner's characters, and
        chat-channel lines whose speaker is not the owner's own link
        (PLAYER_LINK_RE, CHANNEL_LINK_RE)."""

        def nobody(target: bytes) -> bool:
            return not target or b"%" in target

        def own(target: bytes) -> bool:
            name, hyphen, realm = target.decode("utf-8", errors="replace").partition("-")
            if not hyphen:
                return _fold(name) in self._own_names
            return (_fold(name), _fold(realm)) in self._own_pairs or (
                _fold(name) in self._own_anywhere
            )

        def second_speaker(link: re.Match[bytes], *, after_channel: bool) -> bool:
            """Another `Name:` later on the line of the owner's own speaker link."""
            rest = _LINK_REST_RE.match(scrubbed, link.end())
            if rest is None:
                return False
            at = rest.end()
            # CR searched back only as far as the last LF: linear on LF-only files.
            lf = scrubbed.rfind(b"\n", 0, link.start())
            line_start = max(lf, scrubbed.rfind(b"\r", lf + 1, link.start())) + 1
            speaker = (
                after_channel
                or _LINE_LEAD_RE.fullmatch(scrubbed, line_start, link.start()) is not None
                or _SPEAKER_WORD_RE.match(scrubbed, at) is not None
            )
            colon = _SPEAKER_COLON_RE.match(scrubbed, at)
            if colon is None and not speaker:
                return False  # not a speaker: a link inside some other text
            if colon is not None:
                at = colon.end()
            end = _LINE_END_RE.search(scrubbed, at)
            stop = end.start() if end is not None else len(scrubbed)
            return _SECOND_SPEAKER_RE.search(scrubbed, at, stop) is not None

        linked = 0
        owned: dict[int, re.Match[bytes]] = {}  # own speaker links, by offset
        for m in PLAYER_LINK_RE.finditer(scrubbed):
            if nobody(m.group(1)):
                continue
            if own(m.group(1)):
                owned[m.start()] = m
            else:
                linked += 1
        spoken = 0
        after_channel: set[int] = set()
        channels: list[Span] = []
        for m in CHANNEL_LINK_RE.finditer(scrubbed):
            channels.append(m.span())
            at = m.end()
            if at == len(scrubbed) or scrubbed[at] in _NO_SPEAKER:
                continue  # no speaker: a channel list or a "joined" line
            link = PLAYER_LINK_RE.match(scrubbed, at)
            if link is not None and not nobody(link.group(1)):
                after_channel.add(link.start())
                continue  # a player link: own (checked below), or counted above
            spoken += 1
        # A channel link the pattern cannot read is not trusted to have no speaker.
        spoken += sum(
            1
            for m in CHANNEL_OPEN_RE.finditer(scrubbed)
            if not _inside(channels, m.start(), m.end())
        )
        for start, link in owned.items():
            if second_speaker(link, after_channel=start in after_channel):
                spoken += 1
        return linked + spoken

    def _inspect(
        self,
        scrubbed: bytes,
        *,
        config: bool,
        toc: bool,
        written: Sequence[Span],
        pseudo_guids: frozenset[bytes],
    ) -> tuple[list[str], list[str]]:
        problems: list[str] = []
        notes: list[str] = []
        cvar_names, toc_keys = self._vocabulary(scrubbed, config=config, toc=toc)
        pseudonyms = sorted(written)

        def report(into: list[str], label: str, matches: Iterable[re.Match[bytes]]) -> None:
            hits = list(matches)
            if hits:
                into.append(_located(label, scrubbed, hits))

        def outside(
            spans: list[Span], matches: Iterable[re.Match[bytes]]
        ) -> Iterator[re.Match[bytes]]:
            return (m for m in matches if not _overlaps(spans, m.start(), m.end()))

        packed = [m.span(1) for m in PACKED_VALUE_RE.finditer(scrubbed)] if config else []

        def address(m: re.Match[bytes]) -> bool:
            """Not a bitfield's `x@y` (see PACKED_VALUE_RE)."""
            start, end = m.span()
            glued = scrubbed[start - 1 : start] == b"@" or scrubbed[end : end + 1] == b"@"
            return not (glued and _inside(packed, start, end))

        report(problems, "email address", filter(address, EMAIL_RE.finditer(scrubbed)))
        report(problems, "home path", HOME_RE.finditer(scrubbed))
        chat = self._other_chat(scrubbed)
        if chat:
            problems.append(f"{OTHER_CHAT_LABEL} x{chat}")
        bnet = len(BNET_RE.findall(scrubbed))
        if bnet:
            problems.append(f"{BNET_LINK_LABEL} x{bnet}")
        report(problems, "BattleTag", BATTLETAG_RE.finditer(scrubbed))
        report(
            problems,
            "unmapped player GUID",
            (
                m
                for m in GUID_RE.finditer(scrubbed)
                if m.group(0) not in self._pseudo_guids and m.group(0) not in pseudo_guids
            ),
        )
        report(problems, "account GUID", ACCOUNT_GUID_RE.finditer(scrubbed))
        report(problems, "guild GUID", GUILD_GUID_RE.finditer(scrubbed))
        report(problems, "community GUID", CLUB_GUID_RE.finditer(scrubbed))
        report(problems, "unblanked identity CVar", self._cvar_unblanked.finditer(scrubbed))

        lowered = scrubbed.lower()  # folds ASCII only and keeps every offset
        if self._identity is not None:
            # Exact spellings. Exempt in both vocabulary spans: a CVar called
            # AlwaysCompareItems is not a character called Al. The scans below
            # still look inside CVar names.
            report(
                problems,
                "surviving identity string",
                outside(sorted([*cvar_names, *toc_keys]), self._identity.finditer(scrubbed)),
            )
        long_hits: list[Span] = []
        if self._survivor is not None:
            found = list(outside(toc_keys, self._survivor.finditer(lowered)))
            long_hits = [m.span() for m in found]
            report(problems, "surviving identity string (other casing or embedded)", found)
        if self._short_survivor is not None:
            # Names under EMBEDDED_MIN_CHARS characters, in any casing, anywhere.
            # Inside a pseudonym they are the pseudonym's own letters. As a whole
            # word, or glued to a pseudonym or to another identity hit, they
            # refuse. Anywhere else ("mara" in "marathon") they are counted.
            masked = bytearray(lowered)
            for start, end in pseudonyms:
                masked[start:end] = bytes(end - start)  # NUL: no name contains it
            hits = self._short_survivor.finditer(bytes(masked))
            short = list(outside(toc_keys, hits) if toc_keys else hits)
            # A file can hold a million loose hits of a two-letter name, so
            # "touches" is two set lookups, not a search.
            starts = {s for s, _ in pseudonyms} | {s for s, _ in long_hits}
            ends = {e for _, e in pseudonyms} | {e for _, e in long_hits}
            starts.update(m.start() for m in short)
            ends.update(m.end() for m in short)
            size = len(scrubbed)
            glued: list[re.Match[bytes]] = []
            loose: list[re.Match[bytes]] = []
            for m in short:
                begin, stop = m.span()
                whole_word = (begin == 0 or scrubbed[begin - 1] not in _WORD_BYTES) and (
                    stop == size or scrubbed[stop] not in _WORD_BYTES
                )
                (glued if whole_word or begin in ends or stop in starts else loose).append(m)
            report(problems, "surviving short identity string (whole word or glued)", glued)
            report(notes, "short identity string inside a longer word", loose)

        # The own-realm partner checks and the Name-Realm look note were retired
        # with M13-49: character and realm names are public (ADR-0019 amendment,
        # 2026-10-17), so who stands next to a realm is nothing to refuse or flag.
        report(
            notes, "whisper/invite/target macro line or @Name", SOCIAL_MACRO_RE.finditer(scrubbed)
        )
        return problems, notes

    def scrub_path(self, rel: PurePosixPath) -> tuple[PurePosixPath, list[str]]:
        """Pseudonymise each path component; report anything that must not be a path."""
        parts: list[str] = []
        problems: list[str] = []
        grouped = len(rel.parts) > 4 and [p.casefold() for p in rel.parts[1:3]] == [
            "wtf",
            "account",
        ]
        for position, part in enumerate(rel.parts):
            if grouped and position == 4 and is_group(part):
                # `<flavor>/WTF/Account/<account>/<digits>`: maybe a realm id, so
                # never kept, but never a content token either.
                if part not in self.groups:
                    problems.append("unsafe path component after scrubbing")
                parts.append(self.groups.get(part, part))
                continue
            result = self.scrub(part.encode("utf-8"))
            text = result.data.decode("utf-8", errors="replace")
            if text in {"", ".", ".."} or "/" in text or "\\" in text:
                problems.append("unsafe path component after scrubbing")
            problems.extend(f"in path: {p}" for p in result.problems)
            parts.append(text)
        return PurePosixPath(*parts), problems


_BOM = b"\xef\xbb\xbf"
# What a second name may carry between two letters: space, apostrophe, hyphen,
# tab, backtick, underscore, line breaks (LF, CR), VT, FF, NBSP, zero-width
# space (U+00A0 and U+200B in UTF-8), `\\'`, and the lookalikes the client does not write (U+2212 minus, U+2043 hyphen
# bullet, U+30FC katakana prolonged sound mark, U+2032 prime: defence in
# depth, M10-02 follow-up 6). Detection only: a hit refuses the file, nothing
# is rewritten.
_LOOSE_MULTIBYTE = rb"\xc2\xa0|\xe2\x80[\x8b\xb2]|\xe2\x88\x92|\xe2\x81\x83|\xe3\x83\xbc"
_LOOSE_SEPARATOR = re.compile(rb"[ '\-\\\t`_\n\r\x0b\x0c]|" + _LOOSE_MULTIBYTE)
_LOOSE_BETWEEN = rb"(?:[ '\-\t`_\n\r\x0b\x0c]|\\'|" + _LOOSE_MULTIBYTE + rb")*"


def _loose_pattern(part: str) -> bytes | None:
    """The letters of a second name, with any run of separators (`_LOOSE_BETWEEN`: a
    doubled one counts as one) between any two. A short part (under
    EMBEDDED_MIN_CHARS letters) only as a whole word."""
    chars = [c for c in _nfc(part) if c not in " '-"]
    if len(chars) < 2:
        return None
    body = _LOOSE_BETWEEN.join(re.escape(c.encode("utf-8")) for c in chars)
    if len(chars) < EMBEDDED_MIN_CHARS:
        body = rb"(?<![%s])(?:%s)(?![%s])" % (_WORD, body, _WORD)
    return body


def _overlaps(spans: list[Span], start: int, end: int) -> bool:
    """Does [start, end) intersect any of these sorted, disjoint spans?"""
    at = bisect.bisect_right(spans, (start, sys.maxsize))
    if at and spans[at - 1][1] > start:
        return True
    return at < len(spans) and spans[at][0] < end


def _inside(spans: list[Span], start: int, end: int) -> bool:
    """Does one of these sorted, disjoint spans contain all of [start, end)?"""
    at = bisect.bisect_right(spans, (start, sys.maxsize))
    return bool(at) and spans[at - 1][0] <= start and end <= spans[at - 1][1]


def _located(label: str, data: bytes, hits: Sequence[re.Match[bytes]]) -> str:
    """`<label> x<count> (first at byte, line)`. Never the matched text."""
    return _located_at(label, data, [m.start() for m in hits])


def _located_at(label: str, data: bytes, offsets: Sequence[int]) -> str:
    """`_located` for hits known by their offsets in `data`."""
    first = offsets[0]
    line = data.count(b"\n", 0, first) + data.count(b"\r", 0, first) + 1
    line -= data.count(b"\r\n", 0, first)
    return f"{label} x{len(offsets)} (first at byte {first}, line {line})"


# ─── other players in a combat log (opt-in) ──────────────────────────────────


@dataclass(frozen=True)
class OtherUnits:
    """Other players in one combat log, and what replaces them. Holds real bytes: never print."""

    guids: dict[bytes, bytes]  # upper-cased real GUID -> invented GUID
    edits: tuple[tuple[int, int, bytes], ...]  # (start, end, pseudonym) in the original bytes
    fields: tuple[Span, ...]  # every other player's quoted unit-name field
    hunted: tuple[str, ...]  # real name parts that must not appear anywhere else
    unpaired: int  # other players' GUIDs never seen in a GUID+name unit pair

    @property
    def pseudo_guids(self) -> frozenset[bytes]:
        return frozenset(self.guids.values())

    def leaks(self, result: ScrubResult) -> tuple[int, int]:
        """(hits, parts that cannot be checked) for the hunted real name parts.

        Each hunted string is split on blanks, zero-width spaces and `-`. A part made only of
        digits is no name and is skipped. A part of one character, or one that
        is a word the format or the tool's vocabulary uses (`nil`, `player`,
        `true`, `neutral`, `default`, a region...), cannot be told apart from
        the log's own text, so it is counted as uncheckable (the log is refused
        for it) instead of being searched.

        Every other part is searched in the scrubbed bytes with each
        replacement masked first (so a pseudonym never counts), both sides
        folded by `_hunt_fold` (NFKC, full case folding, U+0307 dropped), so
        a full-width spelling is found too. A part of EMBEDDED_MIN_CHARS or
        more letters counts anywhere, even inside a longer word, with any run
        of spaces, apostrophes, hyphens, underscores, tabs, NBSPs, zero-width
        spaces, `\\'` or the other lookalikes listed at `_HUNT_SEPARATOR_CHARS`
        between any two of its letters (`_HUNT_SEPARATOR`: a
        doubled separator counts as one); one written inside the real part is
        optional too (the spaced and split spellings the tool derives for the
        owner's realms: `GloamSpire` is also found as `Gloam Spire`,
        `Kel'Vesh` as `KelVesh`). A shorter one counts only as a whole word.
        """
        terms: set[str] = set()
        uncheckable: set[str] = set()
        for name in self.hunted:
            for part in _HUNT_SPLIT.split(_hunt_fold(name)):
                if not part or part.isdigit():
                    continue
                if len(part) < 2 or part in RESERVED_WORDS | VOCABULARY_PARTNERS:
                    uncheckable.add(part)
                else:
                    terms.add(part)
        if not terms:
            return 0, len(uncheckable)

        def spelled(term: str) -> str:
            # A separator inside the real part (`kel'vesh`) is optional too:
            # it is dropped before the letters are joined.
            letters = _LOOSE_DROPPED.sub("", term)
            if len(letters) >= EMBEDDED_MIN_CHARS:
                return _HUNT_SEPARATOR.join(re.escape(c) for c in letters)
            return rf"{_SHORT_BEFORE}{re.escape(term)}{_SHORT_AFTER}"

        pattern = re.compile(
            "|".join(spelled(t) for t in sorted(terms, key=lambda t: (-len(t), t)))
        )
        masked = bytearray(result.data)
        for start, end in _written(result.edits):
            masked[start:end] = bytes(end - start)  # NUL: no name contains it
        text = _hunt_fold(bytes(masked).decode("utf-8", errors="replace"))
        return sum(1 for _ in pattern.finditer(text)), len(uncheckable)


class OtherPlayers:
    """`--pseudonymise-other-players`: invented GUIDs and names for everyone else in a log.

    One registry per run, so a player keeps one pseudonym in every log of the
    run. Numbering follows first appearance, never the real value: an invented
    GUID or name says nothing about the one it replaced. The lab-addon's files
    draw their invented GUIDs from the same registry (labaddon_other_guids,
    M25-29), so one placeholder never names two players across a run's files.

    In a unit name (`"<Name>-<Realm>-<REGION>"`) the part before the first
    `-` is the character name: always replaced, because it stands next to a
    rewritten GUID. The realm and region parts are left as written: a realm
    name is no identifier (ADR-0019 amendment, 2026-10-17, M13-49), and the
    identity rules still apply to them like to any other text. Unit flags and
    raid flags are never touched.
    """

    def __init__(self) -> None:
        self._players: dict[bytes, int] = {}  # upper-cased real GUID -> index

    def number(self, key: bytes) -> int:
        """The run's index for `key` (an upper-cased real GUID), new ones in order."""
        return self._players.setdefault(key, len(self._players))

    def _pseudonym(self, text: str, stem: str, index: int) -> bytes:
        return _shaped(text, stem, index).encode("utf-8")

    def units(self, data: bytes, identity: Identity) -> OtherUnits:
        """Find every other player's unit pair in `data` (the ORIGINAL bytes of a log)."""
        edits: list[tuple[int, int, bytes]] = []
        fields: list[Span] = []
        hunted: list[str] = []
        paired: set[bytes] = set()
        for m in GUID_NAME_RE.finditer(data):
            key = m.group(1).upper()
            if key in identity.guids:
                continue
            paired.add(key)
            index = self.number(key)
            start, end = m.span(2)
            fields.append((start, end))
            cut = data.find(b"-", start, end)
            name_end = end if cut < 0 else cut
            if name_end > start:
                name = data[start:name_end].decode("utf-8", errors="replace")
                edits.append((start, name_end, self._pseudonym(name, "Labother", index)))
                hunted.append(name)
        guids = {key: OTHER_GUID_FORMAT % (self._players[key] + 1) for key in paired}
        unpaired = sum(
            1
            for m in GUID_RE.finditer(data)
            if (key := m.group(0).upper()) not in identity.guids and key not in paired
        )
        return OtherUnits(
            guids=guids,
            edits=tuple(edits),
            fields=tuple(fields),
            hunted=tuple(hunted),
            unpaired=unpaired,
        )


# ─── another player's GUID in the lab-addon's file (M20-13) ──────────────────

# Since schema 5 (ADR-0026, note of 2026-11-20, and its correction of that
# day) the lab-addon's per-character `WowLabCharDB` keeps an item link as the
# client gives it, and a crafted item's link can carry its crafter's player
# GUID. The owner's own GUID is replaced as in every file; any other player
# GUID in a file holding that variable gets the invented form a combat log
# gives another player (OTHER_GUID_FORMAT), numbered in order of first
# appearance across the whole capture (the run's OtherPlayers registry, M25-29;
# before it each file restarted at 1, so one placeholder could name two
# players in two files of a run), byte-level, so the owner's capture is not refused for wearing
# a crafted item. Macro text, binding commands, guild names and times are
# not secret (the owner's ruling of 2026-11-20) and are kept as captured.
# The account-wide crew book (`WowLabCrewDB`, beside `WowLabDB`) keeps a
# `guid` for every player it records; since M21-01 lets a book be captured,
# a file holding it gets the same treatment, so its names, realms, guilds,
# notes and ratings pass through unchanged and only the GUIDs are invented.
LABADDON_VARIABLE_RE = re.compile(rb"(?m)^(?:WowLabCharDB|WowLabCrewDB)\s*=")


def labaddon_other_guids(
    data: bytes, identity: Identity, players: OtherPlayers | None = None
) -> OtherUnits | None:
    """Invented GUIDs for every player GUID in `data` that is not one of
    the owner's, when `data` holds `WowLabCharDB` or `WowLabCrewDB`; None
    otherwise. `players` is the run's registry (`run` always passes one);
    without one, the file is numbered on its own."""
    if LABADDON_VARIABLE_RE.search(data) is None:
        return None
    registry = players if players is not None else OtherPlayers()
    found: dict[bytes, int] = {}
    for m in GUID_RE.finditer(data):
        key = m.group(0).upper()
        if key not in identity.guids and key not in found:
            found[key] = registry.number(key)
    if not found:
        return None
    guids = {key: OTHER_GUID_FORMAT % (index + 1) for key, index in found.items()}
    return OtherUnits(guids=guids, edits=(), fields=(), hunted=(), unpaired=0)


# ─── non-player unit GUIDs in a combat log (always) ──────────────────────────


@dataclass(frozen=True)
class UnitScan:
    """What UnitGuids found in one combat log. Holds no real bytes."""

    edits: tuple[tuple[int, int, bytes], ...]  # (start, end, invented GUID) in the original
    unclassified: int  # GUID-like tokens that are neither a unit nor an identity family


class UnitGuids:
    """Invented location parts for every non-player unit GUID in a combat log.

    `<Type>-0-<serverID>-<instanceID>-<zoneUID>-<ID>-<spawnUID>`: the type, the
    leading `0` and the NPC or object `<ID>` are game data and stay. The server
    id, instance id, zone UID and spawn UID say where and when the unit was
    spawned; a spawn UID and a timestamp can tie the log to another player's
    published log of the same fight, so each is replaced.

    One registry per run: the same real value in the same field always gets
    the same invented value, in every log of the run, and each field's mapping
    is one-to-one, so two different real GUIDs never become the same one.
    Numbering follows first appearance, never the real value:

    - server id, instance id and zone UID share one decimal sequence (1, 2,
      3, ...) keyed by field and value, so an invented number is never reused
      across fields and says nothing about the one it replaced. A field that is
      all zeros stays as it is: it carries nothing.
    - a spawn UID keeps its width and becomes upper-case hex from 0 upwards,
      one sequence per width. A width too narrow for another value makes the
      GUID unclassifiable (the log is refused); a value is never reused.
    """

    def __init__(self) -> None:
        self._numbers: dict[tuple[int, bytes], bytes] = {}
        self._spawns: dict[bytes, bytes] = {}
        self._next_spawn: Counter[int] = Counter()

    def _number(self, field_index: int, real: bytes) -> bytes:
        if not real.strip(b"0"):
            return real
        key = (field_index, real)
        if key not in self._numbers:
            self._numbers[key] = b"%d" % (len(self._numbers) + 1)
        return self._numbers[key]

    def _spawn(self, real: bytes) -> bytes | None:
        if real not in self._spawns:
            width = len(real)
            number = self._next_spawn[width]
            if number >= 16**width:
                return None
            self._next_spawn[width] = number + 1
            self._spawns[real] = b"%0*X" % (width, number)
        return self._spawns[real]

    def _invent(self, unit: re.Match[bytes]) -> bytes | None:
        spawn = self._spawn(unit.group(6))
        if spawn is None:
            return None
        server, instance, zone = (self._number(i, unit.group(i)) for i in (2, 3, 4))
        return b"-".join((unit.group(1), b"0", server, instance, zone, unit.group(5), spawn))

    def scan(self, data: bytes) -> UnitScan:
        """Edits for every unit GUID in `data` (the ORIGINAL bytes of a log), and the
        count of GUID-like tokens that are none of: a unit GUID, a Player GUID, or a
        BNetAccount, Guild or ClubFinder GUID (those have detectors of their own).

        A token glued to the byte before it (anything but a field boundary,
        `_GUID_BEFORE`) is broken, not a unit. So is every BROKEN_GUID_RE body
        (no type, or lookalike dashes) that is not inside a token; one that
        overlaps a token already counted is not counted twice."""
        edits: list[tuple[int, int, bytes]] = []
        unclassified = 0
        tokens: list[Span] = []
        counted: list[Span] = []
        for m in GUID_LIKE_RE.finditer(data):
            tokens.append(m.span())
            token = m.group(0)
            unit = UNIT_GUID_RE.fullmatch(token)
            bounded = m.start() == 0 or data[m.start() - 1] in _GUID_BEFORE
            if unit is not None and bounded and unit.group(1).lower() not in IDENTITY_GUID_TYPES:
                invented = self._invent(unit)
                if invented is None:
                    unclassified += 1
                    counted.append(m.span())
                else:
                    edits.append((m.start(), m.end(), invented))
            elif unit is not None or not any(
                family.fullmatch(token)
                for family in (GUID_RE, ACCOUNT_GUID_RE, GUILD_GUID_RE, CLUB_GUID_RE)
            ):
                unclassified += 1
                counted.append(m.span())
        # A body with no type, a broken type, or lookalike dashes (`Creature\u20110\u2011...`).
        unclassified += sum(
            1
            for m in BROKEN_GUID_RE.finditer(data)
            if not _inside(tokens, m.start(), m.end()) and not _overlaps(counted, *m.span())
        )
        return UnitScan(tuple(edits), unclassified)


# Separators the hunts read past between two letters, in the folded form: any
# blank (`\s`: space, tab, NBSP, line breaks), apostrophe and its lookalikes
# (U+2018, U+2019, U+02BC), hyphen and its lookalikes (U+2010 to U+2015),
# underscore, `\'`, the invisible ones (soft hyphen U+00AD, zero-width
# space U+200B; `_hunt_fold` already drops them as format characters), and,
# as defence in depth since the client does not write them, backtick, U+2212
# minus, U+2043 hyphen bullet, U+30FC katakana prolonged sound mark and U+2032
# prime (M10-02 follow-up 6). A run of them counts as one (`Zor  vinth`).
_HUNT_SEPARATOR_CHARS = (
    r"\s'\-_`\u2018\u2019\u02bc\u2010-\u2015\u00ad\u200b\u2212\u2043\u30fc\u2032"
)
_HUNT_SEPARATOR = r"(?:[" + _HUNT_SEPARATOR_CHARS + r"]|\\')*"
_LOOSE_DROPPED = re.compile(r"\\'|[" + _HUNT_SEPARATOR_CHARS + r"\\]")  # dropped before joining
_HUNT_SPLIT = re.compile(r"[\s\-\u2010-\u2015]+")  # what splits a hunted name into parts
# Whole-word boundaries for a short hunted name, in the folded form: no word
# character on either side, except U+30FC, which is `\w` (a letter modifier)
# but read as a separator here, so `\u30fcash` still holds the word `ash`.
_SHORT_BEFORE = r"(?<![^\W\u30fc])"
_SHORT_AFTER = r"(?![^\W\u30fc])"


class _DropMarks(dict[int, int | None]):
    """`str.translate` table: format characters (Cf: zero-width space, soft hyphen,
    direction marks) and non-spacing marks (Mn: accents, U+0307) map to None.
    Filled lazily, one category lookup per distinct code point."""

    def __missing__(self, code: int) -> int | None:
        dropped = unicodedata.category(chr(code)) in ("Cf", "Mn")
        self[code] = None if dropped else code
        return self[code]


_DROP_MARKS = _DropMarks()


def _hunt_fold(text: str) -> str:
    """The hunts' comparison key: NFKD (a full-width letter is its ASCII letter, NBSP a
    space, a ligature its letters), without format characters and non-spacing
    marks (so `Zoe`, `Zoë` and `Zo\u200be` are one spelling, and `İ` is `i`), then
    full case folding, decomposed and stripped once more.

    Detection only: nothing is rewritten from this form, and its offsets do not
    line up with the bytes."""
    stripped = unicodedata.normalize("NFKD", text).translate(_DROP_MARKS).casefold()
    return unicodedata.normalize("NFKD", stripped).translate(_DROP_MARKS)


def _written(edits: Sequence[Edit]) -> list[Span]:
    """Where each edit's replacement landed in the output (edits sorted by offset)."""
    spans: list[Span] = []
    shift = 0
    for edit in edits:
        start = edit.offset + shift
        spans.append((start, start + len(edit.new)))
        shift += len(edit.new) - len(edit.old)
    return spans


# ─── combat-log timestamps (always) ──────────────────────────────────────────

# The timestamp that starts a combat-log record: month/day, an optional year,
# the time, optional fractional seconds and an optional UTC-offset suffix, then
# a blank. Only month, day, year and the time are rewritten; the fraction and
# the suffix are copied as written.
_STAMP_RE = re.compile(
    rb"([0-9]{1,2})/([0-9]{1,2})(?:/([0-9]{4}|[0-9]{2}))? ([0-9]{1,2}):([0-9]{2}):([0-9]{2})"
    rb"(?:\.[0-9]+)?([+-][0-9]{1,2}(?::?[0-9]{2})?)?(?= )"
)
# A date or time anywhere in a record after its timestamp (none is known in any
# record type): `9/20`, `9/20/2026`, `21:14`, `21:14:05`, `2026-09-20`. The ISO
# form must not touch a `-`, so a GUID's digit groups never match it.
_RECORD_TIME_RE = re.compile(
    rb"(?<![0-9])[0-9]{1,4}/[0-9]{1,2}(?![0-9])"
    rb"|(?<![0-9])[0-9]{1,2}:[0-9]{2}(?![0-9])"
    rb"|(?<![0-9\-])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![0-9\-])"
)
_LOG_NAME_STAMP_RE = re.compile(r"(WoWCombatLog-)([0-9]{6}_[0-9]{6})(\.txt)")
# Each log's offset: a whole number of seconds, drawn with `secrets` for that
# log alone, at least SHIFT_MIN_SECONDS and at most SHIFT_MAX_SECONDS either
# way. Never printed, logged or recorded.
SHIFT_MIN_SECONDS = 60 * 86400
SHIFT_MAX_SECONDS = 400 * 86400
UNSTAMPED_LABEL = "combat-log line without a recognised timestamp"
UNSHIFTABLE_LABEL = "combat-log timestamp that cannot be shifted"
UNVERIFIED_STAMP_LABEL = "combat-log timestamp in a shape not verified on real logs"
SUFFIX_CHANGE_LABEL = "combat-log UTC-offset suffix that changes within the log"
RECORD_TIME_LABEL = "date or time inside a combat-log record"
LOG_NAME_UNSHIFTABLE_LABEL = "in path: combat-log file name date that cannot be shifted"
TIMESTAMPS_SHIFTED = "timestamps-shifted"


def draw_time_shift() -> int:
    """One log's timestamp offset in seconds. Tests replace this function."""
    span = SHIFT_MAX_SECONDS - SHIFT_MIN_SECONDS + 1
    magnitude = SHIFT_MIN_SECONDS + secrets.randbelow(span)
    return magnitude if secrets.randbelow(2) else -magnitude


@dataclass(frozen=True)
class ShiftScan:
    """What TimeShift found in one combat log. Counts only."""

    edits: tuple[tuple[int, int, bytes], ...]  # (start, end, shifted date and time)
    unstamped: int  # non-empty lines that do not start with a recognised timestamp
    unverified: int  # timestamps not in the verified shape (see TimeShift)
    unshiftable: int  # timestamps that are no valid date
    suffix_changes: int  # timestamps whose UTC-offset suffix differs from the first one's
    record_times: int  # dates or times inside records


class TimeShift:
    """Moves every timestamp of one combat log, and the stamp in its file name, by that
    log's own offset (docs/LAB_PLAN.md section 8, amendment 2026-09-24).

    One fixed shape, `M/D/YYYY HH:MM:SS.mmm<suffix>`. Verified on 2026-09-24
    against the owner's real logs (count-only check): the hour is always two
    digits, the month is unpadded, the year has four digits; day padding is
    unverified (no real log had a day below 10), so the day is written
    unpadded and a zero-padded source day is refused, as is a padded month, a
    one-digit hour, and a year that is missing or not four digits. The fraction and the UTC-offset suffix
    are copied as written; a suffix that changes within the log (a
    daylight-saving change would give the offset away) refuses it. The offset
    is never shown: `repr` hides it.
    """

    def __init__(self, seconds: int) -> None:
        self._delta = timedelta(seconds=seconds)

    def __repr__(self) -> str:
        return "TimeShift(<hidden>)"

    def file_name(self, name: str) -> str | None:
        """`WoWCombatLog-MMDDYY_HHMMSS.txt` moved by the offset; any other name as it is;
        None if the stamp in the name is no valid date."""
        m = _LOG_NAME_STAMP_RE.fullmatch(name)
        if m is None:
            return name
        try:
            # Wall-clock time as the client wrote it: naive on purpose, no zone.
            moved = datetime.strptime(m.group(2), "%m%d%y_%H%M%S") + self._delta  # noqa: DTZ007
        except (ValueError, OverflowError):
            return None
        return m.group(1) + moved.strftime("%m%d%y_%H%M%S") + m.group(3)

    def scan(self, data: bytes) -> ShiftScan:
        """Edits moving every record's timestamp in `data` (the ORIGINAL bytes of a log)."""
        edits: list[tuple[int, int, bytes]] = []
        unstamped = unverified = unshiftable = suffix_changes = record_times = 0
        first_suffix: bytes | None = None
        seen = False
        for line in _LINE_TEXT_RE.finditer(data):
            start, end = line.span()
            if start == 0 and data.startswith(_BOM):
                start = len(_BOM)
            if start >= end:
                continue
            m = _STAMP_RE.match(data, start, end)
            if m is None:
                unstamped += 1
                continue
            record_times += sum(1 for _ in _RECORD_TIME_RE.finditer(data, m.end(), end))
            if not seen:
                first_suffix, seen = m.group(7), True
            elif m.group(7) != first_suffix:
                suffix_changes += 1
            if not self._verified(m):
                unverified += 1
                continue
            moved = self._moved(m)
            if moved is None:
                unshiftable += 1
            else:
                edits.append((m.start(), m.end(6), moved))
        return ShiftScan(
            tuple(edits), unstamped, unverified, unshiftable, suffix_changes, record_times
        )

    @staticmethod
    def _verified(m: re.Match[bytes]) -> bool:
        month, day, year, hour = m.group(1), m.group(2), m.group(3), m.group(4)
        return (
            not (len(month) == 2 and month.startswith(b"0"))
            and not (len(day) == 2 and day.startswith(b"0"))
            and year is not None
            and len(year) == 4
            and len(hour) == 2
        )

    def _moved(self, m: re.Match[bytes]) -> bytes | None:
        year, month, day, hour, minute, second = (int(m.group(i)) for i in (3, 1, 2, 4, 5, 6))
        try:
            # Wall-clock time as the client wrote it: naive on purpose, no zone.
            moved = datetime(year, month, day, hour, minute, second) + self._delta  # noqa: DTZ001
        except (ValueError, OverflowError):
            return None
        text = f"{moved.month}/{moved.day}/{moved.year:04d} "
        text += f"{moved.hour:02d}:{moved.minute:02d}:{moved.second:02d}"
        return text.encode("ascii")


# Combat-log content that is not a plain-text log: refused before any scrub.
_COMPRESSED_SIGNATURES = (
    b"\x1f\x8b",  # gzip
    b"PK\x03\x04",  # zip
    b"PK\x05\x06",
    b"PK\x07\x08",
    b"BZh",  # bzip2
    b"\xfd7zXZ\x00",  # xz
    b"\x28\xb5\x2f\xfd",  # zstd
)


def _log_content_refusals(data: bytes) -> list[str]:
    """Why these combat-log bytes are no plain UTF-8 text log (nothing is scrubbed then)."""
    problems: list[str] = []
    if data.startswith(_COMPRESSED_SIGNATURES):
        problems.append("combat log starts with a compressed-file signature")
    if b"\x00" in data:
        problems.append("combat log holds a NUL byte")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        problems.append("combat log is not valid UTF-8")
    return problems


def _crash_content_refusals(data: bytes) -> list[str]:
    """Why these crash-report bytes are no plain UTF-8 text (nothing is scrubbed then)."""
    problems: list[str] = []
    if data.startswith(_COMPRESSED_SIGNATURES):
        problems.append("crash report starts with a compressed-file signature")
    if b"\x00" in data:
        problems.append("crash report holds a NUL byte")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        problems.append("crash report is not valid UTF-8")
    return problems


def _machine_logins() -> list[str]:
    """This machine's login names: the home folder's name and the user name."""
    names = {Path.home().name}
    with contextlib.suppress(KeyError, OSError):
        names.add(getpass.getuser())
    return sorted(n for n in names if len(n) >= 2)


# Where macOS keeps the computer's display name, the value `scutil --get
# ComputerName` prints (System > System > ComputerName). Read as a file with
# plistlib: this tool runs no other program (no subprocess; see its tests).
SC_PREFERENCES = Path("/Library/Preferences/SystemConfiguration/preferences.plist")


def _mac_computer_name(path: Path = SC_PREFERENCES) -> str | None:
    """The macOS display name of this computer (such as "Alex's MacBook
    Pro"), or None where the file is not there or holds none. Only reads."""
    try:
        data = plistlib.loads(path.read_bytes())
    except (
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        OverflowError,
        ExpatError,
        plistlib.InvalidFileException,
    ):
        return None
    system = data.get("System") if isinstance(data, dict) else None
    inner = system.get("System") if isinstance(system, dict) else None
    name = inner.get("ComputerName") if isinstance(inner, dict) else None
    return name.strip() or None if isinstance(name, str) else None


def _machine_hosts() -> list[str]:
    """This computer's names: as `platform.node()` gives it, its first
    label, and on macOS its display name (`_mac_computer_name`)."""
    node = platform.node()
    names = {node, node.split(".", 1)[0]}
    shown = _mac_computer_name()
    if shown is not None:
        names.add(shown)
        # "Alex's MacBook Pro": the owner's first name, before the apostrophe.
        first = re.split("[" + re.escape(APOSTROPHES) + "]", shown, maxsplit=1)[0].strip()
        if len(first) >= 3 and first != shown:
            names.update((first, first + "s"))
    return sorted(n for n in names if len(n) >= 2)


# Every apostrophe a name may be written with: straight, curly, modifier
# letter, backtick. A display name typed with one is matched in any of them.
APOSTROPHES = "'\u2019\u2018\u02bc`"
# Optional: "Alexs MacBook Pro" drops it. A space also matches a hyphen, as
# the network name spells the display name ("Alexs-MacBook-Pro").
_APOSTROPHE_BYTES = b"(?:" + b"|".join(re.escape(a.encode("utf-8")) for a in APOSTROPHES) + b")?"
_SPACE_BYTES = b"(?: |-)"


def _spelled(value: str) -> bytes:
    """`value` as a bytes pattern: each apostrophe matches any of APOSTROPHES
    or none, and each space a space or a hyphen."""
    return b"".join(
        _APOSTROPHE_BYTES
        if ch in APOSTROPHES
        else _SPACE_BYTES
        if ch == " "
        else re.escape(ch.encode("utf-8"))
        for ch in value
    )


def _whole_word(value: str) -> re.Pattern[bytes]:
    """`value` as a whole word, in any casing, any apostrophe, and in both
    Unicode normal forms (NFC and NFD)."""
    forms = {
        unicodedata.normalize(nf, cased)
        for cased in (value, value.lower(), value.upper())
        for nf in ("NFC", "NFD")
    }
    body = b"|".join(_spelled(form) for form in sorted(forms, key=len, reverse=True))
    return re.compile(rb"(?<![A-Za-z0-9])(?:" + body + rb")(?![A-Za-z0-9])", re.IGNORECASE)


def crash_problems(
    original: bytes,
    scrubbed: bytes,
    logins: Sequence[str] | None = None,
    hosts: Sequence[str] | None = None,
) -> list[str]:
    """Why a crash report is refused beyond the shared detectors: a line of
    an unproven shape (in the original), and this machine's login or
    computer name, a `~name` or a percent-encoded home path (in the
    scrubbed bytes). Counts only: an offset would point at the name."""
    problems: list[str] = []
    pieces = original.split(b"\n")
    if pieces and pieces[-1] == b"":
        pieces.pop()
    odd = sum(1 for piece in pieces if not CRASH_LINE_RE.fullmatch(piece))
    if odd:
        problems.append(f"{CRASH_SHAPE_LABEL} x{odd}")
    for values, label in (
        (_machine_logins() if logins is None else logins, CRASH_LOGIN_LABEL),
        (_machine_hosts() if hosts is None else hosts, CRASH_HOST_LABEL),
    ):
        found = sum(len(_whole_word(v).findall(scrubbed)) for v in values if v)
        if found:
            problems.append(f"{label} x{found}")
    if tilde := len(_CRASH_TILDE_RE.findall(scrubbed)):
        problems.append(f"{CRASH_TILDE_LABEL} x{tilde}")
    if percent := len(PERCENT_HOME_RE.findall(scrubbed)):
        problems.append(f"{PERCENT_HOME_LABEL} x{percent}")
    return problems


def crash_home_edits(
    data: bytes, home: str | None = None
) -> tuple[tuple[int, int, bytes, str], ...]:
    """This machine's home folder on a crash report's `App:` line, each
    spelling with the stand-in `--file` uses (OUTSIDE_HOME), as byte-level
    edits against the original. Nothing elsewhere in the report is touched:
    a home folder left anywhere refuses the file (Identity.scrub)."""
    end = _redact._HOME_END.encode("ascii")
    pairs = _home_pairs(str(Path.home()) if home is None else home)
    edits: list[tuple[int, int, bytes, str]] = []
    for line in CRASH_APP_LINE_RE.finditer(data):
        start, stop = line.span(1)
        for real, stand_in in pairs:
            for m in re.compile(re.escape(real) + end, re.IGNORECASE).finditer(data, start, stop):
                edits.append((m.start(), m.end(), stand_in, "home-path"))
    kept, _dropped = _no_overlaps(edits)  # longest spelling first; a shorter one is inside it
    return tuple(kept)


def _shifted_dest(dest: PurePosixPath, kind: str, shift: TimeShift | None) -> PurePosixPath | None:
    """`dest` with a combat log's file-name stamp moved; None if it cannot be."""
    if shift is None or kind != "combatlog":
        return dest
    name = shift.file_name(dest.name)
    return None if name is None else dest.with_name(name)


# ─── the country tags in .build.info (always) ────────────────────────────────


# The `Tags` cell of `.build.info` holds space-separated tokens in `:`-separated
# groups (docs/LAB_FORMATS.md section 1). Two of them name a country of the
# player's: `geoip-<CC>?`, where the client was when it last updated, and
# `acct-<CCC>?`, the account's country. Neither is the game region they play
# (that is the separate region token and the `Branch` column, both kept).
# Seen on the macOS captures of 2026-09-22 and 2026-09-29 (M13-34): two and
# three upper-case letters, then a literal `?`.
@dataclass(frozen=True)
class CountryTag:
    """One `<key>-<letters>?` token of the Tags cell whose letters are replaced."""

    key: bytes
    width: int
    placeholder: bytes  # same shape as a real code; ISO 3166 user-assigned, never a country
    reason: str  # the Edit reason
    label: str  # the refusal label, followed by a count only

    @property
    def token_re(self) -> re.Pattern[bytes]:
        return re.compile(re.escape(self.key) + rb"-([A-Z]{%d})\?" % self.width)

    @property
    def hunt_re(self) -> re.Pattern[bytes]:
        return re.compile(re.escape(self.key), re.IGNORECASE)


GEOIP_PLACEHOLDER = b"ZZ"
GEOIP_UNPLACED_LABEL = "geoip tag in .build.info the tool cannot place"
ACCT_PLACEHOLDER = b"ZZZ"
ACCT_UNPLACED_LABEL = "acct tag in .build.info the tool cannot place"
COUNTRY_TAGS: tuple[CountryTag, ...] = (
    CountryTag(b"geoip", 2, GEOIP_PLACEHOLDER, "geoip", GEOIP_UNPLACED_LABEL),
    CountryTag(b"acct", 3, ACCT_PLACEHOLDER, "acct", ACCT_UNPLACED_LABEL),
)
_BUILD_INFO_TAGS = b"Tags"
_TAG_SEPARATORS = re.compile(rb"[ :]")


@dataclass(frozen=True)
class CountryScan:
    """What the country-tag rules found in one `.build.info`. Holds no real bytes."""

    edits: tuple[tuple[int, int, bytes, str], ...]  # (start, end, placeholder, reason)
    # (refusal label, count) of key occurrences that are not a whole token of a Tags cell
    unplaced: tuple[tuple[str, int], ...]


# HonorBound (an addon) writes a `#HB3 l=…;s=…;p=…;u=…;n=…;h=<hex>` line into
# a macro body (M16-125 security review). How the `h=` hash is made is
# unknown, and it may be derived from the character's GUID, so in
# `macros-cache.txt` the value of `h=` in an HonorBound line is replaced byte
# for byte with `0`s of the same length. Nothing else in the line or the file
# is touched.
# M16-128 (security reviews of M16-125 and M16-128: the rule failed open),
# fail closed: in `macros-cache.txt`, an HonorBound line is any line (split at
# CR, LF or both) holding `#HB<digits>` anywhere (spaces allowed after `#`), in any case, with `#` or the
# full-width number sign U+FF03 (so a BOM, NBSP, indent or `/say ` before it changes
# nothing). In the text after that tag, the key is `h` in either case, at its
# start or after a space, tab, NBSP, `;` or `,`, with spaces or tabs allowed
# around `=`. After the scrub an HonorBound line refuses the file
# (HONORBOUND_UNREPLACED_LABEL, count only: an offset would point at the hash)
# when it still holds a run of 8 or more hex digits that is not all `0`s, or
# has no non-empty `h` value made only of `0`s.
HONORBOUND_TAG_RE = re.compile(rb"(?:#|\xef\xbc\x83)\s*HB[0-9]+", re.IGNORECASE)
HONORBOUND_FIELD_RE = re.compile(rb"(?:^|(?<=[ \t;,\xa0]))h[ \t]*=[ \t]*([^;,\s]*)", re.IGNORECASE)
_HEX_RUN_RE = re.compile(rb"[0-9A-Fa-f]{8,}")
HONORBOUND_PLACEHOLDER_BYTE = b"0"
HONORBOUND_REASON = "honorbound"
HONORBOUND_UNREPLACED_LABEL = "HonorBound line whose hash was not replaced"
MACROS_NAME = "macros-cache.txt"


def _honorbound_lines(data: bytes) -> Iterator[tuple[bytes, int, bytes]]:
    """(line, offset of the text after its tag, that text) of every HonorBound line."""
    for line in _LINE_TEXT_RE.finditer(data):
        tag = HONORBOUND_TAG_RE.search(line.group(0))
        if tag is not None:
            yield line.group(0), line.start() + tag.end(), line.group(0)[tag.end() :]


def honorbound_scan(data: bytes) -> tuple[tuple[int, int, bytes, str], ...]:
    """(start, end, placeholder, reason) for the `h=` value of every HonorBound line."""
    edits: list[tuple[int, int, bytes, str]] = []
    for _, base, body in _honorbound_lines(data):
        for m in HONORBOUND_FIELD_RE.finditer(body):
            start, end = m.span(1)
            if start < end:
                placeholder = HONORBOUND_PLACEHOLDER_BYTE * (end - start)
                edits.append((base + start, base + end, placeholder, HONORBOUND_REASON))
    return tuple(edits)


def honorbound_unreplaced(scrubbed: bytes) -> int:
    """HonorBound lines in `scrubbed` that keep a non-zero hex run of 8 or more
    digits, or have no non-empty `h` value made only of `0`s."""
    count = 0
    for line, _, body in _honorbound_lines(scrubbed):
        values = [m.group(1) for m in HONORBOUND_FIELD_RE.finditer(body)]
        zeroed = any(v and not v.strip(HONORBOUND_PLACEHOLDER_BYTE) for v in values)
        live = any(run.strip(b"0") for run in _HEX_RUN_RE.findall(line))
        if live or not zeroed:
            count += 1
    return count


def _lines_with_offsets(data: bytes) -> Iterator[tuple[int, bytes]]:
    """(offset, line) for each LF-terminated line, without the LF or a trailing CR."""
    start = 0
    for line in data.split(b"\n"):
        yield start, line[:-1] if line.endswith(b"\r") else line
        start += len(line) + 1


def _tags_cells(data: bytes) -> list[Span]:
    """Spans of the `Tags` cell of every row that lines up with the header.

    Located by header name, and only when exactly one header cell is named
    `Tags`. A row with a different number of cells from the header is left
    out: which of its cells is Tags cannot be told for certain.
    """
    lines = list(_lines_with_offsets(data))
    header = lines[0][1].removeprefix(b"\xef\xbb\xbf") if lines else b""
    names = [cell.split(b"!", 1)[0] for cell in header.split(b"|")]
    if names.count(_BUILD_INFO_TAGS) != 1:
        return []
    column = names.index(_BUILD_INFO_TAGS)
    spans: list[Span] = []
    for offset, line in lines[1:]:
        cells = line.split(b"|")
        if len(cells) != len(names):
            continue
        start = offset + sum(len(cell) + 1 for cell in cells[:column])
        spans.append((start, start + len(cells[column])))
    return spans


def _tag_tokens(data: bytes) -> Iterator[Span]:
    """Every whole token of every Tags cell: bounded by the cell's edges, a space or `:`."""
    for low, high in _tags_cells(data):
        cell = data[low:high]
        token_start = 0
        for separator in [*_TAG_SEPARATORS.finditer(cell), None]:
            token_end = separator.start() if separator is not None else len(cell)
            yield low + token_start, low + token_end
            if separator is not None:
                token_start = separator.end()


def country_scan(data: bytes) -> CountryScan:
    """The letters of every whole `geoip-<CC>?` and `acct-<CCC>?` Tags token, as placeholders.

    Byte-level: each edit replaces the country letters in place, and nothing
    else in the file is touched. A token is placed only when it is a whole
    token of the Tags cell of a row that lines up with the header. Every other
    occurrence of a key (`geoip`, `acct`), in any casing, anywhere in the
    file, is counted as unplaced and refuses the file.
    """
    tokens = list(_tag_tokens(data))
    edits: list[tuple[int, int, bytes, str]] = []
    unplaced: list[tuple[str, int]] = []
    for tag in COUNTRY_TAGS:
        pattern = tag.token_re
        placed: set[int] = set()
        for start, end in tokens:
            token = pattern.fullmatch(data, start, end)
            if token is not None:
                placed.add(start)
                edits.append((token.start(1), token.end(1), tag.placeholder, tag.reason))
        count = sum(1 for m in tag.hunt_re.finditer(data) if m.start() not in placed)
        if count:
            unplaced.append((tag.label, count))
    edits.sort()
    return CountryScan(tuple(edits), tuple(unplaced))


# ─── reading the install (read-only) ─────────────────────────────────────────


def read_bytes(path: Path, max_lines: int | None = None, limit: int | None = None) -> bytes:
    """Read a file, or its first `max_lines` lines, or its first `limit`
    bytes, opened read-only."""
    with path.open("rb") as handle:
        if limit is not None:
            return handle.read(limit)
        if max_lines is None:
            return handle.read()
        return b"".join(line for _, line in zip(range(max_lines), handle, strict=False))


def children(directory: Path) -> list[Path]:
    try:
        return sorted(directory.iterdir(), key=lambda p: p.name)
    except OSError:
        return []


def child(directory: Path, name: str) -> Path | None:
    """Case-insensitive lookup of one directory entry (installs vary in case)."""
    wanted = name.casefold()
    for entry in children(directory):
        if entry.name.casefold() == wanted:
            return entry
    return None


def descend(directory: Path, *names: str) -> Path | None:
    current: Path | None = directory
    for name in names:
        if current is None:
            return None
        current = child(current, name)
    return current


def subdirs(directory: Path | None) -> list[Path]:
    if directory is None:
        return []
    return [p for p in children(directory) if p.is_dir() and not p.is_symlink()]


def files(directory: Path | None) -> list[Path]:
    if directory is None:
        return []
    return [p for p in children(directory) if p.is_file() and not p.is_symlink()]


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _latest(path: Path) -> float:
    return max([_mtime(path), *(_mtime(e) for e in (children(path) if path.is_dir() else []))])


def newest(paths: Sequence[Path]) -> Path | None:
    return max(paths, key=lambda p: (_latest(p), p.name), default=None)


def newest_unit(units: Sequence[tuple[Path, ...]]) -> tuple[Path, ...] | None:
    """The most recently played character. The main folder decides: a twin is shared by
    every `<First>-<Second>` folder with that first name, so its age says nothing about
    which of them was played last."""
    return max(
        units,
        key=lambda u: (_latest(u[0]), max(_latest(p) for p in u), u[0].name),
        default=None,
    )


@dataclass(frozen=True)
class Flavor:
    folder: Path
    product: str
    version: str

    @property
    def name(self) -> str:
        return self.folder.name


def build_versions(root: Path) -> dict[str, str]:
    """`Product` -> `Version` from `.build.info`, located by header name."""
    path = child(root, ".build.info")
    if path is None:
        return {}
    lines = read_bytes(path).decode("utf-8-sig", errors="replace").splitlines()
    if not lines:
        return {}
    header = [cell.split("!", 1)[0] for cell in lines[0].split("|")]
    if "Product" not in header or "Version" not in header:
        return {}
    versions: dict[str, str] = {}
    for line in lines[1:]:
        cells = line.split("|")
        cells += [""] * (len(header) - len(cells))
        row = dict(zip(header, cells, strict=False))
        if row["Product"]:
            versions[row["Product"]] = row["Version"] or "unknown"
    return versions


def discover_flavors(root: Path) -> list[Flavor]:
    versions = build_versions(root)
    flavors: list[Flavor] = []
    for folder in subdirs(root):
        info = child(folder, ".flavor.info")
        if info is None or not info.is_file():
            continue
        lines = read_bytes(info).decode("utf-8-sig", errors="replace").splitlines()
        product = lines[1].strip() if len(lines) > 1 else ""
        flavors.append(Flavor(folder, product, versions.get(product, "unknown")))
    return flavors


def account_dirs(flavor_folder: Path) -> list[Path]:
    """Account folders. `WTF/Account/SavedVariables/` is not an account."""
    return [
        d
        for d in subdirs(descend(flavor_folder, "WTF", "Account"))
        if d.name.casefold() != SAVED_VARIABLES_DIR.casefold()
    ]


def realm_dirs(account: Path) -> list[Path]:
    """Children of an account that hold characters: realms, and digits-only groups."""
    return [d for d in subdirs(account) if d.name.casefold() != SAVED_VARIABLES_DIR.casefold()]


def is_group(name: str) -> bool:
    """A digits-only child of an account folder: a grouping level, never a name.

    The Forever beta keeps characters under `<account>/<digits>/<First>-<Second>/`
    [verify: the number is almost certainly the realm's id]. It is never a
    content token (numbers in files stay byte-identical) and never a pseudonym
    source; in output paths it becomes a path-only numeric pseudonym.
    """
    return re.fullmatch(r"[0-9]+", name) is not None


def split_character_folder(name: str) -> tuple[str, str] | None:
    """`<First>-<Second>` -> (first name, second name), split on the FIRST hyphen.

    Forever characters have a player-chosen first and second name. The second
    name is scrubbed as a realm-category name (its pseudonym starts
    `Labrealm`), which keeps pseudonyms and output paths stable. A character
    name never contains a hyphen [verify]; a realm name may (`Azjol-Nerub`).
    """
    character, hyphen, realm = name.partition("-")
    return (character, realm) if hyphen else None


def character_units(account: Path) -> list[tuple[Path, ...]]:
    """Each character of an account once, as its folder(s), the main folder first.

    Retail shape: `<account>/<Realm>/<Name>/`, one folder. Forever beta shape:
    `<account>/<digits>/<First>-<Second>/` holds the caches and SavedVariables,
    and a retail-shaped twin `<account>/<Realm>/<First>/` beside it holds only
    AddOns.txt. The twin is found by FIRST name, never through the second
    name: a group pairs with the realm folder that holds its first names (see
    `_twin_realms`). One first name with several second names
    (`70/Alyra-Bloodfist`, `70/Alyra-Qorv`) shares its one twin (`Realm/Alyra/`),
    so a twin may appear in several units.

    A `<Realm>/<First>/` folder named like a first name of ANY group is a twin
    shape, never a character of its own, even when it cannot be paired: the
    played character is the `<digits>/<First>-<Second>/` folder, and an
    unpaired one is captured without an AddOns.txt (see `unpaired_twins`).
    """
    parents = realm_dirs(account)
    realms = [p for p in parents if not is_group(p.name)]
    groups = [p for p in parents if is_group(p.name)]
    firsts = {name for group in groups for name in _first_names(group)}
    paired = _twin_realms(groups, realms)
    units: list[tuple[Path, ...]] = []
    for group in groups:
        for folder in subdirs(group):
            twin = _twin(folder.name, paired[group])
            units.append((folder,) if twin is None else (folder, twin))
    units.extend((c,) for realm in realms for c in subdirs(realm) if _fold(c.name) not in firsts)
    return units


def unpaired_twins(unit: Sequence[Path]) -> int:
    """How many `<Realm>/<First>/` folders could have been this grouped character's twin.

    Non-zero only for a `<digits>/<First>-<Second>/` unit left without a twin
    because the pairing was ambiguous.
    """
    if len(unit) != 1 or not is_group(unit[0].parent.name):
        return 0
    split = split_character_folder(unit[0].name)
    if split is None:
        return 0
    account = unit[0].parent.parent
    wanted = _fold(split[0])
    return sum(
        1
        for realm in realm_dirs(account)
        if not is_group(realm.name)
        for c in subdirs(realm)
        if _fold(c.name) == wanted
    )


def _first_names(group: Path) -> set[str]:
    return {
        _fold(split[0])
        for folder in subdirs(group)
        if (split := split_character_folder(folder.name)) is not None
    }


def _twin_realms(groups: Sequence[Path], realms: Sequence[Path]) -> dict[Path, list[Path]]:
    """For each digits group, the realm folder(s) that may hold its twins.

    A realm folder is a candidate for a group only if it holds a twin for
    EVERY first name of the group that has a twin anywhere in the account (a
    first name with no twin at all says nothing about which realm is which).
    A group is one realm, so a group whose only free candidate is R claims R,
    unless another group's only free candidate is also R (then neither does).
    Every round is decided on all groups at once, so nothing depends on the
    order of the folders. Repeated until nothing changes.

    A group that is never settled keeps only the free candidates no other
    unsettled group also has. With more than one left, its folders are paired
    one by one in `_twin` (the second-name tie-break) or not at all; a
    contested realm folder pairs with nobody. If dropping the contested ones
    leaves exactly one, the group keeps none: that one was left by the drop,
    not chosen by the folders.
    """
    children_of = {realm: {_fold(c.name) for c in subdirs(realm)} for realm in realms}
    twinned = set().union(*children_of.values()) if children_of else set()
    candidates: dict[Path, list[Path]] = {}
    for group in groups:
        needed = _first_names(group) & twinned
        candidates[group] = [r for r in realms if needed and needed <= children_of[r]]
    settled: dict[Path, Path] = {}

    def free(group: Path) -> list[Path]:
        return [r for r in candidates[group] if r not in settled.values()]

    while True:
        wanted: dict[Path, list[Path]] = {}
        for group in groups:
            left = free(group) if group not in settled else []
            if len(left) == 1:
                wanted.setdefault(left[0], []).append(group)
        won = {claimants[0]: realm for realm, claimants in wanted.items() if len(claimants) == 1}
        if not won:
            break
        settled.update(won)

    open_groups = [g for g in groups if g not in settled]
    result: dict[Path, list[Path]] = {}
    for group in groups:
        if group in settled:
            result[group] = [settled[group]]
            continue
        others = {r for g in open_groups if g != group for r in free(g)}
        kept = [r for r in free(group) if r not in others]
        # One candidate left only because contested ones were dropped is not the
        # folders deciding: the group stays unpaired. Two or more go to `_twin`.
        forced = len(kept) == 1 and len(free(group)) > 1
        result[group] = [] if forced else kept
    return result


def _twin(folder_name: str, realms: Sequence[Path]) -> Path | None:
    """The `<Realm>/<First>/` twin of a `<First>-<Second>` folder among these realm folders.

    Matched by first name. Only when that leaves more than one (the group's
    realm is ambiguous) does the second name break the tie, and only if it
    happens to be a spelling of exactly one of the candidates' realms;
    otherwise the folder stays unpaired.
    """
    split = split_character_folder(folder_name)
    if split is None:
        return None
    first, second = split
    found = [c for realm in realms for c in subdirs(realm) if _fold(c.name) == _fold(first)]
    if len(found) == 1:
        return found[0]
    spelled = [c for c in found if _fold(second) in {_fold(f) for f in _realm_forms(c.parent.name)}]
    return spelled[0] if len(spelled) == 1 else None


def character_labels(unit: Sequence[Path]) -> Iterator[str]:
    """What `--character` accepts for this character: REALM/NAME, or a `<First>-<Second>` folder."""
    for folder in unit:
        yield f"{folder.parent.name}/{folder.name}"
        if is_group(folder.parent.name):
            yield folder.name


# ─── choosing the capture set ────────────────────────────────────────────────


@dataclass
class Item:
    src: Path
    rel: PurePosixPath  # relative to the install root, real names
    flavor: str
    version: str
    kind: str
    notes: list[str] = field(default_factory=list)
    max_lines: int | None = None


def kind_of(name: str) -> str:
    lowered = name.casefold()
    exact = {
        ".build.info": "build-info",
        ".flavor.info": "flavor-info",
        "config.wtf": "config-wtf",
        "config-cache.wtf": "config-wtf",
        "bindings-cache.wtf": "bindings",
        "macros-cache.txt": "macros",
        "addons.txt": "addons-txt",
        "layout-local.txt": "layout-local",
        "chat-cache.txt": "chat-cache",
        "character-list-order.txt": "character-list-order",
        "chat-frontend-cache.txt": "chat-frontend-cache",
        "flagged-cache-account.txt": "flagged-cache",
        "flagged-cache-character.txt": "flagged-cache",
        "tts-cache-account.txt": "tts-cache",
        "tts-cache-character.txt": "tts-cache",
        "click-bindings-cache.txt": "click-bindings-cache",
    }
    if lowered in exact:
        return exact[lowered]
    if lowered.endswith((".lua", ".lua.bak")):
        return "savedvariables"
    if lowered.endswith(".toc"):
        return "toc"
    if lowered.startswith("wowcombatlog"):
        return "combatlog"
    if CRASH_NAME_RE.fullmatch(name):
        return "crash-report"
    if lowered.startswith("edit-mode-cache"):
        return "edit-mode-cache"
    return "other"


@dataclass(frozen=True)
class SvStats:
    """Shape of a SavedVariables file, measured on raw bytes (nothing is parsed)."""

    size: int
    depth: int  # deepest `{` nesting outside strings and comments
    positional: int  # table entries with no `[key] =` or `name =` in front
    non_ascii: int
    escapes: int
    signed_or_long: int
    non_finite: int
    scalar_only: bool


_HIGH_BYTES = bytes(range(0x80, 0x100))
# Table shape, read from the bytes: how deeply `{` nests, and how many entries
# are positional (no `[key] =` or `name =` in front). Braces, commas and
# semicolons count only outside string literals and comments. Forever
# SavedVariables are not indented and carry no `-- [n]` comments, so neither
# leading tabs nor those comments say anything. This only skips spans and looks
# one token ahead; nothing is parsed or evaluated (L3).
#
# Every byte is read at most a bounded number of times, whatever the input: a
# long bracket or long comment with no closer runs to the end of the file (as
# in Lua), and a quoted string with no closing quote ends at its line break
# (Lua does not allow a raw line break in one). No pattern here searches ahead
# for a closer that may not exist.
_TABLE_NEXT_RE = re.compile(rb"--|\[=*\[|[\"'{},;]")
_LONG_OPEN_RE = re.compile(rb"\[(=*)\[")
_LINE_BREAK_RE = re.compile(rb"[\r\n]")
_BLANKS_RE = re.compile(rb"[ \t\r\n\f\v]*")
# The body of a quoted string up to its closing quote, a raw line break or the
# end of the data. A backslash escapes the next byte, or a whole line break
# (`\r\n` and `\n\r` are one line break to Lua, so the pair is tried first).
_QUOTED_BODY_RE = {
    ord('"'): re.compile(rb'[^"\\\r\n]*(?:\\(?:\r\n|\n\r|.)[^"\\\r\n]*)*', re.DOTALL),
    ord("'"): re.compile(rb"[^'\\\r\n]*(?:\\(?:\r\n|\n\r|.)[^'\\\r\n]*)*", re.DOTALL),
}
# What starts an entry, after blanks and comments: `}` (no entry), `[` that
# does not open a long string (a bracketed key: in a table constructor an
# expression never starts with a bare `[`), or `name =` (a named key). Any
# other byte starts a positional value.
_NOT_POSITIONAL_RE = re.compile(rb"\}|\[(?!=*\[)|[A-Za-z_][A-Za-z0-9_]*[ \t\r\n\f\v]*=(?!=)")
# Colour codes (`|cffRRGGBB`, and the named form `|cnIQ0:`) and hyperlinks.
_ESCAPES_RE = re.compile(rb"\|c[0-9A-Fa-f]{8}|\|cn[A-Za-z0-9_]+:|\|H")
_SIGNED_OR_LONG_RE = re.compile(rb"= -[0-9]|\.[0-9]{10,}")
_NON_FINITE_RE = re.compile(
    rb"(?:=[ \t]*|^[ \t]*)-?(?:1\.#[A-Za-z]+|inf|nan(?:\(ind\))?)[ \t]*,",
    re.IGNORECASE | re.MULTILINE,
)


def _skip_long(data: bytes, at: int) -> int:
    """End of the long bracket opening at `at` (`[[`, `[==[`), or -1 if it never closes."""
    opener = _LONG_OPEN_RE.match(data, at)
    assert opener is not None
    closer = b"]" + opener.group(1) + b"]"
    found = data.find(closer, opener.end())
    return -1 if found < 0 else found + len(closer)


def _skip_comment(data: bytes, at: int) -> int:
    """End of the comment starting with `--` at `at`, or -1 if a long one never closes."""
    if _LONG_OPEN_RE.match(data, at + 2):
        return _skip_long(data, at + 2)
    line_break = _LINE_BREAK_RE.search(data, at)
    return len(data) if line_break is None else line_break.start()


def _skip_quoted(data: bytes, at: int) -> int:
    """End of the quoted string opening at `at`: after its closing quote, or at the
    line break or end of data where an unterminated one stops."""
    stop = _QUOTED_BODY_RE[data[at]].match(data, at + 1)
    assert stop is not None  # the body pattern matches the empty string
    end = stop.end()
    return end + 1 if end < len(data) and data[end] == data[at] else end


def _skip_blanks(data: bytes, at: int) -> int:
    """First byte at or after `at` that is not blank or comment; -1 if a long comment
    never closes."""
    while True:
        blanks = _BLANKS_RE.match(data, at)
        assert blanks is not None  # the pattern matches the empty string
        at = blanks.end()
        if not data.startswith(b"--", at):
            return at
        at = _skip_comment(data, at)
        if at < 0:
            return -1


def table_shape(data: bytes) -> tuple[int, int]:
    """(deepest `{` nesting, positional entries) of Lua-syntax bytes.

    Braces, commas and semicolons inside strings and comments do not count.
    """
    depth = deepest = positional = 0
    at = 0
    while at >= 0:
        token = _TABLE_NEXT_RE.search(data, at)
        if token is None:
            break
        first = token.group(0)[:1]
        if first == b"-":
            at = _skip_comment(data, token.start())
        elif first == b"[":
            at = _skip_long(data, token.start())
        elif first in (b'"', b"'"):
            at = _skip_quoted(data, token.start())
        elif first == b"}":
            depth = max(depth - 1, 0)
            at = token.end()
        elif first == b"{" or depth:  # an entry starts after `{`, `,` or `;`
            if first == b"{":
                depth += 1
                deepest = max(deepest, depth)
            at = _skip_blanks(data, token.end())
            if 0 <= at < len(data) and not _NOT_POSITIONAL_RE.match(data, at):
                positional += 1
        else:
            at = token.end()  # `,` or `;` outside any table
    return deepest, positional


def sv_stem(name: str) -> str:
    """A SavedVariables file name up to its first `.lua` (any case): the
    addon's folder name, whatever follows (`.lua`, `.lua.bak`, `.lua.old`,
    `.lua~`)."""
    at = name.casefold().find(".lua")
    return name if at < 0 else name[:at]


def _folded(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


_FOLDED_ADDONS = tuple(_folded(name) for name in FREE_TEXT_SV_ADDONS)


def is_free_text_sv(name: str) -> bool:
    """Whether a SavedVariables file belongs to a chat-log, mail, roleplay or
    notes addon (FREE_TEXT_SV_ADDONS, FREE_TEXT_SV_WORDS, FREE_TEXT_SV_RP_RE):
    never picked automatically, and captured only when confirmed. The whole
    name is checked, so no suffix or copy marker gets a file past it."""
    folded = _folded(name)
    if any(n in folded for n in _FOLDED_ADDONS) or any(w in folded for w in FREE_TEXT_SV_WORDS):
        return True
    plain = unicodedata.normalize("NFKC", name)
    return any(FREE_TEXT_SV_RP_RE.fullmatch(part) for part in _NAME_PART_RE.findall(plain))


_STRING_NEXT_RE = re.compile(rb"--|\[=*\[|[\"']")
# What separates two words inside a string, as the bytes are written: blanks;
# the Unicode spaces in UTF-8 (U+0085, NBSP, U+1680, U+2000 to U+200B,
# U+2028, U+2029, U+202F, U+205F, U+3000, U+FEFF); Lua escapes that stand for
# a blank (`\n`, `\t`, `\r`, `\v`, `\f`, `\z`, a decimal `\ddd` or hex `\xNN`
# of 9 to 13 or 32); the client's `|n`; and AceSerializer's escapes (`~` and
# one byte: `` ~` `` is its space).
_WORD_SPLIT_RE = re.compile(
    rb"[ \t\r\n\f\v]+"
    rb"|\xc2[\x85\xa0]|\xe1\x9a\x80|\xe2\x80[\x80-\x8b\xa8\xa9\xaf]|\xe2\x81\x9f"
    rb"|\xe3\x80\x80|\xef\xbb\xbf"
    rb"|\\[ntrvfz]|\\0{0,2}(?:9|1[0-3])(?![0-9])|\\0?32(?![0-9])|\\x(?:0[9a-dA-D]|20)"
    rb"|\|n|~[\x00-\x7f]"
)
_WORD_CHAR_RE = re.compile(rb"[A-Za-z0-9\x80-\xff]")


def _is_free_text(body: bytes) -> bool:
    words = sum(1 for part in _WORD_SPLIT_RE.split(body) if part and _WORD_CHAR_RE.search(part))
    if words >= FREE_TEXT_MIN_WORDS:
        return True
    if body.isascii():
        return False
    text = body.decode("utf-8", "replace")
    return sum(1 for c in text if ord(c) > 0x7F and c.isalpha()) >= FREE_TEXT_MIN_LETTERS


def free_text_offsets(data: bytes) -> list[int]:
    """Offsets of the strings in Lua-syntax bytes, values and keys alike
    (`["meet me at the bank"] = true`), that hold FREE_TEXT_MIN_WORDS or more
    words or FREE_TEXT_MIN_LETTERS or more non-ASCII letters: quoted strings
    and long strings, not comments.

    A word is a run between separators (`_WORD_SPLIT_RE`) holding a letter, a
    digit or a non-ASCII byte. Like `table_shape`, this only skips spans and
    reads every byte a bounded number of times; nothing is parsed, decoded as
    Lua or evaluated (L3)."""
    offsets: list[int] = []
    at = 0
    while 0 <= at < len(data):
        token = _STRING_NEXT_RE.search(data, at)
        if token is None:
            break
        start = token.start()
        first = token.group(0)[:1]
        if first == b"-":
            at = _skip_comment(data, start)
            continue
        if first == b"[":
            end = _skip_long(data, start)
            opener = _LONG_OPEN_RE.match(data, start)
            assert opener is not None
            stop = len(data) if end < 0 else end - len(opener.group(0))
            body = data[opener.end() : stop]
        else:
            end = _skip_quoted(data, start)
            closed = end > start + 1 and data[end - 1] == data[start] and end - 1 > start
            body = data[start + 1 : end - 1 if closed else end]
        if _is_free_text(body):
            offsets.append(start)
        at = end
    return offsets


def sv_stats(data: bytes) -> SvStats:
    depth, positional = table_shape(data)
    return SvStats(
        size=len(data),
        depth=depth,
        positional=positional,
        non_ascii=len(data) - len(data.translate(None, _HIGH_BYTES)),
        escapes=len(_ESCAPES_RE.findall(data)),
        signed_or_long=len(_SIGNED_OR_LONG_RE.findall(data)),
        non_finite=len(_NON_FINITE_RE.findall(data)),
        scalar_only=b"{" not in data and b"=" in data,
    )


# An SQLite database is never captured (docs/LAB_PLAN.md §21.4 term 3,
# M20-02; kept by ADR-0036's note of 2026-11-23, M21-01): it is a binary
# file no parser of the Lab needs as a fixture; wowlab's crew database is one.
# Decided by content, never by name: the database header anywhere (a
# journal or a write-ahead log may hold a copy of the database's first
# page), or a rollback journal's own header at the start.
# The reason is fixed; the file is named by the refusal line, nothing in it
# is quoted.
SQLITE_SIGNATURE = b"SQLite format 3\x00"
SQLITE_JOURNAL_SIGNATURE = b"\xd9\xd5\x05\xf9\x20\xa1\x63\xd7"
SQLITE_LABEL = "an SQLite database or journal, which is never captured"


def _sqlite_page_size(n: int) -> bool:
    return 512 <= n <= 65536 and n & (n - 1) == 0


def _sqlite_journal(data: bytes) -> bool:
    """A rollback journal's header: its signature, or the eight zero bytes it
    holds until first synced, then a sector size and a page size that are
    powers of two from 512 to 65536, with room for one sector and one page
    record. A journal written before a commit began holds no database header."""
    if len(data) < 28 or data[:8] not in (SQLITE_JOURNAL_SIGNATURE, bytes(8)):
        return False
    sector = int.from_bytes(data[20:24], "big")
    page = int.from_bytes(data[24:28], "big")
    return _sqlite_page_size(sector) and _sqlite_page_size(page) and len(data) >= sector + page + 8


# The crew book's chat (M22-12, book schema 4): with its switches on, the
# lab-addon keeps whispers and Trade-channel lines, other people's words,
# with the `|` of their links removed, so PLAYER_LINK_RE never sees them, and
# under `who` and `text` fields no identifier pattern finds. A file holding
# `WowLabCrewDB` whose `whispers` or `trades` list is not empty is refused
# unless `--sv` and `--confirm-free-text` both name it (check_free_text_svs).
# By bytes, never by parsing: the list's key, as the client writes it, then
# `{` and anything but its `}`.
CREW_CHAT_LABEL = (
    "the crew book holds whispers or Trade-channel lines, other people's words, which no "
    "scrub finds; read them, then pass --sv and --confirm-free-text with this file's name "
    "to capture it"
)
_CREW_BOOK_RE = re.compile(rb"(?m)^(?:\xef\xbb\xbf)?\s*WowLabCrewDB\s*=")
# What Lua lets stand between tokens: blanks, a line comment, a long
# comment, each bounded to 256 bytes (so a crafted file with no line break
# cannot make the scan quadratic; the client writes no comment there but a
# list's short `-- [n]`). Fix round 3 (security review): a comment before
# the `{` or inside an empty table no longer hides a list.
_GAP = rb"(?:\s|--\[=*\[[^\]]{0,256}\]=*\]|--[^\n]{0,256}(?:\n|\Z))*"
_CREW_CHAT_LIST_RE = re.compile(
    rb"\["
    + _GAP
    + rb'"(?:whispers|trades)"'
    + _GAP
    + rb"\]"
    + _GAP
    + rb"="
    + _GAP
    + rb"\{(?!"
    + _GAP
    + rb"\})"
)
_CHAT_LISTS = ("whispers", "trades")


# A table key followed by `= {` and something other than its `}`: a
# bracketed short string in either quote (escapes decoded below), a
# bracketed long string (its body bounded), or a bare name.
_KEYED_TABLE_RE = re.compile(
    rb"""(?:\["""
    + _GAP
    + rb"""(?P<q>["'])(?P<s>(?:\\.|(?!(?P=q))[^\\\n]){0,512})(?P=q)"""
    + _GAP
    + rb"""\]"""
    rb"""|\[""" + _GAP + rb"""\[(?P<eq>=*)\[(?P<l>[^\]]{0,256})\](?P=eq)\]""" + _GAP + rb"""\]"""
    rb"""|(?<![\w.])(?P<n>[A-Za-z_]\w*))"""
    + _GAP
    + rb"""="""
    + _GAP
    + rb"""\{(?!"""
    + _GAP
    + rb"""\})""",
    re.S,
)
_LUA_ESCAPES = {
    ord("n"): 10,
    ord("t"): 9,
    ord("r"): 13,
    ord("a"): 7,
    ord("b"): 8,
    ord("f"): 12,
    ord("v"): 11,
    ord("\\"): 92,
    ord('"'): 34,
    ord("'"): 39,
    ord("\n"): 10,
}


def _lua_short_string(body: bytes) -> bytes | None:
    """The bytes a Lua short string's body stands for (`\\ddd`, `\\xNN`,
    `\\z`, `\\u{...}` and the letter escapes), as data; None for an escape
    this does not know, which the caller takes as a refusal."""
    out = bytearray()
    i = 0
    while i < len(body):
        c = body[i]
        if c != 0x5C:
            out.append(c)
            i += 1
            continue
        i += 1
        if i >= len(body):
            return None
        e = body[i]
        if 0x30 <= e <= 0x39:
            j = i
            while j < len(body) and j < i + 3 and 0x30 <= body[j] <= 0x39:
                j += 1
            value = int(body[i:j])
            if value > 255:
                return None
            out.append(value)
            i = j
        elif e == ord("x") and i + 2 < len(body):
            try:
                out.append(int(body[i + 1 : i + 3], 16))
            except ValueError:
                return None
            i += 3
        elif e == ord("z"):
            i += 1
            while i < len(body) and body[i] in b" \t\r\n\f\v":
                i += 1
        elif e == ord("u"):
            close = body.find(b"}", i)
            if close < 0 or body[i + 1 : i + 2] != b"{":
                return None
            try:
                out += chr(int(body[i + 2 : close], 16)).encode("utf-8", "surrogatepass")
            except (ValueError, OverflowError):
                return None
            i = close + 1
        elif e in _LUA_ESCAPES:
            out.append(_LUA_ESCAPES[e])
            i += 1
        else:
            return None
    return bytes(out)


def _book_holds_chat(data: bytes) -> bool:
    """Whether a file that names `WowLabCrewDB` has a `whispers` or `trades`
    table that is not empty, in any spelling of its key: `["whispers"]`, a
    hand-written `['whispers']`, an escaped `"whisp\\101rs"`, a long
    bracket, or a bare `whispers = {` (fix round 2, security review). By
    bytes, as the rest of this tool works: nothing is parsed into a value
    or written back. A key whose escapes cannot be read counts as chat:
    wowlab would rather refuse than miss it."""
    for m in _KEYED_TABLE_RE.finditer(data):
        if m.group("n") is not None:
            key: bytes | None = m.group("n")
        elif m.group("l") is not None:
            key = m.group("l")
        else:
            key = _lua_short_string(m.group("s"))
        if key is None or key in (b"whispers", b"trades"):
            return True
    return False


def crew_chat_problems(data: bytes, name: str, confirmed: Collection[str] = ()) -> list[str]:
    """Why `data` (a file named `name`) may not be captured for the crew
    book's chat; empty when it holds none, or when `confirmed` (the run's
    `--confirm-free-text` names) names the file. The byte check, then, for
    any file that names `WowLabCrewDB`, every spelling of the two keys."""
    if not _CREW_BOOK_RE.search(data) and b"WowLabCrewDB" not in data:
        return []
    if not _CREW_CHAT_LIST_RE.search(data) and not _book_holds_chat(data):
        return []
    if _nfc(name).casefold() in {_nfc(n).casefold() for n in confirmed}:
        return []
    return [CREW_CHAT_LABEL]


def sqlite_problems(data: bytes) -> list[str]:
    """Why `data` may not be captured as an SQLite file; empty if it may."""
    if SQLITE_SIGNATURE in data or _sqlite_journal(data):
        return [SQLITE_LABEL]
    return []


@dataclass(frozen=True)
class Verdict:
    """What a trial scrub of one candidate found. Holds no file content."""

    label: str
    problems: tuple[str, ...]
    stats: SvStats  # of the SCRUBBED bytes: what the fixture will actually contain


# (label, rank: smaller sorts first, still true of the scrubbed bytes?)
SV_CATEGORIES: tuple[tuple[str, Callable[[SvStats], float], Callable[[SvStats], bool]], ...] = (
    ("smallest file", lambda s: s.size, lambda s: True),
    ("single scalar assignment", lambda s: s.size, lambda s: s.scalar_only),
    ("largest file", lambda s: -s.size, lambda s: True),
    ("deepest nesting", lambda s: -s.depth, lambda s: s.depth >= 4),
    ("positional array", lambda s: -s.positional, lambda s: s.positional > 0),
    ("non-ASCII strings", lambda s: -s.non_ascii, lambda s: s.non_ascii > 0),
    ("colour and link escapes", lambda s: -s.escapes, lambda s: s.escapes > 0),
    (
        "negative numbers and long floats",
        lambda s: -s.signed_or_long,
        lambda s: s.signed_or_long > 0,
    ),
    ("non-finite number spelling", lambda s: -s.non_finite, lambda s: s.non_finite > 0),
)


class Planner:
    """Builds the list of files to capture and records why each was chosen."""

    def __init__(self, root: Path, identity: Identity, args: argparse.Namespace) -> None:
        self.root = root
        self.identity = identity
        self.args = args
        self.items: dict[Path, Item] = {}
        self.skipped: list[str] = []
        self.notes: list[str] = []  # plan-level, for the owner's eye; never a real name
        self._character_matched = False
        self._character_misses: list[tuple[str, str]] = []  # (flavor folder, why)
        self._verdicts: dict[Path, Verdict | None] = {}
        self._combat_logs_found: set[str] = set()  # --combat-log names found in some flavor
        self._crashes_found: set[str] = set()  # --crash names found in some flavor

    def add(
        self,
        flavor: Flavor | None,
        src: Path | None,
        note: str | None = None,
        *,
        max_lines: int | None = None,
    ) -> None:
        if src is None or not src.is_file() or src.is_symlink():
            return
        item = self.items.get(src)
        if item is None:
            item = Item(
                src=src,
                rel=PurePosixPath(src.relative_to(self.root).as_posix()),
                flavor=flavor.name if flavor else "(install root)",
                version=flavor.version if flavor else self._root_version(),
                kind=kind_of(src.name),
                max_lines=max_lines,
            )
            self.items[src] = item
        if note and note not in item.notes:
            item.notes.append(note)

    def _root_version(self) -> str:
        versions = sorted(set(build_versions(self.root).values()))
        return ", ".join(versions) if versions else "unknown"

    def verdict(self, src: Path) -> Verdict | None:
        """Trial-scrub a candidate once, however many rankings it appears in."""
        if src not in self._verdicts:
            item = Item(src, PurePosixPath(src.relative_to(self.root).as_posix()), "", "", "")
            try:
                outcome = process(item, self.identity, confirmed=self.args.confirm_free_text or ())
            except OSError as error:
                self._verdicts[src] = None
                self.skipped.append(f"{_scrubbed_label(item, self.identity)}: {_os_reason(error)}")
            else:
                verdict = Verdict(
                    str(outcome.label), tuple(outcome.problems), sv_stats(outcome.result.data)
                )
                self._verdicts[src] = verdict
                if verdict.problems:
                    self.skipped.append(f"{verdict.label}: {'; '.join(verdict.problems)}")
        return self._verdicts[src]

    def clean(self, src: Path) -> bool:
        verdict = self.verdict(src)
        return verdict is not None and not verdict.problems

    def first_clean(
        self,
        candidates: Iterable[Path],
        taken: set[Path],
        still_true: Callable[[SvStats], bool] = lambda s: True,
        label: str = "",
    ) -> Path | None:
        for candidate in candidates:
            if candidate in taken or not self.clean(candidate):
                continue
            verdict = self.verdict(candidate)
            assert verdict is not None
            if not still_true(verdict.stats):
                # e.g. the only non-ASCII bytes were the owner's name.
                self.skipped.append(f"{verdict.label}: no longer '{label}' once scrubbed")
                continue
            taken.add(candidate)
            return candidate
        return None

    # ── per flavor ──

    def plan_flavor(self, flavor: Flavor) -> None:
        self.add(flavor, child(flavor.folder, ".flavor.info"))
        self.add(flavor, descend(flavor.folder, "WTF", "Config.wtf"))

        account = self._pick(account_dirs(flavor.folder), self.args.account, "account")
        character: tuple[Path, ...] = ()
        if account is not None:
            for name in (*ACCOUNT_FILES, *ACCOUNT_CACHE_FILES):
                self.add(flavor, child(account, name))
            for pattern in ACCOUNT_GLOBS:
                for path in files(account):
                    lowered = path.name.casefold()
                    if PurePosixPath(lowered).match(pattern) and not lowered.endswith(OLD_SUFFIX):
                        self.add(flavor, path)
            units = character_units(account)
            wanted = self.args.character
            if wanted:
                key = _nfc(wanted).casefold()
                matching = [
                    u for u in units if key in {_nfc(n).casefold() for n in character_labels(u)}
                ]
                if units and not matching:
                    # A character lives in one flavor: only a miss in EVERY flavor
                    # stops the run (check_character).
                    self._character_misses.append(
                        (flavor.name, self._no_character(account, wanted))
                    )
                elif matching:
                    self._character_matched = True
                units = matching
            character = newest_unit(units) or ()
            candidates = unpaired_twins(character)
            if candidates:
                self.notes.append(
                    f"{flavor.name}: the chosen character's retail-style twin could not be "
                    f"paired ({candidates} candidate folders); no AddOns.txt is captured for it"
                )
            for name in (*CHARACTER_FILES, *CHARACTER_CACHE_FILES):
                for folder in character:
                    self.add(flavor, child(folder, name))

        self._plan_saved_variables(flavor, account, character)
        self._plan_tocs(flavor)
        self._plan_combat_logs(flavor)
        self._plan_crash_reports(flavor)

    def _plan_crash_reports(self, flavor: Flavor) -> None:
        """Each `--crash` name found directly under this flavor's Errors/ (M25-42)."""
        wanted = self.args.crash
        if not wanted:
            return
        by_name = {p.name: p for p in files(child(flavor.folder, "Errors"))}
        found = [name for name in dict.fromkeys(wanted) if name in by_name]
        for name in found:
            self.add(flavor, by_name[name], "crash report; requested with --crash")
        self._crashes_found.update(found)

    def check_crash_reports(self) -> None:
        """After every flavor is planned: stop if a `--crash` name was found in none."""
        for position, name in enumerate(self.args.crash or [], 1):
            if name not in self._crashes_found:
                raise CaptureError(
                    f"the {_ordinal(position)} --crash: no such file directly under "
                    "Errors/ in any captured flavor; nothing is captured"
                )

    def _plan_combat_logs(self, flavor: Flavor) -> None:
        """The newest non-empty log, or with `--combat-log` each named one found here."""
        present = files(child(flavor.folder, "Logs"))
        limit = self.args.log_lines
        note = f"first {limit} lines of the log"
        wanted = self.args.combat_log
        if not wanted:
            logs = [p for p in present if COMBAT_LOG_NAME_RE.fullmatch(p.name) and _size(p) > 0]
            log = newest(logs)
            self.add(flavor, log, note, max_lines=limit)
            return
        by_name = {p.name: p for p in present}  # exact: no case folding, no normal form
        found = [name for name in dict.fromkeys(wanted) if name in by_name]
        for name in found:
            self.add(flavor, by_name[name], f"{note}; requested with --combat-log", max_lines=limit)
        self._combat_logs_found.update(found)
        if not found:
            self.notes.append(f"{flavor.name}: --combat-log named no log here; none captured")

    def check_combat_logs(self) -> None:
        """After every flavor is planned: stop if a `--combat-log` name was found in none."""
        for position, name in enumerate(self.args.combat_log or [], 1):
            if name not in self._combat_logs_found:
                raise CaptureError(
                    f"the {_ordinal(position)} --combat-log: no such file directly under "
                    "Logs/ in any captured flavor; nothing is captured"
                )

    def check_character(self) -> None:
        """After every flavor is planned: stop if `--character` matched in none, else
        note each flavor with characters where it matched nothing."""
        if not self._character_misses:
            return
        if not self._character_matched:
            generic = "--character: no such character in this flavor"
            reasons = [why for _flavor, why in self._character_misses]
            raise CaptureError(next((why for why in reasons if why != generic), generic))
        for flavor, _why in self._character_misses:
            self.notes.append(f"{flavor}: --character matched no character here; skipped")

    def _no_character(self, account: Path, wanted: str) -> str:
        """Why `--character` matched nothing, without the real name."""
        key = _nfc(wanted).casefold()
        twins = [
            c
            for realm in realm_dirs(account)
            if not is_group(realm.name)
            for c in subdirs(realm)
            if _nfc(f"{realm.name}/{c.name}").casefold() == key
        ]
        if not twins:
            return "--character: no such character in this flavor"
        # Every retail-shaped folder that is not a unit is a twin nobody could be paired with.
        scrubbed = self.identity.scrub(wanted.encode("utf-8"))
        shown = "" if scrubbed.problems else f" {scrubbed.data.decode('utf-8', 'replace')}"
        return (
            f"--character: the retail-style twin{shown} could not be paired with a character; "
            "choose its <First>-<Second> folder instead"
        )

    def _pick(self, candidates: list[Path], wanted: str | None, what: str) -> Path | None:
        if wanted:
            for candidate in candidates:
                if _nfc(candidate.name).casefold() == _nfc(wanted).casefold():
                    return candidate
            if candidates:
                raise CaptureError(f"--{what}: no such {what} folder in this flavor")
        return newest(candidates)

    def _plan_saved_variables(
        self, flavor: Flavor, account: Path | None, character: Sequence[Path]
    ) -> None:
        pool: list[Path] = []
        for owner in (account, *character):
            if owner is not None:
                pool.extend(files(child(owner, SAVED_VARIABLES_DIR)))
        held = sorted({sv_stem(p.name).casefold() for p in pool if is_free_text_sv(p.name)})
        if held:
            # A count only: which addons are installed is not the note's business.
            self.notes.append(
                f"{flavor.name}: {len(held)} {FREE_TEXT_SV_LABEL} SavedVariables never picked "
                "automatically (--sv with --confirm-free-text to capture one)"
            )
        pool_auto = [p for p in pool if not is_free_text_sv(p.name)]
        lua = [p for p in pool_auto if p.name.casefold().endswith(".lua")]
        backups = [p for p in pool_auto if p.name.casefold().endswith(".lua.bak")]

        confirmed = {_nfc(n).casefold() for n in self.args.confirm_free_text or []}
        for name in self.args.sv or []:
            for path in pool:
                if path.name.casefold() == name.casefold():
                    note = "requested with --sv"
                    if is_free_text_sv(path.name):
                        if _nfc(path.name).casefold() not in confirmed:
                            continue  # run() stops before planning (check_free_text_svs)
                        note += f"; {FREE_TEXT_SV_LABEL}, confirmed with --confirm-free-text"
                    self.add(flavor, path, note)

        cap = self.args.max_sv_bytes
        raw: dict[Path, SvStats] = {}
        for path in lua:
            if 0 < _size(path) <= cap:
                try:
                    raw[path] = sv_stats(read_bytes(path))
                except OSError:
                    continue  # reported if and when it is trial-scrubbed
        taken: set[Path] = set()
        for label, rank, holds in SV_CATEGORIES:
            ranked = sorted((p for p, s in raw.items() if holds(s)), key=lambda p: rank(raw[p]))
            chosen = self.first_clean(ranked, taken, holds, label)
            if chosen is not None:
                verdict = self.verdict(chosen)
                assert verdict is not None
                after = verdict.stats
                self.add(
                    flavor, chosen, f"{label} ({after.size} bytes, nesting depth {after.depth})"
                )
        backup = self.first_clean(
            sorted((p for p in backups if 0 < _size(p) <= cap), key=_size), taken
        )
        self.add(flavor, backup, "previous write (.lua.bak)")

    def _plan_tocs(self, flavor: Flavor) -> None:
        addons = [
            d
            for d in subdirs(descend(flavor.folder, "Interface", "AddOns"))
            if not d.name.casefold().startswith(EXPORTED_ADDON_PREFIX)
        ]
        tocs = {d: [p for p in files(d) if p.name.casefold().endswith(".toc")] for d in addons}
        for name in self.args.toc or []:
            for addon, paths in tocs.items():
                if addon.name.casefold() == name.casefold():
                    for path in paths:
                        self.add(flavor, path, "requested with --toc")

        def bracketed(path: Path) -> bool:
            try:
                lines = read_bytes(path).splitlines()
            except OSError:
                return False
            return any(b"[" in line and not line.lstrip().startswith(b"#") for line in lines)

        taken: set[Path] = set()
        conditional = self.first_clean(
            (p for paths in tocs.values() for p in paths if bracketed(p)), taken
        )
        self.add(flavor, conditional, "bracketed load condition or variable")

        plain = [p[0] for p in tocs.values() if len(p) == 1 and not bracketed(p[0])]
        self.add(flavor, self.first_clean(plain, taken), "single-TOC addon")

        for paths in sorted((p for p in tocs.values() if len(p) >= 2), key=len):
            group = [p for p in paths if p not in taken][:3]
            if len(group) >= 2 and all(self.clean(p) for p in group):
                for path in group:
                    taken.add(path)
                    self.add(flavor, path, f"multi-TOC addon ({len(paths)} TOC files)")
                break


# ─── processing one file ─────────────────────────────────────────────────────


@dataclass
class Outcome:
    item: Item
    dest: PurePosixPath  # relative to --out/<platform>, pseudonymised
    result: ScrubResult
    problems: list[str]
    path_rewritten: bool = False
    review_cvars: tuple[str, ...] = ()
    other_players: int = 0  # distinct other players pseudonymised in this file
    timestamps_shifted: bool = False  # a combat log whose timestamps and name were moved

    @property
    def label(self) -> PurePosixPath:
        """The path as it may be printed: withheld if the path itself is the problem."""
        if any(p.startswith(("in path", "unsafe path")) for p in self.problems):
            return PurePosixPath(self.dest.parts[0], "<path withheld>")
        return self.dest


def _os_reason(error: OSError) -> str:
    """An OS error without its message: the message quotes the real path."""
    return f"unreadable ({type(error).__name__})"


def _scrubbed_label(
    item: Item, identity: Identity, shift: TimeShift | None = None
) -> PurePosixPath:
    dest, problems = identity.scrub_path(item.rel)
    withhold = problems or _path_refusals(item.rel, dest)
    moved = _shifted_dest(dest, kind_of(item.rel.name), shift)
    if withhold or moved is None:
        return PurePosixPath(dest.parts[0], "<path withheld>")
    return moved


def _third_party(rel: PurePosixPath) -> bool:
    """A `.toc` anywhere, or anything under `<flavor>/Interface/AddOns/`, in any casing."""
    return rel.name.casefold().endswith(".toc") or (
        len(rel.parts) > 3 and tuple(p.casefold() for p in rel.parts[1:3]) == ADDON_TREE
    )


def _path_refusals(rel: PurePosixPath, dest: PurePosixPath) -> list[str]:
    """Path problems that come from WHERE a rewrite landed, not from what survived it."""
    if _third_party(rel) and dest != rel:
        return [f"in path: {THIRD_PARTY_LABEL}"]
    if kind_of(rel.name) == "savedvariables" and dest.name != rel.name:
        return [f"in path: {ADDON_FILE_NAME_LABEL}"]
    return []


def process(
    item: Item,
    identity: Identity,
    kinds: dict[str, str] | None = None,
    others: OtherPlayers | None = None,
    locations: UnitGuids | None = None,
    shift: TimeShift | None = None,
    confirmed: Collection[str] = (),
    players: OtherPlayers | None = None,
) -> Outcome:
    """Scrub one file. `others` (--pseudonymise-other-players) applies to a combat log only.

    `players` is the run's registry of invented player GUIDs, which a
    lab-addon file numbers from (labaddon_other_guids); `run` passes the
    same object as `others` when that flag is given, so a combat log and a
    lab-addon file never give one placeholder to two players. Without
    either, the file is numbered on its own.

    `confirmed` is the run's `--confirm-free-text` names: a crew book with
    chat (crew_chat_problems) is refused unless it names the file.

    `locations` is the run's UnitGuids registry, applied to every combat log
    whatever the flags; without one, the file gets a registry of its own.
    `shift` is the run's TimeShift: `run` always passes one, and every combat
    log's timestamps and file-name stamp move by it; without one (direct
    calls in tests) timestamps are left as they are."""
    original = read_bytes(item.src, item.max_lines)
    name = item.src.name.casefold()
    config = name in CONFIG_NAMES
    kind = kind_of(name)
    dest, path_problems = identity.scrub_path(item.rel)
    path_rewritten = dest != item.rel
    moved = _shifted_dest(dest, kind, shift)
    if moved is None:
        path_problems.append(LOG_NAME_UNSHIFTABLE_LABEL)
    else:
        dest = moved
    if sqlite := sqlite_problems(original):
        # By content, for every file kind and name: no SQLite file is captured
        # (wowlab's crew database, its copies and journals among them).
        return Outcome(item, dest, ScrubResult(b"", (), tuple(sqlite)), [*sqlite, *path_problems])
    if kind == "combatlog" and (binary := _log_content_refusals(original)):
        # Not a plain-text log: nothing below could scrub it, so nothing runs.
        problems = [*binary, *path_problems]
        return Outcome(item, dest, ScrubResult(b"", (), tuple(binary)), problems)
    if kind == "crash-report" and (binary := _crash_content_refusals(original)):
        problems = [*binary, *path_problems]
        return Outcome(item, dest, ScrubResult(b"", (), tuple(binary)), problems)
    units = others.units(original, identity) if others is not None and kind == "combatlog" else None
    if units is None:
        # A lab-addon file (M20-13): another player's GUID, a crafter's in an
        # item link, gets an invented GUID instead of refusing the file.
        units = labaddon_other_guids(original, identity, players if players is not None else others)
    located = (locations or UnitGuids()).scan(original) if kind == "combatlog" else None
    stamped = shift.scan(original) if shift is not None and kind == "combatlog" else None
    countries = country_scan(original) if kind == "build-info" else None
    result = identity.scrub(
        original,
        blank_cvars=config,
        toc=name.endswith(".toc"),
        others=units,
        unit_guids=located.edits if located is not None else (),
        timestamps=stamped.edits if stamped is not None else (),
        country_tags=countries.edits if countries is not None else (),
        bare_guids=name == CHARACTER_LIST_NAME,
        honorbound=honorbound_scan(original) if name == MACROS_NAME else (),
        outside=crash_home_edits(original) if kind == "crash-report" else (),
    )
    kept_whole: list[str] = []  # files an identity match refuses rather than rewrites
    if result.edits and (_third_party(item.rel) or kind == "addons-txt"):
        label = ADDON_LIST_LABEL if kind == "addons-txt" else THIRD_PARTY_LABEL
        kept_whole.append(f"{label} x{len(result.edits)}")  # no offset: see ADDON_TREE
    elif kind == "crash-report" and (
        named := [e for e in result.edits if e.reason not in CRASH_REWRITTEN]
    ):
        # Only the App: line's home folder is rewritten; a report that names
        # the account or the owner's GUID is not captured. Count only.
        kept_whole.append(f"{CRASH_IDENTITY_LABEL} x{len(named)}")
    elif result.edits and kind == "edit-mode-cache":
        kept_whole.append(
            _located_at(LAYOUT_NAME_LABEL, original, [e.offset for e in result.edits])
        )
    else:
        if result.embedded:
            kept_whole.append(f"{EMBEDDED_LABEL} x{result.embedded}")  # no offset: see ADDON_TREE
        if kind == "combatlog":
            stray = identity.stray_in_combat_log(
                original, result.edits, units.fields if units is not None else ()
            )
            if stray:
                kept_whole.append(f"{COMBAT_LOG_TEXT_LABEL} x{stray}")  # no offset: public text
        if located is not None and located.unclassified:
            # Count only: the token may be an identifier, and its offset points at it.
            kept_whole.append(f"{UNIT_GUID_UNCLASSIFIED_LABEL} x{located.unclassified}")
        if stamped is not None:
            # Counts only: an offset would say which line kept its real time.
            for count, label in (
                (stamped.unstamped, UNSTAMPED_LABEL),
                (stamped.unverified, UNVERIFIED_STAMP_LABEL),
                (stamped.unshiftable, UNSHIFTABLE_LABEL),
                (stamped.suffix_changes, SUFFIX_CHANGE_LABEL),
                (stamped.record_times, RECORD_TIME_LABEL),
            ):
                if count:
                    kept_whole.append(f"{label} x{count}")
        if units is not None:
            # Counts only: an offset into public text would point at the name.
            if units.unpaired:
                kept_whole.append(f"{OTHER_GUID_LABEL} x{units.unpaired}")
            leaked, uncheckable = units.leaks(result)
            if leaked:
                kept_whole.append(f"{OTHER_NAME_LABEL} x{leaked}")
            if uncheckable:
                kept_whole.append(f"{OTHER_UNCHECKABLE_LABEL} x{uncheckable}")
    if countries is not None:
        # Counts only: an offset would point at the country.
        kept_whole.extend(f"{label} x{count}" for label, count in countries.unplaced)
    if kind == "crash-report":
        kept_whole.extend(crash_problems(original, result.data))
    if name == MACROS_NAME and (unreplaced := honorbound_unreplaced(result.data)):
        # Count only: an offset would point at the hash.
        kept_whole.append(f"{HONORBOUND_UNREPLACED_LABEL} x{unreplaced}")
    # Any SavedVariables-named file, `.lua.old` and `.lua~` too (`name` is folded).
    lua_text = kind == "savedvariables" or ".lua" in name
    if lua_text and (free := free_text_offsets(result.data)):
        # A note, never a refusal: the owner reads these strings before publishing.
        free_note = _located_at(FREE_TEXT_LABEL, result.data, free)
        result = with_fields(result, notes=(*result.notes, free_note))
    path_problems = [*path_problems, *_path_refusals(item.rel, dest)]
    if kinds and dest.parts[0] in kinds:
        # The index files fixtures under <platform>/<flavor-kind>/, not the folder name.
        dest = PurePosixPath(kinds[dest.parts[0]], *dest.parts[1:])
    review: tuple[str, ...] = ()
    if config:
        blanked = {c.casefold() for c in identity.cvars}
        found = (
            m.group(1).decode("ascii", errors="replace") for m in SET_NAME_RE.finditer(result.data)
        )
        review = tuple(
            dict.fromkeys(
                n for n in found if REVIEW_CVAR_RE.search(n) and n.casefold() not in blanked
            )
        )
    # The bytes that would be written, checked again: the scrub only replaces
    # identity, but the gate holds on what leaves, not on what came in.
    problems = [
        *result.problems,
        *kept_whole,
        *sqlite_problems(result.data),
        *crew_chat_problems(result.data, item.src.name, confirmed),
        *path_problems,
    ]
    other_players = len(units.guids) if units is not None else 0
    return Outcome(
        item, dest, result, problems, path_rewritten, review, other_players, stamped is not None
    )


def describe_bytes(data: bytes) -> list[str]:
    notes: list[str] = []
    if data.startswith(b"\xef\xbb\xbf"):
        notes.append("UTF-8 BOM")
    crlf = data.count(b"\r\n")
    lf = data.count(b"\n") - crlf
    cr = data.count(b"\r") - crlf
    endings = [name for name, n in (("CRLF", crlf), ("LF", lf), ("CR", cr)) if n]
    if endings:
        notes.append(("mixed " if len(endings) > 1 else "") + " and ".join(endings))
    if data.startswith((b"\n", b"\r\n")):
        notes.append("leading blank line")
    if data and not data.endswith((b"\n", b"\r")):
        notes.append("no trailing newline")
    if b"COMBATANT_INFO" in data:
        notes.append("has COMBATANT_INFO")
    return notes


def provenance_row(outcome: Outcome, platform: str, captured_by: str, consent: str) -> str:
    result = outcome.result
    scrub = [
        f"{label}: {result.count(reason)}"
        for reason, label in (
            ("identity", "identity-rewritten"),
            ("home-path", "home-path-rewritten"),
            ("cvar", "cvars-blanked"),
            ("guid", "guids-rewritten"),
            ("unit-guid", "unit-guids-rewritten"),
            ("geoip", "geoip-country-replaced"),
            ("acct", "acct-country-replaced"),
            (HONORBOUND_REASON, "honorbound-hash-replaced"),
        )
        if result.count(reason)
    ]
    if outcome.other_players:
        scrub.append(f"other-players-pseudonymised: {outcome.other_players}")
    if outcome.timestamps_shifted:
        scrub.append(TIMESTAMPS_SHIFTED)
    if result.embedded:
        scrub.append(f"embedded: {result.embedded}")
    if outcome.path_rewritten and not result.count("identity"):
        scrub.insert(0, "identity-rewritten: path only")
    cells = [
        f"`{PurePosixPath(platform) / outcome.dest}`",
        outcome.item.kind,
        outcome.item.flavor,
        outcome.item.version,
        platform,
        captured_by,
        consent,
        "; ".join(scrub) or "none",
        "; ".join([*outcome.item.notes, *describe_bytes(result.data)]),
    ]
    return "| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |"


# ─── identity discovery ──────────────────────────────────────────────────────

# The CVars whose values join the identity map: group 1 the name, group 2 the
# value. `accountList` is blanked but not harvested: its separator is not in
# the format reference and no unblanked capture shows it (M13-55, [verify]).
# What an accountName piece may hold once everything but letters and digits is
# trimmed from its ends. Anything else inside it (`Jo.Al`, `a|b`) would stay in
# the hunted token, so the bare name would match nothing: the capture stops.
_ACCOUNT_VALUE_INNER = frozenset(" -'_#")
_HARVEST_RE = re.compile(
    _LINE_START + rb'SET[ \t]+(lastCharacterGuid|accountName)[ \t]+"([^"\r\n]*)"',
    re.IGNORECASE,
)


def _trim_account_piece(text: str) -> str:
    """`text` without anything but letters and digits at either end (quotes,
    guillemets, `|`, `.`, `!` around a name beside an email address). Fails
    closed: a piece that still holds anything outside letters, digits and
    `_ACCOUNT_VALUE_INNER` stops the capture."""
    start, end = 0, len(text)
    while start < end and not text[start].isalnum():
        start += 1
    while end > start and not text[end - 1].isalnum():
        end -= 1
    piece = text[start:end]
    if any(not c.isalnum() and c not in _ACCOUNT_VALUE_INNER for c in piece):
        raise CaptureError(
            f"an accountName value holds a character other than a letter, a digit or "
            f"one of {''.join(sorted(_ACCOUNT_VALUE_INNER))!r} inside a name, so its "
            "spellings cannot be hunted safely; nothing is captured"
        )
    return piece


def _own_guid_arg(value: str) -> bytes:
    """A `--own-guid` value as `Player-<n>-<hex>`: the prefix is added when it is
    missing (M16-128 security review: a bare value was silently ignored).
    Anything else stops the run, without echoing the value."""
    raw = value.strip().encode("utf-8", errors="replace")
    if GUID_RE.fullmatch(raw):
        return raw
    if BARE_GUID_RE.fullmatch(raw):
        return b"Player-" + raw
    raise CaptureError(
        "an --own-guid value is not a Player GUID (`Player-<realm-id>-<hex>`, or the "
        "same without `Player-`); the value is not shown"
    )


def discover_identity(root: Path, flavors: Sequence[Flavor], args: argparse.Namespace) -> Identity:
    """The identity map of the whole install: what the scrub rewrites and refuses.

    Since the ADR-0019 amendment of 2026-10-17 (M13-49) that is the account
    folders, the `--extra-name` strings and the owner's own player GUIDs (and
    the digits-only group folders, as path-only numbers); since M13-55 also
    each `accountName` value a config file holds, as an account (an email
    address in it is left out: the email refusal already stops it everywhere).
    Character names,
    realm names and the second name of a `<First>-<Second>` folder are
    public and pass through as they are; the character and realm folders are
    still walked, because their config files hold the owner's
    `lastCharacterGuid` and their names tell the owner's own unit names in a
    combat log apart from everyone else's.
    """
    accounts: set[str] = set()
    pairs: set[tuple[str, str]] = set()  # (character, realm) folders that exist
    # For the chat check: a grouped folder's second name is not a realm.
    own_characters: set[tuple[str, str | None]] = set()
    groups: set[str] = set()  # the digits-only folders
    configs: list[Path] = []
    lists: list[Path] = []  # character-list-order.txt: own GUIDs without `Player-`

    # Every folder under the root that has WTF/Account, whether or not it is
    # still an installed flavor: an uninstalled product leaves WTF/ behind, and
    # a file in one flavor can name a character that lives in another.
    #
    # Listed strictly. The lenient `children()` turns an unlistable folder into
    # an empty one, and here that would mean a shorter identity map (an
    # account folder or an own GUID missed) and files captured with them still in them.
    def listed(directory: Path) -> list[Path]:
        try:
            return sorted(directory.iterdir(), key=lambda p: p.name)
        except OSError as error:
            raise CaptureError(
                "a folder between the install root and WTF/Account/<account>/<realm>/<character> "
                f"could not be listed ({type(error).__name__}); the identity map would be "
                "incomplete, so nothing is captured"
            ) from None

    def folders(entries: Iterable[Path]) -> list[Path]:
        return [p for p in entries if p.is_dir() and not p.is_symlink()]

    def named(entries: Iterable[Path], name: str) -> Path | None:
        return next((p for p in folders(entries) if p.name.casefold() == name.casefold()), None)

    def config_files(entries: Iterable[Path]) -> list[Path]:
        return [p for p in entries if p.name.casefold() in CONFIG_NAMES and p.is_file()]

    def no_link(entries: Iterable[Path], name: str, where: str) -> None:
        """Refuse a symlinked `WTF/` or `WTF/Account/` (M13-61).

        The walk above skips a symlinked folder, but the planner's `child()`
        and `descend()` follow one, so the files under it would be captured
        with their account folders and `accountName` values never harvested.
        Every case spelling counts: the planner takes the first in name order.
        The link's target is never printed: it is a path outside the install.
        """
        if any(p.name.casefold() == name.casefold() and p.is_symlink() for p in entries):
            raise CaptureError(
                f"{where} is a symbolic link. The identity map is built only from real "
                "folders inside the install, so the files under the link would be captured "
                "unscrubbed; nothing is captured. To capture a WTF folder kept elsewhere "
                "(for example one synced between machines), copy `.build.info` and the flavor "
                "folders into a new folder with a copy that follows links (such as `cp -RL`), "
                "and pass that folder as --root"
            )

    for folder in folders(listed(root)):
        in_folder = listed(folder)
        no_link(in_folder, "WTF", f"{folder.name}/WTF")
        wtf = named(in_folder, "WTF")
        if wtf is None:
            continue
        in_wtf = listed(wtf)
        no_link(in_wtf, "Account", f"{folder.name}/WTF/Account")
        configs.extend(config_files(in_wtf))
        account_root = named(in_wtf, "Account")
        for account in folders(listed(account_root)) if account_root else []:
            if account.name.casefold() == SAVED_VARIABLES_DIR.casefold():
                continue  # WTF/Account/SavedVariables/ is not an account
            accounts.add(account.name)
            in_account = listed(account)
            configs.extend(config_files(in_account))
            lists.extend(
                p for p in in_account if p.name.casefold() == CHARACTER_LIST_NAME and p.is_file()
            )
            for realm in folders(in_account):
                if realm.name.casefold() == SAVED_VARIABLES_DIR.casefold():
                    continue
                if is_group(realm.name):
                    # A grouping level, not a realm: its children are `<First>-<Second>`,
                    # a first and a second name, both chosen by the player.
                    groups.add(realm.name)
                    for character in folders(listed(realm)):
                        split = split_character_folder(character.name)
                        if split is not None:
                            pairs.add(split)
                            own_characters.add((split[0], None))
                        configs.extend(config_files(listed(character)))
                    continue
                for character in folders(listed(realm)):
                    pairs.add((character.name, realm.name))
                    own_characters.add((character.name, realm.name))
                    configs.extend(config_files(listed(character)))

    guids: set[bytes] = {_own_guid_arg(g) for g in args.own_guid or []}
    account_names: set[str] = set()
    for config in configs:
        try:
            data = read_bytes(config)
        except OSError as error:
            raise CaptureError(
                f"a Config.wtf or config-cache.wtf could not be read ({type(error).__name__}); "
                "its lastCharacterGuid and accountName would be missing from the identity "
                "map, so nothing is captured"
            ) from None
        for m in _HARVEST_RE.finditer(data):
            value = m.group(2)
            if m.group(1).lower() == b"lastcharacterguid":
                if GUID_RE.fullmatch(value):
                    guids.add(value)
                continue
            # An email address is left to the email refusal, which stops it in
            # every file; whatever else the value holds (`Real Name <a@b.c>`) is
            # hunted, each piece around an address on its own.
            for raw in EMAIL_RE.split(value):
                try:
                    text = unicodedata.normalize("NFC", raw.decode("utf-8"))
                except UnicodeDecodeError:
                    raise CaptureError(
                        "an accountName value in a config file is not UTF-8, so it cannot be "
                        "added to the identity map; nothing is captured"
                    ) from None
                piece = _trim_account_piece(text)
                if piece:
                    account_names.add(piece)

    for order in lists:
        try:
            data = read_bytes(order)
        except OSError as error:
            raise CaptureError(
                f"a {CHARACTER_LIST_NAME} could not be read ({type(error).__name__}); the "
                "character GUIDs it lists would be missing from the identity map, so nothing "
                "is captured"
            ) from None
        guids.update(b"Player-" + m.group(0) for m in BARE_GUID_RE.finditer(data))

    own: set[tuple[bytes, bytes]] = set()
    for character_name, realm_name in pairs:
        for normal in ("NFC", "NFD"):
            name = unicodedata.normalize(normal, character_name).encode("utf-8")
            own.update((name, form.encode("utf-8")) for form in _realm_forms(realm_name))

    def is_own(unit: bytes) -> bool:
        """`Name-Realm` or `Name-Realm-REGION`, both halves matching one character folder."""
        name, _, rest = unit.partition(b"-")
        return (name, rest) in own or (name, rest.rpartition(b"-")[0]) in own

    for flavor in flavors:
        for log in files(child(flavor.folder, "Logs")):
            if kind_of(log.name) != "combatlog":
                continue
            try:
                head = read_bytes(log, args.log_lines)
            except OSError:
                continue
            guids.update(m.group(1) for m in GUID_NAME_RE.finditer(head) if is_own(m.group(2)))

    return Identity(
        accounts=accounts,
        extras=args.extra_name or [],
        guids=guids,
        cvars=(*IDENTITY_CVARS, *(args.blank_cvar or [])),
        show_names=args.show_map,
        groups=groups,
        account_names=account_names,
        own_characters=own_characters,
    )


# ─── one file from outside an install (M22-25) ───────────────────────────────

# `--file PATH --source NAME` captures one file that lives outside any install,
# such as an addon manager's records (WowUp's `addons.json`, CurseForge's
# `AddonGameInstance.json`), into `<out>/<source>/<platform>/<file name>`. The
# same detectors run on it as on an install's files, with the same refusal on
# anything left over (Identity.scrub: an email address, a home path with a login
# in it, a BattleTag, an unmapped GUID, an identity string). With `--root`, the
# identity map is the install's (its account folders, `accountName` values and
# the owner's GUIDs, as discover_identity builds it); nothing is captured from
# that install. Without it, the map is `--extra-name` and `--own-guid` alone.
#
# What only such a file holds, the tool rewrites itself, byte for byte, never
# parsing the file (OutsideScan):
# - the value of a per-user link token in a URL query (`?link=`, WowUp's Wago
#   download links; LINK_TOKEN_RE) becomes LINK_PLACEHOLDER;
# - the value of a JSON key naming an app install, a game instance or an
#   account (APP_ID_KEY_RE: WowUp's `install_id`, CurseForge's `guid`,
#   `gameInstanceID` and `SyncProfileID`) gets a stand-in: a text value of
#   APP_ID_ANYWHERE_MIN characters or more everywhere it appears, a number
#   or a shorter text under its key only (one found anywhere else refuses
#   the file, since it cannot be told from a size, a count or part of a
#   word); a value of another shape under such a key refuses the file;
# - this machine's home folder, in each spelling `home_forms` gives, becomes
#   OUTSIDE_HOME (`/Volumes/Labdisk`, or `D:\Labdisk` for a home with a drive
#   letter), spelled the same way. Any other home folder still refuses.
#
# Two edits that overlap refuse the file rather than leave half of one.
#
# Refused before anything is read: a path that is a link or not a regular file
# (checked again after the read; read_outside), one past `--max-bytes`, a file
# inside an install, an `--out` inside one (both checked on the path with its
# links resolved, and on every folder above), and a file any of whose folders
# below the home folder, or whose own name, suggests a secret
# (OUTSIDE_SECRET_WORDS: a token, cookie, login, credentials, session or
# browser-storage file is never opened). Refused after reading: an SQLite
# file, a compressed, NUL-holding or non-UTF-8 file (the detectors read
# text), a JSON `\u` escape of a printable character (ESCAPE_RE: the
# detectors read raw bytes, and `\u0040` would hide the `@` of an address),
# a JSON key that names a secret (SECRET_KEY_WORDS), a signed token (JWT_RE),
# a percent-encoded home path (PERCENT_HOME_RE), more distinct text ids than
# APP_ID_TEXT_MAX,
# and a file name the scrub would change (an app's file name is public). The
# provenance row says the file came from outside an install, with its size,
# modification time and SHA-256 before the scrub.

OUTSIDE_MAX_BYTES = 64 * 1024 * 1024
OUTSIDE_HOME = "/Volumes/Labdisk"
OUTSIDE_HOME_DRIVE = "D:\\Labdisk"
OUTSIDE_SECRET_WORDS = (
    "sensitive",
    "token",
    "cookie",
    "credential",
    "login",
    "secret",
    "password",
    "passwd",
    "auth",
    "session",
    "keychain",
    "private",
    # A browser profile's storage (an Electron app's user-data folder holds one).
    "storage",
    "indexeddb",
    "leveldb",
    "updaterid",
    "local state",
    ".db",
)
# The words of a JSON key (split at case changes, `_`, `-` and spaces) that
# name a secret: a key holding one refuses the file.
SECRET_KEY_WORDS = frozenset(
    {
        "sensitive",
        "token",
        "tokens",
        "cookie",
        "cookies",
        "credential",
        "credentials",
        "login",
        "logins",
        "secret",
        "secrets",
        "password",
        "passwords",
        "passwd",
        "auth",
        "authorization",
        "authentication",
        "bearer",
        "session",
        "sessions",
        "keychain",
        "private",
        "apikey",
        "jwt",
    }
)
SECRET_KEY_LABEL = "JSON key that names a secret"
_JSON_KEY_RE = re.compile(rb'"((?:[^"\\\r\n]|\\.){1,256})"[ \t\r\n]*:')
_KEY_WORD_RE = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")
# A JSON Web Token: a signed token, whatever key it is under.
JWT_RE = re.compile(rb"eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.")
JWT_LABEL = "signed token (JWT)"
# A JSON `\u` escape of a printable ASCII character (0x20 to 0x7F). JSON may
# write any character so, and the detectors match raw bytes. An escaped
# backslash followed by `u00..` matches too: the file is refused either way.
ESCAPE_RE = re.compile(rb"\\u00[2-7][0-9A-Fa-f]")
ESCAPE_LABEL = "JSON \\u escape of a printable character (the detectors read raw bytes)"
OVERLAP_LABEL = "two replacements that overlap"
# The query parameters whose value is a per-user, server-issued token. `link`
# is WowUp's (its Wago download addresses, 424 characters, seen 2026-11-23);
# the rest are the common names of signed or keyed addresses.
LINK_TOKEN_RE = re.compile(
    rb"([?&](?i:link|token|access_token|auth|key|apikey|api_key|sig|signature|"
    rb"x-amz-signature|x-amz-credential|x-amz-security-token)=)([^\"'&#\s\\<>]+)"
)
LINK_PLACEHOLDER = b"REDACTED"
LINK_LABEL = "per-user link token not blanked"
# A JSON key whose value names this app install, a game instance or an
# account: WowUp's `install_id` (sent with its telemetry when that is on),
# CurseForge's `guid`, `GameInstanceGuid` and `gameInstanceID` (its id for
# the game folder, which its SavedVariables sync sends) and `SyncProfileID`
# and `syncProfileID` (the server's id of the account's sync), and the usual
# names of a user or account id. Group 2 is the value: a JSON string, an
# integer or `null`, each followed by the next JSON delimiter; None when the
# value has any other shape (a float, an object), which refuses the file.
APP_ID_KEY_RE = re.compile(
    rb'"((?i:install_?id|sync_?profile_?id|user_?id|account_?id|member_?id|twitch_?id|'
    rb'game_?instance_?(?:id|guid)|guid))"[ \t\r\n]*:[ \t\r\n]*'
    rb'("(?:[^"\\\r\n]|\\.)*"|-?[0-9]+(?=[ \t\r\n]*[,}\]])|null(?=[ \t\r\n]*[,}\]]))?'
)
APP_ID_SHAPE_LABEL = "app or account id in a shape the tool does not replace"
# A text id this long is replaced wherever it appears (a UUID is 36); a
# shorter one, like a number, only under its key, and refuses elsewhere.
APP_ID_ANYWHERE_MIN = 8
# A manager's file holds one or two distinct ids (the owner's CurseForge file:
# one GUID, one sync id). Past this many distinct text ids the file is refused
# unscanned: the one pass over them grows with their count.
APP_ID_TEXT_MAX = 64
APP_ID_TOO_MANY_LABEL = "more distinct app or account ids than a manager's file holds"
# A home folder written with its separators percent-encoded (`%2FUsers%2F`),
# which the home-path detector, reading raw bytes, cannot see.
PERCENT_HOME_RE = re.compile(
    rb"(?i)%2F(?:Users|home|Documents(?:%20|\+| )and(?:%20|\+| )Settings)%2F|"
    rb"%5C(?:Users|Documents(?:%20|\+| )and(?:%20|\+| )Settings)%5C"
)
PERCENT_HOME_LABEL = "percent-encoded home path"
APP_ID_LABEL = "app or account id not replaced"
APP_ID_ELSEWHERE_LABEL = "app or account id found outside its key"
_APP_ID_TEXT = b"00000000-0000-4000-8000-%012d"
_APP_ID_NUMBER = b"%d"
OUTSIDE_NAME_LABEL = "file name the scrub would change"
OUTSIDE_ROW_FLAVOR = "n/a (outside an install)"
OUTSIDE_ROW_VERSION = "n/a (not a client file)"


def _home_pairs(home: str) -> list[tuple[bytes, bytes]]:
    """(this machine's home in one spelling, the stand-in spelled the same
    way), longest first: as given, with `/`, with `\\`, and with `\\` doubled
    (as JSON writes it)."""
    drive = re.match(r"[A-Za-z]:", home) is not None
    stand_in = OUTSIDE_HOME_DRIVE if drive else OUTSIDE_HOME
    pairs: list[tuple[bytes, bytes]] = []
    spellings: tuple[Callable[[str], str], ...] = (
        lambda text: text,
        lambda text: text.replace("\\", "/"),
        lambda text: text.replace("/", "\\"),
        lambda text: text.replace("/", "\\").replace("\\", "\\\\"),
    )
    for spell in spellings:
        real = spell(home).rstrip("\\/")
        if not [p for p in re.split(r"[\\/]", real) if p and not re.fullmatch(r"[A-Za-z]:", p)]:
            continue  # a root names nobody
        pair = (real.encode("utf-8", "surrogatepass"), spell(stand_in).encode("utf-8"))
        if pair not in pairs:
            pairs.append(pair)
    return sorted(pairs, key=lambda pair: -len(pair[0]))


@dataclass(frozen=True)
class OutsideScan:
    """The edits only a file from outside an install needs, against its
    original bytes, and what must not survive them."""

    edits: tuple[tuple[int, int, bytes, str], ...]
    stand_ins: frozenset[bytes]  # every app or account id stand-in issued
    # Real ids replaced under their key only (numbers, and text shorter than
    # APP_ID_ANYWHERE_MIN): refused anywhere else.
    keyed: frozenset[bytes]
    dropped: int  # edits dropped for overlapping another: refuses the file
    odd_shapes: int  # app or account id values of another shape: refuses the file
    too_many: int = 0  # distinct text ids past APP_ID_TEXT_MAX: refuses the file


def _no_overlaps(
    edits: list[tuple[int, int, bytes, str]],
) -> tuple[list[tuple[int, int, bytes, str]], int]:
    """The edits in order, the longer one first where two start together,
    and how many were dropped for overlapping one kept."""
    kept: list[tuple[int, int, bytes, str]] = []
    dropped = 0
    for edit in sorted(set(edits), key=lambda e: (e[0], -(e[1] - e[0]), e[2], e[3])):
        if kept and edit[0] < kept[-1][1]:
            dropped += 1
        else:
            kept.append(edit)
    return kept, dropped


def outside_scan(data: bytes, home: str | None = None) -> OutsideScan:
    """Find the link tokens, app and account ids and this machine's home
    folder in `data` (OutsideScan). `home` defaults to this machine's."""
    edits: list[tuple[int, int, bytes, str]] = []
    for m in LINK_TOKEN_RE.finditer(data):
        if m.group(2) != LINK_PLACEHOLDER:
            edits.append((m.start(2), m.end(2), LINK_PLACEHOLDER, "link-token"))
    texts: dict[bytes, bytes] = {}  # replaced wherever they appear
    keyed: dict[bytes, bytes] = {}  # replaced under their key only
    odd = 0
    for m in APP_ID_KEY_RE.finditer(data):
        value = m.group(2)
        if value is None:
            odd += 1
            continue
        quoted = value.startswith(b'"')
        inner = value[1:-1] if quoted else value
        if not inner or value == b"null":
            continue
        if quoted and len(inner) >= APP_ID_ANYWHERE_MIN:
            if inner not in texts:
                texts[inner] = _APP_ID_TEXT % (len(texts) + len(keyed) + 1)
            continue
        if inner not in keyed:
            stand_in = _APP_ID_TEXT if quoted else _APP_ID_NUMBER
            keyed[inner] = stand_in % (len(texts) + len(keyed) + 1)
        edits.append((m.start(2) + quoted, m.end(2) - quoted, keyed[inner], "app-id"))
    too_many = len(texts) if len(texts) > APP_ID_TEXT_MAX else 0
    if texts and not too_many:
        # One pass for every text id, longest first.
        anywhere = re.compile(
            b"|".join(re.escape(t) for t in sorted(texts, key=lambda t: (-len(t), t)))
        )
        edits.extend(
            (m.start(), m.end(), texts[m.group(0)], "app-id") for m in anywhere.finditer(data)
        )
    end = _redact._HOME_END.encode("ascii")
    for real, stand_in in _home_pairs(str(Path.home()) if home is None else home):
        for m in re.finditer(re.escape(real) + end, data, re.IGNORECASE):
            edits.append((m.start(), m.end(), stand_in, "home-path"))
    # One pass of the scrub: no two edits may overlap. Where two do, the
    # file is refused (OVERLAP_LABEL): keeping either would leave part of the
    # other (the end of a login, the digits of an id).
    kept, dropped = _no_overlaps(edits)
    issued = frozenset([*texts.values(), *keyed.values()])
    return OutsideScan(tuple(kept), issued, frozenset(keyed), dropped, odd, too_many)


# What a keyed id is looked for as, after the scrub: a run of letters,
# digits and dots, or a piece of one between `-` and `_`.
_ID_TOKEN_RE = re.compile(rb"[0-9A-Za-z._\-]+")
_ID_PIECE_RE = re.compile(rb"[-_]")


def outside_leftovers(scrubbed: bytes, scan: OutsideScan) -> list[str]:
    """Why the scrubbed bytes still hold what OutsideScan replaces, or why
    the scan could not be trusted (overlapping edits, an id of another
    shape). Counts only: an offset would point at the token."""
    problems: list[str] = []
    if scan.dropped:
        problems.append(f"{OVERLAP_LABEL} x{scan.dropped}")
    if scan.too_many:
        problems.append(f"{APP_ID_TOO_MANY_LABEL} x{scan.too_many}")
    if scan.odd_shapes:
        problems.append(f"{APP_ID_SHAPE_LABEL} x{scan.odd_shapes}")
    links = sum(1 for m in LINK_TOKEN_RE.finditer(scrubbed) if m.group(2) != LINK_PLACEHOLDER)
    if links:
        problems.append(f"{LINK_LABEL} x{links}")
    kept = 0
    for m in APP_ID_KEY_RE.finditer(scrubbed):
        value = m.group(2)
        if value is None or value == b"null":
            continue
        inner = value[1:-1] if value.startswith(b'"') else value
        if inner and inner not in scan.stand_ins:
            kept += 1
    if kept:
        problems.append(f"{APP_ID_LABEL} x{kept}")
    wanted = {n.lstrip(b"-") for n in scan.keyed - scan.stand_ins}  # a stand-in is no one's id
    elsewhere = 0
    if wanted:
        plain = {n for n in wanted if _ID_TOKEN_RE.fullmatch(n)}
        for m in _ID_TOKEN_RE.finditer(scrubbed):
            token = m.group(0)
            pieces = {token, token.strip(b"."), *_ID_PIECE_RE.split(token)}
            if pieces & plain:
                elsewhere += 1
        # An id with any other character in it is looked for as it is.
        elsewhere += sum(scrubbed.count(n) for n in wanted - plain)
    if elsewhere:
        problems.append(f"{APP_ID_ELSEWHERE_LABEL} x{elsewhere}")
    return problems


def outside_text_refusals(data: bytes) -> list[str]:
    """What refuses a file from outside an install before any scrub: a JSON
    escape the detectors cannot see through, a key naming a secret, a JWT.
    Counts only."""
    problems: list[str] = []
    escapes = len(ESCAPE_RE.findall(data))
    if escapes:
        problems.append(f"{ESCAPE_LABEL} x{escapes}")
    keys = 0
    for m in _JSON_KEY_RE.finditer(data):
        key = m.group(1).decode("utf-8", errors="replace")
        words = {w.casefold() for w in _KEY_WORD_RE.findall(key)}
        words.add(re.sub(r"[^a-z0-9]", "", key.casefold()))
        if words & SECRET_KEY_WORDS:
            keys += 1
    if keys:
        problems.append(f"{SECRET_KEY_LABEL} x{keys}")
    homes = len(PERCENT_HOME_RE.findall(data))
    if homes:
        problems.append(f"{PERCENT_HOME_LABEL} x{homes}")
    jwts = len(JWT_RE.findall(data))
    if jwts:
        problems.append(f"{JWT_LABEL} x{jwts}")
    return problems


def _checked_parts(path: Path) -> tuple[str, ...]:
    """The names of `path` the secret check reads: those below this
    machine's home folder when it is inside it; otherwise every one but the
    root (and macOS's `/private`, which `/tmp` and `/var` resolve into)."""
    home = Path.home().resolve()
    if path.is_relative_to(home):
        return path.relative_to(home).parts
    parts = path.parts[1:]
    return parts[1:] if parts[:1] == ("private",) else parts


def _secret_named(*paths: Path) -> bool:
    """Whether any folder below the home folder, or the file's own name,
    suggests a secret, in any of `paths` (as typed and with links resolved)."""
    return any(
        word in _fold(name)
        for path in paths
        for name in _checked_parts(path)
        for word in OUTSIDE_SECRET_WORDS
    )


def _in_an_install(path: Path) -> bool:
    """Whether `path` or a folder above it is an install root (holds
    `.build.info`)."""
    return any(child(folder, ".build.info") is not None for folder in (path, *path.parents))


def read_outside(path: Path, limit: int) -> tuple[bytes, float]:
    """The bytes of the regular file `path`, read-only, and its modification
    time. Raises CaptureError, never quoting the path, for a link (never
    followed), anything that is not a regular file (a FIFO is refused before
    any open, so nothing waits on it), a file past `limit`, and a file that
    is not the same one after it was read (the link, FIFO and size checks
    are made again, against the same device and inode).

    The tool stays on its one read-only `open` (`read_bytes`) and does not
    import `os`, so the open itself cannot refuse a link or a FIFO: a file
    swapped for one in the moment between the check and the open would be
    followed, or waited on, and the check after the read refuses the first.
    The file is in the owner's own app folder, read on the owner's own
    machine."""

    def checked() -> tuple[int, int, int, float]:
        try:
            seen = path.lstat()
        except OSError as error:
            raise CaptureError(f"--file is {_os_reason(error)}") from None
        if stat.S_ISLNK(seen.st_mode):
            raise CaptureError(
                "--file is a symbolic link, which is never followed; nothing is captured"
            )
        if not stat.S_ISREG(seen.st_mode):
            raise CaptureError("--file is not a regular file; nothing is captured")
        if seen.st_size > limit:
            raise CaptureError(
                f"--file is larger than {limit} bytes (--max-bytes); nothing is captured"
            )
        return seen.st_dev, seen.st_ino, seen.st_size, seen.st_mtime

    before = checked()
    try:
        data = read_bytes(path, limit=limit + 1)
    except OSError as error:
        raise CaptureError(f"--file is {_os_reason(error)}") from None
    if len(data) > limit:
        raise CaptureError(
            f"--file is larger than {limit} bytes (--max-bytes); nothing is captured"
        )
    after = checked()
    if after[:2] != before[:2] or after[2] != len(data):
        raise CaptureError("--file changed while it was read; nothing is captured")
    return data, after[3]


def _outside_content_refusals(data: bytes) -> list[str]:
    problems: list[str] = []
    if data.startswith(_COMPRESSED_SIGNATURES):
        problems.append("file starts with a compressed-file signature")
    if b"\x00" in data:
        problems.append("file holds a NUL byte")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        problems.append("file is not valid UTF-8")
    return problems


@dataclass(frozen=True)
class OutsideOutcome:
    dest: PurePosixPath  # relative to --out: <source>/<platform>/<name>
    result: ScrubResult
    problems: list[str]
    size: int
    sha256: str
    written: str  # the file's modification time, local, ISO 8601


def process_outside(
    data: bytes,
    mtime: float,
    name: str,
    source: str,
    platform: str,
    identity: Identity,
    home: str | None = None,
) -> OutsideOutcome:
    """Scrub one file from outside an install: OutsideScan's edits and the
    identity map's, in one byte-level pass, then every detector over the
    result."""
    dest = PurePosixPath(source, platform, name)
    when = datetime.fromtimestamp(mtime).astimezone().isoformat(timespec="seconds")
    digest = hashlib.sha256(data).hexdigest()
    refused = [
        *sqlite_problems(data),
        *_outside_content_refusals(data),
        *outside_text_refusals(data),
    ]
    scrubbed_name, name_problems = identity.scrub_path(PurePosixPath(name))
    if scrubbed_name.name != name:
        name_problems.append(f"in path: {OUTSIDE_NAME_LABEL}")
    if refused:
        empty = ScrubResult(b"", (), tuple(refused))
        return OutsideOutcome(dest, empty, [*refused, *name_problems], len(data), digest, when)
    scan = outside_scan(data, home)
    result = identity.scrub(data, outside=scan.edits)
    problems = [
        *result.problems,
        *outside_leftovers(result.data, scan),
        *sqlite_problems(result.data),
        *name_problems,
    ]
    return OutsideOutcome(dest, result, problems, len(data), digest, when)


def _shown_source(path: Path) -> str:
    """Where the file was, as a provenance row may say it: under `~` when it
    is in this machine's home, withheld when a login would show."""
    text = str(path)
    if path.is_relative_to(Path.home()):
        text = "~/" + path.relative_to(Path.home()).as_posix()  # one spelling in a row
    return "<path withheld>" if HOME_RE.search(text.encode("utf-8", "surrogatepass")) else text


def outside_row(
    outcome: OutsideOutcome, src: Path, captured_by: str, consent: str, kind: str
) -> str:
    """The provenance row: the file is said to come from outside an install."""
    result = outcome.result
    scrub = [
        f"{label}: {result.count(reason)}"
        for reason, label in (
            ("link-token", "link-tokens-blanked"),
            ("app-id", "app-or-account-ids-replaced"),
            ("home-path", "home-path-rewritten"),
            ("identity", "identity-rewritten"),
            ("guid", "guids-rewritten"),
        )
        if result.count(reason)
    ]
    if result.embedded:
        scrub.append(f"embedded: {result.embedded}")
    notes = [
        f"from outside an install: `{_shown_source(src)}`, last written {outcome.written} "
        f"(file time), {outcome.size} bytes, sha256 {outcome.sha256} before the scrub; "
        f"{len(result.data)} bytes after; captured by `lab_capture.py --file`",
        *describe_bytes(result.data),
    ]
    cells = [
        f"`{outcome.dest}`",
        kind,
        OUTSIDE_ROW_FLAVOR,
        OUTSIDE_ROW_VERSION,
        outcome.dest.parts[1],
        captured_by,
        consent,
        "; ".join(scrub) or "none",
        "; ".join(notes),
    ]
    return "| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |"


_INSTALL_ONLY_OPTIONS = (
    ("flavor", "--flavor"),
    ("account", "--account"),
    ("character", "--character"),
    ("sv", "--sv"),
    ("confirm_free_text", "--confirm-free-text"),
    ("toc", "--toc"),
    ("combat_log", "--combat-log"),
    ("crash", "--crash"),
    ("pseudonymise_other_players", "--pseudonymise-other-players"),
    ("kind", "--kind"),
)


def run_outside(args: argparse.Namespace) -> int:
    """`--file`: capture one file from outside an install."""
    given = [flag for attr, flag in _INSTALL_ONLY_OPTIONS if getattr(args, attr)]
    if given:
        raise CaptureError(f"{', '.join(given)}: an install option, not for --file")
    source = args.source
    if source is None or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", source):
        raise CaptureError(
            "--file needs --source, the fixture folder it goes under: lower-case letters, "
            "digits, `-` and `_` (for example curseforge)"
        )
    platform = args.platform or default_platform()
    if platform is None:
        raise CaptureError(
            "--platform is required here: say which machine wrote this file (macos, windows)"
        )
    if not re.fullmatch(r"[A-Za-z0-9_-]+", platform):
        raise CaptureError("--platform must be a plain folder name")
    src = args.file.absolute()  # not resolved: a link must be seen as one
    # Its folders with their links resolved: the checks below read both.
    real = src.parent.resolve() / src.name
    out = args.out.resolve()
    if _secret_named(src, real):
        raise CaptureError(
            "--file: its name or a folder's name suggests a token, cookie, login, "
            "credentials, session or browser-storage file, which is never opened; "
            "nothing is captured"
        )
    if _in_an_install(src) or _in_an_install(real):
        raise CaptureError(
            "--file is inside an install (a folder above it holds .build.info); capture "
            "install files with --root; nothing is captured"
        )
    if _in_an_install(out):
        raise CaptureError(
            "--out is inside an install (it or a folder above it holds .build.info); the "
            "install is never written to (L1)"
        )
    if inside(out, src.parent.resolve()):
        raise CaptureError(
            "--out is inside the folder --file is in; that folder is never written to"
        )
    if args.root is not None:
        root = args.root.resolve()
        if not root.is_dir():
            raise CaptureError(f"--root {args.root} is not a directory")
        if inside(out, root):
            raise CaptureError("--out is inside the install; the install is never written to (L1)")
        identity = discover_identity(root, discover_flavors(root), args)
    else:
        identity = Identity(
            extras=args.extra_name or [],
            guids={_own_guid_arg(g) for g in args.own_guid or []},
            cvars=(*IDENTITY_CVARS, *(args.blank_cvar or [])),
            show_names=args.show_map,
        )
    data, mtime = read_outside(src, args.max_bytes)
    outcome = process_outside(data, mtime, src.name, source, platform, identity)
    mode = "DRY RUN, nothing will be written" if args.dry_run else f"writing under {out}"
    print(f"lab_capture: one file from outside an install; {mode}")
    print(
        f"identity map: {len(identity.names)} names, {len(identity.guids)} own GUIDs"
        + ("" if args.root is not None else " (no --root: --extra-name and --own-guid only)")
    )
    if args.show_map:
        for real, pseudonym in identity.names.items():
            print(f"  {real!r} -> {pseudonym!r}")
    shown = outcome.dest
    if any(p.startswith(("in path", "unsafe path")) for p in outcome.problems):
        shown = PurePosixPath(*outcome.dest.parts[:2], "<path withheld>")
    if outcome.problems:
        print(f"REFUSED  {shown}: {'; '.join(outcome.problems)}", file=sys.stderr)
        print("\n1 file REFUSED; nothing was written for it", file=sys.stderr)
        return 1
    target = out.joinpath(*outcome.dest.parts)
    if not inside(target.resolve(), out) or target.resolve() == src.resolve():
        print(f"REFUSED  {shown}: destination escapes --out", file=sys.stderr)
        return 1
    if (target.exists() or target.is_symlink()) and not args.reuse_out:
        raise CaptureError(
            f"{target} already exists; use an empty --out, or pass --reuse-out to write over it"
        )
    if target.is_symlink() or (target.exists() and not target.is_file()):
        raise CaptureError(f"{target} is not a regular file; nothing is written")
    result = outcome.result
    if not args.dry_run:
        _write_out(target, result.data)
    verb = "would write" if args.dry_run else "wrote"
    print(f"{verb:<8} {shown} ({len(result.data)} bytes, {len(result.edits)} edits)")
    for note in result.notes:
        print(f"  look   {note}")
    kind = f"{source}-{re.sub(r'[^a-z0-9]+', '-', src.name.casefold()).strip('-')}"
    print("\nprovenance row for lab/core/tests/fixtures/README.md:")
    print(outside_row(outcome, src, args.captured_by, args.consent, kind))
    return 0


# ─── command line ────────────────────────────────────────────────────────────


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="lab_capture.py",
        description="Copy the fixture capture set out of a WoW install and scrub identity from it.",
    )
    parser.add_argument(
        "--root",
        type=Path,
        help="install root (has .build.info); with --file, the install whose identity map "
        "the file is checked against (nothing else is read from it)",
    )
    parser.add_argument(
        "--file",
        type=Path,
        help="capture this one file from outside an install (an addon manager's records) "
        "instead of an install's files; needs --source",
    )
    parser.add_argument(
        "--source",
        help="with --file: the fixture folder it goes under, such as curseforge "
        "(written to <out>/<source>/<platform>/<file name>)",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=OUTSIDE_MAX_BYTES,
        help="with --file: the largest file it reads",
    )
    parser.add_argument("--out", required=True, type=Path, help="staging directory to write into")
    parser.add_argument("--dry-run", action="store_true", help="print the plan; write nothing")
    parser.add_argument(
        "--reuse-out",
        action="store_true",
        help="run although <out>/<platform> already has files; any file there that this run "
        "does not write is listed and makes the exit status non-zero (nothing is deleted)",
    )
    parser.add_argument("--flavor", action="append", help="flavor folder to capture (default: all)")
    parser.add_argument("--account", help="account folder to capture (default: most recent)")
    parser.add_argument(
        "--character",
        help="REALM/NAME, or a <First>-<Second> folder name, to capture (default: most recent)",
    )
    parser.add_argument("--sv", action="append", help="also capture this SavedVariables file name")
    parser.add_argument(
        "--confirm-free-text",
        action="append",
        metavar="NAME",
        help="confirm a --sv file of a chat-log, mail or notes addon (never picked "
        "automatically): you have read it and its free text may be published; repeatable",
    )
    parser.add_argument("--toc", action="append", help="also capture this addon's TOC files")
    parser.add_argument("--extra-name", action="append", help="another identity string to replace")
    parser.add_argument("--own-guid", action="append", help="a Player-<n>-<hex> GUID that is yours")
    parser.add_argument("--blank-cvar", action="append", help="another identity CVar to blank")
    parser.add_argument("--log-lines", type=int, default=2000, help="combat log lines to keep")
    parser.add_argument(
        "--combat-log",
        action="append",
        metavar="NAME",
        help="capture this log (an exact file name directly under a flavor's Logs/, starting "
        "WoWCombatLog) instead of only the newest; repeatable",
    )
    parser.add_argument(
        "--crash",
        action="append",
        metavar="NAME",
        help="also capture this crash report (an exact file name directly under a flavor's "
        "Errors/, <date>_<time>_Crash_<pid>.txt); its App: line's home folder is rewritten; "
        "repeatable",
    )
    parser.add_argument(
        "--pseudonymise-other-players",
        action="store_true",
        help="combat logs only: give other players invented GUIDs and names instead of "
        "refusing the log; still refused if one of their names appears outside a unit field",
    )
    parser.add_argument(
        "--max-sv-bytes",
        type=int,
        default=8 * 1024 * 1024,
        help="largest SavedVariables file the automatic selection will pick",
    )
    parser.add_argument(
        "--platform",
        help="platform column: the client that last wrote the files (macos, windows). "
        "Required when this machine is neither, e.g. Wine/Proton or a mounted drive",
    )
    parser.add_argument(
        "--kind",
        action="append",
        metavar="FOLDER=KIND",
        help="write a flavor folder's files under this name instead (the index's flavor-kind)",
    )
    parser.add_argument("--captured-by", default="owner", help="captured_by column")
    parser.add_argument("--consent", default="owner", choices=("owner", "explicit"))
    parser.add_argument(
        "--show-map",
        action="store_true",
        help="print real name -> pseudonym (keep that output off the internet)",
    )
    args = parser.parse_args(argv)
    if args.root is None and args.file is None:
        parser.error("one of --root (an install) or --file (one file from outside one) is needed")
    return args


def default_platform() -> str | None:
    return {"darwin": "macos", "win32": "windows"}.get(sys.platform)


def inside(path: Path, parent: Path) -> bool:
    return path == parent or parent in path.parents


def _kinds(args: argparse.Namespace, flavors: Sequence[Flavor]) -> dict[str, str]:
    kinds: dict[str, str] = {}
    for pair in args.kind or []:
        folder, _, kind = pair.partition("=")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", kind) or folder not in {f.name for f in flavors}:
            raise CaptureError(f"--kind {pair!r}: expected <flavor folder>=<output folder>")
        kinds[folder] = kind
    outputs = [kinds.get(f.name, f.name).casefold() for f in flavors]
    if len(set(outputs)) != len(outputs):
        raise CaptureError("--kind: two flavor folders would be written to the same output folder")
    return kinds


def _check_crash_names(names: Sequence[str]) -> None:
    """A `--crash` name is a bare file name under Errors/ of CRASH_NAME_RE's shape."""
    for position, name in enumerate(names, 1):
        if any(bad in name for bad in ("/", "\\", "..", "\0")) or not CRASH_NAME_RE.fullmatch(name):
            raise CaptureError(
                f"the {_ordinal(position)} --crash: expected a file name directly under "
                "Errors/ of the form YYYY-MM-DD_HH.MM.SS_Crash_<pid>.txt; nothing is captured"
            )


def _check_combat_log_names(names: Sequence[str]) -> None:
    """A `--combat-log` name is a bare file name under Logs/: no path, no `..`.

    The message names the option by its position, never the name: a log file name
    encodes the real date and time of the session, which the capture hides."""
    for position, name in enumerate(names, 1):
        if (
            any(bad in name for bad in ("/", "\\", "..", "\0"))
            or not COMBAT_LOG_NAME_RE.fullmatch(name)
            or kind_of(name) != "combatlog"
        ):
            raise CaptureError(
                f"the {_ordinal(position)} --combat-log: expected a file name directly under "
                "Logs/ of the form WoWCombatLog.txt or WoWCombatLog-MMDDYY_HHMMSS.txt; "
                "nothing is captured"
            )


def check_free_text_svs(sv: Sequence[str], confirmed: Sequence[str]) -> None:
    """A `--sv` name of a chat-log, mail or notes addon's file (is_free_text_sv)
    needs the same name in `--confirm-free-text`: the extra confirmation that
    its other people's words were read and may be published (M16-44). A
    `--confirm-free-text` that no `--sv` names confirms nothing and stops the
    run too, so a typo cannot pass for a confirmation."""
    asked = {_nfc(n).casefold() for n in sv}
    given = {_nfc(n).casefold() for n in confirmed}
    for name in sv:
        if is_free_text_sv(name) and _nfc(name).casefold() not in given:
            raise CaptureError(
                f"--sv {name}: a {FREE_TEXT_SV_LABEL} file holds other people's words, which "
                "no scrub finds. Read it first; to capture it anyway, pass "
                f"--confirm-free-text {name} as well. Nothing is captured"
            )
    for name in confirmed:
        if _nfc(name).casefold() not in asked:
            raise CaptureError(
                f"--confirm-free-text {name}: no --sv names this file; nothing is captured"
            )


def _ordinal(n: int) -> str:
    """1st, 2nd, 3rd, 4th, ..., 11th, 12th, 13th, 21st, ..."""
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def _write_out(target: Path, data: bytes) -> None:
    """The tool's one write: a regular file under --out (both modes check
    the target is inside it first)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def run(args: argparse.Namespace) -> int:
    if args.file is not None:
        return run_outside(args)
    if args.source is not None:
        raise CaptureError("--source is for --file only")
    root = args.root.resolve()
    out = args.out.resolve()
    if not root.is_dir():
        raise CaptureError(f"--root {args.root} is not a directory")
    if inside(out, root):
        raise CaptureError("--out is inside the install; the install is never written to (L1)")
    if inside(root, out):
        raise CaptureError("--out contains the install; choose a staging directory elsewhere")
    platform = args.platform or default_platform()
    if platform is None:
        raise CaptureError(
            "--platform is required here: say which client wrote these files (macos, windows)"
        )
    if not re.fullmatch(r"[A-Za-z0-9_-]+", platform):
        raise CaptureError("--platform must be a plain folder name")
    stage = out / platform
    existing = sorted(p for p in stage.rglob("*") if p.is_file()) if stage.is_dir() else []
    if existing and not args.reuse_out:
        raise CaptureError(
            f"{stage} already holds {len(existing)} file(s). A file an earlier run wrote and "
            "this run refuses would stay there looking scrubbed. Use an empty --out, or pass "
            "--reuse-out to have leftovers listed (nothing is ever deleted)"
        )

    flavors = discover_flavors(root)
    if args.flavor:
        wanted = {f.casefold() for f in args.flavor}
        flavors = [f for f in flavors if f.name.casefold() in wanted]
    if not flavors:
        raise CaptureError("no flavor folder (a directory with .flavor.info) found under --root")
    kinds = _kinds(args, flavors)
    _check_combat_log_names(args.combat_log or [])
    _check_crash_names(args.crash or [])
    check_free_text_svs(args.sv or [], args.confirm_free_text or [])

    identity = discover_identity(root, flavors, args)
    # One registry of invented player GUIDs for the whole capture (M25-29):
    # combat logs (with the flag) and lab-addon files number from it.
    players = OtherPlayers()
    others = players if args.pseudonymise_other_players else None
    locations = UnitGuids()  # every combat log, one registry for the run
    planner = Planner(root, identity, args)
    planner.add(None, child(root, ".build.info"))
    for flavor in flavors:
        planner.plan_flavor(flavor)
    planner.check_character()
    planner.check_combat_logs()
    planner.check_crash_reports()

    mode = "DRY RUN, nothing will be written" if args.dry_run else f"writing under {out}"
    print(f"lab_capture: {len(planner.items)} files from {len(flavors)} flavor(s); {mode}")
    print(
        f"identity map: {len(identity.names)} names "
        f"({identity.counts['account']} accounts, {identity.counts['extra name']} extra; "
        "character and realm names are kept as they are), "
        f"{len(identity.guids)} own GUIDs, {len(identity.cvars)} CVars blanked"
    )
    if args.show_map:
        for real, pseudonym in identity.names.items():
            print(f"  {real!r} -> {pseudonym!r}")

    for note in planner.notes:
        print(f"note     {note}")

    rows: list[str] = []
    written: set[Path] = set()
    hits: Counter[bytes] = Counter()
    refused = 0
    for item in planner.items.values():
        # Each combat log gets its own offset, so a published original of one log
        # gives away that log's offset and no other. Never shown.
        shift = TimeShift(draw_time_shift()) if item.kind == "combatlog" else None
        try:
            outcome = process(
                item,
                identity,
                kinds,
                others,
                locations,
                shift,
                confirmed=args.confirm_free_text or (),
                players=players,
            )
        except OSError as error:
            refused += 1
            label = PurePosixPath(platform) / _scrubbed_label(item, identity, shift)
            print(f"REFUSED  {label}: {_os_reason(error)}")
            continue
        shown = PurePosixPath(platform) / outcome.label
        if outcome.problems:
            refused += 1
            print(f"REFUSED  {shown}: {'; '.join(outcome.problems)}")
            continue
        target = stage.joinpath(*outcome.dest.parts)
        if not inside(target.resolve(), out) or inside(target.resolve(), root):
            refused += 1
            print(f"REFUSED  {shown}: destination escapes --out")
            continue
        if target in written:
            refused += 1
            print(f"REFUSED  {shown}: a second source file maps to this destination")
            continue
        if not args.dry_run:
            _write_out(target, outcome.result.data)
        written.add(target)
        result = outcome.result
        hits.update(e.new for e in result.edits if e.reason == "identity")
        verb = "would write" if args.dry_run else "wrote"
        embedded = f", {result.embedded} embedded" if result.embedded else ""
        units = result.count("unit-guid")
        located = f", {units} unit GUIDs rewritten" if units else ""
        print(
            f"{verb:<8} {shown} ({len(result.data)} bytes, {len(result.edits)} edits"
            f"{embedded}{located})"
        )
        for note in result.notes:
            print(f"  look   {note}")
        if outcome.review_cvars:
            print(f"  look   CVars to review by eye: {', '.join(outcome.review_cvars)}")
        rows.append(provenance_row(outcome, platform, args.captured_by, args.consent))

    if planner.skipped:
        print("\ncandidates passed over by the automatic selection (would have been refused):")
        for line in dict.fromkeys(planner.skipped):
            print(f"  {line}")
    if hits:
        print("\nreplacements per pseudonym (an absurd count means a name is also a common word):")
        for replacement, count in sorted(hits.items(), key=lambda kv: (-kv[1], kv[0])):
            print(f"  {replacement.decode('utf-8', errors='replace')}: {count}")
    print("\nprovenance rows for lab/core/tests/fixtures/README.md:")
    for row in rows:
        print(row)

    leftovers = [p for p in existing if p not in written]
    if leftovers:
        print(
            f"\n{len(leftovers)} file(s) under {stage} were NOT written by this run; "
            "review and remove them by hand before moving anything:",
            file=sys.stderr,
        )
        for path in leftovers:
            print(f"  {path.relative_to(out).as_posix()}", file=sys.stderr)
    if refused:
        print(f"\n{refused} file(s) REFUSED; nothing was written for them", file=sys.stderr)
    return 1 if refused or leftovers else 0


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        return run(args)
    except CaptureError as error:
        print(f"lab_capture: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        # Never the message or a traceback: both quote real account and character paths.
        print(f"lab_capture: stopped, a file or folder was {_os_reason(error)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
