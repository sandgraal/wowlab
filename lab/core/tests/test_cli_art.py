"""`wowlab art` (M23-08): show, fill, choices, pin, unpin, level, list, clear.

The install is the owner's schema-4 capture (`macos-70450/`, two characters
with an `identity` record: an Orc mage and an Undead warlock), set up as
`test_ui_character_header.py` does, in `tmp_path`, with the user data
directory redirected there (`data_dir`), so the art store is the test's own.
The race table in the cache is the recorded wago.tools export placed under
the installed version's name (constructed, as there). The images in the
store are `constructed` (`test_artstore.py`'s). Nothing is fetched: the
art sources are the stand-ins until their readers are built, and a test
swaps in a recording one to show what `fill` asks.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from test_artstore import NOW, Sniff, _png, _sha
from test_ui_character import ACCOUNT
from test_ui_character_header import (
    MAGE,
    WARLOCK,
    _cache_tables,
    _gear,
    data_dir,
    home,
    install70450,
)
from test_ui_explorer import FLAVOR
from typer.testing import CliRunner

from wowlab_core import art, artstore, cli
from wowlab_core.cli import _cmd_art

__all__ = ["data_dir", "home", "install70450"]  # fixtures, shared

runner = CliRunner()


def _run(*args: str, code: int = 0) -> Any:
    done = runner.invoke(cli.app, ["art", *args])
    assert done.exit_code == code, done.output
    return done


def _json(*args: str, code: int = 0) -> dict[str, Any]:
    done = _run(*args, "--json", code=code)
    return json.loads(done.stdout)  # type: ignore[no-any-return]


def _char_args(character: str = MAGE) -> list[str]:
    return ["--character", character, "--account", ACCOUNT, "--flavor", FLAVOR]


@pytest.fixture
def tables(install70450: Path, data_dir: Path) -> str:
    build: str = _gear(MAGE)["names"]["build"]
    _cache_tables(data_dir, build)
    return build


def _store() -> artstore.ArtStore:
    return artstore.ArtStore()


# ─── show ────────────────────────────────────────────────────────────────────


def test_show_without_the_race_table_is_neutral_and_says_why(
    install70450: Path, data_dir: Path
) -> None:
    report = _json("show", *_char_args())
    cli.ArtShowReport.model_validate(report)
    (row,) = report["characters"]
    assert row["character"] == MAGE
    assert row["facts"]["faction"] == "neutral"
    assert "names fetch" in row["faction_absent"]
    assert [s["slot"] for s in row["slots"]] == list(art.ART_SLOTS)
    assert all(s["chosen"]["source"] == "gradient" for s in row["slots"])
    # Read only: no art folder was made.
    assert not (data_dir / "art").exists()


def test_show_reads_the_side_from_the_cached_race_table(tables: str, data_dir: Path) -> None:
    report = _json("show", *_char_args())
    (row,) = report["characters"]
    assert row["facts"] == {
        "character": MAGE,
        "faction": "horde",
        "race": "Orc",
        "race_id": 2,
        "class_file": "MAGE",
        "class_id": 8,
        "spec_id": row["facts"]["spec_id"],
        "game": "forever",
    }
    assert row["faction_absent"] is None
    assert {s["chosen"]["gradient"] for s in row["slots"]} == {"horde"}
    assert report["level"] == "full"
    assert not (data_dir / "art").exists()


def test_show_all_lists_every_character(tables: str) -> None:
    report = _json("show", "--all", "--account", ACCOUNT, "--flavor", FLAVOR)
    names = [c["character"] for c in report["characters"]]
    assert names == sorted([MAGE, WARLOCK])
    races = {c["character"]: c["facts"]["race"] for c in report["characters"]}
    assert races == {MAGE: "Orc", WARLOCK: "Scourge"}
    done = _run("show", "--all", "--character", MAGE, "--flavor", FLAVOR, code=2)
    assert "not both" in done.output


def test_show_text_names_each_slot(tables: str) -> None:
    out = _run("show", *_char_args()).stdout
    assert f"{MAGE} (Horde)" in out
    for slot in art.ART_SLOTS:
        assert f"  {slot}: the horde gradient" in out


def test_show_chooses_a_faction_pin_from_the_store(tables: str) -> None:
    data = _png(b"horde-hero")
    _store().put(data, Sniff(), source="steamgriddb", author="maker", asset_id="hero-5", now=NOW)
    pinned = _json("pin", _sha(data), "--slot", "hero", "--faction", "horde")
    assert pinned["changed"] and pinned["scope"] == "faction:horde"
    report = _json("show", *_char_args())
    hero = next(s for s in report["characters"][0]["slots"] if s["slot"] == "hero")
    assert hero["chosen"]["source"] == "pin"
    assert hero["chosen"]["url"] == f"/api/art/{_sha(data)}.png"
    assert hero["chosen"]["author"] == "maker"


# ─── pin, unpin, level ───────────────────────────────────────────────────────


def test_pin_and_unpin_a_character(tables: str) -> None:
    data = _png(b"mine")
    _store().put(data, Sniff(), source="steamgriddb", now=NOW)
    # The folder name alone is looked up in the install.
    got = _json("pin", _sha(data), "--slot", "crest", *_char_args("Dangling-Participle"))
    assert got["scope"] == f"character:{MAGE}"
    assert [(p["slot"], p["sha256"]) for p in got["pins"]] == [("crest", _sha(data))]
    report = _json("show", *_char_args())
    crest = next(s for s in report["characters"][0]["slots"] if s["slot"] == "crest")
    assert crest["chosen"]["key"] == f"character:{MAGE}"
    gone = _json("unpin", *_char_args())
    assert gone["changed"] and gone["pins"] == []
    again = _json("unpin", *_char_args())
    assert not again["changed"]


def test_pin_refuses_an_image_not_in_the_store_and_bad_words(data_dir: Path) -> None:
    _run("pin", "0" * 64, "--slot", "hero", "--faction", "horde", code=1)
    _run("pin", "0" * 64, "--slot", "banner", "--faction", "horde", code=2)
    _run("pin", "0" * 64, "--slot", "hero", "--faction", "pirates", code=2)
    _run("pin", "0" * 64, "--slot", "hero", code=2)  # neither scope


def test_level_shows_and_sets(data_dir: Path) -> None:
    assert _json("level") == {"level": "full", "changed": False}
    assert not (data_dir / "art").exists()
    assert _json("level", "install") == {"level": "install", "changed": True}
    assert _json("level", "install") == {"level": "install", "changed": False}
    assert _store().art().level == "install"
    _run("level", "loud", code=2)


# ─── list, clear, choices ────────────────────────────────────────────────────


def test_list_and_clear(data_dir: Path) -> None:
    a, b = _png(b"a"), _png(b"b", 128)
    store = _store()
    store.put(a, Sniff(), source="steamgriddb", author="x", asset_id="logo-1", now=NOW)
    store.put(b, Sniff(), source="steamgriddb", now=NOW)
    store.pin("faction:alliance", "logo", _sha(a))
    listed = cli.ArtListReport.model_validate(_json("list"))
    assert [i.entry.sha256 for i in listed.images] == [_sha(a), _sha(b)]
    assert listed.images[0].pinned_for == ["faction:alliance logo"]
    assert listed.total_bytes == len(a) + len(b)
    assert listed.cap_bytes == artstore.CACHE_CAP_BYTES
    assert "2 image(s)" in _run("list").stdout
    cleared = _json("clear")
    assert cleared["result"]["removed"] == [_sha(b)] and cleared["result"]["kept"] == [_sha(a)]
    assert [e.sha256 for e in store.index().images] == [_sha(a)]
    out = _run("clear", "--pins").stdout
    assert "Removed 1 image(s)" in out and "1 pin(s) taken away" in out
    assert store.index().images == [] and store.art().pins == []


def test_choices_lists_the_store_and_the_picks_for_a_side(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    picks = art.load_picks(
        '[[pick]]\nfor = "faction:horde"\nslot = "hero"\nasset_type = "hero"\n'
        'asset_id = 9\nreason = "Orgrimmar"\n'
        '[[pick]]\nfor = "faction:alliance"\nslot = "hero"\nasset_type = "hero"\n'
        'asset_id = 8\nreason = "Stormwind"\n'
    )
    monkeypatch.setattr(art, "load_picks", lambda text=None: picks)
    data = _png(b"x")
    _store().put(data, Sniff(), source="steamgriddb", now=NOW)
    got = cli.ArtChoicesReport.model_validate(
        _json("choices", "--faction", "horde", "--slot", "hero")
    )
    assert got.scope == "faction:horde"
    assert [i.entry.sha256 for i in got.images] == [_sha(data)]
    assert [p.asset_id for p in got.picks] == [9]
    assert got.game == [] and got.game_absent


# ─── fill ────────────────────────────────────────────────────────────────────


class Recording:
    def __init__(self, source: str) -> None:
        self._source = source
        self.asked: list[tuple[str, list[str]]] = []

    @property
    def source(self) -> Any:
        return self._source

    def fill(
        self, slot: Any, facts: art.CharacterFacts, wanted: Sequence[art.Candidate]
    ) -> art.FillOutcome:
        self.asked.append((slot, [c.source for c in wanted]))
        assert facts.character == MAGE and facts.faction == "horde"
        return art.FillOutcome(source=self._source, slot=slot, state="nothing")  # type: ignore[arg-type]


def test_fill_with_the_stand_ins_asks_and_says_they_are_not_built(tables: str) -> None:
    report = cli.ArtFillReport.model_validate(_json("fill", *_char_args(), "--slot", "crest"))
    assert [(o.source, o.state) for o in report.asked] == [
        ("install", "not_available"),
        ("steamgriddb", "not_available"),
    ]
    assert report.character.slots[0].chosen.source == "gradient"
    out = _run("fill", *_char_args(), "--slot", "logo").stdout
    assert "cannot download art from SteamGridDB yet" in out


def test_fill_asks_each_source_for_what_it_serves_by_level(
    tables: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    install, sgdb = Recording("install"), Recording("steamgriddb")
    monkeypatch.setattr(_cmd_art, "_art_fillers", lambda: [install, sgdb])
    _json("fill", *_char_args())
    # The hero banner has no install art; the race icon has nothing else.
    assert install.asked == [(s, ["install"]) for s in art.ART_SLOTS if s in art.INSTALL_SLOTS]
    assert "hero" not in art.INSTALL_SLOTS and "race_icon" in art.INSTALL_SLOTS
    assert sgdb.asked == [(s, ["game"]) for s in art.SLOTS]

    install.asked.clear(), sgdb.asked.clear()
    _json("level", "install")
    _json("fill", *_char_args(), "--slot", "crest")
    assert install.asked == [("crest", ["install"])] and sgdb.asked == []

    install.asked.clear()
    _json("level", "off")
    report = _json("fill", *_char_args())
    assert report["asked"] == [] and install.asked == [] and sgdb.asked == []


def test_fill_skips_a_slot_that_already_shows_a_picture(
    tables: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    install, sgdb = Recording("install"), Recording("steamgriddb")
    monkeypatch.setattr(_cmd_art, "_art_fillers", lambda: [install, sgdb])
    data = _png(b"pinned")
    _store().put(data, Sniff(), source="steamgriddb", now=NOW)
    _json("pin", _sha(data), "--slot", "hero", "--faction", "horde")
    _json("fill", *_char_args())
    assert "hero" not in {slot for slot, _ in install.asked + sgdb.asked}
    assert [s for s, _ in sgdb.asked] == [s for s in art.SLOTS if s != "hero"]
