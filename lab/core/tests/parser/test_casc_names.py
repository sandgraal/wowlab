"""The root's name hashes (`casc.name_hash`, `RootTable.find_named`, M25-22).

Graded on the derived fixture `macos-71309/derived/api-docs.json` (row in
`fixtures/README.md`; ADR-0033: names, ids, sizes and hashes read from the
owner's install, no byte of a file) and on constructed roots, labelled
`constructed`. The owner's `@live` check is
`lab/core/tests/test_apidocs_live.py`.
"""

from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import pytest

from wowlab_core import casc

pytestmark = pytest.mark.parser

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
DERIVED = FIXTURES / "macos-71309" / "derived" / "api-docs.json"
ALL = 0x173F6  # the all-shipped-locales mask at 70450 (LAB_FORMATS §10)


def _record() -> dict[str, object]:
    data: dict[str, object] = json.loads(DERIVED.read_text(encoding="utf-8"))
    return data


def test_the_name_hash_is_the_one_the_install_stores() -> None:
    record = _record()
    assert record["kind"] == "api-docs-derived" and record["version"] == "1.60.1.71309"
    named = record["named"]
    assert isinstance(named, list) and len(named) == 3
    for row in named:
        assert f"{casc.name_hash(row['path']):016x}" == row["name_hash"]
        assert row["fdids"], "the root named every path recorded"
    # Case and separators do not change it.
    path = named[0]["path"]
    assert casc.name_hash(path.lower().replace("/", "\\")) == casc.name_hash(path)


def test_the_derived_record_says_what_the_documentation_held() -> None:
    record = _record()
    assert record["files_listed"] == 643 and record["files_unread"] == 0
    assert record["files_luadata_refuses"] == 31
    assert record["namespaces"] == 286 and record["functions"] == 4413
    assert record["sample"] == {
        "C_Timer": ["After", "NewTicker", "NewTimedSignalMap", "NewTimer"],
        "C_AddOns": [
            "DisableAddOn",
            "DisableAllAddOns",
            "DoesAddOnExist",
            "DoesAddOnHaveLoadError",
            "EnableAddOn",
        ],
    }


def _root(blocks: list[tuple[list[int], list[str] | None, int]], *, named: int) -> bytes:
    """A version-2 root: per block its ids, the paths whose hashes it
    stores (None for a block with none) and its content flags."""
    total = sum(len(ids) for ids, _, _ in blocks)
    out = bytearray(struct.pack("<4sIIII", b"TSFM", 24, 2, total, named)) + bytes(4)  # padding
    for ids, paths, content in blocks:
        out += struct.pack("<IIIIB", len(ids), ALL, content, 0, 0)
        last = -1
        for fdid in ids:
            out += struct.pack("<i", fdid - last - 1)
            last = fdid
        out += b"".join(hashlib.md5(str(i).encode(), usedforsecurity=False).digest() for i in ids)
        if paths is not None:
            out += b"".join(struct.pack("<Q", casc.name_hash(p)) for p in paths)
    return bytes(out)


def test_find_named_reads_each_block_with_hashes_constructed() -> None:
    data = _root(
        [
            ([10, 11], ["A/One.lua", "A/Two.lua"], 0),
            ([20, 21, 22], None, casc.ROOT_NO_NAME_HASH),
            ([30, 40], ["B/Three.lua", "A/One.lua"], 0),
        ],
        named=4,
    )
    table = casc.parse_root(data, locale="enUS", platform="macos")
    assert table.find_named("A/One.lua") == [10, 40]  # file order, every block
    assert table.find_named("a\\two.LUA") == [11]
    assert table.find_named("B/Three.lua") == [30]
    assert table.find_named("C/None.lua") == []
    assert list(table.ids()) == [10, 11, 20, 21, 22, 30, 40]


def test_a_hash_across_two_stored_hashes_is_no_match_constructed() -> None:
    """Eight bytes that straddle two stored hashes are never a name."""
    first, second = casc.name_hash("X/a.lua"), casc.name_hash("X/b.lua")
    stored = struct.pack("<Q", first) + struct.pack("<Q", second)
    straddle = stored[4:12]
    data = _root([([1, 2], ["X/a.lua", "X/b.lua"], 0)], named=2)
    table = casc.parse_root(data, locale="enUS", platform="macos")
    assert table._names.find(straddle) == 4  # the bytes are there, misaligned
    assert table.find_named("X/a.lua") == [1] and table.find_named("X/b.lua") == [2]


def test_a_skipped_block_names_nothing_constructed() -> None:
    data = _root([([5], ["Mac/Only.lua"], casc.ROOT_LOAD_ON_WINDOWS)], named=1)
    table = casc.parse_root(data, locale="enUS", platform="macos")
    assert table.find_named("Mac/Only.lua") == []
