# Probe from review of m25/21-addons-table; reproduces `Layout.addon_sizes` listing the whole AddOns folder again for every name (quadratic in the folder count).
"""Since review round 2, `Layout.addon_sizes` resolves each name with
`_sub`, whose `_child` lists and sorts every entry of `Interface/AddOns/`
to find one name. With N folders that is N listings of N entries, and
that listing is not counted against `max_entries`. Measured on the
review machine (empty constructed folders): 1000 folders, `addons()` 0.07 s
and `addon_sizes` 0.88 s; 4000 folders, 0.28 s and 15.72 s. Round 1 built
the path from the listing it already had and was linear.

The probe counts listings of the AddOns folder itself, which is
deterministic, rather than timing anything. Constructed (L8): a tmp_path
flavor folder of empty addon folders. Nothing reads or writes a real
install.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from wowlab_core import layout

N = 40


def _flavor(tmp_path: Path) -> Path:
    flavor = tmp_path / "flavor_constructed"
    addons = flavor / "Interface" / "AddOns"
    addons.mkdir(parents=True)
    for i in range(N):
        (addons / f"Addon{i:03d}").mkdir()
        (addons / f"Addon{i:03d}" / f"Addon{i:03d}.toc").write_text("## Interface: 1\n")
    return flavor


def _counting(monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    calls = {"addons": 0}
    original = layout.Layout._children

    def children(
        self: layout.Layout, rel: tuple[str, ...], report: object
    ) -> list[os.DirEntry[str]]:
        if len(rel) == 2 and rel[1].casefold() == "addons":
            calls["addons"] += 1
        return original(self, rel, report)  # type: ignore[arg-type]

    monkeypatch.setattr(layout.Layout, "_children", children)
    return calls


def test_every_folder_is_sized_positive_control_constructed(tmp_path: Path) -> None:
    lay = layout.Layout(_flavor(tmp_path))
    sizes = lay.addon_sizes([a.name for a in lay.addons()])
    assert len(sizes) == N
    assert all(s.complete and s.files == 1 for s in sizes)


def test_the_addons_folder_is_listed_a_bounded_number_of_times_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lay = layout.Layout(_flavor(tmp_path))
    names = [a.name for a in lay.addons()]
    calls = _counting(monkeypatch)
    lay.addon_sizes(names)
    # Once (or a few times) for the whole call, not once per name.
    assert calls["addons"] <= 3, f"Interface/AddOns listed {calls['addons']} times for {N} names"
