# Probe from review of m23/06-artsgdb; reproduces a crest fill storing a logo's thumbnail under the logo's asset id, which the logo slot then shows instead of the full-size picture
"""A small slot (crest) takes a list item's `thumb`, but the store keeps it
under the same `asset_id` (`logo-<id>`) as the full-size picture. The
resolver finds a SteamGridDB picture by that id alone, so once a crest has
been filled the logo slot is `ready` with the thumbnail, and `art fill`
never downloads the full-size logo. Constructed replies (test_artsgdb's
helpers); no network."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_artsgdb import (
    FACTS,
    GAME_TOP,
    _filler,
    _item,
    _routes,
    _store,
    folders,
    no_pause,
)
from test_httpsget import Answer, Server, no_network, serve

from wowlab_core import art, artsgdb

__all__ = ["folders", "no_network", "no_pause", "serve"]


def _logo_chosen() -> art.Candidate:
    store = _store()
    (logo,) = art.resolve_all(
        FACTS,
        art=store.art(),
        index=store.index(),
        picks=art.load_picks(),
        install=art.NoInstallArt(),
        game=artsgdb.SgdbGameSource(),
        slots=("logo",),
    )
    return logo.chosen


def test_positive_control_a_logo_fill_alone_stores_the_full_size_logo(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    server = serve(_routes(logo=[_item(5, "logo")]))
    assert _filler().fill("logo", FACTS, [GAME_TOP]).state == "filled"
    cdn = [u for u, _ in server.seen if artsgdb.CDN_HOST in u]
    assert cdn == [_item(5, "logo")["url"]]
    chosen = _logo_chosen()
    assert chosen.source == "game" and chosen.state == "ready"


def test_after_a_crest_fill_the_logo_slot_shows_the_thumbnail(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    server = serve(_routes(logo=[_item(5, "logo")]))
    assert _filler().fill("crest", FACTS, [GAME_TOP]).state == "filled"
    cdn = [u for u, _ in server.seen if artsgdb.CDN_HOST in u]
    assert cdn == [_item(5, "logo")["thumb"]]
    (entry,) = _store().index().images
    assert entry.asset_id == "logo-5"
    chosen = _logo_chosen()
    # Expected: the logo slot still wants the full-size picture (missing),
    # so a later fill downloads it. Got: the thumbnail is chosen as ready.
    assert not (chosen.state == "ready" and chosen.sha256 == entry.sha256), (
        "the logo slot shows the crest's thumbnail of logo 5 as its full-size picture"
    )
