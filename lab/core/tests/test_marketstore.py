"""`marketstore`: wowlab's own price history (M25-35): dedup, atomic writes,
never inside an install, bounded reads, sudden moves.

The rows are `auctionator.PriceRow` values built in the test (CONSTRUCTED
INPUT, owner decision 2026-12-08, L8 exception for the Auctionator reader):
the store reads no external format itself; what it reads is its own file.
Every path is under `tmp_path`.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from wowlab_core import marketstore
from wowlab_core.auctionator import PriceRow
from wowlab_core.marketstore import BookKey, MarketStoreError, StoreFile

KEY = BookKey(flavor="_forever_", account="ACCOUNT1", realm="Inventa")
OTHER = BookKey(flavor="_forever_", account="ACCOUNT1", realm="Fakerealm")
NOW = datetime(2026, 12, 8, 12, 0, tzinfo=UTC)
D = 2190


def _rows(*spec: tuple[str, int, int, int, int | None]) -> list[PriceRow]:
    return [PriceRow(*s) for s in spec]


FIRST = _rows(("1", D, 10, 12, 4), ("1", D + 1, 11, 11, None), ("p:2", D, 500, 500, 1))


# ─── dedup and merge ─────────────────────────────────────────────────────────


def test_a_first_sync_adds_one_row_per_item_and_day() -> None:
    file, done = marketstore.merge(StoreFile(), KEY, FIRST, now=NOW)
    assert (done.rows_read, done.rows_added, done.rows_changed, done.rows_unchanged) == (3, 3, 0, 0)
    assert (done.items_read, done.items_total, done.rows_total) == (2, 2, 3)
    [book] = file.books
    assert book.key == KEY and book.synced_at == "2026-12-08T12:00:00Z"
    assert book.items == {"1": [(D, 10, 12, 4), (D + 1, 11, 11, None)], "p:2": [(D, 500, 500, 1)]}


def test_syncing_the_same_rows_twice_changes_nothing() -> None:
    once, _ = marketstore.merge(StoreFile(), KEY, FIRST, now=NOW)
    twice, done = marketstore.merge(once, KEY, FIRST, now=NOW)
    assert twice == once
    assert (done.rows_added, done.rows_changed, done.rows_unchanged) == (0, 0, 3)


def test_a_day_both_hold_is_merged_as_auctionator_merges_two_scans() -> None:
    once, _ = marketstore.merge(StoreFile(), KEY, FIRST, now=NOW)
    later = _rows(("1", D, 9, 11, 2), ("1", D + 1, 11, 15, 7))
    merged, done = marketstore.merge(once, KEY, later, now=NOW)
    assert merged.books[0].items["1"] == [(D, 9, 12, 4), (D + 1, 11, 15, 7)]
    assert (done.rows_added, done.rows_changed, done.rows_unchanged) == (0, 2, 1)


def test_a_day_given_twice_in_one_sync_is_one_row() -> None:
    file, done = marketstore.merge(
        StoreFile(), KEY, _rows(("1", D, 10, 10, None), ("1", D, 8, 12, 3)), now=NOW
    )
    assert file.books[0].items["1"] == [(D, 8, 12, 3)]
    assert (done.rows_read, done.rows_total) == (2, 1)


def test_days_auctionator_dropped_are_kept() -> None:
    once, _ = marketstore.merge(StoreFile(), KEY, FIRST, now=NOW)
    # Auctionator's window moved on: only a new day is in its file now.
    later, done = marketstore.merge(once, KEY, _rows(("1", D + 30, 20, 20, 1)), now=NOW)
    assert [d[0] for d in later.books[0].items["1"]] == [D, D + 1, D + 30]
    assert later.books[0].items["p:2"] == [(D, 500, 500, 1)]
    assert (done.rows_added, done.rows_unchanged, done.rows_total) == (1, 3, 4)


def test_books_are_kept_apart_and_in_order() -> None:
    file, _ = marketstore.merge(StoreFile(), KEY, FIRST, now=NOW)
    file, _ = marketstore.merge(file, OTHER, _rows(("1", D, 1, 1, None)), now=NOW)
    assert [b.key.realm for b in file.books] == ["Fakerealm", "Inventa"]
    assert file.books[1].items["1"][0] == (D, 10, 12, 4)


# ─── the file ────────────────────────────────────────────────────────────────


def test_write_then_read_round_trips(tmp_path: Path) -> None:
    path = tmp_path / "data" / "market" / "prices.json"
    file, _ = marketstore.merge(StoreFile(), KEY, FIRST, now=NOW)
    marketstore.write(file, path)
    assert marketstore.read(path) == file
    assert json.loads(path.read_bytes())["format"] == 1
    assert [p.name for p in path.parent.iterdir()] == ["prices.json"]


def test_no_file_reads_as_empty(tmp_path: Path) -> None:
    assert marketstore.read(tmp_path / "none.json") == StoreFile()


def test_the_default_path_is_under_the_user_data_directory(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import platformdirs

    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: tmp_path / "wowlab")
    assert marketstore.default_path() == tmp_path / "wowlab" / "market" / "prices.json"


def test_a_failed_write_leaves_the_old_file_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "prices.json"
    old, _ = marketstore.merge(StoreFile(), KEY, FIRST, now=NOW)
    marketstore.write(old, path)
    before = path.read_bytes()
    new, _ = marketstore.merge(old, KEY, _rows(("9", D, 1, 1, None)), now=NOW)

    def boom(fd: int) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "fsync", boom)
    with pytest.raises(MarketStoreError, match="No space left"):
        marketstore.write(new, path)
    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["prices.json"]


def test_the_write_is_a_rename_over_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "prices.json"
    seen: list[tuple[str, bytes]] = []
    real = Path.replace

    def watch(self: Path, target: str | os.PathLike[str]) -> Path:
        seen.append((self.name, self.read_bytes()))
        return real(self, target)

    monkeypatch.setattr(Path, "replace", watch)
    file, _ = marketstore.merge(StoreFile(), KEY, FIRST, now=NOW)
    marketstore.write(file, path)
    [(name, data)] = seen
    assert name.startswith(".prices.json.") and name.endswith(".tmp")
    assert data == path.read_bytes()


@pytest.mark.parametrize("marker", [".build.info", ".flavor.info"])
def test_a_store_inside_an_install_is_refused_before_anything_is_made(
    tmp_path: Path, marker: str
) -> None:
    install = tmp_path / "World of Warcraft"
    install.mkdir()
    (install / marker).write_bytes(b"")
    path = install / "wowlab" / "market" / "prices.json"
    file, _ = marketstore.merge(StoreFile(), KEY, FIRST, now=NOW)
    words = "inside a game install .*; wowlab's price history files never live in an install"
    with pytest.raises(MarketStoreError, match=words):
        marketstore.write(file, path)
    with pytest.raises(MarketStoreError, match=words):
        marketstore.read(path)
    assert sorted(p.name for p in install.iterdir()) == [marker]


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="no symlinks")
def test_a_store_folder_linked_into_an_install_is_refused(tmp_path: Path) -> None:
    install = tmp_path / "World of Warcraft"
    (install / "_forever_").mkdir(parents=True)
    (install / ".build.info").write_bytes(b"")
    link = tmp_path / "data"
    try:
        link.symlink_to(install / "_forever_", target_is_directory=True)
    except OSError:
        pytest.skip("this system cannot make a symlink")
    file, _ = marketstore.merge(StoreFile(), KEY, FIRST, now=NOW)
    with pytest.raises(MarketStoreError, match="inside a game install"):
        marketstore.write(file, link / "market" / "prices.json")
    assert list((install / "_forever_").iterdir()) == []


@pytest.mark.parametrize(
    ("text", "words"),
    [
        (b"[]", "not a price history file"),
        (b'{"format": 2, "books": []}', "not a price history file"),
        (b'{"format": 1, "books": [], "x": 1}', "not a price history file"),
        (
            b'{"format":1,"books":[{"key":{"flavor":"f","account":"a","realm":"r"},'
            b'"synced_at":"t","items":{"1":[[5,1,1,null],[4,1,1,null]]}}]}',
            "out of order",
        ),
        (
            b'{"format":1,"books":[{"key":{"flavor":"f","account":"a","realm":"r"},'
            b'"synced_at":"t","items":{"1":[[5,3,1,null]]}}]}',
            "out of range",
        ),
        (
            b'{"format":1,"books":['
            b'{"key":{"flavor":"f","account":"a","realm":"r"},"synced_at":"t","items":{}},'
            b'{"key":{"flavor":"f","account":"a","realm":"r"},"synced_at":"t","items":{}}]}',
            "listed twice",
        ),
    ],
    ids=["list", "format", "extra", "order", "low-above-high", "twice"],
)
def test_a_file_that_is_not_a_price_history_is_refused(
    tmp_path: Path, text: bytes, words: str
) -> None:
    path = tmp_path / "prices.json"
    path.write_bytes(text)
    with pytest.raises(MarketStoreError, match=words):
        marketstore.read(path)


def test_a_file_over_the_limit_is_refused_unread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "prices.json"
    path.write_bytes(b" " * 101)
    monkeypatch.setattr(marketstore, "MAX_STORE_BYTES", 100)
    with pytest.raises(MarketStoreError, match="over the 100-byte limit"):
        marketstore.read(path)


def test_a_write_over_the_limit_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "market" / "prices.json"
    monkeypatch.setattr(marketstore, "MAX_STORE_BYTES", 100)
    file, _ = marketstore.merge(StoreFile(), KEY, FIRST, now=NOW)
    with pytest.raises(MarketStoreError, match="nothing was written"):
        marketstore.write(file, path)
    assert not (tmp_path / "market").exists()


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="no symlinks")
def test_a_store_file_that_is_a_link_is_not_followed(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere.json"
    target.write_bytes(b'{"format":1,"books":[]}')
    path = tmp_path / "prices.json"
    try:
        path.symlink_to(target)
    except OSError:
        pytest.skip("this system cannot make a symlink")
    with pytest.raises(MarketStoreError):
        marketstore.read(path)


# ─── sudden moves ────────────────────────────────────────────────────────────


def _days(*lows: int, start: int = D) -> list[tuple[int, int, int, int | None]]:
    return [(start + i, low, low, None) for i, low in enumerate(lows)]


def test_a_move_needs_three_earlier_days() -> None:
    assert marketstore.moves(_days(100, 100, 400)) == [None, None, None]
    assert marketstore.moves(_days(100, 100, 100, 400)) == [None, None, None, "up"]


def test_moves_up_and_down_at_the_ratio() -> None:
    assert marketstore.move_of(_days(100, 100, 100, 150), 3) == ("up", 100.0)
    assert marketstore.move_of(_days(100, 100, 100, 149), 3) == (None, 100.0)
    assert marketstore.move_of(_days(150, 150, 150, 100), 3) == ("down", 150.0)
    assert marketstore.move_of(_days(150, 150, 150, 101), 3) == (None, 150.0)


def test_the_median_takes_the_last_seven_days_within_two_weeks() -> None:
    # Ten days of 100, then 300: the median of the seven before is 100.
    days = _days(*([100] * 10), 300)
    assert marketstore.move_of(days, 10) == ("up", 100.0)
    # Days more than two weeks before do not count.
    old = [(D, 100, 100, None), (D + 1, 100, 100, None), (D + 2, 100, 100, None)]
    assert marketstore.move_of([*old, (D + 30, 300, 300, None)], 3) == (None, None)


@pytest.mark.parametrize(
    "text",
    [
        b'{"format":1,"books":[{"key":{"flavor":"f","account":"a","realm":"r"},'
        b'"synced_at":"t","items":{"1\\u001b[2J":[[5,1,1,null]]}}]}',
        b'{"format":1,"books":[{"key":{"flavor":"f","account":"a","realm":"r\\u202f\\u2028"},'
        b'"synced_at":"t","items":{}}]}',
    ],
    ids=["item-key", "realm"],
)
def test_a_name_or_key_with_a_control_character_is_refused(tmp_path: Path, text: bytes) -> None:
    path = tmp_path / "prices.json"
    path.write_bytes(text)
    with pytest.raises(MarketStoreError, match="not a price history file"):
        marketstore.read(path)
