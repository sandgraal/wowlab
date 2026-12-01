"""Graders for M16-87's fix round: the gaps the reviews of the first
implementation found (M16-87, round 2).

Written by the test-writer, not the implementer (ADR-0013), from the ticket
in docs/BACKLOG.md, docs/LAB_PLAN.md §6.10 ("Leftover temp files", its
2026-11-30 M16-87 amendment, restore `into=Target`, the whole restore's
left-alone list of M16-11) and the review findings the conductor passed on.
Every grader that fails before the fix carries one marker line that the fix
round deletes; nothing else in this file is the implementer's to change.
Graders without a marker are positive controls that already hold.

What is graded:

1. A whole `wowlab snap restore <id> --yes` commits when the snapshot holds
   a journaled temp and another Edit "no" file differs (a changed
   `RareScanner.lua.bak`), the case where the command restores the rest by
   name. The temp is not written, and the dry-run text, the dry-run
   `--json` and the committed `--json` all still report it as skipped. The
   same restore with no other skipped file is the control. Adapted from the
   code reviewer's probe.
2. Held back means journaled *and* temp-named. A record that names
   `WTF/Config.wtf` in `temps` or `temps_left` (a hand-edited journal; it
   passes the write rules, so it is not damaged) does not hide that file
   from a whole restore: it is restored. A real journaled temp beside it is
   still held back (control).
3. With `into=`, a whole restore does not write a temp that the *source*
   flavor's journal names, whether its path is kept or mapped through an
   account folder.
4. A held-back temp is not listed in `tx.left_alone`; a dry run (and a
   commit) hold back only what this flavor's records name, so a path another
   flavor's record names as a temp is restored here; a whole dry run's plan
   equals the commit's plan when a journaled temp is held back. These hold
   at the first implementation's head (5776e4c8), so they carry no marker:
   they keep the fix round from breaking them.

Constructed (L8 boundary cases): the captured tree as `test_cli.py` builds
it (copied into `tmp_path`, the user data directory redirected, the process
table a fake), a second flavor folder copied from it, a write whose temp
replace and unlink are refused in-process so its temp is left on disk and
journaled, a hand-edited journal record, and edited copies of captured
files. Nothing reads or writes a real install.
"""

# ruff: noqa: F811  (fixtures imported from test_cli are requested by name)
from __future__ import annotations

import errno
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

import pytest
from test_cli import (
    ACCOUNT,
    BAK,
    FLAVOR,
    SYNDICATOR,
    _flip_syndicator,
    _json,
    _plain,
    flavor,  # noqa: F401
    idle,  # noqa: F401  (autouse: no client in the process table)
    ok,
    replayed,  # noqa: F401  (autouse: recorded game data only)
    root,  # noqa: F401
    run,
    user_data,  # noqa: F401
)

from wowlab_core import cli, guard, install
from wowlab_core.snapshot import Manifest, SnapshotStore, default_store_path

TEMP = re.compile(r"\.wowlab-[0-9a-f]{32}\.tmp")
CONFIG = "WTF/Config.wtf"
OTHER = "_classic_"  # constructed: a second flavor folder (tests may name one, L6)
OTHER_ACCOUNT = "90000002#1"  # constructed: the target's renamed account folder
LOOKALIKE_BYTES = b"constructed: the player's file under a temp-like name\n"
FIX = "M16-87 fix round"

# ─── helpers ─────────────────────────────────────────────────────────────────


def _discovered(root: Path) -> Any:
    (found,) = [f for f in install.read_install(root).flavors if f.folder == FLAVOR]
    return found


def _other_flavor(root: Path, flavor: Path, *, account: str = ACCOUNT) -> Any:
    """A second flavor folder, a copy of the captured one (its account folder
    renamed when `account` differs), as a `Flavor` for the gate."""
    shutil.copytree(flavor, root / OTHER, symlinks=True)
    if account != ACCOUNT:
        accounts = root / OTHER / "WTF" / "Account"
        (accounts / ACCOUNT).rename(accounts / account)
    return _discovered(root).model_copy(update={"folder": OTHER, "path": root / OTHER})


def _raw(record_id: str) -> tuple[Path, dict[str, Any]]:
    file = default_store_path() / "journal" / f"{record_id}.json"
    return file, json.loads(file.read_bytes().decode("ascii"))


def _write_raw(file: Path, raw: dict[str, Any]) -> None:
    """The gate's own layout: ASCII JSON, sorted keys, one-space indent."""
    text = json.dumps(raw, ensure_ascii=True, sort_keys=True, indent=1) + "\n"
    file.write_bytes(text.encode("ascii"))


def _leave_a_journaled_temp(fl: Any, rel: str, label: str) -> tuple[str, str]:
    """A write of `rel` whose temp can be neither renamed nor unlinked: the
    temp stays on disk, named in its record's `temps` (constructed).
    Returns (the temp's flavor-relative path, the record id)."""
    real_unlink, real_remove = os.unlink, os.remove
    real_os_replace, real_path_replace = os.replace, Path.replace

    def is_temp(path: Any) -> bool:
        return not isinstance(path, int) and bool(TEMP.fullmatch(Path(os.fsdecode(path)).name))

    def unlink(path: Any, *a: Any, **k: Any) -> None:
        if is_temp(path):
            raise PermissionError(errno.EACCES, "constructed: unlink refused", path)
        real_unlink(path, *a, **k)

    def remove(path: Any, *a: Any, **k: Any) -> None:
        if is_temp(path):
            raise PermissionError(errno.EACCES, "constructed: remove refused", path)
        real_remove(path, *a, **k)

    def os_replace(src: Any, dst: Any, *a: Any, **k: Any) -> None:
        if is_temp(src):
            raise PermissionError(errno.EACCES, "constructed: replace refused", src)
        real_os_replace(src, dst, *a, **k)

    def path_replace(self: Path, target: Any) -> Any:
        if TEMP.fullmatch(self.name):
            raise PermissionError(errno.EACCES, "constructed: replace refused")
        return real_path_replace(self, target)

    with pytest.MonkeyPatch.context() as m:
        m.setattr(os, "unlink", unlink)
        m.setattr(os, "remove", remove)
        m.setattr(os, "replace", os_replace)
        m.setattr(Path, "replace", path_replace)
        with pytest.raises(guard.GuardError), guard.transaction(fl, label=label) as tx:
            tx.write(rel, b"constructed: a write whose temp is left behind\n")
    (record,) = [r for r in guard.history() if r.label == label]
    _, raw = _raw(record.id)
    (temp,) = raw["temps"]
    assert TEMP.fullmatch(Path(temp).name), temp
    assert Path(temp).parent.as_posix() == Path(rel).parent.as_posix(), temp
    assert (fl.path / temp).is_file(), "positive control: the temp is left on disk"
    return str(temp), record.id


def _snapshot_of(fl: Any, label: str = "constructed") -> Manifest:
    """A user snapshot of one flavor's default subtrees, rooted at the
    install root and naming its flavor folder, as `snap create` takes one."""
    return SnapshotStore(default_store_path()).create(
        fl.path.parent,
        [f"{fl.folder}/{s}" for s in ("WTF", "Interface", "Fonts")],
        label=label,
        flavor_folder=fl.folder,
    )


def _held(manifest: Manifest, folder: str, rel: str) -> str:
    (entry,) = [e for e in manifest.entries if e.path == f"{folder}/{rel}"]
    return str(entry.sha256)


def _restore(fl: Any, snapshot_id: str, *, dry_run: bool, label: str, **kw: Any) -> Any:
    with guard.transaction(fl, label=label, dry_run=dry_run) as tx:
        tx.restore(snapshot_id, **kw)
        return tx.plan, tx.left_alone


# ─── 1. the CLI: a whole restore around a skipped file commits ───────────────


def _cli_case(root: Path, flavor: Path, other_skipped: bool) -> tuple[str, Manifest, bytes]:
    temp, _ = _leave_a_journaled_temp(_discovered(root), CONFIG, "leaves")
    made = ok("snap", "create", "-m", "constructed", "--json")
    snap = Manifest.model_validate_json(made.stdout)
    assert any(e.path.endswith("/" + temp) for e in snap.entries), "the snapshot holds the temp"
    saved = (flavor / SYNDICATOR).read_bytes()
    (flavor / temp).unlink()  # gone since, as a later change's cleanup removes it
    _flip_syndicator(flavor)  # a real change for the restore to make
    if other_skipped:
        path = flavor / BAK
        path.write_bytes(path.read_bytes() + b"\n-- constructed change\n")
    return temp, snap, saved


def _assert_commits(root: Path, flavor: Path, other_skipped: bool) -> None:
    temp, snap, saved = _cli_case(root, flavor, other_skipped)
    bak_before = (flavor / BAK).read_bytes()
    done = run("snap", "restore", snap.id, "--yes", "--json")
    assert done.exit_code == 0, (
        "the whole restore must commit, not roll back",
        done.stdout,
        done.stderr,
    )
    report = cli.RestoreReport.model_validate_json(done.stdout)
    assert report.applied
    assert [i.path for i in report.plan] == [SYNDICATOR]
    assert not (flavor / temp).exists(), "the journaled temp is not brought back"
    assert (flavor / SYNDICATOR).read_bytes() == saved, "positive control: restored"
    assert (flavor / BAK).read_bytes() == bak_before, "an Edit no file is left alone"
    (record,) = [r for r in guard.history() if r.state == "committed"]
    assert [p.path for p in record.paths] == [SYNDICATOR]


def test_constructed_whole_snap_restore_with_a_journaled_temp_commits_control(
    root: Path, flavor: Path
) -> None:
    """Control: no other skipped file; the gate's whole restore runs as is
    and commits without writing the temp."""
    _assert_commits(root, flavor, other_skipped=False)


@pytest.mark.xfail(strict=True, reason=FIX)
def test_constructed_whole_snap_restore_with_a_journaled_temp_and_a_skipped_bak_commits(
    root: Path, flavor: Path
) -> None:
    """The review's case: a changed `.lua.bak` makes the command restore the
    rest by name; it must still commit, with the plan it showed, without
    writing the temp."""
    _assert_commits(root, flavor, other_skipped=True)


@pytest.mark.xfail(strict=True, reason=FIX)
@pytest.mark.parametrize(
    "other_skipped",
    [pytest.param(False, id="constructed-alone"), pytest.param(True, id="constructed-with-bak")],
)
def test_constructed_whole_snap_restore_reports_the_held_back_temp_as_skipped(
    root: Path, flavor: Path, other_skipped: bool
) -> None:
    """The temp the restore does not write is still reported as skipped, as
    it was before M16-87 (by its Edit "no" row): in the dry-run `--json`,
    in the dry-run text and in the committed `--json`."""
    temp, snap, _ = _cli_case(root, flavor, other_skipped)

    plan = _json(cli.RestoreReport, "snap", "restore", snap.id, "--dry-run")
    assert [i.path for i in plan.plan] == [SYNDICATOR], "positive control: the plan"
    assert (BAK in {s.path for s in plan.skipped}) is other_skipped, "positive control"
    assert temp in {s.path for s in plan.skipped}, "the dry run reports the temp as skipped"
    text = _plain(ok("snap", "restore", snap.id, "--dry-run").stdout)
    assert "Skipped" in text and temp in text, "the text plan lists the temp as skipped"

    done = run("snap", "restore", snap.id, "--yes", "--json")
    assert done.exit_code == 0, (done.stdout, done.stderr)
    report = cli.RestoreReport.model_validate_json(done.stdout)
    assert report.applied
    assert temp in {s.path for s in report.skipped}, "the commit reports the temp as skipped"
    assert not (flavor / temp).exists()


# ─── 2. held back means journaled and temp-named ─────────────────────────────


@pytest.mark.xfail(strict=True, reason=FIX)
@pytest.mark.parametrize(
    "field", [pytest.param(f, id=f"constructed-{f}") for f in ("temps", "temps_left")]
)
def test_constructed_a_journaled_path_not_named_like_a_temp_is_restored(
    root: Path, flavor: Path, field: str
) -> None:
    """A hand-edited record names `WTF/Config.wtf` in `temps` or
    `temps_left`. A whole restore still restores Config.wtf; the real
    journaled temp in the same record is still held back."""
    fl = _discovered(root)
    temp, record_id = _leave_a_journaled_temp(fl, CONFIG, "leaves")
    file, raw = _raw(record_id)
    raw[field] = [*raw[field], CONFIG]
    _write_raw(file, raw)
    (edited,) = [r for r in guard.history() if r.label == "leaves"]
    if field == "temps_left":
        assert CONFIG in edited.temps_left, "the edited record reads, not damaged"

    snap = _snapshot_of(fl)
    config = (flavor / CONFIG).read_bytes()
    assert _held(snap, FLAVOR, CONFIG), "positive control: the snapshot holds Config.wtf"
    (flavor / CONFIG).write_bytes(config + b"SET constructed 2\n")
    (flavor / temp).unlink()

    _restore(fl, snap.id, dry_run=False, label="back")

    assert not (flavor / temp).exists(), "control: the journaled temp is held back"
    assert (flavor / CONFIG).read_bytes() == config, (
        "Config.wtf is not named like a temp: a record naming it must not hide it "
        "from a whole restore"
    )


# ─── 3. into: the source flavor's journal counts ─────────────────────────────


@pytest.mark.xfail(strict=True, reason=FIX)
@pytest.mark.parametrize(
    "account",
    [
        pytest.param(ACCOUNT, id="constructed-same-account"),
        pytest.param(OTHER_ACCOUNT, id="constructed-mapped-account"),
    ],
)
def test_constructed_a_whole_restore_into_another_flavor_writes_no_source_temp(
    root: Path, flavor: Path, account: str
) -> None:
    """Temps journaled by the source flavor (one under `WTF/`, one under the
    account's SavedVariables), held by the source's snapshot, are not
    written into the target flavor, at their path or at the account-mapped
    one. The rest of the snapshot is restored there."""
    source = _discovered(root)
    target = _other_flavor(root, flavor, account=account)
    wtf_temp, _ = _leave_a_journaled_temp(source, CONFIG, "leaves-config")
    sv_temp, _ = _leave_a_journaled_temp(source, SYNDICATOR, "leaves-sv")
    snap = _snapshot_of(source)
    for rel in (wtf_temp, sv_temp):
        assert _held(snap, FLAVOR, rel), f"positive control: the snapshot holds {rel}"
    sv_dir = Path(SYNDICATOR).parent.as_posix()
    mapped_sv_temp = sv_temp.replace(f"/{ACCOUNT}/", f"/{account}/", 1)
    mapped_syndicator = SYNDICATOR.replace(f"/{ACCOUNT}/", f"/{account}/", 1)
    assert mapped_sv_temp.startswith(sv_dir.replace(ACCOUNT, account))
    source_config = (flavor / CONFIG).read_bytes()
    (target.path / CONFIG).write_bytes(b"SET constructed target\n")
    _flip_syndicator_at(target.path, mapped_syndicator)
    source_syndicator = (flavor / SYNDICATOR).read_bytes()

    _restore(target, snap.id, dry_run=False, label="into", into=guard.Target(flavor=target))

    assert (target.path / CONFIG).read_bytes() == source_config, "positive control: restored"
    assert (target.path / mapped_syndicator).read_bytes() == source_syndicator
    written = [
        rel for rel in sorted({wtf_temp, sv_temp, mapped_sv_temp}) if (target.path / rel).exists()
    ]
    assert written == [], (
        f"temps the source flavor's journal names were written into the target: {written}"
    )


def _flip_syndicator_at(base: Path, rel: str) -> None:
    path = base / rel
    data = path.read_bytes()
    old, new = b'"show_tooltips_on_shift"] = false', b'"show_tooltips_on_shift"] = true'
    assert old in data
    path.write_bytes(data.replace(old, new, 1))


# ─── 4. the clauses not yet graded ───────────────────────────────────────────


@pytest.mark.parametrize(
    "dry_run", [True, False], ids=["constructed-dry-run", "constructed-commit"]
)
@pytest.mark.parametrize("on_disk", [True, False], ids=["on-disk", "removed"])
def test_constructed_a_held_back_temp_is_not_listed_as_left_alone(
    root: Path, flavor: Path, dry_run: bool, on_disk: bool
) -> None:
    """The amendment: the restore does not list a held-back temp among the
    files it leaves alone, whether it is still on disk or already removed."""
    fl = _discovered(root)
    temp, _ = _leave_a_journaled_temp(fl, CONFIG, "leaves")
    snap = _snapshot_of(fl)
    if not on_disk:
        (flavor / temp).unlink()
    added = "WTF/Added-since.wtf"
    (flavor / added).write_bytes(b"constructed: added since the snapshot\n")
    _flip_syndicator(flavor)

    plan, left = _restore(fl, snap.id, dry_run=dry_run, label="back")

    assert added in left, "positive control: an added file is listed"
    assert temp not in left, "a held-back temp is not listed as left alone"
    assert temp not in {p.path for p in plan}
    assert SYNDICATOR in {p.path for p in plan}


@pytest.mark.parametrize(
    "dry_run", [True, False], ids=["constructed-dry-run", "constructed-commit"]
)
def test_constructed_only_this_flavors_records_hold_a_path_back(
    root: Path, flavor: Path, dry_run: bool
) -> None:
    """Another flavor's record names a temp path; this flavor holds the
    player's own file at that same flavor-relative path. No record of this
    flavor names it, so a whole restore (dry run or commit) restores it."""
    fl = _discovered(root)
    other = _other_flavor(root, flavor)
    temp, _ = _leave_a_journaled_temp(other, CONFIG, "other-leaves")
    (flavor / temp).write_bytes(LOOKALIKE_BYTES)
    snap = _snapshot_of(fl)
    assert _held(snap, FLAVOR, temp), "positive control: this flavor's snapshot holds it"
    (flavor / temp).unlink()

    plan, _ = _restore(fl, snap.id, dry_run=dry_run, label="back")

    assert temp in {p.path for p in plan}, (
        f"{temp} is named only by another flavor's record; this flavor's restore plans it"
    )
    if dry_run:
        assert not (flavor / temp).exists(), "a dry run writes nothing"
    else:
        assert (flavor / temp).read_bytes() == LOOKALIKE_BYTES
    assert (other.path / temp).is_file(), "the other flavor's leftover is left as it is"


@pytest.mark.parametrize(
    "on_disk", [True, False], ids=["constructed-on-disk", "constructed-removed"]
)
def test_constructed_a_whole_dry_run_plans_what_the_commit_does_with_a_held_back_temp(
    root: Path, flavor: Path, on_disk: bool
) -> None:
    """With a journaled temp held back, the whole dry run's plan equals the
    plan of the commit that follows it, item for item."""
    fl = _discovered(root)
    temp, _ = _leave_a_journaled_temp(fl, CONFIG, "leaves")
    snap = _snapshot_of(fl)
    if not on_disk:
        (flavor / temp).unlink()
    _flip_syndicator(flavor)

    planned, _ = _restore(fl, snap.id, dry_run=True, label="plan")
    committed, _ = _restore(fl, snap.id, dry_run=False, label="commit")

    assert [p.path for p in planned] == [SYNDICATOR], "positive control: one change planned"
    assert tuple(planned) == tuple(committed), "the dry run plans what the commit does"
    assert not (flavor / temp).exists()
