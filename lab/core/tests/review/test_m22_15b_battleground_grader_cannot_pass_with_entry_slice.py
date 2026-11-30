# Probe from review of m22/15b-real-pvp-slices; reproduces the strict-xfail battleground grader never passing once the Warsong Gulch entry slice is committed, even beside a slice with a kill.
"""`test_worldpvp_battleground_slice.py` collects every committed Forever log
with a zone line on a battleground map and asserts, for each, that the read
keeps a killing blow or a death. The branch commits
`macos-71139/.../WoWCombatLog-060727_055330.txt`, which enters Warsong Gulch
(map 489, `InstanceType` 3) and holds no line of the match. So when the
owner's real battleground slice with kills lands, the grader still fails on
the entry slice, and deleting the marker cannot activate it.

The grader's body is run with its `FIXTURES` pointed at a `tmp_path` tree.
The kill slice is CONSTRUCTED INPUT (`_world_lines`, the real beta log's
lines with invented players), standing in for the future real capture.
Positive control: the kill slice alone passes the grader's body.
"""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path
from types import ModuleType

import pytest

TESTS = Path(__file__).resolve().parents[1]
PARSER = TESTS / "parser"
REAL_FIXTURES = TESTS / "fixtures"
ENTRY_SLICE = REAL_FIXTURES / "macos-71139" / "forever" / "Logs" / "WoWCombatLog-060727_055330.txt"


def _grader(monkeypatch: pytest.MonkeyPatch, fixtures: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "m22_15b_bg_grader", PARSER / "test_worldpvp_battleground_slice.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "MAP_TABLE", REAL_FIXTURES / "wago" / "Map.1.60.1.71037.csv")
    monkeypatch.setattr(module, "FIXTURES", fixtures)
    return module


def _tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, with_entry: bool) -> Path:
    monkeypatch.syspath_prepend(str(PARSER))
    import _world_lines as w

    logs = tmp_path / "fixtures" / "kills-run" / "forever" / "Logs"
    logs.mkdir(parents=True)
    kill = w.log(
        w.zone(5, instance=489, name="Warsong Gulch", difficulty=0),
        w.you_hit(w.FOE_A, 10),
        w.you_kill(w.FOE_A, 11),
    )
    (logs / "WoWCombatLog-010101_000000.txt").write_bytes(kill)
    if with_entry:
        entry = tmp_path / "fixtures" / "macos-71139" / "forever" / "Logs"
        entry.mkdir(parents=True)
        shutil.copyfile(ENTRY_SLICE, entry / ENTRY_SLICE.name)
    return tmp_path / "fixtures"


@pytest.mark.parser
def test_positive_control_a_kill_slice_alone_passes_the_grader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    grader = _grader(monkeypatch, _tree(tmp_path, monkeypatch, with_entry=False))
    assert len(grader._battleground_logs(grader._maps())) == 1
    # The marker only acts under collection; called directly, the body passes.
    grader.test_a_real_battleground_slice_keeps_its_killing_blows_and_deaths()


@pytest.mark.parser
def test_the_entry_slice_beside_a_kill_slice_still_fails_the_grader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    grader = _grader(monkeypatch, _tree(tmp_path, monkeypatch, with_entry=True))
    assert len(grader._battleground_logs(grader._maps())) == 2
    with pytest.raises(AssertionError, match=r"WoWCombatLog-060727_055330\.txt: no killing blow"):
        grader.test_a_real_battleground_slice_keeps_its_killing_blows_and_deaths()
