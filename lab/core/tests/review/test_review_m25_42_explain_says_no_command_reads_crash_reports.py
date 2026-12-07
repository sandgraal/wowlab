# Probe from review of m25/42-crash-files; reproduces `explain` saying no command shows a crash report after `addons crashes` was added for it
"""`docs/LAB_PLAN.md` §15.6 (M13-23): `explain`'s `views` name the existing
read command that decodes a kind of file, from a table keyed by file-map
entry id. The branch gives the `errors` row the module `crashreport` and adds
`wowlab addons crashes`, which reads exactly these files, but no view: for a
crash report `explain` (and the Explorer's Preview) still tells the player
"no wowlab command shows this file's contents".

The install is a copy in `tmp_path` of the `macos-71309` fixtures (the root's
`.build.info`, the flavor's `.flavor.info` and one real crash report).
Nothing reads or writes a real install.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import platformdirs
import pytest
from typer.testing import CliRunner

from wowlab_core import cli

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "macos-71309"
FLAVOR = "_forever_"  # tests may name a flavor folder (L6)
NAME = "2026-11-20_11.17.07_Crash_25640.txt"
runner = CliRunner()


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: tmp_path / "userdata")
    monkeypatch.setattr(platformdirs, "user_config_path", lambda *a, **k: tmp_path / "config")
    root = tmp_path / "World of Warcraft"
    (root / FLAVOR / "Errors").mkdir(parents=True)
    shutil.copy2(FIXTURES / ".build.info", root / ".build.info")
    shutil.copy2(FIXTURES / "forever" / ".flavor.info", root / FLAVOR / ".flavor.info")
    shutil.copy2(FIXTURES / "forever" / "Errors" / NAME, root / FLAVOR / "Errors" / NAME)
    return root


def _explain(root: Path, rel: str) -> dict[str, object]:
    result = runner.invoke(cli.app, ["explain", str(root / rel), "--root", str(root), "--json"])
    assert result.exit_code == 0, (result.stdout, result.exception)
    loaded: dict[str, object] = json.loads(result.stdout)
    return loaded


def test_positive_control_flavor_info_has_a_view(root: Path) -> None:
    views = _explain(root, f"{FLAVOR}/.flavor.info")["views"]
    assert isinstance(views, list) and views


def test_a_crash_report_names_addons_crashes_as_its_view(root: Path) -> None:
    detail = _explain(root, f"{FLAVOR}/Errors/{NAME}")
    assert detail["views_note"] != "no wowlab command shows this file's contents"
    views = detail["views"]
    assert isinstance(views, list)
    assert any(view["command"] == ["addons", "crashes"] for view in views)
