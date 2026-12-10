"""`wowlab blizzard compare` (M25-33): two saved profiles' gear, slot by slot.

The install, the redirected user folders and the refused sockets are
`test_cli_blizzard.py`'s. The saved fetches are made from the
**constructed** replies of `test_geardiff.py` (provenance there) and saved
with `bnet.save_profile`; the command asks Blizzard nothing, and no test
reads or writes a real install.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import test_cli_blizzard as cli_tab
import test_geardiff as diff_tab
from test_cli_blizzard import no_network, root, user_data  # noqa: F401  (autouse)
from typer.testing import CliRunner

from wowlab_core import bnet, cli

runner = CliRunner()
item = diff_tab.item
YOU = "Sandgraal-Rizzen"
THEM = "Gorvak-Rizzen"


def run(*args: str) -> Any:
    return runner.invoke(cli.app, ["blizzard", "compare", *args])


def save(name: bnet.Name, rows: list[dict[str, Any]] | None) -> None:
    profile, raw = diff_tab.fetched(name, rows)
    bnet.save_profile(profile, raw)


def _both() -> None:
    save(
        diff_tab.YOU,
        [
            item("HEAD", "Cap", 1, stats={"STAMINA": 3}),
            item("MAIN_HAND", "Oak Staff", 20, inv="TWOHWEAPON", stats={"INTELLECT": 10}),
        ],
    )
    save(
        diff_tab.THEM,
        [
            item("HEAD", "Helm", 2, stats={"STAMINA": 5}),
            item("MAIN_HAND", "Sword", 21, inv="WEAPON", stats={"INTELLECT": 6}),
            item("OFF_HAND", "Orb", 22, inv="HOLDABLE", stats={"INTELLECT": 6}),
        ],
    )


def test_compare_reads_two_saved_profiles_and_asks_nothing_constructed(
    monkeypatch: Any,
) -> None:
    _both()
    asked: list[object] = []
    monkeypatch.setattr(bnet, "urllib_send", lambda r: asked.append(r))
    done = run(YOU, "Gorvak Rizzen", "--json")
    assert done.exit_code == 0, done.output
    report = json.loads(done.stdout)
    cli.BlizzardCompareReport.model_validate(report)
    assert (report["yours"], report["theirs"], report["region"]) == (
        "Sandgraal Rizzen",
        "Gorvak Rizzen",
        "us",
    )
    assert report["absent"] is None and report["yours_gear"]["status"] == "ok"
    diff = report["diff"]
    assert [r["slot"] for r in diff["slots"]] == ["HEAD", "HANDS_PAIR"]
    assert diff["outgeared"] == ["Head", "Main Hand and Off Hand"]
    assert asked == []


def test_compare_text_names_the_slots_they_out_gear_you_in_constructed() -> None:
    _both()
    done = run(YOU, THEM)
    assert done.exit_code == 0, done.output
    lines = done.stdout.splitlines()
    assert lines[0] == "Sandgraal Rizzen against Gorvak Rizzen (US), from Blizzard's saved fetches"
    text = " ".join(line.strip() for line in lines)
    assert "They out-gear you in: Head, Main Hand and Off Hand" in text
    assert "All gear, they have +2 Stamina, +2 Intellect" in text
    assert "Head: you Cap, they Helm; they have +2 Stamina (they out-gear you)" in text
    assert "[verify]" not in done.stdout and "M25" not in done.stdout


def test_compare_with_nothing_saved_says_what_to_fetch_constructed() -> None:
    save(diff_tab.THEM, [item("HEAD", "Helm", 2)])
    done = run(YOU, THEM, "--json")
    assert done.exit_code == 0, done.output
    report = json.loads(done.stdout)
    assert report["diff"] is None and report["yours_gear"] is None
    assert report["absent"].startswith("nothing is saved from Blizzard for Sandgraal Rizzen")
    text = run(YOU, THEM).stdout
    assert text.startswith("Sandgraal Rizzen against Gorvak Rizzen (US): nothing compared;")


def test_compare_with_no_gear_saved_for_them_says_so_constructed() -> None:
    save(diff_tab.YOU, [item("HEAD", "Cap", 1)])
    save(diff_tab.THEM, None)
    report = json.loads(run(YOU, THEM, "--json").stdout)
    assert report["diff"] is None and report["theirs_gear"]["status"] == "not_found"
    assert report["absent"].startswith("no gear is saved from Blizzard for Gorvak Rizzen (")


def test_compare_refuses_a_name_it_cannot_read() -> None:
    done = run(YOU, "Bad<Name>")
    assert done.exit_code != 0
    assert "each 1 to 24 letters" in done.output


def test_compare_never_writes_the_install_constructed(root: Path) -> None:  # noqa: F811
    _both()
    before = sorted((p, p.stat().st_mtime_ns) for p in root.rglob("*"))
    assert run(YOU, THEM).exit_code == 0
    assert sorted((p, p.stat().st_mtime_ns) for p in root.rglob("*")) == before
    assert cli_tab.FOREVER in {p.name for p in root.iterdir()}


def test_compare_with_neither_side_saved_names_both_constructed() -> None:
    report = json.loads(run(YOU, THEM, "--json").stdout)
    assert report["diff"] is None
    first, second = report["absent"].split("; and ")
    assert first.startswith("nothing is saved from Blizzard for Sandgraal Rizzen;")
    assert second.startswith("nothing is saved from Blizzard for Gorvak Rizzen;")


def test_compare_text_counts_the_mixed_slots_constructed() -> None:
    save(diff_tab.YOU, [item("HEAD", "Cap", 1, stats={"STAMINA": 3})])
    save(diff_tab.THEM, [item("HEAD", "Hood", 2, stats={"SPIRIT": 3})])
    text = " ".join(line.strip() for line in run(YOU, THEM).stdout.splitlines())
    assert "They out-gear you in no slot; 1 slot is mixed (each ahead in something)" in text
