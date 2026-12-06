"""`doctor` reports the SteamGridDB key and the art store, never the key (M23-13).

ADR-0041, Consequences: `doctor` says whether a SteamGridDB key is kept,
whether its file is readable by the player only, and how many images and
bytes wowlab's art store holds. The key goes through `artsgdb.read_key`, the
reader that refuses a file other users can read; neither the text nor
`--json` (nor `--redact`) carries the key or any piece of it.

Constructed (boundary): the key is a made-up string of the shape a
SteamGridDB key has, the store's images are a PNG signature and filler (the
store takes the sniff result as data, as in `test_artstore.py`), and the
install is the committed capture (`fixtures/macos/`) copied into `tmp_path`.
Every per-user folder is redirected into `tmp_path`, the process table holds
no client, and no network request is made.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psutil
import pytest
from _user_dirs import redirect_user_dirs
from typer.testing import CliRunner

from wowlab_core import artsgdb, artstore, cli, install

CAPTURE = Path(__file__).resolve().parent / "fixtures" / "macos"
# Constructed: a string a SteamGridDB key could be, plainly not a real one.
KEY = "constructed-not-a-real-one-xyzzy"
PNG_HEAD = b"\x89PNG\r\n\x1a\n"
POSIX = os.name == "posix"

runner = CliRunner()


@dataclass(frozen=True)
class Sniff:
    kind: artstore.ImageKind = "png"
    width: int = 64
    height: int = 64


def _png(tag: bytes, size: int) -> bytes:
    """A constructed image: the PNG signature, then filler."""
    body = PNG_HEAD + tag
    return body + b"\0" * max(0, size - len(body))


@pytest.fixture(autouse=True)
def _isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    redirect_user_dirs(monkeypatch, tmp_path / "home")
    monkeypatch.setenv("COLUMNS", "1000")
    monkeypatch.setattr(psutil, "process_iter", lambda *a, **k: iter(()))
    monkeypatch.delenv(install.ENV_ROOT, raising=False)
    monkeypatch.chdir(tmp_path)
    # The key folder and the art store are the test's own.
    assert tmp_path in artsgdb.config_dir().parents
    assert tmp_path in artstore.default_root().parents


@pytest.fixture
def root(tmp_path: Path) -> Path:
    found = tmp_path / "World of Warcraft"
    shutil.copytree(CAPTURE, found, symlinks=True)
    return found


def _doctor(root: Path, *args: str) -> str:
    result = runner.invoke(cli.app, ["doctor", "--root", str(root), *args], terminal_width=1000)
    assert result.exception is None or isinstance(result.exception, SystemExit), result.output
    return result.stdout


def _art(root: Path, *args: str) -> tuple[str, dict[str, Any]]:
    """The doctor's text and its `--json` art section, each checked for the key."""
    text = _doctor(root, *args)
    out = _doctor(root, *args, "--json")
    _no_key(text)
    _no_key(out)
    return text, json.loads(out)


def _no_key(out: str) -> None:
    """Neither the key nor any six characters of it in a row."""
    assert KEY not in out
    for start in range(len(KEY) - 5):
        assert KEY[start : start + 6] not in out, KEY[start : start + 6]


def _art_lines(text: str) -> list[str]:
    lines = text.splitlines()
    first = next(i for i, line in enumerate(lines) if line.startswith("Art: "))
    return lines[first : first + 2]


def _where() -> str:
    """The key's folder as doctor names it (M24-05): under the home folder,
    as `~` and the rest."""
    return str(Path("~") / artsgdb.config_dir().relative_to(Path.home()))


def _keep_key() -> Path:
    path = artsgdb.save_key(artsgdb.ApiKey(KEY))
    assert KEY in path.read_text(encoding="utf-8")
    return path


# ─── the key ─────────────────────────────────────────────────────────────────


def test_no_key_says_so_and_names_the_command_constructed(root: Path) -> None:
    text, report = _art(root)
    store = str(artstore.default_root())
    assert _art_lines(text) == [
        f"Art: no SteamGridDB key is kept (`wowlab art key set` keeps one in {_where()})",
        f"  Art folder: {store} (not created yet)",
    ]
    assert report["art"] == {
        "key_set": False,
        "key_state": "none",
        "key_safe": None,
        "key_folder": str(artsgdb.config_dir()),
        "key_move": None,
        "key_old_folder": None,
        "store_path": store,
        "store_exists": False,
        "store_images": 0,
        "store_bytes": 0,
        "store_error": None,
    }
    assert not any("SteamGridDB" in p for p in report["problems"])


def test_a_kept_key_is_reported_set_and_never_shown_constructed(root: Path) -> None:
    _keep_key()
    text, report = _art(root)
    mine = ", readable by you only" if POSIX else ""
    assert _art_lines(text)[0] == f"Art: a SteamGridDB key is kept in {_where()}{mine}"
    art = report["art"]
    assert (art["key_set"], art["key_state"]) == (True, "set")
    assert art["key_safe"] is (True if POSIX else None)
    assert not any("SteamGridDB" in p for p in report["problems"])
    # The art lines come after the snapshot store's, before the problems.
    lines = text.splitlines()
    snap = next(i for i, line in enumerate(lines) if line.startswith("Snapshot store:"))
    assert snap < lines.index(_art_lines(text)[0])


def test_a_key_kept_beside_the_lists_is_moved_and_named_in_its_folder_constructed(
    root: Path,
) -> None:
    """A key where wowlab kept it before M24-05 (`<user config>/wowlab/
    steamgriddb/`, beside the lists on macOS and Windows) is moved by the
    doctor's read into the key's own folder, which the report names."""
    old = artsgdb.old_key_dir() / "key.json"
    old.parent.mkdir(parents=True)
    old.parent.chmod(0o700)
    old.write_text(json.dumps({"api_key": KEY}) + "\n", encoding="ascii")
    old.chmod(0o600)
    text, report = _art(root)
    assert not old.exists() and artsgdb.key_path().is_file()
    mine = ", readable by you only" if POSIX else ""
    assert _art_lines(text)[0] == f"Art: a SteamGridDB key is kept in {_where()}{mine}"
    assert report["art"]["key_folder"] == str(artsgdb.config_dir())
    assert report["art"]["key_state"] == "set"


def _old_key() -> Path:
    """A key kept where wowlab kept it before M24-05."""
    old = artsgdb.old_key_dir() / "key.json"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.parent.chmod(0o700)
    old.write_text(json.dumps({"api_key": KEY}) + "\n", encoding="ascii")
    old.chmod(0o600)
    return old


def _old_where() -> str:
    return str(Path("~") / artsgdb.old_key_dir().relative_to(Path.home()))


def test_the_one_time_key_move_says_so_in_text_constructed(root: Path) -> None:
    """M25-29 (the M24 review's quality note): the doctor's read moves the
    key, a write in wowlab's own folder from a command players think of as a
    check, and the text says so on that run, and only on that run."""
    old = _old_key()
    text = _doctor(root)
    _no_key(text)
    assert not old.exists() and artsgdb.key_path().is_file(), "positive control: moved"
    mine = ", readable by you only" if POSIX else ""
    lines = text.splitlines()
    first = lines.index(f"Art: a SteamGridDB key is kept in {_where()}{mine}")
    assert lines[first + 1] == (
        f"  Moved the key's file here from {_old_where()}, where earlier versions of "
        "wowlab kept it; this happens once"
    )
    assert lines[first + 2].startswith("  Art folder: ")
    again = _doctor(root)
    assert "Moved the key" not in again, "nothing to move the second time"


def test_the_one_time_key_move_is_named_in_json_constructed(root: Path) -> None:
    old = _old_key()
    out = _doctor(root, "--json")
    _no_key(out)
    art = json.loads(out)["art"]
    assert (art["key_move"], art["key_old_folder"]) == ("moved", str(artsgdb.old_key_dir()))
    assert art["key_state"] == "set" and not old.exists()
    again = json.loads(_doctor(root, "--json"))["art"]
    assert (again["key_move"], again["key_old_folder"]) == (None, None)


def test_an_old_copy_beside_a_kept_key_is_removed_and_said_constructed(root: Path) -> None:
    """The key's folder already holds a key: the old copy is removed, not
    moved, and the doctor says that, not "Moved" (M25-29, code review)."""
    kept = _keep_key()
    old = _old_key()
    text = _doctor(root)
    _no_key(text)
    assert not old.exists() and kept.is_file(), "positive control: the old copy is gone"
    lines = text.splitlines()
    mine = ", readable by you only" if POSIX else ""
    first = lines.index(f"Art: a SteamGridDB key is kept in {_where()}{mine}")
    assert lines[first + 1] == (
        f"  Removed an old copy of the key's file from {_old_where()}, where earlier "
        "versions of wowlab kept it; the key kept here is the one wowlab uses"
    )
    assert "Moved the key" not in text and not old.exists()
    old = _old_key()  # again, for --json
    out = _doctor(root, "--json")
    _no_key(out)
    art = json.loads(out)["art"]
    assert art["key_state"] == "set" and not old.exists()
    assert (art["key_move"], art["key_old_folder"]) == (
        "old_copy_removed",
        str(artsgdb.old_key_dir()),
    )
    assert artsgdb.key_path().read_bytes() == kept.read_bytes()


def test_a_key_another_wowlab_moved_meanwhile_is_not_called_moved_constructed(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another wowlab moves the key between this run's checks and its own
    move: this run did nothing, and says nothing about a move."""

    def raced(old: Path, new: Path) -> None:
        old.rename(new)  # the other wowlab
        raise FileNotFoundError(old)

    _old_key()
    monkeypatch.setattr(artsgdb, "_move_no_clobber", raced)
    out = _doctor(root, "--json")
    art = json.loads(out)["art"]
    assert art["key_state"] == "set", "positive control: the key is in its folder"
    assert (art["key_move"], art["key_old_folder"]) == (None, None)
    _old_key()
    assert "Moved the key" not in _doctor(root)


def test_a_refused_move_names_no_move_constructed(root: Path) -> None:
    """The old key's file is a folder: the move is refused, nothing is
    moved, and the doctor says the key cannot be used, not that it moved."""
    folder = artsgdb.old_key_dir() / "key.json"
    folder.mkdir(parents=True)
    text, report = _art(root)
    assert folder.is_dir(), "nothing was moved"
    assert (report["art"]["key_move"], report["art"]["key_old_folder"]) == (None, None)
    assert report["art"]["key_state"] == "unusable"
    assert "Moved the key" not in text


def test_a_kept_key_is_not_in_the_redacted_report_either_constructed(root: Path) -> None:
    _keep_key()
    text, report = _art(root, "--redact")
    assert report["art"]["key_state"] == "set"
    assert "SteamGridDB key is kept" in text


@pytest.mark.skipif(not POSIX, reason="wowlab checks the key file's modes on POSIX only")
@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604], ids=["world", "group", "others"])
def test_a_key_file_others_can_read_is_refused_and_a_problem_constructed(
    root: Path, mode: int
) -> None:
    path = _keep_key()
    path.chmod(mode)
    text, report = _art(root)
    assert _art_lines(text)[0] == (
        f"Art: a SteamGridDB key is kept in {_where()}, but other users of this computer can "
        "read its file, so wowlab does not use it"
    )
    art = report["art"]
    assert (art["key_set"], art["key_state"], art["key_safe"]) == (
        True,
        "readable_by_others",
        False,
    )
    (problem,) = [p for p in report["problems"] if "SteamGridDB" in p]
    assert "`wowlab art key set` again" in problem
    assert problem in text
    # The doctor read the file only: its mode is as the player left it.
    assert path.stat().st_mode & 0o777 == mode


def test_a_key_file_wowlab_cannot_use_is_a_problem_constructed(root: Path) -> None:
    path = _keep_key()
    path.write_text(json.dumps({"api_key": "x"}), encoding="utf-8")
    if POSIX:
        path.chmod(0o600)
    text, report = _art(root)
    assert _art_lines(text)[0] == (
        f"Art: a SteamGridDB key file is kept in {_where()}, but wowlab cannot use it"
    )
    assert report["art"]["key_state"] == "unusable"
    assert report["art"]["key_set"] is True
    assert report["art"]["key_safe"] is None
    assert any("SteamGridDB key's file cannot be used" in p for p in report["problems"])


def test_the_key_state_comes_from_the_key_reader_constructed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reader that refuses an exposed file is the one asked, and what it
    returns is never put in the report."""
    asked: list[bool] = []

    def reader() -> artsgdb.ApiKey:
        asked.append(True)
        return artsgdb.ApiKey(KEY)

    monkeypatch.setattr(artsgdb, "read_key", reader)
    report = cli._art_report()
    assert asked == [True]
    assert report.key_state == "set"
    _no_key(report.model_dump_json())


# ─── the art store ───────────────────────────────────────────────────────────


def test_an_empty_store_has_no_images_constructed(root: Path) -> None:
    store = artstore.ArtStore()
    store.set_level("install")  # makes the store's folders, no image
    text, report = _art(root)
    assert _art_lines(text)[1] == f"  Art folder: {store.root}: 0 image(s), 0.0 MB"
    art = report["art"]
    assert (art["store_exists"], art["store_images"], art["store_bytes"]) == (True, 0, 0)


def test_a_populated_store_reports_its_images_and_bytes_constructed(root: Path) -> None:
    store = artstore.ArtStore()
    store.put(_png(b"hero", 1_000_000), Sniff(), source="steamgriddb", author="someone")
    store.put(_png(b"logo", 500_000), Sniff(), source="steamgriddb")
    _keep_key()
    text, report = _art(root)
    assert _art_lines(text)[1] == f"  Art folder: {store.root}: 2 image(s), 1.5 MB"
    art = report["art"]
    assert (art["store_images"], art["store_bytes"]) == (2, 1_500_000)
    assert art["store_error"] is None


def test_a_store_that_cannot_be_read_says_why_constructed(root: Path) -> None:
    store = artstore.ArtStore()
    store.set_level("install")
    (store.root / "index.json").write_text("not json", encoding="utf-8")
    text, report = _art(root)
    art = report["art"]
    assert art["store_images"] is None and art["store_bytes"] is None
    assert art["store_error"] and "is not an art store file" in art["store_error"]
    assert _art_lines(text)[1].startswith(f"  Art folder: {store.root}: cannot be read (")


def _folder_at_key(path: Path) -> None:
    path.unlink()
    path.mkdir()


def _unopenable(path: Path) -> None:
    if not POSIX or os.geteuid() == 0:
        pytest.skip("a file its owner cannot open needs POSIX and a user other than root")
    path.chmod(0o000)


@pytest.mark.parametrize(
    "spoil", [_folder_at_key, _unopenable], ids=["not a plain file", "cannot be opened"]
)
def test_a_key_file_whose_mode_was_never_read_is_not_called_safe_constructed(
    root: Path, spoil: Any
) -> None:
    """`key_safe` is None when the reader never got to the file's mode."""
    path = _keep_key()
    spoil(path)
    try:
        text, report = _art(root)
    finally:
        if path.is_file():
            path.chmod(0o600)
    art = report["art"]
    assert (art["key_set"], art["key_state"], art["key_safe"]) == (True, "unusable", None)
    assert _art_lines(text)[0] == (
        f"Art: a SteamGridDB key file is kept in {_where()}, but wowlab cannot use it"
    )
    assert "readable by you only" not in _art_lines(text)[0]
