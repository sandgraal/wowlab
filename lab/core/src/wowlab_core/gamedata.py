"""gamedata: DB2 tables by build, from wago.tools, cached and never overwritten.

Spec: docs/LAB_PLAN.md §6.6. Decision: ADR-0022. Source notes and the URL
shapes the recordings show: docs/DATA_SOURCES.md.

The rules this module exists to hold:

- **L5.** The cache key is ``(table, full build string)``. A file that exists
  under its final name is never replaced, by another build, by a second fetch
  of the same key, or by a process that lost a race. Nothing prunes.
- **L1.** The cache lives under the user data directory. A cache directory
  that is, or resolves through a symlink to, somewhere inside an install is
  refused, at construction and again before every directory creation and
  write.
- **ADR-0012.** This is the library's client of game tables, and no test
  exercises it live; tests inject a transport that replays recordings. (The
  one other network client is `bnet`, Blizzard's profile API, asked only on a
  command or a click with the player's own API client, ADR-0040 (2).)

The client's hotfix cache (`hotfix`, M22-23) is laid over cached tables by
`overlay_hotfixes` and `flavor_hotfixes` only when its build is the
tables' build; the cached files themselves are never changed (L5).

Downloads stream into a temp name in the cache directory and are published
under the final name only when complete, so an interrupted download never
leaves a partial file there. Publishing is a hard link, which fails
atomically when the name is taken. There is deliberately no POSIX fallback:
without hard links the only portable primitive left is ``rename``, which
replaces its target, and no lock file protects against a writer that does
not take the lock. On POSIX a cache on such a filesystem is refused with
``CacheLocationError`` rather than risk L5, and it is refused before any
request: hard-link support is probed with a throwaway file when the table's
directory is prepared. On Windows no location is refused for this: ``rename``
there raises ``FileExistsError`` instead of replacing, so when the link fails
for any reason the table is published by rename, or left alone if the name
was taken meanwhile.

Bodies are bounded: decoded bytes are counted while streaming (gzip is
inflated here, in bounded steps, not by the HTTP library), a declared
``Content-Length`` over the cap is refused up front, a gzip body with anything
after its first member is refused (the recording shows single-member bodies;
caching the first member alone would be a truncated table for good), and
each download has one wall-clock deadline across all its attempts. A
response that fails any check is never cached.

Known limits, accepted:

- The sidecar is written only by the process that published the table, right
  after publishing, so it always describes the bytes on disk. A crash between
  the two leaves a valid table with no sidecar, permanently: a later hit does
  not invent a fetch record it does not have. ``sidecar()`` returns ``None``.
- Temp files (``.<name>.<hex>.part``) left by a killed process are never
  swept; nothing in this cache is pruned implicitly (ADR-0022). They never
  carry a final name and are never read.
"""

from __future__ import annotations

import contextlib
import csv
import errno
import hashlib
import http.cookiejar
import json
import os
import re
import threading
import time
import uuid
import zlib
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import BinaryIO, NamedTuple, Protocol

import httpx
import platformdirs
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

from wowlab_core import __version__, hotfix
from wowlab_core.errors import WowlabError
from wowlab_core.snapshot import make_private_dirs

__all__ = [
    "ART_TABLES",
    "DOWNLOAD_DEADLINE_SECONDS",
    "MAX_BUILDS_BYTES",
    "MAX_TABLE_BYTES",
    "NAME_TABLES",
    "TALENT_TABLES",
    "Build",
    "BuildNotPublished",
    "CacheLocationError",
    "GameData",
    "GameDataError",
    "HasVersion",
    "HotfixOverlay",
    "MalformedTable",
    "Sidecar",
    "Source",
    "SourceUnavailable",
    "TableNotPublished",
    "UnexpectedResponse",
    "WagoSource",
    "builds",
    "cached_rows",
    "cached_table_path",
    "default_cache_dir",
    "flavor_hotfixes",
    "missing_tables",
    "overlay_hotfixes",
    "resolve_build",
    "rows",
    "table",
]

REPO_URL = "https://github.com/sandgraal/wowlab"
USER_AGENT = f"wowlab/{__version__} (+{REPO_URL}; local personal tool; cached by build)"
WAGO_BASE_URL = "https://wago.tools"

# Decoded-body caps. The recorded listing is about 0.5 MiB; the largest tables
# the community exports are in the low hundreds of MiB.
MAX_BUILDS_BYTES = 16 * 1024 * 1024
MAX_TABLE_BYTES = 1024 * 1024 * 1024
# One download, all attempts and backoff included. Requests are serialised, so
# this is also the longest one slow peer can hold the others up.
DOWNLOAD_DEADLINE_SECONDS = 1800.0

_TABLE_NAME = re.compile(r"[A-Za-z0-9_]+")
_BUILD_STRING = re.compile(r"[0-9]+(\.[0-9]+){3}")
# Content-Disposition, read by a strict reading of RFC 6266 (no whitespace
# around `=`): a disposition type, then `; name=value` pairs whose value is a
# token or a quoted string. wago sent the
# filename quoted (recorded 2026-09-21) and since 2026-11-29 sends it as a bare
# token (`attachment; filename=<Table>.<build>.csv`); both are accepted. The
# whole header is tokenised, so a `filename=` inside another parameter's quoted
# value is never read as the filename, `filename*=` is a different parameter,
# and a header that does not parse, or names `filename` twice, has no filename.
_DISPOSITION_TOKEN = r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+"
_DISPOSITION_QUOTED = r'"(?:[^"\\]|\\.)*"'
_DISPOSITION_TYPE = re.compile(rf"[ \t]*{_DISPOSITION_TOKEN}[ \t]*")
_DISPOSITION_PARAM = re.compile(
    rf"[ \t]*;[ \t]*({_DISPOSITION_TOKEN})=({_DISPOSITION_TOKEN}|{_DISPOSITION_QUOTED})[ \t]*"
)
_DISPOSITION_END = re.compile(r"[ \t]*;?[ \t]*")
_QUOTED_PAIR = re.compile(r"\\(.)")
_INSTALL_MARKER = ".build.info"  # what makes a directory an install (LAB_PLAN §6.1)
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
_ASCII_DIGITS = re.compile(r"[0-9]+")
_ROW_ID = re.compile(r"-?[0-9]{1,10}")
# Publishing differs by platform (see _publish_without_overwrite). A module
# constant rather than os.name at each use, so both branches can be graded on
# one machine: pathlib itself reads os.name, so tests cannot patch that.
_WINDOWS = os.name == "nt"
# POSIX only: what a filesystem says when it has no hard links. Anything else
# (EACCES, ENOSPC, EMLINK, ...) is a different problem and is raised as itself.
_NO_HARD_LINKS = frozenset({errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS})
_CHUNK = 1 << 16


# ─── errors ──────────────────────────────────────────────────────────────────


class GameDataError(WowlabError):
    """Base class for everything this module raises on purpose."""


class BuildNotPublished(GameDataError):  # noqa: N818 - name fixed by docs/LAB_PLAN.md §6.6
    """There is no published build to use: the source does not list the
    version, or the flavor has no version to look up."""

    def __init__(self, version: str | None, product: str | None = None) -> None:
        self.version = version
        self.product = product
        where = f" (product {product!r})" if product else ""
        if version is None:
            # True whichever way the version is unknown (M16-121).
            message = (
                f"the version of the flavor{where} is unknown, so there is no build to look up"
            )
        else:
            message = f"build {version!r}{where} is not published by the game data source"
        super().__init__(message)


class TableNotPublished(GameDataError):  # noqa: N818
    """The source has the build but not this table for it.

    ``reason``, when the source gives one, is the source's own text about
    why (built from what it asked and the status it got, never from a
    response body) and is appended to the message."""

    def __init__(self, table: str, build: str, *, reason: str | None = None) -> None:
        self.table = table
        self.build = build
        self.reason = reason
        message = f"table {table!r} is not published for build {build!r}"
        super().__init__(f"{message}: {reason}" if reason else message)


class SourceUnavailable(GameDataError):  # noqa: N818
    """Retries were exhausted on 429, 5xx or transport failures."""

    def __init__(self, url: str, attempts: int, last: str) -> None:
        self.url = url
        self.attempts = attempts
        super().__init__(f"{url}: gave up after {attempts} attempts (last: {last})")


class UnexpectedResponse(GameDataError):  # noqa: N818
    """A response that must not be cached: wrong status, type, name, build,
    size, or one that took too long."""

    def __init__(self, url: str, detail: str) -> None:
        self.url = url
        super().__init__(f"{url}: {detail}")


class MalformedTable(GameDataError):  # noqa: N818
    """A cached CSV that cannot be read as ``dict[str, str]`` rows without
    losing something (L4)."""


class CacheLocationError(GameDataError):
    """The cache directory is somewhere it must never be (L1), or on a
    filesystem where a table cannot be published without risking L5."""


# ─── models ──────────────────────────────────────────────────────────────────


class Build(BaseModel):
    """One entry of the builds listing. Unknown fields are kept (L4)."""

    model_config = ConfigDict(frozen=True, extra="allow")

    product: str
    version: str  # full build string, e.g. "12.1.5.65432"
    # Kept as text: the listing gives "YYYY-MM-DD HH:MM:SS" with no zone.
    created_at: str | None = None
    build_config: str | None = None
    product_config: str | None = None
    cdn_config: str | None = None
    is_bgdl: bool = False


class Sidecar(BaseModel):
    """What was fetched, from where, when. Written beside each cached file."""

    model_config = ConfigDict(frozen=True)

    url: str
    fetched_at: datetime  # UTC
    size: int  # bytes on disk
    sha256: str
    table: str | None = None
    build: str | None = None
    source: str | None = None


_BUILDS_LISTING = TypeAdapter(dict[str, list[Build]])


class HasVersion(Protocol):
    """The part of ``install.Flavor`` that ``resolve_build`` reads."""

    @property
    def product(self) -> str: ...
    @property
    def version(self) -> str | None: ...


class Source(Protocol):
    """Where tables come from. wago.tools today; a local CASC reader later."""

    @property
    def name(self) -> str: ...

    def fetch_builds(self, dest: BinaryIO) -> str:
        """Write the builds listing (JSON: product -> list of builds) to
        ``dest`` and return where it came from (a URL)."""
        ...

    def fetch_table(self, table: str, build: str, dest: BinaryIO) -> str:
        """Write the table's CSV for exactly ``build`` to ``dest`` and return
        where it came from. Raise ``TableNotPublished`` if there is none."""
        ...


# ─── wago.tools ──────────────────────────────────────────────────────────────


class _NotFoundError(Exception):
    """A status that means "not there" at the endpoint asked (``_Expected.absent``)."""

    def __init__(self, url: str, status: int) -> None:
        super().__init__(f"{url}: HTTP {status}")
        self.url = url
        self.status = status


class _RetryableError(Exception):
    pass


# What "not there" looks like at each endpoint, as recorded (docs/DATA_SOURCES.md):
# a version that was never published is a 404 (2026-09-21); a table that a
# listed build lacks is a 400 (2026-09-29, M12-02). Neither is retried, and the
# body of either is never read.
_ABSENT_BUILDS = frozenset({404})
_ABSENT_TABLE = frozenset({404, 400})


class _Expected(NamedTuple):
    content_type: str
    filename: str | None  # exact Content-Disposition filename, for tables
    max_bytes: int
    absent: frozenset[int]  # statuses raised as _NotFoundError


def _no_cookies() -> http.cookiejar.CookieJar:
    """A jar that accepts nothing: the client is identified by its
    ``User-Agent`` and by nothing else (ADR-0022)."""
    return http.cookiejar.CookieJar(http.cookiejar.DefaultCookiePolicy(allowed_domains=[]))


class WagoSource:
    """Polite HTTP client for wago.tools.

    One connection, a descriptive ``User-Agent``, no cookies, no redirects,
    no parallel fetches (a lock serialises requests), exponential backoff on
    429, 5xx and transport errors, ``Retry-After`` (seconds or HTTP-date)
    honoured up to ``backoff_cap``.

    URL shapes come from the recordings under ``tests/fixtures/wago/``:
    ``/api/builds`` and ``/db2/<Table>/csv?build=<full build string>``. The
    table endpoint answers 404 for a build it never published and 400 for a
    table a listed build lacks; both are ``TableNotPublished`` here, never
    retried, and their bodies (cookies included) are neither read nor kept.

    A table response is checked against its
    ``Content-Disposition: attachment; filename=<Table>.<build>.csv``, the
    filename a bare token (as wago sends it since 2026-11-29) or a quoted
    string (as recorded on 2026-09-21): a filename naming another table or
    build is always refused, and so is a response without the header, because
    every recorded 200 carries it.
    ``require_content_disposition=False`` accepts a missing header (never a
    wrong one); nothing in the library uses it.
    """

    name = "wago.tools"

    def __init__(
        self,
        *,
        base_url: str = WAGO_BASE_URL,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        monotonic: Callable[[], float] = time.monotonic,
        max_attempts: int = 5,
        backoff_base: float = 2.0,
        backoff_cap: float = 120.0,
        timeout: float = 60.0,
        download_deadline: float = DOWNLOAD_DEADLINE_SECONDS,
        max_builds_bytes: int = MAX_BUILDS_BYTES,
        max_table_bytes: int = MAX_TABLE_BYTES,
        require_content_disposition: bool = True,
    ) -> None:
        if max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        parsed = httpx.URL(base_url)
        if parsed.scheme != "https" and not (
            parsed.scheme == "http" and parsed.host in _LOOPBACK_HOSTS
        ):
            raise ValueError(f"base_url must be https (http only for loopback): {base_url!r}")
        self._base_url = base_url.rstrip("/")
        self._sleep = sleep
        self._now = now
        self._monotonic = monotonic
        self._max_attempts = max_attempts
        self._backoff_base = backoff_base
        self._backoff_cap = backoff_cap
        self._download_deadline = download_deadline
        self._max_builds_bytes = max_builds_bytes
        self._max_table_bytes = max_table_bytes
        self._require_disposition = require_content_disposition
        self._lock = threading.Lock()
        self._client = httpx.Client(
            # gzip only: the body is inflated here, in bounded steps.
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"},
            cookies=_no_cookies(),
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    @contextlib.contextmanager
    def single_attempt(self, *, connect: float, deadline: float) -> Iterator[None]:
        """Within the block, every download makes one attempt, with no
        backoff: `connect` seconds to connect and to wait for each read, and
        `deadline` seconds for the whole download. For what is optional (the
        item icon tables, M22-10), so an offline run fails at once instead
        of sitting through the retry schedule. The usual limits come back on
        leaving the block. Requests are serialised, and the block changes
        this source for every caller: use it from one thread."""
        saved = (self._max_attempts, self._download_deadline, self._client.timeout)
        self._max_attempts = 1
        self._download_deadline = deadline
        self._client.timeout = httpx.Timeout(connect)
        try:
            yield
        finally:
            self._max_attempts, self._download_deadline, self._client.timeout = saved

    def __enter__(self) -> WagoSource:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def fetch_builds(self, dest: BinaryIO) -> str:
        url = f"{self._base_url}/api/builds"
        expected = _Expected("application/json", None, self._max_builds_bytes, _ABSENT_BUILDS)
        try:
            return self._download(url, {}, dest, expected)
        except _NotFoundError as exc:
            raise UnexpectedResponse(url, "404 for the builds listing") from exc

    def fetch_table(self, table: str, build: str, dest: BinaryIO) -> str:
        """A 404 or a 400 is ``TableNotPublished``; ``GameData.table`` turns
        either into ``BuildNotPublished`` when the listing lacks the build.

        wago answers 400 (``application/json``, no ``Content-Disposition``)
        for a table a listed build does not have (2026-09-29, M12-02). The
        status alone decides: the body is not read, so an HTML or empty 400
        is the same answer, and nothing from it reaches the message."""
        _check_key(table, build)
        url = f"{self._base_url}/db2/{table}/csv"
        expected = _Expected(
            "text/csv", f"{table}.{build}.csv", self._max_table_bytes, _ABSENT_TABLE
        )
        try:
            return self._download(url, {"build": build}, dest, expected)
        except _NotFoundError as exc:
            if exc.status == 404:
                raise TableNotPublished(table, build) from exc
            reason = (
                f"{self.name} answered HTTP {exc.status} for {exc.url}; "
                "the table may not exist in this game version"
            )
            raise TableNotPublished(table, build, reason=reason) from exc

    def _download(
        self, url: str, params: dict[str, str], dest: BinaryIO, expected: _Expected
    ) -> str:
        with self._lock:
            last = "no attempt made"
            full_url = str(httpx.URL(url, params=params))
            # One deadline for the whole download, attempts and backoff included.
            deadline = self._monotonic() + self._download_deadline
            attempts = 0
            for attempt in range(self._max_attempts):
                retry_after: float | None = None
                dest.seek(0)
                dest.truncate()
                self._client.cookies.clear()
                if self._monotonic() > deadline:
                    last = f"{last}; passed the {self._download_deadline:.0f} s deadline"
                    break
                attempts += 1
                try:
                    with self._client.stream("GET", url, params=params) as response:
                        full_url = str(response.request.url)
                        status = response.status_code
                        if status in expected.absent:
                            # Raised before the body is read; never retried.
                            raise _NotFoundError(full_url, status)
                        if status == 429 or status >= 500:
                            last = f"HTTP {status}"
                            retry_after = _retry_after(
                                response.headers.get("retry-after"), self._now()
                            )
                        elif status != 200:
                            raise UnexpectedResponse(full_url, f"HTTP {status}")
                        else:
                            self._check_headers(full_url, response.headers, expected)
                            self._copy_body(full_url, response, dest, expected, deadline)
                            return full_url
                except (httpx.TransportError, httpx.DecodingError, _RetryableError) as exc:
                    last = f"{type(exc).__name__}: {exc}"
                except BaseException:
                    dest.seek(0)
                    dest.truncate()
                    raise
                if attempt + 1 < self._max_attempts:
                    delay = min(self._backoff_cap, self._backoff_base * 2**attempt)
                    if retry_after is not None:
                        delay = min(self._backoff_cap, max(delay, retry_after))
                    if self._monotonic() + delay > deadline:
                        last = (
                            f"{last}; no time left in the {self._download_deadline:.0f} s deadline"
                        )
                        break
                    self._sleep(delay)
            dest.seek(0)
            dest.truncate()
            raise SourceUnavailable(full_url, attempts, last)

    def _check_headers(self, url: str, headers: httpx.Headers, expected: _Expected) -> None:
        """Refuse a 200 that is not what was asked for; it would be cached
        forever (L5)."""
        got = headers.get("content-type", "")
        if not got.lower().startswith(expected.content_type):
            raise UnexpectedResponse(url, f"expected {expected.content_type}, got {got!r}")
        declared = headers.get("content-length")
        if (
            declared is not None
            and _ASCII_DIGITS.fullmatch(declared.strip())  # str.isdigit() accepts "²"
            and int(declared) > expected.max_bytes
        ):
            raise UnexpectedResponse(
                url, f"Content-Length {declared} is over the {expected.max_bytes}-byte cap"
            )
        if expected.filename is None:
            return
        disposition = headers.get("content-disposition")
        if disposition is None:
            if self._require_disposition:
                raise UnexpectedResponse(
                    url, f"no Content-Disposition to confirm {expected.filename!r}"
                )
            return
        if _disposition_filename(disposition) != expected.filename:
            raise UnexpectedResponse(
                url, f"asked for {expected.filename!r}, got Content-Disposition {disposition!r}"
            )

    def _copy_body(
        self,
        url: str,
        response: httpx.Response,
        dest: BinaryIO,
        expected: _Expected,
        deadline: float,
    ) -> None:
        encoding = response.headers.get("content-encoding", "identity").strip().lower()
        chunks: Iterator[bytes]
        if response.is_stream_consumed:
            # Only a transport that hands over a pre-read response (a mock) gets
            # here; httpx has already decoded that body. A network response is
            # always an unread stream and takes the raw, bounded path below.
            chunks, encoding = response.iter_bytes(_CHUNK), "identity"
        else:
            # As the network delivers, so the deadline is looked at on every read.
            chunks = response.iter_raw()
        if encoding in ("", "identity"):
            inflater = None
        elif encoding == "gzip":
            inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
        else:
            raise UnexpectedResponse(url, f"unrequested Content-Encoding {encoding!r}")

        written = 0
        ended = False  # the gzip member is complete

        def emit(piece: bytes) -> None:
            nonlocal written
            written += len(piece)
            if written > expected.max_bytes:
                raise UnexpectedResponse(
                    url, f"body is over the {expected.max_bytes}-byte cap; not caching it"
                )
            dest.write(piece)

        for raw in chunks:
            if self._monotonic() > deadline:
                raise UnexpectedResponse(
                    url, f"download passed its {self._download_deadline:.0f} s deadline"
                )
            if inflater is None:
                emit(raw)
                continue
            if ended:
                raise UnexpectedResponse(url, "data after the end of the gzip body")
            data = raw
            while True:
                try:
                    piece = inflater.decompress(data, _CHUNK)
                except zlib.error as exc:
                    raise _RetryableError(f"corrupt gzip body: {exc}") from exc
                emit(piece)
                if inflater.eof:
                    ended = True
                    # A second member or junk. Inflating only the first member
                    # would cache a truncated table for good (L5); refuse.
                    if inflater.unused_data:
                        raise UnexpectedResponse(url, "data after the end of the gzip body")
                    break
                data = inflater.unconsumed_tail
                if not data and len(piece) < _CHUNK:
                    break
        if inflater is not None and not ended:
            raise _RetryableError("gzip body ended early")


def _retry_after(value: str | None, now: datetime) -> float | None:
    """``Retry-After`` as seconds from now: the delta form or the HTTP-date form."""
    if value is None:
        return None
    text = value.strip()
    try:
        seconds = float(text)
    except ValueError:
        try:
            when = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        seconds = (when - now).total_seconds()
        return max(seconds, 0.0)
    return seconds if seconds >= 0 else None


def _disposition_filename(value: str) -> str | None:
    """The one ``filename`` parameter of a Content-Disposition value, unquoted,
    or None when the value does not parse or names ``filename`` none or twice."""
    head = _DISPOSITION_TYPE.match(value)
    if head is None:
        return None
    pos = head.end()
    found: list[str] = []
    while (param := _DISPOSITION_PARAM.match(value, pos)) is not None:
        name, raw = param.group(1), param.group(2)
        if name.lower() == "filename":
            found.append(_QUOTED_PAIR.sub(r"\1", raw[1:-1]) if raw.startswith('"') else raw)
        pos = param.end()
    if _DISPOSITION_END.fullmatch(value, pos) is None or len(found) != 1:
        return None
    return found[0]


def _check_key(table: str, build: str) -> None:
    """Both parts become path segments and URL parts; keep them boring."""
    if not _TABLE_NAME.fullmatch(table):
        raise ValueError(f"not a table name: {table!r}")
    if not _BUILD_STRING.fullmatch(build):
        raise ValueError(f"not a full build string (a.b.c.d): {build!r}")


# ─── cache ───────────────────────────────────────────────────────────────────


def default_cache_dir() -> Path:
    """``<user data dir>/wowlab/gamedata`` (docs/SETUP.md)."""
    return platformdirs.user_data_path("wowlab") / "gamedata"


def _refuse_install(path: Path) -> None:
    """Raise if ``path``, with every symlink resolved, is inside an install."""
    resolved = path.resolve()
    for candidate in (resolved, *resolved.parents):
        if (candidate / _INSTALL_MARKER).exists():
            raise CacheLocationError(
                f"{path} is inside a game install ({candidate}); "
                "the game data cache never lives in an install"
            )


def _writable_dir(path: Path, *, publishes_tables: bool = False) -> None:
    """Create ``path`` for writing, refusing an install before the mkdir and
    again after it (a symlink anywhere along the way resolves differently
    once the directory exists). A directory tables are published into must
    also be able to publish one without replacing (``_refuse_no_hard_links``);
    finding that out here means a refused location costs the source nothing.
    """
    _refuse_install(path)
    make_private_dirs(path)  # 0700 under the user data directory (M16-78)
    _refuse_install(path)
    if publishes_tables:
        _refuse_no_hard_links(path)


def _no_hard_links_error(directory: Path, cause: OSError) -> CacheLocationError:
    return CacheLocationError(
        f"{directory}: this filesystem does not support hard links ({cause}), so a table "
        "cannot be published there without risking the replacement of a cached one. "
        "Choose a cache directory on a filesystem with hard links: pass "
        "GameData(cache_dir=...), or move the user data directory off this volume."
    )


def _refuse_no_hard_links(directory: Path) -> None:
    """Link a throwaway file inside ``directory``; refuse the location if the
    filesystem cannot. Windows is exempt on purpose, not by omission: no
    location is refused there for lacking hard links, because its ``rename``
    refuses an existing target and ``_publish_without_overwrite`` falls back
    to it, so there is nothing to find out before the request."""
    if _WINDOWS:
        return
    probe = directory / f".hardlink-probe.{uuid.uuid4().hex}.part"
    linked = probe.with_name(probe.name + ".link")
    try:
        probe.touch()
        try:
            linked.hardlink_to(probe)
        except OSError as exc:
            if exc.errno in _NO_HARD_LINKS:
                raise _no_hard_links_error(directory, exc) from exc
            raise
    finally:
        linked.unlink(missing_ok=True)
        probe.unlink(missing_ok=True)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class GameData:
    """Tables and builds, from a ``Source``, through the never-overwrite cache.

    The builds listing is cached for ``builds_ttl``. A lookup that misses
    against a cached listing refetches it only if the listing is older than
    ``builds_min_refresh``: a build published a few minutes ago is found, and
    repeated lookups of a build that is not published yet (the normal state
    on a beta, where the client patches before the source publishes) cost one
    listing download per interval, not one per call.
    """

    def __init__(
        self,
        source: Source | None = None,
        *,
        cache_dir: Path | None = None,
        builds_ttl: timedelta = timedelta(hours=1),
        builds_min_refresh: timedelta = timedelta(minutes=5),
        now: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._cache_dir = cache_dir if cache_dir is not None else default_cache_dir()
        _refuse_install(self._cache_dir)
        self._source: Source = source if source is not None else WagoSource()
        self._builds_ttl = builds_ttl
        self._builds_min_refresh = builds_min_refresh
        self._now = now

    @property
    def cache_dir(self) -> Path:
        return self._cache_dir

    @contextlib.contextmanager
    def single_attempt(self, *, connect: float = 5.0, deadline: float = 60.0) -> Iterator[None]:
        """Within the block, a download makes one attempt with no backoff
        (`WagoSource.single_attempt`); a source without that switch (a
        test's replay) is used as it is. For downloads a command can do
        without."""
        switch = getattr(self._source, "single_attempt", None)
        if switch is None:
            yield
            return
        with switch(connect=connect, deadline=deadline):
            yield

    # builds ---------------------------------------------------------------

    def builds(self, *, refresh: bool = False) -> dict[str, list[Build]]:
        """Products and their builds. Cached for ``builds_ttl``.

        Each product's list arrives sorted by version, descending (compared
        numerically per component, not as text), and a product code is reused
        across game versions, so neither position
        nor the highest version means "newest". Nothing here reads "latest"
        from the listing.
        """
        if not refresh:
            cached = self._cached_builds()
            if cached is not None:
                return cached[0]
        return self._fetch_builds()

    def resolve_build(self, flavor: HasVersion) -> Build:
        """The published build matching an installed flavor's version.

        Prefers the entry under the flavor's own product. The source's table
        endpoint is keyed by version string alone, so a version listed only
        under another product still selects the same export, and such an
        entry is accepted. From a cross-product match only ``.version``
        describes the installed flavor; ``product`` and the config hashes
        describe the other product's build and differ.
        """
        version = flavor.version
        if version is None:
            raise BuildNotPublished(None, flavor.product)
        product = flavor.product
        found = self._lookup(lambda listing: _find_build(listing, product, version))
        if found is None:
            raise BuildNotPublished(version, product)
        return found

    def _lookup[T](self, find: Callable[[dict[str, list[Build]]], T | None]) -> T | None:
        cached = self._cached_builds()
        if cached is not None:
            listing, fetched_at = cached
            found = find(listing)
            if found is not None or self._now() - fetched_at < self._builds_min_refresh:
                return found
        return find(self._fetch_builds())

    def _builds_paths(self) -> tuple[Path, Path]:
        path = self._cache_dir / "builds.json"
        return path, path.with_name("builds.json.meta.json")

    def _cached_builds(self) -> tuple[dict[str, list[Build]], datetime] | None:
        path, meta_path = self._builds_paths()
        try:
            meta = Sidecar.model_validate_json(meta_path.read_bytes())
            if path.stat().st_size > MAX_BUILDS_BYTES:
                return None
            raw = path.read_bytes()
        except (OSError, ValidationError):
            return None
        if meta.fetched_at.utcoffset() is None:
            # A hand-edited or restored meta file with a naive timestamp: its
            # age cannot be computed against an aware clock. A miss, not a crash.
            return None
        age = self._now() - meta.fetched_at
        if age < timedelta(0) or age >= self._builds_ttl:
            return None
        if hashlib.sha256(raw).hexdigest() != meta.sha256:
            return None
        try:
            return _BUILDS_LISTING.validate_json(raw), meta.fetched_at
        except ValidationError:
            return None

    def _fetch_builds(self) -> dict[str, list[Build]]:
        # The listing is not build-keyed data: it is replaced on refresh.
        path, meta_path = self._builds_paths()
        _writable_dir(path.parent)
        tmp = _temp_beside(path)
        try:
            with tmp.open("w+b") as handle:
                url = self._source.fetch_builds(handle)
                handle.flush()
                handle.seek(0)
                raw = handle.read(MAX_BUILDS_BYTES + 1)
            if len(raw) > MAX_BUILDS_BYTES:
                raise UnexpectedResponse(url, f"listing is over the {MAX_BUILDS_BYTES}-byte cap")
            try:
                listing = _BUILDS_LISTING.validate_json(raw)
            except ValidationError as exc:
                raise UnexpectedResponse(url, f"builds listing did not validate: {exc}") from exc
            meta = Sidecar(
                url=url,
                fetched_at=self._now(),
                size=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
                source=self._source.name,
            )
            _refuse_install(path.parent)
            tmp.replace(path)
            _write_json_replacing(meta_path, meta)
            return listing
        finally:
            tmp.unlink(missing_ok=True)

    # tables ---------------------------------------------------------------

    def table_path(self, name: str, build: str) -> Path:
        """Where ``(name, build)`` is or would be cached. No I/O."""
        return _table_path(self._cache_dir, name, build)

    def sidecar(self, name: str, build: str) -> Sidecar | None:
        """The fetch record beside a cached table, if there is one."""
        path = _sidecar_path(self.table_path(name, build))
        try:
            return Sidecar.model_validate_json(path.read_bytes())
        except (OSError, ValidationError):
            return None

    def table(self, name: str, build: str) -> Path:
        """Path to the cached CSV for ``name`` at exactly ``build``.

        A file already under that name is returned untouched, whatever it
        holds (L5). Otherwise the table is downloaded to a temp name beside
        it and published without overwriting.

        When the source has no such table, the builds listing decides what
        is missing: ``BuildNotPublished`` if it does not list ``build``,
        ``TableNotPublished`` (the source's error, as raised) if it does.
        Nothing is cached either way.
        """
        final = self.table_path(name, build)
        if final.exists():
            return final
        _writable_dir(final.parent, publishes_tables=True)
        tmp = _temp_beside(final)
        try:
            digest = hashlib.sha256()
            with tmp.open("w+b") as handle:
                try:
                    url = self._source.fetch_table(name, build, handle)
                except TableNotPublished:
                    if not self._lookup(lambda listing: _any_version(listing, build) or None):
                        raise BuildNotPublished(build) from None
                    raise
                handle.flush()
                handle.seek(0)
                size = 0
                while chunk := handle.read(_CHUNK):
                    digest.update(chunk)
                    size += len(chunk)
            if size == 0:
                raise UnexpectedResponse(url, "empty body; not caching it")
            if size > MAX_TABLE_BYTES:
                raise UnexpectedResponse(url, f"table is over the {MAX_TABLE_BYTES}-byte cap")
            fetched_at = self._now()
            _refuse_install(final.parent)
            if _publish_without_overwrite(tmp, final):
                meta = Sidecar(
                    url=url,
                    fetched_at=fetched_at,
                    size=size,
                    sha256=digest.hexdigest(),
                    table=name,
                    build=build,
                    source=self._source.name,
                )
                _write_json_once(_sidecar_path(final), meta)
            return final
        finally:
            tmp.unlink(missing_ok=True)

    def rows(self, name: str, build: str) -> Iterator[dict[str, str]]:
        """Rows of the table as ``dict[str, str]``. No type coercion."""
        path = self.table(name, build)
        return _iter_rows(path)


def _any_version(listing: dict[str, list[Build]], version: str) -> bool:
    return any(b.version == version for entries in listing.values() for b in entries)


def _find_build(listing: dict[str, list[Build]], product: str, version: str) -> Build | None:
    for entry in listing.get(product, []):
        if entry.version == version:
            return entry
    for entries in listing.values():
        for entry in entries:
            if entry.version == version:
                return entry
    return None


def _decoded_lines(path: Path, handle: BinaryIO) -> Iterator[str]:
    """Physical lines as text, line endings kept. Decoding here, not in the
    file object, is what gives bad UTF-8 a line and a byte offset."""
    offset = 0
    for number, line in enumerate(handle, start=1):
        try:
            yield line.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise MalformedTable(
                f"{path}: line {number}, byte offset {offset + exc.start}: not UTF-8 ({exc.reason})"
            ) from exc
        offset += len(line)


def _iter_rows(path: Path) -> Iterator[dict[str, str]]:
    with path.open("rb") as handle:
        reader = csv.reader(_decoded_lines(path, handle), strict=True)
        header: list[str] | None = None
        while True:
            try:
                record = next(reader)
            except StopIteration:
                return
            except csv.Error as exc:
                raise MalformedTable(f"{path}: line {reader.line_num}: {exc}") from exc
            if header is None:
                header = record
                repeated = sorted({name for name in header if header.count(name) > 1})
                if repeated:
                    raise MalformedTable(
                        f"{path}: line {reader.line_num}: column names repeat: {repeated}; "
                        "a dict row would drop a column"
                    )
                continue
            if len(record) != len(header):
                raise MalformedTable(
                    f"{path}: line {reader.line_num}: {len(record)} fields, "
                    f"header has {len(header)}"
                )
            yield dict(zip(header, record, strict=True))


def _table_path(cache_dir: Path, name: str, build: str) -> Path:
    _check_key(name, build)
    return cache_dir / "tables" / build / f"{name}.csv"


def cached_rows(
    name: str, build: str, *, cache_dir: Path | None = None
) -> Iterator[dict[str, str]] | None:
    """Rows of the table already cached for exactly ``build``, or None when
    none is. Never fetches, never writes, and needs no ``Source``: a reader
    that only names what the cache already holds (M16-31). Raises
    ``ValueError`` for a malformed key and ``MalformedTable`` (while
    iterating) as ``rows`` does."""
    path = _table_path(cache_dir if cache_dir is not None else default_cache_dir(), name, build)
    if not path.is_file():
        return None
    return _iter_rows(path)


NAME_TABLES: tuple[str, ...] = ("ChrRaces", "ChrClasses", "ChrSpecialization", "SkillLine")
"""The tables the names of races, classes, specs and professions are read
from (M18-02). Table names, not game data and nothing about a flavor (L6)."""

ART_TABLES: tuple[str, ...] = (
    "UiTextureAtlas",
    "UiTextureAtlasMember",
    "LoadingScreens",
    "FactionGroup",
)
"""The tables the install art reads (`artinstall`, M23-07) beyond the name
tables: which atlas holds a race's icon and where, a faction's loading
screen and crest (M23-06). `wowlab names fetch` downloads them with the
name tables. Table names, not game data and nothing about a flavor (L6)."""

TALENT_TABLES: tuple[str, ...] = ("TraitNode", "TraitNodeGroup", "TraitNodeGroupXTraitNode")
"""The tables that place each class talent in its tree, by row and column
(M21-07, `talentlink`): the node's position, and the groups the game's
talent frame splits a class's one trait tree into its three trees by. On
Forever the classic `Talent` and `TalentTab` tables are still in the
client but describe the classic layout, not the one the game draws
(docs/DATA_SOURCES.md, 2026-11-24). Table names only (L6)."""


def missing_tables(names: Iterable[str], build: str, *, cache_dir: Path | None = None) -> list[str]:
    """Which of ``names`` are not cached for exactly ``build``, in order: the
    ones ``GameData.table`` would download. Never fetches and never writes.
    Raises ``ValueError`` for a malformed key."""
    base = cache_dir if cache_dir is not None else default_cache_dir()
    return [name for name in names if not _table_path(base, name, build).exists()]


# ─── the hotfix cache over the cached tables (M22-23) ────────────────────────


def _build_number(build: str) -> int:
    """The last part of a full build string (``1.60.1.71037`` → 71037), the
    number a hotfix cache's header names."""
    if not _BUILD_STRING.fullmatch(build):
        raise ValueError(f"not a full build string: {build[:64]!r}")
    return int(build.rsplit(".", 1)[1])


class HotfixOverlay:
    """The rows of the client's hotfix cache laid over the cached tables of
    one build (M22-23; ADR-0022, ADR-0033 note of 2026-11-23).

    Built with `overlay_hotfixes`. Everything is decided when it is built:
    whether the cache may be laid over these tables at all (its build is
    the tables' build, each layout matches its table's columns, every row
    decodes), and, per table, which rows the cache adds, replaces and
    removes. `rows` then filters a table's rows; `report` says what was
    done, or why nothing was. Records apply in file order, a later record
    of a row winning (**[verify]**): the client appends to the file in time
    order, and on the owner's file at 71037 sorting by push id, as
    wowsims/forever and DBCD do, keeps an older copy of 15 `ItemSparse` rows
    over the server's later push (domain review of M22-23; DATA_SOURCES,
    2026-11-24). Status 1 with data adds or replaces the row; 2 and 3
    remove it and anything else is left alone, both **[verify]**. Every row
    taken from the cache carries `hotfix.SOURCE_KEY`."""

    def __init__(
        self,
        build: str,
        *,
        file: str | None,
        cache_build: int | None,
        refused: str | None,
        changes: dict[str, dict[int, dict[str, str] | None]],
        tables: list[hotfix.OverlayTable],
    ) -> None:
        self._changes = changes
        self._report = hotfix.OverlayReport(
            file=file,
            cache_build=cache_build,
            tables_build=build,
            applied=refused is None,
            refused=refused,
            tables=tables if refused is None else [],
        )

    def report(self) -> hotfix.OverlayReport:
        return self._report

    def rows(self, name: str, base: Iterable[dict[str, str]]) -> Iterator[dict[str, str]]:
        """`base`, the cached rows of `name`, with the cache's rows laid
        over: a replaced row in its place, a removed one left out, the
        added ones after the rest in ascending ID. Unchanged when the
        overlay was refused or the cache has nothing for `name`."""
        changes = self._changes.get(name) if self._report.applied else None
        if not changes:
            yield from base
            return
        seen: set[int] = set()
        for row in base:
            rid = _row_id(row)
            if rid is None or rid not in changes:
                yield row
                continue
            seen.add(rid)
            new = changes[rid]
            if new is not None:
                yield new
        for rid in sorted(changes):
            new = changes[rid]
            if rid not in seen and new is not None:
                yield new


def _row_id(row: dict[str, str]) -> int | None:
    text = row.get("ID")
    if text is None or not _ROW_ID.fullmatch(text):
        return None
    return int(text)


def _refused(build: str, file: str | None, cache_build: int | None, why: str) -> HotfixOverlay:
    return HotfixOverlay(
        build, file=file, cache_build=cache_build, refused=why, changes={}, tables=[]
    )


def _table_header(path: Path) -> list[str]:
    with path.open("rb") as handle:
        reader = csv.reader(_decoded_lines(path, handle), strict=True)
        try:
            return next(reader)
        except StopIteration:
            return []
        except csv.Error as exc:
            raise MalformedTable(f"{path}: line 1: {exc}") from exc


def overlay_hotfixes(
    cache: hotfix.HotfixCache | None,
    build: str,
    table_path: Callable[[str], Path | None],
    *,
    tables: Iterable[str] | None = None,
    file: str | None = None,
    refused: str | None = None,
) -> HotfixOverlay:
    """The overlay of `cache` (read from `file`, relative to the flavor
    folder) on the cached tables of `build`, for `tables` (default: every
    table the shipped layouts describe; a name they do not describe raises
    `ValueError`). `table_path` gives a table's cached CSV for `build`
    (fetching it first is the caller's choice), or None when it is not
    cached. Refused, with the reason in `report().refused`, when `refused`
    is given (the caller could not read the cache), when there is no cache,
    when the cache is of another build, when a table is not cached, when a
    layout does not match its table's columns, when a table has more than
    `hotfix.MAX_TABLE_ROWS` records, or when a row does not decode. Raises `ValueError` for a `build` that is not a full build
    string, and `MalformedTable` or `OSError` when a cached table cannot be
    read."""
    tables_build = _build_number(build)
    layouts = _layouts_of(tables)
    if refused is not None:
        return _refused(build, file, cache.build if cache else None, refused)
    if cache is None:
        return _refused(build, file, None, "this game folder has no hotfix cache")
    if cache.build != tables_build:
        return _refused(
            build,
            file,
            cache.build,
            f"the hotfix cache is of build {cache.build} and the game tables of {build}; wowlab "
            "lays a hotfix cache only over the game tables of its own build",
        )
    by_table: dict[str, list[hotfix.HotfixRecord]] = {}
    for record in cache.records:
        by_table.setdefault(record.table, []).append(record)
    changes: dict[str, dict[int, dict[str, str] | None]] = {}
    counts: list[hotfix.OverlayTable] = []
    for name, layout in layouts.items():
        path = table_path(name)
        if path is None:
            return _refused(
                build,
                file,
                cache.build,
                f"the game table {name} of {build} is not in wowlab's cache",
            )
        header = _table_header(path)
        if header != layout.columns:
            return _refused(
                build,
                file,
                cache.build,
                f"the columns of the game table {name} of {build} are not the ones wowlab "
                "decodes the hotfix cache's rows with",
            )
        records = by_table.get(name, [])  # file order: a later record wins [verify]
        if len(records) > hotfix.MAX_TABLE_ROWS:
            return _refused(
                build,
                file,
                cache.build,
                f"the hotfix cache holds {len(records)} {name} records, more than the "
                f"{hotfix.MAX_TABLE_ROWS} wowlab reads",
            )
        final: dict[int, dict[str, str] | None] = {}
        left_alone = 0
        for record in records:
            if record.status == hotfix.STATUS_ROW and record.data:
                try:
                    final[record.record_id] = hotfix.decode_row(layout, record)
                except hotfix.HotfixError as exc:
                    return _refused(build, file, cache.build, str(exc))
            elif record.status in hotfix.STATUS_REMOVED:
                final[record.record_id] = None
            else:
                left_alone += 1
        added = replaced = changed = removed = 0
        if final:
            present: set[int] = set()
            for row in _iter_rows(path):
                rid = _row_id(row)
                if rid is not None and rid in final:
                    present.add(rid)
                    new = final[rid]
                    if new is not None and any(new[k] != v for k, v in row.items()):
                        changed += 1
            for rid, new in final.items():
                if new is None:
                    removed += rid in present
                elif rid in present:
                    replaced += 1
                else:
                    added += 1
        changes[name] = final
        counts.append(
            hotfix.OverlayTable(
                table=name,
                records=len(records),
                added=added,
                replaced=replaced,
                changed=changed,
                removed=removed,
                left_alone=left_alone,
            )
        )
    return HotfixOverlay(
        build, file=file, cache_build=cache.build, refused=None, changes=changes, tables=counts
    )


def _layouts_of(tables: Iterable[str] | None) -> dict[str, hotfix.TableLayout]:
    known = hotfix.layouts()
    if tables is None:
        return dict(known)
    names = list(tables)
    unknown = [n for n in names if n not in known]
    if unknown:
        raise ValueError(f"no hotfix layout for {', '.join(unknown)}")
    return {n: known[n] for n in names}


def flavor_hotfixes(
    flavor_path: Path,
    install_root: Path,
    build: str,
    table_path: Callable[[str], Path | None],
    *,
    tables: Iterable[str] | None = None,
) -> HotfixOverlay:
    """`overlay_hotfixes` of the flavor folder's `Cache/ADB/<locale>/DBCache.bin`
    (the one of the game's `textLocale` when there is one, else the newest),
    read read-only from the install root (L1), for `tables` (default: every
    table with a shipped layout). A cache that cannot be read refuses the
    overlay with the reason, its paths written relative to the flavor
    folder."""
    names = list(_layouts_of(tables))
    found = hotfix.find_caches(flavor_path, hotfix.game_locale(flavor_path, install_root))
    if not found:
        return overlay_hotfixes(None, build, table_path, tables=names)
    path = found[0]
    rel = path.relative_to(flavor_path).as_posix()
    try:
        cache = hotfix.read(path, names, root=install_root)
    except hotfix.HotfixError as exc:
        why = str(exc)
    except OSError as exc:
        why = _relative_words(exc.strerror or str(exc), flavor_path, install_root)
    else:
        return overlay_hotfixes(cache, build, table_path, tables=names, file=rel)
    return overlay_hotfixes(
        None, build, table_path, tables=names, file=rel, refused=f"{rel} cannot be read: {why}"
    )


def _relative_words(text: str, flavor_path: Path, install_root: Path) -> str:
    """`text` with the flavor folder's and the install's absolute paths
    written relative to them, so no home folder reaches a note."""
    for base in (flavor_path, install_root):
        text = text.replace(str(base) + os.sep, "").replace(str(base), ".")
    return text


def cached_table_path(name: str, build: str, *, cache_dir: Path | None = None) -> Path | None:
    """The cached CSV of `name` at exactly `build`, or None when it is not
    cached. Never fetches and never writes."""
    path = _table_path(cache_dir if cache_dir is not None else default_cache_dir(), name, build)
    return path if path.is_file() else None


def _sidecar_path(table_path: Path) -> Path:
    return table_path.with_name(table_path.name + ".json")


def _temp_beside(final: Path) -> Path:
    return final.with_name(f".{final.name}.{uuid.uuid4().hex}.part")


def _publish_without_overwrite(tmp: Path, final: Path) -> bool:
    """Give ``tmp``'s complete content the name ``final`` unless it is taken.

    A hard link fails atomically if the name exists (``EEXIST``: the race
    was lost). When the link fails for another reason:

    - **Windows:** ``rename`` never replaces (``os.rename`` raises
      ``FileExistsError`` when the target exists), so it is a safe second
      way to publish and is tried after *any* link failure. The errno is
      deliberately not consulted: CPython maps Windows errors through
      ``winerror_to_errno`` (``PC/errmap.h``), where ``ERROR_INVALID_FUNCTION``
      and every unlisted code become ``EINVAL``, so an "unsupported" link on
      FAT, exFAT or a network share does not arrive as a POSIX-style errno.
      Which code ``CreateHardLinkW`` returns on each of those is [verify];
      this branch does not depend on it. If the rename fails too, its error
      is raised, chained to the link's.
    - **POSIX:** ``rename`` replaces its target, so there is nothing safe to
      fall back to. An errno that means "no hard links here" refuses the
      location (normally already done by ``_refuse_no_hard_links`` before
      the download); any other error is raised as what it is.

    Returns whether this call published the file.
    """
    try:
        final.hardlink_to(tmp)
    except FileExistsError:
        return False
    except OSError as exc:
        if _WINDOWS:
            if final.exists():
                return False
            try:
                tmp.rename(final)
            except FileExistsError:
                return False
            except OSError as rename_error:
                raise rename_error from exc
            return True
        if exc.errno not in _NO_HARD_LINKS:
            raise
        if final.exists():
            return False
        raise _no_hard_links_error(final.parent, exc) from exc
    return True


def _write_json_once(path: Path, model: BaseModel) -> None:
    tmp = _temp_beside(path)
    try:
        tmp.write_text(_dump(model), encoding="utf-8")
        _publish_without_overwrite(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _write_json_replacing(path: Path, model: BaseModel) -> None:
    tmp = _temp_beside(path)
    try:
        tmp.write_text(_dump(model), encoding="utf-8")
        tmp.replace(path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)


def _dump(model: BaseModel) -> str:
    return json.dumps(model.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"


# ─── module-level convenience over the default source and cache ─────────────

_default: GameData | None = None
_default_lock = threading.Lock()


def _default_gamedata() -> GameData:
    global _default
    with _default_lock:
        if _default is None:
            _default = GameData()
        return _default


def builds() -> dict[str, list[Build]]:
    return _default_gamedata().builds()


def table(name: str, build: str) -> Path:
    return _default_gamedata().table(name, build)


def rows(name: str, build: str) -> Iterator[dict[str, str]]:
    return _default_gamedata().rows(name, build)


def resolve_build(flavor: HasVersion) -> Build:
    return _default_gamedata().resolve_build(flavor)
