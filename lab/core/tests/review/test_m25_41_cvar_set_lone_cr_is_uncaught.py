# Probe from review of m25/41-addon-fix-commands; reproduces `cvar set` crashing with an uncaught EditError (exit 1, no message, no --json ErrorReport) on a Config.wtf whose last line has no break and ends in a lone CR
"""`wtfedit.set_cvar` refuses (EditError) to append a line after a last line
that has no line break and ends in a lone CR. `addons disable|enable` catch
that and exit 2 with the reason; `cvar set` calls `set_cvar` on the file
outside its `try`, so the EditError escapes `_handled` (it is a ValueError,
not one of `_HANDLED_ERRORS`): Typer exits 1 with a traceback, prints no
`wowlab:` line, and `--json` prints no `ErrorReport`.

The Config.wtf is the captured 70888 one with a constructed last line
appended (a boundary case, L8). The positive control is the same file
without the lone CR, which `cvar set` writes.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import platformdirs
import psutil
import pytest
from typer.testing import CliRunner

from wowlab_core import cli, guard, install

CAPTURE = Path(__file__).resolve().parents[1] / "fixtures" / "macos-70888"
FLAVOR = "_forever_"  # the provenance row's flavor folder; tests may name it (L6)


class _Idle:
    pid = 101

    def name(self) -> str:
        return "python3"

    def exe(self) -> str:
        return "/elsewhere/python3"

    def cmdline(self) -> list[str]:
        return ["/elsewhere/python3"]

    def status(self) -> str:
        return "running"


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(
        platformdirs, "user_data_path", lambda *a, **k: tmp_path / "userdata" / "wowlab"
    )
    monkeypatch.setattr(psutil, "process_iter", lambda *a, **k: iter([_Idle()]))
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FLAVOR)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.chdir(tmp_path)
    return root / FLAVOR / "WTF" / "Config.wtf"


def _run(*args: str):  # type: ignore[no-untyped-def]
    return CliRunner().invoke(cli.app, list(args), terminal_width=10_000)


def test_positive_control_a_plain_last_line_is_written(config: Path) -> None:
    config.write_bytes(config.read_bytes() + b'SET constructedProbe "1"')
    result = _run("cvar", "set", "checkAddonVersion", "0", "--yes")
    assert result.exit_code == 0, (result.stdout, result.stderr, result.exception)
    assert config.read_bytes().endswith(b'SET constructedProbe "1"\nSET checkAddonVersion "0"\n')


def test_constructed_lone_cr_last_line_is_a_handled_refusal(config: Path) -> None:
    before = config.read_bytes() + b'SET constructedProbe "1"\r'
    config.write_bytes(before)
    result = _run("cvar", "set", "checkAddonVersion", "0", "--yes")
    # As `addons disable|enable` do for the same case: a usage refusal with
    # the reason, not an uncaught exception.
    assert not isinstance(result.exception, ValueError), result.exception
    assert result.exit_code == 2, (result.stdout, result.stderr, result.exception)
    assert "carriage return" in result.stderr
    assert config.read_bytes() == before
    assert guard.history() == ()


def test_constructed_lone_cr_last_line_json_is_an_error_report(config: Path) -> None:
    config.write_bytes(config.read_bytes() + b'SET constructedProbe "1"\r')
    result = _run("cvar", "set", "checkAddonVersion", "0", "--yes", "--json")
    assert not isinstance(result.exception, ValueError), result.exception
    report = json.loads(result.stdout)
    assert report["exit_code"] == 2
