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


def test_the_text_output_says_what_the_json_says(forever: Path, home: Path) -> None:
    report = sources._report()
    out = sources.ok("addons", "list")
    for size in report.sizes:
        assert size.files is not None and size.bytes is not None
        words = f"{size.files} file{'' if size.files == 1 else 's'}, {size.bytes:,} byte"
        line = next(x for x in out.splitlines() if x.startswith(f"    {words}"))
        if size.changed_ns is not None:
            assert "; newest file time on disk 20" in line


def test_every_folder_counts_against_one_bound_constructed(forever: Path, home: Path) -> None:
    """Constructed bound: a limit of entries the first folders use up."""
    path = forever / FOREVER
    names = [a.name for a in layout.Layout(path).addons()]
    assert len(names) > 1
    bounded = layout.Layout(path, limits=layout.Limits(max_entries=1)).addon_sizes(names)
    # Once the bound is reached, every folder after it is not walked.
    cut = next(i for i, s in enumerate(bounded) if not s.complete)
    assert cut < len(bounded) - 1
    for size in bounded[cut + 1 :]:
        assert not size.complete
        assert size.files is None and size.bytes is None and size.changed_ns is None


@pytest.mark.parametrize("name", ["", ".", "..", "a/b", "a\\b", "../WTF"])
def test_a_folder_name_that_is_not_one_plain_part_is_not_walked_constructed(
    forever: Path, home: Path, name: str
) -> None:
    [size] = layout.Layout(forever / FOREVER).addon_sizes([name])
    assert size.complete is False and size.files is None and size.bytes is None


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
    [size] = [x for x in sources._report().sizes if x.folder == first.name]
    assert (size.files, size.bytes) == (files, total)
    assert size.complete is False


def test_a_folder_past_the_depth_limit_marks_only_itself_constructed(
    forever: Path, home: Path
) -> None:
    """Constructed depth: a folder nested past `max_depth` in the first addon."""
    path = forever / FOREVER
    names = [a.name for a in layout.Layout(path).addons()]
    deep = path / "Interface" / "AddOns" / names[0] / "a_constructed" / "b_constructed"
    deep.mkdir(parents=True)
    (deep / "x.lua").write_bytes(b"x")
    sizes = layout.Layout(path, limits=layout.Limits(max_depth=1)).addon_sizes(names)
    assert sizes[0].complete is False
    assert all(s.files is not None for s in sizes)
    assert all(s.complete for s in sizes[1:])
