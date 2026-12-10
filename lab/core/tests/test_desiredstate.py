"""The desired-state file (M25-37): `desiredstate.capture`, its TOML writer,
`from_toml`, `drift` and `write`.

Round trips run on every real WTF fixture of the four kinds the file holds
(`Config.wtf`, `bindings-cache.wtf`, `macros-cache.txt`, `AddOns.txt`): the
state captured from the file, written as TOML and read back with the standard
library's `tomllib`, is the same document, and planning it against the same
file finds nothing (L4: the file keeps every setting it read, exactly). The
writer's escapes, the refusals of a damaged file and a value that is not
UTF-8 are graded on inputs labelled `constructed` (L8: boundary and hostile
cases). Nothing here reads or writes an install: the user data directory is
redirected into `tmp_path`.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import platformdirs
import pytest

from wowlab_core import desiredstate, wtfconfig
from wowlab_core.lookstore import LookLocationError

FIXTURES = Path(__file__).resolve().parent / "fixtures"
RLO = chr(0x202E)  # right-to-left override
LS = chr(0x2028)  # line separator


def _real(name: str) -> list[Path]:
    return sorted(p for p in FIXTURES.rglob(name) if p.is_file())


CONFIGS = _real("Config.wtf")
BINDINGS = _real("bindings-cache.wtf")
MACROS = _real("macros-cache.txt")
ADDONS = _real("AddOns.txt")


def _id(path: Path) -> str:
    return str(path.relative_to(FIXTURES))


def _state(**files: object) -> desiredstate.Capture:
    base: dict[str, object] = {
        "config": None,
        "account_bindings": None,
        "character_bindings": None,
        "addons": None,
        "account_macros": None,
        "character_macros": None,
    }
    base.update(files)
    return desiredstate.capture(
        flavor="_forever_",
        account="LABACCOUNTA",
        character="1/Sandgraal-Rizzen",
        **base,  # type: ignore[arg-type]
    )


@pytest.fixture(autouse=True)
def user_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    redirected = tmp_path / "userdata"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: redirected / "wowlab")
    return redirected / "wowlab"


def _round_trip(taken: desiredstate.Capture) -> None:
    text = desiredstate.to_toml(taken.state)
    # The standard library reads what the writer wrote, to the same document
    # (its fields: what capture withheld is never in the file).
    read = desiredstate.DesiredState.model_validate(tomllib.loads(text))
    assert read.model_dump() == taken.state.model_dump()
    back = desiredstate.from_toml(text)
    assert back.model_dump() == taken.state.model_dump()
    if not taken.skipped:
        assert back == taken.state
    # Planned against the files it came from, nothing differs or is unlisted.
    found = desiredstate.drift(back, taken.state)
    assert found.items == [] and found.withheld == []
    assert set(found.unlisted.values()) == {0}


def test_every_real_kind_has_a_fixture() -> None:
    assert CONFIGS and BINDINGS and MACROS and ADDONS


@pytest.mark.parametrize("path", CONFIGS, ids=_id)
def test_a_real_config_round_trips(path: Path) -> None:
    doc = wtfconfig.parse_config(path.read_bytes())
    taken = _state(config=doc)
    # Every CVar the file sets is kept, with the value of its last line.
    assert len(taken.state.cvars) + len(taken.skipped) == len(
        {wtfconfig.fold_name(c.name) for c in doc.cvars}
    )
    for name, value in taken.state.cvars.items():
        found = doc.get(name)
        assert found is not None and found.value == value
    _round_trip(taken)


@pytest.mark.parametrize("path", BINDINGS, ids=_id)
@pytest.mark.parametrize("scope", ["account_bindings", "character_bindings"])
def test_a_real_bindings_file_round_trips(path: Path, scope: str) -> None:
    doc = wtfconfig.parse_bindings(path.read_bytes())
    taken = _state(**{scope: doc})
    last = {b.key: b.action for b in doc.bindings}
    assert getattr(taken.state, scope) == last
    _round_trip(taken)


@pytest.mark.parametrize("path", MACROS, ids=_id)
@pytest.mark.parametrize("scope", ["account_macros", "character_macros"])
def test_a_real_macros_file_round_trips(path: Path, scope: str) -> None:
    doc = wtfconfig.parse_macros(path.read_bytes())
    taken = _state(**{scope: doc})
    kept = getattr(taken.state, scope)
    assert len(kept) + len(taken.skipped) == len({m.macro_id for m in doc.macros})
    by_id = {m.macro_id: m for m in doc.macros}
    for m in kept:
        # The body is the macro's lines joined by LF: no CR and no final break.
        assert m.body == "\n".join(by_id[m.id].body_lines)
        assert m.icon == by_id[m.id].icon and m.name == by_id[m.id].name
    _round_trip(taken)


@pytest.mark.parametrize("path", ADDONS, ids=_id)
def test_a_real_addons_file_round_trips(path: Path) -> None:
    doc = wtfconfig.parse_addons(path.read_bytes())
    taken = _state(addons=doc)
    for name, word in taken.state.addons.items():
        found = doc.state_of(name)
        assert found is not None and found.state == word
    _round_trip(taken)


def test_the_launch_character_whole() -> None:
    """The 70888 capture's character, every section at once."""
    wtf = FIXTURES / "macos-70888" / "forever" / "WTF"
    acct = wtf / "Account" / "LABACCOUNTA"
    char = acct / "1" / "Sandgraal-Rizzen"
    taken = _state(
        config=wtfconfig.parse_config((wtf / "Config.wtf").read_bytes()),
        account_bindings=wtfconfig.parse_bindings((acct / "bindings-cache.wtf").read_bytes()),
        character_bindings=wtfconfig.parse_bindings((char / "bindings-cache.wtf").read_bytes()),
        addons=wtfconfig.parse_addons((char / "AddOns.txt").read_bytes()),
        account_macros=wtfconfig.parse_macros((acct / "macros-cache.txt").read_bytes()),
        character_macros=wtfconfig.parse_macros((char / "macros-cache.txt").read_bytes()),
    )
    assert taken.skipped == []
    counts = {s: taken.state.count(s) for s in desiredstate.SECTIONS}
    assert counts == {
        "cvars": 126,
        "account_bindings": 0,
        "character_bindings": 8,
        "addons": 51,
        "account_macros": 0,
        "character_macros": 29,
    }
    assert taken.state.character_bindings["Q"] == "MULTIACTIONBAR1BUTTON1"
    _round_trip(taken)


# ─── the writer (constructed) ────────────────────────────────────────────────


def test_the_writer_escapes_what_a_reader_must_not_see_constructed() -> None:
    hostile = 'a"b\\c\nd\re\tf\x00g\x1b[31mh' + RLO + "i" + LS + "j\x7fk"
    state = desiredstate.DesiredState(
        flavor="_forever_",
        account="A",
        character="R/C",
        cvars={hostile: hostile, "plain": "ünïcode ✓ 𝄞"},
        character_macros=[desiredstate.StateMacro(id="1", name="", icon="1", body=hostile)],
    )
    text = desiredstate.to_toml(state)
    # One line per setting: nothing in a value breaks or hides a line.
    for raw in ("\r", "\x00", "\x1b", RLO, LS, "\x7f", "\t"):
        assert raw not in text, repr(raw)
    assert "\\u001B[31m" in text and "\\u202E" in text
    assert desiredstate.from_toml(text) == state
    assert tomllib.loads(text)["cvars"]["plain"] == "ünïcode ✓ 𝄞"


def test_a_value_that_is_not_utf8_is_left_out_and_named_constructed() -> None:
    data = b'SET good "1"\nSET bad "\xff\xfe"\nSET also "2"\n'
    taken = _state(config=wtfconfig.parse_config(data))
    assert taken.state.cvars == {"good": "1", "also": "2"}
    assert [(s.section, s.name) for s in taken.skipped] == [("cvars", "bad")]
    _round_trip(taken)
    with pytest.raises(ValueError):
        desiredstate.to_toml(
            desiredstate.DesiredState(
                flavor="f", account="a", character="r/c", cvars={"x": "\udcff"}
            )
        )


def test_a_name_set_twice_keeps_its_last_value_constructed() -> None:
    data = b'SET Farclip "1"\nSET farclip "2"\n'
    taken = _state(config=wtfconfig.parse_config(data))
    assert taken.state.cvars == {"Farclip": "2"}


def test_a_macro_with_no_end_is_left_out_constructed() -> None:
    data = b'VER 3 0000000000000001 "a" "1"\r\n/cast x\r\nEND\r\nVER 3 0000000000000002 "b" "2"\r\n/y\r\n'
    taken = _state(character_macros=wtfconfig.parse_macros(data))
    assert [m.id for m in taken.state.character_macros] == ["0000000000000001"]
    assert [s.name for s in taken.skipped] == ["0000000000000002"]


# ─── reading a file back (constructed) ───────────────────────────────────────

_HEAD = (
    'format = "wowlab-desired-state"\nversion = 1\nflavor = "f"\naccount = "a"\ncharacter = "r/c"\n'
)


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("format = ", "is not TOML"),
        ('format = "other"\nversion = 1\n', "is not a desired-state file"),
        (_HEAD.replace("version = 1", "version = 2"), "version 2"),
        (_HEAD.replace('character = "r/c"', 'character = "abcd"'), "realm folder"),
        (_HEAD + '[cvars]\n"A" = "1"\n"a" = "2"\n', "the same name without case"),
        (_HEAD + "[cvars]\nx = 1\n", "cvars.x"),
        (_HEAD + "[cvars]\n[addons]\n[extra]\n", "extra"),
        (
            _HEAD + '[[character_macros]]\nid = "1"\nname = ""\nicon = ""\nbody = ""\n' * 2,
            "more than once",
        ),
    ],
    ids=["not-toml", "format", "version", "character", "twins", "number", "extra", "macro-twice"],
)
def test_a_damaged_file_is_refused_with_why_constructed(text: str, says: str) -> None:
    with pytest.raises(desiredstate.StateFileError, match=says):
        desiredstate.from_toml(text)


def test_a_missing_section_manages_nothing_constructed() -> None:
    state = desiredstate.from_toml(_HEAD)
    assert all(state.count(s) == 0 for s in desiredstate.SECTIONS)


# ─── drift (constructed) ─────────────────────────────────────────────────────


def test_drift_names_each_difference_and_counts_the_unlisted_constructed() -> None:
    have = desiredstate.DesiredState(
        flavor="f",
        account="a",
        character="r/c",
        cvars={"farclip": "8000", "vsync": "1"},
        character_bindings={"Q": "ACTION1", "E": "ACTION3"},
        addons={"Questie": "enabled"},
        character_macros=[
            desiredstate.StateMacro(id="1", name="", icon="10", body="/cast a"),
            desiredstate.StateMacro(id="2", name="", icon="20", body="/cast b"),
        ],
    )
    want = desiredstate.DesiredState(
        flavor="f",
        account="a",
        character="r/c",
        cvars={"FARCLIP": "6000", "new": "1"},
        character_bindings={"Q": "ACTION1"},
        addons={"questie": "disabled", "Other": "enabled"},
        character_macros=[
            desiredstate.StateMacro(id="1", name="x", icon="10", body="/cast c"),
            desiredstate.StateMacro(id="9", name="", icon="1", body="/cast d"),
        ],
    )
    found = desiredstate.drift(want, have)
    got = [(d.section, d.name, d.field, d.want, d.have) for d in found.items]
    assert got == [
        ("cvars", "FARCLIP", None, "6000", "8000"),
        ("cvars", "new", None, "1", None),
        ("addons", "questie", None, "disabled", "enabled"),
        ("addons", "Other", None, "enabled", None),
        ("character_macros", "1", "name", "x", ""),
        ("character_macros", "1", "body", "/cast c", "/cast a"),
        ("character_macros", "9", None, "/cast d", None),
    ]
    assert found.unlisted == {
        "cvars": 1,
        "account_bindings": 0,
        "character_bindings": 1,
        "addons": 0,
        "account_macros": 0,
        "character_macros": 1,
    }
    skipped = desiredstate.drift(want, have, skip=["cvars", "addons"])
    assert {d.section for d in skipped.items} == {"character_macros"}
    assert "cvars" not in skipped.unlisted


# ─── the file on disk ────────────────────────────────────────────────────────


def _small() -> desiredstate.DesiredState:
    return desiredstate.DesiredState(
        flavor="_forever_", account="A", character="R/C", cvars={"farclip": "8000"}
    )


def test_write_goes_to_the_data_folder_and_refuses_to_overwrite(user_data: Path) -> None:
    path = desiredstate.default_path("_forever_", "A", "R", "C")
    assert path == user_data / "state" / "_forever_" / "A" / "R" / "C.toml"
    desiredstate.write(_small(), path)
    assert desiredstate.read_file(path) == _small()
    assert desiredstate.list_files() == ([path], False)
    with pytest.raises(desiredstate.StateExistsError):
        desiredstate.write(_small(), path)
    changed = _small().model_copy(update={"cvars": {"farclip": "1"}})
    desiredstate.write(changed, path, replace=True)
    assert desiredstate.read_file(path).cvars == {"farclip": "1"}
    # No temporary file is left beside it.
    assert sorted(p.name for p in path.parent.iterdir()) == ["C.toml"]


def test_write_refuses_a_path_inside_an_install_constructed(tmp_path: Path) -> None:
    root = tmp_path / "World of Warcraft"
    (root / "_forever_").mkdir(parents=True)
    (root / ".build.info").write_bytes(b"")
    with pytest.raises(LookLocationError, match="inside a game install"):
        desiredstate.write(_small(), root / "_forever_" / "WTF" / "state.toml")
    assert not (root / "_forever_" / "WTF").exists()


def test_a_folder_name_cannot_climb_out_constructed() -> None:
    for bad in ("..", ".", "a/b", "a\\b", ""):
        with pytest.raises(desiredstate.StateFileError):
            desiredstate.default_path("_forever_", bad, "R", "C")


def test_list_files_follows_no_link_and_reads_four_levels(user_data: Path, tmp_path: Path) -> None:
    folder = desiredstate.default_dir()
    deep = folder / "f" / "a" / "r"
    deep.mkdir(parents=True)
    (deep / "c.toml").write_text(desiredstate.to_toml(_small()), encoding="utf-8")
    (deep / "x").mkdir()
    (deep / "x" / "too-deep.toml").write_text("", encoding="utf-8")
    (folder / "notes.txt").write_text("", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "o.toml").write_text("", encoding="utf-8")
    (folder / "linked").symlink_to(outside, target_is_directory=True)
    (folder / "linked.toml").symlink_to(outside / "o.toml")
    assert desiredstate.list_files() == ([deep / "c.toml"], False)


def test_read_file_refuses_a_link_and_a_big_file_constructed(tmp_path: Path) -> None:
    real = tmp_path / "real.toml"
    real.write_text(desiredstate.to_toml(_small()), encoding="utf-8")
    link = tmp_path / "link.toml"
    link.symlink_to(real)
    with pytest.raises(desiredstate.StateFileError):
        desiredstate.read_file(link)
    big = tmp_path / "big.toml"
    big.write_bytes(b"#" * (desiredstate.MAX_STATE_BYTES + 1))
    with pytest.raises(desiredstate.StateFileError):
        desiredstate.read_file(big)


def test_a_file_that_nests_too_deeply_is_refused_not_a_crash_constructed() -> None:
    """Security review S1: tomllib recurses on nesting; the error is the file's."""
    with pytest.raises(desiredstate.StateFileError, match="nests too deeply"):
        desiredstate.from_toml("x = " + "[" * 5000 + "]" * 5000 + "\n")


def test_what_capture_withheld_is_never_drift_constructed() -> None:
    """Domain D3: a CVar holding bytes that are not UTF-8, and a macro with
    no END, are reported as withheld, not as missing from the game."""
    config = wtfconfig.parse_config(b'SET foo "a\xffb"\n')
    macros = wtfconfig.parse_macros(b'VER 3 0000000000000002 " " "2"\r\n/y\r\n')
    have = _state(config=config, character_macros=macros).state
    want = desiredstate.DesiredState(
        flavor="_forever_",
        account="LABACCOUNTA",
        character="1/Sandgraal-Rizzen",
        cvars={"FOO": "ab"},
        character_macros=[
            desiredstate.StateMacro(id="0000000000000002", name=" ", icon="2", body="/y")
        ],
    )
    found = desiredstate.drift(want, have)
    assert found.items == []
    assert [(w.section, w.name) for w in found.withheld] == [
        ("cvars", "foo"),
        ("character_macros", "0000000000000002"),
    ]


def test_a_macro_is_labelled_by_its_name_else_its_first_line_constructed() -> None:
    def label(name: str, body: str) -> str:
        return desiredstate.macro_label(
            desiredstate.StateMacro(id="7", name=name, icon="1", body=body)
        )

    assert label("Pet", "/cast x") == "Pet"
    assert label(" ", "\n  #showtooltip\n/cast x") == "#showtooltip"
    assert label(" ", "") == "7"


@pytest.mark.parametrize(
    "value",
    ['"""a\nb"""', "'''a\nb'''", '"""a""""', "'''a''''"],
    ids=["basic", "literal", "basic-stray-quote", "literal-stray-quote"],
)
def test_a_multi_line_string_is_refused_constructed(value: str) -> None:
    """Security review: the writer never writes one, so any is refused before
    tomllib reads the file, with its line."""
    text = _HEAD + "[cvars]\n" + f'"x" = {value}\n'
    with pytest.raises(
        desiredstate.StateFileError,
        match=r"uses a multi-line string, which wowlab's files never hold \(line 7\)",
    ):
        desiredstate.from_toml(text)


def test_three_quotes_inside_a_string_are_text_constructed() -> None:
    text = _HEAD + "[cvars]\n" + '"a" = \'"""\'\n' + '"b" = "\\"\\"\\""\n'
    assert desiredstate.from_toml(text).cvars == {"a": '"""', "b": '"""'}
    # What the writer writes for such a value reads back.
    state = desiredstate.from_toml(text)
    assert desiredstate.from_toml(desiredstate.to_toml(state)) == state
