"""The share-string reader (M22-19): `wowlab_core.sharestring`.

Every string here is CONSTRUCTED by `_share_build.py`, the way each addon
builds its own (`docs/LAB_FORMATS.md` §18); none is copied from an addon, a
site or a repository, and each test id that grades one says
`constructed`. The hostile inputs (bad base64, inflate bombs, deep or huge
CBOR and EllesmereUI data, unknown prefixes) are constructed too, as the
fixture rule allows for hostile and boundary cases. No test reads or
writes an install: `save` writes into `tmp_path`.
"""

from __future__ import annotations

import ast
import os
import stat
import sys
import tracemalloc
import zlib
from datetime import datetime
from pathlib import Path

import pytest
from _questie_build import _head, cbor
from _share_build import (
    b64,
    cbor_string,
    deflate,
    elvui,
    eui,
    eui_raw,
    grip_cvar,
    gse,
    print_encode,
)

from wowlab_core import clientlists, sharestring, wtfconfig
from wowlab_core.sharestring import ShareError

# A format parser's tests: `make test-parser` runs this file too (M25-52).
pytestmark = pytest.mark.parser

GAME = clientlists.encoding_limits()
# Small caps for the hostile tests that do not need the game's own.
SMALL = sharestring.Limits(
    text_chars=100_000, inflated_bytes=4096, serialized_bytes=4096, depth=8, values=100
)

PROFILE = {
    "general": {"fontSize": 12, "valuecolor": {"r": 0.99, "g": 0.48, "b": 0.17}},
    "unitframe": {"units": {"player": {"width": 270, "enable": True}}},
    "actionbar": {"bar1": {"buttons": 12, "paging": {"WARLOCK": "[bonusbar:1] 7;"}}},
}


def _rows(text: str, **kw: object) -> dict[str, tuple[str, str]]:
    report = sharestring.read(text, **kw)  # type: ignore[arg-type]
    return {r.path: (r.type, r.value) for r in report.rows}


# ─── each prefix, constructed ────────────────────────────────────────────────


def test_elvui_profile_export_constructed() -> None:
    report = sharestring.read(elvui(PROFILE, "profile", "Main: Healer"))
    assert (report.kind, report.addon, report.prefix, report.state) == (
        "elvui",
        "ElvUI",
        "!E2!",
        "decoded",
    )
    assert [(f.name, f.value) for f in report.facts] == [
        ("holds", "profile"),
        ("profile", "Main: Healer"),
    ]
    rows = {r.path: (r.type, r.value) for r in report.rows}
    assert rows["general.fontSize"] == ("integer", "12")
    assert rows["general.valuecolor.r"] == ("number", "0.99")
    assert rows["unitframe.units.player.enable"] == ("boolean", "true")
    assert rows["actionbar.bar1.paging.WARLOCK"] == ("text", "[bonusbar:1] 7;")
    assert report.values == len(report.rows) == 8
    # The order is the string's own.
    assert report.rows[0].path == "general.fontSize"
    assert report.compressed_bytes and report.inflated_bytes


@pytest.mark.parametrize("kind", ["private", "global", "filters"])
def test_elvui_other_exports_name_what_they_hold_constructed(kind: str) -> None:
    report = sharestring.read(elvui({"a": 1}, kind, None))
    assert [(f.name, f.value) for f in report.facts] == [("holds", kind)]
    assert _rows(elvui({"a": 1}, kind, None)) == {"a": ("integer", "1")}


def test_elvui_split_follows_elvuis_own_rule_constructed() -> None:
    # ElvUI's GetExportInfo takes the rightmost `::<type>::`: a profile name
    # with `::` in it does not name a type there, so ElvUI itself cannot
    # read it, and neither does wowlab.
    with pytest.raises(ShareError, match="does not end by naming what it holds"):
        sharestring.read(elvui({"a": 1}, "profile", "a::b"))
    # A trailer that names no ElvUI type is refused; so is none at all.
    with pytest.raises(ShareError, match="does not end by naming"):
        sharestring.read(elvui({"a": 1}, "nameplates", None))
    with pytest.raises(ShareError, match="does not end by naming"):
        sharestring.read("!E2!" + b64(deflate(cbor({"a": 1}))))


def test_gse_export_constructed() -> None:
    # The COLLECTION envelope GSE's export dialog writes.
    sequence = {"MetaData": {"Name": "Affli", "ClassID": 9}, "Macros": [{"Actions": ["/cast X"]}]}
    text = gse(
        {"Affli": sequence},
        variables={"Pots": {"funct": "x", "Help": "h"}},
        macros={"Burst": {"value": "/cast Y", "Label": "b"}},
    )
    report = sharestring.read(text)
    assert (report.kind, report.state) == ("gse", "decoded")
    rows = _rows(text)
    assert rows["type"] == ("text", "COLLECTION")
    assert rows["payload.Sequences.Affli.Macros[1].Actions[1]"] == ("text", "/cast X")
    assert rows["payload.Variables.Pots.Help"] == ("text", "h")
    assert rows["payload.Macros.Burst.value"] == ("text", "/cast Y")
    assert rows["payload.ElementCount"] == ("integer", "3")
    # A bare sequence, as older code sent one, still reads.
    bare = cbor_string("!GSE3!", sequence)
    assert _rows(bare)["Macros[1].Actions[1]"] == ("text", "/cast X")


def test_sealed_gse_is_protected_and_never_decoded_constructed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Whatever follows `!GSE3!+`, even a payload that would decode, nothing
    # past the prefix is read: every decoding step fails the test if run.
    def never(*args: object, **kw: object) -> bytes:
        raise AssertionError("a sealed string was decoded")

    for step in ("_base64", "_print_decode", "_inflate", "_eui", "decode_cbor"):
        monkeypatch.setattr(sharestring, step, never)
    plain = cbor_string("!GSE3!", {"MetaData": {"Name": "x"}})
    sealed = "!GSE3!+" + plain[len("!GSE3!") :]
    report = sharestring.read(sealed)
    assert (report.kind, report.addon, report.state) == ("gse-protected", "GSE", "protected")
    assert report.protected_why == "sealed"
    assert report.rows == [] and report.values == 0 and report.facts == []
    assert report.compressed_bytes is None and report.inflated_bytes is None


def test_gse_marked_not_for_export_shows_nothing_constructed() -> None:
    # GSE's own mark of protected content (MetaData.noExport), on the object
    # or on the {name, object} pair sequences are stored as.
    for body in (
        {"MetaData": {"Name": "Paid", "noExport": True}, "Macros": [{"Actions": ["/cast Y"]}]},
        ["Paid", {"MetaData": {"noExport": 1}, "Macros": []}],
    ):
        report = sharestring.read(cbor_string("!GSE3!", body))
        assert (report.state, report.protected_why) == ("protected", "marked")
        assert report.rows == [] and report.values == 0


SECRET = "/cast SecretOpener"
OPEN_SEQUENCE = {"MetaData": {"Name": "Free"}, "Macros": [{"Actions": ["/cast Free"]}]}


@pytest.mark.parametrize(
    ("group", "element"),
    [
        # GSE's three rules (`Serialisation.lua` `IsProtectedContent`,
        # `shareableVariable`, `shareableMacro`) and a sealed blob.
        ("sequences", {"MetaData": {"noExport": True}, "Macros": [{"Actions": [SECRET]}]}),
        ("sequences", ["Paid", {"MetaData": {"noExport": True}, "Macros": [SECRET]}]),
        ("variables", {"funct": SECRET, "noExport": True}),
        ("variables", {"funct": SECRET, "MetaData": {"noExport": 1}}),
        ("macros", {"value": SECRET, "GSEProtected": "gse.tools"}),
        ("macros", {"value": SECRET, "MetaData": {"noExport": True}}),
        ("sequences", "!GSE3!+" + SECRET),
        ("macros", b"!GSE3!+" + SECRET.encode()),
    ],
)
def test_a_protected_element_of_a_gse_collection_hides_it_all_constructed(
    group: str, element: object
) -> None:
    kw = {group: {"Paid": element}}
    sequences = kw.pop("sequences", {})
    text = gse({"Free": OPEN_SEQUENCE, **sequences}, **kw)  # type: ignore[arg-type]
    report = sharestring.read(text)
    assert (report.state, report.protected_why) == ("protected", "marked")
    assert report.rows == [] and report.values == 0
    assert SECRET not in report.model_dump_json()


@pytest.mark.parametrize(
    "element",
    [
        {"funct": "x", "noExport": False},
        {"value": "/cast Y", "GSEProtected": True},  # not a string: GSE shares it
        "!GSE3!" + "QUJD",  # a plain blob, not sealed
    ],
)
def test_what_gse_does_not_protect_is_shown_constructed(element: object) -> None:
    group = "variables" if isinstance(element, dict) and "funct" in element else "macros"
    text = gse({"Free": OPEN_SEQUENCE}, **{group: {"Mine": element}})  # type: ignore[arg-type]
    report = sharestring.read(text)
    assert report.state == "decoded"
    assert any(r.path.startswith("payload.Sequences.Free.") for r in report.rows)


@pytest.mark.parametrize("prefix", ["!EMS1!", "!GRIP1!"])
def test_grip_ems_sequences_constructed(prefix: str) -> None:
    text = cbor_string(prefix, {"name": "Opener", "steps": ["/cast A", "/cast B"]})
    report = sharestring.read(text)
    assert (report.kind, report.addon, report.prefix) == ("grip-ems", "GRIP-EMS", prefix)
    assert _rows(text)["steps[2]"] == ("text", "/cast B")


def test_grip_cvar_profile_constructed() -> None:
    text = grip_cvar(
        {"lodObjectCullSize": 14, "Sound_MasterVolume": 0.5},
        label="Twink PvP",
        author="Sandgraal",
        addonVersion="1.4.0",
        wowBuild="71037",
        exportedAt=1764000000,
    )
    report = sharestring.read(text)
    assert (report.kind, report.prefix) == ("grip-cvar", "!GEMSCP1!")
    assert {f.name: f.value for f in report.facts} == {
        "label": "Twink PvP",
        "author": "Sandgraal",
        "addon version": "1.4.0",
        "game build": "71037",
        "exported": "2025-11-24 16:00 UTC",
        "CVars": "2",
    }


def test_ellesmereui_profile_constructed() -> None:
    payload = {
        "version": 3,
        "type": "full",
        "data": {"addons": {"Bags": {"scale": 1.25}}, "spells": [100, 200]},
        "client": "forever",
    }
    report = sharestring.read(eui(payload))
    assert (report.kind, report.addon, report.prefix, report.state) == (
        "ellesmereui",
        "EllesmereUI",
        "!EUI_",
        "decoded",
    )
    assert [(f.name, f.value) for f in report.facts] == [
        ("type", "full"),
        ("version", "3"),
        ("made on", "forever"),
    ]
    rows = _rows(eui(payload))
    assert rows["data.addons.Bags.scale"] == ("number", "1.25")
    assert rows["data.spells[2]"] == ("integer", "200")


def test_ellesmereui_feature_string_and_serializer_shapes_constructed() -> None:
    # A feature's own `!EUI<tag>_` string; an array part followed by keyed
    # pairs; a number Lua writes that is not a decimal (`inf`) kept as text.
    raw = b"{n1;s1:aKs1:bn2;Kn9;TKs3:maxninf;}"
    text = eui_raw(raw, "TalentReminders")
    report = sharestring.read(text)
    assert report.kind == "ellesmereui-share"
    assert "(TalentReminders)" in report.what
    assert _rows(text) == {
        "[1]": ("integer", "1"),
        "[2]": ("text", "a"),
        "b": ("integer", "2"),
        "[9]": ("boolean", "true"),
        "max": ("number", "inf"),
    }


def test_print_alphabet_matches_libdeflates_loop_constructed() -> None:
    # The reader's C-speed translation against LibDeflate's own loop, for
    # every length up to three whole groups and a bit.
    for n in range(1, 40):
        raw = bytes((i * 37 + n) % 256 for i in range(n))
        assert sharestring._print_decode(print_encode(raw), "t") == raw, n


@pytest.mark.parametrize(
    ("text", "kind", "addon"),
    [
        ("!WA:2!" + "a" * 40, "weakauras", "WeakAuras"),
        ("!E1!" + "b" * 40, "elvui-earlier", "ElvUI"),
        ("!FRG1!" + "QUJD", "grip-forge", "GRIP-EMS"),
        ("!EUICDM_" + "abcd", "ellesmereui-cdm", "EllesmereUI"),
    ],
)
def test_recognised_prefixes_are_named_and_not_read_constructed(
    text: str, kind: str, addon: str
) -> None:
    report = sharestring.read(text)
    assert (report.kind, report.addon, report.state) == (kind, addon, "recognised")
    assert report.rows == [] and report.compressed_bytes is None


@pytest.mark.parametrize(
    "text", ["hello", "!E3!abcd", "!gse3!abcd", "{ profile = {} }", "!EUI-_abc", "GEMSCP1abc"]
)
def test_unknown_prefixes_are_unknown_constructed(text: str) -> None:
    report = sharestring.read(text)
    assert (report.kind, report.state, report.rows) == (None, "unknown", [])
    assert report.what == "not a share string wowlab recognises"


def test_whitespace_a_paste_carries_is_taken_out_constructed() -> None:
    text = elvui({"a": 1}, "global", None)
    wrapped = "  " + "\n".join(text[i : i + 10] for i in range(0, len(text), 10)) + "\r\n\t"
    assert sharestring.read(wrapped) == sharestring.read(text)


# ─── rows ────────────────────────────────────────────────────────────────────


def test_rows_paths_types_and_cuts_constructed() -> None:
    long = "x" * (sharestring.MAX_VALUE_CHARS + 5)
    body = {
        "a.b": 1,
        "with space": {},
        b"\xff\xfe": b"\x00\x9f",
        7: [],
        "long": long,
        "nothing": None,
        "pi": -2.5e-7,
    }
    report = sharestring.read(cbor_string("!GSE3!", body))
    rows = {r.path: r for r in report.rows}
    assert rows['["a.b"]'].value == "1"
    assert (rows['["with space"]'].type, rows['["with space"]'].value) == ("table", "{}")
    assert (rows["[0xfffe]"].type, rows["[0xfffe]"].value) == ("bytes", "0x009f")
    assert rows["[7]"].type == "table"
    assert rows["long"].cut and rows["long"].length == len(long)
    assert len(rows["long"].value) == sharestring.MAX_VALUE_CHARS
    assert (rows["nothing"].type, rows["pi"].value) == ("nil", "-2.5e-07")


def test_rows_past_the_limit_are_counted_constructed() -> None:
    text = cbor_string("!GSE3!", list(range(30)))
    report = sharestring.read(text, max_rows=10)
    assert (len(report.rows), report.rows_left_out, report.values) == (10, 20, 30)
    assert sharestring.read(text, max_rows=0).rows == []


# ─── hostile inputs, constructed, refused within the caps ────────────────────


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("!E2!", "nothing after its prefix"),
        ("!E2!ab$d", "outside base64's alphabet"),
        ("!E2!a=bc", "outside base64's alphabet"),
        ("!E2!abcde", "no base64 text has its length"),
        ("!E2!abcd===", "outside base64's alphabet"),
        ("!EUI_", "nothing after its prefix"),
        ("!EUI_abc+", "outside it"),
        ("!EUI_abcde", "no such text has its length"),
    ],
)
def test_bad_text_is_refused_constructed(text: str, said: str) -> None:
    with pytest.raises(ShareError, match=said):
        sharestring.read(text)


def test_not_deflate_cut_short_or_followed_by_more_constructed() -> None:
    with pytest.raises(ShareError, match="not Deflate data"):
        sharestring.read("!GSE3!" + b64(b"\xff\xff\xff\xff"))
    whole = deflate(cbor({"a": 1}))
    with pytest.raises(ShareError, match="ends before its end mark"):
        sharestring.read("!GSE3!" + b64(whole[:-2]))
    with pytest.raises(ShareError, match="bytes after its compressed data"):
        sharestring.read("!GSE3!" + b64(whole + b"junk"))


def test_an_inflate_bomb_stops_at_the_cap_constructed() -> None:
    bomb = deflate(b"\x00" * 50_000)
    assert len(bomb) < 100
    with pytest.raises(ShareError, match="more than 4096 bytes, the game's own limit"):
        sharestring.read("!GSE3!" + b64(bomb), caps=SMALL)
    with pytest.raises(ShareError, match="more than 4096 bytes"):
        sharestring.read("!EUI_" + print_encode(bomb), caps=SMALL)


def test_an_inflate_bomb_stops_at_the_games_own_limit_constructed() -> None:
    cap = GAME["EncodingDecompressSizeLimit"]
    assert cap == 100 * 1024 * 1024  # the documented constant, as M22-18 generated it
    bomb = deflate(b"\x00" * (cap + 1))
    with pytest.raises(ShareError, match=f"more than {cap} bytes, the game's own limit"):
        sharestring.read("!GSE3!" + b64(bomb))


def test_inflating_is_streamed_in_bounded_chunks_constructed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[int] = []
    real = zlib.decompressobj

    class Watched:
        def __init__(self, wbits: int) -> None:
            assert wbits == -15  # raw Deflate, no header
            self._inner = real(wbits)

        def decompress(self, data: bytes, max_length: int = 0) -> bytes:
            asked.append(max_length)
            return self._inner.decompress(data, max_length)

        def __getattr__(self, name: str) -> object:
            return getattr(self._inner, name)

    monkeypatch.setattr(zlib, "decompressobj", Watched)
    bomb = deflate(b"\x00" * (3 * 1024 * 1024))
    lim = sharestring.Limits(10**6, 2 * 1024 * 1024, 2 * 1024 * 1024, 8, 10)
    with pytest.raises(ShareError, match="more than"):
        sharestring.read("!GSE3!" + b64(bomb), caps=lim)
    assert asked and all(0 < n <= 1024 * 1024 for n in asked)
    assert len(asked) <= 3


def test_deep_cbor_is_refused_at_the_games_stack_limit_constructed() -> None:
    depth = GAME["EncodingStackSizeLimit"]
    fits = b"\x81" * depth + b"\x00"
    deep = b"\x81" * (depth + 1) + b"\x00"
    assert sharestring.read("!GSE3!" + b64(deflate(fits))).rows[0].path == "[1]" * depth
    with pytest.raises(ShareError, match=f"nested deeper than {depth}"):
        sharestring.read("!GSE3!" + b64(deflate(deep)))


def test_deep_ellesmereui_data_is_refused_at_the_same_limit_constructed() -> None:
    depth = GAME["EncodingStackSizeLimit"]
    fits = b"{" * depth + b"T" + b"}" * depth
    deep = b"{" * (depth + 1) + b"T" + b"}" * (depth + 1)
    assert sharestring.read(eui_raw(fits)).rows[0].path == "[1]" * depth
    with pytest.raises(ShareError, match=f"nested deeper than {depth}"):
        sharestring.read(eui_raw(deep))


def test_huge_cbor_is_refused_before_it_is_built_constructed() -> None:
    # An array that declares four billion items in five bytes.
    with pytest.raises(ShareError, match="declares 4294967295 items"):
        sharestring.read("!GSE3!" + b64(deflate(b"\x9a\xff\xff\xff\xff")))
    # Empty tables, one byte each: past the value cap, refused, at the real cap too.
    many = b"\x9a" + (sharestring.MAX_VALUES).to_bytes(4, "big") + b"\x80" * sharestring.MAX_VALUES
    with pytest.raises(ShareError, match="more values than wowlab reads"):
        sharestring.read("!GSE3!" + b64(deflate(many)))
    with pytest.raises(ShareError, match="more values than wowlab reads"):
        sharestring.read(eui_raw(b"{" + b"{}" * 200 + b"}"), caps=SMALL)


def test_cbor_outside_the_subset_and_oversized_data_constructed() -> None:
    for raw, said in (
        (b"\xc0\x00", "a tag is not read"),
        (b"\x9f\x00\xff", "indefinite length"),
        (b"\x01\x02", "bytes after the value"),
        (b"\xa1\xf5\x00", "a map key that is not"),
    ):
        with pytest.raises(ShareError, match=said):
            sharestring.read("!GSE3!" + b64(deflate(raw)))
    big = cbor("x" * 5000)
    roomy = sharestring.Limits(100_000, 8192, 4096, 8, 100)
    with pytest.raises(ShareError, match="more than 4096 bytes of data, the game's own limit"):
        sharestring.read("!GSE3!" + b64(deflate(big)), caps=roomy)


@pytest.mark.parametrize(
    ("raw", "said"),
    [
        (b"s9:abc", "longer than the bytes left"),
        (b"sx:abc", "a string with no length"),
        (b"n12", "a number with no end"),
        (b"n\x01;", "a number that is not one"),
        (b"{n1;", "never closed"),
        (b"Q", "a value of a kind wowlab does not read"),
        (b"{Ks1:aTKs1:aF}", "a key given twice"),
        (b"{TKn1;F}", "a key given twice"),
        (b"{KTF}", "a key that is not a whole number or text"),
        (b"{Kn1.5;F}", "a key that is not a whole number or text"),
        (b"TT", "bytes after the value"),
        (b"", "ends before its value"),
    ],
)
def test_bad_ellesmereui_data_is_refused_constructed(raw: bytes, said: str) -> None:
    with pytest.raises(ShareError, match=said):
        sharestring.read(eui_raw(raw))


def test_text_longer_than_the_cap_is_refused_constructed() -> None:
    with pytest.raises(ShareError, match="longer than 100000 characters"):
        sharestring.read("!E2!" + "A" * 100_000, caps=SMALL)


def test_a_refusal_quotes_nothing_of_the_string_constructed() -> None:
    secret = "SECRETPAYLOADxyz"
    for text in ("!E2!" + secret + "$", "!EUI_" + secret + "+", "!GSE3!" + b64(secret.encode())):
        with pytest.raises(ShareError) as caught:
            sharestring.read(text)
        assert secret not in str(caught.value)


def test_long_keys_are_refused_before_their_paths_are_built_constructed() -> None:
    cap = sharestring.MAX_PATH_CHARS
    fits = {"k" * cap: 1}
    assert sharestring.read(cbor_string("!GSE3!", fits)).rows[0].path == "k" * cap
    with pytest.raises(ShareError, match=f"keys longer than {cap} characters in all"):
        sharestring.read(cbor_string("!GSE3!", {"k" * (cap + 1): 1}))
    # Short keys, deep enough to pass the cap together.
    deep: object = 1
    for _ in range(cap // 8 + 1):
        deep = {"abcdefg": deep}
    with pytest.raises(ShareError, match="keys longer than"):
        sharestring.read(cbor_string("!GSE3!", deep))


def _peak(run: object) -> int:
    """The most memory Python held while `run()` ran, past what it held before."""
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        base = tracemalloc.get_traced_memory()[0]
        run()  # type: ignore[operator]
        return tracemalloc.get_traced_memory()[1] - base
    finally:
        tracemalloc.stop()


BIG = 16 * 1024 * 1024


def test_a_big_value_costs_little_more_than_its_bytes_constructed() -> None:
    # 16 MiB of bytes that are not UTF-8, in a 22 KB paste: the inflated
    # data and the value itself are held, and nothing else of that size (no
    # second copy of the data, no hex of the whole value).
    text = "!GSE3!" + b64(deflate(b"\x5a" + BIG.to_bytes(4, "big") + b"\xff" * BIG))
    assert len(text) < 32_000
    held: list[object] = []
    peak = _peak(lambda: held.append(sharestring.read(text)))
    assert peak < 2.6 * BIG, peak / BIG
    (row,) = held[0].rows  # type: ignore[attr-defined]
    assert (row.type, row.length, row.cut) == ("bytes", BIG, True)
    assert len(row.value) == 2 + sharestring.MAX_VALUE_CHARS


def test_a_big_text_value_is_read_a_chunk_at_a_time_constructed() -> None:
    text = "!GSE3!" + b64(deflate(b"\x5a" + BIG.to_bytes(4, "big") + "é".encode() * (BIG // 2)))
    held: list[object] = []
    peak = _peak(lambda: held.append(sharestring.read(text)))
    assert peak < 2.6 * BIG, peak / BIG
    (row,) = held[0].rows  # type: ignore[attr-defined]
    assert (row.type, row.length, row.cut) == ("text", BIG // 2, True)
    assert row.value == "é" * sharestring.MAX_VALUE_CHARS


@pytest.mark.parametrize(
    ("unit", "bound"),
    [
        # ASCII: the inflated data and the str, one byte a character.
        ("a", 2.6),
        # 3-byte UTF-8: CPython's own decoder builds a 2-byte-a-character str
        # and over-allocates while it does; nothing of wowlab's adds to it.
        ("€", 4.4),
    ],
)
def test_a_big_cbor_text_string_is_decoded_from_the_view_constructed(
    unit: str, bound: float
) -> None:
    body = unit.encode() * (BIG // len(unit.encode()))
    text = "!GSE3!" + b64(deflate(b"\x7a" + len(body).to_bytes(4, "big") + body))
    held: list[object] = []
    peak = _peak(lambda: held.append(sharestring.read(text)))
    assert peak < bound * len(body), peak / len(body)
    (row,) = held[0].rows  # type: ignore[attr-defined]
    assert (row.type, row.length, row.cut) == ("text", BIG // len(unit.encode()), True)


def _deep_wide(depth: int, count: int) -> str:
    """`count` values under `depth` seven-letter keys: paths near the cap,
    in a paste of a few hundred bytes."""
    raw = b"".join(b"\xa1" + _head(2, 7) + b"abcdefg" for _ in range(depth))
    return "!GSE3!" + b64(deflate(raw + _head(4, count) + b"\x00" * count))


def test_long_paths_are_not_built_for_every_value_constructed() -> None:
    # 100,000 values whose paths are 482 characters: about 48 million
    # characters of path text if each were built, and none is but the rows'.
    text = _deep_wide(60, 100_000)
    assert len(text) < 1000
    held: list[object] = []
    peak = _peak(lambda: held.append(sharestring.read(text, max_rows=10)))
    report = held[0]
    assert report.values == 100_000 and len(report.rows) == 10  # type: ignore[attr-defined]
    assert len(report.rows[0].path) == 482  # type: ignore[attr-defined]
    assert peak < 40 * 1024 * 1024, peak / 2**20
    same = _peak(lambda: held.append(sharestring.compare(text, text)))
    assert held[-1].changes == []  # type: ignore[attr-defined]
    assert same < 80 * 1024 * 1024, same / 2**20


def test_compare_holds_a_hash_of_each_text_not_the_text_constructed() -> None:
    first = cbor_string("!GSE3!", {"v": "a" * BIG})
    second = cbor_string("!GSE3!", {"v": "a" * (BIG - 1) + "b"})
    held: list[object] = []
    peak = _peak(lambda: held.append(sharestring.compare(first, second)))
    (change,) = held[0].changes  # type: ignore[attr-defined]
    assert (change.path, change.change) == ("v", "changed")
    assert len(change.before) == len(change.after) == sharestring.MAX_VALUE_CHARS
    # Both strings' values (one each) and one string's inflated data at a time.
    assert peak < 3.6 * BIG, peak / BIG


def test_two_keys_that_read_the_same_are_refused_constructed() -> None:
    # A byte-string key and a text-string key with the same text.
    raw = b"\xa2\x41a\x01\x61a\x02"
    with pytest.raises(ShareError, match="two keys of one of its tables read the same"):
        sharestring.read("!GSE3!" + b64(deflate(raw)))


# ─── compare ─────────────────────────────────────────────────────────────────


def test_compare_two_profiles_constructed() -> None:
    first = elvui({"a": 1, "b": {"c": "x"}, "gone": True})
    second = elvui({"a": 2, "b": {"c": "x", "d": [1]}})
    out = sharestring.compare(first, second)
    assert out.comparable and not out.same_string
    assert [(c.path, c.change, c.before, c.after) for c in out.changes] == [
        ("a", "changed", "1", "2"),
        ("gone", "removed", "true", None),
        ("b.d[1]", "added", None, "1"),
    ]
    same = sharestring.compare(first, "\n" + first)
    assert same.same_string and same.changes == []
    typed = sharestring.compare(cbor_string("!GSE3!", {"a": 1}), cbor_string("!GSE3!", {"a": "1"}))
    assert [(c.before_type, c.after_type) for c in typed.changes] == [("integer", "text")]


def test_compare_counts_what_it_does_not_list_constructed() -> None:
    out = sharestring.compare(
        cbor_string("!GSE3!", list(range(10))),
        cbor_string("!GSE3!", list(range(1, 11))),
        max_changes=4,
    )
    assert (len(out.changes), out.changes_left_out) == (4, 6)


def test_compare_with_a_string_not_read_says_why_constructed() -> None:
    out = sharestring.compare(elvui({"a": 1}), "!GSE3!+abcd")
    assert not out.comparable and out.changes == []
    assert out.why == "the second is protected content, not shown"
    assert sharestring.compare("hello", elvui({"a": 1})).why == (
        "the first is not a share string wowlab recognises"
    )


def test_compare_a_cvar_profile_with_config_constructed() -> None:
    doc = wtfconfig.parse_config(
        b'SET lodObjectCullSize "14"\r\nSET Sound_MasterVolume "0.45000001788139"\r\n'
        b'SET gxWindow "1"\r\n'
    )
    text = grip_cvar(
        {"LODOBJECTCULLSIZE": 14, "Sound_MasterVolume": 0.5, "nameplateMaxDistance": "41"},
        label="Mine",
    )
    out = sharestring.compare_config(text, doc)
    assert [
        (c.name, c.profile_value, c.config_value, c.config_line, c.state) for c in out.cvars
    ] == [
        ("LODOBJECTCULLSIZE", "14", "14", 1, "same"),
        ("Sound_MasterVolume", "0.5", "0.45000001788139", 2, "differs"),
        ("nameplateMaxDistance", "41", None, None, "not_set"),
    ]
    assert (out.same, out.differs, out.not_set) == (1, 1, 1)
    none = sharestring.compare_config(text, None)
    assert none.not_set == 3
    with pytest.raises(ShareError, match="only a GRIP-EMS CVar profile"):
        sharestring.compare_config(elvui({"a": 1}), doc)
    with pytest.raises(ShareError, match="holds no CVars"):
        sharestring.compare_config(cbor_string("!GEMSCP1!", {"format": "GEMSCP1"}), doc)


# ─── save and read_file ──────────────────────────────────────────────────────


def test_save_keeps_a_dated_copy_once_constructed(tmp_path: Path) -> None:
    folder = tmp_path / "data" / "shares"
    text = elvui(PROFILE, "profile", "Main")
    when = datetime(2026, 11, 29, 21, 5).astimezone()
    first = sharestring.save("  " + text + "\n", folder=folder, now=when)
    assert first.saved and first.kind == "elvui" and first.state == "decoded"
    assert first.name == f"2026-11-29-elvui-{first.sha256[:12]}.txt"
    kept = Path(first.path)
    assert kept.parent == folder and kept.read_bytes() == (text + "\n").encode("ascii")
    assert sharestring.clean(sharestring.read_file(kept)) == text
    again = sharestring.save(text, folder=folder, now=datetime(2026, 12, 1).astimezone())
    assert (again.saved, again.path) == (False, first.path)
    assert sorted(p.name for p in folder.iterdir()) == [first.name]
    sealed = sharestring.save("!GSE3!+abcd", folder=folder, now=when)
    assert sealed.saved and sealed.state == "protected" and "gse-protected" in sealed.name


def test_save_refuses_what_it_cannot_read_constructed(tmp_path: Path) -> None:
    with pytest.raises(ShareError, match="not a share string wowlab recognises"):
        sharestring.save("hello", folder=tmp_path / "s")
    with pytest.raises(ShareError, match="not base64"):
        sharestring.save("!E2!@@@@", folder=tmp_path / "s")
    assert not (tmp_path / "s").exists()


def test_save_never_writes_inside_an_install_constructed(tmp_path: Path) -> None:
    install = tmp_path / "World of Warcraft"
    install.mkdir()
    (install / ".build.info").write_text("x", encoding="utf-8")
    with pytest.raises(ShareError, match="inside a game install"):
        sharestring.save(elvui({"a": 1}), folder=install / "_forever_" / "shares")
    assert sorted(p.name for p in install.iterdir()) == [".build.info"]


def test_save_defaults_to_the_user_data_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import platformdirs

    user = tmp_path / "userdata" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: user)
    saved = sharestring.save(elvui({"a": 1}))
    assert Path(saved.path).parent == user / "shares"
    if os.name == "posix":
        # Every folder wowlab makes under its data folder is 0700.
        assert stat.S_IMODE((user / "shares").stat().st_mode) == 0o700


def test_read_file_refuses_what_is_not_a_small_text_file(tmp_path: Path) -> None:
    big = tmp_path / "big.txt"
    big.write_bytes(b"a" * 11)
    with pytest.raises(ShareError, match="larger than 10 bytes"):
        sharestring.read_file(big, limit=10)
    binary = tmp_path / "bin.txt"
    binary.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ShareError, match="not UTF-8 text"):
        sharestring.read_file(binary)
    with pytest.raises(ShareError, match="is not a regular file"):
        sharestring.read_file(tmp_path)
    with pytest.raises(ShareError):
        sharestring.read_file(tmp_path / "missing.txt")


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFOs are a POSIX thing")
def test_read_file_does_not_wait_on_a_fifo(tmp_path: Path) -> None:
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    with pytest.raises(ShareError, match="is not a regular file"):
        sharestring.read_file(fifo)


# ─── nothing is run, nothing is decrypted ────────────────────────────────────


def test_the_reader_imports_no_interpreter_and_no_cipher() -> None:
    source = Path(sharestring.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in ("eval", "exec", "compile", "__import__")
    allowed = {
        "__future__",
        "base64",
        "binascii",
        "codecs",
        "collections",
        "dataclasses",
        "datetime",
        "hashlib",
        "json",
        "math",
        "os",
        "pathlib",
        "platformdirs",
        "pydantic",
        "re",
        "stat",
        "typing",
        "uuid",
        "wowlab_core",
        "zlib",
    }
    assert imported <= allowed, imported - allowed
    assert "hashlib.sha256" in source and "hashlib.new" not in source
    assert sys.modules.get("lupa") is None
