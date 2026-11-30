"""gamedata, replayed from the wago.tools recordings (M10-08, ADR-0012).

Nothing here touches the network: `WagoSource` gets an `httpx.MockTransport`
that serves the bytes under `fixtures/wago/`. Inputs labelled `constructed`
are hostile or boundary cases (L8); everything else is a real recording.
"""

from __future__ import annotations

import csv
import errno
import gzip
import hashlib
import json
import sys
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

import httpx
import platformdirs
import pytest

from wowlab_core import gamedata
from wowlab_core.gamedata import (
    BuildNotPublished,
    CacheLocationError,
    GameData,
    MalformedTable,
    SourceUnavailable,
    TableNotPublished,
    UnexpectedResponse,
    WagoSource,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "wago"
REPO_ROOT = Path(__file__).resolve().parents[3]

TABLE = "ChrClasses"
BUILD = "1.60.1.69876"  # the recorded build; tests may name it, the library may not (L6)
OTHER_BUILD = "1.60.1.69913"  # listed in the recorded builds.json
UNKNOWN_BUILD = "1.60.1.1"  # the recorded 404

CSV_BYTES = (FIXTURES / f"{TABLE}.{BUILD}.csv").read_bytes()
BUILDS_BYTES = gzip.decompress((FIXTURES / "builds.json.gz").read_bytes())
NOT_FOUND_BYTES = (FIXTURES / f"{TABLE}.{UNKNOWN_BUILD}.404.html").read_bytes()

CSV_HEADERS = {
    "content-type": "text/csv; charset=UTF-8",
    "content-disposition": (
        f"attachment; filename=\"{TABLE}.{BUILD}.csv\"; filename*=UTF-8''{TABLE}.{BUILD}.csv"
    ),
}

Handler = Callable[[httpx.Request], httpx.Response]


def _csv_headers(table: str, build: str) -> dict[str, str]:
    """The recorded header shape, for a constructed table or build."""
    name = f"{table}.{build}.csv"
    return {
        "content-type": "text/csv; charset=UTF-8",
        "content-disposition": f"attachment; filename=\"{name}\"; filename*=UTF-8''{name}",
    }


def recorded(request: httpx.Request) -> httpx.Response:
    """The service as recorded on 2026-09-21: status, content type, body."""
    if request.url.path == "/api/builds":
        return httpx.Response(
            200, headers={"content-type": "application/json"}, content=BUILDS_BYTES
        )
    if request.url.path == f"/db2/{TABLE}/csv" and request.url.params.get("build") == BUILD:
        return httpx.Response(200, headers=CSV_HEADERS, content=CSV_BYTES)
    return httpx.Response(
        404, headers={"content-type": "text/html; charset=utf-8"}, content=NOT_FOUND_BYTES
    )


class Harness(NamedTuple):
    data: GameData
    cache: Path
    requests: list[httpx.Request]
    sleeps: list[float]
    clock: list[datetime]


@pytest.fixture
def make(tmp_path: Path) -> Iterator[Callable[..., Harness]]:
    sources: list[WagoSource] = []

    def _make(handler: Handler = recorded, *, max_attempts: int = 4, **source: Any) -> Harness:
        requests: list[httpx.Request] = []
        sleeps: list[float] = []
        clock = [datetime(2026, 9, 21, 13, 0, tzinfo=UTC)]

        def counting(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return handler(request)

        source = WagoSource(
            transport=httpx.MockTransport(counting),
            sleep=sleeps.append,
            now=lambda: clock[0],
            max_attempts=max_attempts,
            # what GameData's default source uses; the recording always has the header
            **{"require_content_disposition": True, **source},
        )
        sources.append(source)
        cache = tmp_path / "userdata" / "wowlab" / "gamedata"
        data = GameData(source, cache_dir=cache, now=lambda: clock[0])
        return Harness(data, cache, requests, sleeps, clock)

    yield _make
    for source in sources:
        source.close()


def _tree(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


# ─── cache miss, then hit ────────────────────────────────────────────────────


def test_cache_miss_downloads_then_hit_makes_no_request(make: Callable[..., Harness]) -> None:
    h = make()
    first = h.data.table(TABLE, BUILD)
    assert first.read_bytes() == CSV_BYTES
    assert len(h.requests) == 1

    second = h.data.table(TABLE, BUILD)
    assert second == first
    assert len(h.requests) == 1, "a cache hit must not touch the network"


def test_request_shape_matches_the_recording(make: Callable[..., Harness]) -> None:
    h = make()
    h.data.table(TABLE, BUILD)
    (request,) = h.requests
    assert str(request.url) == f"https://wago.tools/db2/{TABLE}/csv?build={BUILD}"
    agent = request.headers["user-agent"]
    assert agent.startswith("wowlab/")
    assert "https://github.com/sandgraal/wowlab" in agent


def test_cache_key_is_table_and_full_build_string(make: Callable[..., Harness]) -> None:
    h = make()
    path = h.data.table(TABLE, BUILD)
    assert path == h.cache / "tables" / BUILD / f"{TABLE}.csv"
    assert h.data.table_path(TABLE, OTHER_BUILD) != path


# ─── L5: never overwritten ───────────────────────────────────────────────────


def test_constructed_existing_cached_build_is_never_overwritten(
    make: Callable[..., Harness],
) -> None:
    h = make()
    final = h.data.table_path(TABLE, BUILD)
    final.parent.mkdir(parents=True)
    final.write_bytes(b"ID\n1\n")  # constructed: stands for bytes cached earlier
    before = final.stat()

    assert h.data.table(TABLE, BUILD) == final
    assert final.read_bytes() == b"ID\n1\n"
    assert final.stat().st_mtime_ns == before.st_mtime_ns
    assert h.requests == []


def test_constructed_lost_race_keeps_the_file_that_got_there_first(
    make: Callable[..., Harness],
) -> None:
    winner = b"ID\nwinner\n"  # constructed: another process published mid-download
    holder: list[Harness] = []

    def racing(request: httpx.Request) -> httpx.Response:
        final = holder[0].data.table_path(TABLE, BUILD)
        final.write_bytes(winner)
        return recorded(request)

    h = make(racing)
    holder.append(h)
    path = h.data.table(TABLE, BUILD)

    assert path.read_bytes() == winner, "the loser of a race must not replace the file"
    assert _tree(h.cache) == {f"tables/{BUILD}/{TABLE}.csv"}, (
        "no temp file left, and no sidecar describing bytes that are not on disk"
    )


def test_constructed_another_build_never_replaces_a_cached_build(
    make: Callable[..., Harness],
) -> None:
    def per_build(request: httpx.Request) -> httpx.Response:
        build = request.url.params["build"]
        if build == BUILD:
            return recorded(request)
        body = b"ID\n" + build.encode() + b"\n"  # constructed second build
        return httpx.Response(200, headers=_csv_headers(TABLE, build), content=body)

    h = make(per_build)
    a = h.data.table(TABLE, BUILD)
    b = h.data.table(TABLE, OTHER_BUILD)
    assert a != b
    assert a.read_bytes() == CSV_BYTES
    assert b.read_bytes() == b"ID\n" + OTHER_BUILD.encode() + b"\n"


def test_constructed_response_for_a_different_build_is_refused_not_cached(
    make: Callable[..., Harness],
) -> None:
    def wrong_build(request: httpx.Request) -> httpx.Response:  # constructed fallback
        return httpx.Response(200, headers=CSV_HEADERS, content=CSV_BYTES)

    h = make(wrong_build)
    with pytest.raises(UnexpectedResponse, match=OTHER_BUILD):
        h.data.table(TABLE, OTHER_BUILD)
    assert _tree(h.cache) == set()


def test_constructed_html_with_status_200_is_refused_not_cached(
    make: Callable[..., Harness],
) -> None:
    def challenge(request: httpx.Request) -> httpx.Response:  # constructed
        return httpx.Response(200, headers={"content-type": "text/html"}, content=b"<html>")

    h = make(challenge)
    with pytest.raises(UnexpectedResponse, match="text/csv"):
        h.data.table(TABLE, BUILD)
    assert _tree(h.cache) == set()


# ─── interrupted download ────────────────────────────────────────────────────


class _DropsMidBody(httpx.SyncByteStream):
    def __init__(self, request: httpx.Request) -> None:
        self._request = request

    def __iter__(self) -> Iterator[bytes]:
        yield CSV_BYTES[:1000]
        raise httpx.ReadError("connection reset mid-body", request=self._request)


def _interrupted(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, headers=CSV_HEADERS, stream=_DropsMidBody(request))


def test_constructed_interrupted_download_leaves_nothing_under_the_final_name(
    make: Callable[..., Harness],
) -> None:
    h = make(_interrupted, max_attempts=3)
    with pytest.raises(SourceUnavailable):
        h.data.table(TABLE, BUILD)

    assert not h.data.table_path(TABLE, BUILD).exists()
    assert _tree(h.cache) == set(), "no partial file, temp file or sidecar may remain"
    assert len(h.requests) == 3


def test_constructed_interrupted_then_complete_download_caches_only_the_complete_body(
    make: Callable[..., Harness],
) -> None:
    calls = iter([_interrupted, recorded])

    h = make(lambda request: next(calls)(request))
    path = h.data.table(TABLE, BUILD)
    assert path.read_bytes() == CSV_BYTES, "the first attempt's 1000 bytes must not survive"
    assert len(h.sleeps) == 1


def test_constructed_crash_outside_the_source_still_cleans_the_temp_file(
    make: Callable[..., Harness],
) -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise RuntimeError("constructed: not a transport error, not retried")

    h = make(boom)
    with pytest.raises(RuntimeError):
        h.data.table(TABLE, BUILD)
    assert _tree(h.cache) == set()


# ─── sidecar ─────────────────────────────────────────────────────────────────


def test_sidecar_records_url_time_size_and_sha256(make: Callable[..., Harness]) -> None:
    h = make()
    path = h.data.table(TABLE, BUILD)
    raw = json.loads(path.with_name(path.name + ".json").read_text(encoding="utf-8"))

    assert raw["url"] == f"https://wago.tools/db2/{TABLE}/csv?build={BUILD}"
    assert datetime.fromisoformat(raw["fetched_at"]) == h.clock[0]
    assert raw["size"] == len(CSV_BYTES) == path.stat().st_size
    assert raw["sha256"] == hashlib.sha256(CSV_BYTES).hexdigest()
    assert (raw["table"], raw["build"], raw["source"]) == (TABLE, BUILD, "wago.tools")

    sidecar = h.data.sidecar(TABLE, BUILD)
    assert sidecar is not None
    assert sidecar.fetched_at.tzinfo is not None


def test_a_hit_does_not_rewrite_the_sidecar(make: Callable[..., Harness]) -> None:
    h = make()
    path = h.data.table(TABLE, BUILD)
    sidecar = path.with_name(path.name + ".json")
    before = sidecar.read_bytes()
    h.clock[0] += timedelta(days=30)
    h.data.table(TABLE, BUILD)
    assert sidecar.read_bytes() == before


# ─── 429 and 5xx ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize("status", [429, 500, 502, 503])
def test_constructed_retryable_status_backs_off_then_succeeds(
    make: Callable[..., Harness], status: int
) -> None:
    responses = iter([status, status, 200])

    def flaky(request: httpx.Request) -> httpx.Response:
        code = next(responses)
        return recorded(request) if code == 200 else httpx.Response(code, content=b"busy")

    h = make(flaky)
    assert h.data.table(TABLE, BUILD).read_bytes() == CSV_BYTES
    assert len(h.requests) == 3
    assert len(h.sleeps) == 2
    assert h.sleeps[0] > 0
    assert h.sleeps[1] > h.sleeps[0], "backoff must grow"


def test_constructed_retry_after_seconds_is_honoured_and_capped(
    make: Callable[..., Harness],
) -> None:
    responses = iter(["45", "86400"])

    def limited(request: httpx.Request) -> httpx.Response:
        try:
            return httpx.Response(429, headers={"retry-after": next(responses)})
        except StopIteration:
            return recorded(request)

    h = make(limited)
    h.data.table(TABLE, BUILD)
    assert h.sleeps == [45.0, 120.0]


def test_constructed_retries_are_bounded_and_nothing_is_cached(
    make: Callable[..., Harness],
) -> None:
    h = make(lambda request: httpx.Response(503), max_attempts=4)
    with pytest.raises(SourceUnavailable, match="503") as caught:
        h.data.table(TABLE, BUILD)
    assert caught.value.attempts == 4
    assert len(h.requests) == 4
    assert len(h.sleeps) == 3, "no sleep after the last attempt"
    assert _tree(h.cache) == set()


def test_constructed_other_client_errors_are_not_retried(make: Callable[..., Harness]) -> None:
    h = make(lambda request: httpx.Response(403))
    with pytest.raises(UnexpectedResponse, match="403"):
        h.data.table(TABLE, BUILD)
    assert len(h.requests) == 1
    assert h.sleeps == []


# ─── builds and BuildNotPublished ────────────────────────────────────────────


class FakeFlavor(NamedTuple):
    """Stands in for `install.Flavor` (M10-05): the two fields gamedata reads."""

    product: str
    version: str | None


def test_builds_lists_every_product_in_the_recording(make: Callable[..., Harness]) -> None:
    h = make()
    listing = h.data.builds()
    expected = json.loads(BUILDS_BYTES)
    assert list(listing) == list(expected)
    assert {p: len(b) for p, b in listing.items()} == {p: len(b) for p, b in expected.items()}
    assert str(h.requests[0].url) == "https://wago.tools/api/builds"


def test_builds_are_cached_for_a_short_ttl_then_refetched(make: Callable[..., Harness]) -> None:
    h = make()
    h.data.builds()
    h.clock[0] += timedelta(minutes=59)
    h.data.builds()
    assert len(h.requests) == 1

    h.clock[0] += timedelta(minutes=2)
    h.data.builds()
    assert len(h.requests) == 2


def test_resolve_build_matches_an_installed_version(make: Callable[..., Harness]) -> None:
    h = make()
    build = h.data.resolve_build(FakeFlavor("wow_classic_beta", OTHER_BUILD))
    assert (build.product, build.version) == ("wow_classic_beta", OTHER_BUILD)
    assert build.build_config == "6c0df97e8e481a9a41600e373367c200"


def test_resolve_build_accepts_the_same_version_under_another_product(
    make: Callable[..., Harness],
) -> None:
    h = make()
    flavor = FakeFlavor("a_product_the_listing_lacks", OTHER_BUILD)
    build = h.data.resolve_build(flavor)
    assert build.version == OTHER_BUILD
    assert build.product != flavor.product, (
        "from a cross-product match only .version describes the installed flavor; "
        "product and the config hashes belong to the other product's build"
    )


def test_resolve_build_raises_build_not_published(make: Callable[..., Harness]) -> None:
    h = make()
    with pytest.raises(BuildNotPublished) as caught:
        h.data.resolve_build(FakeFlavor("wow_classic_beta", UNKNOWN_BUILD))
    assert caught.value.version == UNKNOWN_BUILD
    assert caught.value.product == "wow_classic_beta"


def test_resolve_build_refetches_once_before_giving_up(make: Callable[..., Harness]) -> None:
    h = make()
    h.data.builds()
    h.clock[0] += timedelta(minutes=6)  # past builds_min_refresh, inside the TTL
    with pytest.raises(BuildNotPublished):
        h.data.resolve_build(FakeFlavor("wow", UNKNOWN_BUILD))
    assert len(h.requests) == 2, "a build published since the cached listing must be found"


def test_misses_inside_the_minimum_refresh_interval_do_not_refetch(
    make: Callable[..., Harness],
) -> None:
    h = make()
    h.data.builds()
    h.clock[0] += timedelta(minutes=4)
    for _ in range(3):
        with pytest.raises(BuildNotPublished):
            h.data.resolve_build(FakeFlavor("wow", UNKNOWN_BUILD))
        with pytest.raises(BuildNotPublished):
            h.data.table(TABLE, UNKNOWN_BUILD)
    listing_requests = [r for r in h.requests if r.url.path == "/api/builds"]
    assert len(listing_requests) == 1, "one listing download per interval, not one per miss"


def test_resolve_build_without_a_version(make: Callable[..., Harness]) -> None:
    h = make()
    with pytest.raises(BuildNotPublished) as caught:
        h.data.resolve_build(FakeFlavor("wow", None))
    assert h.requests == []
    assert (
        str(caught.value)
        == "the version of the flavor (product 'wow') is unknown, so there is no build to look up"
    )
    assert "not published" not in str(caught.value), "nothing was asked of the source"


def test_table_for_an_unknown_build_raises_build_not_published(
    make: Callable[..., Harness],
) -> None:
    h = make()
    with pytest.raises(BuildNotPublished) as caught:
        h.data.table(TABLE, UNKNOWN_BUILD)
    assert caught.value.version == UNKNOWN_BUILD
    assert not h.data.table_path(TABLE, UNKNOWN_BUILD).exists()
    assert not [p for p in _tree(h.cache) if p.startswith("tables/")], (
        "the recorded 404 page must never be cached as a table"
    )


def test_unknown_table_for_a_published_build(make: Callable[..., Harness]) -> None:
    h = make()
    with pytest.raises(TableNotPublished):
        h.data.table("NoSuchTable", OTHER_BUILD)


# ─── HTTP 400: a table the build lacks (M12-02) ─────────────────────────────

# Recorded on 2026-09-30 (fixture index rows): the 400 wago gives for a table
# that a listed build lacks (M12-01), and the first committed listing that
# lists that build (M12-02). The two earlier listings predate it.
LACKING_TABLE = "TraitSubTree"
LISTED_BUILD = "1.60.1.70058"
BAD_REQUEST_BYTES = (FIXTURES / f"{LACKING_TABLE}.{LISTED_BUILD}.400.json").read_bytes()
BAD_REQUEST_HEADERS = {"content-type": "application/json"}  # the index row: no disposition
BUILDS_2026_09_30_BYTES = gzip.decompress((FIXTURES / "builds.2026-09-30.json.gz").read_bytes())
TABLE_LACKED_MESSAGE = (
    f"table {LACKING_TABLE!r} is not published for build {LISTED_BUILD!r}: wago.tools "
    f"answered HTTP 400 for https://wago.tools/db2/{LACKING_TABLE}/csv?build={LISTED_BUILD}; "
    "the table may not exist in this game version"
)


def recorded_2026_09_30(request: httpx.Request) -> httpx.Response:
    """The service as recorded on 2026-09-30: the listing, and the 400 for
    `TraitSubTree` at 1.60.1.70058. Anything else is the recorded 404."""
    if request.url.path == "/api/builds":
        return httpx.Response(
            200, headers={"content-type": "application/json"}, content=BUILDS_2026_09_30_BYTES
        )
    if (
        request.url.path == f"/db2/{LACKING_TABLE}/csv"
        and request.url.params.get("build") == LISTED_BUILD
    ):
        return httpx.Response(400, headers=BAD_REQUEST_HEADERS, content=BAD_REQUEST_BYTES)
    return recorded(request)


def _table_requests(h: Harness) -> list[httpx.Request]:
    return [r for r in h.requests if r.url.path != "/api/builds"]


def test_recorded_400_at_a_listed_build_is_table_not_published(
    make: Callable[..., Harness],
) -> None:
    h = make(recorded_2026_09_30)
    with pytest.raises(TableNotPublished) as caught:
        h.data.table(LACKING_TABLE, LISTED_BUILD)

    assert (caught.value.table, caught.value.build) == (LACKING_TABLE, LISTED_BUILD)
    assert str(caught.value) == TABLE_LACKED_MESSAGE
    assert "Table not found" not in str(caught.value), "nothing from the body is in the message"
    assert len(_table_requests(h)) == 1, "a 400 is not retried"
    assert h.sleeps == []
    assert _tree(h.cache) == {"builds.json", "builds.json.meta.json"}, (
        "the listing the lookup needed is cached; the 400 is not, and no temp file remains"
    )


def test_recorded_400_is_asked_once_per_call_and_never_remembered(
    make: Callable[..., Harness],
) -> None:
    """Not cached as an answer either: the next call asks the source again,
    so a table published later is found."""
    h = make(recorded_2026_09_30)
    for _ in range(2):
        with pytest.raises(TableNotPublished):
            h.data.table(LACKING_TABLE, LISTED_BUILD)
    assert len(_table_requests(h)) == 2
    assert not h.data.table_path(LACKING_TABLE, LISTED_BUILD).exists()


def test_constructed_400_at_a_build_the_listing_lacks_stays_build_not_published(
    make: Callable[..., Harness],
) -> None:
    """The recorded 400, replayed against the 2026-09-21 listing, which
    predates 1.60.1.70058: the build is what is missing."""

    def listing_predates_the_build(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/builds":
            return recorded(request)
        return httpx.Response(400, headers=BAD_REQUEST_HEADERS, content=BAD_REQUEST_BYTES)

    h = make(listing_predates_the_build)
    with pytest.raises(BuildNotPublished) as caught:
        h.data.table(LACKING_TABLE, LISTED_BUILD)
    assert caught.value.version == LISTED_BUILD
    assert "may not exist" not in str(caught.value)
    assert len(_table_requests(h)) == 1
    assert not [p for p in _tree(h.cache) if p.startswith("tables/")]


def test_constructed_400_for_a_build_no_listing_has_stays_build_not_published(
    make: Callable[..., Harness],
) -> None:
    def bad_request(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/builds":
            return recorded_2026_09_30(request)
        return httpx.Response(400, headers=BAD_REQUEST_HEADERS, content=BAD_REQUEST_BYTES)

    h = make(bad_request)
    with pytest.raises(BuildNotPublished) as caught:
        h.data.table(LACKING_TABLE, UNKNOWN_BUILD)
    assert caught.value.version == UNKNOWN_BUILD
    assert len(_table_requests(h)) == 1
    assert not [p for p in _tree(h.cache) if p.startswith("tables/")]


class _MustNotBeRead(httpx.SyncByteStream):
    """A body the client must never read (constructed)."""

    def __init__(self) -> None:
        self.read = False

    def __iter__(self) -> Iterator[bytes]:
        self.read = True
        yield b"{}"


@pytest.mark.parametrize(
    ("headers", "body"),
    [
        pytest.param({"content-type": "text/html; charset=utf-8"}, NOT_FOUND_BYTES, id="html-body"),
        pytest.param({}, b"", id="empty-body"),
        pytest.param(
            {"content-type": "application/json", "content-length": "99999999999"},
            b"\x1b]0;constructed\x07" * 64,
            id="hostile-body",
        ),
    ],
)
def test_constructed_400_with_any_body_is_the_same_answer(
    make: Callable[..., Harness], headers: dict[str, str], body: bytes
) -> None:
    def bad_request(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/builds":
            return recorded_2026_09_30(request)
        return httpx.Response(400, headers=headers, content=body)

    h = make(bad_request, max_attempts=4)
    with pytest.raises(TableNotPublished) as caught:
        h.data.table(LACKING_TABLE, LISTED_BUILD)
    assert str(caught.value) == TABLE_LACKED_MESSAGE
    assert len(_table_requests(h)) == 1, "not retried, though four attempts are allowed"
    assert h.sleeps == []
    assert _tree(h.cache) == {"builds.json", "builds.json.meta.json"}


def test_constructed_400_body_is_never_read(make: Callable[..., Harness]) -> None:
    streams: list[_MustNotBeRead] = []

    def unread(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/builds":
            return recorded_2026_09_30(request)
        streams.append(_MustNotBeRead())
        return httpx.Response(400, headers=BAD_REQUEST_HEADERS, stream=streams[-1])

    h = make(unread)
    with pytest.raises(TableNotPublished):
        h.data.table(LACKING_TABLE, LISTED_BUILD)
    assert len(streams) == 1
    assert not streams[0].read, "the status decides; the body is not read"


def test_constructed_400_cookies_are_never_sent_back(make: Callable[..., Harness]) -> None:
    def sets_cookies(request: httpx.Request) -> httpx.Response:
        response = recorded_2026_09_30(request)
        # The recorded 400 set two cookies; their values are not committed.
        response.headers["set-cookie"] = "wagotools_session=constructed; path=/; secure"
        return response

    h = make(sets_cookies)
    for _ in range(2):
        with pytest.raises(TableNotPublished):
            h.data.table(LACKING_TABLE, LISTED_BUILD)
    h.data.builds(refresh=True)
    assert len(h.requests) == 4  # 400, listing, 400 (listing cached), the refresh
    assert all("cookie" not in request.headers for request in h.requests)


def test_constructed_400_for_the_builds_listing_is_unchanged(
    make: Callable[..., Harness],
) -> None:
    """Only the table endpoint maps 400; the listing's 400 is what it was."""
    h = make(lambda request: httpx.Response(400, headers=BAD_REQUEST_HEADERS))
    with pytest.raises(UnexpectedResponse, match="HTTP 400"):
        h.data.builds()
    assert len(h.requests) == 1
    assert h.sleeps == []
    assert _tree(h.cache) == set()


def test_a_404_at_a_listed_build_keeps_its_message(make: Callable[..., Harness]) -> None:
    """The 404's handling does not change with M12-02: same error, no reason."""
    h = make()
    with pytest.raises(TableNotPublished) as caught:
        h.data.table("NoSuchTable", OTHER_BUILD)
    assert caught.value.reason is None
    assert str(caught.value) == f"table 'NoSuchTable' is not published for build {OTHER_BUILD!r}"


# ─── rows ────────────────────────────────────────────────────────────────────


def test_rows_are_string_dicts_with_no_coercion(make: Callable[..., Harness]) -> None:
    h = make()
    rows = list(h.data.rows(TABLE, BUILD))
    assert [(r["ID"], r["Name_lang"]) for r in rows] == [
        ("1", "Warrior"),
        ("2", "Paladin"),
        ("3", "Hunter"),
        ("4", "Rogue"),
        ("5", "Priest"),
        ("7", "Shaman"),
        ("8", "Mage"),
        ("9", "Warlock"),
        ("11", "Druid"),
    ]
    header = CSV_BYTES.split(b"\n", 1)[0].decode().split(",")
    for row in rows:
        assert list(row) == header
        assert all(isinstance(v, str) for v in row.values())
    assert rows[0]["Flags"] == "8425472"


# ─── where the cache lives ───────────────────────────────────────────────────


def test_default_cache_is_under_the_user_data_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def fake_user_data_path(appname: str) -> Path:
        asked.append(appname)
        return tmp_path / "AppData" / appname

    monkeypatch.setattr(platformdirs, "user_data_path", fake_user_data_path)
    data = GameData(WagoSource(transport=httpx.MockTransport(recorded)))
    assert asked == ["wowlab"]
    assert data.cache_dir == tmp_path / "AppData" / "wowlab" / "gamedata"

    path = data.table(TABLE, BUILD)
    assert path.is_relative_to(tmp_path / "AppData" / "wowlab")


def test_real_default_cache_is_not_in_the_repository() -> None:
    default = gamedata.default_cache_dir().resolve()
    assert default.is_relative_to(platformdirs.user_data_path("wowlab").resolve())
    assert not default.is_relative_to(REPO_ROOT)


def test_constructed_cache_inside_an_install_is_refused(tmp_path: Path) -> None:
    install = tmp_path / "World of Warcraft"  # synthetic tree; no real install needed
    (install / "_any_flavor_" / "Cache").mkdir(parents=True)
    (install / ".build.info").write_text("Branch!STRING:0|Active!DEC:1\n", encoding="utf-8")
    before = _tree(install)

    with pytest.raises(CacheLocationError):
        GameData(
            WagoSource(transport=httpx.MockTransport(recorded)),
            cache_dir=install / "_any_flavor_" / "Cache" / "wowlab",
        )
    assert _tree(install) == before, "refusing must not create anything in the install (L1)"


# ─── hostile keys ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("table", "build"),
    [
        pytest.param("../../escape", BUILD, id="constructed-table-traversal"),
        pytest.param("Chr/Classes", BUILD, id="constructed-table-separator"),
        pytest.param("", BUILD, id="constructed-table-empty"),
        pytest.param(TABLE, "../1.2.3.4", id="constructed-build-traversal"),
        pytest.param(TABLE, "1.60.1", id="constructed-build-not-full"),
        pytest.param(TABLE, "latest", id="constructed-build-alias"),
    ],
)
def test_keys_that_are_not_a_table_and_a_full_build_are_rejected(
    make: Callable[..., Harness], table: str, build: str
) -> None:
    h = make()
    with pytest.raises(ValueError):
        h.data.table(table, build)
    assert h.requests == []
    assert _tree(h.cache.parent) == set()


# ─── fix round 1: bounded bodies ─────────────────────────────────────────────


def _streamed(headers: dict[str, str], body: bytes) -> httpx.Response:
    """An unread response, as the network gives: the client decodes it."""
    return httpx.Response(200, headers=headers, stream=httpx.ByteStream(body))


def test_recorded_csv_served_gzipped_and_unread_is_cached_byte_for_byte(
    make: Callable[..., Harness],
) -> None:
    wire = gzip.compress(CSV_BYTES)
    h = make(lambda request: _streamed({**CSV_HEADERS, "content-encoding": "gzip"}, wire))
    assert h.data.table(TABLE, BUILD).read_bytes() == CSV_BYTES
    assert h.requests[0].headers["accept-encoding"] == "gzip"


def test_constructed_oversize_table_body_is_refused_not_cached(
    make: Callable[..., Harness],
) -> None:
    body = b"ID\n" + b"1\n" * 40_000  # constructed: 80 KB against a 64 KiB cap
    h = make(lambda request: _streamed(CSV_HEADERS, body), max_table_bytes=1 << 16)
    with pytest.raises(UnexpectedResponse, match="cap"):
        h.data.table(TABLE, BUILD)
    assert len(h.requests) == 1, "an oversize body is not retried"
    assert _tree(h.cache) == set()


def test_constructed_gzip_bomb_table_is_refused_not_cached(make: Callable[..., Harness]) -> None:
    bomb = gzip.compress(b"\0" * (32 << 20))  # constructed: about 32 KB on the wire, 32 MiB decoded
    assert len(bomb) < 1 << 16
    h = make(
        lambda request: _streamed({**CSV_HEADERS, "content-encoding": "gzip"}, bomb),
        max_table_bytes=1 << 20,
    )
    with pytest.raises(UnexpectedResponse, match="cap"):
        h.data.table(TABLE, BUILD)
    assert _tree(h.cache) == set(), "nothing of the bomb may remain on disk"


def test_constructed_gzip_bomb_builds_listing_is_refused_not_cached(
    make: Callable[..., Harness],
) -> None:
    bomb = gzip.compress(b" " * (gamedata.MAX_BUILDS_BYTES + 1))  # constructed
    h = make(
        lambda request: _streamed(
            {"content-type": "application/json", "content-encoding": "gzip"}, bomb
        )
    )
    with pytest.raises(UnexpectedResponse, match="cap"):
        h.data.builds()
    assert _tree(h.cache) == set()


def test_constructed_declared_content_length_over_the_cap_is_refused_up_front(
    make: Callable[..., Harness],
) -> None:
    class _NeverRead(httpx.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            raise AssertionError("the body must not be read")

    def huge(request: httpx.Request) -> httpx.Response:
        headers = {**CSV_HEADERS, "content-length": str(gamedata.MAX_TABLE_BYTES + 1)}
        return httpx.Response(200, headers=headers, stream=_NeverRead())

    h = make(huge)
    with pytest.raises(UnexpectedResponse, match="Content-Length"):
        h.data.table(TABLE, BUILD)
    assert _tree(h.cache) == set()


def test_constructed_unrequested_content_encoding_is_refused(make: Callable[..., Harness]) -> None:
    h = make(lambda request: _streamed({**CSV_HEADERS, "content-encoding": "br"}, b"xx"))
    with pytest.raises(UnexpectedResponse, match="Content-Encoding"):
        h.data.table(TABLE, BUILD)
    assert _tree(h.cache) == set()


def test_constructed_truncated_gzip_body_is_retried_never_cached(
    make: Callable[..., Harness],
) -> None:
    cut = gzip.compress(CSV_BYTES)[:-20]
    h = make(
        lambda request: _streamed({**CSV_HEADERS, "content-encoding": "gzip"}, cut),
        max_attempts=2,
    )
    with pytest.raises(SourceUnavailable, match="gzip"):
        h.data.table(TABLE, BUILD)
    assert len(h.requests) == 2
    assert _tree(h.cache) == set()


def test_constructed_download_past_its_wall_clock_deadline_is_refused(
    make: Callable[..., Harness],
) -> None:
    ticks = iter(range(0, 10_000, 100))  # constructed clock: 100 s per look

    class _Slow(httpx.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            for i in range(0, len(CSV_BYTES), 500):
                yield CSV_BYTES[i : i + 500]

    h = make(
        lambda request: httpx.Response(200, headers=CSV_HEADERS, stream=_Slow()),
        monotonic=lambda: float(next(ticks)),
        download_deadline=250.0,
    )
    with pytest.raises(UnexpectedResponse, match="deadline"):
        h.data.table(TABLE, BUILD)
    assert _tree(h.cache) == set()


# ─── fix round 1: no cookies, https only ─────────────────────────────────────


def test_constructed_set_cookie_is_never_sent_back(make: Callable[..., Harness]) -> None:
    def sets_cookies(request: httpx.Request) -> httpx.Response:
        response = recorded(request)
        # The recorded 404 set two cookies; their values are not committed.
        response.headers["set-cookie"] = "wagotools_session=constructed; path=/; secure"
        return response

    h = make(sets_cookies)
    with pytest.raises(BuildNotPublished):
        h.data.table(TABLE, UNKNOWN_BUILD)
    h.data.table(TABLE, BUILD)
    h.data.builds(refresh=True)
    assert len(h.requests) >= 4
    assert all("cookie" not in request.headers for request in h.requests)


@pytest.mark.parametrize(
    "base_url",
    [
        pytest.param("http://wago.tools", id="constructed-plain-http"),
        pytest.param("http://127.0.0.1.example.com", id="constructed-loopback-lookalike"),
        pytest.param("ftp://wago.tools", id="constructed-other-scheme"),
    ],
)
def test_base_url_must_be_https(base_url: str) -> None:
    with pytest.raises(ValueError, match="https"):
        WagoSource(base_url=base_url)


@pytest.mark.parametrize("base_url", ["https://wago.tools", "http://127.0.0.1:8080"])
def test_base_url_https_or_loopback_is_accepted(base_url: str) -> None:
    WagoSource(base_url=base_url, transport=httpx.MockTransport(recorded)).close()


# ─── fix round 1: Content-Disposition names the table and the build ──────────


def test_constructed_missing_content_disposition_is_refused_by_the_default_source(
    make: Callable[..., Harness],
) -> None:
    h = make(
        lambda request: httpx.Response(
            200, headers={"content-type": "text/csv; charset=UTF-8"}, content=CSV_BYTES
        )
    )
    with pytest.raises(UnexpectedResponse, match="Content-Disposition"):
        h.data.table(TABLE, BUILD)
    assert _tree(h.cache) == set()


def _no_disposition(request: httpx.Request) -> httpx.Response:  # constructed
    return httpx.Response(
        200, headers={"content-type": "text/csv; charset=UTF-8"}, content=CSV_BYTES
    )


def test_constructed_bare_wago_source_requires_content_disposition(tmp_path: Path) -> None:
    with WagoSource(transport=httpx.MockTransport(_no_disposition)) as source:
        data = GameData(source, cache_dir=tmp_path / "gamedata")
        with pytest.raises(UnexpectedResponse, match="Content-Disposition"):
            data.table(TABLE, BUILD)
    assert _tree(tmp_path / "gamedata") == set()


def test_constructed_lax_mode_is_explicit_and_still_refuses_a_wrong_filename(
    make: Callable[..., Harness],
) -> None:
    h = make(_no_disposition, require_content_disposition=False)
    assert h.data.table(TABLE, BUILD).read_bytes() == CSV_BYTES

    wrong = make(
        lambda request: httpx.Response(200, headers=CSV_HEADERS, content=CSV_BYTES),
        require_content_disposition=False,
    )
    with pytest.raises(UnexpectedResponse, match="Content-Disposition"):
        wrong.data.table(TABLE, OTHER_BUILD)


@pytest.mark.parametrize(
    "filename",
    [
        pytest.param(f"ChrRaces.{BUILD}.csv", id="constructed-another-table"),
        pytest.param(f"{TABLE}.{OTHER_BUILD}.csv", id="constructed-another-build"),
        pytest.param(f"x{TABLE}.{BUILD}.csv", id="constructed-suffix-match-only"),
        pytest.param(f"{TABLE}.{BUILD}.csv.html", id="constructed-prefix-match-only"),
    ],
)
def test_content_disposition_must_name_exactly_the_table_and_build(
    make: Callable[..., Harness], filename: str
) -> None:
    headers = {**CSV_HEADERS, "content-disposition": f'attachment; filename="{filename}"'}
    h = make(lambda request: httpx.Response(200, headers=headers, content=CSV_BYTES))
    with pytest.raises(UnexpectedResponse, match="Content-Disposition"):
        h.data.table(TABLE, BUILD)
    assert _tree(h.cache) == set()


# ─── M22-H1: wago's bare-token filename (2026-11-29) ─────────────────────────

NAME = f"{TABLE}.{BUILD}.csv"


@pytest.mark.parametrize(
    "disposition",
    [
        # The shape wago sends since 2026-11-29 (`curl -sI`, ChrClasses at
        # 1.60.1.71091): a bare token, no quotes, no filename*.
        pytest.param(f"attachment; filename={NAME}", id="constructed-bare-token"),
        pytest.param(f'attachment; filename="{NAME}"', id="constructed-quoted"),
        pytest.param(
            f"attachment; filename={NAME}; filename*=UTF-8''{NAME}",
            id="constructed-bare-token-with-ext-value",
        ),
        pytest.param(f"attachment;filename={NAME};", id="constructed-tight-trailing-semicolon"),
        pytest.param(f"attachment; FileName={NAME}", id="constructed-parameter-name-case"),
    ],
)
def test_content_disposition_filename_may_be_a_token_or_a_quoted_string(
    make: Callable[..., Harness], disposition: str
) -> None:
    headers = {**CSV_HEADERS, "content-disposition": disposition}
    h = make(lambda request: httpx.Response(200, headers=headers, content=CSV_BYTES))
    assert h.data.table(TABLE, BUILD).read_bytes() == CSV_BYTES


@pytest.mark.parametrize(
    "disposition",
    [
        pytest.param(f"attachment; filename=ChrRaces.{BUILD}.csv", id="constructed-wrong-bare"),
        pytest.param(
            f"attachment; filename={TABLE}.{OTHER_BUILD}.csv", id="constructed-wrong-build"
        ),
        pytest.param(f"attachment; filename*=UTF-8''{NAME}", id="constructed-ext-value-alone"),
        pytest.param(f"attachment; filename={NAME}; filename={NAME}", id="constructed-duplicated"),
        pytest.param(
            f'attachment; filename="ChrRaces.{BUILD}.csv"; filename={NAME}',
            id="constructed-duplicated-wrong-first",
        ),
        pytest.param(
            f'attachment; filename={NAME}; filename="ChrRaces.{BUILD}.csv"',
            id="constructed-duplicated-wrong-second",
        ),
        pytest.param(
            f'attachment; name="x; filename={NAME}"', id="constructed-inside-another-quoted-value"
        ),
        pytest.param(
            f'attachment; name="x; filename={NAME};"',
            id="constructed-inside-another-quoted-value-before-semicolon",
        ),
        pytest.param(
            f'attachment; filename="{NAME}; x"', id="constructed-quoted-embedded-semicolon"
        ),
        pytest.param(f"attachment; filename ={NAME}", id="constructed-space-before-equals"),
        pytest.param(f"attachment; filename= {NAME}", id="constructed-space-after-equals"),
        pytest.param(f"attachment; filename={NAME} x", id="constructed-trailing-word"),
        pytest.param(f'attachment; filename="{NAME}"x', id="constructed-junk-after-quote"),
        pytest.param(f'attachment; filename="{NAME}', id="constructed-unclosed-quote"),
        pytest.param(f"filename={NAME}", id="constructed-no-disposition-type"),
        pytest.param(f"attachment; xfilename={NAME}", id="constructed-longer-parameter-name"),
    ],
)
def test_content_disposition_refuses_any_other_filename_or_shape(
    make: Callable[..., Harness], disposition: str
) -> None:
    headers = {**CSV_HEADERS, "content-disposition": disposition}
    h = make(lambda request: httpx.Response(200, headers=headers, content=CSV_BYTES))
    with pytest.raises(UnexpectedResponse, match="Content-Disposition"):
        h.data.table(TABLE, BUILD)
    assert _tree(h.cache) == set()


# M22-10 review: the optional icon tables get one attempt, with no backoff.
def test_constructed_single_attempt_makes_one_request_and_sleeps_not(tmp_path: Path) -> None:
    calls: list[str] = []
    slept: list[float] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        raise httpx.ConnectError("constructed: no network", request=request)

    with WagoSource(transport=httpx.MockTransport(refuse), sleep=slept.append) as source:
        data = GameData(source, cache_dir=tmp_path / "gamedata")
        with data.single_attempt(connect=1.0, deadline=2.0), pytest.raises(SourceUnavailable):
            data.table(TABLE, BUILD)
        assert len(calls) == 1 and slept == []
        # Outside the block the usual schedule is back.
        with pytest.raises(SourceUnavailable):
            data.table(TABLE, BUILD)
        assert len(calls) == 6 and len(slept) == 4
    assert _tree(tmp_path / "gamedata") == set()


def test_single_attempt_on_a_source_without_the_switch_is_the_source_as_it_is(
    make: Callable[..., Harness],
) -> None:
    h = make(recorded)

    class Plain:
        name = "constructed"

        def fetch_builds(self, dest: Any) -> str:
            raise AssertionError("not asked")

        def fetch_table(self, table: str, build: str, dest: Any) -> str:
            dest.write(CSV_BYTES)
            return "constructed"

    data = GameData(Plain(), cache_dir=h.cache)
    with data.single_attempt():
        assert data.table(TABLE, BUILD).read_bytes() == CSV_BYTES


# ─── fix round 1: Retry-After as an HTTP-date ────────────────────────────────


def test_constructed_retry_after_http_date_is_honoured_and_capped(
    make: Callable[..., Harness],
) -> None:
    # The harness clock reads 2026-09-21 13:00:00 UTC.
    dates = iter(["Mon, 21 Sep 2026 13:00:50 GMT", "Tue, 22 Sep 2026 13:00:00 GMT", "soon"])

    def limited(request: httpx.Request) -> httpx.Response:
        try:
            return httpx.Response(429, headers={"retry-after": next(dates)})
        except StopIteration:
            return recorded(request)

    h = make(limited)
    h.data.table(TABLE, BUILD)
    assert h.sleeps == [50.0, 120.0, 8.0], "date form, capped date form, then own backoff"


# ─── fix round 1: symlinks into an install ───────────────────────────────────


def _synthetic_install(root: Path) -> Path:
    (root / "_any_flavor_" / "WTF").mkdir(parents=True)
    (root / ".build.info").write_text("Branch!STRING:0|Active!DEC:1\n", encoding="utf-8")
    return root / "_any_flavor_" / "WTF"


@pytest.mark.skipif(not hasattr(Path, "symlink_to"), reason="needs symlinks")
@pytest.mark.parametrize("link", ["tables", "tables/" + BUILD, "."])
def test_constructed_symlink_into_an_install_is_refused_before_any_write(
    make: Callable[..., Harness], tmp_path: Path, link: str
) -> None:
    wtf = _synthetic_install(tmp_path / "World of Warcraft")
    h = make()
    target = h.cache / link
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        target.symlink_to(wtf, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not permitted here")
    before = _tree(tmp_path / "World of Warcraft")
    dirs_before = {p for p in (tmp_path / "World of Warcraft").rglob("*") if p.is_dir()}

    with pytest.raises(CacheLocationError):
        h.data.table(TABLE, BUILD)
    if link == ".":
        with pytest.raises(CacheLocationError):
            h.data.builds()

    assert _tree(tmp_path / "World of Warcraft") == before, "nothing written into the install"
    assert {p for p in (tmp_path / "World of Warcraft").rglob("*") if p.is_dir()} == dirs_before, (
        "no directory created in the install either"
    )
    assert h.requests == [], "refused before any request"


# ─── fix round 1: no hard links ──────────────────────────────────────────────


@pytest.mark.skipif(sys.platform == "win32", reason="Windows rename refuses an existing target")
def test_constructed_posix_filesystem_without_hard_links_is_refused_not_renamed(
    make: Callable[..., Harness], monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_hard_links(self: Path, target: Path) -> None:
        raise OSError(errno.ENOTSUP, "constructed: filesystem without hard links")

    def never(self: Path, target: Path) -> Path:
        raise AssertionError("POSIX rename replaces its target; it must not publish a table")

    monkeypatch.setattr(Path, "hardlink_to", no_hard_links)
    monkeypatch.setattr(Path, "rename", never)
    monkeypatch.setattr(Path, "replace", never)
    h = make()
    for _ in range(3):
        with pytest.raises(CacheLocationError, match="Choose a cache directory"):
            h.data.table(TABLE, BUILD)
    assert h.requests == [], "a location that will be refused costs the source nothing"
    assert _tree(h.cache) == set()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows rename refuses an existing target")
def test_constructed_winner_survives_without_hard_links(
    make: Callable[..., Harness], monkeypatch: pytest.MonkeyPatch
) -> None:
    winner = b"ID\nwinner\n"
    h = make()
    final = h.data.table_path(TABLE, BUILD)

    real_link = Path.hardlink_to

    def winner_lands_then_no_hard_links(self: Path, target: Path) -> None:
        if self != final:
            return real_link(self, target)  # the up-front probe finds hard links
        final.write_bytes(winner)  # ...and they are gone by the time of the publish
        raise OSError(errno.ENOTSUP, "constructed: filesystem without hard links")

    monkeypatch.setattr(Path, "hardlink_to", winner_lands_then_no_hard_links)
    assert h.data.table(TABLE, BUILD).read_bytes() == winner
    assert _tree(h.cache) == {f"tables/{BUILD}/{TABLE}.csv"}


# ─── fix round 1: rows that cannot be dict[str, str] without loss ────────────


def _cached(h: Harness, body: bytes) -> None:
    final = h.data.table_path(TABLE, BUILD)
    final.parent.mkdir(parents=True)
    final.write_bytes(body)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        pytest.param(
            b"ID,Field,Field\n1,a,b\n", "column names repeat", id="constructed-dup-header"
        ),
        pytest.param(
            b"ID,Name\n1,ok\n2,\xff\xfe\n",
            "line 3, byte offset 15: not UTF-8",
            id="constructed-invalid-utf8",
        ),
        pytest.param(
            b"ID,Name\n1,ok\n2," + b"x" * (csv.field_size_limit() + 1) + b"\n",
            "line 3: field larger",
            id="constructed-field-over-the-csv-limit",
        ),
        pytest.param(b'ID,Name\n1,"a"b\n', "line 2: ", id="constructed-bad-quoting"),
        pytest.param(b"ID,Name\n1\n", "1 fields", id="constructed-short-row"),
    ],
)
def test_rows_raise_malformed_table(
    make: Callable[..., Harness], body: bytes, message: str
) -> None:
    h = make()
    _cached(h, body)
    with pytest.raises(MalformedTable, match=message):
        list(h.data.rows(TABLE, BUILD))
    assert h.data.table_path(TABLE, BUILD).read_bytes() == body, "the cached file stays as it is"


# ─── fix round 2 ─────────────────────────────────────────────────────────────


class _Chunks(httpx.SyncByteStream):
    """An unread body delivered in the given pieces, counting how many were taken."""

    def __init__(self, pieces: list[bytes]) -> None:
        self.pieces = pieces
        self.taken = 0

    def __iter__(self) -> Iterator[bytes]:
        for piece in self.pieces:
            self.taken += 1
            yield piece


GZIP_CSV_HEADERS = {**CSV_HEADERS, "content-encoding": "gzip"}


def test_constructed_two_member_gzip_body_is_refused_not_cached_truncated(
    make: Callable[..., Harness],
) -> None:
    wire = gzip.compress(CSV_BYTES[:2000]) + gzip.compress(CSV_BYTES[2000:])
    assert gzip.decompress(wire) == CSV_BYTES
    h = make(lambda request: httpx.Response(200, headers=GZIP_CSV_HEADERS, stream=_Chunks([wire])))
    with pytest.raises(UnexpectedResponse, match="after the end of the gzip body"):
        h.data.table(TABLE, BUILD)
    assert len(h.requests) == 1, "not retried"
    assert _tree(h.cache) == set()


def test_constructed_junk_after_the_gzip_body_is_refused_on_the_first_chunk_past_the_end(
    make: Callable[..., Harness],
) -> None:
    junk = [b"J" * 65536] * 64  # constructed: 4 MiB that must never be read, let alone kept
    body = _Chunks([gzip.compress(CSV_BYTES), *junk])
    h = make(lambda request: httpx.Response(200, headers=GZIP_CSV_HEADERS, stream=body))
    with pytest.raises(UnexpectedResponse, match="after the end of the gzip body"):
        h.data.table(TABLE, BUILD)
    assert body.taken == 2, "refused on the first chunk after the end, not after reading it all"
    assert _tree(h.cache) == set()


def test_constructed_one_deadline_covers_every_attempt_and_the_backoff(
    make: Callable[..., Harness],
) -> None:
    clock = [0.0]

    def slow_failure(request: httpx.Request) -> httpx.Response:
        clock[0] += 400.0  # constructed: each attempt burns 400 s and then fails
        return httpx.Response(503)

    h = make(slow_failure, max_attempts=10, monotonic=lambda: clock[0], download_deadline=1000.0)
    with pytest.raises(SourceUnavailable, match="deadline") as caught:
        h.data.table(TABLE, BUILD)
    assert len(h.requests) == 3, "attempts stop when the download's one deadline is spent"
    assert caught.value.attempts == 3
    assert _tree(h.cache) == set()


@pytest.mark.parametrize("value", ["\u00b2", "\u0663", "1e9", "-5", ""])
def test_constructed_hostile_content_length_never_escapes_as_value_error(
    make: Callable[..., Harness], value: str
) -> None:
    def hostile(request: httpx.Request) -> httpx.Response:
        response = httpx.Response(200, headers=CSV_HEADERS, stream=_Chunks([CSV_BYTES]))
        response.headers["content-length"] = value
        return response

    h = make(hostile)
    # Not a number we can compare, so the streaming cap is what bounds the body.
    assert h.data.table(TABLE, BUILD).read_bytes() == CSV_BYTES


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX errno semantics")
@pytest.mark.parametrize(
    ("code", "expected"),
    [
        pytest.param(errno.EACCES, PermissionError, id="constructed-EACCES"),
        pytest.param(errno.ENOSPC, OSError, id="constructed-ENOSPC"),
        pytest.param(errno.EMLINK, OSError, id="constructed-EMLINK"),
    ],
)
def test_link_errors_that_do_not_mean_unsupported_are_raised_as_themselves(
    make: Callable[..., Harness],
    monkeypatch: pytest.MonkeyPatch,
    code: int,
    expected: type[OSError],
) -> None:
    def fails(self: Path, target: Path) -> None:
        raise OSError(code, "constructed")

    monkeypatch.setattr(Path, "hardlink_to", fails)
    h = make()
    with pytest.raises(expected) as caught:
        h.data.table(TABLE, BUILD)
    assert not isinstance(caught.value, CacheLocationError)
    assert caught.value.errno == code
    assert _tree(h.cache) == set()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows publishes by rename instead")
@pytest.mark.parametrize(
    "code", [errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS], ids=lambda c: f"errno{c}"
)
def test_constructed_every_unsupported_errno_is_the_hard_link_refusal(
    make: Callable[..., Harness], monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    def unsupported(self: Path, target: Path) -> None:
        raise OSError(code, "constructed")

    monkeypatch.setattr(Path, "hardlink_to", unsupported)
    h = make()
    with pytest.raises(CacheLocationError, match="does not support hard links"):
        h.data.table(TABLE, BUILD)
    assert h.requests == []


# ─── PR threads: the Windows publish path, graded on any machine ─────────────
#
# `gamedata._WINDOWS` selects the branch (pathlib reads os.name itself, so that
# cannot be patched). Path.rename is given Windows semantics: it refuses an
# existing target. The link error is Windows-shaped: CPython's PC/errmap.h maps
# ERROR_INVALID_FUNCTION, and every code it does not list, to EINVAL.


def _as_windows(
    monkeypatch: pytest.MonkeyPatch,
    *,
    before_link: Callable[[Path], None] | None = None,
    before_rename: Callable[[Path], None] | None = None,
    rename_error: OSError | None = None,
) -> list[Path]:
    renamed: list[Path] = []
    real_rename = Path.rename

    def link_unsupported(self: Path, target: Path) -> None:
        if before_link is not None:
            before_link(self)
        raise OSError(errno.EINVAL, "constructed: Incorrect function (ERROR_INVALID_FUNCTION)")

    def windows_rename(self: Path, target: Path) -> Path:
        target = Path(target)
        if before_rename is not None:
            before_rename(target)
        if rename_error is not None:
            raise rename_error
        if target.exists():
            raise FileExistsError(errno.EEXIST, "constructed: Windows rename refuses", str(target))
        renamed.append(target)
        return real_rename(self, target)

    monkeypatch.setattr(gamedata, "_WINDOWS", True)
    monkeypatch.setattr(Path, "hardlink_to", link_unsupported)
    monkeypatch.setattr(Path, "rename", windows_rename)
    return renamed


def test_constructed_windows_unsupported_link_and_free_name_publishes_once_by_rename(
    make: Callable[..., Harness], monkeypatch: pytest.MonkeyPatch
) -> None:
    renamed = _as_windows(monkeypatch)
    h = make()
    final = h.data.table_path(TABLE, BUILD)

    for _ in range(3):
        assert h.data.table(TABLE, BUILD).read_bytes() == CSV_BYTES
    assert len(h.requests) == 1, "published once, then a cache hit; no location is refused here"
    assert renamed == [final, final.with_name(final.name + ".json")]
    assert _tree(h.cache) == {f"tables/{BUILD}/{TABLE}.csv", f"tables/{BUILD}/{TABLE}.csv.json"}
    sidecar = h.data.sidecar(TABLE, BUILD)
    assert sidecar is not None
    assert sidecar.sha256 == hashlib.sha256(CSV_BYTES).hexdigest()


@pytest.mark.parametrize("window", ["before_link", "before_rename"])
def test_constructed_windows_unsupported_link_and_taken_name_keeps_the_existing_bytes(
    make: Callable[..., Harness], monkeypatch: pytest.MonkeyPatch, window: str
) -> None:
    winner = b"ID\nwinner\n"
    h = make()
    final = h.data.table_path(TABLE, BUILD)

    def land(path: Path) -> None:
        if path == final and not final.exists():
            final.write_bytes(winner)

    if window == "before_link":
        renamed = _as_windows(monkeypatch, before_link=land)
    else:
        renamed = _as_windows(monkeypatch, before_rename=land)
    assert h.data.table(TABLE, BUILD).read_bytes() == winner, "the existing file is returned (L5)"
    assert renamed == [], "nothing was renamed onto a taken name"
    assert _tree(h.cache) == {f"tables/{BUILD}/{TABLE}.csv"}, "no temp file, no sidecar for it"
    assert len(h.requests) == 1


def test_constructed_windows_rename_failing_too_is_raised_as_itself(
    make: Callable[..., Harness], monkeypatch: pytest.MonkeyPatch
) -> None:
    _as_windows(monkeypatch, rename_error=PermissionError(errno.EACCES, "constructed"))
    h = make()
    with pytest.raises(PermissionError) as caught:
        h.data.table(TABLE, BUILD)
    assert not isinstance(caught.value, CacheLocationError)
    assert isinstance(caught.value.__cause__, OSError)
    assert caught.value.__cause__.errno == errno.EINVAL, "chained to the link failure"
    assert _tree(h.cache) == set()


@pytest.mark.skipif(sys.platform == "win32", reason="the POSIX branch")
def test_constructed_posix_einval_from_link_is_not_mistaken_for_no_hard_links(
    make: Callable[..., Harness], monkeypatch: pytest.MonkeyPatch
) -> None:
    real_link = Path.hardlink_to
    h = make()
    final = h.data.table_path(TABLE, BUILD)

    def fails_at_publish(self: Path, target: Path) -> None:
        if self != final:
            return real_link(self, target)  # the up-front probe succeeds
        raise OSError(errno.EINVAL, "constructed")

    def never(self: Path, target: Path) -> Path:
        raise AssertionError("POSIX rename replaces its target; it must not publish a table")

    monkeypatch.setattr(Path, "hardlink_to", fails_at_publish)
    monkeypatch.setattr(Path, "rename", never)
    with pytest.raises(OSError) as caught:
        h.data.table(TABLE, BUILD)
    assert not isinstance(caught.value, CacheLocationError)
    assert caught.value.errno == errno.EINVAL
    assert _tree(h.cache) == set()


# ─── PR threads: a naive timestamp in the builds meta file ───────────────────


def test_constructed_naive_timestamp_in_the_builds_meta_is_a_miss_not_a_crash(
    make: Callable[..., Harness],
) -> None:
    h = make()
    h.data.builds()
    meta_path = h.cache / "builds.json.meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["fetched_at"] = "2026-09-21T13:00:00"  # constructed: hand-edited, no zone
    meta_path.write_text(json.dumps(meta), encoding="utf-8")

    assert list(h.data.builds()) == list(json.loads(BUILDS_BYTES))
    assert len(h.requests) == 2, "one refetch"
    repaired = json.loads(meta_path.read_text(encoding="utf-8"))
    assert datetime.fromisoformat(repaired["fetched_at"]).tzinfo is not None

    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    build = h.data.resolve_build(FakeFlavor("wow_classic_beta", OTHER_BUILD))
    assert build.version == OTHER_BUILD
    assert len(h.requests) == 3
