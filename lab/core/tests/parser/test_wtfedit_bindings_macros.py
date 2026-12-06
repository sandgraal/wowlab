"""The bindings and macros writers in `wtfedit` (M25-18): `edit_bindings` and
`edit_macros`.

L4 for a writer: only the lines an edit names change, and every other byte
of the file is kept. Graded on every real `bindings` and `macros` row of the
fixture index (L8), so a later capture is graded the day its row lands:
an edit that changes nothing gives the file's own bytes back, an edit and
its reverse give the file's bytes back, and an edit leaves every line it
does not name as it was. Inputs labelled `constructed` are boundary cases
(a last line with no break, an LF file, a quoted action, refusals), written
in the captured grammar.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from wowlab_core import wtfconfig
from wowlab_core.wtfconfig import BindLine, parse_bindings, parse_macros
from wowlab_core.wtfedit import UNBOUND, EditError, NewMacro, edit_bindings, edit_macros

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
INDEX = FIXTURES / "README.md"


def _indexed(kind: str) -> list[str]:
    found = []
    for line in INDEX.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("|") and len(cells) > 1 and cells[1] == kind:
            found.append(cells[0].strip("`"))
    return found


BINDINGS = _indexed("bindings")
MACROS = _indexed("macros")


@pytest.mark.parser
def test_the_index_has_bindings_and_macros_rows() -> None:
    assert len(BINDINGS) >= 3, BINDINGS
    assert len(MACROS) >= 4, MACROS
    assert any(wtfconfig.parse_macros((FIXTURES / m).read_bytes()).macros for m in MACROS)


# ─── bindings-cache.wtf, every real file ─────────────────────────────────────


@pytest.mark.parser
@pytest.mark.parametrize("name", BINDINGS)
def test_rebinding_every_key_to_what_it_says_keeps_the_file(name: str) -> None:
    data = (FIXTURES / name).read_bytes()
    doc = parse_bindings(data)
    edit = edit_bindings(doc, [(b.key, b.action) for b in doc.bindings])
    assert edit.changed is False and edit.keys == []
    assert edit.data == data


@pytest.mark.parser
@pytest.mark.parametrize("name", BINDINGS)
def test_an_edit_and_its_reverse_give_the_file_back(name: str) -> None:
    data = (FIXTURES / name).read_bytes()
    doc = parse_bindings(data)
    for b in doc.bindings:
        edit = edit_bindings(doc, [(b.key, UNBOUND if b.action != UNBOUND else "JUMP")])
        assert edit.changed and [k.key for k in edit.keys] == [b.key]
        assert [c.line for c in edit.changes] == [b.index + 1]
        back = edit_bindings(parse_bindings(edit.data), [(b.key, b.action)])
        assert back.data == data, b.key


@pytest.mark.parser
@pytest.mark.parametrize("name", BINDINGS)
def test_a_change_rewrites_only_its_own_line(name: str) -> None:
    data = (FIXTURES / name).read_bytes()
    doc = parse_bindings(data)
    if not doc.bindings:
        pytest.skip("no bind line in this file (the 0-byte account file)")
    first = doc.bindings[0]
    edit = edit_bindings(doc, [(first.key, "MOVEFORWARD")])
    after = parse_bindings(edit.data)
    assert len(after.lines) == len(doc.lines)
    for i, (old, new) in enumerate(zip(doc.lines, after.lines, strict=True)):
        if i == first.index:
            assert new.text == f"bind {first.key} MOVEFORWARD".encode()
            assert new.ending == old.ending
        else:
            assert new.raw == old.raw


@pytest.mark.parser
@pytest.mark.parametrize("name", BINDINGS)
def test_a_new_key_is_appended_and_every_byte_before_it_kept(name: str) -> None:
    data = (FIXTURES / name).read_bytes()
    edit = edit_bindings(parse_bindings(data), [("CTRL-SHIFT-F9", "JUMP")])
    assert edit.data.startswith(data)
    # Every real bindings file is CRLF or empty; an empty one gets CRLF.
    assert edit.data[len(data) :] == b"bind CTRL-SHIFT-F9 JUMP\r\n"
    assert edit.added_break is False


# ─── macros-cache.txt, every real file ───────────────────────────────────────


@pytest.mark.parser
@pytest.mark.parametrize("name", MACROS)
def test_setting_every_macro_to_its_own_body_keeps_the_file(name: str) -> None:
    data = (FIXTURES / name).read_bytes()
    doc = parse_macros(data)
    sets = {m.macro_id: "\n".join(m.body_lines) for m in doc.macros}
    if len(sets) != len(doc.macros):
        pytest.skip("a repeated macro id")
    edit = edit_macros(doc, sets=sets)
    assert edit.data == data
    assert edit_macros(doc).data == data


@pytest.mark.parser
@pytest.mark.parametrize("name", MACROS)
def test_a_body_edit_and_its_reverse_give_the_file_back(name: str) -> None:
    data = (FIXTURES / name).read_bytes()
    doc = parse_macros(data)
    for m in doc.macros:
        old = "\n".join(m.body_lines)
        edit = edit_macros(doc, sets={m.macro_id: f"{old}\n/dance" if old else "/dance"})
        changed = parse_macros(edit.data)
        assert [x.macro_id for x in changed.macros] == [x.macro_id for x in doc.macros]
        assert edit_macros(changed, sets={m.macro_id: old}).data == data, m.macro_id


@pytest.mark.parser
@pytest.mark.parametrize("name", MACROS)
def test_a_body_edit_touches_only_that_record(name: str) -> None:
    data = (FIXTURES / name).read_bytes()
    doc = parse_macros(data)
    if not doc.macros:
        pytest.skip("no macro in this file (a 0-byte account file)")
    m = doc.macros[-1]
    edit = edit_macros(doc, sets={m.macro_id: "/sit"})
    start = sum(len(line.raw) for line in doc.lines[: m.header_index + 1]) + len(doc.bom)
    assert edit.data[:start] == data[:start], "every byte before the record's body is kept"
    after = parse_macros(edit.data)
    assert after.macros[-1].body_lines == ("/sit",)
    assert [x.body_lines for x in after.macros[:-1]] == [x.body_lines for x in doc.macros[:-1]]


@pytest.mark.parser
@pytest.mark.parametrize("name", MACROS)
def test_an_added_macro_is_appended_and_its_removal_gives_the_file_back(name: str) -> None:
    data = (FIXTURES / name).read_bytes()
    doc = parse_macros(data)
    new = NewMacro(
        version="3", macro_id="01000000000000FF", name="lab new", icon="134400", body="/sit"
    )
    edit = edit_macros(doc, adds=[new])
    assert edit.data.startswith(data)
    assert edit.data[len(data) :] == b'VER 3 01000000000000FF "lab new" "134400"\r\n/sit\r\nEND\r\n'
    again = edit_macros(parse_macros(edit.data), removes=["01000000000000FF"])
    assert again.data == data


@pytest.mark.parser
@pytest.mark.parametrize("name", MACROS)
def test_removing_each_macro_takes_out_exactly_its_record(name: str) -> None:
    data = (FIXTURES / name).read_bytes()
    doc = parse_macros(data)
    for m in doc.macros:
        if sum(1 for x in doc.macros if x.macro_id == m.macro_id) != 1:
            continue
        edit = edit_macros(doc, removes=[m.macro_id])
        end = m.header_index + len(m.body_lines) + 2
        expected = doc.bom + b"".join(
            line.raw for i, line in enumerate(doc.lines) if not m.header_index <= i < end
        )
        assert edit.data == expected, m.macro_id


# ─── constructed boundary cases ──────────────────────────────────────────────


@pytest.mark.parser
def test_constructed_last_line_with_no_break_gets_the_file_ending() -> None:
    doc = parse_bindings(b"bind Q JUMP\r\nbind E MOVEFORWARD")
    edit = edit_bindings(doc, [("R", "JUMP")])
    assert edit.added_break is True
    assert edit.data == b"bind Q JUMP\r\nbind E MOVEFORWARD\r\nbind R JUMP\r\n"


@pytest.mark.parser
def test_constructed_lf_file_keeps_lf() -> None:
    edit = edit_bindings(parse_bindings(b"bind Q JUMP\n"), [("R", "JUMP")])
    assert edit.data == b"bind Q JUMP\nbind R JUMP\n"


@pytest.mark.parser
def test_constructed_every_line_of_a_repeated_key_is_rewritten() -> None:
    doc = parse_bindings(b"bind Q JUMP\r\nbind E JUMP\r\nbind Q MOVEFORWARD\r\n")
    edit = edit_bindings(doc, [("Q", UNBOUND)])
    assert edit.data == b"bind Q NONE\r\nbind E JUMP\r\nbind Q NONE\r\n"
    assert edit.keys[0].before == ["JUMP", "MOVEFORWARD"]
    assert [c.line for c in edit.changes] == [1, 3]


@pytest.mark.parser
def test_constructed_an_action_with_a_space_is_quoted() -> None:
    edit = edit_bindings(parse_bindings(b""), [("BUTTON4", "CLICK MyBarButton1:LeftButton")])
    assert edit.data == b'bind BUTTON4 "CLICK MyBarButton1:LeftButton"\r\n'
    (line,) = parse_bindings(edit.data).lines
    assert isinstance(line, BindLine) and line.action == "CLICK MyBarButton1:LeftButton"


@pytest.mark.parser
@pytest.mark.parametrize(
    ("key", "action"),
    [("Q", 'A"B'), ("Q", "A\r\nbind X Y"), ("Q W", "JUMP"), ("", "JUMP"), ("Q", " JUMP")],
)
def test_constructed_a_bind_line_that_cannot_hold_it_is_refused(key: str, action: str) -> None:
    with pytest.raises(EditError):
        edit_bindings(parse_bindings(b"bind Q JUMP\r\n"), [(key, action)])


@pytest.mark.parser
@pytest.mark.parametrize(
    "body",
    [
        "/cast X\nEND",
        "/cast X\rEND",
        "a\r",
        # Hostile (security review): a reader that trims, or takes a VER line
        # as a new record, must not find one in a body either.
        "/cast X\n END",
        "/cast X\nEND ",
        "/cast X\n\tEND\t",
        '/cast X\nVER 3 0100000000000099 "evil" "134400"',
        "VER 3",
        "VER\t7 x",
        " VER 3",
        "\tVER 3",
    ],
)
def test_constructed_a_body_line_the_file_would_misread_is_refused(body: str) -> None:
    doc = parse_macros(b'VER 3 0100000000000001 " " "134400"\r\n/sit\r\nEND\r\n')
    with pytest.raises(EditError):
        edit_macros(doc, sets={"0100000000000001": body})
    new = NewMacro(version="3", macro_id="0100000000000002", name="x", icon="134400", body=body)
    with pytest.raises(EditError):
        edit_macros(doc, adds=[new])


@pytest.mark.parser
@pytest.mark.parametrize("body", ["/say the END", "/say VERy good", "/cast Ending", "VERSION 3"])
def test_constructed_end_and_ver_inside_a_line_are_kept(body: str) -> None:
    doc = parse_macros(b'VER 3 0100000000000001 " " "134400"\r\n/sit\r\nEND\r\n')
    edit = edit_macros(doc, sets={"0100000000000001": body})
    assert parse_macros(edit.data).macros[0].body_lines == (body,)


@pytest.mark.parser
def test_constructed_an_unknown_repeated_or_open_record_is_refused() -> None:
    doc = parse_macros(
        b'VER 3 0100000000000001 " " "134400"\r\n/sit\r\nEND\r\n'
        b'VER 3 0100000000000001 " " "134400"\r\n/kneel\r\nEND\r\n'
        b'VER 3 0100000000000002 " " "134400"\r\n/dance\r\n'
    )
    for macro_id in ("0100000000000001", "0100000000000002", "0100000000000009"):
        with pytest.raises(EditError):
            edit_macros(doc, sets={macro_id: "/wave"})
        with pytest.raises(EditError):
            edit_macros(doc, removes=[macro_id])


@pytest.mark.parser
def test_constructed_a_new_macro_with_a_quote_or_a_taken_id_is_refused() -> None:
    doc = parse_macros(b'VER 3 0100000000000001 " " "134400"\r\n/sit\r\nEND\r\n')
    with pytest.raises(EditError):
        edit_macros(
            doc,
            adds=[
                NewMacro(
                    version="3", macro_id="0100000000000002", name='a"b', icon="134400", body=""
                )
            ],
        )
    with pytest.raises(EditError):
        edit_macros(
            doc,
            adds=[
                NewMacro(version="3", macro_id="0100000000000001", name="a", icon="134400", body="")
            ],
        )


@pytest.mark.parser
def test_constructed_an_empty_body_is_a_record_with_no_body_line() -> None:
    edit = edit_macros(
        parse_macros(b""),
        adds=[NewMacro(version="3", macro_id="0000000000000001", name="a", icon="134400", body="")],
    )
    assert edit.data == b'VER 3 0000000000000001 "a" "134400"\r\nEND\r\n'
