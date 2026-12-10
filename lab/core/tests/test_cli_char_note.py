"""`wowlab char note set|show|clear` and `char gear`'s `today` (M25-15).

The note: on the Forever launch client's capture (`macos-70888/`, flavor
folder `_forever_` as its provenance row names it, one character
`1/Sandgraal-Rizzen`) copied into `tmp_path`, with the user data directory
redirected there. Every case checks that the install's bytes are unchanged
(L1): only wowlab's own `notes.json` is written. The notes are
`constructed` text.

Today: on the `macos` capture, the only one holding a Syndicator file
(`SavedVariables/Syndicator.lua`, character `Labchard Labrealme`), with the
captured `1/Labchard-Labrealmg` record copied to `1/Labchard-Labrealme` so
the folder names the character Syndicator keeps (the scrub renamed the two
apart). A Syndicator file whose bags are nearly full is `constructed`.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path
from typing import Any

import platformdirs
import pytest
from typer.testing import CliRunner

from wowlab_core import cli, install, live

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FLAVOR = "_forever_"  # macos-70888's provenance row; tests may name it (L6)
BETA = "_classic_beta_"  # macos's provenance row
CHARACTER = "1/Sandgraal-Rizzen"
ACCOUNT = "LABACCOUNTA"
BETA_ACCOUNT = "90000001#6"
SYNDICATOR = FIXTURES / "macos/forever/WTF/Account/90000001#6/SavedVariables/Syndicator.lua"
NOTE = "Farm the cloak in Ironforge\nthen\tbank — Ünd"  # constructed

runner = CliRunner()


def _redirect(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "userdata" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: data)
    monkeypatch.setattr(
        platformdirs, "user_config_path", lambda *a, **k: tmp_path / "userconfig" / "wowlab"
    )


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    _redirect(tmp_path, monkeypatch)
    wow = tmp_path / "World of Warcraft"
    wow.mkdir()
    shutil.copy2(FIXTURES / "macos-70888" / ".build.info", wow / ".build.info")
    shutil.copytree(FIXTURES / "macos-70888" / "forever", wow / FLAVOR)
    monkeypatch.setenv(install.ENV_ROOT, str(wow))
    monkeypatch.chdir(tmp_path)
    return wow


@pytest.fixture
def beta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The `macos` capture, with `1/Labchard-Labrealme` the character
    Syndicator keeps, its record written last."""
    _redirect(tmp_path, monkeypatch)
    wow = tmp_path / "World of Warcraft"
    wow.mkdir()
    shutil.copy2(FIXTURES / "macos" / ".build.info", wow / ".build.info")
    shutil.copytree(FIXTURES / "macos" / "forever", wow / BETA)
    chars = wow / BETA / "WTF" / "Account" / BETA_ACCOUNT / "1"
    shutil.copytree(chars / "Labchard-Labrealmg", chars / "Labchard-Labrealme")
    later = 1_800_000_000_000_000_000
    os.utime(chars / "Labchard-Labrealme" / "SavedVariables" / "WowLab.lua", ns=(later, later))
    monkeypatch.setenv(install.ENV_ROOT, str(wow))
    monkeypatch.chdir(tmp_path)
    return wow


def _state(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _store(tmp_path: Path) -> Path:
    return tmp_path / "userdata" / "wowlab" / "notes.json"


def run(*args: str, stdin: str | None = None) -> Any:
    return runner.invoke(cli.app, list(args), input=stdin)


def ok(*args: str) -> Any:
    result = run(*args)
    assert result.exit_code == 0, (result.stdout, result.stderr, result.exception)
    return result


def _who(*extra: str) -> tuple[str, ...]:
    return ("--character", "Sandgraal-Rizzen", *extra)


# ─── char note ───────────────────────────────────────────────────────────────


def test_set_show_and_clear_round_trip_and_change_only_wowlabs_file(
    root: Path, tmp_path: Path
) -> None:
    before = _state(root)
    done = json.loads(ok("char", "note", "set", NOTE, *_who("--yes", "--json")).stdout)
    assert done["changed"] is True and done["dry_run"] is False
    assert done["before"] is None and done["note"]["text"] == NOTE
    assert (done["flavor_folder"], done["account"], done["character"]) == (
        FLAVOR,
        ACCOUNT,
        CHARACTER,
    )
    assert done["file"] == str(_store(tmp_path))
    shown = json.loads(ok("char", "note", "show", *_who("--json")).stdout)
    assert shown["note"]["text"] == NOTE
    assert shown["note"]["saved_at"] == done["note"]["saved_at"]
    # The text form prints the note's lines as they are (the tab escaped).
    assert ok("char", "note", "show", *_who()).stdout.splitlines() == [
        "Farm the cloak in Ironforge",
        "then\\x09bank — Ünd",
    ]
    # `char gear` carries it for the page.
    gear = json.loads(ok("char", "gear", *_who("--json")).stdout)
    assert gear["today"]["note"]["text"] == NOTE and gear["today"]["note_absent"] is None
    cleared = json.loads(ok("char", "note", "clear", *_who("--yes", "--json")).stdout)
    assert cleared["changed"] is True and cleared["note"] is None
    assert cleared["before"]["text"] == NOTE
    assert json.loads(ok("char", "note", "show", *_who("--json")).stdout)["note"] is None
    assert _state(root) == before


def test_a_dry_run_and_the_plan_write_nothing(root: Path, tmp_path: Path) -> None:
    plan = json.loads(ok("char", "note", "set", NOTE, *_who("--dry-run", "--json")).stdout)
    assert plan["dry_run"] is True and plan["changed"] is True
    assert plan["plan_lines"] == [
        f"Keep a note for {CHARACTER} in account {ACCOUNT} ({len(NOTE)} characters)."
    ]
    assert plan["note"] is None
    # Without --yes and with stdin closed, it asks and writes nothing.
    declined = run("char", "note", "set", NOTE, *_who(), stdin="")
    assert declined.exit_code != 0
    assert not _store(tmp_path).exists()


def test_the_same_note_again_changes_nothing_and_a_new_one_replaces_it(root: Path) -> None:
    ok("char", "note", "set", "one", *_who("--yes"))
    same = json.loads(ok("char", "note", "set", "one", *_who("--yes", "--json")).stdout)
    assert same["changed"] is False
    assert same["plan_lines"] == [
        f"The note for {CHARACTER} in account {ACCOUNT} already says this; nothing would change."
    ]
    new = json.loads(ok("char", "note", "set", "two words", *_who("--yes", "--json")).stdout)
    assert new["plan_lines"] == [
        f"Replace the note for {CHARACTER} in account {ACCOUNT} (3 characters) with the new "
        "one (9 characters)."
    ]
    assert new["before"]["text"] == "one" and new["note"]["text"] == "two words"


def test_clear_with_no_note_changes_nothing(root: Path, tmp_path: Path) -> None:
    done = json.loads(ok("char", "note", "clear", *_who("--yes", "--json")).stdout)
    assert done["changed"] is False and done["note"] is None
    assert ok("char", "note", "show", *_who()).stdout.strip() == (
        f"No note for {CHARACTER} in account {ACCOUNT}."
    )
    assert not _store(tmp_path).exists()


@pytest.mark.parametrize(
    "text",
    ["", "   ", "x" * 2001, "red \x1b[31m"],
    ids=lambda v: f"constructed: {v[:12]!r}",
)
def test_a_note_wowlab_does_not_keep_is_refused_constructed(
    root: Path, tmp_path: Path, text: str
) -> None:
    result = run("char", "note", "set", text, *_who("--yes"))
    assert result.exit_code == 2 and "not kept" in result.stderr
    assert not _store(tmp_path).exists()


def test_an_unknown_character_is_refused(root: Path, tmp_path: Path) -> None:
    result = run("char", "note", "set", "x", "--character", "Nobody", "--yes")
    assert result.exit_code != 0
    assert not _store(tmp_path).exists()


def test_a_damaged_notes_file_is_said_in_gear_and_refused_by_note(
    root: Path, tmp_path: Path
) -> None:
    store = _store(tmp_path)
    store.parent.mkdir(parents=True)
    store.write_bytes(b"not json")  # constructed
    gear = json.loads(ok("char", "gear", *_who("--json")).stdout)
    assert gear["today"]["note"] is None
    assert gear["today"]["note_absent"].startswith("Your notes could not be read:")
    result = run("char", "note", "set", "x", *_who("--yes"))
    assert result.exit_code == 1 and "not a notes file" in result.stderr
    assert store.read_bytes() == b"not json"


# ─── char gear's today ───────────────────────────────────────────────────────


def test_today_reads_the_bags_from_syndicator_and_the_professions(beta: Path) -> None:
    before = _state(beta)
    report = json.loads(ok("char", "gear", "--json").stdout)
    assert report["character"] == "1/Labchard-Labrealme"
    today = report["today"]
    # The capture's bags: 36 slots in five bags (a sixth place holds no bag),
    # 10 empty. No item table is cached, so the general bags are not told
    # apart: every bag counts, profession bags included.
    assert today["bags"] == {
        "slots": 36,
        "free": 10,
        "general_slots": None,
        "general_free": None,
        "general_only": False,
        "nearly_full": False,
        "file": f"WTF/Account/{BETA_ACCOUNT}/SavedVariables/Syndicator.lua",
    }
    assert today["bags_absent"] is None
    # The record's four professions, skill against cap; no SkillLine table is
    # cached, so no names.
    assert [(p["skill_line"], p["rank"], p["max_rank"], p["to_cap"]) for p in today["professions"]] == [
        (182, 8, 75, 67),
        (393, 88, 150, 62),
        (129, 63, 150, 87),
        (185, 58, 150, 92),
    ]  # fmt: skip
    assert today["rested_absent"] == "no file wowlab reads records rested XP"
    assert today["note"] is None and today["note_absent"] is None
    assert today["backup"] == {
        "subtree": f"WTF/Account/{BETA_ACCOUNT}/1/Labchard-Labrealme",
        "name_stem": "Labchard-Labrealme",
        "files": [],
        "folders": ["SavedVariables"],
    }
    assert today["saved_ns"] == 1_800_000_000_000_000_000
    # The text wraps to the terminal; compared with its spaces run together.
    text = " ".join(ok("char", "gear").stdout.split())
    assert (
        "As of your last logout or /reload (" in text
        and "Rested XP: not recorded (no file wowlab reads records rested XP) "
        "Bags: 10 of 36 slots free, all bags, profession bags included (as Syndicator last "
        "saved them) "
        "skill line 182: 8, 67 to this rank's cap of 75 "
        "skill line 393: 88, 62 to this rank's cap of 150 "
        "skill line 129: 63, 87 to this rank's cap of 150 "
        "skill line 185: 58, 92 to this rank's cap of 150"
        in text
    )
    assert "nearly full" not in text
    assert _state(beta) == before


def test_another_character_is_not_in_syndicator(beta: Path) -> None:
    report = json.loads(ok("char", "gear", "--character", "Labcharb-Labrealmf", "--json").stdout)
    assert report["today"]["bags"] is None
    assert report["today"]["bags_absent"] == "Syndicator lists no character of this name"
    text = " ".join(ok("char", "gear", "--character", "Labcharb-Labrealmf").stdout.split())
    assert "Bags: not recorded (Syndicator lists no character of this name)" in text


def test_no_syndicator_file_says_so(root: Path) -> None:
    today = json.loads(ok("char", "gear", *_who("--json")).stdout)["today"]
    assert today["bags"] is None
    assert today["bags_absent"] == "the Syndicator addon saves no bags in this account"
    assert today["backup"]["files"][:2] == ["AddOns.txt", "bindings-cache.wtf"]
    assert today["backup"]["folders"] == ["SavedVariables"]


# Constructed: the `Item` table rows of the capture's four bag items, as a
# cached table would give them: the Skinning Satchel and the Mining Pack are
# containers of a profession subclass (not 0, Bag); Hearthstone is no bag.
_ITEM_ROWS = [
    {"ID": "277114", "ClassID": "1", "SubclassID": "7"},
    {"ID": "277115", "ClassID": "1", "SubclassID": "6"},
    {"ID": "6948", "ClassID": "15", "SubclassID": "0"},
]


def test_profession_bags_are_not_general_space_on_the_capture(
    beta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The macos capture's four bags are all profession bags (three
    Skinning Satchels and a Mining Pack): with the item table, only the
    backpack's 20 slots count, all of them filled, so the bags are nearly
    full though 10 profession-bag slots are empty."""
    from wowlab_core import gamedata

    real = gamedata.cached_rows

    def cached(name: str, version: str, **kw: Any) -> Any:
        return _ITEM_ROWS if name == "Item" else real(name, version, **kw)

    monkeypatch.setattr(gamedata, "cached_rows", cached)
    today = json.loads(ok("char", "gear", "--json").stdout)["today"]
    bags = today["bags"]
    assert (bags["slots"], bags["free"]) == (36, 10)
    assert (bags["general_slots"], bags["general_free"]) == (20, 0)
    assert bags["general_only"] is True and bags["nearly_full"] is True
    assert (
        "Bags: nearly full, 0 of 20 slots free in general bags (10 of 36 with profession bags)"
        " (as Syndicator last saved them)"
    ) in " ".join(ok("char", "gear").stdout.split())


def test_a_bag_the_table_lacks_counts_every_bag(
    beta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from wowlab_core import gamedata

    monkeypatch.setattr(gamedata, "cached_rows", lambda name, version, **kw: _ITEM_ROWS[:1])
    bags = json.loads(ok("char", "gear", "--json").stdout)["today"]["bags"]
    assert bags["general_slots"] is None and bags["general_only"] is False


# Constructed: Syndicator's layout as the capture holds it, two bags of four
# slots and a place with no bag, `free` of the eight slots empty.
def _syndicator(free: int) -> bytes:
    filled = '{\r\n["itemCount"] = 1,\r\n["itemID"] = 6948,\r\n},\r\n'
    empty = "{\r\n},\r\n"
    slots = [empty] * free + [filled] * (8 - free)
    bag = lambda part: "{\r\n" + "".join(part) + "},\r\n"  # noqa: E731
    text = (
        'SYNDICATOR_DATA = {\r\n["Characters"] = {\r\n["Labchard Labrealme"] = {\r\n'
        '["details"] = {\r\n["character"] = "Labchard Labrealme",\r\n["realm"] = "",\r\n},\r\n'
        '["bags"] = {\r\n' + bag(slots[:4]) + "{\r\n},\r\n" + bag(slots[4:]) + "},\r\n"
        "},\r\n},\r\n}\r\n"
    )
    return text.encode("utf-8")


@pytest.mark.parametrize(
    ("free", "nearly"), [(0, True), (2, True), (3, False), (8, False)], ids=lambda v: str(v)
)
def test_bags_nearly_full_at_two_free_slots_of_eight_constructed(free: int, nearly: bool) -> None:
    space = live.syndicator_bags(_syndicator(free), ["Labchard Labrealme"])
    assert isinstance(space, live.BagSpace)
    assert (space.slots, space.free) == (8, free)
    assert cli._bags_nearly_full(space.slots, space.free) is nearly


def test_nearly_full_is_a_tenth_of_bigger_bags() -> None:
    assert cli._bags_nearly_full(36, 3) is True
    assert cli._bags_nearly_full(36, 4) is False
    assert cli._bags_nearly_full(100, 10) is True
    assert cli._bags_nearly_full(100, 11) is False


def test_nearly_full_bags_show_in_gear_constructed(beta: Path) -> None:
    syn = beta / BETA / "WTF" / "Account" / BETA_ACCOUNT / "SavedVariables" / "Syndicator.lua"
    syn.write_bytes(_syndicator(1))
    today = json.loads(ok("char", "gear", "--json").stdout)["today"]
    assert today["bags"]["nearly_full"] is True and today["bags"]["free"] == 1
    assert "Bags: nearly full, 1 of 8 slots free, all bags, profession bags included" in (
        " ".join(ok("char", "gear").stdout.split())
    )


def test_the_real_syndicator_counts() -> None:
    space = live.syndicator_bags(SYNDICATOR.read_bytes(), ["Labchard Labrealme"])
    assert space == live.BagSpace(slots=36, free=10)
    # Each bag place after the backpack is told by the bag item in it.
    kinds = {277114: False, 277115: False}.get  # constructed: the two kinds
    told = live.syndicator_bags(SYNDICATOR.read_bytes(), ["Labchard Labrealme"], kinds)
    assert told == live.BagSpace(slots=36, free=10, general_slots=20, general_free=0)
    every = live.syndicator_bags(SYNDICATOR.read_bytes(), ["Labchard Labrealme"], lambda i: True)
    assert every == live.BagSpace(slots=36, free=10, general_slots=36, general_free=10)
    assert live.syndicator_bags(SYNDICATOR.read_bytes(), ["Nobody"]) == (
        "Syndicator lists no character of this name"
    )


def test_a_profile_name_stem_is_a_profile_name() -> None:
    assert cli._backup_stem("Labchard-Labrealme") == "Labchard-Labrealme"
    assert cli._backup_stem("Ündead") == "Undead"  # constructed
    assert cli._backup_stem("Ündead Ünd") == "Undead-Und"  # constructed
    assert cli._backup_stem("神神") == "character"  # constructed: nothing folds to ASCII
    assert len(cli._backup_stem("a" * 80)) == 40


def test_kept_gear_carries_no_today() -> None:
    assert cli.CharGearReport.model_fields["today"].default is None
