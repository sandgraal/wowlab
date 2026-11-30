# Probe from review of m22/10-icons-portraits; reproduces an offline `char twink` waiting through every download retry for the icon tables on each run
"""`char twink` with its own tables cached and the item icon tables not
(an existing player after the upgrade, or wago.tools down): the panel's
pictures are optional (`_twink_icons`: "the pictures are not what the
panel is for"), yet each run sits through the download's whole retry and
backoff schedule before the panel is printed, says on stderr that it is
downloading, and never says it failed.

CONSTRUCTED: the transport refuses every connection (no network is
reached); the sleeps are recorded, not slept. The install is a copy of
`fixtures/macos-70888/` in `tmp_path`, as in `test_cli_char_twink.py`.
"""

from __future__ import annotations

import shutil
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx
import platformdirs
import pytest
from typer.testing import CliRunner

from wowlab_core import cli, gamedata, install, pictures, twink

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
WAGO = FIXTURES / "wago"
BUILD = "1.60.1.70888"
FLAVOR = "_forever_"  # the fixture's flavor folder; tests may name it (L6)
CHARACTER = "1/Sandgraal-Rizzen"
runner = CliRunner()


def _recorded(table: str) -> Path:
    whole = WAGO / f"{table}.{BUILD}.csv"
    return whole if whole.is_file() else WAGO / f"{table}.{BUILD}.subset.csv"


@pytest.fixture
def offline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[float]:
    data = tmp_path / "userdata" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: data)
    monkeypatch.setattr(platformdirs, "user_config_path", lambda *a, **k: tmp_path / "cfg")
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(FIXTURES / "macos-70888" / ".build.info", root / ".build.info")
    shutil.copytree(FIXTURES / "macos-70888" / "forever", root / FLAVOR)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.delenv("WOWLAB_FLAVOR", raising=False)
    folder = data / "gamedata" / "tables" / BUILD
    folder.mkdir(parents=True)
    for table in twink.TABLES:  # the panel's own tables, from an earlier run
        shutil.copyfile(_recorded(table), folder / f"{table}.csv")
    slept: list[float] = []

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("constructed: no network", request=request)

    @contextmanager
    def fake() -> Iterator[gamedata.GameData]:
        source = gamedata.WagoSource(transport=httpx.MockTransport(refuse), sleep=slept.append)
        try:
            yield gamedata.GameData(source, cache_dir=data / "gamedata")
        finally:
            source.close()

    monkeypatch.setattr(cli, "_open_gamedata", fake)
    return slept


def _run() -> object:
    return runner.invoke(cli.app, ["char", "twink", "--character", CHARACTER, "--json"])


def test_positive_control_all_tables_cached_waits_for_nothing(
    offline: list[float], tmp_path: Path
) -> None:
    folder = tmp_path / "userdata" / "wowlab" / "gamedata" / "tables" / BUILD
    for table in pictures.ITEM_ICON_TABLES:
        if not (folder / f"{table}.csv").exists():
            shutil.copyfile(_recorded(table), folder / f"{table}.csv")
    result = _run()
    assert result.exit_code == 0, result.output
    assert offline == []


def test_an_offline_run_waits_out_the_retries_each_time(offline: list[float]) -> None:
    for _ in range(2):
        offline.clear()
        result = _run()
        assert result.exit_code == 0, result.output  # it does fail soft
        stderr = result.stderr
        print(f"\nslept {sum(offline):.0f} s in {len(offline)} back-offs; stderr: {stderr!r}")
        assert "downloading 3 item icon tables" in stderr
        # The defect: optional pictures cost the whole retry schedule on every
        # offline run, and nothing says the download failed.
        assert sum(offline) < 5, f"waited {sum(offline):.0f} s for optional icons"


if __name__ == "__main__":  # pragma: no cover
    sys.exit(pytest.main([__file__, "-s"]))
