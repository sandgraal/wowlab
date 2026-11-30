"""`wowlab names fetch` (M18-02), and where `doctor` and `char list
--summary` name it.

The install is the captured tree `fixtures/macos-70058/` (version
1.60.1.70058) copied into `tmp_path` with its flavor folder named as its
provenance row says (`_classic_beta_`). wago.tools is replayed from
`fixtures/wago/` (ADR-0012): the listing of 2026-09-30, which lists that
version, and the recordings of `ChrClasses` and `ChrRaces` for it. The
other two name tables exist only as committed subsets, so a test that needs
them cached places them in the cache itself (`constructed`, as labelled).
Also constructed, as labelled: a second flavor (the launch capture
`fixtures/macos-70888/` beside it, its `.build.info` row added), a cached
table with other bytes, a 400 for a table (the recorded 400 body of
another table) and a 503. The user data directory is redirected into
`tmp_path`; nothing reads or writes a real install and no request leaves
the process.
"""

# ruff: noqa: F811  (fixtures imported from test_cli are requested by name)
from __future__ import annotations

import gzip
import json
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
from test_cli import (
    idle,  # noqa: F401  (autouse: no client in the process table)
    run,
    user_data,  # noqa: F401  (autouse: the user data directory in tmp_path)
)

from wowlab_core import cli, gamedata, install
from wowlab_core.gamedata import GameData, WagoSource

FIXTURES = Path(__file__).resolve().parent / "fixtures"
EARLY = FIXTURES / "macos-70058"
LAUNCH = FIXTURES / "macos-70888"
CLASSIC = FIXTURES / "macos"
WAGO = FIXTURES / "wago"
FLAVOR = "_classic_beta_"  # the provenance rows' flavor folders; tests may name them (L6)
FOREVER = "_forever_"
VERSION = "1.60.1.70058"
LAUNCH_VERSION = "1.60.1.70888"  # not in the 2026-09-30 listing
CLASSIC_VERSION = "1.60.1.69913"
RECORDED = ("ChrClasses", "ChrRaces")  # recorded whole for VERSION
SUBSETS = ("ChrSpecialization", "SkillLine")  # committed only as subsets
ALL = ("ChrRaces", "ChrClasses", "ChrSpecialization", "SkillLine")
ART = ("UiTextureAtlas", "UiTextureAtlasMember", "LoadingScreens", "FactionGroup")
"""M23-06: the tables the art from the game folder is found through, which
`names fetch` downloads after the name tables. No recording of them is
committed for VERSION, so the replay answers each with a `constructed`
two-line table (`_art_csv`)."""
COMMAND = "wowlab names fetch"

Handler = Callable[[httpx.Request], httpx.Response]


def _art_csv(table: str) -> bytes:
    """Constructed: a table of the right name with one row."""
    return f"ID,{table}Column\n1,2\n".encode()


def _table_response(table: str, build: str, content: bytes | None = None) -> httpx.Response:
    name = f"{table}.{build}.csv"
    return httpx.Response(
        200,
        headers={
            "content-type": "text/csv; charset=UTF-8",
            "content-disposition": f"attachment; filename=\"{name}\"; filename*=UTF-8''{name}",
        },
        content=(WAGO / name).read_bytes() if content is None else content,
    )


def _recorded(request: httpx.Request) -> httpx.Response:
    """wago.tools as the recordings show it (fixture index rows)."""
    if request.url.path == "/api/builds":
        body = gzip.decompress((WAGO / "builds.2026-09-30.json.gz").read_bytes())
        return httpx.Response(200, headers={"content-type": "application/json"}, content=body)
    build = request.url.params.get("build")
    for table in RECORDED:
        if request.url.path == f"/db2/{table}/csv" and build == VERSION:
            return _table_response(table, VERSION)
    for table in ART:
        if request.url.path == f"/db2/{table}/csv" and build == VERSION:
            return _table_response(table, VERSION, _art_csv(table))
    return httpx.Response(
        404,
        headers={"content-type": "text/html; charset=utf-8"},
        content=(WAGO / "ChrClasses.1.60.1.1.404.html").read_bytes(),
    )


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch, user_data: Path) -> list[httpx.Request]:
    return _replay(monkeypatch, user_data, _recorded)


def _replay(
    monkeypatch: pytest.MonkeyPatch, user_data: Path, answer: Handler
) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return answer(request)

    @contextmanager
    def fake() -> Iterator[GameData]:
        source = WagoSource(transport=httpx.MockTransport(handler), sleep=lambda _: None)
        try:
            yield GameData(source, cache_dir=user_data / "gamedata")
        finally:
            source.close()

    monkeypatch.setattr(cli, "_open_gamedata", fake)
    return seen


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(EARLY / ".build.info", root / ".build.info")
    shutil.copytree(EARLY / "forever", root / FLAVOR)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.delenv(install.ENV_FLAVOR, raising=False)
    monkeypatch.chdir(tmp_path)
    return root


@pytest.fixture
def two(root: Path) -> Path:
    """Constructed: the launch capture beside the early one."""
    head, *rows = (EARLY / ".build.info").read_bytes().splitlines(keepends=True)
    launch_head, launch_row = (LAUNCH / ".build.info").read_bytes().splitlines(keepends=True)
    assert launch_head == head
    (root / ".build.info").write_bytes(b"".join([head, *rows, launch_row]))
    shutil.copytree(LAUNCH / "forever", root / FOREVER)
    return root


def _cache(user_data: Path, build: str = VERSION) -> Path:
    folder = user_data / "gamedata" / "tables" / build
    assert gamedata.default_cache_dir() == user_data / "gamedata"
    return folder


def _place_subsets(user_data: Path) -> Path:
    """Constructed: the two subset recordings placed in the cache."""
    folder = _cache(user_data)
    folder.mkdir(parents=True, exist_ok=True)
    for table in SUBSETS:
        shutil.copy2(WAGO / f"{table}.{VERSION}.subset.csv", folder / f"{table}.csv")
    return folder


def _place_all(user_data: Path) -> None:
    """Constructed: all four name tables and the art tables placed in the cache."""
    folder = _place_subsets(user_data)
    for table in RECORDED:
        shutil.copy2(WAGO / f"{table}.{VERSION}.csv", folder / f"{table}.csv")
    for table in ART:
        (folder / f"{table}.csv").write_bytes(_art_csv(table))


def _fetch(*args: str) -> tuple[int, cli.NamesFetchReport]:
    result = run("names", "fetch", "--json", *args)
    assert result.exit_code in (0, 1), (result.stdout, result.stderr, result.exception)
    return result.exit_code, cli.NamesFetchReport.model_validate_json(result.stdout)


def _statuses(report: cli.NamesFetchReport, folder: str = FLAVOR) -> dict[str, str]:
    (row,) = [f for f in report.flavors if f.folder == folder]
    return {t.table: t.status for t in row.tables}


def _all_tables_asked(requests: list[httpx.Request]) -> list[str]:
    return [r.url.path.split("/")[2] for r in requests if r.url.path.startswith("/db2/")]


def _tables_asked(requests: list[httpx.Request]) -> list[str]:
    """The name tables asked for (the art tables are `_art_asked`)."""
    return [t for t in _all_tables_asked(requests) if t not in ART]


def _art_asked(requests: list[httpx.Request]) -> list[str]:
    return [t for t in _all_tables_asked(requests) if t in ART]


# ─── names fetch ─────────────────────────────────────────────────────────────


def test_fetches_only_the_missing_tables_one_request_each_constructed(
    root: Path, user_data: Path, requests: list[httpx.Request]
) -> None:
    folder = _place_subsets(user_data)
    before = {t: (folder / f"{t}.csv").stat().st_mtime_ns for t in SUBSETS}
    code, report = _fetch()
    assert code == 0
    assert _statuses(report) == {
        "ChrRaces": "fetched",
        "ChrClasses": "fetched",
        "ChrSpecialization": "cached",
        "SkillLine": "cached",
    }
    # Two name tables and the four art tables (M23-06), all missing.
    assert report.fetched == 2 + len(ART)
    # One request per missing table, the full build string its only parameter.
    assert sorted(_tables_asked(requests)) == sorted(RECORDED)
    assert _art_asked(requests) == list(ART)
    assert len(requests) == 2 + len(ART)
    for r in requests:
        assert dict(r.url.params) == {"build": VERSION}
    for table in RECORDED:
        cached = folder / f"{table}.csv"
        assert cached.read_bytes() == (WAGO / f"{table}.{VERSION}.csv").read_bytes()
    for table in SUBSETS:
        assert (folder / f"{table}.csv").stat().st_mtime_ns == before[table]
        assert (folder / f"{table}.csv").read_bytes() == (
            WAGO / f"{table}.{VERSION}.subset.csv"
        ).read_bytes()


def test_a_second_run_makes_no_request_constructed(
    root: Path, user_data: Path, requests: list[httpx.Request]
) -> None:
    _place_subsets(user_data)
    assert _fetch()[0] == 0
    requests.clear()
    code, report = _fetch()
    assert code == 0 and report.fetched == 0
    assert set(_statuses(report).values()) == {"cached"}
    assert requests == []
    text = run("names", "fetch")
    assert text.exit_code == 0
    assert text.stdout == f"Names for {FLAVOR} ({VERSION}): already downloaded; nothing fetched.\n"
    assert requests == []


def test_a_cached_table_is_never_replaced_constructed(
    root: Path, user_data: Path, requests: list[httpx.Request]
) -> None:
    """L5: a file under the table's name is left as it is, whatever it holds."""
    folder = _place_subsets(user_data)
    other = b"ID,Name_lang\n1,constructed\n"
    (folder / "ChrClasses.csv").write_bytes(other)
    code, report = _fetch()
    assert code == 0
    assert _statuses(report)["ChrClasses"] == "cached"
    assert (folder / "ChrClasses.csv").read_bytes() == other
    assert _tables_asked(requests) == ["ChrRaces"]


def test_text_says_what_was_downloaded_in_the_players_words_constructed(
    root: Path, user_data: Path, requests: list[httpx.Request]
) -> None:
    _place_subsets(user_data)
    result = run("names", "fetch")
    assert result.exit_code == 0, result.stderr
    assert " ".join(result.stdout.split()) == (
        f"Names for {FLAVOR} ({VERSION}): downloaded the names of races and classes; "
        "the names of specs and professions were already here. "
        "Also downloaded the tables wowlab needs to find art in your game folder."
    )


def test_a_version_the_source_does_not_list_is_asked_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, requests: list[httpx.Request]
) -> None:
    """The launch capture `fixtures/macos-70888/` (1.60.1.70888, which the
    2026-09-30 listing does not hold): one table request and the listing,
    and no request for the other three tables."""
    root = tmp_path / "launch"
    root.mkdir()
    shutil.copy2(LAUNCH / ".build.info", root / ".build.info")
    shutil.copytree(LAUNCH / "forever", root / FOREVER)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.delenv(install.ENV_FLAVOR, raising=False)
    code, report = _fetch()
    assert code == 1
    assert set(_statuses(report, FOREVER).values()) == {"not_published"}
    assert len(_tables_asked(requests)) == 1
    assert [r.url.path for r in requests].count("/api/builds") == 1
    assert report.fetched == 0
    requests.clear()
    result = run("names", "fetch")
    assert result.exit_code == 1
    flat = " ".join(result.stdout.split())
    assert flat.startswith(
        f"Names for {FOREVER} ({LAUNCH_VERSION}): the names of races, classes, specs and "
        "professions could not be downloaded."
    )
    assert "is not published by the game data source" in flat
    assert flat.count("not published") == 1  # one reason, said once


def test_a_table_the_source_lacks_for_a_listed_version_is_not_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, requests: list[httpx.Request]
) -> None:
    """The captured tree of `fixtures/macos/` (1.60.1.69913, listed, with no
    table recorded for it: each answers the recorded 404)."""
    root = tmp_path / "classic"
    root.mkdir()
    shutil.copy2(CLASSIC / ".build.info", root / ".build.info")
    shutil.copytree(CLASSIC / "forever", root / FLAVOR)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.delenv(install.ENV_FLAVOR, raising=False)
    code, report = _fetch()
    assert code == 1
    assert set(_statuses(report).values()) == {"not_published"}
    assert _tables_asked(requests) == list(ALL)
    cached = gamedata.default_cache_dir() / "tables" / CLASSIC_VERSION
    assert list(cached.glob("*.csv")) == []  # nothing cached


def test_a_table_the_build_lacks_does_not_stop_the_others_constructed(
    root: Path, user_data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/db2/ChrRaces/csv":
            return httpx.Response(
                400,
                headers={"content-type": "application/json"},
                content=(WAGO / f"TraitSubTree.{VERSION}.400.json").read_bytes(),
            )
        return _recorded(request)

    seen = _replay(monkeypatch, user_data, answer)
    _place_subsets(user_data)
    code, report = _fetch()
    assert code == 1
    assert _statuses(report)["ChrRaces"] == "not_published"
    assert _statuses(report)["ChrClasses"] == "fetched"
    assert not (_cache(user_data) / "ChrRaces.csv").exists()
    assert sorted(_tables_asked(seen)) == sorted(RECORDED)


def test_an_unreachable_source_stops_every_later_download_constructed(
    two: Path, user_data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _replay(
        monkeypatch,
        user_data,
        lambda _r: httpx.Response(503, headers={"content-type": "text/plain"}, content=b""),
    )
    code, report = _fetch()
    assert code == 1
    statuses = [t.status for f in report.flavors for t in f.tables]
    assert statuses[0] == "error"
    assert set(statuses[1:]) == {"not_tried"}
    # One table, retried by the client's own policy; nothing after it.
    assert set(_tables_asked(seen)) == {ALL[0]}
    assert not (user_data / "gamedata" / "tables" / VERSION / f"{ALL[0]}.csv").exists()


def test_each_flavor_is_fetched_for_its_own_version_constructed(
    two: Path, user_data: Path, requests: list[httpx.Request]
) -> None:
    _place_subsets(user_data)
    code, report = _fetch()
    assert code == 1  # the launch version is not in the 2026-09-30 listing
    assert [(f.folder, f.version) for f in report.flavors] == [
        (FLAVOR, VERSION),
        (FOREVER, LAUNCH_VERSION),
    ]
    assert set(_statuses(report, FLAVOR).values()) <= {"fetched", "cached"}
    assert set(_statuses(report, FOREVER).values()) == {"not_published"}
    assert {r.url.params.get("build") for r in requests if r.url.path.startswith("/db2/")} == {
        VERSION,
        LAUNCH_VERSION,
    }


def test_flavor_option_limits_it_to_one_constructed(
    two: Path, user_data: Path, requests: list[httpx.Request]
) -> None:
    _place_subsets(user_data)
    code, report = _fetch("--flavor", FLAVOR)
    assert code == 0
    assert [f.folder for f in report.flavors] == [FLAVOR]
    assert {r.url.params.get("build") for r in requests if r.url.path.startswith("/db2/")} == {
        VERSION
    }


# ─── the art tables (M23-06) ─────────────────────────────────────────────────


def test_the_art_tables_are_the_ones_install_art_reads_beyond_the_names() -> None:
    assert gamedata.ART_TABLES == ART
    assert not set(ART) & set(gamedata.NAME_TABLES)


def test_the_art_tables_are_downloaded_after_the_names_and_kept_constructed(
    root: Path, user_data: Path, requests: list[httpx.Request]
) -> None:
    _place_subsets(user_data)
    code, report = _fetch()
    assert code == 0
    (row,) = report.flavors
    assert [(t.table, t.status) for t in row.art_tables] == [(t, "fetched") for t in ART]
    for table in ART:
        assert (_cache(user_data) / f"{table}.csv").read_bytes() == _art_csv(table)
    # The art tables come after every name table.
    asked = _all_tables_asked(requests)
    assert asked.index(ART[0]) > max(asked.index(t) for t in RECORDED)
    # `art fill` reads them from the cache, as the name tables are read.
    assert list(gamedata.cached_rows("FactionGroup", VERSION) or []) == [
        {"ID": "1", "FactionGroupColumn": "2"}
    ]
    requests.clear()
    _, again = _fetch()
    assert {t.status for t in again.flavors[0].art_tables} == {"cached"}
    assert requests == []


def test_art_tables_the_source_lacks_do_not_fail_the_names_constructed(
    root: Path, user_data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The name tables are all there; the source answers the art tables
    with the recorded 400 of another table: the run still exits 0, and the
    text says once that the art tables could not be downloaded."""

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.split("/")[2:3] and request.url.path.split("/")[2] in ART:
            return httpx.Response(
                400,
                headers={"content-type": "application/json"},
                content=(WAGO / f"TraitSubTree.{VERSION}.400.json").read_bytes(),
            )
        return _recorded(request)

    _replay(monkeypatch, user_data, answer)
    folder = _place_subsets(user_data)
    for table in RECORDED:
        shutil.copy2(WAGO / f"{table}.{VERSION}.csv", folder / f"{table}.csv")
    code, report = _fetch()
    assert code == 0
    assert {t.status for t in report.flavors[0].art_tables} == {"not_published"}
    result = run("names", "fetch")
    assert result.exit_code == 0
    lines = result.stdout.splitlines()
    assert lines[0] == f"Names for {FLAVOR} ({VERSION}): already downloaded; nothing fetched."
    flat = " ".join(result.stdout.split())
    assert (
        "Some of the tables wowlab needs to find art in your game folder could not be downloaded"
        in flat
    )
    assert flat.count("is not published") <= 1  # one reason, not one per table


def test_no_art_table_is_asked_when_the_source_is_unreachable_constructed(
    root: Path, user_data: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = _replay(monkeypatch, user_data, lambda _: httpx.Response(503))
    code, report = _fetch()
    assert code == 1
    assert {t.status for t in report.flavors[0].art_tables} == {"not_tried"}
    assert _art_asked(seen) == []


def test_help_names_the_json_model() -> None:
    assert "NamesFetchReport" in (cli.names_fetch.__doc__ or "")


# ─── doctor and char list --summary name it ──────────────────────────────────


def _doctor() -> cli.DoctorReport:
    result = run("doctor", "--json")
    assert result.exit_code in (0, 1), (result.stdout, result.stderr, result.exception)
    return cli.DoctorReport.model_validate_json(result.stdout)


def test_doctor_names_the_command_when_a_table_is_missing(
    root: Path, user_data: Path, requests: list[httpx.Request]
) -> None:
    (f,) = _doctor().flavors
    assert f.names_missing == list(ALL)
    assert f.names_command == COMMAND
    text = " ".join(run("doctor").stdout.split())
    assert (
        "Names: wowlab shows ids for races, classes, specs and professions until you "
        f"download their names once per game version: run `{COMMAND}`."
    ) in text
    assert requests == []  # doctor reads the cache only


def test_doctor_says_nothing_about_names_once_they_are_here_constructed(
    root: Path, user_data: Path, requests: list[httpx.Request]
) -> None:
    _place_all(user_data)
    (f,) = _doctor().flavors
    assert f.names_missing == [] and f.names_command is None
    assert "Names:" not in run("doctor").stdout
    assert requests == []


def test_doctor_carries_the_callers_root(
    root: Path, user_data: Path, requests: list[httpx.Request]
) -> None:
    result = run("doctor", "--json", "--root", str(root))
    report = cli.DoctorReport.model_validate_json(result.stdout)
    (f,) = report.flavors
    assert f.names_command is not None and str(root) in f.names_command
    assert f.names_command.startswith(COMMAND + " --root ")


def _summary(*args: str) -> tuple[cli.CharSummaryReport, str]:
    done = run("char", "list", "--summary", "--json", *args)
    text = run("char", "list", "--summary", *args)
    return cli.CharSummaryReport.model_validate_json(done.stdout), text.stdout


def test_summary_names_the_command_when_names_are_missing(
    root: Path, user_data: Path, requests: list[httpx.Request]
) -> None:
    report, text = _summary()
    assert [(n.flavor, n.version, n.tables, n.command) for n in report.names_missing] == [
        (FLAVOR, VERSION, list(ALL), COMMAND)
    ]
    assert (
        "Names: wowlab shows ids for races, classes, specs and professions until you "
        f"download their names once per game version: run `{COMMAND}`."
    ) in " ".join(text.split())
    assert requests == []


def test_summary_names_only_what_is_missing_constructed(
    root: Path, user_data: Path, requests: list[httpx.Request]
) -> None:
    _place_subsets(user_data)
    report, text = _summary()
    assert [n.tables for n in report.names_missing] == [["ChrRaces", "ChrClasses"]]
    assert "shows ids for races and classes until" in " ".join(text.split())
    _place_all(user_data)
    report, text = _summary()
    assert report.names_missing == []
    assert "Names:" not in text
    assert json.loads(run("char", "list", "--summary", "--json").stdout)["names_missing"] == []
    assert requests == []


@pytest.mark.parametrize(
    ("cell", "words"),
    [(b"", "has no version in it"), (b"1.60.1", "not a full build string")],
    ids=["no_version_constructed", "short_version_constructed"],
)
def test_a_version_it_cannot_use_is_said_and_nothing_is_asked(
    root: Path, requests: list[httpx.Request], cell: bytes, words: str
) -> None:
    """Constructed: the version cell of `.build.info` emptied or cut short."""
    info = root / ".build.info"
    data = info.read_bytes()
    assert data.count(VERSION.encode()) == 1
    info.write_bytes(data.replace(VERSION.encode(), cell))
    code, report = _fetch()
    assert code == 1
    (row,) = report.flavors
    assert row.tables == [] and row.detail is not None and words in row.detail
    assert row.status == ("no_version" if cell == b"" else "installed")
    assert requests == []
    result = run("names", "fetch")
    assert result.exit_code == 1
    flat = " ".join(result.stdout.split())
    assert flat.startswith(f"Names for {FLAVOR}") and "not downloaded, because" in flat
    assert words in flat


# ─── a folder with no game version (M18-07) ──────────────────────────────────

LEFTOVER = "_leftover_beta_"  # constructed: a folder a beta left behind
LEFTOVER_PRODUCT = b"wow_leftover_beta"


def _leftover(root: Path, case: str) -> None:
    """Constructed: a second flavor folder holding only a `.flavor.info`,
    beside the captured one, whose game version cannot be read: its product
    has no `.build.info` row (`no_row`), its `.flavor.info` names no product
    (`no_product`), or its row's Version cell is blank (`blank_version`, the
    captured row copied with the product swapped and the version cut)."""
    folder = root / LEFTOVER
    folder.mkdir()
    head = (EARLY / "forever" / ".flavor.info").read_bytes().split(b"\n", 1)[0]
    product = b"" if case == "no_product" else LEFTOVER_PRODUCT
    (folder / ".flavor.info").write_bytes(head + b"\n" + product + b"\n")
    if case == "blank_version":
        info = root / ".build.info"
        data = info.read_bytes()
        rows = data.splitlines(keepends=True)
        (row,) = [r for r in rows[1:] if VERSION.encode() in r]
        added = row.replace(b"|" + VERSION.encode() + b"|", b"||").replace(
            b"|wow_classic_beta\n", b"|" + LEFTOVER_PRODUCT + b"\n"
        )
        assert added != row and LEFTOVER_PRODUCT in added
        info.write_bytes(data + added)


LEFTOVER_CASES = pytest.mark.parametrize(
    ("case", "words"),
    [
        ("no_row", ".build.info has no row for product wow_leftover_beta"),
        ("no_product", "gives no product code"),
        ("blank_version", "has no version in it"),
    ],
    ids=["no_row_constructed", "no_product_constructed", "blank_version_constructed"],
)


@LEFTOVER_CASES
def test_a_folder_with_no_version_is_kept_in_json_as_no_version(
    root: Path, user_data: Path, requests: list[httpx.Request], case: str, words: str
) -> None:
    _leftover(root, case)
    _place_subsets(user_data)
    code, report = _fetch()
    assert code == 0
    by_folder = {f.folder: f for f in report.flavors}
    assert set(by_folder) == {FLAVOR, LEFTOVER}
    left = by_folder[LEFTOVER]
    assert left.status == "no_version"
    assert left.version is None and left.tables == []
    assert left.detail is not None and words in left.detail
    assert by_folder[FLAVOR].status == "installed"
    assert set(_statuses(report).values()) == {"fetched", "cached"}
    # Nothing is requested for the leftover folder: every request is the
    # installed version's.
    assert sorted(_tables_asked(requests)) == sorted(RECORDED)
    assert {r.url.params.get("build") for r in requests} == {VERSION}
    raw = json.loads(run("names", "fetch", "--json").stdout)
    assert [f["status"] for f in raw["flavors"] if f["folder"] == LEFTOVER] == ["no_version"]


@LEFTOVER_CASES
def test_a_folder_with_no_version_is_left_out_of_text_and_exit_code(
    root: Path, user_data: Path, requests: list[httpx.Request], case: str, words: str
) -> None:
    _leftover(root, case)
    _place_all(user_data)
    result = run("names", "fetch")
    assert result.exit_code == 0, (result.stdout, result.stderr)
    flat = " ".join(result.stdout.split())
    assert flat == f"Names for {FLAVOR} ({VERSION}): already downloaded; nothing fetched."
    assert LEFTOVER not in result.stdout + result.stderr
    assert words not in result.stdout
    assert requests == []


@LEFTOVER_CASES
def test_a_missing_table_still_fails_beside_a_folder_with_no_version(
    root: Path, user_data: Path, monkeypatch: pytest.MonkeyPatch, case: str, words: str
) -> None:
    """Constructed: the source answers 503, so the installed flavor's tables
    stay missing; the exit code is that flavor's, and the leftover folder
    is still not shown."""
    _leftover(root, case)
    _replay(monkeypatch, user_data, lambda _: httpx.Response(503))
    result = run("names", "fetch")
    assert result.exit_code == 1
    assert f"Names for {FLAVOR} ({VERSION})" in " ".join(result.stdout.split())
    assert LEFTOVER not in result.stdout


@LEFTOVER_CASES
def test_a_named_folder_with_no_version_still_says_why(
    root: Path, user_data: Path, requests: list[httpx.Request], case: str, words: str
) -> None:
    """With --flavor naming the leftover folder there is no installed game
    to fetch for: its line is the answer, and the run exits 1."""
    _leftover(root, case)
    result = run("names", "fetch", "--flavor", LEFTOVER)
    assert result.exit_code == 1
    flat = " ".join(result.stdout.split())
    assert flat.startswith(f"Names for {LEFTOVER}: not downloaded, because")
    assert words in flat
    code, report = _fetch("--flavor", LEFTOVER)
    assert code == 1
    assert [f.status for f in report.flavors] == ["no_version"]
    assert requests == []
