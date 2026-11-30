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
  it.
- Each call names how many bytes it reads. A body over the cap is cut at
  the cap and flagged `too_large`.
- A call may name a total time (`deadline_s`) as well as the per-read
  `timeout`: the body is then read a piece at a time, and a server still
  sending when the time is up is cut off (`HttpsUnavailableError`), so one
  that trickles bytes cannot hold the call open. The call ends at most one
  `timeout` after the deadline (a read already waiting is not interrupted).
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
import ssl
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
    "HttpsGetError",
    "HttpsRefusedError",
    "HttpsUnavailableError",
    "PrivateHeader",
    "Reply",
    "SameHostRedirect",
    "check_url",
    "fetch",
    "make_opener",
]

DEFAULT_TIMEOUT_S = 20.0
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


def make_opener(redirect: SameHostRedirect | None = None) -> urllib.request.OpenerDirector:
    """An opener that speaks https only (certificates checked), follows a
    redirect only to the same host (`redirect`, or a plain
    `SameHostRedirect`), and takes no proxy from the environment."""
    opener = urllib.request.OpenerDirector()
    for handler in (
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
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


def _read_by(answer: Any, limit: int, ends: float, host: str) -> bytes:
    """Up to `limit` bytes of `answer`, a piece at a time (`read1`: one
    read of the connection each, so a trickle is seen between pieces),
    refused once the clock passes `ends`."""
    read = getattr(answer, "read1", None) or answer.read
    pieces: list[bytes] = []
    got = 0
    while got < limit:
        if _monotonic() > ends:
            raise HttpsUnavailableError(host, "the answer took longer than wowlab waits")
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
) -> Reply:
    """Send one request to `url`, which must be on one of `hosts`, and read
    up to `max_bytes` of the answer.

    `headers` go with the request (and with a same-host redirect).
    `private` goes only when `url` is on its host, and never with a
    redirect. An HTTP error status is a `Reply` with an empty body. A
    refused address or redirect raises `HttpsRefusedError`; a host that
    cannot be reached, or an answer still coming `deadline_s` seconds after
    the call began, `HttpsUnavailableError`. `opener` is for a caller
    that builds its own (with its own redirect refusal); by default one is
    made for this call."""
    if max_bytes < 0:
        raise ValueError("max_bytes is a count of bytes, zero or more")
    if deadline_s is not None and not deadline_s > 0:
        raise ValueError("deadline_s is a number of seconds, more than zero")
    ends = None if deadline_s is None else _monotonic() + deadline_s
    host = check_url(url, hosts)
    plain = dict(headers or {})
    if private is not None and private.name.lower() in {k.lower() for k in plain}:
        raise ValueError("the private header is passed once, as `private`")
    req = urllib.request.Request(url, data=body, headers=plain, method=method)
    if private is not None and private.host == host:
        req.add_unredirected_header(private.name, private.value)
    if opener is None:
        opener = make_opener(SameHostRedirect(drop=() if private is None else (private.name,)))
    try:
        with opener.open(req, timeout=timeout) as answer:
            if ends is None:
                data = answer.read(max_bytes + 1)
            else:
                data = _read_by(answer, max_bytes + 1, ends, host)
            return Reply(int(answer.status), data[:max_bytes], len(data) > max_bytes)
    except urllib.error.HTTPError as exc:
        with contextlib.suppress(OSError):
            exc.close()
        return Reply(int(exc.code), b"")
    except WowlabError:
        raise
    except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as exc:
        raise HttpsUnavailableError(host, _why(exc)) from None
