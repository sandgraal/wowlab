# Probe from review of m22/02-spy-pvp-book; reproduces a Spy file that could not be read once being skipped by every later crew list
"""Fix round 1 of M22-02 keeps each Spy file's path, size and change time
in the `meta` row `spy_files` after a sync, and `crew list` and `crew
show` skip reading Spy's files while they are the same. The row is kept
even when a file could not be read (`files_unread`), as long as another
character's file was. A read that fails for a passing reason (here, a
permission the player then restores, which changes neither size nor
change time; on Windows, a file the client holds open while it writes) is
then never retried by `crew list` or `crew show`: what that file holds is
not taken until the file changes or the player runs `crew sync` by hand.

Expected: a sync with a file it could not read does not keep the stamps,
so the next list reads that file again.

Constructed (invented names, the test_crew_spy helpers). POSIX only: it
removes read permission. Positive control: after the permission is back,
`crew sync` by hand (which always reads) takes the player, so the file
itself is fine.
"""

# ruff: noqa: F811 - `make` is an imported fixture, requested by name

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "parser"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from _crew_build import KEY_A, T1, book, player
from test_crew_spy import SANDGRAAL, SPY_A, SPY_B, _put, _row, _spy_file
from test_crewdb import make  # noqa: F401 - the fixture

OTHER = SANDGRAAL.replace("Sandgraal-Rizzen", "Tyrone-Hamberglar")


def _book3() -> bytes:
    return book({KEY_A: player()}, schema=3, region="US", region_at=T1, matches=[])


def _keys(env: Any, *command: str) -> tuple[list[str], dict[str, Any]]:
    result = env.run("crew", "list", "--json")
    assert result.exit_code == 0, result.output
    report = json.loads(result.stdout)
    return [p["key"] for p in report["players"]], report["spy_sync"]


@pytest.mark.skipif(
    sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="removes read permission (POSIX, not root)",
)
def test_a_spy_file_unread_once_is_read_again_by_the_next_list_constructed(make: Any) -> None:
    env = make(_book3())
    _put(env, OTHER, _spy_file({SPY_B: _row(SPY_B)}))
    _put(env, SANDGRAAL, _spy_file({SPY_A: _row(SPY_A)}))
    path = env.flavor / SANDGRAAL
    path.chmod(0)
    try:
        keys, said = _keys(env)
        assert said["files_unread"] == 1 and SPY_B in keys and SPY_A not in keys, said
    finally:
        path.chmod(0o644)
    keys, said = _keys(env)
    assert SPY_A in keys, said
    # Positive control: the file reads, and a sync by hand takes the player.
    result = env.run("crew", "sync", "--json")
    assert result.exit_code == 0, result.output
    assert SPY_A in _keys(env)[0]
