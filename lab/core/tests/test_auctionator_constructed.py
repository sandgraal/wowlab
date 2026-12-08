"""`auctionator`: Auctionator's price database read as data (M25-35).

CONSTRUCTED INPUT, every test (owner decision 2026-12-08, L8 exception for
the Auctionator reader). The records are built by `_auctionator_build` to
the shape of Auctionator's public source, version 321 (its docstring names
the files and the mirror); no real Auctionator byte is in the repository.
The owner-run `@live` test (`test_auctionator_live.py`) reads the real file.
Every test id ends in `_constructed`.
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from _auctionator_build import DAY, REALM_TABLE, auctionator_file, cbor, item, lua_string

from wowlab_core import auctionator, luadata
from wowlab_core.auctionator import CborError, PriceRow


def _rows(db: auctionator.Database, realm: str) -> dict[tuple[str, int], PriceRow]:
    [found] = [r for r in db.realms if r.realm == realm]
    return {(r.key, r.day): r for r in found.rows}


# ─── the shape ───────────────────────────────────────────────────────────────


def test_a_realm_kept_as_a_table_is_read_constructed() -> None:
    db = auctionator.parse(auctionator_file({"Inventa": REALM_TABLE}))
    assert db.found and db.db_version == 8 and db.warnings == ()
    [realm] = db.realms
    assert (realm.realm, realm.encoded, realm.items) == ("Inventa", False, 4)
    rows = _rows(db, "Inventa")
    assert len(rows) == 5 + 2 + 1 + 1
    # `l` only where it differs from `h`: the low falls back to the high.
    assert rows["2589", DAY] == PriceRow("2589", DAY, 120, 120, 40)
    assert rows["2589", DAY + 1] == PriceRow("2589", DAY + 1, 110, 130, 55)
    # No `a` at all (records before December 2020): no count.
    assert rows["p:39", DAY + 3] == PriceRow("p:39", DAY + 3, 9000, 9000, None)
    assert rows["gr:15211:of the Bear", DAY].high == 31000


def test_a_realm_packed_as_a_cbor_byte_string_is_read_constructed() -> None:
    packed = cbor(REALM_TABLE)
    db = auctionator.parse(auctionator_file({"Inventa": packed}))
    [realm] = db.realms
    assert realm.encoded and realm.items == 4
    table = auctionator.parse(auctionator_file({"Inventa": REALM_TABLE}))
    assert _rows(db, "Inventa") == _rows(table, "Inventa")


def test_a_realm_packed_with_text_strings_reads_the_same_constructed() -> None:
    a = auctionator.parse(auctionator_file({"R": cbor(REALM_TABLE, text=True)}))
    b = auctionator.parse(auctionator_file({"R": cbor(REALM_TABLE)}))
    assert _rows(a, "R") == _rows(b, "R")


def test_whole_number_floats_and_number_day_keys_read_as_numbers_constructed() -> None:
    """Whole floats are read as numbers and not counted as rounded."""
    record = {"7": item({DAY: 50, DAY + 1: 60}, {DAY + 1: 40}, {DAY: 2}, int_days=True)}
    db = auctionator.parse(auctionator_file({"R": cbor(record, floats=True)}))
    rows = _rows(db, "R")
    assert rows["7", DAY + 1] == PriceRow("7", DAY + 1, 40, 60, None)
    assert rows["7", DAY] == PriceRow("7", DAY, 50, 50, 2)
    assert all(type(v) is int for r in rows.values() for v in (r.day, r.low, r.high))
    assert db.realms[0].rounded == 0


def test_every_byte_survives_the_lua_escapes_constructed() -> None:
    # Prices chosen so the CBOR holds `"`, `\`, CR, LF, NUL, DEL, `@` and
    # bytes over 0x7F: each is escaped or written raw as the client does.
    prices = {DAY + i: v for i, v in enumerate((0x22, 0x5C, 0x0D, 0x0A, 0x7F, 0x40, 0xFF, 0x80))}
    record = {"9": item(prices, available={DAY: 0})}
    packed = cbor(record)
    for byte in (b'"', b"\\", b"\r", b"\n", b"\x7f", b"@", b"\xff", b"\x80", b"\x00"):
        assert byte in packed
    db = auctionator.parse(auctionator_file({"R": packed}))
    rows = _rows(db, "R")
    assert {d: r.high for (_, d), r in rows.items()} == prices


def test_an_item_left_in_the_older_per_item_format_is_read_constructed() -> None:
    realm = {"version": 2, "11": cbor(item({DAY: 5})), "12": item({DAY: 6})}
    db = auctionator.parse(auctionator_file({"R": realm}))
    [r] = db.realms
    assert r.items == 2 and r.skipped_items == 0  # `version` is not an item
    assert {k for k, _ in _rows(db, "R")} == {"11", "12"}


def test_several_realms_each_their_own_constructed() -> None:
    db = auctionator.parse(auctionator_file({"A": REALM_TABLE, "B": cbor({"3": item({DAY: 9})})}))
    assert [(r.realm, r.encoded) for r in db.realms] == [("A", False), ("B", True)]
    assert [(k, r.day) for (k, _), r in _rows(db, "B").items()] == [("3", DAY)]


def test_what_is_not_kept_is_counted_not_read_constructed() -> None:
    bad_key = "x\x07y"
    realm: dict[object, object] = {
        "1": item({DAY: 10}, available={DAY + 5: 3}),  # a count with no `h` that day
        "2": "not a record",  # a string that is not CBOR
        "3": 42,  # not a table
        bad_key: item({DAY: 1}),  # a control character in the key
        "4": {"h": {str(DAY): -5, "soon": 3, str(DAY + 1): 1.5, str(DAY + 2): 7}},
    }
    db = auctionator.parse(auctionator_file({"R": cbor(realm)}))
    [r] = db.realms
    assert r.items == 2
    assert r.skipped_items == 3
    assert r.skipped_days == 2  # -5 and the key "soon"
    assert r.days_without_high == 1
    assert r.rounded == 1  # 1.5 is floored to 1, not skipped
    assert r.unknown_fields == 0
    rows = _rows(db, "R")
    assert sorted({k for k, _ in rows}) == ["1", "4"]
    assert rows["4", DAY + 1] == PriceRow("4", DAY + 1, 1, 1, None)


def test_fractional_prices_and_counts_are_floored_and_counted_constructed() -> None:
    # A full scan of the modern auction house stores buyout / count, unrounded.
    record = {"h": {str(DAY): 123.75}, "l": {str(DAY): 99.999}, "a": {str(DAY): 4.5}, "m": 99.5}
    db = auctionator.parse(auctionator_file({"R": cbor({"5": record})}))
    [r] = db.realms
    assert _rows(db, "R")["5", DAY] == PriceRow("5", DAY, 99, 123, 4)
    assert (r.rounded, r.skipped_days) == (4, 0)
    # A day key stays whole-only; a negative, infinite or NaN amount is skipped.
    bad = {"h": {str(DAY) + ".5": 1, str(DAY + 1): -0.5, str(DAY + 2): float("inf")}}
    db = auctionator.parse(auctionator_file({"R": cbor({"6": bad})}))
    [r] = db.realms
    assert (len(r.rows), r.skipped_days, r.rounded) == (0, 3, 0)


def test_a_low_that_cannot_be_read_gives_no_row_constructed() -> None:
    record = {"h": {str(DAY): 50, str(DAY + 1): 60}, "l": {str(DAY): "x"}}
    db = auctionator.parse(auctionator_file({"R": cbor({"7": record})}))
    rows = _rows(db, "R")
    assert list(rows) == [("7", DAY + 1)]  # never the high in place of an unread low
    assert rows["7", DAY + 1].low == 60  # no `l` entry that day: the low is the high
    not_table = {"h": {str(DAY): 50}, "l": "x"}
    db = auctionator.parse(auctionator_file({"R": cbor({"8": not_table})}))
    [r] = db.realms
    assert r.rows == () and r.skipped_days == 2


def test_fields_beyond_the_record_are_counted_constructed() -> None:
    record = dict(item({DAY: 5}), seller="Inventa-Fakerealm", pending=True)
    db = auctionator.parse(auctionator_file({"R": cbor({"9": record})}))
    [r] = db.realms
    assert r.unknown_fields == 2
    assert len(r.rows) == 1  # the prices are read; the other fields are not


def test_both_realm_key_forms_and_gear_keys_constructed() -> None:
    # Version 321's legacy half keys a realm "<Realm> <Faction>" and gear by
    # its suffix; the modern half by the root name and the item level.
    legacy = {"gr:15211:of the Bear": item({DAY: 31000}), "15211": item({DAY: 900})}
    modern = {"g:15211:180": item({DAY: 25000})}
    db = auctionator.parse(auctionator_file({"Inventa Alliance": cbor(legacy), "Inventa": modern}))
    assert sorted(r.realm for r in db.realms) == ["Inventa", "Inventa Alliance"]
    kinds = {auctionator.key_kind(row.key)[0] for _, row in auctionator.iter_rows(db)}
    assert kinds == {"gear_suffix", "item", "gear"}


def test_a_file_past_the_row_limit_is_refused_constructed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(auctionator, "MAX_ROWS", 9)
    at = auctionator_file({"A": REALM_TABLE})  # 9 rows: at the bound, read
    assert len(auctionator.parse(at).realms[0].rows) == 9
    over = auctionator_file({"A": REALM_TABLE, "B": cbor({"1": item({DAY: 1})})})
    with pytest.raises(auctionator.AuctionatorError, match="more than 9 item days"):
        auctionator.parse(over)
    with pytest.raises(auctionator.AuctionatorError, match="more than 9 item days"):
        auctionator.parse(auctionator_file({"A": cbor(dict(REALM_TABLE, x=item({DAY: 2})))}))


def test_key_kinds_constructed() -> None:
    assert auctionator.key_kind("2589") == ("item", 2589)
    assert auctionator.key_kind("p:39") == ("pet", 39)
    assert auctionator.key_kind("g:15211:18") == ("gear", 15211)
    assert auctionator.key_kind("gr:15211:of the Bear") == ("gear_suffix", 15211)
    assert auctionator.key_kind("q:1") == ("other", None)
    assert auctionator.day_date(0) == date(2020, 1, 1)
    assert auctionator.day_date(DAY) == date(2025, 12, 30)


def test_an_unknown_database_version_is_read_with_a_warning_constructed() -> None:
    db = auctionator.parse(auctionator_file({"R": REALM_TABLE}, db_version=9))
    assert db.db_version == 9 and len(db.realms) == 1
    [warning] = db.warnings
    assert "version 9" in warning


def test_a_file_with_no_price_database_has_no_realm_constructed() -> None:
    db = auctionator.parse(b"\r\nAUCTIONATOR_SAVEDVARS = {\r\n}\r\n")
    assert not db.found and db.realms == ()
    db = auctionator.parse(b"\r\nAUCTIONATOR_PRICE_DATABASE = nil\r\n")
    assert not db.found


def test_a_price_database_that_is_not_a_table_is_refused_constructed() -> None:
    with pytest.raises(auctionator.AuctionatorError, match="not a table"):
        auctionator.parse(b'\r\nAUCTIONATOR_PRICE_DATABASE = "x"\r\n')
    with pytest.raises(auctionator.AuctionatorError, match="realm 'R'"):
        auctionator.parse(auctionator_file({"R": cbor(5)}))


def test_lua_code_in_the_file_is_refused_not_run_constructed() -> None:
    with pytest.raises(luadata.LuaDataError):
        auctionator.parse(b'\r\nAUCTIONATOR_PRICE_DATABASE = { ["R"] = os.exit() }\r\n')


def test_the_file_finder_takes_only_account_files_constructed() -> None:
    from wowlab_core.layout import SavedVariablesFile

    def f(path: str, scope: str, backup: bool = False) -> SavedVariablesFile:
        return SavedVariablesFile(
            path=path,
            scope=scope,  # type: ignore[arg-type]
            addon="Auctionator",
            blizzard=False,
            backup=backup,
            account="A",
            realm_folder="1" if scope == "character" else None,
            character_folder="X-Y" if scope == "character" else None,
            size=1,
            mtime_ns=1,
            entry_id=None,
        )

    files = [
        f("WTF/Account/A/SavedVariables/Auctionator.lua", "account"),
        f("WTF/Account/A/SavedVariables/Auctionator.lua.bak", "account", True),
        f("WTF/Account/A/1/X-Y/SavedVariables/Auctionator.lua", "character"),
    ]
    assert [x.path for x in auctionator.auctionator_files(files)] == [files[0].path]
    assert auctionator.auctionator_files(files, "B") == []


# ─── CBOR bounds (hostile input) ─────────────────────────────────────────────


@pytest.mark.parametrize(
    ("data", "words"),
    [
        (b"\x9f\x01\xff", "indefinite length"),
        (b"\x5f\x41a\xff", "indefinite length"),
        (b"\x1c", "reserved"),
        (b"\x9a\xff\xff\xff\xff", "longer than the bytes left"),
        (b"\xba\xff\xff\xff\xff", "longer than the bytes left"),
        (b"\x5a\xff\xff\xff\xff", "ends early"),
        (b"\x18", "ends early"),
        (b"\x01\x02", "after the first item"),
        (b"\xa1\x81\x01\x01", "array or a map"),
        (b"\xf8\x10", "simple value"),
        (b"\xff", "break"),
        (b"", "ends early"),
    ],
    ids=lambda v: v.hex() if isinstance(v, bytes) else v,
)
def test_cbor_that_is_not_decoded_is_refused_with_its_offset_constructed(
    data: bytes, words: str
) -> None:
    with pytest.raises(CborError, match=words) as caught:
        auctionator.decode_cbor(data)
    assert "CBOR at byte " in str(caught.value)


def test_cbor_nesting_is_bounded_constructed() -> None:
    deep = b"\x81" * (auctionator.MAX_CBOR_DEPTH + 1) + b"\x01"
    with pytest.raises(CborError, match="nested deeper"):
        auctionator.decode_cbor(deep)
    ok = b"\x81" * auctionator.MAX_CBOR_DEPTH + b"\x01"
    assert auctionator.decode_cbor(ok) is not None


def test_cbor_values_constructed() -> None:
    assert auctionator.decode_cbor(b"\x20") == -1
    assert auctionator.decode_cbor(b"\xf5") is True
    assert auctionator.decode_cbor(b"\xf7") is None
    assert auctionator.decode_cbor(b"\xf9\x3c\x00") == 1.0
    assert auctionator.decode_cbor(b"\xfa\x3f\xc0\x00\x00") == 1.5
    assert auctionator.decode_cbor(b"\xc1\x01") == 1  # a tag wraps its item
    assert auctionator.decode_cbor(b"\x42\xff\x00") == "\udcff\x00"


def test_a_hostile_realm_string_is_refused_not_run_constructed() -> None:
    with pytest.raises(CborError):
        auctionator.parse(auctionator_file({"R": b"\x9f" * 3}))


def test_the_lua_string_helper_matches_the_parser_constructed() -> None:
    raw = bytes(range(256))
    doc = luadata.parse(b"\r\nX = " + lua_string(raw) + b"\r\n")
    [assignment] = doc.assignments
    assert isinstance(assignment.value, luadata.LuaString)
    assert assignment.value.data == raw


# ─── Auctionator 352's chunked realm (seen on the owner's save, 2026-12-08) ──


def _chunk(items: dict[str, object]) -> bytes:
    """One CBOR map with a two-byte length header (`b9`), as the real chunks
    are written, whatever the count."""
    body = b"".join(cbor(k) + cbor(v) for k, v in items.items())
    return b"\xb9" + len(items).to_bytes(2, "big") + body


def test_a_chunked_realm_is_decoded_part_by_part_and_merged_constructed() -> None:
    """CONSTRUCTED: the shape the owner's Auctionator 352 save showed
    (structure only, 2026-12-08): a legacy realm key, and a table of
    `serialized = true` and numbered CBOR strings."""
    first = {k: v for k, v in REALM_TABLE.items() if k in ("2589", "gr:15211:of the Bear")}
    second = {k: v for k, v in REALM_TABLE.items() if k not in first}
    realm = {"serialized": True, 1: _chunk(first), 2: _chunk(second)}
    db = auctionator.parse(auctionator_file({"Inventa Alliance": realm}))
    [r] = db.realms
    assert (r.realm, r.encoded, r.chunks, r.items, r.unknown_fields) == (
        "Inventa Alliance",
        True,
        2,
        4,
        0,
    )
    whole = auctionator.parse(auctionator_file({"Inventa Alliance": REALM_TABLE}))
    assert _rows(db, "Inventa Alliance") == _rows(whole, "Inventa Alliance")
    assert whole.realms[0].chunks == 0


def test_a_chunked_realm_counts_other_keys_and_odd_item_keys_constructed() -> None:
    realm = {"serialized": True, 1: _chunk({"q:1": item({DAY: 3}), "4": item({DAY: 4})}), "x": 1}
    db = auctionator.parse(auctionator_file({"R F": realm}))
    [r] = db.realms
    assert r.unknown_fields == 1
    kinds = sorted(auctionator.key_kind(k)[0] for k, _ in _rows(db, "R F"))
    assert kinds == ["item", "other"]  # an unknown key shape is counted, not refused


@pytest.mark.parametrize(
    ("realm", "words"),
    [
        ({"serialized": True, 1: _chunk({"1": item({DAY: 1})}), 3: _chunk({})}, "a gap"),
        ({"serialized": True, 1: 42}, "part 1 .* is not a string"),
        ({"serialized": True}, "holds no part"),
        ({"serialized": True, 1: cbor([1, 2])}, "part 1 .* is not a table"),
        (
            {
                "serialized": True,
                1: _chunk({"1": item({DAY: 1})}),
                2: _chunk({"1": item({DAY: 2})}),
            },
            "repeats an item",
        ),
    ],
    ids=["gap", "not-a-string", "no-chunks", "not-a-map", "repeated-item"],
)
def test_a_chunked_realm_out_of_shape_is_refused_constructed(
    realm: dict[object, object], words: str
) -> None:
    with pytest.raises(auctionator.AuctionatorError, match=words):
        auctionator.parse(auctionator_file({"R F": realm}))


def test_a_chunk_that_is_not_cbor_is_refused_constructed() -> None:
    with pytest.raises(CborError):
        auctionator.parse(auctionator_file({"R F": {"serialized": True, 1: b"\xb9\x27\x10"}}))


def test_chunks_count_against_the_row_limit_constructed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auctionator, "MAX_ROWS", 8)
    realm = {"serialized": True, 1: _chunk(dict(REALM_TABLE))}  # 9 rows
    with pytest.raises(auctionator.AuctionatorError, match="more than 8 item days"):
        auctionator.parse(auctionator_file({"R F": realm}))
