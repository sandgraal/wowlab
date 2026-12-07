"""casc: the build config, the local index, the archives' BLTE records, the
encoding and root files and reads by file data id of the install's game data
(docs/LAB_PLAN.md §17.1 steps 1 to 5, ADR-0033, M15-03 to M15-05).

Formats: `docs/LAB_FORMATS.md` §10. The install's `Data/` is shared by every
product in the install; only the build config is per product.

1. **The build.** The flavor's product (`.flavor.info`, read by `install`)
   picks its `Active` row of `.build.info`. Exactly one such row is used; any
   other count is refused with `BuildRowError`, never guessed. That row's
   `Build Key` names the build config `Data/config/<k[0:2]>/<k[2:4]>/<k>`,
   `key = value` text whose MD5 is its own name (checked), with `root` (a
   content key) and `encoding` (a content key and an encoding key).
2. **The local index.** Every `Data/data/<bucket:2><version:8>.idx`, the
   newest version number per bucket (the client's `shmem`, said to name the
   current one **[verify]**, is not read; whether the newest always wins is
   **[verify]**, §17.7), so each bucket's versions not taken are reported,
   as are a bucket with no file and an `.idx`-like name not taken. Each file
   is a header (its size, a Jenkins `hashlittle` of it, version 7, the
   bucket, an extra byte held to 0, and the field-size spec `4/5/9/30`),
   then, at the next 16-byte boundary,
   the entries block (its size, a hash chained entry by entry with
   `hashlittle2`) of 18-byte entries: the first nine bytes of an encoding
   key, a five-byte big-endian field (ten bits of archive number, thirty of
   offset) and a four-byte little-endian size. Both hashes are checked and
   the spec is read and held to `4/5/9/30`, so a half-written or unknown
   file is refused (`CascMalformedError`, `CascUnsupportedError`), never
   read around. Each file also holds one entry per archive whose key's
   bucket is the one before the file's (LAB_FORMATS §10, amendment of
   2026-10-19); they are counted per bucket, with any other entry outside its
   key's bucket, and a lookup searches only the key's own bucket.
3. **The archive record and BLTE.** At an entry's offset in
   `Data/data/data.<archive:03d>` is a 30-byte record header (the encoding
   key read back to front, the record's size, two flag bytes, two
   checksums; `parse_record_header` checks the first and the size against
   the index entry and the first checksum against lookup3), then BLTE: a
   chunk table and blocks, each led by a mode byte. `N` (plain) and `Z`
   (zlib) are decoded, each block's MD5 checked first; `4` and `F` are
   refused with `UnsupportedBlockMode` (an `F` block is never decoded, so
   never recursed into), and `E` with `EncryptedContent` and its key name:
   nothing is decrypted. Every size is checked against the bytes there and
   the stored and decoded sizes against a stated cap (`DECODE_LIMIT`, 256
   MiB) and the block count against another (`BLOCK_LIMIT`) before
   anything is decoded or allocated (`decode_blte`); a `Z` block is never
   inflated a byte past its declared size. The decoded bytes go into one
   buffer of the declared size, each `Z` block inflated into its slice in
   steps of `_STEP` (1 MiB), fed to zlib in slices of `_FEED` (64 KiB),
   so the peak of a decode is that buffer (at
   most the cap) plus about three steps (zlib grows its own buffer to the
   step inside one call, and the step's bytes are live while they are
   copied in; measured with tracemalloc: a 16 MiB file decodes at a peak
   of 19.2 MiB), beside the stored record the caller holds (itself at most
   the cap, so a read's whole footprint is at most twice the cap plus
   about 3 MiB, and in practice the record is much smaller than its
   decoded bytes). A BLTE without a chunk
   table (none met) is inflated once to measure, bounded at the cap, and
   once more into an exact buffer. The archive is opened for one bounded,
   ranged read and closed (`read_record`).
4. **Encoding.** The build config names the encoding file by content key
   and encoding key; it is read by the second, checked by the first and
   cut to its content-key pages (`parse_encoding`). A lookup is a `bisect`
   over the page index and a scan of one page, its MD5 checked: no
   dictionary of two million keys. One content key may have several
   encoding keys; each is tried against the index.
5. **Root.** The build config names the root by content key; its encoding
   keys come from the encoding file. Versions 1 and 2 are read
   (`parse_root`); a block is taken when its locale flags include the
   build's locale (the Active row's `Tags` cell, `locale_of`), its content
   flags miss the platform's mask (`0x108` on macOS, `0x110` on Windows;
   the platform from the flavor folder's layout, `platform_of`) and it is
   not `LowViolence`. Ids are kept in an `array` per block and keys in one
   buffer; a block of no rows is counted and kept nowhere. `open_source`
   does steps 1 to 5; `CascSource.read(fdid)` tries an id's rows (plain
   blocks first, then rows without bit `0x1`) and their encoding keys,
   checks the decoded bytes against the content key, reads the index
   again at most once per call, and passes over a copy that is encrypted,
   still does not match or is not decodable for the next, raising only
   when none gives the file; `CascSource.stat(fdid)` names §17.1's state
   without decoding. Its peak resident memory on the owner's install at 70450 is
   about 560 MB, most of it the encoding file decoded beside its record
   (`casc-files.json`).

Reads only (L1, ADR-0033): every file is opened read-only from the install
root one folder at a time, no link followed on the way or at the end
(`snapshot.open_regular_file_from_root`, M16-79; the open under
`snapshot.read_regular_file` with `root`), read into memory with a size
bound (an index file or the build config whole; an archive only the one
record's range, `read_record`), and closed before the next is opened, so no
handle or mapping outlives the call (no `mmap` anywhere); nothing is
created, locked or written anywhere, and `shmem` and `index.lock.0` are
never opened. A folder on the way (`Data`, `Data/data`, `Data/config` and
the key's two levels) that is a link is refused rather than followed: by an
`lstat` before the read (`_check_dir`), and by the walk itself when one is
swapped in after that check (`_linked`). Whether a handle
held for one read can still block the agent or the client on Windows is a
§17.7 **[verify]**.

Nothing about a flavor is known here (L6): the product, the version and the
build key come from the install's own files.

The entries hash is the one cost that grows with the index (about a million
entries for an install). It is a chain, entry after entry, within a file,
but the sixteen files are independent, so `_entries_hashes` runs the sixteen
chains side by side, one 64-bit lane each, inside Python integers: one pass
of about 66,000 steps instead of a million (§17.1's target: the index in at
most 2 s). The steps run in windows of `_WINDOW`, so the lane buffers stay
the same small size whatever a file's length.
"""

from __future__ import annotations

import bisect
import hashlib
import itertools
import operator
import os
import re
import stat
import struct
import sys
import time
import zlib
from array import array
from collections.abc import Buffer, Callable, Iterator, Sequence
from pathlib import Path
from typing import Literal, NoReturn

from pydantic import BaseModel, ConfigDict

from wowlab_core import longpath, snapshot
from wowlab_core.install import BuildInfoRow, Flavor, Install, is_link

__all__ = [
    "BLOCK_LIMIT",
    "BUCKETS",
    "DECODE_LIMIT",
    "KEY_BYTES",
    "LOCALE_FLAGS",
    "NOTE_LOOSE_FILE",
    "NOTE_NOT_LOCAL",
    "PLATFORM_SKIP",
    "RECORD_HEADER_SIZE",
    "ROOT_BLOCK_LIMIT",
    "ROOT_DO_NOT_LOAD",
    "ROOT_ENCRYPTED",
    "ROOT_FLAG_1",
    "ROOT_INSTALL",
    "ROOT_LOAD_ON_MACOS",
    "ROOT_LOAD_ON_WINDOWS",
    "ROOT_LOW_VIOLENCE",
    "ROOT_NO_NAME_HASH",
    "STATE_WORDS",
    "WORDS_NOT_LOADED",
    "WORDS_SPEECH_ONLY",
    "BlteBlock",
    "BlteLayout",
    "BucketMissingError",
    "BucketVersion",
    "BuildConfig",
    "BuildRowError",
    "CascError",
    "CascFileStat",
    "CascIndex",
    "CascIndexReport",
    "CascLocaleError",
    "CascMalformedError",
    "CascMissingError",
    "CascPlatformError",
    "CascSource",
    "CascSourceReport",
    "CascStorage",
    "CascTooLargeError",
    "CascUnreadableError",
    "CascUnsupportedError",
    "ContentMismatch",
    "EncodingEntry",
    "EncodingHeader",
    "EncodingTable",
    "EncryptedContent",
    "FileState",
    "FileUnavailable",
    "FoundFrom",
    "IndexEntry",
    "IndexFile",
    "Platform",
    "RecordHeader",
    "RootHit",
    "RootReport",
    "RootTable",
    "UnsupportedBlockMode",
    "archive_path",
    "bucket_of",
    "build_config_path",
    "decode_blte",
    "hashlittle",
    "hashlittle2",
    "load_index",
    "locale_of",
    "locales_of",
    "mode_text",
    "name_hash",
    "open_source",
    "open_storage",
    "parse_blte",
    "parse_build_config",
    "parse_encoding",
    "parse_index_file",
    "parse_record_header",
    "parse_root",
    "platform_of",
    "read_build_config",
    "read_encoded",
    "read_record",
    "select_build_row",
]

# The install layout (docs/LAB_FILE_MAP.md); these name no flavor.
_DATA = "Data"
_CONFIG = "config"
_DATA_DATA = "data"

BUCKETS = 16
KEY_BYTES = 9  # the first nine bytes of an encoding key
_INDEX_VERSION = 7
# (size bytes, offset bytes, key bytes, offset bits) as the header states them.
_SPEC = (4, 5, KEY_BYTES, 30)
_ENTRY = _SPEC[0] + _SPEC[1] + _SPEC[2]  # 18
_OFFSET_BITS = _SPEC[3]
_OFFSET_MASK = (1 << _OFFSET_BITS) - 1
_HEADER_FIELDS = struct.Struct("<HBBBBBBQ")  # version, bucket, extra, spec x4, a u64
_MAX_HEADER = 0x100  # a header hash size past this is refused as malformed
_INDEX_NAME = re.compile(r"([0-9a-f]{2})([0-9a-f]{8})\.idx")
# A name that looks like an index file but is not one the reader takes
# (another letter case, a suffix after `.idx`): listed in the report, unread.
_INDEX_LIKE = re.compile(r".*\.idx.*", re.IGNORECASE)
_HEX_KEY = re.compile(r"[0-9a-f]{32}")
# The archive record header before each BLTE (LAB_FORMATS §10); also the
# size, and the offset step, of the entries found one bucket on (amendment
# of 2026-10-19): a record header alone.
RECORD_HEADER_SIZE = 30
_RECORD_HEADER = RECORD_HEADER_SIZE
# The record header's fields: the hash field (16 bytes), the record's size
# (header included, little-endian), two flag bytes, checksum A, checksum B.
_RECORD_FIELDS = struct.Struct("<16sI2sII")
# Checksum A is lookup3 `hashlittle` of the 22 bytes before it from this
# seed (every record sampled at 70450 matched; LAB_FORMATS §10 amendment of
# 2026-10-19). Checksum B depends on where the record is; its algorithm is
# [verify], so it is reported and not checked.
_CHECKSUM_A_SEED = 0x3D6BE971
_CHECKSUM_A_SPAN = 22

# The cap on one read (`decode_blte`, `read_record`): a record whose stored
# BLTE or whose declared decoded size is over it is refused before it is read
# or decoded. The largest file the Lab reads at 70450 is the encoding file,
# 141.6 MB decoded (LAB_FORMATS §10); the cap leaves room above it.
DECODE_LIMIT = 256 * 1024 * 1024
_BLTE_MAGIC = b"BLTE"
_BLTE_PREAMBLE = 8  # the magic and the big-endian header size
_CHUNK_TABLE_FLAG = 0x0F
_CHUNK_TABLE_HEAD = 4  # the flag byte and a 24-bit big-endian block count
_CHUNK_ENTRY = struct.Struct(">II16s")  # encoded size, decoded size, MD5
# The most blocks one chunk table may list. Every row becomes a small object,
# so the count bounds what the table costs before any block is read: at most
# a few tens of MB here. The most in any of the 1,041,954 records at 70450 is
# 913 (a survey of every record's header, M15-04).
BLOCK_LIMIT = 65_536
_MODE_PLAIN = ord("N")
_MODE_ZLIB = ord("Z")
_KEY_NAME_BYTES = 8  # an `E` block's key name: eight bytes, in every block met
_STEP = 1 << 20  # a `Z` block is inflated in steps of this many bytes
# ...and fed to zlib in slices of this many: zlib copies back what it did
# not use, so the copy is never more than one slice.
_FEED = 64 * 1024

# Read bounds: the files at 70450 are 1,245,184 bytes (each index) and 59,537
# bytes (the build config); a file far past these is refused, not read.
_INDEX_LIMIT = 8 * 1024 * 1024
_CONFIG_LIMIT = 4 * 1024 * 1024
# Steps of the side-by-side entries hash per pass (`_entries_hashes`): its
# lane buffers are 5 x _WINDOW x lanes x 8 bytes, 2.6 MB for sixteen lanes.
_WINDOW = 4096
# A `Version` tail longer than this is no build number (CPython refuses an
# `int()` of thousands of digits).
_BUILD_DIGITS = 10
_RETRY = "; the Battle.net app or the client may be writing it: close both and try again"


# ─── errors ──────────────────────────────────────────────────────────────────


class CascError(Exception):
    """Base class for everything this module raises on purpose. `path` is
    the file or folder concerned, when there is one."""

    def __init__(self, message: str, path: Path | None = None) -> None:
        super().__init__(message)
        self.path = path


class BuildRowError(CascError):
    """The flavor's product does not have exactly one `Active` row in
    `.build.info` (`count` says how many it has), or the flavor is not
    there, names no product, or its row has no usable build key."""

    def __init__(self, message: str, product: str, count: int, path: Path | None = None) -> None:
        super().__init__(message, path)
        self.product = product
        self.count = count


class CascMissingError(CascError):
    """A file or folder the read needs is not there."""


class BucketMissingError(CascMissingError):
    """A lookup's key falls in a bucket the local index has no file for, so
    whether the key is local cannot be said (not the same as "not listed")."""

    def __init__(self, message: str, bucket: int) -> None:
        super().__init__(message)
        self.bucket = bucket


class CascUnreadableError(CascError):
    """A file or folder is there but cannot be read as one: the operating
    system refused, it is a link, it is not a regular file (or folder), or it
    is larger than the bound for its kind."""


class CascMalformedError(CascError):
    """A file's content is not what its format says: a hash that does not
    match, a size past the end, a key that is not hex, a missing field."""


class CascUnsupportedError(CascError):
    """A well-formed file in a version or layout this reader does not know
    (an index version other than 7, a spec other than `4/5/9/30`, a
    non-zero extra byte, a bucket past sixteen, a BLTE chunk table flag
    other than `0x0F`)."""


class UnsupportedBlockMode(CascUnsupportedError):  # noqa: N818 - name fixed by LAB_PLAN §17.1
    """A BLTE block whose mode this reader does not decode: `4` (LZ4), `F`
    (a BLTE nested in the block; never recursed into) or a mode byte the
    format does not name. `mode` is the byte as one character (or `\\xNN`),
    `block` the block's place in the chunk table, from 0."""

    def __init__(self, message: str, mode: str, block: int, path: Path | None = None) -> None:
        super().__init__(message, path)
        self.mode = mode
        self.block = block


class EncryptedContent(CascError):  # noqa: N818 - name fixed by docs/LAB_PLAN.md §17.1
    """A BLTE block in mode `E`: encrypted with the key `key_name`: the
    block's eight key-name bytes read as a little-endian number, in sixteen
    hex digits, which is how community tools print a key name (CascLib and
    wow.export, from memory; **[verify]**). A key-name length other than
    eight is refused as malformed before this is raised, so the name is
    never a run of the block's own bytes. Nothing is decrypted (ADR-0033):
    no key list is held and none is looked for. `cipher` is the block's
    cipher byte (`S` Salsa20, `A` ARC4) as one character."""

    def __init__(
        self, message: str, key_name: str, block: int, cipher: str, path: Path | None = None
    ) -> None:
        super().__init__(message, path)
        self.key_name = key_name
        self.block = block
        self.cipher = cipher


class CascTooLargeError(CascError):
    """A record over one of the read's caps: its stored size or the decoded
    size its chunk table declares (`limit`, in bytes), or its chunk table's
    block count (`BLOCK_LIMIT`). `size` is what the record has. Refused
    before the bytes are read, the rows are unpacked or the output is
    allocated."""

    def __init__(self, message: str, size: int, limit: int, path: Path | None = None) -> None:
        super().__init__(message, path)
        self.size = size
        self.limit = limit


# ─── models ──────────────────────────────────────────────────────────────────


class BuildConfig(BaseModel):
    """The build config named by the build key. `pairs` holds every
    `key = value` line in file order, as written after trimming; `root` and
    `encoding_*` are its two keys this reader needs, lowercase hex."""

    model_config = ConfigDict(frozen=True)

    key: str
    root: str
    encoding_ckey: str
    encoding_ekey: str
    pairs: tuple[tuple[str, str], ...]


class IndexEntry(BaseModel):
    """Where an encoding key's data is: archive `data.<archive:03d>`, the
    byte `offset` in it, and `size` bytes (the record header included)."""

    model_config = ConfigDict(frozen=True)

    archive: int
    offset: int
    size: int


class BucketVersion(BaseModel):
    """The `.idx` file taken for one bucket, and the older ones not taken."""

    model_config = ConfigDict(frozen=True)

    bucket: int
    version: int
    file: str
    entries: int
    header_size: int
    header_hash: int
    extra_bytes: int  # the header's byte after the bucket; held to 0 (0 at 70450)
    entries_hash: int
    header_u64: int  # the header's last field: 1023 x 2**30 at 70450; meaning [verify]
    # Entries whose key's bucket is the one before this file's, each a
    # 30-byte record header at offset 30 x this bucket (one per archive at
    # 70450; LAB_FORMATS §10, amendment of 2026-10-19), and any other entry
    # outside its key's bucket (none at 70450). `find` finds neither.
    entries_from_previous_bucket: int
    entries_out_of_place: int
    not_taken: tuple[int, ...]  # older version numbers of this bucket, newest first


class CascIndexReport(BaseModel):
    """What opening one flavor's build found."""

    model_config = ConfigDict(frozen=True)

    product: str
    version: str
    build: int | None
    build_key: str
    root: str
    encoding_ckey: str
    encoding_ekey: str
    bucket_count: int
    entry_count: int
    versions: tuple[BucketVersion, ...]  # by bucket
    # Buckets with more than one version on disk, where the newest was taken
    # (**[verify]**: `shmem` is not read).
    newest_taken: tuple[int, ...]
    # Buckets with no `.idx` file at all: a lookup there raises
    # `BucketMissingError` rather than answering "not listed".
    missing_buckets: tuple[int, ...]
    # `.idx`-like names in `Data/data` that are not `<bucket:2><version:8>.idx`
    # in lowercase hex (another letter case, a suffix): not opened.
    skipped_files: tuple[str, ...]
    index_seconds: float  # reading and checking every `.idx`
    open_seconds: float  # the whole open: the build config and the index


class RecordHeader(BaseModel):
    """The 30 bytes before a record's BLTE in an archive (LAB_FORMATS §10).
    `hash_field` is the field read back to front, lowercase hex: it starts
    with the nine bytes the index holds; at 70450 most records hold only
    those, the other seven zero, and some the whole encoding key (its MD5
    of the BLTE header, a 2026-10-19 amendment). `size` includes these 30
    bytes. `flags` is the two flag bytes in hex (`0000` on the data records
    met at 70450, `0100` on the archive's own segment headers; meaning
    [verify]). `checksum_a` is checked; `checksum_b` is not (its algorithm
    is [verify])."""

    model_config = ConfigDict(frozen=True)

    hash_field: str
    size: int
    flags: str
    checksum_a: int
    checksum_b: int


class BlteBlock(BaseModel):
    """One chunk-table row: the block's stored size (its mode byte
    included), its decoded size, the MD5 of its stored bytes (lowercase
    hex) and its mode byte (one character, or `\\xNN` for a byte that is not
    printable ASCII). In a BLTE without a chunk table the one block has no
    declared size and no MD5 (both None)."""

    model_config = ConfigDict(frozen=True)

    encoded_size: int
    decoded_size: int | None
    md5: str | None
    mode: str


class BlteLayout(BaseModel):
    """A BLTE's header: its size (0 when there is no chunk table, in which
    case the one block is the rest of the data, its decoded size unknown
    until decoded, `decoded_size` None) and its blocks in order."""

    model_config = ConfigDict(frozen=True)

    header_size: int
    blocks: tuple[BlteBlock, ...]
    encoded_size: int  # the whole BLTE, magic to the last block
    decoded_size: int | None


class IndexFile:
    """One parsed, checked `.idx` file: its facts and its entries."""

    __slots__ = (
        "bucket",
        "entries",
        "entries_hash",
        "extra",
        "from_previous",
        "header_hash",
        "header_size",
        "header_u64",
        "keys",
        "out_of_place",
        "version",
    )

    def __init__(
        self,
        *,
        bucket: int,
        version: int,
        header_size: int,
        header_hash: int,
        extra: int,
        entries_hash: int,
        header_u64: int,
        entries: bytes,
    ) -> None:
        self.bucket = bucket
        self.version = version
        self.header_size = header_size
        self.extra = extra
        self.header_hash = header_hash
        self.entries_hash = entries_hash
        self.header_u64 = header_u64
        self.entries = entries
        # Filled when the file is checked (`_check_entries`).
        self.keys: list[bytes] = []
        self.from_previous = 0
        self.out_of_place = 0


class CascIndex:
    """The lookup from the first nine bytes of an encoding key to where its
    data is, over every bucket taken. Holds bytes only; no file is open.
    `skipped` lists the `.idx`-like names in `Data/data` not taken."""

    def __init__(self, files: Sequence[IndexFile], skipped: Sequence[str] = ()) -> None:
        self._files: dict[int, IndexFile] = {f.bucket: f for f in files}
        self.skipped: tuple[str, ...] = tuple(sorted(skipped))

    def __len__(self) -> int:
        return sum(len(f.keys) for f in self._files.values())

    @property
    def buckets(self) -> tuple[int, ...]:
        return tuple(sorted(self._files))

    @property
    def missing_buckets(self) -> tuple[int, ...]:
        """The buckets with no `.idx` file."""
        return tuple(b for b in range(BUCKETS) if b not in self._files)

    def find(self, ekey: bytes) -> IndexEntry | None:
        """Where `ekey` (an encoding key, or at least its first nine bytes)
        is, or `None` when the local index does not list it. The file
        searched is the one of `bucket_of(ekey)`; when the index has no file
        for that bucket, `BucketMissingError` is raised, as "not listed"
        could not be said. (Each file at 70450 also holds 65 entries whose
        key's bucket is the one before it, each of size 30 at offset 30
        times the file's bucket in one archive: the archives' segment headers
        by their look, **[verify]**. None holds a file's data: size 30 is the
        record header alone. This lookup does not find them.)"""
        if len(ekey) < KEY_BYTES:
            raise ValueError(f"an index key is {KEY_BYTES} bytes; got {len(ekey)}")
        key = bytes(ekey[:KEY_BYTES])
        bucket = bucket_of(key)
        file = self._files.get(bucket)
        if file is None:
            raise BucketMissingError(
                f"the local index has no file for bucket {bucket}, so whether the key "
                "is local cannot be said",
                bucket,
            )
        i = bisect.bisect_left(file.keys, key)
        if i == len(file.keys) or file.keys[i] != key:
            return None
        return _entry_at(file.entries, i)

    def entry_at(self, bucket: int, i: int) -> tuple[bytes, IndexEntry]:
        """The `i`-th entry of `bucket` in key order (its key and where it
        is); for derived fixtures and tests."""
        file = self._files[bucket]
        return file.keys[i], _entry_at(file.entries, i)

    def count(self, bucket: int) -> int:
        """How many entries the file taken for `bucket` holds."""
        file = self._files.get(bucket)
        return 0 if file is None else len(file.keys)

    def keys(self, bucket: int) -> tuple[bytes, ...]:
        """The nine-byte keys of `bucket`'s file, in key order."""
        file = self._files.get(bucket)
        return () if file is None else tuple(file.keys)


class CascStorage:
    """One flavor's build opened: its `.build.info` row, its build config,
    the local index and the report. Nothing in it holds a file open."""

    def __init__(
        self,
        root: Path,
        row: BuildInfoRow,
        config: BuildConfig,
        index: CascIndex,
        report: CascIndexReport,
    ) -> None:
        self.root = root
        self.row = row
        self.config = config
        self.index = index
        self.report = report


# ─── hashing ─────────────────────────────────────────────────────────────────

_M32 = 0xFFFFFFFF


def _rot(x: int, k: int) -> int:
    return ((x << k) | (x >> (32 - k))) & _M32


def hashlittle2(data: bytes, pc: int = 0, pb: int = 0) -> tuple[int, int]:
    """Bob Jenkins' lookup3 `hashlittle2` (public domain): `(pc, pb)` after
    hashing `data` from the given seeds. Written from the published
    algorithm; `hashlittle(data, seed)` is its first value with `pb = 0`."""
    n = len(data)
    a = b = c = (0xDEADBEEF + n + pc) & _M32
    c = (c + pb) & _M32
    off = 0
    while n > 12:
        x, y, z = struct.unpack_from("<3I", data, off)
        a = (a + x) & _M32
        b = (b + y) & _M32
        c = (c + z) & _M32
        a = (a - c) & _M32
        a ^= _rot(c, 4)
        c = (c + b) & _M32
        b = (b - a) & _M32
        b ^= _rot(a, 6)
        a = (a + c) & _M32
        c = (c - b) & _M32
        c ^= _rot(b, 8)
        b = (b + a) & _M32
        a = (a - c) & _M32
        a ^= _rot(c, 16)
        c = (c + b) & _M32
        b = (b - a) & _M32
        b ^= _rot(a, 19)
        a = (a + c) & _M32
        c = (c - b) & _M32
        c ^= _rot(b, 4)
        b = (b + a) & _M32
        n -= 12
        off += 12
    if n == 0:
        return c, b
    x, y, z = struct.unpack("<3I", bytes(data[off : off + n]) + bytes(12 - n))
    a = (a + x) & _M32
    b = (b + y) & _M32
    c = (c + z) & _M32
    c ^= b
    c = (c - _rot(b, 14)) & _M32
    a ^= c
    a = (a - _rot(c, 11)) & _M32
    b ^= a
    b = (b - _rot(a, 25)) & _M32
    c ^= b
    c = (c - _rot(b, 16)) & _M32
    a ^= c
    a = (a - _rot(c, 4)) & _M32
    b ^= a
    b = (b - _rot(a, 14)) & _M32
    c ^= b
    c = (c - _rot(b, 24)) & _M32
    return c, b


def hashlittle(data: bytes, seed: int = 0) -> int:
    """lookup3 `hashlittle`: the first value of `hashlittle2(data, seed, 0)`."""
    return hashlittle2(data, seed, 0)[0]


def name_hash(path: str) -> int:
    """The root's 64-bit name hash of a game file's path: `hashlittle2` of
    the path in upper case with `\\` for `/`, both seeds 0, as
    `(pc << 32) | pb` (LAB_FORMATS §10, amendment of 2026-12-07: confirmed
    on the owner's install at 1.60.1.71309 for the API documentation's
    paths). Stored little-endian."""
    pc, pb = hashlittle2(path.upper().replace("/", "\\").encode("utf-8"))
    return (pc << 32) | pb


_LANE_BYTES = 8  # each chain runs in a 64-bit lane; its values stay below 2**57


def _entries_hashes(blocks: Sequence[bytes]) -> list[int]:
    """For each block of 18-byte entries, the `pc` of `hashlittle2` chained
    over its entries in order (each entry hashed with the last one's
    `(pc, pb)` as seeds, from `(0, 0)`): the index's entries hash.

    The blocks are independent, so they run side by side: lane `i` of every
    integer below is the 32-bit state of block `i` (bits `64i` to `64i+31`),
    and each step hashes the next entry of every block at once. An
    addition is masked back to 32 bits per lane; a subtraction first sets
    bit 32 of each lane, so no borrow crosses a lane; a rotation's two
    halves stay inside the lane (shifts of at most 25 bits) and are masked.
    Lanes whose block has ended keep running on zero bytes; their value was
    taken when their last entry was hashed. This equals `hashlittle2`
    applied entry by entry (tested against it)."""
    lanes = len(blocks)
    counts = [len(b) // _ENTRY for b in blocks]
    steps = max(counts, default=0)
    results = [0] * lanes
    if steps == 0:
        return results
    stride = lanes * _LANE_BYTES
    m = sum(_M32 << (64 * i) for i in range(lanes))
    h = sum(1 << (32 + 64 * i) for i in range(lanes))
    init = sum((0xDEADBEEF + _ENTRY) << (64 * i) for i in range(lanes))
    ends: dict[int, list[int]] = {}
    for lane, n in enumerate(counts):
        ends.setdefault(n, []).append(lane)
    fb = int.from_bytes
    pc = pb = 0
    for first in range(0, steps, _WINDOW):
        span = min(_WINDOW, steps - first)
        # words[j]: step k of this window, lane i at byte (k * lanes + i) * 8,
        # the j-th little-endian word of that lane's entry (the fifth is the
        # last two bytes, zero-padded, as lookup3 reads an 18-byte key's
        # tail). Fresh each window, so a lane past its last entry reads zeros.
        words = [bytearray(span * stride) for _ in range(5)]
        for lane, block in enumerate(blocks):
            n = min(counts[lane] - first, span)
            if n <= 0:
                continue
            part = block[first * _ENTRY : (first + n) * _ENTRY]
            for j in range(5):
                for i in range(4 if j < 4 else 2):
                    start = lane * _LANE_BYTES + i
                    words[j][start : start + n * stride : stride] = part[j * 4 + i :: _ENTRY]
        w0, w1, w2, w3, w4 = (memoryview(w) for w in words)
        for k in range(span):
            s = k * stride
            e = s + stride
            a = (init + pc) & m
            c = (a + pb) & m
            b = (a + fb(w1[s:e], "little")) & m
            a = (a + fb(w0[s:e], "little")) & m
            c = (c + fb(w2[s:e], "little")) & m
            # mix
            a = ((a | h) - c) & m
            a ^= ((c << 4) | (c >> 28)) & m
            c = (c + b) & m
            b = ((b | h) - a) & m
            b ^= ((a << 6) | (a >> 26)) & m
            a = (a + c) & m
            c = ((c | h) - b) & m
            c ^= ((b << 8) | (b >> 24)) & m
            b = (b + a) & m
            a = ((a | h) - c) & m
            a ^= ((c << 16) | (c >> 16)) & m
            c = (c + b) & m
            b = ((b | h) - a) & m
            b ^= ((a << 19) | (a >> 13)) & m
            a = (a + c) & m
            c = ((c | h) - b) & m
            c ^= ((b << 4) | (b >> 28)) & m
            b = (b + a) & m
            # the six-byte tail, then final
            a = (a + fb(w3[s:e], "little")) & m
            b = (b + fb(w4[s:e], "little")) & m
            c ^= b
            c = ((c | h) - (((b << 14) | (b >> 18)) & m)) & m
            a ^= c
            a = ((a | h) - (((c << 11) | (c >> 21)) & m)) & m
            b ^= a
            b = ((b | h) - (((a << 25) | (a >> 7)) & m)) & m
            c ^= b
            c = ((c | h) - (((b << 16) | (b >> 16)) & m)) & m
            a ^= c
            a = ((a | h) - (((c << 4) | (c >> 28)) & m)) & m
            b ^= a
            b = ((b | h) - (((a << 14) | (a >> 18)) & m)) & m
            c ^= b
            c = ((c | h) - (((b << 24) | (b >> 8)) & m)) & m
            pc, pb = c, b
            done = ends.get(first + k + 1)
            if done is not None:
                for lane in done:
                    results[lane] = (pc >> (64 * lane)) & _M32
        for view in (w0, w1, w2, w3, w4):
            view.release()
    return results


# ─── reading ─────────────────────────────────────────────────────────────────


def _check_dir(path: Path) -> None:
    """`path` is a folder and not a link (a link is never followed)."""
    try:
        st = longpath.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        raise CascMissingError(f"{path} is not there", path) from None
    except OSError as exc:
        raise CascUnreadableError(f"cannot read {path} ({exc.strerror or exc})", path) from exc
    if is_link(path, st):
        raise CascUnreadableError(f"{path} is a link; links are not followed", path)
    if not stat.S_ISDIR(st.st_mode):
        raise CascUnreadableError(f"{path} is not a folder", path)


def _linked(exc: snapshot.LinkedPathError, path: Path) -> CascUnreadableError:
    """The refusal of a link the walk from the install root met (M16-79), in
    M16-65's words. Every folder between the root and a CASC file was
    `lstat`-ed by `_check_dir` just before the read and was no link, so a
    linked folder met now became one while wowlab read it; a file that is
    itself a link is said as any reader says it."""
    said = exc if exc.final else exc.changed_while_read()
    return CascUnreadableError(str(said), path)


def _read(path: Path, limit: int, root: Path) -> bytes:
    """The bytes of `path`, read-only, whole, bounded, the handle closed;
    opened from the install `root` one folder at a time (M16-79)."""
    try:
        return snapshot.read_regular_file(path, limit=limit, root=root)
    except FileNotFoundError:
        raise CascMissingError(f"{path} is not there", path) from None
    except snapshot.LinkedPathError as exc:
        raise _linked(exc, path) from exc
    except snapshot.UnsafeReadError as exc:
        raise CascUnreadableError(f"cannot read {path} ({exc})", path) from exc
    except OSError as exc:  # refused, or a link (ELOOP)
        raise CascUnreadableError(f"cannot read {path} ({exc.strerror or exc})", path) from exc


def _build_number(version: str) -> int | None:
    last = version.rsplit(".", 1)[-1].strip()
    ok = last.isascii() and last.isdecimal() and len(last) <= _BUILD_DIGITS
    return int(last) if ok else None


def select_build_row(install: Install, flavor: Flavor | str) -> tuple[Flavor, BuildInfoRow]:
    """The flavor (a `Flavor` of `install`, or its folder name) and its
    product's one `Active` row of `.build.info`. Refused with
    `BuildRowError` when the flavor is not in the install, names no
    product, or its product has no `Active` row or more than one. A
    product with no row while others have one is named as a folder left
    over from a version no longer installed (`count` 0); a `.build.info`
    that lists no product at all is said to list nothing wowlab can read."""
    if isinstance(flavor, str):
        found = next((f for f in install.flavors if f.folder == flavor), None)
        if found is None:
            raise BuildRowError(
                f"no flavor folder {flavor!r} in {install.root}", "", 0, install.root
            )
        flavor = found
    product = flavor.product
    if not product:
        raise BuildRowError(
            f"the flavor folder {flavor.folder!r} names no product in its .flavor.info",
            "",
            0,
            flavor.path,
        )
    mine = [r for r in install.products if (r.product or "").strip() == product]
    rows = [r for r in mine if r.is_active]
    if not mine:
        # Other products are listed and this one is not: the folder is what
        # an uninstalled version left behind (M15-15). No product listed at
        # all (an empty file, no Product column) says nothing about the
        # folder, only that the file cannot be read this way.
        if any((r.product or "").strip() for r in install.products):
            message = (
                f"the folder {flavor.folder!r} is left over from a game version no longer "
                f"installed: this install's .build.info has no row for its product "
                f"{product!r} (`wowlab install show` lists the versions that are)."
            )
        else:
            message = (
                ".build.info lists no game version wowlab can read "
                "(`wowlab install show` shows what it holds)."
            )
        raise BuildRowError(message, product, 0, install.root / ".build.info")
    if len(rows) != 1:
        branches = ", ".join((r.branch or "").strip() or "(empty)" for r in mine)
        cells = ", ".join(repr(r.active or "") for r in mine)
        active = "none is" if not rows else f"{len(rows)} are"
        plural = "s" if len(mine) != 1 else ""
        saw = (
            f".build.info has {len(mine)} row{plural} for the product {product!r} "
            f"(branches {branches}; Active cells {cells}), and {active} Active"
        )
        raise BuildRowError(
            f"{saw}. wowlab reads the build of the one Active row and does not pick "
            "between rows (`wowlab install show` lists them).",
            product,
            len(rows),
            install.root / ".build.info",
        )
    return flavor, rows[0]


def _hex_key(text: str | None, what: str, path: Path | None) -> str:
    key = (text or "").strip().lower()
    if not _HEX_KEY.fullmatch(key):
        raise CascMalformedError(f"{what} is not a 32-digit hex key: {text!r}", path)
    return key


def build_config_path(root: Path, build_key: str) -> Path:
    """`Data/config/<k[0:2]>/<k[2:4]>/<k>` under the install `root`."""
    key = _hex_key(build_key, "the build key", None)
    return root / _DATA / _CONFIG / key[0:2] / key[2:4] / key


def parse_build_config(data: bytes, key: str, path: Path | None = None) -> BuildConfig:
    """A build config's text (LAB_FORMATS §10): its MD5 must be `key`, its
    name; `#` lines and blank lines are skipped, every other line is kept as
    a `key = value` pair (split at the first `=`; a line with none is kept
    with an empty value). `root` must be one hex key and `encoding` two,
    each given once."""
    key = _hex_key(key, "the build key", path)
    digest = hashlib.md5(data, usedforsecurity=False).hexdigest()
    if digest != key:
        raise CascMalformedError(
            f"the build config's MD5 is {digest}, not its name {key}: "
            "a partial or changed file is not read",
            path,
        )
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CascMalformedError(f"the build config is not UTF-8 ({exc})", path) from exc
    pairs: list[tuple[str, str]] = []
    for line in text.split("\n"):
        line = line.removesuffix("\r").strip()
        if not line or line.startswith("#"):
            continue
        name, _, value = line.partition("=")
        pairs.append((name.strip(), value.strip()))

    def one(name: str, parts: int) -> list[str]:
        values = [v for n, v in pairs if n == name]
        if len(values) != 1:
            raise CascMalformedError(
                f"the build config has {len(values)} {name!r} lines; exactly one is needed", path
            )
        cells = values[0].split()
        if len(cells) != parts:
            raise CascMalformedError(
                f"the build config's {name!r} has {len(cells)} values; {parts} expected", path
            )
        return [_hex_key(c, f"the build config's {name!r}", path) for c in cells]

    (root,) = one("root", 1)
    encoding_ckey, encoding_ekey = one("encoding", 2)
    return BuildConfig(
        key=key,
        root=root,
        encoding_ckey=encoding_ckey,
        encoding_ekey=encoding_ekey,
        pairs=tuple(pairs),
    )


def read_build_config(root: Path, build_key: str) -> BuildConfig:
    """Read and check the build config `build_key` names under `root`."""
    key = _hex_key(build_key, "the build key", root / ".build.info")
    path = build_config_path(root, key)
    for folder in (root / _DATA, root / _DATA / _CONFIG, path.parent.parent, path.parent):
        _check_dir(folder)
    return parse_build_config(_read(path, _CONFIG_LIMIT, root), key, path)


def bucket_of(key: bytes) -> int:
    """The bucket of an encoding key: its first nine bytes XORed together,
    the two nibbles of that XORed again (LAB_FORMATS §10)."""
    x = 0
    for byte in key[:KEY_BYTES]:
        x ^= byte
    return (x & 0xF) ^ (x >> 4)


def _entry_at(entries: bytes, i: int) -> IndexEntry:
    base = i * _ENTRY + KEY_BYTES
    field = int.from_bytes(entries[base : base + 5], "big")
    size = int.from_bytes(entries[base + 5 : base + 9], "little")
    return IndexEntry(archive=field >> _OFFSET_BITS, offset=field & _OFFSET_MASK, size=size)


def parse_index_file(data: bytes, bucket: int, version: int, name: str = "") -> IndexFile:
    """Parse one `.idx` file and check its header: the header hash, version
    7, the bucket its name gives, the spec `4/5/9/30`, the entries block
    inside the file and a whole number of entries. The entries hash is
    checked by `_check_entries` (all files at once); the key order there too."""
    path = Path(name) if name else None
    if len(data) < 8:
        raise CascMalformedError(f"{name}: {len(data)} bytes, too short for a header", path)
    header_size, header_hash = struct.unpack_from("<II", data, 0)
    if header_size < _HEADER_FIELDS.size or header_size > _MAX_HEADER:
        raise CascMalformedError(f"{name}: a header of {header_size} bytes is not read", path)
    if 8 + header_size > len(data):
        raise CascMalformedError(f"{name}: the header runs past the end of the file", path)
    header = data[8 : 8 + header_size]
    got = hashlittle(header)
    if got != header_hash:
        raise CascMalformedError(
            f"{name}: header hash {got:#010x}, the file says {header_hash:#010x}{_RETRY}", path
        )
    idx_version, idx_bucket, extra, *spec, header_u64 = _HEADER_FIELDS.unpack_from(header, 0)
    if idx_version != _INDEX_VERSION:
        raise CascUnsupportedError(
            f"{name}: index version {idx_version}; this reader knows {_INDEX_VERSION}", path
        )
    if tuple(spec) != _SPEC:
        raise CascUnsupportedError(
            f"{name}: entry spec {'/'.join(map(str, spec))}; this reader knows "
            f"{'/'.join(map(str, _SPEC))}",
            path,
        )
    if extra != 0:
        raise CascUnsupportedError(
            f"{name}: extra byte {extra}; this reader knows only 0, and what another value "
            "means is not known",
            path,
        )
    if idx_bucket != bucket:
        raise CascMalformedError(
            f"{name}: the header says bucket {idx_bucket}, the name {bucket}", path
        )
    block = (8 + header_size + 15) & ~15
    if block + 8 > len(data):
        raise CascMalformedError(f"{name}: no entries block after the header", path)
    entries_size, entries_hash = struct.unpack_from("<II", data, block)
    start = block + 8
    if start + entries_size > len(data):
        raise CascMalformedError(
            f"{name}: the entries block ({entries_size} bytes) runs past the end of the file",
            path,
        )
    if entries_size % _ENTRY:
        raise CascMalformedError(
            f"{name}: the entries block ({entries_size} bytes) is not whole {_ENTRY}-byte entries",
            path,
        )
    return IndexFile(
        bucket=bucket,
        version=version,
        header_size=header_size,
        header_hash=header_hash,
        extra=extra,
        entries_hash=entries_hash,
        header_u64=header_u64,
        entries=data[start : start + entries_size],
    )


_KEYS = struct.Struct(f"{KEY_BYTES}s{_ENTRY - KEY_BYTES}x")


def _key_buckets(entries: bytes) -> bytes:
    """`bucket_of` of every entry's key, one byte each, for the whole block
    at once: the nine key-byte columns XORed as big integers."""
    n = len(entries) // _ENTRY
    if n == 0:
        return b""
    x = 0
    for j in range(KEY_BYTES):
        x ^= int.from_bytes(entries[j::_ENTRY], "big")
    nibbles = int.from_bytes(b"\x0f" * n, "big")
    return ((x & nibbles) ^ ((x >> 4) & nibbles)).to_bytes(n, "big")


def _placement(file: IndexFile) -> tuple[int, int]:
    """(entries from the previous bucket, other entries out of place). An
    entry whose key's bucket is not the file's counts in the first when its
    key's bucket is the one before and it is a 30-byte record header at
    offset 30 x the file's bucket; any other counts in the second."""
    previous = (file.bucket - 1) % BUCKETS
    not_here = re.compile(b"[^%s]" % re.escape(bytes([file.bucket])))
    buckets = _key_buckets(file.entries)
    from_previous = out_of_place = 0
    for found in not_here.finditer(buckets):
        i = found.start()
        entry = _entry_at(file.entries, i)
        header = entry.size == _RECORD_HEADER and entry.offset == _RECORD_HEADER * file.bucket
        if buckets[i] == previous and header:
            from_previous += 1
        else:
            out_of_place += 1
    return from_previous, out_of_place


def _check_entries(files: Sequence[IndexFile], names: Sequence[str], data_dir: Path) -> None:
    """Every file's entries hash, and its keys in strictly rising order (the
    lookup's binary search relies on it; every file at 70450 is so); then
    the entries outside their key's bucket are counted (`_placement`)."""
    for file, got, name in zip(
        files, _entries_hashes([f.entries for f in files]), names, strict=True
    ):
        if got != file.entries_hash:
            raise CascMalformedError(
                f"{name}: entries hash {got:#010x}, the file says "
                f"{file.entries_hash:#010x}{_RETRY}",
                data_dir / name,
            )
        keys = list(map(operator.itemgetter(0), _KEYS.iter_unpack(file.entries)))
        if not all(map(operator.lt, keys, keys[1:])):
            raise CascMalformedError(
                f"{name}: the entries are not in strictly rising key order", data_dir / name
            )
        file.keys = keys
        file.from_previous, file.out_of_place = _placement(file)


def load_index(root: Path) -> tuple[CascIndex, tuple[BucketVersion, ...]]:
    """Read every bucket's newest `.idx` under `root/Data/data` into one
    lookup, and say which version each bucket took and which it did not."""
    data_dir = root / _DATA / _DATA_DATA
    for folder in (root / _DATA, data_dir):
        _check_dir(folder)
    try:
        names = [e.name for e in longpath.entries(data_dir)]
    except OSError as exc:
        raise CascUnreadableError(
            f"cannot list {data_dir} ({exc.strerror or exc})", data_dir
        ) from exc
    found: dict[int, list[int]] = {}
    skipped: list[str] = []
    for name in names:
        match = _INDEX_NAME.fullmatch(name)
        if match is None:
            # data.NNN, shmem, index.lock.0, the .lru file: not opened. An
            # `.idx`-like name is listed in the report, and not opened either.
            if _INDEX_LIKE.fullmatch(name):
                skipped.append(name)
            continue
        bucket, version = int(match[1], 16), int(match[2], 16)
        if bucket >= BUCKETS:
            raise CascUnsupportedError(
                f"{name}: bucket {bucket}; this reader knows {BUCKETS}", data_dir / name
            )
        found.setdefault(bucket, []).append(version)
    if not found:
        raise CascMissingError(f"no .idx file in {data_dir}", data_dir)
    files: list[IndexFile] = []
    taken_names: list[str] = []
    for bucket in sorted(found):
        version = max(found[bucket])
        name = f"{bucket:02x}{version:08x}.idx"
        path = data_dir / name
        files.append(parse_index_file(_read(path, _INDEX_LIMIT, root), bucket, version, name))
        taken_names.append(name)
    _check_entries(files, taken_names, data_dir)
    versions = tuple(
        BucketVersion(
            bucket=f.bucket,
            version=f.version,
            file=name,
            entries=len(f.keys),
            header_size=f.header_size,
            header_hash=f.header_hash,
            extra_bytes=f.extra,
            entries_hash=f.entries_hash,
            header_u64=f.header_u64,
            entries_from_previous_bucket=f.from_previous,
            entries_out_of_place=f.out_of_place,
            not_taken=tuple(sorted((v for v in found[f.bucket] if v != f.version), reverse=True)),
        )
        for f, name in zip(files, taken_names, strict=True)
    )
    return CascIndex(files, skipped), versions


def open_storage(install: Install, flavor: Flavor | str) -> CascStorage:
    """Open one flavor's build in the install's shared `Data/`: its
    `.build.info` row, its build config and the local index, with the
    report. Every file is read and closed before this returns."""
    started = time.perf_counter()
    flavor, row = select_build_row(install, flavor)
    root = install.root
    build_key = _hex_key(row.build_key, "the Active row's Build Key", root / ".build.info")
    config = read_build_config(root, build_key)
    index_started = time.perf_counter()
    index, versions = load_index(root)
    finished = time.perf_counter()
    version = (row.version or "").strip()
    report = CascIndexReport(
        product=flavor.product,
        version=version,
        build=_build_number(version) if version else None,
        build_key=build_key,
        root=config.root,
        encoding_ckey=config.encoding_ckey,
        encoding_ekey=config.encoding_ekey,
        bucket_count=len(versions),
        entry_count=sum(v.entries for v in versions),
        versions=versions,
        newest_taken=tuple(v.bucket for v in versions if v.not_taken),
        missing_buckets=index.missing_buckets,
        skipped_files=index.skipped,
        index_seconds=round(finished - index_started, 3),
        open_seconds=round(finished - started, 3),
    )
    return CascStorage(Path(root), row, config, index, report)


# ─── archives and BLTE (M15-04) ──────────────────────────────────────────────


def _octets(data: Buffer) -> memoryview:
    """`data` as a flat, contiguous view of unsigned bytes, whatever buffer
    it is (a strided or multi-dimensional view is copied once)."""
    view = memoryview(data)
    if not view.c_contiguous:
        view = memoryview(view.tobytes())
    return view if view.format == "B" and view.ndim == 1 else view.cast("B")


def _check_limit(limit: int) -> None:
    """A read's cap is a whole number of bytes: a negative one would turn
    into "no bound" inside zlib, so it is refused outright."""
    if limit < 0:
        raise ValueError(f"the read's cap is {limit}; it must be 0 or more")


def mode_text(byte: int) -> str:
    """A mode or cipher byte as one character, or `\\xNN` when it is not
    printable ASCII."""
    return chr(byte) if 0x20 < byte < 0x7F else f"\\x{byte:02x}"


def archive_path(root: Path, archive: int) -> Path:
    """`Data/data/data.<archive:03d>` under the install `root`."""
    return root / _DATA / _DATA_DATA / f"data.{archive:03d}"


def parse_record_header(
    data: Buffer, key: bytes, entry: IndexEntry, path: Path | None = None
) -> RecordHeader:
    """The 30-byte record header at the start of `data`, checked against
    the index: its hash field, read back to front, starts with the nine
    bytes of `key`; its size is the entry's; its checksum A is lookup3
    `hashlittle` of the 22 bytes before it, seeded `0x3D6BE971`. A
    mismatch means the index and the archive disagree (one of them was
    rewritten since the index was read) and is refused, never read around."""
    view = _octets(data)
    if len(view) < RECORD_HEADER_SIZE:
        raise CascMalformedError(
            f"a record header is {RECORD_HEADER_SIZE} bytes; {len(view)} are there", path
        )
    field, size, flags, checksum_a, checksum_b = _RECORD_FIELDS.unpack_from(view, 0)
    stored = field[::-1]
    want = bytes(key[:KEY_BYTES])
    if stored[:KEY_BYTES] != want:
        raise CascMalformedError(
            f"the record at offset {entry.offset} of archive {entry.archive} is for the key "
            f"{stored[:KEY_BYTES].hex()}, not {want.hex()}{_RETRY}",
            path,
        )
    if size != entry.size:
        raise CascMalformedError(
            f"the record header says {size} bytes, the index {entry.size}{_RETRY}", path
        )
    got = hashlittle(bytes(view[:_CHECKSUM_A_SPAN]), _CHECKSUM_A_SEED)
    if got != checksum_a:
        raise CascMalformedError(
            f"the record header's checksum is {checksum_a:#010x}, its bytes give "
            f"{got:#010x}{_RETRY}",
            path,
        )
    return RecordHeader(
        hash_field=stored.hex(),
        size=size,
        flags=flags.hex(),
        checksum_a=checksum_a,
        checksum_b=checksum_b,
    )


def parse_blte(data: Buffer, path: Path | None = None) -> BlteLayout:
    """A BLTE's header and chunk table (LAB_FORMATS §10), every size
    checked against the bytes there before any block is touched: the magic,
    a header size that is 0 (one block, the rest of the data) or exactly
    the flag byte `0x0F`, a 24-bit block count (at most `BLOCK_LIMIT`) and
    that many 24-byte rows (stored size, decoded size, MD5), inside the
    data; each block at least its mode byte; the stored sizes adding up to
    exactly the bytes after the header. Data that is not BLTE at all (one
    record at 70450) is refused as unsupported. Nothing is decoded and
    nothing is allocated past the rows."""
    view = _octets(data)
    n = len(view)
    if n < _BLTE_PREAMBLE:
        raise CascMalformedError(f"a BLTE of {n} bytes has no room for its header", path)
    if view[:4] != _BLTE_MAGIC:
        # One record at 70450 is not BLTE: the build config's `patch`
        # manifest, stored as it is (magic `PA`; LAB_FORMATS §10).
        raise CascUnsupportedError(
            f"the record is not BLTE (it starts {bytes(view[:4])!r}); this reader decodes "
            "BLTE only",
            path,
        )
    (header_size,) = struct.unpack_from(">I", view, 4)
    if header_size == 0:
        if n == _BLTE_PREAMBLE:
            raise CascMalformedError("a BLTE with no chunk table and no block", path)
        only = BlteBlock(
            encoded_size=n - _BLTE_PREAMBLE,
            decoded_size=None,
            md5=None,
            mode=mode_text(view[_BLTE_PREAMBLE]),
        )
        return BlteLayout(header_size=0, blocks=(only,), encoded_size=n, decoded_size=None)
    table = _BLTE_PREAMBLE + _CHUNK_TABLE_HEAD
    if header_size < table:
        raise CascMalformedError(f"a BLTE header of {header_size} bytes holds no chunk table", path)
    if header_size > n:
        raise CascMalformedError(
            f"the BLTE header ({header_size} bytes) runs past the end of the data ({n} bytes)",
            path,
        )
    flag = view[_BLTE_PREAMBLE]
    if flag != _CHUNK_TABLE_FLAG:
        raise CascUnsupportedError(
            f"a BLTE chunk table flag {flag:#04x}; this reader knows {_CHUNK_TABLE_FLAG:#04x}", path
        )
    count = int.from_bytes(view[_BLTE_PREAMBLE + 1 : table], "big")
    if count == 0:
        raise CascMalformedError("a BLTE chunk table of no blocks", path)
    if count > BLOCK_LIMIT:
        raise CascTooLargeError(
            f"a BLTE chunk table of {count} blocks, over the reader's {BLOCK_LIMIT}",
            count,
            BLOCK_LIMIT,
            path,
        )
    if header_size != table + count * _CHUNK_ENTRY.size:
        raise CascMalformedError(
            f"a BLTE header of {header_size} bytes cannot hold {count} chunk rows "
            f"({table + count * _CHUNK_ENTRY.size} bytes)",
            path,
        )
    rows = [_CHUNK_ENTRY.unpack_from(view, table + i * _CHUNK_ENTRY.size) for i in range(count)]
    stored = sum(r[0] for r in rows)
    if header_size + stored != n:
        raise CascMalformedError(
            f"the chunk table's stored sizes add up to {stored} bytes; the BLTE holds "
            f"{n - header_size} after its header",
            path,
        )
    blocks: list[BlteBlock] = []
    at = header_size
    for i, (encoded, decoded, digest) in enumerate(rows):
        if encoded == 0:
            raise CascMalformedError(f"block {i} is 0 bytes: no room for its mode byte", path)
        blocks.append(
            BlteBlock(
                encoded_size=encoded,
                decoded_size=decoded,
                md5=digest.hex(),
                mode=mode_text(view[at]),
            )
        )
        at += encoded
    return BlteLayout(
        header_size=header_size,
        blocks=tuple(blocks),
        encoded_size=n,
        decoded_size=sum(r[1] for r in rows),
    )


def _refuse_mode(block: memoryview, i: int, path: Path | None) -> NoReturn:
    """Raise for a block whose mode is not `N` or `Z`: `E` names its key,
    the rest are unsupported. The block's payload is never decoded."""
    mode = block[0]
    if mode != ord("E"):
        text = mode_text(mode)
        what = {"4": "LZ4", "F": "a nested BLTE, which is never recursed into"}.get(text, "")
        raise UnsupportedBlockMode(
            f"block {i} is in mode {text!r}{f' ({what})' if what else ''}; this reader "
            "decodes 'N' and 'Z' only",
            text,
            i,
            path,
        )
    # E: key-name length, key name, IV length, IV, cipher byte, then the data.
    body = block[1:]
    if not len(body):
        raise CascMalformedError(f"block {i} is encrypted, and its key name is cut short", path)
    key_len = body[0]
    if key_len != _KEY_NAME_BYTES:
        raise CascMalformedError(
            f"block {i} is encrypted, and its key name is {key_len} bytes; a key name is "
            f"{_KEY_NAME_BYTES}",
            path,
        )
    iv_at = 1 + key_len
    if iv_at >= len(body):
        raise CascMalformedError(f"block {i} is encrypted, and its key name is cut short", path)
    cipher_at = iv_at + 1 + body[iv_at]
    if cipher_at >= len(body):
        raise CascMalformedError(f"block {i} is encrypted, and its header is cut short", path)
    key_name = bytes(body[1:iv_at])[::-1].hex().upper()
    cipher = mode_text(body[cipher_at])
    raise EncryptedContent(
        f"block {i} is encrypted with the key {key_name} (cipher {cipher!r}); wowlab does "
        "not decrypt game files",
        key_name,
        i,
        cipher,
        path,
    )


def _inflate_steps(
    block: memoryview, room: Callable[[], int], i: int, path: Path | None
) -> Iterator[bytes]:
    """The inflated bytes of a `Z` block's payload, step by step: each step
    asks zlib for at most `min(_STEP, room())` bytes and hands it at most one
    `_FEED`-byte slice of the payload (the next slice only once zlib has used
    the last; otherwise what it left of it), so neither the output of a step
    nor zlib's copy of unused input ever grows with the block, and the work
    is linear in its size. One whole zlib stream, nothing after it: a stream
    that ends before the payload does is refused, as is one the payload ends
    first."""
    inflater = zlib.decompressobj()
    pos = 0
    pending: bytes | memoryview = b""
    try:
        while True:
            if not pending:
                if pos >= len(block):
                    raise CascMalformedError(f"block {i}'s zlib stream is cut short", path)
                pending = block[pos : pos + _FEED]
                pos += len(pending)
            chunk = inflater.decompress(pending, min(_STEP, room()))
            pending = inflater.unconsumed_tail
            if chunk:
                yield chunk
            if inflater.eof:
                break
    except zlib.error as exc:
        raise CascMalformedError(f"block {i} is not a zlib stream ({exc})", path) from None
    if inflater.unused_data or pos < len(block):
        raise CascMalformedError(f"block {i} has bytes after its zlib stream", path)


def _inflate_into(
    out: bytearray, at: int, block: memoryview, want: int, i: int, path: Path | None
) -> None:
    """Inflate a `Z` block's payload into `out[at : at + want]` (by
    `_inflate_steps`), never asking zlib for a byte past `want + 1`: exactly
    `want` bytes."""
    produced = 0

    def room() -> int:
        return want + 1 - produced

    for chunk in _inflate_steps(block, room, i, path):
        if produced + len(chunk) > want:
            raise CascMalformedError(f"block {i} inflates past its declared {want} bytes", path)
        out[at + produced : at + produced + len(chunk)] = chunk
        produced += len(chunk)
    if produced != want:
        raise CascMalformedError(
            f"block {i} inflates to {produced} bytes; the chunk table says {want}", path
        )


def _measure(block: memoryview, limit: int, i: int, path: Path | None) -> int:
    """How many bytes a `Z` block without a declared size inflates to, found
    by `_inflate_steps` with the steps thrown away, stopping as soon as
    `limit` is passed (`CascTooLargeError`)."""
    produced = 0

    def room() -> int:
        return limit + 1 - produced

    for chunk in _inflate_steps(block, room, i, path):
        produced += len(chunk)
        if produced > limit:
            raise CascTooLargeError(
                f"block {i} inflates past the read's cap of {limit} bytes", produced, limit, path
            )
    return produced


def decode_blte(data: Buffer, *, limit: int = DECODE_LIMIT, path: Path | None = None) -> bytearray:
    """The decoded bytes of one BLTE (`parse_blte` for its layout), as one
    `bytearray` of exactly the decoded size, returned without a copy.

    Before anything is decoded or allocated: the declared decoded size is
    held to `limit` (`CascTooLargeError`), and every block is checked: its
    stored bytes' MD5 against the chunk table (`CascMalformedError`), then
    its mode: `N` and `Z` pass; `E` raises `EncryptedContent` with its key
    name; `4`, `F` and any other byte raise `UnsupportedBlockMode` (an `F`
    block's payload is never parsed, so a nested BLTE is never recursed
    into). Then each block is decoded: `N` is its bytes after the mode byte,
    exactly its declared size; `Z` is one zlib stream inflated in steps
    straight into its slice of the output, to exactly its declared size and
    never a byte past it, so the peak is the output plus one step. A BLTE
    without a chunk table has one block, no MD5 and no declared size; a
    `Z` block there is inflated once to measure (bounded at `limit`) and
    once more into an exact buffer. A `limit` below 0 is a `ValueError`. A
    Lab read is checked by the file's content key (M15-05) and these MD5s,
    never by its encoding key."""
    _check_limit(limit)
    view = _octets(data)
    layout = parse_blte(view, path)
    if layout.decoded_size is not None and layout.decoded_size > limit:
        raise CascTooLargeError(
            f"the BLTE decodes to {layout.decoded_size} bytes, over the read's cap of {limit}",
            layout.decoded_size,
            limit,
            path,
        )
    spans: list[memoryview] = []
    at = layout.header_size or _BLTE_PREAMBLE
    for i, row in enumerate(layout.blocks):
        block = view[at : at + row.encoded_size]
        at += row.encoded_size
        if row.md5 is not None:
            got = hashlib.md5(block, usedforsecurity=False).hexdigest()
            if got != row.md5:
                raise CascMalformedError(
                    f"block {i}'s MD5 is {got}; the chunk table says {row.md5}{_RETRY}", path
                )
        if block[0] not in (_MODE_PLAIN, _MODE_ZLIB):
            _refuse_mode(block, i, path)
        spans.append(block)
    if layout.decoded_size is not None:
        out = bytearray(layout.decoded_size)
    else:
        (only,) = spans
        if only[0] == _MODE_PLAIN:
            size = len(only) - 1
            if size > limit:
                raise CascTooLargeError(
                    f"block 0 holds {size} bytes, over the read's cap of {limit}", size, limit, path
                )
        else:
            size = _measure(only[1:], limit, 0, path)
        out = bytearray(size)
    at = 0
    for i, (row, block) in enumerate(zip(layout.blocks, spans, strict=True)):
        payload = block[1:]
        want = len(out) - at if row.decoded_size is None else row.decoded_size
        if block[0] == _MODE_PLAIN:
            if len(payload) != want:
                raise CascMalformedError(
                    f"block {i} is plain and holds {len(payload)} bytes; the chunk table "
                    f"says {want}",
                    path,
                )
            out[at : at + want] = payload
        else:
            _inflate_into(out, at, payload, want, i, path)
        at += want
    return out


def read_record(root: Path, entry: IndexEntry, *, limit: int = DECODE_LIMIT) -> bytes:
    """The bytes of one archive record (its 30-byte header and its BLTE)
    that `entry` names, read from `Data/data/data.<archive:03d>` under the
    install `root`.

    A ranged read, as bounded as `snapshot.read_regular_file`: the archive
    is opened from `root` one folder at a time with
    `snapshot.open_regular_file_from_root` (read-only, a link on the way or
    at the end refused, a regular file only; M16-79), the record's range is checked against
    the file's size, the range alone is read (never more than `entry.size`
    bytes, itself held to `limit` plus the header before the open), and the
    descriptor is closed on every path. No `mmap`; no handle outlives the
    call."""
    _check_limit(limit)
    for folder in (root / _DATA, root / _DATA / _DATA_DATA):
        _check_dir(folder)
    path = archive_path(root, entry.archive)
    if entry.size < RECORD_HEADER_SIZE:
        raise CascMalformedError(
            f"an index entry of {entry.size} bytes cannot hold a record header", path
        )
    if entry.size - RECORD_HEADER_SIZE > limit:
        raise CascTooLargeError(
            f"the record holds {entry.size - RECORD_HEADER_SIZE} bytes of BLTE, over the "
            f"read's cap of {limit}",
            entry.size - RECORD_HEADER_SIZE,
            limit,
            path,
        )
    try:
        fd, st = snapshot.open_regular_file_from_root(path, root)
    except FileNotFoundError:
        raise CascMissingError(f"{path} is not there", path) from None
    except snapshot.LinkedPathError as exc:
        raise _linked(exc, path) from exc
    except snapshot.UnsafeReadError as exc:
        raise CascUnreadableError(f"cannot read {path} ({exc})", path) from exc
    except OSError as exc:  # refused, or a link (ELOOP)
        raise CascUnreadableError(f"cannot read {path} ({exc.strerror or exc})", path) from exc
    chunks: list[bytes] = []
    total = 0
    try:
        end = entry.offset + entry.size
        if end > st.st_size:
            raise CascMalformedError(
                f"the record ends at byte {end}, past the end of {path.name} "
                f"({st.st_size} bytes){_RETRY}",
                path,
            )
        os.lseek(fd, entry.offset, os.SEEK_SET)
        while total < entry.size:
            chunk = os.read(fd, entry.size - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
    except OSError as exc:
        raise CascUnreadableError(f"cannot read {path} ({exc.strerror or exc})", path) from exc
    finally:
        os.close(fd)
    if total < entry.size:
        raise CascMalformedError(
            f"{path.name} ended {entry.size - total} bytes into the record{_RETRY}", path
        )
    return b"".join(chunks)


def read_encoded(
    storage: CascStorage, ekey: bytes, *, limit: int = DECODE_LIMIT
) -> bytearray | None:
    """The decoded bytes of the file whose encoding key is `ekey` (at least
    its first nine bytes), as `decode_blte` returns them, or `None` when
    the local index does not list it (`BucketMissingError` when its bucket
    has no index file). The record header is checked against the index
    (`parse_record_header`) and the BLTE decoded under `limit`
    (`decode_blte`)."""
    _check_limit(limit)
    entry = storage.index.find(ekey)
    if entry is None:
        return None
    path = archive_path(storage.root, entry.archive)
    record = read_record(storage.root, entry, limit=limit)
    view = memoryview(record)
    parse_record_header(view, ekey, entry, path)
    return decode_blte(view[RECORD_HEADER_SIZE:], limit=limit, path=path)


# ─── encoding, root and the source (M15-05) ──────────────────────────────────

# The encoding file (LAB_FORMATS §10): a 22-byte big-endian header (`EN`,
# version, the two hash sizes, the two page sizes in KiB, the two page
# counts, a flags byte, the ESpec block's size), the ESpec strings, the
# content-key page index (first content key, page MD5), the content-key
# pages, then the encoding-key spec pages, which this reader does not need.
_ENCODING_MAGIC = b"EN"
_ENCODING_HEADER = struct.Struct(">2sBBBHHIIBI")
_ENCODING_VERSION = 1
_HASH_BYTES = 16  # an MD5: the content and encoding keys at 70450
_ENTRY_HEAD = 1 + 5 + _HASH_BYTES  # key count, 40-bit size, content key
_KIB = 1024

# The root file (LAB_FORMATS §10): magic `MFST` (bytes `TSFM`), the header
# size, the version, total and named file counts; then blocks of (count,
# flags, ...) followed by `count` int32 file-id deltas, `count` content keys
# and, unless the block says `NoNameHash` and the file has unnamed files,
# `count` 64-bit name hashes.
_ROOT_MAGIC = b"TSFM"
_ROOT_HEADER = struct.Struct("<4sIIII")
_ROOT_HEADER_SIZE = 24  # the header of versions 1 and 2, its padding included
_ROOT_V1_BLOCK = struct.Struct("<III")  # count, content flags, locale flags
_ROOT_V2_BLOCK = struct.Struct("<IIIIB")  # count, locale flags, flag word, flag word, flag byte
_ROOT_VERSIONS = (1, 2)
_NAME_HASH = 8
# The most root blocks with rows a root may have. Each becomes a span and
# an `array`, and `RootTable.find` bisects every taken span, so a root of
# many tiny blocks costs time and memory the bytes do not show (a constructed
# 64 MiB root of one-row blocks took 5 s to parse, 9 s a lookup and 1.26 GB
# resident). The root at 70450 has 916; empty blocks are counted, not kept.
ROOT_BLOCK_LIMIT = 65_536

# Root content flags (wowdev.wiki/TACT#Root; LAB_FORMATS §10). The values
# are the format's, not a flavor's.
ROOT_LOAD_ON_WINDOWS = 0x8
ROOT_LOAD_ON_MACOS = 0x10
ROOT_LOW_VIOLENCE = 0x80
ROOT_DO_NOT_LOAD = 0x100
ROOT_ENCRYPTED = 0x8000000
ROOT_NO_NAME_HASH = 0x10000000
# Bit 0x1 has no settled name (**[verify]**). At 70450, 96,382 file data ids
# have two rows taken, one in a block with this bit and one without, of
# different content, and for all but 22 of them only the one without it is
# in the local index: the client fetched almost none of those rows' content
# (LAB_FORMATS §10, amendment of 2026-10-19). So rows without it are tried
# first.
ROOT_FLAG_1 = 0x1
# Bit 0x4 is `Install` in wowdev.wiki's table (from memory, **[verify]**):
# possibly a file the Battle.net app writes loose outside the archives. At
# 70450, 4 of the 20 ids with no local copy are in one macOS-only block
# carrying it (LAB_FORMATS §10, amendment of 2026-10-19).
ROOT_INSTALL = 0x4

Platform = Literal["macos", "windows"]
FoundFrom = Literal["install", "given"]  # where a locale or a platform came from
# A client skips a root block whose content flags meet its platform's mask:
# macOS `0x108` (Windows-only and do-not-load), Windows `0x110`.
PLATFORM_SKIP: dict[str, int] = {
    "macos": ROOT_LOAD_ON_WINDOWS | ROOT_DO_NOT_LOAD,
    "windows": ROOT_LOAD_ON_MACOS | ROOT_DO_NOT_LOAD,
}

# Root locale flags by locale name (wowdev.wiki/TACT#Root, from memory
# **[verify]** for every one but enUS, 0x2 at 70450). The locale a read
# uses comes from the install (`locale_of`), never from here.
LOCALE_FLAGS: dict[str, int] = {
    "enUS": 0x2,
    "koKR": 0x4,
    "frFR": 0x10,
    "deDE": 0x20,
    "zhCN": 0x40,
    "esES": 0x80,
    "zhTW": 0x100,
    "enGB": 0x200,
    "enCN": 0x400,
    "enTW": 0x800,
    "esMX": 0x1000,
    "ruRU": 0x2000,
    "ptBR": 0x4000,
    "itIT": 0x8000,
    "ptPT": 0x10000,
}
_LOCALE_SHAPE = re.compile(r"[a-z]{2}[A-Z]{2}")
_FDID_LIMIT = 1 << 31  # a file data id is a non-negative int32

FileState = Literal["local", "not_local", "not_in_build", "encrypted", "unknown_id"]
# §17.1's words for the four states, and the fifth for an id in no table.
STATE_WORDS: dict[str, str] = {
    "local": "local",
    "not_local": "not in your client's local files",
    "not_in_build": "not part of this game version's files",
    "encrypted": "encrypted",
    "unknown_id": "unknown id",
}
# `not_in_build`'s words for an id the root lists only in blocks this client
# skips (another locale or platform, or low violence), and for one listed
# only for the speech locale, which the reader does not filter by: the file
# is part of this game version, only not among what this client loads
# (M15-06 domain review, 2026-11-18).
WORDS_NOT_LOADED = "not among the files this client loads for your language and platform"
WORDS_SPEECH_ONLY = "listed only for your speech language, which wowlab does not read"
# What every `not_local` stat says, first in its note (M15-06 domain review):
# wowlab fetches nothing, and whether the game would is not known.
NOTE_NOT_LOCAL = (
    "it is part of this game version but not on this computer; wowlab never downloads game "
    "files, and whether the game fetches it later is not yet confirmed"
)
# The same for an id listed in a block flagged `Install`: such a file may be
# a loose file on disk rather than in the archives (domain review, round 2).
NOTE_LOOSE_FILE = (
    "it is part of this game version but not in the game-data archives; it may be on disk "
    "as a loose file in the flavor folder (for example inside the .app). wowlab never "
    "downloads game files"
)
_NOT_LISTED = "this game version's file list does not name it"


class CascLocaleError(CascError):
    """The locale a read filters the root by cannot be said: the Active
    row's `Tags` cell names no locale this reader knows. The message never
    repeats the cell (it carries a geo-IP token)."""


class CascPlatformError(CascError):
    """The platform cannot be said from the flavor folder's layout: it has
    neither a client bundle (`*.app`) nor an executable (`*.exe`), or both."""


class FileUnavailable(CascError):  # noqa: N818 - one of §17.1's states, raised by `read`
    """`CascSource.read` was asked for a file it cannot give: `state` is
    `not_local`, `not_in_build` or `unknown_id` (an encrypted file raises
    `EncryptedContent` instead), `fdid` the id asked for."""

    def __init__(self, message: str, fdid: int, state: FileState) -> None:
        super().__init__(message)
        self.fdid = fdid
        self.state: FileState = state


class ContentMismatch(CascMalformedError):  # noqa: N818 - named for what it is
    """A decoded file whose MD5 is not its content key, still so after the
    index was read again once."""

    def __init__(self, message: str, content_key: str, got: str, path: Path | None = None) -> None:
        super().__init__(message, path)
        self.content_key = content_key
        self.got = got


class EncodingHeader(BaseModel):
    """The encoding file's 22-byte header. Page sizes are in bytes."""

    model_config = ConfigDict(frozen=True)

    version: int
    ckey_size: int
    ekey_size: int
    ckey_page_size: int
    espec_page_size: int
    ckey_page_count: int
    espec_page_count: int
    flags: int
    espec_size: int


class EncodingEntry(BaseModel):
    """One content key's row: the decoded size and its encoding keys, in
    the file's order (one content key may have several)."""

    model_config = ConfigDict(frozen=True)

    ckey: bytes
    size: int
    ekeys: tuple[bytes, ...]


class EncodingTable:
    """The content-key half of the encoding file, in memory: the page index
    (each page's first content key, for `bisect`) and the pages. A lookup is
    one `bisect` and a scan of one page, its MD5 checked first; no
    dictionary of every key is built."""

    def __init__(
        self,
        header: EncodingHeader,
        data: bytes | bytearray,
        first_keys: list[bytes],
        index_at: int,
        pages_at: int,
        path: Path | None = None,
    ) -> None:
        self.header = header
        self._data = data
        self._first = first_keys
        self._index_at = index_at
        self._pages_at = pages_at
        self._path = path

    def __len__(self) -> int:
        """The number of content-key pages."""
        return len(self._first)

    def lookup(self, ckey: bytes) -> EncodingEntry | None:
        """The row of `ckey` (16 bytes), or `None` when the file lists no
        such content key. The page is checked against its MD5 first; an
        entry that runs past its page is refused."""
        if len(ckey) != _HASH_BYTES:
            raise ValueError(f"a content key is {_HASH_BYTES} bytes; got {len(ckey)}")
        page = bisect.bisect_right(self._first, bytes(ckey)) - 1
        if page < 0:
            return None
        size = self.header.ckey_page_size
        start = self._pages_at + page * size
        with memoryview(self._data) as whole:
            view = whole[start : start + size]
            at = self._index_at + page * 2 * _HASH_BYTES + _HASH_BYTES
            if hashlib.md5(view, usedforsecurity=False).digest() != whole[at : at + _HASH_BYTES]:
                raise CascMalformedError(
                    f"the encoding file's content-key page {page} does not match its MD5",
                    self._path,
                )
            pos = 0
            while pos < size:
                count = view[pos]
                if count == 0:
                    break  # the rest of the page is padding
                end = pos + _ENTRY_HEAD + count * _HASH_BYTES
                if end > size:
                    raise CascMalformedError(
                        f"an entry of the encoding file's page {page} runs past the page",
                        self._path,
                    )
                if view[pos + 6 : pos + _ENTRY_HEAD] == ckey:
                    ekeys = tuple(
                        bytes(view[e : e + _HASH_BYTES])
                        for e in range(pos + _ENTRY_HEAD, end, _HASH_BYTES)
                    )
                    file_size = int.from_bytes(view[pos + 1 : pos + 6], "big")
                    return EncodingEntry(ckey=bytes(ckey), size=file_size, ekeys=ekeys)
                pos = end
        return None

    def key_counts(self) -> dict[int, int]:
        """How many content keys have one encoding key, two, …, over every
        page, each page's MD5 checked; for derived fixtures and tests."""
        counts: dict[int, int] = {}
        size = self.header.ckey_page_size
        with memoryview(self._data) as whole:
            for page in range(len(self._first)):
                start = self._pages_at + page * size
                view = whole[start : start + size]
                at = self._index_at + page * 2 * _HASH_BYTES + _HASH_BYTES
                if (
                    hashlib.md5(view, usedforsecurity=False).digest()
                    != whole[at : at + _HASH_BYTES]
                ):
                    raise CascMalformedError(
                        f"the encoding file's content-key page {page} does not match its MD5",
                        self._path,
                    )
                pos = 0
                while pos < size and view[pos]:
                    count = view[pos]
                    counts[count] = counts.get(count, 0) + 1
                    pos += _ENTRY_HEAD + count * _HASH_BYTES
                if pos > size:
                    raise CascMalformedError(
                        f"an entry of the encoding file's page {page} runs past the page",
                        self._path,
                    )
        return dict(sorted(counts.items()))


def parse_encoding(data: bytes | bytearray, path: Path | None = None) -> EncodingTable:
    """The encoding file's header, page index and content-key pages, every
    size checked before anything is read: the magic and version 1, 16-byte
    hashes, a content-key page size that is not zero, the ESpec block, the
    page index and the pages inside the data, and the page index's first
    keys strictly rising (`bisect` relies on it). A `bytearray` is cut, in
    place, to the end of the content-key pages: the encoding-key spec pages
    are not needed (at 70450, 56 MB of the 141.6)."""
    n = len(data)
    if n < _ENCODING_HEADER.size:
        raise CascMalformedError(f"an encoding file of {n} bytes has no room for its header", path)
    magic, version, ck, ek, ck_kib, es_kib, ck_pages, es_pages, flags, espec = (
        _ENCODING_HEADER.unpack_from(data, 0)
    )
    if magic != _ENCODING_MAGIC:
        raise CascMalformedError(f"not an encoding file (it starts {bytes(magic)!r})", path)
    if version != _ENCODING_VERSION:
        raise CascUnsupportedError(
            f"encoding version {version}; this reader knows {_ENCODING_VERSION}", path
        )
    if (ck, ek) != (_HASH_BYTES, _HASH_BYTES):
        raise CascUnsupportedError(
            f"encoding hash sizes {ck} and {ek}; this reader knows {_HASH_BYTES}", path
        )
    if ck_kib == 0:
        raise CascMalformedError("the encoding file's content-key page size is zero", path)
    header = EncodingHeader(
        version=version,
        ckey_size=ck,
        ekey_size=ek,
        ckey_page_size=ck_kib * _KIB,
        espec_page_size=es_kib * _KIB,
        ckey_page_count=ck_pages,
        espec_page_count=es_pages,
        flags=flags,
        espec_size=espec,
    )
    index_at = _ENCODING_HEADER.size + espec
    pages_at = index_at + ck_pages * 2 * _HASH_BYTES
    end = pages_at + ck_pages * header.ckey_page_size
    if end > n:
        raise CascMalformedError(
            f"the encoding file's {ck_pages} content-key pages end at byte {end}, past its "
            f"{n} bytes",
            path,
        )
    first = [
        bytes(data[at : at + _HASH_BYTES]) for at in range(index_at, pages_at, 2 * _HASH_BYTES)
    ]
    if not all(map(operator.lt, first, first[1:])):
        raise CascMalformedError(
            "the encoding file's page index is not in strictly rising key order", path
        )
    if isinstance(data, bytearray):
        del data[end:]
    return EncodingTable(header, data, first, index_at, pages_at, path)


class RootReport(BaseModel):
    """What the root file held and what the filter took. `skipped_blocks`
    counts the blocks left out by why (`locale`, `platform`,
    `low_violence`; the first reason that applies, in that order).
    `empty_blocks` counts the blocks of no rows, which are neither taken nor
    skipped and keep no place in the tables (so a root of millions of them
    costs nothing per lookup)."""

    model_config = ConfigDict(frozen=True)

    version: int
    header_size: int
    total_files: int
    named_files: int
    blocks: int
    records: int
    blocks_taken: int
    records_taken: int
    encrypted_blocks: int
    encrypted_blocks_taken: int
    skipped_blocks: tuple[tuple[str, int], ...]
    empty_blocks: int
    locale: str
    locale_flag: int
    platform: str


class RootHit(BaseModel):
    """One root row taken for a file data id: its content key and its
    block's content and locale flags."""

    model_config = ConfigDict(frozen=True)

    ckey: bytes
    content_flags: int
    locale_flags: int


class _Span:
    """One block's run of rows in a `RootTable`'s arrays."""

    __slots__ = ("content", "hi", "lo", "locale")

    def __init__(self, lo: int, hi: int, content: int, locale: int) -> None:
        self.lo = lo
        self.hi = hi
        self.content = content
        self.locale = locale


class RootTable:
    """The root's rows for one locale and platform: the file data ids of
    every block taken, one rising run per block, in an `array`, and their
    content keys in one buffer; and the ids of the blocks skipped, without
    their keys, so a file the filter left out can be told from one the root
    never had. No per-row object is kept."""

    def __init__(
        self,
        report: RootReport,
        ids: array[int],
        ckeys: bytearray,
        taken: list[_Span],
        skipped_ids: array[int],
        skipped: list[_Span],
        names: bytes = b"",
        named: Sequence[tuple[int, int]] = (),
    ) -> None:
        self.report = report
        self._ids = ids
        self._ckeys = ckeys
        self._taken = taken
        self._skipped_ids = skipped_ids
        self._skipped = skipped
        # The name hashes of the taken blocks that carry them, 8 bytes each
        # as stored (little-endian), and per such block (its first row in
        # `_ids`, its first hash in `names`, counted in hashes).
        self._names = names
        self._named = tuple(named)

    def __len__(self) -> int:
        """The rows taken (an id in two blocks counts twice)."""
        return len(self._ids)

    def find(self, fdid: int) -> list[RootHit]:
        """Every row taken for `fdid`, in file order (one per block taken
        that lists it)."""
        hits: list[RootHit] = []
        for span in self._taken:
            i = bisect.bisect_left(self._ids, fdid, span.lo, span.hi)
            if i < span.hi and self._ids[i] == fdid:
                ckey = bytes(self._ckeys[i * _HASH_BYTES : (i + 1) * _HASH_BYTES])
                hits.append(
                    RootHit(ckey=ckey, content_flags=span.content, locale_flags=span.locale)
                )
        return hits

    def find_named(self, path: str) -> list[int]:
        """The file data ids of every row taken whose name hash is
        `name_hash(path)`, in file order. A block flagged as having no name
        hashes names nothing; nothing but the hash is compared, so a path
        that shares a hash with another names that one too."""
        needle = struct.pack("<Q", name_hash(path))
        starts = [first_hash for _, first_hash in self._named]
        found: list[int] = []
        at = self._names.find(needle)
        while at >= 0:
            if at % _NAME_HASH == 0:  # a match across two hashes is no match
                h = at // _NAME_HASH
                k = bisect.bisect_right(starts, h) - 1
                first_row, first_hash = self._named[k]
                found.append(self._ids[first_row + h - first_hash])
            at = self._names.find(needle, at + 1)
        return found

    def skipped_flags(self, fdid: int) -> list[tuple[int, int]]:
        """(content flags, locale flags) of every skipped block that lists
        `fdid`."""
        found: list[tuple[int, int]] = []
        for span in self._skipped:
            i = bisect.bisect_left(self._skipped_ids, fdid, span.lo, span.hi)
            if i < span.hi and self._skipped_ids[i] == fdid:
                found.append((span.content, span.locale))
        return found

    def ids(self) -> Iterator[int]:
        """Every file data id taken, block by block (an id in two blocks
        comes twice); for derived fixtures and tests."""
        return iter(self._ids)

    def rows(self) -> Iterator[tuple[int, bytes, int, int]]:
        """(file data id, content key, content flags, locale flags) of every
        row taken, block by block; for derived fixtures and tests."""
        for span in self._taken:
            for i in range(span.lo, span.hi):
                ckey = bytes(self._ckeys[i * _HASH_BYTES : (i + 1) * _HASH_BYTES])
                yield self._ids[i], ckey, span.content, span.locale

    def skipped_rows(self) -> Iterator[tuple[int, int, int]]:
        """(file data id, content flags, locale flags) of every row of the
        blocks skipped, block by block; for derived fixtures and tests."""
        for span in self._skipped:
            for fdid in self._skipped_ids[span.lo : span.hi]:
                yield fdid, span.content, span.locale


def _block_ids(deltas: memoryview, block: int, path: Path | None) -> array[int]:
    """A block's file data ids from its int32 deltas: the first is the id,
    each next one the last plus one plus its delta. A negative delta (ids
    that would not rise) or an id past int32 is refused."""
    raw = array("i")
    raw.frombytes(deltas)
    if sys.byteorder != "little":
        raw.byteswap()
    if raw and min(raw) < 0:
        raise CascMalformedError(f"root block {block} has a negative file id delta", path)
    try:
        return array(
            "i",
            itertools.islice(
                itertools.accumulate(map(operator.add, raw, itertools.repeat(1)), initial=-1),
                1,
                None,
            ),
        )
    except OverflowError:
        raise CascMalformedError(f"root block {block} has a file id past int32", path) from None


def _skip_reason(locales: int, content: int, flag: int, mask: int) -> str | None:
    if not locales & flag:
        return "locale"
    if content & mask:
        return "platform"
    if content & ROOT_LOW_VIOLENCE:
        return "low_violence"
    return None


def parse_root(
    data: Buffer, *, locale: str, platform: Platform, path: Path | None = None
) -> RootTable:
    """The root file (LAB_FORMATS §10), versions 1 and 2, filtered for one
    locale and platform: a block is taken when its locale flags include
    `locale`'s, its content flags miss `platform`'s mask (`PLATFORM_SKIP`)
    and it is not `LowViolence`. Each block's size is checked against the
    bytes left before any of it is read (a count of 2**32 is refused, never
    allocated), and its ids must rise. More than `ROOT_BLOCK_LIMIT` blocks
    with rows are refused. Version 2's content flags are its two
    flag words and its flag byte, `f1 | f2 | (f3 << 17)`."""
    flag = LOCALE_FLAGS.get(locale)
    if flag is None:
        raise CascLocaleError(f"the locale {locale!r} is not one this reader knows")
    mask = PLATFORM_SKIP.get(platform)
    if mask is None:
        raise CascPlatformError(f"the platform {platform!r} is not one this reader knows")
    view = _octets(data)
    n = len(view)
    if n < _ROOT_HEADER.size:
        raise CascMalformedError(f"a root file of {n} bytes has no room for its header", path)
    magic, header_size, version, total, named = _ROOT_HEADER.unpack_from(view, 0)
    if magic != _ROOT_MAGIC:
        raise CascUnsupportedError(
            f"the root file starts {bytes(magic)!r}, not the MFST header this reader knows", path
        )
    if header_size < _ROOT_HEADER_SIZE:
        raise CascUnsupportedError(
            f"a root header of {header_size} bytes (an MFST root before version 1); this "
            "reader knows versions 1 and 2",
            path,
        )
    if header_size > n:
        raise CascMalformedError(
            f"the root header ({header_size} bytes) runs past the end of the file ({n} bytes)",
            path,
        )
    if version not in _ROOT_VERSIONS:
        raise CascUnsupportedError(f"root version {version}; this reader knows 1 and 2", path)
    nameless = total != named
    head = _ROOT_V1_BLOCK if version == 1 else _ROOT_V2_BLOCK
    ids: array[int] = array("i")
    skipped_ids: array[int] = array("i")
    ckeys = bytearray()
    names = bytearray()
    named_spans: list[tuple[int, int]] = []
    taken: list[_Span] = []
    skipped: list[_Span] = []
    reasons: dict[str, int] = {}
    records = encrypted = encrypted_taken = blocks = empty = 0
    pos = header_size
    while pos < n:
        if n - pos < head.size:
            raise CascMalformedError(f"root block {blocks}'s header is cut short", path)
        if version == 1:
            count, content, locales = _ROOT_V1_BLOCK.unpack_from(view, pos)
        else:
            count, locales, f1, f2, f3 = _ROOT_V2_BLOCK.unpack_from(view, pos)
            content = f1 | f2 | (f3 << 17)
        pos += head.size
        if count == 0:
            empty += 1
            blocks += 1
            continue
        if blocks - empty >= ROOT_BLOCK_LIMIT:
            raise CascMalformedError(
                f"the root has more than {ROOT_BLOCK_LIMIT} blocks with rows, the reader's limit",
                path,
            )
        has_names = not (nameless and content & ROOT_NO_NAME_HASH)
        per = 4 + _HASH_BYTES + (_NAME_HASH if has_names else 0)
        need = count * per
        if need > n - pos:
            raise CascMalformedError(
                f"root block {blocks} lists {count} files ({need} bytes); {n - pos} bytes remain",
                path,
            )
        block_ids = _block_ids(view[pos : pos + 4 * count], blocks, path)
        keys_at = pos + 4 * count
        pos += need
        records += count
        encrypted += bool(content & ROOT_ENCRYPTED)
        why = _skip_reason(locales, content, flag, mask)
        if why is None:
            if has_names:
                named_spans.append((len(ids), len(names) // _NAME_HASH))
                names_at = keys_at + _HASH_BYTES * count
                names += view[names_at : names_at + _NAME_HASH * count]
            taken.append(_Span(len(ids), len(ids) + count, content, locales))
            ids.extend(block_ids)
            ckeys += view[keys_at : keys_at + _HASH_BYTES * count]
            encrypted_taken += bool(content & ROOT_ENCRYPTED)
        else:
            reasons[why] = reasons.get(why, 0) + 1
            skipped.append(_Span(len(skipped_ids), len(skipped_ids) + count, content, locales))
            skipped_ids.extend(block_ids)
        blocks += 1
    report = RootReport(
        version=version,
        header_size=header_size,
        total_files=total,
        named_files=named,
        blocks=blocks,
        records=records,
        blocks_taken=len(taken),
        records_taken=len(ids),
        encrypted_blocks=encrypted,
        encrypted_blocks_taken=encrypted_taken,
        skipped_blocks=tuple(sorted(reasons.items())),
        empty_blocks=empty,
        locale=locale,
        locale_flag=flag,
        platform=platform,
    )
    return RootTable(report, ids, ckeys, taken, skipped_ids, skipped, bytes(names), named_spans)


def _tagged_locale(tags: str | None, suffix: str) -> str | None:
    """The locale token before `suffix` (`text?` or `speech?`) in the first
    `:`-separated group of `tags` that ends so, or None."""
    for group in (tags or "").split(":"):
        tokens = group.split()
        if len(tokens) >= 2 and tokens[-1] == suffix and _LOCALE_SHAPE.fullmatch(tokens[-2]):
            return tokens[-2]
    return None


def locales_of(tags: str | None) -> tuple[str, str | None]:
    """The text locale and the speech locale the Active row's `Tags` cell
    names: the tokens before `text?` and `speech?` in its `:`-separated
    groups (`… xxYY text?`). The text locale is the one the root is filtered
    by; when the cell has no `text?` group the speech locale stands in for
    it. Refused with `CascLocaleError` when there is neither, or the one used
    is not in `LOCALE_FLAGS`; the message never repeats the cell (it holds a
    geo-IP token). The speech locale is None when the cell names none."""
    text = _tagged_locale(tags, "text?")
    speech = _tagged_locale(tags, "speech?")
    used = text or speech
    if used is None:
        raise CascLocaleError(
            "the Active row's Tags cell in .build.info names no locale (a token such as "
            "'xxYY text?'), so the root cannot be filtered"
        )
    if used not in LOCALE_FLAGS:
        raise CascLocaleError(f"the build's locale {used!r} is not one this reader knows")
    return used, speech


def locale_of(tags: str | None) -> str:
    """The locale the root is filtered by: `locales_of`'s first."""
    return locales_of(tags)[0]


def platform_of(flavor_dir: Path) -> Platform:
    """The platform a flavor folder's layout shows: `macos` for a client
    bundle (a `*.app` folder), `windows` for an executable (a `*.exe`
    file). Neither or both is refused with `CascPlatformError`. Names only:
    nothing in the folder is opened, and a link is not followed."""
    try:
        found = longpath.entries(flavor_dir)
    except OSError as exc:
        raise CascUnreadableError(
            f"cannot list {flavor_dir} ({exc.strerror or exc})", flavor_dir
        ) from exc
    mac = win = False
    for entry in found:
        name = entry.name.casefold()
        mac = mac or (name.endswith(".app") and entry.is_dir(follow_symlinks=False))
        win = win or (name.endswith(".exe") and entry.is_file(follow_symlinks=False))
    if mac != win:
        return "macos" if mac else "windows"
    seen = (
        "both a client bundle (.app) and an executable (.exe)"
        if mac
        else "neither a client bundle (.app) nor an executable (.exe)"
    )
    raise CascPlatformError(
        f"the flavor folder {flavor_dir.name!r} has {seen}, so which root blocks this "
        "client loads cannot be said",
        flavor_dir,
    )


class CascFileStat(BaseModel):
    """Where one file data id stands (§17.1's four states, and `unknown_id`
    for an id the caller says is in no table and the root does not list;
    `words` is `STATE_WORDS[state]` but for `not_in_build` of an id listed only
    in blocks this client skips, `WORDS_NOT_LOADED` or `WORDS_SPEECH_ONLY`).
    When local: the content key, the encoding key the local index lists and
    the decoded size (the encoding file's). `key_names` are the encryption
    key names met, one per encrypted local copy; `content_keys` and
    `encoding_keys` every key tried, in order."""

    model_config = ConfigDict(frozen=True)

    fdid: int
    state: FileState
    words: str
    content_key: str | None = None
    encoding_key: str | None = None
    size: int | None = None
    content_keys: tuple[str, ...] = ()
    encoding_keys: tuple[str, ...] = ()
    key_names: tuple[str, ...] = ()
    note: str | None = None


class CascSourceReport(BaseModel):
    """What opening a source found and how long each part took, in
    seconds. Holds nothing of the `Tags` cell but the locale."""

    model_config = ConfigDict(frozen=True)

    index: CascIndexReport
    locale: str  # the text locale: the root is filtered by it alone
    locale_from: FoundFrom  # `install`: the Active row's Tags cell
    # The speech locale the Tags cell names (None when none, or the locale
    # was given). When it differs from `locale`, files the root lists only
    # for it are `not_in_build` here, and `stat` says so in its note.
    speech_locale: str | None
    platform: str
    platform_from: FoundFrom  # `install`: the flavor folder's layout
    encoding: EncodingHeader
    encoding_ekey: str  # the encoding key the encoding file was read by
    root_ekey: str  # the encoding key the root file was read by
    root: RootReport
    encoding_seconds: float  # reading, decoding, checking and indexing the encoding file
    root_seconds: float  # reading, decoding, checking and filtering the root
    open_seconds: float  # the whole open


def _md5_hex(data: Buffer) -> str:
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


def _reload_index(storage: CascStorage) -> None:
    """Read the local index again, in place (the one re-open on a mismatch)."""
    storage.index, _ = load_index(storage.root)


class CascSource:
    """One flavor's build, readable by file data id: the storage (build
    config and local index), the encoding table and the filtered root, all
    in memory, no file open. `read` decodes a file and checks it by its
    content key; `stat` says where a file stands without decoding it.

    On a content-key mismatch, or a record the index and the archive
    disagree on, the index is read again, once per call, and the read tried
    again; a second failure is raised (the agent or the client may be
    writing `Data/data`). `reopens` counts the re-reads."""

    def __init__(
        self,
        storage: CascStorage,
        encoding: EncodingTable,
        root: RootTable,
        report: CascSourceReport,
    ) -> None:
        self.storage = storage
        self.encoding = encoding
        self.root = root
        self.report = report
        self.reopens = 0

    def _reopen(self) -> None:
        # Counted before the re-read, so a re-read that raises still uses
        # the call's one: `read` and `stat` derive "already re-read" from it.
        self.reopens += 1
        _reload_index(self.storage)

    def _hits(self, fdid: int) -> list[RootHit]:
        """The root rows of `fdid` in the order they are tried: rows of
        blocks not flagged `Encrypted` before the rest, so a plain copy is
        tried first; within each, rows without `ROOT_FLAG_1` before rows
        with it (the content this client fetched, at 70450); otherwise file
        order (a stable sort): two local rows of different content in
        blocks alike in those flags (515 ids at 70450) give the first in the
        file, wow.export's rule from memory (**[verify]**: the client may
        pick the narrower locale's block)."""
        if not 0 <= fdid < _FDID_LIMIT:
            return []
        return sorted(
            self.root.find(fdid),
            key=lambda h: (
                bool(h.content_flags & ROOT_ENCRYPTED),
                bool(h.content_flags & ROOT_FLAG_1),
            ),
        )

    def _absent(self, fdid: int, in_table: bool | None) -> CascFileStat:
        """The stat of an id the root takes no row for. An id the root lists
        only in blocks this client skips is `not_in_build` in its own words
        (`WORDS_NOT_LOADED`, or `WORDS_SPEECH_ONLY` when the skipped rows are
        for the speech locale): it is part of this game version, just not
        among what this client loads (M15-06 domain review, 2026-11-18)."""
        if not 0 <= fdid < _FDID_LIMIT:
            return CascFileStat(
                fdid=fdid,
                state="unknown_id",
                words=STATE_WORDS["unknown_id"],
                note="a file data id is a whole number from 0 to 2,147,483,647",
            )
        others = self.root.skipped_flags(fdid)
        if others:
            flags = "; ".join(f"content flags {c:#x}, locale flags {lo:#x}" for c, lo in others)
            speech = self.report.speech_locale
            bit = LOCALE_FLAGS.get(speech, 0) if speech is not None else 0
            if speech != self.report.locale and any(lo & bit for _, lo in others):
                # The client may load it for its speech language; this reader
                # filters by the text locale alone (LAB_FORMATS §10, [verify]).
                words = WORDS_SPEECH_ONLY
                note = (
                    f"your speech language is {speech}; wowlab reads the files for your text "
                    f"language ({self.report.locale}) alone ({flags})"
                )
            else:
                words = WORDS_NOT_LOADED
                note = (
                    "this game version's file list names it only for another language or "
                    f"platform, or for a low-violence client ({flags})"
                )
            return CascFileStat(fdid=fdid, state="not_in_build", words=words, note=note)
        if in_table is False:
            return CascFileStat(
                fdid=fdid,
                state="unknown_id",
                words=STATE_WORDS["unknown_id"],
                note=f"{_NOT_LISTED}, and the caller says no game table names it",
            )
        note = _NOT_LISTED
        if in_table is None:
            note += "; whether a game table names it was not checked"
        return CascFileStat(
            fdid=fdid, state="not_in_build", words=STATE_WORDS["not_in_build"], note=note
        )

    def _probe(self, ekey: bytes, limit: int) -> tuple[IndexEntry, str | None] | None:
        """`None` when `ekey` is not in the local index; else its entry and
        the key name of its first encrypted block (None when it has none):
        the record is read, its header checked and its chunk table read;
        nothing is decoded."""
        entry = self.storage.index.find(ekey)
        if entry is None:
            return None
        path = archive_path(self.storage.root, entry.archive)
        view = memoryview(read_record(self.storage.root, entry, limit=limit))
        parse_record_header(view, ekey, entry, path)
        blte = view[RECORD_HEADER_SIZE:]
        layout = parse_blte(blte, path)
        at = layout.header_size or _BLTE_PREAMBLE
        for i, block in enumerate(layout.blocks):
            if block.mode == "E":
                try:
                    _refuse_mode(blte[at : at + block.encoded_size], i, path)
                except EncryptedContent as exc:
                    return entry, exc.key_name
            at += block.encoded_size
        return entry, None

    def _probe_once(
        self, ekey: bytes, limit: int, reopened: bool
    ) -> tuple[IndexEntry, str | None] | None:
        """`_probe`, the index read again on a disagreement unless this call
        has already read it (`reopened`)."""
        try:
            return self._probe(ekey, limit)
        except CascMalformedError:
            if reopened:
                raise
            self._reopen()
            return self._probe(ekey, limit)

    def stat(
        self, fdid: int, *, in_table: bool | None = None, limit: int = DECODE_LIMIT
    ) -> CascFileStat:
        """Where `fdid` stands: `local` (a root row whose content key has an
        encoding key in the local index, with no encrypted block),
        `encrypted` (every local copy has an encrypted block: a file in an
        `Encrypted` root block is tried through its other rows and keys
        first), `not_local` (in the root, no copy in the local index) or
        `not_in_build` (no root row for this locale and platform). An id the
        root does not list is `unknown_id` only when the caller vouches that
        no game table names it (`in_table=False`); with `in_table=None` (not
        checked) or `True` it is `not_in_build`, the note saying which. An id
        outside int32's non-negative range is always `unknown_id`. Reads
        each candidate record's header and chunk table; decodes nothing. A
        candidate the index and its archive still disagree on after the one
        re-read, or one that is not BLTE, is passed over for the next; the
        first such error is raised when no candidate is local."""
        _check_limit(limit)
        hits = self._hits(fdid)
        if not hits:
            return self._absent(fdid, in_table)
        ckeys = tuple(dict.fromkeys(h.ckey for h in hits))
        ekeys: list[bytes] = []
        names: list[str] = []
        failed: CascError | None = None
        unlisted = 0
        start = self.reopens  # one re-read per call, whatever a retry raises
        for ckey in ckeys:
            row = self.encoding.lookup(ckey)
            if row is None:
                unlisted += 1
                continue
            for ekey in row.ekeys:
                ekeys.append(ekey)
                try:
                    probed = self._probe_once(ekey, limit, self.reopens != start)
                except CascMalformedError as exc:  # raised only after the re-read
                    failed = failed or exc
                    continue
                except CascUnsupportedError as exc:
                    failed = failed or exc
                    continue
                if probed is None:
                    continue
                if probed[1] is not None:
                    names.append(probed[1])
                    continue
                return CascFileStat(
                    fdid=fdid,
                    state="local",
                    words=STATE_WORDS["local"],
                    content_key=ckey.hex(),
                    encoding_key=ekey.hex(),
                    size=row.size,
                    content_keys=tuple(c.hex() for c in ckeys),
                    encoding_keys=tuple(e.hex() for e in ekeys),
                    key_names=tuple(dict.fromkeys(names)),
                )
        if failed is not None:
            raise failed
        state: FileState = "encrypted" if names else "not_local"
        notes: list[str] = []
        if unlisted:
            notes.append(f"{unlisted} of its content keys are not in the encoding file")
        if state == "not_local":
            loose = any(h.content_flags & ROOT_INSTALL for h in hits)
            notes.insert(0, NOTE_LOOSE_FILE if loose else NOTE_NOT_LOCAL)
            if all(h.content_flags & ROOT_FLAG_1 for h in hits):
                notes.append(
                    "listed only in parts of the file list whose meaning is not confirmed; "
                    "on the install measured, the game had downloaded almost none of them"
                )
        return CascFileStat(
            fdid=fdid,
            state=state,
            words=STATE_WORDS[state],
            content_key=ckeys[0].hex(),
            content_keys=tuple(c.hex() for c in ckeys),
            encoding_keys=tuple(e.hex() for e in ekeys),
            key_names=tuple(dict.fromkeys(names)),
            note="; ".join(notes) or None,
        )

    def read(self, fdid: int, *, limit: int = DECODE_LIMIT) -> memoryview:
        """The decoded bytes of `fdid` as a read-only `memoryview` of
        `decode_blte`'s own buffer, not copied (a `bytes` copy would double
        the peak at the cap; §17.9), whose MD5 is its content key: checked
        on every read. The root
        rows are tried in `_hits`' order, then each content key's encoding
        keys in the encoding file's order. A copy that is encrypted, that
        still does not match its content key (or that the index and its
        archive still disagree on) after the one re-read of the index, or
        whose BLTE this reader does not decode, is passed over for the next
        candidate; the index is read again at most once per call. When no
        candidate gives the file, the first error met is raised, in this
        order: `ContentMismatch`, another `CascMalformedError`, a
        `CascUnsupportedError`, `EncryptedContent`; else `FileUnavailable`
        (none local, or the root does not list the id)."""
        _check_limit(limit)
        hits = self._hits(fdid)
        if not hits:
            absent = self._absent(fdid, None)
            raise FileUnavailable(
                f"file {fdid} is {absent.words}: {absent.note}", fdid, absent.state
            )
        mismatch: ContentMismatch | None = None
        malformed: CascMalformedError | None = None
        unsupported: CascUnsupportedError | None = None
        encrypted: EncryptedContent | None = None
        start = self.reopens  # one re-read per call, whatever a retry raises
        for ckey in dict.fromkeys(h.ckey for h in hits):
            row = self.encoding.lookup(ckey)
            if row is None:
                continue
            for ekey in row.ekeys:
                try:
                    data = self._read_checked(ckey, ekey, limit, self.reopens != start, fdid)
                except EncryptedContent as exc:
                    encrypted = encrypted or exc
                    continue
                except ContentMismatch as exc:
                    mismatch = mismatch or exc
                    continue
                except CascMalformedError as exc:
                    malformed = malformed or exc
                    continue
                except CascUnsupportedError as exc:
                    unsupported = unsupported or exc
                    continue
                if data is not None:
                    return memoryview(data).toreadonly()
        for first in (mismatch, malformed, unsupported, encrypted):
            if first is not None:
                raise first
        raise FileUnavailable(
            f"file {fdid} is {STATE_WORDS['not_local']}: no copy of it is in the local index",
            fdid,
            "not_local",
        )

    def _read_checked(
        self, ckey: bytes, ekey: bytes, limit: int, reopened: bool, fdid: int
    ) -> bytearray | None:
        """`ekey`'s decoded bytes checked against `ckey` (None when the
        index does not list it), the index read again once, at most, on a
        disagreement or a mismatch, and not at all when this call has
        already read it (`reopened`). The caller derives `reopened` from
        `reopens`, so a retry that raises anything still counts."""
        while True:
            try:
                data = read_encoded(self.storage, ekey, limit=limit)
            except CascMalformedError:
                if reopened:
                    raise
                self._reopen()
                reopened = True
                continue
            if data is None:
                return None
            got = _md5_hex(data)
            if got == ckey.hex():
                return data
            del data
            if reopened:
                raise ContentMismatch(
                    f"file {fdid} decodes to bytes whose MD5 is {got}, not its content key "
                    f"{ckey.hex()}, after the index was read again{_RETRY}",
                    ckey.hex(),
                    got,
                    archive_path(self.storage.root, 0).parent,
                )
            self._reopen()
            reopened = True


def _read_by_ckey(
    storage: CascStorage, ckey: str, ekeys: Sequence[bytes], what: str
) -> tuple[bytearray, bytes]:
    """A file the build config names by content key (the encoding file, the
    root), read through the first of `ekeys` that gives bytes matching
    `ckey`. The index is read again at most once, on a disagreement or a
    mismatch; a key that still fails is passed over for the next, and the
    first failure is raised when none gives the file. Returns the bytes and
    the encoding key they were read by."""
    folder = archive_path(storage.root, 0).parent
    reopened = False
    failed: CascError | None = None
    for ekey in ekeys:
        while True:
            try:
                data = read_encoded(storage, ekey)
            except CascMalformedError as exc:
                if reopened:
                    failed = failed or exc
                    break
                _reload_index(storage)
                reopened = True
                continue
            except CascUnsupportedError as exc:
                failed = failed or exc
                break
            if data is None:
                break
            got = _md5_hex(data)
            if got == ckey:
                return data, ekey
            del data
            if reopened:
                failed = failed or ContentMismatch(
                    f"the {what} decodes to bytes whose MD5 is {got}, not its content key "
                    f"{ckey}{_RETRY}",
                    ckey,
                    got,
                    folder,
                )
                break
            _reload_index(storage)
            reopened = True
    if failed is not None:
        raise failed
    raise CascMissingError(f"the {what} ({ckey}) is not in the local index{_RETRY}", folder)


def open_source(
    install: Install,
    flavor: Flavor | str,
    *,
    locale: str | None = None,
    platform: Platform | None = None,
) -> CascSource:
    """Open one flavor's build for reads by file data id: the storage
    (`open_storage`), the encoding file (named by the build config, read by
    its encoding key, checked by its content key) and the root (its content
    key from the build config, its encoding keys from the encoding file,
    checked the same way), filtered for the build's locale (`locale_of` the
    Active row's `Tags`) and the flavor folder's platform (`platform_of`),
    unless given. Every file is read and closed before this returns."""
    started = time.perf_counter()
    flavor, row = select_build_row(install, flavor)
    locale_from: FoundFrom = "given" if locale else "install"
    platform_from: FoundFrom = "given" if platform else "install"
    speech: str | None = None
    if not locale:
        locale, speech = locales_of(row.tags)
    platform = platform or platform_of(flavor.path)
    storage = open_storage(install, flavor)
    config = storage.config
    folder = archive_path(storage.root, 0).parent
    encoding_started = time.perf_counter()
    data, encoding_ekey = _read_by_ckey(
        storage, config.encoding_ckey, [bytes.fromhex(config.encoding_ekey)], "encoding file"
    )
    encoding = parse_encoding(data, folder)
    del data
    root_started = time.perf_counter()
    root_row = encoding.lookup(bytes.fromhex(config.root))
    if root_row is None:
        raise CascMalformedError(
            f"the encoding file does not list the root's content key {config.root}", folder
        )
    root_data, root_ekey = _read_by_ckey(storage, config.root, root_row.ekeys, "root file")
    root = parse_root(root_data, locale=locale, platform=platform, path=folder)
    del root_data
    finished = time.perf_counter()
    report = CascSourceReport(
        index=storage.report,
        locale=locale,
        locale_from=locale_from,
        speech_locale=speech,
        platform=platform,
        platform_from=platform_from,
        encoding=encoding.header,
        encoding_ekey=encoding_ekey.hex(),
        root_ekey=root_ekey.hex(),
        root=root.report,
        encoding_seconds=round(root_started - encoding_started, 3),
        root_seconds=round(finished - root_started, 3),
        open_seconds=round(finished - started, 3),
    )
    return CascSource(storage, encoding, root, report)
