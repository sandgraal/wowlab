"""`wowlab art` (M23-08): show, fill, choices, pin, unpin, level, list, clear.

The install is the owner's schema-4 capture (`macos-70450/`, two characters
with an `identity` record: an Orc mage and an Undead warlock), set up as
`test_ui_character_header.py` does, in `tmp_path`, with the user data
directory redirected there (`data_dir`), so the art store is the test's own.
The race table in the cache is the recorded wago.tools export placed under
the installed version's name (constructed, as there). The images in the
store are `constructed` (`test_artstore.py`'s). Nothing is fetched: the
settings folder is the test's own, so no SteamGridDB key is kept, the
capture has no game store, and a test swaps in a recording source to show
what `fill` asks.
"""

from __future__ import annotations

import json
import shlex
import socket
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import platformdirs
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

from wowlab_core import art, artsgdb, artstore, cli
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


@pytest.fixture(autouse=True)
def config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """wowlab's settings folder for this test only (M23-06): the real
    fillers read the SteamGridDB key from it, so the user's own key is
    never read, and none is kept here."""
    folder = tmp_path / "userconfig" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_config_path", lambda *a, **k: folder)
    return folder


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """Every socket that would open is refused and recorded (constructed)."""
    tried: list[object] = []

    def refuse(*args: object, **kwargs: object) -> None:
        tried.append(args)
        raise AssertionError("a test tried to open a network connection")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    return tried


# ─── show ────────────────────────────────────────────────────────────────────


def test_show_without_the_race_table_the_side_is_unknown_and_says_why(
    install70450: Path, data_dir: Path
) -> None:
    report = _json("show", *_char_args())
    cli.ArtShowReport.model_validate(report)
    (row,) = report["characters"]
    assert row["character"] == MAGE
    assert row["facts"]["faction"] is None  # unknown, not neutral
    assert "names fetch" in row["faction_absent"]
    assert [s["slot"] for s in row["slots"]] == list(art.ART_SLOTS)
    assert all(s["chosen"]["source"] == "gradient" for s in row["slots"])
    assert {s["chosen"]["gradient"] for s in row["slots"]} == {"neutral"}
    # No faction pin or pick is a candidate while the side is unknown.
    assert not any(
        (c["key"] or "").startswith("faction:") for s in row["slots"] for c in s["candidates"]
    )
    out = _run("show", *_char_args()).stdout
    assert f"{MAGE} (side unknown)" in out
    # Read only: no art folder was made.
    assert not (data_dir / "art").exists()


def test_the_race_table_message_names_where_to_look() -> None:
    _, why = _cmd_art._race_rows(None, 2)
    assert why is not None and "wowlab install show" in why


def test_show_reads_the_side_from_the_cached_race_table(tables: str, data_dir: Path) -> None:
    report = _json("show", *_char_args())
    (row,) = report["characters"]
    assert row["facts"] == {
        "character": MAGE,
        "faction": "horde",
        "sex": "male",  # the record's sex_raw 2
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
    # Each candidate passed over is named with why, as the help says (the
    # prose is wrapped to the terminal, so compare it unwrapped).
    flat = " ".join(out.split())
    assert "passed over: your game folder: not yet read into wowlab's art folder" in flat
    assert "passed over: SteamGridDB's top picture: not yet read into wowlab's art folder" in flat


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


def test_show_and_fill_text_describe_the_picture_not_its_address(tables: str) -> None:
    # Owner, 2026-11-30: the address only `wowlab ui` answers means nothing
    # to a player; the text gives the picture's size, the JSON keeps both.
    data = _png(b"horde-hero")
    sniff = Sniff(width=2992, height=1152)
    _store().put(data, sniff, source="steamgriddb", author="maker", now=NOW)
    _json("pin", _sha(data), "--slot", "hero", "--faction", "horde")
    size = "2992x1152 picture"
    for args in (["show", *_char_args()], ["fill", *_char_args()]):
        out = _run(*args).stdout
        assert f"  hero: your pin for faction:horde ({size}), by maker" in out, out
        assert "/api/art/" not in out
    hero = next(
        s for s in _json("show", *_char_args())["characters"][0]["slots"] if s["slot"] == "hero"
    )
    assert hero["chosen"]["url"] == f"/api/art/{_sha(data)}.png"
    assert hero["chosen"]["sha256"] == _sha(data)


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
    install70450: Path, data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A side's picks, and the picks for the flavor's game (`game:forever`
    for the capture's version) and every game, in that order (constructed
    picks)."""
    picks = art.load_picks(
        '[[pick]]\nfor = "game:any"\nslot = "hero"\nasset_type = "hero"\n'
        'asset_id = 7\nreason = "any"\n'
        '[[pick]]\nfor = "faction:horde"\nslot = "hero"\nasset_type = "hero"\n'
        'asset_id = 9\nreason = "Orgrimmar"\n'
        '[[pick]]\nfor = "faction:alliance"\nslot = "hero"\nasset_type = "hero"\n'
        'asset_id = 8\nreason = "Stormwind"\n'
        '[[pick]]\nfor = "game:forever"\nslot = "hero"\nasset_type = "hero"\n'
        'asset_id = 6\nreason = "Forever"\n'
        '[[pick]]\nfor = "game:other"\nslot = "hero"\nasset_type = "hero"\n'
        'asset_id = 5\nreason = "another game"\n'
    )
    monkeypatch.setattr(art, "load_picks", lambda text=None: picks)
    data = _png(b"x")
    _store().put(data, Sniff(), source="steamgriddb", now=NOW)
    got = cli.ArtChoicesReport.model_validate(
        _json("choices", "--faction", "horde", "--slot", "hero", "--flavor", FLAVOR)
    )
    assert got.scope == "faction:horde"
    assert [i.entry.sha256 for i in got.images] == [_sha(data)]
    assert [p.asset_id for p in got.picks] == [9, 6, 7]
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


def test_fill_with_the_real_sources_and_no_key_asks_nothing_outside(
    tables: str, no_network: list[object]
) -> None:
    """M23-06: the real fillers. The art's game tables are not downloaded
    for the capture's version, so the install cannot be read and says why
    (nothing is downloaded for it); with no SteamGridDB key
    kept, SteamGridDB is not available and nothing is asked of it."""
    report = cli.ArtFillReport.model_validate(_json("fill", *_char_args(), "--slot", "crest"))
    assert [o.source for o in report.asked] == ["install", "steamgriddb"]
    assert report.asked[0].state == "not_available"
    assert "is not downloaded for this game version" in (report.asked[0].detail or "")
    assert "(wowlab names fetch downloads it)" in (report.asked[0].detail or "")
    assert (report.asked[1].state, report.asked[1].detail) == ("not_available", artsgdb.NO_KEY)
    assert report.character.slots[0].chosen.source == "gradient"
    out = _run("fill", *_char_args(), "--slot", "logo").stdout
    assert "no SteamGridDB key is kept" in out
    assert no_network == []


def test_fill_asks_each_source_for_what_it_serves_by_level(
    tables: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    install, sgdb = Recording("install"), Recording("steamgriddb")
    monkeypatch.setattr(_cmd_art, "_art_fillers", lambda where=None: [install, sgdb])
    # No picks, so SteamGridDB is asked for the game's own top pictures only
    # (the packaged picks, M23-16, are graded in test_art and test_artsgdb).
    monkeypatch.setattr(art, "load_picks", lambda text=None: art.Picks())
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
    monkeypatch.setattr(_cmd_art, "_art_fillers", lambda where=None: [install, sgdb])
    data = _png(b"pinned")
    _store().put(data, Sniff(), source="steamgriddb", now=NOW)
    _json("pin", _sha(data), "--slot", "hero", "--faction", "horde")
    _json("fill", *_char_args())
    assert "hero" not in {slot for slot, _ in install.asked + sgdb.asked}
    assert [s for s, _ in sgdb.asked] == [s for s in art.SLOTS if s != "hero"]


class Storing:
    """An install filler that decodes (constructed) art for some slots into
    the store, and an install source that finds what it stored."""

    def __init__(self, slots: Sequence[str]) -> None:
        self.slots = set(slots)
        self.found: dict[str, str] = {}
        self.asked: list[str] = []

    @property
    def source(self) -> Any:
        return "install"

    def find(self, slot: Any, facts: art.CharacterFacts) -> str | None:
        return self.found.get(slot)

    def fill(
        self, slot: Any, facts: art.CharacterFacts, wanted: Sequence[art.Candidate]
    ) -> art.FillOutcome:
        self.asked.append(slot)
        if slot not in self.slots:
            return art.FillOutcome(source="install", slot=slot, state="nothing")
        data = _png(f"install-{slot}".encode())
        key = artstore.InstallKey(product="p", version="1.2.3.4", file_id=len(self.found) + 1)
        stored = _store().put_install(key, data, Sniff(), now=NOW)
        self.found[slot] = stored.entry.sha256
        return art.FillOutcome(
            source="install", slot=slot, state="filled", added=[stored.entry.sha256]
        )


def test_fill_asks_steamgriddb_only_for_slots_the_install_could_not_fill(
    tables: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Code review: the install is asked first, and SteamGridDB only for the
    slots it did not fill, so the request budget is not spent on them."""
    install = Storing(["background", "crest", "class_icon"])
    sgdb = Recording("steamgriddb")
    monkeypatch.setattr(_cmd_art, "_art_fillers", lambda where=None: [install, sgdb])
    monkeypatch.setattr(_cmd_art, "_art_install_source", lambda where=None: install)
    report = cli.ArtFillReport.model_validate(_json("fill", *_char_args()))
    assert install.asked == [s for s in art.ART_SLOTS if s in art.INSTALL_SLOTS]
    assert [s for s, _ in sgdb.asked] == ["hero", "logo", "spec_icon"]
    chosen = {s.slot: s.chosen.source for s in report.character.slots}
    assert chosen["crest"] == "install" and chosen["hero"] == "gradient"


def test_fill_asks_for_a_better_candidate_than_a_shared_picture(
    tables: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Code review: a stored picture shared by every character (the game's
    top asset) does not stop a fill from asking for the character's own,
    better-ranked install art."""

    class TopCrest:
        def top(self, slot: Any, facts: art.CharacterFacts) -> art.GameAsset | None:
            return art.GameAsset(asset_type="icon", asset_id=70) if slot == "crest" else None

        def gone(self) -> frozenset[str]:
            return frozenset()

        def choices(self, slot: Any) -> list[art.GameAsset]:
            return []

    _store().put(_png(b"top"), Sniff(), source="steamgriddb", asset_id="icon-70", now=NOW)
    install = Storing(["crest"])
    sgdb = Recording("steamgriddb")
    monkeypatch.setattr(_cmd_art, "_art_fillers", lambda where=None: [install, sgdb])
    monkeypatch.setattr(_cmd_art, "_art_install_source", lambda where=None: install)
    monkeypatch.setattr(_cmd_art, "_art_game_source", lambda: TopCrest())
    before = _json("show", *_char_args())
    crest = next(s for s in before["characters"][0]["slots"] if s["slot"] == "crest")
    assert crest["chosen"]["source"] == "game"
    report = cli.ArtFillReport.model_validate(_json("fill", *_char_args(), "--slot", "crest"))
    assert install.asked == ["crest"] and sgdb.asked == []
    by_slot = {s.slot: s.chosen.source for s in report.character.slots}
    assert by_slot["crest"] == "install"


def test_fill_text_names_the_slots_left_on_the_gradient_and_why(tables: str) -> None:
    out = " ".join(_run("fill", *_char_args(), "--slot", "race_icon").stdout.split())
    assert "Every slot already" not in out
    assert "Still on the gradient, and why:" in out
    assert "race_icon: your game folder: not yet read into wowlab's art folder" in out
    # The reasons are printed once: not again under the character's slots.
    assert out.count("not yet read into wowlab's art folder") == 1
    assert "passed over:" not in out
    # `show` still prints them under each slot.
    assert "passed over:" in _run("show", *_char_args()).stdout


# ─── the macos capture's twin folder (domain review) ─────────────────────────

TWIN_ACCOUNT = "90000001#6"


@pytest.fixture
def macos_install(home: Path, monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> Path:
    """The `macos/` capture: `1/Labchard-Labrealmg` holds a WowLab.lua, and
    its retail-style twin `Labrealmb Partb Partc Partd/Labchard` none."""
    import shutil

    from wowlab_core import install

    root = home / "Games" / "World of Warcraft"
    root.mkdir(parents=True)
    shutil.copy2(FIXTURES / "macos" / ".build.info", root / ".build.info")
    shutil.copytree(FIXTURES / "macos" / "forever", root / FLAVOR)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    return root


FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_a_character_pin_names_the_folder_show_resolves(macos_install: Path) -> None:
    data = _png(b"twin")
    _store().put(data, Sniff(), source="steamgriddb", now=NOW)
    base = ["--account", TWIN_ACCOUNT, "--flavor", FLAVOR]
    # The name alone matches the retail-style twin, which has no record:
    # refused with the folders that have one, as `show` refuses it.
    pinned = _run("pin", _sha(data), "--slot", "crest", "--character", "Labchard", *base, code=1)
    shown = _run("show", "--character", "Labchard", *base, code=1)
    assert "1/Labchard-Labrealmg" in pinned.output
    assert pinned.output.split("wowlab: ", 1)[-1] == shown.output.split("wowlab: ", 1)[-1]
    assert _store().art().pins == []
    # The record's folder: the pin is the one `show` applies.
    got = _json("pin", _sha(data), "--slot", "crest", "--character", "Labchard-Labrealmg", *base)
    assert got["scope"] == "character:1/Labchard-Labrealmg"
    report = _json("show", "--character", "Labchard-Labrealmg", *base)
    crest = next(s for s in report["characters"][0]["slots"] if s["slot"] == "crest")
    assert crest["chosen"]["source"] == "pin"
    assert crest["chosen"]["key"] == got["scope"]


# ─── show --all text (owner, 2026-11-30: one line per character) ─────────────

# The --account and --flavor `show --all` was given, carried into each hint.
GIVEN = f" --account {shlex.quote(ACCOUNT)} --flavor {shlex.quote(FLAVOR)}"
NO_HINT = _cmd_art._FillHint({}, account=False, flavor=None)


def test_show_all_text_is_one_line_per_character(tables: str) -> None:
    out = _run("show", "--all", "--account", ACCOUNT, "--flavor", FLAVOR).stdout
    assert out.splitlines() == [
        f"{MAGE} (Horde): 0 of 7 pictures; 7 on the gradient "
        f"(`wowlab art fill --character Dangling-Participle{GIVEN}` tries to fill them)",
        f"{WARLOCK} (Horde): 0 of 7 pictures; 7 on the gradient "
        f"(`wowlab art fill --character Sangraal-Sett{GIVEN}` tries to fill them)",
    ]
    # The per-slot detail stays with one character.
    assert "passed over:" not in out
    assert "passed over:" in _run("show", *_char_args()).stdout
    assert "passed over:" in _run("show", "--account", ACCOUNT, "--flavor", FLAVOR).stdout


def test_show_all_says_plainly_when_every_slot_shows_a_picture_constructed(
    tables: str, capsys: pytest.CaptureFixture[str]
) -> None:
    # A faction pin fills every slot but the race icon, which comes only
    # from the game folder: the slots are given a picture here instead.
    (row,) = _json("show", *_char_args())["characters"]
    one = cli.ArtCharacter.model_validate(row)
    picture = art.Candidate(source="pin", state="ready", url="/api/art/x.png")
    full = one.model_copy(
        update={"slots": [s.model_copy(update={"chosen": picture}) for s in one.slots]}
    )
    _cmd_art._say_art_line(full, NO_HINT)
    assert capsys.readouterr().out == f"{MAGE} (Horde): every slot shows a picture (7 of 7).\n"
    # Six pinned: the race icon is on its gradient, which the fill may get.
    data = _png(b"horde-everything")
    _store().put(data, Sniff(), source="steamgriddb", now=NOW)
    for slot in art.ART_SLOTS:
        if slot != "race_icon":
            _json("pin", _sha(data), "--slot", slot, "--faction", "horde")
    out = _run("show", "--all", "--account", ACCOUNT, "--flavor", FLAVOR).stdout
    assert out.splitlines()[0] == (
        f"{MAGE} (Horde): 6 of 7 pictures; 1 on the gradient "
        f"(`wowlab art fill --character Dangling-Participle{GIVEN}` tries to fill them)"
    )


def test_show_all_without_the_race_table_says_why_once(install70450: Path, data_dir: Path) -> None:
    lines = _run("show", "--all", "--account", ACCOUNT, "--flavor", FLAVOR).stdout.splitlines()
    assert lines[0].startswith(f"{MAGE} (side unknown): 0 of 7 pictures")
    assert lines[1].startswith(f"{WARLOCK} (side unknown): 0 of 7 pictures")
    flat = " ".join(lines[2:])
    assert flat.startswith("Side unknown, so that art is neutral:")
    assert flat.count("Side unknown") == 1


def test_show_all_names_the_realm_account_and_flavor_only_when_needed_constructed(
    tables: str,
) -> None:
    (row,) = _json("show", *_char_args())["characters"]
    one = cli.ArtCharacter.model_validate(row)
    alone = _cmd_art._FillHint({ACCOUNT: ["Dangling-Participle", "Else"]}, False, None)
    assert _cmd_art._art_fill_command(one, alone) == (
        "wowlab art fill --character Dangling-Participle"
    )
    # A folder of the same name on another realm, with or without a record.
    shared = alone._replace(folders={ACCOUNT: ["Dangling-Participle", "Dangling-Participle"]})
    assert _cmd_art._art_fill_command(one, shared) == f"wowlab art fill --character {MAGE}"
    both = alone._replace(account=True, flavor="_some flavor_")
    assert _cmd_art._art_fill_command(one, both) == (
        "wowlab art fill --character Dangling-Participle "
        f"--account {shlex.quote(ACCOUNT)} --flavor '_some flavor_'"
    )


def test_show_all_says_a_record_it_could_not_read_constructed(
    tables: str, capsys: pytest.CaptureFixture[str]
) -> None:
    (row,) = _json("show", *_char_args())["characters"]
    broken = cli.ArtCharacter.model_validate(row).model_copy(update={"error": "bad record"})
    _cmd_art._say_art_line(broken, NO_HINT)
    assert capsys.readouterr().out == f"{MAGE} (Horde): not read: bad record\n"


# ─── icons (M25-08) ──────────────────────────────────────────────────────────


def test_icons_names_every_class_and_says_why_none_was_read(
    tables: str, install70450: Path, data_dir: Path
) -> None:
    """The capture has no game store: every class (from the recorded class
    table) and race is listed, none with a picture, each saying why; nothing
    in the install changes and only wowlab's own folder is used."""
    before = sorted(p.relative_to(install70450) for p in install70450.rglob("*"))
    report = _json("icons", "--flavor", FLAVOR)
    assert report["reason"] is None and report["flavor_folder"] == FLAVOR
    names = [c["name"] for c in report["classes"]]
    assert "Mage" in names and "Warlock" in names and len(names) == len(set(names))
    assert all(c["image"] is None and c["reason"] for c in report["classes"])
    assert "game folder" in report["classes"][0]["reason"]
    assert all(r["sex"] in ("male", "female") and r["image"] is None for r in report["races"])
    assert sorted(p.relative_to(install70450) for p in install70450.rglob("*")) == before
    out = _run("icons", "--flavor", FLAVOR).stdout
    assert out.startswith("0 of ") and "Mage: " in out


def test_icons_at_level_off_reads_nothing(tables: str, monkeypatch: pytest.MonkeyPatch) -> None:
    _json("level", "off")
    monkeypatch.setattr(_cmd_art, "_art_reader", lambda *a: pytest.fail("read at level off"))
    report = _json("icons", "--flavor", FLAVOR)
    assert report["level"] == "off" and report["classes"] == [] and report["races"] == []
    assert report["reason"] == "art is off (wowlab art level install or full turns it on)"
    assert _run("icons", "--flavor", FLAVOR).stdout.startswith("No icons: art is off")


def test_icons_reads_the_install_into_the_store_once_constructed(
    tables: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A constructed game store (test_artinstall's) through the command:
    each picture is stored once and the report names it by hash and kind."""
    import test_artinstall as constructed

    files = constructed.FakeFiles({100: constructed.DXT1, 500: constructed.ATLAS})

    def reader(where: Any, store: artstore.ArtStore) -> Any:
        made = constructed._reader(tmp_path, files, tables=constructed._named_tables())
        made.store = store
        return made

    monkeypatch.setattr(_cmd_art, "_art_reader", reader)
    report = _json("icons", "--flavor", FLAVOR)
    warrior = report["classes"][0]
    assert (warrior["key"], warrior["name"]) == ("WARRIOR", "Warrior")
    image = warrior["image"]
    assert image["kind"] == "png" and len(image["sha256"]) == 64
    assert _store().read_image(image["sha256"]) is not None
    reads = len(files.reads)
    again = _json("icons", "--flavor", FLAVOR)
    assert again["classes"][0]["image"] == image and len(files.reads) == reads
    human = [(r["sex"], bool(r["image"])) for r in again["races"] if r["name"] == "Human"]
    assert human == [("male", True), ("female", True)]
