"""Crash reports the client writes into a flavor's `Errors/` (M25-42).

Grammar: `docs/LAB_FORMATS.md`, "Crash reports". A report's file name is
`<YYYY-MM-DD>_<HH.MM.SS>_Crash_<pid>.txt` (seen on Forever for macOS,
2026-11-20; `_Error_` is the marker the file map recorded on 2026-09-28 and
is read too). Its text is lines of `Key: value`, rule lines of `=` or `-`,
and `<Exception.IssueType> <value>`. The two real reports captured so far
are a client stopped while hung (`Exception: SIGTERM [HANG]: Terminated`);
they name no addon, no module and no character, so nothing here ties a
crash to an addon.

What is read: the time and process id in the file name, and the `App`,
`Exception`, `ProcessID`, `ThreadID` and `<Exception.IssueType>` lines.
Every line is kept with its line ending, classified or not, and a leading
byte order mark is kept as a flag: `serialize(parse(x)) == x` byte for byte
(L4). A report that is not UTF-8 text, or is larger than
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
MAX_REPORTS = 2000
"""The most reports read from one folder, newest first; the rest are counted."""
MAX_OTHER_FILES = 200
"""The most other names in the folder listed; the rest are counted."""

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
ReportState = Literal["read", "too_large", "not_text", "link", "not_a_file", "unreadable"]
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


class CrashText(_Model):
    """A report's text, parsed. `bom`: it starts with a UTF-8 byte order
    mark, which no line's text holds. Each field is the first line of its
    kind, the value after its key as written; None when the report has none
    (or, for the two ids, when the value is not a whole number)."""

    bom: bool
    lines: list[CrashLine]
    app: str | None
    exception: str | None
    process_id: int | None
    thread_id: int | None
    issue_type: str | None
    unclassified: int  # lines of kind "other"


class CrashReport(_Model):
    """One file in `Errors/` of a crash report's name.

    `time` is the date and time in the name (the client's local time, no
    zone), ISO 8601, or None when the name holds no real date. `name_process_id`
    is the id in the name. `state` says whether the text was read; `detail`
    says why not, in words. `text` is the parse, None when not read."""

    file: str
    marker: str
    time: str | None
    name_process_id: int
    size: int | None
    state: ReportState
    detail: str | None
    text: CrashText | None


class CrashReports(_Model):
    """What `Errors/` of one flavor folder holds. `reports` newest first (by
    the time in the name, then the name); `left_out` counts reports past
    `MAX_REPORTS`. `other_files` are the names in the folder that are not
    of a crash report's shape, at most `MAX_OTHER_FILES` (`other_left_out`
    counts the rest)."""

    folder: str  # the folder's name, relative to the flavor folder
    folder_state: FolderState
    folder_detail: str | None
    reports: list[CrashReport]
    left_out: int
    other_files: list[str]
    other_left_out: int


class CrashReportError(ValueError):
    """Bytes that are not a report's text (not UTF-8)."""


def _keyed(text: str) -> tuple[LineKind, str] | None:
    for key, kind in _KEYED:
        if text.startswith(key):
            return kind, text[len(key) :]
    return None


def _whole(value: str) -> int | None:
    return int(value) if _ID_RE.fullmatch(value) else None


def parse(data: bytes) -> CrashText:
    """A report's bytes as lines, each kept as written (L4). Raises
    `CrashReportError` for bytes that are not UTF-8."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CrashReportError(f"not UTF-8 text (byte {exc.start})") from exc
    bom = text.startswith(_BOM)
    if bom:
        text = text[len(_BOM) :]
    pieces = text.split("\n")
    lines: list[CrashLine] = []
    found: dict[str, str] = {}
    unclassified = 0
    for i, piece in enumerate(pieces):
        last = i == len(pieces) - 1
        if last and piece == "":
            break
        end = "" if last else "\n"
        if not last and piece.endswith("\r"):
            piece, end = piece[:-1], "\r\n"
        kind: LineKind
        keyed = _keyed(piece)
        if keyed is not None:
            kind, value = keyed
            found.setdefault(kind, value)
        elif piece == "":
            kind = "blank"
        elif _RULE_RE.fullmatch(piece):
            kind = "rule"
        else:
            kind = "other"
            unclassified += 1
        lines.append(CrashLine(kind=kind, text=piece, end=end))
    pid = found.get("process_id")
    tid = found.get("thread_id")
    return CrashText(
        bom=bom,
        lines=lines,
        app=found.get("app"),
        exception=found.get("exception"),
        process_id=_whole(pid) if pid is not None else None,
        thread_id=_whole(tid) if tid is not None else None,
        issue_type=found.get("issue_type"),
        unclassified=unclassified,
    )


def serialize(parsed: CrashText) -> bytes:
    """The bytes `parse` read, unchanged."""
    body = "".join(line.text + line.end for line in parsed.lines)
    return ((_BOM if parsed.bom else "") + body).encode("utf-8")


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


def read_report(path: Path, limit: int = MAX_REPORT_BYTES) -> CrashReport:
    """One report by its path; its name must be of a crash report's shape."""
    match = NAME_RE.fullmatch(path.name)
    if match is None:
        raise ValueError(f"{path.name!r} is not a crash report's name")
    state, detail, size, data = _read(path, limit)
    text: CrashText | None = None
    if data is not None:
        try:
            text = parse(data)
        except CrashReportError as exc:
            state, detail = "not_text", str(exc)
    return CrashReport(
        file=path.name,
        marker=match["marker"],
        time=_name_time(match),
        name_process_id=int(match["pid"]),
        size=size,
        state=state,
        detail=detail,
        text=text,
    )


def read_folder(
    flavor_path: Path,
    *,
    limit: int = MAX_REPORT_BYTES,
    max_reports: int = MAX_REPORTS,
) -> CrashReports:
    """Every crash report in `<flavor_path>/Errors/`, newest first."""
    folder = flavor_path / ERRORS_FOLDER

    def empty(state: FolderState, detail: str | None) -> CrashReports:
        return CrashReports(
            folder=ERRORS_FOLDER,
            folder_state=state,
            folder_detail=detail,
            reports=[],
            left_out=0,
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
    named: list[tuple[str, str]] = []  # (time or "", name)
    others: list[str] = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                match = NAME_RE.fullmatch(entry.name)
                if match is None:
                    others.append(entry.name)
                else:
                    named.append((_name_time(match) or "", entry.name))
    except OSError as exc:
        return empty("unreadable", exc.strerror or type(exc).__name__)
    named.sort(reverse=True)
    others.sort()
    reports = [read_report(folder / name, limit) for _, name in named[:max_reports]]
    return CrashReports(
        folder=ERRORS_FOLDER,
        folder_state="read",
        folder_detail=None,
        reports=reports,
        left_out=max(0, len(named) - max_reports),
        other_files=others[:MAX_OTHER_FILES],
        other_left_out=max(0, len(others) - MAX_OTHER_FILES),
    )
