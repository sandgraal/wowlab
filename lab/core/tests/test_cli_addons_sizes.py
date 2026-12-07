"""`wowlab addons list --json`'s `sizes` (M25-21): what each addon folder
holds on disk, for the Addons table's Size and Last changed columns.

The install is the real `fixtures/macos-70888/` capture copied into
`tmp_path` (the provenance rows' flavor folder name, which tests may name).
Constructed, as labelled: a link inside an addon folder, which is counted
as an incomplete walk and never followed. Nothing reads or writes a real
install.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import test_cli_addons_sources as sources

from wowlab_core import layout

home = sources.home
forever = sources.forever
FOREVER = sources.FOREVER


def _expected(folder: Path) -> tuple[int, int, int | None]:
    files = size = 0
    newest: int | None = None
    for top, dirs, names in os.walk(folder):
        dirs.sort()
        for name in names:
            path = Path(top) / name
            if path.is_symlink() or name == ".DS_Store":
                continue
            st = path.lstat()
            files += 1
            size += st.st_size
            newest = st.st_mtime_ns if newest is None else max(newest, st.st_mtime_ns)
    return files, size, newest


def _snapshot(root: Path) -> dict[str, tuple[int, int]]:
    return {
        str(p.relative_to(root)): (p.lstat().st_size, p.lstat().st_mtime_ns)
        for p in root.rglob("*")
    }


def test_each_addon_folder_has_its_size_and_newest_file(forever: Path, home: Path) -> None:
    before = _snapshot(forever)
    report = sources._report()
    assert [s.folder for s in report.sizes] == [a.name for a in report.addons]
    addons = forever / FOREVER / "Interface" / "AddOns"
    for size in report.sizes:
        files, total, newest = _expected(addons / size.folder)
        assert (size.files, size.bytes, size.changed_ns) == (files, total, newest), size.folder
        assert size.complete
    assert any(s.files > 1 for s in report.sizes)
    # Reads only: the install is as it was.
    assert _snapshot(forever) == before


def test_the_text_output_is_unchanged_and_walks_nothing(
    forever: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(self: layout.Layout, addons: object) -> tuple[layout.AddonSize, ...]:
        raise AssertionError("the text output does not walk the addon folders")

    monkeypatch.setattr(layout.Layout, "addon_sizes", refuse)
    assert sources.ok("addons", "list")


@pytest.mark.skipif(os.name == "nt", reason="a symlink needs privileges on Windows")
def test_a_link_inside_an_addon_folder_is_not_followed_constructed(
    forever: Path, home: Path, tmp_path: Path
) -> None:
    addons = forever / FOREVER / "Interface" / "AddOns"
    first = sorted(p for p in addons.iterdir() if p.is_dir())[0]
    outside = tmp_path / "outside_constructed"
    outside.mkdir()
    (outside / "big.bin").write_bytes(b"x" * 100_000)
    files, total, _ = _expected(first)
    (first / "linked_constructed").symlink_to(outside, target_is_directory=True)
    [size] = [s for s in sources._report().sizes if s.folder == first.name]
    assert (size.files, size.bytes) == (files, total)
    assert size.complete is False
