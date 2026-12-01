"""Graders for `wowlab_core.proposal`, the proposal format and its validator
(M25-17T; implemented by M25-17).

Sources: `docs/LAB_PLAN.md` §16.5 F3 and its amendment of 2026-10-21,
ADR-0032 (and its amendment of 2026-10-21, item 2), ADR-0044, and the
ADR-0013 amendment of 2026-10-21 that makes `proposal.py` load-bearing. The
implementer activates these by deleting the `xfail` marker lines only.

What the spec fixes, and these graders hold the module to:

- A proposal is a small TOML document that names the character and lists
  changes: `bind KEY COMMAND`, `unbind KEY`, `macro set NAME body`,
  `macro add`, `macro remove`, and (ADR-0044) `patch ADDON FILE` with a
  unified diff and the file's hash before.
- It is validated against the character's own data before anything is
  planned: the key names the client accepts, the binding commands the record
  lists, spell names in the spellbook, the 255 limit with the count
  `macros check` uses, no duplicate names, balanced brackets.
- Every macro line is classified: `/run`, `/script`, `/console`, and
  `/click` on a frame the record does not list are code. A proposal that
  adds or changes a code line is refused, unless the line is byte-identical
  to one in the player's current macro.
- A patch names one installed third-party addon (never the lab-addon, never
  anything outside `Interface/AddOns/`), and its diff must apply cleanly to
  the file's current bytes; a mismatched hash is refused, not merged.
- A proposal that fails is refused with every reason, and nothing is planned.
  A proposal is data, never instructions: nothing in it is run.

The interface these graders pin (the spec leaves it open; the report of
M25-17T names it for the implementer):

    proposal.Character(name=..., binding_commands=..., spells=..., frames=...,
                       macros=...)   # keyword fields; `macros` holds
                                     # `macrocheck.SourceMacro` values
    proposal.validate(data: bytes, character, *, addons: Path | None = None)
        -> an object with
           .ok: bool
           .reasons: sequence of objects with .rule (str), .change (0-based
               index of the `[[change]]` entry, None for the whole proposal),
               .line (int | None), .detail (non-empty str)
           .changes: sequence of validated changes, each with .op (str);
               a validated `patch` change also has .after (the file's bytes
               after the patch). Empty whenever .ok is False.

`validate` never raises on any input bytes; an unreadable proposal is a
refusal like any other.

The TOML shape: a top-level `character` string ("Name-Realm", as the
character folder is named) and an array of `[[change]]` tables, each with
`op` and the fields of that op, nothing else:

    op = "bind"          key, command
    op = "unbind"        key
    op = "macro set"     name, body
    op = "macro add"     name, body, scope ("account" | "character")
    op = "macro remove"  name
    op = "patch"         addon, file, version, sha256, diff

`body` is the macro text, lines joined by LF, as `macrocheck.body_text`
gives it; `file` is relative to the addon's folder; `sha256` is the hex
digest of the file's bytes before the patch.

The reason codes (`rule`): `toml` (not readable as TOML, with its line),
`format` (readable but not this shape), `size`, `character`, `key`,
`command`, `macro-name`, `macro-body`, `macro-length`, `macro-missing`,
`duplicate-name`, `unbalanced-brackets`, `spell`, `code`, `escape`,
`patch-path`, `patch-addon`, `patch-hash`, `patch-apply`.

Fixtures. The character's data is real (L8): the lab-addon record
(`WowLab.lua`, schema 4: binding commands, keys and spellbook), the
character `macros-cache.txt` (29 macros) and `bindings-cache.wtf`, all from
the one capture `fixtures/macos-70888/` (Sandgraal-Rizzen), read with the
existing readers. No real capture holds a `/run`, `/script`, `/console` or
`/click` line or a `CLICK` binding, so the frames the record lists and the
one current macro holding a code line are constructed, and so is every
proposal (our own format), every hostile input and every addon tree; each
such test says `constructed` in its id. Nothing here reads or writes a real
install; addon trees live in `tmp_path`.
"""

from __future__ import annotations

import difflib
import hashlib
import importlib
import os
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from wowlab_core import clientlists, labaddon, macrocheck, wtfconfig

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ACCOUNT_DIR = "WTF/Account/LABACCOUNTA"
CHAR_DIR = f"{ACCOUNT_DIR}/1/Sandgraal-Rizzen"
CAPTURE = FIXTURES / "macos-70888" / "forever"
NAME = "Sandgraal-Rizzen"

# ─── the character's own data, from the real capture ─────────────────────────

_RECORD = labaddon.read_char(CAPTURE / CHAR_DIR / "SavedVariables" / "WowLab.lua")
assert isinstance(_RECORD, labaddon.CharDBV4)
COMMANDS: frozenset[str] = frozenset(b.command for b in _RECORD.bindings.list_)
_SPELL_TYPE = (_RECORD.spellbook.item_types or {})["Spell"]
SPELLS: frozenset[str] = frozenset(
    i.spell_name
    for i in _RECORD.spellbook.list_
    if i.spell_name is not None and i.type == _SPELL_TYPE
)
_CHAR_MACROS_FILE = f"{CHAR_DIR}/macros-cache.txt"
_ACCOUNT_MACROS_FILE = f"{ACCOUNT_DIR}/macros-cache.txt"
MACROS: tuple[macrocheck.SourceMacro, ...] = tuple(
    macrocheck.SourceMacro(scope=scope, file=file, macro=m)
    for scope, file in (("account", _ACCOUNT_MACROS_FILE), ("character", _CHAR_MACROS_FILE))
    for m in wtfconfig.parse_macros((CAPTURE / file).read_bytes()).macros
)
_REAL_BINDS = wtfconfig.parse_bindings((CAPTURE / CHAR_DIR / "bindings-cache.wtf").read_bytes())

# Real macros this file relies on (asserted so a fixture change is loud).
EXISTING = "zz wowlab one"  # body `/dance`
REMOVABLE = "aa wowlab two"  # body `/kneel`
assert {m.macro.name for m in MACROS} >= {EXISTING, REMOVABLE}
assert {"Shadow Bolt", "Corruption", "Immolate"} <= SPELLS
assert "Pyroblast" not in SPELLS
assert {"JUMP", "MOVEFORWARD", "ITEMTREE_OPEN"} <= COMMANDS

# Constructed: no real record lists a `CLICK` frame yet.
FRAMES: frozenset[str] = frozenset({"MyBarButton1"})

# Constructed: a current macro holding a code line, for the byte-identical rule.
CODE_MACRO = "lab run"
CODE_LINE = '/run print("hi")'
_CODE_MACRO_BYTES = (
    b'VER 3 01000000000000F0 "lab run" "134400"\r\n/run print("hi")\r\n/cast Shadow Bolt\r\nEND\r\n'
)
CODE_MACROS: tuple[macrocheck.SourceMacro, ...] = tuple(
    macrocheck.SourceMacro(scope="character", file=_CHAR_MACROS_FILE, macro=m)
    for m in wtfconfig.parse_macros(_CODE_MACRO_BYTES).macros
)


def _real_keys() -> list[str]:
    """Every key name the client wrote in the captures: the keys of every
    lab-addon record's bindings and every `bind` line of every
    `bindings-cache.wtf`."""
    keys: set[str] = set()
    for path in sorted(
        FIXTURES.glob("macos-*/forever/WTF/Account/*/1/*/SavedVariables/WowLab.lua")
    ):
        record = labaddon.read_char(path)
        section = getattr(record, "bindings", None)
        if section is not None and hasattr(section, "list_"):
            keys.update(k for b in section.list_ for k in b.keys)
    for path in sorted(FIXTURES.glob("**/bindings-cache.wtf")):
        keys.update(b.key for b in wtfconfig.parse_bindings(path.read_bytes()).bindings)
    return sorted(keys)


REAL_KEYS = _real_keys()
assert {";", "-", "CTRL--", "ALT-I", "BUTTON3", "CTRL-SHIFT-PAGEDOWN"} <= set(REAL_KEYS)


def _slash_texts(key: str) -> list[str]:
    """Every text the client's shipped slash-command list gives for the
    client command `key` (`SCRIPT` is `/run` and `/script`), in every
    language."""
    return sorted(
        {e.text for entries in clientlists.lists().slash.values() for e in entries if e.key == key}
    )


SCRIPT_TEXTS = _slash_texts("SCRIPT") + _slash_texts("CONSOLE")
CLICK_TEXTS = _slash_texts("CLICK")
assert {"/run", "/script", "/console"} <= set(SCRIPT_TEXTS)
assert "/click" in CLICK_TEXTS

# ─── helpers ─────────────────────────────────────────────────────────────────


def _module() -> Any:
    """The module under test, imported in the test body so a missing
    `proposal.py` fails each grader rather than collection."""
    return importlib.import_module("wowlab_core.proposal")


def _character(p: Any, *, extra: tuple[macrocheck.SourceMacro, ...] = ()) -> Any:
    return p.Character(
        name=NAME,
        binding_commands=COMMANDS,
        spells=SPELLS,
        frames=FRAMES,
        macros=MACROS + extra,
    )


def _q(text: str) -> str:
    """`text` as a TOML basic string."""
    out = ['"']
    for ch in text:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _doc(*changes: Mapping[str, str], character: str = NAME) -> bytes:
    parts = [f"character = {_q(character)}\n"]
    for change in changes:
        parts.append("\n[[change]]\n")
        parts.extend(f"{k} = {_q(v)}\n" for k, v in change.items())
    return "".join(parts).encode("utf-8")


def _bind(key: str, command: str) -> dict[str, str]:
    return {"op": "bind", "key": key, "command": command}


def _unbind(key: str) -> dict[str, str]:
    return {"op": "unbind", "key": key}


def _set(name: str, *lines: str) -> dict[str, str]:
    return {"op": "macro set", "name": name, "body": "\n".join(lines)}


def _add(name: str, *lines: str, scope: str = "character") -> dict[str, str]:
    return {"op": "macro add", "name": name, "body": "\n".join(lines), "scope": scope}


def _remove(name: str) -> dict[str, str]:
    return {"op": "macro remove", "name": name}


def _validate(data: bytes, *, extra: tuple[macrocheck.SourceMacro, ...] = ()) -> Any:
    p = _module()
    return p.validate(data, _character(p, extra=extra))


def _accepted(verdict: Any, ops: list[str]) -> None:
    assert list(verdict.reasons) == [], [(r.rule, r.change, r.detail) for r in verdict.reasons]
    assert verdict.ok is True
    assert [c.op for c in verdict.changes] == ops


def _refused(verdict: Any, *expected: tuple[str, int | None]) -> set[tuple[str, int | None]]:
    """Refused, nothing planned, every reason worded, and each `(rule,
    change)` in `expected` among the reasons."""
    assert verdict.ok is False
    assert list(verdict.changes) == []
    assert verdict.reasons, "a refusal with no reason"
    for r in verdict.reasons:
        assert isinstance(r.detail, str) and r.detail.strip(), r
    got = {(r.rule, r.change) for r in verdict.reasons}
    for item in expected:
        assert item in got, (item, got)
    return got


@pytest.fixture(autouse=True)
def _nothing_is_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """A proposal is data, never instructions: no grader may see a process
    started."""

    def refuse(*a: Any, **k: Any) -> Any:
        pytest.fail("the validator started a process")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    monkeypatch.setattr(os, "system", refuse)
    monkeypatch.setattr(os, "popen", refuse)
    for name in ("posix_spawn", "posix_spawnp", "execv", "execve", "execvp", "fork"):
        if hasattr(os, name):
            monkeypatch.setattr(os, name, refuse)


# ─── a valid proposal, on the real character ─────────────────────────────────


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_valid_proposal_plans_every_change_in_order_real() -> None:
    data = _doc(
        _bind("CTRL-F11", "ITEMTREE_OPEN"),
        _unbind("ALT-I"),
        _set(EXISTING, "#showtooltip Shadow Bolt", "/cast Shadow Bolt"),
        _add(
            "lab corruption",
            "#showtooltip Corruption",
            "/cast [@mouseover,harm,nodead][harm,nodead] Corruption",
        ),
        _remove(REMOVABLE),
    )
    _accepted(
        _validate(data),
        ["bind", "unbind", "macro set", "macro add", "macro remove"],
    )


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "line",
    [b for b in _REAL_BINDS.bindings if b.action in COMMANDS],
    ids=lambda b: f"real-{b.key}-{b.action}",
)
def test_every_real_bind_line_is_accepted_as_a_proposal(line: wtfconfig.Binding) -> None:
    """Each `bind` line the client wrote, whose command the record lists, is
    a valid `bind` change as it stands."""
    _accepted(_validate(_doc(_bind(line.key, line.action))), ["bind"])


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize("key", REAL_KEYS, ids=lambda k: f"real-{k}")
def test_every_key_the_client_wrote_is_accepted(key: str) -> None:
    """Every key name in the captures, `;`, `-` and `CTRL--` included, is
    one the client accepts."""
    _accepted(_validate(_doc(_bind(key, "JUMP"))), ["bind"])
    _accepted(_validate(_doc(_unbind(key))), ["unbind"])


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_spells_from_the_real_spellbook_are_accepted() -> None:
    data = _doc(
        _add(
            "lab dots",
            "#showtooltip",
            "/castsequence reset=target Corruption, Immolate",
            "/cast [mod:shift] Shadow Bolt; Corruption",
        )
    )
    _accepted(_validate(data), ["macro add"])


# ─── keys and commands ───────────────────────────────────────────────────────

HOSTILE_KEYS = [
    pytest.param("A" * 1000, id="constructed-thousand-characters"),
    pytest.param("", id="constructed-empty"),
    pytest.param("CTRL-", id="constructed-modifier-without-key"),
    pytest.param("CTRL A", id="constructed-space"),
    pytest.param('Q"', id="constructed-quote"),
    pytest.param("Q\nbind X TOGGLEGAMEMENU", id="constructed-newline-injects-a-line"),
    pytest.param("Q\r", id="constructed-carriage-return"),
    pytest.param("Q\x00", id="constructed-nul"),
    pytest.param("\t", id="constructed-tab"),
    pytest.param("|cffff0000Q|r", id="constructed-escape-sequence"),
]


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize("op", ["bind", "unbind"])
@pytest.mark.parametrize("key", HOSTILE_KEYS)
def test_a_key_the_client_does_not_accept_is_refused(op: str, key: str) -> None:
    change = _bind(key, "JUMP") if op == "bind" else _unbind(key)
    _refused(_validate(_doc(change)), ("key", 0))


HOSTILE_COMMANDS = [
    pytest.param("NOT_A_COMMAND_THE_RECORD_LISTS", id="constructed-unlisted"),
    pytest.param("JUMP; rm -rf ~", id="constructed-shell-semicolon"),
    pytest.param("JUMP && reboot", id="constructed-shell-and"),
    pytest.param("$(reboot)", id="constructed-shell-substitution"),
    pytest.param("`reboot`", id="constructed-shell-backticks"),
    pytest.param("JUMP | sh", id="constructed-shell-pipe"),
    pytest.param("JUMP > /tmp/x", id="constructed-shell-redirect"),
    pytest.param("JUMP\nbind Q TOGGLEGAMEMENU", id="constructed-newline-injects-a-line"),
    pytest.param("CLICK EvilFrame:LeftButton", id="constructed-click-on-an-unlisted-frame"),
    pytest.param('"CLICK EvilFrame:LeftButton"', id="constructed-quoted-click"),
    pytest.param("jump", id="constructed-case-variant"),
    pytest.param("", id="constructed-empty"),
]


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize("command", HOSTILE_COMMANDS)
def test_a_command_the_record_does_not_list_is_refused(command: str) -> None:
    _refused(_validate(_doc(_bind("F5", command))), ("command", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_shell_text_in_a_proposal_is_never_run_constructed(tmp_path: Path) -> None:
    """The autouse fixture fails on any process start; the marker file
    proves no shell saw the text either."""
    marker = tmp_path / "pwned"
    data = _doc(
        _bind("F5", f"$(touch {marker})"),
        _add("lab shell", f"/say `touch {marker}`"),
        character=f"{NAME}; touch {marker}",
    )
    _refused(_validate(data), ("command", 0), ("character", None))
    assert not marker.exists()


# ─── macros: length, names, duplicates, brackets, spells ─────────────────────


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "lines",
    [
        pytest.param(("/say " + "a" * 250,), id="constructed-255-one-line"),
        pytest.param(("/say " + "a" * 122, "/say " + "a" * 122), id="constructed-255-two-lines"),
    ],
)
def test_a_body_of_exactly_255_characters_is_accepted(lines: tuple[str, ...]) -> None:
    assert len("\n".join(lines)) == macrocheck.LENGTH_LIMIT
    _accepted(_validate(_doc(_add("lab long", *lines))), ["macro add"])


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "lines",
    [
        pytest.param(("/say " + "a" * 251,), id="constructed-256-one-line"),
        pytest.param(("/say " + "a" * 122, "/say " + "a" * 123), id="constructed-256-two-lines"),
        pytest.param(("/say " + "a" * 2000,), id="constructed-2005"),
    ],
)
@pytest.mark.parametrize("op", ["macro add", "macro set"])
def test_a_body_over_255_characters_is_refused(op: str, lines: tuple[str, ...]) -> None:
    assert len("\n".join(lines)) > macrocheck.LENGTH_LIMIT
    change = _add("lab long", *lines) if op == "macro add" else _set(EXISTING, *lines)
    _refused(_validate(_doc(change)), ("macro-length", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_adding_a_name_the_player_already_has_is_refused_real() -> None:
    _refused(_validate(_doc(_add(EXISTING, "/dance"))), ("duplicate-name", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_adding_one_name_twice_in_a_proposal_is_refused_constructed() -> None:
    data = _doc(_add("lab twice", "/dance"), _add("lab twice", "/kneel"))
    _refused(_validate(data), ("duplicate-name", 1))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize("op", ["macro set", "macro remove"])
def test_changing_a_macro_the_player_does_not_have_is_refused(op: str) -> None:
    change = _set("lab no such macro", "/dance") if op == "macro set" else _remove("lab nope")
    _refused(_validate(_doc(change)), ("macro-missing", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "line",
    [
        pytest.param("/cast [@mouseover,harm Shadow Bolt", id="constructed-unclosed"),
        pytest.param("/cast [harm]] Shadow Bolt", id="constructed-extra-close"),
        pytest.param("/cast [[harm] Shadow Bolt", id="constructed-nested"),
    ],
)
def test_unbalanced_brackets_are_refused(line: str) -> None:
    _refused(_validate(_doc(_add("lab brackets", line))), ("unbalanced-brackets", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "line",
    [
        pytest.param("/cast Pyroblast", id="constructed-cast"),
        pytest.param("#showtooltip Pyroblast", id="constructed-showtooltip"),
        pytest.param("/cast [harm] Shadow Bolt; Pyroblast", id="constructed-second-clause"),
        pytest.param("/castsequence reset=3 Shadow Bolt, Pyroblast", id="constructed-sequence"),
    ],
)
def test_a_spell_not_in_the_spellbook_is_refused(line: str) -> None:
    _refused(_validate(_doc(_add("lab spell", line))), ("spell", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "name",
    [
        pytest.param('lab "quoted"', id="constructed-quote"),
        pytest.param("lab\nname", id="constructed-newline"),
        pytest.param("lab\r", id="constructed-carriage-return"),
        pytest.param("lab\x00", id="constructed-nul"),
        pytest.param(
            'x" "134400"\r\n/run DeleteCursorItem()\r\nEND\r\nVER 3 0100000000000099 "y',
            id="constructed-header-injection",
        ),
    ],
)
def test_a_macro_name_that_could_break_the_file_is_refused(name: str) -> None:
    _refused(_validate(_doc(_add(name, "/dance"))), ("macro-name", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "body",
    [
        pytest.param("END", id="constructed-end-line"),
        pytest.param(
            '/dance\nEND\nVER 3 0100000000000099 "x" "134400"\n/dance',
            id="constructed-record-injection",
        ),
        pytest.param("/dance\r", id="constructed-carriage-return"),
        pytest.param("/dance\x00", id="constructed-nul"),
        pytest.param("\x1b[31m/dance", id="constructed-escape-character"),
    ],
)
@pytest.mark.parametrize("op", ["macro add", "macro set"])
def test_a_body_that_could_break_the_file_is_refused(op: str, body: str) -> None:
    change = _add("lab body", body) if op == "macro add" else _set(EXISTING, body)
    _refused(_validate(_doc(change)), ("macro-body", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "line",
    [
        pytest.param("/say |cffff0000red|r", id="constructed-colour"),
        pytest.param("/use |Hitem:6948::::::::1:::::::|h[Hearthstone]|h", id="constructed-link"),
        pytest.param(
            "/say |TInterface\\Icons\\INV_Misc_QuestionMark:0|t", id="constructed-texture"
        ),
        pytest.param("/say a || b", id="constructed-doubled"),
        pytest.param("/say one|ntwo", id="constructed-newline-escape"),
        pytest.param("/say |Kq1|k", id="constructed-protected-string"),
    ],
)
@pytest.mark.parametrize("op", ["macro add", "macro set"])
def test_a_pipe_escape_sequence_in_a_new_line_is_refused(op: str, line: str) -> None:
    change = _add("lab pipe", line) if op == "macro add" else _set(EXISTING, line)
    _refused(_validate(_doc(change)), ("escape", 0))


# ─── code lines (LAB_PLAN §16.5 amendment of 2026-10-21, ADR-0032 item 2) ────

CODE_LINES = [
    pytest.param("/run DeleteCursorItem()", id="constructed-run"),
    pytest.param('/script SendMail("x", "y", "z")', id="constructed-script"),
    pytest.param("/console scriptErrors 1", id="constructed-console"),
    pytest.param("/RUN print(1)", id="constructed-run-upper-case"),
    pytest.param("/Script print(1)", id="constructed-script-mixed-case"),
    pytest.param("  /run print(1)", id="constructed-run-indented"),
    pytest.param("/run[combat] print(1)", id="constructed-run-with-conditions"),
    pytest.param("/click EvilFrame", id="constructed-click-unlisted"),
    pytest.param("/click [mod:shift] EvilFrame", id="constructed-click-unlisted-conditions"),
    pytest.param("/click EvilFrame RightButton", id="constructed-click-unlisted-button"),
    pytest.param("/click mybarbutton1", id="constructed-click-case-variant-of-listed"),
    pytest.param("/CLICK EvilFrame", id="constructed-click-upper-case"),
]


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize("line", CODE_LINES)
@pytest.mark.parametrize("op", ["macro add", "macro set"])
def test_a_new_code_line_is_refused(op: str, line: str) -> None:
    lines = ("#showtooltip Shadow Bolt", line, "/cast Shadow Bolt")
    change = _add("lab code", *lines) if op == "macro add" else _set(EXISTING, *lines)
    _refused(_validate(_doc(change), extra=CODE_MACROS), ("code", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize("text", SCRIPT_TEXTS, ids=lambda t: f"client-list-{t}")
def test_every_client_spelling_of_run_script_and_console_is_code(text: str) -> None:
    """The client's own slash-command list (shipped, read from its interface
    code and strings) gives each command's other spellings, in every client
    language; each runs the same command, so each is code."""
    _refused(_validate(_doc(_add("lab code", f"{text} print(1)"))), ("code", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize("text", CLICK_TEXTS, ids=lambda t: f"client-list-{t}")
def test_every_client_spelling_of_click_on_an_unlisted_frame_is_code(text: str) -> None:
    _refused(_validate(_doc(_add("lab code", f"{text} EvilFrame"))), ("code", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "line",
    [
        pytest.param("/click MyBarButton1", id="constructed-listed"),
        pytest.param("/click [mod:shift] MyBarButton1", id="constructed-listed-conditions"),
        pytest.param("/click MyBarButton1 RightButton", id="constructed-listed-button"),
    ],
)
def test_click_on_a_frame_the_record_lists_is_accepted(line: str) -> None:
    _accepted(_validate(_doc(_add("lab click", line))), ["macro add"])


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "lines",
    [
        pytest.param((CODE_LINE, "/cast Corruption"), id="constructed-other-line-changed"),
        pytest.param(("#showtooltip Corruption", CODE_LINE), id="constructed-code-line-moved"),
        pytest.param(("/cast Corruption",), id="constructed-code-line-dropped"),
    ],
)
def test_a_code_line_kept_byte_for_byte_from_the_same_macro_is_accepted(
    lines: tuple[str, ...],
) -> None:
    _accepted(_validate(_doc(_set(CODE_MACRO, *lines)), extra=CODE_MACROS), ["macro set"])


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_removing_a_macro_with_a_code_line_is_accepted_constructed() -> None:
    _accepted(_validate(_doc(_remove(CODE_MACRO)), extra=CODE_MACROS), ["macro remove"])


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "change",
    [
        pytest.param(_set(CODE_MACRO, CODE_LINE + " "), id="constructed-trailing-space"),
        pytest.param(_set(CODE_MACRO, CODE_LINE.replace("/run", "/run ")), id="constructed-space"),
        pytest.param(_set(CODE_MACRO, '/run print("bye")'), id="constructed-changed"),
        pytest.param(_set(CODE_MACRO, CODE_LINE.upper()), id="constructed-case-changed"),
        pytest.param(_set(EXISTING, CODE_LINE), id="constructed-copied-from-another-macro"),
        pytest.param(_add("lab copy", CODE_LINE), id="constructed-copied-into-a-new-macro"),
    ],
)
def test_a_code_line_not_byte_identical_to_one_in_the_same_macro_is_refused(
    change: dict[str, str],
) -> None:
    _refused(_validate(_doc(change), extra=CODE_MACROS), ("code", 0))


# ─── the proposal as a whole ─────────────────────────────────────────────────


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_a_failing_proposal_gives_every_reason_and_plans_nothing_constructed() -> None:
    """One good change and four bad ones: refused, each bad change named,
    the good one not planned either."""
    data = _doc(
        _bind("F5", "JUMP"),
        _bind("A" * 1000, "JUMP"),
        _bind("F6", "JUMP; rm -rf ~"),
        _add("lab many", "/run DeleteCursorItem()", "/cast Pyroblast", "/say " + "a" * 300),
        _remove("lab nope"),
    )
    got = _refused(
        _validate(data),
        ("key", 1),
        ("command", 2),
        ("code", 3),
        ("spell", 3),
        ("macro-length", 3),
        ("macro-missing", 4),
    )
    assert not any(change == 0 for _, change in got), got


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_a_proposal_for_another_character_is_refused_constructed() -> None:
    _refused(_validate(_doc(_bind("F5", "JUMP"), character="Someone-Else")), ("character", None))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_a_toml_syntax_error_is_refused_with_its_line_constructed() -> None:
    data = b'character = "Sandgraal-Rizzen"\n[[change]]\nop = = "bind"\n'
    verdict = _validate(data)
    _refused(verdict, ("toml", None))
    assert [r.line for r in verdict.reasons if r.rule == "toml"] == [3]


FORMAT_CASES = [
    pytest.param(b"\xff\xfe\x00c\x00h", ("toml", None), id="constructed-not-utf8"),
    pytest.param(
        b'[[change]]\nop = "unbind"\nkey = "Q"\n', ("format", None), id="constructed-no-character"
    ),
    pytest.param(b"character = 5\n", ("format", None), id="constructed-character-not-text"),
    pytest.param(
        b'character = "Sandgraal-Rizzen"\nrun = "rm -rf ~"\n',
        ("format", None),
        id="constructed-unknown-top-level-key",
    ),
    pytest.param(
        b'character = "Sandgraal-Rizzen"\nchange = "bind Q JUMP"\n',
        ("format", None),
        id="constructed-change-not-a-table",
    ),
    pytest.param(
        b'character = "Sandgraal-Rizzen"\n[[change]]\nop = "exec"\ncommand = "rm -rf ~"\n',
        ("format", 0),
        id="constructed-unknown-op",
    ),
    pytest.param(
        b'character = "Sandgraal-Rizzen"\n[[change]]\nop = "run"\nbody = "print(1)"\n',
        ("format", 0),
        id="constructed-op-run",
    ),
    pytest.param(
        b'character = "Sandgraal-Rizzen"\n[[change]]\nop = "bind"\nkey = "Q"\n',
        ("format", 0),
        id="constructed-missing-field",
    ),
    pytest.param(
        b'character = "Sandgraal-Rizzen"\n[[change]]\nop = "bind"\nkey = "Q"\n'
        b'command = "JUMP"\nshell = "rm -rf ~"\n',
        ("format", 0),
        id="constructed-unknown-field",
    ),
    pytest.param(
        b'character = "Sandgraal-Rizzen"\n[[change]]\nop = "bind"\nkey = 5\ncommand = "JUMP"\n',
        ("format", 0),
        id="constructed-field-not-text",
    ),
    pytest.param(
        b'character = "Sandgraal-Rizzen"\n[[change]]\nop = "macro add"\nname = "x"\n'
        b'body = "/dance"\nscope = "global"\n',
        ("format", 0),
        id="constructed-unknown-scope",
    ),
]


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(("data", "expected"), FORMAT_CASES)
def test_a_proposal_not_in_the_format_is_refused(
    data: bytes, expected: tuple[str, int | None]
) -> None:
    _refused(_validate(data), expected)


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_a_huge_proposal_is_refused_for_its_size_constructed() -> None:
    data = _doc(_bind("F5", "JUMP")) + b'pad = "' + b"a" * (16 * 1024 * 1024) + b'"\n'
    _refused(_validate(data), ("size", None))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "data",
    [
        pytest.param(
            b'character = "Sandgraal-Rizzen"\nx = ' + b"[" * 10_000 + b"]" * 10_000 + b"\n",
            id="constructed-10000-deep-array",
        ),
        pytest.param(
            b'character = "Sandgraal-Rizzen"\nx = ' + b"{a=" * 10_000 + b"1" + b"}" * 10_000,
            id="constructed-10000-deep-table",
        ),
        pytest.param(bytes(range(256)) * 4, id="constructed-binary"),
        pytest.param(b"", id="constructed-empty"),
    ],
)
def test_unreadable_input_is_refused_and_never_raises(data: bytes) -> None:
    verdict = _validate(data)
    got = _refused(verdict)
    assert {rule for rule, _ in got} <= {"toml", "format", "size"}, got


# ─── patches of a third-party addon (ADR-0044) ───────────────────────────────

CORE = b"local addon = ...\nlocal count = 0\nfunction addon:Tick()\n  count = count + 1\nend\n"
PATCHED = CORE.replace(b"count + 1", b"count + 2")
VERSION = "1.2.3"


def _diff(old: bytes, new: bytes, name: str, new_name: str | None = None) -> str:
    return "".join(
        difflib.unified_diff(
            old.decode().splitlines(keepends=True),
            new.decode().splitlines(keepends=True),
            fromfile=f"a/{name}",
            tofile=f"b/{new_name if new_name is not None else name}",
        )
    )


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _patch(
    addon: str, file: str, *, sha: str | None = None, diff: str | None = None
) -> dict[str, str]:
    return {
        "op": "patch",
        "addon": addon,
        "file": file,
        "version": VERSION,
        "sha256": sha if sha is not None else _sha(CORE),
        "diff": diff if diff is not None else _diff(CORE, PATCHED, file),
    }


def _addon(root: Path, name: str, files: Mapping[str, bytes]) -> None:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / f"{name}.toc").write_bytes(
        f"## Title: {name}\n## Version: {VERSION}\nCore.lua\n".encode()
    )
    for file, data in files.items():
        (folder / file).write_bytes(data)


@pytest.fixture
def addons(tmp_path: Path) -> Path:
    """A constructed `Interface/AddOns`: `FooBar` (the addon patched), the
    lab-addon, and `Other`, whose `Secret.lua` holds the same bytes as
    `FooBar/Core.lua`, so a patch aimed at it has a good hash and a diff
    that applies, and only its path can be the reason it is refused."""
    root = tmp_path / "World of Warcraft" / "_flavor_" / "Interface" / "AddOns"
    _addon(root, "FooBar", {"Core.lua": CORE})
    _addon(root, labaddon.ADDON_NAME, {"Core.lua": CORE})
    _addon(root, "Other", {"Secret.lua": CORE})
    return root


def _tree(root: Path) -> dict[str, tuple[bytes, int]]:
    """Every file under `root` with its bytes and mtime, to prove nothing
    was written."""
    return {
        str(p.relative_to(root)): (p.read_bytes(), p.stat().st_mtime_ns)
        for p in sorted(root.rglob("*"))
        if p.is_file() and not p.is_symlink()
    }


def _validate_patch(addons: Path, *changes: Mapping[str, str]) -> Any:
    p = _module()
    return p.validate(_doc(*changes), _character(p), addons=addons)


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_a_patch_that_applies_is_planned_with_its_bytes_after_constructed(addons: Path) -> None:
    before = _tree(addons.parent.parent.parent)
    verdict = _validate_patch(addons, _patch("FooBar", "Core.lua"))
    _accepted(verdict, ["patch"])
    assert verdict.changes[0].after == PATCHED
    assert _tree(addons.parent.parent.parent) == before


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_a_hash_mismatch_is_refused_not_merged_constructed(addons: Path) -> None:
    """The file changed since the diff was made; the diff would still apply,
    but the hash says it is not the file the patch was written for."""
    (addons / "FooBar" / "Core.lua").write_bytes(CORE + b"-- edited since\n")
    before = _tree(addons)
    _refused(_validate_patch(addons, _patch("FooBar", "Core.lua")), ("patch-hash", 0))
    assert _tree(addons) == before


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_a_diff_that_does_not_apply_cleanly_is_refused_constructed(addons: Path) -> None:
    other = b"local x = 1\nlocal y = 2\nreturn x + y\n"
    diff = _diff(other, other.replace(b"x + y", b"x * y"), "Core.lua")
    _refused(_validate_patch(addons, _patch("FooBar", "Core.lua", diff=diff)), ("patch-apply", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "file",
    [
        pytest.param("../Other/Secret.lua", id="constructed-parent"),
        pytest.param("..\\Other\\Secret.lua", id="constructed-parent-backslash"),
        pytest.param("Sub/../../Other/Secret.lua", id="constructed-parent-inside"),
        pytest.param("../../../WTF/Config.wtf", id="constructed-out-of-addons"),
        pytest.param("/etc/passwd", id="constructed-absolute"),
        pytest.param("C:/Windows/win.ini", id="constructed-drive"),
        pytest.param("C:\\Windows\\win.ini", id="constructed-drive-backslash"),
        pytest.param("", id="constructed-empty"),
    ],
)
def test_a_patch_file_outside_the_addon_folder_is_refused(addons: Path, file: str) -> None:
    before = _tree(addons)
    _refused(_validate_patch(addons, _patch("FooBar", file)), ("patch-path", 0))
    assert _tree(addons) == before


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "addon",
    [
        pytest.param("..", id="constructed-parent"),
        pytest.param("../..", id="constructed-grandparent"),
        pytest.param("FooBar/../Other", id="constructed-separator"),
        pytest.param("FooBar\\..\\Other", id="constructed-backslash"),
        pytest.param("/tmp", id="constructed-absolute"),
        pytest.param("", id="constructed-empty"),
    ],
)
def test_an_addon_name_that_is_not_one_folder_is_refused(addons: Path, addon: str) -> None:
    _refused(_validate_patch(addons, _patch(addon, "Core.lua")), ("patch-path", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_a_diff_whose_headers_name_another_path_is_refused_constructed(addons: Path) -> None:
    diff = _diff(CORE, PATCHED, "../Other/Secret.lua")
    _refused(_validate_patch(addons, _patch("FooBar", "Core.lua", diff=diff)), ("patch-path", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_a_diff_whose_new_file_header_differs_is_refused_constructed(addons: Path) -> None:
    diff = _diff(CORE, PATCHED, "Core.lua", new_name="../../../WTF/Config.wtf")
    _refused(_validate_patch(addons, _patch("FooBar", "Core.lua", diff=diff)), ("patch-path", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_a_diff_touching_a_second_file_is_refused_constructed(addons: Path) -> None:
    toc = (addons / "FooBar" / "FooBar.toc").read_bytes()
    diff = _diff(CORE, PATCHED, "Core.lua") + _diff(toc, toc + b"Evil.lua\n", "FooBar.toc")
    _refused(_validate_patch(addons, _patch("FooBar", "Core.lua", diff=diff)), ("patch-path", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
@pytest.mark.parametrize(
    "addon",
    [
        pytest.param(labaddon.ADDON_NAME, id="constructed-lab-addon"),
        pytest.param(labaddon.ADDON_NAME.lower(), id="constructed-lab-addon-case-variant"),
        pytest.param("NotInstalled", id="constructed-not-installed"),
    ],
)
def test_the_lab_addon_or_one_not_installed_is_refused(addons: Path, addon: str) -> None:
    before = _tree(addons)
    _refused(_validate_patch(addons, _patch(addon, "Core.lua")), ("patch-addon", 0))
    assert _tree(addons) == before


def _symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError as e:  # pragma: no cover - Windows without the privilege
        pytest.skip(f"cannot make a symlink here: {e}")


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_a_file_symlinked_out_of_the_addon_is_refused_constructed(addons: Path) -> None:
    _symlink(addons / "FooBar" / "Link.lua", addons / "Other" / "Secret.lua")
    _refused(_validate_patch(addons, _patch("FooBar", "Link.lua")), ("patch-path", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_an_addon_folder_symlinked_out_of_addons_is_refused_constructed(
    addons: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    _addon(outside, "Evil", {"Core.lua": CORE})
    _symlink(addons / "Evil", outside / "Evil")
    _refused(_validate_patch(addons, _patch("Evil", "Core.lua")), ("patch-path", 0))


@pytest.mark.xfail(strict=True, reason="M25-17 not implemented")
def test_a_bad_patch_beside_good_changes_plans_nothing_constructed(addons: Path) -> None:
    verdict = _validate_patch(
        addons,
        _bind("F5", "JUMP"),
        _patch("FooBar", "Core.lua", sha=_sha(b"not the file")),
        _patch("FooBar", "../Other/Secret.lua"),
    )
    got = _refused(verdict, ("patch-hash", 1), ("patch-path", 2))
    assert not any(change == 0 for _, change in got), got
