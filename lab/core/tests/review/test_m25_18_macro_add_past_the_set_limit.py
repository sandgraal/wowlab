# Probe from review of m25/18-bindings-writer-apply; reproduces `macros fix --apply` writing more character macros than the client's set holds (30, LAB_FORMATS §7 as amended 2026-11-23).
"""`macro add` appends records with no check on how many the scope's file
already holds. The client's own counts are `MAX_CHARACTER_MACROS` 30 and
`MAX_ACCOUNT_MACROS` 120 (`docs/LAB_FORMATS.md` §7, amended 2026-11-23), and
account macros take indices 1 to 120 with character macros from 121: a
character file past 30, or an account file past 120, is a file the client
never writes, and what it does with the excess (drop it at load, or at the
logout rewrite, or number it into the other set's indices) is not known.

Constructed only in the proposal (our own format): the install is the
captured 70888 tree copied into `tmp_path` by the fixtures of
`test_cli_proposal_apply.py`, whose character file holds 29 macros. Nothing
reads or writes a real install.
"""

# ruff: noqa: F811  (fixtures imported by name)
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_cli_proposal_apply import (
    CHAR_MACROS,
    _proposal,
    flavor,  # noqa: F401
    idle,  # noqa: F401  (autouse: no client in the process table)
    run,
    user_data,  # noqa: F401  (autouse: user data in tmp_path)
)

from wowlab_core import wtfconfig

LIMIT = 30  # MAX_CHARACTER_MACROS, LAB_FORMATS §7 (2026-11-23); tests may name it


def _count(flavor: Path) -> int:
    return len(wtfconfig.parse_macros((flavor / CHAR_MACROS).read_bytes()).macros)


def _adds(n: int) -> list[dict[str, str]]:
    return [
        {"op": "macro add", "scope": "character", "name": f"probe {i}", "body": "/dance"}
        for i in range(n)
    ]


def test_positive_control_adding_up_to_the_limit_is_written(flavor: Path, tmp_path: Path) -> None:
    have = _count(flavor)
    assert have < LIMIT
    path = _proposal(tmp_path, *_adds(LIMIT - have))
    result = run("macros", "fix", "--apply", str(path), "--yes", "--json")
    assert result.exit_code == 0, (result.stdout, result.stderr)
    assert _count(flavor) == LIMIT


def test_adding_past_the_character_limit_is_refused(flavor: Path, tmp_path: Path) -> None:
    before = (flavor / CHAR_MACROS).read_bytes()
    have = _count(flavor)
    path = _proposal(tmp_path, *_adds(LIMIT + 1 - have))
    result = run("macros", "fix", "--apply", str(path), "--yes", "--json")
    assert result.exit_code != 0, f"wrote {_count(flavor)} character macros; the set holds {LIMIT}"
    assert (flavor / CHAR_MACROS).read_bytes() == before
