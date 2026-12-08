"""Update and Update all on the Addons table (M25-25, ADR-0043 (3), (6)).

The page is driven under Node with the Addons table's harness
(`test_ui_addons_table.py`, over the patch-day card's and the Account tab's),
fed what the real CLI printed through the real server for the table. The
replies to `addons updates`, `addons install`, `addons update` and `addons
pin` are constructed, as each test id says: a real run of them would ask
GitHub, and no test reaches the network (ADR-0012). The server's own part,
which commands it offers and through which step, is the real server's.
Nothing reads or writes a real install, and no confirmed run reaches the
CLI.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import test_ui_addons_table as table
from test_ui_explorer import _run, _send

both = table.both
home = table.home
server = table.server
no_env_flavor = table.no_env_flavor

BETA = table.BETA
UPDATES = ["addons", "updates"]
INSTALL = ["addons", "install"]
UPDATE = ["addons", "update"]
PIN = ["addons", "pin"]
ROW = "DBM-Brawlers"
TAG = "v1.2.0"
ZIP = "DBM-Brawlers-v1.2.0.zip"
TOKEN = "constructed-token"


def _check() -> dict[str, Any]:
    """Constructed: `addons updates --json` for the row, a newer release
    with one zip and a file that is not one."""
    release = {
        "tag": TAG,
        "name": None,
        "prerelease": False,
        "published_at": "2026-12-01T00:00:00Z",
        "page_url": None,
        "assets": [
            {
                "name": ZIP,
                "size": 1234,
                "content_type": "application/zip",
                "download_url": "https://github.com/o/r/releases/download/v1.2.0/" + ZIP,
                "download_refused": False,
                "sha256": None,
            },
            {
                "name": "release.json",
                "size": 10,
                "content_type": "application/json",
                "download_url": "https://github.com/o/r/releases/download/v1.2.0/release.json",
                "download_refused": False,
                "sha256": None,
            },
        ],
    }
    return {
        "flavor_folder": BETA,
        "source": "github",
        "key_used": False,
        "requests": 1,
        "checks": [
            {
                "folders": [ROW],
                "installed": ["1.1.0"],
                "repo": {"repo": "o/r", "found_by": "toc", "directive": "X-Website"},
                "state": "differs",
                "status": 200,
                "latest": release,
                "releases": [release],
            }
        ],
        "notes": [],
    }


PLAN_LINES = [
    "From github.com/o/r, release v1.2.0 (DBM-Brawlers-v1.2.0.zip): 1,234 bytes, 2 files "
    "(40 bytes unpacked):",
    "  update    DBM-Brawlers  1.1.0 -> 1.2.0  [0 added, 1 replaced, 1 deleted, 1 unchanged]",
    "Files:",
    "  replace  Interface/AddOns/DBM-Brawlers/DBM-Brawlers.toc  (20 bytes)",
    "  delete   Interface/AddOns/DBM-Brawlers/Old.lua",
]


def _plan(report: dict[str, Any]) -> dict[str, Any]:
    """Constructed: the server's reply to a declined plan run, with its token."""
    return {
        "exit_code": 1,
        "timed_out": False,
        "truncated": False,
        "outcome": {"text": "This is the plan; nothing was changed.", "alert": False},
        "stdout": json.dumps(report),
        "stderr": "\n".join([*PLAN_LINES, "Nothing was changed."]),
        "confirm": {
            "stage": "plan",
            "token": TOKEN,
            "plan_lines": PLAN_LINES,
            "note": "Confirm runs it with --yes and --expect a:b.",
            "label": "Confirm",
        },
    }


def _install_report(written: bool = False) -> dict[str, Any]:
    return {
        "flavor_folder": BETA,
        "sources": [],
        "changes": [
            {
                "path": f"Interface/AddOns/{ROW}/Old.lua",
                "change": "delete",
                "size": None,
                "before_sha256": "0" * 64,
                "after_sha256": None,
                "changed_locally": False,
            }
        ],
        "skipped": [],
        "requests": 1,
        "downloads": 1,
        "archive_sha256": "a" * 64,
        "plan_sha256": "b" * 64,
        "written": written,
        "transaction": "20261207-0123abcd" if written else None,
        "notes": [],
    }


def test_update_asks_github_then_plans_a_release_and_confirms_it_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = table._scenario(
        server,
        [
            {"addons_do": "Update…", "row": ROW},
            {"addons_plan": 0},
            {"addons_confirm": True},
        ],
    )
    updates_params = {"flavor": BETA, "folders": [ROW]}
    install_params = {"flavor": BETA, "addon": ROW, "tag": TAG, "asset": ZIP}
    table._hold(scenario, UPDATES, updates_params, table._ran({}, _check()))
    table._hold(scenario, INSTALL, install_params, _plan(_install_report()))
    table._hold(
        scenario, INSTALL, install_params, table._done(_install_report(True)), confirm=TOKEN
    )
    out = table._drive(tmp_path / "node", scenario)
    opened, planned, confirmed = out["steps"][1:4]
    act = opened["addons"]["act"]
    assert not act["hidden"]
    assert act["heading"] == f"Update {ROW}"
    assert "asks GitHub for its latest releases now, and only now" in act["words"]
    # GitHub is asked when Update… is pressed, for that addon only.
    assert table._bodies(opened) == [{"command": UPDATES, "params": updates_params}]
    assert act["status"] == (
        "Installed: 1.1.0. Latest release: v1.2.0. Its version differs from the latest release."
    )
    # A choice per zip of the release (release.json is not one), and the pins.
    assert act["pick"] == [
        f"Install {TAG}: {ZIP}",
        "Pin it at its version, so Update all leaves it alone",
        "Unpin it",
    ]
    assert not act["planHidden"]
    # The plan view: the server's plan lines and its Confirm.
    assert table._bodies(planned) == [{"command": INSTALL, "params": install_params}]
    act = planned["addons"]["act"]
    assert act["planLines"] == "\n".join(PLAN_LINES)
    assert "1.1.0 -> 1.2.0" in act["planLines"]
    assert "delete   Interface/AddOns/DBM-Brawlers/Old.lua" in act["planLines"]
    assert not act["confirmHidden"]
    assert act["confirm"] == "Confirm"
    assert act["note"] == "Confirm runs it with --yes and --expect a:b."
    # Confirm: the plan's command and parameters, and the server's token.
    assert table._bodies(confirmed)[0] == {
        "command": INSTALL,
        "params": install_params,
        "confirm": TOKEN,
    }
    assert confirmed["addons"]["act"]["status"] == "Done: the change is written."


def test_update_all_plans_every_update_through_the_confirm_step_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = table._scenario(server, [{"addons_do": "Update all…"}, {"addons_plan": 0}])
    params = {"flavor": BETA, "all_folders": True}
    report = dict(_install_report(), archive_sha256=None)
    report["skipped"] = [{"folders": ["Questie"], "repo": "Questie/Questie", "reason": "pinned"}]
    table._hold(scenario, UPDATE, params, _plan(report))
    out = table._drive(tmp_path / "node", scenario)
    opened, planned = out["steps"][1:3]
    act = opened["addons"]["act"]
    assert act["heading"] == "Update all addons"
    assert (
        "Pinned addons, ones changed since wowlab installed them, and ones wowlab did not "
        "install (by hand or another app) are left alone" in (act["words"])
    )
    assert table._bodies(opened) == []  # nothing is asked before the plan
    assert table._bodies(planned) == [{"command": UPDATE, "params": params}]
    assert planned["addons"]["act"]["planLines"] == "\n".join(PLAN_LINES)
    assert not planned["addons"]["act"]["confirmHidden"]


def test_pinning_runs_at_once_and_says_so_constructed(
    server: Any, both: Path, tmp_path: Path
) -> None:
    scenario = table._scenario(server, [{"addons_do": "Update…", "row": ROW}, {"addons_plan": 1}])
    table._hold(scenario, UPDATES, {"flavor": BETA, "folders": [ROW]}, table._ran({}, _check()))
    pinned = {
        "flavor_folder": BETA,
        "folder": ROW,
        "pinned": True,
        "changed": True,
        "pins": [{"folder": ROW, "version": "1.1.0", "pinned_at": "2026-12-07T00:00:00+00:00"}],
    }
    table._hold(scenario, PIN, {"flavor": BETA, "addon": ROW}, table._ran({}, pinned))
    out = table._drive(tmp_path / "node", scenario)
    picked = out["steps"][2]
    assert table._bodies(picked) == [{"command": PIN, "params": {"flavor": BETA, "addon": ROW}}]
    act = picked["addons"]["act"]
    assert act["status"] == "Pinned: Update all leaves it alone."
    assert act["confirmHidden"]


def test_the_server_offers_install_and_update_only_through_the_confirm_step(
    server: Any,
) -> None:
    listed = _send(server, "GET", "/api/commands").json()["commands"]
    for path in (INSTALL, UPDATE):
        [command] = [c for c in listed if c["path"] == path]
        assert not command["excluded"]
        assert command["confirm"], path
    [pin] = [c for c in listed if c["path"] == PIN]
    assert not pin["excluded"]


def test_the_server_refuses_an_archive_file_from_the_page(server: Any) -> None:
    reply = _run(server, INSTALL, {"file": "/tmp/any.zip", "flavor": BETA})
    assert reply.status == 403, reply.body[:300]
    listed = _send(server, "GET", "/api/commands").json()["commands"]
    [command] = [c for c in listed if c["path"] == INSTALL]
    [param] = [p for p in command["params"] if p["name"] == "file"]
    assert "never a file's path" in str(param)
