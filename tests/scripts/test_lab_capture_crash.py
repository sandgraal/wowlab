"""`scripts/lab_capture.py`: crash reports under a flavor's `Errors/` (M25-42).

A crash report is captured only when `--crash NAME` names it. This
machine's home folder on its `App:` line becomes `/Volumes/Labdisk`, the
stand-in `--file` uses; a home folder anywhere else in it, an email address,
a BattleTag, the account name or the owner's GUID refuses the file.

CONSTRUCTED INPUT (L8: hostile-input and boundary tests). Every report below
is written for the test in the shape of the two real reports captured in
M25-42 (`docs/LAB_FORMATS.md`, crash reports): invented process ids, an
invented second login, invented identifiers. No test needs or touches a
real install (ADR-0012).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_lab_capture import (
    ACCOUNT_NAME,
    BATTLETAG,
    EMAIL,
    OWN_GUID,
    build_install,
    capture,
    lab_capture,
    outputs,
    tree_state,
)

NAME = "2026-11-20_11.17.07_Crash_25640.txt"
OUT_PATH = f"macos/_retail_/Errors/{NAME}"


def report(app: str, *, extra: str = "") -> bytes:
    """A constructed report of the real files' shape."""
    rule = "=" * 78
    dash = "-" * 78
    return (
        f"App: {app}\n{rule}\nException: SIGTERM [HANG]: Terminated\n"
        f"ProcessID: 25640\nThreadID: 259\n{dash}\n{extra}\n"
        "<Exception.IssueType> Exception\n"
    ).encode()


def home_app() -> str:
    return f"{Path.home()}/Games/World of Warcraft/_retail_/World of Warcraft.app"


@pytest.fixture
def install(tmp_path: Path) -> Path:
    root = tmp_path / "World of Warcraft"
    build_install(root)
    return root


def _put(root: Path, data: bytes, name: str = NAME) -> Path:
    path = root / "_retail_" / "Errors" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def test_constructed_crash_report_is_not_captured_by_default(install: Path, tmp_path: Path) -> None:
    _put(install, report(home_app()))
    out = tmp_path / "incoming"
    assert capture(install, out, "--flavor", "_retail_") == 0
    assert not [p for p in outputs(out) if "/Errors/" in p]


def test_constructed_crash_report_app_home_is_rewritten_and_nothing_else(
    install: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    original = report(home_app())
    _put(install, original)
    before = tree_state(install)
    out = tmp_path / "incoming"
    assert capture(install, out, "--flavor", "_retail_", "--crash", NAME) == 0
    written = outputs(out)[OUT_PATH]
    expected = original.replace(str(Path.home()).encode(), b"/Volumes/Labdisk", 1)
    assert written == expected
    assert written.startswith(b"App: /Volumes/Labdisk/Games/World of Warcraft/")
    assert tree_state(install) == before  # L1: the install is untouched
    rows = [
        line for line in capsys.readouterr().out.splitlines() if line.startswith(f"| `{OUT_PATH}")
    ]
    assert len(rows) == 1
    assert "| crash-report |" in rows[0] and "home-path-rewritten: 1" in rows[0]


def test_constructed_error_marker_is_taken_too(install: Path, tmp_path: Path) -> None:
    name = "2026-09-28_20.01.02_Error_4242.txt"
    _put(install, report(home_app()), name)
    out = tmp_path / "incoming"
    assert capture(install, out, "--flavor", "_retail_", "--crash", name) == 0
    assert f"macos/_retail_/Errors/{name}" in outputs(out)
    assert lab_capture.kind_of(name.casefold()) == "crash-report"


@pytest.mark.parametrize(
    "extra",
    [
        pytest.param("Module: /Users/someoneelse/Library/x.dylib", id="constructed-second-login"),
        pytest.param(f"Module: {Path.home()}/Library/x.dylib", id="constructed-own-home-elsewhere"),
        pytest.param(f"Contact: {EMAIL}", id="constructed-email"),
        pytest.param(f"Player: {BATTLETAG}", id="constructed-battletag"),
        pytest.param(f"Account: {ACCOUNT_NAME}", id="constructed-account-name"),
        pytest.param(f"Guid: {OWN_GUID}", id="constructed-own-guid"),
    ],
)
def test_constructed_crash_report_with_an_identifier_is_refused(
    extra: str, install: Path, tmp_path: Path
) -> None:
    _put(install, report(home_app(), extra=extra))
    out = tmp_path / "incoming"
    assert capture(install, out, "--flavor", "_retail_", "--crash", NAME) != 0
    assert OUT_PATH not in outputs(out)


def test_constructed_second_login_on_the_app_line_is_refused(install: Path, tmp_path: Path) -> None:
    _put(install, report("/Users/someoneelse/Games/World of Warcraft/x.app"))
    out = tmp_path / "incoming"
    assert capture(install, out, "--flavor", "_retail_", "--crash", NAME) != 0
    assert OUT_PATH not in outputs(out)


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"App: x\n\x00\n", id="constructed-nul"),
        pytest.param(b"App: \xff\xfe\n", id="constructed-not-utf8"),
        pytest.param(b"\x1f\x8b\x08\x00", id="constructed-gzip"),
    ],
)
def test_constructed_binary_crash_report_is_refused(
    data: bytes, install: Path, tmp_path: Path
) -> None:
    _put(install, data)
    out = tmp_path / "incoming"
    assert capture(install, out, "--flavor", "_retail_", "--crash", NAME) != 0
    assert OUT_PATH not in outputs(out)


@pytest.mark.parametrize(
    "name",
    [
        "../2026-11-20_11.17.07_Crash_25640.txt",
        "Errors/2026-11-20_11.17.07_Crash_25640.txt",
        "notes.txt",
        "2026-11-20_11.17.07_Crash_25640.txt.bak",
    ],
)
def test_a_crash_name_of_another_shape_stops_the_run(
    name: str, install: Path, tmp_path: Path
) -> None:
    out = tmp_path / "incoming"
    assert capture(install, out, "--flavor", "_retail_", "--crash", name) != 0
    assert not outputs(out)


def test_a_crash_name_found_in_no_flavor_stops_the_run(install: Path, tmp_path: Path) -> None:
    out = tmp_path / "incoming"
    assert capture(install, out, "--crash", NAME) != 0
    assert not outputs(out)


def test_crash_is_an_install_option() -> None:
    assert ("crash", "--crash") in lab_capture._INSTALL_ONLY_OPTIONS


def test_crash_home_edits_touch_only_the_app_line() -> None:
    home = "/Users/labtester"
    data = report(f"{home}/WoW/x.app", extra=f"Other: {home}/y")
    edits = lab_capture.crash_home_edits(data, home)
    assert len(edits) == 1
    start, end, new, reason = edits[0]
    assert data[start:end] == home.encode() and new == b"/Volumes/Labdisk"
    assert reason == "home-path" and start == len(b"App: ")
