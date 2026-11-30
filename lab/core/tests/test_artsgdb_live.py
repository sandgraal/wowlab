"""The owner's check of the SteamGridDB client against the real API (M23-06).

Never run in CI or by an agent (ADR-0012): it asks SteamGridDB with the
owner's own key. Keep the key first, then run it by hand:

    uv run wowlab art key set
    uv run pytest -m live lab/core/tests/test_artsgdb_live.py -q -s

It checks that the live API still answers as the recorded replies of
`test_artsgdb.py` (`fixtures/steamgriddb/`, 2026-11-30) did:
- that a search for World of Warcraft finds game 33707 (ADR-0041's
  context), and what a search for Forever finds (on 2026-11-30 the same
  games as the World of Warcraft search: Forever has no game of its own
  there; the names found are printed, so a new one would show);
- that each list (heroes, grids, logos, icons) answers with the filters and
  types `artsgdb.list_url` asks for, and that its items pass the reply
  reader: every address on the CDN, every type PNG, JPEG or WebP;
- that real SteamGridDB images, full size and thumbnails, pass the sniffer
  (ADR-0041 (5)), within the 6 MiB cap and the deadline.

The key is never printed. The lists and images go to a folder in
`tmp_path`; nothing is kept in wowlab's own data folder. The recorded
replies `test_artsgdb.py` reads (`fixtures/steamgriddb/`, scrubbed of each
author's Steam id and avatar) were made with this key on 2026-11-30 (M23-16).

Each list's raw item count is compared with the count the reader kept, so
a whole list dropped by the reader fails here, not only an empty one. The
list's `total` is printed beside them: SteamGridDB answers 50 items a page
and wowlab reads the first page only (heroes 61 and grids 210 on
2026-11-30).
"""

from __future__ import annotations

import json
from pathlib import Path

import platformdirs
import pytest

from wowlab_core import art, artsgdb, artstore, imagesniff

WORLD_OF_WARCRAFT = 33707


@pytest.mark.live
def test_live_steamgriddb_lists_and_images_pass_the_readers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = artsgdb.read_key()
    if key is None:
        pytest.skip("no SteamGridDB key is kept: run `wowlab art key set` first")
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: tmp_path / "wowlab")
    budget = artsgdb.Budget()
    client = artsgdb.SgdbClient(key, cache=artsgdb.SgdbCache(tmp_path / "sgdb"), budget=budget)

    game = client.game()
    assert game is not None
    print(f"search {artsgdb.SEARCH_TERM!r}: {game.id} {game.name!r}")
    assert game.id == WORLD_OF_WARCRAFT

    kinds: tuple[art.AssetType, ...] = ("hero", "grid", "logo", "icon")
    listed = {kind: client.assets(game.id, kind) for kind in kinds}
    # The raw answers, on a budget of their own: every item the reader
    # dropped is counted, so a dropped one shows up here.
    raw_client = artsgdb.SgdbClient(key, cache=artsgdb.SgdbCache(tmp_path / "raw"))
    for kind, assets in listed.items():
        reply = json.loads(raw_client._api(artsgdb.list_url(game.id, kind)))
        raw = reply["data"]
        print(
            f"{kind}: {len(raw)} in the answer of {reply.get('total')} listed, "
            f"{len(assets)} kept, "
            f"types {sorted({a.mime for a in assets})}"
        )
        assert assets, kind
        assert len(assets) == len(raw), f"{kind}: the reader dropped {len(raw) - len(assets)}"
        for a in assets:
            assert artsgdb.check_image_url(a.url) == a.url
            assert a.thumb is None or artsgdb.check_image_url(a.thumb) == a.thumb

    store = artstore.ArtStore(tmp_path / "art")
    for kind, small in (("hero", False), ("hero", True), ("logo", False), ("icon", True)):
        asset = max(listed[kind], key=lambda a: a.score)  # type: ignore[index]
        data, sniffed, thumb = client.download(asset, small=small)
        assert thumb == bool(small and asset.thumb)
        print(
            f"{kind} {asset.id} {'thumb' if small else 'full'}: {sniffed.kind} "
            f"{sniffed.width}x{sniffed.height}, {len(data)} bytes"
        )
        assert isinstance(imagesniff.sniff(data), imagesniff.Sniffed)
        assert len(data) <= artsgdb.MAX_IMAGE_BYTES
        store.put(data, sniffed, source="steamgriddb", asset_id=asset.store_id, thumb=thumb)
    assert budget.used <= artsgdb.MAX_REQUESTS
    print(f"requests made: {budget.used} of {artsgdb.MAX_REQUESTS}")

    # Forever had no game of its own on 2026-11-30 (the recordings); print
    # what the search finds, so one added since would show.
    other = artsgdb.SgdbClient(key, cache=artsgdb.SgdbCache(tmp_path / "sgdb2"))
    hits = artsgdb.parse_search(other._api(artsgdb.search_url("World of Warcraft Forever")))
    print("search 'World of Warcraft Forever':", [(h.id, h.name) for h in hits[:10]])
