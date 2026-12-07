# Probe from review of m25/09-crew-paging; reproduces "Fetch portraits" asking on after Blizzard refused, because the real refusal prints a JSON error object.
"""The Crew tab's "Fetch portraits for this page" stops at "the first reply
with no report". The branch's own test feeds a refusal with empty stdout,
but the page always runs `blizzard fetch` with `--json`, and with `--json`
the real command prints its error as a JSON object on stdout
(`test_cli_blizzard.py::test_refused_credentials_are_one_line_with_no_secret_constructed`:
`json.loads(done.stdout)["message"]` holds "refused the client ID and
secret"). `runJson(..., partial=true)` returns that object as `data`, so
the page takes it for a report and asks for every remaining player.

CONSTRUCTED INPUT: `test_ui_crew_portraits_page.py`'s constructed book and
stand-in for the two `blizzard` commands; no request reaches Blizzard and
nothing reads or writes a real install.

Positive control: the stand-in's empty-stdout refusal (the branch's own
`REFUSED`) stops the run at KEY_C, so only the shape of the reply differs.
"""

# ruff: noqa: F811 - `crew_at` is test_ui_crew's fixture, imported and requested by name

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "parser"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_ui_crew_portraits_page as portraits
from _crew_build import KEY_A, KEY_B, KEY_C
from test_ui_crew import crew_at  # noqa: F401 - the fixture

MESSAGE = (
    "Blizzard refused the client ID and secret wowlab has; check them at "
    "develop.battle.net and run `wowlab blizzard login` again"
)
# What the real `blizzard fetch --json` prints for refused credentials: the
# CLI's JSON error object on stdout, the same words on stderr, exit 1.
REAL_REFUSED = {
    "code": 1,
    "stdout": json.dumps(
        {"kind": "CliError", "message": MESSAGE, "exit_code": 1, "notes": []}, indent=2
    ),
    "stderr": f"wowlab: {MESSAGE}\n",
}


def _asked(refused: dict[str, Any], crew: Any, tmp_path: Path, mp: pytest.MonkeyPatch) -> list[str]:
    answers = {
        "status": json.dumps({"configured": True, "credentials_path": "<HOME>/x", "setup": None}),
        "fetch": {KEY_C: refused},
        "missing": portraits.NOT_FOUND,
    }
    _landing, _opened, fetched = portraits._drive(
        crew,
        tmp_path,
        [{"side_open": "crew-friends-open"}, {"crew_click": "crew-portraits"}],
        answers,
        mp,
    )
    return [
        b["params"]["name"]
        for b in portraits._blizzard(fetched)
        if b["command"] == ["blizzard", "fetch"]
    ]


def test_control_an_empty_stdout_refusal_stops_the_run(
    crew_at: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    crew = crew_at(portraits._book())
    assert _asked(portraits.REFUSED, crew, tmp_path, monkeypatch) == [KEY_A, KEY_B, KEY_C]


def test_the_real_refusal_shape_stops_the_run(
    crew_at: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    crew = crew_at(portraits._book())
    names = _asked(REAL_REFUSED, crew, tmp_path, monkeypatch)
    assert names == [KEY_A, KEY_B, KEY_C], (
        f"{len(names)} fetches: the run asked on after a refusal printed as JSON"
    )
