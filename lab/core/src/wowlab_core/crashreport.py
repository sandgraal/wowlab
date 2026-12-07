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
    `body` its lines, only when they were asked for."""

    file: str
    marker: str
    time: str | None
    name_process_id: int
    size: int | None
    state: ReportState
    detail: str | None
    text: CrashFields | None
    body: CrashText | None


class CrashReports(_Model):
    """What `Errors/` of one flavor folder holds. `reports` newest first (by
    the time in the name, then the name); `left_out` counts reports past
    `MAX_REPORTS`; `not_read` counts reports listed but not read because the
    folder's byte bound was reached. `other_files` are the names in the
    folder that are not of a crash report's shape, at most `MAX_OTHER_FILES`
    (`other_left_out` counts the rest); they are listed, not read."""

    folder: str  # the folder's name, relative to the flavor folder
    folder_state: FolderState
    folder_detail: str | None
    reports: list[CrashReport]
    left_out: int
    not_read: int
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


def parse(data: bytes, max_lines: int = MAX_LINES) -> CrashText:
    """A report's bytes as lines, each kept as written (L4); past
    `max_lines` lines the rest is kept whole as `tail`. Raises
    `CrashReportError` for bytes that are not UTF-8."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CrashReportError(f"not UTF-8 text (byte {exc.start})") from exc
    bom = text.startswith(_BOM)
    at = len(_BOM) if bom else 0
    lines: list[CrashLine] = []
    found: dict[str, str] = {}
    while at < len(text) and len(lines) < max_lines:
        stop = text.find("\n", at)
        if stop < 0:
            piece, end, at = text[at:], "", len(text)
        else:
            piece, end, at = text[at:stop], "\n", stop + 1
            if piece.endswith("\r"):
                piece, end = piece[:-1], "\r\n"
        lines.append(CrashLine(kind=_kind(piece, found), text=piece, end=end))
    tail = text[at:]
    tail_lines = tail.count("\n") + (0 if tail == "" or tail.endswith("\n") else 1)
    fields = CrashFields(
        bom=bom,
        app=found.get("app"),
        exception=found.get("exception"),
        process_id=_whole(found.get("process_id")),
        thread_id=_whole(found.get("thread_id")),
        issue_type=found.get("issue_type"),
        lines=len(lines),
        unclassified=sum(1 for line in lines if line.kind == "other"),
        tail_lines=tail_lines,
    )
    return CrashText(fields=fields, lines=lines, tail=tail)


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


def _report(path: Path, match: re.Match[str], limit: int, lines: bool) -> tuple[CrashReport, int]:
    """One report, and the bytes read for it."""
    state, detail, size, data = _read(path, limit)
    fields: CrashFields | None = None
    body: CrashText | None = None
    if data is not None:
        try:
            parsed = parse(data)
        except CrashReportError as exc:
            state, detail = "not_text", str(exc)
        else:
            fields = parsed.fields
            body = parsed if lines else None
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
    )
    return report, len(data) if data is not None else 0


def read_report(path: Path, limit: int = MAX_REPORT_BYTES, *, lines: bool = False) -> CrashReport:
    """One report by its path; its name must be of a crash report's shape."""
    match = NAME_RE.fullmatch(path.name)
    if match is None:
        raise ValueError(f"{path.name!r} is not a crash report's name")
    return _report(path, match, limit, lines)[0]


def read_folder(
    flavor_path: Path,
    *,
    limit: int = MAX_REPORT_BYTES,
    max_reports: int = MAX_REPORTS,
    max_bytes: int = MAX_FOLDER_BYTES,
    lines: bool = False,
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
    for _, name, match in named[:max_reports]:
        budget = min(limit, max_bytes - spent)
        if budget <= 0:
            not_read += 1
            reports.append(_unread(name, match))
            continue
        report, used = _report(folder / name, match, budget, lines)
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
    )
