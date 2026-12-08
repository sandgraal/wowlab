"""`crew list --since` means what `--seen-since` means (M25-52 (g), owner
decision 2026-12-07).

The crew list keeps one date filter, last seen anywhere (a group, a match,
an open-world fight or the Spy addon; `_last_seen`, whose parts
`test_crew_paging.py` checks). `--since` stays for scripts, as a value
change: it used to count the latest group or match only. The Crew page no
longer has its "Since" control; "Last seen since" stays.

CONSTRUCTED INPUT: `test_crew_paging.py`'s 5,000-player book, built at run
time inside a copy of a captured install (its module docstring says how).
Nothing reads or writes a real install.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import test_crew_paging as paging
from test_crew_paging import Book, N

from wowlab_core import ui
from wowlab_core.cli import _cmd_crew

big = paging.big

TEMPLATES = Path(ui.__file__).resolve().parent / "templates"


@pytest.mark.parametrize("day", ["2020-01-01", "2026-11-01", "2030-01-01"])
def test_constructed_since_lists_what_seen_since_lists(big: Book, day: str) -> None:
    since = big.json("--since", day, "--limit", "50")
    seen = big.json("--seen-since", day, "--limit", "50")
    assert since["matched"] == seen["matched"]
    assert [p["key"] for p in since["players"]] == [p["key"] for p in seen["players"]]
    assert since["since"] == day and seen["seen_since"] == day


def test_constructed_since_goes_by_last_seen_anywhere(
    big: Book, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every player seen (say, in the open world) after a far date: `--since`
    keeps them all, which the latest group or match alone would not."""
    assert big.json("--since", "2030-01-01")["matched"] == 0
    far = 4_000_000_000  # 2096, constructed
    monkeypatch.setattr(_cmd_crew, "_last_seen", lambda p: far)
    assert big.json("--since", "2030-01-01", "--limit", "1")["matched"] == N


def test_since_still_refuses_a_bad_date(big: Book) -> None:
    bad = big.run("--since", "yesterday")
    assert bad.exit_code == 2 and "--since 'yesterday' is not a date" in bad.output


def test_the_help_says_since_is_seen_since(big: Book) -> None:
    text = " ".join(big.run("--help").stdout.split())
    assert "--since DATE The same as --seen-since" in text


def test_the_crew_page_has_one_date_filter() -> None:
    html = (TEMPLATES / "page.html").read_text(encoding="utf-8")
    script = (TEMPLATES / "page.js").read_text(encoding="utf-8")
    assert 'id="crew-since"' not in html and '"crew-since"' not in script
    filters = script[
        script.index("function crewFilters()") : script.index("async function loadCrew()")
    ]
    assert "since" in filters  # the one date filter is there
    assert "params.since" not in filters and "params.seen_since = seen" in filters
    assert '<label>Last seen since <input id="crew-seen-since" type="date"></label>' in html
