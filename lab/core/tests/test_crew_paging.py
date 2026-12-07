"""`wowlab crew list` in pages, for a book of thousands (M25-09).

`--limit` and `--offset` list one page of the players every filter passes,
and `--json`'s `matched` counts them all, so the Crew tab never reads the
whole book into the page; `--min-met` leaves out the players met fewer
times than it says, unless rated, noted or marked, and `below_min_met`
counts them; `--class`, `--min-level` and `--max-level` filter; and the
orders `meetings`, `seen` and `record` join the others. Every order is
stable across pages: walking the pages gives the whole list, once each.

CONSTRUCTED INPUT, every byte of it: the book of 5,000 players is built at
run time by `parser/_crew_build.py` (ADR-0036; the keys from `many_keys`,
made from the fixed list's `KEY_A`) inside a copy of the captured install
`fixtures/macos-70888/` in a temporary folder, with the user data
directory redirected there too. The book is built once for the module, as
a schema 1 book, and nothing reads or writes a real install.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any, get_args

import pytest
from typer.testing import CliRunner

from wowlab_core import cli, crewbook, crewdb, nemesis
from wowlab_core.cli import _cmd_crew

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _casc_build import tree_state
from _crew_build import FLAVOR, NOTE, T0, book, install, many_keys, player
from _user_dirs import redirect_user_dirs

runner = CliRunner()
N = 5_000
CLASSES = ("MAGE", "WARRIOR", "DEATHKNIGHT", "PRIEST")
GUILDS = ("Invented Guild of Testing", "Invented Second Guild")


def _entry(i: int) -> dict[str, Any]:
    """Player `i`: every third met once, some of those rated or noted, four
    classes, levels 10 to 69, and only fifty distinct last-group times, so
    most orders have long runs of ties for the key to break."""
    more: dict[str, Any] = {"class": CLASSES[i % 4], "level": 10 + i % 60}
    rating = "good" if i % 30 == 0 else "bad" if i % 30 == 15 else None
    note = NOTE if i % 45 == 3 else None
    met = 1 if i % 3 == 0 else 2 + i % 7
    return player(
        rating=rating,
        note=note,
        met=met,
        last=T0 + (i % 50) * 1_000,
        guild=GUILDS[i % 2],
        **more,
    )


KEYS = many_keys(N)
ENTRIES = {key: _entry(i) for i, key in enumerate(KEYS)}


class Book:
    def __init__(self, root: Path) -> None:
        self.root = root

    def run(self, *args: str) -> Any:
        extra = ["--root", str(self.root), "--flavor", FLAVOR]
        return runner.invoke(cli.app, ["crew", "list", *args, *extra], terminal_width=200)

    def json(self, *args: str) -> dict[str, Any]:
        result = self.run(*args, "--no-links", "--json")
        assert result.exit_code == 0, result.output
        value = json.loads(result.stdout)
        assert isinstance(value, dict)
        return value

    def keys(self, *args: str) -> list[str]:
        return [p["key"] for p in self.json(*args)["players"]]


@pytest.fixture(scope="module")
def big(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Book]:
    """The 5,000-player book, built once; the install is unchanged at the end."""
    folder = tmp_path_factory.mktemp("crew_paging")
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("WOWLAB_WOW_ROOT", raising=False)
        mp.delenv("WOWLAB_FLAVOR", raising=False)
        home = folder / "home"
        home.mkdir()
        redirect_user_dirs(mp, home)
        root = install(folder, book(ENTRIES))
        before = tree_state(root)
        made = Book(root)
        # The first read syncs the book into the crew database.
        assert made.json()["total"] == N
        yield made
        assert tree_state(root) == before, "the constructed install changed (L1)"


def _rarely(i: int) -> bool:
    """Whether `--min-met 2` leaves player `i` out: met once, not rated or noted."""
    e = ENTRIES[KEYS[i]]
    return e["met"] < 2 and "rating" not in e and "note" not in e


# ─── no new option: unchanged ───────────────────────────────────────────────


def test_without_the_new_options_the_list_is_whole_constructed(big: Book) -> None:
    whole = big.json()
    assert whole["total"] == whole["matched"] == N
    assert len(whole["players"]) == N
    assert (whole["offset"], whole["limit"], whole["min_met"], whole["below_min_met"]) == (
        0,
        None,
        None,
        0,
    )
    assert whole["sort"] == "last"
    text = big.run()
    assert text.exit_code == 0, text.output
    lines = text.stdout.splitlines()
    rows = [line for line in lines if line.strip().split(":")[0] in ENTRIES]
    assert len(rows) == N
    # No page line, no "met fewer" line, no "of N match" line.
    assert not any(line.startswith("Players ") for line in lines)
    assert not any("met fewer than" in line for line in lines)
    assert not any(line.endswith(" match.") for line in lines)


# ─── --limit and --offset ────────────────────────────────────────────────────


def test_limit_lists_one_page_and_matched_counts_them_all_constructed(big: Book) -> None:
    whole = big.keys()
    page = big.json("--limit", "100")
    assert page["matched"] == page["total"] == N
    assert page["limit"] == 100 and page["offset"] == 0
    assert [p["key"] for p in page["players"]] == whole[:100]


def test_offset_skips_and_the_text_says_which_page_constructed(big: Book) -> None:
    whole = big.keys()
    page = big.json("--offset", "4990", "--limit", "100")
    assert [p["key"] for p in page["players"]] == whole[4990:]
    assert page["matched"] == N
    text = big.run("--offset", "100", "--limit", "50")
    assert text.exit_code == 0, text.output
    assert "Players 101 to 150 of 5000. --offset 150 lists the next." in text.stdout
    last = big.run("--offset", "4990", "--limit", "50")
    assert "Players 4991 to 5000 of 5000." in last.stdout
    assert "lists the next" not in last.stdout


def test_an_offset_past_the_end_lists_none_constructed(big: Book) -> None:
    page = big.json("--offset", str(N + 10))
    assert page["players"] == [] and page["matched"] == N
    text = big.run("--offset", str(N + 10))
    assert f"None listed: {N} players match, all before --offset {N + 10}." in text.stdout


@pytest.mark.parametrize("order", ["meetings", "seen", "record", "name"])
def test_walking_the_pages_gives_every_player_once_in_order_constructed(
    big: Book, order: str
) -> None:
    whole = big.keys("--sort", order)
    walked: list[str] = []
    for start in range(0, N, 2_500):
        walked += big.keys("--sort", order, "--limit", "2500", "--offset", str(start))
    assert walked == whole
    assert len(set(walked)) == N


def test_bad_page_values_are_refused_constructed(big: Book) -> None:
    for args in (("--limit", "0"), ("--offset", "-1"), ("--min-met", "0")):
        result = big.run(*args)
        assert result.exit_code == 2, (args, result.output)


# ─── --min-met ───────────────────────────────────────────────────────────────


def test_min_met_leaves_out_the_rarely_met_unless_rated_or_noted_constructed(
    big: Book,
) -> None:
    out = {KEYS[i] for i in range(N) if _rarely(i)}
    page = big.json("--min-met", "2", "--limit", "10")
    assert page["min_met"] == 2
    assert page["below_min_met"] == len(out)
    assert page["matched"] == N - len(out)
    assert page["total"] == N
    kept = set(big.keys("--min-met", "2"))
    assert kept == set(KEYS) - out
    # Rated or noted players met once stay.
    assert KEYS[0] in kept and ENTRIES[KEYS[0]]["met"] == 1  # rated good
    assert KEYS[3] in kept and ENTRIES[KEYS[3]]["met"] == 1  # noted
    assert KEYS[6] not in kept
    text = big.run("--min-met", "2", "--limit", "5")
    assert f"{N - len(out)} of {N} players match." in text.stdout
    assert f"{len(out)} players met fewer than 2 times not listed." in text.stdout


def test_meetings_order_is_most_met_first_constructed(big: Book) -> None:
    players = big.json("--sort", "meetings", "--limit", "200")["players"]
    met = [p["met"] for p in players]
    assert met == sorted(met, reverse=True)
    assert met[0] == 8


# ─── --class, --min-level, --max-level ───────────────────────────────────────


def test_class_and_level_filter_constructed(big: Book) -> None:
    want = {
        KEYS[i] for i in range(N) if CLASSES[i % 4] == "DEATHKNIGHT" and 20 <= 10 + i % 60 <= 29
    }
    page = big.json("--class", "Death Knight", "--min-level", "20", "--max-level", "29")
    assert page["class_token"] == "Death Knight"
    assert (page["min_level"], page["max_level"]) == (20, 29)
    assert page["matched"] == len(want)
    assert {p["key"] for p in page["players"]} == want
    assert all(p["class_token"] == "DEATHKNIGHT" for p in page["players"])
    assert big.json("--class", "mage")["matched"] == N // 4


def test_bad_class_and_levels_are_refused_constructed(big: Book) -> None:
    empty = big.run("--class", " ' ")
    assert empty.exit_code == 2 and "--class is empty" in empty.output
    upside = big.run("--min-level", "30", "--max-level", "20")
    assert upside.exit_code == 2 and "--min-level 30 is above --max-level 20" in upside.output


# ─── the orders ──────────────────────────────────────────────────────────────


def test_every_order_is_a_choice_of_sort_constructed() -> None:
    assert {"meetings", "seen", "record"} <= set(get_args(_cmd_crew.CrewSort))


def test_seen_order_is_latest_first_constructed(big: Book) -> None:
    players = big.json("--sort", "seen", "--limit", "300")["players"]
    last = [p["last"] for p in players]
    assert last == sorted(last, reverse=True)
    # Ties go by the stored key.
    tied = [p["key"] for p in players if p["last"] == last[0]]
    assert tied == sorted(tied)


def test_search_by_guild_pages_too_constructed(big: Book) -> None:
    page = big.json("--search", "second guild", "--limit", "10", "--offset", "10")
    assert page["matched"] == N // 2
    assert len(page["players"]) == 10
    assert all(crewbook.fold(p["guild"]) == crewbook.fold(GUILDS[1]) for p in page["players"])


# ─── player copy ─────────────────────────────────────────────────────────────


def test_the_page_lines_and_help_are_player_copy_constructed(big: Book) -> None:
    from test_cli_player_copy import Install as PlayerCopyInstall
    from test_cli_player_copy import hits

    says = PlayerCopyInstall.of(big.root)
    problems: list[str] = []
    for args in (
        ("--min-met", "2", "--limit", "5", "--offset", "5", "--notes"),
        ("--offset", str(N + 1)),
        ("--class", "mage", "--min-level", "20", "--max-level", "21", "--limit", "3"),
        ("--seen-since", "2020-01-01", "--limit", "3"),
        ("--help",),
    ):
        result = big.run(*args)
        assert result.exit_code == 0, result.output
        problems += [f"{' '.join(args)}: {h}" for h in hits(result.stdout + result.stderr, says)]
    assert problems == []


# ─── --seen-since, and how a meeting is counted ──────────────────────────────


def test_seen_since_keeps_those_last_seen_on_or_after_the_day_constructed(big: Book) -> None:
    assert big.json("--seen-since", "2020-01-01", "--limit", "1")["matched"] == N
    late = big.json("--seen-since", "2030-01-01")
    assert late["matched"] == 0 and late["seen_since"] == "2030-01-01"
    bad = big.run("--seen-since", "yesterday")
    assert bad.exit_code == 2 and "--seen-since 'yesterday' is not a date" in bad.output


def _row(**more: Any) -> crewdb.CrewRow:
    return crewdb.CrewRow(key=KEYS[0], **more)


def test_last_seen_counts_spy_and_the_open_world_constructed() -> None:
    assert _cmd_crew._last_seen(_row()) == -1
    assert _cmd_crew._last_seen(_row(last=T0, world_last=T0 + 5)) == T0 + 5
    spied = _row(last=T0, spy=crewdb.CrewSpy(last_seen=T0 + 9, sightings=1))
    assert _cmd_crew._last_seen(spied) == T0 + 9


def test_a_sighting_and_a_fight_of_one_meeting_count_once_constructed() -> None:
    fought = nemesis.Record(fights=1, sources={"spy": 1})
    once = _row(record=fought, spy=crewdb.CrewSpy(sightings=1, fights=1))
    assert _cmd_crew._meetings(once) == 1
    in_match = _row(faced=1, spy=crewdb.CrewSpy(sightings=1))
    assert _cmd_crew._meetings(in_match) == 1
    # Spy saw them more often than they were fought: the sightings count.
    seen = _row(record=fought, spy=crewdb.CrewSpy(sightings=3))
    assert _cmd_crew._meetings(seen) == 3
    # Groups are met on your side, apart from the meetings against you.
    assert _cmd_crew._meetings(_row(met=2, spy=crewdb.CrewSpy(sightings=1))) == 3
