"""The Crew tab on a book of thousands (M25-09): the first view reads one
page of `crew list`, of those met twice or more (or rated, noted or
marked), and never the whole book; Next and Previous read the next and the
earlier page, "Seen once (N)" lists those too, and the class and level
filters are the command's own options.

CONSTRUCTED INPUT: the book of 5,000 players is `test_crew_paging.py`'s,
built at run time by `parser/_crew_build.py` inside a copy of the captured
install `fixtures/macos-70888/` in `tmp_path`; every crew run goes through
the real server to the real CLI (`test_ui_crew.py`'s harness). Nothing
reads or writes a real install.
"""

# ruff: noqa: F811 - `crew_at` is test_ui_crew's fixture, imported and requested by name

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import test_crew_paging as paging
from test_ui_crew import LIST, PAGE, _bodies, _drive, _inert, crew_at  # noqa: F401 - the fixture

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))

from _crew_build import book

ONCE = sum(paging._rarely(i) for i in range(paging.N))


def test_the_first_view_of_a_big_book_reads_one_page_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(book(paging.ENTRIES))
    steps: list[dict[str, Any]] = [
        {"crew_tab": True},
        {"crew_click": "crew-next"},
        {"crew_click": "crew-prev"},
        {"crew_click": "crew-seen-once"},
        {"crew_set": "crew-class", "value": "DEATHKNIGHT"},
        {"crew_set": "crew-min-level", "value": "28"},
        {"crew_set": "crew-max-level", "value": "28"},
        {"crew_click": "crew-seen-once"},
        {"crew_set": "crew-seen-since", "value": "2030-01-01"},
    ]
    out = _drive(crew, tmp_path / "node", steps)
    first, second, back, everyone, klass, low, high, again, late = out["steps"]
    for view in out["steps"]:
        _inert(view)
    often = paging.N - ONCE
    # One read, of one page: never the whole book.
    assert _bodies(first) == [{"command": list(LIST), "params": {"sort": "last", **PAGE}}]
    assert len(first["rows"]) == 100
    page = crew.report(LIST, {"sort": "last", **PAGE})
    assert [r[0] for r in first["rows"]] == [p["key"] for p in page["players"]]
    assert first["status"] == f"Players 1 to 100 of {often:,}."
    assert first["pages"] == {
        "hidden": False,
        "prev": False,
        "next": True,
        "once": f"Seen once ({ONCE:,})",
    }
    # Next: the next page, by the command's --offset.
    assert _bodies(second) == [
        {"command": list(LIST), "params": {"sort": "last", "offset": 100, **PAGE}}
    ]
    nxt = crew.report(LIST, {"sort": "last", "offset": 100, **PAGE})
    assert [r[0] for r in second["rows"]] == [p["key"] for p in nxt["players"]]
    assert second["status"] == f"Players 101 to 200 of {often:,}."
    assert second["pages"]["prev"] is True
    assert [r[0] for r in back["rows"]] == [r[0] for r in first["rows"]]
    # Seen once: everyone, from the first page.
    no_min = {k: v for k, v in PAGE.items() if k != "min_met"}
    assert _bodies(everyone) == [{"command": list(LIST), "params": {"sort": "last", **no_min}}]
    assert everyone["status"] == f"Players 1 to 100 of {paging.N:,}."
    assert everyone["pages"]["once"] == "Hide those seen once"
    # The class and level filters are the command's own options.
    assert _bodies(klass)[0]["params"] == {"sort": "last", "class_text": "DEATHKNIGHT", **no_min}
    assert _bodies(low)[0]["params"]["min_level"] == 28
    assert _bodies(high)[0]["params"] == {
        "sort": "last",
        "class_text": "DEATHKNIGHT",
        "min_level": 28,
        "max_level": 28,
        **no_min,
    }
    want = {
        k
        for i, k in enumerate(paging.KEYS)
        if paging.CLASSES[i % 4] == "DEATHKNIGHT" and 10 + i % 60 == 28
    }
    assert len(want) < 100 and {r[0] for r in high["rows"]} == want
    assert high["pages"]["hidden"] is False and high["pages"]["next"] is False
    # And back to those met twice or more: of these, met once each, only
    # the rated and noted.
    assert _bodies(again)[0]["params"]["min_met"] == 2
    kept = {k for k in want if "rating" in paging.ENTRIES[k] or "note" in paging.ENTRIES[k]}
    assert kept and {r[0] for r in again["rows"]} == kept
    # Last seen since: the command's --seen-since, from the first page.
    assert _bodies(late)[0]["params"]["seen_since"] == "2030-01-01"
    assert "offset" not in _bodies(late)[0]["params"]
    assert late["rows"] == [] and late["status"] == "No player matches."
