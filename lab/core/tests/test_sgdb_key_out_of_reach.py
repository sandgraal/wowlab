"""No test reads the real SteamGridDB key (M23-13).

`doctor` asks whether a key is kept, and most tests move only the user data
directory, not the config folder the key lives in. The root `conftest.py`
answers the key folder rule with a folder that does not exist wherever it
would name the real one (`_user_dirs.keep_sgdb_key_out`). Reads nothing.
"""

from __future__ import annotations

import os
from pathlib import Path

import _user_dirs
import pytest
from _user_dirs import redirect_user_dirs

from wowlab_core import artsgdb


def test_the_key_folder_is_never_the_real_one() -> None:
    real = set(_user_dirs.note_real_sgdb_folder())
    assert real, "the real folder was noted before the tests ran"
    found = artsgdb.config_dir()
    assert str(found) not in real and os.path.realpath(found) not in real
    assert not found.exists()
    assert artsgdb.read_key() is None


def test_a_test_that_moves_its_folders_gets_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    redirect_user_dirs(monkeypatch, tmp_path / "home")
    assert tmp_path in artsgdb.config_dir().parents


def test_an_open_inside_the_real_key_folder_is_recorded() -> None:
    """The audit hook records an open under the real folder (driven directly
    here, with the real folder's name only; nothing is opened)."""
    (real, *_) = _user_dirs.note_real_sgdb_folder()
    opens = _user_dirs.SGDB_OPENS
    try:
        _user_dirs.audit_sgdb_opens("open", (str(Path(real) / "key.json"), "r", 0))
        _user_dirs.audit_sgdb_opens("open", (real + "-elsewhere", "r", 0))
        _user_dirs.audit_sgdb_opens("os.listdir", (real,))
        assert opens == [str(Path(real) / "key.json")]
    finally:
        del opens[:]
