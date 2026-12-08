"""The addon archive unpacker (M25-25, ADR-0043 (5)).

Every archive here is constructed, as each test id says: the refusals are
hostile-input and boundary tests (L8 allows constructed inputs for those),
built with `zipfile` in memory, and a few byte-patched after to say what
`zipfile` would not write (a NUL in a name, a size the entry does not
hold). No asset byte of a real addon is in the repository. Nothing reads or
writes an install.
"""

from __future__ import annotations

import hashlib
import io
import stat
import struct
import zipfile
from pathlib import Path

import pytest

from wowlab_core import addonarchive, httpsget
from wowlab_core.addonarchive import ArchiveRefusedError

MiB = 1024 * 1024


def _zip(
    *entries: tuple[str | zipfile.ZipInfo, bytes], method: int = zipfile.ZIP_DEFLATED
) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", method) as zf:
        for name, body in entries:
            zf.writestr(name, body)
    return out.getvalue()


def _info(name: str, mode: int) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name)
    info.create_system = 3
    info.external_attr = mode << 16
    return info


TOC = ("Foo/Foo.toc", b"## Title: Foo\n## Version: 1.2.3\nFoo.lua\n")
LUA = ("Foo/Foo.lua", b"print('never run')\n")


def _refused(data: bytes, words: str) -> None:
    with pytest.raises(ArchiveRefusedError) as caught:
        addonarchive.unpack(data)
    assert words in str(caught.value), str(caught.value)


# ─── the limits ──────────────────────────────────────────────────────────────


def test_the_limits_are_the_owners() -> None:
    # ADR-0043 (5) as amended 2026-12-06 (the download), and the owner's
    # decision of 2026-12-07 (unpacked: 2 GiB and 50,000 files).
    assert 200 * MiB == addonarchive.MAX_DOWNLOAD_BYTES
    assert 2 * 1024 * MiB == addonarchive.MAX_UNPACKED_BYTES
    assert addonarchive.MAX_FILES == 50_000


def test_a_plain_archive_is_read_constructed() -> None:
    data = _zip(TOC, LUA, ("Foo/Libs/Lib.lua", b"x"))
    got = addonarchive.unpack(data)
    assert got.sha256 == hashlib.sha256(data).hexdigest()
    assert got.files == 3
    [folder] = got.folders
    assert folder.name == "Foo"
    assert folder.version == "1.2.3"
    assert folder.files == ("Foo.lua", "Foo.toc", "Libs/Lib.lua")
    assert dict(addonarchive.folder_files(data, folder))["Libs/Lib.lua"] == b"x"


def _many(count: int) -> bytes:
    entries = [TOC] + [(f"Foo/f{i}.lua", b"") for i in range(count - 1)]
    return _zip(*entries, method=zipfile.ZIP_STORED)


def test_exactly_fifty_thousand_files_is_read_constructed() -> None:
    got = addonarchive.unpack(_many(addonarchive.MAX_FILES))
    assert got.files == addonarchive.MAX_FILES


def test_one_file_over_fifty_thousand_is_refused_constructed() -> None:
    _refused(_many(addonarchive.MAX_FILES + 1), "more than 50,000 files")


def _patch_size(data: bytearray, name: bytes, size: int) -> None:
    """Write `size` as the uncompressed size of the entry `name`, in its
    local header (offset 22, name at 30) and its central one (24, name at 46)."""
    for magic, field, name_at in ((b"PK\x03\x04", 22, 30), (b"PK\x01\x02", 24, 46)):
        start = 0
        hits = 0
        while (found := data.find(magic, start)) >= 0:
            if data[found + name_at : found + name_at + len(name)] == name:
                struct.pack_into("<I", data, found + field, size)
                hits += 1
            start = found + 4
        assert hits == 1


def _declared(size: int) -> bytes:
    """Constructed: the TOC and one file whose entries declare `size`
    bytes in all, though the file holds one byte (its declared size is
    patched into the local and central headers; nothing is decompressed
    to judge the total)."""
    big = (TOC[0].replace("Foo.toc", "big.bin"), b"\x00")
    data = bytearray(_zip(TOC, big, method=zipfile.ZIP_STORED))
    want = size - len(TOC[1])
    _patch_size(data, big[0].encode(), want)
    return bytes(data)


def test_exactly_two_gib_unpacked_is_read_constructed() -> None:
    got = addonarchive.unpack(_declared(addonarchive.MAX_UNPACKED_BYTES))
    assert got.unpacked_bytes == addonarchive.MAX_UNPACKED_BYTES


def test_one_byte_over_two_gib_unpacked_is_refused_constructed() -> None:
    _refused(_declared(addonarchive.MAX_UNPACKED_BYTES + 1), "more than 2,147,483,648 bytes")


def test_a_file_that_holds_less_than_it_declares_is_refused_when_read_constructed() -> None:
    data = _declared(10_000)
    [folder] = addonarchive.unpack(data).folders
    with pytest.raises(ArchiveRefusedError, match="not the 9,9"):
        dict(addonarchive.folder_files(data, folder))


def test_the_caps_can_be_given_smaller_and_hold_at_the_edge_constructed() -> None:
    data = _zip(TOC, LUA)
    total = len(TOC[1]) + len(LUA[1])
    addonarchive.unpack(data, max_files=2, max_bytes=total)
    with pytest.raises(ArchiveRefusedError, match="more than 1 files"):
        addonarchive.unpack(data, max_files=1)
    with pytest.raises(ArchiveRefusedError, match="unpacked"):
        addonarchive.unpack(data, max_bytes=total - 1)


# ─── refused names and kinds ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("/Foo/evil.lua", "absolute path"),
        ("\\Foo\\evil.lua", "absolute path"),
        ("C:/Foo/evil.lua", "absolute path"),
        ("c:evil.lua", "absolute path"),
        ("../evil.lua", "climbs out"),
        ("Foo/../../evil.lua", "climbs out"),
        ("Foo\\..\\..\\evil.lua", "climbs out"),
        ("Foo//evil.lua", "empty or '.' part"),
        ("Foo/./evil.lua", "empty or '.' part"),
        ("Foo/ev\x01il.lua", "control character"),
    ],
)
def test_a_hostile_name_refuses_the_whole_archive_constructed(name: str, words: str) -> None:
    _refused(_zip(TOC, (name, b"x")), words)


def test_a_nul_in_a_name_is_refused_constructed() -> None:
    data = _zip(TOC, ("Foo/aXb.lua", b"x")).replace(b"Foo/aXb.lua", b"Foo/a\x00b.lua")
    _refused(data, "control character")


@pytest.mark.parametrize(
    ("mode", "words"),
    [
        (stat.S_IFLNK | 0o777, "is a link"),
        (stat.S_IFCHR | 0o644, "is a device"),
        (stat.S_IFBLK | 0o644, "is a device"),
        (stat.S_IFIFO | 0o644, "pipe or a socket"),
        (stat.S_IFSOCK | 0o644, "pipe or a socket"),
    ],
)
def test_a_link_or_device_refuses_the_whole_archive_constructed(mode: int, words: str) -> None:
    _refused(_zip(TOC, (_info("Foo/Odd.lua", mode), b"/etc/passwd")), words)


def test_names_that_differ_only_in_case_are_refused_constructed() -> None:
    _refused(_zip(TOC, ("Foo/Core.lua", b"a"), ("Foo/core.lua", b"b")), "differ only in case")


def test_folders_that_differ_only_in_case_are_refused_constructed() -> None:
    _refused(_zip(TOC, ("Foo/Libs/a.lua", b"a"), ("Foo/libs/b.lua", b"b")), "differ only in case")


def test_a_file_and_a_folder_of_one_name_are_refused_constructed() -> None:
    _refused(_zip(TOC, ("Foo/Libs", b"a"), ("Foo/Libs/b.lua", b"b")), "as a file and as a folder")


def test_a_name_twice_is_refused_constructed() -> None:
    with pytest.warns(UserWarning):
        data = _zip(TOC, ("Foo/a.lua", b"a"), ("Foo/a.lua", b"b"))
    _refused(data, "twice")


def test_an_encrypted_entry_is_refused_constructed() -> None:
    info = zipfile.ZipInfo("Foo/secret.lua")
    data = bytearray(_zip(TOC, (info, b"x")))
    # Set the encrypted bit (general purpose flag bit 0) in both headers.
    for magic, at in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        start = 0
        while (found := data.find(magic, start)) >= 0:
            if b"secret" in data[found : found + 80]:
                data[found + at] |= 0x01
            start = found + 4
    _refused(bytes(data), "encrypted")


def test_something_that_is_not_a_zip_is_refused_constructed() -> None:
    _refused(b"\x1f\x8b\x08\x00 a gzip, say", "not a zip archive")


def test_a_damaged_zip_is_refused_constructed() -> None:
    _refused(b"PK\x03\x04" + b"\x00" * 40, "damaged")


# ─── the TOC rule ────────────────────────────────────────────────────────────


def test_only_folders_with_a_toc_named_after_them_are_kept_constructed() -> None:
    data = _zip(
        TOC,
        ("Bar/Bar_Vanilla.toc", b"## Version: 2\n"),
        ("Baz/Baz-Classic.toc", b""),
        ("Low/low.TOC", b""),
        ("Lib/Other.toc", b""),
        ("Empty/Empty_.toc", b""),
        ("__MACOSX/Foo/._Foo.toc", b""),
        ("README.md", b"read me"),
    )
    got = addonarchive.unpack(data)
    assert [f.name for f in got.folders] == ["Bar", "Baz", "Foo", "Low"]
    assert {f.name: f.version for f in got.folders}["Bar"] == "2"
    assert [d.name for d in got.dropped] == ["README.md", "Empty/", "Lib/", "__MACOSX/"]
    assert "outside any addon folder" in got.dropped[0].reason


def test_an_archive_with_no_addon_folder_is_refused_constructed() -> None:
    _refused(_zip(("Repo-1.0/Foo/Foo.toc", b""), ("Repo-1.0/README", b"")), "no addon folder")


@pytest.mark.parametrize(
    ("folder", "name", "kept"),
    [
        ("Foo", "Foo.toc", True),
        ("Foo", "foo.toc", True),
        ("Foo", "Foo_Mainline.toc", True),
        ("Foo", "Foo-BCC.toc", True),
        ("Foo", "Foo_.toc", False),
        ("Foo", "FooBar.toc", False),
        ("Foo", "Foo.lua", False),
    ],
)
def test_toc_matches_follows_the_formats_reference(folder: str, name: str, kept: bool) -> None:
    assert addonarchive.toc_matches(folder, name) is kept


# ─── the download ────────────────────────────────────────────────────────────


def test_a_listed_size_over_the_cap_is_refused_before_asking_constructed() -> None:
    asked: list[str] = []

    def get(url: str) -> httpsget.Reply:
        asked.append(url)
        return httpsget.Reply(200, b"")

    with pytest.raises(ArchiveRefusedError, match="nothing was fetched"):
        addonarchive.download("https://github.com/x", get, size=addonarchive.MAX_DOWNLOAD_BYTES + 1)
    assert asked == []


def test_a_download_of_exactly_the_cap_is_taken_constructed() -> None:
    body = bytes(addonarchive.MAX_DOWNLOAD_BYTES)
    got = addonarchive.download(
        "https://github.com/x",
        lambda url: httpsget.Reply(200, body),
        size=addonarchive.MAX_DOWNLOAD_BYTES,
    )
    assert len(got) == addonarchive.MAX_DOWNLOAD_BYTES


def test_a_download_past_the_cap_is_refused_constructed() -> None:
    with pytest.raises(ArchiveRefusedError, match="ran past"):
        addonarchive.download(
            "https://github.com/x", lambda url: httpsget.Reply(200, b"x", too_large=True)
        )


def test_a_download_without_the_listed_sha256_is_refused_constructed() -> None:
    with pytest.raises(ArchiveRefusedError, match="SHA-256"):
        addonarchive.download(
            "https://github.com/x", lambda url: httpsget.Reply(200, b"abc"), sha256="0" * 64
        )


def test_an_archive_is_kept_by_its_hash_outside_any_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import platformdirs

    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: tmp_path / "data")
    data = _zip(TOC)
    sha = addonarchive.keep_archive(data)
    assert addonarchive.archive_path(sha) == tmp_path / "data" / "addon-archives" / f"{sha}.zip"
    assert addonarchive.read_archive(sha) == data
    assert stat.S_IMODE(addonarchive.archive_path(sha).stat().st_mode) == 0o600
    addonarchive.archive_path(sha).write_bytes(b"other")
    with pytest.raises(addonarchive.ArchiveError, match="no longer holds"):
        addonarchive.read_archive(sha)


# ─── review round 1 (S2, D2, D9) ─────────────────────────────────────────────


def _counts(data: bytes, count: int) -> bytes:
    """Constructed: `data` with its end record's two entry counts set to
    `count`, whatever its central directory holds."""
    out = bytearray(data)
    at = out.rindex(b"PK\x05\x06")
    struct.pack_into("<HH", out, at + 8, count, count)
    return bytes(out)


def _zip64(data: bytes, count: int, locator_to: int | None = None) -> bytes:
    """Constructed: `data` with a ZIP64 end record (saying `count` entries,
    and the directory's true size and offset) and its locator put before the
    end record, which then says 0xFFFF entries. The locator points at the
    ZIP64 record, or at `locator_to` (a mismatch)."""
    at = data.rindex(b"PK\x05\x06")
    head, eocd = data[:at], bytearray(data[at:])
    cd_size, cd_offset = struct.unpack_from("<II", eocd, 12)
    record = struct.pack(
        "<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, count, count, cd_size, cd_offset
    )
    where = len(head) if locator_to is None else locator_to
    locator = struct.pack("<4sIQI", b"PK\x06\x07", 0, where, 1)
    struct.pack_into("<HH", eocd, 8, 0xFFFF, 0xFFFF)
    return head + record + locator + bytes(eocd)


def _five() -> bytes:
    return _zip(TOC, *((f"Foo/f{i}.lua", b"") for i in range(4)))


def test_the_central_directory_is_counted_by_walking_it_constructed() -> None:
    data = _five()
    assert addonarchive.entry_count(data) == 5
    assert addonarchive.entry_count(data, stop=2) == 3  # the walk stops past `stop`
    assert addonarchive.entry_count(_zip64(data, 5)) == 5


def test_an_end_record_that_understates_the_count_is_refused_constructed() -> None:
    # R1 (a): the end record says one entry; the directory holds five, more
    # than the cap given, and the walk counts the directory, not the claim.
    lying = _counts(_five(), 1)
    assert addonarchive.entry_count(lying) == 5
    with pytest.raises(ArchiveRefusedError, match="lists more than 3 entries"):
        addonarchive._open_zip(lying, max_entries=3)


def test_a_zip64_record_with_a_mismatched_locator_is_refused_constructed() -> None:
    # R1 (b): the end record says 0xFFFF, the locator points somewhere else,
    # and the ZIP64 record where zipfile reads it says 0 entries.
    mismatched = _zip64(_five(), 0, locator_to=0)
    assert addonarchive.entry_count(mismatched) == 5
    with pytest.raises(ArchiveRefusedError, match="lists more than 3 entries"):
        addonarchive._open_zip(mismatched, max_entries=3)


def test_a_claim_of_many_entries_over_a_short_directory_is_read_constructed() -> None:
    # The claim alone does not decide: the directory holds two.
    got = addonarchive.unpack(_zip64(_zip(TOC, LUA), 10**9))
    assert got.files == 2


def test_the_entry_cap_names_its_limit_constructed() -> None:
    with pytest.raises(ArchiveRefusedError, match="more than 1 entries, wowlab's limit"):
        addonarchive._open_zip(_zip(TOC, LUA), max_entries=1)


def test_a_wrapper_folder_says_to_unpack_by_hand_constructed() -> None:
    wrapped = _zip(("Repo-1.0/Foo/Foo.toc", b""), ("Repo-1.0/README", b""))
    _refused(wrapped, "one level down: if they are what you want, unpack the archive")
    both = addonarchive.unpack(_zip(TOC, ("Pack/Bar/Bar.toc", b"")))
    [dropped] = both.dropped
    assert dropped.name == "Pack/"
    assert "Pack.toc, Pack_<Suffix>.toc or Pack-<Suffix>.toc" in dropped.reason
    assert "addon folders one level down (Bar)" in dropped.reason


def test_dependencies_are_read_from_the_tocs_as_text_constructed() -> None:
    data = _zip(
        ("Foo/Foo.toc", b"## Dependencies: Lib1, Lib2\n## OptionalDeps: Opt\n"),
        ("Foo/Foo_Vanilla.toc", b"## RequiredDeps: Lib3\n## DepTest: Lib1\n"),
    )
    [folder] = addonarchive.unpack(data).folders
    assert folder.requires == ("Lib1", "Lib2", "Lib3")
    assert folder.optional == ("Opt",)


def test_the_singular_dependency_directives_are_read_too_constructed() -> None:
    # E2: `## RequiredDep:` and `## OptionalDep:` (that the client reads
    # them is not yet confirmed; they are taken so none is missed).
    data = _zip(("Foo/Foo.toc", b"## RequiredDep: Lib1\n## OptionalDep: Opt\n"))
    [folder] = addonarchive.unpack(data).folders
    assert folder.requires == ("Lib1",)
    assert folder.optional == ("Opt",)


def test_an_oversized_toc_is_read_for_its_head_only_constructed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # R2: a TOC over the limit is never inflated whole.
    big = (
        b"## Version: 9\n## Dependencies: Lib1\nFoo.lua\n"
        + b"## X-Data: "
        + b"a" * (addonarchive.MAX_TOC_BYTES + 10)
        + b"\n"
    )
    data = _zip(("Foo/Foo.toc", big))

    def whole(*args: object) -> bytes:
        raise AssertionError("the oversized TOC was inflated whole")

    monkeypatch.setattr(addonarchive, "_read_member", whole)
    [folder] = addonarchive.unpack(data).folders
    assert folder.version == "9"
    assert folder.requires == ("Lib1",)


def test_an_entry_needing_a_newer_zip_version_is_refused_constructed() -> None:
    # Security round 3: zipfile raises NotImplementedError for a central
    # record whose version needed to extract is over 63; that is a refusal.
    data = bytearray(_zip(TOC))
    at = data.index(b"PK\x01\x02")
    struct.pack_into("<H", data, at + 6, 64)
    _refused(bytes(data), "damaged")
