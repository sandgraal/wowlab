"""A held `crew sync` is confirmed by a plan and `--yes --expect=<pin>` (M22-07).

`crew list` and `crew show` sync the crew book by themselves, except a book
that is held: one wowlab put back (a restore, an undo, a merge) or one the
database was not filled from. A held sync is one yes or no on the plan it
shows, so it takes the confirm shape the other writes take: its plan run
(`--json`, no `--yes`, no answer) ends declined and its report names the
pin (`target_sha256`, the saved file as read, and `plan_sha256`, the plan's
counts); `--yes --expect=<pin>` syncs it only while both still hold, else
exit 3 and nothing synced. `wowlab ui` reads the shape from the tree and
offers the plan, then Confirm.

The installs are `test_crewdb.py`'s constructed ones (L8: a crew book is
graded on constructed records, ADR-0036), under a redirected home; nothing
reads or writes a real install.
"""

from __future__ import annotations

import json
from typing import Any

import typer
from test_crewdb import KEY_A, _older, _three, make

from wowlab_core import cli, ui

__all__ = ["make"]


def _held(make: Any) -> Any:
    """A book synced once, then put back through the write gate: held."""
    env = make(_three(met_a=4))
    env.sync()
    env.gate("restore 20261119-000000-abcd (WTF)", _older(env))
    assert env.sync().state == "held"
    return env


def _plan(env: Any) -> tuple[Any, dict[str, Any]]:
    run = env.run("crew", "sync", "--json", input="")
    return run, json.loads(run.stdout)


def test_the_plan_run_ends_declined_and_names_its_pin_constructed(make: Any) -> None:
    env = _held(make)
    before = env.db_sha()
    run, report = _plan(env)
    assert run.exit_code == 1
    assert run.stderr.strip().splitlines()[-1] == cli.CONFIRM_DECLINED
    assert report["sync"]["state"] == "declined"
    assert len(report["target_sha256"]) == 64 and len(report["plan_sha256"]) == 64
    assert env.db_sha() == before


def test_yes_with_the_plans_pin_syncs_constructed(make: Any) -> None:
    env = _held(make)
    _, report = _plan(env)
    pin = f"{report['target_sha256']}:{report['plan_sha256']}"
    done = env.run("crew", "sync", "--json", "--yes", f"--expect={pin}")
    assert done.exit_code == 0, done.output
    assert json.loads(done.stdout)["sync"]["state"] == "synced"
    assert env.rows()[KEY_A].met == 4  # never lowered
    assert env.sync().state == "unchanged"


def test_yes_alone_syncs_a_held_book_constructed(make: Any) -> None:
    env = _held(make)
    done = env.run("crew", "sync", "--yes")
    assert done.exit_code == 0, done.output
    assert env.sync().state == "unchanged"


def test_a_pin_of_another_plan_is_refused_and_nothing_synced_constructed(make: Any) -> None:
    env = _held(make)
    before = env.db_sha()
    _, report = _plan(env)
    stale = f"{'0' * 64}:{report['plan_sha256']}"
    refused = env.run("crew", "sync", "--json", "--yes", f"--expect={stale}")
    assert refused.exit_code == cli.EXIT_REFUSED
    assert "nothing was synced" in refused.stderr
    assert env.db_sha() == before
    assert env.sync().state == "held"


def test_a_pin_that_is_not_one_is_a_usage_error_constructed(make: Any) -> None:
    env = _held(make)
    bad = env.run("crew", "sync", "--yes", "--expect=not-a-pin")
    assert bad.exit_code == cli.EXIT_USAGE
    assert "target_sha256:plan_sha256" in bad.stderr


def test_a_book_that_is_not_held_syncs_and_names_no_pin_constructed(make: Any) -> None:
    env = make(_three(met_a=4))
    run = env.run("crew", "sync", "--json", input="")
    assert run.exit_code == 0, run.output
    report = json.loads(run.stdout)
    assert report["sync"]["state"] == "synced"
    assert report["target_sha256"] is None and report["plan_sha256"] is None


def test_the_ui_offers_a_held_sync_through_the_confirm_step() -> None:
    """The server reads the declined shape from the tree: `--yes` and
    `--expect` are the server's, and the pin fields the CLI exports."""
    leaf = ui._read_tree(typer.main.get_command(cli.app))[("crew", "sync")]
    assert leaf.excluded is None and leaf.confirm == "declined"
    assert leaf.pin == ("target_sha256", "plan_sha256") == cli.EXPECT_FIELDS[("crew", "sync")]
    assert "yes" not in leaf.params and "expect" not in leaf.params
    assert "adopt" in leaf.params


def test_the_ui_mints_confirm_from_a_held_plans_report_constructed(make: Any) -> None:
    env = _held(make)
    _, report = _plan(env)
    leaf = ui._read_tree(typer.main.get_command(cli.app))[("crew", "sync")]
    offer = ui._declined_offer(leaf, report)
    assert offer.marked and offer.pin == f"{report['target_sha256']}:{report['plan_sha256']}"
    assert f"--expect {report['target_sha256']}:{report['plan_sha256']}" in offer.note
    assert "nothing is synced" in offer.note
