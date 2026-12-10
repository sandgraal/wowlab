# Probe from review of m25/15-today-notes; reproduces Save a copy dropping profile save's client-running caveat, and a backup name that drops accented letters ("Ündead" -> "ndead").
"""Two defects in M25-15's "Save a copy of this character".

1. `profile save` exits 0 and says on stderr that it could not confirm the
   client was closed (SavedVariables on disk are as of the last logout or
   /reload). `runJson` hands that back as `note`; `copyConfirm` drops it, so
   the page says "Saved a copy" with no word that the copy may be stale.
   The positive control: the same run with no caveat still says "Saved".

2. `_backup_stem` replaces each non-ASCII letter with `-` and strips it,
   so an accented character name loses the letter instead of folding it
   to its base letter (profile names are ASCII-only, so a fold is needed;
   dropping the letter names the copy after someone else). The positive
   control: an ASCII folder is kept as it is.

Constructed: the profile report and the caveat text.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_ui_char_today as today

from wowlab_core import cli

home = today.home
server = today.server
forever = today.forever

CAVEAT = (
    "wowlab could not confirm the client was closed: SavedVariables on disk are as of "
    "its last logout or /reload, and the client overwrites them at its next logout, "
    "/reload or exit."
)


def _saved_status(server: Any, tmp_path: Path, stderr: str) -> dict[str, Any]:
    steps: list[dict[str, Any]] = [
        {"char_tab": True},
        {"today_click": "char-copy-button"},
        {"today_click": "char-copy-confirm"},
    ]
    scenario = today._with_today(server, steps, today.FULL)
    params = {"name": today.NAME, "subtree": [today.SUBTREE], "flavor": today.FLAVOR}
    scenario["runs"].append(
        {
            "command": list(today.SAVE),
            "params": params,
            "stdout": json.dumps(today._profile(today.NAME)),
            "stderr": stderr,
        }
    )
    return today._views(today._drive(tmp_path / "node", scenario))[-1]


def test_control_a_copy_with_no_caveat_says_saved(
    server: Any, forever: Path, tmp_path: Path
) -> None:
    saved = _saved_status(server, tmp_path, "")
    assert saved["copyStatus"].startswith("Saved a copy as the profile")


def test_a_copy_says_the_client_running_caveat(server: Any, forever: Path, tmp_path: Path) -> None:
    saved = _saved_status(server, tmp_path, CAVEAT)
    assert "could not confirm the client was closed" in saved["copyStatus"], saved["copyStatus"]


def test_control_an_ascii_folder_is_kept() -> None:
    assert cli._backup_stem("Labchard-Labrealme") == "Labchard-Labrealme"


def test_an_accented_name_keeps_its_letters() -> None:
    assert cli._backup_stem("Ündead") == "Undead"  # constructed
