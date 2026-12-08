"""Practice trends and goals stay quick at their bounds (M25-48).

CONSTRUCTED, hostile and boundary inputs (L8: labelled; no real file is
needed): a store at every bound read and graded by `log practice-trends`,
a log's worth of debuff lines crafted to make the uptime sweep redo its
work, and a target as long as a pasted page. Each is measured in process
time, so this file runs alone after the parallel pass (root conftest.py,
`SERIAL_FILES`).
"""

from __future__ import annotations

import time
from pathlib import Path

import platformdirs
import pytest
from typer.testing import CliRunner

from wowlab_core import cli, practice, practicestore, ui
from wowlab_core.practicestore import Goal, Named, PracticeNumbers, SavedSession, StoreFile

_BOUND = 10.0


def _name(k: int) -> str:
    return f"Invented Spell {k:04d} " + "x" * (practicestore.MAX_SPELL_TEXT - 20)


def _full_store() -> StoreFile:
    named = tuple(Named(name=_name(k), value=0.5) for k in range(practicestore.MAX_NAMED))
    numbers = PracticeNumbers(
        seconds=600.0,
        dps=100.0,
        gcd_busy=0.9,
        idle_share=0.1,
        pauses_per_minute=1.0,
        longest_pause=3.0,
        casts_per_minute=30.0,
        spells=named,
        cooldowns=named,
        buffs=named,
        debuffs=named,
    )
    sessions = tuple(
        SavedSession(
            id=k + 1,
            saved_at="2026-12-07T12:00:00Z",
            label="l" * practicestore.MAX_LABEL,
            character="Invented-Realm",
            log="WoWCombatLog-010126_000000.txt",
            segment=1,
            start="1/1/2026 00:00:00.000-4",
            end="1/1/2026 00:10:00.000-4",
            numbers=numbers,
        )
        for k in range(practicestore.MAX_SESSIONS)
    )
    # Goals on names no session has: every grade scans every name.
    goals = tuple(
        Goal(metric="uptime", spell=f"Missing {k}", target=0.5, set_at="2026-12-07T12:00:00Z")
        for k in range(practicestore.MAX_GOALS)
    )
    return StoreFile(next_id=practicestore.MAX_SESSIONS + 1, sessions=sessions, goals=goals)


def test_trends_of_a_store_at_every_bound_are_quick_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "userdata" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: data)
    practicestore.write(_full_store())
    size = (data / "practice.json").stat().st_size
    assert size < practicestore.MAX_STORE_BYTES
    began = time.process_time()
    result = CliRunner().invoke(cli.app, ["log", "practice-trends", "--json"])
    took = time.process_time() - began
    assert result.exit_code == 0, result.stderr
    report = cli.PracticeTrendsReport.model_validate_json(result.stdout)
    assert len(report.rows) == practicestore.MAX_SESSIONS
    assert all(len(r.grades) == practicestore.MAX_GOALS for r in report.rows)
    # The page reads the whole report through one run: it fits its cap.
    assert len(result.stdout.encode()) < ui.DEFAULT_OUTPUT_CAP_BYTES
    assert took < _BOUND, f"{took:.1f} s CPU for trends of a {size:,}-byte store"


def test_debuffs_crafted_to_redo_the_sweep_are_quick_constructed() -> None:
    """Each of `MAX_COMPANIONS` units has the debuff applied and removed,
    which keeps a stretch, then is first seen refreshed on a new unit (on
    since logging began), which takes back every stretch kept since; and
    every unit dies holding every one of `MAX_SPELLS` debuffs. Each stretch
    is kept and taken back once, each death drops its own debuffs once."""
    n = practice.MAX_COMPANIONS
    began = time.process_time()
    d = practice._Debuffs(0.0, 4.0 * n)
    d.log_start = 0.0
    for k in range(n // 2):
        t = 4.0 * k
        d.feed(172, "Corruption", f"U{k}", "applied", t)
        d.feed(172, "Corruption", f"U{k}", "removed", t + 1.0)
        if k % 50 == 49:
            d.feed(172, "Corruption", f"C{k}", "still_on", t + 2.0)
            d.feed(172, "Corruption", f"C{k}", "removed", t + 3.0)
    for spell in range(practice.MAX_SPELLS):
        d.feed(50_000 + spell, "Invented Curse", "BIG", "applied", 1.0)
    d.died("BIG", 2.0)
    out = d.done()
    took = time.process_time() - began
    assert out and out[0].on_before_log is True
    assert took < _BOUND, f"{took:.1f} s CPU for the debuff sweep at the pair bound"


def test_a_target_as_long_as_a_page_is_refused_at_once_constructed() -> None:
    began = time.process_time()
    for _ in range(1000):
        with pytest.raises(practicestore.PracticeStoreError):
            practicestore.parse_target("dps", "9" * 1_000_000)
    took = time.process_time() - began
    assert took < _BOUND, f"{took:.1f} s CPU for 1000 long targets"
