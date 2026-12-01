"""`profile apply` and a temp the journal names (M16-87, code re-review).

A whole restore never writes a temp a journal record names (guard's
`held_back`, docs/LAB_PLAN.md §6.10 as amended 2026-12-01). `profile apply`
plans through a whole restore, so the temp is not in the gate's plan; it is
still reported as skipped by its file-map row (Edit "no"), as it was before
M16-87, and never written.

Constructed (L8 boundary): the captured tree as `test_cli.py` builds it, a
write whose temp is left on disk and journaled (the M16-87 fix-round
graders' helper), a profile of the account folder saved, the temp removed
since. Adapted from the code reviewer's probe.
"""

# ruff: noqa: F811  (fixtures imported from test_cli are requested by name)
from __future__ import annotations

from pathlib import Path

from test_cli import (
    ACCOUNT,
    SYNDICATOR,
    _plain,
    flavor,  # noqa: F401
    idle,  # noqa: F401  (autouse: no client in the process table)
    ok,
    replayed,  # noqa: F401  (autouse: recorded game data only)
    root,  # noqa: F401
    user_data,  # noqa: F401
)
from test_guard_restore_temps_m16_87_round2 import _discovered, _leave_a_journaled_temp

from wowlab_core import cli, guard


def _saved_then_removed(root: Path, flavor: Path) -> str:
    temp, _ = _leave_a_journaled_temp(_discovered(root), SYNDICATOR, "leaves")
    ok("profile", "save", "acct", "--subtree", f"WTF/Account/{ACCOUNT}")
    (flavor / temp).unlink()  # gone since, as a later change's cleanup removes it
    return temp


def test_constructed_profile_apply_reports_a_held_back_temp_as_skipped(
    root: Path, flavor: Path
) -> None:
    temp = _saved_then_removed(root, flavor)

    report = cli.ProfileApplyReport.model_validate_json(
        ok("profile", "apply", "acct", "--dry-run", "--json").stdout
    )
    assert temp not in [i.path for i in report.plan]
    (skipped,) = [s for s in report.skipped if s.path == temp]
    assert skipped.entry_id == "wowlab-temp"
    assert skipped.action == "write"

    text = _plain(ok("profile", "apply", "acct", "--dry-run").stdout)
    assert temp in text
    assert "already match" not in text, "the files do not match: the temp is skipped"
    assert not (flavor / temp).exists(), "a dry run writes nothing"


def test_constructed_profile_apply_commits_without_writing_a_held_back_temp(
    root: Path, flavor: Path
) -> None:
    temp = _saved_then_removed(root, flavor)
    saved = (flavor / SYNDICATOR).read_bytes()
    (flavor / SYNDICATOR).write_bytes(saved + b"\n-- constructed change\n")

    report = cli.ProfileApplyReport.model_validate_json(
        ok("profile", "apply", "acct", "--yes", "--json").stdout
    )

    assert [i.path for i in report.plan] == [SYNDICATOR]
    assert temp in [s.path for s in report.skipped]
    assert (flavor / SYNDICATOR).read_bytes() == saved, "positive control: applied"
    assert not (flavor / temp).exists(), "the journaled temp is not brought back"
    (record,) = [r for r in guard.history() if r.label == "profile apply acct"]
    assert [p.path for p in record.paths] == [SYNDICATOR]
