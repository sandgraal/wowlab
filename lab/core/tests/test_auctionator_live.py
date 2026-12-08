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

It also prints, as counts, which of Auctionator's two forms the file uses
(realm keys ending in a faction or holding a space, and the item keys of
each kind; docs/LAB_FORMATS.md §4.5 marks this [verify] for Forever), and
asserts that no day was skipped and no record holds a field beyond m, h,
l and a; item keys of no known kind are counted and printed, not refused
(the owner's Auctionator 352 save held one).

It prints counts only: never a price, an item, a realm, a name, a path or
the account folder. Every assertion is on a plain boolean or count, so a
failure prints no path or value read from the install.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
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
        same = tree_state(wtf) == before
        assert same, f"flavor {index}: the WTF folder changed (L1)"
        code = result.exit_code
        assert code == 0, f"flavor {index}: market sync exited {code}"
        report = json.loads(result.stdout)
        realms = [r for f in report["files"] for r in f["realms"]]
        errors = sum(1 for f in report["files"] if f["error"] is not None)
        encoded = sum(1 for r in realms if r["encoded"])
        chunks = sum(r["chunks"] for r in realms)
        items = sum(r["items"] for r in realms)
        rows = sum(r["rows"] for r in realms)
        skipped_items = sum(r["skipped_items"] for r in realms)
        skipped_days = sum(r["skipped_days"] for r in realms)
        rounded = sum(r["rounded"] for r in realms)
        unknown = sum(r["unknown_fields"] for r in realms)
        names = [str(r["realm"]) for r in realms]
        faction = sum(1 for n in names if n.endswith((" Alliance", " Horde")))
        spaced = sum(1 for n in names if " " in n)
        # The kind of every item key, read again from the file itself.
        lay = layout.Layout.for_flavor(
            next(f for f in found.flavors if f.folder == folder), found.root
        )
        kinds: Counter[str] = Counter()
        unread = 0
        for f in auctionator.auctionator_files(lay.saved_variables()):
            # Guarded: an error here would name the file's path; it is
            # counted, and the count asserted below.
            try:
                database = auctionator.read(lay.flavor_path / f.path, root=lay.install_root)
            except Exception:  # counted, never printed
                unread += 1
                continue
            keys = {row.key for realm in database.realms for row in realm.rows}
            kinds.update(auctionator.key_kind(k)[0] for k in keys)
        versions = sorted({f["db_version"] for f in report["files"]}, key=str)
        print(
            f"flavor {index}: {count} file(s), {errors} error(s), {len(names)} realm key(s) "
            f"({faction} ending in a faction, {spaced} with a space), {encoded} packed in {chunks} chunk(s), "
            f"{items} items, {rows} rows, {skipped_items} items and {skipped_days} days "
            f"skipped, {rounded} rounded, {unknown} unknown fields, key kinds "
            f"{dict(sorted(kinds.items()))}, versions {versions}, "
            f"warnings {len(report['warnings'])}"
        )
        assert errors == 0, f"flavor {index}: {errors} file(s) could not be read"
        assert unread == 0, f"flavor {index}: {unread} file(s) could not be read again"
        assert rows > 0, f"flavor {index}: no rows"
        assert skipped_days == 0, f"flavor {index}: {skipped_days} days skipped"
        assert unknown == 0, f"flavor {index}: {unknown} unknown record fields"
        # A key of no known kind is kept and counted, not asserted away: the
        # owner's 352 save held one (structure read, 2026-12-08). The print
        # above says how many.
        store = Path(report["store"])
        outside = not store.is_relative_to(found.root)
        assert outside, "the store is inside the install"
        in_home = store.is_relative_to(home)
        assert in_home, "the store is not in the test's user data directory"
