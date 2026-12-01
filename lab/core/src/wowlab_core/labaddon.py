"""labaddon: read what the lab-addon wrote (docs/LAB_PLAN.md §13.1, M11-04).

The lab-addon (`lab/addon/WowLab/`, ADR-0026) writes `WowLab.lua` into the
account's `SavedVariables/` (`WowLabDB`) and each character's
(`WowLabCharDB`), as a versioned table. This module reads those files through
`luadata` (data only, no Lua is run, L3) into Pydantic models, one per
section, keyed by schema version (`CHAR_SCHEMAS`, `ACCOUNT_SCHEMAS`). A
document whose `schema` this reader does not know is refused with a message
that names it; nothing is guessed from a newer layout.

What the models accept (M11-03 capture, `docs/LAB_FORMATS.md` amendment of
2026-09-28, and the #97 security review):

- Exact types. A number field takes a Lua number only (not a boolean, not a
  string), an id or count field an integer only, a boolean field a boolean
  only. Text is accepted only in the fields the addon writes as text: item
  links, the talent export string, absent reasons, event names, spell names
  and subtexts, binding commands and keys, action types, and the
  enum-like fields (`recorded_at`, `as_of`, `item_level_api`, `spec.api`,
  `found_by`, `skipped_types`, the skip list, `client.version`,
  `client.build`), each checked against the shape the addon writes. A
  hand-edited or tampered capture cannot pass free text through.
- Reasons are the one text that is clipped instead of refused (M11-27): a
  reason longer than REASON_LIMIT characters, or holding any character
  outside printable ASCII (a long Lua error the addon stored), is escaped
  byte by byte (`\\xHH`, a backslash as `\\\\`) and truncated by
  `clip_reason` to printable ASCII of at most REASON_LIMIT characters, and
  `<field>_clipped` records the original length in bytes and what was done, so one reason no longer hides every other section. Every other
  text field keeps its shape check. Printable ASCII is still the only text
  that reaches the terminal or the JSON unescaped.
- Unknown keys are kept (L4 spirit) and come back in `model_extra` and in
  JSON, provided each is a plain name (`[A-Za-z_][A-Za-z0-9_]*`, at most 64
  characters) and its value holds no text anywhere: numbers, booleans and
  tables of them only.
- An empty Lua table reads back from `luadata.to_python` as a dict; wherever
  the addon writes a list, an empty dict is read as an empty list.
- A key the addon did not write means the client returned nil: the field is
  optional and `None`, which is never the same as "absent with a reason".
- "Absent with a reason" (`{ absent = "<reason>" }`) is accepted at every
  level the addon writes it: a whole section, the gear average, the client
  block, one trait config, a tree's currencies, one currency; plus
  `export_absent` and `last_selected_config_absent` on `talents.class`, and
  `events_unregistered` on a present or an absent section (M11-22).
- Schema 2 (M11-29) is schema 1 with two keys on `customization`:
  `chr_model_id_absent` (at most one of it and `chr_model_id`) and
  `events_received` (event name to a count), on a present or an absent
  record. Schema 1 files are read exactly as before: `chr_model_id_absent`
  in one is refused (text in an unknown key), and `events_received` is kept
  as an unknown key, as it always was.
- Schema 3 (M13-05) is schema 2 plus `left_out_config` or
  `left_out_config_absent` on `talents.legacy` (M11-35) and three sections
  read out of combat: `spellbook` (spell ids, the game's spell names and
  subtexts, flags), `actionbars` (slot to type and id; a macro slot's id
  only) and `bindings` (binding command to keys), each with `probes`, what
  each API it asked did. Schema 1 and 2 files are read exactly as before: a
  new section's key in one is an unknown key (refused when it holds text).
- Schema 4 (M15-01) is schema 3 plus one section, `identity`: `race_id`,
  `sex_raw` (`UnitSex()`'s value, kept raw), `class_id` and `class_file`,
  each exactly one of the value and `<field>_absent`. Unlike every other
  field, a value there that does not fit is set aside with a reason
  (`<field>_set_aside`) instead of refusing the file. `identity_of` gives
  the reports' `CharIdentity`, deriving `sex` (`Enum.UnitSex`) from
  `sex_raw` by `UNIT_SEX_TO_ENUM`; a schema 1 to 3 record reports every
  value absent. Schema 1 to 3 files are read exactly as before.
- Schema 5 (M20-13; ADR-0026, note of 2026-11-20) is schema 4 plus what
  the owner's own account shows, as the client returns it: `macros` (each
  macro's index, scope, name, icon and body), every binding command and
  key as text, `identity`'s `guid`, `name`, `realm` and `guild`, gear
  links that keep a crafter's GUID; and the quieter addon's top-level
  `debug`, `announced`, `gathered`, `written_at` and `written_by`, with
  `probes` only in a debug session and `dropped` in their place. That text
  is accepted bounded, as UTF-8, and with no control character (a macro
  body may hold line breaks and tabs). Schema 1 to 4 files are read
  exactly as before.
- Schema 5 also carries `combatlog` (M20-19; ADR-0026, note of
  2026-11-22) from a lab-addon with the combat-log switch: what the switch
  last did (a count, the time, direction and reason of the last switch, the
  idle time), never anything the log holds. A schema-5 file without it is
  read as before; `char show` prints it only when the file holds it.
- A section the owner switched off (M11-21) is an absent record with the
  addon's reason; `WowLabCharDB.skip` is kept as a list of section keys, and
  a key this reader does not know is kept but ignored (`skip_known`).

`survey` (§14.4, M12-09) reads every character's `WowLab.lua` that `layout`
finds, in both folder shapes, into `CharacterFile` entries: the character
folder's name and shape, the file's modification time, and the record (or
only its summary) or the reason it could not be read, so one unreadable file
never hides the others; what it could not look inside above the character
folders is in `AllCharacters.not_looked_at`. `read_all` is its list of
entries alone. `choose_lab_file` is the rule for which file in a folder is
the character's (`wowlab char show` applies it to regular files only), and
`summary` is each one's row in `wowlab char list`.

`describe` and `describe_account` turn a record into the text `wowlab char
show` prints. The wording follows the domain review of the M11-03 capture:
the equipped average is "as the client reports it", never a UI figure;
Legacy candidates with nothing spent read "present, nothing spent, N points
available"; an empty list reads "none recorded"; a trait config's `type` is
the raw client enum number; professions are named by skill line.

Reads never write (L1): `read_char` and `read_account` open one file with
`snapshot.read_regular_file` (read-only, from the install root one folder at
a time so no link on the way is followed, no blocking on a FIFO, bounded by
`luadata.MAX_FILE_BYTES`) and write nothing anywhere;
`survey` lists folders through `layout` and reads each file the same way,
within `MAX_SURVEY_BYTES` for all of them together.
Nothing here names a flavor, a product or a build (L6).
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal, NamedTuple, Self, TypeVar

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Discriminator,
    Field,
    SerializerFunctionWrapHandler,
    StringConstraints,
    Tag,
    ValidationError,
    ValidationInfo,
    model_serializer,
    model_validator,
)

from wowlab_core import filemap, layout, longpath, luadata, snapshot, wtfconfig
from wowlab_core.errors import WowlabError
from wowlab_core.layout import FsText

__all__ = [
    "ACCOUNT_SCHEMAS",
    "ACCOUNT_VARIABLE",
    "ADDON_NAME",
    "APPEARANCES_REASON",
    "APPEARANCES_REASON_WITH_TICKET",
    "A_FOLDER",
    "CHAR_SCHEMAS",
    "CHAR_VARIABLE",
    "IDENTITY_FIELDS",
    "ID_MAX",
    "LAB_FILE_NAME",
    "LINKED_FILE",
    "MAX_IMPORT_CHOICES",
    "MAX_MACROS_PER_SCOPE",
    "MAX_SURVEY_BYTES",
    "NOT_FOLLOWED",
    "NOT_REGULAR",
    "OPEN_RECORD_NOTE",
    "OWN_FIELDS",
    "PAID_CHANGE_NOTE",
    "PLAIN_COMMAND",
    "REASON_LIMIT",
    "SECTION_KEYS",
    "SWITCHED_OFF",
    "UNIT_SEX_TO_ENUM",
    "AbsentConfig",
    "AbsentCurrency",
    "AbsentCustomizationV2",
    "AbsentProbedSection",
    "AbsentProbedSectionV5",
    "AbsentRecord",
    "AbsentSection",
    "AccountDB",
    "AccountDBV1",
    "AccountDBV2",
    "AccountDBV3",
    "AccountDBV4",
    "AccountDBV5",
    "ActionBars",
    "ActionBarsV5",
    "ActionSlot",
    "AllCharacters",
    "ApiProbe",
    "Binding",
    "BindingV5",
    "Bindings",
    "BindingsV5",
    "CharDB",
    "CharDBV1",
    "CharDBV2",
    "CharDBV3",
    "CharDBV4",
    "CharDBV5",
    "CharIdentity",
    "CharacterFile",
    "ClassTalents",
    "ClippedReason",
    "CombatLog",
    "Customization",
    "CustomizationImport",
    "CustomizationV2",
    "FolderFacts",
    "Gathered",
    "GearSlotV5",
    "GearV5",
    "Identity",
    "IdentityV5",
    "LabAddonError",
    "LegacyConfig",
    "LegacyTalents",
    "LegacyTalentsV3",
    "Macro",
    "Macros",
    "NoCustomizationError",
    "NotLookedAt",
    "Place",
    "Spellbook",
    "SpellbookItem",
    "SpellbookLine",
    "SpellbookV5",
    "TalentsV3",
    "choose_lab_file",
    "client_build",
    "clip_reason",
    "counted_probes",
    "customization_import",
    "customization_loads_ago",
    "describe",
    "describe_account",
    "dropped_of",
    "identity_of",
    "is_lab_file_name",
    "keyed_not_plain",
    "legacy_headline",
    "level_absent_of",
    "load_account",
    "load_char",
    "older_client",
    "parse_account",
    "parse_char",
    "quiet_words",
    "read_account",
    "read_all",
    "read_char",
    "skip_known",
    "summary",
    "survey",
    "unknown_keys",
]

ADDON_NAME = "WowLab"  # the addon folder and its SavedVariables file stem
CHAR_VARIABLE = "WowLabCharDB"
ACCOUNT_VARIABLE = "WowLabDB"

# The addon's section keys (§13.1, M11-21), in the order §13.1 lists them.
SECTION_KEYS: tuple[str, ...] = (
    "gear",
    "spec",
    "talents.class",
    "talents.legacy",
    "customization",
    "collections.mounts",
    "collections.toys",
    "collections.pets",
    "collections.appearances",
    "currencies",
    "professions",
    # Schema 3 (M13-05).
    "spellbook",
    "actionbars",
    "bindings",
    # Schema 4 (M15-01).
    "identity",
    # Schema 5 (M20-13).
    "macros",
    # Schema 5 (M20-19): the combat-log switch.
    "combatlog",
)

# The addon's absent reason for a section in the skip list (Core.lua).
SWITCHED_OFF = "switched off by the owner"

OPEN_RECORD_NOTE = (
    "Recorded when the barber shop opened: a change applied during that visit may not be in "
    "it [verify]."
)

PAID_CHANGE_NOTE = (
    "A paid appearance change that keeps the race is invisible to the addon: "
    "this record may be out of date."
)


class LabAddonError(WowlabError, ValueError):
    """A `WowLab.lua` this reader refuses: not the addon's variable, a schema
    it does not know, or a value that does not fit the schema's model."""


# ─── value shapes ────────────────────────────────────────────────────────────

_T = TypeVar("_T")


def _empty_list(value: Any) -> Any:
    """An empty Lua table comes back from `to_python` as `{}`."""
    if isinstance(value, dict) and not value:
        return []
    return value


# A list the addon writes; an empty table read back as a dict is an empty list.
Lst = Annotated[list[_T], BeforeValidator(_empty_list)]

# Every integer the addon can write is a Lua 5.1 double holding a whole
# number, exact up to 2**53. A larger one (a hand-edited file) is refused, so
# no later step formats a number past CPython's 4300-digit limit.
INT_BOUND = 2**53
Int = Annotated[int, Field(ge=-INT_BOUND, le=INT_BOUND)]
# How many times something happened: a whole number from 0.
Count = Annotated[int, Field(ge=0, le=INT_BOUND)]

# A Lua number: every number is a double in Lua 5.1; `to_python` gives an
# int for integer spelling and a float otherwise. Never a boolean or text,
# never infinite or NaN.
Number = Int | Annotated[float, Field(allow_inf_nan=False)]

# A reason as the models hold it: printable ASCII only, at most REASON_LIMIT
# characters. What the addon wrote is clipped to this shape first (see
# `clip_reason`), so a reason is never the one string that refuses a file.
REASON_LIMIT = 1024
Reason = Annotated[str, StringConstraints(pattern=r"^[\x20-\x7e]{1,1024}$")]
# The item name inside a link: no control, format (Cf) or line/paragraph
# separator (Zl, Zp) characters, and no "]".
ItemLink = Annotated[
    str,
    StringConstraints(
        max_length=1024,
        pattern=(
            r"^\|c[0-9A-Za-z:]{1,16}\|Hitem:[0-9:\-]*"
            r"\|h\[[^\x00-\x1f\x7f-\x9f\]\p{Cf}\p{Zl}\p{Zp}]*\]\|h\|r$"
        ),
    ),
]
# The export string; "" is what an addon from before M11-22 wrote when the
# client returned an empty string, read as no export (never refused).
TalentExport = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9+/=]{0,4096}$")]
EventName = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{0,127}$")]
_EVENT_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,127}")


def _event_count_keys(value: Any) -> Any:
    """`events_received` (M11-29) is the one table read from a file whose keys
    are data. A refusal names where it happened, and pydantic's location would
    carry the key itself, so every key is checked here first: a key that is
    not an event name is refused without echoing it."""
    if isinstance(value, dict):
        for key in value:
            if not (isinstance(key, str) and _EVENT_NAME.fullmatch(key)):
                words = (
                    f"a key of {len(key)} characters that is not an event name"
                    if isinstance(key, str)
                    else _key_words(key)
                )
                raise ValueError(f"the table holds {words}")
    return value


# Event name to how many times it reached a section (M11-29).
EventCounts = Annotated[dict[EventName, Count], BeforeValidator(_event_count_keys)]
FoundBy = Annotated[str, StringConstraints(pattern=r"^(type|system):[A-Za-z0-9_.]{1,128}$")]
SkipKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.]{0,63}$")]
ClientVersion = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,6}(\.[0-9]{1,6}){0,5}$")]
ClientBuild = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,10}$")]

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
# Keys inside an unknown key's tables: a plain name, or an integer as JSON
# writes it (`-1` becomes "-1"), so the `--json` output validates again.
_NESTED_NAME = re.compile(r"[A-Za-z0-9_]{1,64}|-[0-9]{1,16}")


def _in_bound(n: int) -> bool:
    return -INT_BOUND <= n <= INT_BOUND


def _key_words(key: object) -> str:
    """A key for an error message, without echoing text from the file."""
    if isinstance(key, bool):
        return "a boolean key"
    if isinstance(key, int):
        return f"the number key {key}" if _in_bound(key) else "a number key out of range"
    if isinstance(key, float):
        return "a number key"
    if isinstance(key, str):
        return f"a key of {len(key)} characters that is not a plain name"
    return "a key that is not a name"


def _check_unknown(path: str, value: object) -> None:
    """An unknown key's value may hold numbers, booleans and tables of them."""
    if value is None or isinstance(value, bool | float):
        return
    if isinstance(value, int):
        if not _in_bound(value):
            raise ValueError(f"the unknown key {path} holds a number out of range")
        return
    if isinstance(value, str):
        raise ValueError(
            f"the unknown key {path} holds text; text is accepted only in the fields "
            "the addon writes as text"
        )
    if isinstance(value, list):
        for index, item in enumerate(value):
            _check_unknown(f"{path}[{index}]", item)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, bool) or not (
                (isinstance(key, int) and _in_bound(key))
                or (isinstance(key, str) and _NESTED_NAME.fullmatch(key))
            ):
                raise ValueError(f"the unknown key {path} holds {_key_words(key)}")
            _check_unknown(f"{path}.{key}", item)
        return
    raise ValueError(f"the unknown key {path} holds a value of an unexpected kind")


# ─── reasons the reader had to clip (M11-27) ─────────────────────────────────

# The validation context key `load_char` and `load_account` set: the data came
# from a `WowLab.lua`, so a `<reason>_clipped` key in it is refused (only this
# reader writes one, into the model and the --json output).
_FROM_FILE = "wowlab_from_file"
CLIPPED_SUFFIX = "_clipped"
_PRINTABLE = re.compile(r"[\x20-\x7e]{1,1024}")
_NOT_PRINTABLE_BYTE = re.compile(rb"[^\x20-\x7e]")


class ClippedReason(BaseModel):
    """What this reader did to a reason that was not printable ASCII of 1 to
    REASON_LIMIT characters (a long Lua error the addon stored, say), so the
    reason reads instead of refusing the file. The reason is taken as the
    bytes the file holds (`luadata` decodes a string as UTF-8 with
    `surrogateescape`, so encoding it back the same way gives those bytes).
    `original_length`: the reason's length in bytes as the file holds it.
    `escaped`: it held a byte outside printable ASCII (0x20 to 0x7E), so every
    such byte is written as `\\xHH` and every backslash as `\\\\`; when False
    no escape was applied and a backslash is itself. `truncated`: the text
    shown stops before the end of the reason, at the last whole byte or
    escape that fits in REASON_LIMIT characters. The file is never changed."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    original_length: Annotated[int, Field(ge=1, le=INT_BOUND)]
    escaped: bool
    truncated: bool

    @model_validator(mode="after")
    def _something_done(self) -> Self:
        if not (self.escaped or self.truncated):
            raise ValueError("a clipped reason is escaped, truncated or both")
        return self


def _char_bytes(ch: str) -> bytes:
    """One character as UTF-8; a surrogate `surrogateescape` cannot map back
    to a byte (only reachable from a caller other than `luadata`) is written
    as its three-byte surrogate encoding."""
    try:
        return ch.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError:
        return ch.encode("utf-8", "surrogatepass")


def _file_bytes(value: str) -> bytes:
    """The bytes a reason came from in the file (see `ClippedReason`)."""
    try:
        return value.encode("utf-8", "surrogateescape")
    except UnicodeEncodeError:
        return b"".join(_char_bytes(ch) for ch in value)


# Each byte as it is shown in an escaped reason: printable ASCII as itself,
# a backslash doubled, every other byte as \xHH.
_BYTE_ESCAPES: tuple[str, ...] = tuple(
    "\\\\" if b == 0x5C else chr(b) if 0x20 <= b <= 0x7E else f"\\x{b:02x}" for b in range(256)
)


def clip_reason(value: str) -> tuple[str, ClippedReason | None]:
    """A reason as the models hold it, and what was done to it (None when
    nothing was: printable ASCII of 1 to REASON_LIMIT characters). An empty
    reason is returned as it is; the model refuses it. The reason is encoded
    once (its size is already bounded by `luadata.MAX_FILE_BYTES`); then at
    most REASON_LIMIT bytes are looked at and at most REASON_LIMIT characters
    are built."""
    if not value or _PRINTABLE.fullmatch(value):
        return value, None
    data = _file_bytes(value)
    escaped = _NOT_PRINTABLE_BYTE.search(data) is not None
    if not escaped:  # printable ASCII, only too long
        text = data[:REASON_LIMIT].decode("ascii")
        return text, ClippedReason(original_length=len(data), escaped=False, truncated=True)
    out: list[str] = []
    size = 0
    used = 0
    for byte in data[:REASON_LIMIT]:
        piece = _BYTE_ESCAPES[byte]
        if size + len(piece) > REASON_LIMIT:
            break
        out.append(piece)
        size += len(piece)
        used += 1
    clip = ClippedReason(original_length=len(data), escaped=True, truncated=used < len(data))
    return "".join(out), clip


class _Record(BaseModel):
    """Every table the addon writes: exact types, unknown keys kept (checked).

    `reason_fields` names the fields that hold a reason; each has a
    `<name>_clipped` field, set only when `clip_reason` changed the text and
    left out of a dump when unset."""

    model_config = ConfigDict(
        strict=True,
        extra="allow",
        frozen=True,
        validate_by_name=False,
        validate_by_alias=True,
        serialize_by_alias=True,
    )

    reason_fields: ClassVar[tuple[str, ...]] = ()
    # Other keys only this reader writes (`Identity`'s `_set_aside`), left
    # out of a dump when unset, as `_clipped` is.
    reader_flags: ClassVar[tuple[str, ...]] = ()

    @model_validator(mode="before")
    @classmethod
    def _keys(cls, data: Any, info: ValidationInfo) -> Any:
        if not isinstance(data, dict):
            return data
        if cls.reason_fields:
            data = cls._clip(data, bool(info.context and info.context.get(_FROM_FILE)))
        # Only the name the addon writes: a Python-side name (`schema_`,
        # `list_`, `class_`) in the file is an unknown key, checked as one.
        known = {field.alias or name for name, field in cls.model_fields.items()}
        for key, value in data.items():
            if not isinstance(key, str) or not _NAME.fullmatch(key):
                raise ValueError(f"the table holds {_key_words(key)}")
            if key not in known:
                _check_unknown(key, value)
        return data

    @classmethod
    def _clip(cls, data: dict[Any, Any], from_file: bool) -> dict[Any, Any]:
        data = dict(data)
        for name in cls.reason_fields:
            flag = name + CLIPPED_SUFFIX
            if from_file and flag in data:
                raise ValueError(f"{flag} is written by this reader, never by the addon")
            value = data.get(name)
            if isinstance(value, str):
                text, clip = clip_reason(value)
                if clip is not None:
                    data[name] = text
                    data[flag] = clip
        return data

    @model_serializer(mode="wrap")
    def _dump(self, handler: SerializerFunctionWrapHandler) -> Any:
        out = handler(self)
        if isinstance(out, dict):
            for name in self.reason_fields:
                flag = name + CLIPPED_SUFFIX
                if flag in out and out[flag] is None:
                    del out[flag]
            for flag in self.reader_flags:
                if flag in out and out[flag] is None:
                    del out[flag]
        return out


# ─── absent records ──────────────────────────────────────────────────────────


class _Absent(_Record):
    """`{ absent = "<reason>" }`: the addon could not provide this.
    `absent_clipped`: set when the reader clipped the reason (M11-27)."""

    reason_fields: ClassVar[tuple[str, ...]] = ("absent",)

    absent: Reason
    absent_clipped: ClippedReason | None = None


class AbsentRecord(_Absent):
    """An absent value below a section (the gear average, the client block, a
    tree's currencies)."""


class AbsentSection(_Absent):
    """A whole section absent with the addon's reason. `events_unregistered`
    (M11-22): the change events the client did not know, empty when all
    registered; missing on a switched-off section and in files from before
    M11-22."""

    events_unregistered: Lst[EventName] | None = None


class AbsentConfig(_Absent):
    """One trait config `C_Traits.GetConfigInfo` returned nothing for."""

    id: Int | None = None


class AbsentCurrency(_Absent):
    """One currency `C_CurrencyInfo.GetCurrencyInfo` returned nothing for."""

    id: Int | None = None


_P = "<present>"
_A = "<absent>"


def _kind(value: Any) -> str:
    if isinstance(value, dict):
        return _A if "absent" in value else _P
    return _A if isinstance(value, _Absent) else _P


_SPLIT = Discriminator(_kind)


class _Section(_Record):
    """A present section. `events_unregistered`: change events the client did
    not know, so the section was only gathered at entering the world."""

    events_unregistered: Lst[EventName] | None = None


# ─── client, probe ───────────────────────────────────────────────────────────


class Client(_Record):
    """`GetBuildInfo()`: version, build (text, as the client gives it) and interface."""

    version: ClientVersion | None = None
    build: ClientBuild | None = None
    interface: Int | None = None


class Probe(_Record):
    """`probe`: the addon's load counter (§13.1). `lost`: this load found a
    `WowLabCharDB` without a probe."""

    loads: Int
    lost: bool | None = None


# ─── gear ────────────────────────────────────────────────────────────────────


class GearSlot(_Record):
    """One filled slot, identified by `slot` (the list is dense, the slot
    numbers sparse)."""

    slot: Int
    link: ItemLink
    crafter_removed: bool
    item_level: Int | None = None
    item_level_api: (
        Literal["C_Item.GetCurrentItemLevel", "C_Item.GetDetailedItemLevelInfo"] | None
    ) = None


class GearAverage(_Record):
    """`GetAverageItemLevel()`'s three returns as the client reports them."""

    overall: Number | None = None
    equipped: Number | None = None
    pvp: Number | None = None


def _check_slots_walked_once(first: int, last: int, slots: list[int]) -> None:
    """The addon walks `for slot = first, last` once and lists only the
    slot it is on, so a range that runs backwards, a slot outside it and a
    slot listed twice are each a file it cannot have written (M13-70 for
    `actionbars`, M16-106 for `gear`). The messages carry only bounded
    `Int` slot numbers, nothing else from the file."""
    if first > last:
        raise ValueError("first_slot is after last_slot")
    seen: set[int] = set()
    for slot in slots:
        if not first <= slot <= last:
            raise ValueError(f"slot {slot} is outside the slots walked ({first} to {last})")
        if slot in seen:
            raise ValueError(f"slot {slot} is listed more than once")
        seen.add(slot)


class Gear(_Section):
    """`gear`: equipment slots `first_slot` to `last_slot` walked, the
    filled ones listed. `Gear.lua` walks each slot of the range once, so a
    range that runs backwards, a slot listed twice and a slot outside the
    range are refused (M16-106, as M13-70 did for `actionbars`): kept, a
    duplicate would print twice in `char gear` and give the dressing room
    two items for one slot."""

    first_slot: Int
    last_slot: Int
    slots: Lst[GearSlot]
    average: Annotated[Annotated[GearAverage, Tag(_P)] | Annotated[AbsentRecord, Tag(_A)], _SPLIT]

    @model_validator(mode="after")
    def _slots_walked_once(self) -> Self:
        _check_slots_walked_once(self.first_slot, self.last_slot, [s.slot for s in self.slots])
        return self


# ─── spec ────────────────────────────────────────────────────────────────────


class Spec(_Section):
    """The spec as the client exposes it, found by testing for the API."""

    api: Literal["C_SpecializationInfo", "GetSpecialization"]
    index: Int | None = None
    id: Int | None = None


# ─── talents ─────────────────────────────────────────────────────────────────


class TraitCurrency(_Record):
    """`C_Traits.GetTreeCurrencyInfo`, one currency, raw: `quantity` unspent,
    `spent`, and `max_quantity` the client's figure (for class talents it
    matched the points earned at the character's level in M11-03, not the
    tree's final cap)."""

    id: Int | None = None
    quantity: Int | None = None
    max_quantity: Int | None = None
    spent: Int | None = None


class TraitNode(_Record):
    id: Int
    ranks_purchased: Int | None = None
    active_rank: Int | None = None
    current_rank: Int | None = None
    max_ranks: Int | None = None
    is_visible: bool | None = None
    entries: Lst[Int]
    sub_tree: Int | None = None
    active_entry: Int | None = None
    active_entry_rank: Int | None = None


TreeCurrencies = Annotated[
    Annotated[Lst[TraitCurrency], Tag(_P)] | Annotated[AbsentRecord, Tag(_A)], _SPLIT
]


class TraitTree(_Record):
    id: Int
    nodes: Lst[TraitNode]
    system_id: Int | None = None
    currencies: TreeCurrencies


class TraitConfig(_Record):
    """A `C_Traits` config dump; `type` is the raw client enum number."""

    id: Int
    type: Int | None = None
    trees: Lst[TraitTree]


class LegacyConfig(TraitConfig):
    """A Legacy candidate config and how the addon found it."""

    found_by: Lst[FoundBy]


class AbsentLegacyConfig(AbsentConfig):
    found_by: Lst[FoundBy]


class ClassTalents(_Section):
    """`talents.class`: the active class config, the export string and the
    last selected saved loadout's id, each possibly missing (nil) or absent
    with a reason."""

    reason_fields: ClassVar[tuple[str, ...]] = ("export_absent", "last_selected_config_absent")

    config: Annotated[Annotated[TraitConfig, Tag(_P)] | Annotated[AbsentConfig, Tag(_A)], _SPLIT]
    export: TalentExport | None = None
    export_absent: Reason | None = None
    export_absent_clipped: ClippedReason | None = None
    last_selected_config: Int | None = None
    last_selected_config_absent: Reason | None = None
    last_selected_config_absent_clipped: ClippedReason | None = None

    @model_validator(mode="after")
    def _one_of_each(self) -> Self:
        # The addon writes at most one of each value and its `_absent` reason
        # (exactly one since M11-22; neither in captures made before it).
        # An empty `export` (before M11-22) counts as a value here.
        if self.export is not None and self.export_absent is not None:
            raise ValueError("both export and export_absent are set")
        if self.last_selected_config is not None and self.last_selected_config_absent is not None:
            raise ValueError("both last_selected_config and last_selected_config_absent are set")
        return self


class LegacyTalents(_Section):
    """`talents.legacy`: every trait config the addon found by type (any type
    but Invalid, Combat and Profession; `skipped_types` names those of them
    the client's enum has, when the type search ran) or by a client system
    id (not type-checked), less the active class config when the client gave
    its id, each with `found_by`. The file does not record which id was left
    out."""

    legacy_ui: bool
    player_level: Int | None = None
    skipped_types: Lst[Literal["Invalid", "Combat", "Profession"]]
    configs: Lst[
        Annotated[Annotated[LegacyConfig, Tag(_P)] | Annotated[AbsentLegacyConfig, Tag(_A)], _SPLIT]
    ]


class Talents(_Record):
    class_: (
        Annotated[Annotated[ClassTalents, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT]
        | None
    ) = Field(default=None, alias="class")
    legacy: (
        Annotated[Annotated[LegacyTalents, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT]
        | None
    ) = None


# ─── customization ───────────────────────────────────────────────────────────


class CustomizationChoice(_Record):
    option: Int
    choice_index: Int | None = None
    choice: Int | None = None


class Customization(_Section):
    """The last barber-shop record, carried from session to session."""

    as_of: Literal["last barber-shop visit with the addon enabled"]
    recorded_at: Literal["open", "applied"] | None = None
    recorded_load: Int | None = None
    carried: bool | None = None
    choices: Lst[CustomizationChoice]
    race_id: Int | None = None
    sex: Int | None = None
    chr_model_id: Int | None = None


class CustomizationV2(Customization):
    """The customization record in schema 2 (M11-29): schema 1's record plus
    two keys.

    `chr_model_id_absent`: which outcome the `C_BarberShop.GetViewingChrModel`
    call had when the section gathered (missing, raised an error, returned
    nil, returned no number). It says how the call went, not why the client
    gave no id. At most one of it and `chr_model_id`; `carry` keeps only the
    number, so a carried record may hold neither.

    `events_received`: each event the section registered in the session that
    saved the file (change events and count-only events), with how many times
    it reached the section's handler, 0 included; an event the client refused
    has no entry. Missing on a switched-off section."""

    reason_fields: ClassVar[tuple[str, ...]] = ("chr_model_id_absent",)

    chr_model_id_absent: Reason | None = None
    chr_model_id_absent_clipped: ClippedReason | None = None
    events_received: EventCounts | None = None

    @model_validator(mode="after")
    def _model_or_reason(self) -> Self:
        # The addon writes at most one of them (exactly one on a gathered
        # record; neither on a carried one).
        if self.chr_model_id is not None and self.chr_model_id_absent is not None:
            raise ValueError("both chr_model_id and chr_model_id_absent are set")
        return self


class AbsentCustomizationV2(AbsentSection):
    """The customization section absent with the addon's reason, in schema 2:
    `events_received` as on `CustomizationV2` (a never-gathered section, or a
    gather that returned an absent record)."""

    events_received: EventCounts | None = None


# ─── collections ─────────────────────────────────────────────────────────────


class Mounts(_Section):
    collected: Lst[Int]
    filtered: bool


class ToyFilter(_Record):
    collected_shown: bool | None = None
    uncollected_shown: bool | None = None
    unusable_shown: bool | None = None


class Toys(_Section):
    collected: Lst[Int]
    filtered: bool
    filter: ToyFilter


class PetSpecies(_Record):
    species: Int
    count: Int | None = None


class Pets(_Section):
    species: Lst[PetSpecies]
    filtered: bool
    default_filters: bool | None = None


class Collections(_Record):
    mounts: (
        Annotated[Annotated[Mounts, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT] | None
    ) = None
    toys: Annotated[Annotated[Toys, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT] | None = (
        None
    )
    pets: Annotated[Annotated[Pets, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT] | None = (
        None
    )
    # Never gathered in schema 1 (M11-20): always absent with a reason.
    appearances: AbsentSection | None = None


# ─── currencies, professions ─────────────────────────────────────────────────


class Currency(_Record):
    id: Int
    quantity: Int | None = None
    max_quantity: Int | None = None
    max_weekly_quantity: Int | None = None
    earned_this_week: Int | None = None
    can_earn_per_week: bool | None = None
    total_earned: Int | None = None
    use_total_earned_for_max: bool | None = None
    account_wide: bool | None = None


class Currencies(_Section):
    """The currency panel read through its filter and collapsed headers.
    Since M11-22: `rows`, the row count `GetCurrencyListSize` gave (header
    rows included; missing when the call failed), and `headers`, every
    header row seen. Both are missing in files written before M11-22."""

    list_: Lst[
        Annotated[Annotated[Currency, Tag(_P)] | Annotated[AbsentCurrency, Tag(_A)], _SPLIT]
    ] = Field(alias="list")
    filtered: bool
    headers_collapsed: Int
    filter: Int | None = None
    rows: Int | None = None
    headers: Int | None = None


class Profession(_Record):
    """One profession, identified by `skill_line`; `position` is where
    `GetProfessions` returned it, not an identity."""

    position: Int
    skill_line: Int | None = None
    rank: Int | None = None
    max_rank: Int | None = None
    modifier: Int | None = None


class Professions(_Section):
    list_: Lst[Profession] = Field(alias="list")


# ─── documents ───────────────────────────────────────────────────────────────


class _CharDB(_Record):
    """What every schema of `WowLabCharDB` shares; never validated itself. A
    schema narrows `schema_` to its number and may narrow a section to a
    subclass of schema 1's model (a narrowed field keeps its place, so the
    JSON key order is the same for every schema)."""

    schema_: int = Field(alias="schema")
    probe: Probe | None = None
    client: (
        Annotated[Annotated[Client, Tag(_P)] | Annotated[AbsentRecord, Tag(_A)], _SPLIT] | None
    ) = None
    skip: Lst[SkipKey] | None = None
    gear: Annotated[Annotated[Gear, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT] | None = (
        None
    )
    spec: Annotated[Annotated[Spec, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT] | None = (
        None
    )
    talents: Talents | None = None
    customization: (
        Annotated[Annotated[Customization, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT]
        | None
    ) = None
    collections: Collections | None = None
    currencies: (
        Annotated[Annotated[Currencies, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT] | None
    ) = None
    professions: (
        Annotated[Annotated[Professions, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT]
        | None
    ) = None


class CharDBV1(_CharDB):
    """`WowLabCharDB`, schema 1. A section the file does not hold is `None`
    (the addon wrote no record for it, as when a session ended before the
    addon's write); a section it holds is present or absent with a reason."""

    schema_: Literal[1] = Field(alias="schema")


class CharDBV2(_CharDB):
    """`WowLabCharDB`, schema 2 (M11-29): schema 1 with two more keys on
    `customization` (`CustomizationV2`, `AbsentCustomizationV2`). Every other
    section is read exactly as in schema 1."""

    schema_: Literal[2] = Field(alias="schema")
    customization: (
        Annotated[
            Annotated[CustomizationV2, Tag(_P)] | Annotated[AbsentCustomizationV2, Tag(_A)],
            _SPLIT,
        ]
        | None
    ) = None


# ─── schema 3 (M13-05) ───────────────────────────────────────────────────────


class LegacyTalentsV3(LegacyTalents):
    """`talents.legacy` in schema 3 (M11-35, folded into M13-05): schema 2's
    record plus exactly one of `left_out_config`, the active class config id
    the addon left out of `configs` at this gather (a config with that id is
    never listed), and `left_out_config_absent`, why no id was left out
    (`C_ClassTalents.GetActiveConfigID` missing, raised an error, returned
    nil, or returned no number). `talents.class` asks the same function at
    its own gather, which may be another moment."""

    reason_fields: ClassVar[tuple[str, ...]] = ("left_out_config_absent",)

    left_out_config: Int | None = None
    left_out_config_absent: Reason | None = None
    left_out_config_absent_clipped: ClippedReason | None = None

    @model_validator(mode="after")
    def _left_out_or_reason(self) -> Self:
        if self.left_out_config is not None and self.left_out_config_absent is not None:
            raise ValueError("both left_out_config and left_out_config_absent are set")
        if self.left_out_config is not None and any(
            config.id == self.left_out_config for config in self.configs
        ):
            raise ValueError("left_out_config is the id of a listed config")
        return self


class TalentsV3(Talents):
    legacy: (
        Annotated[Annotated[LegacyTalentsV3, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT]
        | None
    ) = None


# The APIs the schema-3 sections ask, each probed (`probes`): presence in the
# client proves nothing, so the file says what each call did.
ProbedApi = Literal[
    "C_SpellBook.GetNumSpellBookSkillLines",
    "C_SpellBook.GetSpellBookSkillLineInfo",
    "C_SpellBook.GetSpellBookItemInfo",
    "C_SpellBook.GetSpellBookItemName",
    "GetActionInfo",
    "GetMacroInfo",
    "GetNumMacros",  # schema 5
    "GetCurrentBindingSet",
    "GetNumBindings",
    "GetBinding",
    "GetBindingKey",
    "issecretvalue",
    "C_Secrets",
    "canaccessvalue",
]
# Looked up and never called (M13-05 round 3): the probe says only whether
# the client has it.
LOOKED_UP: frozenset[str] = frozenset({"C_Secrets", "canaccessvalue"})


class ApiProbe(_Record):
    """One API a schema-3 section asked: whether the function was there,
    how many calls the gather made, how many raised an error, and how many
    answered (what "answered" means per API: `lab/addon/README.md`). The rest
    of the calls answered nothing. The addon counts each call once and as at
    most one of an error or an answer, and calls nothing that is missing.
    `secret` counts the values this API gave that the addon dropped because
    `issecretvalue` called them secret or could not say; a dropped value is
    not an answer, so a call whose one value was dropped answered nothing.
    `C_Secrets` and `canaccessvalue` are looked up and never called, so
    their counts are 0."""

    api: ProbedApi
    present: bool
    calls: Count
    errors: Count
    answered: Count
    secret: Count

    @model_validator(mode="after")
    def _counts_add_up(self) -> Self:
        if self.errors + self.answered > self.calls:
            raise ValueError("errors and answered add up to more than calls")
        if not self.present and self.calls:
            raise ValueError("calls are counted for a function that was not present")
        if not self.present and self.secret:
            raise ValueError("values are counted for a function that was not present")
        if self.api in LOOKED_UP and (self.calls or self.secret):
            raise ValueError(f"{self.api} is looked up only, yet calls or values are counted")
        return self


# A spell's name or subtext as the client gives it: 1 to 255 bytes of UTF-8
# (the addon's `#value <= 255` counts bytes), no control (C0, C1), format
# (Cf) or line/paragraph separator (Zl, Zp) character, and no "|" (the
# client's escape character). The addon keeps it only when it has no ASCII
# control character and no "|".
SPELL_TEXT_BYTES = 255


def _spell_text_bytes(value: str) -> str:
    size = len(value.encode("utf-8"))
    if size > SPELL_TEXT_BYTES:
        raise ValueError(f"the text is {size} bytes of UTF-8, more than {SPELL_TEXT_BYTES}")
    return value


SpellText = Annotated[
    str,
    StringConstraints(pattern=r"^[^\x00-\x1f\x7f-\x9f|\p{Cf}\p{Zl}\p{Zp}]{1,255}$"),
    AfterValidator(_spell_text_bytes),
]
# A client word: an action type or subtype ("spell", "macro", "item").
ActionWord = Annotated[str, StringConstraints(pattern=r"^[A-Za-z]{1,32}$")]
# A binding command kept by name (ACTIONBUTTON1); the addon keeps no other.
BindingCommand = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9_]{1,128}$")]
# A key as the client names it (1, SHIFT-F): printable ASCII, no space.
BindingKey = Annotated[str, StringConstraints(pattern=r"^[\x21-\x7e]{1,64}$")]


# An enum member's name as the client spells it (FutureSpell).
EnumMember = Annotated[str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")]
_ENUM_MEMBER = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")


def _enum_member_keys(value: Any) -> Any:
    """`item_types` is a table read from a file whose keys are data, like
    `events_received`: a key that is not an enum member's name is refused
    without echoing it."""
    if isinstance(value, dict):
        for key in value:
            if not (isinstance(key, str) and _ENUM_MEMBER.fullmatch(key)):
                words = (
                    f"a key of {len(key)} characters that is not an enum member's name"
                    if isinstance(key, str)
                    else _key_words(key)
                )
                raise ValueError(f"the table holds {words}")
    return value


# Enum member name to number, as the client has the enum (M13-05).
EnumMap = Annotated[dict[EnumMember, Int], BeforeValidator(_enum_member_keys)]

# The absent reasons of a schema-3 section whose gather was blocked by
# combat, or by not knowing (Actions.lua's combatReason). Since round 2 of
# M13-05 the addon writes one only when nothing was gathered for the section
# in that session: a good record from earlier in the session is kept.
COMBAT_REASON_PREFIXES = ("in combat:", "InCombatLockdown missing", "InCombatLockdown raised")
COMBAT_NOTE = (
    "the addon was in combat (or could not tell) at its last gather of this section in the "
    "session that wrote this file, and had gathered nothing for it earlier in that session"
)


class AbsentProbedSection(AbsentSection):
    """A schema-3 section absent with the addon's reason. `probes` is there
    when the reason is a missing function or a call that gave nothing (the
    probes say what was asked); the combat reasons call nothing and carry
    none, and are written only when nothing was gathered for the section in
    that session."""

    probes: Lst[ApiProbe] | None = None

    @model_validator(mode="after")
    def _combat_calls_nothing(self) -> Self:
        if self.probes is not None and self.absent.startswith(COMBAT_REASON_PREFIXES):
            raise ValueError("a combat reason carries probes, yet a blocked gather calls nothing")
        return self


class SpellbookLine(_Record):
    """One skill line of the player's spellbook: where its items start
    (`offset`, the slot before its first) and how many there are; the line's
    name is not recorded."""

    index: Int
    offset: Int | None = None
    count: Int | None = None
    guild: bool | None = None
    hidden: bool | None = None
    spec_id: Int | None = None
    off_spec_id: Int | None = None


class SpellbookItem(_Record):
    """One spellbook item; future (not yet learned) spells are items too.
    `type` is the client's raw `Enum.SpellBookItemType` number, named by the
    record's `item_types`; `action_id` and `spell_id` are raw (a flyout's
    action id is not a spell id). `subtext` is where a rank shows, when the
    client gives one."""

    slot: Int
    skill_line: Int
    type: Int | None = None
    action_id: Int | None = None
    spell_id: Int | None = None
    spell_name: SpellText | None = None
    subtext: SpellText | None = None
    passive: bool | None = None
    off_spec: bool | None = None


class Spellbook(_Section):
    """`spellbook` (schema 3): the player's spellbook, read out of combat.
    `item_types` is the client's `Enum.SpellBookItemType`, member name to
    number; missing when the client had no such table."""

    item_types: EnumMap | None = None
    skill_lines: Lst[SpellbookLine]
    list_: Lst[SpellbookItem] = Field(alias="list")
    probes: Lst[ApiProbe]


class ActionSlot(_Record):
    """One filled action slot. `id` only when the client gave a number. A
    macro slot keeps an id only, never the macro's name or body: with no
    `sub_type` the id is the macro index (confirmed for an account macro on
    build 71139, M24-06; a character macro's is **[verify]**); with the
    sub_type `spell`, it is the id of the spell the macro shows now
    (confirmed on build 71139, M24-06); with `item`, the item's id
    **[verify]**. An equipment-set slot has none (its id is the set's
    name)."""

    slot: Int
    type: ActionWord | None = None
    id: Int | None = None
    sub_type: ActionWord | None = None


class ActionBars(_Section):
    """`actionbars` (schema 3): slots `first_slot` to `last_slot` walked,
    the filled ones listed, read out of combat. The addon walks each slot
    of the range once, so a range that runs backwards, a slot listed twice
    and a slot outside the range are refused (M13-70): each is a file the
    addon cannot have written, and a reader that kept one would leave every
    tool built on the slots to pick which entry counts."""

    first_slot: Int
    last_slot: Int
    slots: Lst[ActionSlot]
    probes: Lst[ApiProbe]

    @model_validator(mode="after")
    def _slots_walked_once(self) -> Self:
        _check_slots_walked_once(self.first_slot, self.last_slot, [s.slot for s in self.slots])
        return self


class Binding(_Record):
    """One binding command and the keys `GetBindingKey` returned for it."""

    command: BindingCommand
    keys: Lst[BindingKey]


class Bindings(_Section):
    """`bindings` (schema 3), read out of combat: the commands with a key.
    `commands` counts every command `GetBinding` listed; `commands_left_out`
    the commands that are not a plain upper-case name (text after the name,
    as in `MACRO x`, or other characters), never asked about, so the listed
    commands and the left-out ones add up to at most `commands`. `GetBinding` lists
    named commands; whether a key bound straight to a spell, macro, item or
    click is listed at all is **[verify]**, so such keys may be in neither
    count. `keys_left_out` counts the keys that were not printable ASCII
    without a space. `binding_set` is `GetCurrentBindingSet`'s raw value;
    `account_bindings` and `character_bindings` are the client's
    `ACCOUNT_BINDINGS` and `CHARACTER_BINDINGS`, which name it."""

    binding_set: Int | None = None
    account_bindings: Int | None = None
    character_bindings: Int | None = None
    commands: Count
    commands_left_out: Count
    keys_left_out: Count
    list_: Lst[Binding] = Field(alias="list")
    probes: Lst[ApiProbe]

    @model_validator(mode="after")
    def _counts_add_up(self) -> Self:
        if len(self.list_) + self.commands_left_out > self.commands:
            raise ValueError(
                "the listed and left-out commands add up to more than the commands counted"
            )
        return self


class CharDBV3(_CharDB):
    """`WowLabCharDB`, schema 3 (M13-05): schema 2 plus `left_out_config`
    or `left_out_config_absent` on `talents.legacy` (`LegacyTalentsV3`) and
    three sections, `spellbook`, `actionbars` and `bindings`. Every other
    section is read exactly as in schema 2."""

    schema_: Literal[3] = Field(alias="schema")
    talents: TalentsV3 | None = None
    customization: (
        Annotated[
            Annotated[CustomizationV2, Tag(_P)] | Annotated[AbsentCustomizationV2, Tag(_A)],
            _SPLIT,
        ]
        | None
    ) = None
    spellbook: (
        Annotated[Annotated[Spellbook, Tag(_P)] | Annotated[AbsentProbedSection, Tag(_A)], _SPLIT]
        | None
    ) = None
    actionbars: (
        Annotated[Annotated[ActionBars, Tag(_P)] | Annotated[AbsentProbedSection, Tag(_A)], _SPLIT]
        | None
    ) = None
    bindings: (
        Annotated[Annotated[Bindings, Tag(_P)] | Annotated[AbsentProbedSection, Tag(_A)], _SPLIT]
        | None
    ) = None


class AccountDBV1(_Record):
    """`WowLabDB`, schema 1: holds only `schema` (every section is per
    character in schema 1); anything else is kept as an unknown key."""

    schema_: Literal[1] = Field(alias="schema")


class AccountDBV2(_Record):
    """`WowLabDB`, schema 2: as schema 1, only the number differs (the addon
    writes one schema number into both variables)."""

    schema_: Literal[2] = Field(alias="schema")


class AccountDBV3(_Record):
    """`WowLabDB`, schema 3: as schema 1, only the number differs."""

    schema_: Literal[3] = Field(alias="schema")


# ─── schema 5 text (M20-13) ──────────────────────────────────────────────────

# Since schema 5 (ADR-0026, note of 2026-11-20) the addon keeps text the
# owner typed, as the client returns it: macro names and bodies, binding
# commands such as `MACRO <name>` or `CLICK <frame>:<button>`, the
# character's name, realm and guild. Each is accepted as text of bounded
# length that encodes as UTF-8 (a byte the file holds that is not UTF-8
# comes back from `luadata` as a lone surrogate, which no JSON can carry);
# names, keys and commands hold no control character, a macro body may hold
# line breaks and tabs. What a report prints of it is escaped there.
OWN_TEXT_LIMIT = 255
MACRO_BODY_LIMIT = 4096
BINDING_TEXT_LIMIT = 1024
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_BODY_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_OWN_GUID = re.compile(r"Player-[0-9]{1,10}-[0-9A-Fa-f]{1,32}")


def _encodes(value: str) -> bool:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _own_text_fits(value: str, limit: int) -> bool:
    return 0 < len(value) <= limit and _encodes(value) and not _CONTROL.search(value)


def _own_text(limit: int) -> Callable[[str], str]:
    def check(value: str) -> str:
        if not _own_text_fits(value, limit):
            raise ValueError(
                f"the text is not 1 to {limit} characters of UTF-8 with no control character"
            )
        return value

    return check


def _macro_body(value: str) -> str:
    if len(value) > MACRO_BODY_LIMIT or not _encodes(value) or _BODY_CONTROL.search(value):
        raise ValueError(
            f"the body is not at most {MACRO_BODY_LIMIT} characters of UTF-8 with no control "
            "character but a line break or tab"
        )
    return value


# A macro's name, the character's name, realm or guild, a key as the client names it.
OwnText = Annotated[str, AfterValidator(_own_text(OWN_TEXT_LIMIT))]
# A binding command as the client returns it (schema 5).
BindingText = Annotated[str, AfterValidator(_own_text(BINDING_TEXT_LIMIT))]
MacroBody = Annotated[str, AfterValidator(_macro_body)]


# ─── schema 4 (M15-01) ───────────────────────────────────────────────────────

# The values of `identity`, each written as exactly one of `<field>` and
# `<field>_absent` (lab/addon/WowLab/Identity.lua).
IDENTITY_FIELDS: tuple[str, ...] = ("race_id", "sex_raw", "class_id", "class_file")
# A race or class id is a DB2 row id: a whole number from 1 to the largest
# 32-bit signed integer (the id column's width, not a count of races or
# classes, so no game data is assumed).
ID_MAX = 2**31 - 1
SET_ASIDE_SUFFIX = "_set_aside"
_CLASS_FILE = re.compile(r"[A-Z_]{1,32}")
# What each value must be, as the set-aside reason says it.
_IDENTITY_SHAPES: dict[str, str] = {
    "race_id": f"a whole number from 1 to {ID_MAX}",
    "sex_raw": f"a whole number from {-INT_BOUND} to {INT_BOUND}",
    "class_id": f"a whole number from 1 to {ID_MAX}",
    "class_file": "1 to 32 capital letters or underscores",
    # Schema 5 (M20-13).
    "guid": "a player GUID (Player-<realm id>-<hex>)",
    "name": "1 to 255 characters of text with no control character",
    "realm": "1 to 255 characters of text with no control character",
    "guild": "1 to 255 characters of text with no control character",
}
ClassFile = Annotated[str, StringConstraints(pattern=r"^[A-Z_]{1,32}$")]


def _identity_fits(name: str, value: object) -> bool:
    if name == "class_file":
        return isinstance(value, str) and _CLASS_FILE.fullmatch(value) is not None
    if name == "guid":
        return isinstance(value, str) and _OWN_GUID.fullmatch(value) is not None
    if name in OWN_FIELDS:
        return isinstance(value, str) and _own_text_fits(value, OWN_TEXT_LIMIT)
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    if name == "sex_raw":
        return _in_bound(value)
    return 1 <= value <= ID_MAX


class Identity(_Section):
    """`identity` (schema 4, M15-01): the character's race, body type and
    class as the client answered on entering the world (and after an applied
    barber-shop change). Each of `race_id` (the third return of
    `UnitRace("player")`), `sex_raw` (the first return of `UnitSex("player")`
    as the client gives it: 1 unknown, 2 male, 3 female, from memory
    [verify]), `class_id` and `class_file` (the third and second returns of
    `UnitClass("player")`) is written as exactly one of the value and
    `<field>_absent`, the addon's reason.

    A value this reader cannot take is set aside instead of refusing the
    file (M15-01): a race or class id that is not a whole number from 1 to
    ID_MAX, a `sex_raw` that is not a whole number within INT_BOUND, a class
    file that is not 1 to 32 capital letters or underscores, a value written
    beside its own `_absent` reason, or an `_absent` that is not a non-empty
    text. What was set aside is dropped, never echoed, and
    `<field>_set_aside` says why; only this reader writes that key, so one
    in the file is refused, as `_clipped` is. `identity_of` turns the record
    into the reports' `CharIdentity`."""

    reason_fields: ClassVar[tuple[str, ...]] = tuple(f"{f}_absent" for f in IDENTITY_FIELDS)
    reader_flags: ClassVar[tuple[str, ...]] = tuple(f + SET_ASIDE_SUFFIX for f in IDENTITY_FIELDS)
    # The values this schema's record holds (IdentityV5 adds four).
    value_fields: ClassVar[tuple[str, ...]] = IDENTITY_FIELDS

    race_id: Int | None = None
    race_id_absent: Reason | None = None
    race_id_absent_clipped: ClippedReason | None = None
    race_id_set_aside: Reason | None = None
    sex_raw: Int | None = None
    sex_raw_absent: Reason | None = None
    sex_raw_absent_clipped: ClippedReason | None = None
    sex_raw_set_aside: Reason | None = None
    class_id: Int | None = None
    class_id_absent: Reason | None = None
    class_id_absent_clipped: ClippedReason | None = None
    class_id_set_aside: Reason | None = None
    class_file: ClassFile | None = None
    class_file_absent: Reason | None = None
    class_file_absent_clipped: ClippedReason | None = None
    class_file_set_aside: Reason | None = None

    @classmethod
    def _clip(cls, data: dict[Any, Any], from_file: bool) -> dict[Any, Any]:
        data = dict(data)
        for name in cls.value_fields:
            flag = name + SET_ASIDE_SUFFIX
            if from_file and flag in data:
                raise ValueError(f"{flag} is written by this reader, never by the addon")
            if flag in data:  # this reader's own output, read again (--json)
                continue
            # None is a key not written (a Lua table holds no nil; only
            # this reader's own --json output, read again, has one).
            absent = f"{name}_absent"
            why: list[str] = []
            reason = data.get(absent)
            if reason is not None and not (isinstance(reason, str) and reason):
                del data[absent]
                why.append(f"{absent} is not a non-empty text")
            if data.get(name) is not None:
                if not _identity_fits(name, data[name]):
                    del data[name]
                    why.append(f"{name} is not {_IDENTITY_SHAPES[name]}")
                elif data.get(absent) is not None:
                    del data[name]
                    why.append(f"{name} is written beside {absent}")
            if why:
                data[flag] = "; ".join(why) + "; set aside by the reader"
        return super()._clip(data, from_file)


class AccountDBV4(_Record):
    """`WowLabDB`, schema 4: as schema 1, only the number differs."""

    schema_: Literal[4] = Field(alias="schema")


class CharDBV4(CharDBV3):
    """`WowLabCharDB`, schema 4 (M15-01): schema 3 plus one section,
    `identity` (`Identity`, or absent with the addon's reason). Every other
    section is read exactly as in schema 3, and a schema-4 record is a
    `CharDBV3` to every reader of the schema-3 sections."""

    schema_: Literal[4] = Field(alias="schema")  # type: ignore[assignment]
    identity: (
        Annotated[Annotated[Identity, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT] | None
    ) = None


# ─── schema 5 (M20-13) ───────────────────────────────────────────────────────

# A link as the client gives it since schema 5: a crafter's GUID
# (`Player-<realm id>-<hex>`) may stay in the item string.
ItemLinkV5 = Annotated[
    str,
    StringConstraints(
        max_length=1024,
        pattern=(
            r"^\|c[0-9A-Za-z:]{1,16}\|Hitem:[0-9A-Za-z:\-]*"
            r"\|h\[[^\x00-\x1f\x7f-\x9f\]\p{Cf}\p{Zl}\p{Zp}]*\]\|h\|r$"
        ),
    ),
]


class GearSlotV5(GearSlot):
    """A gear slot in schema 5: the link as the client gives it, a crafter's
    GUID included; `crafter_removed` is no longer written (False: nothing
    was removed)."""

    link: ItemLinkV5
    crafter_removed: bool = False


class GearV5(Gear):
    slots: Lst[GearSlotV5]  # type: ignore[assignment]


class _Quiet(_Record):
    """Schema 5: `probes` only in a debug session (an empty list here when
    the file holds none); outside one `dropped`, the calls that raised plus
    the values dropped as secret or untestable over every probe but
    issecretvalue's own."""

    dropped: Count | None = None


class SpellbookV5(Spellbook, _Quiet):
    probes: Lst[ApiProbe] = Field(default_factory=list)


class ActionBarsV5(ActionBars, _Quiet):
    probes: Lst[ApiProbe] = Field(default_factory=list)


class AbsentProbedSectionV5(AbsentProbedSection, _Quiet):
    """A schema-5 section of `Actions.lua` absent with the addon's reason."""


class BindingV5(Binding):
    """A binding command as the client returns it (`MACRO <name>` and
    `CLICK <frame>:<button>` included), and every key it has, as text."""

    command: BindingText
    keys: Lst[OwnText]


# A binding command that is a plain upper-case name (Actions.lua's test,
# `^[%u%d_]+$`); `MACRO x`, `CLICK f:b` and the like are not.
PLAIN_COMMAND = re.compile(r"[A-Z0-9_]+")


def keyed_not_plain(record: Bindings) -> int:
    """The commands with a key in `record` that are not a plain upper-case
    name (M20-16)."""
    return sum(1 for b in record.list_ if PLAIN_COMMAND.fullmatch(b.command) is None)


class BindingsV5(Bindings, _Quiet):
    """`bindings` in schema 5: every command `GetBinding` lists, as the
    client returns it, with its keys (whether that list holds `MACRO`,
    `SPELL`, `ITEM` and `CLICK` commands is [verify]). `commands_left_out` and
    `keys_left_out` are not written any more; they read 0 (nothing is left
    out). `commands_not_plain` (M20-16; absent from a file the M20-13 addon
    wrote) counts the listed commands, keyed or not, that are not a plain
    upper-case name; the keyed ones are in `list`, so it is at least their
    number and at most `commands`. `binding_sets` (M21-11; absent from an
    earlier file) is the client's `Enum.BindingSet`, member name to number,
    which names `binding_set`; the M21-11 addon no longer asks for
    `account_bindings` and `character_bindings`, which the client never
    gave as numbers."""

    commands_left_out: Count = 0
    keys_left_out: Count = 0
    commands_not_plain: Count | None = None
    binding_sets: EnumMap | None = None
    list_: Lst[BindingV5] = Field(alias="list")  # type: ignore[assignment]
    probes: Lst[ApiProbe] = Field(default_factory=list)

    @model_validator(mode="after")
    def _not_plain_fits(self) -> Self:
        count = self.commands_not_plain
        if count is not None and not keyed_not_plain(self) <= count <= self.commands:
            raise ValueError(
                "commands_not_plain is below the listed commands that are not plain, "
                "or above the commands counted"
            )
        return self


class Macro(_Record):
    """One macro as `GetMacroInfo` returns it: its index, account-wide or
    this character's, its name, icon (a number, or `icon_text` when the
    client gives text) and body."""

    index: Int
    scope: Literal["account", "character"]
    name: OwnText
    icon: Int | None = None
    icon_text: OwnText | None = None
    body: MacroBody | None = None


# The addon walks at most this many macros per scope (Actions.lua).
MAX_MACROS_PER_SCOPE = 256


class Macros(_Section, _Quiet):
    """`macros` (schema 5, M20-13): `account` and `character` are
    `GetNumMacros`'s counts; the account macros are indices 1 to `account`,
    this character's start at `first_character_index`
    (the account's macro slots + 1). `account_slots_from` (M20-16; absent
    from a file the M20-13 addon wrote) says where the account's slot count
    came from: `MacroConsts` (M21-11: the client's
    `Constants.MacroConsts.MAX_ACCOUNT_MACROS`), `MAX_ACCOUNT_MACROS` (the
    global), or `fallback`, the addon's own 120, Blizzard's value in the
    API list, when the client gave neither. A macro
    listed twice, or at an index the counts do not reach, is refused: the
    addon cannot have written it."""

    account: Count
    character: Count
    first_character_index: Int
    account_slots_from: Literal["MacroConsts", "MAX_ACCOUNT_MACROS", "fallback"] | None = None
    list_: Lst[Macro] = Field(alias="list")
    probes: Lst[ApiProbe] = Field(default_factory=list)

    @model_validator(mode="after")
    def _indices_in_range(self) -> Self:
        seen: set[int] = set()
        first = self.first_character_index
        for macro in self.list_:
            if macro.index in seen:
                raise ValueError(f"macro index {macro.index} is listed more than once")
            seen.add(macro.index)
            if macro.scope == "account":
                last = min(self.account, MAX_MACROS_PER_SCOPE)
                ok = 1 <= macro.index <= last
            else:
                last = first + min(self.character, MAX_MACROS_PER_SCOPE) - 1
                ok = first <= macro.index <= last
            if not ok:
                raise ValueError(f"macro index {macro.index} is outside its scope's range")
        return self


# The character's own values, schema 5 (Identity.lua), each one of the
# value and `<field>_absent`.
OWN_FIELDS: tuple[str, ...] = ("guid", "name", "realm", "guild")


class IdentityV5(Identity):
    """`identity` in schema 5: schema 4's values plus the character's own
    `guid` (`UnitGUID("player")`), `name` (`UnitName("player")`), `realm`
    (`GetRealmName()`; since M20-16 `GetNormalizedRealmName()` when it gives
    none, named by `realm_from`, with `realm_normalized`) and `guild`
    (`GetGuildInfo("player")`), each one of the value and `<field>_absent`. A value that does not fit is set aside
    with a reason, as schema 4's are.

    `realm_from = "full_name"` (the second return of `UnitFullName("player")`)
    was written by the M20-16 to M20-19 addons only; on Forever that value is
    very likely the character's second name, not a realm (not yet
    confirmed). Since M21-11 the addon keeps it as `second_name`, with
    `second_name_from = "full_name"`, when neither realm call gives a
    realm, and never as the realm."""

    value_fields: ClassVar[tuple[str, ...]] = IDENTITY_FIELDS + OWN_FIELDS
    reason_fields: ClassVar[tuple[str, ...]] = (
        *(f"{f}_absent" for f in IDENTITY_FIELDS + OWN_FIELDS),
        "realm_tried",
    )
    reader_flags: ClassVar[tuple[str, ...]] = tuple(
        f + SET_ASIDE_SUFFIX for f in IDENTITY_FIELDS + OWN_FIELDS
    )

    guid: OwnText | None = None
    guid_absent: Reason | None = None
    guid_absent_clipped: ClippedReason | None = None
    guid_set_aside: Reason | None = None
    name: OwnText | None = None
    name_absent: Reason | None = None
    name_absent_clipped: ClippedReason | None = None
    name_set_aside: Reason | None = None
    realm: OwnText | None = None
    realm_absent: Reason | None = None
    realm_absent_clipped: ClippedReason | None = None
    realm_set_aside: Reason | None = None
    # M20-16: which source gave the realm (absent from a file the M20-13
    # addon wrote: GetRealmName), and True when only the normalized form
    # (no spaces) was available.
    realm_from: Literal["realm_name", "normalized_realm_name", "full_name"] | None = None
    realm_normalized: bool | None = None
    # M20-17: what each source asked before `realm_from` gave (nil, an empty
    # string, another type, or a secret value), as the addon words it.
    realm_tried: Reason | None = None
    realm_tried_clipped: ClippedReason | None = None
    # M21-11: the second return of UnitFullName("player") when no realm call
    # gave a realm: Forever's second name (not yet confirmed).
    second_name: OwnText | None = None
    second_name_from: Literal["full_name"] | None = None
    guild: OwnText | None = None
    guild_absent: Reason | None = None
    guild_absent_clipped: ClippedReason | None = None
    guild_set_aside: Reason | None = None


class CombatLog(_Section):
    """`combatlog` (schema 5, M20-19): the lab-addon's combat-log switch.
    `switches` counts every switch it made, kept across sessions; `last_at`
    (`time()`), `last_to` and `last_why` are the last one; `mine`: the log
    was on because the addon turned it on; `paused`: switched off with
    `/wowlab combatlog off`; `log_on`: the log's state at the switch's last
    check; `hands_off`: a log the addon had turned on was turned off outside
    it, so it was left off for that session; `advanced`: the Advanced Combat
    Logging setting at the last switch on; `dormant`: why the switch did
    nothing that session; `refused_in_combat`: switches the game refused in
    combat (tried again when the fight ended). M21-11 (absent from an
    earlier file): `state_from`, the call that last said the log's state
    (`IsLoggingCombat`, the documented `C_ChatInfo.IsLoggingCombat`, or
    `LoggingCombat`); `advanced_from`, where `advanced` came from
    (`IsLoggingCombat` or `setting`)."""

    idle_minutes: Annotated[int, Field(ge=1, le=120)] | None = None
    switches: Count | None = None
    last_at: Int | None = None
    last_to: Literal["on", "off"] | None = None
    last_why: Reason | None = None
    mine: bool | None = None
    paused: bool | None = None
    log_on: bool | None = None
    hands_off: bool | None = None
    advanced: bool | None = None
    state_from: Literal["IsLoggingCombat", "LoggingCombat"] | None = None
    advanced_from: Literal["IsLoggingCombat", "setting"] | None = None
    dormant: Reason | None = None
    refused_in_combat: Count | None = None


class Gathered(_Record):
    """One entry of `gathered`: a section key and `time()` at its last
    gather in the session that wrote the file. `at_logout` (M20-17): True
    when the pass at logout gathered it (nothing earlier in that session, or
    the first identity record with a realm); left out otherwise."""

    section: SkipKey
    at: Int
    at_logout: bool | None = None
    # M20-17 round 1: the field (identity: "realm") that a read at logout
    # supplied, with the keys that belong to it, into the record gathered
    # at `at`; the rest of the record is from that earlier gather.
    again_at_logout: Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,32}$")] | None = None


class AccountDBV5(_Record):
    """`WowLabDB`, schema 5: as schema 1, only the number differs."""

    schema_: Literal[5] = Field(alias="schema")


class CharDBV5(CharDBV4):
    """`WowLabCharDB`, schema 5 (M20-13; ADR-0026, note of 2026-11-20):
    schema 4 plus what the owner's own account shows, as the client returns
    it (`macros`, every binding command, the character's GUID, name, realm
    and guild, links with a crafter's GUID) and the quieter addon's keys
    (`debug`, `announced`, `gathered`, `written_at`, `written_by`; `probes`
    only in a debug session, `dropped` in their place). A schema-5 record
    is a `CharDBV4` to every reader of the schema-4 sections."""

    schema_: Literal[5] = Field(alias="schema")  # type: ignore[assignment]
    debug: bool | None = None
    announced: Int | None = None
    gathered: Lst[Gathered] | None = None
    written_at: Int | None = None
    written_by: Literal["logout", "save"] | None = None
    gear: (
        Annotated[Annotated[GearV5, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT] | None
    ) = None
    spellbook: (
        Annotated[
            Annotated[SpellbookV5, Tag(_P)] | Annotated[AbsentProbedSectionV5, Tag(_A)], _SPLIT
        ]
        | None
    ) = None
    actionbars: (
        Annotated[
            Annotated[ActionBarsV5, Tag(_P)] | Annotated[AbsentProbedSectionV5, Tag(_A)], _SPLIT
        ]
        | None
    ) = None
    bindings: (
        Annotated[
            Annotated[BindingsV5, Tag(_P)] | Annotated[AbsentProbedSectionV5, Tag(_A)], _SPLIT
        ]
        | None
    ) = None
    identity: (
        Annotated[Annotated[IdentityV5, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT] | None
    ) = None
    macros: (
        Annotated[Annotated[Macros, Tag(_P)] | Annotated[AbsentProbedSectionV5, Tag(_A)], _SPLIT]
        | None
    ) = None
    # M20-19: from a lab-addon with the combat-log switch; absent before it.
    combatlog: (
        Annotated[Annotated[CombatLog, Tag(_P)] | Annotated[AbsentSection, Tag(_A)], _SPLIT] | None
    ) = None


# A character or account document of any schema this reader knows.
CharDB = CharDBV1 | CharDBV2 | CharDBV3 | CharDBV4 | CharDBV5
AccountDB = AccountDBV1 | AccountDBV2 | AccountDBV3 | AccountDBV4 | AccountDBV5

CHAR_SCHEMAS: Mapping[
    int, type[CharDBV1] | type[CharDBV2] | type[CharDBV3] | type[CharDBV4] | type[CharDBV5]
] = {
    1: CharDBV1,
    2: CharDBV2,
    3: CharDBV3,
    4: CharDBV4,
    5: CharDBV5,
}
ACCOUNT_SCHEMAS: Mapping[
    int,
    type[AccountDBV1]
    | type[AccountDBV2]
    | type[AccountDBV3]
    | type[AccountDBV4]
    | type[AccountDBV5],
] = {
    1: AccountDBV1,
    2: AccountDBV2,
    3: AccountDBV3,
    4: AccountDBV4,
    5: AccountDBV5,
}


# ─── loading ─────────────────────────────────────────────────────────────────


def _loc(loc: tuple[int | str, ...]) -> str:
    out = ""
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        elif part.startswith("<") or part in ("list[...]", "function-before[_empty_list(), list]"):
            continue
        else:
            out += f".{part}" if out else part
    return out


def _explain(variable: str, exc: ValidationError) -> str:
    """Where and why, from the error's location and message only: the input
    value is never echoed (it may be text a tampered file carries)."""
    errors = exc.errors(include_input=False, include_url=False)
    parts = []
    for error in errors[:3]:
        where = _loc(tuple(error["loc"]))
        parts.append(
            f"{variable}.{where}: {error['msg']}" if where else f"{variable}: {error['msg']}"
        )
    more = f" (and {len(errors) - 3} more)" if len(errors) > 3 else ""
    return "; ".join(parts) + more


def _schema_model[M: BaseModel](variable: str, value: object, schemas: Mapping[int, type[M]]) -> M:
    if not isinstance(value, dict):
        raise LabAddonError(f"{variable} is not a table")
    schema = value.get("schema")
    known = ", ".join(str(s) for s in sorted(schemas))
    if schema is None:
        raise LabAddonError(f"{variable} has no schema number; this reader knows schema {known}")
    if isinstance(schema, bool) or not isinstance(schema, int):
        raise LabAddonError(
            f"{variable}.schema is not a whole number; this reader knows schema {known}"
        )
    if not 0 <= schema <= 9999:  # checked before the number is ever formatted
        raise LabAddonError(
            f"{variable}.schema is out of range; this reader knows schema {known} only"
        )
    model = schemas.get(schema)
    if model is None:
        raise LabAddonError(
            f"{variable} is schema {schema}, and this reader knows schema {known} only: "
            "it was written by another version of the lab-addon; nothing was read"
        )
    try:
        return model.model_validate(value, context={_FROM_FILE: True})
    except ValidationError as exc:
        raise LabAddonError(
            f"{variable} does not fit the schema-{schema} model: {_explain(variable, exc)}"
        ) from None


def load_char(value: object) -> CharDB:
    """`WowLabCharDB` as `luadata.LuaDocument.to_python` gives it."""
    return _schema_model(CHAR_VARIABLE, value, CHAR_SCHEMAS)


def load_account(value: object) -> AccountDB:
    """`WowLabDB` as `luadata.LuaDocument.to_python` gives it."""
    return _schema_model(ACCOUNT_VARIABLE, value, ACCOUNT_SCHEMAS)


def _variable(data: bytes, variable: str) -> object:
    values = luadata.parse(data).to_python()
    if variable not in values:
        names = sorted(values)
        shown = [name if len(name) <= 64 else name[:64] + "..." for name in names[:10]]
        found = ", ".join(shown) or "nothing"
        if len(names) > 10:
            found += f" and {len(names) - 10} more"
        raise LabAddonError(
            f"the file assigns no {variable} (it assigns {len(names)} names: {found})"
        )
    value = values[variable]
    if value is None:
        raise LabAddonError(f"the file sets {variable} to nil")
    return value


def parse_char(data: bytes) -> CharDB:
    """A character's `WowLab.lua`, from its bytes."""
    return load_char(_variable(data, CHAR_VARIABLE))


def parse_account(data: bytes) -> AccountDB:
    """The account's `WowLab.lua`, from its bytes."""
    return load_account(_variable(data, ACCOUNT_VARIABLE))


def _install_root_of(path: Path) -> Path | None:
    """The install root a file in a flavor's `WTF/Account/` tree lies under,
    as `path` spells it: the folder above the flavor folder that holds the
    first `WTF/Account` pair of folders in it (compared without case), so no
    folder name below the account (a realm folder named `WTF`, say) can move
    it. None when `path` has no such pair with a flavor folder and a root
    above it. Nothing is opened; the names come from the path, never a
    flavor (L6). For a library caller that gives no root; the CLI gives the
    install's."""
    parts = Path(path).absolute().parts
    for i in range(2, len(parts) - 1):
        if (
            parts[i].casefold() == _WTF.casefold()
            and parts[i + 1].casefold() == _ACCOUNT.casefold()
        ):
            return Path(*parts[: i - 1])
    return None


def _read(path: Path, root: Path | None = None) -> bytes:
    """The file's bytes within `luadata.MAX_FILE_BYTES`, opened from the
    install root one folder at a time (M16-65): `root` when given, else the
    root `_install_root_of` reads from the path, so a folder on the way that
    is a link (an account folder swapped for one, say) is refused with the
    folder named. A path with no install root in it has only its last part
    checked."""
    path = Path(path)
    home = root if root is not None else _install_root_of(path)
    if home is None:
        return snapshot.read_regular_file(path, limit=luadata.MAX_FILE_BYTES)
    return snapshot.read_regular_file(path, limit=luadata.MAX_FILE_BYTES, root=Path(home))


def read_file_bytes(path: Path, *, root: Path | None = None) -> bytes:
    """A `WowLab.lua`'s bytes, read as `read_char` and `read_account` read
    them (read-only, L1): from the install root one folder at a time, within
    `luadata.MAX_FILE_BYTES`. For another reader of the same file (the crew
    book, `crewbook`, M19-02)."""
    return _read(path, root)


def read_char(path: Path, *, root: Path | None = None) -> CharDB:
    """Read a character's `WowLab.lua` (read-only; writes nothing, L1), from
    the install root (`root`, else the one the path spells) one folder at a
    time, so a linked folder on the way is refused (M16-65)."""
    return parse_char(_read(path, root))


def read_account(path: Path, *, root: Path | None = None) -> AccountDB:
    """Read the account's `WowLab.lua` (read-only; writes nothing, L1), from
    the install root as `read_char` reads one (M16-65)."""
    return parse_account(_read(path, root))


# ─── every character (§14.4, M12-09) ─────────────────────────────────────────


LAB_FILE_NAME = f"{ADDON_NAME}.lua"  # a character's file in its SavedVariables/

_WTF = "WTF"
_ACCOUNT = "Account"
_SAVED_VARIABLES = "SavedVariables"
# File-map entries for what a name directly in an account folder can be when
# it is not a file the map names: a realm-name folder or a digits folder.
_REALM_ENTRIES = frozenset({"realm-folder", "numeric-folder"})
# The most `survey` reads in one run, all files together (M12-09). A real
# `WowLab.lua` is tens of KB to a few MB, so a real install stays far below
# it; it bounds what a folder of large or hard-linked copies can cost. It
# counts bytes, not parse cost: dense files take longer and keep more memory
# per byte than real ones. Each file is also bounded on its own
# (`luadata.MAX_FILE_BYTES`); a file over that bound, or over this whole one,
# is refused on its own without charging this one.
MAX_SURVEY_BYTES = 64 * 1024 * 1024

NOT_FOLLOWED = f"a link, not followed; {snapshot.not_read_through('folder')}"
LINKED_FILE = f"a link, not followed; {snapshot.not_read_through('file')}"
NOT_REGULAR = "not a regular file (a FIFO, socket or device), so it was not opened"
A_FOLDER = "a folder, not a file"

# What `CharacterFile.file` names: the file read, or the folder wowlab could
# not look inside (the character folder or its SavedVariables/), or, with
# `no_lab_file`, a character folder that holds no `WowLab.lua` (M16-35).
Place = Literal["file", "saved_variables_folder", "character_folder", "no_lab_file"]

# The character's own CVar file and macro file, which a folder without a
# `WowLab.lua` is described by (M16-35), as the file map names them.
CONFIG_FILE_NAME = "config-cache.wtf"
MACROS_FILE_NAME = "macros-cache.txt"
# The most `survey` reads of one of those two files to count what it holds
# (a real one is a few KB; a file over it is named, not read), and of all of
# them together in one run. Neither is charged to `MAX_SURVEY_BYTES`.
MAX_COUNTED_FILE_BYTES = 256 * 1024
MAX_COUNTED_TOTAL_BYTES = 8 * 1024 * 1024
_COUNTED_FILE_WORDS = "256 KiB"


class FolderFacts(BaseModel):
    """What a character folder without a `WowLab.lua` shows from its other
    files (M16-35, `survey(every_folder=True)`): "no lab record" and three
    counts. Each of the two file counts is exactly one of the value and
    `<count>_absent`, a reason.

    `cvars` is the number of CVar names (case folded) set in the folder's
    `config-cache.wtf`, `macros` the macro records in its `macros-cache.txt`,
    and `saved_variables` the addon files in its `SavedVariables/` (no
    `.lua.bak`). The two files are matched by name with case folded and
    counted in one pass by the grammar `cvar list` and `macros list` parse
    with (`wtfconfig.count_cvar_names`, `count_macro_records`); a file
    absent, over `MAX_COUNTED_FILE_BYTES`, past `MAX_COUNTED_TOTAL_BYTES`
    for the run ("not counted") or that could not be read gives the reason
    instead. `twins` are the character folders of the other shape in the
    same account whose first name matches (`layout.Character.twins`), each
    as `<realm or digits folder>/<character folder>`: a name match, not
    proof of the same character.

    `first_name_folder` is True for a folder of the realm-name shape
    (`<Realm>/<First>/`) that has a twin of the digits shape: the layout's
    shapes decide it, never the flavor. On the Forever beta such a folder
    holds only `AddOns.txt` **[verify]** (`docs/LAB_FILE_MAP.md`) and the
    lab-addon writes nothing there, so `char list` counts it apart from the
    character folders."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    cvars: int | None = None
    cvars_absent: str | None = None
    macros: int | None = None
    macros_absent: str | None = None
    saved_variables: int
    twins: list[FsText] = Field(default_factory=list)
    first_name_folder: bool = False

    @model_validator(mode="after")
    def _value_or_reason(self) -> Self:
        for name in ("cvars", "macros"):
            if (getattr(self, name) is None) == (getattr(self, f"{name}_absent") is None):
                raise ValueError(f"exactly one of {name} and {name}_absent is set")
        return self


class CharacterFile(BaseModel):
    """One character folder's `WowLab.lua` as `survey` found it: its
    `summary` (and, unless the caller asked not to keep it, the parsed
    `record`), or the reason it could not be read (`error`), never both.

    `label` is the character folder's name as it is on disk (§14.4), and
    `realm_folder` the folder above it: a realm name (`shape` `realm_name`)
    or, on Forever, a digits folder (`numeric_folder`), which is not a realm
    name. A row is a folder, not proof of a character: a renamed or
    transferred character (and a deleted one **[verify]**) leaves its folder
    and last save behind (GLOSSARY, Identity). `wowlab char show --character`
    takes `<realm_folder>/<label>` for a folder the layout lists; a linked
    character folder (`place` `character_folder`) is not one of them.

    `file` is the file read, relative to the flavor folder and `/`-separated
    (`place` `file`), or, when wowlab could not look inside the character
    folder or its SavedVariables/, that folder (`place` says which).
    `mtime_ns` is the file's modification time as the walk saw it: the
    client's last save, unless something wrote the file since (a wowlab snap
    restore, undo or sv merge, or a copy); the addon records no time of its
    own. It is None when no regular file was looked at. An `error` never
    holds an absolute path.

    With `survey(every_folder=True)` a character folder that holds no
    `WowLab.lua` gets a row too (M16-35): `place` `no_lab_file`, `file` the
    folder, `mtime_ns` None, no `summary`, `record` or `error`, and
    `no_lab_record` saying what its other files hold. That row is not an
    error. Every other row has `no_lab_record` None. `same_as` is set when the file is a hard link to
    one already read on another character's row (`<realm or digits
    folder>/<character folder>`, and the account when it differs): it is
    not read twice, and `error` says so, since the row cannot vouch that the
    record is this character's."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    label: FsText
    account: FsText
    realm_folder: FsText
    shape: Literal["realm_name", "numeric_folder"]
    file: FsText
    place: Place = "file"
    mtime_ns: int | None
    summary: str | None = None
    # The record's schema, set with `summary` (kept with --brief too): the
    # UI's picker breaks a file-time tie by the newest schema (M16-31).
    record_schema: int | None = None
    # "<version>.<build>" from the record's client block, when both are
    # there (`client_build`), set with `summary` (M16-06).
    client_build: str | None = None
    # Whether that client is older than the installed one (`older_client`),
    # when `survey` was given the installed version; None when either side
    # is unknown (M16-06).
    older_client: bool | None = None
    record: CharDBV1 | CharDBV2 | CharDBV3 | CharDBV4 | None = None
    error: str | None = None
    same_as: FsText | None = None
    no_lab_record: FolderFacts | None = None
    # The flavor folder the row is in, as `wowlab char list` sets it on
    # every row (M16-114: it lists every flavor of an install that has
    # several); None from `survey` itself, which reads one flavor.
    flavor: FsText | None = None

    @model_validator(mode="after")
    def _read_or_error(self) -> Self:
        if (self.place == "no_lab_file") != (self.no_lab_record is not None):
            raise ValueError(
                "a CharacterFile has the place no_lab_file exactly when it holds no_lab_record"
            )
        if self.no_lab_record is not None:
            if (
                self.summary is not None
                or self.error is not None
                or self.record is not None
                or self.mtime_ns is not None
            ):
                raise ValueError(
                    "a CharacterFile for a folder without a WowLab.lua holds no summary, "
                    "record, error or time"
                )
            return self
        if (self.summary is None) == (self.error is None):
            raise ValueError(
                "a CharacterFile holds either a summary (the file was read) or an error, "
                "not both or neither"
            )
        if self.record is not None and self.error is not None:
            raise ValueError("a CharacterFile with an error holds no record")
        if self.same_as is not None and self.error is None:
            raise ValueError("a CharacterFile that is the same file as another holds an error")
        if self.record_schema is not None and self.summary is None:
            raise ValueError("a CharacterFile holds a record schema only beside its summary")
        return self

    @property
    def character(self) -> str:
        """`<realm or digits folder>/<character folder>`."""
        return f"{self.realm_folder}/{self.label}"


class NotLookedAt(BaseModel):
    """A place where character folders can be and that wowlab could not look
    inside: a folder it could not list, a link it does not follow, or the
    walk's bound (`path` `WTF`). Not tied to one character. `path` is
    relative to the flavor folder; the flavor folder itself is named by its
    own name. `account` is the account folder it is in, None above them."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: FsText
    reason: str
    account: FsText | None = None
    # The flavor folder `path` is in, as `wowlab char list` sets it
    # (M16-114); None from `survey` itself.
    flavor: FsText | None = None


class AllCharacters(BaseModel):
    """What `survey` found: one entry per character folder, and every place
    it could not look inside that no character folder accounts for."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    characters: list[CharacterFile]
    not_looked_at: list[NotLookedAt]


def is_lab_file_name(name: str) -> bool:
    """`WowLab.lua` in any spelling of its case (never `WowLab.lua.bak`)."""
    return name.casefold() == LAB_FILE_NAME.casefold()


def _name(path: str) -> str:
    return path.rsplit("/", 1)[-1]


def choose_lab_file(paths: list[str]) -> str | None:
    """The one character `WowLab.lua` among `paths` (`/`-separated, all in
    one character folder): the file named exactly `WowLab.lua`, else the one
    file whose name differs from it only in case; None when there is none.
    Names are compared whole, extension included. Two with the exact name,
    or none with it and several case variants, raise `LabAddonError`: which
    one the client reads is not known, so none is read. `survey`, `wowlab
    char show` and `looks import-char` all choose with this rule (M12-09),
    but the two commands give it regular files only, while `survey` also
    gives it a link, FIFO or folder of that name, and names a SavedVariables/
    folder it cannot list. So there they can still answer differently: the
    client opens the exact name and follows links; on a case-sensitive
    volume (under Wine, say) `char show` can read a case variant the client
    does not; and where SavedVariables/ cannot be listed, `char show` says
    the character has no `WowLab.lua` (with install advice) and `looks
    import-char` exits 2, while `char list` says it could not look."""
    named = [p for p in paths if is_lab_file_name(_name(p))]
    exact = [p for p in named if _name(p) == LAB_FILE_NAME]
    match = sorted(exact or named)
    if len(match) > 1:
        shown = ", ".join("/".join(p.split("/")[-2:]) for p in match)
        spelled = "" if exact else f", none spelled exactly {LAB_FILE_NAME}"
        raise LabAddonError(
            f"the character folder holds {len(match)} files named like {LAB_FILE_NAME} "
            f"({shown}{spelled}); which one the client reads is not known, so none was read"
        )
    return match[0] if match else None


def _os_error(exc: OSError, path: Path) -> str:
    """Why the file could not be opened or read, without its absolute path
    (the entry names the file): the system's own words when it gave some,
    else `snapshot`'s refusal (not a regular file, over the size bound, ...)
    with the path it names worded as "the file"."""
    if exc.strerror:
        return exc.strerror
    return str(exc).replace(str(path), "the file")


def _size_words(n: int) -> str:
    mib = 1024 * 1024
    return f"{n // mib} MiB" if n > 0 and n % mib == 0 else f"{n:,} bytes"


class _Read(NamedTuple):
    """What `_Reader.read` found for one file."""

    record: CharDB | None = None  # None unless the reader keeps records
    summary: str | None = None  # set when the file was read and parsed
    record_schema: int | None = None  # set with `summary`
    client_build: str | None = None  # set with `summary`, when the record has one
    error: str | None = None
    same_as: str | None = None  # a hard link to the file read on this character's row


class _Reader:
    """Reads the files one `survey` run chooses, within `budget` bytes for
    all of them together, and each (device, inode) once."""

    def __init__(
        self,
        flavor_path: Path,
        budget: int,
        keep_records: bool,
        root: str | None,
        install_root: Path | None = None,
        installed_version: str | None = None,
    ) -> None:
        self.flavor_path = flavor_path
        # The installed client's version, which each row's client is
        # compared with (M16-06); None: no comparison.
        self.installed_version = installed_version
        # Where each read starts, one folder at a time (M16-65).
        self.install_root = install_root if install_root is not None else flavor_path.parent
        # The start of the `char show` command a refused row suggests: the
        # caller's --root (only when one was given), then the flavor folder.
        self.show = ["wowlab", "char", "show"]
        if root is not None:
            # On Windows a `\\?\` root is named by its plain spelling, as
            # every path the Lab shows is (longpath, M13-58).
            self.show += ["--root", longpath.plain_text(root) if longpath.ON_WINDOWS else root]
        self.show += ["--flavor", flavor_path.name]
        self.budget = budget
        self.left = budget
        self.keep_records = keep_records
        self.full = False
        # (device, inode) of each file read and parsed -> (its account, its character)
        self.seen: dict[tuple[int, int], tuple[str, str]] = {}
        # The counts of folders without a WowLab.lua (M16-35), on their own bounds.
        self.counter = _Counter(flavor_path, self.install_root)

    def _on_its_own(self, account: str, who: str) -> str:
        """The advice ending a refused row: a `char show` command for this
        one character, every argument shell-quoted (`shlex.join`), so a
        realm folder such as `Argent Dawn` or `Kel'Thuzad` pastes as one
        argument."""
        command = shlex.join([*self.show, "--account", account, "--character", who])
        return f"`{command}` reads this one on its own"

    def _spent(self, account: str, who: str, *, grew: bool = False) -> _Read:
        self.full = True  # every file after this one gets the same answer
        why = (
            "this file grew past what was left as wowlab read it"
            if grew
            else "the files before this one used it up"
        )
        return _Read(
            error=(
                "the listing's total size bound was reached (wowlab reads at most "
                f"{_size_words(self.budget)} of {LAB_FILE_NAME} files in one listing, and "
                f"{why}); {self._on_its_own(account, who)}"
            )
        )

    def _over_total(self, size: int, account: str, who: str) -> _Read:
        """A file larger than the whole total bound: refused on its own,
        before a byte is read. Nothing is charged and the run is not marked
        full, so it never blocks the files after it."""
        return _Read(
            error=(
                f"the file holds {size} bytes, more than the listing's total size bound "
                f"(wowlab reads at most {_size_words(self.budget)} of {LAB_FILE_NAME} files "
                f"in one listing); {self._on_its_own(account, who)}"
            )
        )

    def read(self, rel: str, account: str, who: str) -> _Read:
        """The file `rel`, the `WowLab.lua` of character `who` in `account`.
        A file the reader cannot read is an error, never an exception (any
        other exception is a bug)."""
        path = self.flavor_path / rel
        try:
            st = longpath.lstat(path)  # past Windows' plain limit too (M13-58)
        except OSError as exc:
            return _Read(error=_os_error(exc, path))
        if st.st_size > luadata.MAX_FILE_BYTES:
            # Refused on its own bound, before a byte is read: the total
            # bound is not charged, so it never blocks the files after it.
            return _Read(
                error=f"the file holds {st.st_size} bytes, more than {luadata.MAX_FILE_BYTES}"
            )
        key = (st.st_dev, st.st_ino)
        if key in self.seen:  # never an inode of 0: see below
            first_account, first = self.seen[key]
            where = first if first_account == account else f"{first} in account {first_account}"
            return _Read(
                error=f"the same file as {where} (a hard link), read once, on that character's row",
                same_as=where,
            )
        if self.full or self.left <= 0:
            return self._spent(account, who)
        if st.st_size > self.budget:
            return self._over_total(st.st_size, account, who)
        if st.st_size > self.left:
            return self._spent(account, who)
        limit = min(luadata.MAX_FILE_BYTES, self.left)
        try:
            data = snapshot.read_regular_file(path, limit=limit, expect=st, root=self.install_root)
        except snapshot.LinkedPathError as exc:
            # The walk found this file behind no link a moment ago.
            changed = exc.changed_while_read(self.flavor_path, subject="the file")
            return _Read(error=str(changed))
        except snapshot.UnsafeReadError as exc:
            if limit < luadata.MAX_FILE_BYTES and _grew_past(path, limit):
                return self._spent(account, who, grew=True)
            return _Read(error=_os_error(exc, path))
        except OSError as exc:
            return _Read(error=_os_error(exc, path))
        self.left -= len(data)  # the bytes read, not the size the lstat saw
        try:
            record = parse_char(data)
        except LabAddonError as exc:
            return _Read(error=str(exc))
        except luadata.LuaLimitError as exc:
            return _Read(error=f"beyond what the SavedVariables parser will hold ({exc.message})")
        except luadata.LuaDataError as exc:
            return _Read(error=f"not SavedVariables data the parser accepts: {exc}")
        # Only a file read and parsed stands for its twins; an inode of 0 (some
        # file systems report it for every file) says nothing, so it is never kept.
        if st.st_ino:
            self.seen[key] = (account, who)
        return _Read(
            record=record if self.keep_records else None,
            summary=summary(record),
            record_schema=record.schema_,
            client_build=client_build(record),
        )


def _grew_past(path: Path, limit: int) -> bool:
    """Whether the file at `path` now holds more than `limit` bytes."""
    try:
        return longpath.lstat(path).st_size > limit
    except OSError:
        return False


# Where a place the walk could not look inside sits, for `read_all`.
_Place = Literal["above", "character", "saved_variables", "file"]


def _place(path: str, entry_id: str | None, *, is_link: bool) -> tuple[_Place, list[str]] | None:
    """Whether `path` (a link, a read error, a FIFO or a folder the walk met)
    can hide a character's `WowLab.lua`, and where: above every character
    folder (`WTF/`, `WTF/Account/`, an account folder, a realm or digits
    folder), at a character folder, at its SavedVariables/, or at the file.
    None for anything else (another addon's file, a character's other files,
    the account's own SavedVariables/ and everything in it). The flavor
    folder itself (`""`) is the caller's to name. A link directly in an account folder
    counts only where the file map would take it for a realm or digits
    folder, so a linked `config-cache.wtf` hides nothing."""
    parts = path.split("/")
    if parts[0].casefold() != _WTF.casefold():
        return None
    if len(parts) == 1:
        return "above", parts
    if parts[1].casefold() != _ACCOUNT.casefold():
        return None
    below = parts[2:]  # account, realm, character, SavedVariables, file
    if len(below) <= 1:
        return "above", parts
    if below[1].casefold() == _SAVED_VARIABLES.casefold():
        return None  # the account's own SavedVariables/ and anything in it
    if len(below) == 2:
        if is_link and entry_id not in _REALM_ENTRIES:
            return None
        return "above", parts
    if below[2].casefold() == _SAVED_VARIABLES.casefold():
        return None  # never a character folder (layout's rule)
    if len(below) == 3:
        return "character", parts
    if below[3].casefold() != _SAVED_VARIABLES.casefold():
        return None
    if len(below) == 4:
        return "saved_variables", parts
    if len(below) == 5 and is_lab_file_name(below[4]):
        return "file", parts
    return None


class _Counter:
    """Counts what a folder without a `WowLab.lua` holds (M16-35), within
    `MAX_COUNTED_FILE_BYTES` per file and `MAX_COUNTED_TOTAL_BYTES` for all
    of one `survey` together. The counts take one pass over the bytes
    (`wtfconfig.count_cvar_names`, `count_macro_records`) and build no
    document, so the cost stays in proportion to the bytes read."""

    def __init__(self, flavor_path: Path, install_root: Path | None = None) -> None:
        self.flavor_path = flavor_path
        self.install_root = install_root if install_root is not None else flavor_path.parent
        self.total = MAX_COUNTED_TOTAL_BYTES
        self.left = self.total
        self.full = False

    def count(self, found: list[layout.WtfFile], name: str) -> tuple[int | None, str | None]:
        """How many CVar names (`config-cache.wtf`) or macro records
        (`macros-cache.txt`) the first of `found` holds, or why that is not
        known. Opened as `read_char` opens a file: a regular file only,
        within the bounds, read only (L1)."""
        if not found:
            return None, f"no {name}"
        first = min(found, key=lambda f: f.path)
        if first.size > MAX_COUNTED_FILE_BYTES:
            return None, (
                f"{name} not read: the file holds {_size_words(first.size)}, more than "
                f"{_COUNTED_FILE_WORDS}"
            )
        if self.full or first.size > self.left:
            self.full = True  # every file after this one gets the same answer
            return None, (
                f"{name} not counted: wowlab counts at most {_size_words(self.total)} of these "
                "files in one listing, and the folders before this one used it up"
            )
        path = self.flavor_path / first.path
        try:
            data = snapshot.read_regular_file(
                path, limit=min(MAX_COUNTED_FILE_BYTES, self.left), root=self.install_root
            )
        except snapshot.LinkedPathError as exc:
            # The walk listed this file behind no link a moment ago.
            changed = exc.changed_while_read(self.flavor_path, subject="the file")
            return None, f"{name} not read: {changed}"
        except OSError as exc:
            return None, f"{name} not read: {_os_error(exc, path)}"
        self.left -= len(data)
        if name == CONFIG_FILE_NAME:
            return wtfconfig.count_cvar_names(data), None
        return wtfconfig.count_macro_records(data), None


class _Folder:
    """What `survey` gathered for one character folder."""

    def __init__(
        self,
        account: str,
        realm: layout.Realm,
        label: str,
        character: layout.Character | None = None,
    ) -> None:
        self.account = account
        self.realm = realm
        self.label = label
        # The layout's entry; None for a linked character folder.
        self.character = character
        # The folder's own config-cache.wtf and macros-cache.txt (case folded),
        # and how many addon files its SavedVariables/ holds (M16-35).
        self.wtf: dict[str, list[layout.WtfFile]] = {CONFIG_FILE_NAME: [], MACROS_FILE_NAME: []}
        self.addon_files = 0
        # (path, place, reason): the character folder or its SavedVariables/
        self.blocked: list[tuple[str, Place, str]] = []
        self.files: dict[str, layout.SavedVariablesFile] = {}  # regular files, by path
        self.odd: dict[str, str] = {}  # other entries named like the file: path -> reason

    def key(self) -> tuple[str, ...]:
        return _order_key(self.account, self.realm.folder, self.label)

    def entry(
        self,
        file: str,
        mtime_ns: int | None,
        *,
        place: Place = "file",
        record: CharDB | None = None,
        summary: str | None = None,
        record_schema: int | None = None,
        client_build: str | None = None,
        older_client: bool | None = None,
        error: str | None = None,
        same_as: str | None = None,
        no_lab_record: FolderFacts | None = None,
    ) -> CharacterFile:
        return CharacterFile(
            label=self.label,
            account=self.account,
            realm_folder=self.realm.folder,
            shape="numeric_folder" if self.realm.kind == "numeric" else "realm_name",
            file=file,
            place=place,
            mtime_ns=mtime_ns,
            summary=summary,
            record_schema=record_schema,
            client_build=client_build,
            older_client=older_client,
            record=record,
            error=error,
            same_as=same_as,
            no_lab_record=no_lab_record,
        )

    def bare(self, counter: _Counter) -> CharacterFile:
        """The row of a folder that holds no `WowLab.lua` (M16-35)."""
        cvars, cvars_absent = counter.count(self.wtf[CONFIG_FILE_NAME], CONFIG_FILE_NAME)
        macros, macros_absent = counter.count(self.wtf[MACROS_FILE_NAME], MACROS_FILE_NAME)
        path = (
            self.character.path
            if self.character is not None
            else f"{_WTF}/{_ACCOUNT}/{self.account}/{self.realm.folder}/{self.label}"
        )
        twins = self.character.twins if self.character is not None else ()
        return self.entry(
            path,
            None,
            place="no_lab_file",
            no_lab_record=FolderFacts(
                cvars=cvars,
                cvars_absent=cvars_absent,
                macros=macros,
                macros_absent=macros_absent,
                saved_variables=self.addon_files,
                twins=["/".join(t.split("/")[-2:]) for t in twins],
                first_name_folder=self.realm.kind != "numeric" and bool(twins),
            ),
        )

    def read(self, reader: _Reader, *, every_folder: bool = False) -> CharacterFile | None:
        """The folder's entry, or None when it holds no `WowLab.lua` (its
        bare row instead with `every_folder`)."""
        if self.blocked:
            path, place, reason = min(self.blocked)
            return self.entry(path, None, place=place, error=reason)
        try:
            chosen = choose_lab_file([*self.files, *self.odd])
        except LabAddonError as exc:
            first = min([*self.files, *self.odd])
            found = self.files.get(first)
            return self.entry(first, found.mtime_ns if found else None, error=str(exc))
        if chosen is None:
            return self.bare(reader.counter) if every_folder else None
        if chosen in self.odd:
            return self.entry(chosen, None, error=self.odd[chosen])
        found = self.files[chosen]
        got = reader.read(chosen, self.account, f"{self.realm.folder}/{self.label}")
        return self.entry(
            chosen,
            found.mtime_ns,
            record=got.record,
            summary=got.summary,
            record_schema=got.record_schema,
            client_build=got.client_build,
            older_client=older_client(got.client_build, reader.installed_version),
            error=got.error,
            same_as=got.same_as,
        )


def _order_key(account: str, realm_folder: str, label: str) -> tuple[str, ...]:
    return (
        account.casefold(),
        account,
        realm_folder.casefold(),
        realm_folder,
        label.casefold(),
        label,
    )


def read_all(lay: layout.Layout, *, account: str | None = None) -> list[CharacterFile]:
    """`survey(lay, account=account).characters`: one entry per character
    folder with a `WowLab.lua`, readable or not. It leaves out the places
    above the character folders that could not be looked inside; anything
    that shows the owner a list of characters uses `survey`, which has them."""
    return survey(lay, account=account).characters


def survey(
    lay: layout.Layout,
    *,
    account: str | None = None,
    keep_records: bool = True,
    budget: int = MAX_SURVEY_BYTES,
    root: str | None = None,
    every_folder: bool = False,
    installed_version: str | None = None,
) -> AllCharacters:
    """Every character `WowLab.lua` in the flavor (§14.4, M12-09), from one
    walk of `WTF/` (`Layout.wtf_walk`).

    Covers every character folder under each account folder (`account`: that
    folder only, as the layout spells it), of both shapes: `<Realm>/<Name>/`
    and Forever's `<digits>/<First>-<Second>/`. A folder whose SavedVariables/
    holds a `WowLab.lua` (chosen by `choose_lab_file`) gives one entry; a
    folder without one gives none, so Forever's retail-style `<Realm>/<First>/`
    twin, which holds only `AddOns.txt`, is not listed. `.lua.bak` siblings
    are never read.

    Whatever wowlab could not look at is named, never passed over: a file it
    cannot read (not the addon's variable, a schema this reader does not
    know, a value that does not fit the model, not data the parser accepts,
    an error opening it), a `WowLab.lua` that is a link, a FIFO or other
    non-regular entry, or a folder, and a character folder or SavedVariables/
    that is a link or could not be listed, each give that character an entry
    with the reason. A place above the character folders that could not be
    looked inside (the flavor folder itself, and a link or unlistable folder
    at `WTF/`, `WTF/Account/`, an account, realm or digits folder) and a
    walk that hit its bound are in `not_looked_at`. None of these stops the
    others. Links are never followed and non-regular entries never opened.
    Any other exception is a bug and is raised.

    The run reads at most `budget` bytes of files in all (`MAX_SURVEY_BYTES`;
    one byte more when a file grows while it is read, which is how that is
    noticed). The bound counts bytes, not parse cost. A file over the
    per-file bound (`luadata.MAX_FILE_BYTES`), or by itself over the whole
    total bound, gets its own reason before a byte is read, is not charged
    and blocks nothing after it. Once a file that fits the total would pass
    what is left, or grows past what is left while it is read, that file
    and every one after it in the order below get an error instead of
    being read; each file is charged the bytes actually read. With `budget`
    0 nothing is opened: only the listing (`not_looked_at`) is worth reading
    then. A row refused on a bound ends with the `wowlab char show` command
    that reads it alone, every argument shell-quoted: `--root` with `root`
    (the caller's --root as given, a `\\\\?\\` spelling on Windows taken by its
    plain one; None, the default, leaves it out, so the
    environment or discovery finds the install again and no absolute path
    is printed), then `--flavor` (the flavor folder's name), `--account` and
    `--character`. A file already read and parsed
    in this run (the same device and inode, not 0: a hard link) is not read
    again; its entry names the character it was read for (`same_as`). A
    link to a file that could not be read is read on its own. With
    `keep_records` False the entries hold each file's `summary` but not its
    parsed record, so memory stays bounded by the largest single file.

    The order is by account, then realm folder, then character folder, each
    compared with case folded and then as spelled: stable across runs and
    independent of modification times.

    With `every_folder` (M16-35, `char list`) a character folder whose
    SavedVariables/ holds no `WowLab.lua` gets a row too, in the same order:
    `place` `no_lab_file` and `no_lab_record`, which counts the CVars in its
    `config-cache.wtf`, the macros in its `macros-cache.txt` (each read on
    its own bound, `MAX_COUNTED_FILE_BYTES`, and all of them within
    `MAX_COUNTED_TOTAL_BYTES`, never charged to `budget`; one pass over the
    bytes, no document built) and
    the addon files in its SavedVariables/. Without it (the default) such a
    folder gives no row and those files are never opened.

    With `installed_version` (the flavor's version from `.build.info`,
    M16-06) each read row's `older_client` says whether the client that
    saved it is older (`older_client`); without it, it stays None.

    Read only (L1): each file is
    `lstat`ed, opened as `read_char` opens it (checked to be that same file)
    and parsed by `parse_char`; nothing is written anywhere."""
    walk = lay.wtf_walk()
    folders: dict[tuple[str, str, str], _Folder] = {}
    realms: dict[tuple[str, str], layout.Realm] = {}
    for acct in walk.accounts:
        for realm in acct.realms:
            realms[(acct.folder, realm.folder)] = realm
            for character in realm.characters:
                key = (acct.folder, realm.folder, character.folder)
                folders[key] = _Folder(acct.folder, realm, character.folder, character)
    not_looked_at: list[NotLookedAt] = []

    def unseen(path: str, reason: str, parts: list[str]) -> None:
        in_account = parts[2] if len(parts) > 2 else None
        not_looked_at.append(NotLookedAt(path=path, reason=reason, account=in_account))

    def note(path: str, reason: str, entry_id: str | None = None, is_link: bool = False) -> None:
        found = _place(path, entry_id, is_link=is_link)
        if found is None:
            return
        place, parts = found
        if account is not None and len(parts) > 2 and parts[2] != account:
            return
        if place == "above":
            unseen(path, reason, parts)
            return
        key = (parts[2], parts[3], parts[4])
        folder = folders.get(key)
        if folder is None:  # a linked character folder: not in the typed lists
            realm = realms.get((parts[2], parts[3]))
            if realm is None:
                unseen(path, reason, parts)
                return
            folder = folders[key] = _Folder(parts[2], realm, parts[4])
        if place == "character":
            folder.blocked.append((path, "character_folder", reason))
        elif place == "saved_variables":
            folder.blocked.append((path, "saved_variables_folder", reason))
        else:
            folder.odd[path] = reason

    fm = filemap.load()
    for link in walk.symlinks:
        # `_place` asks what the link's place looks like, a realm or digits
        # folder by the file map's patterns, not which row applies: below a
        # folder the walk does not take as an account, `link.entry_id` has no
        # account row (M13-69), yet a linked realm there can still hide a
        # character, and only following it would tell.
        shape = fm.classify(tuple(link.path.split("/")), "flavor", "any")
        entry_id = shape.id if shape else None
        # Every place a link can hide a character's file is a folder, but
        # for the file itself (M16-65: the words name which).
        found = _place(link.path, entry_id, is_link=True)
        reason = LINKED_FILE if found is not None and found[0] == "file" else NOT_FOLLOWED
        note(link.path, reason, entry_id, is_link=True)
    for error in walk.errors:
        if error.path == "":  # the flavor folder itself could not be listed
            not_looked_at.append(NotLookedAt(path=lay.flavor_folder, reason=error.error))
        else:
            note(error.path, error.error)
    for path in walk.not_regular + walk.folders:
        # Only an entry with the file's own name can stand in for it; a FIFO
        # or folder anywhere else hides no character.
        found = _place(path, None, is_link=False)
        if found is not None and found[0] == "file":
            note(path, NOT_REGULAR if path in walk.not_regular else A_FOLDER)
    for f in walk.saved_variables:
        if f.scope != "character" or f.backup:
            continue
        folder = folders.get((f.account, f.realm_folder or "", f.character_folder or ""))
        if folder is None:
            continue
        if is_lab_file_name(_name(f.path)):
            folder.files[f.path] = f
        else:
            folder.addon_files += 1
    if every_folder:
        for w in walk.wtf_files:
            if w.scope != "character" or w.account is None:
                continue
            folder = folders.get((w.account, w.realm_folder or "", w.character_folder or ""))
            if folder is not None and w.name.casefold() in folder.wtf:
                folder.wtf[w.name.casefold()].append(w)
    if walk.truncated:
        limits = lay.limits
        not_looked_at.append(
            NotLookedAt(
                path=_WTF,
                reason=(
                    f"the walk stopped at its bound ({limits.max_entries} entries, "
                    f"{limits.max_depth} folders deep), so what lies past it was not looked at"
                ),
            )
        )
    reader = _Reader(
        lay.flavor_path, budget, keep_records, root, lay.install_root, installed_version
    )
    entries = []
    for folder in sorted(folders.values(), key=_Folder.key):
        if account is not None and folder.account != account:
            continue
        entry = folder.read(reader, every_folder=every_folder)
        if entry is not None:
            entries.append(entry)
    return AllCharacters(
        characters=entries,
        not_looked_at=sorted(not_looked_at, key=lambda n: n.path),
    )


# ─── derived facts ───────────────────────────────────────────────────────────


def skip_known(char: CharDB) -> tuple[list[str], list[str]]:
    """The skip list split into section keys this reader knows and the rest
    (kept in the record, ignored here)."""
    known: list[str] = []
    ignored: list[str] = []
    for key in char.skip or []:
        (known if key in SECTION_KEYS else ignored).append(key)
    return known, ignored


def customization_loads_ago(char: CharDB) -> int | None:
    """How many logins or reloads ago the customization record was made:
    `probe.loads` minus `recorded_load`; None when either is missing, when
    the probe was lost on this load (the count restarted at 1), or when the
    difference is negative."""
    record = char.customization
    if not isinstance(record, Customization) or record.recorded_load is None:
        return None
    if char.probe is None or char.probe.lost:
        return None
    ago = char.probe.loads - record.recorded_load
    return ago if ago >= 0 else None


# `UnitSex()`'s value to the barber shop's `Enum.UnitSex` (0 male, 1 female,
# as `customization.sex` holds it), M15-01: UnitSex gives 2 for male and 3
# for female (and 1 for unknown), from memory [verify]. Any other value
# leaves `sex` absent with "UnitSex returned <n>"; nothing else is mapped.
UNIT_SEX_TO_ENUM: Mapping[int, int] = {2: 0, 3: 1}


class CharIdentity(BaseModel):
    """The character's identity as `char show --json` and `char gear --json`
    report it (`identity`, M15-01), from the record's `identity` section
    (schema 4). Each value is exactly one of the value and `<field>_absent`,
    a reason: the addon's, the reader's (a value it set aside, a section
    switched off or missing), or, for a record of schema 1 to 3, that the
    schema has no identity.

    `race_id`, `sex_raw`, `class_id` and `class_file` are the record's.
    `sex` is derived from `sex_raw` by `UNIT_SEX_TO_ENUM` (2 to 0, 3 to 1),
    so it reads as `customization.sex` does (`Enum.UnitSex`); any other
    `sex_raw` leaves it absent with "UnitSex returned <n>", and the raw
    value is kept beside it."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    race_id: int | None = None
    race_id_absent: str | None = None
    sex: int | None = None
    sex_absent: str | None = None
    sex_raw: int | None = None
    sex_raw_absent: str | None = None
    class_id: int | None = None
    class_id_absent: str | None = None
    class_file: str | None = None
    class_file_absent: str | None = None

    @model_validator(mode="after")
    def _value_or_reason(self) -> Self:
        for name in ("race_id", "sex", "sex_raw", "class_id", "class_file"):
            has_value = getattr(self, name) is not None
            has_reason = getattr(self, f"{name}_absent") is not None
            if has_value == has_reason:
                raise ValueError(f"exactly one of {name} and {name}_absent is set")
        return self


def _all_absent(reason: str) -> CharIdentity:
    return CharIdentity(
        race_id_absent=reason,
        sex_absent=reason,
        sex_raw_absent=reason,
        class_id_absent=reason,
        class_file_absent=reason,
    )


def _identity_reason(record: Identity, name: str) -> str:
    """Why `record` holds no `name`: the addon's reason, what the reader set
    aside, or that the record holds neither."""
    reason: str | None = getattr(record, f"{name}_absent")
    set_aside: str | None = getattr(record, name + SET_ASIDE_SUFFIX)
    if reason is not None:
        text = reason + _clip_words(getattr(record, f"{name}_absent_clipped"))
        return f"{text} ({set_aside})" if set_aside is not None else text
    if set_aside is not None:
        return set_aside
    return f"the record holds neither {name} nor {name}_absent"


def level_absent_of(char: CharDB) -> str | None:
    """Why the record holds no level (`talents.legacy.player_level`, the
    level the reports read), or None when it holds one (M16-31)."""
    talents = char.talents
    if talents is None:
        return f"the talent record is {NOT_IN_FILE}"
    legacy = talents.legacy
    if legacy is None:
        return f"the legacy talent record is {NOT_IN_FILE}"
    if isinstance(legacy, AbsentSection):
        return f"the legacy talent record is {_absent(legacy, events_shown=False)}"
    if legacy.player_level is None:
        return "the legacy talent record holds no level"
    return None


def identity_of(char: CharDB) -> CharIdentity:
    """The character's identity from its record (M15-01); never raises for a
    record the models read. A record of schema 1 to 3 has none, and says so
    for every value."""
    if not isinstance(char, CharDBV4):
        return _all_absent(
            "this record predates the identity section; log in and out on this character "
            "with a current lab-addon (wowlab addon install lab updates it)"
        )
    section = char.identity
    if section is None:
        return _all_absent(f"identity is {NOT_IN_FILE}")
    if isinstance(section, AbsentSection):
        return _all_absent(f"the identity section is {_absent(section, events_shown=False)}")
    out: dict[str, int | str | None] = {}
    for name in IDENTITY_FIELDS:
        value = getattr(section, name)
        out[name] = value
        out[f"{name}_absent"] = None if value is not None else _identity_reason(section, name)
    raw = section.sex_raw
    if raw is None:
        out["sex"] = None
        out["sex_absent"] = f"no sex_raw to derive it from: {out['sex_raw_absent']}"
    elif raw in UNIT_SEX_TO_ENUM:
        out["sex"] = UNIT_SEX_TO_ENUM[raw]
        out["sex_absent"] = None
    else:
        out["sex"] = None
        out["sex_absent"] = f"UnitSex returned {raw}"
    return CharIdentity.model_validate(out)


# More choices than any model's options (about 20 on 70009's playable
# models); a record over it is refused rather than saved (M11-23 security review).
MAX_IMPORT_CHOICES = 256


class NoCustomizationError(LabAddonError):
    """The file holds no customization record a look can be made from.
    `reason` is the addon's own absent reason when it wrote one."""

    def __init__(self, message: str, reason: str | None = None) -> None:
        super().__init__(message)
        self.reason = reason


class CustomizationImport(BaseModel):
    """A character's customization record, as `looks import-char` turns it
    into a look (M11-23). `body_type` is the record's `sex` (the barber
    shop's `Enum.UnitSex`, 0 or 1), read as `ChrRaceXChrModel.Sex`: the
    M11-23 capture's choices all sit on the model that row gives for its race
    and sex 0 **[verify for 1]**. `without_choice` lists options the record
    holds with no choice id; they are left out of `choices`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    race_id: int
    body_type: int
    chr_model_id: int | None
    choices: dict[int, int]
    without_choice: list[int]
    recorded_at: Literal["open", "applied"] | None
    as_of: str
    carried: bool
    loads_ago: int | None
    client_build: str | None  # "<version>.<build>" from the client block, when both are there


def customization_import(char: CharDB) -> CustomizationImport:
    """The customization record as look material, or `NoCustomizationError`
    (with the addon's reason when the section is absent with one). Pure: the
    record is already read."""
    record = char.customization
    if record is None:
        raise NoCustomizationError(f"customization: {NOT_IN_FILE}")
    if not isinstance(record, Customization):
        clipped = (
            " (the addon's reason was clipped; see char show)"
            if record.absent_clipped is not None
            else ""
        )
        raise NoCustomizationError(
            f"customization is absent, with the addon's reason: {record.absent}{clipped}",
            record.absent,
        )
    if record.race_id is None:
        raise NoCustomizationError("the customization record names no race (race_id)")
    if record.sex is None:
        raise NoCustomizationError("the customization record names no body type (sex)")
    if record.sex not in (0, 1):
        raise NoCustomizationError(
            f"the customization record's sex is {record.sex}, not 0 or 1 as the barber shop "
            "writes it; no body type is taken from it"
        )
    if len(record.choices) > MAX_IMPORT_CHOICES:
        raise NoCustomizationError(
            f"the customization record lists {len(record.choices)} choices, more than the "
            f"{MAX_IMPORT_CHOICES} an import takes (a barber shop lists about 20 options)"
        )
    choices: dict[int, int] = {}
    without: list[int] = []
    for entry in record.choices:
        if entry.option in choices or entry.option in without:
            raise NoCustomizationError(
                f"the customization record lists option {entry.option} twice"
            )
        if entry.choice is None:
            without.append(entry.option)
        else:
            choices[entry.option] = entry.choice
    build = client_build(char)
    return CustomizationImport(
        race_id=record.race_id,
        body_type=record.sex,
        chr_model_id=record.chr_model_id,
        choices=choices,
        without_choice=without,
        recorded_at=record.recorded_at,
        as_of=record.as_of,
        carried=bool(record.carried),
        loads_ago=customization_loads_ago(char),
        client_build=build,
    )


def _extra_paths(value: object, path: str) -> Iterator[str]:
    if isinstance(value, BaseModel):
        for key in value.model_extra or {}:
            yield f"{path}.{key}" if path else key
        for name, field in type(value).model_fields.items():
            key = field.alias or name
            yield from _extra_paths(getattr(value, name), f"{path}.{key}" if path else key)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _extra_paths(item, f"{path}[{index}]")


def unknown_keys(record: BaseModel) -> list[str]:
    """Every key the models do not know, as a dotted path (kept in JSON)."""
    return list(_extra_paths(record, ""))


# ─── text ────────────────────────────────────────────────────────────────────

NONE_RECORDED = "none recorded"
NOT_IN_FILE = (
    "not in the file (the addon's logout write did not reach it in the session that saved "
    "this file)"
)
MAX_QUANTITY_NOTE = (
    "  max_quantity is the client's figure; for class talents it has matched the points "
    "earned at the character's level, not the tree's final cap."
)
ALL_EVENTS_REGISTERED = "all its change events registered"
EVENTS_RECEIVED = (
    "times each registered event reached the section in the session that saved this file"
)
MODEL_OUTCOME_NOTE = (
    "how the call went when the section gathered, not why no model was named; "
    "the body type comes from sex"
)


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _yes(value: bool | None) -> str:
    if value is None:
        return "not reported"
    return "yes" if value else "no"


def _num(value: Number | None) -> str:
    return "not returned" if value is None else str(value)


def _clip_words(clip: ClippedReason | None) -> str:
    """What the reader did to a reason, after it (printable ASCII only)."""
    if clip is None:
        return ""
    size = f"the reason is {_count(clip.original_length, 'byte')} in the file"
    if not clip.escaped:
        return f" [{size}; shown cut to its first {REASON_LIMIT} characters; the file is unchanged]"
    cut = f", and cut to at most {REASON_LIMIT} characters" if clip.truncated else ""
    return (
        f" [{size}; shown with each byte outside printable ASCII written as \\xHH and each "
        f"backslash as \\\\{cut}; the file is unchanged]"
    )


def _reason(text: str, clip: ClippedReason | None) -> str:
    return f"absent ({text}){_clip_words(clip)}"


def _received(counts: dict[str, int]) -> str:
    """`events_received` (schema 2) as `EVENT n` pairs, by event name."""
    if not counts:
        return NONE_RECORDED
    return ", ".join(f"{name} {counts[name]}" for name in sorted(counts))


def _absent(record: _Absent, *, events_shown: bool = True) -> str:
    text = _reason(record.absent, record.absent_clipped)
    # Declared fields only (M11-29 security review): a model keeps an unknown
    # key and would hand it back as an attribute, so `getattr` would read a
    # kept `events_unregistered` or `events_received` of any shape, from any
    # absent record of any schema. `events_unregistered` is declared on
    # AbsentSection; `events_received` only on schema 2's
    # AbsentCustomizationV2.
    events = record.events_unregistered if isinstance(record, AbsentSection) else None
    if events is not None and events_shown:
        if events:
            text += f"; events the client did not know: {', '.join(events)}"
        else:
            text += f"; {ALL_EVENTS_REGISTERED}"
    received = record.events_received if isinstance(record, AbsentCustomizationV2) else None
    if received is not None and events_shown:
        text += f"; {EVENTS_RECEIVED}: {_received(received)}"
    return text


def _events(section: _Section) -> list[str]:
    """Since M11-22 every section that registered events carries the list,
    empty when all registered; a file from before M11-22 has no key."""
    events = section.events_unregistered
    if events is None:
        return []
    if not events:
        return [f"  {ALL_EVENTS_REGISTERED}"]
    return [
        "  events the client did not know (so the section was not refreshed on that change): "
        + ", ".join(events)
    ]


_LINK = re.compile(r"\|Hitem:([0-9]*)[^|]*\|h\[([^\]]*)\]")


def _item(link: str) -> str:
    match = _LINK.search(link)
    if match is None:
        return "(full link in --json)"
    item = f"item {match.group(1)}" if match.group(1) else "no item id in the link"
    return f"{match.group(2)} ({item}; full link in --json)"


def _gear(gear: Gear) -> list[str]:
    lines = [
        f"Gear (slots {gear.first_slot} to {gear.last_slot} as the client numbers them, "
        f"{len(gear.slots)} filled)"
    ]
    if not gear.slots:
        lines.append(f"  slots: {NONE_RECORDED}")
    for slot in sorted(gear.slots, key=lambda s: s.slot):
        if slot.item_level is None:
            level = "item level not returned"
        else:
            api = "" if slot.item_level_api is None else f" ({slot.item_level_api})"
            level = f"item level {slot.item_level}{api}"
        crafter = "; crafter GUID removed from the link" if slot.crafter_removed else ""
        lines.append(f"  slot {slot.slot}: {_item(slot.link)}, {level}{crafter}")
    average = gear.average
    if isinstance(average, GearAverage):
        lines.append(
            f"  GetAverageItemLevel: equipped {_num(average.equipped)}, overall "
            f"{_num(average.overall)} (best owned, bags included; Retail meaning, from memory), "
            f"pvp {_num(average.pvp)}, as the client returns them; not the mean of the item "
            "levels above, and how the client computes them is not known"
        )
    else:
        lines.append(f"  GetAverageItemLevel: {_absent(average)}")
    return lines + _events(gear)


def _spec(spec: Spec) -> list[str]:
    ident = "id not returned" if spec.id is None else f"id {spec.id}"
    index = "index not returned" if spec.index is None else f"index {spec.index}"
    return [f"Spec: {ident} ({index}, from {spec.api})", *_events(spec)]


def _currency_words(currencies: list[TraitCurrency] | AbsentRecord) -> str:
    if isinstance(currencies, AbsentRecord):
        return f"trait currencies {_absent(currencies)}"
    if not currencies:
        return f"trait currencies {NONE_RECORDED}"
    return "; ".join(
        f"trait currency {_num(c.id)}: {_num(c.spent)} spent, {_num(c.quantity)} unspent, "
        f"max_quantity {_num(c.max_quantity)}"
        for c in currencies
    )


def _tree(tree: TraitTree) -> str:
    system = "" if tree.system_id is None else f" (system {tree.system_id})"
    if tree.nodes:
        ranks = sum(n.active_rank or 0 for n in tree.nodes)
        nodes = f"{len(tree.nodes)} nodes, {_count(ranks, 'rank')} active"
        if ranks == 0:
            nodes = f"{len(tree.nodes)} nodes, every one at rank 0"
    else:
        nodes = f"nodes {NONE_RECORDED}"
    return f"tree {tree.id}{system}: {nodes}; {_currency_words(tree.currencies)}"


def _config_head(config: TraitConfig) -> str:
    kind = "type not returned" if config.type is None else f"type {config.type}"
    return f"config {config.id}, {kind} (the client's raw enum number)"


def _class_talents(talents: ClassTalents) -> list[str]:
    config = talents.config
    if isinstance(config, AbsentConfig):
        lines = [f"Class talents: config {_num(config.id)} {_absent(config)}"]
    else:
        lines = [f"Class talents: {_config_head(config)}"]
        if not config.trees:
            lines.append(f"  trees: {NONE_RECORDED}")
        lines.extend(f"  {_tree(tree)}" for tree in config.trees)
        lines.append(MAX_QUANTITY_NOTE)
    if talents.export:
        lines.append(f"  export string: {talents.export}")
    elif talents.export == "":
        lines.append("  export string: the client returned an empty string")
    elif talents.export_absent is not None:
        lines.append(
            f"  export string: {_reason(talents.export_absent, talents.export_absent_clipped)}"
        )
    else:
        lines.append("  export string: not returned by the client")
    if talents.last_selected_config is not None:
        lines.append(f"  last selected saved loadout: {talents.last_selected_config} (raw)")
    elif talents.last_selected_config_absent is not None:
        reason = _reason(
            talents.last_selected_config_absent, talents.last_selected_config_absent_clipped
        )
        lines.append(f"  last selected saved loadout: {reason}")
    else:
        lines.append("  last selected saved loadout: not returned by the client")
    return lines + _events(talents)


def _legacy_pool(config: LegacyConfig) -> tuple[list[TraitCurrency], list[int | None]]:
    """The trait currencies of one Legacy candidate, each counted once:
    `C_Traits.GetTreeCurrencyInfo` reports one pool under every tree that
    spends it. Returns the pooled rows, and the ids whose trees report
    different values (those are not added up)."""
    pooled: list[TraitCurrency] = []
    disagree: list[int | None] = []
    by_id: dict[int | None, list[TraitCurrency]] = {}
    for tree in config.trees:
        if isinstance(tree.currencies, AbsentRecord):
            continue
        for currency in tree.currencies:
            by_id.setdefault(currency.id, []).append(currency)
    for currency_id, rows in by_id.items():
        if len({(r.quantity, r.spent, r.max_quantity) for r in rows}) == 1:
            pooled.append(rows[0])
        else:
            disagree.append(currency_id)
    return pooled, disagree


def _legacy_points(config: LegacyConfig) -> str:
    """Ranks, points spent and points available for one candidate config."""
    ranks = sum(n.active_rank or 0 for t in config.trees for n in t.nodes)
    pooled, disagree = _legacy_pool(config)
    spent = sum(cur.spent or 0 for cur in pooled)
    if ranks == 0 and spent == 0:
        spent_words = "nothing spent"
    else:
        spent_words = f"{_count(ranks, 'rank')} active, {_count(spent, 'point')} spent"
    if disagree:
        return (
            f"{spent_words}, points available not added up: currency {_num(disagree[0])} "
            "reports different values on different trees (see below)"
        )
    quantities = [cur.quantity for cur in pooled if cur.quantity is not None]
    if not quantities:
        return f"{spent_words}, points available not reported"
    return f"{spent_words}, {_count(sum(quantities), 'point')} available"


def _class_config(talents: Talents) -> TraitConfig | AbsentConfig | None:
    """The active class config `talents.class` records (present, or absent
    with a reason and possibly an id), or None when the section is not in
    the file or is absent with a reason."""
    section = talents.class_
    return section.config if isinstance(section, ClassTalents) else None


def _lone_class_config(
    legacy: LegacyTalents, class_config: TraitConfig | AbsentConfig | None
) -> TraitConfig | AbsentConfig | None:
    """M11-34: `talents.class`'s config when it is the one config
    `talents.legacy` lists (the same id), else None. The headline and the
    line under it both ask here, so they cannot disagree.

    The addon leaves the active class config out only when
    `C_ClassTalents.GetActiveConfigID` gave an id, and `talents.legacy` does
    not record the id it left out; `talents.class` records the active class
    config as of its own gather, which may be another moment. A match means
    the addon did not leave that config out. This is the id check the M11-32
    amendment deferred, made for one listed config only."""
    if class_config is None or class_config.id is None or len(legacy.configs) != 1:
        return None
    return class_config if legacy.configs[0].id == class_config.id else None


def legacy_headline(
    legacy: LegacyTalents, *, class_config: TraitConfig | AbsentConfig | None
) -> str:
    """One line for the Legacy candidates, never "empty" or "locked": the
    addon lists candidates by elimination, and below the unlock level the
    client still returns the trees, with nothing spent and a max_quantity of
    0. Each trait currency counts once per config (see `_legacy_pool`), and
    two candidate configs are never added together (M11-27): the addon does
    not say which one the Legacy panel uses, so each gets its own figures.

    `class_config` is the config `talents.class` records (`_class_config`),
    required so that no caller skips the comparison by leaving it out; pass
    None only when the file records no class config, and the one-config
    headline is then unchecked. When the one config listed has its id
    (M11-34), the headline gives no figures: they are the class talents',
    shown under Class talents, not a Legacy system's."""
    if not legacy.configs:
        return f"Legacy candidates: {NONE_RECORDED}"
    lone = _lone_class_config(legacy, class_config)
    if lone is not None:
        where = (
            "its figures are under Class talents"
            if isinstance(lone, TraitConfig)
            else "Class talents shows it absent with a reason"
        )
        return f"Legacy candidates: only the active class config listed (config {lone.id}; {where})"
    if not any(isinstance(c, LegacyConfig) for c in legacy.configs):
        return "Legacy candidates: present, every config absent with a reason"
    single = _single_config(legacy)
    if single is not None:
        return f"Legacy candidates: present, {_legacy_points(single)}"
    each = "; ".join(
        f"config {c.id}: {_legacy_points(c)}"
        if isinstance(c, LegacyConfig)
        else f"config {_num(c.id)}: absent with a reason (see below)"
        for c in legacy.configs
    )
    level = "" if legacy.player_level is None else f" (level {legacy.player_level})"
    return (
        f"Legacy candidates: present, {len(legacy.configs)} configs{level}; the file does not "
        "say which one is the Legacy system, so each has its own figures (not added together): "
        f"{each}"
    )


def _single_config(legacy: LegacyTalents) -> LegacyConfig | None:
    """The one candidate, when the file lists exactly one and it has figures."""
    if len(legacy.configs) == 1 and isinstance(legacy.configs[0], LegacyConfig):
        return legacy.configs[0]
    return None


ELIMINATION = "which config is the Legacy system is inferred by elimination"
CLASS_LEFT_OUT = "(the addon leaves that out only when the client gave its id)"


def _one_config_words(
    legacy: LegacyTalents, class_config: TraitConfig | AbsentConfig | None
) -> str:
    """M11-34: the line under the headline when the file lists one config.
    It matches the headline through `_lone_class_config`: on a match nothing
    is inferred to be the Legacy system; with no id on either side the
    elimination cannot be checked, and the line says so. A different id
    keeps the M11-32 line: a class config missing from the list proves
    nothing either way, so the line claims no more than before."""
    lone = _lone_class_config(legacy, class_config)
    if lone is not None:
        return (
            f"the one config listed is the active class config (config {lone.id}, as Class "
            "talents records it), which the addon did not leave out, so no config is inferred to "
            "be the Legacy system"
        )
    if class_config is None or class_config.id is None:
        return (
            f"{ELIMINATION}, but Class talents records no config id, so the config listed may be "
            f"the active class config {CLASS_LEFT_OUT}"
        )
    if legacy.configs[0].id is None:
        return (
            f"{ELIMINATION}, but the config listed has no id, so it may be the active class "
            f"config {CLASS_LEFT_OUT}"
        )
    return ELIMINATION


def _skipped_words(legacy: LegacyTalents) -> str:
    """M11-34: the types the addon's type search passed over. The addon
    leaves `skipped_types` empty when it did not search by type at all
    (`C_Traits.GetConfigsByType` or `Enum.TraitConfigType` missing), and
    also when the search ran and the client's enum lists none of Invalid,
    Combat and Profession. A config found by type shows the search ran;
    without one, an empty list does not."""
    if legacy.skipped_types:
        return ", ".join(legacy.skipped_types)
    if any(how.startswith("type:") for c in legacy.configs for how in c.found_by):
        return NONE_RECORDED
    return (
        f"{NONE_RECORDED}, and no config was found by type, so the type search may not have run "
        "(the addon records none when C_Traits.GetConfigsByType or Enum.TraitConfigType is "
        "missing, or when the enum has none of Invalid, Combat and Profession)"
    )


def _left_out_words(legacy: LegacyTalentsV3) -> str:
    """Schema 3 (M11-35): the id the addon left out of the candidates, as
    `C_ClassTalents.GetActiveConfigID` gave it at this gather, or why it
    left none out."""
    if legacy.left_out_config is not None:
        return (
            f"left out as the active class config at this gather: config {legacy.left_out_config}"
        )
    if legacy.left_out_config_absent is not None:
        reason = legacy.left_out_config_absent + _clip_words(legacy.left_out_config_absent_clipped)
        return f"no config left out as the active class config ({reason})"
    return "the config left out as the active class config is not in the file"


def _legacy(legacy: LegacyTalents, class_config: TraitConfig | AbsentConfig | None) -> list[str]:
    """The Legacy candidates; `class_config` is the config `talents.class`
    records (`_class_config`)."""
    opener = f"panel opener ToggleLegacySystemUI present: {_yes(legacy.legacy_ui)}"
    # The headline names the level itself when it gives each config's figures.
    each = _single_config(legacy) is None and any(
        isinstance(c, LegacyConfig) for c in legacy.configs
    )
    level = "" if each or legacy.player_level is None else f" (level {legacy.player_level})"
    lines = [f"{legacy_headline(legacy, class_config=class_config)}{level}"]
    if len(legacy.configs) > 1:
        # M11-32: with several configs listed, nothing picks one out, even
        # when every one of them is absent with a reason. A config found by a
        # client system id is not type-checked, and the active class config
        # is left out only when the client gave its id; `talents.legacy`
        # does not record which id that was, so the line cannot say more.
        lines.append(
            "  the addon lists every trait config it found by type (except the types below) or "
            "by a client system id, less the active class talents when the client gave their "
            f"id; which of these is the Legacy system is not recorded; {opener}"
        )
    elif legacy.configs:
        lines.append(f"  {_one_config_words(legacy, class_config)}; {opener}")
    else:
        lines.append(f"  no candidate config listed; {opener}")
    lines.append(f"  config types not searched: {_skipped_words(legacy)}")
    if isinstance(legacy, LegacyTalentsV3):
        lines.append(f"  {_left_out_words(legacy)}")
    for config in legacy.configs:
        found = ", ".join(config.found_by) or NONE_RECORDED
        if isinstance(config, AbsentLegacyConfig):
            lines.append(f"  config {_num(config.id)} {_absent(config)}; found by {found}")
            continue
        lines.append(f"  {_config_head(config)}, found by {found}")
        if not config.trees:
            lines.append(f"    trees: {NONE_RECORDED}")
        lines.extend(f"    {_tree(tree)}" for tree in config.trees)
    return lines + _events(legacy)


def _loads_ago_words(ago: int | None) -> str:
    if ago is None:
        return "an unknown number of logins or reloads ago"
    if ago == 0:
        return "in the session that saved this file"
    if ago == 1:
        return "1 login or reload ago"
    return f"{ago} logins or reloads ago"


def _customization(
    record: Customization, char: CharDB, render: Callable[[str], str] = str
) -> list[str]:
    when = _loads_ago_words(customization_loads_ago(char))
    facts = []
    if record.recorded_at is not None:
        facts.append(f"recorded at {record.recorded_at}")
    if record.carried:
        facts.append("carried from an earlier session")
    if record.chr_model_id is not None:
        facts.append(f"model {record.chr_model_id}")
    if record.race_id is not None:
        facts.append(f"race {record.race_id}")
    if record.sex is not None:
        facts.append(f"sex {record.sex} (the client's raw value)")
    tail = f" ({', '.join(facts)})" if facts else ""
    lines = [
        f"Customization: as of the last barber-shop visit with the addon enabled, {when}{tail}"
    ]
    v2 = record if isinstance(record, CustomizationV2) else None
    if v2 is not None and v2.chr_model_id is None and v2.chr_model_id_absent is not None:
        reason = _reason(v2.chr_model_id_absent, v2.chr_model_id_absent_clipped)
        lines.append(f"  model: {reason}, {MODEL_OUTCOME_NOTE}")
    if not record.choices:
        lines.append(f"  choices: {NONE_RECORDED}")
    for choice in record.choices:
        index = "" if choice.choice_index is None else f" (index {choice.choice_index})"
        lines.append(f"  option {choice.option}: choice {_num(choice.choice)}{index}")
    if record.recorded_at == "open":
        lines.append(f"  {render(OPEN_RECORD_NOTE)}")
    lines.append(f"  {PAID_CHANGE_NOTE}")
    lines += _events(record)
    if v2 is not None and v2.events_received is not None:
        lines.append(f"  {EVENTS_RECEIVED}: {_received(v2.events_received)}")
    return lines


def _ids(ids: list[int], noun: str) -> str:
    if not ids:
        return NONE_RECORDED
    return f"{len(ids)} {noun} (ids in --json)"


def _mounts(mounts: Mounts) -> list[str]:
    how = (
        "the journal read through its filters" if mounts.filtered else "the journal read unfiltered"
    )
    return [f"Mounts: {_ids(mounts.collected, 'collected')} ({how})", *_events(mounts)]


def _toys(toys: Toys) -> list[str]:
    how = "read through the toy box's filter" if toys.filtered else "read unfiltered"
    switches = toys.filter
    return [
        f"Toys: {_ids(toys.collected, 'collected')} ({how}: collected shown "
        f"{_yes(switches.collected_shown)}, uncollected shown "
        f"{_yes(switches.uncollected_shown)}, unusable shown {_yes(switches.unusable_shown)})",
        *_events(toys),
    ]


def _pets(pets: Pets) -> list[str]:
    how = "read through the pet journal's filters" if pets.filtered else "read unfiltered"
    count = NONE_RECORDED if not pets.species else f"{len(pets.species)} species (ids in --json)"
    return [
        f"Pets: {count} ({how}; default filters: {_yes(pets.default_filters)})",
        *_events(pets),
    ]


def _panel_words(record: Currencies) -> str:
    if record.filter is None:
        filter_words = "filter value not returned"
    else:
        filter_words = f"filter value {record.filter} (the client's raw value; meaning not known)"
    how = (
        f"read through the currency panel: {filter_words}, "
        f"{_count(record.headers_collapsed, 'collapsed header')}"
    )
    if record.rows is None:
        how += (
            "; the file does not say how many rows the panel listed, so an empty list may also "
            "mean rows the addon could not read"
        )
    elif record.headers is None:
        how += f"; {_count(record.rows, 'row')} listed, header rows included"
    else:
        unread = record.rows - record.headers - len(record.list_)
        how += (
            f"; {_count(record.rows, 'row')} listed, {_count(record.headers, 'header row')}, "
            f"{_count(unread, 'row')} with no id the addon could read"
        )
    return how


def _currencies(record: Currencies) -> list[str]:
    how = _panel_words(record)
    if not record.list_:
        return [f"Currencies: {NONE_RECORDED} ({how})", *_events(record)]
    lines = [f"Currencies: {len(record.list_)} ({how})"]
    for entry in record.list_:
        if isinstance(entry, AbsentCurrency):
            lines.append(f"  currency {_num(entry.id)}: {_absent(entry)}")
            continue
        lines.append(
            f"  currency {entry.id}: quantity {_num(entry.quantity)}, max_quantity "
            f"{_num(entry.max_quantity)}, weekly max {_num(entry.max_weekly_quantity)}, "
            f"earned this week {_num(entry.earned_this_week)}, account-wide "
            f"{_yes(entry.account_wide)}"
        )
    return lines + _events(record)


def _professions(record: Professions) -> list[str]:
    if not record.list_:
        return [f"Professions: {NONE_RECORDED}", *_events(record)]
    lines = ["Professions (by skill line)"]
    for entry in record.list_:
        lines.append(
            f"  skill line {_num(entry.skill_line)}: skill {_num(entry.rank)} of "
            f"{_num(entry.max_rank)} (the current cap), modifier {_num(entry.modifier)}"
        )
    return lines + _events(record)


def _probe_lines(probes: list[ApiProbe] | None) -> list[str]:
    """Schema 3: what each API a section asked did (`probes`)."""
    if probes is None:
        return []
    if not probes:
        return [f"  probes: {NONE_RECORDED}"]
    lines = []
    for probe in probes:
        if probe.api in LOOKED_UP:
            found = "present" if probe.present else "missing"
            lines.append(f"  {probe.api}: {found} (looked up only, never called)")
            continue
        if not probe.present:
            lines.append(f"  {probe.api}: missing, not called")
            continue
        nothing = probe.calls - probe.errors - probe.answered
        lines.append(
            f"  {probe.api}: present, {_count(probe.calls, 'call')}, {probe.errors} raised an "
            f"error, {probe.answered} answered, {nothing} answered nothing, "
            f"{_count(probe.secret, 'value')} dropped as secret or untestable (see "
            "issecretvalue's errors)"
        )
    return lines


def _skill_line(line: SpellbookLine) -> str:
    flags = []
    if line.guild:
        flags.append("guild")
    if line.hidden:
        flags.append("hidden")
    if line.spec_id is not None:
        flags.append(f"spec {line.spec_id}")
    if line.off_spec_id is not None:
        flags.append(f"off-spec {line.off_spec_id}")
    tail = f" ({', '.join(flags)})" if flags else ""
    if line.count is None or line.offset is None:
        span = f"item count {_num(line.count)}, offset {_num(line.offset)}"
    elif line.count > 0:
        span = (
            f"{_count(line.count, 'item')}, slots {line.offset + 1} to {line.offset + line.count}"
        )
    else:
        span = f"{_count(line.count, 'item')} (offset {line.offset})"
    return f"  skill line {line.index}: {span}{tail}"


def _item_type_words(book: Spellbook) -> str:
    """Items counted by type, each named from the record's own
    `item_types` (the client's Enum.SpellBookItemType)."""
    names: dict[int, list[str]] = {}
    for name, value in (book.item_types or {}).items():
        names.setdefault(value, []).append(name)
    counts: dict[str, int] = {}
    for item in book.list_:
        if item.type is None:
            word = "type not kept"
        elif item.type in names:
            word = "/".join(sorted(names[item.type]))
        else:
            word = f"type {item.type} (not in item_types)"
        counts[word] = counts.get(word, 0) + 1
    words = ", ".join(f"{counts[word]} {word}" for word in sorted(counts)) or NONE_RECORDED
    if book.item_types is None:
        return f"by type: {words} (Enum.SpellBookItemType is not in the record)"
    return f"by type: {words}"


def _spellbook(book: Spellbook) -> list[str]:
    items = book.list_
    if not items:
        head = f"Spellbook: {NONE_RECORDED}"
    else:
        passive = sum(1 for item in items if item.passive)
        named = sum(1 for item in items if item.spell_name is not None)
        subtext = sum(1 for item in items if item.subtext is not None)
        head = (
            f"Spellbook: {_count(len(items), 'item')} in "
            f"{_count(len(book.skill_lines), 'skill line')}, {passive} passive, {named} with a "
            f"name, {subtext} with a subtext (ids, names and subtexts in --json)"
        )
    lines = [f"{head}; read out of combat"]
    if items:
        lines.append(f"  {_item_type_words(book)}; future (not yet learned) spells are items too")
    lines.extend(_skill_line(line) for line in book.skill_lines)
    return lines + _record_probes(book) + _events(book)


# What a schema-3 or schema-4 record's action-bar line says of macro text.
MACRO_TEXT_NEVER = "a macro's name and body are never recorded"


def _macro_text_words(char: CharDB, render: Callable[[str], str] = str) -> str:
    """Where a macro's name and body are, for the action-bar line, its own
    words rendered: never recorded before schema 5; in a schema-5 record,
    the Macros section, or why that section holds none (M20-16)."""
    if not isinstance(char, CharDBV5):
        return render(MACRO_TEXT_NEVER)
    record = char.macros
    if record is None:
        return render(f"a macro's name and body would be in the Macros section: {NOT_IN_FILE}")
    if isinstance(record, _Absent):
        head = render("a macro's name and body would be in the Macros section, which is ")
        return f"{head}{_absent(record)}"
    return render("each macro's name and body are in the Macros section below")


def _action_bars(
    bars: ActionBars, render: Callable[[str], str] = str, macro_text: str | None = None
) -> list[str]:
    """`macro_text`: `_macro_text_words`, already rendered (the schema-3
    words when None)."""
    kinds: dict[str, int] = {}
    for slot in bars.slots:
        kind = slot.type if slot.type is not None else "type not kept"
        kinds[kind] = kinds.get(kind, 0) + 1
    words = ", ".join(f"{kinds[kind]} {kind}" for kind in sorted(kinds)) or NONE_RECORDED
    lines = [
        f"Action bars: {len(bars.slots)} of slots {bars.first_slot} to {bars.last_slot} filled "
        f"({words}; slots and ids in --json); read out of combat"
    ]
    macros = [slot for slot in bars.slots if slot.type == "macro"]
    if macros:
        index = sum(1 for slot in macros if slot.sub_type is None)
        lines.append(
            render(
                f"  macro slots: {index} with no subtype recorded (the id is the macro index "
                "[verify]), "
                f"{len(macros) - index} with one (the id is the spell or item id the macro "
                "shows now [verify]); "
            )
            + (render(MACRO_TEXT_NEVER) if macro_text is None else macro_text)
        )
    return lines + _record_probes(bars) + _events(bars)


# The client's binding-set members (Enum.BindingSet) in player words.
BINDING_SET_WORDS = {
    "Character": "the character's own bindings",
    "Account": "the account's bindings",
    "Default": "the game's default bindings",
    "Current": "the set in use",
}


def _binding_set_words(record: Bindings) -> str:
    """`binding_set`, named by the client's own account and character
    binding-set numbers as the record holds them, in player words: since
    M21-11 the client's `Enum.BindingSet`, before it the two globals."""
    which = record.binding_set
    if which is None:
        return "not returned"
    sets = record.binding_sets if isinstance(record, BindingsV5) else None
    if sets is not None and not sets:
        # The client's table had no member the addon could keep.
        return f"{which} (no binding set recorded)"
    if sets is not None:
        for member, words in BINDING_SET_WORDS.items():
            if sets.get(member) == which:
                return f"{which} ({words})"
        return f"{which} (the client's raw value; not one of the game's named sets)"
    if which == record.character_bindings:
        return f"{which} (the character's own bindings)"
    if which == record.account_bindings:
        return f"{which} (the account's bindings)"
    known = ", ".join(
        f"{name} is {value}"
        for name, value in (
            ("the account's", record.account_bindings),
            ("the character's", record.character_bindings),
        )
        if value is not None
    )
    if not known:
        return (
            f"{which} (the client's raw value; which number is the account's and which "
            "the character's was not recorded)"
        )
    return f"{which} (the client's raw value, neither set: {known})"


def _bindings(record: Bindings, render: Callable[[str], str] = str) -> list[str]:
    if isinstance(record, BindingsV5):
        typed = sum(1 for b in record.list_ if b.command.startswith(("MACRO ", "CLICK ")))
        return [
            f"Key bindings: {_count(len(record.list_), 'command')} with a key, of "
            f"{record.commands} listed (commands and keys in --json); binding set "
            f"{_binding_set_words(record)}; read out of combat",
            "  every command the game's binding list gives: "
            f"{_count(typed, 'macro or click command')} among those with a key",
            _not_plain_words(record),
            render(
                "  a key bound straight to a spell, macro, item or click may not be listed by "
                "GetBinding at all [verify]"
            ),
            *_record_probes(record),
            *_events(record),
        ]
    lines = [
        f"Key bindings: {_count(len(record.list_), 'command')} with a key, of "
        f"{record.commands} listed (commands and keys in --json); binding set "
        f"{_binding_set_words(record)}; read out of combat",
        f"  left out: {_count(record.commands_left_out, 'command')} of those listed not a plain "
        "upper-case name (text after the name, as in MACRO x, or other characters; never asked "
        f"about), {_count(record.keys_left_out, 'key')} not printable ASCII",
        render(
            "  a key bound straight to a spell, macro, item or click may not be listed by "
            "GetBinding at all [verify]"
        ),
    ]
    return lines + _record_probes(record) + _events(record)


def _not_plain_words(record: BindingsV5) -> str:
    """M20-16: how many listed commands are not a plain upper-case name,
    with and without a key; a file the M20-13 addon wrote holds only the
    keyed ones."""
    keyed = keyed_not_plain(record)
    count = record.commands_not_plain
    if count is None:
        return (
            f"  not a plain upper-case name (as in MACRO x): {keyed} with a key; how many "
            "without one is not in this record (written by an older lab-addon)"
        )
    return (
        f"  not a plain upper-case name (as in MACRO x): {_count(count, 'command')} of those "
        f"listed, {keyed} with a key and {count - keyed} without"
    )


def dropped_of(record: object) -> int | None:
    """A schema-5 section's `dropped` (the calls that raised plus the values
    dropped as secret or untestable, written outside a debug session in
    place of `probes`), or None."""
    value = getattr(record, "dropped", None)
    return value if isinstance(value, int) else None


def counted_probes(record: object) -> list[ApiProbe]:
    """The probes whose errors and dropped values a section's summary counts:
    every one but the looked-up names, and, in a schema-5 record (a debug
    session's), but issecretvalue's own too, as the addon's `dropped` leaves
    it out: its errors are values already counted on the API that gave them
    (M16-55). Schema 3 and 4 keep issecretvalue's, as they always have."""
    probes: list[ApiProbe] = list(getattr(record, "probes", None) or [])
    counted = [p for p in probes if p.api not in LOOKED_UP]
    if isinstance(record, _Quiet):
        counted = [p for p in counted if p.api != "issecretvalue"]
    return counted


def quiet_words(record: object) -> list[str]:
    """What a schema-5 section's `dropped` says it may be missing, in the
    words the readers of `probes` use; empty when it holds probes or drops
    nothing."""
    dropped = dropped_of(record)
    if not dropped or getattr(record, "probes", None):
        return []
    return [f"{dropped} call(s) raised an error or value(s) were dropped as secret or untestable"]


def _record_probes(record: Any) -> list[str]:
    """`probes` when the record holds them; a schema-5 record written
    outside a debug session holds `dropped` instead."""
    dropped = dropped_of(record)
    if dropped is not None and not record.probes:
        return [
            f"  dropped: {_count(dropped, 'value')} (calls that raised and values dropped as "
            "secret; the per-call counts are written with /wowlab debug on)"
        ]
    return _probe_lines(record.probes)


def _utc_minute(at: int) -> str:
    """`time()` as a UTC minute, or words when it is not a time this reader
    can show (a hand-edited file)."""
    try:
        return datetime.fromtimestamp(at, tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
    except (OverflowError, OSError, ValueError):
        return "a time that cannot be read"


def _combatlog(record: CombatLog) -> list[str]:
    """The combat-log switch's record in two lines at most: what it last did
    and the log's state at its last check; nothing the log holds. The log is
    the game's, for every character; `mine` is this character's record."""
    idle = f"{record.idle_minutes} min" if record.idle_minutes is not None else "not reported"
    switches = record.switches or 0
    made = "1 switch" if switches == 1 else f"{switches} switches"
    head = f"Combat-log switch: {made} made, idle time {idle}"
    if record.paused:
        head = f"Combat-log switch: off (/wowlab combatlog off); {made} made, idle time {idle}"
    if record.last_to is not None and record.last_at is not None:
        why = f" ({record.last_why})" if record.last_why else ""
        head += f"; the last turned the log {record.last_to} at {_utc_minute(record.last_at)}{why}"
    lines = [head]
    state = []
    if record.dormant is not None:
        state.append(f"it stopped switching that session: {record.dormant}")
    if record.log_on is not None:
        state.append(f"the log was {'on' if record.log_on else 'off'} at its last check")
        if record.log_on and record.mine:
            state.append("turned on by WowLab")
        elif record.log_on:
            state.append("not turned on by WowLab, so WowLab leaves it on")
    if record.hands_off:
        state.append("turned off outside WowLab, so WowLab left it off that session")
    if record.refused_in_combat:
        n = record.refused_in_combat
        state.append(
            f"the game refused {n} {'switch' if n == 1 else 'switches'} in combat "
            "(each tried again after the fight)"
        )
    if record.advanced is False:
        state.append("Advanced Combat Logging was off")
    if state:
        lines.append("  " + "; ".join(state))
    return lines


def _macros(record: Macros, render: Callable[[str], str] = str) -> list[str]:
    lines = [
        f"Macros: {_count(record.account, 'account-wide macro')} and "
        f"{_count(record.character, 'macro')} of this character's (names and bodies in "
        "--json); read out of combat",
    ]
    first = record.first_character_index
    if record.account_slots_from in ("MacroConsts", "MAX_ACCOUNT_MACROS"):
        lines.append(
            f"  this character's macros asked from index {first}, after the game's own "
            "count of account macro slots"
        )
    elif record.account_slots_from == "fallback":
        lines.append(
            render(
                f"  this character's macros asked from index {first}: the game gave no count "
                f"of account macro slots, so the addon assumed {first - 1}, the game's own "
                "number [verify]"
            )
        )
    return [*lines, *_record_probes(record), *_events(record)]


# The addon's reason for a nil guild (Identity.lua): no guild, or one the
# client had not loaded yet.
NO_GUILD_REASON = "the first return of GetGuildInfo was not a non-empty string"
# M20-17: the addon names the kind of nothing; a nil guild reads so now.
NO_GUILD_REASONS = (
    NO_GUILD_REASON,
    "the first return of GetGuildInfo was nil, not a non-empty string",
)
# Where a normalized realm came from (Identity.lua, `realm_from`; M20-16).
REALM_SOURCE_WORDS = {
    "normalized_realm_name": "the game gave no realm name with spaces",
}
# M21-11: `realm_from = "full_name"` was written only by the M20-16 to M20-19
# addons; on Forever that value is very likely the second name, so it is
# shown as either, never as a realm written without spaces.
FULL_NAME_REALM_WORDS = (
    "realm or second name {value} (from the character's full name; probably the second "
    "name [verify]{tried})"
)


def _own_lines(char: CharDBV5, render: Callable[[str], str] = str) -> list[str]:
    """Schema 5: the character's own name, realm and guild, and when the
    addon wrote the file."""
    section = char.identity
    lines: list[str] = []
    if isinstance(section, IdentityV5):
        parts = []
        for name, label in (("name", "name"), ("realm", "realm"), ("guild", "guild")):
            value = getattr(section, name)
            if name == "realm" and value is None and section.second_name is not None:
                # M21-11: the realm slot of the full name held the second name.
                parts.append(
                    render(
                        f"second name {section.second_name} (from the game's full name; no "
                        "realm given) [verify]"
                    )
                )
            elif name == "realm" and value is not None and section.realm_from == "full_name":
                tried = f"; {section.realm_tried}" if section.realm_tried is not None else ""
                parts.append(render(FULL_NAME_REALM_WORDS.format(value=value, tried=tried)))
            elif name == "realm" and value is not None and section.realm_normalized:
                where = REALM_SOURCE_WORDS.get(section.realm_from or "", "source not recorded")
                if section.realm_tried is not None:
                    where = f"{where}: {section.realm_tried}"
                parts.append(f"{label} {value} (written without spaces: {where})")
            elif value is not None:
                parts.append(f"{label} {value}")
            elif name == "guild" and section.guild_absent in NO_GUILD_REASONS:
                parts.append(render("no guild, or the guild not loaded yet [verify]"))
            else:
                parts.append(f"{label} absent ({_identity_reason(section, name)})")
        guid = "game ID kept" if section.guid is not None else "game ID absent"
        lines.append(f"Character: {', '.join(parts)}; {guid} (in --json)")
    if char.written_at is not None:
        when = datetime.fromtimestamp(char.written_at, tz=UTC).strftime("%Y-%m-%d %H:%M UTC")
        by = {"logout": "at logout", "save": "by /wowlab save"}.get(char.written_by or "", "")
        lines.append(f"Written: {when}{' ' + by if by else ''} (a crash keeps the write before it)")
    lines += _gathered_lines(char)
    return lines


def _gathered_lines(char: CharDBV5) -> list[str]:
    """Schema 5: when each section was last gathered in the session that
    wrote the file (UTC), and (M20-17) which the pass at logout gathered:
    nothing earlier in that session, so a read as the character left the
    world, which may be emptier than the world was."""
    if not char.gathered:
        return []
    times = []
    late = []
    for entry in char.gathered:
        at = datetime.fromtimestamp(entry.at, tz=UTC).strftime("%H:%M:%S")
        times.append(f"{entry.section} {at}")
        if entry.at_logout:
            late.append(entry.section)
    lines = [f"Gathered (UTC): {', '.join(times)}"]
    if late:
        lines.append(
            f"  Gathered at logout (nothing earlier that session; may be emptier than the "
            f"game was): {', '.join(late)}"
        )
    for entry in char.gathered:
        if entry.again_at_logout and not entry.at_logout:
            at = datetime.fromtimestamp(entry.at, tz=UTC).strftime("%H:%M:%S")
            lines.append(
                f"  {entry.section}: the {entry.again_at_logout.replace('_', ' ')} was read at "
                f"logout; the rest as gathered at {at}"
            )
    return lines


APPEARANCES_EVENTS_NOTE = (
    "  events_unregistered is in the file, though the addon registers no events for this "
    "section (kept in --json)"
)


# The addon's own reason for `collections.appearances`, as an addon before
# M16-64 wrote it (with a ticket id) and as it writes it now. Text output
# prints the older one in the current words, so no ticket id reaches a
# player; `--json` keeps the reason as the file holds it.
APPEARANCES_REASON_WITH_TICKET = (
    "not gathered: asking the client for the appearance collection crashed the Forever "
    "client once (M11-03); the addon no longer asks"
)
APPEARANCES_REASON = (
    "not gathered: asking the client for the appearance collection crashed the Forever "
    "client once; the addon no longer asks"
)


def _appearances(record: AbsentSection | None) -> list[str]:
    """`collections.appearances` registers no events (M11-20), so its line
    says nothing about events; a list in the file gets a note and stays in
    --json."""
    if record is None:
        return [f"Appearances: {NOT_IN_FILE}"]
    if record.absent == APPEARANCES_REASON_WITH_TICKET and record.absent_clipped is None:
        record = record.model_copy(update={"absent": APPEARANCES_REASON})
    lines = [f"Appearances: {_absent(record, events_shown=False)}"]
    if record.events_unregistered is not None:
        lines.append(APPEARANCES_EVENTS_NOTE)
    return lines


def _section(label: str, record: object, present: Any) -> list[str]:
    if record is None:
        return [f"{label}: {NOT_IN_FILE}"]
    if isinstance(record, _Absent):
        if isinstance(record, AbsentProbedSection):
            note = ""
            if record.absent.startswith(COMBAT_REASON_PREFIXES):
                note = f"{COMBAT_NOTE}: "
            return [f"{label}: {note}{_absent(record)}", *_record_probes(record)]
        return [f"{label}: {_absent(record)}"]
    lines: list[str] = present(record)
    return lines


def _identity_line(char: CharDB, render: Callable[[str], str] = str) -> str:
    """`identity` (schema 4) in one line: the class and race the client gave,
    and the body type; an absent value with its reason."""
    got = identity_of(char)
    if got.class_file is not None and got.class_id is not None:
        klass = f"class {got.class_file} (class id {got.class_id})"
    elif got.class_file is not None:
        klass = f"class {got.class_file} (class id absent: {got.class_id_absent})"
    elif got.class_id is not None:
        klass = f"class id {got.class_id} (class file absent: {got.class_file_absent})"
    else:
        klass = f"class absent ({got.class_id_absent}; {got.class_file_absent})"
    race = (
        f"race id {got.race_id}"
        if got.race_id is not None
        else f"race id absent ({got.race_id_absent})"
    )
    if got.sex is not None:  # derived, so sex_raw is there
        body = render(
            f"body type {got.sex} (Enum.UnitSex, from UnitSex {got.sex_raw}; the game's own "
            "screens may number body types differently [verify])"
        )
    else:
        body = f"body type absent ({got.sex_absent})"
    # The events on the same line, as `_absent` puts them on an absent
    # section's line, so `identity` stays one line of text.
    events = ""
    section = char.identity if isinstance(char, CharDBV4) else None
    if isinstance(section, Identity) and section.events_unregistered is not None:
        if section.events_unregistered:
            events = (
                "; events the client did not know (so the section was not refreshed on that "
                f"change): {', '.join(section.events_unregistered)}"
            )
        else:
            events = f"; {ALL_EVENTS_REGISTERED}"
    return f"Identity: {klass}, {race}, {body}{events}"


def describe(char: CharDB, render: Callable[[str], str] = str) -> list[str]:
    """The text lines `wowlab char show` prints for a character record.

    `render` renders wowlab's own fixed words (a caveat with its `[verify]`
    marker) before any value read from the record is put beside them; the
    default keeps them as written. The CLI passes its player-copy rendering,
    so the record's values print exactly as read."""
    lines: list[str] = []
    client = char.client
    if isinstance(client, Client):
        lines.append(
            f"Client: version {client.version or 'not returned'}, build "
            f"{client.build or 'not returned'}, interface {_num(client.interface)}"
        )
    elif isinstance(client, AbsentRecord):
        lines.append(f"Client: {_absent(client)}")
    else:
        lines.append(f"Client: {NOT_IN_FILE}")
    if char.probe is None:
        lines.append("Probe: not in the file")
    else:
        lost = (
            "; lost: WowLabCharDB loaded without a probe count, so the count restarted at 1 "
            "on this load"
            if char.probe.lost
            else ""
        )
        lines.append(
            f"Probe: loads {char.probe.loads} (each login or /reload with the addon enabled "
            f"adds 1 to the value the file held){lost}"
        )
    known, ignored = skip_known(char)
    lines.append(f"Switched off by the owner (skip): {', '.join(known) or NONE_RECORDED}")
    if ignored:
        lines.append(
            f"  ignored in the skip list (not a section key this reader knows): {', '.join(ignored)}"
        )
    lines.append("")
    lines += _section("Gear", char.gear, _gear)
    lines += _section("Spec", char.spec, _spec)
    if isinstance(char, CharDBV4):
        lines += _section("Identity", char.identity, lambda _: [_identity_line(char, render)])
    if isinstance(char, CharDBV5):
        lines += _own_lines(char, render)
    talents = char.talents
    lines += _section("Class talents", talents.class_ if talents else None, _class_talents)
    class_config = _class_config(talents) if talents else None
    lines += _section(
        "Legacy candidates",
        talents.legacy if talents else None,
        lambda record: _legacy(record, class_config),
    )
    lines += _section(
        "Customization",
        char.customization,
        lambda record: _customization(record, char, render),
    )
    collections = char.collections
    lines += _section("Mounts", collections.mounts if collections else None, _mounts)
    lines += _section("Toys", collections.toys if collections else None, _toys)
    lines += _section("Pets", collections.pets if collections else None, _pets)
    lines += _appearances(collections.appearances if collections else None)
    lines += _section("Currencies", char.currencies, _currencies)
    lines += _section("Professions", char.professions, _professions)
    if isinstance(char, CharDBV3):
        lines += _section("Spellbook", char.spellbook, _spellbook)
        macro_text = _macro_text_words(char, render)
        lines += _section(
            "Action bars", char.actionbars, lambda bars: _action_bars(bars, render, macro_text)
        )
        lines += _section("Key bindings", char.bindings, lambda rec: _bindings(rec, render))
    if isinstance(char, CharDBV5):
        lines += _section("Macros", char.macros, lambda rec: _macros(rec, render))
        # A file from a lab-addon before the switch has none: no line.
        if char.combatlog is not None:
            lines += _section("Combat-log switch", char.combatlog, _combatlog)
    unknown = unknown_keys(char)
    if unknown:
        lines.append("")
        lines.append(f"Keys this reader does not know (kept in --json): {', '.join(unknown)}")
    return lines


def describe_account(account: AccountDB) -> list[str]:
    """The text lines for the account's `WowLabDB`."""
    extra = unknown_keys(account)
    if not extra:
        return [
            f"Account {ACCOUNT_VARIABLE}: schema {account.schema_}, nothing else "
            "(this schema keeps every section per character)"
        ]
    return [
        f"Account {ACCOUNT_VARIABLE}: schema {account.schema_}, also holds "
        f"{', '.join(extra)} (kept in --json; account data reflects whichever character "
        "logged out last)"
    ]


def client_build(char: CharDB) -> str | None:
    """`"<version>.<build>"` from the record's client block (`GetBuildInfo()`
    at the save), or None when the block lacks either."""
    client = char.client
    if isinstance(client, Client) and client.version is not None and client.build is not None:
        return f"{client.version}.{client.build}"
    return None


def _version_parts(version: str | None) -> tuple[int, ...] | None:
    """`major.minor.patch.build` as four numbers, or None for anything else."""
    if version is None:
        return None
    parts = version.split(".")
    if len(parts) != 4 or not all(p.isascii() and p.isdecimal() and len(p) <= 9 for p in parts):
        return None
    return tuple(int(p) for p in parts)


def older_client(saved: str | None, installed: str | None) -> bool | None:
    """Whether the client that saved a record (`client_build`) is older than
    the installed one (the flavor's version from `.build.info`), both
    `major.minor.patch.build` (M16-06). The whole version is compared, not
    the build number alone, which is not unique across versions (GLOSSARY,
    Build). None when either is missing or not that shape."""
    a, b = _version_parts(saved), _version_parts(installed)
    if a is None or b is None:
        return None
    return a < b


def summary(char: CharDB) -> str:
    """One character's row in `wowlab char list` (M12-09): the schema, the
    client that saved the file (its full version, which need not be the
    installed build) and the spec id; an absent section's reason is left to
    `wowlab char show`."""
    client = char.client
    if isinstance(client, Client):
        if client.version and client.build:
            client_words = f"saved by client {client.version}.{client.build}"
        else:
            client_words = (
                f"saved by client version {client.version or 'not returned'}, "
                f"build {client.build or 'not returned'}"
            )
    elif isinstance(client, AbsentRecord):
        client_words = "client absent (the reason is in char show)"
    else:
        client_words = "client not in the file"
    spec = char.spec
    if isinstance(spec, Spec):
        spec_words = "spec id not returned" if spec.id is None else f"spec id {spec.id}"
    elif isinstance(spec, AbsentSection):
        spec_words = "spec absent (the reason is in char show)"
    else:
        spec_words = "spec not in the file"
    return f"schema {char.schema_}, {client_words}, {spec_words}"
