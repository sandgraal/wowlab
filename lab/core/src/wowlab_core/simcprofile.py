"""simcprofile: one character as a SimulationCraft profile for simc-forever (M25-36).

SimulationCraft (`simc`) is a separate open-source damage simulator;
simc-forever (https://github.com/simulationcraft/simc-forever, GPL-3.0) is
its version for WoW Forever. `build` writes the text profile simc reads
from what the lab-addon recorded, for the player to paste into simc or save
as a `.simc` file and run themselves. wowlab never runs simc here, fetches
nothing and sends nothing (owner decision of 2026-12-08: profile export
only; running simc, its result and the stat weights are a later ticket).

The profile's options were read by hand from simc-forever and the SimC
addon at the commits the shipped `simc_format.toml` names; every name it
writes (class, race, slot option) is data in that file, so nothing here
names a client folder, product or build (L6).

What goes in, and what is left out and listed (`SimcProfile.left_out`):

- `<class>="<name>"`: simc's class option for the record's class id (or,
  without one, its `class_file`), with the character's name. A record with
  no class simc has cannot be written (`SimcProfileError`). The name is
  the only text read from the install that the profile holds; it is
  written only when it is 1 to 64 letters (`str.isalpha`), else the
  profile names the character `Unnamed` and lists the name as left out.
- `level=`, `race=`: the record's level and simc's race name; each left out
  and listed when the record has none (or simc has no such race).
- `spec=`: `[profile] spec` of the format file (simc-forever's sample
  profiles' `unknown`).
- `class_talents=<entry>:<rank>/…`: each talent node with ranks bought,
  as the trait entry id simc looks a talent up by and its rank. They are
  read with the loadout decoder (`talentstring.decode` and `apply` on the
  record's own tree: the node, its entry and its rank) from the export
  string the record holds; without one, or when the decoder refuses it,
  from the record's nodes (`ranks_purchased`, else `current_rank`, and
  `active_entry`), and `talents_from` says which. A node whose entry is not
  known is listed. The record's legacy talents are not written (no option
  for them was found in simc-forever) and are listed when any is ranked.
- One line per filled slot simc has, in the client's slot order, as the
  SimC addon writes it: `<slot>=,id=<item>` then `enchant_id=`, `gem_id=`
  (the link's four gem fields by position, an empty one 0, trailing zeros
  trimmed, `/`-separated), `bonus_id=` (every bonus id, `/`-separated),
  then, in the link's order, `drop_level=` and `content_tuning=` (the link
  modifiers `[modifiers]` names), each only when set. The link's suffix
  field and every other modifier are listed, not written.

The record's game build is compared with `[source] data_build`, the game
data simc-forever carried at the read commit: when they differ (or the
record names none), the note says items or talents of another build may
not load.

**ADR-0048 decision 4.** No string read from the install can add an
option: the name is letters only, every other value is a whole number or
a name from the shipped file (checked against `_TOKEN` when it is
loaded), and `check_profile`, an allowlist, refuses before anything is
shown or written any line but a blank, a `#` comment, or one option wowlab
writes (a class, a slot, `level`, `race`, `spec`, `class_talents`) whose
value is a quoted name of letters (the class line only) or of
`[A-Za-z0-9_,=:/.-]` only, and any control or line-separator character.
"""

from __future__ import annotations

import functools
import re
import tomllib
import unicodedata
from collections.abc import Sequence
from importlib import resources
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from wowlab_core import gear, itemlink, labaddon, talentstring
from wowlab_core.errors import WowlabError

__all__ = [
    "FORMAT_FILE",
    "UNNAMED",
    "FormatError",
    "LeftOut",
    "ProfileTextError",
    "SimcFormat",
    "SimcProfile",
    "SimcProfileError",
    "SimcTalent",
    "SimcTalents",
    "build",
    "build_caveat",
    "check_profile",
    "class_token",
    "load_format",
    "parse_format",
    "safe_name",
    "talents_of",
]

FORMAT_FILE = "simc_format.toml"
UNNAMED = "Unnamed"
"""The name written when the record's cannot be written safely."""
_SIZE_LIMIT = 64 * 1024  # the shipped file is about 4 KiB
_NAME_MAX = 64
_COMMIT = re.compile(r"[0-9a-f]{40}")
_TOKEN = re.compile(r"[a-z][a-z0-9_]{0,31}")
_ID = re.compile(r"[1-9][0-9]{0,8}")
_BUILD = re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,9}){3}")
_GEM = re.compile(r"[1-9][0-9]{0,8}")
_GEMS = range(2, 6)  # the link's four gem fields (itemlink: fields 3 to 6)
# `check_profile`'s allowlist: the options wowlab writes besides the class
# and slot options of the format file, and the values they may hold.
_PLAIN_OPTIONS = frozenset({"level", "race", "spec", "class_talents"})
_PLAIN_VALUE = re.compile(r"[A-Za-z0-9_,=:/.-]+")
_QUOTED_NAME = re.compile(r'"[^\W\d_]{1,64}"')


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class SimcProfileError(WowlabError, ValueError):
    """The record cannot be written as a profile (it names no class simc has)."""


class ProfileTextError(WowlabError, ValueError):
    """A profile `check_profile` refuses: a line could add an option."""


class FormatError(ValueError):
    """`simc_format.toml` cannot be used (a packaging fault)."""


# ─── the shipped format ──────────────────────────────────────────────────────


class Source(_Model):
    repository: str
    commit: str = Field(pattern=f"^{_COMMIT.pattern}$")
    read: list[str]


class SimcSource(Source):
    """`[source]`: simc-forever, and the game data build of the read commit."""

    data_build: str = Field(pattern=f"^{_BUILD.pattern}$")


class Profile(_Model):
    spec: str = Field(pattern=f"^{_TOKEN.pattern}$")


class Modifiers(_Model):
    content_tuning: int = Field(ge=1, le=1_000_000)
    drop_level: int = Field(ge=1, le=1_000_000)

    @model_validator(mode="after")
    def _distinct(self) -> Modifiers:
        if self.content_tuning == self.drop_level:
            raise ValueError("content_tuning and drop_level name the same modifier type")
        return self


class SimcFormat(_Model):
    """The shipped file: where it was read and the game data build there,
    the `spec=` written, the drop-level and content-tuning modifier types,
    and simc's class, race and slot option names by game id and client slot
    number."""

    source: SimcSource
    addon: Source
    profile: Profile
    modifiers: Modifiers
    classes: dict[int, str]
    races: dict[int, str]
    slots: dict[int, str]

    @model_validator(mode="after")
    def _tokens(self) -> SimcFormat:
        for where in ("classes", "races", "slots"):
            for name in getattr(self, where).values():
                if not _TOKEN.fullmatch(name):
                    raise ValueError(f"[{where}] name {name!r} is not a simc option word")
        if len(set(self.classes.values())) != len(self.classes):
            raise ValueError("two classes share a name")
        if len(set(self.slots.values())) != len(self.slots):
            raise ValueError("two slots share a name")
        named = [*self.classes.values(), *self.slots.values(), *_PLAIN_OPTIONS]
        if len(set(named)) != len(named):
            raise ValueError("a class, a slot and an option share a name")
        return self

    def options(self) -> frozenset[str]:
        """Every option name a profile wowlab writes may hold."""
        return frozenset({*self.classes.values(), *self.slots.values(), *_PLAIN_OPTIONS})


def _ids(table: object, where: str) -> dict[int, object]:
    if not isinstance(table, dict):
        raise FormatError(f"[{where}] must be a table")
    out: dict[int, object] = {}
    for key, value in table.items():
        if not isinstance(key, str) or not _ID.fullmatch(key):
            raise FormatError(f"[{where}] key {key!r} is not an id")
        out[int(key)] = value
    return out


def parse_format(text: str) -> SimcFormat:
    """The format file from TOML text. Raises `FormatError`."""
    if len(text) > _SIZE_LIMIT:
        raise FormatError(f"larger than {_SIZE_LIMIT} characters")
    try:
        data: dict[str, Any] = tomllib.loads(text)
        for where in ("classes", "races", "slots"):
            data[where] = _ids(data.get(where), where)
        return SimcFormat.model_validate(data)
    except FormatError:
        raise
    except (tomllib.TOMLDecodeError, ValidationError, ValueError, TypeError, RecursionError) as exc:
        raise FormatError(f"{type(exc).__name__}: {exc}"[:500]) from exc


@functools.cache
def load_format() -> SimcFormat:
    """The shipped `simc_format.toml`. Raises `FormatError` naming it."""
    where = resources.files("wowlab_core").joinpath(FORMAT_FILE)
    try:
        data = where.read_bytes()
        if len(data) > _SIZE_LIMIT:
            raise FormatError(f"larger than {_SIZE_LIMIT} bytes")
        return parse_format(data.decode("utf-8"))
    except (OSError, UnicodeDecodeError, FormatError) as exc:
        raise FormatError(f"{where}: {exc}") from exc


# ─── the result ──────────────────────────────────────────────────────────────


class LeftOut(_Model):
    """One thing the record holds that the profile does not carry, and why."""

    what: str
    why: str


class SimcTalent(_Model):
    """One talent written: its node, the trait entry id simc reads, its rank."""

    node: int
    entry: int
    rank: int


class SimcTalents(_Model):
    """The talents written, where they were read (`loadout_string`, the
    record's export string through the loadout decoder; `record`, the
    record's nodes), or why there are none; and the talents left out."""

    talents: list[SimcTalent]
    talents_from: Literal["loadout_string", "record"] | None
    absent: str | None
    # Why the export string was not used, when the record's nodes were.
    loadout_unused: str | None
    left_out: list[LeftOut]


class SimcProfile(_Model):
    """The profile: `text` to paste or save (no final line break), what the
    record holds that it leaves out, the name written, the record's build,
    and where the format was read."""

    text: str
    name: str
    talents_from: Literal["loadout_string", "record"] | None
    left_out: list[LeftOut]
    record_build: str | None
    # simc-forever's game data build at the read commit (`[source] data_build`).
    data_build: str
    source_repository: str
    source_commit: str
    note: str


# The note, in player words; the CLI, `--json` and the page say exactly this.
# Which classes simc-forever models how far is said in the docs only.
_NOTE = (
    "This is a profile for simc-forever, the SimulationCraft for WoW Forever: paste it into "
    "SimulationCraft, or save it as a .simc file and run simc on it. When its source was read "
    "(commit {commit}), simc-forever published no ready-made program, so you build it yourself "
    "from its source, and some of its class models are early and simulate few spells or none, "
    "so a result may be far from the game. wowlab has not run this profile through simc, runs "
    "nothing itself, fetches nothing and sends nothing."
)
_NOTE_BUILD = (
    "This character was saved by game build {record}; simc-forever's data at the read commit "
    "is {data}; items or talents of another build or game version may not load."
)
_NOTE_NO_BUILD = (
    "The record names no game build wowlab can read; simc-forever's data at the read commit "
    "is {data}; items or talents of another build or game version may not load."
)


# ─── escaping (ADR-0048 decision 4) ──────────────────────────────────────────


def safe_name(name: str | None) -> str | None:
    """`name` when it is 1 to 64 letters (no space, quote, `=`, `$`, digit,
    control or line-separator character), else None."""
    if not isinstance(name, str) or not 0 < len(name) <= _NAME_MAX:
        return None
    return name if all(ch.isalpha() for ch in name) else None


def _unsafe_char(ch: str) -> bool:
    category = unicodedata.category(ch)
    return category.startswith("C") or category in ("Zl", "Zp")


def check_profile(text: str, fmt: SimcFormat | None = None) -> None:
    """Refuse (`ProfileTextError`) a profile with a control or line-separator
    character anywhere (only `\\n` between lines), or a line that is not
    blank, a `#` comment, or `<option>=<value>` where the option is one
    wowlab writes (`SimcFormat.options`) and the value is a quoted name of
    1 to 64 letters on the class line, `[A-Za-z0-9_,=:/.-]+` on any other:
    an allowlist, so no space, `$`, quote or unknown option passes."""
    fmt = fmt if fmt is not None else load_format()
    allowed = fmt.options()
    classes = frozenset(fmt.classes.values())
    for number, line in enumerate(text.split("\n"), start=1):
        bad = next((ch for ch in line if _unsafe_char(ch)), None)
        if bad is not None:
            raise ProfileTextError(
                f"line {number} holds the character U+{ord(bad):04X}; nothing was written"
            )
        if not line or line.startswith("#"):
            continue
        if line.startswith("="):
            raise ProfileTextError(f"line {number} starts with '='; nothing was written")
        option, equals, value = line.partition("=")
        if not equals or option not in allowed:
            raise ProfileTextError(
                f"line {number} is not an option wowlab writes; nothing was written"
            )
        shape = _QUOTED_NAME if option in classes else _PLAIN_VALUE
        if not shape.fullmatch(value):
            raise ProfileTextError(
                f"line {number} holds a value wowlab does not write; nothing was written"
            )


# ─── the class ───────────────────────────────────────────────────────────────


def class_token(identity: labaddon.CharIdentity, fmt: SimcFormat) -> str:
    """simc's class option for the record's class id, else its
    `class_file`. Raises `SimcProfileError` when neither names a simc class."""
    if identity.class_id is not None:
        name = fmt.classes.get(identity.class_id)
        if name is not None:
            return name
        raise SimcProfileError(f"class id {identity.class_id} is not one of simc's classes")
    file = (identity.class_file or "").lower()
    if file in fmt.classes.values():
        return file
    reason = identity.class_id_absent or "the record holds no class"
    raise SimcProfileError(f"simc needs the class, and the record has none: {reason}")


# ─── the talents ─────────────────────────────────────────────────────────────


def _class_tree(
    record: labaddon.CharDB,
) -> tuple[labaddon.ClassTalents | None, list[labaddon.TraitTree], str | None]:
    talents = record.talents
    section = talents.class_ if talents is not None else None
    if section is None:
        return None, [], f"the class talent record is {labaddon.NOT_IN_FILE}"
    if isinstance(section, labaddon.AbsentSection):
        return None, [], f"the class talent record is absent ({section.absent})"
    config = section.config
    if isinstance(config, labaddon.AbsentConfig):
        return section, [], f"the class talent config is absent ({config.absent})"
    return section, list(config.trees), None


def _legacy_ranked(record: labaddon.CharDB) -> int:
    talents = record.talents
    legacy = talents.legacy if talents is not None else None
    if not isinstance(legacy, labaddon.LegacyTalents):
        return 0
    count = 0
    for config in legacy.configs:
        if not isinstance(config, labaddon.LegacyConfig):
            continue
        for tree in config.trees:
            for node in tree.nodes:
                rank = (
                    node.ranks_purchased if node.ranks_purchased is not None else node.current_rank
                )
                count += 1 if rank is not None and rank > 0 else 0
    return count


def _from_loadout(export: str, tree: labaddon.TraitTree) -> tuple[list[SimcTalent], list[LeftOut]]:
    """Raises `talentstring.LoadoutStringError`."""
    loadout = talentstring.decode(export)
    out: list[SimcTalent] = []
    left_out: list[LeftOut] = []
    for applied in talentstring.apply(loadout, talentstring.nodes_from_record(tree)):
        if applied.granted or applied.rank <= 0:
            continue  # simc adds the talents the game grants by itself
        if applied.entry is None:
            what = f"talent node {applied.node} (rank {applied.rank})"
            left_out.append(LeftOut(what=what, why="the string does not say which of its entries"))
            continue
        out.append(SimcTalent(node=applied.node, entry=applied.entry, rank=applied.rank))
    return out, left_out


def _from_record(trees: Sequence[labaddon.TraitTree]) -> tuple[list[SimcTalent], list[LeftOut]]:
    out: list[SimcTalent] = []
    left_out: list[LeftOut] = []
    for tree in trees:
        for node in sorted(tree.nodes, key=lambda n: n.id):
            rank = node.ranks_purchased if node.ranks_purchased is not None else node.current_rank
            if rank is None or rank <= 0:
                continue
            if node.active_entry is None:
                what = f"talent node {node.id} (rank {rank})"
                left_out.append(LeftOut(what=what, why="the record names no active entry"))
                continue
            out.append(SimcTalent(node=node.id, entry=node.active_entry, rank=rank))
    return out, left_out


def talents_of(record: labaddon.CharDB) -> SimcTalents:
    """The class talents to write, from the record's export string through
    the loadout decoder, else from its nodes; or why there are none."""
    section, trees, absent = _class_tree(record)
    left_out: list[LeftOut] = []
    legacy = _legacy_ranked(record)
    if legacy:
        left_out.append(
            LeftOut(
                what=f"{legacy} legacy talent{'s' if legacy != 1 else ''}",
                why="no simc-forever option for legacy talents was found",
            )
        )
    if absent is not None:
        return SimcTalents(
            talents=[], talents_from=None, absent=absent, loadout_unused=None, left_out=left_out
        )
    export = section.export if section is not None else None
    unused: str | None
    if not export:
        unused = "the record holds no export string"
    elif len(trees) != 1:
        unused = f"the class talent config holds {len(trees)} trees, and the string is for one"
    else:
        try:
            talents, more = _from_loadout(export, trees[0])
        except talentstring.LoadoutStringError as exc:
            unused = f"the export string cannot be read ({exc})"
        else:
            return SimcTalents(
                talents=talents,
                talents_from="loadout_string",
                absent=None,
                loadout_unused=None,
                left_out=[*left_out, *more],
            )
    talents, more = _from_record(trees)
    return SimcTalents(
        talents=talents,
        talents_from="record",
        absent=None,
        loadout_unused=unused,
        left_out=[*left_out, *more],
    )


# ─── the gear ────────────────────────────────────────────────────────────────


def _slot_words(s: gear.GearSlot) -> str:
    return f"slot {s.slot} {s.slot_name}" if s.slot_name else f"slot {s.slot}"


def _gem_fields(raw_link: str) -> list[int]:
    """The link's four gem fields by position, as the SimC addon writes
    `gem_id=`: a field that is not a positive whole number is 0, and
    trailing zeros are trimmed."""
    fields = itemlink.parse(raw_link).fields
    gems = [int(fields[i]) if i < len(fields) and _GEM.fullmatch(fields[i]) else 0 for i in _GEMS]
    while gems and gems[-1] == 0:
        gems.pop()
    return gems


def _item_lines(slots: Sequence[gear.GearSlot], fmt: SimcFormat) -> tuple[list[str], list[LeftOut]]:
    lines: list[str] = []
    left_out: list[LeftOut] = []
    written_modifiers = {
        fmt.modifiers.drop_level: "drop_level",
        fmt.modifiers.content_tuning: "content_tuning",
    }
    for s in sorted(slots, key=lambda s: s.slot):
        what = f"{_slot_words(s)}: {s.name}"
        option = fmt.slots.get(s.slot)
        if option is None:
            left_out.append(LeftOut(what=what, why="simc has no such slot"))
            continue
        if s.item_id is None or s.item_id <= 0:
            left_out.append(LeftOut(what=what, why="its link holds no item id"))
            continue
        parts = [f"id={s.item_id}"]
        if s.enchant_id:
            parts.append(f"enchant_id={s.enchant_id}")
        gems = _gem_fields(s.raw_link)
        if gems:
            parts.append("gem_id=" + "/".join(str(g) for g in gems))
        if s.bonus_ids:
            parts.append("bonus_id=" + "/".join(str(b) for b in s.bonus_ids))
        seen: set[str] = set()
        for m in s.upgrade.modifiers:
            key = written_modifiers.get(m.type) if m.type is not None else None
            if key is None or m.value is None or m.value <= 0:
                why = f"its link modifier {m.raw[0]}:{m.raw[1]}: not written"
                left_out.append(LeftOut(what=what, why=why))
            elif key in seen:
                why = f"its link modifier {m.raw[0]}:{m.raw[1]}: a second {key}, not written"
                left_out.append(LeftOut(what=what, why=why))
            else:
                seen.add(key)
                parts.append(f"{key}={m.value}")
        if s.suffix_id:
            why = f"its link's suffix field ({s.suffix_id}): a random suffix is its bonus id"
            left_out.append(LeftOut(what=what, why=why))
        lines.append(f"{option}=," + ",".join(parts))
    return lines, left_out


# ─── the profile ─────────────────────────────────────────────────────────────


def build(
    identity: labaddon.CharIdentity,
    slots: Sequence[gear.GearSlot],
    *,
    name: str | None,
    level: int | None,
    talents: SimcTalents,
    record_build: str | None = None,
    gear_absent: str | None = None,
    fmt: SimcFormat | None = None,
) -> SimcProfile:
    """The profile for a character: `identity`, `slots` and `level` as
    `char gear` reads them, `name` the record's character name, `talents`
    from `talents_of`, `record_build` the build the record was saved by,
    and `gear_absent` the reason when the record has no gear section.
    Raises `SimcProfileError` when the record names no class simc has, and
    `ProfileTextError` if `check_profile` refuses the text."""
    fmt = fmt if fmt is not None else load_format()
    klass = class_token(identity, fmt)
    left_out: list[LeftOut] = []
    written = safe_name(name)
    if written is None:
        why = (
            "the record holds none"
            if not name
            else "it holds a character other than a letter, which the profile does not carry"
        )
        left_out.append(LeftOut(what="name", why=why))
        written = UNNAMED
    lines = ["# SimulationCraft profile for simc-forever, written by wowlab"]
    if record_build is not None and _BUILD.fullmatch(record_build):
        lines.append(f"# WoW {record_build}")
    lines.append(f'{klass}="{written}"')
    if level is not None and level > 0:
        lines.append(f"level={level}")
    else:
        left_out.append(LeftOut(what="level", why="the record holds no level"))
    if identity.race_id is None:
        left_out.append(LeftOut(what="race", why=identity.race_id_absent or "not in the record"))
    elif identity.race_id not in fmt.races:
        why = f"race id {identity.race_id} is not one of simc's races"
        left_out.append(LeftOut(what="race", why=why))
    else:
        lines.append(f"race={fmt.races[identity.race_id]}")
    lines.append(f"spec={fmt.profile.spec}")
    if talents.talents:
        written_talents = "/".join(f"{t.entry}:{t.rank}" for t in talents.talents)
        lines.append(f"class_talents={written_talents}")
    elif talents.absent is not None:
        left_out.append(LeftOut(what="talents", why=talents.absent))
    left_out.extend(talents.left_out)
    items, gear_left_out = _item_lines(slots, fmt)
    if gear_absent is not None:
        left_out.append(LeftOut(what="gear", why=gear_absent))
    elif items:
        lines.append("")
        lines.extend(items)
    left_out.extend(gear_left_out)
    text = "\n".join(lines)
    check_profile(text, fmt)
    note = _NOTE.format(commit=fmt.source.commit[:7])
    caveat = build_caveat(record_build, fmt)
    if caveat is not None:
        note = f"{note} {caveat}"
    return SimcProfile(
        text=text,
        name=written,
        talents_from=talents.talents_from,
        left_out=left_out,
        record_build=record_build,
        data_build=fmt.source.data_build,
        source_repository=fmt.source.repository,
        source_commit=fmt.source.commit,
        note=note,
    )


def build_caveat(record_build: str | None, fmt: SimcFormat | None = None) -> str | None:
    """The sentence saying the record's game build is not the one
    simc-forever's data was at the read commit, or None when they agree."""
    fmt = fmt if fmt is not None else load_format()
    data = fmt.source.data_build
    if record_build == data:
        return None
    if record_build is None or not _BUILD.fullmatch(record_build):
        return _NOTE_NO_BUILD.format(data=data)
    return _NOTE_BUILD.format(record=record_build, data=data)
