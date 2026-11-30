"""Grades for the art-wave timing script (M23-14, `scripts/art_timing.py`).

The script is run by hand for its numbers; what runs here keeps it from
rotting: the route pass runs end to end on a tiny constructed store (no
budget is graded on a CI runner), the percentile is the nearest rank, the
sandbox moves every per-user folder, and the install pass refuses a missing
folder before it looks for a client. Nothing reads or writes an install, and
nothing calls a network service.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "art_timing.py"


def _module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("art_timing", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "WOWLAB_WOW_ROOT"}
    env["TMPDIR"] = str(tmp_path)
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )


def test_constructed_route_pass_runs_end_to_end_and_leaves_no_sandbox(tmp_path: Path) -> None:
    done = _run(tmp_path, "route", "--icons", "2", "--large", "1", "--requests", "12")
    assert done.returncode in (0, 1), done.stderr
    assert "store (constructed): 2 icons" in done.stdout
    assert "route all  :   12 requests" in done.stdout
    assert "route p95" in done.stdout
    assert [p for p in tmp_path.iterdir() if p.name.startswith("wowlab-art-timing-")] == []


def test_percentile_is_the_nearest_rank() -> None:
    m = _module()
    values = [float(v) for v in range(1, 101)]
    assert m.percentile(values, 95) == 95.0
    assert m.percentile(values, 50) == 50.0
    assert m.percentile([3.0, 1.0, 2.0], 95) == 3.0
    assert m.percentile([7.0], 95) == 7.0


def test_the_sandbox_moves_every_per_user_folder(tmp_path: Path) -> None:
    env = _module().sandbox_env(tmp_path)
    assert "WOWLAB_WOW_ROOT" not in env
    for name in (
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "XDG_DATA_HOME",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "WIN_PD_OVERRIDE_APPDATA",
        "WIN_PD_OVERRIDE_LOCAL_APPDATA",
    ):
        assert Path(env[name]) == tmp_path or tmp_path in Path(env[name]).parents, name


def test_the_fill_pass_refuses_a_missing_install_folder(tmp_path: Path) -> None:
    done = _run(tmp_path, "fill", "--root", str(tmp_path / "nowhere"))
    assert done.returncode == 2
    assert "is not a folder" in done.stderr
