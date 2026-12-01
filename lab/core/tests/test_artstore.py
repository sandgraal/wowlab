"""`artstore`: the art `wowlab ui` shows, under the user data directory (M23-05).

ADR-0041 (4). Every case runs in `tmp_path`, with the user data directory
redirected there. The images are `constructed`: a kind's leading bytes and
filler, labelled as such (L8: the store's files are wowlab's own, and the
sniffer that reads real images is M23-04's, graded there). The sniff result
is a plain dataclass, as the store takes it as data.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from _user_dirs import redirect_user_dirs

from wowlab_core import artstore
from wowlab_core.artstore import ArtStore, ArtStoreError, InstallKey

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
PNG_HEAD = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True)
class Sniff:
    kind: artstore.ImageKind = "png"
    width: int = 64
    height: int = 64


def _png(tag: bytes, size: int = 64) -> bytes:
    """A constructed image: the PNG signature, then filler."""
    body = PNG_HEAD + tag
    return body + b"\0" * max(0, size - len(body))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError as exc:  # Windows without the privilege
        pytest.skip(f"cannot make a symlink here: {exc}")


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ArtStore:
    redirect_user_dirs(monkeypatch, tmp_path / "home")
    made = ArtStore()
    assert tmp_path in made.root.parents
    assert made.root.name == "art"
    return made


# ─── basics ──────────────────────────────────────────────────────────────


def test_an_empty_store_reads_empty_and_creates_nothing(store: ArtStore) -> None:
    assert store.index() == artstore.IndexFile()
    assert store.art() == artstore.ArtFile(level="full", pins=[])
    assert store.read_image("0" * 64) is None
    assert store.evict() == []
    assert not store.root.exists()


def test_an_image_is_kept_by_content_hash_with_its_record(store: ArtStore) -> None:
    data = _png(b"hero")
    got = store.put(
        data,
        Sniff(width=1920, height=620),
        source="steamgriddb",
        author="someone",
        asset_id="12345",
        now=NOW,
    )
    assert got.added and got.evicted == []
    sha = _sha(data)
    assert got.entry.sha256 == sha
    assert (store.images_dir / f"{sha}.png").read_bytes() == data
    record = json.loads((store.root / "index.json").read_text("ascii"))
    assert record["images"] == [
        {
            "sha256": sha,
            "kind": "png",
            "width": 1920,
            "height": 620,
            "bytes": len(data),
            "source": "steamgriddb",
            "author": "someone",
            "asset_id": "12345",
            "thumb": False,  # M23-06: a full-size picture, not a list's thumbnail
            "added_at": "2026-11-30T12:00:00Z",
            "order": 0,
        }
    ]
    entry, read = store.read_image(sha) or pytest.fail("not stored")
    assert read == data and entry == got.entry
    assert store.total_bytes() == len(data)


@pytest.mark.parametrize(
    ("kind", "data", "ext"),
    [
        ("jpeg", b"\xff\xd8\xff\xe0" + b"\0" * 60, "jpg"),
        ("webp", b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"\0" * 48, "webp"),
    ],
)
def test_each_kind_gets_its_extension_constructed(
    store: ArtStore, kind: artstore.ImageKind, data: bytes, ext: str
) -> None:
    got = store.put(data, Sniff(kind=kind), source="steamgriddb")
    assert (store.images_dir / f"{_sha(data)}.{ext}").read_bytes() == data
    assert got.entry.file_name.endswith("." + ext)


def test_the_same_bytes_twice_are_kept_once(store: ArtStore) -> None:
    data = _png(b"logo")
    first = store.put(data, Sniff(), source="steamgriddb", author="a", now=NOW)
    again = store.put(data, Sniff(), source="steamgriddb", author="b")
    assert not again.added and again.entry == first.entry
    assert len(store.index().images) == 1


@pytest.mark.parametrize(
    ("data", "sniff", "why"),
    [
        (b"<svg xmlns='http://www.w3.org/2000/svg'/>", Sniff(), "do not start"),
        (b"\xff\xd8\xff\xe0" + b"\0" * 8, Sniff(kind="png"), "do not start"),
        (_png(b"x"), Sniff(width=4097), "outside"),
        (_png(b"x"), Sniff(height=0), "outside"),
        (b"", Sniff(), "empty"),
    ],
    ids=["svg", "jpeg-called-png", "too-wide", "no-height", "empty"],
)
def test_bytes_that_do_not_match_their_sniff_are_refused_constructed(
    store: ArtStore, data: bytes, sniff: Sniff, why: str
) -> None:
    with pytest.raises(ArtStoreError, match=why):
        store.put(data, sniff, source="steamgriddb")
    assert not store.images_dir.exists() or not any(store.images_dir.iterdir())


def test_a_kind_the_store_does_not_keep_is_refused_constructed(store: ArtStore) -> None:
    @dataclass(frozen=True)
    class Odd:
        kind: str = "svg"
        width: int = 1
        height: int = 1

    with pytest.raises(ArtStoreError, match="not an image kind"):
        store.put(b"<svg/>", Odd(), source="steamgriddb")  # type: ignore[arg-type]


def test_a_bad_image_name_is_refused(store: ArtStore) -> None:
    with pytest.raises(ArtStoreError, match="not an image name"):
        store.read_image("../index")


# ─── writes are atomic ───────────────────────────────────────────────────


def test_a_failed_index_write_leaves_the_old_file_whole(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.put(_png(b"one"), Sniff(), source="steamgriddb", now=NOW)
    before = (store.root / "index.json").read_bytes()

    def broken(self: Path, target: Path) -> Path:
        assert self.read_bytes().endswith(b"}\n")  # the whole new file was written first
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "replace", broken)
    with pytest.raises(ArtStoreError, match="No space left"):
        store.put(_png(b"two"), Sniff(), source="steamgriddb")
    assert (store.root / "index.json").read_bytes() == before
    assert not [p for p in store.root.iterdir() if p.name.endswith(".tmp")]


def test_a_failed_art_write_leaves_the_old_file_whole(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.set_level("install")
    before = (store.root / "art.json").read_bytes()
    monkeypatch.setattr(
        Path, "replace", lambda self, target: (_ for _ in ()).throw(OSError(5, "I/O"))
    )
    with pytest.raises(ArtStoreError):
        store.set_level("off")
    assert (store.root / "art.json").read_bytes() == before
    assert store.art().level == "install"
    assert not [p for p in store.root.iterdir() if p.name.endswith(".tmp")]


def test_writes_go_through_a_temporary_file_renamed_over_the_old(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, str]] = []
    real = Path.replace

    def spy(self: Path, target: Path) -> Path:
        seen.append((self.name, Path(target).name))
        return real(self, target)

    monkeypatch.setattr(Path, "replace", spy)
    store.put(_png(b"one"), Sniff(), source="steamgriddb")
    store.set_level("off")
    assert [t for _, t in seen] == ["index.json", "art.json"]
    assert all(s.startswith(".") and s.endswith(".tmp") for s, _ in seen)


def test_a_damaged_file_is_refused_constructed(store: ArtStore) -> None:
    store.set_level("off")
    (store.root / "art.json").write_bytes(b'{"format": 1, "level": "loud"}')
    with pytest.raises(ArtStoreError, match="not an art store file"):
        store.art()
    (store.root / "index.json").write_bytes(b"\0" * (artstore.MAX_INDEX_BYTES + 1))
    with pytest.raises(ArtStoreError, match="limit"):
        store.index()


# ─── never inside an install (L1) ────────────────────────────────────────


@pytest.mark.parametrize("marker", [".build.info", ".flavor.info"])
def test_a_store_inside_an_install_is_refused_constructed(tmp_path: Path, marker: str) -> None:
    install = tmp_path / "World of Warcraft"
    (install / "_flavor_").mkdir(parents=True)
    (install / marker).write_bytes(b"constructed\n")
    inside = ArtStore(install / "_flavor_" / "wowlab" / "art")
    for attempt in (
        lambda: inside.put(_png(b"x"), Sniff(), source="steamgriddb"),
        lambda: inside.set_level("off"),
        inside.index,
        inside.art,
    ):
        with pytest.raises(ArtStoreError, match="install"):
            attempt()
    assert not (install / "_flavor_" / "wowlab").exists()


def test_a_store_reached_through_a_link_into_an_install_is_refused_constructed(
    tmp_path: Path,
) -> None:
    install = tmp_path / "World of Warcraft"
    (install / "_flavor_").mkdir(parents=True)
    (install / ".build.info").write_bytes(b"constructed\n")
    _symlink(tmp_path / "data", install / "_flavor_")
    with pytest.raises(ArtStoreError, match="install"):
        ArtStore(tmp_path / "data" / "art").put(_png(b"x"), Sniff(), source="steamgriddb")
    assert list((install / "_flavor_").iterdir()) == []


# ─── links are refused ───────────────────────────────────────────────────


def test_an_art_folder_that_is_a_link_is_refused_constructed(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    _symlink(tmp_path / "art", elsewhere)
    linked = ArtStore(tmp_path / "art")
    with pytest.raises(ArtStoreError, match="link"):
        linked.put(_png(b"x"), Sniff(), source="steamgriddb")
    with pytest.raises(ArtStoreError, match="link"):
        linked.index()
    assert list(elsewhere.iterdir()) == []


def test_an_images_folder_that_is_a_link_is_refused_constructed(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (tmp_path / "art").mkdir()
    _symlink(tmp_path / "art" / "images", elsewhere)
    with pytest.raises(ArtStoreError, match="link"):
        ArtStore(tmp_path / "art").put(_png(b"x"), Sniff(), source="steamgriddb")
    assert list(elsewhere.iterdir()) == []


@pytest.mark.parametrize("name", ["index.json", "art.json"])
def test_a_json_file_that_is_a_link_is_refused_constructed(
    store: ArtStore, tmp_path: Path, name: str
) -> None:
    store.set_level("off")
    target = tmp_path / "planted.json"
    target.write_bytes(b'{"format": 1}')
    (store.root / name).unlink(missing_ok=True)
    _symlink(store.root / name, target)
    with pytest.raises(ArtStoreError, match="link"):
        store.index() if name == "index.json" else store.art()
    with pytest.raises(ArtStoreError, match="link"):
        store.put(_png(b"x"), Sniff(), source="steamgriddb") if name == "index.json" else (
            store.set_level("full")
        )
    assert target.read_bytes() == b'{"format": 1}'


def test_an_image_file_that_is_a_link_is_refused_constructed(
    store: ArtStore, tmp_path: Path
) -> None:
    data = _png(b"x")
    store.put(data, Sniff(), source="steamgriddb")
    image = store.images_dir / f"{_sha(data)}.png"
    planted = tmp_path / "secret.png"
    planted.write_bytes(data)
    image.unlink()
    _symlink(image, planted)
    with pytest.raises(ArtStoreError, match="link"):
        store.read_image(_sha(data))
    with pytest.raises(ArtStoreError, match="link"):
        store.put(data, Sniff(), source="steamgriddb")


def test_a_folder_in_place_of_a_file_is_refused_constructed(store: ArtStore) -> None:
    (store.root / "art.json").mkdir(parents=True)
    with pytest.raises(ArtStoreError, match="not a regular file"):
        store.art()


# ─── the cap ─────────────────────────────────────────────────────────────


def _three(store: ArtStore) -> list[str]:
    return [
        store.put(_png(t, 100), Sniff(), source="steamgriddb").entry.sha256
        for t in (b"a", b"b", b"c")
    ]


def test_the_default_cap_is_200_mb() -> None:
    assert artstore.CACHE_CAP_BYTES == 200_000_000
    assert ArtStore(Path("unused"))._cap == artstore.CACHE_CAP_BYTES


def test_eviction_takes_the_oldest_first(tmp_path: Path) -> None:
    store = ArtStore(tmp_path / "art", cap_bytes=250)
    a = store.put(_png(b"a", 100), Sniff(), source="steamgriddb").entry.sha256
    b = store.put(_png(b"b", 100), Sniff(), source="steamgriddb").entry.sha256
    third = store.put(_png(b"c", 100), Sniff(), source="steamgriddb")
    assert third.evicted == [a]
    assert [e.sha256 for e in store.index().images] == [b, third.entry.sha256]
    assert not (store.images_dir / f"{a}.png").exists()
    assert sorted(p.name for p in store.images_dir.iterdir()) == sorted(
        f"{s}.png" for s in (b, third.entry.sha256)
    )
    assert store.total_bytes() == 200


def test_eviction_never_takes_a_pinned_image(tmp_path: Path) -> None:
    store = ArtStore(tmp_path / "art", cap_bytes=250)
    a = store.put(_png(b"a", 100), Sniff(), source="steamgriddb").entry.sha256
    store.pin("faction:alliance", "background", a)
    b = store.put(_png(b"b", 100), Sniff(), source="steamgriddb").entry.sha256
    third = store.put(_png(b"c", 100), Sniff(), source="steamgriddb")
    assert third.evicted == [b]
    assert {e.sha256 for e in store.index().images} == {a, third.entry.sha256}
    assert (store.images_dir / f"{a}.png").exists()


def test_pinned_images_past_the_cap_stay_and_unpinned_go(tmp_path: Path) -> None:
    store = ArtStore(tmp_path / "art", cap_bytes=250)
    a = store.put(_png(b"a", 100), Sniff(), source="steamgriddb").entry.sha256
    store.pin("character:x", "hero", a)
    b = store.put(_png(b"b", 100), Sniff(), source="steamgriddb").entry.sha256
    store.pin("character:x", "logo", b)
    c = store.put(_png(b"c", 100), Sniff(), source="steamgriddb")
    assert c.evicted == [c.entry.sha256] and not c.added
    assert {e.sha256 for e in store.index().images} == {a, b}
    assert store.total_bytes() == 200  # the pinned images fill the cap; the new one went
    small = ArtStore(store.root, cap_bytes=150)
    assert small.evict() == []  # over the cap, and every byte pinned
    small.unpin("character:x", "hero")
    assert small.evict() == [a]
    assert [e.sha256 for e in store.index().images] == [b]


def test_unpin_without_a_slot_drops_every_pin_of_the_scope(store: ArtStore) -> None:
    sha = store.put(_png(b"a"), Sniff(), source="steamgriddb").entry.sha256
    store.pin("character:x", "hero", sha)
    store.pin("character:x", "logo", sha)
    store.pin("faction:horde", "crest", sha)
    assert [(p.scope, p.slot) for p in store.unpin("character:x").pins] == [
        ("faction:horde", "crest")
    ]


def test_a_pin_replaces_that_slot_and_needs_a_stored_image(store: ArtStore) -> None:
    a = store.put(_png(b"a"), Sniff(), source="steamgriddb").entry.sha256
    b = store.put(_png(b"b"), Sniff(), source="steamgriddb").entry.sha256
    store.pin("character:x", "hero", a)
    art = store.pin("character:x", "hero", b)
    assert [p.sha256 for p in art.pins] == [b]
    with pytest.raises(ArtStoreError, match="not in the art store"):
        store.pin("character:x", "hero", "f" * 64)
    assert json.loads((store.root / "art.json").read_text("ascii"))["pins"] == [
        {"scope": "character:x", "slot": "hero", "sha256": b}
    ]


def test_the_art_level_is_kept(store: ArtStore) -> None:
    for level in ("off", "install", "full"):
        store.set_level(level)  # type: ignore[arg-type]
        assert store.art().level == level
    with pytest.raises(ArtStoreError, match="not an art level"):
        store.set_level("loud")  # type: ignore[arg-type]


# ─── install art is never overwritten (L5) ───────────────────────────────


KEY = InstallKey(
    product="wow_classic_era",
    version="1.15.8.65000",
    file_id=136000,
    crop=artstore.Crop(x=0, y=0, width=64, height=64),
)


def test_install_art_is_keyed_and_found(store: ArtStore) -> None:
    data = _png(b"class")
    got = store.put_install(KEY, data, Sniff(), now=NOW)
    assert got.added and got.entry.source == "install" and got.entry.asset_id == "136000"
    assert store.install_entry(KEY) == got.entry
    assert store.install_entry(KEY.model_copy(update={"crop": None})) is None
    assert store.install_entry(KEY.model_copy(update={"version": "1.15.8.65001"})) is None


def test_a_second_decode_of_a_key_never_replaces_the_first(store: ArtStore) -> None:
    first = _png(b"first")
    store.put_install(KEY, first, Sniff(), now=NOW)
    index_before = (store.root / "index.json").read_bytes()
    second = store.put_install(KEY, _png(b"second"), Sniff())
    assert not second.added and second.entry.sha256 == _sha(first)
    assert (store.root / "index.json").read_bytes() == index_before
    assert [p.name for p in store.images_dir.iterdir()] == [f"{_sha(first)}.png"]
    assert (store.images_dir / f"{_sha(first)}.png").read_bytes() == first


def test_another_version_is_kept_beside_the_first(store: ArtStore) -> None:
    old = store.put_install(KEY, _png(b"old"), Sniff()).entry
    newer = KEY.model_copy(update={"version": "1.15.9.66000"})
    new = store.put_install(newer, _png(b"new"), Sniff()).entry
    assert store.install_entry(KEY) == old and store.install_entry(newer) == new


def test_a_good_image_file_is_never_replaced(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _png(b"x")
    store.put(data, Sniff(), source="steamgriddb")
    path = store.images_dir / f"{_sha(data)}.png"
    inode = path.stat().st_ino
    removed: list[Path] = []
    real = ArtStore._remove_file
    monkeypatch.setattr(
        ArtStore, "_remove_file", staticmethod(lambda p: (removed.append(p), real(p))[1])
    )
    store.put(data, Sniff(), source="steamgriddb")
    store.put_install(KEY, data, Sniff())
    assert path.stat().st_ino == inode and removed == []


def test_an_unlisted_cut_short_image_is_replaced_by_the_right_bytes_constructed(
    store: ArtStore,
) -> None:
    data = _png(b"x", 200)
    path = store.images_dir / f"{_sha(data)}.png"
    path.parent.mkdir(parents=True)
    path.write_bytes(data[:20])  # a crash left part of it, unlisted
    got = store.put(data, Sniff(), source="steamgriddb")
    assert got.added and path.read_bytes() == data
    assert store.read_image(_sha(data)) == (got.entry, data)
    assert not [p for p in path.parent.iterdir() if p.name.endswith(".tmp")]


def test_a_listed_cut_short_image_is_replaced_by_the_right_bytes_constructed(
    store: ArtStore,
) -> None:
    data = _png(b"x", 200)
    entry = store.put(data, Sniff(), source="steamgriddb").entry
    path = store.images_dir / entry.file_name
    path.unlink()
    path.write_bytes(data[:20])
    with pytest.raises(ArtStoreError, match="damaged"):
        store.read_image(entry.sha256)
    store.put(data, Sniff(), source="steamgriddb")
    assert store.read_image(entry.sha256) == (entry, data)


def test_a_damaged_image_with_another_hard_link_is_never_removed_constructed(
    store: ArtStore, tmp_path: Path
) -> None:
    data = _png(b"x")
    path = store.images_dir / f"{_sha(data)}.png"
    path.parent.mkdir(parents=True)
    outside = tmp_path / "keep-me.png"
    outside.write_bytes(b"the player's own file")
    path.hardlink_to(outside)
    with pytest.raises(ArtStoreError, match="another hard link"):
        store.put(data, Sniff(), source="steamgriddb")
    assert outside.read_bytes() == b"the player's own file" and path.exists()
    assert store.index().images == []


def test_a_damaged_image_is_reported_when_read_constructed(store: ArtStore) -> None:
    data = _png(b"x")
    store.put(data, Sniff(), source="steamgriddb")
    path = store.images_dir / f"{_sha(data)}.png"
    path.chmod(0o600)
    path.write_bytes(_png(b"y"))
    with pytest.raises(ArtStoreError, match="damaged"):
        store.read_image(_sha(data))


@pytest.mark.parametrize("field", [{"product": "../x"}, {"version": "1 2"}, {"file_id": -1}])
def test_an_install_key_is_bounded(field: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        InstallKey.model_validate({**KEY.model_dump(), **field})


# ─── review fixes (security review of 683b4e19) ──────────────────────────


def test_install_rows_per_image_and_in_all_are_bounded(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(artstore, "MAX_INSTALL_PER_IMAGE", 2)
    monkeypatch.setattr(artstore, "MAX_INSTALL", 3)
    same = _png(b"same texture every patch")
    keys = [KEY.model_copy(update={"version": f"1.15.{n}.1"}) for n in range(5)]
    for key in keys:
        store.put_install(key, same, Sniff())
    assert [a.key for a in store.index().install] == keys[-2:]
    others = [KEY.model_copy(update={"file_id": n}) for n in range(4)]
    for n, key in enumerate(others):
        store.put_install(key, _png(b"other %d" % n), Sniff())
    assert [a.key for a in store.index().install] == others[-3:]
    assert store.install_entry(keys[0]) is None  # forgotten, never repointed


def test_the_install_row_bound_holds_at_full_size() -> None:
    sha = "a" * 64
    rows = [
        artstore.InstallArt(key=KEY.model_copy(update={"file_id": n}), sha256=f"{n:064x}")
        for n in range(artstore.MAX_INSTALL)
    ]
    for n in range(artstore.MAX_INSTALL_PER_IMAGE + 3):
        row = artstore.InstallArt(key=KEY.model_copy(update={"version": f"9.{n}"}), sha256=sha)
        rows = artstore._with_install_row(rows, row)
        assert len(rows) <= artstore.MAX_INSTALL
    assert sum(a.sha256 == sha for a in rows) == artstore.MAX_INSTALL_PER_IMAGE
    artstore.IndexFile(install=rows)  # still valid


def test_a_file_past_a_bound_is_never_written_constructed(store: ArtStore) -> None:
    store.put(_png(b"one"), Sniff(), source="steamgriddb")
    before = (store.root / "index.json").read_bytes()
    row = artstore.InstallArt(key=KEY, sha256="b" * 64)
    too_many = store.index().model_copy(update={"install": [row] * (artstore.MAX_INSTALL + 1)})
    with pytest.raises(ArtStoreError, match="would not be valid"):
        store._write_json("index.json", too_many, artstore.MAX_INDEX_BYTES)
    assert (store.root / "index.json").read_bytes() == before
    store.index()  # still readable


def test_eviction_by_count_keeps_the_index_within_its_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(artstore, "MAX_IMAGES", 2)
    store = ArtStore(tmp_path / "art")
    shas = _three(store)
    assert [e.sha256 for e in store.index().images] == shas[1:]


def _worst_text(n: int) -> str:
    return "\U0001f600" * n  # each one encodes as a 12-byte surrogate pair


def test_a_full_index_at_every_maximum_fits_its_limit(tmp_path: Path) -> None:
    crop = artstore.Crop(x=1 << 16, y=1 << 16, width=1 << 16, height=1 << 16)
    key = InstallKey(product="P" * 32, version="9" * 48, file_id=(1 << 32) - 1, crop=crop)
    full = artstore.IndexFile(
        next_order=1 << 53,
        images=[
            artstore.ImageEntry(
                sha256=f"{n:064x}",
                kind="webp",
                width=4096,
                height=4096,
                bytes=artstore.MAX_IMAGE_BYTES,
                source="steamgriddb",
                author=_worst_text(100),
                asset_id="A" * 32,
                added_at="2026-11-30T12:00:00Z",
                order=1 << 53,
            )
            for n in range(artstore.MAX_IMAGES)
        ],
        install=[artstore.InstallArt(key=key, sha256="f" * 64)] * artstore.MAX_INSTALL,
    )
    store = ArtStore(tmp_path / "art")
    store._write_json("index.json", full, artstore.MAX_INDEX_BYTES)
    size = (store.root / "index.json").stat().st_size
    assert size < artstore.MAX_INDEX_BYTES, size
    assert store.index() == full


def test_a_full_art_file_at_every_maximum_fits_its_limit(tmp_path: Path) -> None:
    full = artstore.ArtFile(
        level="install",
        pins=[
            artstore.Pin(scope=_worst_text(119) + str(n % 10), slot="class_icon", sha256="f" * 64)
            for n in range(artstore.MAX_PINS)
        ],
    )
    store = ArtStore(tmp_path / "art")
    store._write_json("art.json", full, artstore.MAX_ART_BYTES)
    assert (store.root / "art.json").stat().st_size < artstore.MAX_ART_BYTES
    assert store.art() == full


def _swap_after_check(
    monkeypatch: pytest.MonkeyPatch, target: Path, swap: Callable[[], None]
) -> None:
    real = ArtStore._checked
    calls = [0]

    def checked(path: Path, *, folder: bool) -> os.stat_result | None:
        result = real(path, folder=folder)
        if path == target and not folder:
            calls[0] += 1
            # read_image checks the file, then _read_file checks it again
            # just before its open: swap once, between that check and the open.
            if calls[0] == 2:
                swap()
        return result

    monkeypatch.setattr(ArtStore, "_checked", staticmethod(checked))


def test_a_file_swapped_between_check_and_open_is_refused_constructed(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _png(b"x")
    store.put(data, Sniff(), source="steamgriddb")
    image = store.images_dir / f"{_sha(data)}.png"
    keep = image.with_name("held")

    def swap() -> None:
        image.rename(keep)  # held open, so the new file cannot reuse its inode
        image.write_bytes(data)  # the same bytes, another file

    _swap_after_check(monkeypatch, image, swap)
    with pytest.raises(ArtStoreError, match="changed while it was opened"):
        store.read_image(_sha(data))


def test_an_images_folder_swapped_between_check_and_open_is_refused_constructed(
    store: ArtStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _png(b"x")
    store.put(data, Sniff(), source="steamgriddb")
    image = store.images_dir / f"{_sha(data)}.png"

    def swap() -> None:
        store.images_dir.rename(tmp_path / "moved")
        store.images_dir.mkdir()
        image.write_bytes(data)

    _swap_after_check(monkeypatch, image, swap)
    with pytest.raises(ArtStoreError, match="changed while it was opened"):
        store.read_image(_sha(data))


@pytest.mark.parametrize("direction", ["store-to-outside", "outside-to-store"])
def test_an_image_with_another_hard_link_is_not_served_constructed(
    store: ArtStore, tmp_path: Path, direction: str
) -> None:
    data = _png(b"x")
    store.put(data, Sniff(), source="steamgriddb")
    image = store.images_dir / f"{_sha(data)}.png"
    outside = tmp_path / "outside.png"
    if direction == "outside-to-store":
        outside.write_bytes(data)
        image.unlink()
        image.hardlink_to(outside)
    else:
        outside.hardlink_to(image)
    with pytest.raises(ArtStoreError, match="another hard link"):
        store.read_image(_sha(data))


@pytest.mark.skipif(os.name == "nt", reason="the test holds the lock with flock")
def test_a_change_waits_for_the_lock(store: ArtStore) -> None:
    import fcntl

    sha = store.put(_png(b"a"), Sniff(), source="steamgriddb").entry.sha256
    done = threading.Event()

    def pin() -> None:
        store.pin("s", "hero", sha)
        done.set()

    fd = os.open(store.root / ".lock", os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        worker = threading.Thread(target=pin)
        worker.start()
        assert not done.wait(0.5)  # held off while another holds the lock
        assert store.art().pins == []
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    worker.join(10)
    assert done.is_set()
    assert [p.scope for p in store.art().pins] == ["s"]


def test_changes_at_once_lose_nothing(store: ArtStore) -> None:
    sha = store.put(_png(b"a"), Sniff(), source="steamgriddb").entry.sha256

    def pins(prefix: str) -> None:
        for n in range(15):
            store.pin(f"{prefix}{n}", "hero", sha)

    workers = [threading.Thread(target=pins, args=(p,)) for p in "abc"]
    for w in workers:
        w.start()
    for w in workers:
        w.join(60)
    assert len(store.art().pins) == 45


def test_evict_sweeps_unlisted_files_and_stale_temporaries_constructed(store: ArtStore) -> None:
    data = _png(b"kept")
    store.put(data, Sniff(), source="steamgriddb")
    store.set_level("off")
    (store.images_dir / f"{'e' * 64}.png").write_bytes(_png(b"orphan"))
    (store.images_dir / f".{'e' * 64}.png.{'0' * 32}.tmp").write_bytes(b"partial")
    (store.root / f".index.json.{'1' * 32}.tmp").write_bytes(b"partial")
    (store.images_dir / "a-folder").mkdir()
    assert store.evict() == []
    assert sorted(p.name for p in store.images_dir.iterdir()) == sorted(
        ["a-folder", f"{_sha(data)}.png"]
    )
    assert sorted(p.name for p in store.root.iterdir()) == [
        ".lock",
        "art.json",
        "images",
        "index.json",
    ]
    assert store.read_image(_sha(data)) is not None


def test_a_volume_without_hard_links_publishes_exclusively_constructed(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_links(src: object, dst: object) -> None:
        raise OSError(errno.ENOTSUP, "Operation not supported")

    monkeypatch.setattr(artstore, "_WINDOWS", False)
    monkeypatch.setattr(artstore.os, "link", no_links)
    data = _png(b"exfat")
    got = store.put(data, Sniff(), source="steamgriddb")
    assert got.added
    assert store.read_image(_sha(data)) == (got.entry, data)
    assert not [p for p in store.images_dir.iterdir() if p.name.endswith(".tmp")]
    wrong = _png(b"other")
    (store.images_dir / f"{_sha(wrong)}.png").write_bytes(b"not these bytes")
    store.put(wrong, Sniff(), source="steamgriddb")
    assert (store.images_dir / f"{_sha(wrong)}.png").read_bytes() == wrong


def test_without_hard_links_a_listed_cut_short_image_is_published_whole_constructed(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _png(b"exfat", 200)
    entry = store.put(data, Sniff(), source="steamgriddb").entry
    path = store.images_dir / entry.file_name
    path.unlink()
    path.write_bytes(data[:20])  # what a crash during a direct write would leave

    seen: list[bytes] = []
    real_rename = Path.rename

    def rename(self: Path, target: Path) -> Path:
        assert not Path(target).exists()  # only ever onto an absent name
        seen.append(self.read_bytes())
        return real_rename(self, target)

    def no_links(src: object, dst: object) -> None:
        raise OSError(errno.ENOTSUP, "Operation not supported")

    monkeypatch.setattr(artstore, "_WINDOWS", False)
    monkeypatch.setattr(artstore.os, "link", no_links)
    monkeypatch.setattr(Path, "rename", rename)
    store.put(data, Sniff(), source="steamgriddb")
    assert seen == [data]  # the name took the whole image, from a temporary file
    assert store.read_image(entry.sha256) == (entry, data)
    assert not [p for p in store.images_dir.iterdir() if p.name.endswith(".tmp")]


def test_the_sweep_leaves_files_the_store_did_not_make_constructed(store: ArtStore) -> None:
    data = _png(b"kept")
    store.put(data, Sniff(), source="steamgriddb")
    foreign = [
        store.images_dir / "holiday.png",
        store.images_dir / ".notes.tmp",
        store.images_dir / f"{'e' * 64}.gif",
        store.images_dir / f"{'E' * 64}.png",
        store.root / ".notes.tmp",
        store.root / "readme.txt",
        store.root / f".index.json.{'z' * 32}.tmp",
    ]
    for path in foreign:
        path.write_bytes(b"the player's")
    ours = [
        store.images_dir / f"{'e' * 64}.webp",
        store.images_dir / f".{'e' * 64}.jpg.{'0' * 32}.tmp",
        store.root / f".art.json.{'a' * 32}.tmp",
    ]
    for path in ours:
        path.write_bytes(b"left over")
    store.put(_png(b"second"), Sniff(), source="steamgriddb")
    store.evict()
    assert all(p.read_bytes() == b"the player's" for p in foreign)
    assert not any(p.exists() for p in ours)


@pytest.mark.skipif(os.name == "nt", reason="the descriptor sweep is POSIX")
def test_the_sweep_refuses_a_folder_swapped_after_its_check_constructed(
    store: ArtStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.put(_png(b"kept"), Sniff(), source="steamgriddb")
    decoy = tmp_path / "decoy"
    decoy.mkdir()
    planted = decoy / f"{'e' * 64}.png"
    planted.write_bytes(b"not the store's")
    real = ArtStore._checked

    def checked(path: Path, *, folder: bool) -> os.stat_result | None:
        result = real(path, folder=folder)
        if path == store.images_dir and folder:
            return os.lstat(decoy)  # the folder checked is not the one opened
        return result

    monkeypatch.setattr(ArtStore, "_checked", staticmethod(checked))
    with pytest.raises(ArtStoreError, match="changed while it was opened"):
        store._sweep_folder(store.images_dir, lambda name: True)
    assert planted.exists()
    assert len(list(store.images_dir.iterdir())) == 1


# ─── review fixes (code review of 683b4e19) ──────────────────────────────


def test_a_lost_install_file_is_put_back_from_the_same_bytes(store: ArtStore) -> None:
    data = _png(b"class")
    entry = store.put_install(KEY, data, Sniff()).entry
    index_before = (store.root / "index.json").read_bytes()
    (store.images_dir / entry.file_name).unlink()
    again = store.put_install(KEY, data, Sniff())
    assert not again.added and again.entry == entry
    assert store.read_image(entry.sha256) == (entry, data)
    assert (store.root / "index.json").read_bytes() == index_before


def test_a_lost_install_file_is_never_replaced_by_other_bytes(store: ArtStore) -> None:
    entry = store.put_install(KEY, _png(b"first"), Sniff()).entry
    (store.images_dir / entry.file_name).unlink()
    other = _png(b"second decode")
    got = store.put_install(KEY, other, Sniff())
    assert not got.added and got.entry == entry  # the key still names the first (L5)
    assert list(store.images_dir.iterdir()) == []
    assert store.read_image(entry.sha256) is None


def test_every_put_sweeps_what_the_index_does_not_list_constructed(store: ArtStore) -> None:
    store.put(_png(b"first"), Sniff(), source="steamgriddb")
    orphan = store.images_dir / f"{'d' * 64}.png"
    orphan.write_bytes(_png(b"left by a put that lost its index write"))
    stale = store.root / f".art.json.{'2' * 32}.tmp"
    stale.write_bytes(b"partial")
    second = store.put(_png(b"second"), Sniff(), source="steamgriddb").entry
    assert not orphan.exists() and not stale.exists()
    listed = {e.file_name for e in store.index().images}
    assert {p.name for p in store.images_dir.iterdir()} == listed
    assert second.file_name in listed


def test_a_put_made_inside_another_is_kept_by_both(
    store: ArtStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    inner = ArtStore(store.root)
    real = ArtStore._finish
    calls: list[str] = []

    def finish(self: ArtStore, *args: object) -> artstore.Stored:
        if self is store and not calls:
            calls.append("inner")
            inner.put_install(KEY, _png(b"inner"), Sniff())
        return real(self, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(ArtStore, "_finish", finish)
    outer = store.put(_png(b"outer"), Sniff(), source="steamgriddb").entry
    monkeypatch.undo()
    index = store.index()
    assert [e.order for e in index.images] == [0, 1]
    assert {e.sha256 for e in index.images} == {outer.sha256, _sha(_png(b"inner"))}
    assert store.install_entry(KEY) is not None
    assert {p.name for p in store.images_dir.iterdir()} == {e.file_name for e in index.images}


def test_a_pinned_thumbnail_keeps_its_full_size_from_the_cap(tmp_path: Path) -> None:
    """M24-04: a large slot shows a pinned thumbnail's full size, which the
    pin's fill downloaded; the cap keeps it with the pin, and only that one:
    another asset's full size, an install image and an unpinned
    thumbnail's full size still go."""
    store = ArtStore(tmp_path / "art", cap_bytes=350)
    thumb = store.put(
        _png(b"t", 100), Sniff(), source="steamgriddb", asset_id="hero-7", thumb=True
    ).entry.sha256
    store.pin("character:x", "background", thumb)
    full = store.put(_png(b"f", 100), Sniff(), source="steamgriddb", asset_id="hero-7").entry
    other = store.put(_png(b"o", 100), Sniff(), source="steamgriddb", asset_id="hero-8").entry
    new = store.put(_png(b"n", 100), Sniff(), source="steamgriddb", asset_id="hero-9")
    assert new.evicted == [other.sha256]
    assert {e.sha256 for e in store.index().images} == {thumb, full.sha256, new.entry.sha256}
    assert (store.images_dir / full.file_name).exists()
    store.unpin("character:x")
    assert ArtStore(store.root, cap_bytes=150).evict() == [thumb, full.sha256]
