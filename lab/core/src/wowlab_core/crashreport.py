"""Crash reports the client writes into a flavor's `Errors/` (M25-42).

Grammar: `docs/LAB_FORMATS.md`, "Crash reports". A report's file name is
`<YYYY-MM-DD>_<HH.MM.SS>_Crash_<pid>.txt` (seen on Forever for macOS,
2026-11-20; `_Error_` is the marker the file map recorded on 2026-09-28 and
is read too). Its text is lines of `Key: value`, rule lines of `=` or `-`,
and `<Exception.IssueType> <value>`. The two real reports captured so far
are of the game stopped while it marked itself as hung (`Exception: SIGTERM
[HANG]: Terminated`);
they name no addon, no module and no character, so nothing here ties a
crash to an addon.

What is read: the time and process id in the file name, and the `App`,
`Exception`, `ProcessID`, `ThreadID` and `<Exception.IssueType>` lines.
Every line is kept with its line ending, classified or not, and a leading
byte order mark is kept as a flag: `serialize(parse(x)) == x` byte for byte
(L4). Past `MAX_LINES` lines the rest of the text is kept whole, unsplit,
as `tail`, so a report of millions of short lines costs one string, not
millions of objects. A report's lines go out only when asked for
(`read_folder(lines=True)`); its fields always do. The bytes read from one
folder are bounded too (`MAX_FOLDER_BYTES`): a report past that is listed
and not read. A report that is not UTF-8 text, or is larger than
`MAX_REPORT_BYTES`, is listed with why and not parsed; no byte of it is
dropped from a parse, because none is parsed.

Reads only (L1): the folder is listed with `os.scandir`, a link is never
followed (the folder or a report), and each report is opened read-only and
checked to be the regular file that was listed. Nothing about a flavor is
named here (L6): the caller gives the flavor folder.
"""

from __future__ import annotations

import os
import re
import stat
from datetime import date, time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

ERRORS_FOLDER = "Errors"
MAX_REPORT_BYTES = 4 * 1024 * 1024
"""The largest report read; a larger one is listed as `too_large`."""
MAX_FOLDER_BYTES = 32 * 1024 * 1024
"""The most bytes read from one folder, newest report first; a report that
would go past it is listed as `not_read`."""
MAX_REPORTS = 2000
"""The most reports read from one folder, newest first; the rest are counted."""
MAX_OTHER_FILES = 200
"""The most other names in the folder listed; the rest are counted."""
MAX_LINES = 10_000
"""The most lines of one report split and classified; the rest is `tail`."""
MAX_BODY_LINES = 20_000
"""With `lines`, the most lines given out from one folder, all reports
together; a report whose lines would go past it gets none (`body_left_out`)."""
MAX_BODY_BYTES = 1024 * 1024
"""With `lines`, the most report bytes given out as lines from one folder;
as `MAX_BODY_LINES`, so the output stays far under any page's limit."""

NAME_RE = re.compile(
    r"(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})_(?P<time>[0-9]{2}\.[0-9]{2}\.[0-9]{2})"
    r"_(?P<marker>Crash|Error)_(?P<pid>[0-9]{1,18})\.txt"
)
_BOM = "﻿"
_RULE_RE = re.compile(r"(?:=+|-+)")
_ID_RE = re.compile(r"[0-9]{1,18}")

LineKind = Literal[
    "app", "exception", "process_id", "thread_id", "issue_type", "rule", "blank", "other"
]
ReportState = Literal[
    "read", "too_large", "not_read", "not_text", "link", "not_a_file", "unreadable"
]
FolderState = Literal["read", "missing", "link", "not_a_folder", "unreadable"]

_KEYED: tuple[tuple[str, LineKind], ...] = (
    ("App: ", "app"),
    ("Exception: ", "exception"),
    ("ProcessID: ", "process_id"),
    ("ThreadID: ", "thread_id"),
    ("<Exception.IssueType> ", "issue_type"),
)


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CrashLine(_Model):
    """One line as written: its text without the line ending, and the ending
    (`\\n`, `\\r\\n`, or empty for a last line with none)."""

    kind: LineKind
    text: str
    end: str


class CrashFields(_Model):
    """What a report says. Each field is the first line of its kind, the
    value after its key as written; None when the report has none (or, for
    the two ids, when the value is not a whole number). `bom`: the text
    starts with a UTF-8 byte order mark. `lines`: the lines split and
    classified (at most `MAX_LINES`); `unclassified`: those of kind "other";
    `tail_lines`: the lines past `MAX_LINES`, not read."""

    bom: bool
    app: str | None
    exception: str | None
    process_id: int | None
    thread_id: int | None
    issue_type: str | None
    lines: int
    unclassified: int
    tail_lines: int


class CrashText(_Model):
    """A report's text, parsed: its fields, each line as written, and the
    text past `MAX_LINES` lines, whole (`tail`, empty when there is none)."""

    fields: CrashFields
    lines: list[CrashLine]
    tail: str


class CrashReport(_Model):
    """One file in `Errors/` of a crash report's name.

    `time` is the date and time in the name (the client's local time, no
    zone), ISO 8601, or None when the name holds no real date. `name_process_id`
    is the id in the name. `state` says whether the text was read; `detail`
    says why not, in words. `text` is what it says, None when not read;
    `body` its lines, only when they were asked for; `body_left_out` is
    true when they were asked for and not given, because the folder's bound
    on lines given out (`MAX_BODY_LINES`, `MAX_BODY_BYTES`) was reached."""

    file: str
    marker: str
    time: str | None
    name_process_id: int
    size: int | None
    state: ReportState
    detail: str | None
    text: CrashFields | None
    body: CrashText | None
    body_left_out: bool


class CrashReports(_Model):
    """What `Errors/` of one flavor folder holds. `reports` newest first (by
    the time in the name, then the name); `left_out` counts reports past
    `MAX_REPORTS`; `not_read` counts reports listed but not read because the
    folder's byte bound was reached; `body_left_out` counts reports whose
    lines were asked for and left out. `other_files` are the names in the
    folder that are not of a crash report's shape, at most `MAX_OTHER_FILES`
    (`other_left_out` counts the rest); they are listed, not read."""

    folder: str  # the folder's name, relative to the flavor folder
    folder_state: FolderState
    folder_detail: str | None
    reports: list[CrashReport]
    left_out: int
    not_read: int
    body_left_out: int
    other_files: list[str]
    other_left_out: int


class CrashReportError(ValueError):
    """Bytes that are not a report's text (not UTF-8)."""


def _keyed(text: str) -> tuple[LineKind, str] | None:
    for key, kind in _KEYED:
        if text.startswith(key):
            return kind, text[len(key) :]
    return None


def _whole(value: str | None) -> int | None:
    return int(value) if value is not None and _ID_RE.fullmatch(value) else None


def _kind(piece: str, found: dict[str, str]) -> LineKind:
    keyed = _keyed(piece)
    if keyed is not None:
        kind, value = keyed
        found.setdefault(kind, value)
        return kind
    if piece == "":
        return "blank"
    if _RULE_RE.fullmatch(piece):
        return "rule"
    return "other"


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CrashReportError(f"not UTF-8 text (byte {exc.start})") from exc


def _scan(text: str, max_lines: int) -> tuple[CrashFields, list[CrashLine], str]:
    """Split and classify up to `max_lines` lines."""
    bom = text.startswith(_BOM)
    at = len(_BOM) if bom else 0
    lines: list[CrashLine] = []
    found: dict[str, str] = {}
    count = 0
    other = 0
    size = len(text)
    while at < size and count < max_lines:
        stop = text.find("\n", at)
        if stop < 0:
            piece, end, at = text[at:], "", size
        else:
            piece, end, at = text[at:stop], "\n", stop + 1
            if piece.endswith("\r"):
                piece, end = piece[:-1], "\r\n"
        kind = _kind(piece, found)
        count += 1
        if kind == "other":
            other += 1
        lines.append(CrashLine(kind=kind, text=piece, end=end))
    tail = text[at:]
    tail_lines = tail.count("\n") + (0 if tail == "" or tail.endswith("\n") else 1)
    fields = CrashFields(
        bom=bom,
        app=found.get("app"),
        exception=found.get("exception"),
        process_id=_whole(found.get("process_id")),
        thread_id=_whole(found.get("thread_id")),
        issue_type=found.get("issue_type"),
        lines=count,
        unclassified=other,
        tail_lines=tail_lines,
    )
    return fields, lines, tail


def parse(data: bytes, max_lines: int = MAX_LINES) -> CrashText:
    """A report's bytes as lines, each kept as written (L4); past
    `max_lines` lines the rest is kept whole as `tail`. Raises
    `CrashReportError` for bytes that are not UTF-8."""
    fields, lines, tail = _scan(_decode(data), max_lines)
    return CrashText(fields=fields, lines=lines, tail=tail)


_KEY_START_RE = re.compile(
    r"(?m)^(?:App: |Exception: |ProcessID: |ThreadID: |<Exception\.IssueType> )"
)
_RULE_LINE_RE = re.compile(r"(?m)^(?:=+|-+)(?:\r(?=\n))?(?=\n|\Z)")
_BLANK_LINE_RE = re.compile(r"(?m)^(?:\r(?=\n))?(?=\n)")
_KEY_VALUE_RES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (kind, re.compile(r"(?m)^" + re.escape(key) + r"(.*?)(?:\r(?=\n))?$")) for key, kind in _KEYED
)


def read_fields(data: bytes, max_lines: int = MAX_LINES) -> CrashFields:
    """What `parse` would give as `fields`, counted by patterns over the
    text instead of line by line, with no line object built: a folder of
    reports read without `lines` costs a few passes over each report."""
    text = _decode(data)
    bom = text.startswith(_BOM)
    at = len(_BOM) if bom else 0
    if max_lines <= 0:
        stop = at
    else:
        cut = re.compile(rf"(?:[^\n]*\n){{{max_lines}}}").match(text, at)
        stop = cut.end() if cut is not None else len(text)
    region = text[at:stop]
    count = region.count("\n") + (1 if region and not region.endswith("\n") else 0)
    keyed = len(_KEY_START_RE.findall(region))
    rules = len(_RULE_LINE_RE.findall(region))
    blanks = len(_BLANK_LINE_RE.findall(region))
    found: dict[str, str] = {}
    for kind, pattern in _KEY_VALUE_RES:
        match = pattern.search(region)
        if match is not None:
            found[kind] = match.group(1)
    tail = text[stop:]
    tail_lines = tail.count("\n") + (0 if tail == "" or tail.endswith("\n") else 1)
    return CrashFields(
        bom=bom,
        app=found.get("app"),
        exception=found.get("exception"),
        process_id=_whole(found.get("process_id")),
        thread_id=_whole(found.get("thread_id")),
        issue_type=found.get("issue_type"),
        lines=count,
        unclassified=count - keyed - rules - blanks,
        tail_lines=tail_lines,
    )


def serialize(parsed: CrashText) -> bytes:
    """The bytes `parse` read, unchanged."""
    body = "".join(line.text + line.end for line in parsed.lines) + parsed.tail
    return ((_BOM if parsed.fields.bom else "") + body).encode("utf-8")


def _name_time(match: re.Match[str]) -> str | None:
    """The name's date and time as ISO 8601, no zone: the client's local time."""
    try:
        day = date.fromisoformat(match["date"])
        hour, minute, second = (int(part) for part in match["time"].split("."))
        moment = time(hour, minute, second)
    except ValueError:
        return None
    return f"{day.isoformat()}T{moment.isoformat()}"


def _read(path: Path, limit: int) -> tuple[ReportState, str | None, int | None, bytes | None]:
    """(state, detail, size, bytes) of one listed report, read-only, no link followed."""
    try:
        seen = os.lstat(path)
    except OSError as exc:
        return "unreadable", exc.strerror or type(exc).__name__, None, None
    if stat.S_ISLNK(seen.st_mode):
        return "link", "a link, not followed", None, None
    if not stat.S_ISREG(seen.st_mode):
        return "not_a_file", "not a regular file", None, None
    if seen.st_size > limit:
        return "too_large", f"larger than {limit} bytes", seen.st_size, None
    try:
        fd = os.open(
            path,
            os.O_RDONLY
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
            | getattr(os, "O_CLOEXEC", 0),
        )
    except OSError as exc:
        return "unreadable", exc.strerror or type(exc).__name__, seen.st_size, None
    with os.fdopen(fd, "rb") as handle:
        facts = os.fstat(handle.fileno())
        if not stat.S_ISREG(facts.st_mode) or (facts.st_dev, facts.st_ino) != (
            seen.st_dev,
            seen.st_ino,
        ):
            return "unreadable", "changed while it was opened", None, None
        data = handle.read(limit + 1)
    if len(data) > limit:
        return "too_large", f"larger than {limit} bytes", len(data), None
    return "read", None, len(data), data


def _report(
    path: Path, match: re.Match[str], limit: int, room: tuple[int, int] | None
) -> tuple[CrashReport, int, int]:
    """One report, the bytes read for it and the lines given out. `room`:
    with lines asked for, the (lines, bytes) still allowed out; None without."""
    state, detail, size, data = _read(path, limit)
    fields: CrashFields | None = None
    body: CrashText | None = None
    left_out = False
    given = 0
    if data is not None:
        fits = room is not None and len(data) <= room[1] and data.count(b"\n") + 1 <= room[0]
        try:
            if fits:
                body = parse(data)
                fields = body.fields
                given = len(body.lines) + body.fields.tail_lines
            else:
                fields = read_fields(data)
                left_out = room is not None
        except CrashReportError as exc:
            state, detail = "not_text", str(exc)
    report = CrashReport(
        file=path.name,
        marker=match["marker"],
        time=_name_time(match),
        name_process_id=int(match["pid"]),
        size=size,
        state=state,
        detail=detail,
        text=fields,
        body=body,
        body_left_out=left_out,
    )
    return report, len(data) if data is not None else 0, given


def read_report(path: Path, limit: int = MAX_REPORT_BYTES, *, lines: bool = False) -> CrashReport:
    """One report by its path; its name must be of a crash report's shape."""
    match = NAME_RE.fullmatch(path.name)
    if match is None:
        raise ValueError(f"{path.name!r} is not a crash report's name")
    room = (MAX_BODY_LINES, MAX_BODY_BYTES) if lines else None
    return _report(path, match, limit, room)[0]


def read_folder(
    flavor_path: Path,
    *,
    limit: int = MAX_REPORT_BYTES,
    max_reports: int = MAX_REPORTS,
    max_bytes: int = MAX_FOLDER_BYTES,
    lines: bool = False,
    max_body_lines: int = MAX_BODY_LINES,
    max_body_bytes: int = MAX_BODY_BYTES,
) -> CrashReports:
    """Every crash report in `<flavor_path>/Errors/`, newest first. `lines`:
    also each report's lines as written (`CrashReport.body`)."""
    folder = flavor_path / ERRORS_FOLDER

    def empty(state: FolderState, detail: str | None) -> CrashReports:
        return CrashReports(
            folder=ERRORS_FOLDER,
            folder_state=state,
            folder_detail=detail,
            reports=[],
            left_out=0,
            not_read=0,
            body_left_out=0,
            other_files=[],
            other_left_out=0,
        )

    try:
        seen = os.lstat(folder)
    except FileNotFoundError:
        return empty("missing", None)
    except OSError as exc:
        return empty("unreadable", exc.strerror or type(exc).__name__)
    if stat.S_ISLNK(seen.st_mode):
        return empty("link", "a link, not followed")
    if not stat.S_ISDIR(seen.st_mode):
        return empty("not_a_folder", "not a folder")
    named: list[tuple[str, str, re.Match[str]]] = []  # (time or "", name, match)
    others: list[str] = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                match = NAME_RE.fullmatch(entry.name)
                if match is None:
                    others.append(entry.name)
                else:
                    named.append((_name_time(match) or "", entry.name, match))
    except OSError as exc:
        return empty("unreadable", exc.strerror or type(exc).__name__)
    named.sort(key=lambda item: (item[0], item[1]), reverse=True)
    others.sort()
    reports: list[CrashReport] = []
    spent = 0
    not_read = 0
    lines_left, bytes_left = max_body_lines, max_body_bytes
    for _, name, match in named[:max_reports]:
        budget = min(limit, max_bytes - spent)
        if budget <= 0:
            not_read += 1
            reports.append(_unread(name, match))
            continue
        room = (lines_left, bytes_left) if lines else None
        report, used, given = _report(folder / name, match, budget, room)
        if report.body is not None:
            lines_left -= given
            bytes_left -= used
        if report.state == "too_large" and budget < limit:
            if (report.size or 0) <= limit:
                not_read += 1
                report = _unread(name, match, report.size)
            else:
                report = report.model_copy(update={"detail": f"larger than {limit} bytes"})
        spent += used
        reports.append(report)
    return CrashReports(
        folder=ERRORS_FOLDER,
        folder_state="read",
        folder_detail=None,
        reports=reports,
        left_out=max(0, len(named) - max_reports),
        not_read=not_read,
        body_left_out=sum(1 for r in reports if r.body_left_out),
        other_files=others[:MAX_OTHER_FILES],
        other_left_out=max(0, len(others) - MAX_OTHER_FILES),
    )


def _unread(name: str, match: re.Match[str], size: int | None = None) -> CrashReport:
    """A report listed but not read: the folder's byte bound was reached."""
    return CrashReport(
        file=name,
        marker=match["marker"],
        time=_name_time(match),
        name_process_id=int(match["pid"]),
        size=size,
        state="not_read",
        detail="wowlab's limit on what it reads from this folder was reached",
        text=None,
        body=None,
        body_left_out=False,
    )
