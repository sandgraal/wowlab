"""Graders for M16-87: a whole restore never brings back a temp the journal
left behind (M16-87T).

Written before M16-87, from the ticket in docs/BACKLOG.md, the M16-69T
security review it names (#444, LOW 3), docs/LAB_PLAN.md §6.10 ("Leftover
temp files": which records the cleanup considers, `temps_left`, and that
snapshots stay lossless, never filtered by name) and the M16-69T graders in
`test_guard_temp_cleanup_m16_69.py`, whose helpers this file loads. Every
grader carries one marker line that M16-87 deletes; nothing else in this
file is the implementer's to change.

The hazard: a leftover `.wowlab-*.tmp` whose unlink failed stays on disk,
in that change's `temps_left`, and (losslessness, M16-69T grader 2) in that
change's pre-write snapshot S. Once a later enter removes it, a whole
restore of S (`tx.restore(S)` with `paths=None`) brings the file back, and
no later cleanup considers it again: the records from the restoring one on
name no temp at that path.

The ticket allows either fix, and these graders pin only the outcome both
give:

- the whole restore leaves out every entry whose path an earlier record of
  the flavor lists in `temps` or `temps_left` (judged by the journal, not
  by the name), so the leftover is not on disk after the restore; or
- the restoring record lists such a path in its own `temps_left`, so the
  next enter's cleanup considers it again and removes it.

Either way: right after the restore the leftover is absent or listed in the
restoring record's `temps_left`, and after the next change it is gone from
disk. Positive controls, in the same graders: the rest of S is restored
(`Config.wtf` comes back); a temp-like file no record names (the player's)
is restored like any other entry, is not listed as a temp and is never
removed; and S really holds the leftover, so the hazard is live.

Two routes to the leftover's removal before the restore are graded:
`later-change` (a change after S removes it, then a separate restore) and
`restoring-enter` (the restoring transaction's own cleanup removes it
before its snapshot, then its whole restore of S). A third pair grades the
`temps` half of the ticket: temps named only in a dead record's `temps`, held
by a manual snapshot taken while they were on disk, one removed by cleanup
and one deleted by hand (which the cleanup finds absent and lists nowhere),
then a whole restore of that manual snapshot. Every grader also checks that
the stored snapshot still holds what it held: the fix is in what a restore
writes, never in what a snapshot keeps.

Everything is constructed, as in the M16-69T graders: the install is a tree
under `tmp_path`, the user data directory is redirected, the process table
is injected.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from wowlab_core.snapshot import SnapshotStore


def _load(name: str, filename: str) -> types.ModuleType:
    path = Path(__file__).resolve().parent / filename
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


T = _load("_m16_87_temp_cleanup_graders", "test_guard_temp_cleanup_m16_69.py")
G = T.G

# The M10-11T fixtures, registered here under their own names: the user data
# directory and the process table are redirected for every test in this file.
_user_data_redirected = G._user_data_redirected
_real_process_table_is_never_listed = G._real_process_table_is_never_listed
guard = G.guard
world = G.world
install_root = G.install_root
flavor = G.flavor
idle = G.idle
children = T.children

Flavor = G.Flavor
CONFIG = G.CONFIG
FONT = G.FONT
NEWER_CONFIG = G.NEWER_CONFIG
SECOND_FONT = T.SECOND_FONT
LOOKALIKE = T.LOOKALIKE
LOOKALIKE_BYTES = T.LOOKALIKE_BYTES
FailingUnlink = T.FailingUnlink
content = G.content
flavor_key = G.flavor_key
record_for = G.record_for
sha = G.sha
leave_temps = T.leave_temps
_entries_for = T._entries_for

THIRD_CONFIG = b'SET portal "EU"\n'  # constructed
LAST_FONT = b"\x00\x01\x00\x00constructed: the font of the change after the restore"

ROUTES = [pytest.param(r, id=f"constructed-{r}") for r in ("later-change", "restoring-enter")]


def _setup(
    guard: Any, tmp_path: Path, world: Path, flavor: Flavor, children: list[Any]
) -> tuple[Path, Any, Any, dict[str, bytes | str]]:
    """An interrupted change leaves two temps; the next change ("first")
    removes one and fails to unlink the other, which stays on disk, in
    first's `temps_left` and in first's pre-write snapshot. A temp-like file
    no record names sits beside them. Returns the store, the leftovers,
    first's record, and what a whole restore of first's snapshot should
    leave on disk, the leftover aside."""
    store = tmp_path / "store"
    lo = leave_temps(children, tmp_path, flavor, store)
    lookalike = flavor.path / LOOKALIKE
    lookalike.write_bytes(LOOKALIKE_BYTES)
    expected = content(world)
    del expected[flavor_key(lo.a_rel)]  # removed before first's snapshot
    del expected[flavor_key(lo.b_rel)]  # the leftover: never brought back

    failing = FailingUnlink(lo.b.name)
    with pytest.MonkeyPatch.context() as patched:
        failing.arm(patched)
        with guard.transaction(flavor, label="first", store=store) as tx:
            tx.write(CONFIG, NEWER_CONFIG)
    first = record_for(guard, SnapshotStore(store), "first")

    assert failing.refused >= 1, "positive control: guard tried to remove the leftover"
    assert first.state == "committed"
    assert lo.a_rel in first.temps_removed and not lo.a.exists()
    assert lo.b_rel in first.temps_left, "the failed removal is journaled as left"
    assert lo.b.read_bytes() == lo.b_bytes, "positive control: the leftover stays on disk"
    s1 = SnapshotStore(store).show(first.snapshot_id)
    (held,) = _entries_for(s1, lo.b_rel)
    assert held.sha256 == sha(lo.b_bytes), (
        "positive control (lossless, M16-69T): first's snapshot holds the leftover, "
        "so a whole restore of it could bring the file back"
    )
    (theirs,) = _entries_for(s1, LOOKALIKE)
    assert theirs.sha256 == sha(LOOKALIKE_BYTES), "positive control: the player's file is held"
    return store, lo, first, expected


def _remove_then_restore(
    guard: Any, flavor: Flavor, store: Path, lo: Any, first: Any, route: str
) -> Any:
    """The leftover is removed by a later enter's cleanup, then first's
    snapshot is restored whole. Returns the restoring record."""
    if route == "later-change":
        with guard.transaction(flavor, label="second", store=store) as tx:
            tx.write(CONFIG, THIRD_CONFIG)
        second = record_for(guard, SnapshotStore(store), "second")
        assert second.state == "committed"
        assert lo.b_rel in second.temps_removed, "first's temps_left is considered again"
        assert not lo.b.exists(), "positive control: the later change removed the leftover"
        # The player removes their own file by hand; the whole restore must
        # bring it back, because no record names it.
        (flavor.path / LOOKALIKE).unlink()

    with guard.transaction(flavor, label="back", store=store) as tx:
        tx.restore(first.snapshot_id)
    back = record_for(guard, SnapshotStore(store), "back")
    assert back.state == "committed"
    if route == "restoring-enter":
        assert lo.b_rel in back.temps_removed, (
            "positive control: the restoring enter's own cleanup removed the leftover "
            "before its snapshot (first's temps_left is considered again)"
        )
    return back


@pytest.mark.xfail(strict=True, reason="M16-87 not implemented")
@pytest.mark.parametrize("route", ROUTES)
def test_constructed_a_whole_restore_leaves_the_leftover_out_or_lists_it_as_left(
    guard: Any,
    tmp_path: Path,
    world: Path,
    flavor: Flavor,
    idle: None,
    children: list[Any],
    route: str,
) -> None:
    """Right after the whole restore of first's snapshot, the leftover is
    either not on disk or named in the restoring record's `temps_left`, so a
    later cleanup will consider it. The rest of the snapshot is restored,
    and the player's temp-like file comes back as an ordinary entry."""
    store, lo, first, expected = _setup(guard, tmp_path, world, flavor, children)

    back = _remove_then_restore(guard, flavor, store, lo, first, route)

    assert (flavor.path / CONFIG).read_bytes() != NEWER_CONFIG, "positive control: restored"
    assert (flavor.path / LOOKALIKE).read_bytes() == LOOKALIKE_BYTES, (
        "judged by the journal, not by the name: the player's temp-like file is restored"
    )
    assert LOOKALIKE not in back.temps_left and LOOKALIKE not in back.temps_removed
    assert not lo.b.exists() or lo.b_rel in back.temps_left, (
        f"the whole restore brought back {lo.b_rel}, a temp an earlier record names, "
        "and the restoring record does not list it in temps_left: no later cleanup "
        "would consider it again"
    )
    after = content(world)
    after.pop(flavor_key(lo.b_rel), None)
    assert after == expected, "the restore otherwise puts first's snapshot back exactly"
    # The fix is in what the restore writes, never in what is stored: first's
    # snapshot keeps both files with their bytes (lossless, M16-69T).
    stored = SnapshotStore(store).show(first.snapshot_id)
    (held,) = _entries_for(stored, lo.b_rel)
    assert held.sha256 == sha(lo.b_bytes), "first's stored snapshot still holds the leftover"
    (theirs,) = _entries_for(stored, LOOKALIKE)
    assert theirs.sha256 == sha(LOOKALIKE_BYTES), "and the player's file"
    if route == "restoring-enter":
        pre = SnapshotStore(store).show(back.snapshot_id)
        (mine,) = _entries_for(pre, LOOKALIKE)
        assert mine.sha256 == sha(LOOKALIKE_BYTES), (
            "the restoring record's pre-write snapshot holds the player's file: temp "
            "names are not filtered out of snapshots"
        )


@pytest.mark.xfail(strict=True, reason="M16-87 not implemented")
@pytest.mark.parametrize("route", ROUTES)
def test_constructed_after_a_whole_restore_the_next_change_leaves_no_leftover(
    guard: Any,
    tmp_path: Path,
    world: Path,
    flavor: Flavor,
    idle: None,
    children: list[Any],
    route: str,
) -> None:
    """The ticket's outcome: once the whole restore is followed by another
    change whose unlinks work, the leftover is not on disk, whichever fix
    M16-87 chose. If it was brought back, that change's cleanup removed it
    and journaled the removal; the player's file is never removed."""
    store, lo, first, _ = _setup(guard, tmp_path, world, flavor, children)
    back = _remove_then_restore(guard, flavor, store, lo, first, route)
    brought_back = lo.b.exists()

    with guard.transaction(flavor, label="after", store=store) as tx:
        tx.write(FONT, LAST_FONT)
    last = record_for(guard, SnapshotStore(store), "after")

    assert last.state == "committed"
    assert (flavor.path / FONT).read_bytes() == LAST_FONT, "positive control: the change ran"
    assert not lo.b.exists(), (
        f"{lo.b_rel}, a temp the journal left behind, is still on disk after the whole "
        "restore and the next change: no cleanup considered it again"
    )
    if brought_back:
        assert lo.b_rel in back.temps_left
        assert lo.b_rel in last.temps_removed, "the removal is journaled"
    assert (flavor.path / LOOKALIKE).read_bytes() == LOOKALIKE_BYTES, (
        "the cleanup never deletes a file no record names"
    )
    assert LOOKALIKE not in last.temps_removed and LOOKALIKE not in last.temps_left


# ─── the `temps` half: a temp named only in a dead record's `temps` ──────────

FLAVOR_FOLDER = G.FLAVOR_FOLDER


def _restore_a_manual_snapshot(
    guard: Any, tmp_path: Path, world: Path, install_root: Path, flavor: Flavor, children: list[Any]
) -> tuple[Path, Any, Any, Any, dict[str, bytes | str]]:
    """The dead child leaves temps a and b, named only in its record's
    `temps`. A manual snapshot of the flavor is taken while both are on disk
    (with the player's temp-like file). b is deleted by hand, so the next
    change's cleanup removes a, finds b absent and lists it nowhere. Then a
    whole restore of the manual snapshot. Returns the store, the leftovers,
    the manual snapshot's manifest, the restoring record, and what the
    restore should leave on disk, the two temps aside."""
    store = tmp_path / "store"
    lo = leave_temps(children, tmp_path, flavor, store)
    lookalike = flavor.path / LOOKALIKE
    lookalike.write_bytes(LOOKALIKE_BYTES)
    dead = record_for(guard, SnapshotStore(store), "child-died")
    raw = json.loads((store / "journal" / f"{dead.id}.json").read_bytes().decode("ascii"))
    assert {lo.a_rel, lo.b_rel} <= set(raw["temps"]), "both temps are in the dead record's temps"
    assert lo.a_rel not in dead.temps_left and lo.b_rel not in dead.temps_left
    assert lo.a_rel not in dead.temps_removed and lo.b_rel not in dead.temps_removed

    manual = SnapshotStore(store).create(
        install_root.resolve(),
        [f"{FLAVOR_FOLDER}/{top}" for top in ("WTF", "Interface", "Fonts")],
        label="m16-87t constructed: a manual snapshot with the temps on disk",
        flavor_folder=FLAVOR_FOLDER,
        flavor_version=flavor.version,
        client_running=False,
    )
    for rel, data in ((lo.a_rel, lo.a_bytes), (lo.b_rel, lo.b_bytes)):
        (held,) = _entries_for(manual, rel)
        assert held.sha256 == sha(data), f"positive control: the manual snapshot holds {rel}"
    (theirs,) = _entries_for(manual, LOOKALIKE)
    assert theirs.sha256 == sha(LOOKALIKE_BYTES), "positive control: the player's file is held"
    expected = content(world)
    del expected[flavor_key(lo.a_rel)]
    del expected[flavor_key(lo.b_rel)]

    lo.b.unlink()  # by hand
    with guard.transaction(flavor, label="cleaning", store=store) as tx:
        tx.write(CONFIG, NEWER_CONFIG)
    cleaning = record_for(guard, SnapshotStore(store), "cleaning")
    assert cleaning.state == "committed"
    assert lo.a_rel in cleaning.temps_removed and not lo.a.exists()
    assert lo.b_rel not in cleaning.temps_removed and lo.b_rel not in cleaning.temps_left, (
        "positive control (§6.10): a temp the walk finds absent is listed nowhere"
    )
    lookalike.unlink()  # the player removes their own file by hand

    with guard.transaction(flavor, label="back", store=store) as tx:
        tx.restore(manual.id)
    back = record_for(guard, SnapshotStore(store), "back")
    assert back.state == "committed"
    return store, lo, manual, back, expected


@pytest.mark.xfail(strict=True, reason="M16-87 not implemented")
def test_constructed_a_whole_restore_of_a_manual_snapshot_leaves_journaled_temps_out_or_left(
    guard: Any,
    tmp_path: Path,
    world: Path,
    install_root: Path,
    flavor: Flavor,
    idle: None,
    children: list[Any],
) -> None:
    """A path an earlier record lists only in `temps` (never in `temps_left`
    or `temps_removed`) counts too: right after the whole restore, each of
    the dead child's temps is absent or named in the restoring record's
    `temps_left`. The rest of the snapshot, the player's file included, is
    restored, and the stored snapshot keeps all of it."""
    store, lo, manual, back, expected = _restore_a_manual_snapshot(
        guard, tmp_path, world, install_root, flavor, children
    )

    assert (flavor.path / CONFIG).read_bytes() != NEWER_CONFIG, "positive control: restored"
    assert (flavor.path / LOOKALIKE).read_bytes() == LOOKALIKE_BYTES, (
        "judged by the journal, not by the name: the player's temp-like file is restored"
    )
    assert LOOKALIKE not in back.temps_left and LOOKALIKE not in back.temps_removed
    for path, rel in ((lo.a, lo.a_rel), (lo.b, lo.b_rel)):
        assert not path.exists() or rel in back.temps_left, (
            f"the whole restore brought back {rel}, a path the dead record lists in "
            "temps, and the restoring record does not list it in temps_left"
        )
    after = content(world)
    after.pop(flavor_key(lo.a_rel), None)
    after.pop(flavor_key(lo.b_rel), None)
    assert after == expected, "the restore otherwise puts the manual snapshot back exactly"
    stored = SnapshotStore(store).show(manual.id)
    for rel, data in ((lo.a_rel, lo.a_bytes), (lo.b_rel, lo.b_bytes)):
        (held,) = _entries_for(stored, rel)
        assert held.sha256 == sha(data), f"the stored manual snapshot still holds {rel}"


@pytest.mark.xfail(strict=True, reason="M16-87 not implemented")
def test_constructed_after_a_whole_restore_of_a_manual_snapshot_no_journaled_temp_is_left(
    guard: Any,
    tmp_path: Path,
    world: Path,
    install_root: Path,
    flavor: Flavor,
    idle: None,
    children: list[Any],
) -> None:
    """After that restore and one more change whose unlinks work, neither of
    the dead child's temps is on disk; a removal is journaled; the player's
    file is never removed."""
    store, lo, _, back, _ = _restore_a_manual_snapshot(
        guard, tmp_path, world, install_root, flavor, children
    )
    brought_back = {rel for path, rel in ((lo.a, lo.a_rel), (lo.b, lo.b_rel)) if path.exists()}

    with guard.transaction(flavor, label="after", store=store) as tx:
        tx.write(FONT, LAST_FONT)
    last = record_for(guard, SnapshotStore(store), "after")

    assert last.state == "committed"
    assert (flavor.path / FONT).read_bytes() == LAST_FONT, "positive control: the change ran"
    for path, rel in ((lo.a, lo.a_rel), (lo.b, lo.b_rel)):
        assert not path.exists(), (
            f"{rel}, a temp the dead record lists in temps, is still on disk after the "
            "whole restore and the next change: no cleanup considered it again"
        )
    for rel in brought_back:
        assert rel in back.temps_left
        assert rel in last.temps_removed, "the removal is journaled"
    assert (flavor.path / LOOKALIKE).read_bytes() == LOOKALIKE_BYTES, (
        "the cleanup never deletes a file no record names"
    )
    assert LOOKALIKE not in last.temps_removed and LOOKALIKE not in last.temps_left
