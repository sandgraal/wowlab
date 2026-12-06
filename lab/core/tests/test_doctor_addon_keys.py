"""`wowlab doctor` names each addon site's key: set or not, and where, never
the key (M25-24, ADR-0043 consequences).

The user's folders are redirected into `tmp_path`, so the key folder is the
test's own; the install is the committed capture (`fixtures/macos/`) copied
into `tmp_path`. The keys are constructed (a token's shape, not one).
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

import psutil
import pytest
from _user_dirs import redirect_user_dirs
from typer.testing import CliRunner

from wowlab_core import addonfetch, cli, install

CAPTURE = Path(__file__).resolve().parent / "fixtures" / "macos"
TOKEN = "ghp_" + "z" * 36  # constructed

runner = CliRunner()


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    redirect_user_dirs(monkeypatch, tmp_path / "home")
    monkeypatch.setenv("COLUMNS", "1000")
    monkeypatch.setattr(psutil, "process_iter", lambda *a, **k: iter(()))
    monkeypatch.delenv(install.ENV_ROOT, raising=False)
    monkeypatch.chdir(tmp_path)
    assert tmp_path in addonfetch.key_dir().parents


@pytest.fixture
def root(tmp_path: Path) -> Path:
    found = tmp_path / "World of Warcraft"
    shutil.copytree(CAPTURE, found, symlinks=True)
    return found


def _doctor(root: Path, *args: str) -> tuple[str, dict[str, Any]]:
    text = runner.invoke(cli.app, ["doctor", "--root", str(root), *args], terminal_width=1000)
    out = runner.invoke(
        cli.app, ["doctor", "--root", str(root), *args, "--json"], terminal_width=1000
    )
    for result in (text, out):
        assert result.exception is None or isinstance(result.exception, SystemExit)
        assert TOKEN not in result.output
        for start in range(len(TOKEN) - 5):
            assert TOKEN[start : start + 6] not in result.output
    return text.stdout, json.loads(out.stdout)


def _line(text: str) -> str:
    [line] = [x for x in text.splitlines() if x.startswith("Addon updates: ")]
    return line


def _where() -> str:
    return str(Path("~") / addonfetch.key_dir().relative_to(Path.home()))


def test_no_key_says_so_and_names_the_command_constructed(root: Path) -> None:
    text, report = _doctor(root)
    assert _line(text) == (
        "Addon updates: no GitHub key is kept, which is optional "
        f"(`wowlab addons key set github` keeps one in {_where()})"
    )
    assert report["addon_keys"] == [
        {
            "source": "github",
            "name": "GitHub",
            "key": "optional",
            "key_set": False,
            "key_state": "none",
            "key_folder": str(addonfetch.key_dir()),
        }
    ]
    assert not any("GitHub" in p for p in report["problems"])


def test_a_kept_key_is_set_and_never_shown_constructed(root: Path) -> None:
    src = addonfetch.source("github")
    addonfetch.save_key(addonfetch.SourceKey(src, TOKEN))
    text, report = _doctor(root)
    mine = ", readable by you only" if os.name == "posix" else ""
    assert _line(text) == f"Addon updates: a GitHub key is kept in {_where()}{mine}"
    [key] = report["addon_keys"]
    assert key["key_set"] is True and key["key_state"] == "set"


@pytest.mark.skipif(os.name != "posix", reason="modes are checked on POSIX only")
def test_a_key_others_can_read_is_a_problem_constructed(root: Path) -> None:
    src = addonfetch.source("github")
    path = addonfetch.save_key(addonfetch.SourceKey(src, TOKEN))
    path.chmod(0o644)
    text, report = _doctor(root)
    [key] = report["addon_keys"]
    assert key["key_state"] == "readable_by_others" and key["key_set"] is True
    assert any(
        "other users of this computer can read the GitHub key's file" in p
        and "`wowlab addons key set github`" in p
        for p in report["problems"]
    )
    assert "can read its file, so wowlab does not use it" in _line(text)


def test_a_damaged_key_file_is_unusable_constructed(root: Path) -> None:
    src = addonfetch.source("github")
    path = addonfetch.save_key(addonfetch.SourceKey(src, TOKEN))
    path.write_text("{not json", encoding="utf-8")
    if os.name == "posix":
        path.chmod(0o600)
    text, report = _doctor(root)
    [key] = report["addon_keys"]
    assert key["key_state"] == "unusable"
    assert any("the GitHub key's file cannot be used" in p for p in report["problems"])
    assert "wowlab cannot use it" in _line(text)


def test_the_redacted_report_hides_the_folder_constructed(root: Path) -> None:
    _, report = _doctor(root, "--redact")
    [key] = report["addon_keys"]
    assert key["key_folder"] != str(addonfetch.key_dir())
    assert key["source"] == "github" and key["key_state"] == "none"
