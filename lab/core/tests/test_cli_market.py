"""`wowlab market sync` and `market history` (M25-35).

The install is a copy of the real capture `fixtures/macos-70888/` in
`tmp_path`, with a CONSTRUCTED account `Auctionator.lua` dropped into it
(owner decision 2026-12-08, L8 exception for the Auctionator reader; the
file's shape is `_auctionator_build`'s, from Auctionator's public source,
version 321). Every test id ends in `_constructed`. The user data directory
is moved into `tmp_path`; no test reads or writes a real install, and each
checks that the copy is unchanged after every run (L1).
"""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import platformdirs
import pytest
from typer.testing import CliRunner

from wowlab_core import cli, marketstore

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _auctionator_build import DAY, REALM_TABLE, auctionator_file, cbor, item
from _casc_build import tree_state
from _user_dirs import redirect_user_dirs

runner = CliRunner()
FIXTURES = Path(__file__).resolve().parent / "fixtures"
FLAVOR = "_forever_"
ACCOUNT = "LABACCOUNTA"
FILE = f"WTF/Account/{ACCOUNT}/SavedVariables/Auctionator.lua"


class Env:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.before = tree_state(root)

    def put(self, rel: str, data: bytes) -> None:
        """A constructed file, written by the test before any run."""
        path = self.root / FLAVOR / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        self.before = tree_state(self.root)

    def run(self, *args: str, root: bool = True) -> Any:
        extra = ["--root", str(self.root)] if root else []
        return runner.invoke(cli.app, [*args, *extra], terminal_width=200)

    def json(self, *args: str, code: int = 0, root: bool = True) -> dict[str, Any]:
        result = self.run(*args, "--json", root=root)
        assert result.exit_code == code, result.output
        value = json.loads(result.stdout)
        assert isinstance(value, dict)
        return value

    def sync(self, *args: str, code: int = 0) -> dict[str, Any]:
        return self.json("market", "sync", *args, code=code)

    def history(self, *args: str) -> dict[str, Any]:
        return self.json("market", "history", *args, root=False)


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Env]:
    monkeypatch.delenv("WOWLAB_WOW_ROOT", raising=False)
    monkeypatch.delenv("WOWLAB_FLAVOR", raising=False)
    home = tmp_path / "home"
    home.mkdir()
    redirect_user_dirs(monkeypatch, home)
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    capture = FIXTURES / "macos-70888"
    shutil.copy2(capture / ".build.info", root / ".build.info")
    shutil.copytree(capture / "forever", root / FLAVOR)
    made = Env(root)
    yield made
    assert tree_state(made.root) == made.before, "the install copy changed (L1)"


def _store() -> Path:
    return marketstore.default_path()


# ─── sync ────────────────────────────────────────────────────────────────────


def test_sync_copies_every_realm_into_the_store_constructed(env: Env) -> None:
    env.put(FILE, auctionator_file({"Inventa": cbor(REALM_TABLE), "Fakerealm": REALM_TABLE}))
    report = env.sync()
    assert report["flavor_folder"] == FLAVOR and report["written"] is True
    assert Path(report["store"]) == _store()
    assert _store().is_relative_to(Path(platformdirs.user_data_path("wowlab")))
    [f] = report["files"]
    assert (f["file"], f["account"], f["db_version"], f["error"]) == (FILE, ACCOUNT, 8, None)
    realms = {r["realm"]: r for r in f["realms"]}
    assert realms["Inventa"]["encoded"] is True and realms["Fakerealm"]["encoded"] is False
    for r in realms.values():
        assert (r["items"], r["rows"], r["rows_added"], r["rows_total"]) == (4, 9, 9, 9)
        assert (r["rounded"], r["unknown_fields"], r["skipped_days"]) == (0, 0, 0)
    stored = marketstore.read()
    assert [b.key.realm for b in stored.books] == ["Fakerealm", "Inventa"]


def test_a_second_sync_adds_nothing_constructed(env: Env) -> None:
    env.put(FILE, auctionator_file({"Inventa": cbor(REALM_TABLE)}))
    env.sync()
    first = _store().read_bytes()
    [realm] = env.sync()["files"][0]["realms"]
    assert (realm["rows_added"], realm["rows_changed"], realm["rows_unchanged"]) == (0, 0, 9)
    stored = marketstore.read()
    assert stored.books[0].items == marketstore.StoreFile.model_validate_json(first).books[0].items


def test_days_auctionator_dropped_stay_in_the_store_constructed(env: Env) -> None:
    env.put(FILE, auctionator_file({"Inventa": cbor(REALM_TABLE)}))
    env.sync()
    # Next week Auctionator holds only a new day of one item.
    env.put(FILE, auctionator_file({"Inventa": cbor({"2589": item({DAY + 9: 140})})}))
    [realm] = env.sync()["files"][0]["realms"]
    assert (realm["rows_added"], realm["rows_unchanged"], realm["rows_total"]) == (1, 9, 10)
    days = marketstore.read().books[0].items["2589"]
    assert [d[0] for d in days] == [DAY, DAY + 1, DAY + 2, DAY + 3, DAY + 4, DAY + 9]


def test_no_auctionator_file_writes_nothing_constructed(env: Env) -> None:
    report = env.sync()
    assert report["files"] == [] and report["written"] is False
    assert not _store().exists()
    text = env.run("market", "sync").output
    assert "No Auctionator price data" in text


def test_a_file_that_cannot_be_read_exits_1_after_the_report_constructed(env: Env) -> None:
    env.put(FILE, b'\r\nAUCTIONATOR_PRICE_DATABASE = { ["R"] = "\\159\\159" }\r\n')
    report = env.sync(code=1)
    [f] = report["files"]
    assert f["realms"] == [] and "CBOR at byte" in f["error"]
    assert report["written"] is False and not _store().exists()
    result = env.run("market", "sync")
    assert result.exit_code == 1
    assert "could not be read" in result.stderr


def test_lua_code_is_refused_not_run_constructed(env: Env) -> None:
    env.put(FILE, b'\r\nAUCTIONATOR_PRICE_DATABASE = os.execute("touch x")\r\n')
    report = env.sync(code=1)
    assert report["files"][0]["error"]
    assert not (env.root / "x").exists()


def test_the_account_option_picks_one_account_constructed(env: Env) -> None:
    env.put(FILE, auctionator_file({"Inventa": REALM_TABLE}))
    assert len(env.sync("--account", ACCOUNT)["files"]) == 1
    result = env.run("market", "sync", "--account", "NOSUCH")
    assert result.exit_code != 0


def test_a_character_file_and_the_bak_are_not_read_constructed(env: Env) -> None:
    env.put(FILE + ".bak", auctionator_file({"Inventa": REALM_TABLE}))
    character = next((env.root / FLAVOR / "WTF" / "Account" / ACCOUNT).glob("*/*/SavedVariables"))
    rel = character.relative_to(env.root / FLAVOR).as_posix()
    env.put(rel + "/Auctionator.lua", auctionator_file({"Inventa": REALM_TABLE}))
    assert env.sync()["files"] == []


def test_a_store_that_is_not_a_price_history_is_refused_constructed(env: Env) -> None:
    env.put(FILE, auctionator_file({"Inventa": REALM_TABLE}))
    _store().parent.mkdir(parents=True)
    _store().write_bytes(b"[]")
    report = env.sync(code=1)
    assert report["kind"] == "MarketStoreError"
    assert _store().read_bytes() == b"[]"


def test_sync_text_names_each_realm_constructed(env: Env) -> None:
    env.put(FILE, auctionator_file({"Inventa": REALM_TABLE}))
    out = env.run("market", "sync").output
    assert "Inventa: 4 items, 9 days of prices read; 9 new, 0 merged" in out
    assert "Price history:" in out


# ─── history ─────────────────────────────────────────────────────────────────


def test_history_lists_the_items_that_moved_constructed(env: Env) -> None:
    env.put(FILE, auctionator_file({"Inventa": REALM_TABLE}))
    env.sync()
    report = env.history()
    assert report["asked"] == [] and report["not_found"] == [] and report["days"] == 60
    [book] = report["books"]
    assert (book["flavor"], book["account"], book["realm"]) == (FLAVOR, ACCOUNT, "Inventa")
    assert book["items_total"] == 4 and book["moved_total"] == 1
    assert book["newest_date"] == "2026-01-03"
    [moved] = book["items"]
    assert (moved["key"], moved["kind"], moved["item_id"], moved["move"]) == (
        "2589",
        "item",
        2589,
        "up",
    )
    assert moved["median"] == 122.5  # the lows 120, 110, 125 and 128
    assert [p["move"] for p in moved["points"]] == [None, None, None, None, "up"]
    last = moved["points"][-1]
    assert last == {
        "day": DAY + 4,
        "date": "2026-01-03",
        "low": 400,
        "high": 400,
        "available": 3,
        "move": "up",
    }


def test_history_of_items_named_by_key_or_number_constructed(env: Env) -> None:
    env.put(FILE, auctionator_file({"Inventa": REALM_TABLE}))
    env.sync()
    report = env.history("15211", "p:39", "777")
    [book] = report["books"]
    assert sorted(i["key"] for i in book["items"]) == ["g:15211:18", "gr:15211:of the Bear", "p:39"]
    assert report["not_found"] == ["777"]


def test_history_days_and_filters_constructed(env: Env) -> None:
    env.put(FILE, auctionator_file({"Inventa": REALM_TABLE, "Fakerealm": REALM_TABLE}))
    env.sync()
    [book] = env.history("2589", "--realm", "Fakerealm", "--days", "2")["books"]
    [one] = book["items"]
    assert one["days_kept"] == 5 and [p["day"] for p in one["points"]] == [DAY + 3, DAY + 4]
    assert env.history("--flavor", "_other_")["books"] == []
    assert env.history("--account", "NOSUCH")["books"] == []
    assert len(env.history("--limit", "1")["books"]) == 2


def test_history_reads_no_install_constructed(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    env.put(FILE, auctionator_file({"Inventa": REALM_TABLE}))
    env.sync()
    shutil.rmtree(env.root)
    env.root.mkdir()
    env.before = tree_state(env.root)
    monkeypatch.setenv("WOWLAB_WOW_ROOT", str(env.root / "missing"))
    assert len(env.history()["books"]) == 1


def test_history_with_no_store_constructed(env: Env) -> None:
    assert env.history()["books"] == []
    assert "No price history yet" in env.run("market", "history", root=False).output


def test_history_text_shows_money_constructed(env: Env) -> None:
    env.put(FILE, auctionator_file({"Inventa": REALM_TABLE}))
    env.sync()
    out = env.run("market", "history", "g:15211:18", root=False).output
    assert "2026-01-01  low 2g 50s  high 2g 50s  1 on sale" in out
    assert "notes: --notes shows them" in out


def test_history_refuses_too_many_items_constructed(env: Env) -> None:
    result = env.run("market", "history", *[str(i) for i in range(51)], root=False)
    assert result.exit_code == 2


def test_money_is_written_by_one_rule_constructed() -> None:
    from wowlab_core.cli._cmd_market import _market_money

    assert [_market_money(c) for c in (0, 5, 123, 400, 10_003, 12_345_678)] == [
        "0c",
        "5c",
        "1s 23c",
        "4s",
        "1g 3c",
        "1,234g 56s 78c",
    ]
    assert _market_money(None) == "none"


def test_sync_text_says_what_was_not_read_constructed(env: Env) -> None:
    realm = {
        "1": {"h": {str(DAY): 10.5, "soon": 3}, "a": {str(DAY + 9): 1}, "seller": "x"},
        "2": 42,
        "3": item({DAY: 7}),
    }
    env.put(FILE, auctionator_file({"Inventa": cbor(realm), "Fakerealm": REALM_TABLE}))
    [f] = env.sync()["files"]
    counts = {r["realm"]: r for r in f["realms"]}["Inventa"]
    assert [counts[k] for k in ("skipped_items", "skipped_days", "days_without_high")] == [1, 1, 1]
    assert (counts["rounded"], counts["unknown_fields"]) == (1, 1)
    lines = env.run("market", "sync").output.splitlines()
    assert (
        "Inventa: 1 item not read, 1 day not read, 1 day with a low or a count but no high "
        "price, left out, 1 price rounded down to copper, 1 record field wowlab does not read"
    ) in lines
    # A realm read whole gets no such line; a count of zero is never said.
    assert not [line for line in lines if line.startswith("Fakerealm: ") and "not read" in line]
