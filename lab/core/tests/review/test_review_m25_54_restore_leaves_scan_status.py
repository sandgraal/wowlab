# Probe from review of m25/54-38-addons-table-extras; reproduces a confirmed restore dropping the scan's chips while the status line still reports the scan's flags
"""Constructed, as labelled: the Addons table's scan, then Restore all
addons planned and confirmed (the restore's replies are constructed, as in
`test_ui_addons_table`'s restore tests).

After the confirmed `profile apply` the page drops the flavor's scan, so no
row carries a scan chip any more; the status line above the table still
says "Scanned N addons ...: M addons with flags.", a claim about a scan the
page has just thrown away. Positive control: the scan's chip is drawn after
the click, and is gone after the restore."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import test_ui_addons_table as t

both = t.both
home = t.card.home
server = t.server

_NAME = "addons-20261202-110000"


def _flag_chip(view: dict[str, Any]) -> bool:
    return any("flagged" in c[0] for c in t._row(view, t.BETA, "DBM-Brawlers")["chips"])


def test_a_restore_drops_the_scan_and_its_status_line_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = t._scan_scenario(
        server,
        [
            {"addons_scan": t.BETA},
            {"addons_do": "Restore all addons…"},
            {"addons_plan": 0},
            {"addons_confirm": True},
        ],
    )
    t._hold(scenario, t.PROFILES, {}, t._ran({}, t._profiles()))
    plan = {
        "exit_code": 0,
        "timed_out": False,
        "truncated": False,
        "outcome": {"text": "The plan is shown; nothing was changed.", "alert": False},
        "stdout": '{"dry_run": true, "applied": false}',
        "stderr": "",
        "confirm": {
            "stage": "plan",
            "token": "constructed-token",
            "plan_lines": ["replace Interface/AddOns/DBM-Brawlers/DBM-Brawlers.toc"],
            "label": "Apply the profile",
            "note": "",
        },
    }
    t._hold(scenario, t.APPLY, {"name": _NAME}, plan)
    t._hold(
        scenario, t.APPLY, {"name": _NAME}, t._done({"applied": True}), confirm="constructed-token"
    )
    out = t._drive(tmp_path / "node", scenario)
    scanned = t._addons(out, 1)
    # Positive control: the click drew the chip and said so.
    assert _flag_chip(scanned)
    assert scanned["status"].startswith("Scanned ")
    done = out["steps"][-1]["addons"]
    # The restore dropped the scan: no chip.
    assert not _flag_chip(done)
    # The defect: the status line still reports the dropped scan's flags.
    assert not done["status"].startswith("Scanned "), done["status"]
