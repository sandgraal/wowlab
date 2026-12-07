# Probe from review of m25/42-crash-files; reproduces `addons crashes --json` growing past the UI's output cap on one report far under the reader's own size bound
"""A crash report of 400 KB of short lines, well under `MAX_REPORT_BYTES`
(4 MiB), makes `wowlab addons crashes --json` print more than the UI
server's `DEFAULT_OUTPUT_CAP_BYTES` (16 MiB), because every line is sent as
its own object. The Addons page's Crashes panel runs that command, so one
such report costs the panel every report of the flavor. At the reader's
bound (4 MiB of `x\\n`) the output measured 237 MB and 2.8 GB resident on
review. The reader's bounds (`MAX_REPORT_BYTES`, `MAX_REPORTS`) do not bound
what it emits.

CONSTRUCTED INPUT (L8: boundary test): the report is written for the test in
`tmp_path`; the install root's `.build.info` and `.flavor.info` are copies of
the `macos-71309` fixtures. Nothing reads or writes a real install.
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
NAME = "2026-11-21_10.00.00_Crash_1.txt"
runner = CliRunner()


@pytest.fixture
def flavor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: tmp_path / "userdata")
    monkeypatch.setattr(platformdirs, "user_config_path", lambda *a, **k: tmp_path / "config")
    root = tmp_path / "World of Warcraft"
    (root / FLAVOR / "Errors").mkdir(parents=True)
    shutil.copy2(FIXTURES / "macos-71309" / ".build.info", root / ".build.info")
    shutil.copy2(
        FIXTURES / "macos-71309" / "forever" / ".flavor.info", root / FLAVOR / ".flavor.info"
    )
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    return root / FLAVOR


def _json_size(flavor: Path, data: bytes) -> int:
    (flavor / "Errors" / NAME).write_bytes(data)
    result = runner.invoke(cli.app, ["addons", "crashes", "--json"])
    assert result.exit_code == 0, (result.stdout, result.exception)
    return len(result.stdout.encode("utf-8"))


def test_positive_control_small_report_is_well_under_the_cap(flavor: Path) -> None:
    data = (FIXTURES / "macos-71309" / "forever" / "Errors").glob("*.txt").__next__().read_bytes()
    assert _json_size(flavor, data) < DEFAULT_OUTPUT_CAP_BYTES // 100


def test_a_400_kb_report_keeps_the_json_under_the_ui_output_cap(flavor: Path) -> None:
    data = b"x\n" * 200_000  # 400 000 bytes: under a tenth of MAX_REPORT_BYTES
    assert len(data) < crashreport.MAX_REPORT_BYTES // 10
    assert _json_size(flavor, data) <= DEFAULT_OUTPUT_CAP_BYTES
