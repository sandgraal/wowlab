# Probe from review of m22/12-addon-reads-more; reproduces `crew prices ²` failing with an uncaught ValueError instead of answering
"""CONSTRUCTED INPUT (L8, hostile case). `crew prices [ITEM]` takes an item's
name or number. `_price_rows` reads the typed text as a number when
`item.strip().isdigit()`, but `str.isdigit` is true for characters `int`
does not read (a superscript two, U+00B2), so `int(item)` raises
ValueError and the command ends in a traceback (exit 1) rather than an
answer. The Crew tab's Item box passes what was typed straight on. The
positive control is a plain number and an item's name, which both answer.

Every key, line and item name is invented."""

# ruff: noqa: F811 - `make` is an imported fixture, requested by name

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

TESTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TESTS / "parser"))
sys.path.insert(0, str(TESTS))

from _crew_build import KEY_A, book, player  # noqa: E402
from test_crewdb import make  # noqa: E402, F401 - the fixture

SUPERSCRIPT_TWO = chr(0x00B2)


def _book() -> bytes:
    trade = {
        "at": 1_795_640_000,
        "first": 1_795_640_000,
        "who": KEY_A,
        "text": "WTS [Invented Dust] 5g",
        "times": 1,
        "items": [{"id": 2091, "name": "Invented Dust"}],
    }
    return book({KEY_A: player()}, schema=4, reads={"trade": True}, matches=[], trades=[trade])


def test_a_number_and_a_name_answer_constructed(make: Any) -> None:
    env = make(_book())
    for typed in ("2091", "Invented Dust"):
        result = env.run("crew", "prices", typed)
        assert result.exit_code == 0, result.output
        assert "Invented Dust (item 2091): 5g" in result.output


def test_a_superscript_digit_answers_constructed(make: Any) -> None:
    env = make(_book())
    result = env.run("crew", "prices", SUPERSCRIPT_TWO)
    assert result.exception is None or isinstance(result.exception, SystemExit), repr(
        result.exception
    )
    assert result.exit_code == 0, result.output
