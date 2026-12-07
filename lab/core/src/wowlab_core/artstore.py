"""artstore: the art `wowlab ui` shows, kept under the user data directory (M23-05).

ADR-0041 (4). One folder, ``<user data>/wowlab/art/``, never in an install
(L1): it is refused, before and after it is made, when it or any folder
above it holds ``.build.info`` or ``.flavor.info``. It holds:

- ``images/<sha256>.<png|jpg|webp>``: each image once, named by the SHA-256
  of its bytes. An image is written whole to a temporary file, then takes
  its name by a hard link (a rename that refuses an existing name, on
  Windows; a rename onto an absent name, under the lock, on a volume without
  hard links), so a name never holds part of an image and a good one is
  never replaced. A name whose bytes do not hash to it (cut short by a
  crash, or damaged) is reported when read; a put of the right bytes
  removes it, when it is the store's own regular file with no other hard
  link, and publishes again. A name is the hash of the only bytes it may
  hold, so no key's image changes (L5).
- ``index.json``: per image, the kind and dimensions its sniff found, its
  size in bytes, its source, author and asset id, and the order it was
  added; and the install art, each keyed by product, version, file id and
  crop. A key that is already there is never pointed at another image
  (L5): a second decode of the same key keeps the first.
- ``art.json``: the player's pins and the art level (``full``, ``install``,
  ``off``).
- ``.lock``: an advisory lock between processes, with a reentrant lock per
  store folder within one, held around every change, so two changes at
  once (a pin and an eviction, two fills) never lose one another's update.
  A put indexes its image in the index as it is when the put ends, read
  again under the lock, so even a change made inside another is kept.

Both JSON files are written whole, under a temporary name beside them, then
renamed over them, as `linkstore` writes: the old file or the new one, never
half of either. Each is validated again before it is written, so a file the
store wrote is always one it can read back.

The images are capped at ``CACHE_CAP_BYTES`` (200 MB) and ``MAX_IMAGES``.
After each new image the oldest are evicted first until both fit, and an
image any pin names is never evicted, even when the pinned images alone pass
the byte cap (``MAX_PINS`` is below ``MAX_IMAGES``, so the count always
fits). The install rows are bounded the same way: past ``MAX_INSTALL`` the
oldest row is dropped, and one image keeps at most ``MAX_INSTALL_PER_IMAGE``
keys (the same texture across many patches), its oldest dropped first. A
dropped row forgets a key; it never points the key at another image. Every
field is bounded, so a full index stays under ``MAX_INDEX_BYTES``.
Every put and `evict()`, holding the lock outermost, also sweep any file in
``images/`` the index does not list and any temporary file left by a write
that was interrupted, so nothing outside the index escapes the cap.
`clear()` (M23-08, `wowlab art clear`) empties the store by the same rule:
every image but a pinned one, or every image once the pins are dropped.

A link is refused wherever the store would follow one: the art folder, its
``images/`` folder, either JSON file, the lock and an image file. A file is
read only if the file opened is the one checked (same device and inode) and
has no other hard link, so neither a swap between the check and the open
nor a hard link to a file outside the store is served. The folders above
the art folder are the platform's and may be links (``/var`` on macOS);
only whether they lead into an install is checked.

The store takes the sniffer's verdict (`imagesniff`, M23-04) as data, through
the `Sniffed` protocol, and does not import it. It checks that the leading
bytes are those of the kind it was told, and that the dimensions are within
ADR-0041 (3)'s 4096 by 4096, so a caller that skipped the sniff is caught.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import re
import stat
import sys
import threading
import uuid
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol, TypeVar

import platformdirs
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from wowlab_core.errors import WowlabError
from wowlab_core.lookstore import LookLocationError, refuse_install
from wowlab_core.snapshot import make_private_dirs

if sys.platform == "win32":
    import msvcrt

    def _lock_fd(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_LOCK, 1)

    def _unlock_fd(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock_fd(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX)

    def _unlock_fd(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


__all__ = [
    "CACHE_CAP_BYTES",
    "MAX_ART_BYTES",
    "MAX_DIMENSION",
    "MAX_IMAGES",
    "MAX_IMAGE_BYTES",
    "MAX_INDEX_BYTES",
    "MAX_INSTALL",
    "MAX_INSTALL_PER_IMAGE",
    "MAX_PINS",
    "ArtFile",
    "ArtLevel",
    "ArtStore",
    "ArtStoreError",
    "Cleared",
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

CACHE_CAP_BYTES = 200_000_000  # ADR-0041 (4): 200 MB
# A decoded install image (a 4096 x 4096 PNG at worst) can be larger than
# ADR-0041 (3)'s 6 MiB for a fetched one; the fetcher keeps its own cap.
MAX_IMAGE_BYTES = 32 * 1024 * 1024
MAX_DIMENSION = 4096
MAX_IMAGES = 5_000
MAX_INSTALL = 5_000
MAX_INSTALL_PER_IMAGE = 8
MAX_PINS = 1_000
# A full index at every field's maximum encodes to about 10 MiB
# (test_a_full_index_at_every_maximum_fits_its_limit).
MAX_INDEX_BYTES = 16 * 1024 * 1024
# A full art.json at every field's maximum encodes to about 1.6 MiB
# (test_a_full_art_file_at_every_maximum_fits_its_limit).
MAX_ART_BYTES = 2 * 1024 * 1024

ImageKind = Literal["png", "jpeg", "webp"]
# "player": the player's own file, stored by `wowlab art add` (M25-04, ADR-0046).
ImageSource = Literal["install", "steamgriddb", "player"]
ArtLevel = Literal["full", "install", "off"]
Slot = Literal["background", "hero", "logo", "crest", "class_icon", "spec_icon"]

_EXTENSION: dict[str, str] = {"png": "png", "jpeg": "jpg", "webp": "webp"}
_SHA_RE = re.compile(r"[0-9a-f]{64}")
# The names the store makes, and so the only names its sweep removes.
_IMAGE_NAME = re.compile(r"[0-9a-f]{64}\.(?:png|jpg|webp)")
_IMAGE_TEMPORARY = re.compile(r"\.[0-9a-f]{64}\.(?:png|jpg|webp)\.[0-9a-f]{32}\.tmp")
_JSON_TEMPORARY = re.compile(r"\.(?:index|art)\.json\.[0-9a-f]{32}\.tmp")
_INDEX = "index.json"
_ART = "art.json"
_LOCK = ".lock"
_IMAGES = "images"
_WINDOWS = os.name == "nt"
# POSIX: what a volume without hard links (exFAT, some network shares) says.
_NO_HARD_LINKS = frozenset({errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS})
_SHA = Field(pattern=r"^[0-9a-f]{64}$")
_M = TypeVar("_M", bound=BaseModel)


class ArtStoreError(WowlabError):
    """The art store cannot be read or written, or refused what it was given."""


class _DamagedImageError(ArtStoreError):
    """An image file's bytes do not hash to its name."""


class _UnreadableFileError(ArtStoreError):
    """``index.json`` or ``art.json`` is not a file the store can read back."""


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
    from (discovered, never named here: L6), the texture's file id, the
    crop, if any, and the trim, if any: ``opaque`` is the picture cut to the
    box its opaque pixels fill (a loading screen's letterbox bands removed,
    M23-07). A key written before ``trim`` existed reads as ``None``."""

    product: str = Field(pattern=r"^[A-Za-z0-9_]{1,32}$")
    version: str = Field(pattern=r"^[A-Za-z0-9._-]{1,48}$")
    file_id: int = Field(ge=0, le=(1 << 32) - 1)
    crop: Crop | None = None
    trim: Literal["opaque"] | None = None


class ImageEntry(_Model):
    """One stored image."""

    sha256: str = _SHA
    kind: ImageKind
    width: int = Field(ge=1, le=MAX_DIMENSION)
    height: int = Field(ge=1, le=MAX_DIMENSION)
    bytes: int = Field(ge=1, le=MAX_IMAGE_BYTES)
    source: ImageSource
    author: str | None = Field(default=None, min_length=1, max_length=100)
    asset_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,32}$")
    # M23-06: a SteamGridDB list's small copy of the picture ``asset_id``
    # names (its `thumb`), kept for a small slot; the resolver never shows
    # it in a large one.
    thumb: bool = False
    added_at: str = Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
    order: int = Field(ge=0, le=1 << 53)

    @property
    def file_name(self) -> str:
        return f"{self.sha256}.{_EXTENSION[self.kind]}"


class InstallArt(_Model):
    key: InstallKey
    sha256: str = _SHA


class IndexFile(_Model):
    format: Literal[1] = 1
    next_order: int = Field(default=0, ge=0, le=1 << 53)
    images: list[ImageEntry] = Field(default=[], max_length=MAX_IMAGES)
    install: list[InstallArt] = Field(default=[], max_length=MAX_INSTALL)


class Pin(_Model):
    """The image the player chose for one slot. ``scope`` is what the pin
    applies to (a character or a faction), as the `art` commands name it."""

    scope: str = Field(min_length=1, max_length=120)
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


class Cleared(_Model):
    """The outcome of a clear: the images removed, the pinned images kept,
    the bytes freed, how many pins were dropped (``--pins``), and whether an
    unreadable index or pins file was replaced by an empty one."""

    removed: list[str]
    kept: list[str]
    bytes_freed: int
    pins_dropped: int
    index_replaced: bool = False
    art_replaced: bool = False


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


class _Held:
    """This process's hold on one store folder's lock."""

    def __init__(self) -> None:
        self.rlock = threading.RLock()
        self.depth = 0
        self.fd: int | None = None


_REGISTRY = threading.Lock()
_HELD: dict[str, _Held] = {}


def _is_link(st: os.stat_result) -> bool:
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & reparse)


def _with_install_row(install: list[InstallArt], row: InstallArt) -> list[InstallArt]:
    """``install`` with ``row`` added last (the key is not in it), dropping
    the oldest rows of the same image past ``MAX_INSTALL_PER_IMAGE`` and the
    oldest of all past ``MAX_INSTALL``."""
    same = [a for a in install if a.sha256 == row.sha256]
    drop = {id(a) for a in same[: max(0, len(same) + 1 - MAX_INSTALL_PER_IMAGE)]}
    kept = [a for a in install if id(a) not in drop] + [row]
    return kept[max(0, len(kept) - MAX_INSTALL) :]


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
    def _checked(path: Path, *, folder: bool) -> os.stat_result | None:
        """What is at ``path`` (not followed), or None when nothing is.
        Raises for a link, or for the wrong kind of entry there."""
        try:
            st = os.lstat(path)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise ArtStoreError(f"{path}: {exc.strerror or exc}") from exc
        if _is_link(st):
            raise ArtStoreError(f"{path} is a link; the art store never follows one")
        wanted = stat.S_ISDIR(st.st_mode) if folder else stat.S_ISREG(st.st_mode)
        if not wanted:
            what = "a folder" if folder else "a regular file"
            raise ArtStoreError(f"{path} is not {what}")
        return st

    def _checked_folders(self) -> bool:
        """Refuse an install and links; True when the store exists."""
        self._refuse_install()
        if self._checked(self._root, folder=True) is None:
            return False
        self._checked(self.images_dir, folder=True)
        return True

    def _make_folders(self) -> None:
        self._checked_folders()
        try:
            make_private_dirs(self.images_dir)
        except OSError as exc:
            raise ArtStoreError(f"{self.images_dir}: {exc.strerror or exc}") from exc
        self._checked_folders()

    @contextlib.contextmanager
    def _locked(self) -> Iterator[bool]:
        """Hold the store's lock (blocking) for one change; yields True for
        the outermost hold. Between processes it is an advisory lock on
        ``.lock``; within this process, a reentrant lock per store folder,
        shared by every `ArtStore` on it, so threads take turns and a thread
        already holding it (a change made inside another) goes on."""
        self._make_folders()
        path = self._root / _LOCK
        with _REGISTRY:
            held = _HELD.setdefault(os.path.normcase(str(self._root.resolve())), _Held())
        with held.rlock:
            if held.depth == 0:
                held.fd = self._open_lock(path)
            held.depth += 1
            try:
                yield held.depth == 1
            finally:
                held.depth -= 1
                if held.depth == 0 and held.fd is not None:
                    fd, held.fd = held.fd, None
                    try:
                        _unlock_fd(fd)
                    finally:
                        os.close(fd)

    def _open_lock(self, path: Path) -> int:
        self._checked(path, folder=False)
        try:
            fd = os.open(
                path,
                os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0),
                0o600,
            )
        except OSError as exc:
            raise ArtStoreError(f"{path}: {exc.strerror or exc}") from exc
        try:
            _lock_fd(fd)
        except OSError as exc:
            os.close(fd)
            raise ArtStoreError(f"{path}: cannot lock ({exc.strerror or exc})") from exc
        return fd

    # ─── bounded reads ─────────────────────────────────────────────────────

    def _read_file(self, path: Path, limit: int) -> bytes | None:
        """The file's bytes, or None when there is none. A link, a
        non-regular file, a file with another hard link, a file that is not
        the one checked before the open, or a file over ``limit`` is
        refused."""
        checked = self._checked(path, folder=False)
        if checked is None:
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
            if (st.st_dev, st.st_ino) != (checked.st_dev, checked.st_ino):
                raise ArtStoreError(f"{path} changed while it was opened; not read")
            if not stat.S_ISREG(st.st_mode):
                raise ArtStoreError(f"{path} is not a regular file")
            if st.st_nlink != 1:
                raise ArtStoreError(
                    f"{path} has another hard link; the art store reads only its own files"
                )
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
            raise _UnreadableFileError(
                f"{self._root / name} is not an art store file ({exc.error_count()} problem(s); "
                f"first at {where}: {first['msg']})"
            ) from None

    # ─── writes ────────────────────────────────────────────────────────────

    def _write_json(self, name: str, model: BaseModel, limit: int) -> None:
        """Write ``name`` whole: a temporary file beside it, renamed over it.
        The model is validated again first (``model_copy`` does not), so
        nothing past a bound is ever written."""
        try:
            model = type(model).model_validate(model.model_dump(mode="json"))
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(p) for p in first["loc"]) or "(top level)"
            raise ArtStoreError(f"{name} would not be valid at {where}: {first['msg']}") from None
        text = json.dumps(model.model_dump(mode="json"), indent=1, ensure_ascii=True) + "\n"
        data = text.encode("ascii")
        if len(data) > limit:
            raise ArtStoreError(f"{name} would pass its {limit}-byte limit")
        self._make_folders()
        path = self._root / name
        self._checked(path, folder=False)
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

    def _publish(self, path: Path, data: bytes, *, repair: bool = True) -> None:
        """Put ``data`` at ``path``, whole, under the lock.

        The bytes go to a temporary file first, synced, then take the name
        by a hard link (POSIX) or a rename (Windows), both of which refuse a
        name that exists. A POSIX volume without hard links takes the name
        by a rename too, only when the name is absent (POSIX rename would
        replace; the lock keeps the name absent until it lands). The name
        never holds part of an image.

        A name already there must hold these bytes. One that holds other
        bytes (an image cut short by a crash, or damaged) and is the store's
        own regular file, with no other hard link, is removed and published
        again, once: a name is the hash of the only bytes it may hold, so
        this changes no key's image (L5). A link, or a file with another
        hard link, is refused, never removed."""
        sha = hashlib.sha256(data).hexdigest()
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("xb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            if _WINDOWS:
                temporary.rename(path)  # refuses an existing name on Windows
            else:
                try:
                    os.link(temporary, path)  # refuses an existing name
                except OSError as exc:
                    if exc.errno not in _NO_HARD_LINKS:
                        raise
                    if self._checked(path, folder=False) is None:
                        temporary.rename(path)  # onto an absent name, under the lock
        except FileExistsError:
            pass
        except OSError as exc:
            raise ArtStoreError(f"{path}: {exc.strerror or exc}") from exc
        finally:
            temporary.unlink(missing_ok=True)
        try:
            self._verified(path, sha)
        except _DamagedImageError:
            if not repair:
                raise
            # _read_file has just found it a regular file with one link.
            self._remove_file(path)
            self._publish(path, data, repair=False)

    def _verified(self, path: Path, sha: str) -> bytes:
        data = self._read_file(path, MAX_IMAGE_BYTES)
        if data is None:
            raise ArtStoreError(f"{path} is missing")
        if hashlib.sha256(data).hexdigest() != sha:
            raise _DamagedImageError(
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
        if self._checked(path, folder=False) is None:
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
        thumb: bool = False,
        now: datetime | None = None,
    ) -> Stored:
        """Store ``data``, an image the sniffer passed as ``sniffed``. An
        image already stored is kept as it is. Evicts to the cap after."""
        kind = _check_bytes(data, sniffed)
        with self._locked() as outermost:
            entry, added = self._put(
                self.index(), data, kind, sniffed, source, author, asset_id, now, thumb
            )
            return self._finish(entry, added, None, outermost)

    def put_pinned(
        self,
        data: bytes,
        sniffed: Sniffed,
        *,
        scope: str,
        slot: Slot,
        now: datetime | None = None,
    ) -> tuple[Stored, ArtFile]:
        """Store ``data``, the player's own image (source ``player``), and
        pin it to ``slot`` for ``scope``, under one hold of the lock, so no
        eviction or clear between the two can take the image before its pin
        protects it (`wowlab art add`, M25-04). An image already stored
        keeps its record, its source included."""
        kind = _check_bytes(data, sniffed)
        try:
            Pin(scope=scope, slot=slot, sha256="0" * 64)
        except ValidationError as exc:
            raise ArtStoreError(f"the pin is refused: {exc.errors()[0]['msg']}") from None
        with self._locked() as outermost:
            entry, added = self._put(self.index(), data, kind, sniffed, "player", None, None, now)
            stored = self._finish(entry, added, None, outermost, keep=entry.sha256)
            return stored, self.pin(scope, slot, stored.entry.sha256)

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
        is not written, except that when ``data`` is the very image the key
        names and its file is gone, the file is put back (which replaces
        nothing)."""
        kind = _check_bytes(data, sniffed)
        with self._locked() as outermost:
            current = self.index()
            existing = next((a.sha256 for a in current.install if a.key == key), None)
            if existing is not None:
                kept = next((e for e in current.images if e.sha256 == existing), None)
                if kept is not None:
                    if kept.kind == kind and hashlib.sha256(data).hexdigest() == kept.sha256:
                        self._publish(self.images_dir / kept.file_name, data)
                    return Stored(entry=kept, added=False, evicted=[])
            entry, added = self._put(
                current, data, kind, sniffed, "install", None, str(key.file_id), now
            )
            return self._finish(entry, added, key, outermost)

    def _put(
        self,
        index: IndexFile,
        data: bytes,
        kind: ImageKind,
        sniffed: Sniffed,
        source: ImageSource,
        author: str | None,
        asset_id: str | None,
        now: datetime | None,
        thumb: bool = False,
    ) -> tuple[ImageEntry, bool]:
        """Publish the image's file; the entry for it, and whether it is new.
        The index is changed in `_finish`, from a fresh read."""
        sha = hashlib.sha256(data).hexdigest()
        kept = next((e for e in index.images if e.sha256 == sha), None)
        if kept is not None:
            if kept.kind != kind:
                raise ArtStoreError(f"image {sha} is stored as {kept.kind}, not {kind}")
            self._publish(self.images_dir / kept.file_name, data)  # restores a lost file
            return kept, False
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
                thumb=thumb,
                added_at=_now_text(now),
                order=index.next_order,
            )
        except ValidationError as exc:
            raise ArtStoreError(
                f"the image's record is refused: {exc.errors()[0]['msg']}"
            ) from None
        self._publish(self.images_dir / entry.file_name, data)
        return entry, True

    def _finish(
        self,
        entry: ImageEntry,
        added: bool,
        key: InstallKey | None,
        outermost: bool,
        keep: str | None = None,
    ) -> Stored:
        """Index the published image (and ``key``, when it is install art)
        in the index as it is now, evict to the cap, write the index, and,
        for the outermost hold of the lock, sweep what it does not list.
        ``keep`` names an image the eviction spares as if it were pinned:
        the one `put_pinned` pins next."""
        index = self.index()
        present = next((e for e in index.images if e.sha256 == entry.sha256), None)
        if present is None:
            entry = entry.model_copy(update={"order": index.next_order})
            index = index.model_copy(
                update={"images": [*index.images, entry], "next_order": index.next_order + 1}
            )
        else:
            added = added and present == entry
            entry = present
        if key is not None and not any(a.key == key for a in index.install):
            row = InstallArt(key=key, sha256=entry.sha256)
            index = index.model_copy(update={"install": _with_install_row(index.install, row)})
        spared = self._pinned(index) | ({keep} if keep is not None else set())
        index, evicted = self._evicted(index, spared)
        self._write_json(_INDEX, index, MAX_INDEX_BYTES)
        self._remove(evicted)
        if outermost:
            self._sweep(index)
        gone = [e.sha256 for e in evicted]
        if entry.sha256 in gone:  # only when the cap is smaller than the image
            added = False
        return Stored(entry=entry, added=added, evicted=gone)

    # ─── the cap ───────────────────────────────────────────────────────────

    def _pinned(self, index: IndexFile) -> set[str]:
        """The images a pin protects from the cap and from `clear`: each
        pinned image and, for a pinned SteamGridDB thumbnail, the full-size
        picture of the same asset the pin's fill downloaded (M24-04), which
        a large slot shows in the thumbnail's place."""
        pinned = {p.sha256 for p in self.art().pins}
        assets = {
            e.asset_id
            for e in index.images
            if e.sha256 in pinned and e.thumb and e.source == "steamgriddb" and e.asset_id
        }
        full = {
            e.sha256
            for e in index.images
            if not e.thumb and e.source == "steamgriddb" and e.asset_id in assets
        }
        return pinned | full

    def _evicted(self, index: IndexFile, pinned: set[str]) -> tuple[IndexFile, list[ImageEntry]]:
        """The index without the oldest unpinned images that take it past
        the byte cap or ``MAX_IMAGES``, and those images."""
        total = sum(e.bytes for e in index.images)
        count = len(index.images)
        evicted: list[ImageEntry] = []
        for candidate in sorted(index.images, key=lambda e: e.order):
            if total <= self._cap and count <= MAX_IMAGES:
                break
            if candidate.sha256 in pinned:
                continue
            evicted.append(candidate)
            total -= candidate.bytes
            count -= 1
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
            self._remove_file(self.images_dir / entry.file_name)

    @staticmethod
    def _remove_file(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise ArtStoreError(f"{path}: {exc.strerror or exc}") from exc

    def _sweep(self, index: IndexFile) -> None:
        """Remove the store's own names that no index entry lists from
        ``images/`` (an image file, or the temporary file of an interrupted
        publish) and the temporary files of interrupted JSON writes from the
        art folder. A name the store never makes (a file the player put
        there) is left alone, and so is every folder. Runs under the lock,
        when no write of this store is under way."""
        listed = {e.file_name for e in index.images}

        def stray_image(name: str) -> bool:
            if _IMAGE_NAME.fullmatch(name):
                return name not in listed
            return _IMAGE_TEMPORARY.fullmatch(name) is not None

        self._sweep_folder(self.images_dir, stray_image)
        self._sweep_folder(self._root, lambda name: _JSON_TEMPORARY.fullmatch(name) is not None)

    def _sweep_folder(self, folder: Path, stray: Callable[[str], bool]) -> None:
        """Unlink each non-folder entry of ``folder`` that ``stray`` names.
        On POSIX the folder is opened once, not followed, checked to be the
        folder ``_checked`` saw, and listed and unlinked through that
        descriptor, so a folder swapped in meanwhile is never touched."""
        checked = self._checked(folder, folder=True)
        if checked is None:
            return
        if _WINDOWS or not hasattr(os, "O_DIRECTORY"):
            for child in folder.iterdir():
                if stray(child.name):
                    st = os.lstat(child)
                    if not (stat.S_ISDIR(st.st_mode) and not _is_link(st)):
                        self._remove_file(child)
            return
        try:
            fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError as exc:
            raise ArtStoreError(f"{folder}: {exc.strerror or exc}") from exc
        try:
            st = os.fstat(fd)
            if (st.st_dev, st.st_ino) != (checked.st_dev, checked.st_ino):
                raise ArtStoreError(f"{folder} changed while it was opened; not swept")
            with os.scandir(fd) as entries:
                names = [
                    e.name for e in entries if stray(e.name) and not e.is_dir(follow_symlinks=False)
                ]
            for name in names:
                try:
                    os.unlink(name, dir_fd=fd)
                except FileNotFoundError:
                    continue
                except OSError as exc:
                    raise ArtStoreError(f"{folder / name}: {exc.strerror or exc}") from exc
        finally:
            os.close(fd)

    def evict(self) -> list[str]:
        """Evict to the cap now (after unpinning, say) and sweep what the
        index does not list; the names of the images evicted."""
        if not self._checked_folders():
            return []
        with self._locked() as outermost:
            index = self.index()
            index, evicted = self._evicted(index, self._pinned(index))
            if evicted:
                self._write_json(_INDEX, index, MAX_INDEX_BYTES)
                self._remove(evicted)
            if outermost:
                self._sweep(index)
            return [e.sha256 for e in evicted]

    # ─── pins and the level ────────────────────────────────────────────────

    def set_level(self, level: ArtLevel) -> ArtFile:
        if level not in ("full", "install", "off"):
            raise ArtStoreError(f"{level!r} is not an art level (full, install or off)")
        with self._locked():
            art = self.art().model_copy(update={"level": level})
            self._write_json(_ART, art, MAX_ART_BYTES)
            return art

    def pin(self, scope: str, slot: Slot, sha256: str) -> ArtFile:
        """Pin a stored image to ``slot`` for ``scope``, replacing that
        slot's pin. The image must be stored."""
        try:
            new = Pin(scope=scope, slot=slot, sha256=sha256)
        except ValidationError as exc:
            raise ArtStoreError(f"the pin is refused: {exc.errors()[0]['msg']}") from None
        with self._locked():
            if self.entry(sha256) is None:
                raise ArtStoreError(f"image {sha256!r} is not in the art store")
            art = self.art()
            pins = [p for p in art.pins if (p.scope, p.slot) != (scope, slot)] + [new]
            if len(pins) > MAX_PINS:
                raise ArtStoreError(f"the art store keeps at most {MAX_PINS} pins")
            art = art.model_copy(update={"pins": pins})
            self._write_json(_ART, art, MAX_ART_BYTES)
            return art

    def unpin(self, scope: str, slot: Slot | None = None) -> ArtFile:
        """Drop ``scope``'s pin for ``slot``, or every pin of ``scope``. The
        image stays until the cap evicts it."""
        with self._locked():
            art = self.art()
            pins = [p for p in art.pins if not (p.scope == scope and slot in (None, p.slot))]
            art = art.model_copy(update={"pins": pins})
            self._write_json(_ART, art, MAX_ART_BYTES)
            return art

    # ─── clearing ──────────────────────────────────────────────────────────

    def clear(self, *, drop_pins: bool = False) -> Cleared:
        """Empty the store but for the pinned images (a pinned thumbnail's
        full size with it, `_pinned`), as the cap would never evict them; with ``drop_pins``, drop every pin first and empty it
        all. The art level stays. A pinned image whose file is gone or does
        not hold its bytes is removed with the rest (its pin stays, and the
        slot falls through). An index the store cannot read back (the store
        is damaged) is replaced by an empty one, and so is the pins file
        with ``drop_pins`` (the level is then ``full``); without it, an
        unreadable pins file is reported, since which images are pinned is
        not known. A link anywhere is refused, as everywhere else."""
        if not self._checked_folders():
            return Cleared(removed=[], kept=[], bytes_freed=0, pins_dropped=0)
        with self._locked() as outermost:
            dropped = 0
            art_replaced = False
            if drop_pins:
                try:
                    current = self.art()
                except _UnreadableFileError:
                    current, art_replaced = ArtFile(), True
                dropped = len(current.pins)
                if dropped or art_replaced:
                    self._write_json(_ART, current.model_copy(update={"pins": []}), MAX_ART_BYTES)
            try:
                index, replaced = self.index(), False
            except _UnreadableFileError:
                index, replaced = IndexFile(), True
            pinned = self._pinned(index)
            kept = [e for e in index.images if e.sha256 in pinned and self._intact(e)]
            kept_names = {e.sha256 for e in kept}
            removed = [e for e in index.images if e.sha256 not in kept_names]
            new = IndexFile(
                next_order=index.next_order,
                images=kept,
                install=[a for a in index.install if a.sha256 in kept_names],
            )
            if removed or replaced or new != index:
                self._write_json(_INDEX, new, MAX_INDEX_BYTES)
            self._remove(removed)
            if outermost:
                self._sweep(new)
            return Cleared(
                removed=[e.sha256 for e in removed],
                kept=sorted(kept_names),
                bytes_freed=sum(e.bytes for e in removed),
                pins_dropped=dropped,
                index_replaced=replaced,
                art_replaced=art_replaced,
            )

    def _intact(self, entry: ImageEntry) -> bool:
        """Whether an image's file is there and holds its bytes."""
        path = self.images_dir / entry.file_name
        if self._checked(path, folder=False) is None:
            return False
        try:
            self._verified(path, entry.sha256)
        except _DamagedImageError:
            return False
        return True
