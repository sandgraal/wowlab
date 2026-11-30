# Probe from review of m23/07-artinstall; reproduces a casc error from `stat` aborting `ArtInstall.fill` instead of passing the entry over
"""Constructed (not a real capture; ADR-0033 layer a): `casc.CascSource.stat`
raises the first `CascMalformedError` or `CascUnsupportedError` it met when
no copy of a file is local (its docstring). `ArtInstall._image` calls
`source.stat(fdid)` outside the `try` that turns a casc error into a
`PassedOver`, so one damaged record on the first crest entry (`file:<id>`)
makes `fill("crest", ...)` raise, and `fill_all` loses every slot after it,
where the module docstring says a file that "is not local ... or does not
decode" is passed over and the next entry tried. The positive control is
the same error raised from `read`, which is passed over. Uses
`test_artinstall`'s constructed tables, textures and fake install; no
install is read or written.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "parser"))

from test_artinstall import ATLAS, DXT1, Character, FakeFiles, _reader

from wowlab_core import casc

ALLIANCE = Character(faction="alliance")


class _StatRaises(FakeFiles):
    def stat(self, fdid: int) -> casc.CascFileStat:
        if fdid == 900:
            raise casc.CascMalformedError("the index and its archive disagree")
        return super().stat(fdid)


def test_constructed_a_stat_error_passes_the_entry_over(tmp_path: Path) -> None:
    files = _StatRaises({500: ATLAS, 900: DXT1})
    filled = _reader(tmp_path, files).fill("crest", ALLIANCE)
    assert filled.entry == "crest-alliance" and filled.image is not None
    assert filled.passed_over[0].file_id == 900


def test_constructed_positive_control_a_read_error_passes_the_entry_over(
    tmp_path: Path,
) -> None:
    files = FakeFiles({500: ATLAS, 900: DXT1})
    files.raises[900] = casc.CascMalformedError("the index and its archive disagree")
    filled = _reader(tmp_path, files).fill("crest", ALLIANCE)
    assert filled.entry == "crest-alliance" and filled.image is not None
    assert filled.passed_over[0].file_id == 900
