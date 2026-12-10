"""`wowlab char show`, `list`, `gear`, `binds` and `macros` (M16-111),
`history` (M17-02) and `twink` (M22-06)."""

import os
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal, NamedTuple

import typer
from pydantic import Field

from wowlab_core import (
    addoninstall,
    bnet,
    charhistory,
    charkept,
    charname,
    dressing,
    gamedata,
    gear,
    hotfix,
    install,
    itemlink,
    keymap,
    labaddon,
    lastbackup,
    layout,
    links,
    linkstore,
    lookup,
    luadata,
    macrocheck,
    macroplace,
    notestore,
    pictures,
    questiedb,
    region,
    simcprofile,
    simexport,
    simlink,
    snapshot,
    talentlink,
    twink,
    wtfconfig,
)
from wowlab_core.cli._cmd_binds import (
    _bindings_in_use,
    _bindings_note,
    _coach_record,
)
from wowlab_core.cli._cmd_cvar import (
    _ACCOUNT_BINDINGS,
    _NO_CHARACTER_BINDINGS,
)
from wowlab_core.cli._cmd_doctor import (
    _REINSTALL,
    _names_line,
    _names_missing,
    _open_gamedata,
    _wowlab_command,
)
from wowlab_core.cli._cmd_macros import (
    _MACRO_FILE_TEXT,
    _MACROS_CHECK_NOTES,
    _MACROS_LIMIT,
    _macro_notes,
)
from wowlab_core.cli._common import (
    _BLOCKED_PLACE,
    _SAVED_AT,
    EXIT_ERROR,
    EXIT_USAGE,
    AccountOpt,
    CharacterOpt,
    CliError,
    FlavorOpt,
    JsonOpt,
    NotesOpt,
    RootOpt,
    _account_words,
    _client_facts,
    _damaged_records,
    _discover,
    _emit,
    _first_name_folder,
    _given_flavor,
    _handled,
    _held_words,
    _hidden_account,
    _home_words,
    _is_lab_file,
    _lab_char_file,
    _listed,
    _local_time,
    _note,
    _open_char,
    _Out,
    _player_copy,
    _plural,
    _region_fields,
    _region_text,
    _safe,
    _say,
    _say_err,
    _say_note,
    _say_notes,
    _say_prose,
    _select_account,
    _select_character,
    _select_flavor,
    _wtf_file,
    char_app,
)
from wowlab_core.errors import WowlabError
from wowlab_core.links import LookLink, NoLink
from wowlab_core.region import Region

# ─── char ────────────────────────────────────────────────────────────────────


_CHAR_NOTES = [
    "WowLab.lua is written at logout, /reload or a clean exit (a crash writes nothing): "
    "this is the character as of that save, not the session in progress.",
    "The addon records no time; the time shown is the file's modification time.",
]


def _time_notes(own_times: Iterable[bool]) -> list[str]:
    """The one decision on the no-time note (M20-17): `_CHAR_NOTES` with it
    when any record shown holds no time of its own, without it when every
    one does (`own_times`: one flag per record shown)."""
    if all(own_times):
        return [_CHAR_NOTES[0]]
    return list(_CHAR_NOTES)


def _own_time(record: labaddon.CharDB) -> bool:
    """Whether a record holds the addon's own write time (schema 5's
    `written_at`)."""
    return isinstance(record, labaddon.CharDBV5) and record.written_at is not None


def _char_notes(record: labaddon.CharDB) -> list[str]:
    """The notes for one record (`_time_notes`)."""
    return _time_notes([_own_time(record)])


class CharShowReport(_Out):
    """`wowlab char show --json`: the character's `WowLabCharDB` as the model
    for its schema reads it (unknown keys kept), and the account `WowLabDB`."""

    flavor_folder: str
    account: str
    character: str  # "<realm folder>/<character folder>"
    chosen_by: Literal["--character", "latest"]
    file: str  # relative to the flavor folder
    mtime_ns: int
    account_file: str | None
    account_record: (
        labaddon.AccountDBV1
        | labaddon.AccountDBV2
        | labaddon.AccountDBV3
        | labaddon.AccountDBV4
        | labaddon.AccountDBV5
        | None
    )
    record: (
        labaddon.CharDBV1
        | labaddon.CharDBV2
        | labaddon.CharDBV3
        | labaddon.CharDBV4
        | labaddon.CharDBV5
    )
    # The race, body type and class (M15-01): the record's `identity`
    # (schema 4), every value absent with a reason for schema 1 to 3.
    identity: labaddon.CharIdentity
    skip_known: list[str]  # section keys in `skip` this reader knows
    skip_ignored: list[str]  # the rest of `skip`, kept in `record` and ignored
    customization_loads_ago: int | None
    unknown_keys: list[str]
    notes: list[str]
    # The installed client's version from .build.info, and whether the client
    # that saved the record is older (M16-06; None when either is unknown).
    installed_version: str | None = None
    older_client: bool | None = None
    # The installed lab-addon against this client, as `doctor` reads it
    # (M16-06): what the text's advice for an older record rests on.
    lab_addon: addoninstall.LabAddonState | None = None


@char_app.command("show", short_help="What the lab-addon recorded for one character.")
@_handled
def char_show(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """What the lab-addon recorded for one character, from its WowLab.lua.
    Without --character, the character whose WowLab.lua was written last.

    \f
    JSON: CharShowReport."""
    _, chosen, lay = _open_char(root, flavor, account)
    acct = _select_account(lay, account)
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    target, how, tie = _lab_char_file(acct, files, character)
    record = _listed(labaddon.read_char, lay, target.path)
    account_files = [f for f in files if f.scope == "account"]
    account_file = account_files[0] if account_files else None
    account_record = (
        _listed(labaddon.read_account, lay, account_file.path) if account_file else None
    )
    known, ignored = labaddon.skip_known(record)
    report = CharShowReport(
        flavor_folder=chosen.folder,
        account=acct.folder,
        character=f"{target.realm_folder}/{target.character_folder}",
        chosen_by=how,
        file=target.path,
        mtime_ns=target.mtime_ns,
        account_file=account_file.path if account_file else None,
        account_record=account_record,
        record=record,
        identity=labaddon.identity_of(record),
        skip_known=known,
        skip_ignored=ignored,
        customization_loads_ago=labaddon.customization_loads_ago(record),
        unknown_keys=labaddon.unknown_keys(record),
        notes=_char_notes(record),
        installed_version=chosen.version,
        older_client=labaddon.older_client(labaddon.client_build(record), chosen.version),
        lab_addon=addoninstall.lab_addon_state(chosen),
    )
    if json_out:
        _emit(report)
        return
    _say(f"Character: {report.character} in account {acct.folder}{_picked_words(how, tie)}")
    _say(f"File: {target.path}")
    _say(f"Written: {_local_time(target.mtime_ns)} (the file's modification time)")
    if report.older_client:
        _say_prose(
            _older_record_line(chosen.version, report.lab_addon), hang="  ", keep=[_REINSTALL]
        )
    # describe() renders its own words with `_player_copy` before a value
    # read from the record goes in; the line then prints as it is.
    for line in labaddon.describe(record, render=_player_copy):
        _say(line)
    _say()
    if account_record is None:
        _say(f"Account {labaddon.ACCOUNT_VARIABLE}: no account {labaddon.ADDON_NAME}.lua")
    else:
        for line in labaddon.describe_account(account_record):
            _say(line)
    for note in report.notes:
        _say_note(note)


def _older_record_line(installed: str | None, state: addoninstall.LabAddonState | None) -> str:
    """`char show`'s line for a record an older client saved (M16-06): how
    to save a fresh one, and first, when the installed lab-addon is out of
    date for this client or not installed, that it may not load (its state
    as `doctor` reads it)."""
    head = f"This record was saved by an older client than the installed {installed}"
    fresh = (
        "with the lab-addon enabled for this character, log in on it, then log out or "
        "/reload, to save a fresh one."
    )
    status = state.status if state is not None else None
    if status == "stale":
        return (
            f"{head}, and the installed lab-addon is out of date for this client, so the game "
            f"may not load it (`wowlab doctor` says why). Close the game, run `{_REINSTALL}`, "
            f"then, {fresh}"
        )
    if status == "not_installed":
        return (
            f"{head}, and the lab-addon is not installed. Close the game, run `{_REINSTALL}`, "
            f"then, {fresh}"
        )
    return f"{head}: {fresh}"


def _picked_words(how: Literal["--character", "latest"], tie: str) -> str:
    """How `char show` and `looks import-char` say which file they took."""
    if how != "latest":
        return ""
    return (
        " (the WowLab.lua with the newest modification time; a wowlab restore also sets it"
        f"{tie}; choose another with --character)"
    )


class CharListFlavor(_Out):
    """One flavor `char list` listed (M16-114): its folder, its version
    from .build.info (None when no row names it) and how many character
    folders it holds, `<Realm>/<First>/` folders left out."""

    folder: str
    version: str | None
    characters: int
    # With --account (M16-116): True, the account folder was found in this
    # flavor and read; False, this flavor has no such account folder (it is
    # still listed, with `characters` 0); None, no --account was given, or
    # wowlab could not look where that folder would be (see `not_looked_at`).
    account_found: bool | None = None


class CharListReport(_Out):
    """`wowlab char list --json`: every character folder in the flavor (or
    in `--account`), as `labaddon.survey(every_folder=True)` gives them: one
    with a `WowLab.lua` with its record and summary or the reason it could
    not be read, one without with `place` `no_lab_file` (M16-35), and
    every place where character folders can be that wowlab could not look
    inside. With `--brief` every `record` is None and the rest is the same:
    a record runs to tens of KB, and the UI's picker needs none. The command
    exits 1 when any character has an `error` or `not_looked_at` is not
    empty."""

    # The flavor folder listed; None when every flavor of an install with
    # several is listed (no --flavor, no $WOWLAB_FLAVOR; M16-114): each row
    # then names its own `flavor`, as it does with one.
    flavor_folder: str | None
    # Each flavor listed, in discovery order, with its version and how many
    # character folders it holds (M16-114); with --account, a flavor without
    # that account too, marked `account_found: false` (M16-116).
    flavors: list[CharListFlavor] = []  # noqa: RUF012 - a pydantic field (`_Out`)
    # --account as the layout spells the account folder, or as the place wowlab
    # could not look inside spells it; as typed when neither names it (such as
    # an unlistable WTF/Account/); None: every account.
    account: layout.FsText | None
    characters: list[labaddon.CharacterFile]
    not_looked_at: list[labaddon.NotLookedAt]
    notes: list[str]
    # The installed client's version from .build.info, which each row's
    # `older_client` compares with (M16-06).
    installed_version: str | None = None


_CHAR_LIST_NOTES = [
    _CHAR_NOTES[0],
    # M20-17: a schema-5 record holds its own time, so the list no longer
    # says the addon records none.
    "The time shown is the file's modification time: the client's last save, unless "
    "something wrote the file since (a wowlab snap restore, undo or sv merge, or a copy); "
    "wowlab char show also prints the time a current lab-addon recorded.",
    "One row per folder: a renamed or transferred character (and a deleted one "
    "[verify]) keeps its old folder and last save here.",
]


_INSTALL_ADVICE = (
    "install the lab-addon with `wowlab addon install lab`, log in on the character, then log "
    "out or /reload"
)
# The one note `char list` adds when a row shows a folder's counts.
_BARE_NOTE = (
    "Counts are what each file held at the client's last exit; with settings sync on, the "
    "server may replace these files at login."
)
# How a `<Realm>/<First>/` folder with a digits-shape twin reads (the shapes
# decide it, never the flavor; the contents claim is the file map's).
_FIRST_NAME_FOLDER = (
    "a <Realm>/<First> folder: on Forever it holds only AddOns.txt [verify], and the "
    "lab-addon writes nothing here"
)


def _shows_counts(facts: labaddon.FolderFacts) -> bool:
    """Whether a folder's row shows its counts: always for a character
    folder, and for a `<Realm>/<First>/` folder when it holds anything
    counted."""
    nothing = (f"no {labaddon.CONFIG_FILE_NAME}", f"no {labaddon.MACROS_FILE_NAME}", 0)
    held = (facts.cvars_absent, facts.macros_absent, facts.saved_variables)
    return not facts.first_name_folder or held != nothing


def _bare_words(facts: labaddon.FolderFacts) -> str:
    """What a folder without a `WowLab.lua` holds, for its `char list` row:
    wowlab's own words in player words (`_player_copy`), the twin folders'
    names (read from the install) put in as they are."""
    cvars = facts.cvars_absent if facts.cvars is None else _plural(facts.cvars, "CVar")
    macros = facts.macros_absent if facts.macros is None else _plural(facts.macros, "macro")
    counts = _player_copy(
        f"{cvars}, {macros}, {_plural(facts.saved_variables, 'SavedVariables file')}"
    )
    if not facts.first_name_folder:
        words = counts
    else:
        words = _player_copy(_FIRST_NAME_FOLDER)
        if _shows_counts(facts):
            words += f"; it holds {counts}"
    if facts.twins:
        words += "; same first name as " + ", ".join(facts.twins)
    return words


def _row_words(e: labaddon.CharacterFile, installed: str | None = None) -> str:
    if e.no_lab_record is not None:
        return _bare_words(e.no_lab_record)
    if e.summary is not None:
        if e.older_client:
            # The summary names the saving client; this says it is the older one (M16-06).
            return f"{e.summary}; older than the installed client {installed}"
        return e.summary
    if e.place in _BLOCKED_PLACE:
        return f"not read: could not look inside {_BLOCKED_PLACE[e.place]} ({e.error})"
    if e.same_as is not None:  # skipped on purpose: the same bytes, read on another row
        return f"{e.error}"
    return f"not read: {e.error}"


def _unseen_words(n: int) -> str:
    return (
        f"wowlab could not look inside {_plural(n, 'place')} where character folders can be "
        f"(named on stderr); any character folder inside {'it' if n == 1 else 'them'} is not "
        "listed"
    )


# ─── links out: a character's profiles and guild (M21-04) ────────────────────


class CharProfileLinks(_Out):
    """A character's links out (M21-04), each an address the player's
    browser opens only when they click it; nothing is fetched. `profiles`:
    the Blizzard armory and the Journey Companion, then Raider.IO only when
    the character's ruleset is known (from its saved Blizzard profile);
    each a `Link` (`url`) or a `NoLink` (`why`, in the player's words). The
    ForeverTwinking page is never built: it is the address the player saved
    (`saved_links` of `char gear`). `guild` is the guild the lab-addon
    recorded (`GetGuildInfo`), or None with `guild_absent` saying why;
    `guild_link` its armory page, or None when there is no guild."""

    profiles: list[links.Link | links.NoLink]
    guild: str | None
    guild_absent: str | None
    guild_link: links.Link | links.NoLink | None


_NO_GUILD_FIELD = (
    "this record does not hold the guild; log in and out on this character with a current "
    "lab-addon (wowlab addon install lab updates it)"
)


def _guild_of(record: labaddon.CharDB | None) -> tuple[str | None, str]:
    """The guild the record holds, or None and why."""
    if not isinstance(record, labaddon.CharDBV5):
        return None, _NO_GUILD_FIELD
    section = record.identity
    if not isinstance(section, labaddon.IdentityV5):
        return None, "the record's identity section is not there"
    if section.guild is not None:
        return section.guild, ""
    if section.guild_absent in labaddon.NO_GUILD_REASONS:
        return None, "no guild, or the guild was not loaded yet when the game saved"
    return None, section.guild_absent or section.guild_set_aside or "not recorded"


def _saved_ruleset(
    first: str, second: str | None, region_found: str | None, version: str | None
) -> str | None:
    """The ruleset slug (`normal`, `pvp`, `roleplay`, `roleplay-pvp`) of
    this character's saved Blizzard profile (M22-11), the key Raider.IO's
    link takes; read from wowlab's data folder only, never asked of
    Blizzard. None when no profile was fetched, it holds no slug, or it
    cannot be read."""
    if region_found is None or second is None:
        return None
    try:
        game = bnet.game_for_version(version)
        if game is None:
            return None
        saved, _ = bnet.load_profile(
            game.label, bnet.check_region(region_found), bnet.Name(first, second)
        )
    except (bnet.BnetError, OSError, ValueError):
        return None
    if saved is None or saved.character is None:
        return None
    return saved.character.ruleset_slug


def _profile_links(
    first: str,
    second: str | None,
    region_found: str | None,
    *,
    version: str | None,
    record: labaddon.CharDB | None,
) -> CharProfileLinks:
    """The links out of one character: its first and second name, its
    region, the client's version (it picks the sites' pages) and its record
    (the guild). Never raises: a link that cannot be made is a `NoLink`
    saying why."""
    ruleset = _saved_ruleset(first, second, region_found, version)
    made = links.profiles(first, second, region_found, version=version, ruleset=ruleset)
    shown = [m for m in made if ruleset is not None or m.link != "raiderio"]
    guild, absent = _guild_of(record)
    return CharProfileLinks(
        profiles=shown,
        guild=guild,
        guild_absent=None if guild is not None else absent,
        guild_link=(
            links.armory_guild(guild, region_found, version=version) if guild is not None else None
        ),
    )


def _profile_link_lines(made: CharProfileLinks) -> list[str]:
    """The text form: one line per address, then, when no profile has one,
    why not (once)."""
    lines = [f"{m.label}: {m.url}" for m in made.profiles if isinstance(m, links.Link)]
    if not lines:
        whys = list(dict.fromkeys(m.why for m in made.profiles if isinstance(m, links.NoLink)))
        if whys:
            lines.append(f"Profile links: none ({'; '.join(whys)})")
    if isinstance(made.guild_link, links.Link):
        lines.append(f"Guild {made.guild} on the armory: {made.guild_link.url}")
    return lines


# ─── char list --summary: the account hub's table (M17-01) ───────────────────


class CharSummaryProfession(_Out):
    """One profession as the record holds it: its skill line, the name of
    that line in the `SkillLine` table cached for the installed version
    (None when none is cached or it has no such row), and the skill and its
    current cap. `icon` is the line's icon address on Wowhead's icon CDN,
    from `SkillLine.SpellIconFileID` and `ManifestInterfaceData` cached for
    that version (`pictures.skill_line_icons`, M25-07); None when either
    table is not cached or the line has no icon."""

    skill_line: int | None
    name: str | None
    rank: int | None
    max_rank: int | None
    icon: str | None = None


class CharSummaryRow(_Out):
    """One character folder in `char list --summary --json` (M17-01), as the
    UI's Account tab draws it. `state` is `recorded` (the folder's
    `WowLab.lua` was read), `no_lab_record` (the folder holds none: `advice`
    and `fix_command` say what puts one there) or `not_read` (`error` says
    why). For a recorded row each value is either set or its `<value>_absent`
    says why the record leaves it out; for the other states every value and
    every reason is None. Names come only from game tables already cached
    for the flavor's installed version (`version`); nothing is fetched."""

    flavor: layout.FsText | None
    version: str | None  # the flavor's installed version, which the names are read for
    account: layout.FsText
    realm_folder: layout.FsText
    label: layout.FsText  # the character folder's name
    shape: Literal["realm_name", "numeric_folder"]
    # Links out (M21-02): the character's names and region. `folder_name`
    # is the folder form, `<First>-<Second>` (the folder as on disk, as
    # `label`); `game_name` the in-game form, `<First> <Second>`, as addon
    # data spells it. `first_name` and `second_name` are the two names, the
    # folder split at its first hyphen; a folder of the retail shape
    # (`<Realm>/<Name>/`) is the first name alone, `second_name` None.
    # `region` is the flavor's `portal` setting in its Config.wtf as the
    # client last wrote it (`us`, `eu`, `kr`, `tw` or `cn`); when it is
    # None, `region_absent` says why. For a kept row, the flavor folder's
    # setting now, not the backup's.
    first_name: layout.FsText
    second_name: layout.FsText | None
    folder_name: layout.FsText
    game_name: layout.FsText
    region: Region | None
    region_absent: str | None
    # The character's profile and guild links (M21-04), built from the
    # names, the region and `version`; the guild from the record, when one
    # was read.
    links: CharProfileLinks
    file: layout.FsText
    # The file's modification time: the client's last logout or /reload,
    # unless something wrote the file since. None when no file was read.
    mtime_ns: int | None
    state: Literal["recorded", "no_lab_record", "not_read"]
    error: str | None = None
    advice: str | None = None
    fix_command: str | None = None
    record_schema: int | None = None
    client_build: str | None = None
    older_client: bool | None = None
    level: int | None = None
    level_absent: str | None = None
    class_id: int | None = None
    class_file: str | None = None
    class_name: str | None = None
    class_absent: str | None = None
    race_id: int | None = None
    race_name: str | None = None
    race_absent: str | None = None
    spec_id: int | None = None
    spec_name: str | None = None
    spec_absent: str | None = None
    # `GetAverageItemLevel`'s equipped figure, as recorded in `gear.average`.
    item_level: labaddon.Number | None = None
    item_level_absent: str | None = None
    professions: list[CharSummaryProfession] | None = None
    professions_absent: str | None = None


class CharSummaryBackup(_Out):
    """For one flavor of `char list --summary --json` (M17-04, the Account
    tab's backup line): the client's version as discovery reads it, the
    newest backup of the flavor in wowlab's store (`lastbackup`: one the
    player took, the first run's, or the write gate's before a change; never
    a profile or an imported one), or None for each `snapshot_*` field when
    there is none, and whether the game updated since that backup."""

    flavor: layout.FsText
    version: str | None
    snapshot_id: str | None = None
    created_at: str | None = None  # UTC, ISO 8601, as the manifest records it
    snapshot_version: str | None = None  # the client's version the backup recorded
    game_updated: bool = False


class CharSummaryNames(_Out):
    """For one flavor of `char list --summary --json` that has a recorded
    character (M18-02): the name tables not cached for its version, read
    from the cache only, and the command that downloads them."""

    flavor: layout.FsText
    version: str
    tables: list[str]
    command: str


class CharKeptRow(CharSummaryRow):
    """A character kept only in a backup (M18-06): its lab record is no
    longer in the install (its flavor folder or character folder is gone),
    but a snapshot of this install in wowlab's store holds it. The values
    are those of a `CharSummaryRow` read from the newest copy the store
    holds (`state` is `recorded`, or `not_read` with `error`), `flavor` and
    the folders as the snapshot names them, and `mtime_ns` that copy's save
    time. `version` is the client version the names were read for: the
    snapshot's own (`snapshot_version`) when its name tables are cached,
    else an installed flavor's whose tables are, else the snapshot's.
    `snapshot_id` and `created_at` name the newest snapshot holding that
    copy; `snapshots_holding` counts the snapshots that hold any copy.
    `folder_present` is True for a character whose folder is still in the
    install but holds no lab record (M18-11: `records_in_backups`, and
    `char kept --character` on such a folder), named as the folder is;
    False when the folder is gone. Nothing is restored: `wowlab char kept`
    reads it again."""

    snapshot_id: str
    created_at: str  # UTC, ISO 8601, as the manifest records it
    snapshot_version: str | None
    snapshots_holding: int
    folder_present: bool = False


class CharSummaryReport(_Out):
    """`wowlab char list --summary --json` (M17-01): one row per character
    folder `char list` lists, every flavor of an install with several unless
    --flavor names one, the `<Realm>/<First>/` folders left out (the
    lab-addon never writes there). The flavors, the account and the places
    wowlab could not look inside are `char list --json`'s. The command exits
    1 when a row is `not_read` or `not_looked_at` is not empty."""

    flavor_folder: str | None
    flavors: list[CharListFlavor]
    account: layout.FsText | None
    rows: list[CharSummaryRow]
    not_looked_at: list[labaddon.NotLookedAt]
    notes: list[str]
    # Each listed flavor's backup line (M17-04), in the order of `flavors`;
    # empty, with `backup_error` saying why, when the store cannot be read.
    backups: list[CharSummaryBackup] = Field(default_factory=list)
    backup_error: str | None = None
    # The flavors with a recorded character whose names are not all
    # downloaded (M18-02), in the order of `flavors`; empty when none is.
    names_missing: list[CharSummaryNames] = Field(default_factory=list)
    # The characters kept only in a backup (M18-06), newest save first;
    # empty when there are none or the store cannot be read (`backup_error`).
    # Filtered by --flavor and --account as the rows are.
    kept_in_backups: list[CharKeptRow] = Field(default_factory=list)
    # The character folders of `rows` that hold no lab record (`state`
    # `no_lab_record`) but whose record a snapshot of this install holds
    # (M18-11): the newest copy, as a kept row named as the folder is.
    # Empty when there are none or the store cannot be read. Nothing is
    # restored: `wowlab char kept --character` reads it.
    records_in_backups: list[CharKeptRow] = Field(default_factory=list)


_FIX_COMMAND = "wowlab addon install lab"
_SUMMARY_ADVICE = (
    f"run `{_FIX_COMMAND}`, then log in on this character and log out once (or /reload)"
)
_SUMMARY_NOTES = [
    "Last saved is the file's modification time: the character's last logout or /reload, "
    "unless something wrote the file since (a wowlab snap restore, undo or sv merge, or a copy).",
    _CHAR_NOTES[0],
    "Names of classes, races, specs and professions come from game tables wowlab has already "
    "downloaded for the installed version (wowlab names fetch); otherwise the ids are shown.",
    "Item level is the client's equipped average as recorded.",
    _CHAR_LIST_NOTES[2],
]


def _section_absent(section: object) -> str:
    """Why a record holds no such section: the addon's reason, or that the
    file does not hold it."""
    if section is None:
        return labaddon.NOT_IN_FILE
    reason = getattr(section, "absent", None)
    return str(reason) if reason is not None else labaddon.NOT_IN_FILE


def _skill_names(version: str | None, lines: set[int]) -> dict[int, str]:
    """Each skill line's name in the `SkillLine` table cached for `version`."""
    found: dict[int, str] = {}
    if version is None or not lines:
        return found
    try:
        rows = gamedata.cached_rows("SkillLine", version)
        if rows is None:
            return found
        for row in rows:
            raw = row.get("ID") or ""
            if not raw.isdigit() or int(raw) not in lines:
                continue
            name = (row.get("DisplayName_lang") or "").strip()
            if name:
                found[int(raw)] = name
    except (ValueError, OSError, gamedata.GameDataError):
        return {}
    return found


def _skill_icons(version: str | None, lines: set[int]) -> dict[int, str]:
    """Each skill line's icon address from the tables cached for `version`
    (M25-07); empty when they are not cached. Never fetches, never raises."""
    if version is None or not lines:
        return {}
    try:
        found = pictures.skill_line_icons(lines, version)
    except (ValueError, OSError, gamedata.GameDataError):
        return {}
    return found or {}


def _char_name_fields(realm_folder: str, folder: str) -> dict[str, object]:
    """A report's name fields for a character folder (M21-02): the first
    and second name, the folder form and the in-game form."""
    first, second = charname.split_folder(folder, numeric=charname.is_numeric_folder(realm_folder))
    return {
        "first_name": first,
        "second_name": second,
        "folder_name": folder,
        "game_name": charname.game_name(first, second),
    }


def _char_regions(inst: install.Install) -> dict[str, region.RegionReading]:
    """Each installed flavor folder's region, read from its Config.wtf."""
    return {f.folder: region.read(f.path, root=inst.root) for f in inst.flavors}


def _char_region_reading(
    regions: dict[str, region.RegionReading], flavor_folder: str | None
) -> region.RegionReading:
    """The region of a flavor folder: the installed one of that name
    (matched as written, then with case folded), or none, and why."""
    reading = regions.get(flavor_folder or "")
    if reading is None and flavor_folder is not None:
        folded = [r for f, r in regions.items() if f.casefold() == flavor_folder.casefold()]
        reading = folded[0] if len(folded) == 1 else None
    if reading is None:
        reading = region.RegionReading(
            region=None, absent="its flavor folder is not in the game folder"
        )
    return reading


def _char_region_fields(
    regions: dict[str, region.RegionReading], flavor_folder: str | None
) -> dict[str, object]:
    """A row's `region` and `region_absent` for a flavor folder."""
    found, absent = _region_fields(_char_region_reading(regions, flavor_folder))
    return {"region": found, "region_absent": absent}


def _char_links_field(
    realm_folder: str,
    folder: str,
    reading: region.RegionReading,
    *,
    version: str | None,
    record: labaddon.CharDB | None,
) -> dict[str, object]:
    """A row's `links` (M21-04) for a character folder, its flavor's region
    reading, the client's version and its record (None when none was read)."""
    first, second = charname.split_folder(folder, numeric=charname.is_numeric_folder(realm_folder))
    made = _profile_links(first, second, reading.region, version=version, record=record)
    return {"links": made}


def _summary_row(
    e: labaddon.CharacterFile,
    version: str | None,
    regions: dict[str, region.RegionReading],
) -> CharSummaryRow:
    """The hub's row for one `survey` row read with its record."""
    base: dict[str, object] = {
        "flavor": e.flavor,
        "version": version,
        "account": e.account,
        "realm_folder": e.realm_folder,
        "label": e.label,
        "shape": e.shape,
        "file": e.file,
        "mtime_ns": e.mtime_ns,
        **_char_name_fields(e.realm_folder, e.label),
        **_char_region_fields(regions, e.flavor),
        **_char_links_field(
            e.realm_folder,
            e.label,
            _char_region_reading(regions, e.flavor),
            version=version,
            record=e.record if e.no_lab_record is None else None,
        ),
    }
    if e.no_lab_record is not None:
        return CharSummaryRow.model_validate(
            base
            | {
                "state": "no_lab_record",
                "advice": _SUMMARY_ADVICE,
                "fix_command": _FIX_COMMAND,
            }
        )
    record = e.record
    if record is None:
        error = e.error or "the record was not kept"
        if e.place in _BLOCKED_PLACE:
            error = f"could not look inside {_BLOCKED_PLACE[e.place]} ({error})"
        return CharSummaryRow.model_validate(base | {"state": "not_read", "error": error})
    return CharSummaryRow.model_validate(
        base
        | {
            "record_schema": e.record_schema,
            "client_build": e.client_build,
            "older_client": e.older_client,
        }
        | _record_values(record, version)
    )


def _record_values(record: labaddon.CharDB, version: str | None) -> dict[str, object]:
    """A recorded row's values from `record`, named from the tables cached
    for `version` (the hub's rows, and the kept ones, M18-06)."""
    identity = labaddon.identity_of(record)
    spec = gear.spec_of(record)
    names = _char_names(version, spec, identity)
    level = dressing.level_of(record)
    out: dict[str, object] = {
        "state": "recorded",
        "level": level,
        "level_absent": labaddon.level_absent_of(record) if level is None else None,
        "class_id": identity.class_id,
        "class_file": identity.class_file,
        "class_name": names.class_name,
        "class_absent": identity.class_id_absent,
        "race_id": identity.race_id,
        "race_name": names.race,
        "race_absent": identity.race_id_absent,
        "spec_id": spec.id,
        "spec_name": names.spec,
        "spec_absent": None if spec.id is not None else (spec.absent or "not returned"),
    }
    section = record.gear
    if isinstance(section, labaddon.Gear):
        average = gear.average_of(section)
        out["item_level"] = average.equipped
        if average.equipped is None:
            out["item_level_absent"] = average.absent or "not returned"
    else:
        out["item_level_absent"] = _section_absent(section)
    held = record.professions
    if isinstance(held, labaddon.Professions):
        lines = {p.skill_line for p in held.list_ if p.skill_line is not None}
        named = _skill_names(version, lines)
        icons = _skill_icons(version, lines)
        out["professions"] = [
            CharSummaryProfession(
                skill_line=p.skill_line,
                name=named.get(p.skill_line) if p.skill_line is not None else None,
                rank=p.rank,
                max_rank=p.max_rank,
                icon=icons.get(p.skill_line) if p.skill_line is not None else None,
            )
            for p in held.list_
        ]
    else:
        out["professions_absent"] = _section_absent(held)
    return out


def _summary_value(value: object, name: str | None = None) -> str:
    """A hub value in the text form: the name, else the id, else "not
    recorded"."""
    if name:
        return name
    if value is not None:
        return f"id {value}"
    return "not recorded"


def _profession_words(p: CharSummaryProfession) -> str:
    name = p.name or (
        f"skill line {p.skill_line}" if p.skill_line is not None else "skill line not recorded"
    )
    rank = "skill not recorded" if p.rank is None else str(p.rank)
    if p.max_rank is not None:
        rank += f" of {p.max_rank}"
    return f"{name} ({rank})"


def _summary_lines(row: CharSummaryRow) -> list[str]:
    """The text form of one hub row: what it records, then when it was saved."""
    if row.state == "no_lab_record":
        return [f"no lab record: {row.advice}"]
    if row.state == "not_read":
        return [f"not read: {row.error}"]
    level = "not recorded" if row.level is None else str(row.level)
    klass = _summary_value(row.class_id, row.class_name or row.class_file)
    race = _summary_value(row.race_id, row.race_name)
    spec = _summary_value(row.spec_id, row.spec_name)
    ilvl = "not recorded" if row.item_level is None else f"{float(row.item_level):.1f}"
    first = f"level {level}, class {klass}, race {race}, spec {spec}, item level {ilvl}"
    if row.professions is None:
        professions = "professions: not recorded"
    elif not row.professions:
        professions = "professions: none"
    else:
        professions = "professions: " + ", ".join(_profession_words(p) for p in row.professions)
    when = "time unknown" if row.mtime_ns is None else _local_time(row.mtime_ns)
    return [first, professions, f"last logout or /reload: {when}"]


_Listing = tuple[Sequence[snapshot.Manifest], frozenset[str]]


def _store_listing() -> _Listing | str:
    """Every manifest in wowlab's store that loads and the imported ids, or
    why the store cannot be read. Reads the store only."""
    try:
        return lastbackup.store_listing(snapshot.SnapshotStore())
    except (OSError, snapshot.SnapshotError) as exc:
        return f"wowlab could not read its snapshot store: {exc}"


def _summary_backups(
    listing: _Listing | str, root: Path, flavors: Sequence[install.Flavor]
) -> tuple[list[CharSummaryBackup], str | None]:
    """Each flavor's backup line (M17-04): reads wowlab's store only."""
    if isinstance(listing, str):
        return [], listing
    manifests, imported = listing
    lines: list[CharSummaryBackup] = []
    for f in flavors:
        latest = lastbackup.latest_backup(manifests, root, f.folder, imported)
        lines.append(
            CharSummaryBackup(
                flavor=f.folder,
                version=f.version,
                snapshot_id=latest.id if latest is not None else None,
                created_at=latest.created_at if latest is not None else None,
                snapshot_version=latest.flavor_version if latest is not None else None,
                game_updated=lastbackup.game_updated(latest, f.version),
            )
        )
    return lines, None


def _patch_line(version: str | None) -> str | None:
    """A version's first two parts ("1.60" of "1.60.1.69913"), or None."""
    if version is None:
        return None
    parts = version.split(".")
    return ".".join(parts[:2]) if len(parts) >= 2 else None


def _names_version(snapshot_version: str | None, installed: Sequence[str | None]) -> str | None:
    """The version a kept record's names are read for (M18-06): the
    snapshot's own when every name table is cached for it, else an installed
    flavor's that has them all, one on the snapshot's patch line (the same
    first two parts) before any other, else the snapshot's. A race, class,
    spec or skill line id is usually the same between versions [verify]; a
    name read for another version is said so in the text. Reads the cache
    only."""
    line = _patch_line(snapshot_version)
    others = [v for v in installed if v is not None]
    same = [v for v in others if line is not None and _patch_line(v) == line]
    for version in dict.fromkeys([snapshot_version, *same, *others]):
        if version is not None and _names_missing(version) == []:
            return version
    return snapshot_version


def _folded(flavor: str, account: str, realm: str, label: str) -> tuple[str, str, str, str]:
    """A character's four folder names with case folded."""
    return flavor.casefold(), account.casefold(), realm.casefold(), label.casefold()


def _kept_rows(
    listing: _Listing | str,
    root: Path,
    installed: Sequence[str | None],
    *,
    regions: dict[str, region.RegionReading],
    flavor: str | None = None,
    account: str | None = None,
    character: str | None = None,
    folders: Sequence[labaddon.CharacterFile] | None = None,
) -> list[tuple[CharKeptRow, labaddon.CharDB | None, charkept.KeptCopy]]:
    """Each character kept only in a backup of the install at `root`
    (`charkept.find`), with its record read from the store (None when it
    could not be, the row then `not_read`). `flavor`, `account` and
    `character` (`<realm or digits folder>/<character folder>`, or the
    character folder alone) narrow it, matched as typed, then with case
    folded. With `folders` (M18-11), instead each of those character
    folders, which are in the install with no lab record, whose record a
    backup of this install holds: the newest copy, matched with case folded
    and named as the folder is."""
    if isinstance(listing, str):
        return []
    manifests, imported = listing
    store = snapshot.SnapshotStore()
    out: list[tuple[CharKeptRow, labaddon.CharDB | None, charkept.KeptCopy]] = []
    bare: dict[tuple[str, str, str, str], labaddon.CharacterFile] = {}
    for e in folders or []:
        bare.setdefault(_folded(e.flavor or "", e.account, e.realm_folder, e.label), e)
    copies = (
        charkept.find(manifests, root, imported)
        if folders is None
        else charkept.find(manifests, root, imported, present=lambda _: False)
    )
    for copy in copies:
        if folders is not None:
            whose = _folded(
                copy.flavor_folder, copy.account, copy.realm_folder, copy.character_folder
            )
            folder = bare.pop(whose, None)
            if folder is None:
                continue
            copy = copy.model_copy(
                update={
                    "flavor_folder": folder.flavor or copy.flavor_folder,
                    "account": folder.account,
                    "realm_folder": folder.realm_folder,
                    "character_folder": folder.label,
                }
            )
        if flavor is not None and copy.flavor_folder.casefold() != flavor.casefold():
            continue
        if account is not None and copy.account.casefold() != account.casefold():
            continue
        if character is not None:
            whole = f"{copy.realm_folder}/{copy.character_folder}"
            named = whole if "/" in character else copy.character_folder
            if named.casefold() != character.casefold():
                continue
        names_version = _names_version(copy.snapshot_version, installed)
        base: dict[str, object] = {
            "flavor": copy.flavor_folder,
            "version": names_version,
            "account": copy.account,
            "realm_folder": copy.realm_folder,
            "label": copy.character_folder,
            "shape": copy.shape,
            "file": copy.file,
            "mtime_ns": copy.saved_at_ns,
            "snapshot_id": copy.snapshot_id,
            "created_at": copy.created_at,
            "snapshot_version": copy.snapshot_version,
            "snapshots_holding": copy.snapshots_holding,
            "folder_present": folders is not None,
            **_char_name_fields(copy.realm_folder, copy.character_folder),
            **_char_region_fields(regions, copy.flavor_folder),
        }
        record = charkept.read_copy(store, copy)
        base |= _char_links_field(
            copy.realm_folder,
            copy.character_folder,
            _char_region_reading(regions, copy.flavor_folder),
            version=copy.snapshot_version or names_version,
            record=None if isinstance(record, str) else record,
        )
        if isinstance(record, str):
            row = CharKeptRow.model_validate(base | {"state": "not_read", "error": record})
            out.append((row, None, copy))
            continue
        values = base | {
            "record_schema": record.schema_,
            "client_build": labaddon.client_build(record),
        }
        row = CharKeptRow.model_validate(values | _record_values(record, names_version))
        out.append((row, record, copy))
    return out


def _summary_names(
    rows: Sequence[CharSummaryRow], flavors: Sequence[install.Flavor], root: Path | None
) -> list[CharSummaryNames]:
    """Each flavor with a recorded character whose name tables are not all
    cached for its version (M18-02): the cache is read, nothing is fetched."""
    recorded = {r.flavor for r in rows if r.state == "recorded"}
    given = str(root) if root is not None else None
    out: list[CharSummaryNames] = []
    for f in flavors:
        if f.folder not in recorded or f.version is None:
            continue
        missing = _names_missing(f.version)
        if missing:
            out.append(
                CharSummaryNames(
                    flavor=f.folder,
                    version=f.version,
                    tables=missing,
                    command=_wowlab_command(["names", "fetch"], f.folder, False, given),
                )
            )
    return out


def _say_summary(
    report: CharSummaryReport, every: bool, show_notes: bool, typed: str | None = None
) -> None:
    """`char list --summary`'s text: each flavor's characters, account by
    account, three lines each. `typed` is --account as given: a flavor that
    has no such account folder is headed so, as the plain list heads it."""
    if not report.rows:
        where = f"account {report.account}" if report.account is not None else "any account"
        if every:
            where += " of any flavor"
        if report.not_looked_at:
            text = (
                f"No character folder was found in {where}, but "
                f"{_unseen_words(len(report.not_looked_at))}."
            )
        else:
            text = f"No character folder was found in {where} ({_INSTALL_ADVICE})."
        _say(_player_copy(text, keep=[report.account]))
    for flavor in report.flavors:
        rows = [r for r in report.rows if r.flavor == flavor.folder]
        if every:
            heading = f"Flavor {flavor.folder}"
            if flavor.version:
                heading += f" ({flavor.version})"
            if flavor.account_found is False:
                heading += f": no account {typed if typed is not None else report.account}"
            elif not rows:
                heading += _player_copy(": no character folder")
            _say(heading)
        if rows:
            # The flavor's region (M21-02): one line, known or not.
            _say(_region_text(rows[0].region, rows[0].region_absent))
        for account in dict.fromkeys(r.account for r in rows):
            mine = [r for r in rows if r.account == account]
            _say(f"Account {account}: " + _plural(len(mine), "character folder"))
            for row in mine:
                _say(f"  {row.realm_folder}/{row.label}")
                for line in _summary_lines(row):
                    _say_prose(line, indent="    ", hang="      ")
    if report.rows and report.not_looked_at:
        _say(f"{_unseen_words(len(report.not_looked_at))}.")
    _say_kept(report.kept_in_backups)
    if report.names_missing:
        tables = list(dict.fromkeys(t for n in report.names_missing for t in n.tables))
        command = report.names_missing[0].command
        _say_prose(f"Names: {_names_line(tables, command)}", hang="  ", keep=[command])
    _say_notes(report.notes, show_notes)


@char_app.command(
    "list", short_help="Every character folder, and its lab-addon record if it has one."
)
@_handled
def char_list(
    account: Annotated[
        str | None,
        typer.Option("--account", help="Only this account folder under WTF/Account/."),
    ] = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    brief: Annotated[
        bool,
        typer.Option(
            "--brief",
            help="With --json, leave out each character's saved record: the folders, "
            "time, summary and any error stay. Text output is the same either way.",
        ),
    ] = False,
    summary: Annotated[
        bool,
        typer.Option(
            "--summary",
            help="One entry per character: level, class, race, spec, item level, "
            "professions and when it was last saved, or what to do when it has no lab "
            "record.",
        ),
    ] = False,
    notes_out: Annotated[
        bool,
        typer.Option(
            "--notes",
            help="With --summary, also print the standing notes; without it, one line "
            "after the answer counts them. The plain list always prints its notes.",
        ),
    ] = False,
) -> None:
    """Every character folder, in every account unless --account names one.
    With several flavors and no --flavor, every flavor's, under its name.
    For a folder with a WowLab.lua: when the file was last written, and its
    schema, the client that saved it and the spec, or why it could not be
    read. For one without: "no lab record", and how many CVars, macros and
    SavedVariables files its other files hold. With --summary, what each
    character's record says instead (Characters in wowlab ui shows the
    same); --notes then prints the standing notes. A file or
    place wowlab could not read or look inside is named on stderr and the
    command then exits 1; the others are still listed.

    \f
    JSON: CharListReport; with --summary, CharSummaryReport."""
    inst, _ = _discover(root)
    every = _given_flavor(flavor) is None and len(inst.flavors) > 1
    chosen_ones = list(inst.flavors) if every else [_select_flavor(inst, flavor)]
    entries: list[labaddon.CharacterFile] = []
    unseen: list[labaddon.NotLookedAt] = []
    blocks: list[tuple[install.Flavor, list[labaddon.CharacterFile]]] = []
    acct_folder: str | None = None
    missed: CliError | None = None
    # Each flavor in order, with its rows, or None when it has no such account.
    shown: list[tuple[install.Flavor, list[labaddon.CharacterFile] | None]] = []
    # The flavors whose --account folder wowlab could not look for (M16-116).
    unsure: set[str] = set()
    for chosen in chosen_ones:
        try:
            folder, mine, hidden, looked = _char_list_flavor(
                inst, chosen, account, root, summary or (json_out and not brief)
            )
        except CliError as exc:
            # With every flavor listed, a flavor without that account is
            # passed over; the error stands when none has it.
            if not every or exc.code != EXIT_USAGE:
                raise
            missed = missed or exc
            shown.append((chosen, None))
            continue
        acct_folder = folder if acct_folder is None else acct_folder
        if not looked:
            unsure.add(chosen.folder)
        mine = [e.model_copy(update={"flavor": chosen.folder}) for e in mine]
        hidden = [n.model_copy(update={"flavor": chosen.folder}) for n in hidden]
        entries += mine
        unseen += hidden
        blocks.append((chosen, mine))
        shown.append((chosen, mine))
    if missed is not None and not blocks:
        raise missed
    # Rows of character folders, apart from the `<Realm>/<First>/` folders.
    folders = [e for e in entries if not _first_name_folder(e)]
    bare_rows = [e for e in folders if e.no_lab_record is not None]
    counted = any(e.no_lab_record is not None and _shows_counts(e.no_lab_record) for e in entries)
    notes = _CHAR_LIST_NOTES + ([_BARE_NOTE] if counted else [])
    one = None if every else chosen_ones[0]
    report = CharListReport(
        flavor_folder=one.folder if one is not None else None,
        flavors=[
            CharListFlavor(
                folder=f.folder,
                version=f.version,
                characters=sum(1 for e in mine or [] if not _first_name_folder(e)),
                account_found=(None if account is None or f.folder in unsure else mine is not None),
            )
            for f, mine in shown
        ],
        account=acct_folder,
        characters=entries,
        not_looked_at=unseen,
        notes=notes,
        installed_version=one.version if one is not None else None,
    )
    if summary:
        versions = {f.folder: f.version for f, _ in shown}
        regions = _char_regions(inst)
        hub = CharSummaryReport(
            flavor_folder=report.flavor_folder,
            flavors=report.flavors,
            account=report.account,
            rows=[
                _summary_row(e, versions.get(e.flavor or ""), regions)
                for e in entries
                if not _first_name_folder(e)
            ],
            not_looked_at=unseen,
            notes=_SUMMARY_NOTES,
        )
        listing = _store_listing()
        backups, backup_error = _summary_backups(listing, inst.root, [f for f, _ in shown])
        kept = _kept_rows(
            listing,
            inst.root,
            [f.version for f in inst.flavors],
            regions=regions,
            flavor=_given_flavor(flavor),
            account=account if acct_folder is None else acct_folder,
        )
        held = _kept_rows(
            listing,
            inst.root,
            [f.version for f in inst.flavors],
            regions=regions,
            folders=bare_rows,
        )
        hub = hub.model_copy(
            update={
                "backups": backups,
                "backup_error": backup_error,
                "names_missing": _summary_names(hub.rows, [f for f, _ in shown], root),
                "kept_in_backups": [row for row, _, _ in kept],
                "records_in_backups": [row for row, _, _ in held],
            }
        )
        if json_out:
            _emit(hub)
        else:
            _say_summary(hub, every, notes_out, account)
    elif json_out:
        _emit(report)
    elif not entries:
        where = f"account {acct_folder}" if acct_folder is not None else "any account"
        if every:
            where += " of any flavor"
        if unseen:
            text = f"No character folder was found in {where}, but {_unseen_words(len(unseen))}."
        else:
            text = f"No character folder was found in {where} ({_INSTALL_ADVICE})."
        _say(_player_copy(text, keep=[acct_folder]))
    else:
        names = {e.character: _safe(e.character) for e in entries}
        width = max(len(name) for name in names.values())
        for chosen, rows in shown:
            if every:
                # Each flavor's rows under its folder's name and version (M16-114).
                heading = f"Flavor {chosen.folder}"
                if chosen.version:
                    heading += f" ({chosen.version})"
                if rows is None:
                    heading += f": no account {account}"
                elif not rows:
                    heading += _player_copy(": no character folder")
                _say(heading)
            _char_list_rows(rows or [], names, width, chosen.version)
        # No install advice while a place went unseen: it may hold the files.
        if bare_rows and len(bare_rows) == len(folders) and not unseen:
            _say_note(
                f"No character folder here has a {labaddon.LAB_FILE_NAME} ({_INSTALL_ADVICE})."
            )
        if unseen:
            _say(f"{_unseen_words(len(unseen))}.")
        for note in notes:
            _say_note(note)
    for e in entries:
        if e.error is None:
            continue
        file = f"{e.flavor}/{e.file}" if every and e.flavor else e.file
        if e.place in _BLOCKED_PLACE:
            _note(
                "wowlab: could not look inside {} ({}): {}",
                file,
                _BLOCKED_PLACE[e.place],
                e.error,
            )
        elif e.same_as is not None:
            _note("wowlab: {} is {}", file, e.error)
        else:
            _note("wowlab: could not read {}: {}", file, e.error)
    for place in unseen:
        path = f"{place.flavor}/{place.path}" if every and place.flavor else place.path
        _note("wowlab: could not look inside {}: {}", path, place.reason)
    if unseen or any(e.error is not None for e in entries):
        raise typer.Exit(EXIT_ERROR)


def _char_list_flavor(
    inst: install.Install,
    chosen: install.Flavor,
    account: str | None,
    root: Path | None,
    keep_records: bool,
) -> tuple[str | None, list[labaddon.CharacterFile], list[labaddon.NotLookedAt], bool]:
    """One flavor's part of `char list`: the account folder as named, the
    rows, the places not looked inside, and False when the --account folder
    was not found but could be in one of those places (M16-116)."""
    lay = layout.Layout.for_flavor(chosen, inst.root)
    acct_folder: str | None = None
    hidden: list[labaddon.NotLookedAt] | None = None
    if account is not None:
        try:
            acct_folder = _select_account(lay, account).folder
        except CliError as exc:
            # No such account folder in the layout's lists: say so only if
            # nothing wowlab could not look inside could be (or hold) it.
            hidden = _hidden_account(lay, account) if exc.code == EXIT_USAGE else []
            if not hidden:
                raise
            acct_folder = next((n.account for n in hidden if n.account), account)
    if hidden is not None:
        return acct_folder, [], hidden, False
    # A refused row's `char show` advice repeats --root only when it was
    # given: otherwise $WOWLAB_WOW_ROOT or discovery finds the install
    # again, and no absolute path lands in text that gets pasted.
    found = labaddon.survey(
        lay,
        account=acct_folder,
        keep_records=keep_records,
        root=None if root is None else str(root),
        every_folder=True,
        installed_version=chosen.version,
    )
    return acct_folder, found.characters, found.not_looked_at, True


def _char_list_rows(
    entries: Sequence[labaddon.CharacterFile],
    names: dict[str, str],
    width: int,
    installed: str | None,
) -> None:
    """`char list`'s text rows for one flavor, account by account."""
    for folder in dict.fromkeys(e.account for e in entries):
        mine = [e for e in entries if e.account == folder]
        twins = sum(1 for e in mine if _first_name_folder(e))
        blocked = sum(1 for e in mine if e.place in _BLOCKED_PLACE)
        bare = sum(1 for e in mine if e.no_lab_record is not None) - twins
        total = len(mine) - twins
        heading = (
            f": {_plural(total, 'character folder')}: "
            f"{total - blocked - bare} with a {labaddon.LAB_FILE_NAME}"
        )
        if bare:
            heading += f", {bare} without"
        if blocked:
            heading += f", {blocked} that wowlab could not look inside"
        if twins:
            heading += f"; and {_plural(twins, '<Realm>/<First> folder')}"
        # The account folder's name is the install's; the rest is wowlab's.
        _say(f"Account {folder}" + _player_copy(heading))
        for e in mine:
            if e.no_lab_record is not None:
                when = "no lab record"
            elif e.mtime_ns is None:
                when = "time unknown"
            else:
                when = f"written {_local_time(e.mtime_ns)}"
            row = _row_words(e, installed)
            _say(f"  {names[e.character]:<{width}}  {when}  {row}")


class CharNames(_Out):
    """The spec, race and class names `char gear --json` gives beside their
    ids (M16-31): each the `Name_lang` (or, for a body type of 1, the
    non-empty female form) of the row with that id in the game-data table
    already cached for `build`, the installed client's version. A name is
    None when the install has no version, no such table is cached, the
    table has no row for the id or cannot be read, or the record holds no
    id; the page then shows the id. Nothing is fetched: `wowlab db2 fetch`
    fills the cache."""

    build: str | None
    spec: str | None
    race: str | None
    class_name: str | None


class CharLinkRow(_Out):
    """One address the player pasted for a character (M21-03, `char link
    set`): the character it belongs to (flavor folder, account folder,
    `<realm or digits folder>/<character folder>`), the site's key and name,
    the kind (`profile`, `build`, `report`), the words the page shows, the
    address, and when it was saved (UTC)."""

    flavor_folder: str
    account: str
    character: str
    site: str
    site_name: str
    kind: str
    label: str
    url: str
    saved_at: str


def _link_row(key: linkstore.CharacterKey, link: linkstore.StoredLink) -> CharLinkRow:
    """A saved address as a row, named as `link_sites.toml` names its site
    and kind."""
    sites = links.load_link_sites()
    site = sites.sites.get(link.site)
    shape = next(
        (p for p in sites.pasted.values() if p.site == link.site and p.kind == link.kind), None
    )
    return CharLinkRow(
        flavor_folder=key.flavor,
        account=key.account,
        character=key.character,
        site=link.site,
        site_name=site.name if site is not None else link.site,
        kind=link.kind,
        label=shape.label if shape is not None else link.kind,
        url=link.url,
        saved_at=link.saved_at,
    )


def _saved_links(key: linkstore.CharacterKey) -> tuple[list[CharLinkRow], str | None]:
    """The addresses saved for one character, and why none could be read
    (None when the file was read or there is none). Never raises."""
    try:
        stored = linkstore.read()
        return [_link_row(key, s) for s in linkstore.links_for(stored.shown, key)], None
    except (linkstore.LinkStoreError, links.LinkSitesError) as exc:
        return [], f"Your saved addresses could not be read: {exc}"


# ─── today (M25-15) ──────────────────────────────────────────────────────────


# Syndicator's file and the character's names in it, as the Live view's
# session recap reads them (M20-09); the Today strip's bags too.
def _live_syndicator(lay: layout.Layout, account: str) -> layout.SavedVariablesFile | None:
    for f in lay.saved_variables("account"):
        if (
            f.account == account
            and not f.backup
            and f.addon is not None
            and f.addon.casefold() == "syndicator"
        ):
            return f
    return None


def _live_names(target: layout.SavedVariablesFile) -> list[str]:
    """How Syndicator may name the character: the folder name; `First
    Second` for a `First-Second` folder (the in-game form); and
    `Name-Realm` under a realm-name folder (a digits-only folder names no
    realm)."""
    folder = target.character_folder or ""
    realm = target.realm_folder or ""
    numeric = charname.is_numeric_folder(realm)
    out = [folder]
    first, second = charname.split_folder(folder, numeric=numeric)
    if second is not None:
        out.append(charname.game_name(first, second))
    elif "-" in folder:
        out.append(folder.replace("-", " ", 1))
    if realm and not numeric:
        out.append(f"{folder}-{realm}")
    return out


# Bags are nearly full with this many free slots or fewer: a tenth of the
# slots, and never fewer than two.
_BAGS_NEARLY_FULL_MIN = 2
_BAGS_NEARLY_FULL_SHARE = 10
# The game's item class and subclass of a general bag, as its `Item` table
# numbers them (`ItemClass` 1, Container; subclass 0, Bag). Game data, the
# same in every flavor; any other container (a herb, mining, leatherworking
# or soul bag, a quiver) holds only some items, so its space is not counted
# as general space.
_CONTAINER_CLASS = 1
_GENERAL_BAG_SUBCLASS = 0
# Nothing the game or an addon writes holds rested XP on the installs read
# so far (the lab-addon does not record it; 2026-12-07).
_RESTED_ABSENT = "no file wowlab reads records rested XP"


class CharTodayProfession(_Out):
    """One profession as the lab-addon recorded it at the save
    (`professions` in WowLab.lua, the client's `GetProfessions` and
    `GetProfessionInfo` as of that logout or /reload): the skill line, its
    name from the `SkillLine` table cached for the installed version (None
    when none is cached), the skill (`rank`) and the cap of the rank the
    character has trained (`max_rank`); `to_cap` is the difference (0 at
    the cap; None when the record lacks either number). Nothing here knows
    the next rank's cap or where to train it."""

    skill_line: int | None
    name: str | None
    rank: int | None
    max_rank: int | None
    to_cap: int | None


class CharTodayBags(_Out):
    """The character's bag space as the Syndicator addon last saved it (its
    SavedVariables, written at logout or /reload; its layout read from one
    capture, not yet confirmed): `slots` and `free` count every bag,
    profession bags included. `general_slots` and `general_free` count the
    backpack and the bags the `Item` table already cached for the installed
    version calls general bags (class Container, subclass Bag); None when
    that table is not cached or does not hold a bag in use (nothing is
    downloaded for this). `nearly_full` is judged on the general bags when
    they are known (`general_only`), else on every bag: `free` at most a
    tenth of `slots`, and at most 2 whatever the bags. `file` is the
    Syndicator file read, relative to the flavor folder."""

    slots: int
    free: int
    general_slots: int | None
    general_free: int | None
    general_only: bool
    nearly_full: bool
    file: str


class CharNoteText(_Out):
    """The note the player keeps for the character (`char note set`), from
    wowlab's own notes file, and when it was saved (UTC, ISO 8601)."""

    text: str
    saved_at: str


class CharTodayBackup(_Out):
    """What "Save a copy of this character" runs: `profile save NAME
    --subtree SUBTREE`, the character's folder (relative to the flavor
    folder), with NAME `name_stem` and the time of the click. `files` and
    `folders` are what that folder held when it was listed (`files`, the
    regular files directly in it; `folders`, its sub-folders, the
    character's addon data in `SavedVariables`): the copy holds them, less
    the lab-addon's own record, which no profile holds. Nothing outside the
    folder is in it: not the account's shared settings, bindings and
    macros, not other characters, not the addons' code, not the game."""

    subtree: str
    name_stem: str
    files: list[str]
    folders: list[str]


class CharToday(_Out):
    """The strip under the character's banner (M25-15): what the files said
    at the last logout or /reload, `saved_ns` (the character's WowLab.lua
    modification time, which the game sets when it saves). Rested XP only
    where a file records it (none does yet: `rested_absent` says so); the
    bags as Syndicator last saved them, or why there are none; each
    profession's skill against its trained cap, or why the record holds
    none; the player's own note for the character, or None (`note_absent`
    says why the notes could not be read, when so); and the copy the page's
    button saves."""

    saved_ns: int
    rested_absent: str
    bags: CharTodayBags | None
    bags_absent: str | None
    professions: list[CharTodayProfession] | None
    professions_absent: str | None
    note: CharNoteText | None
    note_absent: str | None
    backup: CharTodayBackup | None


def _bags_nearly_full(slots: int, free: int) -> bool:
    return free <= max(_BAGS_NEARLY_FULL_MIN, slots // _BAGS_NEARLY_FULL_SHARE)


def _bag_kinds(version: str | None) -> Callable[[int], bool | None] | None:
    """Whether an item is a general bag, from the `Item` table already
    cached for `version` (never downloaded here); None when it is not
    cached or cannot be read. An item the table lacks: None (cannot tell)."""
    if version is None:
        return None
    try:
        rows = gamedata.cached_rows("Item", version)
        if rows is None:
            return None
        kinds: dict[int, bool] = {}
        for row in rows:
            raw, klass, sub = row.get("ID") or "", row.get("ClassID"), row.get("SubclassID")
            if (
                raw.isdigit()
                and klass is not None
                and klass.isdigit()
                and int(klass) == _CONTAINER_CLASS
            ):
                kinds[int(raw)] = (
                    sub is not None and sub.isdigit() and (int(sub) == _GENERAL_BAG_SUBCLASS)
                )
    except (ValueError, OSError, gamedata.GameDataError):
        return None
    return kinds.get


def _today_bags(
    lay: layout.Layout, account: str, target: layout.SavedVariablesFile, version: str | None
) -> tuple[CharTodayBags | None, str | None]:
    syn = _live_syndicator(lay, account)
    if syn is None:
        return None, "the Syndicator addon saves no bags in this account"
    try:
        data = _listed(snapshot.read_regular_file, lay, syn.path, limit=luadata.MAX_FILE_BYTES)
    except (WowlabError, luadata.LuaDataError, OSError) as exc:
        return None, f"Syndicator's file could not be read: {exc}"
    # Imported here: `live` brings the crew book's reader, which no command
    # but the crew's and the Live view's loads at start (test_cli_crew).
    from wowlab_core import live

    space = live.syndicator_bags(data, _live_names(target), _bag_kinds(version))
    if isinstance(space, str):
        return None, space
    general = space.general_slots is not None and space.general_free is not None
    slots = space.general_slots if general and space.general_slots is not None else space.slots
    free = space.general_free if general and space.general_free is not None else space.free
    return (
        CharTodayBags(
            slots=space.slots,
            free=space.free,
            general_slots=space.general_slots,
            general_free=space.general_free,
            general_only=general,
            nearly_full=_bags_nearly_full(slots, free),
            file=syn.path,
        ),
        None,
    )


def _today_professions(
    record: labaddon.CharDB, version: str | None
) -> tuple[list[CharTodayProfession] | None, str | None]:
    held = record.professions
    if not isinstance(held, labaddon.Professions):
        return None, _section_absent(held)
    lines = {p.skill_line for p in held.list_ if p.skill_line is not None}
    named = _skill_names(version, lines)
    out = []
    for p in held.list_:
        to_cap = None
        if p.rank is not None and p.max_rank is not None and p.max_rank >= p.rank:
            to_cap = p.max_rank - p.rank
        out.append(
            CharTodayProfession(
                skill_line=p.skill_line,
                name=named.get(p.skill_line) if p.skill_line is not None else None,
                rank=p.rank,
                max_rank=p.max_rank,
                to_cap=to_cap,
            )
        )
    return out, None


def _backup_stem(folder: str) -> str:
    """A profile name's start from a character folder: accented letters
    folded to their base letter (`Ü` to `U`), then letters, digits, `.`,
    `_` and `-` only, starting with a letter or digit, 40 at most;
    "character" when nothing is left."""
    folded = unicodedata.normalize("NFKD", folder).encode("ascii", "ignore").decode("ascii")
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", folded).lstrip("._-")[:40].rstrip("._-")
    return stem or "character"


def _today_backup(
    acct: layout.Account, target: layout.SavedVariablesFile
) -> CharTodayBackup | None:
    for realm in acct.realms:
        for char in realm.characters:
            if char.realm_folder == target.realm_folder and char.folder == target.character_folder:
                return CharTodayBackup(
                    subtree=char.path,
                    name_stem=_backup_stem(char.folder),
                    files=list(char.files),
                    folders=list(char.folders),
                )
    return None


def _today_note(key: linkstore.CharacterKey) -> tuple[CharNoteText | None, str | None]:
    try:
        stored = notestore.read()
    except notestore.NoteStoreError as exc:
        return None, f"Your notes could not be read: {exc}"
    note = notestore.note_for(stored.file, key)
    if note is None:
        return None, None
    return CharNoteText(text=note.text, saved_at=note.saved_at), None


def _char_today(
    lay: layout.Layout,
    chosen: install.Flavor,
    acct: layout.Account,
    target: layout.SavedVariablesFile,
    record: labaddon.CharDB,
    character: str,
) -> CharToday:
    bags, bags_absent = _today_bags(lay, acct.folder, target, chosen.version)
    professions, professions_absent = _today_professions(record, chosen.version)
    note, note_absent = _today_note(
        linkstore.CharacterKey(flavor=chosen.folder, account=acct.folder, character=character)
    )
    return CharToday(
        saved_ns=target.mtime_ns,
        rested_absent=_RESTED_ABSENT,
        bags=bags,
        bags_absent=bags_absent,
        professions=professions,
        professions_absent=professions_absent,
        note=note,
        note_absent=note_absent,
        backup=_today_backup(acct, target),
    )


def _profession_name(p: CharTodayProfession) -> str:
    if p.name:
        return p.name
    return f"skill line {p.skill_line}" if p.skill_line is not None else "a profession"


def _bags_words(bags: CharTodayBags) -> str:
    if bags.general_only and bags.general_slots is not None and bags.general_free is not None:
        words = (
            f"{bags.general_free} of {bags.general_slots} slots free in general bags "
            f"({bags.free} of {bags.slots} with profession bags)"
        )
    else:
        words = f"{bags.free} of {bags.slots} slots free, all bags, profession bags included"
    return ("nearly full, " if bags.nearly_full else "") + words


def _today_lines(today: CharToday) -> list[str]:
    """`char gear`'s lines for the strip: a heading with the save's time,
    then rested XP, the bags and each profession, each said absent with
    why when it is, and the note's first line."""
    out = [f"As of your last logout or /reload ({_local_time(today.saved_ns)}):"]
    out.append(f"  Rested XP: not recorded ({today.rested_absent})")
    if today.bags is not None:
        out.append(f"  Bags: {_bags_words(today.bags)} (as Syndicator last saved them)")
    else:
        out.append(f"  Bags: not recorded ({today.bags_absent or 'not returned'})")
    if today.professions is None:
        out.append(f"  Professions: not recorded ({today.professions_absent or 'not returned'})")
    elif not today.professions:
        out.append("  Professions: none")
    for p in today.professions or []:
        name = _profession_name(p)
        if p.to_cap is None or p.rank is None or p.max_rank is None:
            out.append(f"  {name}: skill or cap not recorded")
        elif p.to_cap == 0:
            out.append(f"  {name}: {p.rank}, at this rank's cap of {p.max_rank}")
        else:
            out.append(f"  {name}: {p.rank}, {p.to_cap} to this rank's cap of {p.max_rank}")
    if today.note is not None:
        first = today.note.text.split("\n", 1)[0]
        more = " (wowlab char note show shows all of it)" if "\n" in today.note.text else ""
        out.append(f"Note: {first}{more}")
    return out


class CharItemLink(_Out):
    """One filled slot's item page on Wowhead (M21-04): the slot number as
    `slots` gives it, and a `Link` (`url`) or a `NoLink` (`why`)."""

    slot: int
    link: links.Link | links.NoLink


class CharItemIcon(_Out):
    """One filled slot's item icon (M22-10): the slot number as `slots`
    gives it and the icon's address on Wowhead's icon CDN, read from the
    game tables for this game version (`pictures.item_icons`)."""

    slot: int
    url: str


class CharGearReport(_Out):
    """`wowlab char gear --json`: one character's equipped gear from the
    lab-addon's `gear` record, slot by slot in the client's slot order, each
    link decoded by `itemlink` with the raw link beside it, the slot names and
    quality words from the slot table (`gear_slots.toml`, a default unless
    the notes say otherwise), and `GetAverageItemLevel` as recorded."""

    character: str  # "<realm folder>/<character folder>"
    file: str  # relative to the flavor folder
    mtime_ns: int
    spec: gear.GearSpec
    # The race, body type and class (M15-01), as `char show --json` gives it.
    identity: labaddon.CharIdentity
    # The character's level as the record holds it (the talent block's
    # `player_level`, read at the save), or None (M16-31).
    level: int | None
    level_absent: str | None  # why there is no level; None when there is one
    names: CharNames
    average: gear.GearAverage
    slots: list[gear.GearSlot]
    empty_slots: list[gear.EmptySlot]
    notes: list[str]
    # Links out (M21-02): the character's names and region, as
    # `char list --summary --json` gives them (`CharSummaryRow`): the first
    # and second name, the folder form (`<First>-<Second>`), the in-game
    # form (`<First> <Second>`), and the flavor's region with why it is
    # None. For `char kept`, the region of the flavor folder of that name
    # in the game folder now, if there is one.
    first_name: layout.FsText
    second_name: layout.FsText | None
    folder_name: layout.FsText
    game_name: layout.FsText
    region: Region | None
    region_absent: str | None
    # The addresses the player pasted for this character (M21-03, `char
    # link set`), each checked again as it is read; empty for a character
    # kept only in a backup.
    saved_links: list[CharLinkRow] = Field(default_factory=list)
    # Each filled slot's item icon (M22-10), for the slots whose item has
    # one in the game tables cached for this game version (never fetched
    # here); `icons_absent` says why there are none, None when they were
    # read. The page loads each picture from the icon CDN itself.
    item_icons: list[CharItemIcon] = Field(default_factory=list)
    icons_absent: str | None = None
    # The Today strip under the banner (M25-15): rested XP where recorded,
    # the bags, each profession against its cap, the player's note and the
    # copy "Save a copy of this character" saves. `char gear` only: None for
    # a character kept only in a backup, and never in `char advise`'s packet.
    today: CharToday | None = None
    # "Open my talents" (M21-07): WoW Forever Builds' talent calculator with
    # the record's class talents, or no link and why, placed with the
    # game's talent tables in wowlab's cache (never fetched here; when they
    # are not cached, `download` names the tables `db2 fetch` downloads).
    talents: talentlink.TalentsLink
    # The character's profile and guild links (M21-04), and each filled
    # slot's Wowhead page by slot number, in the order of `slots` (the item
    # name stays the link's text; nothing is fetched).
    links: CharProfileLinks
    item_links: list[CharItemLink]
    # The character's look on Purist (M21-06, `links.purist_look`): race,
    # body type, class, the barber-shop choices and the equipped item ids in
    # the address's `#` part, with what it leaves out; or why there is none.
    # Annotated with the imported names: inside this class `links` is the
    # field above, not the module.
    purist: LookLink | NoLink
    # The flavor folder read, as the other `char` reports name it; just
    # before `dressing`, which stays last (M16-114).
    flavor_folder: str
    # The outside dressing room's address for this character, or the item ids
    # to paste into one when there is none (M15-02, `dressing.build`).
    dressing: dressing.DressingLink | dressing.DressingItems


_GEAR_NAMES_NOTE = (
    "Item names are each link's bracketed text; nothing is fetched. The link fields past the "
    "item id (enchant, gems, suffix, specialization, bonus ids) are named as community "
    'documentation names them [verify]; "upgrade" (field 10 and the modifier pairs) is the '
    "older documentation's name for those fields, and the upgrade track itself is carried in "
    "bonus ids."
)
_GEAR_LEVEL_NOTE = (
    "Item levels and the averages are the client's figures as recorded, never derived from "
    "bonus ids. The averages are GetAverageItemLevel's returns, not the mean of the item "
    "levels listed, and how the client computes them is not known."
)
_GEAR_OVERALL_NOTE = (
    "overall: on Retail, the best items owned, bags included (community documentation, "
    "[verify] on Forever)."
)
# Said by the page as the Spec row's title (M16-31); in the text, behind --notes.
_GEAR_SPEC_NOTE = "Spec is the client's specialization, not the talent points spent."


def _gear_table_note(source: gear.SlotTableSource) -> str:
    if source.source == "default":
        return (
            f"Slot names and quality words: the shipped default {gear.SLOTS_FILE}, community "
            "documentation for Retail, [verify] on Forever; a gear_slots.toml in wowlab's user "
            "config folder replaces any value it sets."
        )
    return (
        f"Slot names and quality words: your {gear.SLOTS_FILE} in wowlab's user config folder, "
        "over the shipped default."
    )


# The cached tables the names are read from, with the column of the female
# form of the name in each (M16-31). Table and column names, not game data.
_NAME_TABLES = {
    "spec": ("ChrSpecialization", "FemaleName_lang"),
    "race": ("ChrRaces", "Name_female_lang"),
    "class_name": ("ChrClasses", "Name_female_lang"),
}


def _cached_name(table: str, female: str, build: str, row_id: int, sex: int | None) -> str | None:
    """The name of row `row_id` in `table` as cached for `build`, or None."""
    try:
        rows = gamedata.cached_rows(table, build)
        if rows is None:
            return None
        for row in rows:
            if row.get("ID") != str(row_id):
                continue
            name = (row.get(female) or "").strip() if sex == 1 else ""
            name = name or (row.get("Name_lang") or "").strip()
            return name or None
    except (ValueError, OSError, gamedata.GameDataError):
        return None
    return None


def _char_names(
    version: str | None, spec: gear.GearSpec, identity: labaddon.CharIdentity
) -> CharNames:
    """Names for the record's ids from the tables cached for `version`."""
    ids = {"spec": spec.id, "race": identity.race_id, "class_name": identity.class_id}
    found: dict[str, str | None] = dict.fromkeys(ids)
    if version is not None:
        for field, row_id in ids.items():
            if row_id is not None:
                table, female = _NAME_TABLES[field]
                found[field] = _cached_name(table, female, version, row_id, identity.sex)
    return CharNames(
        build=version, spec=found["spec"], race=found["race"], class_name=found["class_name"]
    )


def _named(label: str, name: str | None, row_id: int | None, absent: str | None) -> str:
    """One header line as the UI's Character tab draws it (M16-31): the name
    with its id, else the id, else why there is none."""
    if row_id is not None:
        ident = f"{label.lower()} id {row_id}"
        return f"{label}: {name} ({ident})" if name else f"{label}: {ident}"
    return f"{label}: not recorded: {absent or 'not returned'}"


def _header_lines(report: CharGearReport) -> list[str]:
    """Level, class, race and spec, with the page's fallbacks."""
    ident = report.identity
    names = report.names
    level = (
        f"Level: {report.level}"
        if report.level is not None
        else f"Level: not recorded: {report.level_absent or 'not returned'}"
    )
    # One reason said once: a race missing for the class's reason says so.
    race_absent = ident.race_id_absent
    if ident.class_id is None and race_absent is not None and race_absent == ident.class_id_absent:
        race_absent = "as for Class"
    spec = report.spec
    spec_line = _named("Spec", None, spec.id, spec.absent)
    if spec.id is not None:
        index = "index not returned" if spec.index is None else f"index {spec.index}"
        where = f"{index}, from {spec.api}"
        spec_line = (
            f"Spec: {names.spec} (spec id {spec.id}, {where})"
            if names.spec
            else f"Spec: spec id {spec.id} ({where})"
        )
    return [
        level,
        _named(
            "Class", names.class_name or ident.class_file, ident.class_id, ident.class_id_absent
        ),
        _named("Race", names.race, ident.race_id, race_absent),
        spec_line,
    ]


def _icon_tables_words(version: str) -> str:
    names = [f'"{name}"' for name in pictures.ITEM_ICON_TABLES]
    return (
        "the item icon tables are not downloaded for this game version; the Twink panel of "
        "wowlab ui downloads them, or run wowlab db2 fetch <table> --build "
        f"{version} for each of {', '.join(names[:-1])} and {names[-1]}"
    )


def _item_icons(item_ids: Iterable[int], version: str | None) -> tuple[dict[int, str], str | None]:
    """Each item's icon address from the game tables cached for `version`
    (M22-10), and why there are none (None when they were read). Never
    fetches and never raises."""
    if version is None:
        return {}, "wowlab cannot tell this game folder's version, so it has no item icons"
    try:
        found = pictures.item_icons(item_ids, version)
    except (ValueError, gamedata.GameDataError, OSError) as exc:
        return {}, f"the item icon tables could not be read: {exc}"
    if found is None:
        return {}, _icon_tables_words(version)
    return found, None


def _talents_line(talents: talentlink.TalentsLink) -> str:
    """`char gear`'s line for "Open my talents" (M21-07): the address, or why
    there is none and, when the game's talent tables are missing, which they
    are and how to get them, as `--json` names them (`talents.download`).
    Each table name is in double quotes: it is the game's word, and
    `TraitNode` is also the name of one of wowlab's own models."""
    made = talents.link
    head = f"Talents on {made.site_name}" if made.site_name else "Talents"
    if isinstance(made, links.Link):
        return f"{head}: {made.url}"
    line = f"{head}: no link: {made.why}"
    if talents.download and talents.download_build:
        names = [f'"{name}"' for name in talents.download]
        listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        line += (
            "; the Character tab of wowlab ui downloads them with one click, or run wowlab db2 "
            f"fetch <table> --build {talents.download_build} for each of {listed}"
        )
    return line


def _no_gear(record: labaddon.CharDB, path: str) -> str | None:
    """Why `record` has no gear to show, or None when it has."""
    section = record.gear
    if section is None:
        return f"no gear in {path}: {labaddon.NOT_IN_FILE}"
    if isinstance(section, labaddon.AbsentSection):
        why = section.absent
        if why == labaddon.SWITCHED_OFF:
            why += (
                "; type /wowlab unskip gear in the game on this character, then /reload; the "
                "gear is in the file from the save after that (the next /reload or logout)"
            )
        return f"no gear in {path}: the lab-addon recorded it as absent ({why})"
    return None


def _slot_label(n: int, name: str | None) -> str:
    return f"slot {n:>2} {name if name is not None else '(no name in the slot table)'}"


def _gear_line(s: gear.GearSlot) -> str:
    quality = s.quality if s.quality is not None else f"colour {s.colour} not in the slot table"
    level = "item level not returned" if s.item_level is None else f"item level {s.item_level}"
    item = "no item id" if s.item_id is None else f"item {s.item_id}"
    parts = [f"{s.name}: {quality}, {level}, {item}"]
    if s.enchant_id:
        parts.append(f"enchant {s.enchant_id}")
    if s.gem_ids:
        parts.append("gems " + ", ".join(str(g) for g in s.gem_ids))
    if s.suffix_id:
        parts.append(f"suffix {s.suffix_id}")
    if s.bonus_ids:
        parts.append("bonus ids " + ", ".join(str(b) for b in s.bonus_ids))
    if s.crafter_removed:
        parts.append("crafter GUID removed from the link")
    return "; ".join(parts)


def _num_words(value: labaddon.Number | None) -> str:
    return "not returned" if value is None else str(value)


def _slot_table() -> gear.SlotTableSource:
    try:
        return gear.load_slot_table()
    except gear.SlotTableError as exc:
        raise CliError(f"the slot table cannot be used: {exc}") from exc


def _gear_report(
    record: labaddon.CharDB,
    table: gear.SlotTableSource,
    *,
    flavor_folder: str,
    version: str | None,
    character: str,
    file: str,
    mtime_ns: int,
    notes: list[str],
    folders: tuple[str, str],
    reading: region.RegionReading,
    names_version: str | None = None,
) -> CharGearReport | str:
    """`char gear`'s report for `record`, or why there is none: the record
    has no gear, or holds a link wowlab cannot read. `version` is the
    client's (the dressing room's); the names are read for `names_version`,
    `version` when None. `notes` come first, the gear notes after them."""
    missing = _no_gear(record, file)
    if missing is not None:
        return missing
    section = record.gear
    assert isinstance(section, labaddon.Gear)  # _no_gear said so
    try:
        filled, empty = gear.rows(section, table.table)
    except itemlink.ItemLinkError as exc:  # the record reader admits no such link
        return f"{file}: an item link wowlab cannot read: {exc}"
    identity = labaddon.identity_of(record)
    spec = gear.spec_of(record)
    level = dressing.level_of(record)
    realm_folder, character_folder = folders
    first, second = charname.split_folder(
        character_folder, numeric=charname.is_numeric_folder(realm_folder)
    )
    icons, icons_absent = _item_icons((s.item_id for s in filled if s.item_id is not None), version)
    return CharGearReport(
        flavor_folder=flavor_folder,
        character=character,
        file=file,
        mtime_ns=mtime_ns,
        spec=spec,
        identity=identity,
        level=level,
        level_absent=labaddon.level_absent_of(record) if level is None else None,
        names=_char_names(version if names_version is None else names_version, spec, identity),
        average=gear.average_of(section),
        slots=filled,
        empty_slots=empty,
        notes=[
            *notes,
            _gear_table_note(table),
            _GEAR_NAMES_NOTE,
            _GEAR_LEVEL_NOTE,
            _GEAR_OVERALL_NOTE,
        ],
        first_name=first,
        second_name=second,
        folder_name=character_folder,
        game_name=charname.game_name(first, second),
        region=reading.region,
        region_absent=reading.absent,
        talents=talentlink.talents_link(record, version=version),
        links=_profile_links(first, second, reading.region, version=version, record=record),
        item_links=[
            CharItemLink(slot=s.slot, link=links.wowhead_item(s.item_id, version=version))
            for s in filled
        ],
        purist=_purist_look(
            record, identity, filled, charname.game_name(first, second), version=version
        ),
        item_icons=[
            CharItemIcon(slot=s.slot, url=icons[s.item_id])
            for s in filled
            if s.item_id is not None and s.item_id in icons
        ],
        icons_absent=icons_absent,
        dressing=dressing.build(identity, filled, version=version, level=level),
    )


def _purist_look(
    record: labaddon.CharDB,
    identity: labaddon.CharIdentity,
    filled: Sequence[gear.GearSlot],
    name: str,
    *,
    version: str | None,
) -> links.LookLink | links.NoLink:
    """The character's look on Purist: race, body type and class from the
    identity, the barber-shop choices when the record's barber-shop record
    is of the same race and body type, and the equipped items."""
    left_out: list[str] = []
    choices: list[tuple[int, int]] = []
    try:
        made = labaddon.customization_import(record)
    except labaddon.NoCustomizationError:
        if isinstance(record.customization, labaddon.Customization):
            left_out.append("the face and hair: the barber-shop record cannot be read as a look")
        else:
            left_out.append("the face and hair: the record holds no barber-shop visit")
    else:
        if (made.race_id, made.body_type) != (identity.race_id, identity.sex):
            left_out.append(
                "the face and hair: the last barber-shop visit was of another race or body type"
            )
        else:
            choices = list(made.choices.items())
            if made.without_choice:
                left_out.append(
                    "some face and hair options: the barber-shop record holds no choice for them"
                )
    return links.purist_look(
        name,
        identity.race_id,
        identity.sex,
        identity.class_id,
        choices,
        [(s.slot, s.item_id) for s in filled],
        version=version,
        slot_names={s.slot: s.slot_name for s in filled if s.slot_name},
        left_out=left_out,
    )


class _GearRun(NamedTuple):
    """What `char gear` read and reported, for its text and for `char advise`."""

    report: CharGearReport
    acct: layout.Account
    target: layout.SavedVariablesFile
    how: Literal["--character", "latest"]
    tie: str
    record: labaddon.CharDB
    table: gear.SlotTableSource


def _char_gear_run(
    character: str | None,
    account: str | None,
    root: Path | None,
    flavor: str | None,
    *,
    today: bool = False,
) -> _GearRun:
    """`char gear`'s report and what its text needs: the character's
    WowLab.lua as `char show` chooses it. A record without gear is a
    CliError (exit 1). With `today`, the report's Today strip too."""
    _, chosen, lay = _open_char(root, flavor, account)
    acct = _select_account(lay, account)
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    target, how, tie = _lab_char_file(acct, files, character)
    record = _listed(labaddon.read_char, lay, target.path)
    missing = _no_gear(record, target.path)
    if missing is not None:
        raise CliError(missing)
    table = _slot_table()
    notes = _char_notes(record)
    if how == "latest":
        notes.append(
            "The character is the one whose WowLab.lua has the newest modification time; "
            "choose another with --character."
        )
    report = _gear_report(
        record,
        table,
        flavor_folder=chosen.folder,
        version=chosen.version,
        character=f"{target.realm_folder}/{target.character_folder}",
        file=target.path,
        mtime_ns=target.mtime_ns,
        notes=notes,
        folders=(target.realm_folder or "", target.character_folder or ""),
        reading=region.read(lay.flavor_path, root=lay.install_root),
    )
    if isinstance(report, str):
        raise CliError(report)
    saved, unread = _saved_links(
        linkstore.CharacterKey(
            flavor=chosen.folder, account=acct.folder, character=report.character
        )
    )
    report = report.model_copy(
        update={
            "saved_links": saved,
            "notes": [*report.notes, *([unread] if unread else [])],
            "today": (
                _char_today(lay, chosen, acct, target, record, report.character) if today else None
            ),
        }
    )
    return _GearRun(report, acct, target, how, tie, record, table)


@char_app.command("gear", short_help="One character's equipped gear and item levels.")
@_handled
def char_gear(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """The equipped gear the lab-addon recorded for one character, slot by slot
    in the client's order, with the item levels and averages the client gave.
    Without --character, the character whose WowLab.lua was written last. Names
    are the links' own text; nothing is fetched. Slot names and quality words
    come from a table you can override. A record without gear exits 1. Reads
    only.

    \f
    JSON: CharGearReport."""
    report, acct, target, how, tie, record, table = _char_gear_run(
        character, account, root, flavor, today=True
    )
    section = record.gear
    assert isinstance(section, labaddon.Gear)  # _gear_report said so
    filled = report.slots
    empty = report.empty_slots
    if json_out:
        _emit(report)
        return
    held = [*_account_words(acct), target.path]
    _say_prose(
        f"Character: {report.character} in account {acct.folder}{_picked_words(how, tie)}",
        keep=held,
    )
    _say(f"File: {target.path}")
    _say(f"Written: {_local_time(target.mtime_ns)} ({_SAVED_AT})")
    _say(_region_text(report.region, report.region_absent))
    for line in _profile_link_lines(report.links):
        _say(line)
    for row in report.saved_links:
        _say(f"{row.label}: {row.url}")
    _say(_talents_line(report.talents))
    if report.talents.table_note is not None:
        _note("{}", report.talents.table_note)
    for line in _header_lines(report):
        _say(line)
    if report.today is not None:
        for line in _today_lines(report.today):
            if line.startswith("  "):
                _say_prose(line[2:], indent="  ")
            else:
                _say_prose(line)
    _say(
        f"Gear (slots {section.first_slot} to {section.last_slot} as the client numbers them, "
        f"{len(filled)} filled):"
    )
    by_slot: list[tuple[int, str, str]] = [
        (s.slot, _slot_label(s.slot, s.slot_name), _gear_line(s)) for s in filled
    ]
    by_slot += [(e.slot, _slot_label(e.slot, e.slot_name), "empty") for e in empty]
    width = max((len(label) for _, label, _ in by_slot), default=0)
    for _, label, what in sorted(by_slot, key=lambda row: row[0]):
        _say(f"  {label:<{width}}  {what}")
    average = report.average
    if average.absent is not None:
        _say(f"Averages: absent ({average.absent})")
    else:
        _say(
            f"Averages (GetAverageItemLevel, as the client returns them, not the mean of the "
            f"levels above): equipped {_num_words(average.equipped)}, overall "
            f"{_num_words(average.overall)}, pvp {_num_words(average.pvp)}"
        )
    apis = sorted({s.item_level_api for s in filled if s.item_level_api is not None})
    if apis:
        _say(f"Item levels from {', '.join(apis)}.")
    # No absolute path: the shipped table's place is in --json (M16-16).
    if table.source == "default":
        _say_prose(
            "Slot names and quality words: the shipped default table, community "
            "documentation for Retail, not yet confirmed on Forever"
        )
    else:
        _say_prose(
            f"Slot names and quality words: your {gear.SLOTS_FILE} in wowlab's user config "
            "folder, over the shipped default"
        )
    standing = [
        # The marker stands for an adjective here; said in words (M16-15).
        note.replace("[verify] on Forever", "not yet confirmed on Forever")
        for note in (_GEAR_NAMES_NOTE, _GEAR_LEVEL_NOTE, _GEAR_OVERALL_NOTE, _GEAR_SPEC_NOTE)
    ]
    standing.append(
        f"To use your own slot names or quality words, put the values to change in "
        f"{_home_words(table.user_file)} (create the folder if it is missing); a value there "
        "replaces the shipped one."
    )
    _say_notes([*standing, *_char_notes(record)], notes_out, keep=[_home_words(table.user_file)])


class CharSimExportReport(_Out):
    """`wowlab char sim-export --json` (M21-08): one character as the JSON
    WoWSims' individual sim imports (`simexport.SimExport`: `text` to paste,
    the same object as `export`, and `left_out`, what the record holds that
    the export does not carry, each with why), `path`, the file `--out`
    wrote, or None, and `link`, the same export as WoWSims' share link
    (M22-17)."""

    character: str  # "<realm folder>/<character folder>"
    file: str  # relative to the flavor folder
    mtime_ns: int
    flavor_folder: str
    sim: simexport.SimExport
    path: str | None
    notes: list[str]
    # The same export as WoWSims' share link, to open rather than paste
    # (M22-17, `simlink.SimLink`): the address, or why there is none.
    link: simlink.SimLink
    # The game's hotfix cache over the TraitNodeEntry table the talents were
    # read with (M22-23): what it changed, or why it was not used; None when
    # no table was read.
    hotfix_cache: hotfix.OverlayReport | None = None


def _talent_table(
    builds: Sequence[str | None], lay: layout.Layout | None = None
) -> tuple[dict[int, int] | None, str | None, str, hotfix.OverlayReport | None]:
    """The trait entry definitions from the first of `builds` (the record's,
    then the install's) whose `TraitNodeEntry` table is cached and reads,
    that build, and, when none does, why. With `lay`, the flavor folder's
    hotfix cache is laid over the table when it is of that build (M22-23),
    and the last item is what it did or why not. A build that is not a full
    game version, or whose cached table cannot be read, is passed over for
    the next. Never fetches."""
    tried: list[str] = []
    problems: list[str] = []
    for build in dict.fromkeys(b for b in builds if b):
        try:
            path = gamedata.cached_table_path(simexport.TALENT_TABLE, build)
            rows = gamedata.cached_rows(simexport.TALENT_TABLE, build)
            if path is None or rows is None:
                tried.append(build)
                continue
            if lay is None:
                return simexport.definitions(rows), build, "", None
            overlay = gamedata.flavor_hotfixes(
                lay.flavor_path,
                lay.install_root,
                build,
                {simexport.TALENT_TABLE: path}.get,
                tables=[simexport.TALENT_TABLE],
            )
            table = simexport.definitions(overlay.rows(simexport.TALENT_TABLE, rows))
            return table, build, "", overlay.report()
        except ValueError as exc:  # not a full game version, or a malformed table
            problems.append(f"{build[:64]!r} cannot be used ({exc})")
        except (OSError, gamedata.GameDataError) as exc:
            problems.append(
                f"the cached {simexport.TALENT_TABLE} table of {build} cannot be read ({exc})"
            )
    words: list[str] = []
    if tried:
        fetch = f"wowlab db2 fetch {simexport.TALENT_TABLE} --build {tried[0]}"
        words.append(
            f"the game table {simexport.TALENT_TABLE} is not cached for {' or '.join(tried)}; "
            f"{fetch} downloads it once"
        )
    words.extend(problems)
    if not words:
        return None, None, "neither the record nor the install names a game version", None
    return None, None, "; ".join(words), None


@char_app.command("sim-export", short_help="One character as the JSON WoWSims' Addon Import reads.")
@_handled
def char_sim_export(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    out: Annotated[
        str | None,
        typer.Option(
            "--out",
            metavar="<name>",
            help=f"Write the export to this file name in wowlab's {simexport.EXPORTS_DIR} folder "
            "(under its data folder), replacing an earlier export of that name, instead of "
            "printing it. A plain file name only.",
        ),
    ] = None,
    link: Annotated[
        bool,
        typer.Option(
            "--link",
            help="Print the WoWSims address that opens this character's gear and talents, as "
            "far as the export has them, in the sim, instead of the text to paste.",
        ),
    ] = False,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """One character as the JSON WoWSims (wowsims/forever) reads in its Addon
    Import: class, race, level, talents, and each slot's item id, enchant
    and random suffix, from what the lab-addon recorded. Without --character,
    the character whose WowLab.lua was written last. Printed on its own on
    stdout, to paste or redirect; what the record holds that the export
    leaves out is listed on stderr. With --link, the WoWSims address that
    opens this character's gear and talents, as far as the export has them,
    in the sim is printed instead; the browser opens it only when you do. The talents need the game table
    TraitNodeEntry in wowlab's cache (wowlab db2 fetch TraitNodeEntry);
    nothing is fetched here and nothing is sent anywhere. Reads only, except
    the file --out writes in wowlab's data folder.

    \f
    JSON: CharSimExportReport."""
    if out is not None and link:
        raise CliError("--link prints the address and --out writes the text; give one", EXIT_USAGE)
    if out is not None:
        try:
            simexport.out_path(out)
        except simexport.OutError as exc:
            raise CliError(str(exc), EXIT_USAGE) from exc
    _, chosen, lay = _open_char(root, flavor, account)
    acct = _select_account(lay, account)
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    target, how, tie = _lab_char_file(acct, files, character)
    record = _listed(labaddon.read_char, lay, target.path)
    identity = labaddon.identity_of(record)
    gear_absent = _no_gear(record, target.path)
    slots: list[gear.GearSlot] = []
    if gear_absent is None:
        section = record.gear
        assert isinstance(section, labaddon.Gear)  # _no_gear said so
        try:
            slots, _ = gear.rows(section, _slot_table().table)
        except itemlink.ItemLinkError as exc:  # the record reader admits no such link
            raise CliError(f"{target.path}: an item link wowlab cannot read: {exc}") from exc
    try:
        fmt = simexport.load_format()
        klass = simexport.class_name(identity, fmt)
    except simexport.FormatError as exc:
        raise CliError(f"the shipped {simexport.FORMAT_FILE} cannot be used: {exc}") from exc
    except simexport.SimExportError as exc:
        raise CliError(f"{target.path}: no export: {exc}") from exc
    record_build = labaddon.client_build(record)
    table, table_build, table_absent, hotfixes = _talent_table([record_build, chosen.version], lay)
    talents = simexport.talents_of(
        simexport.purchased(record),
        klass,
        table,
        table_build=table_build,
        table_absent=table_absent,
        record_build=record_build,
        fmt=fmt,
    )
    sim = simexport.build(
        identity,
        slots,
        level=dressing.level_of(record),
        talents=talents,
        gear_absent=gear_absent,
        fmt=fmt,
    )
    opened = simlink.build(sim.export, version=chosen.version, left_out=sim.left_out, fmt=fmt)
    notes = _char_notes(record)
    if how == "latest":
        notes.append(
            "The character is the one whose WowLab.lua has the newest modification time; "
            "choose another with --character."
        )
    notes.append(sim.note)
    notes.append(opened.note)
    if not link:
        notes.append("--link prints the address that opens it in WoWSims instead.")
    path: Path | None = None
    if out is not None:
        try:
            path = simexport.write_export(sim.text, out)
        except simexport.OutError as exc:
            raise CliError(str(exc)) from exc
    report = CharSimExportReport(
        character=f"{target.realm_folder}/{target.character_folder}",
        file=target.path,
        mtime_ns=target.mtime_ns,
        flavor_folder=chosen.folder,
        sim=sim,
        path=None if path is None else str(path),
        notes=notes,
        hotfix_cache=hotfixes,
        link=opened,
    )
    if json_out:
        _emit(report)
        return
    if link:
        if opened.url is None:
            raise CliError(f"no WoWSims link: {opened.why}")
        # The address alone on stdout, so it can be copied or redirected.
        _say(opened.url)
    elif path is None:
        # The export alone on stdout, so it can be redirected to a file.
        _say(sim.text)
    else:
        where = _home_words(str(path))
        _say_prose(f"Written to {where}", keep=[where])
    who = f"{report.character} in account {acct.folder}{_picked_words(how, tie)}"
    _note("Character: {}", who)
    if talents.table_build is not None:
        # Named only when the cache changed a row (domain review of M22-23).
        cached = (
            hotfixes is not None and hotfixes.applied and any(t.differs for t in hotfixes.tables)
        )
        _note(
            "Talents read with the game table {} of {}{}.",
            simexport.TALENT_TABLE,
            talents.table_build,
            ", with your game's hotfix cache's rows over it" if cached else "",
        )
    if hotfixes is not None and not hotfixes.applied and hotfixes.file is not None:
        _note("Your game's hotfix cache was not used: {}.", hotfixes.refused or "")
    if talents.table_note is not None:
        _note("{}", talents.table_note)
    for item in sim.left_out:
        _note("Left out: {}: {}", item.what, item.why)
    if link:
        for item in opened.left_out:
            _note("Not in the link: {}: {}", item.what, item.why)
    # The notes go to stderr too: stdout holds the export alone.
    if notes_out:
        _say_err("Notes:")
        for note in notes:
            _say_err("  - " + _player_copy(note))
    else:
        them = "it" if len(notes) == 1 else "them"
        _say_err(f"{_plural(len(notes), 'note')}: --notes shows {them}")


class CharSimcReport(_Out):
    """`wowlab char simc --json` (M25-36): one character as a
    SimulationCraft profile for simc-forever (`simcprofile.SimcProfile`:
    `text` to paste or save, `left_out`, what the record holds that the
    profile does not carry, each with why, and its note), and `path`, the
    file `--out` wrote, or None. wowlab runs no simc."""

    character: str  # "<realm folder>/<character folder>"
    file: str  # relative to the flavor folder
    mtime_ns: int
    flavor_folder: str
    profile: simcprofile.SimcProfile
    path: str | None
    notes: list[str]


@char_app.command("simc", short_help="One character as a SimulationCraft profile for simc-forever.")
@_handled
def char_simc(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    out: Annotated[
        str | None,
        typer.Option(
            "--out",
            metavar="<name>",
            help=f"Write the profile to this file name in wowlab's {simexport.EXPORTS_DIR} folder "
            "(under its data folder), replacing an earlier file of that name, instead of "
            "printing it. A plain file name only, such as sandgraal.simc.",
        ),
    ] = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """One character as a SimulationCraft profile for simc-forever, the
    SimulationCraft for WoW Forever: class, race, level, class talents, and
    each slot's item id, enchant, gems, bonus ids, drop level and content
    tuning, from what
    the lab-addon recorded. Without --character, the character whose
    WowLab.lua was written last. Printed on its own on stdout, to paste
    into SimulationCraft or redirect to a .simc file; what the record holds
    that the profile leaves out is listed on stderr. wowlab does not run
    simc: when its source was read (commit f5b1346), simc-forever published
    no ready-made program, so you build it yourself. Nothing is fetched and
    nothing is sent anywhere. Reads only, except the file --out writes in
    wowlab's data folder.

    \f
    JSON: CharSimcReport."""
    if out is not None:
        try:
            simexport.out_path(out)
        except simexport.OutError as exc:
            raise CliError(str(exc), EXIT_USAGE) from exc
    _, chosen, lay = _open_char(root, flavor, account)
    acct = _select_account(lay, account)
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    target, how, tie = _lab_char_file(acct, files, character)
    record = _listed(labaddon.read_char, lay, target.path)
    identity = labaddon.identity_of(record)
    gear_absent = _no_gear(record, target.path)
    slots: list[gear.GearSlot] = []
    if gear_absent is None:
        section = record.gear
        assert isinstance(section, labaddon.Gear)  # _no_gear said so
        try:
            slots, _ = gear.rows(section, _slot_table().table)
        except itemlink.ItemLinkError as exc:  # the record reader admits no such link
            raise CliError(f"{target.path}: an item link wowlab cannot read: {exc}") from exc
    own = getattr(record, "identity", None)
    name = getattr(own, "name", None)
    try:
        profile = simcprofile.build(
            identity,
            slots,
            name=name if isinstance(name, str) else None,
            level=dressing.level_of(record),
            talents=simcprofile.talents_of(record),
            record_build=labaddon.client_build(record),
            gear_absent=gear_absent,
        )
    except simcprofile.FormatError as exc:
        raise CliError(f"the shipped {simcprofile.FORMAT_FILE} cannot be used: {exc}") from exc
    except (simcprofile.SimcProfileError, simcprofile.ProfileTextError) as exc:
        raise CliError(f"{target.path}: no profile: {exc}") from exc
    notes = _char_notes(record)
    if how == "latest":
        notes.append(
            "The character is the one whose WowLab.lua has the newest modification time; "
            "choose another with --character."
        )
    notes.append(profile.note)
    path: Path | None = None
    if out is not None:
        try:
            path = simexport.write_export(profile.text, out)
        except simexport.OutError as exc:
            raise CliError(str(exc)) from exc
    report = CharSimcReport(
        character=f"{target.realm_folder}/{target.character_folder}",
        file=target.path,
        mtime_ns=target.mtime_ns,
        flavor_folder=chosen.folder,
        profile=profile,
        path=None if path is None else str(path),
        notes=notes,
    )
    if json_out:
        _emit(report)
        return
    if path is None:
        # The profile alone on stdout, one `_say` per line (check_profile
        # passed it: no line holds a control character), so it can be
        # redirected to a .simc file.
        for line in profile.text.split("\n"):
            _say(line)
    else:
        where = _home_words(str(path))
        _say_prose(f"Written to {where}", keep=[where])
    who = f"{report.character} in account {acct.folder}{_picked_words(how, tie)}"
    _note("Character: {}", who)
    # The one caveat that applies to this result: another game build.
    caveat = simcprofile.build_caveat(profile.record_build)
    if caveat is not None:
        _note("{}", caveat)
    for item in profile.left_out:
        _note("Left out: {}: {}", item.what, item.why)
    # The notes go to stderr too: stdout holds the profile alone.
    if notes_out:
        _say_err("Notes:")
        for note in notes:
            _say_err("  - " + _player_copy(note))
    else:
        them = "it" if len(notes) == 1 else "them"
        _say_err(f"{_plural(len(notes), 'note')}: --notes shows {them}")


class CharTwinkReport(_Out):
    """`wowlab char twink --json` (M22-06): for one character and one
    battleground level bracket, each equipment slot's worn item, the best
    items the character could wear there at the bracket's top level, scored
    with a weight set of `twink.toml`, and the gap between the two; the
    game tables are those of the installed client's version (`tables_build`
    in `twink`)."""

    character: str  # "<realm folder>/<character folder>"
    file: str  # relative to the flavor folder
    mtime_ns: int
    flavor_folder: str
    twink: twink.TwinkPanel
    config_source: Literal["default", "user"]  # "user": your twink.toml over the shipped one
    downloaded: list[str]  # the game tables this run downloaded (once per game version)
    # Why the items have no icons (M22-10): the item icon tables could not be
    # downloaded or read; None when they were read.
    icons_absent: str | None = None


_TWINK_FROM = {
    "asked": "",
    "level": " (the first bracket at or above the character's level)",
    "first": " (the record has no level)",
    "last": " (the character is above every bracket)",
}


def _twink_config() -> twink.TwinkConfigSource:
    try:
        return twink.load_config()
    except twink.TwinkConfigError as exc:
        raise CliError(f"the twink settings cannot be used: {exc}") from exc


def _twink_tables(
    version: str | None, lay: layout.Layout
) -> tuple[twink.TwinkTables, list[str], hotfix.OverlayReport]:
    """The game tables of the installed client's version, downloaded once
    for that version when they are not cached yet, with the game's hotfix
    cache laid over `Item` and `ItemSparse` when it is of that version's
    build (M22-23), and what the cache did or why it was not read."""
    if version is None:
        raise CliError(
            "the twink panel needs the game tables of your game version, and wowlab cannot "
            "tell the version of this game folder"
        )
    with _open_gamedata() as data:
        try:
            missing = gamedata.missing_tables(twink.TABLES, version, cache_dir=data.cache_dir)
        except ValueError as exc:
            raise CliError(str(exc), EXIT_USAGE) from exc
        if missing:
            _note(
                "wowlab: downloading {} game tables for {} from wago.tools (once for this game "
                "version; later runs use the copies kept in wowlab's data folder)",
                len(missing),
                version,
            )
        try:
            overlay = gamedata.flavor_hotfixes(
                lay.flavor_path,
                lay.install_root,
                version,
                lambda name: data.table(name, version),
                tables=twink.HOTFIX_TABLES,
            )
            tables = twink.load_tables(
                version, lambda name: overlay.rows(name, data.rows(name, version))
            )
        except twink.TwinkError as exc:
            raise CliError(str(exc)) from exc
        except (gamedata.GameDataError, OSError) as exc:
            raise CliError(f"the game tables could not be read: {exc}") from exc
    return tables, missing, overlay.report()


# The item icon tables are optional: one attempt each, no backoff, and the
# first one that cannot be had stops the rest (M22-10 review).
_ICON_CONNECT_S = 5.0
_ICON_DEADLINE_S = 60.0


def _twink_icons(
    version: str, panel: twink.TwinkPanel
) -> tuple[twink.TwinkPanel, list[str], str | None]:
    """`panel` with each worn and candidate item's icon (M22-10), from the
    item icon tables of `version`, downloaded once with the panel's own
    when they are not cached yet; the ones this run downloaded; and why
    there are no icons (None when they were read). The pictures are not
    what the panel is for: each missing table gets one attempt with a short
    deadline, a failure is said on stderr, and the panel is printed whole
    without icons."""
    got: list[str] = []
    icons: dict[int, str] | None = None
    absent: str | None = None
    ids = [
        item.item_id
        for s in panel.slots
        for item in (s.worn, *s.candidates)
        if item is not None and item.item_id is not None
    ]
    with (
        _open_gamedata() as data,
        data.single_attempt(connect=_ICON_CONNECT_S, deadline=_ICON_DEADLINE_S),
    ):
        try:
            missing = gamedata.missing_tables(
                pictures.ITEM_ICON_TABLES, version, cache_dir=data.cache_dir
            )
            if missing:
                _note(
                    "wowlab: downloading {} item icon tables for {} from wago.tools (once for "
                    "this game version)",
                    len(missing),
                    version,
                )
            for name in missing:
                data.table(name, version)
                got.append(name)
        except (ValueError, gamedata.GameDataError, OSError) as exc:
            absent = f"the item icon tables could not be downloaded: {exc}"
            _note("wowlab: {}; the panel has no item pictures this time", absent)
            return panel, got, absent
        try:
            icons = pictures.item_icons(ids, version, cache_dir=data.cache_dir)
        except (ValueError, gamedata.GameDataError, OSError) as exc:
            return panel, got, f"the item icon tables could not be read: {exc}"
    if icons is None:
        return panel, got, _icon_tables_words(version)
    if not icons:
        return panel, got, None

    def worn(w: twink.TwinkWorn | None) -> twink.TwinkWorn | None:
        if w is None or w.item_id is None or w.item_id not in icons:
            return w
        return w.model_copy(update={"icon": icons[w.item_id]})

    slots = [
        s.model_copy(
            update={
                "worn": worn(s.worn),
                "candidates": [
                    c.model_copy(update={"icon": icons.get(c.item_id)}) for c in s.candidates
                ],
            }
        )
        for s in panel.slots
    ]
    return panel.model_copy(update={"slots": slots}), got, None


def _twink_sources(
    flavor_path: Path, version: str | None, panel: twink.TwinkPanel
) -> twink.TwinkPanel:
    """`panel` with where each worn and listed item comes from (M22-30),
    from the QuestieDB addon in the flavor folder through `lookup`'s index
    (read-only; nothing is fetched). A QuestieDB that cannot be read leaves
    the panel whole, each item saying its source is not known and why."""
    try:
        index = lookup.LookupIndex.for_flavor(flavor_path, version)
        found: dict[int, lookup.ItemSources] = {}
        if index.questie.state == "read":
            for item in twink.item_ids(panel):
                hit = index.item_sources(item)
                if hit is not None:
                    found[item] = hit
        state = index.questie
    except (OSError, ValueError, questiedb.QuestieDBError) as exc:
        found, state = {}, lookup.QuestieState(state="unreadable", detail=str(exc))
    return twink.with_sources(panel, found, state)


def _twink_stats(stats: Sequence[twink.TwinkStat]) -> str:
    return ", ".join(f"{s.amount} {s.name.replace('_', ' ')}" for s in stats) or "no stats"


def _twink_item(c: twink.TwinkCandidate) -> str:
    name = c.name + (f" {c.suffix.name}" if c.suffix and c.suffix.name else "")
    # A required level of 1 asks nothing more than 0 does.
    level = f"requires level {c.required_level}" if c.required_level > 1 else "no level required"
    if c.binds_on_pickup:
        level += ", binds when picked up"
    if c.stats_from == "hotfix cache":
        level += ", stats from the hotfix cache"
    return f"{name} ({level}): score {c.score:g}, {_twink_stats(c.stats)}"


def _twink_worn(w: twink.TwinkWorn | None) -> str:
    if w is None:
        return "empty"
    if w.score is None:
        return f"{w.name}: not scored ({w.unscored})"
    above = ", above this bracket's level" if w.above_cap else ""
    cache = ", stats from the hotfix cache" if w.stats_from == "hotfix cache" else ""
    return f"{w.name}: score {w.score:g}{above}{cache}"


@char_app.command(
    "twink", short_help="The gap between your gear and the best for a battleground bracket."
)
@_handled
def char_twink(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    bracket: Annotated[
        int | None,
        typer.Option(
            "--bracket",
            help="The bracket's top level (19, 29, 39, 49 or 59 unless your twink.toml says "
            "otherwise); default: the first at or above the character's level.",
        ),
    ] = None,
    weights: Annotated[
        str | None,
        typer.Option(
            "--weights",
            help="The weight set to score with, such as affliction; default: the class's first.",
        ),
    ] = None,
    top: Annotated[
        int,
        typer.Option(
            "--top",
            min=1,
            max=twink.TOP_MAX,
            help="How many candidates to list per slot.",
        ),
    ] = twink.TOP_DEFAULT,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """For one character, each equipment slot's worn item beside the best
    items it could wear in a battleground level bracket, scored with stat
    weights you can edit, and the gap between them. Without --character, the
    character whose WowLab.lua was written last. The game tables of your game
    version are downloaded once from wago.tools; nothing else is fetched.
    Each item links to Wowhead, and the bracket to ForeverTwinking's planner.
    Reads only.

    \f
    JSON: CharTwinkReport."""
    _, chosen, lay = _open_char(root, flavor, account)
    acct = _select_account(lay, account)
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    target, how, tie = _lab_char_file(acct, files, character)
    record = _listed(labaddon.read_char, lay, target.path)
    missing = _no_gear(record, target.path)
    if missing is not None:
        raise CliError(missing)
    section = record.gear
    assert isinstance(section, labaddon.Gear)  # _no_gear said so
    slot_table = _slot_table()
    try:
        filled, _ = gear.rows(section, slot_table.table)
    except itemlink.ItemLinkError as exc:
        raise CliError(f"{target.path}: an item link wowlab cannot read: {exc}") from exc
    identity = labaddon.identity_of(record)
    if identity.class_file is None:
        raise CliError(
            f"{target.path} has no class for this character ({identity.class_file_absent}); "
            "the twink panel needs it"
        )
    source = _twink_config()
    tables, downloaded, hotfixes = _twink_tables(chosen.version, lay)
    try:
        panel = twink.build_panel(
            tables,
            source.config,
            filled=filled,
            slot_names=slot_table.table.slots,
            class_file=identity.class_file,
            class_id=identity.class_id,
            race_id=identity.race_id,
            level=dressing.level_of(record),
            bracket=bracket,
            weights_name=weights,
            weights_source=source.source,
            version=chosen.version,
            top=top,
            # Home written as "~", as the text output and the page show it.
            config_file=_home_words(source.user_file),
            hotfix_cache=hotfixes,
            ignored=source.ignored,
        )
    except twink.TwinkError as exc:
        raise CliError(str(exc), EXIT_USAGE) from exc
    panel = _twink_sources(lay.flavor_path, chosen.version, panel)
    icon_tables: list[str] = []
    icons_absent: str | None = "wowlab cannot tell this game folder's version"
    if chosen.version is not None:  # _twink_tables refused a folder with none
        panel, icon_tables, icons_absent = _twink_icons(chosen.version, panel)
    report = CharTwinkReport(
        character=f"{target.realm_folder}/{target.character_folder}",
        file=target.path,
        mtime_ns=target.mtime_ns,
        flavor_folder=chosen.folder,
        twink=panel,
        config_source=source.source,
        downloaded=[*downloaded, *(t for t in icon_tables if t not in downloaded)],
        icons_absent=icons_absent,
    )
    if json_out:
        _emit(report)
        return
    held = [*_account_words(acct), target.path]
    _say_prose(
        f"Character: {report.character} in account {acct.folder}{_picked_words(how, tie)}",
        keep=held,
    )
    _say(f"Written: {_local_time(target.mtime_ns)} ({_SAVED_AT})")
    weights_from = "yours" if source.source == "user" else "shipped"
    _say(
        f"Twink gaps for the level {panel.bracket} bracket{_TWINK_FROM[panel.bracket_from]}, "
        f"scored with the {panel.weights_name} weights ({weights_from})"
    )
    # Where each item comes from (M22-30): a line under each item when the
    # QuestieDB addon was read, else one line for the whole panel.
    from_lines = panel.sources_read
    for s in panel.slots:
        _say(f"  {_slot_label(s.slot, s.slot_name)}: {_twink_worn(s.worn)}")
        if from_lines and s.worn is not None and s.worn.source:
            _say(f"    from: {s.worn.source}")
        if not s.candidates:
            _say(f"    {s.gap_words}")
            continue
        for label, c in (("best", s.candidates[0]), *(("also", c) for c in s.candidates[1:])):
            _say(f"    {label}: {_twink_item(c)}")
            if from_lines and c.source:
                _say(f"      from: {c.source}")
        _say(f"    gap: {s.gap_words}")
    if not from_lines and panel.sources_absent is not None:
        _say(f"Where each item comes from is not known: {panel.sources_absent}")
    if panel.planner is not None:
        _say(f"Plan on ForeverTwinking: {panel.planner}")
    else:
        _say(f"No ForeverTwinking link: {panel.planner_absent}")
    if panel.level is not None and panel.level > panel.bracket:
        caveat: str | None = panel.notes[-1]
    else:
        caveat = None
    standing = [
        *panel.notes,
        "Each item links to its Wowhead page in --json and in wowlab ui; the planner link opens "
        "ForeverTwinking. wowlab sends nothing to either.",
    ]
    _say_notes(standing, notes_out, caveat=caveat, keep=[_home_words(source.user_file)])


class CharBindsFile(_Out):
    """One `bindings-cache.wtf` `char binds` looked for."""

    scope: Literal["account", "character"]
    path: str | None  # relative to the flavor folder; None: there is no such file
    mtime_ns: int | None
    bind_lines: int
    unknown_lines: int  # lines that are not bind lines: kept, not read
    note: str


class CharBindsReport(_Out):
    """`wowlab char binds --json`: every key of the account and character
    `bindings-cache.wtf` and of the lab-addon's bindings record, with the
    action slot each presses and what the record says the slot holds
    (`keymap.KeyRow`), the filled slots no key reaches, and the record's two
    left-out counts with the sentence the text form prints for them
    (`left_out_note`). Without a usable action-bar record `cannot_place` says
    why, and the slot rows say "cannot place: no action-bar record"."""

    flavor_folder: str
    account: str
    character: str | None  # "<realm folder>/<character folder>"; None: no character chosen
    chosen_by: Literal["--character", "latest"] | None
    files: list[CharBindsFile]
    record_file: str | None  # the character's WowLab.lua: bindings, action bars, spellbook
    record_mtime_ns: int | None
    record_schema: int | None
    record_error: str | None  # why no WowLab.lua was read
    # M25-19: the bindings file the game loads for this character, as the
    # record's binding set names it (what `binds coach --apply` writes);
    # None when the record cannot say, and nothing is guessed.
    bindings_in_use: Literal["account", "character"] | None = None
    keys: list[keymap.KeyRow]
    unreached_slots: list[keymap.UnreachedSlot]
    commands_left_out: int | None  # counts in the record's bindings section; None without one
    keys_left_out: int | None
    left_out_note: str | None  # the two counts in the words the text form prints; None without them
    cannot_place: str | None
    cannot_compare: str | None
    notes: list[str]


def _char_binds_file(
    lay: layout.Layout, acct: layout.Account, folder: tuple[str, str] | None
) -> tuple[CharBindsFile, wtfconfig.BindingsDocument | None]:
    """The account file (`folder` None) or one character folder's file."""
    files = [
        f
        for f in lay.wtf_files()
        if f.account == acct.folder and f.name.casefold() == "bindings-cache.wtf"
    ]
    if folder is None:
        found = [f for f in files if f.scope == "account"]
        scope: Literal["account", "character"] = "account"
    else:
        found = [
            f
            for f in files
            if f.scope == "character" and (f.realm_folder, f.character_folder) == folder
        ]
        scope = "character"
    target = found[0] if found else None
    doc = _listed(wtfconfig.read_bindings, lay, target.path) if target else None
    note = _ACCOUNT_BINDINGS if scope == "account" else _NO_CHARACTER_BINDINGS
    if scope == "character" and doc is not None:
        note = _bindings_note("character", True)
    return (
        CharBindsFile(
            scope=scope,
            path=target.path if target else None,
            mtime_ns=target.mtime_ns if target else None,
            bind_lines=len(doc.bindings) if doc else 0,
            unknown_lines=len(doc.unknown_lines()) if doc else 0,
            note=note,
        ),
        doc,
    )


def _char_binds_run(
    character: str | None, account: str | None, root: Path | None, flavor: str | None
) -> tuple[CharBindsReport, layout.Account]:
    """`char binds`'s report and the account it read (for `char advise` too)."""
    report, acct, _, _ = _char_binds_read(character, account, root, flavor)
    return report, acct


def _char_binds_read(
    character: str | None, account: str | None, root: Path | None, flavor: str | None
) -> tuple[CharBindsReport, layout.Account, labaddon.CharDB | None, install.Flavor]:
    """`_char_binds_run`, with the record it read and the flavor (M25-31:
    `char spells` reads its spellbook from the same record)."""
    _, chosen, lay = _open_char(root, flavor, account)
    acct = _select_account(lay, account)
    target, how, record, record_error = _coach_record(lay, acct, character)
    folder: tuple[str, str] | None = None
    if target is not None and target.realm_folder and target.character_folder:
        folder = (target.realm_folder, target.character_folder)
    elif character is not None:
        char = _select_character(acct, character)
        folder = (char.realm_folder, char.folder)
    if folder is None:
        # The latest folder's files could not be told apart (case variants):
        # it is still the character `char show` would take, as in `char macros`.
        lab_files = [
            f
            for f in lay.saved_variables()
            if f.account == acct.folder and f.scope == "character" and _is_lab_file(f)
        ]
        top = max(lab_files, key=lambda f: (f.mtime_ns, f.path), default=None)
        if top is not None and top.realm_folder and top.character_folder:
            folder, how = (top.realm_folder, top.character_folder), "latest"
    account_file, account_doc = _char_binds_file(lay, acct, None)
    files = [account_file]
    character_doc = None
    if folder is not None:
        character_file, character_doc = _char_binds_file(lay, acct, folder)
        files.append(character_file)
    no_record = (
        f"no lab-addon record: {record_error}"
        if record_error is not None
        else f"no lab-addon record ({keymap.GET_RECORD})"
    )
    found = keymap.join_record(
        account=account_doc,
        character=character_doc,
        record=record,
        no_record=no_record,
        client=_client_facts(lay, chosen),
    )
    report = CharBindsReport(
        flavor_folder=chosen.folder,
        account=acct.folder,
        character=f"{folder[0]}/{folder[1]}" if folder is not None else None,
        chosen_by=how if how is not None else ("--character" if character is not None else None),
        files=files,
        record_file=target.path if target else None,
        record_mtime_ns=target.mtime_ns if target else None,
        record_schema=record.schema_ if record is not None else None,
        record_error=record_error,
        bindings_in_use=_bindings_in_use(record),
        keys=found.keys,
        unreached_slots=found.unreached_slots,
        commands_left_out=found.commands_left_out,
        keys_left_out=found.keys_left_out,
        left_out_note=_binds_left_out_note(found.commands_left_out, found.keys_left_out),
        cannot_place=found.cannot_place,
        cannot_compare=found.cannot_compare,
        notes=[*found.notes, _CHAR_NOTES[0]],
    )
    return report, acct, record, chosen


@char_app.command("binds", short_help="What each key does for one character.")
@_handled
def char_binds(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """What each key does for one character: the account and character
    bindings-cache.wtf and the keys the lab-addon recorded, each key
    with the action slot its command presses (the main bar at page 1, the page
    shown with no form, stance or stealth active) and what the record says
    that slot holds, the game's own name for any other command (or that it
    is an addon's), where the files and the record
    disagree, and the filled slots no key reaches. Without --character, the
    character whose WowLab.lua was written last. Reads only.

    \f
    JSON: CharBindsReport."""
    report, acct = _char_binds_run(character, account, root, flavor)
    if json_out:
        _emit(report)
        return
    _say_char_binds(report, notes_out, _account_words(acct))


def _binds_left_out_note(commands: int | None, keys: int | None) -> str | None:
    """The record's two left-out counts as one sentence, which `char binds`
    prints and `wowlab ui`'s Keys panel shows; None without both counts."""
    if commands is None or keys is None:
        return None
    return (
        "Left out of the bindings record, counted with no list: "
        f"{_plural(commands, 'command')} not named in plain upper case "
        "(a key bound straight to a spell, macro, item or click may be one), and "
        f"{_plural(keys, 'key')} not printable ASCII."
    )


def _source_words(row: keymap.KeyRow) -> str:
    files = ", ".join(s for s in row.sources if s != "record")
    if row.agreement is None:
        return ", ".join(row.sources)
    if row.agreement == "both":
        return f"{files} and record agree"
    if row.agreement == "cleared":
        return f"{files}: cleared; the record has no command on the key"
    if row.agreement == "file only":
        return f"{files} only: disagrees with the record"
    if row.agreement == "not in a file":
        return "record only (no file line for this key)"
    return "record only: disagrees with the files"


def _say_record(
    path: str | None,
    error: str | None,
    schema: int | None,
    mtime_ns: int | None,
    keep: Sequence[str],
) -> None:
    """The Record line of `char binds` and `char macros`, wrapped, its paths
    and folder names kept whole."""
    held = [*keep, path]
    if path is None:
        _say_prose(f"Record: none ({error or keymap.GET_RECORD})", keep=held)
    elif error is not None:
        _say_prose(f"Record: {path} not read ({error})", keep=held)
    else:
        assert mtime_ns is not None
        _say_prose(
            f"Record: {path} (schema {schema}), written {_local_time(mtime_ns)} ({_SAVED_AT})",
            keep=held,
        )


def _file_note(label: str, note: str) -> str:
    """A bindings file's parenthesised note (`_bindings_note`) as a sentence
    of its own under the file's label, for behind --notes."""
    text = note.removeprefix("(").removesuffix(")").removeprefix("account bindings; ")
    return f"{label}: {text}."


def _say_char_binds(
    report: CharBindsReport, show_notes: bool = False, keep: Sequence[str] = ()
) -> None:
    standing: list[str] = []
    if report.character is None:
        _say(
            f"Character: none in account {report.account} has a {labaddon.LAB_FILE_NAME}; "
            "the account bindings only (choose a character with --character)"
        )
    else:
        picked = " (written last; choose another with --character)" * (report.chosen_by == "latest")
        _say(f"Character: {report.character} in account {report.account}{picked}")
    _say_record(
        report.record_file, report.record_error, report.record_schema, report.record_mtime_ns, keep
    )
    for f in report.files:
        label = "Account bindings" if f.scope == "account" else "Character bindings"
        # What each file is goes behind --notes: the same words on every run.
        standing.append(_file_note(label, f.note))
        if f.path is None or f.mtime_ns is None:
            _say(f"{label}: no bindings-cache.wtf")
            continue
        unknown = f"; {_plural(f.unknown_lines, 'other line')}, kept" * bool(f.unknown_lines)
        _say(
            f"{label}: {f.path} ({_plural(f.bind_lines, 'bind line')}{unknown}), written "
            f"{_local_time(f.mtime_ns)}"
        )
    # Without a record read, the Record line above already says why.
    read = report.record_file is not None and report.record_error is None
    if read and isinstance(report.record_schema, int) and report.record_schema < 3:
        _say_prose(
            "Cannot place keys on action slots or compare the files with the record: schema "
            f"{report.record_schema} has no action-bar or bindings record ({keymap.GET_RECORD})"
        )
    elif read:
        if report.cannot_place is not None:
            _say_prose(f"Cannot place keys on action slots: {report.cannot_place}", keep=keep)
        if report.cannot_compare is not None:
            _say_prose(
                f"Cannot compare the files with the record: {report.cannot_compare}", keep=keep
            )
    tally = ""
    if report.cannot_compare is None:
        count = {a: sum(1 for k in report.keys if k.agreement == a) for a in _AGREEMENTS}
        tally = (
            f" ({count['both']} in a file and the record, {count['file only']} only in a file, "
            f"{count['record only']} only in the record with a file line putting the key on "
            f"another command, {count['not in a file']} only in the record with no file line "
            f"for the key, {count['cleared']} cleared)"
        )
    # Said inline, not as the caveat: what a main-bar key does depends on the
    # page a form, stance or stealth shows (domain review, M16-16).
    if any(k.command.startswith("ACTIONBUTTON") and k.slot is not None for k in report.keys):
        tally = (
            f" (main-bar keys at page 1, with no form, stance or stealth; {tally[2:]}"
            if tally
            else " (main-bar keys at page 1, with no form, stance or stealth)"
        )
    _say_prose(f"Keys: {len(report.keys)}{tally}")
    generic = False
    pad = f"  {'':<16} {'':<26} {'':>4}  "
    for k in report.keys:
        slot = str(k.slot) if k.slot is not None else "-"
        does = _player_copy(k.does, _held_words(k.holds))
        _say(f"  {k.key:<16} {k.command:<26} {slot:>4}  {does}  ({_source_words(k)})")
        if k.page_note is not None and "unconfirmed" in k.page_note:
            _say(f"{pad}{k.page_note}")
        if k.note == keymap.NOT_IN_A_FILE_NOTE:
            generic = True
        elif k.note is not None and k.disagrees:
            _say(f"{pad}{k.note}")
    if generic:
        standing.append(
            f"Only in the record, no file line for the key: {keymap.WHY_NOT_IN_A_FILE}."
        )
    if report.cannot_place is None:
        reached = [u for u in report.unreached_slots if not u.unfollowed_page]
        paged = [u for u in report.unreached_slots if u.unfollowed_page]
        _say(f"Filled slots no key reaches on the page its bar shows by default: {len(reached)}")
        for u in reached:
            _say(
                f"  slot {u.slot:>3}  {_player_copy(u.does, _held_words(u.holds))}  ({u.page_note})"
            )
        if paged:
            _say(f"Filled slots on main-bar pages that are not followed: {len(paged)}")
            for u in paged:
                _say(
                    f"  slot {u.slot:>3}  {_player_copy(u.does, _held_words(u.holds))}  ({u.page_note})"
                )
    # The one caveat: what the record left out, else that keys at the
    # client's defaults are not listed. Both say the key list may be short.
    caveat = report.left_out_note or next(
        (n for n in report.notes if n == keymap.NO_BINDINGS_NOTE), None
    )
    _say_notes([*standing, *report.notes], show_notes, caveat)


_AGREEMENTS: tuple[keymap.Agreement, ...] = (
    "both",
    "file only",
    "record only",
    "not in a file",
    "cleared",
)


class CharMacrosFile(_Out):
    """One `macros-cache.txt` `char macros` looked for."""

    scope: macrocheck.MacroScope
    path: str | None  # relative to the flavor folder; None: there is no such file
    mtime_ns: int | None
    macros: int
    unknown_lines: int  # lines outside any macro: kept, not read


class CharMacro(_Out):
    """One macro record (`macros list`'s `MacroItem`, with its scope, file
    and `VER` line), where it may sit (`macroplace.Placement`), and what
    `macros check`'s rules said about it, in the checker's words."""

    scope: macrocheck.MacroScope
    file: str  # relative to the flavor folder
    position: int  # 1-based, in its file's order
    line: int  # 1-based line of the VER header in its file
    id: str
    name: str
    icon: str
    body_lines: list[str]
    complete: bool  # False: the file ends before this macro's END
    bytes: int
    characters: int
    placement: macroplace.Placement
    findings: list[macrocheck.Finding]
    cannot_judge: list[macrocheck.CannotJudge]
    # M25-44: `macros check` found it on none of the action slots the record
    # walked (its `not-on-action-bar` finding). `on_no_bar` is for a character
    # macro, which the Keybinds view offers to remove; `shared_on_no_bar` for
    # an account macro, which every character of the account shares, so one
    # character's bars do not tell whether it is used: it is listed, never
    # offered for removal. Both False when that could not be judged.
    on_no_bar: bool
    shared_on_no_bar: bool


class CharMacrosReport(_Out):
    """`wowlab char macros --json`: every record of the account and character
    `macros-cache.txt`, each with the action slots the candidate numbering
    puts it at and the keys that reach them (`macroplace`, never more than
    `unconfirmed`), and the `macros check` findings for it. `cannot_judge`
    holds what the checker could not judge for any macro."""

    flavor_folder: str
    account: str
    character: str | None  # "<realm folder>/<character folder>"; None: no character chosen
    chosen_by: Literal["--character", "latest"] | None
    files: list[CharMacrosFile]
    bindings_files: list[CharBindsFile]  # where the keys come from, with the record
    record_file: str | None  # the character's WowLab.lua: action bars, bindings, spellbook
    record_mtime_ns: int | None
    record_schema: int | None
    record_error: str | None  # why no WowLab.lua was read
    macros: list[CharMacro]
    cannot_judge: list[macrocheck.CannotJudge]
    # Why a key bound in the client may be missing from the placements' keys
    # (`keymap.KeyMap.keys_incomplete`); None when the bindings record is complete.
    keys_incomplete: str | None
    notes: list[str]


def _char_macros_file(
    lay: layout.Layout, acct: layout.Account, folder: tuple[str, str] | None
) -> tuple[CharMacrosFile, list[macrocheck.SourceMacro]]:
    """The account file (`folder` None) or one character folder's file, read
    as `macros check` reads it."""
    scope: macrocheck.MacroScope = "account" if folder is None else "character"
    who = None if folder is None else f"{folder[0]}/{folder[1]}"
    _, found = _wtf_file(lay, "macros-cache.txt", scope, acct.folder, who)
    if found is None:
        return CharMacrosFile(scope=scope, path=None, mtime_ns=None, macros=0, unknown_lines=0), []
    data = _listed(snapshot.read_regular_file, lay, found.path, limit=_MACROS_LIMIT)
    doc = wtfconfig.parse_macros(data)
    return (
        CharMacrosFile(
            scope=scope,
            path=found.path,
            mtime_ns=found.mtime_ns,
            macros=len(doc.macros),
            unknown_lines=len(doc.unknown_lines()),
        ),
        [macrocheck.SourceMacro(scope=scope, file=found.path, macro=m) for m in doc.macros],
    )


def _char_macros_run(
    character: str | None, account: str | None, root: Path | None, flavor: str | None
) -> tuple[CharMacrosReport, layout.Account]:
    """`char macros`'s report and the account it read (for `char advise` too)."""
    _, chosen, lay = _open_char(root, flavor, account)
    acct = _select_account(lay, account)
    target, how, record, record_error = _coach_record(lay, acct, character)
    folder: tuple[str, str] | None = None
    if target is not None and target.realm_folder and target.character_folder:
        folder = (target.realm_folder, target.character_folder)
    elif character is not None:
        char = _select_character(acct, character)
        folder = (char.realm_folder, char.folder)
    lab_files = [
        f
        for f in lay.saved_variables()
        if f.account == acct.folder and f.scope == "character" and _is_lab_file(f)
    ]
    if folder is None and lab_files:
        # The latest folder's files could not be told apart (case variants):
        # it is still the character `char show` would take.
        top = max(lab_files, key=lambda f: (f.mtime_ns, f.path))
        if top.realm_folder and top.character_folder:
            folder, how = (top.realm_folder, top.character_folder), "latest"
    unread = folder is not None and any(
        (f.realm_folder, f.character_folder) == folder for f in lab_files
    )
    who = f"{folder[0]}/{folder[1]}" if folder is not None else None
    files: list[CharMacrosFile] = []
    sources: list[macrocheck.SourceMacro] = []
    for where in (None, folder) if folder is not None else (None,):
        found, read = _char_macros_file(lay, acct, where)
        files.append(found)
        sources.extend(read)
    account_bindings, account_doc = _char_binds_file(lay, acct, None)
    bindings_files = [account_bindings]
    character_doc = None
    if folder is not None:
        character_bindings, character_doc = _char_binds_file(lay, acct, folder)
        bindings_files.append(character_bindings)
    no_record = (
        f"no lab-addon record: {record_error}"
        if record_error is not None
        else f"no lab-addon record ({keymap.GET_RECORD})"
    )
    keys = keymap.join_record(
        account=account_doc,
        character=character_doc,
        record=record,
        no_record=no_record,
        client=_client_facts(lay, chosen),
    )
    if isinstance(record, labaddon.CharDBV3):
        bars, no_bars = record.actionbars, f"no action-bar record ({keymap.GET_RECORD})"
    elif record is not None:
        bars = None
        no_bars = f"no action-bar record (schema {record.schema_} has none; {keymap.GET_RECORD})"
    else:
        bars, no_bars = None, no_record
    if record is None and (target is not None or unread):
        # `macros check`'s words for a record it found and could not read.
        place = target.path if target is not None else "the WowLab.lua"
        no_book = f"no spellbook record: {place} was not read"
    elif folder is None:
        no_book = "no spellbook record (no character chosen; use --character)"
    else:
        no_book = macrocheck.NO_RECORD
    checked = macrocheck.check(
        sources, record, character=who, no_record=no_book, client=_client_facts(lay, chosen)
    )
    positions: dict[macrocheck.MacroScope, int] = {"account": 0, "character": 0}
    order: list[tuple[macroplace.MacroScope, int]] = []
    for s in sources:
        positions[s.scope] += 1
        order.append((s.scope, positions[s.scope]))
    placed = macroplace.place(order, bars, keys.keys, no_bars=no_bars)
    macros: list[CharMacro] = []
    for s, (_, position), placement, counted in zip(
        sources, order, placed, checked.macros, strict=True
    ):
        ref = macrocheck.MacroRef(scope=s.scope, id=s.macro.macro_id, line=counted.line)
        off_bar = any(f.macro == ref and f.rule == "not-on-action-bar" for f in checked.findings)
        macros.append(
            CharMacro(
                scope=s.scope,
                file=s.file,
                position=position,
                line=counted.line,
                id=s.macro.macro_id,
                name=s.macro.name,
                icon=s.macro.icon,
                body_lines=list(s.macro.body_lines),
                complete=s.macro.complete,
                bytes=counted.bytes,
                characters=counted.characters,
                placement=placement,
                findings=[f for f in checked.findings if f.macro == ref],
                cannot_judge=[c for c in checked.cannot_judge if c.macro == ref],
                on_no_bar=s.scope == "character" and off_bar,
                shared_on_no_bar=s.scope == "account" and off_bar,
            )
        )
    report = CharMacrosReport(
        flavor_folder=chosen.folder,
        account=acct.folder,
        character=who,
        chosen_by=how if how is not None else ("--character" if character is not None else None),
        files=files,
        bindings_files=bindings_files,
        record_file=target.path if target else None,
        record_mtime_ns=target.mtime_ns if target else None,
        record_schema=record.schema_ if record is not None else None,
        record_error=record_error,
        macros=macros,
        cannot_judge=[c for c in checked.cannot_judge if c.macro is None],
        keys_incomplete=keys.keys_incomplete,
        notes=[
            macroplace.CANDIDATE_RULE,
            *keys.notes,
            f"Length: counted in {macrocheck.LENGTH_UNIT}; the client's limit is "
            f"{macrocheck.LENGTH_LIMIT}, and whether it counts characters or bytes is [verify].",
            *_MACROS_CHECK_NOTES,
        ],
    )
    return report, acct


@char_app.command("macros", short_help="One character's macros, their action slots and keys.")
@_handled
def char_macros(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """The macros of the account and one character's macros-cache.txt, each
    with the action slots it may sit at and the keys that reach them, and
    what macros check finds in it. Which file macro a macro slot names is
    not known, so a slot is only ever "may sit at slot n (unconfirmed)".
    The slots and keys come from the lab-addon record. Without
    --character, the character whose WowLab.lua was written last. Reads
    only.

    \f
    JSON: CharMacrosReport."""
    report, acct = _char_macros_run(character, account, root, flavor)
    if json_out:
        _emit(report)
        return
    _say_char_macros(report, notes_out, _account_words(acct))


def _placement_lines(p: macroplace.Placement, keys_incomplete: str | None) -> list[str]:
    lines = [f"placement: {p.status}: {p.reason}"]
    for s in p.slots:
        lines.append(f"may sit at slot {s.slot} ({p.status}): {s.page_note}")
        reach = [k for k in p.keys if k.slot == s.slot]
        if not reach:
            among = f", among the keys read ({keys_incomplete})" if keys_incomplete else ""
            lines.append(f"  no key reaches it on the page its bar shows by default{among}")
        for k in reach:
            lines.append(f"  key {k.key} ({k.command}; {_source_words(k)})")
    return lines


def _say_char_macros(
    report: CharMacrosReport, show_notes: bool = False, keep: Sequence[str] = ()
) -> None:
    if report.character is None:
        _say(
            f"Character: none in account {report.account} has a {labaddon.LAB_FILE_NAME}; "
            "the account macros only (choose a character with --character)"
        )
    else:
        picked = " (written last; choose another with --character)" * (report.chosen_by == "latest")
        _say(f"Character: {report.character} in account {report.account}{picked}")
    _say_record(
        report.record_file, report.record_error, report.record_schema, report.record_mtime_ns, keep
    )
    for f in report.files:
        label = f"{f.scope.capitalize()} macros"
        if f.path is None or f.mtime_ns is None:
            _say(f"{label}: no macros-cache.txt")
            continue
        unknown = f", {f.unknown_lines} line(s) outside any macro not read" * bool(f.unknown_lines)
        _say(
            f"{label}: {_plural(f.macros, 'macro')} in {f.path}{unknown}, written "
            f"{_local_time(f.mtime_ns)}"
        )
    for b in report.bindings_files:
        label = "Account bindings" if b.scope == "account" else "Character bindings"
        if b.path is None or b.mtime_ns is None:
            _say(f"{label}: no bindings-cache.wtf")
        else:
            _say(f"{label}: {b.path}, written {_local_time(b.mtime_ns)}")
    may_sit = sum(1 for m in report.macros if m.placement.status != "none")
    found = sum(len(m.findings) for m in report.macros)
    _say(
        f"Macros: {len(report.macros)} ({may_sit} with a candidate slot, "
        f"{len(report.macros) - may_sit} with none; {_plural(found, 'finding')})"
    )
    for m in report.macros:
        cut = " (the file ends before this macro's END)" * (not m.complete)
        _say(
            f'  {m.scope} macro {m.position} "{m.name}" (id {m.id}, icon {m.icon}, line {m.line}, '
            f"{_plural(m.characters, 'character')}){cut}"
        )
        for line in m.body_lines:
            _say(f"      {line}")
        for line in _placement_lines(m.placement, report.keys_incomplete):
            # The rule's own words carry the spec's markers (domain F8).
            _say_prose(_player_copy(line), indent="    ", hang="        ", keep=keep)
        for finding in m.findings:
            _say_prose(
                f"finding {finding.rule} (line {finding.line}): {finding.detail}",
                indent="    ",
                hang="        ",
            )
        for c in m.cannot_judge:
            _say_prose(
                f"cannot judge {c.rule} (line {c.line}): {c.reason}", indent="    ", hang="        "
            )
    _say(f"Cannot judge for any macro: {len(report.cannot_judge)}")
    for c in report.cannot_judge:
        _say_prose(f"{c.rule}: {_player_copy(c.reason)}", indent="  ", hang="    ", keep=keep)
    # The one caveat: with a slot shown, that every slot is a candidate only;
    # otherwise that macros-cache.txt may be stale or replaced by the server,
    # so "0 macros" may be wrong (domain review, M16-16).
    caveat = macroplace.CANDIDATE_RULE if may_sit else _MACRO_FILE_TEXT
    _say_notes(_macro_notes(report.notes), show_notes, caveat, keep=keep)


# ─── char history (M17-02) ───────────────────────────────────────────────────


class CharHistorySaveText(_Out):
    """One save as `char history`'s text output prints it (M25-13): its head
    line and the lines under it, without their indent. The UI shows these
    when a save is opened on the timeline, so its words are the CLI's."""

    saved_at_ns: int
    head: str
    lines: list[str]


class CharHistoryItemIcon(_Out):
    """The icon of an item a save put on (M25-13), by item id: its address
    on Wowhead's icon CDN, read from the game tables cached for the
    installed client (`pictures.item_icons`; never fetched here)."""

    item_id: int
    url: str


class CharHistoryReport(_Out):
    """`wowlab char history --json`: one character over time, one row per
    distinct save of its WowLab.lua (by the file's modification time), oldest
    first, from every snapshot in the store and the file in the install;
    each row with what changed from the row before. Copies that could not be
    read, and snapshots whose manifest does not load, are listed with the
    reason."""

    flavor_folder: str
    account: str
    character: str  # "<realm folder>/<character folder>"
    chosen_by: Literal["--character", "latest"]
    file: str  # relative to the flavor folder
    # The installed client's version: the build whose cached tables named
    # specs and currencies (None when the install has none).
    names_build: str | None
    rows: list[charhistory.HistoryRow]
    unreadable: list[charhistory.UnreadableCopy]
    damaged_snapshots: list[snapshot.InvalidManifest]
    snapshots_searched: int
    snapshots_holding: int
    notes: list[str]
    # M25-13: each row's text, as the text output prints it, in the rows'
    # order; and the icon of each item a save put on (`gear_changes`'
    # `after`), for the items the game tables cached for `names_build` give
    # one, with `icons_absent` saying why there are none (None when read).
    texts: list[CharHistorySaveText] = Field(default_factory=list)
    item_icons: list[CharHistoryItemIcon] = Field(default_factory=list)
    icons_absent: str | None = None


_HISTORY_NOTES = [
    *_CHAR_NOTES,
    # (`_history_notes` drops the no-time note when every row has a time.)
    "One row per save: copies with the same save time are one record, however many "
    "snapshots hold it. A restore gives the file a new time, so a restored record shows "
    "again as a later row, marked with the save whose contents it has.",
    "Item names are each link's bracketed text, and item levels and the average are the "
    "client's figures as recorded; nothing is fetched.",
    "A gear change is a slot whose item differs: another item id; the same item id as a "
    "different instance (another enchant, gems, bonus ids or modifiers in its link); or the "
    "same instance whose item level, the client's figure, changed. A link also carries the "
    "character's level and spec, and its name and colour are display text; none of these is "
    "counted as a change to the item.",
    "Currencies are what the currency panel listed through your filter and collapsed "
    "headers at that save; a currency under a collapsed header is not listed, so a row "
    "says when the panel was read differently.",
    "Spec and currency names come from game-data tables already downloaded for the "
    "installed client (wowlab db2 fetch), even for older saves; without them the id is "
    "shown.",
    "A profession change is a skill or a skill cap that differs from the save before, by "
    "its skill line. A talent change is a class talent export string that differs between "
    "two saves of the same client build and spec; across builds or specs (a patch can "
    "reshape a tree, and the string names the spec) or when a save holds no string, it is "
    "the purchased talents of the active class config, by tree and node. A spec switch is "
    "named on its own talent line.",
]


# The first schema whose addon writes `written_at` on every write (M20-13).
_OWN_TIME_SCHEMA = 5


def _history_notes(rows: Sequence[charhistory.HistoryRow]) -> list[str]:
    """`_HISTORY_NOTES`, with the no-time note decided by `_time_notes` over
    the rows shown (each row's record schema says whether it has a time)."""
    head = _time_notes(r.record_schema >= _OWN_TIME_SCHEMA for r in rows)
    return [*head, *_HISTORY_NOTES[len(_CHAR_NOTES) :]]


_HISTORY_FEW = (
    "To see this character change over time, take a snapshot after you play "
    "(wowlab snap create): each logout or /reload saves a new record, and each snapshot "
    "keeps the one on disk."
)


def _history_names(
    version: str | None,
) -> tuple[Callable[[int, int | None], str | None], Callable[[int], str | None]]:
    """Spec names (by the body type, as `char show` and `char gear` name
    them) and currency names from the tables cached for `version`."""
    cache: dict[tuple[str, int, int | None], str | None] = {}

    def lookup(table: str, female: str, row_id: int, sex: int | None) -> str | None:
        if version is None:
            return None
        key = (table, row_id, sex)
        if key not in cache:
            cache[key] = _cached_name(table, female, version, row_id, sex)
        return cache[key]

    def spec(row_id: int, sex: int | None) -> str | None:
        table, female = _NAME_TABLES["spec"]
        return lookup(table, female, row_id, sex)

    def currency(row_id: int) -> str | None:
        return lookup("CurrencyTypes", "Name_lang", row_id, None)

    return spec, currency


def _history_skill_names(version: str | None) -> Callable[[int], str | None]:
    """Each profession's skill line name from the `SkillLine` table cached
    for `version`, read once on the first ask (M25-13)."""
    found: dict[int, str] | None = None

    def skill(line: int) -> str | None:
        nonlocal found
        if found is None:
            found = {}
            if version is not None:
                try:
                    rows = gamedata.cached_rows("SkillLine", version)
                    for row in rows or ():
                        raw = row.get("ID") or ""
                        name = (row.get("DisplayName_lang") or "").strip()
                        if raw.isdigit() and name:
                            found[int(raw)] = name
                except (ValueError, OSError, gamedata.GameDataError):
                    found = {}
        return found.get(line)

    return skill


class _HistoryExtras(NamedTuple):
    texts: list[CharHistorySaveText]
    item_icons: list[CharHistoryItemIcon]
    icons_absent: str | None


def _history_extras(rows: Sequence[charhistory.HistoryRow], version: str | None) -> _HistoryExtras:
    """The M25-13 fields of a `CharHistoryReport`: each row's text, and the
    icons of the items the saves put on."""
    ids = {
        g.after.item_id
        for r in rows
        for g in r.gear_changes
        if g.after is not None and g.after.item_id is not None
    }
    icons, icons_absent = _item_icons(ids, version) if ids else ({}, None)
    return _HistoryExtras(
        texts=[
            CharHistorySaveText(
                saved_at_ns=r.saved_at_ns,
                head=_history_head(r),
                lines=[line.removeprefix("  ") for line in _history_lines(r)],
            )
            for r in rows
        ],
        item_icons=[
            CharHistoryItemIcon(item_id=i, url=icons[i]) for i in sorted(ids) if i in icons
        ],
        icons_absent=icons_absent,
    )


def _history_item(item: charhistory.HistoryItem | None) -> str:
    if item is None:
        return "empty"
    level = (
        "item level not returned" if item.item_level is None else f"item level {item.item_level}"
    )
    return f"{item.name} ({level})"


def _history_head(row: charhistory.HistoryRow) -> str:
    level = f"level {row.level}" if row.level is not None else "level not recorded"
    if row.item_level is not None:
        ilvl = f"equipped item level {row.item_level}"
    elif row.item_level_absent == "the client returned no equipped average":
        ilvl = "equipped item level not returned"
    else:
        ilvl = "equipped item level not recorded"
    spec = row.spec
    if spec.id is None:
        spec_words = "spec not recorded"
    elif row.spec_name:
        spec_words = f"spec {row.spec_name} (spec id {spec.id})"
    else:
        spec_words = f"spec id {spec.id}"
    return f"{_local_time(row.saved_at_ns)}  {level}, {ilvl}, {spec_words}"


def _gear_change_words(g: charhistory.GearChange) -> str:
    slot = f"slot {g.slot} {g.slot_name}" if g.slot_name else f"slot {g.slot}"
    if g.before is not None and g.after is not None and g.differs != ["item id"]:
        parts = [d for d in g.differs if d != "item level"]
        level = (
            f"item level {_num_words(g.before.item_level)} to "
            f"{_num_words(g.after.item_level)} (the client's figure)"
            if "item level" in g.differs
            else None
        )
        if parts:
            what = (
                f"{_history_item(g.after)}, same item id, a different instance "
                f"({', '.join(parts)}); before: {_history_item(g.before)}"
            )
            if level is not None:
                what += f"; {level}"
        else:
            what = f"{g.after.name}, same instance, {level}"
    else:
        what = f"{_history_item(g.before)} to {_history_item(g.after)}"
    return f"  gear: {slot}: {what}"


def _currency_value(n: int | None) -> str:
    return "not listed" if n is None else str(n)


def _history_lines(row: charhistory.HistoryRow) -> list[str]:
    where: list[str] = []
    if row.snapshots:
        where.append(f"{_plural(len(row.snapshots), 'snapshot')} ({', '.join(row.snapshots)})")
    if row.live:
        where.append("the file in the install")
    lines = [f"  from {' and '.join(where)}"]
    if row.same_bytes_as_ns is not None:
        lines.append(
            f"  same contents as the save of {_local_time(row.same_bytes_as_ns)}: likely "
            "restored, so the time is when it was put back"
        )
    if row.changed_from_ns is None:
        lines.append("  the oldest record wowlab has")
        return lines
    if row.gear_not_compared is not None:
        lines.append(f"  gear not compared: {row.gear_not_compared}")
    lines += [_gear_change_words(g) for g in row.gear_changes]
    if row.currencies_not_compared is not None:
        lines.append(f"  currencies not compared: {row.currencies_not_compared}")
    for c in row.currency_changes:
        name = f"{c.name} (currency {c.id})" if c.name else f"currency {c.id}"
        lines.append(
            f"  currency: {name}: {_currency_value(c.before)} to {_currency_value(c.after)}"
        )
    if row.currency_panel_changed is not None:
        lines.append(f"  {row.currency_panel_changed}")
    if row.professions_not_compared is not None:
        lines.append(f"  professions not compared: {row.professions_not_compared}")
    lines += [_profession_change_words(p) for p in row.profession_changes]
    if row.spec_changed_from is not None:
        was = _spec_words(row.spec_changed_from, row.spec_changed_from_name)
        now = _spec_words(row.spec.id, row.spec_name)
        with_it = "; the active class talents differ with it" if row.talents_changed else ""
        lines.append(f"  talents: spec {was} to {now}{with_it}")
    if row.talents_not_compared is not None:
        lines.append(f"  talents not compared: {row.talents_not_compared}")
    elif row.talents_changed and row.spec_changed_from is None:
        lines.append("  talents: the class talents changed")
    if (
        not row.gear_changes
        and not row.currency_changes
        and row.gear_not_compared is None
        and row.currencies_not_compared is None
    ):
        lines.append("  no gear or currency changes")
    return lines


def _spec_words(spec_id: int | None, name: str | None) -> str:
    """A spec as the history's talent line names it: its name and id, else the id."""
    if spec_id is None:
        return "not recorded"
    return f"{name} (spec id {spec_id})" if name else f"id {spec_id}"


def _profession_change_words(p: charhistory.ProfessionChange) -> str:
    name = f"{p.name} (skill line {p.skill_line})" if p.name else f"skill line {p.skill_line}"

    def skill(listed: bool, rank: int | None, cap: int | None) -> str:
        if not listed:
            return "not listed"
        if rank is None:
            return "listed, skill not recorded"
        return f"{rank} of {cap}" if cap is not None else str(rank)

    was = skill(p.listed_before, p.before, p.max_before)
    now = skill(p.listed_after, p.after, p.max_after)
    return f"  profession: {name}: {was} to {now}"


@char_app.command("history", short_help="One character over time, from your snapshots.")
@_handled
def char_history(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """One character over time: the WowLab.lua every snapshot holds, and the
    one in the install, one row per save with its level, equipped item level
    and spec, and the gear and currencies that changed from the save before.
    Without --character, the character whose WowLab.lua was written last.
    A snapshot whose copy cannot be read is listed with the reason. Reads
    only; take snapshots with `wowlab snap create` to build history.

    \f
    JSON: CharHistoryReport."""
    _, chosen, lay = _open_char(root, flavor, account)
    acct = _select_account(lay, account)
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    target, how, tie = _lab_char_file(acct, files, character)
    try:
        table = gear.load_slot_table()
    except gear.SlotTableError as exc:
        raise CliError(f"the slot table cannot be used: {exc}") from exc

    live_path = lay.flavor_path / target.path
    # The save time and the bytes from one file: its lstat now, and the read
    # refused if the file opened is not that one (a logout replacing it in
    # between), as the survey reads it. When the lstat fails, the read says why.
    try:
        live_st: os.stat_result | None = os.lstat(live_path)
    except OSError:
        live_st = None
    live_ns = live_st.st_mtime_ns if live_st is not None else target.mtime_ns

    def read_live() -> bytes:
        try:
            return snapshot.read_regular_file(
                live_path, limit=luadata.MAX_FILE_BYTES, expect=live_st, root=lay.install_root
            )
        except snapshot.LinkedPathError as exc:
            raise exc.changed_while_read(lay.flavor_path) from exc

    spec_name, currency_name = _history_names(chosen.version)
    store = snapshot.SnapshotStore()
    found = charhistory.collect(
        store,
        f"{chosen.folder}/{target.path}",
        live=(live_ns, read_live),
        table=table.table,
        spec_name=spec_name,
        currency_name=currency_name,
        skill_name=_history_skill_names(chosen.version),
    )
    report = CharHistoryReport(
        flavor_folder=chosen.folder,
        account=acct.folder,
        character=f"{target.realm_folder}/{target.character_folder}",
        chosen_by=how,
        file=target.path,
        names_build=chosen.version,
        rows=found.rows,
        unreadable=found.unreadable,
        damaged_snapshots=_damaged_records(store, found.damaged_snapshots),
        snapshots_searched=found.snapshots_searched,
        snapshots_holding=found.snapshots_holding,
        notes=_history_notes(found.rows),
        **_history_extras(found.rows, chosen.version)._asdict(),
    )
    if json_out:
        _emit(report)
    else:
        _say_char_history(report, acct, how, tie, notes_out)
    if not report.rows:
        raise typer.Exit(EXIT_ERROR)


def _history_summary(report: CharHistoryReport) -> str:
    """The line above the rows: how many saves, and where they came from:
    only the copies that made a row (a copy that could not be read is
    listed below the rows, not counted here)."""
    n = len(report.rows)
    if not n:
        return "No save of this character could be read."
    read = len({s for r in report.rows for s in r.snapshots})
    where = f"from {read} of {_plural(report.snapshots_searched, 'snapshot')}"
    if any(r.live for r in report.rows):
        where += " and the file in the install"
    elif any(u.where == "install" for u in report.unreadable):
        where += " (the install's own copy could not be read; see below)"
    return f"{_plural(n, 'save')}, {where}, oldest first:"


def _say_char_history(
    report: CharHistoryReport,
    acct: layout.Account,
    how: Literal["--character", "latest"],
    tie: str,
    notes_out: bool,
) -> None:
    held = [*_account_words(acct), report.file]
    _say_prose(
        f"Character: {report.character} in account {acct.folder}{_picked_words(how, tie)}",
        keep=held,
    )
    n = len(report.rows)
    _say(_history_summary(report))
    for row in report.rows:
        _say(_history_head(row))
        for line in _history_lines(row):
            _say(line)
    if report.unreadable:
        bad_count = len(report.unreadable)
        copies = "1 copy" if bad_count == 1 else f"{bad_count} copies"
        _say(f"Could not read {copies}" + (" (the others were read):" if n else ":"))
    for bad in report.unreadable:
        where = (
            "the file in the install" if bad.where == "install" else f"snapshot {bad.snapshot_id}"
        )
        _say(f"  {where}: {bad.reason}")
    if report.damaged_snapshots:
        _say(
            f"{_plural(len(report.damaged_snapshots), 'snapshot')} did not load, so wowlab "
            "cannot tell whether they hold this character:"
        )
    for damaged in report.damaged_snapshots:
        _say(f"  snapshot file {damaged.name} does not load: {damaged.reason}")
    caveat = _HISTORY_FEW if n < 2 else None
    _say_notes(report.notes, notes_out, caveat, keep=held)


# ─── char kept: characters kept only in a backup (M18-06) ───────────────────


class CharKeptReport(_Out):
    """`wowlab char kept --json` (M18-06): the characters kept only in a
    backup, as `char list --summary --json` lists them in `kept_in_backups`.
    With --character, `kept` holds that one character, and `gear` and
    `history` are read from the store: `gear` as `char gear` reports it
    from the newest copy (None with `gear_absent` saying why), `history`
    as `char history` reports it from every snapshot (no live file: the
    install no longer holds one). Reads the store only; restores nothing."""

    kept: list[CharKeptRow]
    gear: CharGearReport | None = None
    gear_absent: str | None = None
    history: CharHistoryReport | None = None
    notes: list[str]


_KEPT_NOTES = [
    "A character is kept only in a backup when a snapshot wowlab took of this game folder "
    "holds its WowLab.lua and its character folder is no longer in the game folder: a closed "
    "beta's folder deleted, or a character folder removed. The newest save the snapshots hold "
    "is shown.",
    "Nothing is restored. wowlab snap restore puts a snapshot's files back, after its own "
    "plan and confirmation.",
    "Names of classes, races, specs and professions come from game tables already downloaded "
    "for the backup's game version, or, when those are not downloaded, for an installed one "
    "(the same patch first): the ids are usually the same between versions, and a line says "
    "when another version's names are used.",
]
# `char kept --character` on a folder still in the game folder that holds
# no lab record (M18-11): its own first note, the others as above.
_HELD_NOTES = [
    "This character's folder is still in the game folder but holds no WowLab.lua, and a "
    "snapshot wowlab took of this game folder holds one. The newest save the snapshots hold "
    "is shown.",
    *_KEPT_NOTES[1:],
]

KeptFlavorOpt = Annotated[
    str | None,
    typer.Option(
        "--flavor",
        help="Only characters kept under this flavor folder, which need no longer be in "
        "the install.",
    ),
]


def _backup_day(created_at: str) -> str:
    """A snapshot's UTC time as the local date, or the text as recorded."""
    try:
        when = datetime.fromisoformat(created_at)
    except ValueError:
        return created_at
    try:
        # `date.isoformat`, not strftime: Linux's %Y does not pad a year below 1000.
        return when.astimezone().date().isoformat()
    except (OverflowError, OSError, ValueError):
        # Out of the local clock's range (a year near 1): the UTC date.
        return when.date().isoformat()


def _bare_folders(
    inst: install.Install, flavor: str | None, account: str | None, root: Path | None
) -> list[labaddon.CharacterFile]:
    """The character folders of the install that hold no lab record, as
    `char list --summary` lists them: every installed flavor, or only
    --flavor's; every account, or only --account's. A flavor without that
    account, or that --flavor does not name, adds none."""
    out: list[labaddon.CharacterFile] = []
    for chosen in inst.flavors:
        if flavor is not None and chosen.folder.casefold() != flavor.casefold():
            continue
        try:
            _, mine, _, _ = _char_list_flavor(inst, chosen, account, root, False)
        except CliError:
            continue
        out += [
            e.model_copy(update={"flavor": chosen.folder})
            for e in mine
            if e.no_lab_record is not None and not _first_name_folder(e)
        ]
    return out


def _kept_head(row: CharKeptRow) -> str:
    return f"{row.realm_folder}/{row.label} ({row.flavor}, account {row.account})"


def _kept_lines(row: CharKeptRow) -> list[str]:
    day = _backup_day(row.created_at)
    where = (
        f"its folder is still in the game folder but holds no lab record; the backup of {day} "
        "has one"
        if row.folder_present
        else f"kept in the backup of {day}"
    )
    # The region is the game folder's setting today, not the backup's (M21-02).
    region_line = _region_text(row.region, row.region_absent, "from the game's settings now")
    lines = [*_summary_lines(row), where, region_line]
    if row.version is not None and row.version != row.snapshot_version:
        lines.append(
            f"names read for game version {row.version}, not the backup's own "
            f"({row.snapshot_version or 'not recorded'})"
        )
    return lines


def _say_kept(rows: Sequence[CharKeptRow]) -> None:
    """The text of the characters kept only in a backup, after the others."""
    if not rows:
        return
    _say(
        "Kept only in your backups, no longer in the game folder: "
        + _plural(len(rows), "character")
    )
    for row in rows:
        _say(f"  {_kept_head(row)}")
        for line in _kept_lines(row):
            _say_prose(line, indent="    ", hang="      ")


@char_app.command("kept", short_help="Characters kept only in your backups.")
@_handled
def char_kept(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: KeptFlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """Characters whose lab-addon record is no longer in the game folder (a
    closed beta's folder deleted, a character folder removed) but is held by
    a snapshot wowlab took of it: the newest save each one has there. With
    --character, that character's gear from that save and every save the
    snapshots hold; --character also finds a character whose folder is
    still there but holds no lab record when a snapshot holds one. Reads
    wowlab's snapshots only; restores nothing.

    \f
    JSON: CharKeptReport."""
    inst, _ = _discover(root)
    listing = _store_listing()
    if isinstance(listing, str):
        raise CliError(listing)
    installed = [f.version for f in inst.flavors]
    imported = listing[1]
    regions = _char_regions(inst)
    found = _kept_rows(
        listing,
        inst.root,
        installed,
        regions=regions,
        flavor=flavor,
        account=account,
        character=character,
    )
    if character is not None and not found:
        # A character folder still in the game folder but with no lab
        # record, whose record a backup holds (M18-11).
        found = _kept_rows(
            listing,
            inst.root,
            installed,
            regions=regions,
            flavor=flavor,
            account=account,
            character=character,
            folders=_bare_folders(inst, flavor, account, root),
        )
    if character is None:
        report = CharKeptReport(kept=[row for row, _, _ in found], notes=_KEPT_NOTES)
        if json_out:
            _emit(report)
            return
        if not report.kept:
            _say(
                "No character is kept only in a backup: every character your snapshots hold "
                "is in the game folder."
            )
        _say_kept(report.kept)
        _say_notes(report.notes, notes_out)
        return
    if not found:
        raise CliError(
            f"no character kept only in a backup is named {character}"
            + (f" in account {account}" if account is not None else "")
            + (f" under {flavor}" if flavor is not None else "")
            + "; wowlab char kept lists them",
            EXIT_USAGE,
        )
    if len(found) > 1:
        names = "; ".join(_kept_head(row) for row, _, _ in found)
        raise CliError(
            f"{character} names {len(found)} kept characters ({names}); "
            "name one with --flavor and --account",
            EXIT_USAGE,
        )
    row, record, copy = found[0]
    gear_report: CharGearReport | str | None = None
    history: CharHistoryReport | None = None
    if record is not None:
        table = _slot_table()
        gear_report = _gear_report(
            record,
            table,
            flavor_folder=copy.flavor_folder,
            version=copy.snapshot_version,
            names_version=row.version,
            character=f"{copy.realm_folder}/{copy.character_folder}",
            file=copy.file,
            mtime_ns=copy.saved_at_ns,
            notes=_char_notes(record),
            folders=(copy.realm_folder, copy.character_folder),
            reading=_char_region_reading(regions, copy.flavor_folder),
        )
        spec_name, currency_name = _history_names(row.version)
        history_store = snapshot.SnapshotStore()
        found_history = charhistory.collect(
            history_store,
            copy.path,
            table=table.table,
            spec_name=spec_name,
            currency_name=currency_name,
            skill_name=_history_skill_names(row.version),
            # The snapshots `find` reads: this install's, not imported.
            only=lambda m: charkept.counts(m, inst.root, imported),
        )
        history = CharHistoryReport(
            flavor_folder=copy.flavor_folder,
            account=copy.account,
            character=f"{copy.realm_folder}/{copy.character_folder}",
            chosen_by="--character",
            file=copy.file,
            names_build=row.version,
            rows=found_history.rows,
            unreadable=found_history.unreadable,
            damaged_snapshots=_damaged_records(history_store, found_history.damaged_snapshots),
            snapshots_searched=found_history.snapshots_searched,
            snapshots_holding=found_history.snapshots_holding,
            notes=_history_notes(found_history.rows),
            **_history_extras(found_history.rows, row.version)._asdict(),
        )
    report = CharKeptReport(
        kept=[row],
        gear=gear_report if isinstance(gear_report, CharGearReport) else None,
        gear_absent=gear_report if isinstance(gear_report, str) else None,
        history=history,
        notes=_HELD_NOTES if row.folder_present else _KEPT_NOTES,
    )
    if json_out:
        _emit(report)
    else:
        _say_kept_one(report, row, notes_out)
    if row.state != "recorded":
        raise typer.Exit(EXIT_ERROR)


def _say_kept_one(report: CharKeptReport, row: CharKeptRow, notes_out: bool) -> None:
    """`char kept --character`'s text: the character, its gear, its saves."""
    _say_prose(f"Character: {_kept_head(row)}", keep=[row.realm_folder, row.label, row.account])
    for line in _kept_lines(row):
        _say_prose(line, indent="  ", hang="    ")
    if report.gear is not None:
        g = report.gear
        _say(f"Gear ({_plural(len(g.slots), 'slot')} filled):")
        for s in sorted(g.slots, key=lambda s: s.slot):
            level = (
                "item level not returned" if s.item_level is None else f"item level {s.item_level}"
            )
            _say(f"  {_slot_label(s.slot, s.slot_name)}  {s.name} ({level})")
    elif report.gear_absent is not None:
        _say_prose(f"Gear: {report.gear_absent}")
    if report.history is not None and report.history.rows:
        _say(f"Saves in your backups ({len(report.history.rows)}), oldest first:")
        for h in report.history.rows:
            _say(f"  {_history_head(h)}")
    _say_notes(report.notes, notes_out)
