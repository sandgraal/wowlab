"""addonarchive: an addon's release archive, fetched, kept and unpacked (M25-25, ADR-0043 (5)).

What an addon site hands over is a zip archive. This module gets one, keeps
it, and reads it, and never writes a byte into an install (L1, L2): the
installer (`addonmanager`) writes what it read through `guard`.

**Getting it.** `download` fetches one release asset from a `download` host
of its source (`addon_sources.toml`), following a redirect only to another
`download` host of the same source, through `httpsget`, with no key (a
download carries none). It reads at most `MAX_DOWNLOAD_BYTES` (200 MiB,
ADR-0043 (5) as amended 2026-12-06): an asset whose listed size is larger is
refused before it is asked for, and a body that runs past the cap is
refused, never cut and used. When the source gave the asset's SHA-256
(GitHub's `digest`), the bytes must have it.

**Keeping it.** Every archive is kept by its content's SHA-256, as
`<user data dir>/wowlab/addon-archives/<sha256>.zip` (0600, the folder 0700),
never in an install (`refuse_install`). A kept archive is read back only
when its bytes still have the name's hash. The plan a player confirms names
its archive's hash, so the confirmed run reads that same archive back and
asks the site nothing.

**Unpacking it** (`unpack`) reads the archive's central directory and
refuses the whole archive, before any file is decompressed, for:

- more than `MAX_FILES` files (50,000), or files whose sizes add up to more
  than `MAX_UNPACKED_BYTES` (2 GiB): the owner's limits of 2026-12-07,
  which replace the proportional 800 MiB and 20,000 files of the
  2026-12-06 amendment;
- an absolute path (`/x`, `\\x`, `C:x`), a `..` part, an empty or `.` part,
  a NUL or other control character in a name;
- a link (a Unix symlink's mode in the entry's attributes), a device, a
  pipe or a socket;
- two names that differ only in case (`a/B.lua`, `a/b.lua`), or a file and
  a folder of the same name: on a case-insensitive disk one would land on
  the other;
- the same name twice, an encrypted entry, a damaged archive.

A `\\` in a name is read as a folder separator, as Windows tools write it,
before any of those checks. While a file is read, more bytes than its entry
declares, or than the caps allow, refuse the archive too; a CRC mismatch is
a damaged archive.

**The TOC rule** (LAB_FORMATS §3, ADR-0043 (5)): only top-level folders
that hold a TOC named after the folder are kept: `<Folder>.toc`,
`<Folder>_<Suffix>.toc`, and the legacy `<Folder>-<Suffix>.toc`, compared
without case as `layout` reads an installed folder. Every other top-level
entry (a loose file, a folder with no such TOC, macOS's `__MACOSX/`) is
listed in `dropped` with why, and nothing of it is installed. An archive
that keeps no folder is refused.

Nothing in an archive is run or loaded (L3, ADR-0026): a kept folder's TOC
is parsed as text (`toc.parse_toc`) for its `## Version:`, and every other
file is bytes.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import stat
import uuid
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path

import platformdirs
from pydantic import BaseModel, ConfigDict

from wowlab_core import addonfetch, httpsget
from wowlab_core.errors import WowlabError
from wowlab_core.lookstore import LookLocationError, refuse_install
from wowlab_core.snapshot import make_private_dirs
from wowlab_core.toc import parse_toc

__all__ = [
    "ARCHIVES_FOLDER",
    "DOWNLOAD_DEADLINE_S",
    "MAX_DOWNLOAD_BYTES",
    "MAX_FILES",
    "MAX_TOC_BYTES",
    "MAX_UNPACKED_BYTES",
    "ArchiveError",
    "ArchiveFolder",
    "ArchiveRefusedError",
    "Downloader",
    "DroppedEntry",
    "Unpacked",
    "archive_dir",
    "archive_path",
    "download",
    "folder_files",
    "has_archive",
    "keep_archive",
    "read_archive",
    "source_downloader",
    "toc_matches",
    "unpack",
]

MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024
"""The largest archive downloaded (ADR-0043 (5), owner 2026-12-06)."""
MAX_UNPACKED_BYTES = 2 * 1024 * 1024 * 1024
"""The most bytes an archive's files may add up to (owner, 2026-12-07)."""
MAX_FILES = 50_000
"""The most files an archive may hold (owner, 2026-12-07)."""
MAX_TOC_BYTES = 1024 * 1024
"""How much of a kept folder's TOC is read for its version (as `layout`)."""
DOWNLOAD_DEADLINE_S = 600.0
DOWNLOAD_TIMEOUT_S = 30.0
ARCHIVES_FOLDER = "addon-archives"
# How many central-directory entries are looked at before the archive is
# refused as too many files, folders counted: a directory listing with
# millions of folder entries is refused without walking all of them.
_MAX_ENTRIES = MAX_FILES * 2
_ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_DRIVE = re.compile(r"[A-Za-z]:")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_TOC_SUFFIX = ".toc"
_READ_PIECE = 1024 * 1024
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_WHAT = "downloaded addon archives"


class ArchiveError(WowlabError):
    """An archive that could not be fetched, kept or read."""


class ArchiveRefusedError(ArchiveError):
    """An archive refused whole: nothing of it is installed."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class DroppedEntry(_Model):
    """A top-level entry of the archive that is not installed, and why."""

    name: str
    reason: str


class ArchiveFolder(_Model):
    """A top-level folder the TOC rule keeps."""

    name: str  # as the archive spells it
    tocs: tuple[str, ...]  # its TOC files named after it
    files: tuple[str, ...]  # every file in it, folder-relative, `/`-separated
    bytes: int
    version: str | None  # the first `## Version:` of its TOCs, in name order


class Unpacked(_Model):
    """An archive read: what is kept, what is dropped, and its size."""

    sha256: str
    archive_bytes: int
    files: int  # every file entry of the archive
    unpacked_bytes: int  # their declared sizes, added up
    folders: tuple[ArchiveFolder, ...]
    dropped: tuple[DroppedEntry, ...]


# ─── reading an archive ──────────────────────────────────────────────────────


def _parts(name: str) -> list[str]:
    return name.replace("\\", "/").split("/")


def _checked_name(info: zipfile.ZipInfo) -> tuple[str, bool]:
    """The entry's name, `/`-separated, without a trailing `/`, and whether
    it is a folder. Raises `ArchiveRefusedError` for a name or a kind the
    archive may not hold."""
    raw = info.orig_filename
    shown = repr(raw)
    if _CONTROL.search(raw):
        raise ArchiveRefusedError(f"the archive names {shown}, with a control character in it")
    if not raw:
        raise ArchiveRefusedError("the archive holds an entry with no name")
    name = raw.replace("\\", "/")
    if name.startswith("/") or _DRIVE.match(name):
        raise ArchiveRefusedError(f"the archive names an absolute path, {shown}")
    folder = name.endswith("/")
    parts = name.rstrip("/").split("/") if folder else name.split("/")
    if any(p == ".." for p in parts):
        raise ArchiveRefusedError(f"the archive names {shown}, which climbs out with '..'")
    if any(p in ("", ".") for p in parts):
        raise ArchiveRefusedError(f"the archive names {shown}, with an empty or '.' part")
    if info.flag_bits & 0x1:
        raise ArchiveRefusedError(f"{shown} in the archive is encrypted")
    mode = info.external_attr >> 16
    if mode:
        kind = stat.S_IFMT(mode)
        if kind == stat.S_IFLNK:
            raise ArchiveRefusedError(f"{shown} in the archive is a link")
        if kind in (stat.S_IFCHR, stat.S_IFBLK):
            raise ArchiveRefusedError(f"{shown} in the archive is a device")
        if kind in (stat.S_IFIFO, stat.S_IFSOCK):
            raise ArchiveRefusedError(f"{shown} in the archive is a pipe or a socket")
        if kind == stat.S_IFDIR:
            folder = True
        elif kind not in (0, stat.S_IFREG):
            raise ArchiveRefusedError(f"{shown} in the archive is not a file or a folder")
    if folder and info.file_size:
        raise ArchiveRefusedError(f"{shown} in the archive is a folder that holds bytes")
    return "/".join(parts), folder


def toc_matches(folder: str, file_name: str) -> bool:
    """Whether `file_name` is a TOC named after `folder`: `<Folder>.toc`,
    `<Folder>_<Suffix>.toc` or `<Folder>-<Suffix>.toc`, without case
    (LAB_FORMATS §3; the same rule `layout` reads an installed folder by)."""
    if not file_name.casefold().endswith(_TOC_SUFFIX):
        return False
    stem = file_name[: -len(_TOC_SUFFIX)]
    if stem.casefold() == folder.casefold():
        return True
    head, sep, rest = (
        stem[: len(folder)],
        stem[len(folder) : len(folder) + 1],
        stem[len(folder) + 1 :],
    )
    return head.casefold() == folder.casefold() and sep in ("_", "-") and bool(rest)


def _open_zip(data: bytes) -> zipfile.ZipFile:
    if not data.startswith(_ZIP_MAGIC):
        raise ArchiveRefusedError("the download is not a zip archive; wowlab installs only zip")
    try:
        return zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError, EOFError) as exc:
        raise ArchiveRefusedError(f"the archive is damaged ({exc})") from None


class _Listing:
    """An archive's entries, checked: files by name, and the folders."""

    def __init__(self, zf: zipfile.ZipFile, *, max_files: int, max_bytes: int) -> None:
        infos = zf.infolist()
        if len(infos) > max(_MAX_ENTRIES, max_files):
            raise ArchiveRefusedError(
                f"the archive lists {len(infos):,} entries, over wowlab's limit of "
                f"{max_files:,} files"
            )
        self.files: dict[str, zipfile.ZipInfo] = {}
        folders: set[str] = set()
        total = 0
        for info in infos:
            name, is_folder = _checked_name(info)
            if is_folder:
                folders.add(name)
                continue
            if name in self.files:
                raise ArchiveRefusedError(f"the archive holds {name!r} twice")
            self.files[name] = info
            total += info.file_size
            if len(self.files) > max_files:
                raise ArchiveRefusedError(
                    f"the archive holds more than {max_files:,} files, over wowlab's limit"
                )
            if total > max_bytes:
                raise ArchiveRefusedError(
                    f"the archive's files add up to more than {max_bytes:,} bytes unpacked, "
                    "over wowlab's limit"
                )
        self.total = total
        # Every folder a name implies, so a file and a folder of the same
        # name, or two spellings of one name, are seen.
        for name in self.files:
            parts = name.split("/")
            folders.update("/".join(parts[:i]) for i in range(1, len(parts)))
        seen: dict[str, str] = {}
        for name in sorted(folders):
            if name in self.files:
                raise ArchiveRefusedError(f"the archive holds {name!r} as a file and as a folder")
            other = seen.setdefault(name.casefold(), name)
            if other != name:
                raise ArchiveRefusedError(
                    f"the archive holds {other!r} and {name!r}, which differ only in case"
                )
        for name in sorted(self.files):
            other = seen.setdefault(name.casefold(), name)
            if other != name:
                raise ArchiveRefusedError(
                    f"the archive holds {other!r} and {name!r}, which differ only in case"
                )


def _read_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    """One file's bytes, refused when it inflates past what it declares."""
    chunks: list[bytes] = []
    got = 0
    try:
        with zf.open(info) as handle:
            while True:
                piece = handle.read(_READ_PIECE)
                if not piece:
                    break
                got += len(piece)
                if got > info.file_size:
                    raise ArchiveRefusedError(
                        f"{info.orig_filename!r} in the archive unpacks to more than the "
                        f"{info.file_size:,} bytes it declares"
                    )
                chunks.append(piece)
    except ArchiveRefusedError:
        raise
    except (zipfile.BadZipFile, NotImplementedError, ValueError, OSError, EOFError) as exc:
        raise ArchiveRefusedError(
            f"{info.orig_filename!r} in the archive could not be read ({exc})"
        ) from None
    if got != info.file_size:
        raise ArchiveRefusedError(
            f"{info.orig_filename!r} in the archive unpacks to {got:,} bytes, not the "
            f"{info.file_size:,} it declares"
        )
    return b"".join(chunks)


def _version(
    zf: zipfile.ZipFile, folder: str, tocs: list[str], files: dict[str, zipfile.ZipInfo]
) -> str | None:
    for toc in sorted(tocs):
        info = files[f"{folder}/{toc}"]
        if info.file_size > MAX_TOC_BYTES:
            continue
        doc = parse_toc(_read_member(zf, info))
        value = doc.get("Version")
        if value and value.strip():
            return value.strip()
    return None


def unpack(
    data: bytes,
    *,
    max_files: int = MAX_FILES,
    max_bytes: int = MAX_UNPACKED_BYTES,
) -> Unpacked:
    """Read the archive `data`: its entries checked, the TOC rule applied.
    Raises `ArchiveRefusedError` for an archive refused whole. Only the kept
    folders' TOCs are decompressed here; `folder_files` reads the rest."""
    zf = _open_zip(data)
    with zf:
        listing = _Listing(zf, max_files=max_files, max_bytes=max_bytes)
        tops: dict[str, list[str]] = {}
        dropped: list[DroppedEntry] = []
        for name in sorted(listing.files):
            top, sep, rest = name.partition("/")
            if not sep:
                dropped.append(DroppedEntry(name=top, reason="a file outside any addon folder"))
                continue
            tops.setdefault(top, []).append(rest)
        folders: list[ArchiveFolder] = []
        for top in sorted(tops):
            inside = tops[top]
            tocs = [f for f in inside if "/" not in f and toc_matches(top, f)]
            if not tocs:
                dropped.append(
                    DroppedEntry(
                        name=top + "/",
                        reason=f"holds no TOC named after it ({top}.toc or {top}_<Suffix>.toc), "
                        "so the game would not load it",
                    )
                )
                continue
            folders.append(
                ArchiveFolder(
                    name=top,
                    tocs=tuple(sorted(tocs)),
                    files=tuple(inside),
                    bytes=sum(listing.files[f"{top}/{f}"].file_size for f in inside),
                    version=_version(zf, top, tocs, listing.files),
                )
            )
    if not folders:
        raise ArchiveRefusedError(
            "the archive holds no addon folder (a top-level folder with a TOC named after it); "
            "nothing in it would load"
        )
    return Unpacked(
        sha256=hashlib.sha256(data).hexdigest(),
        archive_bytes=len(data),
        files=len(listing.files),
        unpacked_bytes=listing.total,
        folders=tuple(folders),
        dropped=tuple(dropped),
    )


def folder_files(
    data: bytes,
    folder: ArchiveFolder,
    *,
    max_files: int = MAX_FILES,
    max_bytes: int = MAX_UNPACKED_BYTES,
) -> Iterator[tuple[str, bytes]]:
    """Each file of the kept `folder`, folder-relative, with its bytes, in
    name order. The archive is checked again as `unpack` checks it."""
    zf = _open_zip(data)
    with zf:
        listing = _Listing(zf, max_files=max_files, max_bytes=max_bytes)
        read = 0
        for rel in folder.files:
            info = listing.files.get(f"{folder.name}/{rel}")
            if info is None:
                raise ArchiveRefusedError(f"{folder.name}/{rel} is no longer in the archive")
            body = _read_member(zf, info)
            read += len(body)
            if read > max_bytes:
                raise ArchiveRefusedError(
                    f"the archive unpacks to more than {max_bytes:,} bytes, over wowlab's limit"
                )
            yield rel, body


# ─── keeping an archive ──────────────────────────────────────────────────────


def archive_dir() -> Path:
    """`<user data dir>/wowlab/addon-archives`, read at call time."""
    return platformdirs.user_data_path("wowlab") / ARCHIVES_FOLDER


def archive_path(sha256: str) -> Path:
    if not _SHA256.fullmatch(sha256):
        raise ArchiveError(f"{sha256!r} is not a lowercase SHA-256")
    return archive_dir() / f"{sha256}.zip"


def _refuse_place(folder: Path) -> None:
    try:
        refuse_install(folder, _WHAT)
    except LookLocationError as exc:
        raise ArchiveError(f"refused: {exc}; nothing was kept") from None
    if folder.is_symlink():
        raise ArchiveError(f"{folder} is a link; wowlab keeps archives only in a real folder")


def keep_archive(data: bytes) -> str:
    """Keep `data` as `<sha256>.zip` under `archive_dir()`, unless the same
    bytes are kept already; its SHA-256."""
    sha = hashlib.sha256(data).hexdigest()
    path = archive_path(sha)
    folder = path.parent
    _refuse_place(folder)
    make_private_dirs(folder)
    _refuse_place(folder)
    if has_archive(sha):
        return sha
    tmp = folder / f".{sha}.{uuid.uuid4().hex}.tmp"
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _O_NOFOLLOW | _O_BINARY, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return sha


def has_archive(sha256: str) -> bool:
    path = archive_path(sha256)
    return path.is_file() and not path.is_symlink()


def read_archive(sha256: str) -> bytes:
    """The kept archive `sha256`, read without following a link and checked
    to still have that hash. Raises `ArchiveError` when it is not kept."""
    path = archive_path(sha256)
    _refuse_place(path.parent)
    try:
        fd = os.open(path, os.O_RDONLY | _O_NOFOLLOW | _O_BINARY | _O_NONBLOCK)
    except FileNotFoundError:
        raise ArchiveError(
            f"no archive {sha256} is kept in {path.parent}; run the command again without "
            "--expect to fetch it"
        ) from None
    except OSError as exc:
        raise ArchiveError(f"{path} could not be read ({exc.strerror or exc})") from None
    with os.fdopen(fd, "rb") as handle:
        st = os.fstat(handle.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise ArchiveError(f"{path} is not a plain file; it was not read")
        data = handle.read(MAX_DOWNLOAD_BYTES + 1)
    if len(data) > MAX_DOWNLOAD_BYTES or hashlib.sha256(data).hexdigest() != sha256:
        raise ArchiveError(f"{path} no longer holds the archive its name says; it was not used")
    return data


# ─── downloading an archive ──────────────────────────────────────────────────

Downloader = Callable[[str], httpsget.Reply]
"""What `download` fetches through: `httpsget.fetch` bound to a source's
download hosts, or a test's replay of a recorded body."""


def source_downloader(src: addonfetch.Source) -> Downloader:
    """Fetch from `src`'s download hosts, following a redirect only to
    another of them, reading at most `MAX_DOWNLOAD_BYTES`."""
    hosts = src.download_hosts

    def get(url: str) -> httpsget.Reply:
        return httpsget.fetch(
            url,
            hosts=hosts,
            max_bytes=MAX_DOWNLOAD_BYTES,
            headers={"User-Agent": addonfetch.USER_AGENT, "Accept": "application/octet-stream"},
            timeout=DOWNLOAD_TIMEOUT_S,
            deadline_s=DOWNLOAD_DEADLINE_S,
            redirect_hosts=hosts,
        )

    return get


def download(
    url: str,
    get: Downloader,
    *,
    size: int | None = None,
    sha256: str | None = None,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
) -> bytes:
    """The archive at `url`, fetched through `get`. `size`, the size the
    source listed, over `max_bytes` is refused before anything is asked;
    a body over it is refused; with `sha256`, the bytes must have it.
    Raises `ArchiveError`, or `httpsget`'s refusals."""
    if size is not None and size > max_bytes:
        raise ArchiveRefusedError(
            f"the archive is {size:,} bytes, over wowlab's limit of {max_bytes:,} bytes for a "
            "download; nothing was fetched"
        )
    reply = get(url)
    if reply.status != 200:
        raise ArchiveError(f"the download answered {reply.status}; nothing was kept")
    if reply.too_large or len(reply.body) > max_bytes:
        raise ArchiveRefusedError(
            f"the download ran past wowlab's limit of {max_bytes:,} bytes; nothing was kept"
        )
    data = reply.body
    if sha256 is not None and hashlib.sha256(data).hexdigest() != sha256:
        raise ArchiveRefusedError(
            "the download does not have the SHA-256 the site listed for it; nothing was kept"
        )
    return data
