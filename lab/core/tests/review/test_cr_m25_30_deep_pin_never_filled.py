# Probe from review of m25/30-art-deep-picks; reproduces a player's pin past list page 4 no longer getting its full-size picture
"""Constructed (L8: boundary inputs, labelled; no real file is needed).

M25-30 caps `SgdbFiller._fill`'s by-id lookup at `PICK_PAGES` (5) pages for
every candidate with an asset id, not only for packaged picks. A pin of a
small copy in a large slot is such a candidate (`art._pinned_thumb`, M23-17:
it "stands for the full-size picture it names ... a SteamGridDB fill gets
it"). The art picker browses a list's pages up to `MAX_LIST_PAGES` (10), so
the player can pin a picture from page 5 to 9; the fill then never looks
for it and reports it "not looked for further". On main the same fill finds
it (search + 7 pages + download = 9 requests, inside the 12 of ADR-0041).

The ticket (docs/BACKLOG.md M25-30) asks to resolve a *pick* by id or to
refuse such *picks* in `art_picks.toml`'s check; it names no change to pins.

Positive control: the same pin on page 4 is filled.

The list is constructed from the recorded page 0 of the heroes (each page
its 50 items, `total` 1000), with one constructed item on one page.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_artsgdb import FACTS, KEY, RECORDED_LISTS, _recorded, _store, folders, no_pause
from test_artsgdb_browse import _client, _recorded_routes
from test_httpsget import Answer, Server, no_network, serve

from wowlab_core import art, artsgdb

__all__ = ["folders", "no_network", "no_pause", "serve"]  # fixtures, shared

PINNED = 424242  # constructed id, on one page only


def _long_heroes_with(page_of_pin: int) -> dict[tuple[art.AssetType, int], bytes]:
    raw = json.loads(_recorded(RECORDED_LISTS["hero"]))
    template = dict(raw["data"][0])
    extra = {
        **template,
        "id": PINNED,
        "url": f"https://cdn2.steamgriddb.com/hero/{PINNED}.png",
        "thumb": f"https://cdn2.steamgriddb.com/hero_thumb/{PINNED}.png",
    }
    out = {}
    for n in range(artsgdb.MAX_LIST_PAGES):
        data = [*raw["data"][:-1], extra] if n == page_of_pin else raw["data"]
        out[("hero", n)] = json.dumps({**raw, "data": data, "page": n, "total": 1000}).encode()
    return out


def _pin() -> art.Candidate:
    # what art._pinned_thumb yields for a pinned small copy, still missing
    return art.Candidate(
        source="pin", state="missing", asset_type="hero", asset_id=PINNED, key="Realm/Char"
    )


@pytest.mark.parametrize("page", [4, 6])
def test_a_pinned_picture_on_a_page_the_picker_shows_is_filled(
    page: int, serve: Callable[[dict[str, Answer]], Server]
) -> None:
    serve(_recorded_routes(_long_heroes_with(page)))
    filler = artsgdb.SgdbFiller(
        _store(), key=lambda: artsgdb.ApiKey(KEY), client=lambda k: _client()
    )
    outcome = filler.fill("hero", FACTS, [_pin()])
    assert outcome.state == "filled", outcome.detail
