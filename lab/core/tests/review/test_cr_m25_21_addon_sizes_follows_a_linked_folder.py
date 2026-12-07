# Probe from review of m25/21-addons-table; reproduces `Layout.addon_sizes` following a folder name that is itself a link (and calling a missing folder complete).
"""`Layout.addon_sizes(folders)` says "a link is counted as an incomplete
walk, never followed", and since review round 1 it takes plain folder names
from any caller and builds the path itself. A name under
`Interface/AddOns/` that is itself a symlink to a folder outside the
install is walked through the link and reported `complete=True` with the
outside folder's bytes; a name with no folder behind it is reported
`complete=True` with zero files. `addons()` never lists a linked folder,
so `addons list` does not reach this today; the contract is the function's.

Constructed (L8): a tmp_path flavor folder with one real addon, a link to
a folder outside it, and a name with nothing behind it. Nothing reads or
writes a real install.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from wowlab_core import layout

pytestmark = pytest.mark.skipif(os.name == "nt", reason="a symlink needs privileges on Windows")


def _flavor(tmp_path: Path) -> Path:
    flavor = tmp_path / "flavor_constructed"
    addons = flavor / "Interface" / "AddOns"
    (addons / "Real").mkdir(parents=True)
    (addons / "Real" / "Real.toc").write_text("## Interface: 1\n", encoding="utf-8")
    outside = tmp_path / "outside_constructed"
    outside.mkdir()
    (outside / "big.bin").write_bytes(b"x" * 100_000)
    (addons / "Linked").symlink_to(outside, target_is_directory=True)
    return flavor


def test_a_real_folder_is_walked_positive_control_constructed(tmp_path: Path) -> None:
    [size] = layout.Layout(_flavor(tmp_path)).addon_sizes(["Real"])
    assert (size.files, size.bytes, size.complete) == (1, 16, True)


def test_a_folder_name_that_is_a_link_is_not_followed_constructed(tmp_path: Path) -> None:
    [size] = layout.Layout(_flavor(tmp_path)).addon_sizes(["Linked"])
    assert size.bytes != 100_000, "the walk went through the link"
    assert size.complete is False


def test_a_name_with_no_folder_is_not_complete_constructed(tmp_path: Path) -> None:
    [size] = layout.Layout(_flavor(tmp_path)).addon_sizes(["Missing"])
    assert size.complete is False
