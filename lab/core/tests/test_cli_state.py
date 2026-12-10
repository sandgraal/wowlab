"""`wowlab state import` and `state plan` (M25-37), through Typer's runner.

The install is the captured launch-client tree (`fixtures/macos-70888/`,
build 70888) copied into `tmp_path` with its flavor folder named as its
provenance row says (`_forever_`): its `Config.wtf` (126 CVars), the
character `1/Sandgraal-Rizzen`'s `bindings-cache.wtf` (8 keys),
`macros-cache.txt` (29 macros) and `AddOns.txt` (51 addons), and the
account's empty bindings and macros files. Import, then plan, round-trips
on these real files with nothing found (L4); edits to the desired-state
file or to the copied install are what a plan then reports. Inputs labelled
`constructed` are boundary cases (L8). Nothing here reads or writes a real
install: `WOWLAB_WOW_ROOT` points at the copy, and the user data directory
is redirected into `tmp_path`. Import and plan never write into the install
(L1): the copy's bytes are compared before and after.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tomllib
from pathlib import Path
from typing import Any

import platformdirs
import psutil
import pytest
from typer.testing import CliRunner

from wowlab_core import cli, desiredstate, install

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CAPTURE = FIXTURES / "macos-70888"
FLAVOR = "_forever_"  # the provenance row's flavor folder; tests may name it (L6)
ACCOUNT = "LABACCOUNTA"
CHARACTER = "Sandgraal-Rizzen"
WHO = f"1/{CHARACTER}"
CHAR_DIR = f"WTF/Account/{ACCOUNT}/1/{CHARACTER}"

runner = CliRunner()


@pytest.fixture(autouse=True)
def user_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    redirected = tmp_path / "userdata"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: redirected / "wowlab")
    monkeypatch.delenv("WOWLAB_FLAVOR", raising=False)
    return redirected / "wowlab"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FLAVOR)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.chdir(tmp_path)
    return root


def run(*args: str) -> Any:
    return runner.invoke(cli.app, list(args), terminal_width=10_000)


def _tree(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _import(*more: str) -> dict[str, Any]:
    result = run("state", "import", "--character", CHARACTER, "--json", *more)
    assert result.exit_code == 0, (result.stdout, result.stderr)
    report: dict[str, Any] = json.loads(result.stdout)
    return report


def _plan(*more: str, code: int = 0) -> dict[str, Any]:
    result = run("state", "plan", "--json", *more)
    assert result.exit_code == code, (result.stdout, result.stderr)
    report: dict[str, Any] = json.loads(result.stdout)
    return report


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_import_then_plan_round_trips_on_the_real_files(root: Path, user_data: Path) -> None:
    before = _tree(root)
    report = _import()
    path = user_data / "state" / FLAVOR / ACCOUNT / "1" / f"{CHARACTER}.toml"
    assert report["file"] == str(path)
    assert (report["flavor_folder"], report["account"], report["character"]) == (
        FLAVOR,
        ACCOUNT,
        WHO,
    )
    assert {c["section"]: c["count"] for c in report["counts"]} == {
        "cvars": 126,
        "account_bindings": 0,
        "character_bindings": 8,
        "addons": 51,
        "account_macros": 0,
        "character_macros": 29,
    }
    assert report["skipped"] == [] and report["replaced"] is False
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    assert data["character_bindings"]["Q"] == "MULTIACTIONBAR1BUTTON1"
    assert data["cvars"]["farclip"] == "8000"
    plan = _plan()
    [one] = plan["files"]
    assert one["file"] == str(path) and one["error"] is None
    assert one["drift"] == [] and one["unread"] == []
    assert {c["count"] for c in one["unlisted"]} == {0}
    # Neither command wrote into the install (L1).
    assert _tree(root) == before


def test_plan_reports_each_edit_to_the_file(root: Path, user_data: Path) -> None:
    path = Path(_import()["file"])
    _edit(path, '"farclip" = "8000"', '"farclip" = "6000"')
    _edit(path, '"Q" = "MULTIACTIONBAR1BUTTON1"', '"Q" = "JUMP"')
    _edit(path, '"textLocale" = "enUS"\n', "")
    _edit(path, "[addons]\n", '[addons]\n"NotInstalled" = "enabled"\n')
    _edit(path, "[cvars]\n", '[cvars]\n"wantedOne" = "1"\n')
    [one] = _plan()["files"]
    got = [(d["section"], d["name"], d["want"], d["have"]) for d in one["drift"]]
    assert got == [
        ("cvars", "wantedOne", "1", None),
        ("cvars", "farclip", "6000", "8000"),
        ("character_bindings", "Q", "JUMP", "MULTIACTIONBAR1BUTTON1"),
        ("addons", "NotInstalled", "enabled", None),
    ]
    assert {c["section"]: c["count"] for c in one["unlisted"]}["cvars"] == 1
    text = run("state", "plan").stdout
    assert "4 settings differ from this file" in text
    assert 'CVar wantedOne: file "1", game (no line: set elsewhere or the client default)' in text
    assert 'CVar farclip: file "6000", game "8000"' in text
    assert 'character key Q: file "JUMP", game "MULTIACTIONBAR1BUTTON1"' in text
    assert 'addon NotInstalled: file "enabled", game no line (the game\'s default)' in text
    assert "not in the file, so not compared: 1 CVar" in text


def test_plan_reports_a_change_in_the_game_files(root: Path) -> None:
    _import()
    bindings = root / FLAVOR / CHAR_DIR / "bindings-cache.wtf"
    data = bindings.read_bytes()
    bindings.write_bytes(data.replace(b"bind Q MULTIACTIONBAR1BUTTON1", b"bind Q TOGGLEAUTORUN"))
    macros = root / FLAVOR / CHAR_DIR / "macros-cache.txt"
    first = macros.read_bytes().split(b"\r\n", 3)
    assert first[1] == b"#showtooltip Summon Succubus"
    macros.write_bytes(b"\r\n".join([first[0], b"#showtooltip", *first[2:]]))
    [one] = _plan()["files"]
    got = [(d["section"], d["name"], d["field"], d["want"], d["have"]) for d in one["drift"]]
    assert got[0] == (
        "character_bindings",
        "Q",
        None,
        "MULTIACTIONBAR1BUTTON1",
        "TOGGLEAUTORUN",
    )
    assert got[1][:3] == ("character_macros", "010000000000001D", "body")
    assert len(got) == 2


def test_import_refuses_to_overwrite_without_replace(root: Path) -> None:
    path = Path(_import()["file"])
    _edit(path, '"farclip" = "8000"', '"farclip" = "6000"')
    again = run("state", "import", "--character", CHARACTER)
    assert again.exit_code == 3
    assert "--replace" in again.stderr
    assert '"farclip" = "6000"' in path.read_text(encoding="utf-8")
    assert _import("--replace")["replaced"] is True
    assert '"farclip" = "8000"' in path.read_text(encoding="utf-8")


def test_import_out_writes_where_named_but_never_in_an_install(root: Path, tmp_path: Path) -> None:
    before = _tree(root)
    out = tmp_path / "mine" / "state.toml"
    assert _import("--out", str(out))["file"] == str(out)
    assert desiredstate.read_file(out).character == WHO
    inside = run(
        "state", "import", "--character", CHARACTER, "--out", str(root / FLAVOR / "x.toml")
    )
    assert inside.exit_code != 0
    assert "inside a game install" in inside.stderr
    assert _tree(root) == before
    # --file plans the file named, and only it.
    [one] = _plan("--file", str(out))["files"]
    assert one["file"] == str(out) and one["drift"] == []


def test_import_needs_a_character(root: Path) -> None:
    result = run("state", "import")
    assert result.exit_code == 2
    assert "--character" in result.stderr


def test_plan_with_no_files_needs_no_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(install.ENV_ROOT, str(tmp_path / "nowhere"))
    report = _plan()
    assert report["files"] == [] and report["more"] is False
    assert "No desired-state file" in run("state", "plan").stdout


def test_plan_filters_by_character_and_flavor(root: Path) -> None:
    _import()
    assert len(_plan("--character", CHARACTER)["files"]) == 1
    assert len(_plan("--character", WHO)["files"]) == 1
    assert _plan("--character", "Someone")["files"] == []
    assert _plan("--flavor", "_other_")["files"] == []


def test_a_damaged_or_foreign_file_is_reported_not_fatal_constructed(
    root: Path, user_data: Path
) -> None:
    good = Path(_import()["file"])
    broken = good.parent / "broken.toml"
    broken.write_text("format = ", encoding="utf-8")
    gone = good.parent / "gone.toml"
    gone.write_text(
        good.read_text(encoding="utf-8").replace(f'character = "{WHO}"', 'character = "1/Nobody"'),
        encoding="utf-8",
    )
    deep = good.parent / "deep.toml"
    deep.write_text("x = " + "[" * 5000 + "]" * 5000 + "\n", encoding="utf-8")
    # Exit 1, and every file is still in the report: the good one planned.
    files = {Path(f["file"]).name: f for f in _plan(code=1)["files"]}
    assert files[good.name]["error"] is None
    assert "nests too deeply" in files["deep.toml"]["error"]
    assert "is not TOML" in files["broken.toml"]["error"]
    assert "Nobody" in files["gone.toml"]["error"]
    assert files["gone.toml"]["drift"] == []


def test_an_unreadable_game_file_is_not_compared_constructed(root: Path) -> None:
    path = Path(_import()["file"])
    _edit(path, '"Q" = "MULTIACTIONBAR1BUTTON1"', '"Q" = "JUMP"')
    addons = root / FLAVOR / CHAR_DIR / "AddOns.txt"
    addons.chmod(0)
    if os.access(addons, os.R_OK):
        pytest.skip("this account reads a file with no permissions (root)")
    [one] = _plan()["files"]
    assert [u["section"] for u in one["unread"]] == ["addons"]
    assert [d["section"] for d in one["drift"]] == ["character_bindings"]
    assert "addons" not in {c["section"] for c in one["unlisted"]}
    # Import refuses rather than keep a file with the addons left out.
    again = run("state", "import", "--character", CHARACTER, "--replace")
    assert again.exit_code == 1 and "nothing was written" in again.stderr
    addons.chmod(0o644)


def test_plan_runs_while_the_game_runs(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Both commands only read the game's files, so a running game does not
    stop them (the write commands refuse then; these never write there)."""
    _import()

    class Running:
        pid = 7300

        def name(self) -> str:
            return "World of Warcraft"

        def exe(self) -> str:
            return str(
                root / FLAVOR / "World of Warcraft Classic.app/Contents/MacOS/World of Warcraft"
            )

        def cmdline(self) -> list[str]:
            return [self.exe()]

        def status(self) -> str:
            return "running"

    monkeypatch.setattr(psutil, "process_iter", lambda *a, **k: iter([Running()]))
    assert _plan()["files"][0]["drift"] == []


def test_a_named_file_that_cannot_be_compared_is_reported_and_fails_constructed(
    root: Path, tmp_path: Path
) -> None:
    """Code review C4: `--file` with filters never hides the file named."""
    bad = tmp_path / "bad.toml"
    bad.write_text("format = ", encoding="utf-8")
    [one] = _plan("--file", str(bad), "--character", "X", code=1)["files"]
    assert "is not TOML" in one["error"]
    text = run("state", "plan", "--file", str(bad), "--character", "X")
    assert text.exit_code == 1
    assert "No desired-state file" not in text.stdout
    assert "not compared:" in text.stdout
    good = Path(_import()["file"])
    [other] = _plan("--file", str(good), "--character", "Someone", code=1)["files"]
    assert other["error"] == f"this file is for {WHO} ({FLAVOR}), not --character Someone"


def test_a_setting_the_game_holds_as_bytes_is_unread_not_missing_constructed(root: Path) -> None:
    """Domain D3: a CVar whose value in the game is not UTF-8 is named in
    `unread` with why, and is never drift ("no line")."""
    path = Path(_import()["file"])
    _edit(path, '"farclip" = "8000"', '"farclip" = "6000"')
    config = root / FLAVOR / "WTF" / "Config.wtf"
    config.write_bytes(config.read_bytes().replace(b'SET farclip "8000"', b'SET farclip "8\xff"'))
    [one] = _plan()["files"]
    assert [d["name"] for d in one["drift"]] == []
    assert [(u["section"], u["name"]) for u in one["unread"]] == [("cvars", "farclip")]
    assert "not UTF-8" in one["unread"][0]["reason"]
    assert one["unread"][0]["file"] == "WTF/Config.wtf"
    text = run("state", "plan").stdout
    assert "CVar farclip was not compared:" in text


def test_a_renamed_flavor_folder_is_named_never_remapped_constructed(root: Path) -> None:
    """Domain D5: the file records the product; when its flavor folder is
    gone the plan says so and names the folder with the same product."""
    report = _import()
    path = Path(report["file"])
    product = report["product"]
    assert product and tomllib.loads(path.read_text(encoding="utf-8"))["product"] == product
    _edit(path, f'flavor = "{FLAVOR}"', 'flavor = "_forever_beta_"')
    [one] = _plan(code=1)["files"]
    assert one["error"] == (
        "this file was imported from the flavor folder '_forever_beta_', which this game "
        "folder no longer has (a beta folder is renamed at launch); run wowlab state import "
        f"again, or change flavor = in the file to one of: {FLAVOR} ({FLAVOR} has the same "
        f"product, {product})"
    )
    assert one["drift"] == []


def test_the_bindings_set_in_use_comes_from_the_record(root: Path) -> None:
    """Domain D2: with the lab-addon record of the 71139 capture (its binding
    set is the character's), drift in the account set is marked not in use;
    without a record the plan says it cannot tell."""
    path = Path(_import()["file"])
    _edit(path, '"Q" = "MULTIACTIONBAR1BUTTON1"', '"Q" = "JUMP"')
    _edit(path, "[account_bindings]\n", '[account_bindings]\n"F" = "JUMP"\n')
    [plain] = _plan()["files"]
    assert plain["bindings_in_use"] is None
    assert plain["notes"][0] == (
        "wowlab has no lab-addon record saying which key bindings this character uses"
    )
    assert {d["in_use"] for d in plain["drift"]} == {None}
    record = FIXTURES / "macos-71139" / "forever" / CHAR_DIR / "SavedVariables" / "WowLab.lua"
    shutil.copy2(record, root / FLAVOR / CHAR_DIR / "SavedVariables" / "WowLab.lua")
    [one] = _plan()["files"]
    assert one["bindings_in_use"] == "character"
    assert [(d["section"], d["name"], d["in_use"]) for d in one["drift"]] == [
        ("account_bindings", "F", False),
        ("character_bindings", "Q", True),
    ]
    assert not any("lab-addon record" in n for n in one["notes"])
    text = run("state", "plan").stdout
    assert "account key F (not in use): file" in text


def test_a_macro_is_shown_by_its_first_line_and_id(root: Path) -> None:
    """Domain D8: the real names are one space, so a macro is shown by the
    first line of its body, then its id."""
    path = Path(_import()["file"])
    assert 'name = " "' in path.read_text(encoding="utf-8")
    _edit(
        path,
        'body = "#showtooltip Summon Succubus\\n/cast Summon Succubus"',
        'body = "#showtooltip Summon Succubus\\n/cast Summon Imp"',
    )
    [one] = _plan()["files"]
    [d] = one["drift"]
    assert (d["name"], d["field"], d["label"]) == (
        "010000000000001D",
        "body",
        "#showtooltip Summon Succubus",
    )
    text = run("state", "plan").stdout
    assert 'character macro "#showtooltip Summon Succubus" (010000000000001D), body:' in text
    assert "1 setting differs from this file" in text


def test_the_import_says_the_caveat_and_the_twin_addons_file(root: Path) -> None:
    """Domain D4 and D6: the saved-at-exit caveat shows without --notes; an
    account with the character's other AddOns.txt gets a note naming it."""
    twin = root / FLAVOR / "WTF" / "Account" / ACCOUNT / "Rizzen" / "Sandgraal"
    twin.mkdir(parents=True)
    (twin / "AddOns.txt").write_bytes(b"Questie: enabled\r\n")
    result = run("state", "import", "--character", WHO)
    assert result.exit_code == 0, result.stderr
    assert "this is what the game last saved" in result.stdout
    report = _import("--replace", "--character", WHO)
    assert any("Rizzen/Sandgraal/AddOns.txt is another AddOns.txt" in n for n in report["notes"])
