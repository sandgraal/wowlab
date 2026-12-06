# Probe from review of m25/40-lab-mcp; reproduces one tool call holding a lone surrogate ("\ud800", valid JSON) crashing the whole MCP server unanswered
"""A JSON string may hold an escaped lone surrogate (`"\\ud800"`); `json.loads`
gives a `str` with it. `wowlab mcp` lets such a value through
`_text_argument` (it checks only C0 controls and DEL), then:

- a read tool passes it to `subprocess.Popen`, which raises
  `UnicodeEncodeError` (argv is encoded strictly);
- an unknown tool name, or any argument of a call that reaches `_record`,
  is put in a `LogEntry`, whose `model_dump_json` raises
  `PydanticSerializationError`.

Neither is caught, so `serve` ends with a traceback and every later message
(here a `ping`) goes unanswered: one malformed call ends the session. The
fix is free to refuse the value as a bad argument, or log it escaped; the
probe asks only that the call is answered (as an error) and the session
goes on.

Constructed messages (hostile input); no install is read: the run stub
starts the real `run_child` on a trivial child, as the server's own runner
does. Positive control: the same calls with a plain string are answered.
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from wowlab_core import mcp


def _server(tmp_path: Path) -> mcp.Server:
    child = [sys.executable, "-c", "print('{}')"]
    return mcp.Server(
        run=lambda argv: mcp.run_child([*child, *argv]),
        redactor=lambda: lambda text: text,
        character_for=lambda character, flavor: (_ for _ in ()).throw(
            mcp.McpError("no character in this probe")
        ),
        version="0",
        log=mcp.CallLog(tmp_path / "data" / "mcp" / "calls.jsonl"),
        crew=lambda: False,
        save=lambda data: tmp_path / "kept.toml",
    )


def _session(tmp_path: Path, call: str) -> list[dict[str, Any]]:
    lines = (call + "\n" + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}) + "\n").encode(
        "ascii"
    )
    out = io.BytesIO()
    _server(tmp_path).serve(io.BytesIO(lines), out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def _call(name: str, arguments: str) -> str:
    # Written by hand so the escape reaches the server as JSON text.
    return (
        '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"'
        + name
        + '","arguments":'
        + arguments
        + "}}"
    )


CASES = {
    "read_tool_argument": ("char_show", '{"character":"%s"}'),
    "unknown_tool_name": ("no_such_tool%s", "{}"),
    "proposal_character": ("write_proposal", '{"character":"%s","proposal":"x"}'),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_positive_control_a_plain_value_is_answered(tmp_path: Path, case: str) -> None:
    name, arguments = CASES[case]
    answers = _session(tmp_path, _call(name.replace("%s", "X"), arguments.replace("%s", "X")))
    assert [a["id"] for a in answers] == [1, 2]


@pytest.mark.parametrize("case", sorted(CASES))
def test_a_lone_surrogate_is_answered_and_the_session_goes_on(tmp_path: Path, case: str) -> None:
    name, arguments = CASES[case]
    answers = _session(
        tmp_path, _call(name.replace("%s", "\\ud800"), arguments.replace("%s", "\\ud800"))
    )
    assert [a["id"] for a in answers] == [1, 2]
    first = answers[0]
    assert "error" in first or first["result"]["isError"] is True
