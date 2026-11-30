"""The Crew tab's "Messages" panel and Trade-channel prices (M22-12).

A crew player's page shows their whispers, group invites and Trade-channel
lines from `crew show --json`'s `messages`; a button lists the prices Trade
lines asked (`crew prices --json`). Every line is another player's text
(hostile input): the page draws it only as text, with control and format
characters shown as codes, never as markup.

CONSTRUCTED INPUT: every crew book is built at run time by
`parser/_crew_build.py` inside a copy of the captured install
`fixtures/macos-70888/` in `tmp_path` (the invented keys only). The server
runs the real CLI, and the page is driven under Node with the stand-in DOM
of `test_ui_crew.py`. Nothing reads or writes a real install.
"""

# ruff: noqa: F811 - `crew_at` is test_ui_crew's fixture, imported and requested by name

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

from test_ui_crew import _RAW, _bodies, _drive, _inert, crew_at  # noqa: F401 - the fixture

from wowlab_core import ui

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))

from _crew_build import KEY_A, KEY_B, T1, book, player

_TEMPLATES = Path(ui.__file__).resolve().parent / "templates"
DUST = "Invented Dust"
# HOSTILE INPUT, constructed: markup, and characters the book's bounds let
# through but a page must not apply (a right-to-left mark, a line separator).
MARKUP = '<img src=x onerror="alert(1)">'
TRICKY = "left" + chr(0x200F) + "right" + chr(0x2028) + "below"


def _book() -> bytes:
    return book(
        {KEY_A: player(), KEY_B: player()},
        schema=4,
        matches=[],
        reads={"whispers": True, "invites": True, "trade": True},
        whispers=[
            {"at": T1 + 10, "dir": "in", "who": KEY_A, "text": MARKUP},
            {"at": T1 + 20, "dir": "out", "who": KEY_A, "text": TRICKY},
        ],
        invites=[{"at": T1 + 5, "who": KEY_A}],
        trades=[
            {
                "at": T1 + 30,
                "first": T1,
                "who": KEY_A,
                "text": f"WTS [{DUST}] 5g 50s",
                "times": 2,
                "items": [{"id": 2091, "name": DUST}],
            }
        ],
    )


def test_a_players_page_shows_their_messages_as_text_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(_book())
    out = _drive(crew, tmp_path / "node", [{"crew_tab": True}, {"crew_open": 0}])
    _, opened = out["steps"]
    (body,) = [b for b in _bodies(opened) if b["command"] == ["crew", "show"]]
    assert body["params"]["name"] == KEY_A
    text = opened["text"]
    assert "wowlab keeps 2 whispers, 1 group invite, 1 Trade-channel line of theirs" in text
    assert "whisper. They wrote: " + MARKUP in text  # the markup as plain text
    assert "whisper. You wrote: left⟨U+200F⟩right⟨U+2028⟩below" in text
    assert "they invited you to a group." in text
    assert f"Trade channel (said 2 times): WTS [{DUST}] 5g 50s (asks {DUST} 5g 50s)" in text
    _inert(opened)
    assert not _RAW.search(text)


def test_a_player_with_no_messages_says_where_they_come_from_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(book({KEY_A: player()}, schema=4, matches=[]))
    out = _drive(crew, tmp_path / "node", [{"crew_tab": True}, {"crew_open": 0}])
    text = out["steps"][1]["text"]
    assert "No whispers, group invites or Trade-channel lines of theirs are kept" in text
    assert "/wowlab crew whispers on" in text


def test_the_prices_button_lists_what_trade_lines_asked_constructed(
    crew_at: Any, tmp_path: Path
) -> None:
    crew = crew_at(_book())
    steps: list[dict[str, Any]] = [
        {"crew_tab": True},
        {"crew_click": "crew-prices-show"},
        {"crew_set": "crew-prices-item", "value": "2091"},
        {"crew_set": "crew-prices-item", "value": "no such item"},
    ]
    out = _drive(crew, tmp_path / "node", steps)
    _, shown, one, none = out["steps"]
    (body,) = _bodies(shown)
    assert body["command"] == ["crew", "prices"] and "item" not in body["params"]
    assert "1 price in 1 Trade-channel line wowlab keeps" in shown["text"]
    assert "not an auction-house or market price" in shown["text"]
    assert f"{DUST} (item 2091): 5g 50s asked. {KEY_A}, " in shown["text"]
    assert "said 2 times" in shown["text"]
    (body,) = _bodies(one)
    assert body["params"]["item"] == "2091"
    (body,) = _bodies(none)
    assert body["params"]["item"] == "no such item"
    assert "0 prices in 1 Trade-channel line" in none["text"]
    for step in (shown, one, none):
        _inert(step)


def test_the_page_draws_chat_only_as_text() -> None:
    """Labelled source scan: the chat functions build every node with
    `make` (textContent) and pass every text through `visible`; none of
    them writes markup."""
    script = (_TEMPLATES / "page.js").read_text(encoding="utf-8")
    start = script.index("  // A crew player's whispers, group invites and Trade-channel lines")
    end = script.index('  byId("crew-prices-item").addEventListener')
    part = script[start:end]
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "setAttribute"):
        assert sink not in part, sink
    assert part.count('make("li",') == 4
    for field in ("w.text", "t.text", "l.text", "r.item_name", "a.item_name"):
        assert f"visible({field})" in part, field
    assert re.search(r"textContent = [^;]*\.text\b", part) is None
    page = (_TEMPLATES / "page.html").read_text(encoding="utf-8")
    assert page.count('<section id="crew-messages"') == 1
    assert page.count('<button id="crew-prices-show" type="button">') == 1
