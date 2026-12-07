"""`crashreport` boundary and hostile inputs (constructed, L8).

Every input here is constructed, in the shape of the real reports
(`test_crashreport_fixtures.py`) or against it: CRLF and mixed endings, no
final line break, a byte order mark, a lone CR, a NUL, unknown lines, a
repeated key, ids that are not whole numbers, bytes that are not UTF-8, an
oversize report, links, a name with no real date, a crowded folder. No
real report carries any of these. Test ids carry `constructed`.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from wowlab_core import crashreport

NAME = "2026-11-20_11.17.07_Crash_25640.txt"
SHAPE = (
    b"App: /Volumes/Labdisk/WoW/x.app\n"
    + b"=" * 78
    + b"\nException: SIGTERM [HANG]: Terminated\nProcessID: 25640\nThreadID: 259\n"
    + b"-" * 78
    + b"\n\n<Exception.IssueType> Exception\n"
)

CASES = {
    "empty": b"",
    "shape": SHAPE,
    "crlf": SHAPE.replace(b"\n", b"\r\n"),
    "mixed-endings": b"App: a\r\nException: b\nProcessID: 1\r\n",
    "no-final-break": b"App: a\nException: b",
    "bom": b"\xef\xbb\xbf" + SHAPE,
    "bom-only": b"\xef\xbb\xbf",
    "lone-cr": b"App: a\rstill the app line\nException: b\n",
    "nul-byte": b"App: a\x00b\nException: c\n",
    "unknown-lines": SHAPE + b"Module: Foo.dylib\n  frame 1\n<Other.Key> v\n",
    "repeated-key": b"Exception: first\nException: second\n",
    "only-breaks": b"\n\n\r\n",
    "bad-ids": b"ProcessID: 12a\nThreadID: -3\n",
    "huge-ids": b"ProcessID: 1234567890123456789012\n",
    "trailing-cr": b"App: a\r",
}


@pytest.mark.parser
@pytest.mark.parametrize("data", list(CASES.values()), ids=[f"constructed-{k}" for k in CASES])
def test_constructed_round_trips_byte_for_byte(data: bytes) -> None:
    assert crashreport.serialize(crashreport.parse(data)) == data


@pytest.mark.parser
def test_constructed_crlf_keeps_the_ending_out_of_the_text() -> None:
    text = crashreport.parse(CASES["crlf"])
    assert text.fields.exception == "SIGTERM [HANG]: Terminated"
    assert {line.end for line in text.lines} == {"\r\n"}


@pytest.mark.parser
def test_constructed_unknown_lines_are_kept_and_counted() -> None:
    text = crashreport.parse(CASES["unknown-lines"])
    others = [line.text for line in text.lines if line.kind == "other"]
    assert others == ["Module: Foo.dylib", "  frame 1", "<Other.Key> v"]
    assert text.fields.unclassified == 3


@pytest.mark.parser
def test_constructed_first_of_a_repeated_key_is_the_field() -> None:
    text = crashreport.parse(CASES["repeated-key"])
    assert text.fields.exception == "first"
    assert [line.kind for line in text.lines] == ["exception", "exception"]


@pytest.mark.parser
@pytest.mark.parametrize("case", ["bad-ids", "huge-ids"], ids=lambda c: f"constructed-{c}")
def test_constructed_ids_that_are_not_whole_numbers_are_none(case: str) -> None:
    text = crashreport.parse(CASES[case])
    assert text.fields.process_id is None and text.fields.thread_id is None
    assert text.lines[0].kind == "process_id"  # the line is still classified and kept


@pytest.mark.parser
def test_constructed_bom_is_a_flag_not_text() -> None:
    text = crashreport.parse(CASES["bom"])
    assert text.fields.bom and text.fields.app == "/Volumes/Labdisk/WoW/x.app"


@pytest.mark.parser
def test_constructed_not_utf8_raises() -> None:
    with pytest.raises(crashreport.CrashReportError):
        crashreport.parse(b"App: \xff\xfe\n")


def _folder(tmp_path: Path) -> Path:
    errors = tmp_path / "flavor" / "Errors"
    errors.mkdir(parents=True)
    return errors


@pytest.mark.parser
def test_constructed_not_utf8_report_is_listed_not_parsed(tmp_path: Path) -> None:
    errors = _folder(tmp_path)
    (errors / NAME).write_bytes(b"App: \xff\n")
    report = crashreport.read_folder(errors.parent).reports[0]
    assert report.state == "not_text" and report.text is None and report.detail


@pytest.mark.parser
def test_constructed_oversize_report_is_not_read(tmp_path: Path) -> None:
    errors = _folder(tmp_path)
    (errors / NAME).write_bytes(SHAPE * 10)
    report = crashreport.read_folder(errors.parent, limit=len(SHAPE)).reports[0]
    assert report.state == "too_large" and report.text is None


@pytest.mark.parser
@pytest.mark.skipif(not hasattr(os, "symlink"), reason="no symlinks")
def test_constructed_linked_report_is_not_followed(tmp_path: Path) -> None:
    errors = _folder(tmp_path)
    target = tmp_path / "elsewhere.txt"
    target.write_bytes(SHAPE)
    (errors / NAME).symlink_to(target)
    report = crashreport.read_folder(errors.parent).reports[0]
    assert report.state == "link" and report.text is None


@pytest.mark.parser
@pytest.mark.skipif(not hasattr(os, "symlink"), reason="no symlinks")
def test_constructed_linked_folder_is_not_followed(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    (real / NAME).write_bytes(SHAPE)
    flavor = tmp_path / "flavor"
    flavor.mkdir()
    (flavor / "Errors").symlink_to(real, target_is_directory=True)
    found = crashreport.read_folder(flavor)
    assert found.folder_state == "link" and found.reports == []


@pytest.mark.parser
def test_constructed_folder_states(tmp_path: Path) -> None:
    flavor = tmp_path / "flavor"
    flavor.mkdir()
    assert crashreport.read_folder(flavor).folder_state == "missing"
    (flavor / "Errors").write_bytes(b"")
    assert crashreport.read_folder(flavor).folder_state == "not_a_folder"


@pytest.mark.parser
def test_constructed_subfolder_of_a_report_name_is_not_a_file(tmp_path: Path) -> None:
    errors = _folder(tmp_path)
    (errors / NAME).mkdir()
    report = crashreport.read_folder(errors.parent).reports[0]
    assert report.state == "not_a_file"


@pytest.mark.parser
def test_constructed_names_sort_and_split(tmp_path: Path) -> None:
    errors = _folder(tmp_path)
    names = [
        "2026-11-20_11.17.07_Crash_1.txt",
        "2026-11-21_09.00.00_Error_2.txt",
        "2026-13-40_99.99.99_Crash_3.txt",  # no real date: listed, last, time None
    ]
    for name in names:
        (errors / name).write_bytes(SHAPE)
    for other in ("notes.txt", "2026-11-20_11.17.07_Crash_1.txt.bak", "Crash_1.txt"):
        (errors / other).write_bytes(b"x")
    found = crashreport.read_folder(errors.parent)
    assert [(r.file, r.time, r.marker) for r in found.reports] == [
        ("2026-11-21_09.00.00_Error_2.txt", "2026-11-21T09:00:00", "Error"),
        ("2026-11-20_11.17.07_Crash_1.txt", "2026-11-20T11:17:07", "Crash"),
        ("2026-13-40_99.99.99_Crash_3.txt", None, "Crash"),
    ]
    assert found.other_files == [
        "2026-11-20_11.17.07_Crash_1.txt.bak",
        "Crash_1.txt",
        "notes.txt",
    ]


@pytest.mark.parser
def test_constructed_crowded_folder_counts_what_it_leaves_out(tmp_path: Path) -> None:
    errors = _folder(tmp_path)
    for i in range(12):
        (errors / f"2026-11-20_11.17.{i:02d}_Crash_{i}.txt").write_bytes(SHAPE)
    found = crashreport.read_folder(errors.parent, max_reports=5)
    assert len(found.reports) == 5 and found.left_out == 7
    assert found.reports[0].name_process_id == 11


@pytest.mark.parser
def test_constructed_read_changes_nothing(tmp_path: Path) -> None:
    errors = _folder(tmp_path)
    (errors / NAME).write_bytes(SHAPE)
    before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in errors.iterdir()}
    folder_mtime = errors.stat().st_mtime_ns
    crashreport.read_folder(errors.parent)
    after = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in errors.iterdir()}
    assert after == before and errors.stat().st_mtime_ns == folder_mtime


@pytest.mark.parser
def test_constructed_long_report_parses_in_one_pass() -> None:
    data = b"Module: x\n" * 200_000
    text = crashreport.parse(data)
    assert text.fields.unclassified == crashreport.MAX_LINES
    assert text.fields.tail_lines == 200_000 - crashreport.MAX_LINES
    assert crashreport.serialize(text) == data


def test_read_report_refuses_a_name_of_another_shape(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_bytes(b"")
    with pytest.raises(ValueError):
        crashreport.read_report(path)


@pytest.mark.parser
@pytest.mark.parametrize(
    ("data", "tail_lines"),
    [
        pytest.param(b"x\n" * 25, 15, id="constructed-tail-lf"),
        pytest.param(b"x\r\n" * 25 + b"end", 16, id="constructed-tail-crlf-no-break"),
        pytest.param(b"\xef\xbb\xbf" + b"\n" * 30, 20, id="constructed-tail-bom-breaks"),
    ],
)
def test_constructed_past_the_line_bound_the_rest_is_one_tail(data: bytes, tail_lines: int) -> None:
    text = crashreport.parse(data, max_lines=10)
    assert len(text.lines) == 10 and text.fields.lines == 10
    assert text.tail and text.fields.tail_lines == tail_lines
    assert crashreport.serialize(text) == data


@pytest.mark.parser
def test_constructed_a_report_of_only_line_breaks_keeps_few_objects() -> None:
    data = b"\n" * crashreport.MAX_REPORT_BYTES
    text = crashreport.parse(data)
    assert len(text.lines) == crashreport.MAX_LINES
    assert text.fields.tail_lines == crashreport.MAX_REPORT_BYTES - crashreport.MAX_LINES
    assert crashreport.serialize(text) == data


@pytest.mark.parser
def test_constructed_folder_byte_bound_lists_the_rest_unread(tmp_path: Path) -> None:
    errors = _folder(tmp_path)
    for i in range(5):
        (errors / f"2026-11-20_11.17.{i:02d}_Crash_{i}.txt").write_bytes(SHAPE)
    found = crashreport.read_folder(errors.parent, max_bytes=len(SHAPE) * 2 + 1)
    assert [r.state for r in found.reports] == ["read", "read", "not_read", "not_read", "not_read"]
    assert found.not_read == 3
    assert [r.name_process_id for r in found.reports] == [4, 3, 2, 1, 0]


@pytest.mark.parser
def test_constructed_a_report_over_the_report_bound_stays_too_large_under_a_budget(
    tmp_path: Path,
) -> None:
    errors = _folder(tmp_path)
    (errors / NAME).write_bytes(SHAPE * 3)
    found = crashreport.read_folder(errors.parent, limit=len(SHAPE), max_bytes=len(SHAPE) // 2)
    [report] = found.reports
    assert report.state == "too_large" and report.detail == f"larger than {len(SHAPE)} bytes"
    assert found.not_read == 0


@pytest.mark.parser
@pytest.mark.parametrize("data", list(CASES.values()), ids=[f"constructed-{k}" for k in CASES])
@pytest.mark.parametrize("max_lines", [0, 2, crashreport.MAX_LINES])
def test_constructed_fields_alone_match_the_parse(data: bytes, max_lines: int) -> None:
    assert crashreport.read_fields(data, max_lines) == crashreport.parse(data, max_lines).fields


@pytest.mark.parser
def test_constructed_lines_past_the_folder_line_bound_are_left_out(tmp_path: Path) -> None:
    errors = _folder(tmp_path)
    for i in range(4):
        (errors / f"2026-11-20_11.17.{i:02d}_Crash_{i}.txt").write_bytes(SHAPE)
    per = SHAPE.count(b"\n") + 1
    found = crashreport.read_folder(errors.parent, lines=True, max_body_lines=per * 2)
    assert [r.body is not None for r in found.reports] == [True, True, False, False]
    assert [r.body_left_out for r in found.reports] == [False, False, True, True]
    assert found.body_left_out == 2
    assert all(r.text is not None for r in found.reports)  # the fields still come
    by_bytes = crashreport.read_folder(errors.parent, lines=True, max_body_bytes=len(SHAPE))
    assert [r.body is not None for r in by_bytes.reports] == [True, False, False, False]
    plain = crashreport.read_folder(errors.parent)
    assert plain.body_left_out == 0 and not any(r.body_left_out for r in plain.reports)
