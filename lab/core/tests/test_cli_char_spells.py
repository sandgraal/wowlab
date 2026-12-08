"""`wowlab char spells` (M25-31): one character's recorded spellbook.

The install is the `macos-71139` capture (build 1.60.1.71139) copied into
`tmp_path` with its flavor folder named as its provenance row says
(`_forever_`): Sandgraal-Rizzen's real schema-5 record, whose spellbook
holds 64 items on 4 tabs (one a flyout, Summon Demon) and whose action bars
and bindings place keys on some of them, two through a macro that shows the
spell. The icon test is a `cross-capture` combination, said in its id: the
same record in the `macos-71037` capture's character folder, with the
wago.tools recordings of `SpellMisc` and `ManifestInterfaceData` at
1.60.1.71037 (`fixtures/wago/`, each with a provenance row) in the
redirected game-data cache, as a download puts them there; five of the
record's spells are in that subset. The schema-1 case is the `macos`
capture's own record.

Inputs labelled `constructed` are boundary cases (L8): a record whose
spellbook section was replaced by an absent marker. Nothing here reads or
writes a real install: `WOWLAB_WOW_ROOT` points at the copy, the user data
and user config directories are redirected into `tmp_path`, and nothing
reaches the network.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import platformdirs
import pytest
from _player_copy import unmarked
from typer.testing import CliRunner

from wowlab_core import cli, gamedata, install, pictures

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CAPTURE = FIXTURES / "macos-71139"
ICON_CAPTURE = FIXTURES / "macos-71037"
WAGO = FIXTURES / "wago"
ICON_BUILD = "1.60.1.71037"
FLAVOR = "_forever_"  # the provenance row's flavor folder; tests may name it (L6)
CHARACTER = "1/Sandgraal-Rizzen"
RECORD = "WTF/Account/LABACCOUNTA/1/Sandgraal-Rizzen/SavedVariables/WowLab.lua"
ICONS = "https://wow.zamimg.com/images/wow/icons/medium/"

runner = CliRunner()


@pytest.fixture(autouse=True)
def user_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "userdata" / "wowlab"
    config = tmp_path / "userconfig" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: data)
    monkeypatch.setattr(platformdirs, "user_config_path", lambda *a, **k: config)
    return data


def _install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capture: Path) -> Path:
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(capture / ".build.info", root / ".build.info")
    shutil.copytree(capture / "forever", root / FLAVOR)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.chdir(tmp_path)
    return root


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return _install(tmp_path, monkeypatch, CAPTURE)


def ok(*args: str) -> Any:
    result = runner.invoke(cli.app, list(args), terminal_width=10_000)
    assert result.exit_code == 0, (result.stdout, result.stderr, result.exception)
    return result


def report(*args: str) -> cli.CharSpellsReport:
    return cli.CharSpellsReport.model_validate_json(ok("char", "spells", *args, "--json").stdout)


def _by_name(rep: cli.CharSpellsReport, name: str, subtext: str | None = None) -> cli.CharSpell:
    found = [s for s in rep.spells if s.name == name and (subtext is None or s.subtext == subtext)]
    assert len(found) == 1, (name, subtext, found)
    return found[0]


def _state(path: Path) -> dict[str, tuple[bytes | None, int]]:
    out: dict[str, tuple[bytes | None, int]] = {}
    for p in sorted(path.rglob("*")):
        st = p.lstat()
        out[p.relative_to(path).as_posix()] = (
            p.read_bytes() if p.is_file() else None,
            st.st_mtime_ns,
        )
    return out


# ─── the real record ─────────────────────────────────────────────────────────


def test_every_spellbook_item_is_listed_in_the_clients_order(root: Path) -> None:
    rep = report()
    assert rep.character == CHARACTER and rep.chosen_by == "latest"
    assert rep.record_file == RECORD and rep.record_schema == 5 and rep.record_error is None
    assert rep.version == "1.60.1.71139"
    assert rep.absent is None and rep.incomplete is None
    assert [s.slot for s in rep.spells] == list(range(1, 65))
    assert [(t.index, t.offset, t.count) for t in rep.skill_lines] == [
        (1, 0, 9),
        (2, 9, 20),
        (3, 29, 24),
        (4, 53, 11),
    ]
    assert [sum(1 for s in rep.spells if s.skill_line == t) for t in (1, 2, 3, 4)] == [
        9,
        20,
        24,
        11,
    ]
    bolt = _by_name(rep, "Shadow Bolt", "Rank 4")
    assert (bolt.spell_id, bolt.type, bolt.passive, bolt.off_spec) == (1088, "Spell", False, False)
    dodge = _by_name(rep, "Dodge")
    assert (dodge.subtext, dodge.passive) == ("Passive", True)


def test_each_spell_links_its_wowhead_page_through_the_builder(root: Path) -> None:
    rep = report()
    bolt = _by_name(rep, "Shadow Bolt", "Rank 1")
    assert isinstance(bolt.link, cli.Link)
    # The address the shipped example records for spell 686 (`link_sites.toml`).
    assert bolt.link.url == "https://www.wowhead.com/forever/spell=686"
    assert (bolt.link.link, bolt.link.site) == ("wowhead_spell", "wowhead")
    linked = [s for s in rep.spells if isinstance(s.link, cli.Link)]
    assert len(linked) == 63
    assert all(s.link.url.endswith(f"/spell={s.spell_id}") for s in linked)  # type: ignore[union-attr]


def test_a_flyout_has_no_spell_page_and_says_why(root: Path) -> None:
    rep = report()
    flyout = _by_name(rep, "Summon Demon")
    assert flyout.type == "Flyout" and flyout.spell_id is None
    assert isinstance(flyout.link, cli.NoLink)
    assert flyout.link.why == "a flyout holds several spells, so it has no one spell page"
    assert flyout.keys == [] and flyout.action_slots == []


def test_keys_reach_spells_as_char_binds_places_them(root: Path) -> None:
    rep = report()
    binds = cli.CharBindsReport.model_validate_json(ok("char", "binds", "--json").stdout)
    bolt = _by_name(rep, "Shadow Bolt", "Rank 4")
    assert bolt.action_slots == [5]
    assert [(k.key, k.slot, k.through_macro) for k in bolt.keys] == [("5", 5, False)]
    # Slot 2 is a macro that shows Bane of Agony (rank 3, id 6217).
    bane = _by_name(rep, "Bane of Agony", "Rank 3")
    assert [(k.key, k.slot, k.through_macro) for k in bane.keys] == [("2", 2, True)]
    # Every key named is a key char binds puts on that slot.
    placed = {(r.key, r.slot) for r in binds.keys}
    for s in rep.spells:
        for k in s.keys:
            assert (k.key, k.slot) in placed, (s.name, k)
    # A lower rank of a keyed spell says another rank has the key.
    low = _by_name(rep, "Shadow Bolt", "Rank 1")
    assert low.keys == [] and low.rank_has_key is True
    assert _by_name(rep, "Immolate", "Rank 4").rank_has_key is False


def test_no_key_lists_each_unbound_learned_spell_once(root: Path) -> None:
    rep = report()
    assert rep.keys_absent is None
    by_slot = {s.slot: s for s in rep.spells}
    names = [by_slot[n].name for n in rep.no_key]
    assert names == [
        "Attack",
        "Shoot",
        "Banish",
        "Create Firestone",
        "Create Healthstone",
        "Create Soulstone",
        "Demon Armor",
        "Demon Skin",
        "Detect Invisibility",
        "Eye of Kilrogg",
        "Ritual of Summoning",
        "Sense Demons",
        "Summon Imp",
        "Summon Incubus",
        "Summon Succubus",
        "Summon Voidwalker",
        "Unending Breath",
        "Amplify Curse",
        "Corruption",
        "Drain Mana",
        "Immolate",
        "Searing Pain",
    ]
    # The last rank listed stands for the spell.
    assert by_slot[rep.no_key[names.index("Immolate")]].subtext == "Rank 4"
    # Passive spells, the flyout and any spell with a keyed rank are left out.
    for n in rep.no_key:
        s = by_slot[n]
        assert s.type == "Spell" and s.passive is False and not s.rank_has_key


def test_without_the_icon_tables_there_are_no_icons_and_nothing_is_fetched(
    root: Path, user_dirs: Path
) -> None:
    rep = report()
    assert all(s.icon is None for s in rep.spells)
    assert rep.icons_absent == (
        "the spell icon tables are not downloaded for this game version; run wowlab db2 fetch "
        '<table> --build 1.60.1.71139 for each of "SpellMisc" and "ManifestInterfaceData"'
    )
    assert not (user_dirs / "gamedata").exists()


def test_icons_come_from_the_cached_tables_cross_capture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _install(tmp_path, monkeypatch, ICON_CAPTURE)
    target = root / FLAVOR / RECORD
    shutil.copy2(CAPTURE / "forever" / RECORD, target)
    folder = gamedata.default_cache_dir() / "tables" / ICON_BUILD
    folder.mkdir(parents=True)
    for table in pictures.SPELL_ICON_TABLES:
        shutil.copyfile(WAGO / f"{table}.{ICON_BUILD}.subset.csv", folder / f"{table}.csv")
    rep = report("--character", CHARACTER)
    assert rep.version == ICON_BUILD and rep.icons_absent is None
    with_icons = {s.spell_id for s in rep.spells if s.icon is not None}
    assert with_icons == {172, 348, 695, 706, 980}
    assert _by_name(rep, "Immolate", "Rank 1").icon == ICONS + "spell_fire_immolation.jpg"
    assert all(s.icon is None or s.icon.startswith(ICONS) for s in rep.spells)


# ─── the text ────────────────────────────────────────────────────────────────


def test_the_text_lists_each_tab_and_the_spells_with_no_key(root: Path) -> None:
    out = ok("char", "spells").stdout
    lines = out.splitlines()
    assert lines[0] == (
        f"Character: {CHARACTER} in account LABACCOUNTA (written last; choose another with "
        "--character)"
    )
    assert "Spellbook: 64 items on 4 tabs" in lines
    assert "  Shadow Bolt, Rank 4 (1088): keys: 5" in lines
    assert "  Shadow Bolt, Rank 1 (686): no key; another rank has one" in lines
    assert "  Bane of Agony, Rank 3 (6217): keys: 2 (a macro)" in lines
    assert "  Dodge, Passive (81): passive" in lines
    assert "  Summon Demon: a flyout" in lines
    assert "  Banish, Rank 1 (710): on action slot 68, no key" in lines
    no_key = [line for line in lines if line.startswith("Spells with no key: ")]
    assert no_key and no_key[0].endswith("Corruption, Drain Mana, Immolate, Searing Pain")
    assert lines[-1] == "4 notes: --notes shows them"
    assert unmarked(out) == out


def test_the_notes_say_what_a_key_is_and_when_the_record_was_saved(root: Path) -> None:
    out = ok("char", "spells", "--notes").stdout
    assert "Notes:" in out and "--notes shows" not in out
    assert "a key bound straight to a spell, or an action-bar addon's button, is not seen" in out
    assert "nothing is fetched to find them" in out
    assert unmarked(out) == out


# ─── no spellbook ────────────────────────────────────────────────────────────


def test_a_schema_1_record_has_no_spellbook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _install(tmp_path, monkeypatch, FIXTURES / "macos")
    rep = report("--account", "90000001#6", "--character", "1/Labchard-Labrealmg")
    assert rep.record_schema == 1 and rep.spells == [] and rep.no_key == []
    assert rep.absent == (
        "this record (schema 1) has no spellbook; the wowlab addon records one from schema 3 on"
    )
    text = ok("char", "spells", "--account", "90000001#6", "--character", "1/Labchard-Labrealmg")
    assert "Spellbook: none (this record (schema 1) has no spellbook;" in text.stdout
    assert root.exists()


def test_an_absent_spellbook_section_says_why_constructed(root: Path) -> None:
    path = root / FLAVOR / RECORD
    text = path.read_bytes()
    start = text.index(b'["spellbook"] = {')
    # The section's end: the first line after it that closes it at its depth.
    depth = 0
    end = start
    for at in range(start, len(text)):
        if text[at : at + 1] == b"{":
            depth += 1
        elif text[at : at + 1] == b"}":
            depth -= 1
            if depth == 0:
                end = at + 1
                break
    absent = b'["spellbook"] = {\n["absent"] = "constructed: in combat",\n}'
    path.write_bytes(text[:start] + absent + text[end:])
    rep = report()
    assert rep.spells == [] and rep.skill_lines == [] and rep.no_key == []
    assert rep.absent == "the spellbook section is absent: constructed: in combat"


# ─── reads only ──────────────────────────────────────────────────────────────


def test_char_spells_writes_nothing(root: Path, user_dirs: Path) -> None:
    before = _state(root)
    report()
    ok("char", "spells", "--notes")
    assert _state(root) == before
    assert not user_dirs.exists()
