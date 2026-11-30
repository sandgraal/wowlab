# Probe from review of m23/06-artsgdb; reproduces httpsget's deadline_s not bounding a server that trickles its headers or a chunk-size line
"""`httpsget.fetch(..., deadline_s=...)` says the call "ends at most one
`timeout` after the deadline", and M23-06's amendment asks for a total
deadline "so a server that trickles bytes is cut off". The deadline is only
checked between body pieces: a server that trickles the status line and
headers, or a chunk-size line of a chunked body, keeps each socket read
under the per-read timeout and holds the call for as long as it likes.

Constructed: a plaintext socket on 127.0.0.1 stands behind a test opener
(as `test_httpsget.Server` stands behind `https_open`); no outside network.
Timings are wide: the trickle lasts about 4 s against a bound of 1 s."""

from __future__ import annotations

import contextlib
import http.client
import socket
import threading
import time
import urllib.request
from typing import Any

import pytest

from wowlab_core import httpsget

TIMEOUT = 0.5
DEADLINE = 0.5
BOUND = DEADLINE + TIMEOUT
TRICKLE = 16  # bytes, one each 0.25 s: about 4 s


def _serve(mode: str) -> int:
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def run() -> None:
        conn, _ = srv.accept()
        try:
            conn.recv(65536)
            if mode == "body":
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n")
                piece = b"x"
            elif mode == "headers":
                conn.sendall(b"HTTP/1.1 200 OK\r\n")
                piece = b"X"
            else:
                conn.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n")
                piece = b"0"
            for _ in range(TRICKLE):
                conn.sendall(piece)
                time.sleep(0.25)
            if mode == "headers":
                conn.sendall(b": y\r\nContent-Length: 2\r\n\r\nok")
            elif mode == "chunked":
                conn.sendall(b"2\r\nok\r\n0\r\n\r\n")
        except OSError:
            pass
        finally:
            conn.close()
            srv.close()

    threading.Thread(target=run, daemon=True).start()
    return int(srv.getsockname()[1])


def _opener(port: int) -> urllib.request.OpenerDirector:
    class Local(urllib.request.HTTPSHandler):
        def https_open(self, req: Any) -> Any:
            return self.do_open(
                lambda host, **kw: http.client.HTTPConnection(
                    "127.0.0.1", port, timeout=kw.get("timeout")
                ),
                req,
            )

    return urllib.request.build_opener(Local())


def _elapsed(mode: str) -> float:
    opener = _opener(_serve(mode))
    start = time.monotonic()
    with contextlib.suppress(httpsget.HttpsGetError):
        httpsget.fetch(
            "https://cdn2.steamgriddb.com/a.png",
            hosts={"cdn2.steamgriddb.com"},
            max_bytes=1000,
            timeout=TIMEOUT,
            deadline_s=DEADLINE,
            opener=opener,
        )
    return time.monotonic() - start


def test_positive_control_a_trickled_body_is_cut_off_at_the_deadline() -> None:
    assert _elapsed("body") < BOUND + 0.5


@pytest.mark.parametrize("mode", ["headers", "chunked"])
def test_a_trickle_before_the_body_is_cut_off_at_the_deadline(mode: str) -> None:
    took = _elapsed(mode)
    assert took < BOUND + 0.5, f"{mode}: the call took {took:.1f} s, bound {BOUND} s"
