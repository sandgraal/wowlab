"""The chat the crew book keeps (M22-12), at the desk.

From its schema 4 the lab-addon's crew book holds, each behind its own
in-game switch (`reads`), whispers in and out, group invites and
Trade-channel lines that name an item link. `crewchat` reads them and holds
every entry to the bounds the addon writes (other players' text is hostile
input); `crewdb` keeps them (schema 10, after a copy); `crew show` shows a
player's, `crew prices` the prices Trade lines asked; `crew forget` takes a
player's out of the book, its backup, the database and every copy.

CONSTRUCTED INPUT, every byte, as in `test_crew_full_names.py`: crew books
from `parser/_crew_build.py`, inside a copy of the captured install
`fixtures/macos-70888/`, with the invented keys only. Every line and item
name is invented.
"""

# ruff: noqa: F811 - `make` is an imported fixture, requested by name

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest

from wowlab_core import crewbook, crewchat, crewdb, crewedit

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _crew_build import ACCOUNT, FLAVOR, KEY_A, KEY_B, KEY_C, T1, book, player
from test_crewdb import LIVE, Env, before_schema_10, make  # noqa: F401 - the fixture

GUID = "Player-9998-0000000A"
DUST = "Invented Dust"
CLOTH = "Invented Cloth"
W1 = T1 + 10
W2 = T1 + 20


def _whisper(at: int, who: str, text: str, direction: str = "in", **more: Any) -> dict[str, Any]:
    return {"at": at, "dir": direction, "who": who, "text": text, **more}


def _trade(
    at: int, who: str, text: str, items: list[tuple[int, str]], **more: Any
) -> dict[str, Any]:
    entry: dict[str, Any] = {"at": at, "first": at, "who": who, "text": text, "times": 1}
    entry["items"] = [{"id": i, "name": n} for i, n in items]
    entry.update(more)
    return entry


def _book4(**more: Any) -> bytes:
    """A schema 4 book with KEY_A and KEY_B, every chat switch on, and the
    lists given."""
    more.setdefault("reads", {"whispers": True, "invites": True, "trade": True})
    more.setdefault("matches", [])
    return book({KEY_A: player(), KEY_B: player()}, schema=4, **more)


def _chat_book() -> bytes:
    return _book4(
        whispers=[
            _whisper(W1, KEY_A, "want to duel?", guid=GUID),
            _whisper(W2, KEY_A, "sure, at the bridge", "out"),
            _whisper(W2, KEY_B, f"ask {KEY_A} about it"),  # names KEY_A
        ],
        invites=[{"at": W1, "who": KEY_A}, {"at": W2, "who": KEY_B}],
        trades=[
            _trade(
                W1, KEY_A, f"WTS [{DUST}] 5g each, [{CLOTH}] 75s", [(2091, DUST), (2589, CLOTH)]
            ),
            _trade(W2, KEY_B, f"WTB [{DUST}] paying 4g", [(2091, DUST)], times=3, first=W1),
        ],
    )


def _db(env: Env, sql: str, *args: Any) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(env.db())
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


# ─── the reader ──────────────────────────────────────────────────────────────


def test_the_reader_reads_schema_4_chat_constructed(make: Any) -> None:
    read = make(_chat_book()).book()
    assert read.schema_number == 4 and read.chat is not None
    chat = read.chat
    assert chat.reads == crewchat.CrewReads(whispers=True, invites=True, trade=True)
    assert [(w.at, w.dir, w.who) for w in chat.whispers] == [
        (W1, "in", KEY_A),
        (W2, "out", KEY_A),
        (W2, "in", KEY_B),
    ]
    assert chat.whispers[0].guid == GUID and chat.whispers[1].guid is None
    assert [i.who for i in chat.invites] == [KEY_A, KEY_B]
    assert chat.trades[1].times == 3 and chat.trades[1].first == W1
    assert [i.id for i in chat.trades[0].items] == [2091, 2589]
    assert chat.unread == 0 and chat.who_keys() == [KEY_A, KEY_B]


def test_every_switch_is_off_when_the_book_says_nothing_constructed(make: Any) -> None:
    read = make(book({KEY_A: player()}, schema=4, matches=[])).book()
    assert read.chat == crewchat.CrewChat()
    assert read.chat.reads == crewchat.CrewReads()  # all four false


def test_a_schema_3_book_has_no_chat_constructed(make: Any) -> None:
    read = make(book({KEY_A: player()}, schema=3, matches=[], whispers=[])).book()
    assert read.chat is None


@pytest.mark.parametrize(
    ("entry", "why"),
    [
        (_whisper(W1, KEY_A, "a\x1b[31mred"), "a control character"),
        (_whisper(W1, KEY_A, "a|cffff0000red"), "a |"),
        (_whisper(W1, KEY_A, chr(0x202E) + "reversed"), "a bidirectional override"),
        (_whisper(W1, KEY_A, "x" * 256), "more than 255 bytes"),
        (_whisper(W1, KEY_A, "é" * 128), "more than 255 bytes in characters"),
        (_whisper(W1, "nodash", "hi"), "a key with no realm"),
        (_whisper(W1, KEY_A, "hi", "sideways"), "a direction neither in nor out"),
        (_whisper("soon", KEY_A, "hi"), "a time that is not a number"),  # type: ignore[arg-type]
        ("not a table", "not a table"),
    ],
)
def test_an_entry_out_of_bounds_is_counted_never_read_constructed(
    make: Any, entry: Any, why: str
) -> None:
    """HOSTILE INPUT, constructed: a desk edit, a merge or another addon
    could put anything there."""
    read = make(_book4(whispers=[entry, _whisper(W2, KEY_B, "fine")])).book()
    assert read.chat is not None
    assert [w.text for w in read.chat.whispers] == ["fine"], why
    assert read.chat.unread == 1, why


def test_a_trade_line_with_too_many_items_or_none_is_left_out_constructed(make: Any) -> None:
    nine = [(n, f"Item {n}") for n in range(1, 10)]
    read = make(_book4(trades=[_trade(W1, KEY_A, "x", nine), _trade(W1, KEY_A, "y", [])])).book()
    assert read.chat is not None and read.chat.trades == [] and read.chat.unread == 2


def test_a_list_longer_than_the_addon_keeps_is_read_to_its_limit_constructed(make: Any) -> None:
    many = [{"at": W1 + n, "who": KEY_A} for n in range(crewchat.MAX_INVITES + 5)]
    read = make(_book4(invites=many)).book()
    assert read.chat is not None
    assert len(read.chat.invites) == crewchat.MAX_INVITES and read.chat.unread == 5
    assert read.chat.invites[0].at == W1 + 5  # the newest kept


# ─── what a Trade line asks ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "names", "want"),
    [
        (f"WTS [{DUST}] 5g", [DUST], [50_000]),
        (f"WTS [{DUST}] 5g 50s", [DUST], [55_000]),
        (f"WTS [{DUST}] 5g50s25c", [DUST], [55_025]),
        (f"[{DUST}] 1.5k", [DUST], [15_000_000]),
        (f"selling [{DUST}] for 20 gold", [DUST], [200_000]),
        (f"WTS [{DUST}] 5g each, [{CLOTH}] 75s", [DUST, CLOTH], [50_000, 7_500]),
        (f"WTS [{DUST}] [{CLOTH}] 75s", [DUST, CLOTH], [None, 7_500]),
        (f"50g [{DUST}]", [DUST], [500_000]),
        (f"WTS [{DUST}] pst", [DUST], [None]),
        (f"WTS [{DUST}] 2x", [DUST], [None]),
        (f"WTS [{DUST}] 99999999999g", [DUST], [None]),  # past the bound
    ],
)
def test_the_price_asked_for_each_item_constructed(
    text: str, names: list[str], want: list[int | None]
) -> None:
    items = [crewchat.CrewTradeItem(id=n + 1, name=name) for n, name in enumerate(names)]
    assert [a.copper for a in crewchat.asked(text, items)] == want


def test_a_line_says_whether_it_sells_or_buys_constructed() -> None:
    assert crewchat.side("WTS [x] 5g") == "sell"
    assert crewchat.side("WTB [x] 5g") == "buy"
    assert crewchat.side("[x] 5g") is None
    assert crewchat.side("WTS or WTB [x]") is None
    assert crewchat.money_words(55_025) == "5g 50s 25c"
    assert crewchat.money_words(7_500) == "75s"
    assert crewchat.money_words(12_345_678_900) == "1,234,567g 89s"


# ─── the database ────────────────────────────────────────────────────────────


def test_a_sync_keeps_the_chat_once_constructed(make: Any) -> None:
    env = make(_chat_book())
    outcome = env.sync()
    assert outcome.state == "synced" and outcome.plan is not None
    assert outcome.plan.messages_added == 3 + 2 + 2
    assert "7 messages added" in outcome.words
    assert _db(env, "SELECT count(*) FROM chat_whispers") == [(3,)]
    assert _db(env, "SELECT count(*) FROM chat_invites") == [(2,)]
    # Said once more in game: the same line, its count and last time raised.
    env.save(
        _book4(
            trades=[
                _trade(W2 + 60, KEY_B, f"WTB [{DUST}] paying 4g", [(2091, DUST)], times=4, first=W2)
            ]
        )
    )
    again = env.sync()
    assert again.plan is not None and again.plan.messages_added == 0
    assert _db(
        env, "SELECT first_at, last_at, times FROM chat_trades WHERE player_key = ?", KEY_B
    ) == [(W1, W2 + 60, 4)]
    assert _db(env, "SELECT count(*) FROM chat_whispers") == [(3,)]  # kept after the game's list


def test_a_schema_9_database_gains_the_chat_tables_after_a_copy_constructed(make: Any) -> None:
    env = make(_chat_book())
    env.sync()
    conn = sqlite3.connect(env.db(), isolation_level=None)
    try:
        conn.execute("BEGIN")
        before_schema_10(conn)
        conn.execute("PRAGMA user_version = 9")
        conn.execute("COMMIT")
    finally:
        conn.close()
    assert len(env.rows()) == 2  # the open migrates
    copy = env.db().with_name(env.db().name + ".before-schema-9")
    assert copy.exists()
    conn = sqlite3.connect(copy)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 9
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    finally:
        conn.close()
    assert not {"chat_whispers", "chat_invites", "chat_trades"} & names
    assert _db(env, "PRAGMA user_version") == [(crewdb.SCHEMA,)]
    env.save(_chat_book() + b"\r\n")  # a change, so the next sync reads it again
    assert env.sync().plan is not None
    assert _db(env, "SELECT count(*) FROM chat_whispers") == [(3,)]


def test_the_migration_statements_are_the_create_statements() -> None:
    created = [s for s in crewdb._SQL_CREATE if " chat_" in s]
    stepped = [crewdb._MIGRATIONS[k] for k in sorted(crewdb._MIGRATIONS) if k[0] == 9]
    assert created == stepped and len(created) == 8
    assert crewdb.SCHEMA >= 10


def test_a_row_out_of_bounds_in_the_database_is_never_shown_constructed(make: Any) -> None:
    """HOSTILE INPUT, constructed: a database edited by hand. A whisper or
    a Trade line that does not hold to the bounds is left out when read."""
    env = make(_chat_book())
    env.sync()
    conn = sqlite3.connect(env.db())
    try:
        conn.execute(
            "INSERT INTO chat_whispers (at, dir, player_key, text) VALUES (?, 'in', ?, ?)",
            (W2 + 1, KEY_A, "\x1b]0;owned\x07"),
        )
        conn.execute(
            "UPDATE chat_trades SET items = ? WHERE player_key = ?",
            (json.dumps([[2091, "a|cffbad"], ["x", DUST]]), KEY_A),
        )
        conn.commit()
    finally:
        conn.close()
    held = crewdb.chat_of(FLAVOR, ACCOUNT, KEY_A)
    assert [w.text for w in held.whispers] == ["sure, at the bridge", "want to duel?"]
    (trade,) = held.trades
    assert trade.items == []


# ─── the commands ────────────────────────────────────────────────────────────


def test_crew_show_gives_the_players_messages_constructed(make: Any) -> None:
    env = make(_chat_book())
    result = env.run("crew", "show", KEY_A, "--json")
    assert result.exit_code == 0, result.output
    messages = json.loads(result.stdout)["messages"]
    assert [w["text"] for w in messages["whispers"]] == ["sure, at the bridge", "want to duel?"]
    assert (messages["whispers_total"], messages["invites_total"], messages["trades_total"]) == (
        2,
        1,
        1,
    )
    (trade,) = messages["trades"]
    assert [(a["item_name"], a["copper"]) for a in trade["asked"]] == [
        (DUST, 50_000),
        (CLOTH, 7_500),
    ]
    assert trade["side"] == "sell"
    text = env.run("crew", "show", KEY_A)
    assert text.exit_code == 0, text.output
    for line in (
        "  Whispers: 2 kept",
        "they wrote: want to duel?",
        "you wrote: sure, at the bridge",
        "  Group invites from them: 1, the latest",
        "  Trade-channel lines: 1 kept",
        "(asks Invented Dust 5g, Invented Cloth 75s)",
    ):
        assert line in text.stdout, line


def test_crew_show_says_nothing_of_chat_for_a_player_with_none_constructed(make: Any) -> None:
    env = make(_book4())
    result = env.run("crew", "show", KEY_A)
    assert result.exit_code == 0, result.output
    assert "Whispers" not in result.stdout and "Trade-channel" not in result.stdout
    report = json.loads(env.run("crew", "show", KEY_A, "--json").stdout)
    assert report["messages"]["whispers"] == [] and report["messages"]["whispers_total"] == 0


def test_crew_show_escapes_a_hostile_whisper_constructed(make: Any) -> None:
    """A whisper the addon kept is printed through the escaping path: a
    character the bounds allow but a terminal could misread (a line
    separator, a zero-width joiner) is shown as its code."""
    env = make(
        _book4(whispers=[_whisper(W1, KEY_A, "one" + chr(0x2028) + "two" + chr(0x200D) + "three")])
    )
    result = env.run("crew", "show", KEY_A)
    assert result.exit_code == 0, result.output
    assert chr(0x2028) not in result.stdout and chr(0x200D) not in result.stdout


def test_crew_prices_lists_what_each_line_asked_constructed(make: Any) -> None:
    env = make(_chat_book())
    result = env.run("crew", "prices", "--json")
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    assert report["lines_kept"] == 2
    rows = [(r["item_name"], r["copper"], r["side"], r["who"]) for r in report["rows"]]
    assert rows == [
        (DUST, 40_000, "buy", KEY_B),
        (DUST, 50_000, "sell", KEY_A),
        (CLOTH, 7_500, "sell", KEY_A),
    ]
    one = json.loads(env.run("crew", "prices", "invented cloth", "--json").stdout)
    assert [r["item_id"] for r in one["rows"]] == [2589]
    by_number = json.loads(env.run("crew", "prices", "2091", "--json").stdout)
    assert {r["item_name"] for r in by_number["rows"]} == {DUST}
    text = env.run("crew", "prices")
    assert text.exit_code == 0, text.output
    assert "Trade-channel prices: 3 in 2 Trade lines wowlab keeps" in text.stdout
    assert f"  {DUST} (item 2091): 4g offered, buying, {KEY_B}" in text.stdout
    assert f"  {DUST} (item 2091): 5g asked, selling, {KEY_A}" in text.stdout
    # Always said, not only with --notes (domain review).
    assert "not an auction-house or market price" in text.stdout
    assert "said 3 times" in text.stdout


def test_crew_prices_with_no_book_says_so_constructed(make: Any) -> None:
    env = make(None)
    result = env.run("crew", "prices")
    assert result.exit_code == 0, result.output
    assert "not turned on" in result.stdout


# ─── forget ──────────────────────────────────────────────────────────────────


def _bak(env: Env) -> Path:
    return env.file.with_name("WowLab.lua.bak")


def test_forget_takes_their_chat_out_of_the_book_the_backup_the_database_and_copies_constructed(
    make: Any,
) -> None:
    env = make(_chat_book())
    _bak(env).write_bytes(env.data())
    env.sync()
    env.save(_chat_book() + b"\r\n")
    env.sync()  # a second sync keeps a daily copy holding them
    _bak(env).write_bytes(env.data())
    assert crewdb.copies(FLAVOR, ACCOUNT)
    result = env.run("crew", "forget", KEY_A, "--yes", "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["database_forgotten"] is True
    for data in (env.data(), _bak(env).read_bytes()):
        assert KEY_A.encode() not in data
        chat = crewbook.parse_book(data).chat
        assert chat is not None
        # KEY_B's whisper named KEY_A, so it went too; KEY_B's own trade stays.
        assert chat.whispers == [] and [i.who for i in chat.invites] == [KEY_B]
        assert [t.who for t in chat.trades] == [KEY_B]
        assert chat.reads.whispers is True  # the switches keep their bytes
    for f in [env.db(), *crewdb.copies(FLAVOR, ACCOUNT)]:
        assert KEY_A.encode() not in f.read_bytes(), f
    assert _db(env, "SELECT count(*) FROM chat_whispers") == [(0,)]
    assert _db(env, "SELECT player_key FROM chat_trades") == [(KEY_B,)]


def test_forget_of_someone_only_chat_names_constructed(make: Any) -> None:
    """A player the book never grouped with, only whispered: known to the
    forget by their chat alone, and taken out of it."""
    env = make(_book4(whispers=[_whisper(W1, KEY_C, "hello")]))
    assert KEY_C in crewedit.keys_held(env.data())
    env.sync()
    assert KEY_C in crewdb.holds(FLAVOR, ACCOUNT)
    result = env.run("crew", "forget", KEY_C, "--yes")
    assert result.exit_code == 0, result.output
    assert KEY_C.encode() not in env.data() and KEY_C.encode() not in env.db().read_bytes()


def test_forget_all_empties_the_chat_lists_and_keeps_the_switches_constructed(make: Any) -> None:
    env = make(_chat_book())
    out = crewedit.forget_all(env.data())
    chat = crewbook.parse_book(out).chat
    assert chat is not None
    assert (chat.whispers, chat.invites, chat.trades) == ([], [], [])
    assert chat.reads == crewchat.CrewReads(whispers=True, invites=True, trade=True)


def test_forget_refuses_a_chat_list_not_in_the_addons_shape_constructed(make: Any) -> None:
    """HOSTILE INPUT, constructed: a list keyed out of order cannot be
    edited safely, so nothing is changed."""
    env = make(_book4(whispers={2: _whisper(W1, KEY_A, "hi"), 1: _whisper(W1, KEY_B, "yo")}))
    with pytest.raises(crewedit.CrewEditError):
        crewedit.forget(env.data(), [KEY_A])
    result = env.run("crew", "forget", KEY_A, "--yes")
    assert result.exit_code != 0 and KEY_A.encode() in env.data()


def test_the_text_output_is_player_copy_constructed(make: Any) -> None:
    """The text of `crew show` with messages and of `crew prices` with its
    notes and `--help`: no ticket id, doc path, model name or constant."""
    from test_cli_player_copy import hits

    env = make(_chat_book())
    for args in (
        ("crew", "show", KEY_A),
        ("crew", "show", KEY_A, "--notes"),
        ("crew", "prices"),
        ("crew", "prices", "--notes"),
        ("crew", "prices", "--help"),
    ):
        result = env.run(*args)
        assert result.exit_code == 0, (args, result.output)
        assert hits(result.stdout) == [], args


# ─── fix round 1 (code, security and domain reviews) ─────────────────────────


def test_crew_prices_gives_each_line_once_and_its_items_by_place_constructed(make: Any) -> None:
    env = make(_chat_book())
    report = json.loads(env.run("crew", "prices", "--json").stdout)
    assert [line["who"] for line in report["lines"]] == [KEY_B, KEY_A]
    assert [r["line"] for r in report["rows"]] == [0, 1, 1]
    assert all("text" not in r for r in report["rows"])  # the text once, in `lines`
    assert (report["lines_matched"], report["limit"]) == (2, 500)
    assert "auction-house" in report["caveat"]
    one = json.loads(env.run("crew", "prices", "invented cloth", "--json").stdout)
    assert one["lines_matched"] == 1 and [line["who"] for line in one["lines"]] == [KEY_A]


def test_crew_prices_shows_the_newest_lines_up_to_its_limit_constructed(
    make: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wowlab_core.cli import _cmd_crew

    monkeypatch.setattr(_cmd_crew, "PRICES_SHOWN", 1)
    env = make(_chat_book())
    report = json.loads(env.run("crew", "prices", "--json").stdout)
    assert [line["who"] for line in report["lines"]] == [KEY_B]
    assert (report["lines_matched"], report["lines_kept"]) == (2, 2)
    text = env.run("crew", "prices").stdout
    assert "the newest 1 of the 2 shown" in text


@pytest.mark.parametrize("typed", [chr(0x00B2), chr(0x0665), "12345678901234567890"])
def test_an_item_typed_in_other_digits_is_a_name_constructed(make: Any, typed: str) -> None:
    env = make(_chat_book())
    result = env.run("crew", "prices", typed, "--json")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["rows"] == []


def test_a_price_in_another_scripts_digits_is_not_read_constructed() -> None:
    item = crewchat.CrewTradeItem(id=1, name="X")
    asked = crewchat.asked("WTS [X] " + chr(0x0665) + chr(0x0660) + "g", [item])
    assert asked[0].copper is None


def _put(env: Env, sql: str, *args: Any) -> None:
    conn = sqlite3.connect(env.db())
    try:
        conn.execute(sql, args)
        conn.commit()
    finally:
        conn.close()


_TRADE_INSERT = (
    "INSERT INTO chat_trades (player_key, guid, first_at, last_at, times, text, items)"
    " VALUES (?, ?, ?, ?, ?, ?, ?)"
)


@pytest.mark.parametrize(
    "args",
    [
        ("\x1b]0;x\x07-x", None, 1, 2, 1, "hi", "[]"),  # a key out of bounds
        (KEY_B, None, -5, 2**62, 1, "hi again", "[]"),  # times out of bounds
        (KEY_B, None, 1, 2, -7, "hi there", "[]"),  # a count out of bounds
    ],
)
def test_a_database_row_out_of_bounds_is_left_out_constructed(
    make: Any, args: tuple[Any, ...]
) -> None:
    """HOSTILE INPUT, constructed: a database edited by hand. A key, a
    time or a count out of the book's bounds leaves the row out."""
    env = make(_chat_book())
    env.sync()
    _put(env, _TRADE_INSERT, *args)
    report = json.loads(env.run("crew", "prices", "--json").stdout)
    assert report["lines_kept"] == 2


def test_a_hand_edited_guid_is_left_out_and_nested_items_do_not_crash_constructed(
    make: Any,
) -> None:
    env = make(_chat_book())
    env.sync()
    _put(
        env,
        "UPDATE chat_trades SET guid = ?, items = ? WHERE player_key = ?",
        chr(0x202E) + " evil",
        "[" * 200_000,
        KEY_A,
    )
    _put(env, "UPDATE chat_whispers SET guid = ? WHERE player_key = ?", "\x1b[31m", KEY_A)
    held = crewdb.chat_of(FLAVOR, ACCOUNT, KEY_A)
    assert held.trades[0].guid is None and held.trades[0].items == []
    assert all(w.guid is None for w in held.whispers)
    assert env.run("crew", "show", KEY_A).exit_code == 0
    assert crewdb._items_of("[" * 3000) == []  # under the length bound, too deep to read


@pytest.mark.parametrize(
    "hidden",
    [
        "I" + chr(0x200D) + KEY_A[1:],  # a zero-width joiner
        KEY_A[:3] + chr(0x00AD) + KEY_A[3:],  # a soft hyphen
        "".join(chr(ord(c) + 0xFEE0) if c.isalpha() else c for c in KEY_A),  # fullwidth
        KEY_A.replace("-", chr(0x2011)),  # a non-breaking hyphen
    ],
)
def test_an_invisible_or_look_alike_spelling_does_not_dodge_a_forget_constructed(
    make: Any, hidden: str
) -> None:
    """HOSTILE INPUT, constructed (security review): another player's line
    naming the forgotten player in a spelling the eye reads the same."""
    env = make(_book4(whispers=[_whisper(W1, KEY_B, f"ask {hidden} about it")]))
    env.sync()
    assert crewchat.names(f"ask {hidden} about it", [KEY_A])
    crewdb.forget(FLAVOR, ACCOUNT, [KEY_A])
    assert _db(env, "SELECT count(*) FROM chat_whispers") == [(0,)]
    assert crewedit.names_left(env.data(), [KEY_A])  # the book still names them


def test_the_lines_not_kept_are_said_by_shape_constructed(make: Any) -> None:
    env = make(
        _book4(
            chat_unkeyed=3,
            chat_names={"dashes": 2, "bare": 1, "invented": 9},
            chat_skipped=1,
        )
    )
    read = env.book().chat
    assert read is not None and read.names == {"bare": 1, "dashes": 2}
    for args in (("crew", "list"), ("crew", "show", KEY_A)):
        out = env.run(*args).stdout
        assert (
            "3 chat lines were not kept: the sender's name gave no key the crew book can match "
            "yet (a name with no realm or second name 1, a name with more than one - 2)."
        ) in out, args
        assert "1 chat line was not kept: the game marked a value secret." in out
    report = json.loads(env.run("crew", "list", "--json").stdout)
    assert len(report["chat_not_kept"]) == 2


def test_crew_show_prints_the_messages_once_and_says_when_there_are_none_constructed(
    make: Any,
) -> None:
    env = make(_chat_book())
    report = json.loads(env.run("crew", "show", KEY_A, "--json").stdout)
    assert not any("want to duel" in line for line in report["lines"])  # the page's lines
    assert any("want to duel" in line for line in report["message_lines"])
    out = env.run("crew", "show", KEY_A).stdout
    assert out.count("want to duel?") == 1


def test_crew_show_says_where_messages_come_from_when_none_are_kept_constructed(
    make: Any,
) -> None:
    none = make(_book4()).run("crew", "show", KEY_A).stdout
    assert "Messages: none kept." in none and "switches were on" in none


def test_crew_forget_help_says_it_reaches_the_chat_constructed(make: Any) -> None:
    env = make(_book4())
    out = " ".join(env.run_bare("crew", "forget", "--help").stdout.split())
    assert "It also removes their whispers, group invites and Trade-channel lines" in out
    assert "of another player that names them" in out
