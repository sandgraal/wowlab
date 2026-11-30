"""`wowlab char gear`'s item icons (M22-10) on the `macos-70888` capture.

The install is a copy of `fixtures/macos-70888/` (`_forever_`, the owner's
warlock Sandgraal-Rizzen) in `tmp_path`; `WOWLAB_WOW_ROOT` points at it and
the user data directory is redirected into `tmp_path`. Where a test places
the recorded 1.60.1.70888 icon tables in that cache, the cache is
`constructed` (the tables are real wago.tools recordings, their place is
set up by the test). `char gear` reads the cache only: a test that would
reach the network fails, and nothing reads or writes a real install.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import platformdirs
import pytest
from typer.testing import CliRunner

from wowlab_core import cli, gamedata, install, pictures

FIXTURES = Path(__file__).resolve().parent / "fixtures"
LAUNCH = FIXTURES / "macos-70888"
FOREVER = "_forever_"  # the provenance row's flavor folder; tests may name it (L6)
BUILD = "1.60.1.70888"
# The eleven worn items, as `Item.1.60.1.70888.subset.csv`'s row names them.
WORN = {2578, 2580, 2632, 4309, 4344, 6537, 6541, 6543, 11287, 14113, 15970}

runner = CliRunner()


@pytest.fixture(autouse=True)
def user_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    redirected = tmp_path / "userdata" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: redirected)
    monkeypatch.delenv(install.ENV_FLAVOR, raising=False)

    def no_fetch(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("char gear fetched a table")

    monkeypatch.setattr(gamedata.GameData, "table", no_fetch)
    return redirected


@pytest.fixture(autouse=True)
def launch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(LAUNCH / ".build.info", root / ".build.info")
    shutil.copytree(LAUNCH / "forever", root / FOREVER)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.chdir(tmp_path)
    return root


def _cache(user_data: Path) -> Path:
    folder = user_data / "gamedata" / "tables" / BUILD
    folder.mkdir(parents=True)
    for table in pictures.ITEM_ICON_TABLES:
        shutil.copy2(FIXTURES / "wago" / f"{table}.{BUILD}.subset.csv", folder / f"{table}.csv")
    return folder


def _report() -> cli.CharGearReport:
    result = runner.invoke(cli.app, ["char", "gear", "--json"])
    assert result.exit_code == 0, (result.stdout, result.stderr, result.exception)
    return cli.CharGearReport.model_validate_json(result.stdout)


def test_each_filled_slot_has_its_items_icon(user_data: Path) -> None:
    _cache(user_data)
    report = _report()
    assert report.icons_absent is None
    by_slot = {s.slot: s.item_id for s in report.slots}
    assert {by_slot[i.slot] for i in report.item_icons} == WORN
    expected = pictures.item_icons(WORN, BUILD, cache_dir=user_data / "gamedata")
    assert expected is not None
    for icon in report.item_icons:
        item = by_slot[icon.slot]
        assert item is not None and icon.url == expected[item]
        assert pictures.icon_url(icon.url.rsplit("/", 1)[1].removesuffix(".jpg")) == icon.url
    chest = next(i for i in report.item_icons if by_slot[i.slot] == 2578)
    assert chest.url == "https://wow.zamimg.com/images/wow/icons/medium/inv_chest_fur.jpg"


def test_without_the_tables_there_are_no_icons_and_the_reason(user_data: Path) -> None:
    report = _report()
    assert report.item_icons == []
    why = report.icons_absent
    assert why is not None and "not downloaded for this game version" in why
    assert f"--build {BUILD}" in why and '"ManifestInterfaceData"' in why
    # The rest of the report is as it was: the gear is all there.
    assert {s.item_id for s in report.slots} == WORN


def test_constructed_an_unreadable_table_gives_the_reason_not_an_error(user_data: Path) -> None:
    folder = _cache(user_data)
    (folder / "Item.csv").write_bytes(b"ID,IconFileDataID\n1,2,3\n")
    report = _report()
    assert report.item_icons == []
    assert report.icons_absent is not None
    assert report.icons_absent.startswith("the item icon tables could not be read")


def test_the_text_output_is_unchanged_by_icons(user_data: Path) -> None:
    plain = runner.invoke(cli.app, ["char", "gear"])
    _cache(user_data)
    pictured = runner.invoke(cli.app, ["char", "gear"])
    assert plain.exit_code == pictured.exit_code == 0
    assert plain.stdout == pictured.stdout
    assert "zamimg" not in pictured.stdout
    data = json.loads(runner.invoke(cli.app, ["char", "gear", "--json"]).stdout)
    assert list(data)[-1] == "dressing"
