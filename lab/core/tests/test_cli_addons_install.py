"""`wowlab addons install`, `addons update` and `addons pin` (M25-25, ADR-0043 (5), (6)).

Run on the captured install `fixtures/macos/` copied into `tmp_path`, with a
`Questie` folder added whose TOC names its GitHub repository (constructed,
as in `test_cli_addons_updates.py`). GitHub answers through a stand-in for
urllib's https handler: the release list is the recorded reply
(`fixtures/github/Questie--Questie.2026-12-01.json`) with its newest zip's
`size` and `digest` replaced by those of a constructed archive, which the
stand-in serves at the recorded download address (constructed: no byte of
a real release is in the repository). Every socket is refused; the user's
folders, the snapshot store among them, are redirected into `tmp_path`, and
the process table holds no client. Nothing reads a real install or writes
to one.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import socket
import urllib.request
import urllib.response
import zipfile
from email.message import Message
from pathlib import Path
from typing import Any, cast

import platformdirs
import pytest
from _user_dirs import redirect_user_dirs
from test_cli import (
    _running,
    idle,  # noqa: F401  (autouse: no client in the process table)
)
from typer.testing import CliRunner

from wowlab_core import addonarchive, addongithub, addonmanager, cli, guard, install

FIXTURES = Path(__file__).resolve().parent / "fixtures"
RECORDED = FIXTURES / "github" / "Questie--Questie.2026-12-01.json"
FLAVOR = "_classic_beta_"  # the capture's flavor folder; tests may name it (L6)
QUESTIE_URL = addongithub.releases_url("Questie/Questie")
LATEST = "bundle/v12.16.0+v1.1.7"
ASSET = "Questie-v12.16.0+v1.1.7.zip"
ASSET_URL = (
    "https://github.com/Questie/Questie/releases/download/"
    "bundle/v12.16.0%2Bv1.1.7/Questie-v12.16.0%2Bv1.1.7.zip"
)
ADDONS = "Interface/AddOns"

runner = CliRunner()


def _zip(entries: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in entries.items():
            zf.writestr(name, body)
    return out.getvalue()


# Constructed: what the newest release's archive holds, here.
NEW = {
    "Questie/Questie.toc": b"## Title: Questie\n## Version: 12.16.0\n"
    b"## X-Website: https://github.com/Questie/Questie\nQuestie.lua\n",
    "Questie/Questie.lua": b"-- 12.16.0\n",
    "Questie/Libs/Lib.lua": b"-- the same in both\n",
    "QuestieDB/QuestieDB.toc": b"## Version: 1.1.7\n",
    "README.md": b"not an addon\n",
}


class Server:
    """GitHub, replayed (constructed stand-in): records each request."""

    def __init__(self, routes: dict[str, tuple[int, bytes]]) -> None:
        self.routes = routes
        self.seen: list[str] = []

    def https_open(self, req: urllib.request.Request) -> urllib.response.addinfourl:
        self.seen.append(req.full_url)
        code, body = self.routes.get(req.full_url, (404, b""))
        answer = urllib.response.addinfourl(io.BytesIO(body), Message(), req.full_url, code)
        cast(Any, answer).msg = "constructed"
        return answer


def _releases(archive: bytes, tag: str | None = None) -> bytes:
    """The recorded release list, its newest zip's size and digest those of
    `archive`, and its tag `tag` when given (constructed)."""
    data = json.loads(RECORDED.read_bytes())
    if tag is not None:
        data[0]["tag_name"] = tag
        data[0]["name"] = tag
    [asset] = [a for a in data[0]["assets"] if a["name"] == ASSET]
    asset["size"] = len(archive)
    asset["digest"] = "sha256:" + hashlib.sha256(archive).hexdigest()
    return json.dumps(data).encode()


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Server:
    archive = _zip(NEW)
    server = Server({QUESTIE_URL: (200, _releases(archive)), ASSET_URL: (200, archive)})
    monkeypatch.setattr(
        urllib.request.HTTPSHandler, "https_open", lambda self, req: server.https_open(req)
    )
    return server


def _serve(server: Server, entries: dict[str, bytes], tag: str | None = None) -> bytes:
    archive = _zip(entries)
    server.routes[QUESTIE_URL] = (200, _releases(archive, tag))
    server.routes[ASSET_URL] = (200, archive)
    return archive


@pytest.fixture
def game(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    redirect_user_dirs(monkeypatch, home)
    monkeypatch.setattr(
        platformdirs, "user_data_path", lambda *a, **k: tmp_path / "userdata" / "wowlab"
    )
    monkeypatch.delenv(install.ENV_FLAVOR, raising=False)
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(FIXTURES / "macos" / ".build.info", root / ".build.info")
    shutil.copytree(FIXTURES / "macos" / "forever", root / FLAVOR)
    questie = root / FLAVOR / ADDONS / "Questie"
    questie.mkdir()
    (questie / "Questie.toc").write_bytes(
        b"## Title: Questie\n## Version: 12.15.0\n"
        b"## X-Website: https://github.com/Questie/Questie\nQuestie.lua\n"
    )
    (questie / "Questie.lua").write_bytes(b"-- 12.15.0\n")
    (questie / "Old.lua").write_bytes(b"-- gone in 12.16.0\n")
    (questie / "Libs").mkdir()
    (questie / "Libs" / "Lib.lua").write_bytes(b"-- the same in both\n")
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    return root


def _tree(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _run(*args: str) -> Any:
    return runner.invoke(cli.app, list(args), terminal_width=200)


def _ok(*args: str) -> Any:
    result = _run(*args)
    assert result.exit_code == 0, (result.stdout, result.stderr, result.exception)
    return result


def _report(result: Any) -> cli.AddonsInstallReport:
    return cli.AddonsInstallReport.model_validate_json(result.stdout)


def _flavor(game: Path) -> Path:
    return game / FLAVOR


# ─── install ─────────────────────────────────────────────────────────────────


def test_install_plans_then_writes_the_release_through_the_gate_constructed(
    game: Path, github: Server
) -> None:
    before = _tree(game)
    report = _report(_ok("addons", "install", "Questie", "--yes", "--json"))
    assert report.written and report.transaction is not None
    assert github.seen == [QUESTIE_URL, ASSET_URL]
    assert (report.requests, report.downloads) == (1, 1)
    [source] = report.sources
    assert source.source.repo == "Questie/Questie"
    assert source.source.tag == LATEST
    assert source.source.asset == ASSET
    assert [d.name for d in source.dropped] == ["README.md"]
    folders = {f.folder: f for f in source.folders}
    assert folders["Questie"].change == "update"
    assert (folders["Questie"].installed_version, folders["Questie"].new_version) == (
        "12.15.0",
        "12.16.0",
    )
    assert (folders["Questie"].added, folders["Questie"].replaced) == (0, 2)
    assert (folders["Questie"].deleted, folders["Questie"].unchanged) == (1, 1)
    assert folders["QuestieDB"].change == "add"
    assert {(c.path, c.change) for c in report.changes} == {
        (f"{ADDONS}/Questie/Questie.toc", "replace"),
        (f"{ADDONS}/Questie/Questie.lua", "replace"),
        (f"{ADDONS}/Questie/Old.lua", "delete"),
        (f"{ADDONS}/QuestieDB/QuestieDB.toc", "add"),
    }
    flavor = _flavor(game)
    assert (flavor / ADDONS / "Questie" / "Questie.lua").read_bytes() == b"-- 12.16.0\n"
    assert not (flavor / ADDONS / "Questie" / "Old.lua").exists()
    assert not (flavor / ADDONS / "README.md").exists()
    after = _tree(game)
    touched = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
    assert touched == {f"{FLAVOR}/{c.path}" for c in report.changes}
    # The archive is kept by its hash in wowlab's data folder, not the game's.
    assert report.archive_sha256 is not None
    assert addonarchive.has_archive(report.archive_sha256)
    assert game not in addonarchive.archive_path(report.archive_sha256).parents
    # One journal record, named after what it installed.
    record = guard.history()[-1]
    assert record.id == report.transaction
    assert record.label == "addons install Questie 12.16.0, QuestieDB 1.1.7"


def test_the_text_plan_shows_the_version_change_folders_and_files_constructed(
    game: Path, github: Server
) -> None:
    result = _run("addons", "install", "Questie")  # no answer: declined
    assert result.exit_code == 1
    text = result.stdout
    assert "From github.com/Questie/Questie, release bundle/v12.16.0+v1.1.7" in text
    assert "update    Questie  12.15.0 -> 12.16.0" in text
    assert "add       QuestieDB  (new, 1.1.7)" in text
    assert "not installed  README.md: a file outside any addon folder" in text
    assert f"delete   {ADDONS}/Questie/Old.lua" in text
    assert f"add      {ADDONS}/QuestieDB/QuestieDB.toc" in text
    assert cli.CONFIRM_DECLINED in result.stderr
    assert (_flavor(game) / ADDONS / "Questie" / "Old.lua").exists()


def test_a_declined_plan_is_confirmed_by_its_pin_without_asking_again_constructed(
    game: Path, github: Server
) -> None:
    plan = _run("addons", "install", "Questie", "--json")
    assert plan.exit_code == 1
    assert plan.stderr.strip().splitlines()[-1] == cli.CONFIRM_DECLINED
    report = _report(plan)
    assert not report.written
    pin = f"{report.archive_sha256}:{report.plan_sha256}"
    asked = list(github.seen)
    done = _report(_ok("addons", "install", "Questie", "--json", "--yes", "--expect", pin))
    assert done.written
    assert github.seen == asked  # the kept archive: GitHub is not asked again
    assert done.plan_sha256 == report.plan_sha256


def test_a_pin_of_another_plan_is_refused_and_writes_nothing_constructed(
    game: Path, github: Server
) -> None:
    report = _report(_run("addons", "install", "Questie", "--json"))
    (_flavor(game) / ADDONS / "Questie" / "Questie.lua").write_bytes(b"-- edited\n")
    before = _tree(game)
    pin = f"{report.archive_sha256}:{report.plan_sha256}"
    result = _run("addons", "install", "Questie", "--json", "--yes", "--expect", pin)
    assert result.exit_code == 3
    assert "not the expected" in result.stderr
    assert _tree(game) == before


def test_undo_puts_the_old_files_back_and_removes_the_added_ones_constructed(
    game: Path, github: Server
) -> None:
    before = _tree(game)
    _ok("addons", "install", "Questie", "--yes")
    assert _tree(game) != before
    _ok("undo", "--yes")
    assert _tree(game) == before
    assert not (_flavor(game) / ADDONS / "QuestieDB").exists()


def test_install_is_refused_while_the_client_runs(
    game: Path, github: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    _running(monkeypatch, _flavor(game))
    before = _tree(game)
    result = _run("addons", "install", "Questie", "--yes")
    assert result.exit_code == 3
    assert _tree(game) == before


def test_a_hostile_release_installs_nothing_constructed(game: Path, github: Server) -> None:
    _serve(github, {"Questie/Questie.toc": b"", "../evil.lua": b"x"})
    before = _tree(game)
    result = _run("addons", "install", "Questie", "--yes")
    assert result.exit_code == 1
    assert "climbs out" in result.stderr
    assert _tree(game) == before


def test_a_file_the_gate_never_writes_refuses_the_archive_constructed(
    game: Path, github: Server
) -> None:
    _serve(github, {"Questie/Questie.toc": b"", "Questie/run.exe": b"MZ"})
    before = _tree(game)
    result = _run("addons", "install", "Questie", "--yes")
    assert result.exit_code == 1
    assert "never writes" in result.stderr
    assert _tree(game) == before


def test_an_archive_file_installs_without_asking_github_constructed(
    game: Path, github: Server, tmp_path: Path
) -> None:
    archive = tmp_path / "Fresh.zip"
    archive.write_bytes(_zip({"Fresh/Fresh.toc": b"## Version: 3\n", "Fresh/a.lua": b"a"}))
    report = _report(_ok("addons", "install", "--file", str(archive), "--yes", "--json"))
    assert github.seen == []
    assert report.sources[0].source.file == str(archive)
    assert (_flavor(game) / ADDONS / "Fresh" / "a.lua").read_bytes() == b"a"


def test_a_new_release_without_a_folder_removes_it_constructed(game: Path, github: Server) -> None:
    _ok("addons", "install", "Questie", "--yes")
    without_db = {k: v for k, v in NEW.items() if not k.startswith("QuestieDB")}
    without_db["Questie/Questie.lua"] = b"-- 12.16.1\n"
    _serve(github, without_db)
    report = _report(_ok("addons", "install", "Questie", "--yes", "--json"))
    folders = {f.folder: f.change for f in report.sources[0].folders}
    assert folders == {"Questie": "update", "QuestieDB": "remove"}
    assert not (_flavor(game) / ADDONS / "QuestieDB" / "QuestieDB.toc").exists()


def test_a_folder_spelled_in_another_case_keeps_its_spelling_constructed(
    game: Path, github: Server
) -> None:
    lower = {k.replace("Questie/Libs/", "Questie/libs/"): v for k, v in NEW.items()}
    _serve(github, lower)
    report = _report(_ok("addons", "install", "Questie", "--yes", "--json"))
    assert f"{ADDONS}/Questie/libs/Lib.lua" not in {c.path for c in report.changes}
    assert (_flavor(game) / ADDONS / "Questie" / "Libs" / "Lib.lua").exists()


# ─── changed since wowlab installed it ───────────────────────────────────────


def test_a_file_changed_since_the_install_is_named_before_it_is_replaced_constructed(
    game: Path, github: Server
) -> None:
    _ok("addons", "install", "Questie", "--yes")
    lua = _flavor(game) / ADDONS / "Questie" / "Questie.lua"
    lua.write_bytes(b"-- patched by hand\n")
    result = _run("addons", "install", "Questie")
    assert "changed since wowlab installed it" in result.stdout
    report = _report(_run("addons", "install", "Questie", "--json"))
    [change] = [c for c in report.changes if c.path.endswith("Questie.lua")]
    assert change.changed_locally
    folder = {f.folder: f for f in report.sources[0].folders}["Questie"]
    assert folder.changed_locally == ("Questie.lua",)


def test_an_undone_install_no_longer_counts_as_changed_locally_constructed(
    game: Path, github: Server
) -> None:
    _ok("addons", "install", "Questie", "--yes")
    # Looked up as the CLI does, by the discovered flavor (review F3: a bare
    # path misses the product-keyed record, so it proved nothing).
    [found] = [f for f in install.read_install(game).flavors if f.folder == FLAVOR]
    record, _, _ = addonmanager.folder_state(found, "Questie")
    assert record is not None  # positive control: the install is tracked
    _ok("undo", "--yes")
    record, _, local = addonmanager.folder_state(found, "Questie")
    assert record is None and local == ()


# ─── update and pins ─────────────────────────────────────────────────────────


def test_update_installs_a_release_whose_version_differs_constructed(
    game: Path, github: Server
) -> None:
    report = _report(_ok("addons", "update", "Questie", "--yes", "--json"))
    assert report.written
    assert report.skipped == []
    assert report.archive_sha256 is None
    assert (_flavor(game) / ADDONS / "Questie" / "Questie.lua").read_bytes() == b"-- 12.16.0\n"


def test_update_all_skips_a_pinned_addon_with_a_note_constructed(
    game: Path, github: Server
) -> None:
    pinned = cli.AddonsPinReport.model_validate_json(
        _ok("addons", "pin", "Questie", "--json").stdout
    )
    assert pinned.changed and pinned.pinned
    assert [(p.folder, p.version) for p in pinned.pins] == [("Questie", "12.15.0")]
    before = _tree(game)
    report = _report(_ok("addons", "update", "--all", "--yes", "--json"))
    assert not report.changes and not report.written
    [skip] = [s for s in report.skipped if s.folders == ["Questie"]]
    assert skip.reason.startswith("Questie is pinned at 12.15.0")
    assert _tree(game) == before
    # Unpinned and named, it is updated (M25-25 review D1: unnamed, a folder
    # wowlab did not install is left alone by --all).
    _ok("addons", "pin", "Questie", "--off")
    report = _report(_ok("addons", "update", "Questie", "--yes", "--json"))
    assert report.written


def test_update_all_skips_an_addon_changed_since_the_install_constructed(
    game: Path, github: Server
) -> None:
    _ok("addons", "install", "Questie", "--yes")
    (_flavor(game) / ADDONS / "Questie" / "Questie.lua").write_bytes(b"-- patched\n")
    newer = dict(NEW)
    newer["Questie/Questie.toc"] = NEW["Questie/Questie.toc"].replace(b"12.16.0", b"12.17.0")
    _serve(github, newer)
    # The TOC on disk says 12.16.0; the recorded latest tag says 12.16.0
    # too, so the folder reads as up to date unless the TOC differs: edit it.
    toc = _flavor(game) / ADDONS / "Questie" / "Questie.toc"
    toc.write_bytes(toc.read_bytes().replace(b"12.16.0", b"12.15.9"))
    report = _report(_ok("addons", "update", "Questie", "--yes", "--json"))
    assert not report.written
    [skip] = report.skipped
    assert "changed since wowlab installed it" in skip.reason


def test_update_leaves_an_up_to_date_addon_alone_constructed(game: Path, github: Server) -> None:
    _ok("addons", "install", "Questie", "--yes")
    report = _report(_ok("addons", "update", "Questie", "--json"))
    assert [s.reason for s in report.skipped] == ["up to date"]
    assert not report.changes


def test_a_confirmed_update_is_refused_when_the_plan_changed_constructed(
    game: Path, github: Server
) -> None:
    plan = _report(_run("addons", "update", "Questie", "--json"))
    (_flavor(game) / ADDONS / "Questie" / "Old.lua").write_bytes(b"-- edited after the plan\n")
    before = _tree(game)
    result = _run("addons", "update", "Questie", "--json", "--yes", "--expect", plan.plan_sha256)
    assert result.exit_code == 3
    assert _tree(game) == before


def test_pins_list_and_change_nothing_in_the_game(game: Path) -> None:
    before = _tree(game)
    _ok("addons", "pin", "Questie")
    listed = cli.AddonsPinReport.model_validate_json(_ok("addons", "pin", "--json").stdout)
    assert [p.folder for p in listed.pins] == ["Questie"]
    assert "Questie" in _ok("addons", "pin").stdout
    assert _tree(game) == before
    assert _run("addons", "pin", "Nothing-Here").exit_code == 2


# ─── review round 1 (D1 to D11, S1, S2, S4) ──────────────────────────────────


def test_update_all_leaves_a_folder_wowlab_did_not_install_alone_constructed(
    game: Path, github: Server
) -> None:
    # D1: the fixture's Questie was put there by hand; --all leaves it, with why.
    before = _tree(game)
    report = _report(_ok("addons", "update", "--all", "--yes", "--json"))
    assert not report.written and not report.changes
    [skip] = [s for s in report.skipped if s.folders == ["Questie"]]
    assert "no record of installing Questie" in skip.reason
    assert "keeps no record of installing any addon in this game version" in report.notes[0]
    assert _tree(game) == before


def test_a_folder_wowlab_did_not_install_is_marked_in_the_plan_constructed(
    game: Path, github: Server
) -> None:
    report = _report(_run("addons", "install", "Questie", "--json"))
    folders = {f.folder: f for f in report.sources[0].folders}
    assert folders["Questie"].tracked is False
    assert folders["QuestieDB"].tracked is True  # new: nothing of the player's there
    text = " ".join(_run("addons", "update", "Questie").stdout.split())
    assert "wowlab has no record of installing this folder (by hand or another app)" in text
    assert "installed version differs; wowlab does not compare versions" in text
    # D4: each kept folder's TOC files.
    assert "TOC files: Questie.toc" in text


def test_update_leaves_a_release_whose_other_folder_is_pinned_constructed(
    game: Path, github: Server
) -> None:
    # S1: `addons update Questie` must not change QuestieDB, which the same
    # archive holds and the player pinned.
    _ok("addons", "install", "Questie", "--yes")
    _ok("addons", "pin", "QuestieDB")
    newer = dict(NEW)
    newer["Questie/Questie.lua"] = b"-- 12.17.0\n"
    newer["QuestieDB/QuestieDB.toc"] = b"## Version: 1.1.8\n"
    _serve(github, newer, tag="bundle/v12.17.0+v1.1.8")
    before = _tree(game)
    report = _report(_ok("addons", "update", "Questie", "--yes", "--json"))
    assert not report.written and not report.changes
    [skip] = report.skipped
    assert skip.reason.startswith("QuestieDB is pinned at 1.1.7")
    assert _tree(game) == before
    # `addons install` ignores the pin, and shows it.
    text = _run("addons", "install", "Questie").stdout
    assert "QuestieDB (pinned)" in text


def test_a_dropped_folder_another_addon_requires_is_kept_constructed(
    game: Path, github: Server
) -> None:
    # D2: the newer release drops QuestieDB, but its Questie requires it.
    _ok("addons", "install", "Questie", "--yes")
    newer = {k: v for k, v in NEW.items() if not k.startswith("QuestieDB")}
    newer["Questie/Questie.toc"] = (
        b"## Title: Questie\n## Version: 12.17.0\n## Dependencies: QuestieDB\nQuestie.lua\n"
    )
    _serve(github, newer)
    text = " ".join(_run("addons", "install", "Questie").stdout.split())
    assert "kept QuestieDB" in text
    assert "left in place because Questie requires it; the new release no longer ships it" in (text)
    report = _report(_ok("addons", "install", "Questie", "--yes", "--json"))
    folders = {f.folder: f for f in report.sources[0].folders}
    assert folders["QuestieDB"].change == "kept"
    assert folders["QuestieDB"].needed_by == ("Questie",)
    assert (_flavor(game) / ADDONS / "QuestieDB" / "QuestieDB.toc").exists()


def test_a_dropped_folder_named_only_as_optional_is_removed_with_who_named_it_constructed(
    game: Path, github: Server
) -> None:
    _ok("addons", "install", "Questie", "--yes")
    newer = {k: v for k, v in NEW.items() if not k.startswith("QuestieDB")}
    newer["Questie/Questie.toc"] = (
        b"## Title: Questie\n## Version: 12.17.0\n## OptionalDeps: QuestieDB\nQuestie.lua\n"
    )
    _serve(github, newer)
    plan = " ".join(_run("addons", "install", "Questie").stdout.split())
    assert "named as optional by Questie, which load without it" in plan
    report = _report(_ok("addons", "install", "Questie", "--yes", "--json"))
    folders = {f.folder: f for f in report.sources[0].folders}
    assert folders["QuestieDB"].change == "remove"
    assert folders["QuestieDB"].optional_for == ("Questie",)
    assert not (_flavor(game) / ADDONS / "QuestieDB" / "QuestieDB.toc").exists()


def test_the_done_line_names_what_was_installed_and_removed_constructed(
    game: Path, github: Server
) -> None:
    # D8.
    first = " ".join(_ok("addons", "install", "Questie", "--yes").stdout.split())
    assert "Installed Questie, QuestieDB. The change takes effect the next time you start" in (
        first
    )
    without_db = {k: v for k, v in NEW.items() if not k.startswith("QuestieDB")}
    without_db["Questie/Questie.lua"] = b"-- 12.16.1\n"
    _serve(github, without_db)
    plan = " ".join(_run("addons", "install", "Questie").stdout.split())
    # D5: what undo does not put back.
    assert "undo does not put those back" in plan
    second = " ".join(_ok("addons", "install", "Questie", "--yes").stdout.split())
    # Review F2: the gate deletes files, not folders.
    assert "Installed Questie; removed the files of QuestieDB." in second


def test_the_prompt_asks_to_make_the_changes_constructed(game: Path, github: Server) -> None:
    # D10.
    result = _run("addons", "install", "Questie")
    assert "Make these changes?" in result.stderr


def test_records_and_pins_survive_a_flavor_folder_rename_constructed(
    game: Path, github: Server
) -> None:
    # D6: kept by the install's folder and the product code from discovery.
    _ok("addons", "pin", "Questie")
    state = json.loads(addonmanager.state_path().read_bytes())
    [key] = state["flavors"]
    assert key.startswith(str(game) + "::") and FLAVOR not in key
    (game / FLAVOR).rename(game / "_forever_")
    listed = cli.AddonsPinReport.model_validate_json(_ok("addons", "pin", "--json").stdout)
    assert [p.folder for p in listed.pins] == ["Questie"]


def test_a_journal_record_that_is_not_the_install_fails_closed(
    game: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # S4: the record taken as the install's must be it.
    made = addonmanager.InstallPlan(
        flavor_path=str(_flavor(game)),
        sources=(),
        changes=(),
        listed={},
        kept={},
        plan_sha256="0" * 64,
    )
    other = guard.HistoryRecord.model_construct(
        id="20261207-00000000",
        label="another change",
        flavor_path=str(_flavor(game)),
        state="committed",
        paths=(),
    )
    monkeypatch.setattr(guard, "history", lambda **_: (other,))

    class Flavor:
        path = _flavor(game)

    with pytest.raises(addonmanager.AddonManagerError, match="is not it"):
        addonmanager._committed_record(Flavor(), "addons install X", made, None)


def test_an_installed_oversized_toc_is_read_for_its_head_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # R2: the installed TOC is read through the bounded reader, never whole.
    toc = tmp_path / "Big.toc"
    toc.write_bytes(
        b"## Dependencies: Lib1\n## OptionalDep: Opt\nBig.lua\n"
        + b"## X-Data: "
        + b"a" * (addonarchive.MAX_TOC_BYTES + 10)
        + b"\n"
    )

    def whole(*args: object) -> bytes:
        raise AssertionError("the oversized TOC was read whole")

    monkeypatch.setattr(addonmanager, "_read_regular", whole)
    doc = addonmanager._toc_doc(toc)
    assert doc is not None and doc.partial
    assert addonarchive.dependency_names(doc) == (["Lib1"], ["Opt"])
