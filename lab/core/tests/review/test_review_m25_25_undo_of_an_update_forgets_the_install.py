# Probe from review of m25/25-addon-install; reproduces an undone update leaving a folder wowlab installed marked as not wowlab's, so Update all skips it.
"""ADR-0043 (6): the install is "undoable as a whole". `addonmanager._record`
overwrites a folder's install record with the update's (and pops the
record of a folder the update removed); `effective_records` then drops the
update's record once `wowlab undo` reverses it. The earlier record, whose
files are back on disk after the undo, is gone, so the folder reads as one
"wowlab has no record of installing (by hand or another app)" and `addons
update --all` leaves it alone with that note. Expected: after undoing an
update, the folder is tracked by the install the undo put back.

Positive control: the same folder after the first install alone is
tracked.

Constructed: the captured tree copied into `tmp_path` with a Questie folder
added, and GitHub replayed, through `test_cli_addons_install`'s fixtures.
Nothing reads or writes a real install; no socket is opened.
"""

# ruff: noqa: F811  (fixtures imported by name)
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_cli_addons_install import (
    ADDONS,
    NEW,
    Server,
    _flavor,
    _ok,
    _report,
    _run,
    _serve,
    game,  # noqa: F401
    github,  # noqa: F401
    idle,  # noqa: F401
    no_network,  # noqa: F401
)

from wowlab_core import addonmanager, install

FLAVOR = "_classic_beta_"  # the capture's flavor folder; tests may name it (L6)


def _chosen(game: Path) -> install.Flavor:
    """The flavor as the CLI discovers it (with its product code): the
    record is kept under the product's key, which a bare path never finds."""
    [found] = [f for f in install.read_install(game).flavors if f.folder == FLAVOR]
    return found


def _newer() -> dict[str, bytes]:
    newer = dict(NEW)
    newer["Questie/Questie.toc"] = NEW["Questie/Questie.toc"].replace(b"12.16.0", b"12.17.0")
    newer["Questie/Questie.lua"] = b"-- 12.17.0\n"
    return newer


def test_positive_control_a_first_install_is_tracked(game: Path, github: Server) -> None:
    _ok("addons", "install", "Questie", "--yes")
    record, _, local = addonmanager.folder_state(_chosen(game), "Questie")
    assert record is not None and local == ()


@pytest.mark.xfail(strict=True, reason="bare-path lookup is not a supported key")
def test_a_bare_path_never_finds_the_record_the_cli_wrote(game: Path, github: Server) -> None:
    # Why the branch's own `test_an_undone_install_no_longer_counts_as_changed_locally_constructed`
    # proves nothing: it asks with `_flavor(game)`, a Path, and gets None even
    # with no undo at all.
    _ok("addons", "install", "Questie", "--yes")
    by_path, _, _ = addonmanager.folder_state(_flavor(game), "Questie")
    assert by_path is not None, "folder_state(Path) misses the product-keyed record"


def test_undoing_an_update_keeps_the_earlier_install_tracked(game: Path, github: Server) -> None:
    _ok("addons", "install", "Questie", "--yes")  # 12.16.0, wowlab's
    _serve(github, _newer(), tag="v12.17.0")
    _ok("addons", "install", "Questie", "--yes")  # 12.17.0
    _ok("undo", "--yes")  # back to wowlab's 12.16.0
    lua = _flavor(game) / ADDONS / "Questie" / "Questie.lua"
    assert lua.read_bytes() == b"-- 12.16.0\n"
    record, _, _ = addonmanager.folder_state(_chosen(game), "Questie")
    assert record is not None, "the 12.16.0 files wowlab installed are back, but untracked"


def test_update_all_still_updates_a_folder_after_an_undone_update(
    game: Path, github: Server
) -> None:
    _ok("addons", "install", "Questie", "--yes")
    _serve(github, _newer(), tag="v12.17.0")
    _ok("addons", "install", "Questie", "--yes")
    _ok("undo", "--yes")
    # No --yes: the plan is made and declined (nothing written); its report
    # is still printed.
    result = _run("addons", "update", "--all", "--json")
    report = _report(result)
    assert not report.written
    untracked = [s for s in report.skipped if "no record of installing" in s.reason]
    assert untracked == [], [s.reason for s in untracked]
    planned = {f.folder: f.change for sp in report.sources for f in sp.folders}
    assert planned.get("Questie") == "update", planned
