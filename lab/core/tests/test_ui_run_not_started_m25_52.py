"""`/api/run` when the run's process cannot start (M25-52).

`subprocess.Popen` raises `OSError` when the operating system refuses to
start the process: on Windows a command line over 32,767 characters
(`CreateProcess`, ERROR_FILENAME_EXCED_RANGE, 206), which a long
`--proposal` or `char proposal TEXT` can reach, and on POSIX an argument
list over the system's limit (E2BIG). The server answers a named error,
`command_too_long` (413) for those two and `not_started` (500) for any
other, never a traceback or a dropped connection, and stays usable.

Every case is constructed: `Popen` is replaced by one that raises, on the
planted tree of `test_ui_server.py` with its recording stand-in `wowlab`.
Nothing reads or writes an install.
"""

from __future__ import annotations

import errno
import re
from pathlib import Path
from typing import Any

import pytest
import test_ui_server as srv
from test_ui_server import Recorder, planted, recorder

from wowlab_core import ui

__all__ = ["planted", "recorder"]  # fixtures, shared

PAGE_JS = Path(ui.__file__).parent / "templates" / "page.js"


class _WinError(OSError):
    """An `OSError` as Windows raises it: `winerror` set (constructed; on
    POSIX the constructor does not set it)."""

    def __init__(self, winerror: int) -> None:
        super().__init__(errno.EINVAL, "The filename or extension is too long")
        self.winerror = winerror


def _refusing(monkeypatch: pytest.MonkeyPatch, exc: OSError) -> list[list[str]]:
    tried: list[list[str]] = []

    def popen(args: list[str], *_: Any, **__: Any) -> Any:
        tried.append(list(args))
        raise exc

    monkeypatch.setattr(ui.subprocess, "Popen", popen)
    return tried


@pytest.mark.parametrize(
    ("exc", "status", "code"),
    [
        (OSError(errno.E2BIG, "Argument list too long"), 413, "command_too_long"),
        (_WinError(206), 413, "command_too_long"),
        (OSError(errno.ENOENT, "No such file or directory"), 500, "not_started"),
        (_WinError(5), 500, "not_started"),
        (PermissionError(errno.EACCES, "Permission denied"), 500, "not_started"),
    ],
    ids=["e2big", "winerror-206", "enoent", "winerror-5", "eacces"],
)
def test_constructed_a_run_that_cannot_start_answers_a_named_error(
    planted: Any,
    recorder: Recorder,
    monkeypatch: pytest.MonkeyPatch,
    exc: OSError,
    status: int,
    code: str,
) -> None:
    tried = _refusing(monkeypatch, exc)
    reply = srv._run(planted, ["echo"], {"path": "x" * 40_000})
    assert (reply.status, reply.error()) == (status, code), reply.body[:300]
    assert len(tried) == 1  # it was the start that failed, and it was tried once
    assert recorder.calls() == []
    monkeypatch.undo()
    # The slot and the run list were released: the next run runs.
    result = srv._ran(srv._run(planted, ["echo"], {"path": "x"}))
    assert result["exit_code"] == 0
    assert len(recorder.calls()) == 1


def test_the_page_words_each_code_a_run_that_did_not_start_can_answer() -> None:
    """The page tells the player what happened in words, not by the code."""
    page = PAGE_JS.read_text(encoding="utf-8")
    words = re.search(r"const RUN_REFUSED_WORDS = \{(.*?)\n  \};", page, re.S)
    assert words is not None
    for code in ("command_too_long", "not_started"):
        assert re.search(rf"\b{code}: \"[^\"]+\"", words.group(1)), code
