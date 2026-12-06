"""The M16-87 test gaps the M24 wave review named (M25-29).

docs/handoffs/M24-review.md, follow-ups: "M16-87 test gaps: a dry run with a
damaged journal, and a CLI `--into-flavor` with a renamed account plus
another skipped file. Probes showed both behave correctly." These tests pin
that behaviour; they change nothing in `guard.py` (load-bearing, ADR-0013).

1. A whole dry-run restore whose journal holds a damaged record plans as if
   no record named a temp (`guard._Transaction._journal_records`, M16-109):
   it raises nothing, holds nothing back, writes nothing into the install
   or the journal, and the commit it plans is refused on enter, before
   anything is written.
2. `wowlab snap restore <id> --into-flavor <renamed folder>` whose target
   holds the account folder under another name, with a journaled temp in
   the snapshot and a changed `RareScanner.lua.bak` (an Edit "no" file the
   command skips, so it restores the rest by name): the dry run and the
   commit report the temp as skipped, the commit succeeds, the temp is
   written at neither spelling, the `.bak` is left alone and the rest is
   restored into the mapped account folder.

Constructed (L8 boundary cases): the captured tree as `test_cli.py` builds
it (copied into `tmp_path`, the user data directory redirected, the process
table a fake), a write whose temp is left on disk and journaled (the round-2
helper), a journal record overwritten with bytes that are not JSON, a
renamed flavor folder and account folder, edited copies of captured files.
Nothing reads or writes a real install.
"""

# ruff: noqa: F811  (fixtures imported from test_cli are requested by name)
from __future__ import annotations

from pathlib import Path

import pytest
from test_cli import (
    ACCOUNT,
    BAK,
    SYNDICATOR,
    _flip_syndicator,
    _json,
    _state,
    flavor,  # noqa: F401
    idle,  # noqa: F401  (autouse: no client in the process table)
    ok,
    replayed,  # noqa: F401  (autouse: recorded game data only)
    root,  # noqa: F401
    run,
    user_data,  # noqa: F401
)
from test_guard_restore_temps_m16_87_round2 import (
    CONFIG,
    _discovered,
    _flip_syndicator_at,
    _leave_a_journaled_temp,
    _raw,
    _snapshot_of,
)

from wowlab_core import cli, guard
from wowlab_core.snapshot import Manifest, default_store_path

LAUNCH = "_classic_"  # constructed: the name the launch rename gives the folder (L6: test data)
NEW_ACCOUNT = "90000002#1"  # constructed: the target's renamed account folder

# ─── 1. a dry run with a damaged journal ─────────────────────────────────────


def _journal_bytes() -> dict[str, bytes]:
    journal = default_store_path() / "journal"
    return {p.name: p.read_bytes() for p in sorted(journal.iterdir()) if p.is_file()}


def test_constructed_a_whole_dry_run_with_a_damaged_journal_plans_and_writes_nothing(
    root: Path, flavor: Path
) -> None:
    fl = _discovered(root)
    temp, record_id = _leave_a_journaled_temp(fl, CONFIG, "leaves")
    snap = _snapshot_of(fl)
    assert any(e.path.endswith("/" + temp) for e in snap.entries), "positive control"
    (flavor / temp).unlink()  # gone since, as a later change's cleanup removes it
    _flip_syndicator(flavor)  # a real change for the restore to make
    damaged, _ = _raw(record_id)
    damaged.write_bytes(b"{ constructed: not a journal record\n")
    with pytest.raises(guard.GuardError, match="damaged"):
        guard.history()  # positive control: the journal really is damaged
    install_before = _state(root)
    journal_before = _journal_bytes()

    with guard.transaction(fl, label="plan", dry_run=True) as tx:
        tx.restore(snap.id)
        planned = {p.path for p in tx.plan}
        held_back = tx.held_back

    # With no record readable, nothing names the temp: the dry run plans it
    # like any other entry (M16-109: it writes nothing; the commit is refused).
    assert held_back == ()
    assert SYNDICATOR in planned, "positive control: the real change is planned"
    assert temp in planned, "a dry run that cannot read the journal holds nothing back"
    assert _state(root) == install_before, "a dry run writes nothing into the install"
    assert _journal_bytes() == journal_before, "nor into the journal"

    with (
        pytest.raises(guard.GuardError, match="damaged"),
        guard.transaction(fl, label="commit") as tx,
    ):
        tx.restore(snap.id)
    assert _state(root) == install_before, "the commit is refused before any write"
    assert not (flavor / temp).exists()
    assert _journal_bytes() == journal_before, "and journals nothing"


# ─── 2. --into-flavor, a renamed account and another skipped file ────────────


def test_constructed_into_flavor_with_a_renamed_account_and_a_skipped_bak_commits(
    root: Path, flavor: Path
) -> None:
    temp, _ = _leave_a_journaled_temp(_discovered(root), SYNDICATOR, "leaves")
    assert f"/{ACCOUNT}/" in f"/{temp}", "positive control: the temp is under the account"
    snap = Manifest.model_validate_json(ok("snap", "create", "-m", "constructed", "--json").stdout)
    assert any(e.path.endswith("/" + temp) for e in snap.entries), "the snapshot holds the temp"
    saved = (flavor / SYNDICATOR).read_bytes()

    launch = root / LAUNCH
    flavor.rename(launch)
    accounts = launch / "WTF" / "Account"
    (accounts / ACCOUNT).rename(accounts / NEW_ACCOUNT)
    mapped = {rel: rel.replace(f"/{ACCOUNT}/", f"/{NEW_ACCOUNT}/", 1) for rel in (temp, BAK)}
    mapped_syndicator = SYNDICATOR.replace(f"/{ACCOUNT}/", f"/{NEW_ACCOUNT}/", 1)
    (launch / mapped[temp]).unlink()  # gone since, as a later change's cleanup removes it
    _flip_syndicator_at(launch, mapped_syndicator)  # a real change for the restore to make
    bak = launch / mapped[BAK]
    bak.write_bytes(bak.read_bytes() + b"\n-- constructed change\n")
    bak_before = bak.read_bytes()

    args = ("snap", "restore", snap.id, "--into-flavor", LAUNCH)
    plan = _json(cli.RestoreReport, *args, "--dry-run")
    assert plan.into is not None
    assert [(m.snapshot, m.target) for m in plan.into.accounts] == [(ACCOUNT, NEW_ACCOUNT)]
    assert [i.path for i in plan.plan] == [mapped_syndicator], "positive control: the plan"
    skipped = {s.path for s in plan.skipped}
    assert mapped[BAK] in skipped, "positive control: the .bak is skipped"
    assert mapped[temp] in skipped, "the dry run reports the temp as skipped"

    done = run(*args, "--yes", "--json")
    assert done.exit_code == 0, ("the restore must commit", done.stdout, done.stderr)
    report = cli.RestoreReport.model_validate_json(done.stdout)
    assert report.applied
    assert [i.path for i in report.plan] == [mapped_syndicator]
    skipped = {s.path for s in report.skipped}
    assert mapped[temp] in skipped, "the commit reports the temp as skipped"
    assert (launch / mapped_syndicator).read_bytes() == saved, "positive control: restored"
    assert bak.read_bytes() == bak_before, "an Edit no file is left alone"
    written = [rel for rel in sorted({temp, mapped[temp]}) if (launch / rel).exists()]
    assert written == [], f"a temp the source flavor's journal names was written: {written}"
    assert not (root / flavor.name).exists(), "nothing is created under the old folder name"
