"""`wowlab art` (M23-08, ADR-0041): the pictures `wowlab ui` shows.

`show` resolves each slot of a character (or, with `--all`, of every
character with a lab record in the flavor) through `wowlab_core.art`,
from wowlab's art store, the packaged picks and the cached race table
only (the install art it names is what the store holds, found through the
game tables already downloaded; the SteamGridDB pictures, through the kept
lists): it fetches nothing and writes nothing. `fill` asks the art sources
for the slots whose better pictures are missing: the install first
(`artinstall`, reading the game's files read-only, with the game tables
already downloaded), then, at level `full`, SteamGridDB (`artsgdb`, with
the player's own key, one request budget per run). `_art_fillers`,
`_art_install_source` and `_art_game_source` are where they plug in.
`icons` (M25-08) reads every class's and race's icon from the install into
the store, for the players the Crew tab shows who are not your characters.
`choices`, `pin`, `unpin` and `level` read and change the player's pins
and the art level; `add` keeps the player's own picture, read from a file
or standard input, sniffed and capped at 6 MiB, and pins it (M25-04,
ADR-0046); `list` and `clear` show and empty the store, a clear
keeping pinned images unless `--pins` drops the pins first; `key set` and
`key remove` keep and forget the SteamGridDB key (M23-06), in a terminal
only. Every change is to wowlab's own folders; nothing in the install is
written (L1).
"""

import os
import shlex
import stat
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Annotated, NamedTuple, get_args

import typer

from wowlab_core import (
    art,
    artinstall,
    artsgdb,
    artstore,
    bnet,
    casc,
    gamedata,
    gear,
    imagesniff,
    install,
    labaddon,
    layout,
)
from wowlab_core.artstore import ArtLevel, Slot
from wowlab_core.cli._common import (
    EXIT_USAGE,
    AccountOpt,
    CharacterOpt,
    CliError,
    FlavorOpt,
    JsonOpt,
    RootOpt,
    _discover,
    _emit,
    _given_flavor,
    _handled,
    _home_words,
    _is_lab_file,
    _lab_char_file,
    _listed,
    _open_char,
    _Out,
    _say,
    _say_prose,
    _select_account,
    _select_flavor,
    art_app,
)
from wowlab_core.errors import WowlabError

# ─── where the art sources plug in ───────────────────────────────────────────

_NO_GAME_LISTS = (
    "wowlab has no SteamGridDB list yet (wowlab art fill gets them, with a key kept by "
    "wowlab art key set)"
)


class _Where(NamedTuple):
    """The install and flavor a character was found in: where its install
    art is read from."""

    install: install.Install
    flavor: install.Flavor


def _art_store() -> artstore.ArtStore:
    return artstore.ArtStore()


def _cached_tables(version: str) -> artinstall.TableRows:
    """The game tables already downloaded for ``version``; one that is not
    raises, so a slot that needs it has no install art (nothing is
    downloaded here; `wowlab names fetch` downloads them)."""

    def read(name: str) -> Iterator[dict[str, str]]:
        rows = gamedata.cached_rows(name, version)
        if rows is None:
            raise artinstall.TableMissingError(
                f"the game table {name} is not downloaded for this game version, so wowlab "
                "cannot find that art in your game folder (wowlab names fetch downloads it)"
            )
        return rows

    return artinstall.TableRows(read)


def _art_reader(where: _Where | None, store: artstore.ArtStore) -> artinstall.ArtInstall | None:
    """The install-art reader of the character's flavor; None without one.
    The game's files are opened only when a slot needs a file the store
    does not hold."""
    if where is None or where.flavor.version is None:
        return None
    inst, flavor = where
    version = where.flavor.version
    return artinstall.ArtInstall(
        product=flavor.product,
        version=version,
        files=lambda: casc.open_source(inst, flavor),
        tables=_cached_tables(version),
        store=store,
    )


def _art_install_source(where: _Where | None = None) -> art.InstallArtSource:
    """The install art the store already holds for the character's flavor."""
    reader = _art_reader(where, _art_store())
    return art.NoInstallArt() if reader is None else artinstall.StoredInstallArt(reader)


def _art_game_source() -> art.GameArtSource:
    """What the kept SteamGridDB lists say, offline."""
    return artsgdb.SgdbGameSource()


def _art_fillers(where: _Where | None = None) -> list[art.Filler]:
    """The sources `art fill` asks, install first. The SteamGridDB one is
    made once per run, so the run's requests share one budget."""
    store = _art_store()
    reader = _art_reader(where, store)
    install_filler: art.Filler = (
        art.NotBuiltFiller("install", "the game version is not known, so no install art is read")
        if reader is None
        else artinstall.InstallFiller(reader)
    )
    return [install_filler, artsgdb.SgdbFiller(store)]


# ─── options ─────────────────────────────────────────────────────────────────

_SLOT_WORDS = ", ".join(art.SLOTS)
_ART_SLOT_WORDS = ", ".join(art.ART_SLOTS)
_FACTION_WORDS = ", ".join(art.FACTIONS)

ArtSlotOpt = Annotated[
    str | None,
    typer.Option("--slot", help=f"One of {_SLOT_WORDS}. Default: every slot."),
]
ArtFillSlotOpt = Annotated[
    str | None,
    typer.Option("--slot", help=f"One of {_ART_SLOT_WORDS}. Default: every slot."),
]
ArtSlotRequiredOpt = Annotated[str, typer.Option("--slot", help=f"One of {_SLOT_WORDS}.")]
ArtFactionOpt = Annotated[
    str | None,
    typer.Option(
        "--faction",
        help=f"{_FACTION_WORDS}: for every character of that side, instead of one character.",
    ),
]
ArtShaArg = Annotated[
    str,
    typer.Argument(
        metavar="IMAGE", help="The image's name in the art store, as `wowlab art list` shows it."
    ),
]


ArtChoicesOpt = Annotated[
    bool,
    typer.Option(
        "--choices",
        help=(
            "Get the small pictures of one slot's SteamGridDB list for the art picker, "
            f"up to {artsgdb.BROWSE_PAGE} per run, instead of filling a character's slots."
        ),
    ),
]
ArtPageOpt = Annotated[
    int,
    typer.Option(
        "--page",
        min=0,
        max=artsgdb.MAX_BROWSE_PAGES - 1,
        help=f"With --choices: which {artsgdb.BROWSE_PAGE} pictures, 0 the first.",
    ),
]


def _slot(value: str) -> Slot:
    for slot in art.SLOTS:
        if value == slot:
            return slot
    raise CliError(f"{value!r} is not an art slot ({_SLOT_WORDS})", EXIT_USAGE)


def _slots(value: str | None) -> list[Slot]:
    return list(art.SLOTS) if value is None else [_slot(value)]


def _art_slots(value: str | None) -> list[art.ArtSlot]:
    """Every slot the resolver answers, or the one `--slot` names (the
    race icon too, which only the install has)."""
    if value is None:
        return list(art.ART_SLOTS)
    for slot in art.ART_SLOTS:
        if value == slot:
            return [slot]
    raise CliError(f"{value!r} is not an art slot ({_ART_SLOT_WORDS})", EXIT_USAGE)


def _art_faction(value: str) -> art.Faction:
    for faction in art.FACTIONS:
        if value == faction:
            return faction
    raise CliError(f"{value!r} is not a side ({_FACTION_WORDS})", EXIT_USAGE)


def _level(value: str) -> ArtLevel:
    for level in get_args(ArtLevel):
        if value == level:
            return level  # type: ignore[no-any-return]
    raise CliError(f"{value!r} is not an art level (full, install or off)", EXIT_USAGE)


# ─── models ──────────────────────────────────────────────────────────────────


class ArtCharacter(_Out):
    """One character's art: who (`character`, `<Realm folder>/<Character
    folder>`, and `account`), what the resolver knew of them (`facts`),
    why the side is neutral when it is only for want of facts
    (`faction_absent`), why the record could not be read (`error`), and
    each slot's candidates and chosen picture (`slots`)."""

    account: layout.FsText
    character: layout.FsText
    facts: art.CharacterFacts
    faction_absent: str | None = None
    error: str | None = None
    slots: list[art.SlotArt]


class ArtShowReport(_Out):
    """`wowlab art show --json`: the art level, the store's folder, and
    each character's resolved slots. Read from wowlab's art store, the
    shipped picks and the cached race table only; nothing is fetched."""

    level: ArtLevel
    store: str
    flavor_folder: layout.FsText
    version: str | None
    characters: list[ArtCharacter]


class ArtFillReport(_Out):
    """`wowlab art fill --json`: what each source did for each slot that
    showed only its gradient (`asked`), and the character's art after
    (`character`). At level `off` nothing is asked; at `install`, only the
    install."""

    level: ArtLevel
    flavor_folder: layout.FsText
    version: str | None
    asked: list[art.FillOutcome]
    character: ArtCharacter


class ArtBrowseReport(_Out):
    """`wowlab art fill --choices --json`: one page of a slot's SteamGridDB
    pictures for the art picker (`artsgdb.BrowseResult`'s fields) and the
    art level. Each item says whether its copy is a small one (`thumb`),
    the slots its list serves (`slots`) and those the stored copy shows in
    as it is (`fits`)."""

    level: ArtLevel
    slot: Slot
    page: int
    page_size: int
    items: list[artsgdb.BrowseItem]
    more: bool
    requests: int
    limit: int
    problem: str | None = None


class ArtImage(_Out):
    """One image in the art store, with the pins that name it
    (`pinned_for`, each `<scope> <slot>`), the address `wowlab ui` serves
    it from (`url`), the slots it is offered for (`slots`: a SteamGridDB
    picture's list's, else every slot) and those it shows in as it is
    (`fits`: a small copy, `entry.thumb`, only the small slots; pinned to
    a large one it stands for the full-size picture, which `art fill`
    gets)."""

    entry: artstore.ImageEntry
    url: str
    pinned_for: list[str]
    slots: list[Slot]
    fits: list[Slot]


class ArtChoicesReport(_Out):
    """`wowlab art choices --json`: what can be pinned to `slot` (every
    slot when None) for `scope`: the images in the store (`images`), the
    shipped picks for the scope (`picks`), and the game's pictures the
    cached SteamGridDB lists offer (`game`). `game_absent` says why that
    list is empty."""

    scope: str
    slot: Slot | None
    images: list[ArtImage]
    picks: list[art.Pick]
    game: list[art.GameAsset]
    game_absent: str | None = None


class ArtPinReport(_Out):
    """`wowlab art pin|unpin --json`: the scope, the slot (None for every
    slot of the scope), whether anything changed, and the scope's pins
    after."""

    scope: str
    slot: Slot | None
    changed: bool
    pins: list[artstore.Pin]


class ArtLevelReport(_Out):
    """`wowlab art level --json`: the art level now, and whether this run
    changed it."""

    level: ArtLevel
    changed: bool


class ArtListReport(_Out):
    """`wowlab art list --json`: the store's folder, its images (oldest
    first), their total size against the cap, the count of install-art
    keys, the pins and the level."""

    store: str
    level: ArtLevel
    images: list[ArtImage]
    total_bytes: int
    cap_bytes: int
    install_keys: int
    pins: list[artstore.Pin]


class ArtClearReport(_Out):
    """`wowlab art clear --json`: what the clear did (`artstore.Cleared`)."""

    store: str
    result: artstore.Cleared


# ─── the characters ──────────────────────────────────────────────────────────


def _race_rows(version: str | None, race_id: int) -> tuple[art.RaceFacts | None, str | None]:
    """The race's facts from the race table cached for ``version``, or why not."""
    if version is None:
        return None, (
            "the game version is not known, so the race table cannot be read "
            "(wowlab install show says what wowlab found)"
        )
    try:
        rows = gamedata.cached_rows("ChrRaces", version)
        found = art.race_facts(rows, race_id) if rows is not None else None
    except art.ArtError as exc:
        return None, str(exc)
    except (ValueError, OSError, gamedata.GameDataError) as exc:
        return None, f"the race table could not be read ({exc})"
    if rows is None:
        return None, "the race names are not downloaded for this game version (wowlab names fetch)"
    if found is None:
        return None, f"race {race_id} is not in the race table for this game version"
    return found, None


def _facts(
    record: labaddon.CharDB | None, character: str, version: str | None
) -> tuple[art.CharacterFacts, str | None]:
    """A character's facts from its record and the cached race table."""
    game = bnet.game_for_version(version)
    base: dict[str, object] = {"character": character, "game": game.label if game else None}
    if record is None:
        return art.CharacterFacts.model_validate(base), "the character's record was not read"
    identity = labaddon.identity_of(record)
    spec = gear.spec_of(record)
    base |= {
        "race_id": identity.race_id,
        "class_id": identity.class_id,
        "class_file": identity.class_file,
        "spec_id": spec.id,
        "sex": art.sex_for_unit_sex(identity.sex_raw),
    }
    absent: str | None
    if identity.race_id is None:
        absent = f"the race is not recorded ({identity.race_id_absent})"
    else:
        race, absent = _race_rows(version, identity.race_id)
        if race is not None:
            base |= {"faction": race.faction, "race": race.client_file_string or None}
    return art.CharacterFacts.model_validate(base), absent


def _resolved(
    facts: art.CharacterFacts,
    store: artstore.ArtStore,
    slots: Sequence[art.ArtSlot] = art.ART_SLOTS,
    where: _Where | None = None,
) -> list[art.SlotArt]:
    return art.resolve_all(
        facts,
        art=store.art(),
        index=store.index(),
        picks=art.load_picks(),
        install=_art_install_source(where),
        game=_art_game_source(),
        slots=slots,
    )


class _OneCharacter(NamedTuple):
    version: str | None
    folder: str
    account: str
    name: str
    record: labaddon.CharDB | None
    error: str | None
    where: _Where


def _one_character(
    root: Path | None,
    flavor: str | None,
    account: str | None,
    character: str | None,
) -> _OneCharacter:
    """(version, flavor folder, account, `<Realm>/<Character>`, record,
    error, where) of the character `--character` names, else of the one
    whose `WowLab.lua` was written last."""
    inst, chosen, lay = _open_char(root, flavor, account)
    acct = _select_account(lay, account)
    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    target, _, _ = _lab_char_file(acct, files, character)
    name = f"{target.realm_folder}/{target.character_folder}"
    record, error = _read_record(lay, target.path)
    return _OneCharacter(
        chosen.version, chosen.folder, acct.folder, name, record, error, _Where(inst, chosen)
    )


def _read_record(lay: layout.Layout, path: str) -> tuple[labaddon.CharDB | None, str | None]:
    try:
        return _listed(labaddon.read_char, lay, path), None
    except (labaddon.LabAddonError, OSError, ValueError) as exc:
        return None, str(exc)


def _art_character(
    account: str,
    name: str,
    record: labaddon.CharDB | None,
    error: str | None,
    version: str | None,
    store: artstore.ArtStore,
    where: _Where | None = None,
) -> ArtCharacter:
    facts, absent = _facts(record, name, version)
    return ArtCharacter(
        account=account,
        character=name,
        facts=facts,
        faction_absent=absent,
        error=error,
        slots=_resolved(facts, store, where=where),
    )


def _every_character(
    lay: layout.Layout, account: str | None
) -> list[tuple[str, str, labaddon.CharDB | None, str | None]]:
    """(account, `<Realm>/<Character>`, record, error) of every character
    folder with a `WowLab.lua`, in every account unless `account` names one."""
    acct = _select_account(lay, account).folder if account is not None else None
    grouped: dict[tuple[str, str, str], list[str]] = {}
    for f in lay.saved_variables():
        if f.scope != "character" or not _is_lab_file(f):
            continue
        if acct is not None and f.account != acct:
            continue
        key = (f.account, f.realm_folder or "", f.character_folder or "")
        grouped.setdefault(key, []).append(f.path)
    out: list[tuple[str, str, labaddon.CharDB | None, str | None]] = []
    for (acc, realm, folder), paths in sorted(grouped.items()):
        name = f"{realm}/{folder}"
        try:
            chosen = labaddon.choose_lab_file(paths)
        except labaddon.LabAddonError as exc:
            out.append((acc, name, None, str(exc)))
            continue
        if chosen is None:
            continue
        record, error = _read_record(lay, chosen)
        out.append((acc, name, record, error))
    return out


# ─── text output ─────────────────────────────────────────────────────────────

_ART_SOURCE_WORDS = {
    "pin": "your pin",
    "install": "your game folder",
    "pick": "wowlab's pick from SteamGridDB",
    "game": "SteamGridDB's top picture",
    "gradient": "the plain gradient",
}


def _picture_words(c: art.Candidate, entries: Mapping[str, artstore.ImageEntry]) -> str:
    """The picture a candidate shows, as a player sees it: its size from the
    art folder's index, else its kind; never the address only `wowlab ui`
    serves (`--json` keeps that)."""
    entry = entries.get(c.sha256) if c.sha256 is not None else None
    if entry is not None:
        return f"{entry.width}x{entry.height} picture"
    return f"{c.kind.upper()} picture" if c.kind is not None else "picture"


def _chosen_words(c: art.Candidate, entries: Mapping[str, artstore.ImageEntry]) -> str:
    if c.source == "gradient":
        return f"the {c.gradient} gradient"
    words = _ART_SOURCE_WORDS[c.source]
    if c.source == "pin" and c.key:
        words += f" for {c.key}"
    if c.sha256 is not None or c.url is not None:
        words += f" ({_picture_words(c, entries)})"
    if c.author:
        words += f", by {c.author}"
    return words


_STATE_WORDS = {
    "missing": "not yet read into wowlab's art folder",
    "stale": "no longer on SteamGridDB",
    "off": "off at this art level",
}


def _tried_words(c: art.Candidate) -> str:
    """One passed-over candidate, with why it was passed over."""
    what = _ART_SOURCE_WORDS[c.source]
    if c.source in ("pin", "pick") and c.key:
        what += f" for {c.key}" if c.source == "pin" else f" ({c.key})"
    if c.asset_id is not None:
        what += f", SteamGridDB {c.asset_type} {c.asset_id}"
    return f"{what}: {_STATE_WORDS.get(c.state, c.state)}"


def _side_words(facts: art.CharacterFacts) -> str:
    return facts.faction.capitalize() if facts.faction is not None else "side unknown"


def _say_character(
    c: ArtCharacter,
    entries: Mapping[str, artstore.ImageEntry],
    *,
    passed_over: bool = True,
) -> None:
    """One character's slots; with ``passed_over``, each candidate a slot
    passed over first, with why (`art fill` says why once, in its own
    block, and leaves them out here)."""
    _say(f"{c.character} ({_side_words(c.facts)}), account {c.account}")
    if c.error:
        _say_prose(f"Not read: {c.error}", indent="  ")
    elif c.faction_absent:
        _say_prose(f"Side unknown, so the art is neutral: {c.faction_absent}", indent="  ")
    for s in c.slots:
        _say(f"  {s.slot}: {_chosen_words(s.chosen, entries)}")
        for tried in s.candidates if passed_over else ():
            if tried == s.chosen:
                break
            _say_prose(f"passed over: {_tried_words(tried)}", indent="    ")


class _FillHint(NamedTuple):
    """What `art show --all` knows to make each `art fill` hint run as
    printed: every character folder of each account (``folders``, with or
    without a lab-addon record, since `--character` is looked up among them
    all), whether `--account` is needed (given, or more than one account),
    and the flavor folder when `--flavor` is (given, or more than one)."""

    folders: dict[str, list[str]]
    account: bool
    flavor: str | None


def _fill_hint(
    inst: install.Install,
    chosen: install.Flavor,
    lay: layout.Layout,
    account: str | None,
    flavor: str | None,
) -> _FillHint:
    accounts = lay.wtf_walk().accounts
    folders = {a.folder: [c.folder for r in a.realms for c in r.characters] for a in accounts}
    named = _given_flavor(flavor) is not None or len(inst.flavors) > 1
    return _FillHint(
        folders, account is not None or len(accounts) > 1, chosen.folder if named else None
    )


def _art_fill_command(c: ArtCharacter, hint: _FillHint) -> str:
    """The `art fill` command for ``c`` that runs as printed: the character
    folder alone unless another folder of the account has its name, then
    the account and the flavor when ``hint`` says they are needed."""
    folder = c.character.rsplit("/", 1)[-1]
    alone = hint.folders.get(c.account, []).count(folder) == 1
    words = ["wowlab art fill --character", shlex.quote(folder if alone else c.character)]
    if hint.account:
        words += ["--account", shlex.quote(c.account)]
    if hint.flavor is not None:
        words += ["--flavor", shlex.quote(hint.flavor)]
    return " ".join(words)


def _say_art_line(c: ArtCharacter, hint: _FillHint) -> None:
    """One line, never wrapped, for one character of `art show --all`: how
    many slots show a picture, how many their gradient, and the fill that
    may help."""
    head = f"{c.character} ({_side_words(c.facts)})"
    if c.error:
        _say(f"{head}: not read: {c.error}")
        return
    total = len(c.slots)
    plain = [s for s in c.slots if s.chosen.source == "gradient"]
    shown = total - len(plain)
    if not plain:
        _say(f"{head}: every slot shows a picture ({shown} of {total}).")
        return
    line = f"{head}: {shown} of {total} pictures; {len(plain)} on the gradient"
    if any(art.needs_fill(s) for s in plain):
        line += f" (`{_art_fill_command(c, hint)}` tries to fill them)"
    _say(line)


def _art_source_words(entry: artstore.ImageEntry) -> str:
    """Where a stored image came from, as `art list` and `art choices`
    print it: the player's own picture (`art add`) is "yours"."""
    return "yours" if entry.source == "player" else entry.source


def _image(entry: artstore.ImageEntry, pins: Sequence[artstore.Pin]) -> ArtImage:
    return ArtImage(
        entry=entry,
        url=art.art_url(entry),
        pinned_for=[f"{p.scope} {p.slot}" for p in pins if p.sha256 == entry.sha256],
        slots=art.listed_for(entry),
        fits=art.fits(entry),
    )


_BROWSE_STATE = {
    "stored": "already in wowlab's art folder",
    "fetched": "fetched",
    "failed": "could not be had",
    "not_fetched": "not fetched",
}


def _art_browse(slot: Slot, page: int, json_out: bool) -> None:
    """`art fill --choices`: one browse page of the slot's SteamGridDB
    pictures, fetched at level `full` only."""
    store = _art_store()
    level = store.art().level
    refused = None
    if level == "off":
        refused = "art is off (wowlab art level full turns it on)"
    elif level == "install":
        refused = "the art level is install, which takes no picture from SteamGridDB"
    result = artsgdb.browse(store, slot, page, refused=refused)
    report = ArtBrowseReport(level=level, **result.model_dump())
    if json_out:
        _emit(report)
        return
    counts = {s: sum(1 for i in report.items if i.state == s) for s in _BROWSE_STATE}
    said = ", ".join(f"{n} {_BROWSE_STATE[s]}" for s, n in counts.items() if n)
    _say(
        f"SteamGridDB's pictures for {slot}, page {page}: {len(report.items)}"
        + (f" ({said})" if said else "")
        + f"; {report.requests} request(s) of {report.limit}."
    )
    if report.problem:
        _say_prose(f"Not everything was fetched: {report.problem}.")
    for item in report.items:
        by = f" by {item.author}" if item.author else ""
        copy = ", small copy" if item.thumb else ""
        sha = f"  {item.sha256}" if item.sha256 else ""
        why = f": {item.detail}" if item.detail else ""
        _say(f"  {item.store_id}{by}: {_BROWSE_STATE[item.state]}{copy}{why}{sha}")
    if report.more:
        _say(f"More: wowlab art fill --choices --slot {slot} --page {page + 1}")


def _megabytes(n: int) -> str:
    return f"{n / 1_000_000:.1f} MB"


# ─── art ─────────────────────────────────────────────────────────────────────


@art_app.command("show", short_help="The picture each slot of a character shows, from the cache.")
@_handled
def art_show(
    character: CharacterOpt = None,
    all_characters: Annotated[
        bool,
        typer.Option("--all", help="Every character with a lab-addon record in the flavor."),
    ] = False,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """The picture each slot (background, hero banner, logo, crest, class,
    spec and race icon) of a character shows in wowlab ui, and each one it
    passed over first, with why: your pins, art from your game folder,
    wowlab's picks from SteamGridDB, SteamGridDB's top picture, then a
    gradient in the colours of the character's side. The race icon comes
    only from your game folder, and the hero banner never does. Reads
    wowlab's art folder, the character's WowLab.lua (as of your last
    logout or /reload) and the race table wowlab has downloaded for your
    game version; nothing is downloaded and nothing changes. Without
    --character, the character whose lab-addon record was written last;
    --all shows one line for every one.

    \f
    JSON: ArtShowReport."""
    if all_characters and character is not None:
        raise CliError("give --character or --all, not both", EXIT_USAGE)
    store = _art_store()
    if all_characters:
        inst, chosen, lay = _open_char(root, flavor, account)
        rows = [
            _art_character(acc, name, record, error, chosen.version, store, _Where(inst, chosen))
            for acc, name, record, error in _every_character(lay, account)
        ]
        version, folder = chosen.version, chosen.folder
        hint = _fill_hint(inst, chosen, lay, account, flavor)
    else:
        one = _one_character(root, flavor, account, character)
        version, folder = one.version, one.folder
        rows = [
            _art_character(one.account, one.name, one.record, one.error, version, store, one.where)
        ]
    report = ArtShowReport(
        level=store.art().level,
        store=str(store.root),
        flavor_folder=folder,
        version=version,
        characters=rows,
    )
    if json_out:
        _emit(report)
        return
    if report.level == "off":
        _say("Art is off (wowlab art level full turns it on): every slot shows its gradient.")
    if not rows:
        _say("No character has a lab-addon record in this flavor.")
    if all_characters:
        # One line each: the detail, with what each slot passed over, is
        # `art show --character`'s.
        for row in rows:
            _say_art_line(row, hint)
        absent = list(dict.fromkeys(r.faction_absent for r in rows if r.faction_absent))
        if absent:
            _say_prose(f"Side unknown, so that art is neutral: {absent[0]}")
        return
    entries = {e.sha256: e for e in store.index().images}
    for i, row in enumerate(rows):
        if i:
            _say()
        _say_character(row, entries)


class ArtIconsReport(_Out):
    """`wowlab art icons --json` (M25-08): every class's and race's icon
    from the game folder, for players who are not your characters: `level`,
    `store`, `flavor_folder`, `version`, `classes` and `races` (each `id`,
    `key`, `name`, `sex` for a race, `image` or `reason`), and `reason`: why
    there are none at all."""

    level: ArtLevel
    store: str
    flavor_folder: layout.FsText
    version: str | None
    classes: list[artinstall.Icon]
    races: list[artinstall.Icon]
    reason: str | None = None


@art_app.command("icons", short_help="Every class's and race's icon from your game folder.")
@_handled
def art_icons(root: RootOpt = None, flavor: FlavorOpt = None, json_out: JsonOpt = False) -> None:
    """Every class's icon, and every race's (a male and a female icon
    each), read from your game folder into wowlab's art folder, for the
    players wowlab ui shows who are not your characters. A picture
    already there is not read again; nothing is downloaded, and nothing in
    your game folder changes. It needs the game tables wowlab names fetch
    downloads. At art level off nothing is read. Race icons are matched to
    players by the game's English race names; on a game in another
    language the race shows as a word.

    \f
    JSON: ArtIconsReport."""
    inst, _ = _discover(root)
    chosen = _select_flavor(inst, flavor)
    store = _art_store()
    level = store.art().level
    reader = None if level == "off" else _art_reader(_Where(inst, chosen), store)
    if level == "off":
        icons = artinstall.Icons(reason="art is off (wowlab art level install or full turns it on)")
    elif reader is None:
        icons = artinstall.Icons(reason="the game version is not known, so no install art is read")
    else:
        icons = artinstall.every_icon(reader)
    report = ArtIconsReport(
        level=level,
        store=str(store.root),
        flavor_folder=chosen.folder,
        version=chosen.version,
        classes=icons.classes,
        races=icons.races,
        reason=icons.reason,
    )
    if json_out:
        _emit(report)
        return
    if report.reason:
        _say_prose(f"No icons: {report.reason}.")
        return
    every = report.classes + report.races
    got = [i for i in every if i.image is not None]
    _say(
        f"{len(got)} of {len(every)} class and race icons are in wowlab's art folder, "
        "from your game folder."
    )
    for icon in every:
        if icon.image is None:
            what = icon.name or icon.key
            sex = f" ({icon.sex})" if icon.sex else ""
            _say_prose(f"{what}{sex}: {icon.reason}", indent="  ")


_FILL_SOURCE = {"install": "from your game folder", "steamgriddb": "from SteamGridDB"}


def _fill_wanted(resolved: art.SlotArt, filler: art.Filler) -> list[art.Candidate]:
    """The slot's ``missing`` candidates ranked above the picture it shows
    that the filler serves: the install candidate for the install, picks
    and the game's top picture for SteamGridDB. A pin whose image is gone
    cannot be filled."""
    # A pin is SteamGridDB's to fill only when it stands for a full-size
    # picture (a small copy pinned to a large slot); `better_missing` keeps
    # no other pin.
    serves = {"install"} if filler.source == "install" else {"pin", "pick", "game"}
    return [c for c in art.better_missing(resolved) if c.source in serves]


def _art_ask(
    fillers: Sequence[art.Filler],
    facts: art.CharacterFacts,
    store: artstore.ArtStore,
    slots: Sequence[art.ArtSlot],
    where: _Where | None = None,
) -> list[art.FillOutcome]:
    """Ask each filler, in turn, for every slot where a candidate it serves
    ranks above the picture shown, resolving again before each, so a slot
    the install has just filled is never asked of SteamGridDB."""
    asked: list[art.FillOutcome] = []
    for filler in fillers:
        for resolved in _resolved(facts, store, slots, where):
            missing = _fill_wanted(resolved, filler)
            if missing:
                asked.append(filler.fill(resolved.slot, facts, missing))
    return asked


def _gradient_lines(c: ArtCharacter, slots: Sequence[art.ArtSlot]) -> list[str]:
    """For each of ``slots`` left on its gradient, why: each candidate
    before it."""
    out = []
    for s in c.slots:
        if s.slot not in slots or s.chosen.source != "gradient":
            continue
        why = [_tried_words(t) for t in s.candidates if t != s.chosen]
        out.append(f"{s.slot}: " + ("; ".join(why) if why else "nothing but the gradient"))
    return out


@art_app.command("fill", short_help="Get the missing pictures for one character's slots.")
@_handled
def art_fill(
    character: CharacterOpt = None,
    slot: ArtFillSlotOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    choices: ArtChoicesOpt = False,
    page: ArtPageOpt = 0,
    json_out: JsonOpt = False,
) -> None:
    """For each slot of a character, ask for the pictures it is missing
    that rank above the one it shows: art from your game folder first,
    then, at art level full, SteamGridDB's, only for the slots your game
    folder could not fill. What is found goes into wowlab's art folder;
    nothing in your game folder changes. At art level off nothing is
    asked. Without --character, the character whose lab-addon record was
    written last.

    With --choices and --slot, it gets the small pictures of that slot's
    SteamGridDB list instead, for the art picker: up to 20 per run, at art
    level full and with your SteamGridDB key only; --page 1 gets the next
    20, and so on.

    \f
    JSON: ArtFillReport; with --choices, ArtBrowseReport."""
    if choices:
        if character is not None or account is not None or root is not None or flavor:
            raise CliError(
                "--choices gets one slot's pictures for every character; give --slot only",
                EXIT_USAGE,
            )
        if slot is None:
            raise CliError(f"--choices needs --slot ({_SLOT_WORDS})", EXIT_USAGE)
        _art_browse(_slot(slot), page, json_out)
        return
    if page:
        raise CliError("--page goes with --choices", EXIT_USAGE)
    wanted = _art_slots(slot)
    store = _art_store()
    one = _one_character(root, flavor, account, character)
    version, folder, acc, name, record, error = one[:6]
    facts, _ = _facts(record, name, version)
    level = store.art().level
    asked: list[art.FillOutcome] = []
    if level != "off":
        every = _art_fillers(one.where)
        fillers = [f for f in every if f.source == "install"]
        if level == "full":
            fillers += [f for f in every if f.source != "install"]
        asked = _art_ask(fillers, facts, store, wanted, one.where)
    report = ArtFillReport(
        level=level,
        flavor_folder=folder,
        version=version,
        asked=asked,
        character=_art_character(acc, name, record, error, version, store, one.where),
    )
    if json_out:
        _emit(report)
        return
    left = _gradient_lines(report.character, wanted)
    if level == "off":
        _say("Art is off (wowlab art level full turns it on): nothing was asked.")
    elif not asked and not left:
        _say("Every slot already shows its best picture: nothing was asked.")
    elif not asked:
        _say("Nothing was asked: no slot has a missing picture ranked above the one it shows.")
    for outcome in asked:
        what = {
            "filled": f"added {len(outcome.added)} picture(s)",
            "nothing": "nothing new",
            "not_available": outcome.detail or "not available",
            "failed": f"failed: {outcome.detail or 'no reason given'}",
        }[outcome.state]
        _say_prose(f"{outcome.slot}, {_FILL_SOURCE[outcome.source]}: {what}")
    if left and level != "off":
        _say("Still on the gradient, and why:")
        for line in left:
            _say_prose(line, indent="  ")
    _say()
    entries = {e.sha256: e for e in store.index().images}
    _say_character(report.character, entries, passed_over=False)


def _game_label(root: Path | None, flavor: str | None) -> str | None:
    """The game label of the flavor's version, for `game:` picks; None when
    no install or no flavor is found (a side's pins and picks need none)."""
    try:
        inst, _ = _discover(root)
        chosen = _select_flavor(inst, flavor)
    except (CliError, WowlabError):
        return None
    game = bnet.game_for_version(chosen.version)
    return game.label if game else None


def _scope(
    character: str | None,
    faction: str | None,
    account: str | None,
    root: Path | None,
    flavor: str | None,
) -> str:
    """The pin scope `--character` or `--faction` names. A character is
    found as `art show` finds it, by the folder that holds its lab-addon
    record, so the pin names the folders `show` resolves; a folder with no
    record (on Forever, the retail-style twin of a character's folder) is
    refused with the folders that have one."""
    if (character is None) == (faction is None):
        raise CliError("give --character or --faction, one of them", EXIT_USAGE)
    if faction is not None:
        return art.faction_scope(_art_faction(faction))
    name = _one_character(root, flavor, account, character).name
    return art.character_scope(name)


@art_app.command("choices", short_help="What can be pinned to a slot: stored images and picks.")
@_handled
def art_choices(
    slot: ArtSlotOpt = None,
    character: CharacterOpt = None,
    faction: ArtFactionOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """What can be pinned to a slot for one character (--character) or one
    side (--faction): the images in wowlab's art folder, wowlab's picks
    from SteamGridDB for them, and the game's pictures SteamGridDB lists.
    Reads wowlab's art folder, the character's WowLab.lua (as of your last
    logout or /reload) and the race table wowlab has downloaded for your
    game version; nothing is downloaded and nothing changes.

    \f
    JSON: ArtChoicesReport."""
    chosen_slot = _slot(slot) if slot is not None else None
    store = _art_store()
    if character is not None and faction is None:
        one = _one_character(root, flavor, account, character)
        facts, _ = _facts(one.record, one.name, one.version)
        name = one.name
        scope = art.character_scope(name)
        keys = art.pick_keys(facts)
    else:
        scope = _scope(character, faction, account, root, flavor)
        game = _game_label(root, flavor)
        keys = [scope, *([f"game:{game}"] if game else []), "game:any"]
    pins = [p for p in store.art().pins if p.scope == scope]
    images = [_image(e, pins) for e in sorted(store.index().images, key=lambda e: e.order)]
    every = art.load_picks().pick
    picks = [
        p
        for key in keys
        for p in every
        if p.for_ == key and (chosen_slot is None or p.slot == chosen_slot)
    ]
    source = _art_game_source()
    listed = [g for s in _slots(slot) for g in source.choices(s)]
    report = ArtChoicesReport(
        scope=scope,
        slot=chosen_slot,
        images=images,
        picks=picks,
        game=listed,
        game_absent=None if listed else _NO_GAME_LISTS,
    )
    if json_out:
        _emit(report)
        return
    _say(f"For {scope}" + (f", slot {chosen_slot}" if chosen_slot else ""))
    _say(f"Images in wowlab's art folder: {len(images)}")
    for img in images:
        e = img.entry
        by = f", by {e.author}" if e.author else ""
        pinned = f" (pinned: {', '.join(img.pinned_for)})" if img.pinned_for else ""
        _say(f"  {e.sha256}  {e.kind} {e.width}x{e.height}, {_art_source_words(e)}{by}{pinned}")
    _say(f"wowlab's picks: {len(picks)}")
    for p in picks:
        _say(f"  {p.slot}: SteamGridDB {p.asset_type} {p.asset_id} ({p.for_}): {p.reason}")
    if not listed:
        _say_prose(f"SteamGridDB's pictures: none listed; {report.game_absent}.")


@art_app.command("pin", short_help="Pin a stored image to a slot of a character or a side.")
@_handled
def art_pin(
    image: ArtShaArg,
    slot: ArtSlotRequiredOpt,
    character: CharacterOpt = None,
    faction: ArtFactionOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Show IMAGE, an image in wowlab's art folder, in one slot of a
    character (--character) or of every character of a side (--faction),
    before anything else. It replaces that slot's pin, and a pinned image
    stays when the art folder is trimmed or cleared. A character's pin is
    kept by its realm and character folder names only, so it also applies
    to a character with the same folder names in another game version,
    game folder or account. Changes only wowlab's art folder.

    \f
    JSON: ArtPinReport."""
    chosen_slot = _slot(slot)
    scope = _scope(character, faction, account, root, flavor)
    sha = image.strip().lower()
    store = _art_store()
    before = [p for p in store.art().pins if p.scope == scope]
    after = [p for p in store.pin(scope, chosen_slot, sha).pins if p.scope == scope]
    report = ArtPinReport(scope=scope, slot=chosen_slot, changed=before != after, pins=after)
    if json_out:
        _emit(report)
        return
    _say(f"Pinned {sha} to {chosen_slot} for {scope}.")


# ─── art add (M25-04, ADR-0046) ──────────────────────────────────────────────

ART_ADD_MAX_BYTES = artsgdb.MAX_IMAGE_BYTES
"""The largest picture `art add` takes: 6 MiB, as for a SteamGridDB one."""

_ART_ADD_KINDS = "a PNG, a JPEG or a still WebP"

ArtAddImageArg = Annotated[
    str,
    typer.Argument(
        metavar="FILE",
        help="The picture: a file, or - to read it from standard input.",
    ),
]


class ArtAddReport(_Out):
    """`wowlab art add --json`: the picture stored (`image`, its source
    `player`), whether this run added it to the store (`added`; False when
    the same picture was already there), the images the size cap evicted
    to make room (`evicted`), the scope and slot it is pinned to, the
    scope's pins after, and the art level."""

    scope: str
    slot: Slot
    image: ArtImage
    added: bool
    evicted: list[str]
    pins: list[artstore.Pin]
    level: ArtLevel


def _megabytes_exact(n: int) -> str:
    return f"{n // (1024 * 1024)} MiB"


def _art_add_bytes(source: str) -> bytes:
    """The picture's bytes, read from the file `source` names or, for `-`,
    from standard input, at most `ART_ADD_MAX_BYTES` (one byte more is read
    only to tell that it is too large). A file that is not a regular one (a
    folder, a pipe, a device) is refused before anything is read from it."""
    limit = ART_ADD_MAX_BYTES
    too_large = (
        f"the picture is larger than the {_megabytes_exact(limit)} wowlab takes; "
        "save a smaller copy and add that"
    )
    if source == "-":
        stream = typer.get_binary_stream("stdin")
        if stream.isatty():
            raise CliError(
                "give the picture's file, or send the picture to standard input "
                "(wowlab art add - < picture.png)",
                EXIT_USAGE,
            )
        data = stream.read(limit + 1)
    else:
        path = Path(source).expanduser()
        try:
            # Non-blocking, so opening a named pipe does not wait for a writer.
            fd = os.open(
                path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
            )
            with os.fdopen(fd, "rb") as handle:
                if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                    raise CliError(f"{path} is not a file")
                data = handle.read(limit + 1)
        except IsADirectoryError:
            raise CliError(f"{path} is not a file") from None
        except OSError as exc:
            raise CliError(f"cannot read {path}: {exc.strerror or exc}") from None
    if len(data) > limit:
        raise CliError(too_large)
    if not data:
        raise CliError(f"the picture is empty; wowlab takes {_ART_ADD_KINDS}")
    return data


def _art_add_sniffed(data: bytes) -> imagesniff.Sniffed:
    """The sniffer's verdict on the player's picture, or why it is refused,
    in the player's words."""
    found = imagesniff.sniff(data)
    if isinstance(found, imagesniff.Sniffed):
        return found
    side = imagesniff.MAX_SIDE
    words = {
        "svg": f"an SVG picture is not taken (it can hold code); save it as {_ART_ADD_KINDS}",
        "markup": f"the file is markup, not a picture; wowlab takes {_ART_ADD_KINDS}",
        "apng": "an animated PNG is not taken; save one still frame",
        "animated-webp": "an animated WebP is not taken; save one still frame",
        "too-large": f"the picture is larger than {side} x {side} pixels; save a smaller copy",
        "unknown": f"the file is not a picture wowlab takes ({_ART_ADD_KINDS})",
    }
    reason = words.get(found.reason, f"the picture cannot be read: {found.detail}")
    raise CliError(f"not added: {reason}")


@art_app.command("add", short_help="Use your own picture in a slot of a character.")
@_handled
def art_add(
    image: ArtAddImageArg,
    slot: ArtSlotRequiredOpt,
    character: CharacterOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Keep FILE, a picture of your own, in wowlab's art folder, and pin it
    to one slot of a character (--character; default: the character you
    played last), so it shows there in place of any other picture. Takes a PNG, a JPEG or a still
    WebP, at most 4096 x 4096 pixels and 6 MiB; an SVG or an animated
    picture is refused. It replaces that slot's pin and stays when the art
    folder is trimmed or cleared while it is pinned. Changes only wowlab's
    art folder.

    \f
    JSON: ArtAddReport."""
    chosen_slot = _slot(slot)
    # The character first, so a picture is never stored for no one.
    scope = art.character_scope(_one_character(root, flavor, account, character).name)
    data = _art_add_bytes(image)
    sniffed = _art_add_sniffed(data)
    store = _art_store()
    stored, kept = store.put_pinned(data, sniffed, scope=scope, slot=chosen_slot)
    pins = [p for p in kept.pins if p.scope == scope]
    report = ArtAddReport(
        scope=scope,
        slot=chosen_slot,
        image=_image(stored.entry, pins),
        added=stored.added,
        evicted=stored.evicted,
        pins=pins,
        level=kept.level,
    )
    if json_out:
        _emit(report)
        return
    e = stored.entry
    again = "" if stored.added else " (already in wowlab's art folder)"
    _say(f"Added your {e.kind} picture, {e.width}x{e.height}{again}: {e.sha256}")
    _say(f"Pinned it to {chosen_slot} for {scope}.")
    if kept.level == "off":
        _say_prose("Art is off, so wowlab ui shows colours only (wowlab art level full).")


@art_app.command("unpin", short_help="Take away the pins of a character or a side.")
@_handled
def art_unpin(
    slot: ArtSlotOpt = None,
    character: CharacterOpt = None,
    faction: ArtFactionOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Take away the pin of one slot (--slot), or of every slot, of a
    character (--character) or a side (--faction). The image stays in
    wowlab's art folder until it is trimmed or cleared. Changes only
    wowlab's art folder.

    \f
    JSON: ArtPinReport."""
    chosen_slot = _slot(slot) if slot is not None else None
    scope = _scope(character, faction, account, root, flavor)
    store = _art_store()
    before = [p for p in store.art().pins if p.scope == scope]
    after = [p for p in store.unpin(scope, chosen_slot).pins if p.scope == scope]
    report = ArtPinReport(scope=scope, slot=chosen_slot, changed=before != after, pins=after)
    if json_out:
        _emit(report)
        return
    if not report.changed:
        _say(f"Nothing was pinned there for {scope}.")
    else:
        _say(f"Unpinned {chosen_slot or 'every slot'} for {scope}.")


@art_app.command("level", short_help="Show or set how much art wowlab ui shows.")
@_handled
def art_level(
    level: Annotated[
        str | None,
        typer.Argument(
            metavar="[LEVEL]",
            help="full (your game folder, your own pictures and SteamGridDB), install (your "
            "game folder and your own pictures) or off (gradients only). Default: show the level.",
        ),
    ] = None,
    json_out: JsonOpt = False,
) -> None:
    """Show the art level, or set it: full shows art from your game folder,
    your own pictures and SteamGridDB, install art from your game folder and
    your own pictures, off only the gradients. Changes only wowlab's art folder.

    \f
    JSON: ArtLevelReport."""
    store = _art_store()
    current = store.art().level
    if level is None:
        report = ArtLevelReport(level=current, changed=False)
    else:
        wanted = _level(level)
        if wanted != current:
            store.set_level(wanted)
        report = ArtLevelReport(level=wanted, changed=wanted != current)
    if json_out:
        _emit(report)
        return
    _say(f"Art level: {report.level}" + (" (changed)" if report.changed else ""))


@art_app.command("list", short_help="What wowlab's art folder holds, with sizes and sources.")
@_handled
def art_list(json_out: JsonOpt = False) -> None:
    """Every image in wowlab's art folder, oldest first, with its size,
    where it came from and who made it, and the pins that name it; then
    the total against the cap, and the art level. Reads only.

    \f
    JSON: ArtListReport."""
    store = _art_store()
    index = store.index()
    kept = store.art()
    images = [_image(e, kept.pins) for e in sorted(index.images, key=lambda e: e.order)]
    report = ArtListReport(
        store=str(store.root),
        level=kept.level,
        images=images,
        total_bytes=sum(e.bytes for e in index.images),
        cap_bytes=artstore.CACHE_CAP_BYTES,
        install_keys=len(index.install),
        pins=kept.pins,
    )
    if json_out:
        _emit(report)
        return
    _say_prose(
        f"{len(images)} image(s), {_megabytes(report.total_bytes)} of "
        f"{_megabytes(report.cap_bytes)}, in {report.store}; art level {report.level}.",
        keep=[report.store],
    )
    for img in images:
        e = img.entry
        by = f", by {e.author}" if e.author else ""
        pinned = f", pinned: {', '.join(img.pinned_for)}" if img.pinned_for else ""
        _say(
            f"  {e.sha256}  {e.kind} {e.width}x{e.height}, {e.bytes} bytes, "
            f"{_art_source_words(e)}{by}, added {e.added_at}{pinned}"
        )


@art_app.command("clear", short_help="Empty wowlab's art folder; pinned images stay.")
@_handled
def art_clear(
    pins: Annotated[
        bool,
        typer.Option("--pins", help="Also take away every pin, so every image goes."),
    ] = False,
    json_out: JsonOpt = False,
) -> None:
    """Remove every image from wowlab's art folder but the pinned ones, as
    the size cap does; with --pins, take every pin away first and remove
    them all. The art level stays. wowlab ui shows gradients until the art
    is filled again. The SteamGridDB game and lists wowlab keeps stay too:
    they hold no picture, a list is asked for again after 30 days, and the
    game's number does not change, so a fill after a clear asks SteamGridDB
    only for the pictures. Nothing in your game folder changes.

    \f
    JSON: ArtClearReport."""
    store = _art_store()
    result = store.clear(drop_pins=pins)
    report = ArtClearReport(store=str(store.root), result=result)
    if json_out:
        _emit(report)
        return
    kept = f"; {len(result.kept)} pinned image(s) kept" if result.kept else ""
    dropped = f"; {result.pins_dropped} pin(s) taken away" if result.pins_dropped else ""
    _say(
        f"Removed {len(result.removed)} image(s), {_megabytes(result.bytes_freed)}{kept}{dropped}."
    )


# ─── art key ─────────────────────────────────────────────────────────────────

art_key_app = typer.Typer(
    help="Your SteamGridDB key, which wowlab uses to list and download SteamGridDB's "
    "pictures of the game. Kept in wowlab's own settings folder, readable by you only; "
    "asked for in a terminal, never taken as an option.",
    no_args_is_help=True,
)
art_app.add_typer(
    art_key_app, name="key", short_help="Keep or forget your SteamGridDB key (terminal only)."
)


class ArtKeySetReport(_Out):
    """`wowlab art key set --json`: the key was kept (`saved`) in
    `key_path`. The key itself is never in the report."""

    saved: bool
    key_path: str


class ArtKeyRemoveReport(_Out):
    """`wowlab art key remove --json`: whether a kept key was removed, and
    where it was kept."""

    removed: bool
    key_path: str


def _art_key_ask() -> str:
    try:
        value = typer.prompt("SteamGridDB key", hide_input=True, err=True)
    except typer.Abort:
        raise CliError("no key was given; nothing was saved") from None
    return str(value).strip()


@art_key_app.command("set", short_help="Keep your SteamGridDB key (asked for, hidden).")
@_handled
def art_key_set(json_out: JsonOpt = False) -> None:
    """Keep the key you created in your SteamGridDB preferences, in a folder
    of its own (steamgriddb-key, in wowlab's settings folder) that holds
    nothing else, readable by you only, never in the game folder. A key kept
    by an earlier wowlab beside the SteamGridDB lists is moved there first.
    The key is asked for and not shown as you type it; it is never taken as
    an option, so it stays out of your shell history. It is never printed or
    logged, and goes only to SteamGridDB's API, never to its image server.
    Asks SteamGridDB nothing.

    \f
    JSON: ArtKeySetReport."""
    path = artsgdb.save_key(artsgdb.ApiKey(_art_key_ask()))
    report = ArtKeySetReport(saved=True, key_path=str(path))
    if json_out:
        _emit(report)
        return
    folder = _home_words(str(path.parent))
    # Doctor's words: the modes are checked on POSIX only.
    mine = ", readable by you only" if os.name == "posix" else ""
    _say_prose(
        f"Kept your SteamGridDB key in {folder}, a folder of its own that holds nothing "
        f"else{mine}. `wowlab art fill` uses it at art level full.",
        keep=[folder],
    )


@art_key_app.command("remove", short_help="Forget the kept SteamGridDB key.")
@_handled
def art_key_remove(json_out: JsonOpt = False) -> None:
    """Remove the kept SteamGridDB key from wowlab's settings folder. The
    pictures and lists already kept stay. Asks SteamGridDB nothing.

    \f
    JSON: ArtKeyRemoveReport."""
    removed = artsgdb.remove_key()
    report = ArtKeyRemoveReport(removed=removed, key_path=str(artsgdb.key_path()))
    if json_out:
        _emit(report)
        return
    _say("Removed the kept SteamGridDB key." if removed else "No SteamGridDB key is kept.")
