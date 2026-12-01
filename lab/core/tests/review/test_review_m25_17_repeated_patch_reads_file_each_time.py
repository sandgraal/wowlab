# Probe from review of m25/17-proposal-validator; reproduces one addon file being read, hashed and patched again for every repeated patch entry before the conflict rule is applied
"""`_patch` reads the target (up to `MAX_FILE_BYTES`), hashes it and applies
the diff, and only then does `_one` claim `(addon, file)` for the conflict
rule. A 1 MiB proposal fits about 3,700 patch entries on one file; against an
8 MiB file the review measured 18.6 s for 200 entries (about 350 s for a full
proposal). The fix is free to claim first or cache the read; either way the
file is read a bounded number of times, not once per entry.

Counted, not timed: every read of the target through `longpath` or
`pathlib` is counted (a `longpath` read counts twice, as it opens
through `Path`), and a few reads are allowed. Constructed addon tree in `tmp_path`. Positive
control: one entry is accepted and reads the file.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
from pathlib import Path
from typing import Any

import pytest

from wowlab_core import longpath, proposal

DATA = b"one\ntwo\nthree\n"
DIFF = "--- a/main.lua\n+++ b/main.lua\n@@ -2 +2 @@\n-two\n+TWO\n"
ENTRY = (
    '\n[[change]]\nop = "patch"\naddon = "Foo"\nfile = "main.lua"\nversion = "1.0"\n'
    f'sha256 = "{hashlib.sha256(DATA).hexdigest()}"\ndiff = {json.dumps(DIFF)}\n'
)
CHARACTER = proposal.Character(name="A-B", binding_commands=frozenset(), spells=frozenset())


def _tree(tmp_path: Path) -> Path:
    addon = tmp_path / "Foo"
    addon.mkdir()
    (addon / "Foo.toc").write_text("## Version: 1.0\nmain.lua\n")
    (addon / "main.lua").write_bytes(DATA)
    return tmp_path


def _counting(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    reads: list[str] = []

    def wrap(owner: Any, name: str) -> None:
        real = getattr(owner, name)

        def counted(path: Any, *a: Any, **k: Any) -> Any:
            if Path(path).name == "main.lua":
                reads.append(name)
            return real(path, *a, **k)

        monkeypatch.setattr(owner, name, counted)

    for name in ("open_read", "read_bytes"):
        wrap(longpath, name)
    for name in ("open", "read_bytes"):
        wrap(pathlib.Path, name)
    return reads


def test_control_one_patch_entry_reads_the_file_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    addons = _tree(tmp_path)
    reads = _counting(monkeypatch)
    verdict = proposal.validate(('character = "A-B"\n' + ENTRY).encode(), CHARACTER, addons=addons)
    assert verdict.ok
    assert reads


def test_repeated_patch_entries_read_the_file_a_bounded_number_of_times_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    addons = _tree(tmp_path)
    reads = _counting(monkeypatch)
    data = ('character = "A-B"\n' + ENTRY * 200).encode()
    verdict = proposal.validate(data, CHARACTER, addons=addons)
    assert not verdict.ok
    conflicted = {r.change for r in verdict.reasons if r.rule == "conflict"}
    assert conflicted >= set(range(1, 200))
    assert len(reads) <= 4, f"main.lua read {len(reads)} times for 200 entries"
