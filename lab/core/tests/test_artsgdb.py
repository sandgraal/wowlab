"""The SteamGridDB client (M23-06, ADR-0041 (2, 3, 5)).

No test touches the network (ADR-0012): every socket is refused and
recorded (`test_httpsget.no_network`), and the requests that do go out are
answered by `test_httpsget.Server`, a stand-in for the https handler's
`https_open`, so urllib's real opener, redirect handling and the shared
fetcher run around it.

The reply reader is graded on real API v2 replies, recorded on 2026-11-30
through wowlab's own client with the key the owner kept by `wowlab art
key set` (M23-16): the search for World of Warcraft (and for World of
Warcraft Forever, which answers the same), and the heroes, logos, grids
and icons of game 33707, under `fixtures/steamgriddb/`. Each author's
Steam id and avatar were replaced by `"scrubbed"` byte for byte; the
author names are kept. Their provenance rows are in the fixtures' README.

The fill and budget tests serve lists made of items shaped as a recorded
one (`_item`, `constructed`: its id, addresses and author are made up, so
each test can name what it serves), and the hostile and odd replies are
`constructed` too, labelled in their test ids. The images are
`constructed` PNGs (`test_artstore._png`) and constructed hostile bytes;
no SteamGridDB image is in the repository. `test_artsgdb_live.py` is the
owner's check against the live API.

The key in these tests is made up (`KEY`).
"""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import os
import pickle
import re
import stat
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import platformdirs
import pytest
from test_httpsget import Answer, Server, no_network, serve
from typer.testing import CliRunner

from wowlab_core import __version__, art, artsgdb, artstore, cli, httpsget, png

__all__ = ["no_network", "serve"]  # fixtures, shared

KEY = "not-a-real-key-" * 2  # made up (constructed); no SteamGridDB key looks so
GAME = 33707
NOW = datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC)
API = artsgdb.API_ROOT
CDN = f"https://{artsgdb.CDN_HOST}"

runner = CliRunner()


def _png(tag: bytes) -> bytes:
    """A constructed 2 x 1 PNG whose pixels come from ``tag``: a real PNG,
    which the sniffer passes, distinct per tag."""
    rgba = hashlib.sha256(tag).digest()[:8]
    return png.encode(2, 1, rgba)


# ─── fixtures ────────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def folders(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """wowlab's settings and data folders for this test only."""
    config = tmp_path / "userconfig" / "wowlab"
    data = tmp_path / "userdata" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_config_path", lambda *a, **k: config)
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: data)
    return config, data


@pytest.fixture(autouse=True)
def no_pause(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The budget's pause between requests is recorded, not slept."""
    slept: list[float] = []
    monkeypatch.setattr(artsgdb, "_sleep", slept.append)
    return slept


RECORDED = Path(__file__).resolve().parent / "fixtures" / "steamgriddb"
RECORDED_LISTS: dict[art.AssetType, str] = {
    "hero": "heroes-33707.2026-11-30.json",
    "logo": "logos-33707.2026-11-30.json",
    "grid": "grids-33707.2026-11-30.json",
    "icon": "icons-33707.2026-11-30.json",
}
RECORDED_SEARCH = "search-world-of-warcraft.2026-11-30.json"
RECORDED_FOREVER_SEARCH = "search-world-of-warcraft-forever.2026-11-30.json"


def _recorded(name: str) -> bytes:
    return (RECORDED / name).read_bytes()


def _recorded_item(kind: art.AssetType, asset_id: int) -> dict[str, Any]:
    reply = json.loads(_recorded(RECORDED_LISTS[kind]))
    item = next(i for i in reply["data"] if i["id"] == asset_id)
    assert isinstance(item, dict)
    return item


# A recorded hero (1920 x 620 PNG, style "alternate", no notes): the shape
# `_item` copies, every field SteamGridDB sent for it, in its order.
_SHAPE = _recorded_item("hero", 184624)


def _item(asset_id: int, kind: str = "hero", **over: Any) -> dict[str, Any]:
    """One list item, shaped as a recorded one (`_SHAPE`), with a made-up id,
    addresses and author (constructed), so a test can name what it serves."""
    item: dict[str, Any] = {
        **_SHAPE,
        "id": asset_id,
        "url": f"{CDN}/{kind}/{asset_id:032x}.png",
        "thumb": f"{CDN}/{kind}_thumb/{asset_id:032x}.jpg",
        "author": {"name": f"Maker{asset_id}", "steam64": "scrubbed", "avatar": "scrubbed"},
    }
    item.update(over)
    return item


def _reply(data: list[Any], **extra: Any) -> bytes:
    return json.dumps(
        {"success": True, "page": 0, "total": len(data), "limit": 50, "data": data, **extra}
    ).encode()


SEARCH = _recorded(RECORDED_SEARCH)


def _list_url(kind: art.AssetType) -> str:
    return artsgdb.list_url(GAME, kind)


def _routes(**lists: list[dict[str, Any]]) -> dict[str, Answer]:
    """The search, the lists named (each kind's, empty unless given) and a
    constructed PNG at every image address they name."""
    routes: dict[str, Answer] = {artsgdb.search_url(artsgdb.SEARCH_TERM): (200, {}, SEARCH)}
    for kind in ("hero", "grid", "logo", "icon"):
        items = lists.get(kind, [])
        routes[_list_url(kind)] = (200, {}, _reply(items))  # type: ignore[arg-type]
        for item in items:
            for field in ("url", "thumb"):
                if isinstance(item.get(field), str):
                    routes[item[field]] = (200, {}, _png(item[field].encode()))
    return routes


def _store() -> artstore.ArtStore:
    return artstore.ArtStore()


def _filler(**kw: Any) -> artsgdb.SgdbFiller:
    return artsgdb.SgdbFiller(
        _store(),
        key=lambda: artsgdb.ApiKey(KEY),
        client=lambda k: artsgdb.SgdbClient(k, now=lambda: NOW),
        **kw,
    )


def _pick(asset_type: art.AssetType, asset_id: int) -> art.Candidate:
    return art.Candidate(
        source="pick", state="missing", asset_type=asset_type, asset_id=asset_id, key="game:any"
    )


GAME_TOP = art.Candidate(source="game", state="missing")
FACTS = art.CharacterFacts(character="Realm/Char", faction="horde")


# ─── image addresses ─────────────────────────────────────────────────────────

GOOD_URLS = [
    f"{CDN}/hero/0123456789abcdef.png",
    f"{CDN}/hero_thumb/0123456789abcdef.jpg",
    f"{CDN}/file/sgdb-cdn/grid/0123456789abcdef.webp",
]

HOSTILE_URLS = [
    "http://cdn2.steamgriddb.com/hero/a.png",
    "https://cdn2.steamgriddb.com:443/hero/a.png",
    "https://cdn2.steamgriddb.com:8443/hero/a.png",
    "https://user@cdn2.steamgriddb.com/hero/a.png",
    "https://user:pw@cdn2.steamgriddb.com/hero/a.png",
    "https://cdn2.steamgriddb.com/hero/a.png?x=1",
    "https://cdn2.steamgriddb.com/hero/a.png?",
    "https://cdn2.steamgriddb.com/hero/a.png#top",
    "https://www.steamgriddb.com/hero/a.png",
    "https://cdn2.steamgriddb.com.evil.example/hero/a.png",
    "https://evil.example/cdn2.steamgriddb.com/hero/a.png",
    "https://evil.example@cdn2.steamgriddb.com/hero/a.png",
    "https://cdn2.steamgriddb.com@evil.example/hero/a.png",
    "https://CDN2.steamgriddb.com/hero/a.png",
    "https://cdn2.steamgriddb.com./hero/a.png",
    "HTTPS://cdn2.steamgriddb.com/hero/a.png",
    "https://cdn2.steamgriddb.com",
    "https://cdn2.steamgriddb.com/",
    "https://cdn2.steamgriddb.com/hero/../../etc/passwd",
    "https://cdn2.steamgriddb.com/hero/./a.png",
    "https://cdn2.steamgriddb.com//evil.example/a.png",
    "https://cdn2.steamgriddb.com/hero/%2e%2e/a.png",
    "https://cdn2.steamgriddb.com/hero\\a.png",
    "https://cdn2.steamgriddb.com/hero/a b.png",
    "https://cdn2.steamgriddb.com/hero/a.png\n",
    "https://cdn2.steamgriddb.com/hero/a.png\r\nX: y",
    "https://cdn2.steamgriddb.com\t/hero/a.png",
    "https://cdn2.steamgriddb.com/hero/\u0430.png",
    "https://cdn2.steamgriddb\u3002com/hero/a.png",
    "https://[::1]/hero/a.png",
    "https://127.0.0.1/hero/a.png",
    "file:///etc/passwd",
    "data:image/png;base64,AAAA",
    "javascript:alert(1)",
    "//cdn2.steamgriddb.com/hero/a.png",
    "/hero/a.png",
    "",
    "https://cdn2.steamgriddb.com/" + "a" * 600,
]


@pytest.mark.parametrize("url", GOOD_URLS)
def test_an_image_address_on_the_cdn_with_a_plain_path_passes(url: str) -> None:
    assert artsgdb.check_image_url(url) == url


@pytest.mark.parametrize("url", HOSTILE_URLS, ids=lambda u: f"constructed-{u[:60]!r}")
def test_a_hostile_image_address_is_refused(url: str, no_network: list[object]) -> None:
    with pytest.raises(httpsget.HttpsRefusedError):
        artsgdb.check_image_url(url)
    assert no_network == []


def test_a_non_text_address_is_refused() -> None:
    with pytest.raises(httpsget.HttpsRefusedError):
        artsgdb.check_image_url(cast(Any, None))


@pytest.mark.parametrize("url", HOSTILE_URLS[:20], ids=lambda u: f"constructed-{u[:60]!r}")
def test_a_list_item_with_a_hostile_address_is_dropped_and_its_thumb_too(url: str) -> None:
    body = _reply([_item(1, url=url), _item(2, thumb=url), _item(3)])
    got = artsgdb.parse_assets(body, "hero")
    assert [a.id for a in got] == [2, 3]
    assert got[0].thumb is None and got[1].thumb is not None


def test_the_download_checks_the_address_again(no_network: list[object]) -> None:
    """A kept list edited on disk cannot point the download elsewhere: the
    address is checked before anything is sent (constructed)."""
    asset = artsgdb.SgdbAsset.model_construct(
        asset_type="hero", id=1, url="https://evil.example/a.png", thumb=None, mime="image/png"
    )
    client = artsgdb.SgdbClient(artsgdb.ApiKey(KEY))
    with pytest.raises(httpsget.HttpsRefusedError):
        client.download(asset)
    assert no_network == [] and client.budget.used == 0


# ─── reading the replies ─────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", sorted(RECORDED_LISTS))
def test_a_recorded_list_is_read_whole(kind: art.AssetType) -> None:
    """Every item of a real reply is kept, in its order, with its id, score,
    style, size, type, addresses and author name as sent."""
    body = _recorded(RECORDED_LISTS[kind])
    raw = json.loads(body)
    assets = artsgdb.parse_assets(body, kind)
    assert raw["success"] is True and len(raw["data"]) > 0
    assert len(assets) == len(raw["data"])
    for asset, item in zip(assets, raw["data"], strict=True):
        assert asset.asset_type == kind
        assert (asset.id, asset.score, asset.style) == (item["id"], item["score"], item["style"])
        assert (asset.width, asset.height, asset.mime) == (
            item["width"],
            item["height"],
            item["mime"],
        )
        assert (asset.url, asset.thumb) == (item["url"], item["thumb"])
        assert asset.author == item["author"]["name"]
        assert asset.store_id == f"{kind}-{item['id']}"
        assert artsgdb.check_image_url(asset.url) == asset.url
        assert asset.mime in artsgdb._MIMES[kind]
        kept = asset.model_dump_json()
        assert "steam64" not in kept and "avatar" not in kept and "scrubbed" not in kept


def test_the_recorded_lists_hold_one_page() -> None:
    """SteamGridDB answers a list 50 items a page (`limit`), its `total`
    counting every page; these recordings are page 0, so they hold 50 of
    the 61 heroes and 50 of the 210 grids of 2026-11-30 (the pages after
    it: `test_artsgdb_browse`, M23-17)."""
    counts = {}
    for kind, name in RECORDED_LISTS.items():
        raw = json.loads(_recorded(name))
        assert (raw["page"], raw["limit"]) == (0, 50)
        counts[kind] = (len(raw["data"]), raw["total"])
    assert counts == {"hero": (50, 61), "logo": (33, 33), "grid": (50, 210), "icon": (25, 25)}


@pytest.mark.parametrize("name", [*sorted(RECORDED_LISTS.values()), RECORDED_SEARCH])
def test_the_recordings_carry_no_steam_id_or_avatar(name: str) -> None:
    """Each author's `steam64` and `avatar` were replaced by "scrubbed",
    byte for byte; no Steam id, avatar address or Steam host is left."""
    data = _recorded(name)
    assert re.search(rb"7656119\d{10}", data) is None
    assert re.search(rb"steamstatic|steamcommunity|steampowered", data, re.I) is None
    authors = data.count(b'"author":{')
    assert data.count(b'"steam64":"scrubbed"') == authors
    assert data.count(b'"avatar":"scrubbed"') == authors
    assert data.lower().count(b"steam64") == data.lower().count(b"avatar") == authors


def test_a_recorded_search_is_read() -> None:
    hits = artsgdb.parse_search(_recorded(RECORDED_SEARCH))
    assert len(hits) == 10
    assert (hits[0].id, hits[0].name) == (GAME, "World of Warcraft")
    assert all(h.name.startswith("World of Warcraft") for h in hits)
    assert (5246530, "World of Warcraft: Classic") in [(h.id, h.name) for h in hits]


def test_forever_has_no_game_of_its_own_at_steamgriddb() -> None:
    """On 2026-11-30 a search for "World of Warcraft Forever" answered byte
    for byte what a search for "World of Warcraft" did: no Forever game, so
    every client is looked up as World of Warcraft (`SEARCH_TERM`)."""
    assert _recorded(RECORDED_FOREVER_SEARCH) == _recorded(RECORDED_SEARCH)
    hits = artsgdb.parse_search(_recorded(RECORDED_FOREVER_SEARCH))
    assert not any("forever" in h.name.casefold() for h in hits)


def test_a_recorded_search_and_lists_fill_a_slot(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """The client on the recorded replies: the game found is 33707, every
    score is 0, so the game's top hero is the list's first (6271)."""
    routes: dict[str, Answer] = {artsgdb.search_url(artsgdb.SEARCH_TERM): (200, {}, SEARCH)}
    for kind, name in RECORDED_LISTS.items():
        routes[_list_url(kind)] = (200, {}, _recorded(name))
    first = _recorded_item("hero", 6271)
    routes[first["url"]] = (200, {}, _png(b"6271"))
    serve(routes)
    store = _store()
    filler = artsgdb.SgdbFiller(
        store,
        key=lambda: artsgdb.ApiKey(KEY),
        client=lambda k: artsgdb.SgdbClient(k, now=lambda: NOW),
    )
    outcome = filler.fill("hero", FACTS, [GAME_TOP])
    assert outcome.state == "filled", outcome.detail
    (entry,) = store.index().images
    assert (entry.asset_id, entry.author) == ("hero-6271", "Mirellanmal")


def test_every_packaged_pick_is_on_the_recorded_first_page() -> None:
    """Every packaged pick is on page 0, where a fill looks first (since
    M23-17 it reads the pages after it too, at a request each): every
    packaged pick's id is in its list's page-0 recording. This is the
    picks file's check (M25-30): a pick from a later page costs a fill a
    request a page, and one on page 5 or later is never looked for
    (`artsgdb.PICK_PAGES`), so it is refused here, with a message."""
    listed = {
        kind: {a.id for a in artsgdb.parse_assets(_recorded(name), kind)}
        for kind, name in RECORDED_LISTS.items()
    }
    picks = art.load_picks().pick
    assert picks
    for p in picks:
        assert p.asset_id in listed[p.asset_type], (
            f"{p.store_id} ({p.for_}, {p.slot}) is not on page 0 of the recorded"
            f" {p.asset_type} list: choose a pick from the first page, which a fill"
            f" reads first; a fill never looks past page {artsgdb.PICK_PAGES - 1}"
        )


def test_the_packaged_picks_resolve_and_none_is_gone(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """With the recorded lists kept, a Horde character's background, hero
    and logo take the Horde picks, and the game source reports none gone."""
    routes: dict[str, Answer] = {artsgdb.search_url(artsgdb.SEARCH_TERM): (200, {}, SEARCH)}
    for kind, name in RECORDED_LISTS.items():
        routes[_list_url(kind)] = (200, {}, _recorded(name))
    serve(routes)
    client = artsgdb.SgdbClient(artsgdb.ApiKey(KEY), now=lambda: NOW)
    game = client.game()
    assert game is not None and game.id == GAME
    for kind in RECORDED_LISTS:
        client.assets(game.id, kind)
    source = artsgdb.SgdbGameSource()
    assert source.gone() == frozenset()
    store = _store()
    want = {(p.slot, p.store_id) for p in art.load_picks().pick if p.for_ == "faction:horde"}
    got = art.resolve_all(
        FACTS,
        art=store.art(),
        index=store.index(),
        picks=art.load_picks(),
        install=art.NoInstallArt(),
        game=source,
        slots=("background", "hero", "logo"),
    )
    firsts = set()
    for s in got:
        pick = next(c for c in s.candidates if c.source == "pick")
        assert pick.key == "faction:horde"
        firsts.add((s.slot, f"{pick.asset_type}-{pick.asset_id}"))
    assert firsts == want


def test_a_constructed_author_is_read_by_its_cleaned_name_only() -> None:
    body = _reply(
        [
            _item(
                7,
                score=4,
                author={"name": "Some\x1b[31mone​", "steam64": "76561190000000042", "avatar": "x"},
            )
        ]
    )
    (asset,) = artsgdb.parse_assets(body, "hero")
    assert (asset.id, asset.score, asset.style, asset.mime) == (7, 4, "alternate", "image/png")
    assert (
        asset.url == f"{CDN}/hero/{7:032x}.png" and asset.thumb == f"{CDN}/hero_thumb/{7:032x}.jpg"
    )
    assert asset.author == "Some[31mone"
    kept = asset.model_dump_json()
    assert "76561190000000042" not in kept and "avatar" not in kept and "steam64" not in kept
    assert asset.store_id == "hero-7"


@pytest.mark.parametrize(
    "over",
    [
        {"nsfw": True},
        {"humor": True},
        {"epilepsy": True},
        {"nsfw": "false"},
        {"mime": "image/gif"},
        {"mime": "image/svg+xml"},
        {"mime": "image/vnd.microsoft.icon"},
        {"mime": None},
        {"id": "7"},
        {"id": True},
        {"id": 0},
        {"id": -3},
        {"id": 1 << 40},
        {"url": None},
    ],
    ids=lambda o: f"constructed-{o}",
)
def test_an_item_wowlab_does_not_take_is_dropped(over: dict[str, Any]) -> None:
    body = _reply([_item(7, **over), _item(8)])
    assert [a.id for a in artsgdb.parse_assets(body, "hero")] == [8]


def test_odd_but_harmless_fields_are_tolerated_constructed() -> None:
    body = _reply(
        [_item(7, score=None, style=None, width="big", author=None, tags=None), "x", None]
    )
    (asset,) = artsgdb.parse_assets(body, "logo")
    assert (asset.score, asset.style, asset.width, asset.author) == (0, None, None, None)
    assert asset.asset_type == "logo"


@pytest.mark.parametrize(
    "body",
    [
        b"<html>",
        b"\xff\xfe",
        b"[]",
        json.dumps({"success": False, "errors": ["Game not found"]}).encode(),
        json.dumps({"success": "true", "data": []}).encode(),
        json.dumps({"success": True, "data": {}}).encode(),
        json.dumps({"success": True}).encode(),
    ],
    ids=lambda b: f"constructed-{b[:30]!r}",
)
def test_a_reply_that_is_not_a_success_is_refused(body: bytes) -> None:
    with pytest.raises(artsgdb.SgdbReplyError):
        artsgdb.parse_assets(body, "hero")
    with pytest.raises(artsgdb.SgdbReplyError):
        artsgdb.parse_search(body)


def test_search_items_that_are_not_games_are_left_out_constructed() -> None:
    body = _reply([{"id": GAME, "name": "World of Warcraft"}, {"id": "x", "name": "y"}, {"id": 5}])
    assert [(h.id, h.name) for h in artsgdb.parse_search(body)] == [(GAME, "World of Warcraft")]


def test_the_addresses_asked() -> None:
    assert (
        artsgdb.search_url("World of Warcraft")
        == f"{API}/search/autocomplete/World%20of%20Warcraft"
    )
    assert artsgdb.search_url("a/b?c") == f"{API}/search/autocomplete/a%2Fb%3Fc"
    for kind, path in (("hero", "heroes"), ("grid", "grids"), ("logo", "logos"), ("icon", "icons")):
        url = artsgdb.list_url(GAME, kind)  # type: ignore[arg-type]
        parts = urllib.parse.urlsplit(url)
        assert parts.path == f"/api/v2/{path}/game/{GAME}"
        query = dict(urllib.parse.parse_qsl(parts.query))
        assert query["types"] == "static"
        assert query["nsfw"] == query["humor"] == query["epilepsy"] == "false"
        assert set(query["mimes"].split(",")) <= {"image/png", "image/jpeg", "image/webp"}


# ─── the key ─────────────────────────────────────────────────────────────────


def test_the_key_hides_itself_and_cannot_be_copied() -> None:
    key = artsgdb.ApiKey(KEY)
    assert KEY not in repr(key) and KEY not in str(key) and KEY not in f"{key}"
    with pytest.raises(TypeError):
        pickle.dumps(key)
    import copy

    with pytest.raises(TypeError):
        copy.copy(key)
    header = key.header()
    assert header.host == artsgdb.API_HOST and KEY not in repr(header)


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "short",
        "has space in it 0123456",
        "a" * 129,
        "line\nbreak0123456789",
        '"quoted"0123456789',
    ],
)
def test_a_key_that_is_not_one_is_refused_and_not_quoted(bad: str) -> None:
    with pytest.raises(artsgdb.SgdbKeyError) as caught:
        artsgdb.ApiKey(bad)
    assert not bad or bad not in str(caught.value)


@pytest.mark.skipif(os.name != "posix", reason="file modes are POSIX")
def test_the_key_is_kept_0600_in_a_0700_folder(folders: tuple[Path, Path]) -> None:
    path = artsgdb.save_key(artsgdb.ApiKey(KEY))
    assert path == folders[0] / "steamgriddb-key" / "key.json"  # its own folder (M24-05)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert json.loads(path.read_text()) == {"api_key": KEY}
    assert not [p for p in path.parent.iterdir() if p.name != "key.json"]
    assert artsgdb.read_key() is not None and artsgdb.read_key().value() == KEY  # type: ignore[union-attr]
    assert artsgdb.has_key()
    # Kept again: replaced, still 0600.
    artsgdb.save_key(artsgdb.ApiKey("f" * 32))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert artsgdb.read_key().value() == "f" * 32  # type: ignore[union-attr]


@pytest.mark.skipif(os.name != "posix", reason="file modes are POSIX")
def test_a_key_others_can_read_is_not_used_and_not_quoted() -> None:
    path = artsgdb.save_key(artsgdb.ApiKey(KEY))
    path.chmod(0o644)
    with pytest.raises(artsgdb.SgdbKeyError) as caught:
        artsgdb.read_key()
    assert KEY not in str(caught.value) and "readable by you only" in str(caught.value)


def test_a_damaged_key_file_is_refused_without_quoting_it() -> None:
    path = artsgdb.save_key(artsgdb.ApiKey(KEY))
    path.write_text('{"api_key": "has a space 0123456789"}')
    if os.name == "posix":
        path.chmod(0o600)
    with pytest.raises(artsgdb.SgdbKeyError) as caught:
        artsgdb.read_key()
    assert "has a space" not in str(caught.value)


def test_no_key_and_remove(folders: tuple[Path, Path]) -> None:
    assert artsgdb.read_key() is None and not artsgdb.has_key()
    assert artsgdb.remove_key() is False
    artsgdb.save_key(artsgdb.ApiKey(KEY))
    assert artsgdb.remove_key() is True
    assert artsgdb.read_key() is None and artsgdb.remove_key() is False


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_a_key_file_that_is_a_link_is_neither_read_nor_replaced(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text(json.dumps({"api_key": KEY}))
    folder = artsgdb.config_dir()
    folder.mkdir(parents=True)
    artsgdb.key_path().symlink_to(elsewhere)
    with pytest.raises(artsgdb.SgdbError):
        artsgdb.read_key()
    with pytest.raises(artsgdb.SgdbError):
        artsgdb.save_key(artsgdb.ApiKey("f" * 32))
    with pytest.raises(artsgdb.SgdbError):
        artsgdb.remove_key()
    assert json.loads(elsewhere.read_text()) == {"api_key": KEY}


def test_the_key_is_never_kept_in_an_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install = tmp_path / "Games" / "World of Warcraft"
    install.mkdir(parents=True)
    (install / ".build.info").write_text("constructed")
    monkeypatch.setattr(platformdirs, "user_config_path", lambda *a, **k: install / "wowlab")
    with pytest.raises(artsgdb.SgdbError):
        artsgdb.save_key(artsgdb.ApiKey(KEY))
    assert not (install / "wowlab").exists()


# ─── the budget ──────────────────────────────────────────────────────────────


class Clock:
    def __init__(self) -> None:
        self.now = 100.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(round(seconds, 6))
        self.now += seconds


def test_the_budget_allows_twelve_requests_a_second_apart() -> None:
    clock = Clock()
    budget = artsgdb.Budget(clock=clock, sleep=clock.sleep)
    starts = []
    for _ in range(artsgdb.MAX_REQUESTS):
        with budget.request():
            starts.append(clock.now)
            clock.now += 0.25  # the request takes a quarter second
    assert budget.used == 12 == artsgdb.MAX_REQUESTS
    assert all(b - a >= 1.0 for a, b in itertools.pairwise(starts))
    assert clock.slept == [0.75] * 11
    with pytest.raises(artsgdb.BudgetSpentError), budget.request():
        pytest.fail("a thirteenth request was allowed")
    assert budget.used == 12


def test_a_slow_request_needs_no_pause() -> None:
    clock = Clock()
    budget = artsgdb.Budget(clock=clock, sleep=clock.sleep)
    with budget.request():
        clock.now += 3
    with budget.request():
        pass
    assert clock.slept == []


def test_the_budget_lets_one_request_through_at_a_time() -> None:
    budget = artsgdb.Budget(limit=4, interval=0.0)
    inside: list[int] = []
    most = [0]

    def ask() -> None:
        with budget.request():
            inside.append(1)
            most[0] = max(most[0], len(inside))
            time.sleep(0.02)
            inside.pop()

    threads = [threading.Thread(target=ask) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert most[0] == 1 and budget.used == 4


def test_a_fill_spends_at_most_twelve_requests(
    serve: Callable[[dict[str, Answer]], Server], no_pause: list[float]
) -> None:
    """Every wanted picture is gone from its list, so each slot asks again
    (constructed): the fill stops at twelve, a second apart."""
    routes = _routes()
    server = serve(routes)
    clock = Clock()
    budget = artsgdb.Budget(clock=clock, sleep=clock.sleep)
    filler = artsgdb.SgdbFiller(
        _store(),
        key=lambda: artsgdb.ApiKey(KEY),
        client=lambda k: artsgdb.SgdbClient(
            k, budget=budget, now=lambda: NOW, cache=_ForgetfulCache()
        ),
    )
    outcomes = [filler.fill("hero", FACTS, [_pick("hero", n)]) for n in range(1, 20)]
    assert len(server.seen) == 12 == budget.used
    assert outcomes[-1].state == "failed" and "at most 12 times" in (outcomes[-1].detail or "")
    assert clock.slept and all(s <= artsgdb.MIN_INTERVAL_S for s in clock.slept)


class _ForgetfulCache(artsgdb.SgdbCache):
    """A cache that keeps nothing, so every lookup asks (constructed)."""

    def game(self, term: str) -> artsgdb.GameHit | None:
        return None

    def keep_game(self, term: str, hit: artsgdb.GameHit) -> None:
        return None

    def assets(
        self, game_id: int, asset_type: art.AssetType, page: int = 0
    ) -> artsgdb.AssetList | None:
        return None

    def keep_assets(self, kept: artsgdb.AssetList) -> None:
        return None


# ─── the deadline and the size cap ───────────────────────────────────────────


class Trickle:
    """An answer that gives one byte per read, each read taking 2 s on the
    test's clock (constructed)."""

    status = 200

    def __init__(self, clock: Clock, size: int) -> None:
        self.clock = clock
        self.left = size
        self.reads = 0

    def read1(self, n: int) -> bytes:
        self.reads += 1
        self.clock.now += 2
        if not self.left:
            return b""
        self.left -= 1
        return b"x"

    def read(self, n: int) -> bytes:
        raise AssertionError("a deadline read goes a piece at a time")

    def __enter__(self) -> Trickle:
        return self

    def __exit__(self, *a: object) -> None:
        return None


class Opens:
    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.requests: list[Any] = []

    def open(self, req: Any, timeout: float = 0) -> Any:
        self.requests.append(req)
        return self.answer


def test_a_trickling_answer_is_cut_off_at_the_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock()
    monkeypatch.setattr(httpsget, "_monotonic", clock)
    answer = Trickle(clock, size=10_000)
    with pytest.raises(httpsget.HttpsUnavailableError) as caught:
        httpsget.fetch(
            f"{CDN}/hero/a.png",
            hosts={artsgdb.CDN_HOST},
            max_bytes=artsgdb.MAX_IMAGE_BYTES,
            deadline_s=30,
            opener=cast(Any, Opens(answer)),
        )
    assert "took longer" in str(caught.value)
    assert answer.reads == 16  # 15 reads fit in 30 s; the 16th is the last let start


def test_an_answer_within_the_deadline_is_read_whole(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = Clock()
    monkeypatch.setattr(httpsget, "_monotonic", clock)
    got = httpsget.fetch(
        f"{CDN}/hero/a.png",
        hosts={artsgdb.CDN_HOST},
        max_bytes=100,
        deadline_s=30,
        opener=cast(Any, Opens(Trickle(clock, size=5))),
    )
    assert got.body == b"xxxxx" and not got.too_large


def test_a_deadline_is_a_positive_number() -> None:
    for bad in (0, -1, float("nan")):
        with pytest.raises(ValueError):
            httpsget.fetch(f"{CDN}/a.png", hosts={artsgdb.CDN_HOST}, max_bytes=1, deadline_s=bad)


def test_an_image_download_has_the_deadline_and_the_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []
    real = httpsget.fetch

    def spy(url: str, **kw: Any) -> httpsget.Reply:
        seen.append({"url": url, **kw})
        return httpsget.Reply(200, _png(b"one"))

    monkeypatch.setattr(httpsget, "fetch", spy)
    client = artsgdb.SgdbClient(artsgdb.ApiKey(KEY))
    asset = artsgdb.parse_assets(_reply([_item(1)]), "hero")[0]
    client.download(asset)
    client.download(asset, small=True)
    assert [s["url"] for s in seen] == [asset.url, asset.thumb]
    for s in seen:
        assert s["hosts"] == {artsgdb.CDN_HOST}
        assert s["max_bytes"] == artsgdb.MAX_IMAGE_BYTES == 6 * 1024 * 1024
        assert s["deadline_s"] == artsgdb.DOWNLOAD_DEADLINE_S
        assert s.get("private") is None
    assert real is not spy


def test_an_image_over_six_mib_is_cut_by_the_fetcher_and_refused(
    serve: Callable[[dict[str, Answer]], Server], monkeypatch: pytest.MonkeyPatch
) -> None:
    sniffed: list[int] = []
    monkeypatch.setattr(artsgdb.imagesniff, "sniff", lambda data: sniffed.append(len(data)))
    asset = artsgdb.parse_assets(_reply([_item(1)]), "hero")[0]
    big = _png(b"big") + b"\0" * (6 * 1024 * 1024)
    serve({asset.url: (200, {}, big)})
    with pytest.raises(artsgdb.SgdbReplyError, match="6 MiB"):
        artsgdb.SgdbClient(artsgdb.ApiKey(KEY)).download(asset)
    assert sniffed == []


@pytest.mark.parametrize(
    "body",
    [
        b'<svg xmlns="http://www.w3.org/2000/svg"/>',
        b"GIF89a" + b"\0" * 20,
        b"<html><script>alert(1)</script>",
        b"",
    ],
    ids=lambda b: f"constructed-{b[:12]!r}",
)
def test_an_image_the_sniffer_refuses_is_not_stored(
    body: bytes, serve: Callable[[dict[str, Answer]], Server]
) -> None:
    routes = _routes(hero=[_item(5)])
    routes[_item(5)["url"]] = (200, {}, body)
    serve(routes)
    outcome = _filler().fill("hero", FACTS, [_pick("hero", 5)])
    assert outcome.state == "failed" and "refused" in (outcome.detail or "")
    assert _store().index().images == []


# ─── the key goes to the API only, and is never logged ──────────────────────


def _authorization(headers: dict[str, str]) -> str | None:
    return headers.get("authorization")


def test_a_fill_sends_the_key_to_the_api_only_and_logs_nothing(
    serve: Callable[[dict[str, Answer]], Server],
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    no_network: list[object],
) -> None:
    caplog.set_level(logging.DEBUG)
    server = serve(_routes(hero=[_item(5, score=1), _item(6, score=9)], icon=[_item(8, "icon")]))
    filler = _filler()
    hero = filler.fill("hero", FACTS, [GAME_TOP])
    icon = filler.fill("class_icon", FACTS, [GAME_TOP])
    assert (hero.state, icon.state) == ("filled", "filled")
    api = [(u, h) for u, h in server.seen if urllib.parse.urlsplit(u).hostname == artsgdb.API_HOST]
    cdn = [(u, h) for u, h in server.seen if urllib.parse.urlsplit(u).hostname == artsgdb.CDN_HOST]
    assert api and cdn and len(api) + len(cdn) == len(server.seen)
    assert all(_authorization(h) == f"Bearer {KEY}" for _, h in api)
    assert all(_authorization(h) is None and KEY not in json.dumps(h) for _, h in cdn)
    # The top hero (score 9) in full, the icon by its thumb.
    assert [u for u, _ in cdn] == [_item(6)["url"], _item(8, "icon")["thumb"]]
    out = capsys.readouterr()
    for text in (caplog.text, out.out, out.err, hero.model_dump_json(), icon.model_dump_json()):
        assert KEY not in text
    kept = [p.read_bytes() for p in artsgdb.cache_dir().rglob("*") if p.is_file()]
    assert kept and all(KEY.encode() not in b for b in kept)
    assert no_network == []


def test_a_redirect_from_the_api_to_the_cdn_does_not_carry_the_key(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    routes = _routes()
    routes[artsgdb.search_url(artsgdb.SEARCH_TERM)] = (302, {"Location": f"{CDN}/hero/a.png"}, b"")
    server = serve(routes)
    outcome = _filler().fill("hero", FACTS, [GAME_TOP])
    assert outcome.state == "failed"
    assert [urllib.parse.urlsplit(u).hostname for u, _ in server.seen] == [artsgdb.API_HOST]


_REDIRECTS = [301, 302, 303, 307, 308]


@pytest.mark.parametrize("code", _REDIRECTS, ids=lambda c: f"constructed-{c}")
def test_a_redirect_from_the_api_is_refused_and_is_one_request(
    serve: Callable[[dict[str, Answer]], Server], code: int
) -> None:
    """M22-32: a 3xx from www.steamgriddb.com, even to the same host, is
    refused; nothing is fetched from where it points, and the budget counts
    exactly the one request that was made (constructed)."""
    search = artsgdb.search_url(artsgdb.SEARCH_TERM)
    moved = f"{API}/search/autocomplete/elsewhere"
    server = serve({search: (code, {"Location": moved}, b""), moved: (200, {}, SEARCH)})
    budget = artsgdb.Budget(interval=0.0)
    client = artsgdb.SgdbClient(artsgdb.ApiKey(KEY), budget=budget, now=lambda: NOW)
    with pytest.raises(httpsget.HttpsRefusedError, match="does not follow"):
        client.game()
    assert [u for u, _ in server.seen] == [search]
    assert budget.used == 1 == len(server.seen)


@pytest.mark.parametrize("code", _REDIRECTS, ids=lambda c: f"constructed-{c}")
@pytest.mark.parametrize("small", [False, True], ids=["full", "thumb"])
def test_a_redirect_from_the_cdn_is_refused_and_is_one_request(
    serve: Callable[[dict[str, Answer]], Server], code: int, small: bool
) -> None:
    """M22-32: a 3xx from cdn2.steamgriddb.com, even to another picture on
    the same host, is refused and counted as one request (constructed)."""
    (asset,) = artsgdb.parse_assets(_reply([_item(5)]), "hero")
    asked = asset.thumb if small and asset.thumb else asset.url
    moved = f"{CDN}/hero/{6:032x}.png"
    server = serve({asked: (code, {"Location": moved}, b""), moved: (200, {}, _png(b"6"))})
    budget = artsgdb.Budget(interval=0.0)
    client = artsgdb.SgdbClient(artsgdb.ApiKey(KEY), budget=budget, now=lambda: NOW)
    with pytest.raises(httpsget.HttpsRefusedError, match="does not follow"):
        client.download(asset, small=small)
    assert [u for u, _ in server.seen] == [asked]
    assert budget.used == 1 == len(server.seen)


def test_the_client_takes_no_opener_of_its_own() -> None:
    """M22-32 security review: an opener of its own would bring its own
    redirect rule; the client has none to take, so every request goes
    through the opener `httpsget` makes, which follows no redirect."""
    with pytest.raises(TypeError):
        artsgdb.SgdbClient(artsgdb.ApiKey(KEY), opener=object())  # type: ignore[call-arg]


def test_a_fill_whose_answers_redirect_spends_one_slot_per_request(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """M22-32, through `art fill`: the list and the picture both answer a
    same-host 3xx; each is refused, each is one request, and the budget's
    count is the number of requests made (constructed)."""
    routes = _routes(hero=[_item(5)])
    routes[_list_url("hero")] = (302, {"Location": f"{_list_url('hero')}&again=1"}, b"")
    server = serve(routes)
    budget = artsgdb.Budget(interval=0.0)
    filler = artsgdb.SgdbFiller(
        _store(),
        key=lambda: artsgdb.ApiKey(KEY),
        client=lambda k: artsgdb.SgdbClient(k, budget=budget, now=lambda: NOW),
    )
    assert filler.fill("hero", FACTS, [GAME_TOP]).state == "failed"
    assert [u for u, _ in server.seen] == [
        artsgdb.search_url(artsgdb.SEARCH_TERM),
        _list_url("hero"),
    ]
    assert budget.used == len(server.seen) == 2

    picture = _item(7)
    routes = _routes(hero=[picture])
    routes[picture["url"]] = (307, {"Location": f"{CDN}/hero/{8:032x}.png"}, b"")
    server = serve(routes)
    used = budget.used
    filler.fill("hero", FACTS, [_pick("hero", 7)])
    assert picture["url"] in [u for u, _ in server.seen]
    assert all(urllib.parse.urlsplit(u).path != f"/hero/{8:032x}.png" for u, _ in server.seen)
    assert budget.used - used == len(server.seen)


@pytest.mark.parametrize(
    ("status", "said"),
    [
        (401, "SteamGridDB did not accept the key"),
        (403, "SteamGridDB refused the request (403)"),
    ],
    ids=["constructed-401", "constructed-403"],
)
def test_a_key_the_api_refuses_is_said_and_not_quoted(
    serve: Callable[[dict[str, Answer]], Server], status: int, said: str
) -> None:
    """401 is the key; 403 is SteamGridDB's front refusing the request
    (it answers urllib's own User-Agent so, 2026-11-30), not the key."""
    routes = _routes()
    routes[artsgdb.search_url(artsgdb.SEARCH_TERM)] = (status, {}, b"")
    serve(routes)
    outcome = _filler().fill("hero", FACTS, [GAME_TOP])
    assert outcome.state == "failed" and said in (outcome.detail or "")
    if status == 403:
        assert "key" not in (outcome.detail or "")
    assert KEY not in outcome.model_dump_json()


def test_wowlab_names_itself_to_both_hosts(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """Every request, to the API and the CDN, says `wowlab/<version>`, never
    urllib's `Python-urllib/3.x` (which SteamGridDB's front refuses), and the
    User-Agent is an ordinary header: it is not the key's."""
    server = serve(_routes(hero=[_item(5)], icon=[_item(8, "icon")]))
    filler = _filler()
    assert filler.fill("hero", FACTS, [GAME_TOP]).state == "filled"
    assert filler.fill("class_icon", FACTS, [GAME_TOP]).state == "filled"
    hosts = {urllib.parse.urlsplit(u).hostname for u, _ in server.seen}
    assert hosts == {artsgdb.API_HOST, artsgdb.CDN_HOST}
    assert f"wowlab/{__version__}" == artsgdb.USER_AGENT
    for _, headers in server.seen:
        assert headers.get("user-agent") == artsgdb.USER_AGENT
        assert KEY not in headers["user-agent"]


# ─── filling ─────────────────────────────────────────────────────────────────


def test_a_pick_is_stored_under_its_list_and_id(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    serve(_routes(hero=[_item(5), _item(6)], grid=[_item(6, "grid")]))
    outcome = _filler().fill("background", FACTS, [_pick("grid", 6)])
    assert outcome.state == "filled" and len(outcome.added) == 1
    (entry,) = _store().index().images
    assert (entry.sha256, entry.source, entry.asset_id, entry.author) == (
        outcome.added[0],
        "steamgriddb",
        "grid-6",
        "Maker6",
    )


def test_a_gone_pick_falls_through_to_the_next_wanted(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    serve(_routes(hero=[_item(5)]))
    outcome = _filler().fill("hero", FACTS, [_pick("hero", 404), GAME_TOP])
    assert outcome.state == "filled"
    assert [e.asset_id for e in _store().index().images] == ["hero-5"]


def test_only_gone_picks_store_nothing_and_say_so(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    serve(_routes(hero=[_item(5)]))
    outcome = _filler().fill("hero", FACTS, [_pick("hero", 404)])
    assert outcome.state == "nothing" and "hero-404" in (outcome.detail or "")
    assert _store().index().images == []


def test_no_key_asks_nothing(
    no_network: list[object], serve: Callable[[dict[str, Answer]], Server]
) -> None:
    server = serve({})
    filler = artsgdb.SgdbFiller(_store())
    outcome = filler.fill("hero", FACTS, [GAME_TOP])
    assert (outcome.state, outcome.detail) == ("not_available", artsgdb.NO_KEY)
    assert server.seen == [] and no_network == []


def test_the_race_icon_is_not_asked_of_steamgriddb(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    server = serve(_routes())
    assert _filler().fill("race_icon", FACTS, [GAME_TOP]).state == "nothing"
    assert server.seen == []


def test_the_game_and_lists_are_kept_and_asked_once(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    server = serve(_routes(hero=[_item(5)], logo=[_item(9, "logo")]))
    first = _filler()
    first.fill("hero", FACTS, [GAME_TOP])
    first.fill("logo", FACTS, [GAME_TOP])
    asked = [u for u, _ in server.seen if artsgdb.API_HOST in u]
    assert len(asked) == 3  # the search and two lists
    server.seen.clear()
    _store().clear(drop_pins=True)
    again = _filler()
    again.fill("hero", FACTS, [GAME_TOP])
    assert [urllib.parse.urlsplit(u).hostname for u, _ in server.seen] == [artsgdb.CDN_HOST]


def test_a_list_older_than_thirty_days_is_asked_again(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    server = serve(_routes(hero=[_item(5)]))
    cache = artsgdb.SgdbCache()
    artsgdb.SgdbClient(artsgdb.ApiKey(KEY), cache=cache, now=lambda: NOW).assets(GAME, "hero")
    server.seen.clear()
    later = NOW + artsgdb.LIST_TTL - timedelta(seconds=1)
    artsgdb.SgdbClient(artsgdb.ApiKey(KEY), cache=cache, now=lambda: later).assets(GAME, "hero")
    assert server.seen == []
    stale = NOW + artsgdb.LIST_TTL
    artsgdb.SgdbClient(artsgdb.ApiKey(KEY), cache=cache, now=lambda: stale).assets(GAME, "hero")
    assert [u for u, _ in server.seen] == [_list_url("hero")]


def test_the_game_is_the_exact_name_else_the_first_constructed(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """The recorded search names the game exactly; the second search, with
    no exact name, is constructed."""
    serve(_routes())
    assert artsgdb.SgdbClient(artsgdb.ApiKey(KEY)).game().id == GAME  # type: ignore[union-attr]
    other = _reply([{"id": 12, "name": "Something"}, {"id": 13, "name": "Else"}])
    serve({artsgdb.search_url("Thing"): (200, {}, other)})
    assert artsgdb.SgdbClient(artsgdb.ApiKey(KEY)).game("Thing").id == 12  # type: ignore[union-attr]


def test_a_damaged_kept_list_is_asked_again(serve: Callable[[dict[str, Answer]], Server]) -> None:
    server = serve(_routes(hero=[_item(5)]))
    artsgdb.SgdbClient(artsgdb.ApiKey(KEY), now=lambda: NOW).assets(GAME, "hero")
    (artsgdb.cache_dir() / "lists" / f"{GAME}-hero.json").write_text("{not json")
    server.seen.clear()
    assert [
        a.id for a in artsgdb.SgdbClient(artsgdb.ApiKey(KEY), now=lambda: NOW).assets(GAME, "hero")
    ] == [5]
    assert len(server.seen) == 1


# ─── the offline game source ─────────────────────────────────────────────────


def test_the_game_source_answers_from_the_kept_lists_only(
    serve: Callable[[dict[str, Answer]], Server], monkeypatch: pytest.MonkeyPatch
) -> None:
    server = serve(_routes(hero=[_item(5, score=1), _item(6, score=7)], icon=[_item(8, "icon")]))
    client = artsgdb.SgdbClient(artsgdb.ApiKey(KEY), now=lambda: NOW)
    game = client.game()
    assert game is not None
    for kind in ("hero", "icon"):
        client.assets(game.id, kind)  # type: ignore[arg-type]
    server.seen.clear()
    picks = art.load_picks(
        "[[pick]]\nfor = 'game:any'\nslot = 'hero'\nasset_type = 'hero'\nasset_id = 404\nreason = 'r'\n"
        "[[pick]]\nfor = 'game:any'\nslot = 'hero'\nasset_type = 'hero'\nasset_id = 5\nreason = 'r'\n"
        "[[pick]]\nfor = 'game:any'\nslot = 'logo'\nasset_type = 'logo'\nasset_id = 77\nreason = 'r'\n"
    )
    monkeypatch.setattr(art, "load_picks", lambda text=None: picks)
    source = artsgdb.SgdbGameSource()
    top = source.top("background", FACTS)
    assert top is not None and (top.asset_type, top.asset_id, top.author) == ("hero", 6, "Maker6")
    assert source.top("class_icon", FACTS).asset_id == 8  # type: ignore[union-attr]
    assert source.top("logo", FACTS) is None
    # Only a pick whose list is kept can be known gone.
    assert source.gone() == frozenset({"hero-404"})
    assert [c.asset_id for c in source.choices("hero")] == [5, 6]
    assert server.seen == []


def test_the_game_source_with_nothing_kept_answers_nothing() -> None:
    source = artsgdb.SgdbGameSource()
    assert source.top("hero", FACTS) is None and source.gone() == frozenset()
    assert source.choices("hero") == []


# ─── the commands ────────────────────────────────────────────────────────────


def test_art_key_set_asks_hidden_and_keeps_the_key(folders: tuple[Path, Path]) -> None:
    done = runner.invoke(cli.app, ["art", "key", "set", "--json"], input=f"{KEY}\n")
    assert done.exit_code == 0, done.output
    assert KEY not in done.output
    report = cli.ArtKeySetReport.model_validate_json(done.stdout)
    assert report.saved and Path(report.key_path) == artsgdb.key_path()
    assert artsgdb.read_key().value() == KEY  # type: ignore[union-attr]
    text = runner.invoke(cli.app, ["art", "key", "set"], input=f"{KEY}\n")
    assert (
        text.exit_code == 0
        and KEY not in text.output
        and "Kept your SteamGridDB key" in text.output
    )


def test_art_key_set_refuses_a_bad_key_and_keeps_nothing() -> None:
    done = runner.invoke(cli.app, ["art", "key", "set"], input="not a key\n")
    assert done.exit_code != 0 and "not a key" not in done.output
    assert artsgdb.read_key() is None


def test_art_key_set_takes_no_key_in_argv() -> None:
    done = runner.invoke(cli.app, ["art", "key", "set", KEY])
    assert done.exit_code != 0
    assert artsgdb.read_key() is None
    import typer.main

    group = typer.main.get_command(cli.app)
    leaf = group.commands["art"].commands["key"].commands["set"]  # type: ignore[attr-defined]
    assert [p.name for p in leaf.params] == ["json_out"]


def test_art_key_remove() -> None:
    artsgdb.save_key(artsgdb.ApiKey(KEY))
    done = runner.invoke(cli.app, ["art", "key", "remove", "--json"])
    assert done.exit_code == 0, done.output
    assert cli.ArtKeyRemoveReport.model_validate_json(done.stdout).removed
    assert artsgdb.read_key() is None
    again = runner.invoke(cli.app, ["art", "key", "remove"])
    assert again.exit_code == 0 and "No SteamGridDB key is kept" in again.output


# ─── review round 1 (M23-06) ─────────────────────────────────────────────────


def _chosen(slot: art.ArtSlot) -> art.Candidate:
    return _resolved(slot).chosen


def _resolved(slot: art.ArtSlot) -> art.SlotArt:
    store = _store()
    (resolved,) = art.resolve_all(
        FACTS,
        art=store.art(),
        index=store.index(),
        picks=art.load_picks(),
        install=art.NoInstallArt(),
        game=artsgdb.SgdbGameSource(),
        slots=(slot,),
    )
    return resolved


def test_a_thumbnail_is_kept_as_one_and_never_shown_in_a_large_slot(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """Code review: a crest takes logo 5's thumbnail; the logo slot still
    wants the full size, and its fill downloads it."""
    server = serve(_routes(logo=[_item(5, "logo")]))
    assert _filler().fill("crest", FACTS, [GAME_TOP]).state == "filled"
    (thumb,) = _store().index().images
    assert (thumb.asset_id, thumb.thumb) == ("logo-5", True)
    assert _chosen("crest").sha256 == thumb.sha256
    assert _chosen("logo").source == "gradient"
    logo = next(c for c in _resolved("logo").candidates if c.source == "game")
    assert (logo.asset_id, logo.state) == (5, "missing")
    server.seen.clear()
    assert _filler().fill("logo", FACTS, [logo]).state == "filled"
    assert [u for u, _ in server.seen if artsgdb.CDN_HOST in u] == [_item(5, "logo")["url"]]
    full = next(e for e in _store().index().images if not e.thumb)
    assert _chosen("logo").sha256 == full.sha256
    assert _chosen("crest").sha256 == thumb.sha256  # the small slot keeps its thumbnail


def test_a_small_slot_takes_the_full_size_when_it_has_no_thumbnail(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    serve(_routes(logo=[_item(5, "logo")]))
    assert _filler().fill("logo", FACTS, [GAME_TOP]).state == "filled"
    (full,) = _store().index().images
    assert not full.thumb
    crest = _chosen("crest")
    assert crest.state == "ready" and crest.sha256 == full.sha256


def test_an_item_with_no_thumb_is_stored_full_size_for_a_small_slot(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    server = serve(_routes(icon=[_item(8, "icon", thumb=None)]))
    assert _filler().fill("class_icon", FACTS, [GAME_TOP]).state == "filled"
    (entry,) = _store().index().images
    assert not entry.thumb
    assert [u for u, _ in server.seen if artsgdb.CDN_HOST in u] == [_item(8, "icon")["url"]]


# The budget across processes (security review): two `Budget`s on one lock
# file stand for two `art fill` processes.


def test_two_budgets_on_one_lock_file_are_spaced_a_second_apart(tmp_path: Path) -> None:
    shared = tmp_path / "steamgriddb" / "requests.lock"
    wall = [1000.0]
    slept: list[float] = []

    def sleep(s: float) -> None:
        slept.append(round(s, 6))
        wall[0] += s

    one = artsgdb.Budget(shared=shared, wall=lambda: wall[0], sleep=sleep)
    two = artsgdb.Budget(shared=shared, wall=lambda: wall[0], sleep=sleep)
    with one.request():
        wall[0] += 0.3
    with two.request():
        pass
    assert slept == [0.7]
    assert float(shared.read_text()) == pytest.approx(1001.0)
    if os.name == "posix":
        assert stat.S_IMODE(shared.stat().st_mode) == 0o600
        assert stat.S_IMODE(shared.parent.stat().st_mode) == 0o700


def test_a_lock_file_time_far_ahead_is_not_waited_for(tmp_path: Path) -> None:
    shared = tmp_path / "steamgriddb" / "requests.lock"
    shared.parent.mkdir(parents=True)
    shared.write_text("99999999999.0\n")
    slept: list[float] = []
    budget = artsgdb.Budget(shared=shared, wall=lambda: 1000.0, sleep=slept.append)
    with budget.request():
        pass
    assert slept == []


def test_two_processes_budgets_hold_one_request_at_a_time(tmp_path: Path) -> None:
    shared = tmp_path / "steamgriddb" / "requests.lock"
    budgets = [artsgdb.Budget(shared=shared, interval=0.0) for _ in range(3)]
    inside: list[int] = []
    most = [0]

    def ask(budget: artsgdb.Budget) -> None:
        for _ in range(2):
            with budget.request():
                inside.append(1)
                most[0] = max(most[0], len(inside))
                time.sleep(0.02)
                inside.pop()

    threads = [threading.Thread(target=ask, args=(b,)) for b in budgets]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert most[0] == 1 and sum(b.used for b in budgets) == 6


def test_a_client_shares_the_lock_file_in_the_cache_folder() -> None:
    client = artsgdb.SgdbClient(artsgdb.ApiKey(KEY))
    assert client.budget.shared == artsgdb.cache_dir() / "requests.lock"


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges on Windows")
def test_a_lock_file_that_is_a_link_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    target.write_text("")
    shared = tmp_path / "steamgriddb" / "requests.lock"
    shared.parent.mkdir(parents=True)
    shared.symlink_to(target)
    with pytest.raises(OSError), artsgdb.Budget(shared=shared).request():
        pass


# A refused picture is not asked for again for a day (security review).


def test_a_refused_picture_is_not_asked_for_again_for_a_day(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    routes = _routes(hero=[_item(5)])
    routes[_item(5)["url"]] = (200, {}, b"<svg/>")
    server = serve(routes)
    when = [NOW]

    def filler() -> artsgdb.SgdbFiller:
        return artsgdb.SgdbFiller(
            _store(),
            key=lambda: artsgdb.ApiKey(KEY),
            client=lambda k: artsgdb.SgdbClient(k, now=lambda: when[0]),
        )

    assert filler().fill("hero", FACTS, [_pick("hero", 5)]).state == "failed"
    cdn = [u for u, _ in server.seen if artsgdb.CDN_HOST in u]
    assert cdn == [_item(5)["url"]]
    server.seen.clear()
    when[0] = NOW + timedelta(hours=23)
    again = filler().fill("hero", FACTS, [_pick("hero", 5)])
    assert again.state == "nothing" and "refused in the last day" in (again.detail or "")
    assert server.seen == []
    when[0] = NOW + artsgdb.FAILED_TTL
    filler().fill("hero", FACTS, [_pick("hero", 5)])
    assert [u for u, _ in server.seen if artsgdb.CDN_HOST in u] == [_item(5)["url"]]


def test_a_refused_picture_falls_through_to_the_next_wanted(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    routes = _routes(hero=[_item(5), _item(6)])
    routes[_item(5)["url"]] = (404, {}, b"")
    serve(routes)
    assert _filler().fill("hero", FACTS, [_pick("hero", 5)]).state == "failed"
    done = _filler().fill("hero", FACTS, [_pick("hero", 5), _pick("hero", 6)])
    assert done.state == "filled"
    assert [e.asset_id for e in _store().index().images] == ["hero-6"]


def test_a_busy_server_is_not_kept_as_a_failure(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    routes = _routes(hero=[_item(5)])
    routes[_item(5)["url"]] = (503, {}, b"")
    server = serve(routes)
    assert _filler().fill("hero", FACTS, [_pick("hero", 5)]).state == "failed"
    server.seen.clear()
    _filler().fill("hero", FACTS, [_pick("hero", 5)])
    assert [u for u, _ in server.seen if artsgdb.CDN_HOST in u] == [_item(5)["url"]]


# An existing key folder is tightened (security review).


@pytest.mark.skipif(os.name != "posix", reason="file modes are POSIX")
def test_an_existing_wide_key_folder_is_made_0700() -> None:
    folder = artsgdb.config_dir()
    folder.mkdir(parents=True)
    folder.chmod(0o755)
    artsgdb.save_key(artsgdb.ApiKey(KEY))
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
