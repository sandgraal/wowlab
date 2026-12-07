"""`crashreport` on the real crash reports (M25-42, L8).

The two reports the owner's Forever client left in `_forever_/Errors/` on
2026-11-20, captured with `scripts/lab_capture.py --crash` (provenance rows
in `fixtures/README.md`, under `macos-71309/forever/Errors/`). Both are a
client stopped while hung. The tests read copies in `tmp_path`.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from wowlab_core import crashreport

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
ERRORS = FIXTURES / "macos-71309" / "forever" / "Errors"
REAL = sorted(ERRORS.glob("*.txt"))


def test_the_real_reports_are_there() -> None:
    assert [p.name for p in REAL] == [
        "2026-11-20_11.17.07_Crash_25640.txt",
        "2026-11-20_11.50.20_Crash_43169.txt",
    ]


@pytest.mark.parser
@pytest.mark.parametrize("path", REAL, ids=[p.name for p in REAL])
def test_real_report_round_trips_byte_for_byte(path: Path) -> None:
    data = path.read_bytes()
    assert crashreport.serialize(crashreport.parse(data)) == data


@pytest.mark.parser
@pytest.mark.parametrize("path", REAL, ids=[p.name for p in REAL])
def test_real_report_fields(path: Path) -> None:
    report = crashreport.read_report(path, lines=True)
    assert report.state == "read" and report.detail is None
    assert report.marker == "Crash"
    assert report.size == len(path.read_bytes())
    text = report.text
    assert text is not None and report.body is not None and report.body.fields == text
    assert text.app is not None and text.app.startswith("/Volumes/Labdisk/")
    assert text.app.endswith("/World of Warcraft.app")
    assert text.exception == "SIGTERM [HANG]: Terminated"
    assert text.process_id == report.name_process_id
    assert text.thread_id == 259
    assert text.issue_type == "Exception"
    assert text.unclassified == 0 and text.tail_lines == 0 and text.lines == 8
    assert not text.bom and report.body.tail == ""
    assert [line.kind for line in report.body.lines] == [
        "app",
        "rule",
        "exception",
        "process_id",
        "thread_id",
        "rule",
        "blank",
        "issue_type",
    ]
    assert all(line.end == "\n" for line in report.body.lines)


@pytest.mark.parser
def test_real_folder_is_read_newest_first(tmp_path: Path) -> None:
    flavor = tmp_path / "flavor"
    shutil.copytree(ERRORS, flavor / "Errors")
    found = crashreport.read_folder(flavor)
    assert found.folder_state == "read"
    assert [(r.time, r.name_process_id) for r in found.reports] == [
        ("2026-11-20T11:50:20", 43169),
        ("2026-11-20T11:17:07", 25640),
    ]
    assert found.other_files == [] and found.left_out == 0 and found.not_read == 0
    assert all(r.body is None for r in found.reports)  # lines only when asked for
