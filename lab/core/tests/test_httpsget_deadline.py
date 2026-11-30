"""The deadline of `httpsget.fetch` on the socket itself (M23-06, code and
security review of the SteamGridDB client).

Constructed: a one-connection plaintext server on 127.0.0.1 trickles a
reply (headers, a chunk-size line, or a body) and stands behind a test
opener, as `review/test_m23_06_deadline_skips_trickled_headers.py` does, or
behind the module's own https handler, its connection class replaced by a
plaintext one to the local server. No outside network.
"""

from __future__ import annotations

import http.client
import threading
import time
import urllib.request
from typing import Any

import pytest

from wowlab_core import artsgdb, httpsget

CDN = f"https://{artsgdb.CDN_HOST}"


# The deadline on the socket itself (code and security review): a local
# plaintext server (constructed) behind a test opener, as the review probe
# does, and behind the module's own handler for the shutdown.

TRICKLE_S = 0.2


def _trickling_server(head: bytes, piece: bytes, count: int, tail: bytes) -> tuple[int, list[str]]:
    """A one-connection server that sends `head`, then `piece` every
    `TRICKLE_S` seconds `count` times, then `tail`; `seen` says how it ended."""
    import socket

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    seen: list[str] = []

    def run() -> None:
        conn, _ = srv.accept()
        try:
            conn.recv(65536)
            conn.sendall(head)
            for _ in range(count):
                conn.sendall(piece)
                time.sleep(TRICKLE_S)
            conn.sendall(tail)
            seen.append("finished")
        except OSError:
            seen.append("cut")
        finally:
            conn.close()
            srv.close()

    threading.Thread(target=run, daemon=True).start()
    return int(srv.getsockname()[1]), seen


def _plain_opener(port: int) -> Any:
    class Local(urllib.request.HTTPSHandler):
        def https_open(self, req: Any) -> Any:
            return self.do_open(
                lambda host, **kw: http.client.HTTPConnection(
                    "127.0.0.1", port, timeout=kw.get("timeout")
                ),
                req,
            )

    return urllib.request.build_opener(Local())


def _timed_fetch(**kw: Any) -> tuple[float, BaseException | None]:
    start = time.monotonic()
    try:
        httpsget.fetch(f"{CDN}/a.png", hosts={artsgdb.CDN_HOST}, max_bytes=1000, timeout=1.0, **kw)
    except httpsget.HttpsGetError as exc:
        return time.monotonic() - start, exc
    return time.monotonic() - start, None


def test_a_trickled_chunk_size_line_is_cut_off_at_the_deadline() -> None:
    """Constructed: a chunked body whose first size line is one `1` every
    0.2 s for 4 s; each read is well inside the 1 s per-read timeout."""
    port, _ = _trickling_server(
        b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n", b"1", 20, b"\r\nx\r\n0\r\n\r\n"
    )
    took, error = _timed_fetch(deadline_s=0.6, opener=_plain_opener(port))
    assert isinstance(error, httpsget.HttpsUnavailableError) and "took longer" in str(error)
    assert took < 1.2


def test_trickled_headers_are_cut_off_at_the_deadline() -> None:
    port, _ = _trickling_server(b"HTTP/1.1 200 OK\r\n", b"X", 20, b": y\r\n\r\n")
    took, error = _timed_fetch(deadline_s=0.6, opener=_plain_opener(port))
    assert isinstance(error, httpsget.HttpsUnavailableError)
    assert took < 1.2


def test_an_answer_inside_the_deadline_is_read_through_the_worker() -> None:
    port, _ = _trickling_server(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n", b"o", 2, b"")
    took, error = _timed_fetch(deadline_s=3.0, opener=_plain_opener(port))
    assert error is None and took < 2.0


def test_the_module_shuts_its_own_connection_at_the_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With no opener given, the connection the module made is shut down at
    the deadline, so the server sees it end at once (constructed: the https
    connection class is replaced by a plaintext one to a local server)."""
    port, seen = _trickling_server(b"HTTP/1.1 200 OK\r\n", b"X", 40, b": y\r\n\r\n")

    class Plain(http.client.HTTPConnection):
        def __init__(self, host: str, **kw: Any) -> None:
            super().__init__("127.0.0.1", port, timeout=kw.get("timeout"))

    monkeypatch.setattr(http.client, "HTTPSConnection", Plain)
    took, error = _timed_fetch(deadline_s=0.6)
    assert isinstance(error, httpsget.HttpsUnavailableError) and took < 1.2
    for _ in range(40):  # the server's next send fails once the socket is shut
        if seen:
            break
        time.sleep(0.1)
    assert seen == ["cut"]
