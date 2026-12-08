"""`wowlab market sync` on the owner's real `Auctionator.lua`, by hand
(M25-35; owner decision 2026-12-08, L8 exception for the Auctionator
reader). Never run in CI (ADR-0012):

    WOWLAB_WOW_ROOT=<the install> uv run pytest -m live \
        lab/core/tests/test_auctionator_live.py -s -p no:cacheprovider

What the constructed tests cannot show, checked here on the real file:
that it parses as data, that every realm Auctionator packed decodes
(`C_EncodingUtil.SerializeCBOR`'s output: its string kind, its lengths
being definite and its numbers), and that a sync yields rows. The store
goes to a user data directory in `tmp_path`; the install's WTF folder is
compared before and after (L1: nothing is written in it).

It prints counts only: never a price, an item, a realm, a name, a path or
the account folder, and no assertion message holds one.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from wowlab_core import auctionator, cli, install, layout

sys.path.insert(0, str(Path(__file__).resolve().parent / "parser"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from _casc_build import tree_state
from _live_install import live_root
from _user_dirs import redirect_user_dirs


@pytest.mark.live
def test_sync_reads_the_real_auctionator_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = live_root("Auctionator")
    home = tmp_path / "home"
    home.mkdir()
    redirect_user_dirs(monkeypatch, home)
    found = install.discover(root)
    flavors: list[tuple[str, int]] = []
    for flavor in found.flavors:
        lay = layout.Layout.for_flavor(flavor, found.root)
        files = auctionator.auctionator_files(lay.saved_variables())
        if files:
            flavors.append((flavor.folder, len(files)))
    if not flavors:
        pytest.skip("no flavor folder of the install has an account Auctionator.lua")

    for index, (folder, count) in enumerate(flavors):
        wtf = found.root / folder / "WTF"
        before = tree_state(wtf)
        result = CliRunner().invoke(
            cli.app, ["market", "sync", "--root", str(root), "--flavor", folder, "--json"]
        )
        after = tree_state(wtf)
        assert after == before, f"flavor {index}: the WTF folder changed (L1)"
        assert result.exit_code == 0, f"flavor {index}: market sync exited {result.exit_code}"
        report = json.loads(result.stdout)
        realms = [r for f in report["files"] for r in f["realms"]]
        errors = sum(1 for f in report["files"] if f["error"] is not None)
        encoded = sum(1 for r in realms if r["encoded"])
        items = sum(r["items"] for r in realms)
        rows = sum(r["rows"] for r in realms)
        skipped = sum(r["skipped_items"] + r["skipped_days"] for r in realms)
        versions = sorted({f["db_version"] for f in report["files"]}, key=str)
        print(
            f"flavor {index}: {count} file(s), {errors} error(s), {len(realms)} realm(s), "
            f"{encoded} packed, {items} items, {rows} rows, {skipped} skipped, "
            f"versions {versions}, warnings {len(report['warnings'])}"
        )
        assert errors == 0, f"flavor {index}: {errors} file(s) could not be read"
        assert rows > 0, f"flavor {index}: no rows"
        store = Path(report["store"])
        assert not store.is_relative_to(found.root), "the store is inside the install"
        assert store.is_relative_to(home), "the store is not in the test's user data directory"
