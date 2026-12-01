"""`wowlab addons updates` and `addons key` (M25-24, ADR-0043).

Run on the captured install `fixtures/macos/` copied into `tmp_path` (its
`DBM-Brawlers` and `DBM-Challenges` folders), with a `Questie` folder added
whose TOC names its GitHub repository (constructed, as the test ids say),
and GitHub answered by a stand-in for urllib's https handler that replays
the recorded replies (`fixtures/github/`). Every socket is refused and
recorded; the user's folders are redirected into `tmp_path`. Nothing reads
a real install or writes to one.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import socket
import urllib.request
import urllib.response
from email.message import Message
from pathlib import Path
from typing import Any, cast

import pytest
from _user_dirs import redirect_user_dirs
from test_cli_player_copy import hits
from typer.testing import CliRunner

from wowlab_core import addonfetch, addongithub, cli, install

FIXTURES = Path(__file__).resolve().parent / "fixtures"
GITHUB = FIXTURES / "github"
FLAVOR = "_classic_beta_"  # the capture's flavor folder; tests may name it (L6)
TOKEN = "ghp_" + "y" * 36  # constructed: a token's shape, not one
QUESTIE_URL = addongithub.releases_url("Questie/Questie")
DBM_URL = addongithub.releases_url("DeadlyBossMods/DeadlyBossMods")

runner = CliRunner()


class Server:
    """GitHub, replayed (constructed stand-in): records each request."""

    def __init__(self, routes: dict[str, tuple[int, bytes]]) -> None:
        self.routes = routes
        self.seen: list[tuple[str, dict[str, str]]] = []

    def https_open(self, req: urllib.request.Request) -> urllib.response.addinfourl:
        self.seen.append((req.full_url, {k.lower(): v for k, v in req.header_items()}))
        code, body = self.routes.get(req.full_url, (404, b""))
        answer = urllib.response.addinfourl(io.BytesIO(body), Message(), req.full_url, code)
        cast(Any, answer).msg = "constructed"
        return answer


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    tried: list[object] = []

    def refuse(*args: object, **kwargs: object) -> None:
        tried.append(args)
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    return tried


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Server:
    server = Server(
        {
            QUESTIE_URL: (200, (GITHUB / "Questie--Questie.2026-12-01.json").read_bytes()),
            DBM_URL: (
                200,
                (GITHUB / "DeadlyBossMods--DeadlyBossMods.2026-12-01.json").read_bytes(),
            ),
        }
    )
    monkeypatch.setattr(
        urllib.request.HTTPSHandler, "https_open", lambda self, req: server.https_open(req)
    )
    return server


@pytest.fixture
def game(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    redirect_user_dirs(monkeypatch, home)
    monkeypatch.delenv(install.ENV_FLAVOR, raising=False)
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(FIXTURES / "macos" / ".build.info", root / ".build.info")
    shutil.copytree(FIXTURES / "macos" / "forever", root / FLAVOR)
    questie = root / FLAVOR / "Interface" / "AddOns" / "Questie"
    questie.mkdir()
    (questie / "Questie.toc").write_text(
        "## Title: Questie\n## Version: 12.15.0\n"
        "## X-Website: https://github.com/Questie/Questie\nQuestie.lua\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    return root


def _state(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def ok(*args: str, input: str | None = None) -> str:
    result = runner.invoke(cli.app, list(args), input=input, terminal_width=80)
    assert result.exit_code == 0, (result.stdout, result.stderr, result.exception)
    return result.stdout


def _report(*args: str) -> Any:
    return cli.AddonsUpdatesReport.model_validate_json(ok("addons", "updates", *args, "--json"))


def test_a_folder_named_is_asked_about_once_and_nothing_else_constructed(
    game: Path, github: Server
) -> None:
    before = _state(game)
    report = _report("Questie")
    [(url, sent)] = github.seen
    assert url == QUESTIE_URL
    assert sent["user-agent"] == addonfetch.USER_AGENT
    assert sent["accept"] == "application/vnd.github+json"
    assert sent["x-github-api-version"] == "2022-11-28"
    assert "authorization" not in sent
    [check] = report.checks
    assert check.folders == ("Questie",) and check.state == "differs"
    assert check.repo.repo == "Questie/Questie" and check.repo.found_by == "toc"
    assert check.latest.tag == "bundle/v12.16.0+v1.1.7"
    assert report.requests == 1 and report.key_used is False
    assert report.flavor_folder == FLAVOR
    assert _state(game) == before


def test_all_asks_only_folders_with_a_repository_constructed(game: Path, github: Server) -> None:
    report = _report("--all")
    assert [u for u, _ in github.seen] == [QUESTIE_URL]
    states = {c.folders: c.state for c in report.checks}
    assert states == {
        ("DBM-Brawlers",): "no_source",
        ("DBM-Challenges",): "no_source",
        ("Questie",): "differs",
    }


def test_a_repository_named_for_a_folder_is_asked_constructed(game: Path, github: Server) -> None:
    report = _report("DBM-Challenges", "--repo", "DeadlyBossMods/DeadlyBossMods")
    assert [u for u, _ in github.seen] == [DBM_URL]
    [check] = report.checks
    assert check.installed == ("r264",) and check.state == "differs"
    assert check.latest.tag == "12.1.26"


def test_a_repository_on_its_own_needs_no_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, github: Server
) -> None:
    redirect_user_dirs(monkeypatch, tmp_path / "home")
    monkeypatch.setenv(install.ENV_ROOT, str(tmp_path / "nothing here"))
    report = _report("--repo", "https://github.com/DeadlyBossMods/DeadlyBossMods")
    assert report.flavor_folder is None
    [check] = report.checks
    assert check.folders == () and check.state == "unknown"
    assert check.latest.tag == "12.1.26"


def test_the_kept_token_goes_with_the_request_and_never_into_output_constructed(
    game: Path, github: Server
) -> None:
    out = ok("addons", "key", "set", "github", input=TOKEN + "\n")
    assert TOKEN not in out and "addon-keys" in out
    path = addonfetch.key_path("github")
    assert path.is_file() and Path(os.environ["HOME"]) in path.parents
    for args in (("Questie", "--json"), ("Questie",), ("Questie", "--notes")):
        result = runner.invoke(cli.app, ["addons", "updates", *args], terminal_width=80)
        assert result.exit_code == 0
        assert TOKEN not in result.stdout and TOKEN not in result.stderr
    assert all(sent["authorization"] == f"Bearer {TOKEN}" for _, sent in github.seen)
    assert "with your token" in result.stdout
    removed = json.loads(ok("addons", "key", "remove", "github", "--json"))
    assert removed["removed"] is True and not path.exists()


def test_a_key_is_never_taken_as_an_option(game: Path) -> None:
    for argv in (["github", "--key", TOKEN], ["github", TOKEN]):
        result = runner.invoke(cli.app, ["addons", "key", "set", *argv], input="")
        assert result.exit_code != 0
        assert not addonfetch.key_path("github").exists()


def test_an_unknown_site_is_refused_without_asking_for_a_key(game: Path) -> None:
    result = runner.invoke(cli.app, ["addons", "key", "set", "nowhere"], input=TOKEN + "\n")
    assert result.exit_code == 1 and "it asks: github" in result.output
    assert "github key" not in result.output.lower()


@pytest.mark.parametrize(
    ("args", "words"),
    [
        ((), "name the addon folders to ask about"),
        (("Questie", "--all"), "not both"),
        (("--all", "--repo", "a/b"), "--repo names the repository of one folder"),
        (("Questie", "DBM-Challenges", "--repo", "a/b"), "--repo names the repository"),
        (("Nope",), "no addon folder named Nope"),
        (("Questie", "--repo", "not/a/repo"), "is not a GitHub repository"),
    ],
)
def test_a_run_that_cannot_be_planned_asks_nothing(
    game: Path, github: Server, args: tuple[str, ...], words: str
) -> None:
    result = runner.invoke(cli.app, ["addons", "updates", *args], terminal_width=200)
    assert result.exit_code != 0
    assert words in result.output
    assert github.seen == []


def test_a_rate_limit_is_said_in_player_words_constructed(game: Path, github: Server) -> None:
    github.routes[QUESTIE_URL] = (403, b'{"message":"API rate limit exceeded"}')
    out = ok("addons", "updates", "Questie")
    assert "GitHub refused for now" in out and "wowlab addons key set github" in out


@pytest.mark.parametrize("args", [("--all",), ("--all", "--notes")], ids=["default", "notes"])
def test_the_text_passes_the_player_copy_lint(
    game: Path, github: Server, args: tuple[str, ...]
) -> None:
    out = ok("addons", "updates", *args)
    assert hits(out) == []
    assert "Questie\n  github.com/Questie/Questie (from its TOC's X-Website)" in out
    assert "Asked GitHub 1 time, without a token." in out


def test_the_help_states_the_trigger() -> None:
    for args in (("addons", "updates"), ("addons", "key", "set")):
        out = ok(*args, "--help")
        assert hits(out) == []
    out = ok("addons", "updates", "--help")
    assert "only time" in out and "never at start" in out
