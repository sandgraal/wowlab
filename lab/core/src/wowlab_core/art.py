"""art: which picture each slot of a character shows in `wowlab ui` (M23-08).

ADR-0041 (1). A pure resolver: given a character's facts, the art store's
index and pins, the packaged picks and what the two art sources say, it
orders the candidates for each slot (background, hero, logo, crest, class
icon, spec icon, race icon) and names the first one whose image is in the
store:

1. the player's pins: the character's own, then its faction's;
2. the player's install (decoded into the store by the install-art reader);
3. `art_picks.toml`: SteamGridDB asset ids chosen for the character's spec,
   class, race, faction or game, most specific first;
4. the game's top-scored SteamGridDB asset for the slot;
5. a gradient for the character's faction, always there.

A slot gets only the sources it has. `hero` has no install art (the
install-art reader has no hero slot), so it starts at the picks after its
pins. `race_icon` is the install's only (`INSTALL_SLOTS`; not an
`artstore.Slot`, so it cannot be pinned, and SteamGridDB has no race
pictures): its candidates are the install's icon and then the gradient,
which for an icon means the page draws a plain tile in the side's colours.

Nothing here reads a file but the packaged picks (`load_picks`), and nothing
fetches, decodes or writes: the caller hands over the store's `IndexFile`
and `ArtFile`, and the two sources through small protocols
(`InstallArtSource`, `GameArtSource`), so the install-art reader and the
SteamGridDB client plug in without this module importing them. Until they
exist the `NoInstallArt` and `NoGameArt` stand-ins answer "nothing".

A candidate whose image is not in the store is ``missing`` (a fill may get
it), one the SteamGridDB side says is gone is ``stale`` (a pick or a top
asset that SteamGridDB no longer serves), and one the art level turns off is
``off``; each falls through to the next. ``off`` at level ``off`` is every
candidate but the gradient; at level ``install``, every SteamGridDB picture,
pinned ones included.

A SteamGridDB small copy (`ImageEntry.thumb`) is shown only in a small
slot (`THUMB_SLOTS`), pinned or not: a pin of one in a large slot stands
for the full-size picture it names, ``missing`` until a fill gets it
(M23-17).

The faction comes from the race's `ChrRaces.Alliance` (0 Alliance, 1 Horde,
anything else neutral; a Pandaren who has not chosen a side, race 24 on the
builds read, is 2), never from a race id named here (L6).
"""

from __future__ import annotations

import importlib.resources
import tomllib
from collections.abc import Iterable, Mapping, Sequence
from typing import Literal, Protocol, get_args

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from wowlab_core import labaddon, looks
from wowlab_core.artstore import ArtFile, ArtLevel, ImageEntry, ImageKind, IndexFile, Slot
from wowlab_core.errors import WowlabError

__all__ = [
    "ART_SLOTS",
    "FACTIONS",
    "INSTALL_SLOTS",
    "MAX_PICKS",
    "PICKS_FILE",
    "SLOTS",
    "SLOT_ASSET_TYPES",
    "THUMB_SLOTS",
    "ArtError",
    "ArtSlot",
    "AssetType",
    "Candidate",
    "CandidateSource",
    "CandidateState",
    "CharacterFacts",
    "Faction",
    "FillOutcome",
    "Filler",
    "GameArtSource",
    "GameAsset",
    "InstallArtSource",
    "NoGameArt",
    "NoInstallArt",
    "NotBuiltFiller",
    "Pick",
    "Picks",
    "RaceFacts",
    "Sex",
    "SlotArt",
    "art_url",
    "better_missing",
    "character_scope",
    "faction_for_alliance",
    "faction_of",
    "faction_scope",
    "fits",
    "listed_for",
    "load_picks",
    "needs_fill",
    "parse_sgdb_asset_id",
    "pick_keys",
    "pin_scopes",
    "race_facts",
    "resolve",
    "resolve_all",
    "sex_for_unit_sex",
    "sgdb_asset_id",
    "slots_for_asset",
    "store_slot_of",
]

PICKS_FILE = "art_picks.toml"

Faction = Literal["alliance", "horde", "neutral"]
Sex = Literal["male", "female"]
AssetType = Literal["hero", "grid", "logo", "icon"]
CandidateSource = Literal["pin", "install", "pick", "game", "gradient"]
CandidateState = Literal["ready", "missing", "stale", "off"]

ArtSlot = Literal["background", "hero", "logo", "crest", "class_icon", "spec_icon", "race_icon"]
"""Every slot the resolver answers: the store's (`artstore.Slot`) and
`race_icon`, which only the install has."""

SLOTS: tuple[Slot, ...] = get_args(Slot)
ART_SLOTS: tuple[ArtSlot, ...] = get_args(ArtSlot)
INSTALL_SLOTS: frozenset[ArtSlot] = frozenset(
    {"background", "logo", "crest", "class_icon", "spec_icon", "race_icon"}
)
"""The slots the install has art for (the install-art reader's); `hero`
is not one: its picture is SteamGridDB's or a pin."""
FACTIONS: tuple[Faction, ...] = get_args(Faction)

SLOT_ASSET_TYPES: Mapping[Slot, frozenset[AssetType]] = {
    "background": frozenset({"hero", "grid"}),
    "hero": frozenset({"hero", "grid"}),
    "logo": frozenset({"logo"}),
    "crest": frozenset({"logo", "icon"}),
    "class_icon": frozenset({"icon"}),
    "spec_icon": frozenset({"icon"}),
}
"""Which SteamGridDB lists a slot takes a picture from."""

THUMB_SLOTS: frozenset[Slot] = frozenset({"class_icon", "spec_icon", "crest"})
"""The slots shown small, which take a SteamGridDB list's small copy (its
`thumb`, stored with `ImageEntry.thumb`) and, failing that, the full-size
picture. Every other slot takes the full-size picture only, so a thumbnail
kept for a crest never stands in for a logo (M23-06)."""

# `ChrRaces.Alliance`: 0 Alliance, 1 Horde, 2 neither.
_ALLIANCE: Mapping[int, Faction] = {0: "alliance", 1: "horde"}
_PICK_FOR = (
    r"^(?:faction:(?:alliance|horde|neutral)|race:[A-Za-z][A-Za-z0-9_]{0,47}"
    r"|class:[A-Z][A-Z0-9_]{0,31}|spec:[1-9][0-9]{0,9}|game:[a-z][a-z0-9-]{0,31})$"
)
MAX_PICKS = 2_000


class ArtError(WowlabError):
    """The picks file cannot be read."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ─── faction ─────────────────────────────────────────────────────────────────


def faction_for_alliance(value: int | None) -> Faction:
    """The side a `ChrRaces.Alliance` value means; None and any value but 0
    and 1 are neutral."""
    return _ALLIANCE.get(value, "neutral") if value is not None else "neutral"


def faction_of(race: looks.Race) -> Faction:
    """A race's side, from its `ChrRaces` row."""
    return faction_for_alliance(race.alliance)


class RaceFacts(_Model):
    """What the art needs of one `ChrRaces` row."""

    race_id: int
    client_file_string: str
    alliance: int
    faction: Faction
    # The race's name as the table gives it (`Name_lang`; M25-08), None
    # when the cell is empty.
    name: str | None = None


def race_facts(rows: Iterable[Mapping[str, str]], race_id: int) -> RaceFacts | None:
    """Row ``race_id`` of a `ChrRaces` table (rows as `gamedata.rows` yields
    them), or None when the table has no such row. A row whose `Alliance`
    cell is not a whole number raises `ArtError`, which says so."""
    wanted = str(race_id)
    for row in rows:
        if (row.get("ID") or "").strip() != wanted:
            continue
        cell = (row.get("Alliance") or "").strip()
        try:
            alliance = int(cell)
        except ValueError:
            raise ArtError(
                f"race {race_id}'s side in the race table is {cell[:20]!r}, not a whole number"
            ) from None
        return RaceFacts(
            race_id=race_id,
            client_file_string=(row.get("ClientFileString") or "").strip(),
            alliance=alliance,
            faction=faction_for_alliance(alliance),
            name=(row.get("Name_lang") or "").strip() or None,
        )
    return None


# ─── the character ───────────────────────────────────────────────────────────


class CharacterFacts(_Model):
    """What the resolver knows of one character. ``character`` is the
    character as wowlab names it (``<Realm folder>/<Character folder>``),
    None for no particular character. ``race`` is `ChrRaces.ClientFileString`,
    ``class_file`` `ChrClasses.Filename` (as the record has it), ``game`` the
    game's label (`bnet_games.toml`) for the client's version. ``faction``
    is None while it is not known (no race recorded, no race table cached):
    then no faction pin or pick applies, and the gradient is the neutral
    one. ``sex`` is the record's body type (`sex_for_unit_sex`: `UnitSex`
    2 male; 3 female **[verify]**, only 2 has been captured,
    docs/GLOSSARY.md "Body type"), None when it is not known; the
    install's race icons are kept per sex. ``race_name`` is the race's
    `ChrRaces.Name_lang` (M25-08), the name the game shows for it, which is
    what the crew book records of another player's race: the Crew tab finds
    that race's icon through it. None with ``race``."""

    character: str | None = Field(default=None, min_length=1, max_length=100)
    faction: Faction | None = None
    sex: Sex | None = None
    race: str | None = None
    race_name: str | None = None
    race_id: int | None = None
    class_file: str | None = None
    class_id: int | None = None
    spec_id: int | None = None
    game: str | None = None


def character_scope(character: str) -> str:
    """The pin scope of one character."""
    return f"character:{character}"


def faction_scope(faction: Faction) -> str:
    """The pin scope of one side."""
    return f"faction:{faction}"


def pin_scopes(facts: CharacterFacts) -> list[str]:
    """The pin scopes that apply to a character, the first winning."""
    scopes = [character_scope(facts.character)] if facts.character else []
    if facts.faction is not None:
        scopes.append(faction_scope(facts.faction))
    return scopes


def sex_for_unit_sex(value: int | None) -> Sex | None:
    """The body type a record's `UnitSex()` value names, through the mapping
    the lab-addon reader uses (`labaddon.UNIT_SEX_TO_ENUM`: 2 to body 0,
    male; 3 to body 1, female **[verify]**: only 2 has been captured,
    docs/GLOSSARY.md "Body type"); None for any other value."""
    body = labaddon.UNIT_SEX_TO_ENUM.get(value) if value is not None else None
    if body == 0:
        return "male"
    if body == 1:
        return "female"
    return None


def pick_keys(facts: CharacterFacts) -> list[str]:
    """The `for` keys of the picks that apply, most specific first."""
    keys: list[str] = []
    if facts.spec_id is not None:
        keys.append(f"spec:{facts.spec_id}")
    if facts.class_file:
        keys.append(f"class:{facts.class_file.upper()}")
    if facts.race:
        keys.append(f"race:{facts.race}")
    if facts.faction is not None:
        keys.append(f"faction:{facts.faction}")
    if facts.game:
        keys.append(f"game:{facts.game}")
    keys.append("game:any")
    return keys


# ─── the picks file ──────────────────────────────────────────────────────────


class Pick(_Model):
    """One SteamGridDB picture chosen for a faction, race, class, spec or
    the game (``for_``, `for` in the file)."""

    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    for_: str = Field(alias="for", pattern=_PICK_FOR)
    slot: Slot
    asset_type: AssetType
    asset_id: int = Field(ge=1, le=(1 << 31) - 1)
    reason: str = Field(min_length=1, max_length=200, pattern=r"^[^\r\n]+$")

    @model_validator(mode="after")
    def _type_fits_slot(self) -> Pick:
        if self.asset_type not in SLOT_ASSET_TYPES[self.slot]:
            allowed = " or ".join(sorted(SLOT_ASSET_TYPES[self.slot]))
            raise ValueError(f"a {self.slot} pick takes a {allowed}, not a {self.asset_type}")
        return self

    @property
    def store_id(self) -> str:
        return sgdb_asset_id(self.asset_type, self.asset_id)


class Picks(_Model):
    format: Literal[1] = 1
    pick: list[Pick] = Field(default=[], max_length=MAX_PICKS)


def load_picks(text: str | None = None) -> Picks:
    """The packaged `art_picks.toml` (or ``text``)."""
    if text is None:
        text = (importlib.resources.files("wowlab_core") / PICKS_FILE).read_text(encoding="utf-8")
    try:
        return Picks.model_validate(tomllib.loads(text))
    except tomllib.TOMLDecodeError as exc:
        raise ArtError(f"{PICKS_FILE} is not TOML: {exc}") from None
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"]) or "(top level)"
        raise ArtError(f"{PICKS_FILE}: at {where}: {first['msg']}") from None


def sgdb_asset_id(asset_type: AssetType, asset_id: int) -> str:
    """The art store's ``asset_id`` for a SteamGridDB picture: its list and
    its id (``hero-12345``), since ids of two lists may be equal. The
    SteamGridDB client stores what it downloads under this name."""
    return f"{asset_type}-{asset_id}"


_ASSET_TYPES: tuple[AssetType, ...] = get_args(AssetType)


def parse_sgdb_asset_id(store_id: str | None) -> tuple[AssetType, int] | None:
    """The list and id an art store ``asset_id`` names (`sgdb_asset_id`'s
    inverse), or None when it names no SteamGridDB picture."""
    if store_id is None:
        return None
    kind, sep, number = store_id.partition("-")
    if not sep or not number.isascii() or not number.isdigit() or len(number) > 10:
        return None
    for asset_type in _ASSET_TYPES:
        if kind == asset_type:
            value = int(number)
            return (asset_type, value) if 1 <= value < (1 << 31) else None
    return None


def slots_for_asset(asset_type: AssetType) -> list[Slot]:
    """The slots whose SteamGridDB lists hold a picture of ``asset_type``."""
    return [s for s in SLOTS if asset_type in SLOT_ASSET_TYPES[s]]


def listed_for(entry: ImageEntry) -> list[Slot]:
    """The slots a stored image is offered for: a SteamGridDB picture the
    slots its list serves, any other image every slot."""
    named = parse_sgdb_asset_id(entry.asset_id) if entry.source == "steamgriddb" else None
    return list(SLOTS) if named is None else slots_for_asset(named[0])


def fits(entry: ImageEntry) -> list[Slot]:
    """The slots a stored image shows in as it is: a small copy
    (`ImageEntry.thumb`) only the small ones (`THUMB_SLOTS`) of those it
    is offered for; pinned to a large slot, it stands for the full-size
    picture, which a fill gets."""
    listed = listed_for(entry)
    return [s for s in listed if s in THUMB_SLOTS] if entry.thumb else listed


# ─── the two sources ─────────────────────────────────────────────────────────


class GameAsset(_Model):
    """A SteamGridDB picture of the game, as a cached list names it."""

    asset_type: AssetType
    asset_id: int = Field(ge=1, le=(1 << 31) - 1)
    author: str | None = None

    @property
    def store_id(self) -> str:
        return sgdb_asset_id(self.asset_type, self.asset_id)


class InstallArtSource(Protocol):
    """What the install-art reader has put in the store for a slot."""

    def find(self, slot: ArtSlot, facts: CharacterFacts) -> str | None:
        """The SHA-256 of the stored install image for the slot, or None."""
        ...


class GameArtSource(Protocol):
    """What the SteamGridDB side knows from its cached lists, offline."""

    def top(self, slot: Slot, facts: CharacterFacts) -> GameAsset | None:
        """The game's top-scored picture for the slot, or None."""
        ...

    def gone(self) -> frozenset[str]:
        """Store asset ids SteamGridDB no longer serves (`sgdb_asset_id`)."""
        ...

    def choices(self, slot: Slot) -> list[GameAsset]:
        """Every picture of the game a cached list offers for the slot."""
        ...


class NoInstallArt:
    """The install-art source until the install-art reader is built."""

    def find(self, slot: ArtSlot, facts: CharacterFacts) -> str | None:
        return None


class NoGameArt:
    """The SteamGridDB source until the SteamGridDB client is built."""

    def top(self, slot: Slot, facts: CharacterFacts) -> GameAsset | None:
        return None

    def gone(self) -> frozenset[str]:
        return frozenset()

    def choices(self, slot: Slot) -> list[GameAsset]:
        return []


# ─── resolving ───────────────────────────────────────────────────────────────


class Candidate(_Model):
    """One picture a slot may show, in the resolver's order.

    ``key`` is the pin scope (`pin`), the pick's `for` (`pick`), or None.
    ``sha256``, ``kind`` and ``url`` are set when the image is in the store
    (``url`` is the address `wowlab ui` serves it from). ``asset_type`` and
    ``asset_id`` name a SteamGridDB picture (`pick`, `game`); ``reason`` is
    the pick's. ``gradient`` is the side whose gradient a `gradient`
    candidate is."""

    source: CandidateSource
    state: CandidateState
    key: str | None = None
    sha256: str | None = None
    kind: ImageKind | None = None
    url: str | None = None
    asset_type: AssetType | None = None
    asset_id: int | None = None
    author: str | None = None
    reason: str | None = None
    gradient: Faction | None = None


class SlotArt(_Model):
    """A slot's candidates in order, and the first that is ``ready``."""

    slot: ArtSlot
    chosen: Candidate
    candidates: list[Candidate]


def art_url(entry: ImageEntry) -> str:
    """The address `wowlab ui` serves a stored image from."""
    return f"/api/art/{entry.file_name}"


class _Lookup:
    def __init__(self, index: IndexFile) -> None:
        self.by_sha = {e.sha256: e for e in index.images}
        self.by_asset: dict[tuple[str, bool], ImageEntry] = {}
        for e in sorted(index.images, key=lambda e: e.order):
            if e.source == "steamgriddb" and e.asset_id is not None:
                self.by_asset.setdefault((e.asset_id, e.thumb), e)

    def sgdb(self, store_id: str, slot: Slot) -> ImageEntry | None:
        """The stored copy of a SteamGridDB picture a slot shows: a small
        slot its thumbnail, else the full size; any other slot the full
        size only."""
        if slot in THUMB_SLOTS:
            return self.by_asset.get((store_id, True)) or self.by_asset.get((store_id, False))
        return self.by_asset.get((store_id, False))


def _stored(
    source: CandidateSource, entry: ImageEntry, level_ok: bool, **extra: object
) -> Candidate:
    return Candidate.model_validate(
        {
            "source": source,
            "state": "ready" if level_ok else "off",
            "sha256": entry.sha256,
            "kind": entry.kind,
            "url": art_url(entry),
            "author": entry.author,
            **extra,
        }
    )


def _allowed(level: ArtLevel, image_source: Literal["install", "steamgriddb"]) -> bool:
    if level == "off":
        return False
    return level == "full" or image_source == "install"


def _sgdb_candidate(
    source: CandidateSource,
    slot: Slot,
    asset_type: AssetType,
    asset_id: int,
    level: ArtLevel,
    found: _Lookup,
    gone: frozenset[str],
    **extra: object,
) -> Candidate:
    store_id = sgdb_asset_id(asset_type, asset_id)
    named = {"asset_type": asset_type, "asset_id": asset_id, **extra}
    entry = found.sgdb(store_id, slot)
    if entry is not None:
        return _stored(source, entry, _allowed(level, "steamgriddb"), **named)
    if not _allowed(level, "steamgriddb"):
        state: CandidateState = "off"
    elif store_id in gone:
        state = "stale"
    else:
        state = "missing"
    return Candidate.model_validate({"source": source, "state": state, **named})


def _pinned_thumb(
    entry: ImageEntry,
    slot: Slot,
    level: ArtLevel,
    found: _Lookup,
    gone: frozenset[str],
    scope: str,
) -> Candidate:
    """A pin of a small copy in a large slot (M23-17): the small copy is
    never shown there (as `_Lookup.sgdb` keeps it from a pick); the pin
    stands for the full-size picture it names, ready when that is stored,
    else ``missing`` (a SteamGridDB fill gets it) or ``stale``."""
    named = parse_sgdb_asset_id(entry.asset_id)
    if named is None:
        return Candidate(source="pin", state="missing", key=scope, sha256=entry.sha256)
    return _sgdb_candidate("pin", slot, named[0], named[1], level, found, gone, key=scope)


def store_slot_of(slot: ArtSlot) -> Slot | None:
    """``slot`` as the store's slot (one that can be pinned and picked),
    or None for `race_icon`."""
    for kept in SLOTS:
        if kept == slot:
            return kept
    return None


def resolve(
    slot: ArtSlot,
    facts: CharacterFacts,
    *,
    art: ArtFile,
    index: IndexFile,
    picks: Picks,
    install: InstallArtSource | None = None,
    game: GameArtSource | None = None,
) -> SlotArt:
    """One slot's candidates, in ADR-0041 (1)'s order, and the chosen one."""
    install = install if install is not None else NoInstallArt()
    game = game if game is not None else NoGameArt()
    return _resolve(slot, facts, art, _Lookup(index), picks, install, game, game.gone())


def _resolve(
    slot: ArtSlot,
    facts: CharacterFacts,
    art: ArtFile,
    found: _Lookup,
    picks: Picks,
    install: InstallArtSource,
    game: GameArtSource,
    gone: frozenset[str],
) -> SlotArt:
    level = art.level
    out: list[Candidate] = []
    # The store's slot (pins, picks, SteamGridDB); None for `race_icon`.
    store_slot = store_slot_of(slot)

    # 1. Pins: the character's, then the faction's.
    for scope in pin_scopes(facts) if store_slot is not None else ():
        for pin in art.pins:
            if pin.scope != scope or pin.slot != slot:
                continue
            entry = found.by_sha.get(pin.sha256)
            if entry is None:
                out.append(Candidate(source="pin", state="missing", key=scope, sha256=pin.sha256))
            elif entry.thumb and store_slot is not None and store_slot not in THUMB_SLOTS:
                out.append(_pinned_thumb(entry, store_slot, level, found, gone, scope))
            else:
                out.append(_stored("pin", entry, _allowed(level, entry.source), key=scope))

    # 2. The install, for a slot it has art for (`hero` has none).
    if slot in INSTALL_SLOTS:
        sha = install.find(slot, facts)
        entry = found.by_sha.get(sha) if sha is not None else None
        if entry is not None:
            out.append(_stored("install", entry, _allowed(level, "install")))
        else:
            state: CandidateState = "missing" if _allowed(level, "install") else "off"
            out.append(Candidate(source="install", state=state, sha256=sha))

    # 3. The picks, most specific first.
    for key in pick_keys(facts) if store_slot is not None else ():
        for pick in picks.pick:
            if pick.for_ == key and pick.slot == slot:
                out.append(
                    _sgdb_candidate(
                        "pick",
                        pick.slot,
                        pick.asset_type,
                        pick.asset_id,
                        level,
                        found,
                        gone,
                        key=key,
                        reason=pick.reason,
                    )
                )

    # 4. The game's top asset.
    if store_slot is not None:
        top = game.top(store_slot, facts)
        if top is not None:
            out.append(
                _sgdb_candidate(
                    "game", store_slot, top.asset_type, top.asset_id, level, found, gone
                )
            )
        else:
            state = "missing" if _allowed(level, "steamgriddb") else "off"
            out.append(Candidate(source="game", state=state))

    # 5. The gradient, always there.
    out.append(Candidate(source="gradient", state="ready", gradient=facts.faction or "neutral"))

    chosen = next(c for c in out if c.state == "ready")
    return SlotArt(slot=slot, chosen=chosen, candidates=out)


def resolve_all(
    facts: CharacterFacts,
    *,
    art: ArtFile,
    index: IndexFile,
    picks: Picks,
    install: InstallArtSource | None = None,
    game: GameArtSource | None = None,
    slots: Sequence[ArtSlot] = ART_SLOTS,
) -> list[SlotArt]:
    """Every slot of ``slots``, resolved, in that order."""
    install = install if install is not None else NoInstallArt()
    game = game if game is not None else NoGameArt()
    found = _Lookup(index)
    gone = game.gone()
    return [_resolve(s, facts, art, found, picks, install, game, gone) for s in slots]


def better_missing(resolved: SlotArt) -> list[Candidate]:
    """The ``missing`` candidates ranked above the one the slot shows, that
    a fill could get (a pin whose image is gone cannot be fetched, but the
    full-size picture a pinned small copy stands for can): the slot's own
    install art or pick, say, while a picture shared with other characters
    (the game's top asset) is shown in their place."""
    out: list[Candidate] = []
    for c in resolved.candidates:
        if c is resolved.chosen or c == resolved.chosen:
            break
        if c.state == "missing" and (c.source != "pin" or c.asset_id is not None):
            out.append(c)
    return out


def needs_fill(resolved: SlotArt) -> bool:
    """Whether a fill may help the slot: some candidate ranked above the
    one it shows is ``missing``."""
    return bool(better_missing(resolved))


# ─── filling ─────────────────────────────────────────────────────────────────


class FillOutcome(_Model):
    """What one source did for one slot in `art fill`.

    ``state``: ``filled`` (images were added, ``added`` names them),
    ``nothing`` (the source had nothing new), ``not_available`` (the source
    cannot run: not built yet, no key, the level), ``failed`` (it ran and
    failed, ``detail`` says how)."""

    source: Literal["install", "steamgriddb"]
    slot: ArtSlot
    state: Literal["filled", "nothing", "not_available", "failed"]
    detail: str | None = None
    added: list[str] = []


class Filler(Protocol):
    """A source `art fill` asks for a slot's missing pictures."""

    @property
    def source(self) -> Literal["install", "steamgriddb"]: ...

    def fill(
        self, slot: ArtSlot, facts: CharacterFacts, wanted: Sequence[Candidate]
    ) -> FillOutcome:
        """Put what it can of ``wanted`` (the slot's ``missing`` candidates
        it serves) into the art store."""
        ...


class NotBuiltFiller:
    """A source whose reader is not built yet: it fills nothing and says so."""

    def __init__(self, source: Literal["install", "steamgriddb"], detail: str) -> None:
        self._source: Literal["install", "steamgriddb"] = source
        self._detail = detail

    @property
    def source(self) -> Literal["install", "steamgriddb"]:
        return self._source

    def fill(
        self, slot: ArtSlot, facts: CharacterFacts, wanted: Sequence[Candidate]
    ) -> FillOutcome:
        return FillOutcome(
            source=self._source, slot=slot, state="not_available", detail=self._detail
        )
