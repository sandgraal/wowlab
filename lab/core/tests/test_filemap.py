"""The file map: one data source for `docs/LAB_FILE_MAP.md` and `classify()`.

Sync direction: `lab/core/src/wowlab_core/filemap.toml` is the source; the
doc's tables are rendered from it (`scripts/gen_file_map.py --write`).
`test_doc_tables_are_rendered_from_the_data` fails when either side is edited
alone. The rest pins the matcher on its own vocabulary; paths here are
constructed strings (no filesystem), labelled `constructed`.
"""

from __future__ import annotations

import pkgutil
import re
from pathlib import Path

import pytest

import wowlab_core
from wowlab_core import filemap
from wowlab_core.filemap import FileMap, load, parse, render_doc, render_section

REPO = Path(__file__).resolve().parents[3]
DOC = REPO / "docs" / "LAB_FILE_MAP.md"
DATA = REPO / "lab" / "core" / "src" / "wowlab_core" / filemap.DATA_FILE


def test_doc_tables_are_rendered_from_the_data() -> None:
    doc = DOC.read_text(encoding="utf-8")
    assert render_doc(doc) == doc, (
        "docs/LAB_FILE_MAP.md and filemap.toml have drifted; edit the TOML and run "
        "`uv run python scripts/gen_file_map.py --write`"
    )


def test_every_doc_table_row_is_a_data_row() -> None:
    """Belt and braces: each row between the markers is exactly one entry,
    in data order, and no other table in the doc looks like a file-map row."""
    doc = DOC.read_text(encoding="utf-8")
    fm = load()
    for section in fm.sections:
        block = doc.split(f"<!-- filemap:begin {section.id} -->\n", 1)[1]
        block = block.split(f"<!-- filemap:end {section.id} -->", 1)[0]
        rows = block.splitlines()[2:]
        expected = [e for e in fm.entries if e.section == section.id]
        assert [r.split(" | ", 1)[0].removeprefix("| ") for r in rows] == [
            e.doc_path for e in expected
        ]
    headed = [line for line in doc.splitlines() if line.startswith("| Path | What |")]
    assert len(headed) == len(fm.sections), "a file-map table outside the markers"


def test_drift_is_detected_constructed() -> None:
    doc = DOC.read_text(encoding="utf-8")
    edited = doc.replace("| Your key bindings for this account |", "| Account keybinds |")
    assert edited != doc
    assert render_doc(edited) == doc, "a hand edit inside the markers is overwritten"
    first = load().entries[0]
    renamed = first.model_copy(update={"what": first.what + " (edited)"})
    fm = FileMap(sections=load().sections, entries=(renamed, *load().entries[1:]))
    assert render_doc(doc, fm) != doc, "a data edit is not in the doc"


def test_missing_or_extra_markers_are_refused_constructed() -> None:
    doc = DOC.read_text(encoding="utf-8")
    without = re.sub(r"<!-- filemap:(begin|end) root -->\n?", "", doc)
    with pytest.raises(ValueError, match="'root' has 0 marked blocks"):
        render_doc(without)
    extra = doc + "\n<!-- filemap:begin nosuch -->\n<!-- filemap:end nosuch -->\n"
    with pytest.raises(ValueError, match="names no section"):
        render_doc(extra)


def test_generator_script_check_passes() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("gen_file_map", REPO / "scripts/gen_file_map.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["--check"]) == 0


def test_packaged_data_is_the_repository_file() -> None:
    assert load() == parse(DATA.read_text(encoding="utf-8"))


def test_render_section_shape() -> None:
    table = render_section("root").splitlines()
    assert table[0] == "| Path | What | Notes | Written by / when | Edit | Tier | Module |"
    assert table[1] == "|---|---|---|---|---|---|---|"
    assert table[2].startswith("| `.build.info` |")


def test_patterns_name_no_flavor_product_interface_or_build() -> None:
    """L6: nothing classify() uses names a flavor. Display text may (the
    doc's executable row lists example names); patterns may not."""
    forbidden = re.compile(r"_[a-z]+_|wow_|wowt|\b\d{5,6}\b|retail|classic|beta|ptr", re.I)
    for e in load().entries:
        for pattern in (*e.match, *e.exclude):
            assert not forbidden.search(pattern), f"{e.id}: {pattern!r}"


@pytest.mark.parametrize(
    "text",
    [
        '[[section]]\nid = "a"\ntitle = "A"\n',
        '[[section]]\nid = "a"\ntitle = "A"\n'
        + (
            '[[entry]]\nid = "x"\nsection = "b"\n'
            'base = "root"\ndoc_path = "p"\nwhat = "w"\nnotes = "n"\nwritten_by = "c"\nedit = "no"\n'
            'tier = "A"\nmodule = "none"\nmatch = ["x"]\n'
        ),
        '[[section]]\nid = "a"\ntitle = "A"\n'
        + (
            '[[entry]]\nid = "x"\nsection = "a"\n'
            'base = "root"\ndoc_path = "p | q"\nwhat = "w"\nnotes = "n"\nwritten_by = "c"\nedit = "no"\n'
            'tier = "A"\nmodule = "none"\nmatch = ["x"]\n'
        ),
        '[[section]]\nid = "a"\ntitle = "A"\n'
        + (
            '[[entry]]\nid = "x"\nsection = "a"\n'
            'base = "root"\ndoc_path = "p"\nwhat = "w"\nnotes = "n"\nwritten_by = "c"\nedit = "no"\n'
            'tier = "A"\nmodule = "none"\nmatch = ["../x"]\n'
        ),
    ],
    ids=[
        "constructed-empty-section",
        "constructed-unknown-section",
        "constructed-pipe-in-cell",
        "constructed-dotdot-pattern",
    ],
)
def test_incoherent_data_is_refused_constructed(text: str) -> None:
    with pytest.raises(ValueError):
        parse(text)


def _id(parts: str, base: str = "flavor", kind: str = "file") -> str | None:
    found = load().classify(tuple(parts.split("/")) if parts else (), base, kind)  # type: ignore[arg-type]
    return found.id if found else None


@pytest.mark.parametrize(
    ("path", "kind", "expected"),
    [
        ("", "dir", "flavor-folder"),
        ("WTF/Account/ACC/1/", "dir", "numeric-folder"),
        ("WTF/Account/ACC/Area 52/", "dir", "realm-folder"),
        ("WTF/Account/ACC/1/First-Second/", "dir", "second-name-character-folder"),
        ("WTF/Account/ACC/Area 52/First/", "dir", "character-folder"),
        ("WTF/Account/ACC/SavedVariables/", "dir", "savedvariables-folder"),
        ("WTF/Account/ACC/Area 52/First/SavedVariables/", "dir", "savedvariables-folder"),
        ("WTF/Account/ACC/SavedVariables/Foo.lua", "file", "account-savedvariables"),
        ("WTF/Account/ACC/SavedVariables/Foo.lua.bak", "file", "savedvariables-backup"),
        ("WTF/Account/ACC/SavedVariables.lua", "file", "account-blizzard-savedvariables"),
        ("WTF/Account/ACC/SavedVariables.lua.bak", "file", "savedvariables-backup"),
        ("WTF/Account/ACC/1/F-S/SavedVariables/Foo.lua", "file", "character-savedvariables"),
        ("WTF/Account/ACC/R/F/SavedVariables/Foo.lua.bak", "file", "savedvariables-backup"),
        ("WTF/Account/ACC/R/F/AddOns.txt", "file", "character-addons-txt"),
        ("wtf/account/acc/r/f/addons.TXT", "file", "character-addons-txt"),
        ("Interface/AddOns/Foo/", "dir", "addon"),
        ("Interface/AddOns/Foo/Libs/x.lua", "file", "addon"),
        ("Interface/AddOns/Blizzard_Foo/", "dir", "blizzard-addon-export"),
        ("Interface/AddOns/Blizzard_Foo/Foo.lua", "file", "blizzard-addon-export"),
        ("Interface/AddOns/", "dir", "addons-folder"),
        ("Interface/", "dir", "interface-folder"),
        ("Interface/Icons/Foo.blp", "file", "interface-override"),
        ("Interface/Foo.blp", "file", "interface-override"),
        ("Interface/Icons/", "dir", "interface-override"),
        ("Fonts/FRIZQT__.TTF", "file", "fonts"),
        ("Cache/WDB/enUS/creaturecache.wdb", "file", "wdb-cache"),
        ("Logs/WoWCombatLog-092226_120000.txt", "file", "combat-log"),
        ("Logs/Client.log", "file", "diagnostic-logs"),
        ("Screenshots/WoWScrnShot_092226_120000.jpg", "file", "screenshots"),
        ("Some.exe", "file", "client-executable"),
        ("Some Client.app/", "dir", "client-executable"),
        ("Interface/AddOns/Foo/.DS_Store", "file", "os-metadata"),
        ("Interface/AddOns/Foo/._Foo.toc", "file", "os-metadata"),
        ("Fonts/desktop.ini", "file", "os-metadata"),
        ("WTF/Account/ACC/Realm/SavedVariables/", "dir", None),
        ("WTF/Account/ACC/unknown-new-file.txt", "file", None),
        ("WTF/Account/ACC/Config.wtf", "file", None),
        ("Interface/AddOns", "file", None),
        ("WTF/Account/ACC/SavedVariables/sub/", "dir", None),
    ],
    ids=lambda v: f"constructed-{v}" if isinstance(v, str) and "/" in v else None,
)
def test_matcher_on_constructed_paths(path: str, kind: str, expected: str | None) -> None:
    assert _id(path.rstrip("/"), "flavor", kind) == expected


@pytest.mark.parametrize(
    ("path", "kind", "expected"),
    [
        (".build.info", "file", "build-info"),
        ("Data/data/data.000", "file", "casc-data"),
        ("Data/indices/", "dir", "casc-data"),
        (".DS_Store", "file", "os-metadata"),
        ("WTF/Config.wtf", "file", None),
        ("Data/other", "file", "data-other"),
        ("Data/", "dir", "data-other"),
    ],
    ids=lambda v: f"constructed-root-{v}" if isinstance(v, str) and "." in v else None,
)
def test_root_rows_on_constructed_paths(path: str, kind: str, expected: str | None) -> None:
    assert _id(path.rstrip("/"), "root", kind) == expected


def test_unknown_kind_matches_either_constructed() -> None:
    assert _id("WTF/Account/ACC/1", "flavor", "any") == "numeric-folder"
    assert _id("WTF/Account/ACC/config-cache.wtf", "flavor", "any") == "account-config-cache"


def test_entries_expose_the_edit_column() -> None:
    fm = load()
    assert fm.entry("config-wtf").gated
    assert fm.entry("tts-cache").gated, "gate (server may replace) is still gated"
    assert not fm.entry("savedvariables-backup").gated
    assert not fm.entry("account-folder").gated
    with pytest.raises(KeyError):
        fm.entry("no-such-entry")


@pytest.mark.parametrize(
    "entry_id",
    [
        "client-savedvariables",
        "account-blizzard-savedvariables",
        "account-savedvariables",
        "character-savedvariables",
    ],
)
def test_a_savedvariables_row_names_the_curseforge_sync(entry_id: str) -> None:
    """M22-26: the CurseForge app's addon sync (its SavedVariables backup, on
    in M22-25's capture) is a possible writer of every SavedVariables file
    wowlab can edit.
    The row says so to a player, in *Written by* and the Edit cell, is still
    gated, and its notes keep what it writes and when unconfirmed."""
    entry = load().entry(entry_id)
    assert entry.gated
    assert entry.edit == "gate (CurseForge sync may restore)"
    assert entry.written_by.endswith(
        "; the CurseForge app may also write it, if its addon sync backs up SavedVariables"
    )
    assert "CurseForge" in entry.notes and "**[verify]**" in entry.notes
    row = next(
        line
        for line in render_section("flavor").splitlines()
        if line.startswith(f"| {entry.doc_path} |")
    )
    assert "CurseForge sync may restore" in row


# ─── player text and spec notes (M16-17) ─────────────────────────────────────

# The spec's documents: every top-level doc but INSTALL.md, which is written
# for players. A player's text names none of them.
_SPEC_DOCS = sorted(p.stem for p in (REPO / "docs").glob("*.md") if p.stem != "INSTALL")
# wowlab's modules and packages, which a player's text never names in
# backticks.
_MODULES = frozenset(
    m.name for m in pkgutil.iter_modules(wowlab_core.__path__) if not m.name.startswith("_")
)
# What a player must not read in a row's `what` or `written_by`
# (`.claude/rules/player-copy.md`): ticket, decision ("ADR-0021", "ADR
# 0021") and invariant ids, a pointer into the docs, a module in backticks,
# a pointer to the doc's own table ("the rows above"), and the Battle.net
# app's old name in any letter case ("Agent", "the agent").
_NOT_FOR_PLAYERS = re.compile(
    r"M1\d-\d+|\bADR[- ]?\d+|\bL[1-8]\b|docs/|§|\.md\b"
    r"|\b(?:" + "|".join(re.escape(d) for d in _SPEC_DOCS) + r")\b"
    r"|`(?:" + "|".join(re.escape(m) for m in sorted(_MODULES)) + r")`"
    r"|\brows? (?:above|below)\b|(?i:\bagent\b)",
)


@pytest.mark.parametrize("entry", load().entries, ids=lambda e: e.id)
def test_what_and_written_by_are_a_players_text(entry: filemap.FileMapEntry) -> None:
    """Each row's player text names no ticket, decision, invariant, doc or
    module, never says "Agent", and carries at most one `[verify]`, so a
    report of one row shows "(not yet confirmed)" at most once."""
    for field in ("what", "written_by"):
        text = getattr(entry, field)
        assert not _NOT_FOR_PLAYERS.search(text), (entry.id, field, text)
        assert not _MODULES & set(re.findall(r"`([a-z0-9_]+)`", text)), (entry.id, field, text)
    assert "[verify" not in entry.written_by, entry.id
    assert entry.what.count("[verify") <= 1, entry.id


def test_every_row_has_spec_notes() -> None:
    """`notes` is required: a row says "—" when it has nothing to add."""
    entries = load().entries
    assert all(e.notes.strip() for e in entries)
    assert DATA.read_text(encoding="utf-8").count("\nnotes = ") == len(entries)


def test_a_row_without_notes_is_refused_constructed() -> None:
    text = (
        '[[section]]\nid = "a"\ntitle = "A"\n'
        '[[entry]]\nid = "x"\nsection = "a"\nbase = "root"\ndoc_path = "p"\nwhat = "w"\n'
        'written_by = "c"\nedit = "no"\ntier = "A"\nmodule = "none"\nmatch = ["x"]\n'
    )
    with pytest.raises(ValueError, match="notes"):
        parse(text)


def test_notes_are_rendered_beside_what() -> None:
    """The doc carries the spec's notes in their own column, after What."""
    row = render_section("root").splitlines()[2]
    e = load().entry("build-info")
    assert row.startswith(f"| {e.doc_path} | {e.what} | {e.notes} | {e.written_by} |")
