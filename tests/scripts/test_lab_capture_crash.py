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

import plistlib
import unicodedata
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
LOGIN = "labtester"  # an invented login name
HOST = "Labtesters-Mac"  # an invented computer name
REAL = Path(__file__).resolve().parents[2] / "lab/core/tests/fixtures/macos-71309/forever/Errors"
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


REAL_MACHINE_HOSTS = lab_capture._machine_hosts  # before the fixture below replaces it


@pytest.fixture(autouse=True)
def machine(monkeypatch: pytest.MonkeyPatch) -> None:
    """This machine's login and computer names, as the tool would read them."""
    monkeypatch.setattr(lab_capture, "_machine_logins", lambda: [LOGIN, Path.home().name])
    monkeypatch.setattr(lab_capture, "_machine_hosts", lambda: [HOST])


@pytest.mark.parametrize(
    ("app", "extra"),
    [
        pytest.param(
            home_app(), "Module: /Users/someoneelse/x.dylib", id="constructed-second-login"
        ),
        pytest.param(
            home_app(), f"Module: {Path.home()}/x.dylib", id="constructed-own-home-elsewhere"
        ),
        pytest.param(home_app(), f"User: {LOGIN}", id="constructed-user-line"),
        pytest.param(home_app(), f"Computer: {HOST}", id="constructed-computer-line"),
        pytest.param(f"/Applications/{EMAIL}/x.app", "", id="constructed-email-on-app"),
        pytest.param(f"/Applications/{BATTLETAG}/x.app", "", id="constructed-battletag-on-app"),
        pytest.param(f"/Applications/{ACCOUNT_NAME}/x.app", "", id="constructed-account-on-app"),
        pytest.param(f"/Applications/{OWN_GUID}/x.app", "", id="constructed-own-guid-on-app"),
        pytest.param(f"~{LOGIN}/Games/x.app", "", id="constructed-tilde-login"),
        pytest.param(f"/x%2FUsers%2F{LOGIN}/x.app", "", id="constructed-percent-home"),
        pytest.param(
            f"/private/var/folders/ab/{LOGIN}/T/x.app", "", id="constructed-var-folders-login"
        ),
        pytest.param(f"/opt/{LOGIN}/x.app", "", id="constructed-login-outside-home"),
        pytest.param(f"/Volumes/{HOST}/x.app", "", id="constructed-computer-name"),
    ],
)
def test_constructed_crash_report_with_an_identifier_is_refused(
    app: str, extra: str, install: Path, tmp_path: Path
) -> None:
    _put(install, report(app, extra=extra))
    out = tmp_path / "incoming"
    assert capture(install, out, "--flavor", "_retail_", "--crash", NAME) != 0
    assert OUT_PATH not in outputs(out)


def test_crash_problems_names_each_layer_constructed() -> None:
    shaped = report("/Volumes/Labdisk/x.app")
    assert lab_capture.crash_problems(shaped, shaped, [LOGIN], [HOST]) == []
    odd = report("/Volumes/Labdisk/x.app", extra=f"User: {LOGIN}")
    labels = lab_capture.crash_problems(odd, odd, [LOGIN], [HOST])
    assert labels == [f"{lab_capture.CRASH_SHAPE_LABEL} x1", f"{lab_capture.CRASH_LOGIN_LABEL} x1"]
    assert LOGIN not in " ".join(labels)


def test_real_reports_hold_only_proven_shapes() -> None:
    for path in sorted(REAL.glob("*.txt")):
        data = path.read_bytes()
        assert lab_capture.crash_problems(data, data, [], []) == [], path.name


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


SHOWN = "Lab Tester's MacBook Pro"  # an invented display name


def test_constructed_mac_display_name_is_read_from_its_plist(tmp_path: Path) -> None:
    plist = tmp_path / "preferences.plist"
    plist.write_bytes(plistlib.dumps({"System": {"System": {"ComputerName": SHOWN}}}))
    assert lab_capture._mac_computer_name(plist) == SHOWN
    assert lab_capture._mac_computer_name(tmp_path / "absent.plist") is None
    (tmp_path / "junk.plist").write_bytes(b"not a plist")
    assert lab_capture._mac_computer_name(tmp_path / "junk.plist") is None
    plist.write_bytes(plistlib.dumps({"System": {}}))
    assert lab_capture._mac_computer_name(plist) is None


def test_constructed_mac_display_name_is_one_of_the_host_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lab_capture, "_mac_computer_name", lambda: SHOWN)
    assert SHOWN in REAL_MACHINE_HOSTS()
    monkeypatch.setattr(lab_capture, "_mac_computer_name", lambda: None)
    assert SHOWN not in REAL_MACHINE_HOSTS()


@pytest.mark.parametrize("spelling", [SHOWN, SHOWN.upper(), SHOWN.lower()])
def test_constructed_mac_display_name_in_any_casing_is_refused(spelling: str) -> None:
    data = report(f"/Volumes/{spelling}/x.app")
    labels = lab_capture.crash_problems(data, data, [], [SHOWN])
    assert labels == [f"{lab_capture.CRASH_HOST_LABEL} x1"]
    # A word that merely contains it does not count (whole words only).
    longer = report(f"/Volumes/{SHOWN}s/x.app")
    assert lab_capture.crash_problems(longer, longer, [], [SHOWN]) == []


CURLY = "Lab Tester\u2019s MacBook Pro"  # an invented display name, curly apostrophe


@pytest.mark.parametrize(
    "spelling",
    [
        pytest.param("Lab Tester's MacBook Pro", id="constructed-straight-apostrophe"),
        pytest.param("Lab Tester`s MacBook Pro", id="constructed-backtick"),
        pytest.param("LAB TESTER\u02bcS MACBOOK PRO", id="constructed-modifier-upper"),
    ],
)
def test_constructed_display_name_in_another_apostrophe_is_refused(spelling: str) -> None:
    data = report(f"/Volumes/{spelling}/x.app")
    assert lab_capture.crash_problems(data, data, [], [CURLY]) == [
        f"{lab_capture.CRASH_HOST_LABEL} x1"
    ]


def test_constructed_display_name_in_nfd_is_refused() -> None:
    shown = "Zo\u00eb\u2019s Mac"  # precomposed e-diaeresis
    nfd = unicodedata.normalize("NFD", shown)
    assert nfd != shown
    data = report(f"/Volumes/{nfd}/x.app")
    assert lab_capture.crash_problems(data, data, [], [shown]) == [
        f"{lab_capture.CRASH_HOST_LABEL} x1"
    ]


def test_constructed_first_name_from_the_display_name_is_a_host_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lab_capture, "_mac_computer_name", lambda: CURLY)
    hosts = REAL_MACHINE_HOSTS()
    assert "Lab Tester" in hosts and CURLY in hosts
    data = report("/Users/Shared/lab tester/x.app")
    assert lab_capture.crash_problems(data, data, [], hosts) == [
        f"{lab_capture.CRASH_HOST_LABEL} x1"
    ]
    monkeypatch.setattr(lab_capture, "_mac_computer_name", lambda: "Al\u2019s Mac")
    assert "Al" not in REAL_MACHINE_HOSTS()  # shorter than 3: not used alone


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(b"<?xml version='1.0'?><plist><dict><key>a", id="constructed-truncated-xml"),
        pytest.param(
            b"<plist><dict><key>x</key><integer>1e</integer></dict></plist>",
            id="constructed-bad-value",
        ),
        pytest.param(b"bplist00\xff\xff\xff", id="constructed-bad-binary"),
    ],
)
def test_constructed_malformed_plist_is_absent(body: bytes, tmp_path: Path) -> None:
    plist = tmp_path / "preferences.plist"
    plist.write_bytes(body)
    assert lab_capture._mac_computer_name(plist) is None


@pytest.mark.parametrize(
    "spelling",
    [
        pytest.param("Lab Testers MacBook Pro", id="constructed-dropped-apostrophe"),
        pytest.param("Lab-Testers-MacBook-Pro", id="constructed-hyphenated"),
    ],
)
def test_constructed_display_name_without_its_apostrophe_is_refused(spelling: str) -> None:
    data = report(f"/Volumes/{spelling}/x.app")
    assert lab_capture.crash_problems(data, data, [], [CURLY]) == [
        f"{lab_capture.CRASH_HOST_LABEL} x1"
    ]


def test_constructed_first_name_with_an_s_is_a_host_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lab_capture, "_mac_computer_name", lambda: CURLY)
    assert "Lab Testers" in REAL_MACHINE_HOSTS()


def test_constructed_malformed_date_in_the_plist_is_absent(tmp_path: Path) -> None:
    plist = tmp_path / "preferences.plist"
    plist.write_bytes(
        b'<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict>'
        b"<key>System</key><date>not a date</date></dict></plist>"
    )
    assert lab_capture._mac_computer_name(plist) is None
