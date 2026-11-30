"""The shared https fetcher (M23-03, ADR-0041 (3), ADR-0040 (2)).

No test touches the network (ADR-0012): every socket is refused and
recorded, and the requests that do go out are answered by a stand-in for
the https handler's `https_open`, so urllib's real opener, redirect
handling and error processing run around it. Every input here is
constructed; the fetcher parses no external format.
"""

from __future__ import annotations

import copy
import http.client
import io
import pickle
import socket
import ssl
import urllib.error
import urllib.request
import urllib.response
from collections.abc import Callable
from email.message import Message
from typing import Any, cast

import pytest

from wowlab_core import httpsget

API = "www.steamgriddb.com"
CDN = "cdn2.steamgriddb.com"
HOSTS = frozenset({API, CDN})
KEY = "k3y-not-a-real-one"


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Every socket that would open is refused and recorded (constructed)."""
    tried: list[object] = []

    def refuse(*args: object, **kwargs: object) -> None:
        tried.append(args)
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    return tried


Answer = tuple[int, dict[str, str], bytes]


class Server:
    """Stands in for every https host: records each request's URL and the
    headers urllib would send, and answers from `routes` (constructed)."""

    def __init__(self, routes: dict[str, Answer]) -> None:
        self.routes = routes
        self.seen: list[tuple[str, dict[str, str]]] = []

    def https_open(self, req: urllib.request.Request) -> urllib.response.addinfourl:
        sent = {k.lower(): v for k, v in req.header_items()}
        self.seen.append((req.full_url, sent))
        code, extra, body = self.routes.get(req.full_url, (404, {}, b""))
        headers = Message()
        for k, v in extra.items():
            headers[k] = v
        answer = urllib.response.addinfourl(io.BytesIO(body), headers, req.full_url, code)
        cast(Any, answer).msg = "constructed"
        return answer


@pytest.fixture
def serve(monkeypatch: pytest.MonkeyPatch) -> Callable[[dict[str, Answer]], Server]:
    def install(routes: dict[str, Answer]) -> Server:
        server = Server(routes)
        monkeypatch.setattr(
            urllib.request.HTTPSHandler,
            "https_open",
            lambda self, req: server.https_open(req),
        )
        return server

    return install


def _key() -> httpsget.PrivateHeader:
    return httpsget.PrivateHeader(API, "Authorization", f"Bearer {KEY}")


# ─── the opener ──────────────────────────────────────────────────────────────


def test_the_opener_speaks_https_only_and_takes_no_proxy() -> None:
    opener = httpsget.make_opener()
    kinds = {type(h) for h in opener.handlers}
    assert urllib.request.HTTPSHandler in kinds
    assert httpsget.SameHostRedirect in kinds
    for banned in (
        urllib.request.HTTPHandler,
        urllib.request.FileHandler,
        urllib.request.FTPHandler,
        urllib.request.DataHandler,
        urllib.request.ProxyHandler,
    ):
        assert banned not in kinds, banned
    https = next(h for h in opener.handlers if isinstance(h, urllib.request.HTTPSHandler))
    context = cast(Any, https)._context
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


# ─── the host allowlist ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/api/v2/grids",
        "https://steamgriddb.com/api/v2/grids",
        "https://www.steamgriddb.com.evil.example/api",
        "https://us.api.blizzard.com/profile",
    ],
    ids=lambda u: "constructed: " + u,
)
def test_a_host_outside_the_allowlist_is_refused_before_connecting(
    url: str, no_network: list[object], serve: Callable[[dict[str, Answer]], Server]
) -> None:
    server = serve({})
    with pytest.raises(httpsget.HttpsRefusedError, match="nothing was sent"):
        httpsget.fetch(url, hosts=HOSTS, max_bytes=100, private=_key())
    assert server.seen == [] and no_network == []


@pytest.mark.parametrize(
    "url",
    [
        f"https://{API}:8443/api",
        f"https://user@{API}/api",
        f"https://user:pw@{API}/api",
        f"ftp://{API}/api",
        "file:///etc/passwd",
        "data:text/plain,hi",
        f"https://{API}:notaport/api",
        "",
    ],
    ids=lambda u: "constructed: " + (u or "empty"),
)
def test_a_port_userinfo_or_other_scheme_is_refused(
    url: str, serve: Callable[[dict[str, Answer]], Server]
) -> None:
    server = serve({})
    with pytest.raises(httpsget.HttpsRefusedError):
        httpsget.fetch(url, hosts=HOSTS, max_bytes=100)
    assert server.seen == []


def test_the_allowlist_is_per_call(serve: Callable[[dict[str, Answer]], Server]) -> None:
    server = serve({f"https://{CDN}/a.png": (200, {}, b"png")})
    assert httpsget.fetch(f"https://{CDN}/a.png", hosts={CDN}, max_bytes=10).body == b"png"
    with pytest.raises(httpsget.HttpsRefusedError):
        httpsget.fetch(f"https://{CDN}/a.png", hosts={API}, max_bytes=10)
    assert len(server.seen) == 1


def test_a_host_is_compared_without_case(serve: Callable[[dict[str, Answer]], Server]) -> None:
    serve({f"https://{CDN.upper()}/a.png": (200, {}, b"png")})
    got = httpsget.fetch(f"https://{CDN.upper()}/a.png", hosts={CDN}, max_bytes=10)
    assert got.body == b"png"


# ─── http refused ────────────────────────────────────────────────────────────


def test_http_is_refused_before_connecting(
    no_network: list[object], serve: Callable[[dict[str, Answer]], Server]
) -> None:
    server = serve({})
    with pytest.raises(httpsget.HttpsRefusedError):
        httpsget.fetch(f"http://{API}/api/v2/grids", hosts=HOSTS, max_bytes=100, private=_key())
    assert server.seen == [] and no_network == []


def test_a_redirect_to_http_on_the_same_host_is_refused(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    server = serve({f"https://{API}/a": (302, {"Location": f"http://{API}/b"}, b"")})
    with pytest.raises(httpsget.HttpsRefusedError, match="does not follow"):
        httpsget.fetch(f"https://{API}/a", hosts=HOSTS, max_bytes=100, private=_key())
    assert [u for u, _ in server.seen] == [f"https://{API}/a"]


# ─── the private header ──────────────────────────────────────────────────────


def test_the_private_header_goes_to_its_host(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    server = serve({f"https://{API}/api/v2/search": (200, {}, b"{}")})
    got = httpsget.fetch(f"https://{API}/api/v2/search", hosts=HOSTS, max_bytes=100, private=_key())
    assert got == httpsget.Reply(200, b"{}")
    assert server.seen[0][1]["authorization"] == f"Bearer {KEY}"


def test_authorization_is_never_sent_to_a_second_host(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """Both hosts are allowlisted; the key is bound to the API host and is
    not sent to the image host, whether named in `private` or nowhere."""
    server = serve({f"https://{CDN}/grid/a.png": (200, {}, b"png")})
    got = httpsget.fetch(
        f"https://{CDN}/grid/a.png",
        hosts=HOSTS,
        max_bytes=100,
        headers={"User-Agent": "wowlab"},
        private=_key(),
    )
    assert got.body == b"png"
    ((url, sent),) = server.seen
    assert url == f"https://{CDN}/grid/a.png"
    assert "authorization" not in sent and KEY not in repr(sent)
    assert sent["user-agent"] == "wowlab"


def test_a_cross_host_redirect_is_refused_and_nothing_is_fetched_from_it(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """A redirect from the API host to the image host is refused even
    though both are allowlisted, so the key cannot follow it."""
    server = serve(
        {
            f"https://{API}/a": (302, {"Location": f"https://{CDN}/b"}, b""),
            f"https://{CDN}/b": (200, {}, b"should not be read"),
        }
    )
    with pytest.raises(httpsget.HttpsRefusedError, match="does not follow"):
        httpsget.fetch(f"https://{API}/a", hosts=HOSTS, max_bytes=100, private=_key())
    assert [u for u, _ in server.seen] == [f"https://{API}/a"]


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example/b",
        f"https://{API}:8443/b",
        f"https://x@{API}/b",
        f"https://x:y@{API}/b",
        "ftp://evil.example/b",
    ],
    ids=lambda u: "constructed: " + u,
)
def test_any_other_redirect_is_refused(
    location: str, serve: Callable[[dict[str, Answer]], Server]
) -> None:
    server = serve({f"https://{API}/a": (301, {"Location": location}, b"")})
    with pytest.raises(httpsget.HttpsRefusedError):
        httpsget.fetch(f"https://{API}/a", hosts=HOSTS, max_bytes=100)
    assert len(server.seen) == 1


def test_a_redirect_to_a_file_is_not_followed(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """urllib itself refuses a redirect to a scheme other than http, https
    or ftp before the handler is asked; the answer is its status with no
    body, and nothing else is opened."""
    server = serve({f"https://{API}/a": (301, {"Location": "file:///etc/passwd"}, b"")})
    got = httpsget.fetch(f"https://{API}/a", hosts=HOSTS, max_bytes=100)
    assert got == httpsget.Reply(301, b"")
    assert len(server.seen) == 1


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
def test_a_same_host_redirect_is_followed_without_the_private_header(
    code: int, serve: Callable[[dict[str, Answer]], Server]
) -> None:
    server = serve(
        {
            f"https://{API}/a": (code, {"Location": "/b"}, b""),
            f"https://{API}/b": (200, {}, b"moved"),
        }
    )
    got = httpsget.fetch(
        f"https://{API}/a",
        hosts=HOSTS,
        max_bytes=100,
        headers={"User-Agent": "wowlab"},
        private=_key(),
    )
    assert got == httpsget.Reply(200, b"moved")
    (first, first_sent), (second, second_sent) = server.seen
    assert (first, second) == (f"https://{API}/a", f"https://{API}/b")
    assert first_sent["authorization"] == f"Bearer {KEY}"
    assert "authorization" not in second_sent and KEY not in repr(second_sent)
    assert second_sent["user-agent"] == "wowlab"


def test_the_redirect_handler_strips_a_dropped_header_from_what_it_copies() -> None:
    """Belt and braces: even a private header put in the ordinary headers
    by mistake is not copied onto a redirect when its name is dropped."""
    handler = httpsget.SameHostRedirect(drop=("authorization",))
    req = urllib.request.Request(f"https://{API}/a", headers={"Authorization": "Bearer x"})
    req.add_unredirected_header("X-Other", "y")
    followed = handler.redirect_request(req, None, 302, "Found", cast(Any, Message()), "/b")
    assert followed is not None and followed.full_url == f"https://{API}/b"
    assert not any(k.lower() == "authorization" for k, _ in followed.header_items())


def test_plain_headers_are_kept_on_a_same_host_redirect_without_drop() -> None:
    """`bnet`'s behaviour, unchanged: its headers ride a same-host redirect."""
    handler = httpsget.SameHostRedirect()
    req = urllib.request.Request(f"https://{API}/a", headers={"Authorization": "Bearer x"})
    followed = handler.redirect_request(req, None, 302, "Found", cast(Any, Message()), "/b")
    assert followed is not None and followed.get_header("Authorization") == "Bearer x"


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308], ids=lambda c: f"constructed-{c}")
@pytest.mark.parametrize("host", [API, CDN])
@pytest.mark.parametrize("deadline", [None, 5.0], ids=["no-deadline", "deadline"])
def test_with_follow_redirects_off_a_same_host_redirect_is_refused(
    code: int, host: str, deadline: float | None, serve: Callable[[dict[str, Answer]], Server]
) -> None:
    """M22-32: `follow_redirects=False` refuses every redirect, a same-host
    one included, so the call is one request and nothing is fetched from
    the address the 3xx names."""
    server = serve(
        {
            f"https://{host}/a": (code, {"Location": "/b"}, b""),
            f"https://{host}/b": (200, {}, b"should not be read"),
        }
    )
    with pytest.raises(httpsget.HttpsRefusedError, match="does not follow"):
        httpsget.fetch(
            f"https://{host}/a",
            hosts=HOSTS,
            max_bytes=100,
            private=_key(),
            deadline_s=deadline,
            follow_redirects=False,
        )
    assert [u for u, _ in server.seen] == [f"https://{host}/a"]


def test_with_follow_redirects_off_a_3xx_urllib_does_not_follow_is_its_status(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    """A 3xx with no `Location` is the plain answer, as before: one request."""
    server = serve({f"https://{CDN}/a": (302, {}, b"")})
    got = httpsget.fetch(f"https://{CDN}/a", hosts=HOSTS, max_bytes=100, follow_redirects=False)
    assert got == httpsget.Reply(302, b"")
    assert len(server.seen) == 1


def test_a_callers_opener_with_follow_redirects_off_is_refused_before_sending() -> None:
    """M22-32 security review: a caller's opener keeps its own redirect
    rule, so `fetch` refuses the pair rather than let it override
    `follow_redirects=False`; nothing is opened."""

    class Opens:
        def __init__(self) -> None:
            self.asked: list[object] = []

        def open(self, req: object, timeout: float = 0) -> object:
            self.asked.append(req)
            raise AssertionError("the opener was used")

    opens = Opens()
    with pytest.raises(ValueError, match="follow_redirects=False"):
        httpsget.fetch(
            f"https://{CDN}/a",
            hosts=HOSTS,
            max_bytes=10,
            opener=cast(Any, opens),
            follow_redirects=False,
        )
    assert opens.asked == []


def test_the_no_redirect_handler_refuses_even_the_same_path() -> None:
    handler = httpsget.NoRedirect(drop=("authorization",))
    req = urllib.request.Request(f"https://{API}/a")
    with pytest.raises(httpsget.HttpsRefusedError):
        handler.redirect_request(req, None, 302, "Found", cast(Any, Message()), "/a")


def test_the_private_header_cannot_also_be_a_plain_header(
    serve: Callable[[dict[str, Answer]], Server],
) -> None:
    server = serve({})
    with pytest.raises(ValueError, match="once"):
        httpsget.fetch(
            f"https://{API}/a",
            hosts=HOSTS,
            max_bytes=100,
            headers={"authorization": "Bearer other"},
            private=_key(),
        )
    assert server.seen == []


def test_the_private_header_hides_its_value_and_cannot_be_copied() -> None:
    key = _key()
    assert KEY not in repr(key) and KEY not in str(key) and KEY not in f"{key}"
    assert key.value == f"Bearer {KEY}"
    for leak in (pickle.dumps, copy.copy, copy.deepcopy):
        with pytest.raises(TypeError):
            leak(key)
    with pytest.raises(ValueError):
        httpsget.PrivateHeader("", "Authorization", "x")


# ─── the size cap ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("size", "cap", "cut"), [(10, 10, False), (11, 10, True), (0, 0, False)])
def test_the_size_cap(
    size: int, cap: int, cut: bool, serve: Callable[[dict[str, Answer]], Server]
) -> None:
    serve({f"https://{CDN}/a.png": (200, {}, b"x" * size)})
    got = httpsget.fetch(f"https://{CDN}/a.png", hosts=HOSTS, max_bytes=cap)
    assert got.too_large is cut and got.body == b"x" * min(size, cap)


def test_the_size_cap_reads_no_more_than_one_byte_past_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[int] = []

    class Endless:
        status = 200

        def read(self, n: int) -> bytes:
            asked.append(n)
            return b"x" * n

        def __enter__(self) -> Endless:
            return self

        def __exit__(self, *a: object) -> None:
            return None

    class Opens:
        def open(self, *a: object, **k: object) -> Endless:
            return Endless()

    got = httpsget.fetch(
        f"https://{CDN}/a.png",
        hosts=HOSTS,
        max_bytes=6 * 1024 * 1024,
        opener=cast(Any, Opens()),
    )
    assert asked == [6 * 1024 * 1024 + 1]
    assert got.too_large and len(got.body) == 6 * 1024 * 1024


def test_a_negative_cap_is_refused() -> None:
    with pytest.raises(ValueError):
        httpsget.fetch(f"https://{CDN}/a.png", hosts=HOSTS, max_bytes=-1)


# ─── errors ──────────────────────────────────────────────────────────────────


def test_an_http_error_becomes_its_status(serve: Callable[[dict[str, Answer]], Server]) -> None:
    serve({f"https://{API}/a": (401, {}, b"secret detail")})
    assert httpsget.fetch(f"https://{API}/a", hosts=HOSTS, max_bytes=100) == httpsget.Reply(
        401, b""
    )


@pytest.mark.parametrize(
    ("reason", "words"),
    [
        (TimeoutError("timed out"), "timed out"),
        (ssl.SSLError("bad cert"), "certificate"),
        (OSError("no route"), "could not be found or reached"),
    ],
    ids=["timeout", "certificate", "unreachable"],
)
def test_an_unreachable_host_is_said_in_words(
    reason: Exception, words: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(self: object, req: object) -> None:
        raise urllib.error.URLError(reason)

    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", down)
    with pytest.raises(httpsget.HttpsUnavailableError, match=words) as caught:
        httpsget.fetch(f"https://{API}/a", hosts=HOSTS, max_bytes=100, private=_key())
    assert caught.value.host == API and KEY not in str(caught.value)


def test_a_bad_status_line_is_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    """http.client's errors are not OSErrors; a garbled reply is still said
    in words, not raised raw (constructed)."""

    def garbled(self: object, req: object) -> None:
        raise http.client.BadStatusLine("HTTP/9 nonsense")

    monkeypatch.setattr(urllib.request.HTTPSHandler, "https_open", garbled)
    with pytest.raises(httpsget.HttpsUnavailableError) as caught:
        httpsget.fetch(f"https://{API}/a", hosts=HOSTS, max_bytes=100, private=_key())
    assert caught.value.host == API and KEY not in str(caught.value)


def test_a_tab_in_the_host_is_unavailable_and_opens_nothing(
    no_network: list[object],
) -> None:
    """urlsplit drops the tab, so the host passes the allowlist, but
    http.client refuses the raw host with InvalidURL before any socket is
    opened; that comes back as HttpsUnavailableError (constructed)."""
    with pytest.raises(httpsget.HttpsUnavailableError):
        httpsget.fetch("https://api.exa\tmple.com/x", hosts={"api.example.com"}, max_bytes=100)
    assert no_network == []


def test_the_module_names_no_host_and_writes_nothing() -> None:
    import re
    from pathlib import Path

    source = Path(httpsget.__file__).read_text(encoding="utf-8")
    assert not re.search(r'"[a-z0-9.-]+\.(?:net|com|cn|org)"', source)
    for word in ("write_", "unlink", "makedirs", "mkdir"):
        assert word not in source, word
