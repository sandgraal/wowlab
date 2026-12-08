# Probe from review of m25/25-addon-install; reproduces a folder the plan says it removes left behind, empty, under Interface/AddOns/.
"""LAB_PLAN §6.11 (amended 2026-12-07, M25-25): "A folder an earlier install
from the same repository put in, which the release no longer holds, is
removed". The plan shows `remove QuestieDB` and the done line says
"removed QuestieDB", but `_walk` only deletes the folder's files through
the gate; the folder itself (and any subfolder) stays, empty, so the game
folder still lists a `QuestieDB` addon folder with no TOC.

Positive control: an install that adds a folder and is undone leaves no
folder behind (the gate removes the folders it created), so an empty
leftover is not how the gate treats folders elsewhere.

Constructed: the captured tree copied into `tmp_path` with a Questie folder
added, and GitHub replayed, through `test_cli_addons_install`'s fixtures.
Nothing reads or writes a real install; no socket is opened.
"""

# ruff: noqa: F811  (fixtures imported by name)
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_cli_addons_install import (
    ADDONS,
    NEW,
    Server,
    _flavor,
    _ok,
    _report,
    _serve,
    game,  # noqa: F401
    github,  # noqa: F401
    idle,  # noqa: F401
    no_network,  # noqa: F401
)


def test_positive_control_an_undone_add_leaves_no_folder(game: Path, github: Server) -> None:
    _ok("addons", "install", "Questie", "--yes")
    assert (_flavor(game) / ADDONS / "QuestieDB").is_dir()
    _ok("undo", "--yes")
    assert not (_flavor(game) / ADDONS / "QuestieDB").exists()


@pytest.mark.xfail(
    strict=True, reason="guard deletes files, not folders; folder removal is a follow-up ticket"
)
def test_a_folder_the_plan_removes_is_gone(game: Path, github: Server) -> None:
    _ok("addons", "install", "Questie", "--yes")
    without_db = {k: v for k, v in NEW.items() if not k.startswith("QuestieDB")}
    without_db["Questie/Questie.lua"] = b"-- 12.16.1\n"
    _serve(github, without_db)
    report = _report(_ok("addons", "install", "Questie", "--yes", "--json"))
    assert {f.folder: f.change for f in report.sources[0].folders}["QuestieDB"] == "remove"
    left = _flavor(game) / ADDONS / "QuestieDB"
    assert not left.exists(), f"left behind: {left.name}/ holding {sorted(left.iterdir())}"
