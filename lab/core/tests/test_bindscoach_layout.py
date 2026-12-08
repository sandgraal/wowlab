"""`binds coach`'s layout findings and fixes (M25-44, docs/LAB_PLAN.md §15.2).

Judged from the lab-addon record's bindings alone, with no log: an action
button on more than one key, on a modifier with a key that moves the
character, or on two or more modifiers. Each finding, and each of the
log's findings that has one, carries a fix: the changes of a proposal that
put it right (a button moved to the cheapest free key the cost table calls
low-cost, or keys unbound), or a sentence saying why there is none.

The record is the real schema-5 capture of `fixtures/macos-71139/`. Inputs
labelled `constructed` add keys to its bindings section (as text, before it
is read), or are cast lines in the real log's format-22 layout, or cost
tables written by the test. The `binds coach` text runs on the captured
launch-client tree (`fixtures/macos-70888/`) copied into `tmp_path`. Nothing
reads or writes a real install: the user data and config directories are
redirected into `tmp_path`.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import platformdirs
import pytest
from test_cli_proposal_apply import (
    ACCOUNT_MACROS,
    CAPTURE,
    CHAR_RECORD,
    CHARACTER,
    FLAVOR,
    RECORD_71139,
)
from typer.testing import CliRunner

from wowlab_core import bindscoach, cli, combatlog, install, labaddon

runner = CliRunner()
HEADER = (
    "8/2/2027 12:39:29.464-6  COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,"
    "BUILD_VERSION,1.60.1,PROJECT_ID,18"
)
CASTER = 'Player-9999-00000001,"Sandgraal-Rizzen-Roleplay PvP-US",0x511,0x80000000'


@pytest.fixture(autouse=True)
def user_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = tmp_path / "userdata" / "wowlab"
    config = tmp_path / "userconfig" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: data)
    monkeypatch.setattr(platformdirs, "user_config_path", lambda *a, **k: config)


def _table() -> bindscoach.CostTable:
    return bindscoach.load_costs().table


def _sole(data: bytes, command: str, key: str) -> bytes:
    """`data` (a record's text) with `key` as the one key of `command`
    (constructed): a button whose only key is the one a test names."""
    nl = b"\r\n" if b"\r\n" in data else b"\n"
    head = b'["command"] = "' + command.encode() + b'",' + nl + b'["keys"] = {' + nl
    found = re.compile(re.escape(head) + rb'(?:"[^"\r\n]*",\r?\n)*').search(data)
    assert found is not None and data.count(head) == 1, command
    return data[: found.start()] + head + b'"' + key.encode() + b'",' + nl + data[found.end() :]


def _record(tmp_path: Path, *added: tuple[str, str], sole: bool = False) -> labaddon.CharDB:
    """The real record, with (command, key) pairs added to its bindings; with
    `sole`, each key is its command's only one (constructed)."""
    data = RECORD_71139.read_bytes()
    nl = b"\r\n" if b"\r\n" in data else b"\n"
    for command, key in added:
        if sole:
            data = _sole(data, command, key)
            continue
        head = b'["command"] = "' + command.encode() + b'",' + nl + b'["keys"] = {' + nl
        assert data.count(head) == 1, command
        data = data.replace(head, head + b'"' + key.encode() + b'",' + nl, 1)
    path = tmp_path / "rec" / "WowLab.lua"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return labaddon.read_char(path, root=tmp_path)


def _cast(spell_id: int, name: str) -> str:
    return (
        f"8/2/2027 13:14:56.129-6  SPELL_CAST_SUCCESS,{CASTER},"
        f'Creature-0-14-0-15-2408-0000000009,"Snapjaw",0x10a28,0x80000000,{spell_id},"{name}",'
        "0x20,Player-9999-00000001,0000000000000000,776,1161,204,141,534,0,0,0,0,1181,1327,0,"
        "-303.21,-1079.42,1424,4.8881,28"
    )


def _counts(*lines: str) -> combatlog.CastCounts:
    data = "".join(f"{line}\r\n" for line in (HEADER, *lines)).encode()
    return combatlog.cast_counts(combatlog.tokenize(data))


def _changes(fix: bindscoach.Fix | None) -> list[tuple[str, str, str | None]]:
    assert fix is not None
    return [(c.op, c.key, c.command) for c in fix.changes]


def test_key_parts() -> None:
    assert bindscoach.key_parts("CTRL-SHIFT-1") == (["CTRL", "SHIFT"], "1")
    assert bindscoach.key_parts("CTRL--") == (["CTRL"], "-")
    assert bindscoach.key_parts("LSHIFT-W") == (["LSHIFT"], "W")
    assert bindscoach.key_parts("Q") == ([], "Q")
    assert bindscoach.key_parts("-") == ([], "-")


def test_the_real_record_has_no_layout_finding(tmp_path: Path) -> None:
    got = bindscoach.coach(None, _record(tmp_path), _table())
    assert got.duplicate_keys == [] and got.movement_conflicts == []
    assert got.modifier_overload == [] and got.layout_cannot_judge is None


def test_constructed_a_button_on_two_keys_keeps_the_cheapest(tmp_path: Path) -> None:
    rec = _record(tmp_path, ("ACTIONBUTTON5", "V"), ("ACTIONBUTTON5", "NUMPAD8"))
    [d] = bindscoach.coach(None, rec, _table()).duplicate_keys
    assert (d.command, d.slot) == ("ACTIONBUTTON5", 5)
    assert [(k.key, k.cost) for k in d.keys] == [("5", 2), ("V", 2), ("NUMPAD8", 5)]
    assert (
        d.detail == "on 3 keys (5, V, NUMPAD8); one is enough unless you mean to press it from each"
    )
    assert _changes(d.fix) == [("unbind", "V", None), ("unbind", "NUMPAD8", None)]
    assert (
        d.fix is not None
        and d.fix.words == "keep 5 and unbind V, NUMPAD8; if you press it from each, leave it"
    )


def test_constructed_a_duplicate_keeps_a_key_that_is_no_finding(tmp_path: Path) -> None:
    """CTRL-SHIFT-1 (cost 4) is cheaper than 8 (unlisted, 5), but needs two
    modifiers; SHIFT-A (cost 2) is cheaper than 7 (cost 4), but is a
    modifier on a movement key: neither is the key kept."""
    rec = _record(tmp_path, ("ACTIONBUTTON8", "CTRL-SHIFT-1"), ("ACTIONBUTTON7", "SHIFT-A"))
    got = {d.command: d for d in bindscoach.coach(None, rec, _table()).duplicate_keys}
    eight, seven = got["ACTIONBUTTON8"], got["ACTIONBUTTON7"]
    assert [k.key for k in eight.keys] == ["CTRL-SHIFT-1", "8"]
    assert eight.fix is not None and eight.fix.words.startswith("keep 8 and unbind CTRL-SHIFT-1;")
    assert [k.key for k in seven.keys] == ["SHIFT-A", "7"]
    assert seven.fix is not None and seven.fix.words.startswith("keep 7 and unbind SHIFT-A;")


def test_constructed_game_commands_on_two_keys_are_not_findings(tmp_path: Path) -> None:
    """JUMP is on SPACE and NUMPAD0 in the real record: only action buttons count."""
    got = bindscoach.coach(None, _record(tmp_path), _table())
    assert got.duplicate_keys == []


def test_constructed_a_button_on_a_modifier_with_a_movement_key(tmp_path: Path) -> None:
    rec = _record(tmp_path, ("MULTIACTIONBAR1BUTTON1", "SHIFT-W"), ("ACTIONBUTTON6", "ALT-LEFT"))
    got = bindscoach.coach(None, rec, _table())
    assert [(c.key, c.movement_key, c.movement_command) for c in got.movement_conflicts] == [
        ("ALT-LEFT", "LEFT", "TURNLEFT"),
        ("SHIFT-W", "W", "MOVEFORWARD"),
    ]
    alt, shift = got.movement_conflicts
    assert shift.detail == "with Shift held, W presses this instead of Move Forward"
    assert alt.detail == "with Alt held, LEFT presses this instead of Turn Left"
    # Each button keeps a key that is no finding (6, Q): the fix unbinds the
    # bad key only, and moving it would leave the button on two keys.
    assert _changes(alt.fix) == [("unbind", "ALT-LEFT", None)]
    assert _changes(shift.fix) == [("unbind", "SHIFT-W", None)]
    assert shift.fix is not None and alt.fix is not None
    assert shift.fix.words == "unbind SHIFT-W; Action Bar 2 Button 1 stays on Q"
    assert alt.fix.words == "unbind ALT-LEFT; Action Button 6 stays on 6"


def test_constructed_a_button_alone_on_a_movement_modifier_moves(tmp_path: Path) -> None:
    """Each button's only key is the bad one: the fixes take the free
    low-cost keys in the table's order, one each (Q is free once
    SHIFT-W is Action Bar 2's only key)."""
    rec = _record(
        tmp_path, ("MULTIACTIONBAR1BUTTON1", "SHIFT-W"), ("ACTIONBUTTON6", "ALT-LEFT"), sole=True
    )
    alt, shift = bindscoach.coach(None, rec, _table()).movement_conflicts
    assert _changes(alt.fix) == [("bind", "Q", "ACTIONBUTTON6"), ("unbind", "ALT-LEFT", None)]
    assert _changes(shift.fix) == [
        ("bind", "BUTTON4", "MULTIACTIONBAR1BUTTON1"),
        ("unbind", "SHIFT-W", None),
    ]
    assert shift.fix is not None
    assert shift.fix.words == "move it to BUTTON4 (cost 1) and unbind SHIFT-W"


def test_constructed_a_button_on_two_modifiers(tmp_path: Path) -> None:
    rec = _record(tmp_path, ("ACTIONBUTTON8", "CTRL-SHIFT-1"))
    [o] = bindscoach.coach(None, rec, _table()).modifier_overload
    assert (o.key, o.cost, o.modifiers, o.command, o.slot) == (
        "CTRL-SHIFT-1",
        4,
        ["CTRL", "SHIFT"],
        "ACTIONBUTTON8",
        8,
    )
    assert o.detail == "needs 2 modifiers held at once (Ctrl+Shift)"
    # 8 is still on the button: unbinding is enough.
    assert _changes(o.fix) == [("unbind", "CTRL-SHIFT-1", None)]
    assert o.fix is not None and o.fix.words == "unbind CTRL-SHIFT-1; Action Button 8 stays on 8"
    [o] = bindscoach.coach(
        None, _record(tmp_path / "sole", ("ACTIONBUTTON8", "CTRL-SHIFT-1"), sole=True), _table()
    ).modifier_overload
    assert _changes(o.fix) == [
        ("bind", "BUTTON4", "ACTIONBUTTON8"),
        ("unbind", "CTRL-SHIFT-1", None),
    ]


def test_constructed_a_fix_never_takes_a_mouse_button_or_a_modifier_on_a_movement_key(
    tmp_path: Path,
) -> None:
    """A cost table that makes the left mouse button and Shift-W the
    cheapest keys: neither is handed out."""
    table = _table().model_copy(
        update={
            "keys": {"BUTTON1": 0, "BUTTON2": 0, "W": 0, "NUMPAD9": 1},
            "modifiers": {"SHIFT": 0, "CTRL": 9, "ALT": 9, "META": 9},
        }
    )
    rec = _record(tmp_path, ("ACTIONBUTTON8", "CTRL-SHIFT-1"), sole=True)
    [o] = bindscoach.coach(None, rec, table).modifier_overload
    assert _changes(o.fix) == [
        ("bind", "NUMPAD9", "ACTIONBUTTON8"),
        ("unbind", "CTRL-SHIFT-1", None),
    ]


def test_constructed_no_free_key_says_so(tmp_path: Path) -> None:
    table = _table().model_copy(
        update={"keys": {"Q": 1}, "modifiers": {"SHIFT": 9, "CTRL": 9, "ALT": 9, "META": 9}}
    )
    rec = _record(tmp_path, ("ACTIONBUTTON8", "CTRL-SHIFT-1"), sole=True)
    [o] = bindscoach.coach(None, rec, table).modifier_overload
    assert o.fix is None and o.no_fix == bindscoach.NO_FREE_KEY


def test_constructed_log_findings_carry_their_fixes(tmp_path: Path) -> None:
    """Life Tap on key 7 (cost 4), Unending Breath on slot 53 (no key), and a
    table judging "bound, never cast" from one cast up."""
    table = _table().model_copy(update={"never_cast_min_casts": 1})
    counts = _counts(
        *[_cast(1456, "Life Tap")] * 10,
        *[_cast(1088, "Shadow Bolt")] * 10,
        _cast(5697, "Unending Breath"),
        _cast(5019, "Shoot"),
    )
    got = bindscoach.coach(counts, _record(tmp_path), table)
    [f] = got.frequent_on_high_cost
    assert f.spell_name == "Life Tap"
    assert _changes(f.fix) == [("bind", "BUTTON4", "ACTIONBUTTON7"), ("unbind", "7", None)]
    by_name = {u.spell_name: u for u in got.cast_without_bind}
    assert by_name["Unending Breath"].fix is None
    assert by_name["Unending Breath"].no_fix is not None
    assert by_name["Unending Breath"].no_fix.startswith("no key reaches its action button")
    assert by_name["Shoot"].no_fix is not None
    assert by_name["Shoot"].no_fix.startswith("it is on no action button")
    never = {b.command: b for b in got.bound_never_cast}
    assert _changes(never["ACTIONBUTTON3"].fix) == [("unbind", "3", None)]
    assert never["ACTIONBUTTON3"].fix is not None
    assert never["ACTIONBUTTON3"].fix.words == "unbind 3, which frees it"


def test_no_record_judges_no_layout() -> None:
    got = bindscoach.coach(None, None, _table(), no_record="no lab-addon record (constructed)")
    assert got.layout_cannot_judge == "no lab-addon record (constructed)"
    assert got.duplicate_keys == [] and got.movement_conflicts == [] and got.modifier_overload == []


# ─── the command ─────────────────────────────────────────────────────────────


@pytest.fixture
def flavor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FLAVOR)
    shutil.copy2(RECORD_71139, root / FLAVOR / CHAR_RECORD)
    monkeypatch.delenv(install.ENV_FLAVOR, raising=False)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    return root / FLAVOR


def test_constructed_binds_coach_says_the_layout_findings_and_fixes(flavor: Path) -> None:
    record = flavor / CHAR_RECORD
    data = record.read_bytes()
    nl = b"\r\n" if b"\r\n" in data else b"\n"
    head = b'["command"] = "ACTIONBUTTON5",' + nl + b'["keys"] = {' + nl
    record.write_bytes(data.replace(head, head + b'"V",' + nl + b'"CTRL-SHIFT-W",' + nl, 1))
    args = ["binds", "coach", "--character", f"1/{CHARACTER}", "--flavor", FLAVOR]
    done = runner.invoke(cli.app, args, terminal_width=10_000)
    assert done.exit_code == 0, (done.stdout, done.stderr)
    assert (
        "Action buttons on more than one key: 1\n"
        "  ACTIONBUTTON5 (slot 5): on 3 keys (5, V, CTRL-SHIFT-W); one is enough unless you "
        "mean to press it from each\n"
        "    Fix: keep 5 and unbind V, CTRL-SHIFT-W; if you press it from each, leave it\n"
        "Action buttons on a modifier with a movement key: 1\n"
        "  CTRL-SHIFT-W: ACTIONBUTTON5 (slot 5): with Ctrl+Shift held, W presses this instead "
        "of Move Forward\n"
        "    Fix: unbind CTRL-SHIFT-W; Action Button 5 stays on 5\n"
    ) in done.stdout
    assert "Action buttons on two or more modifiers" not in done.stdout
    rep = cli.BindsCoachReport.model_validate_json(runner.invoke(cli.app, [*args, "--json"]).stdout)
    assert [d.command for d in rep.duplicate_keys] == ["ACTIONBUTTON5"]
    assert [c.key for c in rep.movement_conflicts] == ["CTRL-SHIFT-W"]
    assert rep.layout_cannot_judge is None


def test_binds_coach_on_the_captured_record_says_no_layout_section(flavor: Path) -> None:
    args = ["binds", "coach", "--character", f"1/{CHARACTER}", "--flavor", FLAVOR]
    done = runner.invoke(cli.app, args, terminal_width=10_000)
    assert done.exit_code == 0, (done.stdout, done.stderr)
    assert "Action buttons on" not in done.stdout


def test_char_macros_marks_a_macro_on_no_bar_constructed(flavor: Path) -> None:
    """A macro the record stores (index 124) added to the character's file;
    the captured macros match none the record stores and stay unmarked."""
    from test_cli_proposal_apply import CHAR_MACROS

    macros = flavor / CHAR_MACROS
    macros.write_bytes(
        macros.read_bytes() + b'VER 3 0100000000000099 "Corruption" "134400"\r\n'
        b"#showtooltip\r\n/cast [@mouseover,harm,nodead][] Corruption\r\nEND\r\n"
    )
    args = ["char", "macros", "--character", f"1/{CHARACTER}", "--flavor", FLAVOR, "--json"]
    done = runner.invoke(cli.app, args)
    assert done.exit_code == 0, (done.stdout, done.stderr)
    rep = cli.CharMacrosReport.model_validate_json(done.stdout)
    assert [m.name for m in rep.macros if m.on_no_bar] == ["Corruption"]
    [marked] = [m for m in rep.macros if m.on_no_bar]
    assert [f.rule for f in marked.findings] == ["not-on-action-bar"]
    assert not any(m.shared_on_no_bar for m in rep.macros)


def test_char_macros_never_marks_an_account_macro_for_removal_constructed(flavor: Path) -> None:
    """An account macro the record stores (index 2, "Fear"), written into the
    account's empty macros file: it is on none of this character's bars, but
    every character of the account shares it, so it is `shared_on_no_bar`,
    never `on_no_bar`."""
    # Slot 63 shows Fear, so a macro whose body names Fear cannot be judged:
    # the stored macro and the file's are given another body (constructed).
    record = flavor / CHAR_RECORD
    body = b'"#showtooltip Fear\\n/stopcasting\\n/cast [mod,@focus,harm,nodead][@mouseover,harm,nodead][] Fear\\n"'
    data = record.read_bytes()
    assert data.count(body) == 1
    record.write_bytes(data.replace(body, b'"/sit\\n"'))
    macros = flavor / ACCOUNT_MACROS
    assert macros.read_bytes() == b""
    macros.write_bytes(FEAR)
    args = ["char", "macros", "--character", f"1/{CHARACTER}", "--flavor", FLAVOR, "--json"]
    done = runner.invoke(cli.app, args)
    assert done.exit_code == 0, (done.stdout, done.stderr)
    rep = cli.CharMacrosReport.model_validate_json(done.stdout)
    [fear] = [m for m in rep.macros if m.scope == "account"]
    assert [f.rule for f in fear.findings] == ["not-on-action-bar"]
    assert (fear.on_no_bar, fear.shared_on_no_bar) == (False, True)


# ─── the domain review of 2026-12-07 ─────────────────────────────────────────

FEAR = b'VER 3 0000000000000002 "Fear" "134400"\r\n/sit\r\nEND\r\n'


def _left_out(rec: labaddon.CharDB, commands: int, keys: int = 0) -> labaddon.CharDB:
    """The record with its bindings' left-out counts set (constructed)."""
    assert isinstance(rec, labaddon.CharDBV3) and isinstance(rec.bindings, labaddon.Bindings)
    binds = rec.bindings.model_copy(update={"commands_left_out": commands, "keys_left_out": keys})
    return rec.model_copy(update={"bindings": binds})


def test_constructed_a_bar_addons_worth_left_out_makes_no_key_free(tmp_path: Path) -> None:
    rec = _left_out(_record(tmp_path, ("ACTIONBUTTON8", "CTRL-SHIFT-1"), sole=True), 12)
    got = bindscoach.coach(None, rec, _table())
    [o] = got.modifier_overload
    assert o.fix is None
    assert o.no_fix == (
        "the bindings record left out 12 commands that are not plain names (an action-bar "
        "addon's keys), so no key can be called free"
    )
    assert bindscoach.FREE_KEY_CAVEAT not in got.caveats


@pytest.mark.parametrize(("commands", "keys"), [(1, 0), (0, 1), (11, 3)])
def test_constructed_some_left_out_says_a_free_key_may_not_be(
    tmp_path: Path, commands: int, keys: int
) -> None:
    rec = _left_out(_record(tmp_path, ("ACTIONBUTTON8", "CTRL-SHIFT-1"), sole=True), commands, keys)
    got = bindscoach.coach(None, rec, _table())
    assert got.modifier_overload[0].fix is not None
    assert bindscoach.FREE_KEY_CAVEAT in got.caveats


def test_the_real_record_left_nothing_out_and_has_no_free_key_caveat(tmp_path: Path) -> None:
    got = bindscoach.coach(None, _record(tmp_path), _table())
    assert bindscoach.FREE_KEY_CAVEAT not in got.caveats


def test_constructed_left_out_reaches_the_command(flavor: Path) -> None:
    """The CLI gives the caveat below a bar's worth left out, and no fix
    that moves a button from a bar's worth up."""
    record = flavor / CHAR_RECORD
    data = record.read_bytes()
    nl = b"\r\n" if b"\r\n" in data else b"\n"
    data = _sole(data, "ACTIONBUTTON8", "CTRL-SHIFT-1")
    at = b'["binding_set"] = 2,' + nl
    assert data.count(at) == 1
    args = ["binds", "coach", "--character", f"1/{CHARACTER}", "--flavor", FLAVOR, "--json"]
    for left, fixed in ((2, True), (20, False)):
        line = b'["commands_left_out"] = ' + str(left).encode() + b"," + nl
        record.write_bytes(data.replace(at, at + line, 1))
        done = runner.invoke(cli.app, args)
        assert done.exit_code == 0, (done.stdout, done.stderr)
        rep = cli.BindsCoachReport.model_validate_json(done.stdout)
        [o] = rep.modifier_overload
        assert (o.fix is not None) is fixed
        assert (bindscoach.FREE_KEY_CAVEAT in rep.caveats) is fixed
        if not fixed:
            assert o.no_fix is not None
            assert o.no_fix.startswith("the bindings record left out 20 commands")


def test_jump_is_a_movement_key_and_shift_space_is_never_free(tmp_path: Path) -> None:
    """JUMP is on SPACE in the real record: a table making Shift and SPACE
    the cheapest keys does not hand SHIFT-SPACE out, and an action button
    on ALT-SPACE is a movement-key finding."""
    assert "JUMP" in bindscoach.MOVEMENT_COMMANDS
    table = _table().model_copy(
        update={
            "keys": {"SPACE": 0, "NUMPAD9": 1},
            "modifiers": {"SHIFT": 0, "CTRL": 9, "ALT": 9, "META": 9},
        }
    )
    rec = _record(tmp_path, ("ACTIONBUTTON8", "CTRL-SHIFT-1"), sole=True)
    [o] = bindscoach.coach(None, rec, table).modifier_overload
    assert _changes(o.fix)[0] == ("bind", "NUMPAD9", "ACTIONBUTTON8")
    rec = _record(tmp_path, ("ACTIONBUTTON6", "ALT-SPACE"))
    [c] = bindscoach.coach(None, rec, _table()).movement_conflicts
    assert (c.key, c.movement_command) == ("ALT-SPACE", "JUMP")
    assert c.detail == "with Alt held, SPACE presses this instead of Jump"


def test_modifier_words_name_left_right_and_cmd(tmp_path: Path) -> None:
    rec = _record(tmp_path, ("ACTIONBUTTON8", "LSHIFT-RCTRL-1"), ("ACTIONBUTTON6", "META-LALT-2"))
    got = {o.key: o.detail for o in bindscoach.coach(None, rec, _table()).modifier_overload}
    assert got == {
        "LSHIFT-RCTRL-1": "needs 2 modifiers held at once (Left Shift+Right Ctrl)",
        "META-LALT-2": "needs 2 modifiers held at once (Cmd (Meta)+Left Alt)",
    }


# ─── the re-check of 2026-12-07: keys the game's bindings file holds ─────────

CLICK_LINE = b"bind SHIFT-Q CLICK BT4Button1:LeftButton\r\n"


def _without_shift_q(data: bytes) -> bytes:
    """The record with SHIFT-Q taken off its one command (constructed): a
    bar addon's click key the record does not list."""
    nl = b"\r\n" if b"\r\n" in data else b"\n"
    assert data.count(b'"SHIFT-Q",' + nl) == 1
    return data.replace(b'"SHIFT-Q",' + nl, b"", 1)


def test_constructed_a_key_the_bindings_file_binds_is_never_free(tmp_path: Path) -> None:
    """With Shift free of cost and only Q listed, SHIFT-Q is the one cheap
    key; the file the game loads binds it to an addon's button."""
    path = tmp_path / "rec" / "WowLab.lua"
    path.parent.mkdir(parents=True)
    path.write_bytes(_without_shift_q(RECORD_71139.read_bytes()))
    data = path.read_bytes()
    path.write_bytes(_sole(data, "ACTIONBUTTON8", "CTRL-SHIFT-1"))
    rec = labaddon.read_char(path, root=tmp_path)
    table = _table().model_copy(
        update={"keys": {"Q": 1}, "modifiers": {"SHIFT": 0, "CTRL": 9, "ALT": 9, "META": 9}}
    )
    # Without the file, SHIFT-Q looks free (the test bites).
    [o] = bindscoach.coach(None, rec, table).modifier_overload
    assert _changes(o.fix)[0] == ("bind", "SHIFT-Q", "ACTIONBUTTON8")
    got = bindscoach.coach(None, rec, table, file_binds={"SHIFT-Q": "CLICK BT4Button1:LeftButton"})
    [o] = got.modifier_overload
    assert o.fix is None and o.no_fix == bindscoach.NO_FREE_KEY
    assert bindscoach.FREE_KEY_ADDON_CAVEAT not in got.caveats
    # A key the file clears (NONE) stays free.
    [o] = bindscoach.coach(None, rec, table, file_binds={"SHIFT-Q": "NONE"}).modifier_overload
    assert _changes(o.fix)[0] == ("bind", "SHIFT-Q", "ACTIONBUTTON8")


def test_without_the_bindings_file_a_schema_5_record_says_a_free_key_may_not_be(
    tmp_path: Path,
) -> None:
    """Said only when a fix binds a key it calls free (CI on #852: a report
    with no such fix has nothing to warn about)."""
    rec = _record(tmp_path, ("ACTIONBUTTON8", "CTRL-SHIFT-1"), sole=True)
    got = bindscoach.coach(None, rec, _table())
    assert got.caveats == [bindscoach.FREE_KEY_ADDON_CAVEAT]
    assert "(said at the top)" not in bindscoach.FREE_KEY_ADDON_CAVEAT
    got = bindscoach.coach(None, rec, _table(), file_binds={})
    assert bindscoach.FREE_KEY_ADDON_CAVEAT not in got.caveats
    # No fix binds a key: no caveat.
    assert bindscoach.coach(None, _record(tmp_path / "plain"), _table()).caveats == []


def test_constructed_binds_coach_never_offers_a_key_the_file_binds_to_a_click(
    flavor: Path, tmp_path: Path
) -> None:
    """The command reads the character's bindings file (the one its record
    names) and leaves SHIFT-Q out; a cost table of the player's own makes
    SHIFT-Q the first cheap key."""
    from test_cli_proposal_apply import CHAR_BINDS

    record = flavor / CHAR_RECORD
    data = _without_shift_q(record.read_bytes())
    for command, key in (("ACTIONBUTTON8", "CTRL-SHIFT-1"), ("ACTIONBUTTON6", "CTRL-SHIFT-2")):
        data = _sole(data, command, key)
    record.write_bytes(data)
    costs = tmp_path / "userconfig" / "wowlab" / bindscoach.COSTS_FILE
    costs.parent.mkdir(parents=True, exist_ok=True)
    costs.write_text(
        "[coach]\nhigh_cost = 2\n[modifiers]\nSHIFT = 0\n"
        '[keys]\n"1" = 9\n"2" = 9\n"3" = 9\n"4" = 9\nBUTTON4 = 9\nBUTTON5 = 9\n',
        encoding="utf-8",
    )
    args = ["binds", "coach", "--character", f"1/{CHARACTER}", "--flavor", FLAVOR, "--json"]

    def offered() -> list[str]:
        done = runner.invoke(cli.app, args)
        assert done.exit_code == 0, (done.stdout, done.stderr)
        rep = cli.BindsCoachReport.model_validate_json(done.stdout)
        assert bindscoach.FREE_KEY_ADDON_CAVEAT not in rep.caveats
        return [
            c.key
            for o in rep.modifier_overload
            if o.fix is not None
            for c in o.fix.changes
            if c.op == "bind"
        ]

    assert "SHIFT-Q" in offered()  # the file does not bind it yet
    binds = flavor / CHAR_BINDS
    binds.write_bytes(binds.read_bytes() + CLICK_LINE)
    assert "SHIFT-Q" not in offered()


def test_constructed_a_button_on_two_bad_keys_moves_once(tmp_path: Path) -> None:
    """Action Button 8's only keys are SHIFT-W (cost 2, a modifier on a
    movement key) and CTRL-SHIFT-1 (cost 4, two modifiers): the cheaper one
    moves, the other is only unbound, and the duplicate finding defers to
    them rather than keep a key that is itself a finding."""
    data = _sole(RECORD_71139.read_bytes(), "ACTIONBUTTON8", "SHIFT-W")
    rec = _record_from(tmp_path, data, "CTRL-SHIFT-1")
    got = bindscoach.coach(None, rec, _table())
    [c] = got.movement_conflicts
    [o] = got.modifier_overload
    [d] = got.duplicate_keys
    assert _changes(c.fix) == [("bind", "BUTTON4", "ACTIONBUTTON8"), ("unbind", "SHIFT-W", None)]
    assert _changes(o.fix) == [("unbind", "CTRL-SHIFT-1", None)]
    assert o.fix is not None
    assert (
        o.fix.words == "unbind CTRL-SHIFT-1; the fix for SHIFT-W moves Action Button 8 to one key"
    )
    assert d.fix is None and d.no_fix is not None
    assert d.no_fix.startswith("every key of it is itself a finding")


def _record_from(tmp_path: Path, data: bytes, *more: str) -> labaddon.CharDB:
    """`data` with `more` keys added to Action Button 8 (constructed)."""
    nl = b"\r\n" if b"\r\n" in data else b"\n"
    head = b'["command"] = "ACTIONBUTTON8",' + nl + b'["keys"] = {' + nl
    for key in more:
        data = data.replace(head, head + b'"' + key.encode() + b'",' + nl, 1)
    path = tmp_path / "rec2" / "WowLab.lua"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return labaddon.read_char(path, root=tmp_path)
