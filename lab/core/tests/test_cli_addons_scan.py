"""`wowlab addons scan` (M25-22): the static scan as a command.

Each install is built in `tmp_path` from the captured `.build.info` and
`.flavor.info` of `fixtures/macos-70888/` (rows in `fixtures/README.md`) and
constructed addon folders, labelled `constructed` in the test ids. The
captured install has no game-data archives, so the API check is left out
unless a test stands in for the documentation. The user data directory is
redirected, the process table is a fake with no client, and nothing reads
or writes a real install.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import platformdirs
import psutil
import pytest
from typer.testing import CliRunner

from wowlab_core import apidocs, casc, cli, install

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CAPTURE = FIXTURES / "macos-70888"
FLAVOR = "_forever_"  # the capture's flavor folder; tests may name it (L6)

runner = CliRunner()

CORE = b"""local f = loadstring('return 1')
C_Timer.NewTicker(5, function() C_ChatInfo.SendAddonMessage('P', 'm', 'GUILD') end)
leaked = true
C_Lab.Gone()
"""


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    redirected = tmp_path / "userdata" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: redirected)
    monkeypatch.setattr(psutil, "process_iter", lambda *a, **k: iter(()))


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "World of Warcraft"
    (root / FLAVOR).mkdir(parents=True)
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copy2(CAPTURE / "forever" / ".flavor.info", root / FLAVOR / ".flavor.info")
    addons = root / FLAVOR / "Interface" / "AddOns"
    for name, files in {
        "Labaddon": {"Labaddon.toc": b"Core.lua\nGone.lua\n", "Core.lua": CORE},
        "Labclean": {"Labclean.toc": b"Main.lua\n", "Main.lua": b"local x = 1\n"},
    }.items():
        (addons / name).mkdir(parents=True)
        for rel, data in files.items():
            (addons / name / rel).write_bytes(data)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.chdir(tmp_path)
    return root


def _state(root: Path) -> dict[str, tuple[bytes | None, int]]:
    return {
        p.relative_to(root).as_posix(): (
            p.read_bytes() if p.is_file() else None,
            p.lstat().st_mtime_ns,
        )
        for p in sorted(root.rglob("*"))
    }


def _run(*args: str) -> str:
    result = runner.invoke(cli.app, ["addons", "scan", *args], terminal_width=200)
    assert result.exit_code == 0, result.output
    return result.output


def _report(*args: str) -> cli.AddonsScanReport:
    return cli.AddonsScanReport.model_validate_json(_run(*args, "--json"))


def _with_docs(monkeypatch: pytest.MonkeyPatch, unread: tuple[str, ...] = ()) -> None:
    monkeypatch.setattr(casc, "open_source", lambda inst, flavor: object())
    docs = apidocs.ApiDocs(
        version="1.60.1.71309",
        namespaces={"C_Lab": frozenset({"Here"})},
        files=1 + len(unread),
        unread=unread,
    )
    monkeypatch.setattr(apidocs, "read_api_docs", lambda source: docs)


def test_the_text_answer_lists_each_flag_with_its_place_constructed(root: Path) -> None:
    before = _state(root)
    out = _run()
    assert _state(root) == before  # reads only (L1)
    lines = out.splitlines()
    assert lines[0] == "2 addons scanned, 2 Lua files: 1 with flags."
    block = out.split("\n\n")[1].splitlines()
    assert block[0] == (
        "Labaddon  runs text as code 1, sends from a timer 1, sets globals 1, "
        "TOC names a missing file 1"
    )
    assert "  Core.lua:1  calls loadstring, which runs text as code" in block
    assert "  Core.lua:2  calls SendAddonMessage from a repeating timer" in block
    assert "  Core.lua:3  sets the global leaked" in block
    assert "  Labaddon.toc:2  names Gone.lua, which is not in the folder" in block
    assert "Labclean" not in out
    assert cli._SCAN_NO_API in out  # no archives in this install
    assert lines[-1] == "3 notes: --notes shows them"


def test_notes_show_the_standing_notes_constructed(root: Path) -> None:
    out = _run("--notes")
    assert "A flag says what is in an addon's code, not that it is wrong" in out
    assert "Only the addons' .lua files are read, as text" in out


def test_json_holds_every_addon_and_why_the_api_check_was_left_out_constructed(
    root: Path,
) -> None:
    report = _report()
    assert report.flavor_folder == FLAVOR
    by_name = {a.name: a for a in report.scan.addons}
    assert set(by_name) == {"Labaddon", "Labclean"}
    assert by_name["Labclean"].counts == {} and by_name["Labclean"].files_scanned == 1
    assert by_name["Labaddon"].counts == {
        "runs_text_as_code": 1,
        "send_from_timer": 1,
        "sets_global": 1,
        "toc_file_missing": 1,
    }
    api = report.scan.api
    assert api.state == "not_read" and api.version is None and api.reason
    assert report.notes[0] == cli._SCAN_NO_API


def test_with_the_documentation_calls_are_checked_constructed(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_docs(monkeypatch)
    report = _report()
    api = report.scan.api
    assert (api.state, api.version, api.namespaces, api.functions) == ("read", "1.60.1.71309", 1, 1)
    (lab,) = [a for a in report.scan.addons if a.name == "Labaddon"]
    assert [(f.file, f.line) for f in lab.flags if f.kind == "api_not_documented"] == [
        ("Core.lua", 4)
    ]
    out = _run()
    assert out.splitlines()[0].endswith(
        "Calls checked against the API documentation of 1.60.1.71309 (1 namespace)."
    )
    assert cli._SCAN_NO_API not in out
    # A call was flagged: why a flagged call may still work is said without --notes.
    assert "A call is flagged although it works" in out
    assert out.splitlines()[-1] == "2 notes: --notes shows them"
    assert report.notes == cli._SCAN_NOTES


def test_a_partly_read_documentation_says_how_much_constructed(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_docs(monkeypatch, unread=("A.lua", "B.lua"))
    assert _report().scan.api.files == 3
    assert _run().splitlines()[0].endswith("(1 namespace). 2 of its 3 files could not be read.")


def test_no_flagged_call_means_no_api_caveat_constructed(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _with_docs(monkeypatch)
    out = _run("Labclean")
    assert "A call is flagged although it works" not in out
    assert out.splitlines()[-1] == "3 notes: --notes shows them"


def test_folders_named_are_the_ones_scanned_without_case_constructed(root: Path) -> None:
    report = _report("labclean")
    assert [a.name for a in report.scan.addons] == ["Labclean"]


def test_an_unknown_folder_is_a_usage_error_constructed(root: Path) -> None:
    result = runner.invoke(cli.app, ["addons", "scan", "Nope"])
    assert result.exit_code == 2
    assert "no addon folder 'Nope'" in result.output


def test_an_install_with_no_addons_says_so_constructed(root: Path) -> None:
    shutil.rmtree(root / FLAVOR / "Interface")
    out = _run()
    assert out.splitlines()[0] == "No addon folders."
    report = json.loads(_run("--json"))
    assert report["scan"]["addons"] == []
