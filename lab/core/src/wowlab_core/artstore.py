"""artstore: the art `wowlab ui` shows, kept under the user data directory (M23-05).

ADR-0041 (4). One folder, ``<user data>/wowlab/art/``, never in an install
(L1): it is refused, before and after it is made, when it or any folder
above it holds ``.build.info`` or ``.flavor.info``. It holds:

- ``images/<sha256>.<png|jpg|webp>``: each image once, named by the SHA-256
  of its bytes. An image is published under its name by a hard link (a
  rename that refuses an existing name, on Windows), so a name that exists
  is never replaced; one whose bytes no longer hash to its name is reported
  as damage, never repaired in place.
- ``index.json``: per image, the kind and dimensions its sniff found, its
  size in bytes, its source, author and asset id, and the order it was
  added; and the install art, each keyed by product, version, file id and
  crop. A key that is already there is never pointed at another image
  (L5): a second decode of the same key keeps the first.
- ``art.json``: the player's pins and the art level (``full``, ``install``,
  ``off``).

Both JSON files are written whole, under a temporary name beside them, then
renamed over them, as `linkstore` writes: the old file or the new one, never
half of either. Two writes at the same moment: the later rename wins.

The images are capped at ``CACHE_CAP_BYTES`` (200 MiB). After each new image
the oldest are evicted first until the total fits, and an image any pin names
is never evicted, even when the pinned images alone pass the cap.

A link is refused wherever the store would follow one: the art folder, its
``images/`` folder, either JSON file, and an image file. The folders above
the art folder are the platform's and may be links (``/var`` on macOS);
only whether they lead into an install is checked.

The store takes the sniffer's verdict (`imagesniff`, M23-04) as data, through
the `Sniffed` protocol, and does not import it. It checks that the leading
bytes are those of the kind it was told, and that the dimensions are within
ADR-0041 (3)'s 4096 by 4096, so a caller that skipped the sniff is caught.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol, TypeVar

import platformdirs
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from wowlab_core.errors import WowlabError
from wowlab_core.lookstore import LookLocationError, refuse_install
from wowlab_core.snapshot import make_private_dirs

__all__ = [
    "CACHE_CAP_BYTES",
    "MAX_ART_BYTES",
    "MAX_DIMENSION",
    "MAX_IMAGES",
    "MAX_IMAGE_BYTES",
    "MAX_INDEX_BYTES",
    "MAX_PINS",
    "ArtFile",
    "ArtLevel",
    "ArtStore",
    "ArtStoreError",
    "Crop",
    "ImageEntry",
    "ImageKind",
    "ImageSource",
    "IndexFile",
    "InstallArt",
    "InstallKey",
    "Pin",
    "Slot",
    "Sniffed",
    "Stored",
    "default_root",
]

CACHE_CAP_BYTES = 200 * 1024 * 1024
# A decoded install image (a 4096 x 4096 PNG at worst) can be larger than
# ADR-0041 (3)'s 6 MiB for a fetched one; the fetcher keeps its own cap.
MAX_IMAGE_BYTES = 32 * 1024 * 1024
MAX_DIMENSION = 4096
MAX_IMAGES = 20_000
MAX_PINS = 1_000
MAX_INDEX_BYTES = 8 * 1024 * 1024
MAX_ART_BYTES = 256 * 1024

ImageKind = Literal["png", "jpeg", "webp"]
ImageSource = Literal["install", "steamgriddb"]
ArtLevel = Literal["full", "install", "off"]
Slot = Literal["background", "hero", "logo", "crest", "class_icon", "spec_icon"]

_EXTENSION: dict[str, str] = {"png": "png", "jpeg": "jpg", "webp": "webp"}
_SHA_RE = re.compile(r"[0-9a-f]{64}")
_INDEX = "index.json"
_ART = "art.json"
_IMAGES = "images"
_WINDOWS = os.name == "nt"
_SHA = Field(pattern=r"^[0-9a-f]{64}$")
_TEXT = Field(min_length=1, max_length=200)
_M = TypeVar("_M", bound=BaseModel)


class ArtStoreError(WowlabError):
    """The art store cannot be read or written, or refused what it was given."""


class Sniffed(Protocol):
    """What the image sniffer found (M23-04's result, taken as data)."""

    @property
    def kind(self) -> ImageKind: ...
    @property
    def width(self) -> int: ...
    @property
    def height(self) -> int: ...


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Crop(_Model):
    """A rectangle of the decoded texture, in pixels (an atlas member)."""

    x: int = Field(ge=0, le=1 << 16)
    y: int = Field(ge=0, le=1 << 16)
    width: int = Field(ge=1, le=1 << 16)
    height: int = Field(ge=1, le=1 << 16)


class InstallKey(_Model):
    """One piece of install art: the product and full version it was read
    from (discovered, never named here: L6), the texture's file id and the
    crop, if any."""

    product: str = Field(pattern=r"^[A-Za-z0-9_]{1,32}$")
    version: str = Field(pattern=r"^[A-Za-z0-9._-]{1,48}$")
    file_id: int = Field(ge=0, le=(1 << 32) - 1)
    crop: Crop | None = None


class ImageEntry(_Model):
    """One stored image."""

    sha256: str = _SHA
    kind: ImageKind
    width: int = Field(ge=1, le=MAX_DIMENSION)
    height: int = Field(ge=1, le=MAX_DIMENSION)
    bytes: int = Field(ge=1, le=MAX_IMAGE_BYTES)
    source: ImageSource
    author: str | None = Field(default=None, min_length=1, max_length=200)
    asset_id: str | None = Field(default=None, min_length=1, max_length=64)
    added_at: str = Field(min_length=1, max_length=40)
    order: int = Field(ge=0)

    @property
    def file_name(self) -> str:
        return f"{self.sha256}.{_EXTENSION[self.kind]}"


class InstallArt(_Model):
    key: InstallKey
    sha256: str = _SHA


class IndexFile(_Model):
    format: Literal[1] = 1
    next_order: int = Field(default=0, ge=0)
    images: list[ImageEntry] = Field(default=[], max_length=MAX_IMAGES)
    install: list[InstallArt] = Field(default=[], max_length=MAX_IMAGES)


class Pin(_Model):
    """The image the player chose for one slot. ``scope`` is what the pin
    applies to (a character or a faction), as the `art` commands name it."""

    scope: str = _TEXT
    slot: Slot
    sha256: str = _SHA


class ArtFile(_Model):
    format: Literal[1] = 1
    level: ArtLevel = "full"
    pins: list[Pin] = Field(default=[], max_length=MAX_PINS)


class Stored(_Model):
    """The outcome of a put: the entry kept, whether this call added it,
    and the images evicted to keep under the cap."""

    entry: ImageEntry
    added: bool
    evicted: list[str]


def default_root() -> Path:
    """``<user data dir>/wowlab/art``."""
    return platformdirs.user_data_path("wowlab") / "art"


def _now_text(now: datetime | None) -> str:
    return (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _check_bytes(data: bytes, sniffed: Sniffed) -> ImageKind:
    kind = sniffed.kind
    if kind not in _EXTENSION:
        raise ArtStoreError(f"{kind!r} is not an image kind the store keeps")
    for name, value in (("width", sniffed.width), ("height", sniffed.height)):
        if not isinstance(value, int) or not 1 <= value <= MAX_DIMENSION:
            raise ArtStoreError(f"an image {name} of {value!r} is outside 1 to {MAX_DIMENSION}")
    if not data:
        raise ArtStoreError("an empty image is not stored")
    if len(data) > MAX_IMAGE_BYTES:
        raise ArtStoreError(f"an image over {MAX_IMAGE_BYTES} bytes is not stored")
    leading = {
        "png": data.startswith(b"\x89PNG\r\n\x1a\n"),
        "jpeg": data.startswith(b"\xff\xd8\xff"),
        "webp": data[:4] == b"RIFF" and data[8:12] == b"WEBP",
    }[kind]
    if not leading:
        raise ArtStoreError(f"the bytes do not start as a {kind} image does")
    return kind


class ArtStore:
    """The art store in one folder (default: ``default_root()``)."""

    def __init__(self, root: Path | None = None, *, cap_bytes: int = CACHE_CAP_BYTES) -> None:
        self._root = Path(root) if root is not None else default_root()
        if cap_bytes < 0:
            raise ValueError("cap_bytes must not be negative")
        self._cap = cap_bytes

    @property
    def root(self) -> Path:
        return self._root

    @property
    def images_dir(self) -> Path:
        return self._root / _IMAGES

    # ─── location ──────────────────────────────────────────────────────────

    def _refuse_install(self) -> None:
        try:
            refuse_install(self._root, "the art store and its images")
        except LookLocationError as exc:
            raise ArtStoreError(str(exc)) from None

    @staticmethod
    def _refuse_link(path: Path, *, folder: bool) -> bool:
        """True when ``path`` exists. Raises for a link, or for the wrong
        kind of entry there."""
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise ArtStoreError(f"{path}: {exc.strerror or exc}") from exc
        if stat.S_ISLNK(st.st_mode) or (
            getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        ):
            raise ArtStoreError(f"{path} is a link; the art store never follows one")
        wanted = stat.S_ISDIR(st.st_mode) if folder else stat.S_ISREG(st.st_mode)
        if not wanted:
            what = "a folder" if folder else "a regular file"
            raise ArtStoreError(f"{path} is not {what}")
        return True

    def _checked_folders(self) -> bool:
        """Refuse an install and links; True when the store exists."""
        self._refuse_install()
        if not self._refuse_link(self._root, folder=True):
            return False
        self._refuse_link(self.images_dir, folder=True)
        return True

    def _make_folders(self) -> None:
        self._checked_folders()
        try:
            make_private_dirs(self.images_dir)
        except OSError as exc:
            raise ArtStoreError(f"{self.images_dir}: {exc.strerror or exc}") from exc
        self._checked_folders()

    # ─── bounded reads ─────────────────────────────────────────────────────

    def _read_file(self, path: Path, limit: int) -> bytes | None:
        """The file's bytes, or None when there is none. A link, a
        non-regular file or a file over ``limit`` is refused."""
        if not self._refuse_link(path, folder=False):
            return None
        try:
            fd = os.open(
                path,
                os.O_RDONLY
                | getattr(os, "O_NONBLOCK", 0)
                | getattr(os, "O_BINARY", 0)
                | getattr(os, "O_NOFOLLOW", 0),
            )
        except FileNotFoundError:
            return None
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise ArtStoreError(f"{path} is a link; the art store never follows one") from None
            raise ArtStoreError(f"{path}: {exc.strerror or exc}") from exc
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise ArtStoreError(f"{path} is not a regular file")
            if st.st_size > limit:
                raise ArtStoreError(f"{path} is over the {limit}-byte limit")
            chunks: list[bytes] = []
            total = 0
            while total <= limit:
                chunk = os.read(fd, limit + 1 - total)
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
        except OSError as exc:
            raise ArtStoreError(f"{path}: {exc.strerror or exc}") from exc
        finally:
            os.close(fd)
        data = b"".join(chunks)
        if len(data) > limit:
            raise ArtStoreError(f"{path} is over the {limit}-byte limit")
        return data

    def _read_model(self, name: str, model: type[_M], limit: int) -> _M | None:
        data = self._read_file(self._root / name, limit)
        if data is None:
            return None
        try:
            return model.model_validate_json(data)
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(p) for p in first["loc"]) or "(top level)"
            raise ArtStoreError(
                f"{self._root / name} is not an art store file ({exc.error_count()} problem(s); "
                f"first at {where}: {first['msg']})"
            ) from None

    # ─── writes ────────────────────────────────────────────────────────────

    def _write_json(self, name: str, model: BaseModel, limit: int) -> None:
        """Write ``name`` whole: a temporary file beside it, renamed over it."""
        text = json.dumps(model.model_dump(mode="json"), indent=1, ensure_ascii=True) + "\n"
        data = text.encode("ascii")
        if len(data) > limit:
            raise ArtStoreError(f"{name} would pass its {limit}-byte limit")
        self._make_folders()
        path = self._root / name
        self._refuse_link(path, folder=False)
        temporary = self._root / f".{name}.{uuid.uuid4().hex}.tmp"
        try:
            with temporary.open("xb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            temporary.replace(path)
        except OSError as exc:
            temporary.unlink(missing_ok=True)
            raise ArtStoreError(f"{path}: {exc.strerror or exc}") from exc

    def _publish(self, path: Path, data: bytes) -> None:
        """Put ``data`` at ``path`` without ever replacing what is there.
        A name already there must already hold these bytes."""
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("xb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            if _WINDOWS:
                temporary.rename(path)  # refuses an existing name on Windows
            else:
                os.link(temporary, path)  # refuses an existing name
        except FileExistsError:
            pass
        except OSError as exc:
            raise ArtStoreError(f"{path}: {exc.strerror or exc}") from exc
        finally:
            temporary.unlink(missing_ok=True)
        self._verified(path, hashlib.sha256(data).hexdigest())

    def _verified(self, path: Path, sha: str) -> bytes:
        data = self._read_file(path, MAX_IMAGE_BYTES)
        if data is None:
            raise ArtStoreError(f"{path} is missing")
        if hashlib.sha256(data).hexdigest() != sha:
            raise ArtStoreError(
                f"{path} does not hold the image its name says; the art store is damaged "
                "(clear it and fill it again)"
            )
        return data

    # ─── reading ───────────────────────────────────────────────────────────

    def index(self) -> IndexFile:
        """The index. No store: an empty one, and nothing is created."""
        if not self._checked_folders():
            return IndexFile()
        return self._read_model(_INDEX, IndexFile, MAX_INDEX_BYTES) or IndexFile()

    def art(self) -> ArtFile:
        """The pins and the art level. No file: no pins, level ``full``."""
        if not self._checked_folders():
            return ArtFile()
        return self._read_model(_ART, ArtFile, MAX_ART_BYTES) or ArtFile()

    def entry(self, sha256: str) -> ImageEntry | None:
        return next((e for e in self.index().images if e.sha256 == sha256), None)

    def install_entry(self, key: InstallKey) -> ImageEntry | None:
        """The image stored for one piece of install art, if any."""
        index = self.index()
        sha = next((a.sha256 for a in index.install if a.key == key), None)
        if sha is None:
            return None
        return next((e for e in index.images if e.sha256 == sha), None)

    def read_image(self, sha256: str) -> tuple[ImageEntry, bytes] | None:
        """An image's entry and bytes, checked against its name; None when
        the index does not list it or its file is gone."""
        if not _SHA_RE.fullmatch(sha256):
            raise ArtStoreError(f"{sha256!r} is not an image name")
        found = self.entry(sha256)
        if found is None:
            return None
        path = self.images_dir / found.file_name
        if not self._refuse_link(path, folder=False):
            return None
        return found, self._verified(path, sha256)

    def total_bytes(self) -> int:
        return sum(e.bytes for e in self.index().images)

    # ─── putting images ────────────────────────────────────────────────────

    def put(
        self,
        data: bytes,
        sniffed: Sniffed,
        *,
        source: ImageSource,
        author: str | None = None,
        asset_id: str | None = None,
        now: datetime | None = None,
    ) -> Stored:
        """Store ``data``, an image the sniffer passed as ``sniffed``. An
        image already stored is kept as it is. Evicts to the cap after."""
        index, entry, added = self._put(data, sniffed, source, author, asset_id, now)
        return self._finish(index, entry, added)

    def put_install(
        self,
        key: InstallKey,
        data: bytes,
        sniffed: Sniffed,
        *,
        now: datetime | None = None,
    ) -> Stored:
        """Store a piece of decoded install art under ``key``. A key already
        stored keeps the image it has (L5): ``added`` is False and ``data``
        is not written."""
        current = self.index()
        existing = next((a.sha256 for a in current.install if a.key == key), None)
        if existing is not None:
            kept = next((e for e in current.images if e.sha256 == existing), None)
            if kept is not None:
                return Stored(entry=kept, added=False, evicted=[])
        index, entry, added = self._put(
            data, sniffed, "install", None, str(key.file_id), now, index=current
        )
        install = [a for a in index.install if a.key != key]
        install.append(InstallArt(key=key, sha256=entry.sha256))
        index = index.model_copy(update={"install": install})
        return self._finish(index, entry, added)

    def _put(
        self,
        data: bytes,
        sniffed: Sniffed,
        source: ImageSource,
        author: str | None,
        asset_id: str | None,
        now: datetime | None,
        *,
        index: IndexFile | None = None,
    ) -> tuple[IndexFile, ImageEntry, bool]:
        kind = _check_bytes(data, sniffed)
        sha = hashlib.sha256(data).hexdigest()
        index = self.index() if index is None else index
        kept = next((e for e in index.images if e.sha256 == sha), None)
        if kept is not None:
            if kept.kind != kind:
                raise ArtStoreError(f"image {sha} is stored as {kept.kind}, not {kind}")
            self._make_folders()
            self._publish(self.images_dir / kept.file_name, data)  # restores a lost file
            return index, kept, False
        if len(index.images) >= MAX_IMAGES:
            raise ArtStoreError(f"the art store keeps at most {MAX_IMAGES} images")
        try:
            entry = ImageEntry(
                sha256=sha,
                kind=kind,
                width=sniffed.width,
                height=sniffed.height,
                bytes=len(data),
                source=source,
                author=author,
                asset_id=asset_id,
                added_at=_now_text(now),
                order=index.next_order,
            )
        except ValidationError as exc:
            raise ArtStoreError(
                f"the image's record is refused: {exc.errors()[0]['msg']}"
            ) from None
        self._make_folders()
        self._publish(self.images_dir / entry.file_name, data)
        index = index.model_copy(
            update={"images": [*index.images, entry], "next_order": index.next_order + 1}
        )
        return index, entry, True

    def _finish(self, index: IndexFile, entry: ImageEntry, added: bool) -> Stored:
        index, evicted = self._evicted(index, self._pinned())
        self._write_json(_INDEX, index, MAX_INDEX_BYTES)
        self._remove(evicted)
        gone = [e.sha256 for e in evicted]
        if entry.sha256 in gone:  # only when the cap is smaller than the image
            added = False
        return Stored(entry=entry, added=added, evicted=gone)

    # ─── the cap ───────────────────────────────────────────────────────────

    def _pinned(self) -> set[str]:
        return {p.sha256 for p in self.art().pins}

    def _evicted(self, index: IndexFile, pinned: set[str]) -> tuple[IndexFile, list[ImageEntry]]:
        """The index without the oldest unpinned images that take it past
        the cap, and those images."""
        total = sum(e.bytes for e in index.images)
        evicted: list[ImageEntry] = []
        for candidate in sorted(index.images, key=lambda e: e.order):
            if total <= self._cap:
                break
            if candidate.sha256 in pinned:
                continue
            evicted.append(candidate)
            total -= candidate.bytes
        if not evicted:
            return index, []
        gone = {e.sha256 for e in evicted}
        return (
            index.model_copy(
                update={
                    "images": [e for e in index.images if e.sha256 not in gone],
                    "install": [a for a in index.install if a.sha256 not in gone],
                }
            ),
            evicted,
        )

    def _remove(self, entries: Iterable[ImageEntry]) -> None:
        for entry in entries:
            path = self.images_dir / entry.file_name
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                raise ArtStoreError(f"{path}: {exc.strerror or exc}") from exc

    def evict(self) -> list[str]:
        """Evict to the cap now (after unpinning, say); the names evicted."""
        if not self._checked_folders():
            return []
        index, evicted = self._evicted(self.index(), self._pinned())
        if evicted:
            self._write_json(_INDEX, index, MAX_INDEX_BYTES)
            self._remove(evicted)
        return [e.sha256 for e in evicted]

    # ─── pins and the level ────────────────────────────────────────────────

    def set_level(self, level: ArtLevel) -> ArtFile:
        if level not in ("full", "install", "off"):
            raise ArtStoreError(f"{level!r} is not an art level (full, install or off)")
        art = self.art().model_copy(update={"level": level})
        self._write_json(_ART, art, MAX_ART_BYTES)
        return art

    def pin(self, scope: str, slot: Slot, sha256: str) -> ArtFile:
        """Pin a stored image to ``slot`` for ``scope``, replacing that
        slot's pin. The image must be stored."""
        if self.entry(sha256) is None:
            raise ArtStoreError(f"image {sha256!r} is not in the art store")
        art = self.art()
        try:
            new = Pin(scope=scope, slot=slot, sha256=sha256)
        except ValidationError as exc:
            raise ArtStoreError(f"the pin is refused: {exc.errors()[0]['msg']}") from None
        pins = [p for p in art.pins if (p.scope, p.slot) != (scope, slot)] + [new]
        if len(pins) > MAX_PINS:
            raise ArtStoreError(f"the art store keeps at most {MAX_PINS} pins")
        art = art.model_copy(update={"pins": pins})
        self._write_json(_ART, art, MAX_ART_BYTES)
        return art

    def unpin(self, scope: str, slot: Slot | None = None) -> ArtFile:
        """Drop ``scope``'s pin for ``slot``, or every pin of ``scope``. The
        image stays until the cap evicts it."""
        art = self.art()
        pins = [p for p in art.pins if not (p.scope == scope and slot in (None, p.slot))]
        art = art.model_copy(update={"pins": pins})
        self._write_json(_ART, art, MAX_ART_BYTES)
        return art
