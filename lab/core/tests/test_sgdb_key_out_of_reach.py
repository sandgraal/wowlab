"""No test reads the real SteamGridDB key (M23-13).

`doctor` asks whether a key is kept, and most tests move only the user data
directory, not the config folder the key lives in. The root `conftest.py`
answers the key folder rule with a folder that does not exist wherever it
would name the real one (`_user_dirs.keep_sgdb_key_out`). Reads nothing.

M24-08: the audit hooks also record a rename, removal, new folder, mode
change or link touching a real folder, and what they recorded before a test
began fails that test instead of being dropped. The hooks are driven
directly with the real folders' names; nothing is opened or changed there.
"""

from __future__ import annotations

import os
import subprocess
import sys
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


def _real_key_folders() -> tuple[str, str]:
    """The real key folder and the one used before M24-05, by name only."""
    return (
        str(artsgdb.config_dir.__wrapped__()),  # type: ignore[attr-defined]
        str(artsgdb.old_key_dir.__wrapped__()),  # type: ignore[attr-defined]
    )


def test_a_rename_between_the_real_key_folders_is_recorded() -> None:
    """An `os.rename` event built from the real folder names, as the key's
    move from the old folder would raise it: both ends are recorded."""
    new, old = _real_key_folders()
    assert Path(new).name == "steamgriddb-key" and Path(old).name == "steamgriddb"
    source, target = str(Path(old) / "key.json"), str(Path(new) / "key.json")
    opens = _user_dirs.SGDB_OPENS
    try:
        _user_dirs.audit_sgdb_opens("os.rename", (source, target, None, None))
        assert opens == [f"os.rename {source}", f"os.rename {target}"]
    finally:
        del opens[:]


def test_each_change_inside_a_real_key_folder_is_recorded(tmp_path: Path) -> None:
    """Every watched event, with a path inside the old folder, is recorded;
    the same events naming only `tmp_path`, or a descriptor, are not."""
    _, old = _real_key_folders()
    inside = str(Path(old) / "key.json")
    elsewhere = str(tmp_path / "key.json")
    events = [
        ("os.remove", (inside, None)),
        ("os.rmdir", (old, None)),
        ("os.mkdir", (old, 0o700, None)),
        ("os.chmod", (inside, 0o600, None)),
        ("os.link", (elsewhere, inside, None, None, True)),
        ("os.symlink", (inside, elsewhere, None)),
        ("shutil.rmtree", (old, None)),
    ]
    opens = _user_dirs.SGDB_OPENS
    try:
        for event, args in events:
            _user_dirs.audit_sgdb_opens(event, args)
        for event in _user_dirs.WATCHED_EVENTS:
            _user_dirs.audit_sgdb_opens(event, (elsewhere, elsewhere, None, None))
            _user_dirs.audit_sgdb_opens(event, (7, 8, None, None))
        _user_dirs.audit_sgdb_opens("os.listdir", (old,))
        assert opens == [
            f"os.remove {inside}",
            f"os.rmdir {old}",
            f"os.mkdir {old}",
            f"os.chmod {inside}",
            f"os.link {inside}",
            f"os.symlink {inside}",
            f"shutil.rmtree {old}",
        ]
    finally:
        del opens[:]


def test_a_relative_path_is_placed_against_the_working_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A stand-in folder under `tmp_path` is added to the real ones for this
    test, and the working folder moves there, never into a real one."""
    stand_in = Path(os.path.realpath(tmp_path)) / "steamgriddb"
    stand_in.mkdir()
    monkeypatch.setattr(
        _user_dirs, "_REAL_SGDB_FOLDERS", [*_user_dirs._REAL_SGDB_FOLDERS, str(stand_in)]
    )
    monkeypatch.chdir(stand_in)
    opens = _user_dirs.SGDB_OPENS
    try:
        _user_dirs.audit_sgdb_opens("os.remove", ("key.json", None))
        _user_dirs.audit_sgdb_opens("os.remove", (str(Path("..", "other.json")), None))
        assert opens == ["os.remove key.json"]
    finally:
        del opens[:]


def test_a_parent_of_a_real_key_folder_counts() -> None:
    """Removing, renaming, or changing the mode of a folder the real key
    folders lie in, or opening it (how a `dir_fd` route starts), is
    recorded; a rename into it, or an open of a file beside it, is not."""
    new, old = _real_key_folders()
    parent = str(Path(new).parent)
    assert parent == str(Path(old).parent)
    beside = str(Path(parent) / "lists.json")
    opens = _user_dirs.SGDB_OPENS
    try:
        _user_dirs.audit_sgdb_opens("shutil.rmtree", (parent, None))
        _user_dirs.audit_sgdb_opens("os.rename", (parent, parent + "-gone", None, None))
        _user_dirs.audit_sgdb_opens("os.rmdir", (parent, None))
        _user_dirs.audit_sgdb_opens("os.chmod", (parent, 0o000, None))
        _user_dirs.audit_sgdb_opens("open", (parent, None, 0))
        _user_dirs.audit_sgdb_opens("os.rename", (beside, parent, None, None))
        _user_dirs.audit_sgdb_opens("open", (beside, "r", 0))
        _user_dirs.audit_sgdb_opens("os.remove", (parent, None))
        assert opens == [
            f"shutil.rmtree {parent}",
            f"os.rename {parent}",
            f"os.rmdir {parent}",
            f"os.chmod {parent}",
            parent,
        ]
    finally:
        del opens[:]


def test_the_rest_of_the_watched_events_are_recorded() -> None:
    _, old = _real_key_folders()
    inside = str(Path(old) / "key.json")
    names = ["os.truncate", "os.utime", "os.chown", "os.chflags", "os.setxattr"]
    names.append("os.removexattr")
    opens = _user_dirs.SGDB_OPENS
    try:
        for name in names:
            _user_dirs.audit_sgdb_opens(name, (inside, 0, 0, None))
        assert opens == [f"{name} {inside}" for name in names]
    finally:
        del opens[:]


def test_the_manager_guard_records_a_rename_into_a_real_folder(tmp_path: Path) -> None:
    [first, *_] = _user_dirs.note_real_manager_folders()
    inside = str(Path(first, "agent", "GameInstances", "AddonGameInstance.json"))
    opens = _user_dirs.MANAGER_OPENS
    try:
        _user_dirs.audit_manager_opens("os.rename", (str(tmp_path / "x"), inside, None, None))
        assert opens == [f"os.rename {inside}"]
    finally:
        del opens[:]


def test_what_was_seen_before_a_test_is_reported_once() -> None:
    seen = ["/a", "/b", "/a"]
    message = _user_dirs.early_opens(seen)
    assert message is not None and message.endswith(": /a; /b")
    assert "before this test began" in message
    assert seen == [] and _user_dirs.early_opens(seen) is None


_EARLY = """
from pathlib import Path

import _user_dirs

# At collection, before any test's fixture: the hooks are fed directly with
# paths inside the real folders. Nothing is opened.
(_key, *_) = _user_dirs.note_real_sgdb_folder()
_user_dirs.audit_sgdb_opens("open", (str(Path(_key) / "key.json"), "r", 0))
(_manager, *_) = _user_dirs.note_real_manager_folders()
_user_dirs.audit_manager_opens("os.remove", (str(Path(_manager) / "records.json"), None))


def test_one():
    pass


def test_two():
    pass


def test_three():
    pass
"""


def test_an_open_recorded_before_the_fixture_is_reported(tmp_path: Path) -> None:
    """A probe: a separate pytest run, with the root `conftest.py` as its
    plugin, whose test module feeds each hook a path inside a real folder at
    collection. Before M24-08 the fixtures emptied the record and every test
    passed. M24-08 failed the first two tests at setup, one per hook, so the
    SteamGridDB open was reported on `test_two`, which had nothing to do
    with it; since M25-29 both are reported once, on the first test, saying
    they were made at collection."""
    returncode, output = _child_run(tmp_path, _EARLY)
    assert returncode == 1, output
    assert "2 passed, 1 error" in output, output
    assert "ERROR at setup of test_one" in output, output
    assert "before this test began" in output, output
    assert "key.json" in output and "os.remove" in output and "records.json" in output, output
    assert "(while the test modules were collected)" in output, output


_TEARDOWN = """
from pathlib import Path

import _user_dirs
import pytest


@pytest.fixture(scope="class")
def wide():
    yield
    # In test_one's teardown, after the audit fixtures' own check (a
    # class-scoped fixture outlives them). Nothing is opened.
    (key, *_) = _user_dirs.note_real_sgdb_folder()
    _user_dirs.audit_sgdb_opens("open", (str(Path(key) / "teardown.json"), "r", 0))


class TestFirst:
    def test_one(self, wide):
        pass


@pytest.fixture(scope="session")
def early():
    # In test_two's setup, before the audit fixtures (a session-scoped fixture
    # is set up first). Nothing is opened.
    (key, *_) = _user_dirs.note_real_sgdb_folder()
    _user_dirs.audit_sgdb_opens("open", (str(Path(key) / "setup.json"), "r", 0))
    yield


def test_two(early):
    pass


def test_three():
    pass
"""


@pytest.mark.parametrize("workers", [(), ("-n", "1")], ids=["one-process", "xdist"])
def test_an_open_outside_the_audit_fixtures_fails_the_test_that_made_it(
    tmp_path: Path, workers: tuple[str, ...]
) -> None:
    """M25-29 (the M24 wave review's follow-up): an open in a test's
    teardown that the audit fixtures' own check cannot see fails that test
    at teardown, not the next test at setup; one in a test's setup before
    the fixtures fails that test, naming its setup (a control: M24-08
    already did). The test after both passes."""
    returncode, output = _child_run(tmp_path, _TEARDOWN, *workers)
    assert returncode == 1, output
    assert "2 passed, 2 errors" in output, output  # test_one's own call passed
    assert "ERROR at teardown of TestFirst.test_one" in output, output
    assert "teardown.json (in the teardown of test_child.py::TestFirst::test_one)" in output
    assert "ERROR at setup of test_two" in output, output
    assert "setup.json (in the setup of test_child.py::test_two)" in output, output
    assert "ERROR at setup of test_three" not in output, output


_LATE = """
from pathlib import Path

import _user_dirs
import pytest


@pytest.fixture(scope="session")
def late():
    yield
    # In the last test's teardown, after the audit fixtures' own check: the
    # hook is fed directly with a path inside the real folder. Nothing is opened.
    (key, *_) = _user_dirs.note_real_sgdb_folder()
    _user_dirs.audit_sgdb_opens("open", (str(Path(key) / "late.json"), "r", 0))


def test_one(late):
    pass
"""


@pytest.mark.parametrize("workers", [(), ("-n", "1")], ids=["one-process", "xdist"])
def test_an_open_in_the_last_teardown_fails_the_last_test(
    tmp_path: Path, workers: tuple[str, ...]
) -> None:
    """A session-scoped fixture's teardown runs in the last test's teardown,
    and since M25-29 fails that test there, as pytest reports the fixture's
    own errors (M24-08 reported it only after the last test)."""
    returncode, output = _child_run(tmp_path, _LATE, *workers)
    assert "1 passed, 1 error" in output and returncode == 1, output
    assert "ERROR at teardown of test_one" in output, output
    assert "late.json (in the teardown of test_child.py::test_one)" in output, output
    assert "after the last test" not in output, output


_SHARED = """
from pathlib import Path

import _user_dirs
import pytest


@pytest.fixture(scope="module")
def shared():
    yield
    # Torn down inside the last user's teardown, the @live test's, after the
    # audit fixtures let that test's own touches go. Nothing is opened.
    (key, *_) = _user_dirs.note_real_sgdb_folder()
    _user_dirs.audit_sgdb_opens("open", (str(Path(key) / "shared.json"), "r", 0))


def test_plain(shared):
    pass


@pytest.mark.live
def test_live(shared):
    pass
"""

_SHARED_THEN = """
def test_next():
    pass
"""


def test_a_shared_fixture_open_in_a_live_tests_teardown_fails_that_test(
    tmp_path: Path,
) -> None:
    """M25-29, security review: a module-scoped fixture whose last user is
    an `@live` test opens a real key folder at its teardown. The live test
    fails at teardown (a live test is exempt only for its own touches); the
    next test, in another file, passes (on main it failed)."""
    returncode, output = _child_run(tmp_path, _SHARED, then=_SHARED_THEN)
    assert returncode == 1, output
    assert "3 passed" in output and "1 error" in output, output
    assert "ERROR at teardown of test_live" in output, output
    assert "shared.json (in the teardown of test_child.py::test_live)" in output, output
    assert "ERROR at setup of test_next" not in output, output


_AFTER = """
from pathlib import Path

import _user_dirs
import pytest


@pytest.hookimpl(tryfirst=True)
def pytest_sessionfinish(session):
    # After every test's teardown, before the root conftest.py's check: the
    # hook is fed directly with a path inside the real folder. Nothing is opened.
    (key, *_) = _user_dirs.note_real_sgdb_folder()
    _user_dirs.audit_sgdb_opens("open", (str(Path(key) / "after.json"), "r", 0))
"""


@pytest.mark.parametrize("workers", [(), ("-n", "1")], ids=["one-process", "xdist"])
def test_an_open_recorded_after_the_last_test_fails_the_run(
    tmp_path: Path, workers: tuple[str, ...]
) -> None:
    """What no test's teardown saw still fails the run, also under
    pytest-xdist: the worker hands it to the controller (M24-08)."""
    returncode, output = _child_run(
        tmp_path, "def test_one():\n    pass\n", *workers, plugin=_AFTER
    )
    assert "1 passed" in output and returncode == 1, output
    assert "error" not in output.casefold(), output
    assert "after the last test" in output and "after.json" in output, output
    assert "(after the teardown of test_child.py::test_one)" in output, output


def _child_run(
    tmp_path: Path,
    source: str,
    *extra: str,
    plugin: str | None = None,
    then: str | None = None,
) -> tuple[int, str]:
    """A separate pytest run of `source`, with the root `conftest.py` as its
    plugin (and `plugin`, as the module `child_plugin`, when given), and of
    `then` as a second test file after it; its exit code and its output."""
    (tmp_path / "test_child.py").write_text(source, encoding="utf-8")
    files = [str(tmp_path / "test_child.py")]
    if then is not None:
        (tmp_path / "test_child_then.py").write_text(then, encoding="utf-8")
        files.append(str(tmp_path / "test_child_then.py"))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "WOWLAB_WOW"))}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[3])
    plugins: tuple[str, ...] = ()
    if plugin is not None:
        modules = tmp_path / "plugins"
        modules.mkdir()
        (modules / "child_plugin.py").write_text(plugin, encoding="utf-8")
        env["PYTHONPATH"] += os.pathsep + str(modules)
        plugins = ("-p", "child_plugin")
    done = subprocess.run(
        [
            *(sys.executable, "-m", "pytest", "-p", "conftest", *plugins, "-p", "no:cacheprovider"),
            *("-q", *extra, "--rootdir", str(tmp_path), *files),
        ],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    return done.returncode, done.stdout + done.stderr
