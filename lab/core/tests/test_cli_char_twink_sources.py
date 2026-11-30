"""`wowlab char twink` names where each item comes from (M22-30).

The install is the `macos-70888` capture copied into `tmp_path`, as in
`test_cli_char_twink.py` (its served tables, its stand-in source: nothing
is fetched), with a CONSTRUCTED QuestieDB slice (`_questie_build.py`; no
byte of the third-party data is committed, M22-08's rule) placed in the
copy's AddOns folder before the run. Its item rows name the character's
worn chest (Barbaric Linen Vest, 2578) and the 29 list's best head
(Filigreed Shadow Circlet, 253981); its NPCs and quests are the lookup
tests' own. The copy is hashed after the slice is placed and checked
unchanged after the run. Nothing reads or writes a real install.
"""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from _questie_build import SLICE, place, toc_text
from test_cli_char_twink import (
    FIXTURES,
    FLAVOR,
    Tables,
    _state,
    report,
    run,
    served,
    slot,
)

from wowlab_core import install

__all__ = ["served"]  # the fixture, used by name

HEAD, CHEST = 253981, 2578
ITEMS: dict[int, dict[int, object]] = {
    HEAD: {1: "Filigreed Shadow Circlet", 6: [8]},  # name, questRewards
    CHEST: {1: "Barbaric Linen Vest", 14: [1001]},  # name, vendors
}


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(FIXTURES / "macos-70888" / ".build.info", root / ".build.info")
    shutil.copytree(FIXTURES / "macos-70888" / "forever", root / FLAVOR)
    entities = {**SLICE, "Item": {**SLICE["Item"], **ITEMS}}
    place(root / FLAVOR, toc_text(entities))
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.delenv("WOWLAB_FLAVOR", raising=False)
    monkeypatch.chdir(tmp_path)
    before = _state(root)
    yield root
    assert _state(root) == before, "the install copy changed"


def test_json_names_each_items_source_constructed(served: Tables, root: Path) -> None:
    r = report("--bracket", "29")
    p = r.twink
    assert p.sources_read is True and p.sources_absent is None
    best = slot(r, 1).candidates[0]
    assert best.item_id == HEAD
    assert [(s.kind, s.id, s.name, s.level) for s in best.sources] == [
        ("quest", 8, "A Rogue's Deal", 5)
    ]
    # No zone table is cached for this version, so no zone is named.
    assert best.source == "A reward of the quest A Rogue's Deal (level 5)"
    chest = slot(r, 5).worn
    assert chest is not None and chest.item_id == CHEST
    assert [(s.kind, s.id, s.name) for s in chest.sources] == [("vendor", 1001, "Innkeeper Grosk")]
    assert chest.source == "Sold by Innkeeper Grosk"
    # A candidate the slice does not list says so.
    other = slot(r, 1).candidates[1]
    assert other.sources == []
    assert other.source == "Not known: the QuestieDB addon does not list this item"
    assert all(c.source for s in p.slots for c in s.candidates)


def test_the_text_names_each_items_source_constructed(served: Tables, root: Path) -> None:
    result = run("--bracket", "29")
    assert result.exit_code == 0, result.stderr
    out = result.stdout
    assert (
        "  slot  5 Chest: Barbaric Linen Vest: score 3.6\n    from: Sold by Innkeeper Grosk\n"
        in out
    )
    assert (
        "    best: Filigreed Shadow Circlet (requires level 25, binds when picked up): score 23.6, "
        "12 stamina, 14 shadow damage\n"
        "      from: A reward of the quest A Rogue's Deal (level 5)\n" in out
    )
    assert "      from: Not known: the QuestieDB addon does not list this item\n" in out
    assert "Where each item comes from is not known" not in out


@pytest.mark.parametrize("args", [("--bracket", "29"), ("--bracket", "29", "--notes")])
def test_the_text_is_player_copy_constructed(
    served: Tables, root: Path, args: tuple[str, ...]
) -> None:
    from test_cli_player_copy import Install as PlayerCopyInstall
    from test_cli_player_copy import hits

    result = run(*args)
    assert result.exit_code == 0, result.stderr
    assert hits(result.stdout + result.stderr, PlayerCopyInstall.of(root)) == []
    if "--notes" in args:
        flat = " ".join(result.stdout.split())
        assert "Where each item comes from is read from the QuestieDB addon" in flat


def test_without_questiedb_the_text_says_so_once(served: Tables, tmp_path: Path) -> None:
    # The plain copy (no slice): one line for the panel, none per item.
    root = tmp_path / "plain" / "World of Warcraft"
    root.mkdir(parents=True)
    shutil.copy2(FIXTURES / "macos-70888" / ".build.info", root / ".build.info")
    shutil.copytree(FIXTURES / "macos-70888" / "forever", root / FLAVOR)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv(install.ENV_ROOT, str(root))
        mp.delenv("WOWLAB_FLAVOR", raising=False)
        result = run("--bracket", "29")
    assert result.exit_code == 0, result.stderr
    out = result.stdout
    assert out.count("Where each item comes from is not known") == 1
    assert (
        "Where each item comes from is not known: this game folder has no QuestieDB addon\n" in out
    )
    assert "from: " not in out
