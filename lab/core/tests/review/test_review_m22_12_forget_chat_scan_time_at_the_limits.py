# Probe from review of m22/12-addon-reads-more (round 2); reproduces `_forget_chat`'s new prefilter costing about 8.5 s per database file at the chat limits, slower than the 3.1 s scan it was meant to cut
"""CONSTRUCTED INPUT (L8, boundary case). A forget reads every kept
whisper and Trade line (`crewdb.MAX_CHAT_WHISPERS` + `MAX_CHAT_TRADES`,
150,000 at the limits) in each database file it rewrites: the database
and every copy that has the chat tables. Fix round 1 put
`crewchat.name_fold(text)` in front of `crewchat.names` as "the cheap test
first", but `name_fold` is a Python loop over every character with an NFKC
normalisation per character. Measured in review on an idle Apple-silicon
machine: 8.49 s for one key (`name_fold` alone 8.36 s over the 150,000
texts; `crewbook.fold` 0.32 s), against 3.12 s for the same scan before
the fix round. For plain ASCII text `name_fold` is the case-folded text
without spaces and apostrophes, which C-level string methods give at once.

The positive control: a line of another player that names the forgotten
key is still dropped, and one that does not is kept. CPU time, not wall
clock, against a budget near the scan's cost before the fix round.
Every key and line is invented."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from wowlab_core import crewdb

BUDGET_S = 3.0
KEY = "Inventeda-Fakerealm"
_WORDS = "wts wtb selling buying lf need cheap fast pst gold enchant boost run tank heal dps now"


def _db(path: Path, whispers: int, trades: int) -> sqlite3.Connection:
    conn = sqlite3.connect(path, isolation_level=None)
    for statement in crewdb._SQL_CREATE:
        conn.execute(statement)
    text = (_WORDS + " ") * 4
    conn.execute("BEGIN")
    for i in range(whispers):
        conn.execute(
            crewdb._SQL_CHAT_WHISPER_INSERT,
            (1_795_640_000 + i, "in", f"Other{i % 5000}-Fakerealm", None, f"{i} {text}"[:250]),
        )
    for i in range(trades):
        conn.execute(
            crewdb._SQL_CHAT_TRADE_SET,
            (
                f"Other{i % 5000}-Fakerealm",
                None,
                1,
                2,
                1,
                f"{i} [Invented Dust] {text}"[:250],
                "[]",
            ),
        )
    conn.execute(
        crewdb._SQL_CHAT_WHISPER_INSERT,
        (1_795_000_000, "in", "Otherx-Fakerealm", None, f"ask {KEY} about it"),
    )
    conn.execute("COMMIT")
    return conn


def _texts(conn: sqlite3.Connection) -> list[str]:
    return [str(r[0]) for r in conn.execute("SELECT text FROM chat_whispers")]


def test_a_line_naming_the_key_is_dropped_and_others_kept(tmp_path: Path) -> None:
    conn = _db(tmp_path / "small.sqlite", 20, 20)
    try:
        conn.execute("BEGIN")
        crewdb._forget_chat(conn, [KEY])
        conn.execute("COMMIT")
        texts = _texts(conn)
        assert len(texts) == 20 and not any(KEY in t for t in texts)
    finally:
        conn.close()


def test_the_scan_at_the_limits_fits_the_budget(tmp_path: Path) -> None:
    conn = _db(tmp_path / "full.sqlite", crewdb.MAX_CHAT_WHISPERS, crewdb.MAX_CHAT_TRADES)
    try:
        conn.execute("BEGIN")
        started = time.process_time()
        crewdb._forget_chat(conn, [KEY])
        took = time.process_time() - started
        conn.execute("ROLLBACK")
    finally:
        conn.close()
    assert took < BUDGET_S, f"{took:.2f} s of CPU for one forget of one database file"
