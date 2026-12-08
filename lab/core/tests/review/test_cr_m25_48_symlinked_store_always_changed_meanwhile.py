# Probe from review of m25/48-practice-trends; reproduces a symlinked practice.json refusing every change as "changed meanwhile"
"""CONSTRUCTED (L8: boundary case, no real file needed).

`read_stamped` stamps the file through `os.fstat` on an open descriptor,
which follows a symlink (the target's mtime and size); `write(expect=...)`
compares against `path.lstat()`, the link's own. With `practice.json` a
symlink (a player syncing wowlab's data folder), nothing changed between
read and write, yet every save and goal change is refused with
CHANGED_MEANWHILE, "run it again", which can never succeed. Expected: the
write goes through, or is refused with words that say why (a symlink),
never the lost-update message when no other run wrote.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from wowlab_core import practicestore as ps

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges")


def _change(path: Path) -> None:
    stored, stamp = ps.read_stamped(path)
    changed, _, _ = ps.set_goal(stored, "dps", 10.0)
    ps.write(changed, path, expect=stamp)


def test_positive_control_a_regular_store_takes_a_change(tmp_path: Path) -> None:
    path = tmp_path / "store" / "practice.json"
    ps.write(ps.StoreFile(), path)
    _change(path)
    assert [g.metric for g in ps.read(path).goals] == ["dps"]


def test_a_symlinked_store_is_not_said_to_have_changed_meanwhile(tmp_path: Path) -> None:
    real = tmp_path / "synced" / "practice.json"
    ps.write(ps.StoreFile(), real)
    path = tmp_path / "store" / "practice.json"
    path.parent.mkdir()
    path.symlink_to(real)
    try:
        _change(path)
    except ps.PracticeStoreError as exc:
        assert str(exc) != ps.CHANGED_MEANWHILE, "no other run wrote, yet the change is refused"
