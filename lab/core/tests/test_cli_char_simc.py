"""`wowlab char simc` (M25-36) on the `macos-71139` capture.

The install is a copy of `fixtures/macos-71139/` (`_forever_`, the
schema-5 record of Sandgraal-Rizzen) in `tmp_path`; `WOWLAB_WOW_ROOT`
points at it and the user data directory is redirected into `tmp_path`.
The expected stdout is the recorded profile of `test_simcprofile.py`.
Nothing is fetched, no simc runs, and nothing reads or writes a real
install. Tests labelled `constructed` give hostile `--out` names or place
the data folder inside the install.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

import platformdirs
import pytest
from typer.testing import CliRunner

from wowlab_core import cli, gamedata, install, simcprofile, simexport

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CAPTURE = FIXTURES / "macos-71139"
FOREVER = "_forever_"
ACCOUNT = "LABACCOUNTA"
WARLOCK = "1/Sandgraal-Rizzen"
EXPECTED = (
    Path(__file__).resolve().parent / "snapshots" / "simc" / "macos-71139-Sandgraal-Rizzen.simc"
).read_text(encoding="utf-8")

runner = CliRunner()


@pytest.fixture(autouse=True)
def user_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    redirected = tmp_path / "userdata" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: redirected)
    monkeypatch.delenv(install.ENV_FLAVOR, raising=False)

    def no_fetch(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("char simc fetched a table")

    monkeypatch.setattr(gamedata.GameData, "table", no_fetch)
    return redirected


@pytest.fixture
def game(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FOREVER)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.chdir(tmp_path)
    return root


def _tree(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def run(*args: str) -> Any:
    return runner.invoke(
        cli.app, ["char", "simc", "--character", WARLOCK, *args], terminal_width=200
    )


def test_stdout_is_the_recorded_profile_alone(game: Path, user_data: Path) -> None:
    before = _tree(game)
    done = run()
    assert done.exit_code == 0, done.output
    assert done.stdout == EXPECTED
    err = done.stderr.splitlines()
    assert err[0] == f"Character: {WARLOCK} in account {ACCOUNT}"
    # The one caveat shown by default: the capture's build is not the data's.
    assert err[1] == (
        "This character was saved by game build 1.60.1.71139; simc-forever's data at the read "
        "commit is 1.60.1.71309; items or talents of another build or game version may not load."
    )
    assert err[-1] == "2 notes: --notes shows them"
    assert _tree(game) == before
    assert not user_data.exists()  # without --out nothing is written anywhere


def test_notes_say_simc_is_built_by_the_player(game: Path) -> None:
    done = run("--notes")
    assert done.exit_code == 0, done.output
    assert done.stdout == EXPECTED
    assert "you build it yourself from its source" in done.stderr
    assert "some of its class models are early" in done.stderr
    assert "[verify]" not in done.stderr


def test_the_help_names_the_commit_the_source_was_read_at() -> None:
    """The help's "no ready-made program" is tied to the read, as the note is."""
    commit = simcprofile.load_format().source.commit[:7]
    done = runner.invoke(cli.app, ["char", "simc", "--help"], terminal_width=200)
    assert done.exit_code == 0, done.output
    words = " ".join(done.output.replace("│", " ").split())
    assert f"when its source was read (commit {commit}), simc-forever published no" in words


def test_json_is_the_report_with_the_same_text(game: Path) -> None:
    done = run("--json")
    assert done.exit_code == 0, done.output
    report = cli.CharSimcReport.model_validate_json(done.stdout)
    assert report.profile.text + "\n" == EXPECTED
    assert report.character == WARLOCK and report.flavor_folder == FOREVER
    assert report.path is None
    assert report.profile.talents_from == "loadout_string"
    assert report.profile.source_commit == simcprofile.load_format().source.commit
    assert report.profile.note in report.notes
    assert report.profile.data_build == simcprofile.load_format().source.data_build


def test_out_writes_only_into_the_data_folder(game: Path, user_data: Path) -> None:
    before = _tree(game)
    done = run("--out", "sandgraal.simc", "--json")
    assert done.exit_code == 0, done.output
    report = cli.CharSimcReport.model_validate_json(done.stdout)
    written = user_data / simexport.EXPORTS_DIR / "sandgraal.simc"
    assert report.path == str(written)
    assert written.read_text(encoding="utf-8") == EXPECTED
    assert _tree(game) == before


@pytest.mark.parametrize(
    "out", ["../x.simc", "/tmp/x.simc", "a/b.simc", ".hidden", "NUL.simc", ""], ids=repr
)
def test_a_name_that_is_not_plain_is_refused_before_reading_constructed(
    game: Path, user_data: Path, out: str
) -> None:
    done = run("--out", out)
    assert done.exit_code == 2, done.output
    assert "--out takes a plain file name" in done.stderr
    assert not user_data.exists()


def test_a_data_folder_inside_the_install_is_refused_constructed(
    game: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inside = game / FOREVER / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: inside)
    before = _tree(game)
    done = run("--out", "x.simc")
    assert done.exit_code != 0, done.output
    assert "nothing was written" in done.stderr
    assert _tree(game) == before
    assert not inside.exists()


def test_a_record_with_a_hostile_name_prints_no_extra_option_constructed(
    game: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The name is the one string the profile takes from the install. The
    record reader refuses a control character in it before simcprofile
    sees it, so the name is changed on the model the reader returns."""
    real = cli._cmd_char.labaddon.read_char

    def hostile(*a: Any, **k: Any) -> Any:
        record = real(*a, **k)
        return record.model_copy(
            update={"identity": record.identity.model_copy(update={"name": "A\nsave=x"})}
        )

    monkeypatch.setattr(cli._cmd_char.labaddon, "read_char", hostile)
    done = run()
    assert done.exit_code == 0, done.output
    lines = done.stdout.splitlines()
    assert 'warlock="Unnamed"' in lines
    assert not any(line.startswith("save=") for line in lines)
    assert "Left out: name:" in done.stderr
