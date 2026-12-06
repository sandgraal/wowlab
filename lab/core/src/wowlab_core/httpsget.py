"""One https fetcher for wowlab's outside requests (M23-03, ADR-0041 (3), ADR-0040 (2)).

`bnet` (Blizzard's API) and the art client (SteamGridDB) both fetch through
this module, so the rules for an outside request live in one place:

- stdlib `urllib` only, with an opener that has an https handler and no
  other: no plain http, no file, no ftp, no data URL, and no proxy taken
  from the environment. Certificates and host names are checked
  (`ssl.create_default_context()`).
- Each call names the hosts it may reach. An address outside them, on
  another scheme, with a port or with a user name or password is refused
  before anything is sent.
- A redirect is followed only to https on the same host and port, with no
  user name or password; any other is refused, and nothing is fetched from
  it. A call made with `follow_redirects=False` (the art client's, M22-32)
  refuses every redirect (`NoRedirect`), so one call is one request. A call
  that names `redirect_hosts` (the addon sources', M25-24, ADR-0043 (2))
  follows a redirect to https on one of those hosts instead, with no port,
  user name or password, at most `MAX_LISTED_REDIRECTS` times, and drops
  any `Authorization` header on every redirect it follows
  (`ListedHostRedirect`).
- Each call names how many bytes it reads. A body over the cap is cut at
  the cap and flagged `too_large`.
- A call may name a total time (`deadline_s`) as well as the per-read
  `timeout`. The exchange (connecting, the status line and headers, the
  body, chunk-size lines included) then runs on a worker thread, and the
  call returns `HttpsUnavailableError` when the time is up, whatever the
  server is still trickling. On the connection this module opened (no
  `opener` given) the socket is shut down at that moment, so the worker
  ends at once; a caller's own `opener` keeps its connection until that
  connection's own `timeout` or the server ends it, and nothing it reads
  after the deadline is used.
- A call may carry one private header (an API key), bound to one named
  host. It is sent only when the request goes to that host, and it is
  dropped on any redirect, a same-host one included: it is added as an
  unredirected header, which urllib never copies onto the next request,
  and the redirect handler strips the name again from what it copies.
  `PrivateHeader` hides the value from `repr` and cannot be pickled or
  copied.

Nothing here reads or writes a file; the module names no host of its own.
"""

from __future__ import annotations

import contextlib
import http.client
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from http.client import HTTPMessage
from typing import Any, override

from wowlab_core.errors import WowlabError

__all__ = [
    "DEFAULT_TIMEOUT_S",
    "MAX_LISTED_REDIRECTS",
    "HttpsGetError",
    "HttpsRefusedError",
    "HttpsUnavailableError",
    "ListedHostRedirect",
    "NoRedirect",
    "PrivateHeader",
    "Reply",
    "SameHostRedirect",
    "check_url",
    "fetch",
    "make_opener",
]

DEFAULT_TIMEOUT_S = 20.0
MAX_LISTED_REDIRECTS = 3  # a `ListedHostRedirect` chain follows no more
_PIECE = 64 * 1024  # the most one read takes when a deadline is set

# The clock a deadline is measured on; a test replaces it.
_monotonic = time.monotonic


class HttpsGetError(WowlabError):
    """A request this module refused or could not make."""


class HttpsRefusedError(HttpsGetError):
    """An address, redirect or header the rules do not allow; nothing was
    sent to it."""


class HttpsUnavailableError(HttpsGetError):
    """The host could not be reached. `kind` says why, in words."""

    def __init__(self, host: str, kind: str) -> None:
        super().__init__(f"could not reach {host}: {kind}")
        self.host = host
        self.kind = kind


@dataclass(frozen=True)
class Reply:
    """One answer: the HTTP status and up to the call's cap of its body
    (`too_large` when there was more)."""

    status: int
    body: bytes
    too_large: bool = False


class PrivateHeader:
    """A header (an API key or token) sent to `host` only and never on a
    redirect. A plain class: `repr` shows the host and name only, and it
    cannot be pickled or copied."""

    __slots__ = ("_value", "host", "name")

    def __init__(self, host: str, name: str, value: str) -> None:
        if not host or not name:
            raise ValueError("a private header names its host and its header")
        self.host = host.lower()
        self.name = name
        self._value = value

    @property
    def value(self) -> str:
        return self._value

    @override
    def __repr__(self) -> str:
        return f"PrivateHeader({self.name} for {self.host})"

    @override
    def __str__(self) -> str:
        return self.__repr__()

    @override
    def __reduce_ex__(self, protocol: Any) -> Any:
        raise TypeError("a private header is never pickled or copied")


class SameHostRedirect(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to https on the same host and port with no
    user name or password, and refuses any other. The headers named in
    `drop` (compared without case) are not copied onto the next request.

    A caller with its own error type overrides `refusal`."""

    def __init__(self, drop: Collection[str] = ()) -> None:
        super().__init__()
        self._drop = frozenset(name.lower() for name in drop)

    def refusal(self) -> Exception:
        return HttpsRefusedError(
            "the answer pointed to another address, which wowlab does not follow; "
            "nothing was fetched from it"
        )

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        joined = urllib.parse.urljoin(req.full_url, newurl)
        old = urllib.parse.urlsplit(req.full_url)
        new = urllib.parse.urlsplit(joined)
        if (
            new.scheme != "https"
            or new.hostname != old.hostname
            or new.port != old.port
            or new.username is not None
            or new.password is not None
        ):
            raise self.refusal()
        followed = super().redirect_request(req, fp, code, msg, headers, joined)
        if followed is not None and self._drop:
            for name in list(followed.headers):
                if name.lower() in self._drop:
                    del followed.headers[name]
            for name in list(followed.unredirected_hdrs):
                if name.lower() in self._drop:
                    del followed.unredirected_hdrs[name]
        return followed


class NoRedirect(SameHostRedirect):
    """Refuses every redirect, a same-host one included, so a call is one
    request and nothing is fetched from the address a 3xx names (M22-32).

    A 3xx urllib itself does not follow (no `Location`, or one naming a
    scheme other than http, https or ftp) is still the plain answer, its
    status with no body, as with `SameHostRedirect`."""

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        raise self.refusal()


class ListedHostRedirect(SameHostRedirect):
    """Follows a redirect only to https on one of `hosts` (compared without
    case), with no port, user name or password, and refuses any other
    (M25-24, ADR-0043 (2)): a download address that hands over to the
    source's file host is followed, one to a host the source does not list
    is not. The headers named in `drop`, and `Authorization` always, are not
    copied onto the next request. A chain longer than
    `MAX_LISTED_REDIRECTS` is refused, and so is a loop."""

    max_redirections = MAX_LISTED_REDIRECTS
    max_repeats = 1

    def __init__(self, hosts: Collection[str], drop: Collection[str] = ()) -> None:
        super().__init__(drop=(*drop, "Authorization"))
        self._hosts = frozenset(h.lower() for h in hosts)
        if not self._hosts:
            raise ValueError("a listed-host redirect names at least one host")

    @override
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        joined = urllib.parse.urljoin(req.full_url, newurl)
        try:
            new = urllib.parse.urlsplit(joined)
            port = new.port
        except ValueError:
            raise self.refusal() from None
        if (
            new.scheme != "https"
            or new.hostname is None
            or new.hostname not in self._hosts
            or port is not None
            or new.username is not None
            or new.password is not None
        ):
            raise self.refusal()
        followed = urllib.request.HTTPRedirectHandler.redirect_request(
            self, req, fp, code, msg, headers, joined
        )
        if followed is not None:
            for name in list(followed.headers):
                if name.lower() in self._drop:
                    del followed.headers[name]
            for name in list(followed.unredirected_hdrs):
                if name.lower() in self._drop:
                    del followed.unredirected_hdrs[name]
        return followed

    @override
    def http_error_302(
        self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: HTTPMessage
    ) -> Any:
        # urllib's own loop check counts against the handler's class
        # attributes; a chain past them is refused with this module's words,
        # never urllib's.
        try:
            return super().http_error_302(req, fp, code, msg, headers)
        except urllib.error.HTTPError as exc:
            if 300 <= exc.code < 400:
                with contextlib.suppress(OSError):
                    exc.close()
                raise self.refusal() from None
            raise

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


class _TrackingHTTPSHandler(urllib.request.HTTPSHandler):
    """The https handler, keeping each connection it makes in
    `connections`, so a deadline can shut its socket down."""

    def __init__(self, connections: list[http.client.HTTPConnection]) -> None:
        super().__init__(context=ssl.create_default_context())
        self._connections = connections

    @override
    def do_open(self, http_class: Any, req: Any, **http_conn_args: Any) -> Any:
        def made(host: str, **kw: Any) -> http.client.HTTPConnection:
            conn: http.client.HTTPConnection = http_class(host, **kw)
            self._connections.append(conn)
            return conn

        return super().do_open(made, req, **http_conn_args)


def make_opener(
    redirect: SameHostRedirect | None = None,
    *,
    connections: list[http.client.HTTPConnection] | None = None,
) -> urllib.request.OpenerDirector:
    """An opener that speaks https only (certificates checked), follows a
    redirect only to the same host (`redirect`, or a plain
    `SameHostRedirect`), and takes no proxy from the environment. With
    `connections`, each connection it makes is added there."""
    opener = urllib.request.OpenerDirector()
    https: urllib.request.HTTPSHandler = (
        urllib.request.HTTPSHandler(context=ssl.create_default_context())
        if connections is None
        else _TrackingHTTPSHandler(connections)
    )
    for handler in (
        https,
        redirect if redirect is not None else SameHostRedirect(),
        urllib.request.HTTPDefaultErrorHandler(),
        urllib.request.HTTPErrorProcessor(),
        urllib.request.UnknownHandler(),
    ):
        opener.add_handler(handler)
    return opener


def check_url(url: str, hosts: Collection[str]) -> str:
    """Refuse `url` unless it is https, on one of `hosts`, with no port and
    no user name or password. Returns its host, lower case."""
    allowed = {h.lower() for h in hosts}
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        raise HttpsRefusedError("that address could not be read; nothing was sent") from None
    if (
        parts.scheme != "https"
        or parts.hostname is None
        or parts.hostname not in allowed
        or port is not None
        or parts.username is not None
        or parts.password is not None
    ):
        raise HttpsRefusedError(
            "wowlab asks only the https addresses this request names; that is not one, "
            "and nothing was sent to it"
        )
    return parts.hostname


def _why(exc: BaseException) -> str:
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, ssl.SSLError):
        return "its certificate could not be checked"
    if isinstance(reason, TimeoutError):
        return "the connection timed out"
    return "the address could not be found or reached"


_TOO_LONG = "the answer took longer than wowlab waits"


def _read_by(
    answer: Any, limit: int, ends: float, host: str, gone: threading.Event | None = None
) -> bytes:
    """Up to `limit` bytes of `answer`, a piece at a time (`read1`: one
    read of the connection each, so a trickle is seen between pieces),
    refused once the clock passes `ends` or the caller has given up (`gone`)."""
    read = getattr(answer, "read1", None) or answer.read
    pieces: list[bytes] = []
    got = 0
    while got < limit:
        if _monotonic() > ends or (gone is not None and gone.is_set()):
            raise HttpsUnavailableError(host, _TOO_LONG)
        piece = read(min(_PIECE, limit - got))
        if not piece:
            break
        pieces.append(piece)
        got += len(piece)
    return b"".join(pieces)


def fetch(
    url: str,
    *,
    hosts: Collection[str],
    max_bytes: int,
    method: str = "GET",
    headers: Mapping[str, str] | None = None,
    private: PrivateHeader | None = None,
    body: bytes | None = None,
    timeout: float = DEFAULT_TIMEOUT_S,
    deadline_s: float | None = None,
    opener: urllib.request.OpenerDirector | None = None,
    follow_redirects: bool = True,
    redirect_hosts: Collection[str] | None = None,
) -> Reply:
    """Send one request to `url`, which must be on one of `hosts`, and read
    up to `max_bytes` of the answer.

    `headers` go with the request (and with a same-host redirect).
    `private` goes only when `url` is on its host, and never with a
    redirect. An HTTP error status is a `Reply` with an empty body. A
    refused address or redirect raises `HttpsRefusedError`; a host that
    cannot be reached, or an answer still coming `deadline_s` seconds after
    the call began, `HttpsUnavailableError`. With `follow_redirects`
    False every redirect is refused (`NoRedirect`), a same-host one
    included, so the call is exactly one request. With `redirect_hosts`, a
    redirect is followed to https on one of them instead of the same host
    only (`ListedHostRedirect`), and never carries `private` or any
    `Authorization` header. `opener` is for a caller
    that builds its own (with its own redirect rule); by default one is
    made for this call. An `opener` with `follow_redirects` False is a
    `ValueError`: the opener's own rule would decide, so the promise that
    no redirect is followed could not be kept."""
    if max_bytes < 0:
        raise ValueError("max_bytes is a count of bytes, zero or more")
    if deadline_s is not None and not deadline_s > 0:
        raise ValueError("deadline_s is a number of seconds, more than zero")
    if opener is not None and not follow_redirects:
        raise ValueError(
            "follow_redirects=False needs the opener fetch makes; a caller's opener "
            "keeps its own redirect rule"
        )
    if redirect_hosts is not None and (opener is not None or not follow_redirects):
        raise ValueError("redirect_hosts needs the opener fetch makes, and redirects followed")
    ends = None if deadline_s is None else _monotonic() + deadline_s
    host = check_url(url, hosts)
    plain = dict(headers or {})
    if private is not None and private.name.lower() in {k.lower() for k in plain}:
        raise ValueError("the private header is passed once, as `private`")
    req = urllib.request.Request(url, data=body, headers=plain, method=method)
    if private is not None and private.host == host:
        req.add_unredirected_header(private.name, private.value)
    connections: list[http.client.HTTPConnection] = []
    if opener is None:
        drop = () if private is None else (private.name,)
        handler: SameHostRedirect
        if redirect_hosts is not None:
            handler = ListedHostRedirect(redirect_hosts, drop=drop)
        elif follow_redirects:
            handler = SameHostRedirect(drop=drop)
        else:
            handler = NoRedirect(drop=drop)
        opener = make_opener(
            handler,
            connections=connections if deadline_s is not None else None,
        )
    if deadline_s is None or ends is None:
        return _exchange(opener, req, timeout, max_bytes, host, None, None)
    return _within(opener, req, timeout, max_bytes, host, ends, deadline_s, connections)


def _within(
    opener: urllib.request.OpenerDirector,
    req: urllib.request.Request,
    timeout: float,
    max_bytes: int,
    host: str,
    ends: float,
    deadline_s: float,
    connections: list[http.client.HTTPConnection],
) -> Reply:
    """`_exchange` on a worker thread, given `deadline_s` seconds: when it
    has not ended by then, the sockets of `connections` are shut down and
    the call says the answer took too long."""
    gone = threading.Event()
    done = threading.Event()
    outcome: list[Reply | BaseException] = []

    def work() -> None:
        try:
            outcome.append(_exchange(opener, req, timeout, max_bytes, host, ends, gone))
        except BaseException as exc:  # handed to the caller's thread
            outcome.append(exc)
        finally:
            done.set()

    threading.Thread(target=work, name="wowlab-httpsget", daemon=True).start()
    if not done.wait(deadline_s):
        gone.set()
        for conn in list(connections):
            sock = getattr(conn, "sock", None)
            if sock is not None:
                with contextlib.suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)
        raise HttpsUnavailableError(host, _TOO_LONG)
    (result,) = outcome
    if isinstance(result, BaseException):
        raise result
    return result


def _exchange(
    opener: urllib.request.OpenerDirector,
    req: urllib.request.Request,
    timeout: float,
    max_bytes: int,
    host: str,
    ends: float | None,
    gone: threading.Event | None,
) -> Reply:
    """Send `req` and read up to `max_bytes` of the answer (a piece at a
    time, within `ends`, when it is given)."""
    try:
        with opener.open(req, timeout=timeout) as answer:
            if ends is None:
                data = answer.read(max_bytes + 1)
            else:
                data = _read_by(answer, max_bytes + 1, ends, host, gone)
            return Reply(int(answer.status), data[:max_bytes], len(data) > max_bytes)
    except urllib.error.HTTPError as exc:
        with contextlib.suppress(OSError):
            exc.close()
        return Reply(int(exc.code), b"")
    except WowlabError:
        raise
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as exc:
        raise HttpsUnavailableError(host, _why(exc)) from None
