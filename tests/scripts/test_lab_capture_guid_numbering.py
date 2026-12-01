"""`scripts/lab_capture.py` numbers invented player GUIDs per capture (M25-29).

Before M25-29 a lab-addon file (`WowLabCharDB`, `WowLabCrewDB`) numbered the
other players' GUIDs it held from `Player-9998-00000001` on its own, so two
files of one run could each give `...00000001` to a different player, and a
combat log pseudonymised in the same run could give it to a third. The M24
wave review (docs/handoffs/M24-review.md, follow-ups) asked for one
numbering per capture: one placeholder never names two players across a
run's files, and one player keeps one placeholder in every file. No existing
fixture is re-scrubbed; this changes new captures only.

CONSTRUCTED INPUT (L8: hostile-input and boundary tests). Every tree, GUID
and name below is invented and built in `tmp_path`. No test needs or touches
a real install (ADR-0012).
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

import pytest
from test_lab_capture import ACCOUNT, OWN_GUID, build_install, capture, lab_capture, outputs

CRAFTER_A = "Player-7777-0AAAAAAA"
CRAFTER_B = "Player-7777-0BBBBBBB"
STRANGER = "Player-7777-0CCCCCCC"
INVENTED = re.compile(rb"Player-9998-[0-9A-F]{8}")


def _lua(*lines: str) -> bytes:
    return ("\r\n" + "\r\n".join(lines) + "\r\n").encode()


def _book(*guids: str) -> bytes:
    players = [
        line
        for n, guid in enumerate(guids)
        for line in (f'["Invented{n}-Fakerealm"] = {{', f'["guid"] = "{guid}",', "},")
    ]
    return _lua("WowLabCrewDB = {", '["players"] = {', *players, "},", "}")


@pytest.fixture
def install(tmp_path: Path) -> Path:
    root = tmp_path / "World of Warcraft"
    build_install(root)
    return root


def _saved(install: Path) -> Path:
    return install / "_retail_" / "WTF" / "Account" / ACCOUNT / "SavedVariables"


def _captured(out: Path, name: str) -> bytes:
    (data,) = [c for p, c in outputs(out).items() if p.endswith(f"/SavedVariables/{name}")]
    return data


def _invented_for(original: bytes, captured: bytes) -> dict[str, bytes]:
    """Each real GUID in `original` with the invented GUID at its place in `captured`.

    The books differ only in GUIDs of one length, so offsets line up."""
    assert len(original) == len(captured)
    return {
        m.group(0).decode(): captured[m.start() : m.end()]
        for m in re.finditer(rb"Player-7777-[0-9A-F]{8}", original)
    }


def test_constructed_two_files_of_one_run_never_share_a_placeholder(
    install: Path, tmp_path: Path
) -> None:
    """Two books, each with a different first player: the second file's
    player is not given the first file's `...00000001`."""
    first, second = _book(CRAFTER_A), _book(CRAFTER_B, CRAFTER_A)
    (_saved(install) / "First.lua").write_bytes(first)
    (_saved(install) / "Second.lua").write_bytes(second)
    out = tmp_path / "incoming"
    assert capture(install, out, "--sv", "First.lua", "--sv", "Second.lua") == 0
    one = _invented_for(first, _captured(out, "First.lua"))
    two = _invented_for(second, _captured(out, "Second.lua"))
    # One player keeps one placeholder across the run's files ...
    assert one[CRAFTER_A] == two[CRAFTER_A]
    # ... and one placeholder never names two players.
    assert two[CRAFTER_B] != two[CRAFTER_A]
    by_placeholder: dict[bytes, set[str]] = {}
    for mapping in (one, two):
        for real, invented in mapping.items():
            by_placeholder.setdefault(invented, set()).add(real)
    assert all(len(reals) == 1 for reals in by_placeholder.values()), by_placeholder
    for data in (_captured(out, "First.lua"), _captured(out, "Second.lua")):
        assert b"Player-7777-" not in data and INVENTED.search(data)


def test_constructed_the_run_registry_is_shared_with_combat_logs(tmp_path: Path) -> None:
    """`process` with the run's registry: a lab-addon file and a combat log
    pseudonymised in the same run draw from one numbering."""
    identity = lab_capture.Identity(guids=[OWN_GUID.encode()])
    players = lab_capture.OtherPlayers()
    players.number(STRANGER.encode().upper())  # a combat log met this player first
    source = tmp_path / "Book.lua"
    source.write_bytes(_book(CRAFTER_A))
    item = lab_capture.Item(source, PurePosixPath("Book.lua"), "", "", "savedvariables")
    outcome = lab_capture.process(item, identity, players=players)
    assert list(outcome.problems) == []
    assert b"Player-9998-00000002" in outcome.result.data
    assert b"Player-9998-00000001" not in outcome.result.data


def test_constructed_without_a_registry_a_file_is_numbered_on_its_own(tmp_path: Path) -> None:
    """Direct calls (and the automatic pick's trial scrub) keep the old,
    per-file numbering: nothing they produce is written."""
    identity = lab_capture.Identity(guids=[OWN_GUID.encode()])
    units = lab_capture.labaddon_other_guids(_book(CRAFTER_B), identity)
    assert units is not None
    assert units.guids == {CRAFTER_B.upper().encode(): b"Player-9998-00000001"}
