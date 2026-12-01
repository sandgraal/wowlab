"""`ArtStore.clear`: `wowlab art clear` empties the store (M23-08).

ADR-0041 says the store can be listed and cleared, and the store's damage
message tells the player to clear it. A clear keeps a pinned image, as the
cap never evicts one, unless the pins are dropped first. Every case runs in
`tmp_path` with the user data directory redirected there, on the
`constructed` images of `test_artstore.py`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_artstore import NOW, Sniff, _png, _sha, _symlink, store

from wowlab_core import artstore
from wowlab_core.artstore import ArtStore, ArtStoreError, InstallKey

__all__ = ["store"]  # the fixture, shared


def _fill(store: ArtStore) -> tuple[bytes, bytes, bytes]:
    a, b, c = _png(b"a"), _png(b"b", 200), _png(b"c", 300)
    store.put(a, Sniff(), source="steamgriddb", asset_id="hero-1", now=NOW)
    store.put(b, Sniff(), source="steamgriddb", asset_id="hero-2", now=NOW)
    store.put_install(InstallKey(product="p", version="1.2.3.4", file_id=7), c, Sniff(), now=NOW)
    return a, b, c


def test_an_empty_store_clears_to_nothing_and_creates_nothing(store: ArtStore) -> None:
    got = store.clear()
    assert got == artstore.Cleared(removed=[], kept=[], bytes_freed=0, pins_dropped=0)
    assert not store.root.exists()


def test_a_clear_removes_every_unpinned_image_and_keeps_the_pinned(store: ArtStore) -> None:
    a, b, c = _fill(store)
    store.pin("faction:horde", "hero", _sha(a))
    store.set_level("install")
    got = store.clear()
    assert set(got.removed) == {_sha(b), _sha(c)}
    assert got.kept == [_sha(a)]
    assert got.bytes_freed == len(b) + len(c)
    assert got.pins_dropped == 0
    assert [e.sha256 for e in store.index().images] == [_sha(a)]
    assert store.index().install == []
    assert sorted(p.name for p in store.images_dir.iterdir()) == [f"{_sha(a)}.png"]
    # The pins and the level stay.
    assert store.art().level == "install"
    assert [p.sha256 for p in store.art().pins] == [_sha(a)]


def test_a_pinned_install_image_keeps_its_key(store: ArtStore) -> None:
    _, _, c = _fill(store)
    store.pin("character:Realm/Name", "background", _sha(c))
    store.clear()
    assert [a.sha256 for a in store.index().install] == [_sha(c)]


def test_with_pins_every_pin_goes_and_then_every_image(store: ArtStore) -> None:
    a, b, _ = _fill(store)
    store.pin("faction:horde", "hero", _sha(a))
    store.pin("faction:alliance", "hero", _sha(b))
    store.set_level("off")
    got = store.clear(drop_pins=True)
    assert got.pins_dropped == 2 and got.kept == [] and len(got.removed) == 3
    assert store.art().pins == [] and store.art().level == "off"
    assert store.index().images == []
    assert list(store.images_dir.iterdir()) == []


def test_a_clear_keeps_the_order_counter(store: ArtStore) -> None:
    _fill(store)
    before = store.index().next_order
    store.clear()
    assert store.index().next_order == before
    added = store.put(_png(b"d"), Sniff(), source="steamgriddb", now=NOW)
    assert added.entry.order == before


def test_a_damaged_pinned_image_is_removed_and_its_pin_stays(store: ArtStore) -> None:
    a, _, _ = _fill(store)
    store.pin("faction:horde", "hero", _sha(a))
    (store.images_dir / f"{_sha(a)}.png").write_bytes(_png(b"damaged"))
    got = store.clear()
    assert _sha(a) in got.removed and got.kept == []
    assert store.index().images == []
    assert [p.sha256 for p in store.art().pins] == [_sha(a)]


def test_a_damaged_index_is_replaced_by_an_empty_one_constructed(store: ArtStore) -> None:
    _fill(store)
    (store.root / "index.json").write_text('{"format": 1, "images": "nonsense"}', "ascii")
    with pytest.raises(ArtStoreError):
        store.index()
    got = store.clear()
    assert got.index_replaced
    assert store.index() == artstore.IndexFile()
    assert list(store.images_dir.iterdir()) == []  # swept: no entry lists them


def test_damaged_pins_are_reported_unless_dropped_constructed(store: ArtStore) -> None:
    _fill(store)
    (store.root / "art.json").write_text("not json", "ascii")
    with pytest.raises(ArtStoreError):
        store.clear()
    assert len(store.index().images) == 3  # nothing removed
    got = store.clear(drop_pins=True)
    assert got.art_replaced and got.pins_dropped == 0 and len(got.removed) == 3
    assert json.loads((store.root / "art.json").read_text("ascii"))["pins"] == []


def test_a_linked_index_is_refused_not_replaced_constructed(
    store: ArtStore, tmp_path: Path
) -> None:
    _fill(store)
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text("{}", "ascii")
    (store.root / "index.json").unlink()
    _symlink(store.root / "index.json", elsewhere)
    with pytest.raises(ArtStoreError, match="link"):
        store.clear()
    assert elsewhere.read_text("ascii") == "{}"


def test_a_clear_keeps_a_pinned_thumbnails_full_size(store: ArtStore) -> None:
    """M24-04: `art clear` keeps what the cap keeps, a pinned thumbnail's
    full size included; a full size of another asset is removed."""
    thumb, full, other = _png(b"t"), _png(b"f", 200), _png(b"o", 300)
    store.put(thumb, Sniff(), source="steamgriddb", asset_id="logo-3", thumb=True, now=NOW)
    store.put(full, Sniff(), source="steamgriddb", asset_id="logo-3", now=NOW)
    store.put(other, Sniff(), source="steamgriddb", asset_id="logo-4", now=NOW)
    store.pin("character:Realm/Name", "logo", _sha(thumb))
    got = store.clear()
    assert got.kept == sorted([_sha(thumb), _sha(full)])
    assert got.removed == [_sha(other)]
    assert {e.sha256 for e in store.index().images} == {_sha(thumb), _sha(full)}
