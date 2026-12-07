"""`wowlab binds coach --apply` and `wowlab macros fix --apply` (M25-18,
docs/LAB_PLAN.md §16.5 F2): a proposal validated by `wowlab_core.proposal`,
planned by `proposalwrite`, written in one `guard` transaction.

The install is the captured launch-client tree (`fixtures/macos-70888/`,
build 70888) copied into `tmp_path` with its flavor folder named as its
provenance row says (`_forever_`): the character's `bindings-cache.wtf` (8
bind lines) and `macros-cache.txt` (29 macros), and the account's empty
files. The character's lab-addon record is the same character's later real
one, from `fixtures/macos-71139/` (schema 5, `binding_set` naming the
character's own set, `first_character_index` 121), copied over the 70888
schema-4 record, which cannot say which bindings file is in use
(`real-70888-record` tests keep it). Proposals are our own format, written by
the tests. A test whose id says `constructed` also changes the copied tree (a
file removed or rewritten between plan and write). Nothing here reads or
writes a real install: `WOWLAB_WOW_ROOT` points at the copy, the process
table is a fake one and the user data directory is redirected into
`tmp_path`.
"""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path
from typing import Any

import platformdirs
import psutil
import pytest
from typer.testing import CliRunner

from wowlab_core import cli, guard, install, proposalwrite, wtfconfig

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CAPTURE = FIXTURES / "macos-70888"
RECORD_71139 = (
    FIXTURES
    / "macos-71139/forever/WTF/Account/LABACCOUNTA/1/Sandgraal-Rizzen/SavedVariables/WowLab.lua"
)
FLAVOR = "_forever_"  # the provenance row's flavor folder; tests may name it (L6)
ACCOUNT = "LABACCOUNTA"
ACCOUNT_DIR = f"WTF/Account/{ACCOUNT}"
CHARACTER = "Sandgraal-Rizzen"
CHAR_DIR = f"{ACCOUNT_DIR}/1/{CHARACTER}"
CHAR_BINDS = f"{CHAR_DIR}/bindings-cache.wtf"
ACCOUNT_BINDS = f"{ACCOUNT_DIR}/bindings-cache.wtf"
CHAR_MACROS = f"{CHAR_DIR}/macros-cache.txt"
ACCOUNT_MACROS = f"{ACCOUNT_DIR}/macros-cache.txt"
CHAR_RECORD = f"{CHAR_DIR}/SavedVariables/WowLab.lua"
ONE = "010000000000001F"  # "zz wowlab one", body `/dance`, the file's last record
TWO = "0100000000000020"  # "aa wowlab two", body `/kneel`, 27th of 29

runner = CliRunner()


class FakeProcess:
    """The `psutil.Process` surface `wowlab_core.process` reads."""

    def __init__(self, pid: int, name: str, exe: str) -> None:
        self._pid, self._name, self._exe = pid, name, exe

    @property
    def pid(self) -> int:
        return self._pid

    def name(self) -> str:
        return self._name

    def exe(self) -> str:
        return self._exe

    def cmdline(self) -> list[str]:
        return [self._exe]

    def status(self) -> str:
        return "running"


def _use_table(monkeypatch: pytest.MonkeyPatch, *procs: FakeProcess) -> None:
    monkeypatch.setattr(psutil, "process_iter", lambda *a, **k: iter(procs))


@pytest.fixture(autouse=True)
def user_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    redirected = tmp_path / "userdata"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: redirected / "wowlab")
    return redirected / "wowlab"


@pytest.fixture(autouse=True)
def idle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _use_table(monkeypatch, FakeProcess(101, "python3", str(tmp_path / "elsewhere" / "python3")))


@pytest.fixture
def flavor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FLAVOR)
    shutil.copy2(RECORD_71139, root / FLAVOR / CHAR_RECORD)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.chdir(tmp_path)
    return root / FLAVOR


def _q(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def _proposal(tmp_path: Path, *changes: dict[str, str], character: str = CHARACTER) -> Path:
    parts = [f"character = {_q(character)}\n"]
    for change in changes:
        parts.append("\n[[change]]\n")
        parts.extend(f"{k} = {_q(v)}\n" for k, v in change.items())
    path = tmp_path / "proposal.toml"
    path.write_text("".join(parts), encoding="utf-8")
    return path


def run(*args: str, input: str | None = None) -> Any:
    return runner.invoke(cli.app, list(args), input=input, terminal_width=10_000)


def apply_json(*args: str, code: int = 0, input: str | None = None) -> cli.ProposalApplyReport:
    result = run(*args, "--json", input=input)
    assert result.exit_code == code, (result.stdout, result.stderr, result.exception)
    return cli.ProposalApplyReport.model_validate_json(result.stdout)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


BIND_CHANGES = (
    {"op": "bind", "key": "CTRL-F11", "command": "JUMP"},
    {"op": "unbind", "key": "ALT-I"},
)


# ─── binds coach --apply: plan, write, undo ──────────────────────────────────


def test_plan_without_yes_shows_the_plan_and_writes_nothing(flavor: Path, tmp_path: Path) -> None:
    before = (flavor / CHAR_BINDS).read_bytes()
    path = _proposal(tmp_path, *BIND_CHANGES)
    result = run("binds", "coach", "--apply", str(path), input="")
    assert result.exit_code == 1, (result.stdout, result.stderr)
    assert "CTRL-F11: no line in this file -> JUMP" in result.stdout
    assert "the character uses its own key bindings" in result.stdout
    # Clearing a key's default is unconfirmed, and said without --notes.
    assert "this may not clear the game's own default for that key" in result.stdout
    # What was and was not tested, said without --notes whenever a key changes.
    assert "Adding a key, clearing one, and the account's bindings file were not tested" in (
        result.stdout
    )
    assert "ALT-I: ITEMTREE_OPEN -> NONE" in result.stdout
    assert f"replace  {CHAR_BINDS}" in result.stdout
    assert result.stderr.endswith(f"\n{cli.CONFIRM_DECLINED}\n")
    assert (flavor / CHAR_BINDS).read_bytes() == before
    assert guard.history() == ()


def test_plan_json_names_its_pin(flavor: Path, tmp_path: Path) -> None:
    path = _proposal(tmp_path, *BIND_CHANGES)
    rep = apply_json("binds", "coach", "--apply", str(path), code=1, input="")
    assert rep.ok and rep.written is False and rep.character == f"1/{CHARACTER}"
    assert rep.bindings_file == CHAR_BINDS
    assert [(b.key, b.before, b.after) for b in rep.binds] == [
        ("CTRL-F11", [], "JUMP"),
        ("ALT-I", ["ITEMTREE_OPEN"], "NONE"),
    ]
    assert [f.path for f in rep.files] == [CHAR_BINDS]
    assert rep.files[0].before_sha256 == _sha((flavor / CHAR_BINDS).read_bytes())
    assert rep.target_sha256 and rep.fixed_sha256
    assert rep.proposal_sha256 == _sha(path.read_bytes())


def test_yes_writes_only_the_named_lines_and_undo_puts_them_back(
    flavor: Path, tmp_path: Path
) -> None:
    before = (flavor / CHAR_BINDS).read_bytes()
    account_before = (flavor / ACCOUNT_BINDS).read_bytes()
    rep = apply_json("binds", "coach", "--apply", str(_proposal(tmp_path, *BIND_CHANGES)), "--yes")
    assert rep.written is True and rep.transaction is not None
    after = (flavor / CHAR_BINDS).read_bytes()
    assert after == before.replace(b"bind ALT-I ITEMTREE_OPEN\r\n", b"bind ALT-I NONE\r\n") + (
        b"bind CTRL-F11 JUMP\r\n"
    )
    assert _sha(after) == rep.files[0].after_sha256
    assert (flavor / ACCOUNT_BINDS).read_bytes() == account_before
    (record,) = guard.history()
    assert record.id == rep.transaction
    assert record.label == f"binds coach --apply 1/{CHARACTER}"
    assert [(p.path, p.before, p.after) for p in record.paths] == [
        (CHAR_BINDS, _sha(before), _sha(after))
    ]
    undone = run("undo", "--yes")
    assert undone.exit_code == 0, (undone.stdout, undone.stderr)
    assert (flavor / CHAR_BINDS).read_bytes() == before


def test_text_run_with_yes_says_what_it_did(flavor: Path, tmp_path: Path) -> None:
    path = _proposal(tmp_path, *BIND_CHANGES)
    result = run("binds", "coach", "--apply", str(path), "--yes")
    assert result.exit_code == 0, (result.stdout, result.stderr)
    assert f"Wrote 1 file for 1/{CHARACTER}." in result.stdout
    assert "`wowlab undo` puts every file this changes back" in result.stdout


def test_refused_while_the_client_runs(
    flavor: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = (flavor / CHAR_BINDS).read_bytes()
    exe = flavor / "World of Warcraft Classic.app" / "Contents" / "MacOS" / "World of Warcraft"
    _use_table(monkeypatch, FakeProcess(7300, "World of Warcraft", str(exe)))
    result = run("binds", "coach", "--apply", str(_proposal(tmp_path, *BIND_CHANGES)), "--yes")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert "write gate" in result.stderr
    assert (flavor / CHAR_BINDS).read_bytes() == before
    assert guard.history() == ()


def test_a_proposal_that_fails_is_refused_with_every_reason(flavor: Path, tmp_path: Path) -> None:
    before = (flavor / CHAR_BINDS).read_bytes()
    path = _proposal(
        tmp_path,
        {"op": "bind", "key": "CTRL-F11", "command": "NOT_A_COMMAND"},
        {"op": "macro set", "scope": "character", "id": ONE, "body": '/run print("x")'},
        {"op": "unbind", "key": "ALT-ALT-I"},
    )
    rep = apply_json("binds", "coach", "--apply", str(path), "--yes", code=3)
    assert rep.ok is False and rep.written is False and rep.files == []
    assert {r.rule for r in rep.reasons} >= {"command", "code", "key"}
    assert rep.target_sha256 is None
    assert (flavor / CHAR_BINDS).read_bytes() == before
    assert guard.history() == ()
    text = run("binds", "coach", "--apply", str(path), "--yes")
    assert text.exit_code == 3
    assert "The proposal was refused, and nothing was planned:" in text.stdout
    assert "change 1 (command)" in text.stdout


def test_a_proposal_for_another_character_is_refused(flavor: Path, tmp_path: Path) -> None:
    path = _proposal(tmp_path, *BIND_CHANGES, character="Someone-Else")
    result = run("binds", "coach", "--apply", str(path), "--character", CHARACTER, "--yes")
    assert result.exit_code == 3
    assert "(character)" in result.stdout
    assert guard.history() == ()


def test_unreadable_proposal_is_refused_with_its_reason(flavor: Path, tmp_path: Path) -> None:
    path = tmp_path / "bad.toml"
    path.write_bytes(b"character = \n[[change")
    result = run("binds", "coach", "--apply", str(path), "--yes")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert "(toml)" in result.stdout


def test_a_missing_proposal_file_is_a_usage_error(flavor: Path, tmp_path: Path) -> None:
    result = run("binds", "coach", "--apply", str(tmp_path / "nope.toml"))
    assert result.exit_code == 2


@pytest.mark.parametrize("extra", [["--yes"], ["--expect", "a" * 64 + ":" + "b" * 64]])
def test_yes_and_expect_without_apply_are_usage_errors(flavor: Path, extra: list[str]) -> None:
    assert run("binds", "coach", *extra).exit_code == 2


def test_log_with_apply_is_a_usage_error(flavor: Path, tmp_path: Path) -> None:
    path = _proposal(tmp_path, *BIND_CHANGES)
    assert run("binds", "coach", "--apply", str(path), "--log", "x.txt").exit_code == 2


def test_nothing_to_change_writes_nothing(flavor: Path, tmp_path: Path) -> None:
    before = (flavor / CHAR_BINDS).read_bytes()
    path = _proposal(tmp_path, {"op": "bind", "key": "ALT-I", "command": "ITEMTREE_OPEN"})
    rep = apply_json("binds", "coach", "--apply", str(path), "--yes")
    assert rep.ok and rep.files == [] and rep.written is False and rep.fixed_sha256 is None
    assert (flavor / CHAR_BINDS).read_bytes() == before
    assert guard.history() == ()


def test_constructed_the_set_in_use_has_no_file_is_refused_not_guessed(
    flavor: Path, tmp_path: Path
) -> None:
    """The record names the character's own set; with its file gone the
    account's file is not written instead."""
    (flavor / CHAR_BINDS).unlink()
    account_before = (flavor / ACCOUNT_BINDS).read_bytes()
    result = run("binds", "coach", "--apply", str(_proposal(tmp_path, *BIND_CHANGES)), "--yes")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert "change one key binding in the game" in result.stderr
    assert (flavor / ACCOUNT_BINDS).read_bytes() == account_before
    assert not (flavor / CHAR_BINDS).exists()
    assert guard.history() == ()


def test_real_70888_record_cannot_say_which_bindings_file_so_binds_are_refused(
    flavor: Path, tmp_path: Path
) -> None:
    shutil.copy2(CAPTURE / "forever" / CHAR_RECORD, flavor / CHAR_RECORD)
    before = (flavor / CHAR_BINDS).read_bytes()
    result = run("binds", "coach", "--apply", str(_proposal(tmp_path, *BIND_CHANGES)), "--yes")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert "log in once on the character with the current lab-addon" in result.stderr
    assert "wowlab addon install lab" in result.stderr
    assert (flavor / CHAR_BINDS).read_bytes() == before
    assert guard.history() == ()


def test_real_70888_record_still_applies_macro_changes(flavor: Path, tmp_path: Path) -> None:
    shutil.copy2(CAPTURE / "forever" / CHAR_RECORD, flavor / CHAR_RECORD)
    path = _proposal(tmp_path, MACRO_CHANGES[0])
    rep = apply_json("macros", "fix", "--apply", str(path), "--yes")
    assert rep.written and rep.bindings_file is None


# ─── --expect, and the check under the write gate's locks ───────────────────


def test_expect_from_the_plan_lets_the_confirmed_run_write(flavor: Path, tmp_path: Path) -> None:
    path = _proposal(tmp_path, *BIND_CHANGES)
    plan = apply_json("binds", "coach", "--apply", str(path), code=1, input="")
    pin = ":".join(str(getattr(plan, f)) for f in cli.EXPECT_FIELDS[("binds", "coach")])
    done = apply_json("binds", "coach", "--apply", str(path), "--yes", f"--expect={pin}")
    assert done.written and done.fixed_sha256 == plan.fixed_sha256


@pytest.mark.parametrize("what", ["bindings", "macros", "proposal"])
def test_constructed_expect_refuses_anything_changed_after_the_plan(
    flavor: Path, tmp_path: Path, what: str
) -> None:
    path = _proposal(tmp_path, *BIND_CHANGES)
    plan = apply_json("binds", "coach", "--apply", str(path), code=1, input="")
    if what == "bindings":
        (flavor / CHAR_BINDS).write_bytes((flavor / CHAR_BINDS).read_bytes() + b"bind Z JUMP\r\n")
    elif what == "macros":
        (flavor / ACCOUNT_MACROS).write_bytes(b'VER 3 0000000000000001 " " "134400"\r\nEND\r\n')
    else:
        path.write_text(path.read_text() + "\n", encoding="utf-8")
    snapshot = (flavor / CHAR_BINDS).read_bytes()
    pin = f"{plan.target_sha256}:{plan.fixed_sha256}"
    result = run("binds", "coach", "--apply", str(path), "--yes", f"--expect={pin}")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert (flavor / CHAR_BINDS).read_bytes() == snapshot
    assert guard.history() == ()


def test_expect_not_two_sha256s_is_a_usage_error(flavor: Path, tmp_path: Path) -> None:
    path = _proposal(tmp_path, *BIND_CHANGES)
    assert run("binds", "coach", "--apply", str(path), "--yes", "--expect=abc").exit_code == 2


def test_constructed_a_file_changed_after_validation_is_rolled_back(
    flavor: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hash each file had when the proposal was checked is compared
    under the write gate's locks: a change in between is refused and the
    write rolled back."""
    real_plan = proposalwrite.plan
    changed = (flavor / CHAR_BINDS).read_bytes() + b"bind Z JUMP\r\n"

    def plan_then_change(*args: Any, **kwargs: Any) -> proposalwrite.WritePlan:
        out = real_plan(*args, **kwargs)
        (flavor / CHAR_BINDS).write_bytes(changed)
        return out

    monkeypatch.setattr(proposalwrite, "plan", plan_then_change)
    result = run("binds", "coach", "--apply", str(_proposal(tmp_path, *BIND_CHANGES)), "--yes")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert "changed after the proposal was checked" in result.stderr
    assert (flavor / CHAR_BINDS).read_bytes() == changed
    (record,) = guard.history()
    assert record.state == "rolled_back"


def test_expect_fields_name_fields_of_the_report() -> None:
    assert cli.EXPECT_FIELDS[("binds", "coach")] == ("target_sha256", "fixed_sha256")
    assert cli.EXPECT_FIELDS[("macros", "fix")] == ("target_sha256", "fixed_sha256")
    assert {"target_sha256", "fixed_sha256"} <= set(cli.ProposalApplyReport.model_fields)


# ─── macros fix --apply ──────────────────────────────────────────────────────


MACRO_CHANGES = (
    {"op": "macro set", "scope": "character", "id": ONE, "body": "/dance\n/cast Shadow Bolt"},
    {"op": "macro add", "scope": "account", "name": "lab new", "body": "/cast Corruption"},
)


def test_macros_fix_apply_writes_both_files_in_one_transaction_and_undo_restores(
    flavor: Path, tmp_path: Path
) -> None:
    char_before = (flavor / CHAR_MACROS).read_bytes()
    account_before = (flavor / ACCOUNT_MACROS).read_bytes()
    path = _proposal(tmp_path, *MACRO_CHANGES)
    plan = apply_json("macros", "fix", "--apply", str(path), code=1, input="")
    # The account's file first, then the character's; an empty file's first
    # account id is the one the captures show.
    assert [(m.op, m.scope, m.id) for m in plan.macros] == [
        ("macro add", "account", "0000000000000001"),
        ("macro set", "character", ONE),
    ]
    assert cli._APPLY_RENUMBERED not in plan.notes, "a lone macro in an empty file moves nothing"
    assert sorted(f.path for f in plan.files) == sorted([ACCOUNT_MACROS, CHAR_MACROS])
    rep = apply_json("macros", "fix", "--apply", str(path), "--yes")
    assert rep.written
    char = wtfconfig.parse_macros((flavor / CHAR_MACROS).read_bytes())
    old = wtfconfig.parse_macros(char_before)
    assert [m.macro_id for m in char.macros] == [m.macro_id for m in old.macros]
    (one,) = [m for m in char.macros if m.macro_id == ONE]
    assert one.body_lines == ("/dance", "/cast Shadow Bolt")
    assert (flavor / ACCOUNT_MACROS).read_bytes() == (
        b'VER 3 0000000000000001 "lab new" "134400"\r\n/cast Corruption\r\nEND\r\n'
    )
    (record,) = guard.history()
    assert {p.path for p in record.paths} == {ACCOUNT_MACROS, CHAR_MACROS}
    assert record.label == f"macros fix --apply 1/{CHARACTER}"
    undone = run("undo", "--yes")
    assert undone.exit_code == 0, (undone.stdout, undone.stderr)
    assert (flavor / CHAR_MACROS).read_bytes() == char_before
    assert (flavor / ACCOUNT_MACROS).read_bytes() == account_before


def test_removing_a_macro_others_follow_is_refused(flavor: Path, tmp_path: Path) -> None:
    """`aa wowlab two` is 27th of 29: removing it would move the two after
    it, and an action button holds a macro by its place."""
    before = (flavor / CHAR_MACROS).read_bytes()
    path = _proposal(tmp_path, {"op": "macro remove", "scope": "character", "id": TWO})
    result = run("macros", "fix", "--apply", str(path), "--yes")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert "delete it in the game instead" in result.stderr
    assert (flavor / CHAR_MACROS).read_bytes() == before
    assert guard.history() == ()


def test_removing_the_last_macro_is_written_and_undone(flavor: Path, tmp_path: Path) -> None:
    before = (flavor / CHAR_MACROS).read_bytes()
    path = _proposal(tmp_path, {"op": "macro remove", "scope": "character", "id": ONE})
    rep = apply_json("macros", "fix", "--apply", str(path), "--yes")
    assert rep.written
    after = wtfconfig.parse_macros((flavor / CHAR_MACROS).read_bytes())
    old = wtfconfig.parse_macros(before)
    assert [m.macro_id for m in after.macros] == [m.macro_id for m in old.macros[:-1]]
    assert run("undo", "--yes").exit_code == 0
    assert (flavor / CHAR_MACROS).read_bytes() == before


def test_a_new_macro_that_does_not_sort_last_shows_the_renumbering(
    flavor: Path, tmp_path: Path
) -> None:
    """`ab new` sorts before `zz wowlab one`: when the game next saves the
    file the new macro takes its place by name, and the caveat is printed
    without --notes."""
    path = _proposal(
        tmp_path, {"op": "macro add", "scope": "character", "name": "ab new", "body": "/sit"}
    )
    rep = apply_json("macros", "fix", "--apply", str(path), code=1, input="")
    assert cli._APPLY_RENUMBERED in rep.notes
    text = run("macros", "fix", "--apply", str(path), input="")
    assert text.exit_code == 1
    assert "A new macro can take another macro's place" in text.stdout


def test_a_removal_and_an_add_in_one_file_show_the_renumbering(
    flavor: Path, tmp_path: Path
) -> None:
    """Removing the last macro and adding one that sorts last: the new one
    takes the removed one's place, so a button that held it may show the new
    one; the plan says so (the change is written, with the caveat)."""
    path = _proposal(
        tmp_path,
        {"op": "macro remove", "scope": "character", "id": ONE},
        {"op": "macro add", "scope": "character", "name": "zzz new", "body": "/sit"},
    )
    rep = apply_json("macros", "fix", "--apply", str(path), code=1, input="")
    assert cli._APPLY_RENUMBERED in rep.notes
    text = run("macros", "fix", "--apply", str(path), input="")
    assert "A new macro can take another macro's place" in text.stdout


def test_a_new_macro_that_sorts_last_moves_nothing(flavor: Path, tmp_path: Path) -> None:
    path = _proposal(
        tmp_path, {"op": "macro add", "scope": "character", "name": "zzz new", "body": "/sit"}
    )
    rep = apply_json("macros", "fix", "--apply", str(path), code=1, input="")
    assert cli._APPLY_RENUMBERED not in rep.notes


def test_adding_past_the_character_limit_is_refused(flavor: Path, tmp_path: Path) -> None:
    before = (flavor / CHAR_MACROS).read_bytes()
    adds = [
        {"op": "macro add", "scope": "character", "name": f"zz {i}", "body": "/sit"}
        for i in range(2)
    ]
    result = run("macros", "fix", "--apply", str(_proposal(tmp_path, *adds)), "--yes")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert "at most 30 character macros" in result.stderr
    assert (flavor / CHAR_MACROS).read_bytes() == before


def test_macros_fix_apply_plan_text(flavor: Path, tmp_path: Path) -> None:
    path = _proposal(tmp_path, MACRO_CHANGES[0])
    result = run("macros", "fix", "--apply", str(path), input="")
    assert result.exit_code == 1, (result.stdout, result.stderr)
    assert f'change character macro {ONE} "zz wowlab one" in {CHAR_MACROS}' in result.stdout
    assert "      /cast Shadow Bolt" in result.stdout
    assert result.stderr.endswith(f"\n{cli.CONFIRM_DECLINED}\n")


def test_macros_fix_apply_refuses_a_new_code_line(flavor: Path, tmp_path: Path) -> None:
    before = (flavor / CHAR_MACROS).read_bytes()
    path = _proposal(
        tmp_path, {"op": "macro add", "scope": "character", "name": "x", "body": "/console x 1"}
    )
    rep = apply_json("macros", "fix", "--apply", str(path), "--yes", code=3)
    assert [r.rule for r in rep.reasons] == ["code"]
    assert (flavor / CHAR_MACROS).read_bytes() == before


def test_macros_fix_without_apply_is_unchanged(flavor: Path) -> None:
    result = run("macros", "fix", "--character", CHARACTER, "--json")
    assert result.exit_code == 0
    rep = cli.MacrosFixReport.model_validate_json(result.stdout)
    assert rep.fixes == [] and rep.written is False


def test_constructed_a_patch_is_not_applied_here(flavor: Path, tmp_path: Path) -> None:
    path = _proposal(
        tmp_path,
        {
            "op": "patch",
            "addon": "Questie",
            "file": "Questie.lua",
            "version": "1",
            "sha256": "0" * 64,
            "diff": "--- a/Questie.lua\n+++ b/Questie.lua\n",
        },
    )
    rep = apply_json("binds", "coach", "--apply", str(path), "--yes", code=3)
    assert rep.ok is False and rep.files == []
    assert guard.history() == ()


# ─── proposalwrite ───────────────────────────────────────────────────────────


def test_new_ids_follow_the_highest_in_the_file() -> None:
    data = (CAPTURE / "forever" / CHAR_MACROS).read_bytes()
    doc = wtfconfig.parse_macros(data)
    top = max(int(m.macro_id, 16) for m in doc.macros)
    from wowlab_core import proposal

    adds = [
        proposal.MacroAddChange(scope="character", name="a", body="/sit"),
        proposal.MacroAddChange(scope="character", name="b", body=""),
    ]
    plan = proposalwrite.plan(
        adds,
        bindings=None,
        macros={"character": proposalwrite.FileRead(path=CHAR_MACROS, data=data)},
        # Constructed limit: the real file holds 29 of the set's 30.
        limits={"character": 31},
    )
    assert [m.id for m in plan.macros] == [f"{top + 1:016X}", f"{top + 2:016X}"]
    assert plan.renumbered == [CHAR_MACROS], "`a` sorts before the file's named macros"
    (written,) = plan.files
    assert written.data.startswith(data)


def test_account_limit_comes_from_the_record_and_is_enforced() -> None:
    from wowlab_core import proposal

    adds = [proposal.MacroAddChange(scope="account", name=f"m{i}", body="") for i in range(3)]
    reads = {"account": proposalwrite.FileRead(path=ACCOUNT_MACROS, data=b"")}
    with pytest.raises(proposalwrite.PlanError, match="at most 2 account macros"):
        proposalwrite.plan(adds, bindings=None, macros=reads, limits={"account": 2})
    plan = proposalwrite.plan(adds[:2], bindings=None, macros=reads, limits={"account": 2})
    assert [m.id for m in plan.macros] == ["0000000000000001", "0000000000000002"]
    # The CLI reads the account's limit from the record's macro section.
    from wowlab_core import labaddon

    rec = labaddon.read_char(RECORD_71139)
    assert cli._apply_macro_limits(rec) == {"account": 120}
    old = labaddon.read_char(CAPTURE / "forever" / CHAR_RECORD)
    assert cli._apply_macro_limits(old) == {"account": 120}  # the candidate numbering's


# ─── the UI never reads a proposal file (security review) ────────────────────


@pytest.mark.parametrize("path", [("binds", "coach"), ("macros", "fix")])
def test_the_ui_refuses_apply(path: tuple[str, ...]) -> None:
    import typer

    from wowlab_core import ui

    leaves = ui._read_tree(typer.main.get_command(cli.app))
    leaf = leaves[path]
    with pytest.raises(ui._RefusedError) as refused:
        ui._build(leaf, {"apply": "/etc/hosts"})
    assert refused.value.status == 403
    (param,) = [p for p in ui._describe(leaf)["params"] if p["name"] == "apply"]
    assert param["refused"] == "from the UI a proposal file is not read"
    # Positive control: the same leaf builds without --apply.
    ui._build(leaf, {})
