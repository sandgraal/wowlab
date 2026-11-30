"""artinstall: the art of a faction, race, class and spec, read from the
player's own install into the art store (M23-07; ADR-0041 (1), ADR-0033).

Six slots: ``class_icon``, ``spec_icon``, ``race_icon`` (by the race's
``ChrRaces.ClientFileString`` and the character's sex), ``crest`` and
``background`` (by faction) and ``logo`` (the game's). For each, the
candidates come from the game tables of the client's own build, with the
packaged ``art_install.toml`` saying what the tables cannot (which atlas
member is a race's icon, which picture stands for a faction). That file is
chosen by the client's version, through ``from`` (included) and ``below``
(excluded), compared part by part as numbers, as ``bnet_games.toml`` is; a
version no entry covers gets **no install art**, and nothing is guessed (the
Classic builds have no entry). Library code names no file id, flavor,
product or build (L6): ids come from the tables, or from the file as data.

An entry of the file is one of:

- ``Table.Column`` (``class_icon``, ``spec_icon``, ``background_column``):
  the column of the slot's own row (the class's ``ChrClasses`` row, the
  spec's ``ChrSpecialization`` row, the faction's ``LoadingScreens`` row);
- an atlas member, by ``UiTextureAtlasMember.CommittedName`` (matched
  without regard to case, as the client does): the member's
  ``UiTextureAtlas`` row names the texture and its size, and the member's
  ``Committed*`` box is the crop, ``[Left, Right) x [Top, Bottom)``;
- ``file:<id>``: a whole file, where no atlas holds the picture;
- ``table:<Table>.<Column>``: that column of the slot's own row (for a
  crest, the ``FactionGroup`` row whose ``InternalName`` is the faction).

A list is tried in order. An entry is passed over, with the reason kept,
when its row or member is not in the build, its file is not local, is
encrypted or does not decode, its atlas's size in the table is not the
texture's (no scale is guessed), its crop falls outside the texture, or the
picture is larger than the store takes. A slot with nothing left has no
install art, and the resolver (M23-08) takes the next source.

The texture is read through ``casc`` (read-only, L1), decoded through
``blp``, cropped by slicing its RGBA rows, encoded through ``png``, sniffed
through ``imagesniff`` and stored through ``ArtStore.put_install``, keyed by
the product, the full version, the file id and the crop. A key the store
already holds is not read or decoded again, and never replaced (L5).
"""

from __future__ import annotations

import importlib.resources
import itertools
import re
import tomllib
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from wowlab_core import blp, casc, imagesniff, png
from wowlab_core.artstore import (
    MAX_DIMENSION,
    ArtStore,
    ArtStoreError,
    Crop,
    ImageEntry,
    InstallKey,
)
from wowlab_core.errors import WowlabError

__all__ = [
    "SLOTS",
    "ArtInstall",
    "ArtInstallConfig",
    "ArtInstallError",
    "Candidate",
    "Character",
    "Faction",
    "FactionArt",
    "Files",
    "Filled",
    "InstallSlot",
    "PassedOver",
    "Range",
    "Sex",
    "TableRows",
    "Tables",
    "candidates",
    "crop_rgba",
    "load_config",
    "range_for_version",
]

InstallSlot = Literal["class_icon", "spec_icon", "race_icon", "crest", "background", "logo"]
SLOTS: tuple[InstallSlot, ...] = (
    "class_icon",
    "spec_icon",
    "race_icon",
    "crest",
    "background",
    "logo",
)
Sex = Literal["male", "female"]
Faction = Literal["alliance", "horde", "neutral"]

# The slot's own row, for a `Table.Column` or `table:` entry: which table it
# must name. `logo` has no row of its own, so it takes neither.
_OWN_TABLE: dict[InstallSlot, str] = {
    "class_icon": "ChrClasses",
    "spec_icon": "ChrSpecialization",
    "race_icon": "ChrRaces",
    "crest": "FactionGroup",
    "background": "LoadingScreens",
}
_VERSION = r"^\d+(\.\d+)*$"
_COLUMN = r"^[A-Za-z][A-Za-z0-9_]{0,63}\.[A-Za-z][A-Za-z0-9_]{0,63}$"
_MEMBER = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$"
_SEX_FIELD = "{sex}"
_DECODED_KEPT = 2  # textures kept decoded between slots (an atlas serves many)


class ArtInstallError(WowlabError):
    """``art_install.toml`` (or the text given for it) is not a file this
    reader takes."""


# ─── art_install.toml ────────────────────────────────────────────────────────


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _parts(version: str) -> tuple[int, ...] | None:
    pieces = version.split(".")
    if not all(p.isascii() and p.isdigit() for p in pieces):
        return None
    return tuple(int(p) for p in pieces)


def _entry_problem(entry: str) -> str | None:
    """Why ``entry`` is not a list entry this reader takes, or None."""
    if entry.startswith("file:"):
        rest = entry.removeprefix("file:")
        if not (rest.isascii() and rest.isdigit() and int(rest) < 1 << 31):
            return f"{entry!r}: a file entry is file:<id>, the id a whole number"
        return None
    if entry.startswith("table:"):
        rest = entry.removeprefix("table:")
        if not _matches(_COLUMN, rest):
            return f"{entry!r}: a table entry is table:<Table>.<Column>"
        return None
    if not _matches(_MEMBER, entry):
        return f"{entry!r} is neither file:<id>, table:<Table>.<Column> nor an atlas member name"
    return None


def _matches(pattern: str, text: str) -> bool:
    return re.fullmatch(pattern.strip("^$"), text) is not None


class FactionArt(_Model):
    """A faction's crest (tried in order) and its background, a
    ``LoadingScreens.ID`` read through the range's ``background_column``."""

    crest: list[str] = Field(default=[], max_length=16)
    background: int | None = Field(default=None, ge=0, lt=1 << 31)


class Range(_Model):
    """One entry of ``art_install.toml``: the client versions it covers and
    where each slot's art is for them."""

    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    label: str = Field(pattern=r"^[a-z][a-z0-9-]{0,31}$")
    from_version: str = Field(alias="from", pattern=_VERSION)
    below: str = Field(pattern=_VERSION)
    # The repository path of the entry's provenance (a derived fixture).
    evidence: str = Field(min_length=1, max_length=200)
    class_icon: str | None = Field(default=None, pattern=_COLUMN)
    spec_icon: str | None = Field(default=None, pattern=_COLUMN)
    spec_skip_class_ids: list[int] = Field(default=[], max_length=64)
    background_column: str | None = Field(default=None, pattern=_COLUMN)
    logo: list[str] = Field(default=[], max_length=16)
    race_icon: dict[str, str] = Field(default={}, max_length=256)
    faction: dict[Faction, FactionArt] = {}

    @model_validator(mode="after")
    def _check(self) -> Range:
        low, high = _parts(self.from_version), _parts(self.below)
        if low is None or high is None or not low < high:
            raise ValueError(f"range {self.label!r}: from must be below below")
        columns: tuple[tuple[InstallSlot, str | None], ...] = (
            ("class_icon", self.class_icon),
            ("spec_icon", self.spec_icon),
            ("background", self.background_column),
        )
        for slot, column in columns:
            if column is not None and column.split(".", 1)[0] != _OWN_TABLE[slot]:
                raise ValueError(
                    f"range {self.label!r}: {column} is not a column of {_OWN_TABLE[slot]}"
                )
        problems = [_entry_problem(e) for e in self.logo]
        problems += [
            f"{e!r}: the logo has no row of its own for a table entry"
            for e in self.logo
            if e.startswith("table:")
        ]
        for name, art in self.faction.items():
            problems += [_entry_problem(e) for e in art.crest]
            problems += [
                f"faction {name}: {e!r} names no column of FactionGroup"
                for e in art.crest
                if e.startswith("table:") and not e.startswith("table:FactionGroup.")
            ]
            if art.background is not None and self.background_column is None:
                problems.append(f"faction {name}: a background with no background_column")
        for client, template in self.race_icon.items():
            if not _matches(r"[A-Za-z][A-Za-z0-9_]{0,63}", client):
                problems.append(f"{client!r} is not a client string")
            if template.count(_SEX_FIELD) != 1:
                problems.append(f"race {client}: {template!r} must name {{sex}} once")
            rest = template.replace(_SEX_FIELD, "male")
            if "{" in rest or "}" in rest or _entry_problem(rest) or ":" in rest:
                problems.append(f"race {client}: {template!r} is not an atlas member template")
        found = [p for p in problems if p]
        if found:
            raise ValueError(f"range {self.label!r}: {found[0]}")
        return self

    def covers(self, version: str) -> bool:
        have, low, high = _parts(version), _parts(self.from_version), _parts(self.below)
        return have is not None and low is not None and high is not None and low <= have < high


class ArtInstallConfig(_Model):
    range: list[Range] = Field(max_length=64)

    @model_validator(mode="after")
    def _no_overlap(self) -> ArtInstallConfig:
        spans = sorted(
            (_parts(r.from_version) or (), _parts(r.below) or (), r.label) for r in self.range
        )
        for (_, high, first), (low, _, second) in itertools.pairwise(spans):
            if low < high:
                raise ValueError(f"ranges {first!r} and {second!r} overlap")
        return self


def load_config(text: str | None = None) -> ArtInstallConfig:
    """The packaged ``art_install.toml`` (or ``text``), checked."""
    if text is None:
        text = (importlib.resources.files("wowlab_core") / "art_install.toml").read_text(
            encoding="utf-8"
        )
    try:
        return ArtInstallConfig.model_validate(tomllib.loads(text))
    except tomllib.TOMLDecodeError as exc:
        raise ArtInstallError(f"art_install.toml is not TOML: {exc}") from None
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        raise ArtInstallError(f"art_install.toml: {where}: {first['msg']}") from None


def range_for_version(version: str | None, config: ArtInstallConfig | None = None) -> Range | None:
    """The entry covering a client version, or None: no install art then."""
    if version is None:
        return None
    for entry in (load_config() if config is None else config).range:
        if entry.covers(version):
            return entry
    return None


# ─── the game tables and the install's files, as this module takes them ─────


class Tables(Protocol):
    """One build's game tables, read by column name (``gamedata.rows``'
    shape: every cell text)."""

    def rows(self, name: str) -> Iterable[Mapping[str, str]]: ...


class TableRows:
    """``Tables`` over a function (``lambda name: gamedata.rows(name, build)``),
    each table read once."""

    def __init__(self, read: Callable[[str], Iterable[Mapping[str, str]]]) -> None:
        self._read = read
        self._rows: dict[str, list[Mapping[str, str]]] = {}

    def rows(self, name: str) -> list[Mapping[str, str]]:
        if name not in self._rows:
            self._rows[name] = list(self._read(name))
        return self._rows[name]


class Files(Protocol):
    """The install's files by id: ``casc.CascSource``'s ``stat`` and ``read``."""

    def stat(self, fdid: int) -> casc.CascFileStat: ...

    def read(self, fdid: int) -> memoryview: ...


# ─── the character, the candidates and the outcome ──────────────────────────


class Character(_Model):
    """What the slots are chosen by. Faction comes from ``ChrRaces.Alliance``
    (the resolver's, M23-08), never from this module."""

    class_id: int | None = None
    spec_id: int | None = None
    race_id: int | None = None
    sex: Sex | None = None
    faction: Faction | None = None


class Candidate(_Model):
    """One entry of a slot, as the tables resolve it: the texture's file id
    and, for an atlas member, the crop and the atlas's size in the table.
    ``missing`` says why the entry gives nothing (``file_id`` is then None,
    or the texture of a member whose crop does not fit it)."""

    entry: str
    file_id: int | None = None
    crop: Crop | None = None
    atlas_size: tuple[int, int] | None = None
    missing: str | None = None


class PassedOver(_Model):
    entry: str
    file_id: int | None
    reason: str


class Filled(_Model):
    """A slot's install art: the entry that gave it, its key and the stored
    image (``added`` when this call decoded and stored it), or, when
    ``image`` is None, ``reason``: why there is no install art."""

    slot: InstallSlot
    entry: str | None = None
    key: InstallKey | None = None
    image: ImageEntry | None = None
    added: bool = False
    passed_over: list[PassedOver] = []
    reason: str | None = None


def _int(text: str | None) -> int | None:
    try:
        return int((text or "").strip())
    except ValueError:
        return None


def _row(tables: Tables, table: str, column: str, value: str) -> Mapping[str, str] | None:
    """The one row whose ``column`` is ``value`` (case-insensitive for a
    name column), or None when none is or more than one is."""
    want = value.lower()
    found = [r for r in tables.rows(table) if (r.get(column) or "").lower() == want]
    return found[0] if len(found) == 1 else None


def _by_id(tables: Tables, table: str, row_id: int) -> Mapping[str, str] | None:
    found = [r for r in tables.rows(table) if _int(r.get("ID")) == row_id]
    return found[0] if len(found) == 1 else None


def _column(
    entry: str, table: str, column: str, row: Mapping[str, str] | None, what: str
) -> Candidate:
    if row is None:
        return Candidate(entry=entry, missing=f"{table} has no single row for {what}")
    if column not in row:
        return Candidate(entry=entry, missing=f"{table} has no column {column}")
    fdid = _int(row[column])
    if fdid is None or fdid <= 0:
        return Candidate(entry=entry, missing=f"{table}.{column} names no file for {what}")
    return Candidate(entry=entry, file_id=fdid)


def _member(tables: Tables, name: str) -> Candidate:
    found = [
        r
        for r in tables.rows("UiTextureAtlasMember")
        if (r.get("CommittedName") or "").lower() == name.lower()
    ]
    if not found:
        return Candidate(entry=name, missing="no atlas member of this build has that name")
    if len(found) > 1:
        return Candidate(entry=name, missing="more than one atlas member has that name")
    member = found[0]
    atlas_id = _int(member.get("UiTextureAtlasID"))
    atlas = _by_id(tables, "UiTextureAtlas", atlas_id) if atlas_id is not None else None
    if atlas is None:
        return Candidate(entry=name, missing=f"its atlas {atlas_id} is not in UiTextureAtlas")
    fdid = _int(atlas.get("FileDataID"))
    box = [_int(member.get(f"Committed{s}")) for s in ("Left", "Top", "Right", "Bottom")]
    size = (_int(atlas.get("AtlasWidth")), _int(atlas.get("AtlasHeight")))
    if fdid is None or fdid <= 0:
        return Candidate(entry=name, missing=f"its atlas {atlas_id} names no file")
    left, top, right, bottom = box
    width, height = size
    if left is None or top is None or right is None or bottom is None:
        return Candidate(entry=name, file_id=fdid, missing="its crop is not four numbers")
    if width is None or height is None:
        return Candidate(entry=name, file_id=fdid, missing="its atlas's size is not two numbers")
    if not (0 <= left < right <= width and 0 <= top < bottom <= height):
        return Candidate(
            entry=name,
            file_id=fdid,
            missing=f"its crop [{left}, {right}) x [{top}, {bottom}) is outside its "
            f"{width} x {height} atlas",
        )
    return Candidate(
        entry=name,
        file_id=fdid,
        crop=Crop(x=left, y=top, width=right - left, height=bottom - top),
        atlas_size=(width, height),
    )


def _listed(
    tables: Tables, entry: str, own: Callable[[str], Mapping[str, str] | None], what: str
) -> Candidate:
    """A list entry: ``file:``, ``table:`` (the slot's own row) or a member."""
    if entry.startswith("file:"):
        return Candidate(entry=entry, file_id=int(entry.removeprefix("file:")))
    if entry.startswith("table:"):
        table, column = entry.removeprefix("table:").split(".", 1)
        return _column(entry, table, column, own(table), what)
    return _member(tables, entry)


def candidates(
    slot: InstallSlot, character: Character, tables: Tables, entry: Range
) -> list[Candidate]:
    """A slot's candidates for one character, in the order they are tried,
    from the build's tables and the range's entry. Reads no file (pure but
    for ``tables``). An empty list: the slot has no install art."""
    if slot == "class_icon":
        if entry.class_icon is None or character.class_id is None:
            return []
        table, column = entry.class_icon.split(".", 1)
        row = _by_id(tables, table, character.class_id)
        return [_column(entry.class_icon, table, column, row, f"class {character.class_id}")]
    if slot == "spec_icon":
        if entry.spec_icon is None or character.spec_id is None:
            return []
        table, column = entry.spec_icon.split(".", 1)
        row = _by_id(tables, table, character.spec_id)
        if row is not None and _int(row.get("ClassID")) in set(entry.spec_skip_class_ids):
            return []
        return [_column(entry.spec_icon, table, column, row, f"spec {character.spec_id}")]
    if slot == "race_icon":
        if character.race_id is None or character.sex is None:
            return []
        race = _by_id(tables, "ChrRaces", character.race_id)
        if race is None:
            return []
        template = entry.race_icon.get(race.get("ClientFileString") or "")
        if template is None:
            return []
        return [_member(tables, template.replace(_SEX_FIELD, character.sex))]
    if slot == "logo":
        return [_listed(tables, e, lambda _t: None, "the logo") for e in entry.logo]
    if character.faction is None:
        return []
    art = entry.faction.get(character.faction)
    if art is None:
        return []
    if slot == "crest":
        faction = character.faction

        def own(table: str) -> Mapping[str, str] | None:
            return _row(tables, table, "InternalName", faction)

        return [_listed(tables, e, own, f"the {faction} faction") for e in art.crest]
    # background
    if art.background is None or entry.background_column is None:
        return []
    table, column = entry.background_column.split(".", 1)
    row = _by_id(tables, table, art.background)
    return [_column(entry.background_column, table, column, row, f"row {art.background}")]


# ─── reading, cropping and storing ──────────────────────────────────────────


class _PassOverError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def crop_rgba(rgba: bytes, width: int, crop: Crop) -> bytes:
    """The rows of ``crop`` cut out of ``width``-wide RGBA, by slicing."""
    left, right = crop.x * 4, (crop.x + crop.width) * 4
    line = width * 4
    return b"".join(
        rgba[y * line + left : y * line + right] for y in range(crop.y, crop.y + crop.height)
    )


class ArtInstall:
    """One client build's install art, filled into an ``ArtStore``.

    ``product`` and ``version`` are the flavor's, as ``install`` discovers
    them (they key what is stored, L5); ``files`` is the flavor's opened
    ``casc.CascSource`` (or a function opening it, called only when a slot
    has a candidate the store does not hold yet); ``tables`` the build's
    game tables."""

    def __init__(
        self,
        *,
        product: str,
        version: str | None,
        files: Files | Callable[[], Files],
        tables: Tables,
        store: ArtStore,
        config: ArtInstallConfig | None = None,
    ) -> None:
        self.product = product
        self.version = version
        self.range = range_for_version(version, config)
        self._files = files
        self._opened: Files | None = None
        self.tables = tables
        self.store = store
        self._decoded: OrderedDict[int, blp.BlpImage] = OrderedDict()

    def _source(self) -> Files:
        if self._opened is None:
            files = self._files
            self._opened = files() if callable(files) else files
        return self._opened

    def candidates(self, slot: InstallSlot, character: Character) -> list[Candidate]:
        return [] if self.range is None else candidates(slot, character, self.tables, self.range)

    def fill(self, slot: InstallSlot, character: Character) -> Filled:
        """The slot's install art, decoded into the store if it is not there.
        A table the tables' source cannot give raises that source's error
        (``gamedata.GameDataError``); the caller says so, as for any fetch."""
        if self.range is None:
            return Filled(
                slot=slot,
                reason=f"no install art: art_install.toml has no entry for version {self.version}",
            )
        found = self.candidates(slot, character)
        if not found:
            return Filled(slot=slot, reason=f"no install art: this build names none for {slot}")
        passed: list[PassedOver] = []
        for cand in found:
            if cand.missing is not None or cand.file_id is None:
                passed.append(
                    PassedOver(entry=cand.entry, file_id=cand.file_id, reason=cand.missing or "")
                )
                continue
            key = InstallKey(
                product=self.product,
                version=self.version or "",
                file_id=cand.file_id,
                crop=cand.crop,
            )
            held = self.store.install_entry(key)
            if held is not None:
                return Filled(slot=slot, entry=cand.entry, key=key, image=held, passed_over=passed)
            try:
                data, sniffed = self._picture(cand)
                stored = self.store.put_install(key, data, sniffed)
            except _PassOverError as why:
                passed.append(PassedOver(entry=cand.entry, file_id=cand.file_id, reason=why.reason))
                continue
            except ArtStoreError as exc:
                passed.append(
                    PassedOver(entry=cand.entry, file_id=cand.file_id, reason=f"not stored: {exc}")
                )
                continue
            return Filled(
                slot=slot,
                entry=cand.entry,
                key=key,
                image=stored.entry,
                added=stored.added,
                passed_over=passed,
            )
        return Filled(
            slot=slot,
            passed_over=passed,
            reason=f"no install art: every entry for {slot} was passed over",
        )

    def fill_all(self, character: Character, slots: Sequence[InstallSlot] = SLOTS) -> list[Filled]:
        return [self.fill(slot, character) for slot in slots]

    def _image(self, fdid: int, *, whole: bool) -> blp.BlpImage:
        """The decoded texture; for a ``whole`` file, one the store would
        refuse for its size is refused from the header, before decoding."""
        if fdid in self._decoded:
            self._decoded.move_to_end(fdid)
            return self._decoded[fdid]
        source = self._source()
        state = source.stat(fdid)
        if state.state != "local":
            raise _PassOverError(f"file {fdid} is {state.words}")
        try:
            data = source.read(fdid)
            if whole:
                header = blp.parse_header(data)
                if max(header.width, header.height) > MAX_DIMENSION:
                    raise _PassOverError(
                        f"file {fdid} is {header.width} x {header.height}; the store takes "
                        f"at most {MAX_DIMENSION} a side"
                    )
            image = blp.decode(data)
        except casc.EncryptedContent:
            raise _PassOverError(f"file {fdid} is encrypted") from None
        except casc.CascError as exc:
            raise _PassOverError(f"file {fdid} could not be read: {exc}") from None
        except blp.BlpError as exc:
            raise _PassOverError(f"file {fdid} is not a texture wowlab reads: {exc}") from None
        self._decoded[fdid] = image
        while len(self._decoded) > _DECODED_KEPT:
            self._decoded.popitem(last=False)
        return image

    def _picture(self, cand: Candidate) -> tuple[bytes, imagesniff.Sniffed]:
        assert cand.file_id is not None
        image = self._image(cand.file_id, whole=cand.crop is None)
        if cand.crop is None:
            if max(image.width, image.height) > MAX_DIMENSION:
                raise _PassOverError(
                    f"file {cand.file_id} is {image.width} x {image.height}; the store takes "
                    f"at most {MAX_DIMENSION} a side"
                )
            width, height, rgba = image.width, image.height, image.rgba
        else:
            if cand.atlas_size != (image.width, image.height):
                raise _PassOverError(
                    f"the atlas is {cand.atlas_size[0] if cand.atlas_size else '?'} x "
                    f"{cand.atlas_size[1] if cand.atlas_size else '?'} in the table but file "
                    f"{cand.file_id} is {image.width} x {image.height}; no scale is guessed"
                )
            crop = cand.crop
            if crop.x + crop.width > image.width or crop.y + crop.height > image.height:
                raise _PassOverError(f"the crop falls outside file {cand.file_id}")
            width, height = crop.width, crop.height
            rgba = crop_rgba(image.rgba, image.width, crop)
        try:
            data = png.encode(width, height, rgba)
        except png.PngError as exc:
            raise _PassOverError(f"file {cand.file_id} could not be made a PNG: {exc}") from None
        sniffed = imagesniff.sniff(data)
        if isinstance(sniffed, imagesniff.Refused):
            raise _PassOverError(f"the PNG of file {cand.file_id} was refused: {sniffed.detail}")
        return data, sniffed
