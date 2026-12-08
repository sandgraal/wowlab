"""marketstore: wowlab's own copy of your auction-house price history (M25-35).

Auctionator keeps a few weeks of prices (its `PRICE_HISTORY_DAYS` setting)
and drops older days. `wowlab market sync` copies what Auctionator saved
(`auctionator`) into this store, one row per item and scan day, so the
history outlives Auctionator's own window. The store is primary data, not a
cache: an older day that Auctionator has dropped is kept here.

One file, ``<user data>/wowlab/market/prices.json``, never in an install
(L1): the folder is refused, before and after it is created, when it or any
folder above it holds ``.build.info`` or ``.flavor.info``
(`lookstore.refuse_install`). It holds one book per game version folder,
account folder and realm, as Auctionator names the realm; a book maps an
item key to its days, each ``[day, low, high, available]`` (copper; the
count may be null). No name of any player is in it: Auctionator's price
data holds none.

**Dedup.** A row is keyed by book, item and day, so a sync never adds a
second row for a day the store has. A day both hold is merged as
Auctionator itself merges two scans of one day (`Database/Mixin.lua`,
`SetPrice`): the lower low, the higher high and the larger count. Syncing
the same file twice changes nothing.

**Atomic writes.** The file is written whole, under a temporary name beside
it, flushed, then renamed over it: it is the old file or the new one, never
half of either. Two syncs at once: the later rename wins, and each holds
every row of the file it read. Reading is bounded: a file over
`MAX_STORE_BYTES` is refused unread, and a sync that would pass it writes
nothing.

**Sudden moves.** A day's low is compared with the median of the item's
lows on up to `MOVE_WINDOW` earlier days kept in the store (at least
`MOVE_MIN_DAYS` of them, within `MOVE_LOOKBACK_DAYS` of the day); a day at
`MOVE_RATIO` times that median or more is a move up, at the median divided
by it or less a move down.
"""

from __future__ import annotations

import json
import os
import stat
import statistics
import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, Literal

import platformdirs
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from wowlab_core import auctionator
from wowlab_core.errors import WowlabError
from wowlab_core.lookstore import LookLocationError, refuse_install
from wowlab_core.snapshot import make_private_dirs

__all__ = [
    "MAX_BOOKS",
    "MAX_STORE_BYTES",
    "MOVE_LOOKBACK_DAYS",
    "MOVE_MIN_DAYS",
    "MOVE_RATIO",
    "MOVE_WINDOW",
    "STORE_FORMAT",
    "Book",
    "BookKey",
    "MarketStoreError",
    "Merged",
    "Move",
    "StoreFile",
    "default_path",
    "merge",
    "move_of",
    "moves",
    "read",
    "write",
]

STORE_FORMAT: Final[Literal[1]] = 1
MAX_STORE_BYTES: Final = 256 * 1024 * 1024
MAX_BOOKS: Final = 1000
MOVE_RATIO: Final = 1.5
MOVE_WINDOW: Final = 7
MOVE_MIN_DAYS: Final = 3
MOVE_LOOKBACK_DAYS: Final = 14
_WHAT: Final = "wowlab's price history files"
_TEXT = Field(min_length=1, max_length=auctionator.MAX_KEY_CHARS)

type Day = tuple[int, int, int, int | None]
type Move = Literal["up", "down"]


class MarketStoreError(WowlabError):
    """The price history cannot be read or written."""


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class BookKey(_Model):
    """Whose prices: the game version folder, the account folder and the
    realm as Auctionator names it (the connected realms' root)."""

    flavor: str = _TEXT
    account: str = _TEXT
    realm: str = _TEXT


class Book(_Model):
    """One book: its key, when it was last synced (UTC, ISO 8601), and each
    item's days, oldest first: ``[day, low, high, available]``."""

    key: BookKey
    synced_at: str = Field(min_length=1, max_length=40)
    items: dict[str, list[Day]]


class StoreFile(_Model):
    format: Literal[1] = STORE_FORMAT
    books: list[Book] = Field(default=[], max_length=MAX_BOOKS)


class Merged(_Model):
    """What one sync did to one book: the items and rows Auctionator's file
    held, and the rows added, changed (a day both held, merged) and left as
    they were; `rows_total` is the book's rows after."""

    key: BookKey
    items_read: int
    rows_read: int
    rows_added: int
    rows_changed: int
    rows_unchanged: int
    rows_total: int
    items_total: int


def default_path() -> Path:
    """``<user data dir>/wowlab/market/prices.json``."""
    return platformdirs.user_data_path("wowlab") / "market" / "prices.json"


def _refuse(folder: Path) -> None:
    try:
        refuse_install(folder, _WHAT)
    except LookLocationError as exc:
        raise MarketStoreError(str(exc)) from None


def _read_bytes(path: Path) -> bytes | None:
    """The file's bytes, or None when there is none. Never follows a final
    link; a file that is not regular, or over the limit, is refused."""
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
        raise MarketStoreError(f"{path}: {exc.strerror or exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise MarketStoreError(f"{path} is not a regular file")
        if st.st_size > MAX_STORE_BYTES:
            raise MarketStoreError(f"{path} is over the {MAX_STORE_BYTES}-byte limit")
        chunks: list[bytes] = []
        total = 0
        while total <= MAX_STORE_BYTES:
            chunk = os.read(fd, min(1 << 20, MAX_STORE_BYTES + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
    except OSError as exc:
        raise MarketStoreError(f"{path}: {exc.strerror or exc}") from exc
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if len(data) > MAX_STORE_BYTES:
        raise MarketStoreError(f"{path} is over the {MAX_STORE_BYTES}-byte limit")
    return data


def _check(file: StoreFile, path: Path) -> None:
    """What the model cannot say: each item's days strictly in order, each
    in range, low not above high, no book twice, and no name or item key
    holding a control character (as the reader keeps them)."""
    seen: set[BookKey] = set()
    for book in file.books:
        if book.key in seen:
            raise MarketStoreError(f"{path} is not a price history file (a book is listed twice)")
        seen.add(book.key)
        names = (book.key.flavor, book.key.account, book.key.realm)
        if any(auctionator.key_text(n) != n for n in names):
            raise MarketStoreError(f"{path} is not a price history file (a book's name)")
        for key, days in book.items.items():
            if auctionator.key_text(key) != key:
                raise MarketStoreError(f"{path} is not a price history file (an item key)")
            last = -1
            for day, low, high, available in days:
                bad = (
                    day <= last
                    or not 0 <= day <= auctionator.MAX_DAY
                    or not 0 <= low <= high <= auctionator.MAX_PRICE
                    or (available is not None and not 0 <= available <= auctionator.MAX_PRICE)
                )
                if bad:
                    raise MarketStoreError(
                        f"{path} is not a price history file (a day out of order or out of range)"
                    )
                last = day


def read(path: Path | None = None) -> StoreFile:
    """The stored history; no file, an empty one. Raises `MarketStoreError`
    for a file that cannot be read or is not a price history file, and for a
    folder inside an install."""
    path = default_path() if path is None else path
    _refuse(path.parent)
    data = _read_bytes(path)
    if data is None:
        return StoreFile()
    try:
        file = StoreFile.model_validate_json(data)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"]) or "(top level)"
        raise MarketStoreError(
            f"{path} is not a price history file ({exc.error_count()} problem(s); first at "
            f"{where}: {first['msg']})"
        ) from None
    _check(file, path)
    return file


def _encoded(file: StoreFile) -> bytes:
    """Compact JSON, one book per line, so a large file stays small."""
    books = [b.model_dump(mode="json") for b in file.books]
    lines = [json.dumps(b, separators=(",", ":"), ensure_ascii=True) for b in books]
    body = ",\n".join(lines)
    return (f'{{"format":{file.format},"books":[\n{body}\n]}}\n').encode("ascii")


def write(file: StoreFile, path: Path | None = None) -> None:
    """Write the file whole: a temporary file beside it, renamed over it.
    The folder is refused before and after it is made when it is in an
    install. Raises `MarketStoreError`."""
    path = default_path() if path is None else path
    data = _encoded(file)
    if len(data) > MAX_STORE_BYTES:
        raise MarketStoreError(
            f"the price history would pass the {MAX_STORE_BYTES}-byte limit; nothing was written"
        )
    folder = path.parent
    _refuse(folder)
    try:
        make_private_dirs(folder)
    except OSError as exc:
        raise MarketStoreError(f"{folder}: {exc.strerror or exc}") from exc
    _refuse(folder)
    temporary = folder / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("xb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        temporary.replace(path)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise MarketStoreError(f"{path}: {exc.strerror or exc}") from exc


def _now(now: datetime | None) -> str:
    return (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _max_count(a: int | None, b: int | None) -> int | None:
    if a is None:
        return b
    if b is None:
        return a
    return max(a, b)


def merge(
    file: StoreFile,
    key: BookKey,
    rows: Iterable[auctionator.PriceRow],
    *,
    now: datetime | None = None,
) -> tuple[StoreFile, Merged]:
    """The file with `rows` merged into `key`'s book (made when new), and
    what changed. A day the book holds is merged (lower low, higher high,
    larger count); a day it lacks is added; a day only the book holds is
    kept. Rows of one item and day given twice are merged the same way."""
    old = next((b for b in file.books if b.key == key), None)
    if old is None and len(file.books) >= MAX_BOOKS:
        raise MarketStoreError(f"wowlab keeps price history for at most {MAX_BOOKS} realms")
    items: dict[str, dict[int, Day]] = {}
    if old is not None:
        for item, days in old.items.items():
            items[item] = {d[0]: d for d in days}
    read_rows = changed = unchanged = 0
    read_items: set[str] = set()
    before: dict[tuple[str, int], Day] = {
        (item, day): row for item, days in items.items() for day, row in days.items()
    }
    for row in rows:
        read_rows += 1
        read_items.add(row.key)
        item_days = items.setdefault(row.key, {})
        new: Day = (row.day, row.low, row.high, row.available)
        held = item_days.get(row.day)
        if held is not None:
            new = (
                row.day,
                min(held[1], row.low),
                max(held[2], row.high),
                _max_count(held[3], row.available),
            )
        item_days[row.day] = new
    for (item, day), kept in before.items():
        if items[item][day] == kept:
            unchanged += 1
        else:
            changed += 1
    total = sum(len(d) for d in items.values())
    added = total - len(before)
    book = Book(
        key=key,
        synced_at=_now(now),
        items={
            item: [held_days[d] for d in sorted(held_days)]
            for item, held_days in sorted(items.items())
        },
    )
    books = [b for b in file.books if b.key != key] + [book]
    books.sort(key=lambda b: (b.key.flavor, b.key.account, b.key.realm))
    report = Merged(
        key=key,
        items_read=len(read_items),
        rows_read=read_rows,
        rows_added=added,
        rows_changed=changed,
        rows_unchanged=unchanged,
        rows_total=total,
        items_total=len(items),
    )
    return StoreFile(books=books), report


def move_of(days: Sequence[Day], at: int) -> tuple[Move | None, float | None]:
    """Whether `days[at]` is a sudden move, and the median it was compared
    with (None with too few earlier days to say)."""
    day, low = days[at][0], days[at][1]
    earlier = [d[1] for d in days[:at] if day - MOVE_LOOKBACK_DAYS <= d[0] < day]
    earlier = earlier[-MOVE_WINDOW:]
    if len(earlier) < MOVE_MIN_DAYS:
        return None, None
    median = float(statistics.median(earlier))
    if median <= 0:
        return None, median
    if low >= median * MOVE_RATIO:
        return "up", median
    if low <= median / MOVE_RATIO:
        return "down", median
    return None, median


def moves(days: Sequence[Day]) -> list[Move | None]:
    """`move_of` for every day."""
    return [move_of(days, i)[0] for i in range(len(days))]
