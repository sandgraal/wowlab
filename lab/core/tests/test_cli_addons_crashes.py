"""`wowlab addons crashes` (M25-42): the crash reports in Errors/.

The install is a copy in `tmp_path`: `.build.info` and the flavor's
`.flavor.info` from `macos-71139/` and the two real crash reports from
`macos-71309/forever/Errors/` (`cross-capture` in the test ids: the
reports were captured with a later build's install root). Tests with
`constructed` in their ids add files written for the test. Nothing reads or
writes a real install; the user data directory is redirected.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import platformdirs
import pytest
from typer.testing import CliRunner

from wowlab_core import cli, install

FIXTURES = Path(__file__).resolve().parent / "fixtures"
FLAVOR = "_forever_"  # the provenance row's flavor folder; tests may name it (L6)
runner = CliRunner()


@pytest.fixture(autouse=True)
def user_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: tmp_path / "userdata")
    monkeypatch.setattr(platformdirs, "user_config_path", lambda *a, **k: tmp_path / "config")


@pytest.fixture
def flavor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(FIXTURES / "macos-71139" / ".build.info", root / ".build.info")
    (root / FLAVOR).mkdir()
    shutil.copy2(
        FIXTURES / "macos-71139" / "forever" / ".flavor.info", root / FLAVOR / ".flavor.info"
    )
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    return root / FLAVOR


def _with_reports(flavor: Path) -> Path:
    shutil.copytree(FIXTURES / "macos-71309" / "forever" / "Errors", flavor / "Errors")
    return flavor / "Errors"


def run(*args: str) -> Any:
    result = runner.invoke(cli.app, list(args), terminal_width=10_000)
    assert result.exit_code == 0, (result.stdout, result.stderr, result.exception)
    return result


def test_cross_capture_json_lists_the_real_reports(flavor: Path) -> None:
    _with_reports(flavor)
    report = cli.AddonsCrashesReport.model_validate_json(run("addons", "crashes", "--json").stdout)
    assert report.flavor_folder == FLAVOR
    crashes = report.crashes
    assert crashes.folder_state == "read"
    assert [r.name_process_id for r in crashes.reports] == [43169, 25640]
    first = crashes.reports[0]
    assert first.text is not None and first.text.exception == "SIGTERM [HANG]: Terminated"
    assert report.notes
    assert all(r.body is None for r in crashes.reports)  # lines only with --lines


def test_cross_capture_lines_gives_every_line(flavor: Path) -> None:
    _with_reports(flavor)
    report = cli.AddonsCrashesReport.model_validate_json(
        run("addons", "crashes", "--lines", "--json").stdout
    )
    body = report.crashes.reports[0].body
    assert body is not None and len(body.lines) == 8 and body.tail == ""
    out = run("addons", "crashes", "--lines").stdout
    assert "    <Exception.IssueType> Exception" in out


def test_constructed_unknown_lines_are_counted(flavor: Path) -> None:
    errors = flavor / "Errors"
    errors.mkdir()
    (errors / "2026-11-20_11.17.07_Crash_1.txt").write_bytes(
        b"Exception: x\nModule: a\nModule: b\n"
    )
    out = run("addons", "crashes").stdout
    assert "2 lines wowlab does not recognise" in out and "past wowlab's limit" not in out


def test_constructed_lines_past_the_bound_are_counted_apart(flavor: Path) -> None:
    errors = flavor / "Errors"
    errors.mkdir()
    (errors / "2026-11-20_11.17.07_Crash_1.txt").write_bytes(b"Exception: x\n" + b"\n" * 10_004)
    out = run("addons", "crashes").stdout
    assert "5 more lines past wowlab's limit, not read" in out
    assert "does not recognise" not in out


def test_cross_capture_text_has_one_line_per_report(flavor: Path) -> None:
    _with_reports(flavor)
    out = run("addons", "crashes").stdout
    assert "2 crash reports in Errors/:" in out
    assert (
        "  2026-11-20 11:50:20  SIGTERM [HANG]: Terminated  process 43169  "
        "2026-11-20_11.50.20_Crash_43169.txt" in out
    )
    assert out.index("43169") < out.index("25640")
    assert "[verify]" not in out


def test_cross_capture_notes(flavor: Path) -> None:
    _with_reports(flavor)
    out = run("addons", "crashes", "--notes").stdout
    assert "name no addon" in out


def test_no_errors_folder(flavor: Path) -> None:
    out = run("addons", "crashes").stdout
    assert out.startswith("No Errors folder")
    report = cli.AddonsCrashesReport.model_validate_json(run("addons", "crashes", "--json").stdout)
    assert report.crashes.folder_state == "missing" and report.crashes.reports == []


def test_constructed_unreadable_report_says_why(flavor: Path) -> None:
    errors = flavor / "Errors"
    errors.mkdir()
    (errors / "2026-11-20_11.17.07_Crash_1.txt").write_bytes(b"App: \xff\n")
    out = run("addons", "crashes").stdout
    assert "not text wowlab can read" in out


def test_constructed_control_characters_are_escaped(flavor: Path) -> None:
    errors = flavor / "Errors"
    errors.mkdir()
    (errors / "2026-11-20_11.17.07_Crash_1.txt").write_bytes(b"Exception: a\x1b[31mb\n")
    out = run("addons", "crashes").stdout
    assert "\x1b" not in out and "a\\x1b[31mb" in out


def test_the_command_changes_nothing(flavor: Path) -> None:
    errors = _with_reports(flavor)
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in errors.iterdir()}
    run("addons", "crashes", "--json")
    run("addons", "crashes", "--notes")
    after = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in errors.iterdir()}
    assert after == before
    assert sorted(p.name for p in flavor.iterdir()) == [".flavor.info", "Errors"]
