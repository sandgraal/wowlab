"""`wowlab mcp`: a local MCP server over the player's own data (M25-40, ADR-0049).

The protocol tests drive a real `wowlab mcp` process with a stub client:
JSON-RPC 2.0 over newline-delimited stdin and stdout (initialize,
tools/list, tools/call, ping), as the MCP stdio transport sets it. Each
read tool's text is compared with the matching `wowlab ... --json` report
run in this process, redacted as the server redacts it, and the account
folder is shown to be the only thing that differs. The server process and
every report it starts run with a `sitecustomize` that records and refuses
any socket, so "no socket is opened" is measured, not assumed.

The install is the captured tree (`fixtures/macos/`, build 69913) copied
into `tmp_path` with its flavor folder named as its provenance row says
(`_classic_beta_`), with the real schema-3 record (`fixtures/macos-70425/`)
copied into one character folder: a `cross-capture` combination, as
`test_cli_char_binds.py` uses. Inputs labelled `constructed` are proposals
written by the test, and hostile or boundary cases. Nothing here reads or
writes a real install: `WOWLAB_WOW_ROOT` points at the copy, and the home
folder (so the user data and config directories) is `tmp_path`.
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import textwrap
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from _user_dirs import redirect_user_dirs
from typer.testing import CliRunner

from wowlab_core import cli, install, mcp, proposal, ui

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CAPTURE = FIXTURES / "macos"
SCHEMA_3 = (
    FIXTURES
    / "macos-70425/forever/WTF/Account/90000001#6/1/Labchard-Labrealme/SavedVariables/WowLab.lua"
)
FLAVOR = "_classic_beta_"  # the provenance row's flavor folder; tests may name it (L6)
ACCOUNT = "90000001#6"
CHARACTER = "Labcharb-Labrealmd"
RECORD = f"WTF/Account/{ACCOUNT}/1/{CHARACTER}/SavedVariables/WowLab.lua"
SRC = Path(mcp.__file__).resolve().parent

runner = CliRunner()

# Records every socket made in the process it is loaded into, and refuses it.
SITECUSTOMIZE = """
import os, socket
_MARK = os.environ["WOWLAB_TEST_SOCKET_MARK"]
_real_init = socket.socket.__init__
def _refuse(self, *args, **kwargs):
    with open(_MARK, "a", encoding="utf-8") as f:
        f.write(f"{os.getpid()} socket{args!r}\\n")
    raise OSError("socket refused by the test")
socket.socket.__init__ = _refuse
"""


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    redirect_user_dirs(monkeypatch, tmp_path)
    monkeypatch.delenv(install.ENV_FLAVOR, raising=False)
    return tmp_path


@pytest.fixture
def root(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = home / "World of Warcraft"
    root.mkdir()
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FLAVOR)
    target = root / FLAVOR / RECORD
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SCHEMA_3, target)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.chdir(home)
    return root


@pytest.fixture
def no_sockets(home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A `sitecustomize` on PYTHONPATH that records and refuses every socket
    in each process started from here on; the file it writes to."""
    folder = home / "site"
    folder.mkdir()
    (folder / "sitecustomize.py").write_text(SITECUSTOMIZE, encoding="utf-8")
    mark = home / "sockets.txt"
    monkeypatch.setenv("PYTHONPATH", str(folder))
    monkeypatch.setenv("WOWLAB_TEST_SOCKET_MARK", str(mark))
    return mark


class Client:
    """A stub MCP client: one `wowlab mcp` process, one message per line."""

    def __init__(self, *extra: str) -> None:
        self.process = subprocess.Popen(
            [*mcp.wowlab_argv(), "mcp", *extra],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=dict(os.environ),
        )
        self.next_id = 0
        self.lines: list[bytes] = []

    def send_raw(self, data: bytes) -> None:
        assert self.process.stdin is not None
        self.process.stdin.write(data)
        self.process.stdin.flush()

    def send(self, message: dict[str, Any]) -> None:
        self.send_raw(json.dumps(message).encode("utf-8") + b"\n")

    def receive(self) -> dict[str, Any]:
        assert self.process.stdout is not None
        line = self.process.stdout.readline()
        assert line.endswith(b"\n"), line
        self.lines.append(line)
        answer = json.loads(line)
        assert isinstance(answer, dict) and answer["jsonrpc"] == "2.0"
        return answer

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.next_id += 1
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": self.next_id, "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)
        answer = self.receive()
        assert answer["id"] == self.next_id
        return answer

    def call(self, tool: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        answer = self.request("tools/call", {"name": tool, "arguments": arguments or {}})
        assert "result" in answer, answer
        result = answer["result"]
        assert isinstance(result, dict)
        return result

    def initialize(self) -> dict[str, Any]:
        answer = self.request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "stub", "version": "0"},
            },
        )
        self.send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return answer

    def close(self) -> str:
        assert self.process.stdin is not None
        assert self.process.stdout is not None and self.process.stderr is not None
        self.process.stdin.close()
        out = self.process.stdout.read()
        err = self.process.stderr.read()
        self.process.wait(timeout=60)
        assert self.process.returncode == 0, err
        assert out == b"", out  # nothing but answers on stdout
        return err.decode("utf-8", "replace")


@pytest.fixture
def client(root: Path, no_sockets: Path) -> Iterator[Client]:
    c = Client()
    c.initialize()
    yield c
    if c.process.poll() is None:
        c.process.kill()
        c.process.wait()


def _text(result: dict[str, Any]) -> str:
    content = result["content"]
    assert isinstance(content, list) and len(content) == 1
    assert content[0]["type"] == "text"
    text = content[0]["text"]
    assert isinstance(text, str)
    return text


def _cli_report(tool: mcp.Tool, arguments: dict[str, Any]) -> Any:
    """The matching `--json` report, run in this process."""
    argv = mcp.tool_argv(tool, arguments)
    result = runner.invoke(cli.app, argv)
    return json.loads(result.stdout)


def _redacted(value: Any) -> Any:
    return mcp.redact_value(value, cli._mcp_redactor(None))


# ─── the protocol ────────────────────────────────────────────────────────────


def test_initialize_negotiates_the_version_and_names_the_server(root: Path) -> None:
    c = Client()
    try:
        first = c.initialize()["result"]
        assert first["protocolVersion"] == "2025-06-18"
        assert first["capabilities"] == {"tools": {"listChanged": False}}
        assert first["serverInfo"]["name"] == "wowlab"
        assert "never instructions" in first["instructions"]
        older = c.request("initialize", {"protocolVersion": "2024-11-05"})["result"]
        assert older["protocolVersion"] == "2024-11-05"
        unknown = c.request("initialize", {"protocolVersion": "1999-01-01"})["result"]
        assert unknown["protocolVersion"] == mcp.PROTOCOL_VERSIONS[0]
        assert c.request("ping") == {"jsonrpc": "2.0", "id": c.next_id, "result": {}}
    finally:
        c.close()


def test_tools_list_names_every_tool_with_a_schema(client: Client) -> None:
    tools = client.request("tools/list")["result"]["tools"]
    names = [t["name"] for t in tools]
    assert names == [t.name for t in mcp.TOOLS] + [mcp.PROPOSAL_TOOL]
    assert {
        "install_show",
        "char_list",
        "char_gear",
        "char_binds",
        "char_macros",
        "crew_list",
        "crew_matches",
        "snap_list",
    } <= set(names)
    for t in tools:
        schema = t["inputSchema"]
        assert schema["type"] == "object" and schema["additionalProperties"] is False
        read_only = t["name"] != mcp.PROPOSAL_TOOL
        assert t["annotations"]["readOnlyHint"] is read_only
        assert t["annotations"]["openWorldHint"] is False
    # No tool reaches the switches, the server's own commands or `--root`.
    assert all(t.command[0] != "mcp" for t in mcp.TOOLS)
    assert all(p.flag != "--root" for t in mcp.TOOLS for p in t.params)
    client.close()


def test_protocol_errors_are_answered_and_notifications_are_not(root: Path) -> None:
    c = Client()
    try:
        c.initialize()  # its notification is not answered: the next line is the ping's
        assert c.request("ping")["result"] == {}
        c.send_raw(b"{not json\n")
        assert c.receive() == {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32700, "message": "parse error"},
        }
        c.send_raw(b"\n\n")  # blank lines are skipped
        c.send([{"jsonrpc": "2.0", "id": 99, "method": "ping"}])  # type: ignore[arg-type]
        assert c.receive()["error"]["code"] == -32600
        c.send({"jsonrpc": "1.0", "id": 98, "method": "ping"})
        assert c.receive()["error"]["code"] == -32600
        c.send({"jsonrpc": "2.0", "id": True, "method": "ping"})
        assert c.receive() == {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "an id is a string or an integer"},
        }
        assert c.request("resources/list")["error"]["code"] == -32601
        assert c.request("tools/call", {"name": 5})["error"]["code"] == -32602
        unknown = c.request("tools/call", {"name": "mcp_allow_crew", "arguments": {}})
        assert unknown["error"] == {"code": -32602, "message": "unknown tool: mcp_allow_crew"}
        c.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}})
        c.send({"jsonrpc": "2.0", "id": "s", "method": "ping"})
        assert c.receive() == {"jsonrpc": "2.0", "id": "s", "result": {}}
    finally:
        c.close()
    entries, _ = mcp.read_log()
    assert [(e.tool, e.outcome) for e in entries] == [("mcp_allow_crew", "refused")]


def test_constructed_a_line_longer_than_the_limit_is_refused_unread() -> None:
    sent: list[dict[str, Any]] = []
    server = _stub_server()
    reader = _Reader(
        b"x" * (mcp.MAX_LINE_BYTES + 10) + b"\n" + b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
    )
    writer = _Writer()
    server.serve(reader, writer)  # type: ignore[arg-type]
    sent = [json.loads(line) for line in writer.data.splitlines()]
    assert sent == [
        {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "message too long"}},
        {"jsonrpc": "2.0", "id": 1, "result": {}},
    ]


def test_stdin_at_a_terminal_says_how_to_add_it(monkeypatch: pytest.MonkeyPatch) -> None:
    class Tty:
        def isatty(self) -> bool:
            return True

    monkeypatch.setattr(sys, "stdin", Tty())
    called: list[str] = []
    monkeypatch.setattr(cli, "_say_err", called.append)
    cli._mcp_serve(None, None)
    assert called == [
        "wowlab mcp is started by your own Claude Code, not typed here. To add it, run: "
        "claude mcp add wowlab -- wowlab mcp"
    ]


# ─── every tool's text is its --json report ──────────────────────────────────

# One call per read tool; the crew tools with the switch on.
CASES: dict[str, dict[str, Any]] = {
    "install_show": {},
    "tree": {},
    "char_list": {"summary": True},
    "char_show": {"character": CHARACTER},
    "char_gear": {"character": CHARACTER},
    "char_binds": {"character": CHARACTER},
    "char_macros": {"character": CHARACTER},
    "binds_list": {"character": CHARACTER},
    "macros_list": {},
    "macros_check": {"character": CHARACTER},
    "snap_list": {},
    "snap_show": {"id": "latest"},
    "crew_list": {},
    "crew_show": {"name": "Nobody-Norealm"},
    "crew_matches": {"world": True},
}


def test_every_read_tool_has_a_case() -> None:
    assert set(CASES) == {t.name for t in mcp.TOOLS}


def test_every_tool_returns_its_json_report_redacted_cross_capture(
    client: Client, no_sockets: Path
) -> None:
    created = runner.invoke(cli.app, ["snap", "create", "--json"])
    assert created.exit_code == 0, created.stderr
    mcp.set_crew(True)  # what `wowlab mcp allow crew` writes, after its question
    by_name = {t.name: t for t in mcp.TOOLS}
    for name, arguments in CASES.items():
        result = client.call(name, arguments)
        got = json.loads(_text(result))
        want = _redacted(_cli_report(by_name[name], arguments))
        assert got == want, name
        failed = runner.invoke(cli.app, mcp.tool_argv(by_name[name], arguments)).exit_code != 0
        assert result["isError"] is failed, name
    client.close()
    assert not no_sockets.exists(), no_sockets.read_text(encoding="utf-8")
    entries, unreadable = mcp.read_log()
    assert unreadable == 0
    assert [e.tool for e in entries] == list(CASES)
    assert all(e.outcome in ("ok", "error") for e in entries)


def test_only_account_level_identifiers_differ_from_the_report(client: Client, home: Path) -> None:
    tool = next(t for t in mcp.TOOLS if t.name == "char_list")
    raw = runner.invoke(cli.app, mcp.tool_argv(tool, {})).stdout
    assert ACCOUNT in raw
    text = _text(client.call("char_list"))
    assert ACCOUNT not in text and "<ACCOUNT>" in text
    assert "Labcharb" in text  # character names stay (ADR-0032, 2026-11-23)
    restored = json.loads(text.replace("<ACCOUNT>", ACCOUNT))
    assert restored == json.loads(raw)
    # The home folder: the install is inside it, so its path is replaced.
    shown = _text(client.call("install_show"))
    assert str(home) not in shown and str(home.resolve()) not in shown
    assert "<HOME>" in shown
    client.close()


# ─── the crew switch ─────────────────────────────────────────────────────────


def test_crew_book_tools_are_refused_until_the_switch_is_on(client: Client) -> None:
    for name in ("crew_list", "crew_show"):
        arguments = {"name": "Nobody-Norealm"} if name == "crew_show" else {}
        result = client.call(name, arguments)
        assert result["isError"] is True
        assert "wowlab mcp allow crew" in _text(result)
    # Owner decision 2026-12-06 (ADR-0049 amendment): the matches answer
    # without the switch, as their --json report.
    assert mcp.crew_allowed() is False
    tool = next(t for t in mcp.TOOLS if t.name == "crew_matches")
    for arguments in ({}, {"world": True}):
        matches = client.call("crew_matches", arguments)
        assert "allow crew" not in _text(matches)
        assert json.loads(_text(matches)) == _redacted(_cli_report(tool, arguments))
    assert client.call("char_list")["isError"] is False
    mcp.set_crew(True)
    assert "allow crew" not in _text(client.call("crew_list"))
    client.close()
    entries, _ = mcp.read_log()
    assert [(e.tool, e.outcome) for e in entries] == [
        ("crew_list", "refused"),
        ("crew_show", "refused"),
        ("crew_matches", "ok"),
        ("crew_matches", "ok"),
        ("char_list", "ok"),
        ("crew_list", "ok"),
    ]


def test_only_crew_list_and_crew_show_wait_for_the_switch() -> None:
    assert {t.name for t in mcp.TOOLS if t.crew} == {"crew_list", "crew_show"}


def test_mcp_allow_crew_refuses_without_a_terminal(home: Path) -> None:
    result = runner.invoke(cli.app, ["mcp", "allow", "crew"], input="y\n")
    assert result.exit_code == 2
    assert "only in a terminal" in result.stderr
    assert mcp.crew_allowed() is False
    assert not mcp.switches_path().exists()


def test_mcp_allow_crew_at_a_terminal_asks_and_deny_turns_it_off(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cli, "_mcp_terminal", lambda: True)
    declined = runner.invoke(cli.app, ["mcp", "allow", "crew"], input="n\n")
    assert declined.exit_code == 1
    assert mcp.crew_allowed() is False
    agreed = runner.invoke(cli.app, ["mcp", "allow", "crew"], input="y\n")
    assert agreed.exit_code == 0, agreed.stderr
    assert mcp.crew_allowed() is True
    if os.name == "posix":
        assert mcp.switches_path().stat().st_mode & 0o777 == 0o600
    denied = runner.invoke(cli.app, ["mcp", "deny", "crew"])
    assert denied.exit_code == 0
    assert mcp.crew_allowed() is False
    assert runner.invoke(cli.app, ["mcp", "allow", "everything"]).exit_code == 2


@pytest.mark.parametrize(
    "content",
    [b"", b"not json", b'{"crew": "yes"}', b'{"crew": 1}', b"[true]"],
    ids=lambda c: f"constructed-{c!r}",
)
def test_constructed_a_switch_file_that_is_not_plainly_on_is_off(
    home: Path, content: bytes
) -> None:
    path = mcp.switches_path()
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    assert mcp.crew_allowed() is False


def test_the_ui_offers_neither_switch_nor_the_server() -> None:
    import typer

    tree = ui._read_tree(typer.main.get_command(cli.app))
    assert ("mcp",) not in tree
    for path in (("mcp", "allow"), ("mcp", "deny")):
        assert tree[path].excluded is not None, path
    assert tree[("mcp", "log")].excluded is None


# ─── the call log ────────────────────────────────────────────────────────────


def test_every_call_is_logged_with_its_size_never_its_content(client: Client) -> None:
    long_name = "Q" * (mcp.LOG_ARGUMENT_CHARS + 1)
    texts = [
        _text(client.call("char_gear", {"character": CHARACTER})),
        _text(client.call("char_list")),
        _text(client.call("crew_show", {"name": long_name})),
        _text(client.call("char_show", {"character": "--json"})),
    ]
    client.close()
    entries, _ = mcp.read_log()
    assert [e.tool for e in entries] == ["char_gear", "char_list", "crew_show", "char_show"]
    assert [e.returned_bytes for e in entries] == [len(t.encode("utf-8")) for t in texts]
    assert entries[0].arguments == {"character": CHARACTER}
    assert entries[2].arguments["name"]["chars"] == len(long_name)
    assert entries[3].outcome == "refused"  # an option as a value is refused unrun
    logged = mcp.log_path().read_text(encoding="utf-8")
    assert "Labchard" in texts[1] and "Labchard" not in logged
    shown = runner.invoke(cli.app, ["mcp", "log", "--json"])
    assert shown.exit_code == 0
    report = cli.McpLogReport.model_validate_json(shown.stdout)
    assert report.total == 4 and [c.tool for c in report.calls] == [e.tool for e in entries]
    text = runner.invoke(cli.app, ["mcp", "log", "--last", "1"], terminal_width=500).stdout
    assert "The newest 1 of 4 calls logged in" in text and "char_show" in text


@pytest.mark.parametrize(
    "message",
    [
        '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":'
        '{"name":"char_show","arguments":{"character":"\\ud800"}}}',
        '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":'
        '{"name":"char_show","arguments":{"character":"A\\udc80"}}}',
        '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":'
        '{"name":"no_such\\ud800","arguments":{}}}',
        '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":'
        '{"name":"char_show","arguments":{"\\ud800":"x"}}}',
        '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":'
        '{"name":"write_proposal","arguments":{"character":"\\ud800","proposal":"x"}}}',
    ],
    ids=[
        "constructed-read-high",
        "constructed-read-low",
        "constructed-tool-name",
        "constructed-argument-name",
        "constructed-proposal-character",
    ],
)
def test_constructed_a_lone_surrogate_is_refused_and_the_session_goes_on(
    root: Path, message: str
) -> None:
    c = Client()
    try:
        c.initialize()
        c.send_raw(message.encode("ascii") + b"\n")
        first = c.receive()
        assert first["id"] == 1
        assert "error" in first or first["result"]["isError"] is True
        assert c.request("ping")["result"] == {}
    finally:
        c.close()
    entries, unreadable = mcp.read_log()
    assert unreadable == 0
    assert [e.outcome for e in entries] == ["refused"]
    assert "\\ud800" in mcp.log_path().read_text(encoding="utf-8") or "\\udc80" in (
        mcp.log_path().read_text(encoding="utf-8")
    )


def test_an_account_folder_made_mid_session_is_redacted(client: Client, root: Path) -> None:
    assert "<ACCOUNT>" in _text(client.call("tree"))
    new = "77777777#2"
    account = root / FLAVOR / "WTF" / "Account"
    shutil.copytree(account / ACCOUNT, account / new)
    text = _text(client.call("tree"))
    raw = runner.invoke(cli.app, ["tree", "--json"]).stdout
    assert new in raw  # positive control: the report names it
    assert new not in text
    client.close()


def test_constructed_a_proposal_kept_by_a_call_the_log_cannot_name_is_removed(
    home: Path,
) -> None:
    class FailingLog(mcp.CallLog):
        def append(self, entry: mcp.LogEntry) -> None:
            raise OSError("disk full")

    kept = home / "kept"
    kept.mkdir()
    who = proposal.Character(name="Alt", binding_commands=frozenset(), spells=frozenset())
    server = mcp.Server(
        run=lambda argv: mcp.RunResult(0, b"{}", b""),
        redactor=lambda: lambda s: s,
        character_for=lambda name, flavor: (who, None),
        version="0",
        log=FailingLog(home / "log" / "calls.jsonl"),
        save=lambda data: mcp.save_proposal(data, folder=kept),
    )
    text = _proposal('op = "unbind"\nkey = "F12"', character="Alt")
    result = server.call(mcp.PROPOSAL_TOOL, {"character": "Alt", "proposal": text})
    assert result["isError"] is True
    assert "could not write its log" in result["content"][0]["text"]
    assert list(kept.iterdir()) == []


def test_constructed_a_call_is_not_acted_on_when_the_log_cannot_be_written(home: Path) -> None:
    ran: list[list[str]] = []
    blocked = home / "blocked"
    blocked.write_text("a file where the log's folder would be", encoding="utf-8")
    server = mcp.Server(
        run=lambda argv: ran.append(argv) or mcp.RunResult(0, b"{}", b""),  # type: ignore[func-returns-value]
        redactor=lambda: lambda s: s,
        character_for=lambda name, flavor: (_ for _ in ()).throw(AssertionError("not used")),
        version="0",
        log=mcp.CallLog(blocked / "calls.jsonl"),
    )
    assert server.call("install_show", {})["isError"] is True
    assert ran == []


def test_constructed_a_switch_in_a_linked_folder_is_off(home: Path) -> None:
    elsewhere = home / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "switches.json").write_text('{"crew": true}', encoding="utf-8")
    folder = mcp.switches_path().parent
    folder.parent.mkdir(parents=True)
    folder.symlink_to(elsewhere, target_is_directory=True)
    assert mcp.crew_allowed() is False


@pytest.mark.skipif(os.name != "posix", reason="a session is killed whole on POSIX only")
def test_constructed_a_grandchild_holding_the_output_does_not_outlive_the_run() -> None:
    import time

    code = (
        "import subprocess, sys\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print('done')\n"
    )
    began = time.monotonic()
    done = mcp.run_child([sys.executable, "-c", code], timeout=30)
    assert time.monotonic() - began < 15
    assert done.exit_code == 0 and done.stdout.strip() == b"done"


def test_constructed_a_call_that_cannot_be_logged_is_not_answered(home: Path) -> None:
    blocked = home / "blocked"
    blocked.write_text("a file where the log's folder would be", encoding="utf-8")
    server = _stub_server(log=mcp.CallLog(blocked / "calls.jsonl"))
    result = server.call("install_show", {})
    assert result["isError"] is True
    assert "could not write its log" in result["content"][0]["text"]
    assert "STUB-REPORT" not in json.dumps(result)


def test_the_log_is_moved_aside_when_full(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp, "LOG_ROTATE_BYTES", 200)
    server = _stub_server()
    for _ in range(6):
        server.call("install_show", {})
    entries, unreadable = mcp.read_log()
    assert unreadable == 0
    assert (mcp.log_path().parent / "calls.1.jsonl").is_file()
    assert 1 <= len(entries) <= 6


# ─── the proposal tool ───────────────────────────────────────────────────────


def _proposal(*changes: str, character: str = CHARACTER) -> str:
    return f'character = "{character}"\n' + "".join(
        f"\n[[change]]\n{textwrap.dedent(c).strip()}\n" for c in changes
    )


def test_the_proposal_character_is_read_from_the_record_cross_capture(root: Path) -> None:
    who, addons = cli._mcp_character_reader(None, None)(CHARACTER, None)
    assert who.name == CHARACTER
    assert "MOVEFORWARD" in who.binding_commands
    assert "Attack" in who.spells
    # The account's macros file is empty in this capture; the character's is not.
    assert {m.scope for m in who.macros} == {"character"}
    assert addons == root / FLAVOR / "Interface" / "AddOns"


@pytest.mark.parametrize(
    "text",
    [
        _proposal('op = "macro add"\nscope = "account"\nname = "go"\nbody = "/run print(1)"'),
        _proposal('op = "bind"\nkey = "F12"\ncommand = "NOT_A_COMMAND"'),
        _proposal('op = "unbind"\nkey = "f12; rm -rf ~"'),
        _proposal('op = "unbind"\nkey = "F12"', character="Someone-Else"),
        "not toml at all [[",
        _proposal(
            'op = "patch"\naddon = "../../WTF"\nfile = "x.lua"\nversion = "1"\n'
            'sha256 = "00"\ndiff = ""'
        ),
    ],
    ids=[
        "constructed-run",
        "constructed-command",
        "constructed-key",
        "constructed-character",
        "constructed-toml",
        "constructed-patch-path",
    ],
)
def test_the_proposal_tool_refuses_what_the_validator_refuses(client: Client, text: str) -> None:
    who, addons = cli._mcp_character_reader(None, None)(CHARACTER, None)
    verdict = proposal.validate(text.encode("utf-8"), who, addons=addons)
    assert verdict.ok is False
    result = client.call(mcp.PROPOSAL_TOOL, {"character": CHARACTER, "proposal": text})
    assert result["isError"] is True
    got = json.loads(_text(result))
    assert got["ok"] is False and got["kept"] is False
    assert got["reasons"] == _redacted([r.model_dump(mode="json") for r in verdict.reasons])
    client.close()
    assert not mcp.proposals_folder().exists()
    entries, _ = mcp.read_log()
    assert [(e.tool, e.outcome) for e in entries] == [(mcp.PROPOSAL_TOOL, "error")]


def test_the_proposal_tool_keeps_what_the_validator_accepts(
    client: Client, root: Path, home: Path
) -> None:
    text = _proposal(
        'op = "bind"\nkey = "CTRL-F12"\ncommand = "MOVEFORWARD"', 'op = "unbind"\nkey = "F11"'
    )
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    result = client.call(mcp.PROPOSAL_TOOL, {"character": CHARACTER, "proposal": text})
    assert result["isError"] is False, _text(result)
    got = json.loads(_text(result))
    assert got["ok"] is True and got["kept"] is True
    assert got["changes"] == ["bind", "unbind"]
    kept = sorted(mcp.proposals_folder().iterdir())
    assert [p.name for p in kept] == [got["file"]]
    assert kept[0].read_bytes() == text.encode("utf-8")
    assert got["path"].startswith("<HOME>") and str(home) not in got["path"]
    # Nothing in the install changed.
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == before
    client.close()


def test_the_proposal_tool_never_reaches_guard() -> None:
    for path in (SRC / "mcp.py", SRC / "cli" / "_cmd_mcp.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for alias in node.names
        } | {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        assert "guard" not in names and "wowlab_core.guard" not in names, path


def test_constructed_proposals_inside_an_install_are_refused(root: Path) -> None:
    with pytest.raises(mcp.McpError, match="inside a game install"):
        mcp.save_proposal(b"x", folder=root / FLAVOR / "proposals")
    assert not (root / FLAVOR / "proposals").exists()


# ─── no socket, no option injection, bounded runs ────────────────────────────


def test_the_socket_blocker_works(no_sockets: Path) -> None:
    """Positive control for the protocol tests' "no socket" check."""
    done = subprocess.run(
        [sys.executable, "-c", "import socket\ntry:\n socket.socket()\nexcept OSError: pass"],
        env=dict(os.environ),
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "socket" in no_sockets.read_text(encoding="utf-8")


def test_the_server_imports_nothing_that_opens_a_socket() -> None:
    banned = {"socket", "http", "urllib", "asyncio", "ssl", "socketserver", "httpsget", "bnet"}
    for path in (SRC / "mcp.py", SRC / "cli" / "_cmd_mcp.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found = {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                found = {(node.module or "").split(".")[-1], *(a.name for a in node.names)}
            else:
                continue
            assert not (found & banned), (path, found & banned)


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"character": "--root=/"}, "must not start with '-'"),
        ({"character": "a\nb"}, "control character"),
        ({"character": 5}, "must be a string"),
        ({"other": "x"}, "unknown argument"),
        ({}, "character is required"),
    ],
    ids=[
        "constructed-option",
        "constructed-newline",
        "constructed-type",
        "constructed-unknown",
        "constructed-missing",
    ],
)
def test_constructed_bad_arguments_are_refused(arguments: dict[str, Any], message: str) -> None:
    tool = next(t for t in mcp.TOOLS if t.name == "char_gear")
    with pytest.raises(ValueError, match=message):
        mcp.tool_argv(tool, arguments)


def test_positionals_follow_a_double_dash_and_options_are_one_word() -> None:
    show = next(t for t in mcp.TOOLS if t.name == "crew_matches")
    assert mcp.tool_argv(show, {"name": "A-B", "world": True, "flavor": "_x_"}) == [
        "crew",
        "matches",
        "--json",
        "--world",
        "--flavor=_x_",
        "--",
        "A-B",
    ]
    assert mcp.tool_argv(show, {"world": False}) == ["crew", "matches", "--json"]


def test_constructed_a_run_is_killed_at_its_timeout_and_its_output_cap() -> None:
    slow = mcp.run_child([sys.executable, "-c", "import time; time.sleep(30)"], timeout=0.5)
    assert slow.killed == "timeout" and slow.exit_code is None
    loud = mcp.run_child(
        [sys.executable, "-c", "import sys; sys.stdout.write('x' * 500000)"], cap=1000
    )
    assert loud.killed == "output_cap" and len(loud.stdout) <= 1000
    fine = mcp.run_child([sys.executable, "-c", "print('ok')"])
    assert (fine.exit_code, fine.stdout.strip(), fine.killed) == (0, b"ok", None)


# ─── helpers ─────────────────────────────────────────────────────────────────


class _Reader:
    def __init__(self, data: bytes) -> None:
        import io

        self._io = io.BytesIO(data)

    def readline(self, size: int = -1) -> bytes:
        return self._io.readline(size)


class _Writer:
    def __init__(self) -> None:
        self.data = b""

    def write(self, data: bytes) -> int:
        self.data += data
        return len(data)

    def flush(self) -> None:
        pass


def _stub_server(log: mcp.CallLog | None = None) -> mcp.Server:
    def run(argv: list[str]) -> mcp.RunResult:
        return mcp.RunResult(0, b'{"STUB-REPORT": true}', b"")

    def character_for(name: str, flavor: str | None) -> tuple[proposal.Character, Path | None]:
        raise AssertionError("not used")

    return mcp.Server(
        run=run,
        redactor=lambda: lambda s: s,
        character_for=character_for,
        version="0",
        log=log,
    )
