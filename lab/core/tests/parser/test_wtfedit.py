"""`wtfedit`: the lossless `AddOns.txt` and `Config.wtf` writers (M25-41; L4, L8).

Graded on every indexed real `addons-txt` and `config-wtf` fixture: each
round-trips unedited, an edit to the state the file already has gives the
file's own bytes back, and every edit changes exactly the line it names (or
appends one) and leaves every other byte where it was. The real files are
all CRLF (`AddOns.txt`) or LF (`Config.wtf`), with a final break, no BOM, no
repeated name and none of the checked CVar; what they do not hold (a missing
final break, a repeated name, a BOM, a lone CR, a name the grammar cannot
hold) is graded on constructed inputs, whose ids say `constructed`.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from wowlab_core import wtfconfig, wtfedit

pytestmark = pytest.mark.parser

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
INDEX = FIXTURES / "README.md"
CVAR = "checkAddonVersion"


def _indexed(kind: str) -> list[str]:
    found = []
    for line in INDEX.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and len(cells) > 1 and cells[1] == kind:
            found.append(cells[0].strip("`"))
    return found


ADDONS_TXT = _indexed("addons-txt")
CONFIG_WTF = _indexed("config-wtf")


def test_the_corpus_has_files_of_both_kinds() -> None:
    assert len(ADDONS_TXT) >= 2 and len(CONFIG_WTF) >= 3
    assert all((FIXTURES / name).is_file() for name in ADDONS_TXT + CONFIG_WTF)


def _lines(data: bytes) -> list[bytes]:
    return data.splitlines(keepends=True)


# ─── AddOns.txt, real files ──────────────────────────────────────────────────


@pytest.mark.parametrize("name", ADDONS_TXT, ids=ADDONS_TXT)
def test_every_real_addons_txt_round_trips(name: str) -> None:
    data = (FIXTURES / name).read_bytes()
    assert wtfconfig.parse_addons(data).to_bytes() == data


@pytest.mark.parametrize("name", ADDONS_TXT, ids=ADDONS_TXT)
def test_every_listed_addon_flips_on_its_own_line_only(name: str) -> None:
    data = (FIXTURES / name).read_bytes()
    doc = wtfconfig.parse_addons(data)
    assert doc.states
    for s in doc.states:
        same = wtfedit.set_addon_state(doc, s.name, s.state)  # type: ignore[arg-type]
        assert not same.changed and same.data == data and same.changes == []
        other = "disabled" if s.state == "enabled" else "enabled"
        edit = wtfedit.set_addon_state(doc, s.name.upper(), other)
        assert edit.changed and edit.addon == s.name  # the file's spelling is kept
        assert edit.previous == [s.state]
        old, new = _lines(data), _lines(edit.data)
        assert len(old) == len(new)
        assert [i for i, (a, b) in enumerate(zip(old, new, strict=True)) if a != b] == [s.index]
        assert new[s.index] == f"{s.name}: {other}".encode() + b"\r\n"
        again = wtfconfig.parse_addons(edit.data)
        assert again.to_bytes() == edit.data
        found = again.state_of(s.name)
        assert found is not None and found.state == other
        # and back: the original bytes
        back = wtfedit.set_addon_state(again, s.name, s.state)  # type: ignore[arg-type]
        assert back.data == data


@pytest.mark.parametrize("name", ADDONS_TXT, ids=ADDONS_TXT)
@pytest.mark.parametrize("state", ["enabled", "disabled"])
def test_an_unlisted_addon_is_appended_with_the_files_ending(name: str, state: str) -> None:
    data = (FIXTURES / name).read_bytes()
    doc = wtfconfig.parse_addons(data)
    edit = wtfedit.set_addon_state(doc, "NotListedHere", state)  # type: ignore[arg-type]
    assert edit.changed and not edit.added_break and edit.previous == []
    assert edit.data == data + f"NotListedHere: {state}\r\n".encode()
    assert edit.changes == [
        wtfedit.LineChange(line=len(doc.lines) + 1, before=None, after=f"NotListedHere: {state}")
    ]


# ─── AddOns.txt, constructed ─────────────────────────────────────────────────


def test_no_final_break_gets_one_before_the_new_line_constructed() -> None:
    doc = wtfconfig.parse_addons(b"A: enabled\nB: enabled")
    edit = wtfedit.set_addon_state(doc, "C", "disabled")
    assert edit.added_break
    assert edit.data == b"A: enabled\nB: enabled\nC: disabled\n"


def test_no_final_break_and_a_changed_line_keeps_no_break_constructed() -> None:
    doc = wtfconfig.parse_addons(b"A: enabled\r\nB: enabled")
    edit = wtfedit.set_addon_state(doc, "b", "disabled")
    assert not edit.added_break
    assert edit.data == b"A: enabled\r\nB: disabled"


def test_an_empty_file_gets_one_crlf_line_constructed() -> None:
    edit = wtfedit.set_addon_state(wtfconfig.parse_addons(b""), "A", "disabled")
    assert edit.data == b"A: disabled\r\n"


def test_a_repeated_name_is_set_on_every_line_constructed() -> None:
    data = b"A: enabled\r\nx y z\r\na: enabled\r\nB: disabled\r\n"
    edit = wtfedit.set_addon_state(wtfconfig.parse_addons(data), "A", "disabled")
    assert edit.data == b"A: disabled\r\nx y z\r\na: disabled\r\nB: disabled\r\n"
    assert [c.line for c in edit.changes] == [1, 3]
    assert edit.addon == "a"  # the last line's spelling, the one in effect
    assert edit.previous == ["enabled", "enabled"]


def test_an_unknown_state_word_is_replaced_constructed() -> None:
    data = b"A: maybe\r\n"
    edit = wtfedit.set_addon_state(wtfconfig.parse_addons(data), "A", "enabled")
    assert edit.data == b"A: enabled\r\n" and edit.previous == ["maybe"]


def test_unknown_lines_and_non_utf8_bytes_are_kept_constructed() -> None:
    data = b"\xff\xfe junk\r\nA: enabled\n\xc3\x28: enabled\r\n"
    doc = wtfconfig.parse_addons(data)
    edit = wtfedit.set_addon_state(doc, "A", "disabled")
    assert edit.data == b"\xff\xfe junk\r\nA: disabled\n\xc3\x28: enabled\r\n"
    weird = doc.states[1].name
    edit = wtfedit.set_addon_state(doc, weird, "disabled")
    assert edit.data == b"\xff\xfe junk\r\nA: enabled\n\xc3\x28: disabled\r\n"


@pytest.mark.parametrize("bad", ["A:B", "A\nB", "A\rB", ""])
def test_a_name_the_grammar_cannot_hold_is_refused_constructed(bad: str) -> None:
    with pytest.raises(wtfedit.EditError):
        wtfedit.set_addon_state(wtfconfig.parse_addons(b"X: enabled\r\n"), bad, "disabled")


def test_a_state_other_than_the_two_is_refused_constructed() -> None:
    with pytest.raises(wtfedit.EditError):
        wtfedit.set_addon_state(wtfconfig.parse_addons(b""), "A", "on")  # type: ignore[arg-type]


def test_a_last_line_ending_in_a_lone_cr_is_refused_not_changed_constructed() -> None:
    doc = wtfconfig.parse_addons(b"A: enabled\nodd\r")
    with pytest.raises(wtfedit.EditError):
        wtfedit.set_addon_state(doc, "B", "disabled")


# ─── Config.wtf, real files ──────────────────────────────────────────────────


@pytest.mark.parametrize("name", CONFIG_WTF, ids=CONFIG_WTF)
def test_every_real_config_wtf_round_trips(name: str) -> None:
    data = (FIXTURES / name).read_bytes()
    assert wtfconfig.parse_config(data).to_bytes() == data


@pytest.mark.parametrize("name", CONFIG_WTF, ids=CONFIG_WTF)
def test_setting_the_switch_appends_one_line_then_edits_it_in_place(name: str) -> None:
    data = (FIXTURES / name).read_bytes()
    doc = wtfconfig.parse_config(data)
    assert doc.get(CVAR) is None, "no real capture sets it"
    ending = b"\r\n" if data.endswith(b"\r\n") else b"\n"
    edit = wtfedit.set_cvar(doc, CVAR, "0")
    assert edit.changed and not edit.added_break and edit.previous == []
    assert edit.data == data + b'SET checkAddonVersion "0"' + ending
    set_doc = wtfconfig.parse_config(edit.data)
    assert set_doc.to_bytes() == edit.data and set_doc[CVAR] == "0"
    flipped = wtfedit.set_cvar(set_doc, "CHECKADDONVERSION", "1")
    assert flipped.previous == ["0"]
    assert flipped.data == data + b'SET checkAddonVersion "1"' + ending
    same = wtfedit.set_cvar(wtfconfig.parse_config(flipped.data), CVAR, "1")
    assert not same.changed and same.data == flipped.data


@pytest.mark.parametrize("name", CONFIG_WTF, ids=CONFIG_WTF)
def test_every_other_line_of_a_real_config_is_untouched(name: str) -> None:
    data = (FIXTURES / name).read_bytes()
    edit = wtfedit.set_cvar(wtfconfig.parse_config(data), CVAR, "0")
    assert edit.data.startswith(data)


# ─── Config.wtf, constructed ─────────────────────────────────────────────────


def test_an_existing_line_keeps_its_spelling_place_and_ending_constructed() -> None:
    data = b'SET a "1"\r\nSET CheckAddOnVersion "1"\r\nSET b "2"\n'
    edit = wtfedit.set_cvar(wtfconfig.parse_config(data), CVAR, "0")
    assert edit.data == b'SET a "1"\r\nSET CheckAddOnVersion "0"\r\nSET b "2"\n'
    assert edit.name == "CheckAddOnVersion"


def test_every_line_setting_it_is_set_constructed() -> None:
    data = b'SET checkAddonVersion "1"\nset checkAddonVersion "1"\nSET checkaddonversion "0"\n'
    edit = wtfedit.set_cvar(wtfconfig.parse_config(data), CVAR, "0")
    # the lower-case `set` line is Unknown to the parser and kept as it is
    assert edit.data == (
        b'SET checkAddonVersion "0"\nset checkAddonVersion "1"\nSET checkaddonversion "0"\n'
    )
    assert edit.previous == ["1", "0"]


def test_a_bom_and_a_missing_final_break_constructed() -> None:
    data = wtfconfig.BOM + b'SET a "1"'
    edit = wtfedit.set_cvar(wtfconfig.parse_config(data), CVAR, "0")
    assert edit.added_break
    assert edit.data == wtfconfig.BOM + b'SET a "1"\nSET checkAddonVersion "0"\n'


def test_an_empty_config_gets_one_lf_line_constructed() -> None:
    edit = wtfedit.set_cvar(wtfconfig.parse_config(b""), CVAR, "1")
    assert edit.data == b'SET checkAddonVersion "1"\n'


@pytest.mark.parametrize(
    ("name", "value"),
    [("gxApi", "0"), ("checkAddonVersion", "2"), ("checkAddonVersion", '"'), ("x y", "0")],
)
def test_only_the_switch_and_its_two_values_constructed(name: str, value: str) -> None:
    with pytest.raises(wtfedit.EditError):
        wtfedit.set_cvar(wtfconfig.parse_config(b""), name, value)


def test_the_settable_list_is_the_one_switch() -> None:
    assert wtfedit.SETTABLE_CVARS == {CVAR: ("0", "1")}
