"""`wowlab ui` runs one `art fill` at a time, server-side (M24-04).

A fill may ask SteamGridDB, so the server refuses a second one (503
`art_fill_running`) while one runs, whatever the page's own flag says;
`--choices` or not. Other leaves, `art show` included, run as before.

Through the seam of `test_ui_limits_constructed.py`
(`make_server(command=..., wowlab_argv=...)`), with a constructed stand-in
for `wowlab` that waits for the test's go file: no real command runs, no
network, and nothing reads or writes an install.
"""

from __future__ import annotations

import http.client
import json
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import typer

from wowlab_core import ui

_WAITER = """\
import os, time
started, go = {started!r}, {go!r}
with open(os.path.join(started, str(os.getpid())), "w", encoding="utf-8"):
    pass
deadline = time.monotonic() + 60
while not os.path.exists(go) and time.monotonic() < deadline:
    time.sleep(0.02)
"""


def _tree() -> Any:
    app = typer.Typer()
    art = typer.Typer()
    app.add_typer(art, name="art")

    @art.command("fill")
    def fill(
        json_out: bool = typer.Option(False, "--json"),
        choices: bool = typer.Option(False, "--choices"),
    ) -> None:
        """Stands in for `art fill`."""

    @art.command("show")
    def show(json_out: bool = typer.Option(False, "--json")) -> None:
        """Stands in for `art show`."""

    return typer.main.get_command(app)


@contextmanager
def _serving(**kwargs: Any) -> Iterator[Any]:
    server = ui.make_server(command=_tree(), **kwargs)
    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(10)


def _post(server: Any, command: list[str], params: dict[str, Any]) -> tuple[int, Any]:
    port = server.server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        body = json.dumps({"command": command, "params": params}).encode()
        conn.request(
            "POST",
            f"/api/run?token={server.token}",
            body=body,
            headers={"Host": f"127.0.0.1:{port}", "Content-Type": "application/json"},
        )
        reply = conn.getresponse()
        return reply.status, json.loads(reply.read())
    finally:
        conn.close()


def _wait_for(started: Path, count: int) -> None:
    deadline = time.monotonic() + 30
    while len(list(started.iterdir())) < count:
        assert time.monotonic() < deadline, f"{count} runs never started"
        time.sleep(0.05)


def test_a_second_fill_while_one_runs_is_refused_constructed(tmp_path: Path) -> None:
    started = tmp_path / "started"
    started.mkdir()
    go = tmp_path / "go"
    script = tmp_path / "waiter_constructed.py"
    script.write_text(_WAITER.format(started=str(started), go=str(go)), encoding="utf-8")
    with _serving(wowlab_argv=[sys.executable, str(script)]) as server:
        replies: list[tuple[int, Any]] = []
        first = threading.Thread(
            target=lambda: replies.append(_post(server, ["art", "fill"], {})), daemon=True
        )
        first.start()
        _wait_for(started, 1)
        for params in ({}, {"choices": True}):
            assert _post(server, ["art", "fill"], params) == (
                503,
                {"error": "art_fill_running"},
            )
        assert len(list(started.iterdir())) == 1, "a second fill ran"
        # Another leaf still runs beside the fill.
        other = threading.Thread(
            target=lambda: replies.append(_post(server, ["art", "show"], {})), daemon=True
        )
        other.start()
        _wait_for(started, 2)
        go.write_text("", encoding="utf-8")
        first.join(30)
        other.join(30)
        assert sorted(status for status, _ in replies) == [200, 200]
        # The lock is free again once the fill ends.
        assert _post(server, ["art", "fill"], {"choices": True})[0] == 200


def test_a_refused_build_leaves_the_lock_free_constructed(tmp_path: Path) -> None:
    """A fill refused before it runs (an unknown parameter) never holds
    the lock: the next fill runs."""
    script = tmp_path / "quick_constructed.py"
    script.write_text("", encoding="utf-8")
    with _serving(wowlab_argv=[sys.executable, str(script)]) as server:
        assert _post(server, ["art", "fill"], {"nope": True})[0] == 403
        assert _post(server, ["art", "fill"], {})[0] == 200
        assert _post(server, ["art", "fill"], {})[0] == 200
