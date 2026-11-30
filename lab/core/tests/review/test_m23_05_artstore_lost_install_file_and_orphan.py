# Probe from review of m23/05-artstore; reproduces install art whose file is lost never being restored, and a concurrent put leaving an unindexed image the cap never sees
"""Constructed (L8: boundary inputs, labelled; no install, no real image).

1. `ArtStore.put` restores an indexed image whose file is gone (the
   `_publish` call on the `kept` branch of `_put`). `put_install` returns
   early for a key already indexed, before `_put`, so the same loss on
   install art is permanent: `install_entry` names an image, `read_image`
   answers None, and a fresh decode handed to `put_install` writes nothing.
   Positive control: the same loss through `put` is repaired.

2. Two puts that overlap (the UI server is a `ThreadingHTTPServer`, and
   ADR-0041 (2) runs a fill when art is shown) each read the index, publish
   their file, and rename their own index over the other's. The image of
   the put that loses the rename stays in `images/` but not in
   `index.json`, so `_evicted` never counts or removes it: ADR-0041 (4)'s
   200 MB cap does not bound the folder. Positive control: the same two
   puts one after the other leave every file indexed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pytest

from wowlab_core.artstore import ArtStore, InstallKey


@dataclass(frozen=True)
class _Sniffed:
    kind: str
    width: int = 1
    height: int = 1


def _png(n: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + bytes([n]) * 100


_KEY = InstallKey(product="wowtest", version="1.2.3.4", file_id=5)


def test_constructed_put_restores_a_lost_file(tmp_path: Path) -> None:
    store = ArtStore(tmp_path / "art")
    entry = store.put(_png(1), _Sniffed("png"), source="steamgriddb").entry  # type: ignore[arg-type]
    (store.images_dir / entry.file_name).unlink()
    store.put(_png(1), _Sniffed("png"), source="steamgriddb")  # type: ignore[arg-type]
    assert store.read_image(entry.sha256) is not None


def test_constructed_put_install_restores_a_lost_file(tmp_path: Path) -> None:
    store = ArtStore(tmp_path / "art")
    entry = store.put_install(_KEY, _png(1), _Sniffed("png")).entry  # type: ignore[arg-type]
    (store.images_dir / entry.file_name).unlink()
    store.put_install(_KEY, _png(1), _Sniffed("png"))  # type: ignore[arg-type]
    assert store.install_entry(_KEY) is not None
    assert store.read_image(entry.sha256) is not None


def _files_and_indexed(root: Path) -> tuple[int, int]:
    store = ArtStore(root)
    return len(list(store.images_dir.iterdir())), len(store.index().images)


def test_constructed_sequential_puts_index_every_file(tmp_path: Path) -> None:
    a, b = ArtStore(tmp_path / "art"), ArtStore(tmp_path / "art")
    a.put(_png(1), _Sniffed("png"), source="steamgriddb")  # type: ignore[arg-type]
    b.put(_png(2), _Sniffed("png"), source="steamgriddb")  # type: ignore[arg-type]
    assert _files_and_indexed(tmp_path / "art") == (2, 2)


def test_constructed_overlapping_puts_index_every_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = ArtStore(tmp_path / "art"), ArtStore(tmp_path / "art")
    original = ArtStore._finish

    def finish(self: ArtStore, *args: object) -> object:
        if self is a:  # b's whole put lands between a's index read and a's index write
            b.put(_png(2), _Sniffed("png"), source="steamgriddb")  # type: ignore[arg-type]
        return original(self, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(ArtStore, "_finish", finish)
    a.put(_png(1), _Sniffed("png"), source="steamgriddb")  # type: ignore[arg-type]
    monkeypatch.undo()
    files, indexed = _files_and_indexed(tmp_path / "art")
    assert files == indexed, f"{files - indexed} image file(s) outside the index and the cap"
