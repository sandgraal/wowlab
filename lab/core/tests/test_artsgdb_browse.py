"""Browsing SteamGridDB for the art picker, and the pages after page 0 (M23-17).

ADR-0041 (2) and its amendment of 2026-11-30: the art picker's click may
fetch up to 20 small pictures, one at a time, a second apart, on the
shared request lock; nothing is asked before the click. A list's pages
after page 0 are read so a pick that slid off page 0 is not reported gone.

The paging is graded on real replies: page 0 of the heroes and grids of
game 33707 (M23-16) and their page 1 (`*-page1.2026-11-30.json`), recorded
on 2026-11-30 through wowlab's own client with the owner's kept key, each
author's Steam id and avatar scrubbed byte for byte (provenance rows in the
fixtures' README). The images served are `constructed` PNGs
(`test_artsgdb._png`); no SteamGridDB image is in the repository. As in
`test_artsgdb`, no test touches the network.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from test_artsgdb import (
    FACTS,
    GAME,
    KEY,
    NOW,
    RECORDED,
    RECORDED_LISTS,
    SEARCH,
    Clock,
    _ForgetfulCache,
    _item,
    _png,
    _recorded,
    _reply,
    _store,
    folders,
    no_pause,
)
from test_httpsget import Answer, Server, no_network, serve
from typer.testing import CliRunner

from wowlab_core import art, artsgdb, artstore, cli

__all__ = ["folders", "no_network", "no_pause", "serve"]  # fixtures, shared

runner = CliRunner()

PAGE1: dict[art.AssetType, str] = {
    "hero": "heroes-33707-page1.2026-11-30.json",
    "grid": "grids-33707-page1.2026-11-30.json",
}


def _recorded_routes(
    pages: dict[tuple[art.AssetType, int], bytes] | None = None, *, images: bool = True
) -> dict[str, Answer]:
    """The recorded search; the recorded page 0 of every list and page 1 of
    the heroes and grids (or ``pages``); a constructed PNG at every image
    address they name."""
    if pages is None:
        pages = {(k, 0): _recorded(n) for k, n in RECORDED_LISTS.items()}
        pages.update({(k, 1): _recorded(n) for k, n in PAGE1.items()})
    routes: dict[str, Answer] = {artsgdb.search_url(artsgdb.SEARCH_TERM): (200, {}, SEARCH)}
    for (kind, page), body in pages.items():
        routes[artsgdb.list_url(GAME, kind, page)] = (200, {}, body)
        if not images:
            continue
        for item in json.loads(body)["data"]:
            for field in ("url", "thumb"):
                if isinstance(item.get(field), str):
                    routes[item[field]] = (200, {}, _png(item[field].encode()))
    return routes


def _ids(name: str) -> list[int]:
    return [i["id"] for i in json.loads(_recorded(name))["data"]]


def _client(**kw: Any) -> artsgdb.SgdbClient:
    return artsgdb.SgdbClient(artsgdb.ApiKey(KEY), now=lambda: NOW, **kw)


def _browse(slot: artstore.Slot, page: int = 0, **kw: Any) -> artsgdb.BrowseResult:
    return artsgdb.browse(
        _store(),
        slot,
        page,
        key=lambda: artsgdb.ApiKey(KEY),
        client=lambda k: artsgdb.SgdbClient(k, now=lambda: NOW, browsing=True),
        **kw,
    )


def _cdn(server: Server) -> list[str]:
    return [u for u, _ in server.seen if artsgdb.CDN_HOST in u]


# ─── the recorded pages ──────────────────────────────────────────────────────


@pytest.mark.parametrize("name", sorted(PAGE1.values()))
def test_the_page1_recordings_carry_no_steam_id_or_avatar(name: str) -> None:
    data = _recorded(name)
    assert re.search(rb"7656119\d{10}", data) is None
    assert re.search(rb"steamstatic|steamcommunity|steampowered", data, re.I) is None
    authors = data.count(b'"author":{')
    assert authors > 0
    assert data.count(b'"steam64":"scrubbed"') == data.count(b'"avatar":"scrubbed"') == authors
    assert data.lower().count(b"steam64") == data.lower().count(b"avatar") == authors


def test_the_recorded_pages_say_what_follows() -> None:
    """Heroes: 61 in all, 50 on page 0, the last 11 on page 1. Grids: 210,
    page 1 the second of five. No picture is on two pages."""
    want = {
        ("hero", 0): (50, 61, True),
        ("hero", 1): (11, 61, False),
        ("grid", 0): (50, 210, True),
        ("grid", 1): (50, 210, True),
        ("logo", 0): (33, 33, False),
        ("icon", 0): (25, 25, False),
    }
    for (kind, page), (count, total, more) in want.items():
        name = RECORDED_LISTS[kind] if page == 0 else PAGE1[kind]
        read = artsgdb.parse_page(_recorded(name), kind, page)
        assert (len(read.assets), read.total, read.more) == (count, total, more), (kind, page)
        assert json.loads(_recorded(name))["page"] == page
    for kind, name in PAGE1.items():
        assert not set(_ids(name)) & set(_ids(RECORDED_LISTS[kind]))


def test_a_page_with_no_total_has_more_when_full_constructed() -> None:
    full = json.dumps({"success": True, "data": [_item(n) for n in range(1, 51)]}).encode()
    short = json.dumps({"success": True, "data": [_item(1)]}).encode()
    assert artsgdb.parse_page(full, "hero", 0).more is True
    assert artsgdb.parse_page(short, "hero", 0).more is False
    last = artsgdb.MAX_LIST_PAGES - 1
    assert artsgdb.parse_page(_reply([_item(1)], total=10_000), "hero", last).more is False


def test_page_0_is_asked_as_before_and_later_pages_name_theirs() -> None:
    first = artsgdb.list_url(GAME, "hero")
    assert first == artsgdb.list_url(GAME, "hero", 0) and "page=" not in first
    assert artsgdb.list_url(GAME, "hero", 1) == f"{first}&page=1"
    for bad in (-1, artsgdb.MAX_LIST_PAGES):
        with pytest.raises(artsgdb.SgdbError):
            artsgdb.list_url(GAME, "hero", bad)


# ─── a pick past page 0 ──────────────────────────────────────────────────────


PAGE1_HERO = _ids(PAGE1["hero"])[0]  # 98093, on page 1 of the heroes only


def test_a_pick_on_page_1_is_found_and_filled(serve: Callable[[dict[str, Answer]], Server]) -> None:
    server = serve(_recorded_routes())
    filler = artsgdb.SgdbFiller(
        _store(), key=lambda: artsgdb.ApiKey(KEY), client=lambda k: _client()
    )
    pick = art.Candidate(
        source="pick", state="missing", asset_type="hero", asset_id=PAGE1_HERO, key="game:any"
    )
    outcome = filler.fill("hero", FACTS, [pick])
    assert outcome.state == "filled", outcome.detail
    (entry,) = _store().index().images
    assert (entry.asset_id, entry.thumb) == (f"hero-{PAGE1_HERO}", False)
    asked = [u for u, _ in server.seen if artsgdb.API_HOST in u]
    assert asked == [
        artsgdb.search_url(artsgdb.SEARCH_TERM),
        artsgdb.list_url(GAME, "hero", 0),
        artsgdb.list_url(GAME, "hero", 1),
    ]


def test_a_pick_on_no_page_is_gone_once_every_page_is_read(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    serve(_recorded_routes())
    client = _client()
    assert client.find(GAME, "hero", 1) is None  # on neither recorded page
    client.game()
    source = artsgdb.SgdbGameSource()
    hero_ids = {a.asset_id for a in source.choices("hero") if a.asset_type == "hero"}
    assert hero_ids == set(_ids(RECORDED_LISTS["hero"])) | set(_ids(PAGE1["hero"]))
    assert len(hero_ids) == 61


def test_a_pick_past_the_kept_pages_is_not_reported_gone(
    serve: Callable[[dict[str, Answer]], Server], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With only page 0 of the heroes kept (61 in all), a pick on page 1
    is ``missing``, not ``stale``: a fill looks for it on page 1. A pick on
    no page is ``stale`` once both pages are kept."""
    serve(_recorded_routes())
    client = _client()
    client.game()
    client.list_page(GAME, "hero", 0)
    picks = art.Picks(
        pick=[
            art.Pick.model_validate(
                {
                    "for": "game:any",
                    "slot": "hero",
                    "asset_type": "hero",
                    "asset_id": aid,
                    "reason": "constructed",
                }
            )
            for aid in (PAGE1_HERO, 1)
        ]
    )
    monkeypatch.setattr(art, "load_picks", lambda text=None: picks)
    source = artsgdb.SgdbGameSource()
    assert source.gone() == frozenset()
    client.list_page(GAME, "hero", 1)
    assert source.gone() == frozenset({"hero-1"})


# ─── deep-page picks (M25-30) ────────────────────────────────────────────────


def _long_heroes(total: int = 1000) -> dict[tuple[art.AssetType, int], bytes]:
    """A heroes list longer than wowlab reads (constructed from the
    recorded page 0: its 50 items served as each of pages 0 to 9, with
    ``page`` and ``total`` rewritten so every page says more follow)."""
    raw = json.loads(_recorded(RECORDED_LISTS["hero"]))
    return {
        ("hero", n): json.dumps({**raw, "page": n, "total": total}).encode()
        for n in range(artsgdb.MAX_LIST_PAGES)
    }


def _pick_on(asset_id: int) -> art.Candidate:
    return art.Candidate(
        source="pick", state="missing", asset_type="hero", asset_id=asset_id, key="game:any"
    )


def test_a_fill_looks_for_a_pick_on_five_pages_at_most() -> None:
    """Five list pages, the search and the download fit a fill's 12
    requests with room for the slot's next candidate."""
    assert artsgdb.PICK_PAGES == 5
    assert 1 + artsgdb.PICK_PAGES + 1 < artsgdb.MAX_REQUESTS
    assert artsgdb.PICK_PAGES <= artsgdb.MAX_LIST_PAGES


def test_a_deep_pick_is_not_looked_for_past_page_4_constructed(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """A pick not on pages 0 to 4 of a list that goes on is not looked for
    on page 5 or later, and is said to be so, not to be gone."""
    server = serve(_recorded_routes(_long_heroes(), images=False))
    filler = artsgdb.SgdbFiller(
        _store(), key=lambda: artsgdb.ApiKey(KEY), client=lambda k: _client()
    )
    outcome = filler.fill("hero", FACTS, [_pick_on(1)])
    assert outcome.state == "nothing"
    assert outcome.detail is not None
    assert "not on the first 5 pages of SteamGridDB's list" in outcome.detail
    assert "its first 250 pictures" in outcome.detail and "hero-1" in outcome.detail
    assert "no longer on SteamGridDB" not in outcome.detail
    asked = [u for u, _ in server.seen if artsgdb.API_HOST in u]
    assert asked == [
        artsgdb.search_url(artsgdb.SEARCH_TERM),
        *(artsgdb.list_url(GAME, "hero", n) for n in range(artsgdb.PICK_PAGES)),
    ]
    assert _cdn(server) == []


def test_a_deep_pick_is_not_looked_for_again_on_kept_pages_constructed(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """A second fill answers from the kept pages 0 to 4 and asks nothing
    but what it must; page 5 is never asked for."""
    server = serve(_recorded_routes(_long_heroes(), images=False))
    for _ in range(2):
        filler = artsgdb.SgdbFiller(
            _store(), key=lambda: artsgdb.ApiKey(KEY), client=lambda k: _client()
        )
        assert filler.fill("hero", FACTS, [_pick_on(1)]).state == "nothing"
    asked = [u for u, _ in server.seen if artsgdb.API_HOST in u]
    assert len(asked) == 1 + artsgdb.PICK_PAGES
    assert artsgdb.list_url(GAME, "hero", artsgdb.PICK_PAGES) not in asked


def test_a_pin_is_looked_for_on_every_page_wowlab_reads_constructed(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """The five-page cap is for packaged picks: a pin (the player's own
    choice from the picker) is looked for on all ten pages, within the
    fill's 12 requests, and when it is on none of them the detail says so
    without calling it a pick or gone."""
    server = serve(_recorded_routes(_long_heroes(), images=False))
    filler = artsgdb.SgdbFiller(
        _store(), key=lambda: artsgdb.ApiKey(KEY), client=lambda k: _client()
    )
    pin = art.Candidate(source="pin", state="missing", asset_type="hero", asset_id=1, key="R/C")
    outcome = filler.fill("hero", FACTS, [pin])
    assert outcome.state == "nothing"
    assert outcome.detail == (
        "not on the 10 pages of SteamGridDB's list wowlab reads (its first 500 pictures): hero-1"
    )
    asked = [u for u, _ in server.seen if artsgdb.API_HOST in u]
    assert len(asked) == 1 + artsgdb.MAX_LIST_PAGES <= artsgdb.MAX_REQUESTS


def test_a_pick_past_item_500_is_not_called_gone_constructed(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """Past the ten pages wowlab reads, a list that still goes on is not
    the whole list: a picture not on it is not gone, to `locate` or to the
    game source."""
    serve(_recorded_routes(_long_heroes(), images=False))
    client = _client()
    client.game()
    assert client.locate(GAME, "hero", 1) == (None, False)
    assert client.find(GAME, "hero", 1) is None
    picks = art.Picks(
        pick=[
            art.Pick.model_validate(
                {
                    "for": "game:any",
                    "slot": "hero",
                    "asset_type": "hero",
                    "asset_id": 1,
                    "reason": "constructed",
                }
            )
        ]
    )
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(art, "load_picks", lambda text=None: picks)
        assert artsgdb.SgdbGameSource().gone() == frozenset()


def test_the_last_read_page_ends_the_list_only_when_the_total_fits_constructed() -> None:
    last = artsgdb.MAX_LIST_PAGES - 1
    raw = json.loads(_recorded(RECORDED_LISTS["hero"]))

    def kept(page: int, total: int | None) -> artsgdb.AssetList:
        body = json.dumps({**raw, "page": page, "total": total}).encode()
        read = artsgdb.parse_page(body, "hero", page)
        return artsgdb.AssetList(
            game_id=GAME,
            asset_type="hero",
            fetched_at="2026-11-30T12:00:00Z",
            assets=read.assets,
            page=page,
            total=read.total,
            more=read.more,
        )

    assert kept(last, 1000).more is False  # cut off at the last page wowlab reads
    assert kept(last, 1000).ends_list is False
    assert kept(last, None).ends_list is False
    assert kept(last, artsgdb.MAX_LIST_ITEMS).ends_list is True
    assert kept(1, 100).ends_list is True
    assert kept(0, 1000).ends_list is False


def test_a_pick_on_no_page_of_a_whole_list_is_still_gone(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """On the recorded heroes (61, two pages) a pick on neither page is
    gone, and said so; one on page 1 is found within the five pages."""
    serve(_recorded_routes())
    client = _client()
    client.game()
    assert client.locate(GAME, "hero", 1, artsgdb.PICK_PAGES) == (None, True)
    found, whole = client.locate(GAME, "hero", PAGE1_HERO, artsgdb.PICK_PAGES)
    assert found is not None and found.id == PAGE1_HERO and whole is True
    filler = artsgdb.SgdbFiller(
        _store(), key=lambda: artsgdb.ApiKey(KEY), client=lambda k: _client()
    )
    outcome = filler.fill("hero", FACTS, [_pick_on(1)])
    assert outcome.state == "nothing"
    assert outcome.detail == "no longer on SteamGridDB: hero-1"


def _keep_legacy(data: Path, kind: art.AssetType, name: str) -> None:
    """A list file as an earlier wowlab kept it: no `page`, `total` or
    `more` (constructed from a recording's items)."""
    artsgdb.SgdbCache().keep_game(
        artsgdb.SEARCH_TERM, artsgdb.GameHit(id=GAME, name="World of Warcraft")
    )
    old = {
        "format": 1,
        "game_id": GAME,
        "asset_type": kind,
        "fetched_at": "2026-11-30T12:00:00Z",
        "assets": [a.model_dump() for a in artsgdb.parse_assets(_recorded(name), kind)],
    }
    path = data / "steamgriddb" / "lists" / f"{GAME}-{kind}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(old))


def test_a_list_kept_before_pages_reads_as_page_0(folders: tuple[Path, Path]) -> None:
    """A list kept by an earlier wowlab reads as page 0. A full one (50
    heroes) may have a page after it, so no pick is taken as gone from it;
    a short one (33 logos) is the whole list."""
    _, data = folders
    _keep_legacy(data, "hero", RECORDED_LISTS["hero"])
    _keep_legacy(data, "logo", RECORDED_LISTS["logo"])
    cache = artsgdb.SgdbCache()
    heroes, logos = cache.assets(GAME, "hero"), cache.assets(GAME, "logo")
    assert heroes is not None and (heroes.page, heroes.total, heroes.more) == (0, None, False)
    assert heroes.may_have_more is True
    assert logos is not None and logos.may_have_more is False
    assert cache.assets(GAME, "hero", 1) is None
    assert len(artsgdb.SgdbGameSource().choices("hero")) == 50
    kept_now = artsgdb.AssetList(
        game_id=GAME, asset_type="hero", fetched_at="2026-11-30T12:00:00Z", assets=heroes.assets
    )
    assert artsgdb.AssetList.model_validate_json(kept_now.model_dump_json()).may_have_more is False


def test_a_page_1_pick_is_not_gone_after_an_upgrade(
    folders: tuple[Path, Path],
    serve: Callable[[dict[str, Answer]], Server],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review (M23-17): with a full list kept by an earlier wowlab, a pick
    on page 1 is ``missing``, not ``stale``, and a fill finds it there."""
    _, data = folders
    _keep_legacy(data, "hero", RECORDED_LISTS["hero"])
    picks = art.Picks(
        pick=[
            art.Pick.model_validate(
                {
                    "for": "game:any",
                    "slot": "hero",
                    "asset_type": "hero",
                    "asset_id": PAGE1_HERO,
                    "reason": "constructed",
                }
            )
        ]
    )
    monkeypatch.setattr(art, "load_picks", lambda text=None: picks)
    assert artsgdb.SgdbGameSource().gone() == frozenset()
    server = serve(_recorded_routes())
    asset = _client().find(GAME, "hero", PAGE1_HERO)
    assert asset is not None and asset.id == PAGE1_HERO
    assert [u for u, _ in server.seen] == [artsgdb.list_url(GAME, "hero", 1)]


# ─── browsing ────────────────────────────────────────────────────────────────


def test_the_browse_limits_are_named() -> None:
    assert artsgdb.BROWSE_MAX_REQUESTS == 20
    assert artsgdb.BROWSE_PAGE == 20
    assert artsgdb.MAX_REQUESTS == 12  # an ordinary fill keeps its own
    client = artsgdb.SgdbClient(artsgdb.ApiKey(KEY), browsing=True)
    assert client.budget.limit == artsgdb.BROWSE_MAX_REQUESTS
    assert client.budget.shared == client.cache.root / "requests.lock"
    assert artsgdb.SgdbClient(artsgdb.ApiKey(KEY)).budget.limit == artsgdb.MAX_REQUESTS


def test_a_browse_stores_small_copies_and_makes_at_most_twenty_requests(
    serve: Callable[[dict[str, Answer]], Server], no_pause: list[float]
) -> None:
    """The first click: the search and the heroes' page 0 cost two of the
    twenty, so 18 of the 20 pictures shown are fetched, each a small copy
    under its id, a second apart; the other two wait for the next click,
    which fetches them and nothing else."""
    server = serve(_recorded_routes())
    first = _browse("hero")
    assert len(server.seen) == first.requests == artsgdb.BROWSE_MAX_REQUESTS
    assert [i.asset_id for i in first.items] == _ids(RECORDED_LISTS["hero"])[:20]
    assert [i.state for i in first.items] == ["fetched"] * 18 + ["not_fetched"] * 2
    assert first.more is True and first.problem and "at most 20 times per click" in first.problem
    assert all(s <= artsgdb.MIN_INTERVAL_S for s in no_pause) and len(no_pause) >= 19
    thumbs = {i["id"]: i["thumb"] for i in json.loads(_recorded(RECORDED_LISTS["hero"]))["data"]}
    assert _cdn(server) == [thumbs[i.asset_id] for i in first.items[:18]]
    stored = _store().index().images
    assert len(stored) == 18 and all(e.thumb and e.source == "steamgriddb" for e in stored)
    for item in first.items[:18]:
        assert item.thumb and item.sha256 and item.url == f"/api/art/{item.sha256}.png"
        assert item.slots == ["background", "hero"] and item.fits == []
        assert item.author
    server.seen.clear()
    again = _browse("hero")
    assert [i.state for i in again.items] == ["stored"] * 18 + ["fetched"] * 2
    assert again.requests == 2 and _cdn(server) == [thumbs[i.asset_id] for i in again.items[18:]]


def test_more_pages_on_through_the_list_and_the_next_list(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """The background's pictures are the heroes (61, two pages) then the
    grids: browse page 3 is the last hero and the first 19 grids."""
    serve(_recorded_routes())
    heroes = _ids(RECORDED_LISTS["hero"]) + _ids(PAGE1["hero"])
    grids = _ids(RECORDED_LISTS["grid"])
    page = _browse("background", 3)
    assert [i.asset_id for i in page.items] == heroes[60:] + grids[:19]
    assert [i.asset_type for i in page.items] == ["hero"] + ["grid"] * 19
    assert page.more is True and page.page == 3


def test_the_last_page_says_nothing_follows(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    serve(_recorded_routes())
    page = _browse("logo", 1)  # 33 logos: page 1 holds the last 13
    assert [i.asset_id for i in page.items] == _ids(RECORDED_LISTS["logo"])[20:]
    assert page.more is False
    assert _browse("logo", 2).items == []


def test_nothing_is_asked_without_a_key_or_at_another_level(
    serve: Callable[[dict[str, Answer]], Server], no_network: list[object]
) -> None:
    server = serve(_recorded_routes())
    none = artsgdb.browse(_store(), "hero", key=lambda: None)
    assert none.items == [] and none.requests == 0 and none.problem == artsgdb.NO_KEY
    level = artsgdb.browse(
        _store(), "hero", key=lambda: artsgdb.ApiKey(KEY), refused="the art level is install"
    )
    assert level.requests == 0 and level.problem == "the art level is install"
    assert server.seen == [] and no_network == []


def test_without_a_key_the_kept_lists_and_store_still_answer(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    server = serve(_recorded_routes())
    _browse("class_icon")
    server.seen.clear()
    offline = artsgdb.browse(_store(), "class_icon", key=lambda: None)
    assert server.seen == []
    # The first click fetched 18 (the search and the list cost two).
    assert [i.state for i in offline.items] == ["stored"] * 18 + ["not_fetched"] * 2
    assert all(i.fits == ["crest", "class_icon", "spec_icon"] for i in offline.items[:18])
    assert offline.items[-1].fits == [] and offline.items[-1].sha256 is None


def test_a_refused_picture_is_kept_as_failed_and_not_asked_again(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    items = [_item(1, "logo"), _item(2, "logo")]
    routes = _recorded_routes({("logo", 0): _reply(items)}, images=True)
    routes[items[0]["thumb"]] = (200, {}, b"<svg xmlns='http://www.w3.org/2000/svg'/>")
    server = serve(routes)
    first = _browse("logo")
    assert [i.state for i in first.items] == ["failed", "fetched"]
    assert first.items[0].detail and "refused" in first.items[0].detail
    server.seen.clear()
    again = _browse("logo")
    assert [i.state for i in again.items] == ["failed", "stored"] and _cdn(server) == []


def test_a_busy_server_stops_the_click_and_is_not_kept_as_a_failure(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    items = [_item(1, "logo"), _item(2, "logo")]
    routes = _recorded_routes({("logo", 0): _reply(items)})
    routes[items[0]["thumb"]] = (503, {}, b"")
    server = serve(routes)
    first = _browse("logo")
    assert [i.state for i in first.items] == ["not_fetched", "not_fetched"]
    assert first.problem and "503" in first.problem
    assert len(_cdn(server)) == 1
    assert artsgdb.SgdbCache().failed("logo-1-thumb", NOW) is None


def test_a_browse_on_a_forgetful_cache_still_stops_at_twenty(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """Every request is asked again (constructed cache that keeps nothing):
    still no more than twenty per click, spaced by the shared budget."""
    serve(_recorded_routes())
    clock = Clock()
    result = artsgdb.browse(
        _store(),
        "background",
        2,
        key=lambda: artsgdb.ApiKey(KEY),
        client=lambda k: artsgdb.SgdbClient(
            k,
            now=lambda: NOW,
            cache=_ForgetfulCache(),
            budget=artsgdb.Budget(
                artsgdb.BROWSE_MAX_REQUESTS, clock=clock, sleep=clock.sleep, per="click"
            ),
        ),
    )
    assert result.requests == artsgdb.BROWSE_MAX_REQUESTS
    assert clock.slept and all(s <= artsgdb.MIN_INTERVAL_S for s in clock.slept)


def test_a_browse_page_past_the_last_is_refused() -> None:
    with pytest.raises(artsgdb.SgdbError):
        artsgdb.browse(_store(), "hero", artsgdb.MAX_BROWSE_PAGES, key=lambda: None)


# ─── a small copy never fills a large slot, pinned or not ────────────────────


def _resolved(slot: art.ArtSlot) -> art.SlotArt:
    store = _store()
    (resolved,) = art.resolve_all(
        FACTS,
        art=store.art(),
        index=store.index(),
        picks=art.Picks(pick=[]),
        install=art.NoInstallArt(),
        game=artsgdb.SgdbGameSource(),
        slots=(slot,),
    )
    return resolved


def test_a_pinned_small_copy_stands_for_its_full_size_in_a_large_slot(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """The picker browses heroes and the player pins one small copy to the
    hero slot: the slot does not show the small copy; the pin names the
    full-size picture, `missing` until a fill gets it, then shown."""
    server = serve(_recorded_routes())
    first = _browse("hero").items[0]
    assert first.sha256 is not None and first.thumb
    store = _store()
    store.pin(art.character_scope(FACTS.character), "hero", first.sha256)
    resolved = _resolved("hero")
    pin = resolved.candidates[0]
    assert pin.source == "pin" and pin.state == "missing"
    scope = art.character_scope(FACTS.character)
    assert (pin.asset_type, pin.asset_id, pin.key) == ("hero", first.asset_id, scope)
    assert resolved.chosen.sha256 != first.sha256
    assert all(c.sha256 != first.sha256 for c in resolved.candidates)
    assert art.better_missing(resolved)[0] == pin
    server.seen.clear()
    filler = artsgdb.SgdbFiller(
        _store(), key=lambda: artsgdb.ApiKey(KEY), client=lambda k: _client()
    )
    assert filler.fill("hero", FACTS, [pin]).state == "filled"
    full_url = next(
        i["url"]
        for i in json.loads(_recorded(RECORDED_LISTS["hero"]))["data"]
        if i["id"] == first.asset_id
    )
    assert _cdn(server) == [full_url]
    after = _resolved("hero")
    full = next(e for e in _store().index().images if not e.thumb)
    assert after.chosen.source == "pin" and after.chosen.sha256 == full.sha256
    assert after.chosen.state == "ready"


def test_a_pinned_small_copy_shows_in_a_small_slot(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    serve(_recorded_routes())
    icon = _browse("class_icon").items[0]
    assert icon.sha256 is not None and icon.thumb
    _store().pin(art.faction_scope("horde"), "class_icon", icon.sha256)
    chosen = _resolved("class_icon").chosen
    assert (chosen.source, chosen.state, chosen.sha256) == ("pin", "ready", icon.sha256)


def test_the_slots_an_image_is_offered_for_and_fits(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    serve(_recorded_routes())
    _browse("logo")
    entry = _store().index().images[0]
    assert entry.thumb
    assert art.listed_for(entry) == ["logo", "crest"]
    assert art.fits(entry) == ["crest"]
    full = entry.model_copy(update={"thumb": False})
    assert art.fits(full) == ["logo", "crest"]
    install = entry.model_copy(update={"source": "install", "asset_id": None, "thumb": False})
    assert art.fits(install) == list(art.SLOTS)
    assert art.parse_sgdb_asset_id("hero-12") == ("hero", 12)
    for bad in (None, "hero", "hero-", "hero-x", "hero-0", "boss-1", "hero-99999999999"):
        assert art.parse_sgdb_asset_id(bad) is None


# ─── the command ─────────────────────────────────────────────────────────────


def _keep_key() -> None:
    artsgdb.save_key(artsgdb.ApiKey(KEY))


def test_art_fill_choices_json(serve: Callable[[dict[str, Answer]], Server]) -> None:
    server = serve(_recorded_routes())
    _keep_key()
    result = runner.invoke(cli.app, ["art", "fill", "--choices", "--slot", "logo", "--json"])
    assert result.exit_code == 0, result.output
    report = json.loads(result.output)
    assert (report["level"], report["slot"], report["page"], report["limit"]) == (
        "full",
        "logo",
        0,
        20,
    )
    assert len(report["items"]) == 20 and report["more"] is True
    assert report["requests"] == len(server.seen) <= 20
    first = report["items"][0]
    assert first["thumb"] is True and first["fits"] == ["crest"]
    assert first["slots"] == ["logo", "crest"]
    assert first["url"].startswith("/api/art/") and first["author"]
    more = runner.invoke(
        cli.app, ["art", "fill", "--choices", "--slot", "logo", "--page", "1", "--json"]
    )
    assert more.exit_code == 0, more.output
    page1 = json.loads(more.output)
    assert [i["asset_id"] for i in page1["items"]] == _ids(RECORDED_LISTS["logo"])[20:]
    assert page1["more"] is False


def test_art_fill_choices_text_names_the_next_page(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    serve(_recorded_routes())
    _keep_key()
    result = runner.invoke(cli.app, ["art", "fill", "--choices", "--slot", "logo"])
    assert result.exit_code == 0, result.output
    assert "More: wowlab art fill --choices --slot logo --page 1" in result.output
    assert KEY not in result.output


@pytest.mark.parametrize("level", ["install", "off"])
def test_art_fill_choices_asks_nothing_below_level_full(
    level: artstore.ArtLevel, serve: Callable[[dict[str, Answer]], Server]
) -> None:
    server = serve(_recorded_routes())
    _keep_key()
    _store().set_level(level)
    result = runner.invoke(cli.app, ["art", "fill", "--choices", "--slot", "hero", "--json"])
    assert result.exit_code == 0, result.output
    report = json.loads(result.output)
    assert report["requests"] == 0 and report["problem"] and server.seen == []


@pytest.mark.parametrize(
    "args",
    [
        ["--choices"],
        ["--choices", "--slot", "race_icon"],
        ["--choices", "--slot", "hero", "--character", "Realm/Char"],
        ["--page", "1"],
        ["--choices", "--slot", "hero", "--page", "-1"],
    ],
)
def test_art_fill_choices_usage(args: list[str], no_network: list[object]) -> None:
    result = runner.invoke(cli.app, ["art", "fill", *args])
    assert result.exit_code != 0
    assert no_network == []


def test_art_choices_says_which_images_are_small_copies_and_what_they_fit(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    serve(_recorded_routes())
    _browse("hero")
    result = runner.invoke(cli.app, ["art", "choices", "--faction", "horde", "--json"])
    assert result.exit_code == 0, result.output
    images = json.loads(result.output)["images"]
    assert images and all(i["entry"]["thumb"] for i in images)
    assert all(i["slots"] == ["background", "hero"] and i["fits"] == [] for i in images)


def test_kept_lists_expire_page_by_page(serve: Callable[[dict[str, Answer]], Server]) -> None:
    server = serve(_recorded_routes())
    later = NOW + artsgdb.LIST_TTL + timedelta(seconds=1)
    _client().list_page(GAME, "hero", 1)
    server.seen.clear()
    _client().list_page(GAME, "hero", 1)
    assert server.seen == []
    artsgdb.SgdbClient(artsgdb.ApiKey(KEY), now=lambda: later).list_page(GAME, "hero", 1)
    assert [u for u, _ in server.seen] == [artsgdb.list_url(GAME, "hero", 1)]
    assert (RECORDED / PAGE1["hero"]).is_file()
