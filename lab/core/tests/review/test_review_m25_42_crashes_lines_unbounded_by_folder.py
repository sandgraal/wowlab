# Probe from review of m25/42-crash-files; reproduces `addons crashes --lines` holding up to MAX_LINES objects per report for every report, unbounded by the folder's byte bound
"""Round 2 bounded the default output (fields only) and the bytes read from a
folder (`MAX_FOLDER_BYTES`, 32 MiB), and caps one report's split lines at
`MAX_LINES` (10,000). With `--lines` nothing bounds the lines across the
folder: 2,000 reports of 16 KiB of line breaks (32 MiB, inside every bound)
are 20 million line objects. Measured on review: a tenth of that (200 such
reports, 3.2 MiB) printed 226,734,810 bytes of JSON at 2.88 GB resident, so
the whole folder is about 29 GB. `--lines` is offered in the UI's Commands
form, which runs it under the same 16 MiB output cap the Crashes panel had
before round 2.

This probe uses 20 such reports (320 KiB, a hundredth of the folder bound)
and checks the `--json --lines` output stays under the UI's output cap.

CONSTRUCTED INPUT (L8: boundary test): reports written for the test in
`tmp_path`; the root's `.build.info` and `.flavor.info` are copies of the
`macos-71309` fixtures. Nothing reads or writes a real install.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import platformdirs
import pytest
from typer.testing import CliRunner

from wowlab_core import cli, crashreport, install
from wowlab_core.ui import DEFAULT_OUTPUT_CAP_BYTES

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FLAVOR = "_forever_"  # tests may name a flavor folder (L6)
runner = CliRunner()


@pytest.fixture
def errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: tmp_path / "userdata")
    monkeypatch.setattr(platformdirs, "user_config_path", lambda *a, **k: tmp_path / "config")
    root = tmp_path / "World of Warcraft"
    (root / FLAVOR / "Errors").mkdir(parents=True)
    shutil.copy2(FIXTURES / "macos-71309" / ".build.info", root / ".build.info")
    shutil.copy2(
        FIXTURES / "macos-71309" / "forever" / ".flavor.info", root / FLAVOR / ".flavor.info"
    )
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    return root / FLAVOR / "Errors"


def _size(*args: str) -> int:
    result = runner.invoke(cli.app, ["addons", "crashes", "--json", *args])
    assert result.exit_code == 0, (result.stdout, result.exception)
    return len(result.stdout.encode("utf-8"))


def _fill(errors: Path, count: int) -> int:
    for i in range(count):
        (errors / f"2026-01-01_00.00.00_Crash_{i + 1}.txt").write_bytes(b"\n" * 16_384)
    return count * 16_384


def test_positive_control_without_lines_is_small(errors: Path) -> None:
    _fill(errors, 20)
    assert _size() < DEFAULT_OUTPUT_CAP_BYTES // 100


def test_lines_of_a_folder_far_under_its_bound_stay_under_the_ui_output_cap(errors: Path) -> None:
    total = _fill(errors, 20)
    assert total <= crashreport.MAX_FOLDER_BYTES // 100
    assert _size("--lines") <= DEFAULT_OUTPUT_CAP_BYTES
