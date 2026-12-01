"""The SteamGridDB key in a folder of its own (M24-05).

On macOS and Windows platformdirs gives one folder for config and data, so
the key kept in `<user config>/wowlab/steamgriddb/` sat beside the kept
lists, and clearing them by hand lost it. The key now lives in
`<user config>/wowlab/steamgriddb-key/`, which holds nothing else, and a
key in the old folder is moved there once by the first key operation:
renamed (never read or copied, so its mode goes with it), refused into an
install and through a link.

Constructed (boundary): the key is made up (`KEY`), the old key file is
written here as `save_key` wrote it before M24-05 (`{"api_key": ...}`, 0600,
folder 0700), the install is a folder holding an empty `.build.info`, and
both platform layouts are made by pointing platformdirs at `tmp_path`. No
test reads the key's file to print it; none touches the real folders (the
root `conftest.py` keeps both out of reach, and the last tests here check
that it does).
"""

from __future__ import annotations

import errno
import json
import os
import stat
import sys
from datetime import UTC, datetime
from pathlib import Path

import _user_dirs
import platformdirs
import pytest
from typer.testing import CliRunner

from wowlab_core import artsgdb, cli

KEY = "constructed-not-a-real-key-" * 2  # made up; no SteamGridDB key looks so
POSIX = os.name == "posix"
no_links = pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges")
runner = CliRunner()


# ─── layouts ─────────────────────────────────────────────────────────────────


def _layout(monkeypatch: pytest.MonkeyPatch, config: Path, data: Path) -> None:
    monkeypatch.setattr(platformdirs, "user_config_path", lambda *a, **k: config)
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: data)


@pytest.fixture(params=["shared", "separate"])
def layout(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    """`shared`: macOS and Windows, one folder for config and data;
    `separate`: Linux (XDG), two."""
    if request.param == "shared":
        _layout(monkeypatch, tmp_path / "support" / "wowlab", tmp_path / "support" / "wowlab")
    else:
        _layout(monkeypatch, tmp_path / "config" / "wowlab", tmp_path / "share" / "wowlab")
    assert tmp_path in artsgdb.config_dir().parents
    assert tmp_path in artsgdb.old_key_dir().parents
    return str(request.param)


def _old_key(mode: int = 0o600) -> Path:
    """A key where wowlab kept it before M24-05, as `save_key` wrote it."""
    folder = artsgdb.old_key_dir()
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    path = folder / "key.json"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        handle.write(json.dumps({"api_key": KEY}) + "\n")
    path.chmod(mode)
    return path


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


def _same(a: Path) -> tuple[int, int, int]:
    st = a.lstat()
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def test_the_key_folder_holds_nothing_else_on_either_layout_constructed(layout: str) -> None:
    key_folder = artsgdb.config_dir()
    assert key_folder.name == "steamgriddb-key"
    # The lists' folder and the old key folder are never the key's folder,
    # nor inside it, nor around it.
    for other in (artsgdb.cache_dir(), artsgdb.old_key_dir()):
        assert other != key_folder
        assert key_folder not in other.parents and other not in key_folder.parents
    if layout == "shared":
        assert artsgdb.old_key_dir() == artsgdb.cache_dir()
    path = artsgdb.save_key(artsgdb.ApiKey(KEY))
    cache = artsgdb.SgdbCache()
    cache.keep_game("World of Warcraft", artsgdb.GameHit(id=1, name="World of Warcraft"))
    cache.keep_failure("x", "why", datetime(2026, 12, 1, tzinfo=UTC))
    assert path == artsgdb.key_path() and path.parent == key_folder
    assert sorted(p.name for p in key_folder.iterdir()) == ["key.json"]
    assert not (artsgdb.cache_dir() / "key.json").exists()
    if POSIX:
        assert _mode(key_folder) == 0o700 and _mode(path) == 0o600


# ─── the move ────────────────────────────────────────────────────────────────


def test_an_old_key_is_moved_once_and_keeps_its_modes_constructed(layout: str) -> None:
    old = _old_key()
    beside = artsgdb.old_key_dir() / "games.json"
    beside.write_text("{}\n", encoding="ascii")
    before = _same(old)
    kept = artsgdb.read_key()
    assert kept is not None and kept.value() == KEY
    new = artsgdb.key_path()
    assert not os.path.lexists(old) and new.is_file()
    # Renamed, not copied: the same file, so the same mode.
    assert _same(new) == before
    assert sorted(p.name for p in artsgdb.config_dir().iterdir()) == ["key.json"]
    assert beside.read_text(encoding="ascii") == "{}\n"  # the lists stay
    if POSIX:
        assert _mode(new) == 0o600 and _mode(artsgdb.config_dir()) == 0o700
    # A second run moves nothing and changes nothing.
    assert artsgdb.move_old_key() is None
    assert artsgdb.read_key() is not None and artsgdb.has_key()
    assert _same(new) == before
    assert not os.path.lexists(old)


def test_each_key_operation_moves_first_constructed(layout: str) -> None:
    _old_key()
    assert artsgdb.has_key()
    assert not os.path.lexists(artsgdb.old_key_dir() / "key.json")
    _old_key()
    artsgdb.remove_key()  # the moved key is the one removed; nothing comes back
    _old_key()
    assert artsgdb.remove_key() is True
    assert not os.path.lexists(artsgdb.old_key_dir() / "key.json")
    assert artsgdb.read_key() is None and not artsgdb.has_key()
    _old_key()
    artsgdb.save_key(artsgdb.ApiKey("f" * 32))
    assert not os.path.lexists(artsgdb.old_key_dir() / "key.json")
    assert artsgdb.read_key().value() == "f" * 32  # type: ignore[union-attr]


def test_a_key_already_in_its_folder_wins_over_an_old_one_constructed(layout: str) -> None:
    artsgdb.save_key(artsgdb.ApiKey("f" * 32))
    old = _old_key()
    assert artsgdb.move_old_key() is None
    assert not os.path.lexists(old)
    assert artsgdb.read_key().value() == "f" * 32  # type: ignore[union-attr]


@pytest.mark.skipif(not POSIX, reason="modes are checked on POSIX only")
def test_a_key_others_can_read_stays_refused_after_the_move_constructed(layout: str) -> None:
    _old_key(0o644)
    with pytest.raises(artsgdb.SgdbKeyExposedError):
        artsgdb.read_key()
    assert _mode(artsgdb.key_path()) == 0o644  # moved as it was, not made safe
    assert _mode(artsgdb.config_dir()) == 0o700


def test_no_old_folder_moves_nothing_and_makes_nothing_constructed(layout: str) -> None:
    assert artsgdb.move_old_key() is None
    assert artsgdb.read_key() is None
    assert not artsgdb.config_dir().exists()


# ─── races with another wowlab ───────────────────────────────────────────────

posix_only = pytest.mark.skipif(not POSIX, reason="the hard-link move is POSIX's")
NEWER = "f" * 32  # made up


def _keep_newer() -> None:
    """Another wowlab's `art key set`, as it lands on disk (written here
    directly: the real one would move first)."""
    path = artsgdb.key_path()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        handle.write(json.dumps({"api_key": NEWER}) + "\n")


@posix_only
def test_a_key_saved_between_the_check_and_the_move_wins_constructed(
    layout: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = _old_key()
    real_link = os.link

    def link(src: object, dst: object, **kw: object) -> None:
        _keep_newer()  # lands after the check that the key's folder is empty
        real_link(src, dst, **kw)  # type: ignore[arg-type]

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", link)
        assert artsgdb.move_old_key() is None
    assert not os.path.lexists(old)
    assert artsgdb.read_key().value() == NEWER  # type: ignore[union-attr]


@posix_only
@pytest.mark.parametrize("code", ["EPERM", "ENOTSUP", "EMLINK"])
def test_a_file_system_without_hard_links_falls_back_to_a_rename_constructed(
    layout: str, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    old = _old_key()
    before = _same(old)

    def link(*a: object, **k: object) -> None:
        raise OSError(getattr(errno, code), os.strerror(getattr(errno, code)))

    monkeypatch.setattr(os, "link", link)
    assert artsgdb.move_old_key() == artsgdb.key_path()
    assert not os.path.lexists(old) and _same(artsgdb.key_path()) == before


@posix_only
def test_a_key_another_wowlab_moved_meanwhile_is_found_constructed(
    layout: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = _old_key()
    real_link = os.link

    def link(src: object, dst: object, **kw: object) -> None:
        Path(str(src)).rename(Path(str(dst)))  # the other one moved it first
        real_link(src, dst, **kw)  # type: ignore[arg-type]

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", link)
        assert artsgdb.move_old_key() == artsgdb.key_path()
    assert not os.path.lexists(old)
    assert artsgdb.read_key().value() == KEY  # type: ignore[union-attr]


@posix_only
def test_an_old_key_gone_meanwhile_with_none_moved_is_nothing_constructed(
    layout: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _old_key()
    real_link = os.link

    def link(src: object, dst: object, **kw: object) -> None:
        Path(str(src)).unlink()  # another wowlab removed it (`art key remove`)
        real_link(src, dst, **kw)  # type: ignore[arg-type]

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", link)
        assert artsgdb.move_old_key() is None
    assert artsgdb.read_key() is None


# ─── what the move did (M25-29) ──────────────────────────────────────────────


def test_the_move_says_it_moved_once_constructed(layout: str) -> None:
    old = _old_key()
    assert artsgdb.move_old_key_action() == "moved"
    assert not os.path.lexists(old) and artsgdb.key_path().is_file()
    assert artsgdb.move_old_key_action() is None


def test_the_move_says_it_removed_an_old_copy_constructed(layout: str) -> None:
    artsgdb.save_key(artsgdb.ApiKey("f" * 32))
    old = _old_key()
    assert artsgdb.move_old_key_action() == "old_copy_removed"
    assert not os.path.lexists(old)
    assert artsgdb.read_key().value() == "f" * 32  # type: ignore[union-attr]
    assert artsgdb.move_old_key_action() is None


def test_nothing_to_move_says_nothing_constructed(layout: str) -> None:
    assert artsgdb.move_old_key_action() is None
    assert not artsgdb.config_dir().exists()


@posix_only
def test_a_key_another_wowlab_moved_meanwhile_was_not_moved_here_constructed(
    layout: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = _old_key()
    real_link = os.link

    def link(src: object, dst: object, **kw: object) -> None:
        Path(str(src)).rename(Path(str(dst)))  # the other one moved it first
        real_link(src, dst, **kw)  # type: ignore[arg-type]

    with monkeypatch.context() as patch:
        patch.setattr(os, "link", link)
        assert artsgdb.move_old_key_action() is None
    assert not os.path.lexists(old)
    assert artsgdb.read_key().value() == KEY  # type: ignore[union-attr]


# ─── refusals ────────────────────────────────────────────────────────────────


def _nothing_moved(old: Path) -> None:
    assert old.is_file() and not old.is_symlink()
    assert not os.path.lexists(artsgdb.key_path())


@no_links
def test_an_old_key_that_is_a_link_is_not_moved_constructed(layout: str, tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere.json"
    elsewhere.write_text(json.dumps({"api_key": KEY}), encoding="ascii")
    folder = artsgdb.old_key_dir()
    folder.mkdir(parents=True)
    (folder / "key.json").symlink_to(elsewhere)
    for operation in (artsgdb.move_old_key, artsgdb.read_key, artsgdb.remove_key):
        with pytest.raises(artsgdb.SgdbError):
            operation()
    assert not artsgdb.has_key()
    assert (folder / "key.json").is_symlink() and elsewhere.is_file()
    assert not os.path.lexists(artsgdb.key_path())


@no_links
def test_an_old_folder_that_is_a_link_is_not_moved_from_constructed(
    layout: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = tmp_path / "real-old"
    real.mkdir()
    (real / "key.json").write_text(json.dumps({"api_key": KEY}), encoding="ascii")
    link = tmp_path / "linked-old"
    link.symlink_to(real, target_is_directory=True)
    monkeypatch.setattr(artsgdb, "old_key_dir", lambda: link)
    with pytest.raises(artsgdb.SgdbError, match="link"):
        artsgdb.move_old_key()
    _nothing_moved(real / "key.json")


@no_links
def test_a_key_folder_that_is_a_link_is_not_moved_into_constructed(
    layout: str, tmp_path: Path
) -> None:
    old = _old_key()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    artsgdb.config_dir().parent.mkdir(parents=True, exist_ok=True)
    artsgdb.config_dir().symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(artsgdb.SgdbError, match="link"):
        artsgdb.move_old_key()
    assert old.is_file() and list(elsewhere.iterdir()) == []


def _install(at: Path) -> Path:
    at.mkdir(parents=True)
    (at / ".build.info").write_bytes(b"")
    return at


def test_a_key_is_never_moved_into_an_install_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install = _install(tmp_path / "World of Warcraft")
    _layout(monkeypatch, tmp_path / "config" / "wowlab", tmp_path / "share" / "wowlab")
    old = _old_key()
    monkeypatch.setattr(artsgdb, "config_dir", lambda: install / "_retail_" / "steamgriddb-key")
    with pytest.raises(artsgdb.SgdbError, match="install"):
        artsgdb.move_old_key()
    assert old.is_file()
    assert sorted(p.name for p in install.iterdir()) == [".build.info"]


def test_a_key_is_never_moved_out_of_an_install_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install = _install(tmp_path / "World of Warcraft")
    _layout(monkeypatch, install / "wowlab", tmp_path / "share" / "wowlab")
    monkeypatch.setattr(artsgdb, "config_dir", lambda: tmp_path / "keyhome" / "steamgriddb-key")
    old = _old_key()
    with pytest.raises(artsgdb.SgdbError, match="install"):
        artsgdb.move_old_key()
    _nothing_moved(old)


# ─── the words ───────────────────────────────────────────────────────────────


def test_art_key_set_names_the_folder_constructed(layout: str) -> None:
    _old_key()
    done = runner.invoke(cli.app, ["art", "key", "set"], input="f" * 32 + "\n", terminal_width=500)
    assert done.exit_code == 0, done.output
    assert KEY not in done.output and "f" * 32 not in done.output
    assert f"Kept your SteamGridDB key in {artsgdb.config_dir()}, a folder of its own" in (
        done.stdout
    )
    assert not os.path.lexists(artsgdb.old_key_dir() / "key.json")
    report = runner.invoke(cli.app, ["art", "key", "set", "--json"], input="f" * 32 + "\n")
    assert Path(json.loads(report.stdout)["key_path"]).parent == artsgdb.config_dir()


# ─── the test audit covers both folders ──────────────────────────────────────


def test_both_real_key_folders_are_noted_and_kept_out_of_reach() -> None:
    """Names only: neither real folder is opened."""
    real = set(_user_dirs.note_real_sgdb_folder())
    for rule in (artsgdb.config_dir, artsgdb.old_key_dir):
        unwrapped = rule.__wrapped__  # type: ignore[attr-defined]
        assert str(unwrapped()) in real
        found = rule()
        assert str(found) not in real and os.path.realpath(found) not in real
        assert not found.exists()
    assert artsgdb.move_old_key() is None


def test_an_open_inside_either_real_key_folder_is_recorded() -> None:
    """The audit hook, driven directly with the real folders' names; nothing
    is opened."""
    opens = _user_dirs.SGDB_OPENS
    real = [
        str(artsgdb.config_dir.__wrapped__()),  # type: ignore[attr-defined]
        str(artsgdb.old_key_dir.__wrapped__()),  # type: ignore[attr-defined]
    ]
    try:
        for folder in real:
            _user_dirs.audit_sgdb_opens("open", (str(Path(folder) / "key.json"), "r", 0))
        assert opens == [str(Path(folder) / "key.json") for folder in real]
    finally:
        del opens[:]
