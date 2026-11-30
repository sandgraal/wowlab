# Probe from review of m22/12-addon-reads-more; reproduces `crew prices --json` printing more than the UI's 16 MiB output cap well inside the database's own Trade-line limit
"""CONSTRUCTED INPUT (L8, boundary case). The crew database keeps up to
`crewdb.MAX_CHAT_TRADES` (50,000) Trade-channel lines, each with up to
`crewchat.TRADE_MAX_ITEMS` (8) items. `crew prices --json` prints one row
per item of every line, and each row repeats the whole line's `text`
(up to 255 bytes) and its writer; the command has no limit of its own. The
Crew tab's "Show the Trade-channel prices" runs it through `wowlab ui`,
which stops a run that prints more than `ui.DEFAULT_OUTPUT_CAP_BYTES`
(16 MiB). So the button fails for a database a tenth of the way to its
limit. The positive control is a small database, which prints a report
the model reads back, under the cap.

Every key, line and item name is invented."""

# ruff: noqa: F811 - `make` is an imported fixture, requested by name

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

TESTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TESTS / "parser"))
sys.path.insert(0, str(TESTS))

from _crew_build import KEY_A, KEY_B, book, player  # noqa: E402
from test_crewdb import make  # noqa: E402, F401 - the fixture

from wowlab_core import crewchat, crewdb, ui  # noqa: E402

_ITEMS = [(1000 + i, f"Invented Thing {i}") for i in range(crewchat.TRADE_MAX_ITEMS)]


def _line(n: int) -> str:
    head = " ".join(f"[{name}] {i + 1}g" for i, (_, name) in enumerate(_ITEMS))
    text = f"WTS {head} pst {n} "
    return (text + "x" * 255)[:255]


def _fill(env: Any, lines: int) -> None:
    env.sync()
    items = json.dumps([[i, n] for i, n in _ITEMS])
    conn = sqlite3.connect(env.db(), isolation_level=None)
    try:
        conn.execute("BEGIN")
        for n in range(lines):
            conn.execute(
                crewdb._SQL_CHAT_TRADE_SET,
                (KEY_A if n % 2 else KEY_B, None, n + 1, n + 1, 1, _line(n), items),
            )
        conn.execute("COMMIT")
    finally:
        conn.close()


def _book() -> bytes:
    return book(
        {KEY_A: player(), KEY_B: player()},
        schema=4,
        reads={"trade": True},
        matches=[],
    )


def test_a_small_database_prints_under_the_cap_constructed(make: Any) -> None:
    env = make(_book())
    _fill(env, 50)
    result = env.run("crew", "prices", "--json")
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    assert report["lines_kept"] == 50 and len(report["rows"]) == 50 * len(_ITEMS)
    assert len(result.stdout.encode()) < ui.DEFAULT_OUTPUT_CAP_BYTES


def test_a_tenth_of_the_trade_limit_fits_the_ui_cap_constructed(make: Any) -> None:
    lines = crewdb.MAX_CHAT_TRADES // 10  # 5,000 of the 50,000 the database keeps
    env = make(_book())
    _fill(env, lines)
    result = env.run("crew", "prices", "--json")
    assert result.exit_code == 0, result.output
    size = len(result.stdout.encode())
    assert size < ui.DEFAULT_OUTPUT_CAP_BYTES, (
        f"{lines:,} Trade lines print {size:,} bytes, over the UI's "
        f"{ui.DEFAULT_OUTPUT_CAP_BYTES:,}-byte cap"
    )
