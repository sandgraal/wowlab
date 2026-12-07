"""`wowlab binds coach --proposal TEXT` and `wowlab macros fix --proposal
TEXT` (M25-19): the proposal `--apply PROPOSAL` reads from a file, given as
text instead, for `wowlab ui` (which never reads a proposal file) and for
scripts. It is checked, planned, pinned and written exactly as the file
form is: these tests run both forms side by side on the same proposal.

The install, the record and the redirections are those of
`test_cli_proposal_apply.py` (the captured launch-client tree
`fixtures/macos-70888/` with the later real schema-5 record from
`fixtures/macos-71139/`, in `tmp_path`). Proposals are our own format,
written by the tests; a test whose id says `constructed` also changes a
proposal's text between a plan and its confirmed run, or sends text over the
size limit. Nothing here reads or writes a real install.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import test_cli_proposal_apply as apply_tests
from test_cli_proposal_apply import (
    BIND_CHANGES,
    CAPTURE,
    CHAR_BINDS,
    CHAR_MACROS,
    CHAR_RECORD,
    CHARACTER,
    MACRO_CHANGES,
    _proposal,
    _sha,
    apply_json,
    run,
)

from wowlab_core import cli, guard, proposal

user_data = apply_tests.user_data
idle = apply_tests.idle
flavor = apply_tests.flavor


def _text(tmp_path: Path, *changes: dict[str, str], character: str = CHARACTER) -> str:
    """The proposal `_proposal` writes, as the text `--proposal` takes."""
    return _proposal(tmp_path, *changes, character=character).read_text(encoding="utf-8")


def test_the_text_plan_is_the_file_plan(flavor: Path, tmp_path: Path) -> None:
    """Same proposal, same report: the pin, the plan and the proposal's hash."""
    path = _proposal(tmp_path, *BIND_CHANGES)
    text = path.read_text(encoding="utf-8")
    from_file = apply_json("binds", "coach", "--apply", str(path), code=1, input="")
    from_text = apply_json("binds", "coach", "--proposal", text, code=1, input="")
    assert from_text == from_file
    assert from_text.proposal_sha256 == _sha(text.encode("utf-8"))
    assert from_text.target_sha256 and from_text.fixed_sha256
    # The text output is the file form's too, and ends as the UI's plan run reads it.
    said = run("binds", "coach", "--proposal", text, input="")
    assert said.exit_code == 1
    assert said.stdout == run("binds", "coach", "--apply", str(path), input="").stdout
    assert "ALT-I: ITEMTREE_OPEN -> NONE" in said.stdout
    assert said.stderr.endswith(f"\n{cli.CONFIRM_DECLINED}\n")
    assert guard.history() == ()


def test_yes_writes_and_undo_puts_it_back(flavor: Path, tmp_path: Path) -> None:
    before = (flavor / CHAR_BINDS).read_bytes()
    rep = apply_json("binds", "coach", "--proposal", _text(tmp_path, *BIND_CHANGES), "--yes")
    assert rep.written is True and rep.transaction is not None
    assert (flavor / CHAR_BINDS).read_bytes() == before.replace(
        b"bind ALT-I ITEMTREE_OPEN\r\n", b"bind ALT-I NONE\r\n"
    ) + (b"bind CTRL-F11 JUMP\r\n")
    (record,) = guard.history()
    assert record.label == f"binds coach --proposal 1/{CHARACTER}"
    undone = run("undo", "--yes")
    assert undone.exit_code == 0, (undone.stdout, undone.stderr)
    assert (flavor / CHAR_BINDS).read_bytes() == before


def test_the_pin_of_the_planned_text_lets_its_confirmed_run_write(
    flavor: Path, tmp_path: Path
) -> None:
    text = _text(tmp_path, *BIND_CHANGES)
    plan = apply_json("binds", "coach", "--proposal", text, code=1, input="")
    pin = ":".join(str(getattr(plan, f)) for f in cli.EXPECT_FIELDS[("binds", "coach")])
    done = apply_json("binds", "coach", "--proposal", text, "--yes", f"--expect={pin}")
    assert done.written and done.fixed_sha256 == plan.fixed_sha256


@pytest.mark.parametrize("change", ["one more byte", "another change"])
def test_constructed_other_text_than_the_planned_is_refused_by_the_pin(
    flavor: Path, tmp_path: Path, change: str
) -> None:
    """`target_sha256` covers the proposal's own bytes: a confirmed run with
    any other text than the plan's is refused, exit 3, nothing written."""
    text = _text(tmp_path, *BIND_CHANGES)
    plan = apply_json("binds", "coach", "--proposal", text, code=1, input="")
    if change == "one more byte":
        other = text + "\n"
    else:
        other = _text(tmp_path, {"op": "bind", "key": "CTRL-F11", "command": "JUMP"})
    before = (flavor / CHAR_BINDS).read_bytes()
    pin = f"{plan.target_sha256}:{plan.fixed_sha256}"
    result = run("binds", "coach", "--proposal", other, "--yes", f"--expect={pin}")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert "changed after the plan was made" in result.stderr
    assert (flavor / CHAR_BINDS).read_bytes() == before
    assert guard.history() == ()


def test_a_refused_text_proposal_lists_every_reason(flavor: Path, tmp_path: Path) -> None:
    text = _text(
        tmp_path,
        {"op": "bind", "key": "CTRL-F11", "command": "NOT_A_COMMAND"},
        {"op": "unbind", "key": "ALT-ALT-I"},
    )
    rep = apply_json("binds", "coach", "--proposal", text, "--yes", code=3)
    assert rep.ok is False and rep.written is False
    assert {r.rule for r in rep.reasons} >= {"command", "key"}
    said = run("binds", "coach", "--proposal", text, "--yes")
    assert said.exit_code == 3
    assert "The proposal was refused, and nothing was planned:" in said.stdout
    # The file form names its file; the text has none.
    assert "the proposal was refused (2 reasons); nothing was written" in said.stderr
    assert guard.history() == ()


def test_constructed_text_over_the_size_limit_is_refused_for_its_size(
    flavor: Path, tmp_path: Path
) -> None:
    text = _text(tmp_path, *BIND_CHANGES) + "#" * proposal.MAX_BYTES
    rep = apply_json("binds", "coach", "--proposal", text, "--yes", code=3)
    assert [r.rule for r in rep.reasons] == ["size"]
    assert rep.written is False and guard.history() == ()


def test_text_that_is_not_utf8_is_refused_not_replaced(flavor: Path, tmp_path: Path) -> None:
    """As `char proposal TEXT`: bytes the terminal could not decode reach
    the validator as they are (a lone surrogate here), never replaced."""
    text = _text(tmp_path, *BIND_CHANGES) + "# \udcff\n"
    rep = apply_json("binds", "coach", "--proposal", text, "--yes", code=3)
    assert "toml" in {r.rule for r in rep.reasons}
    assert guard.history() == ()


def test_apply_and_proposal_together_is_a_usage_error(flavor: Path, tmp_path: Path) -> None:
    path = _proposal(tmp_path, *BIND_CHANGES)
    for command in (("binds", "coach"), ("macros", "fix")):
        result = run(*command, "--apply", str(path), "--proposal", path.read_text())
        assert result.exit_code == 2, (result.stdout, result.stderr)
        assert "give the proposal once: --apply PROPOSAL or --proposal TEXT" in result.stderr


def test_log_with_proposal_is_a_usage_error(flavor: Path, tmp_path: Path) -> None:
    result = run("binds", "coach", "--proposal", _text(tmp_path, *BIND_CHANGES), "--log", "x")
    assert result.exit_code == 2
    assert "--log does not go with --apply or --proposal" in result.stderr


def test_yes_without_a_proposal_names_both_forms(flavor: Path) -> None:
    result = run("binds", "coach", "--yes")
    assert result.exit_code == 2
    assert "--yes and --expect go with --apply PROPOSAL or --proposal TEXT" in result.stderr


def test_macros_fix_proposal_is_macros_fix_apply(flavor: Path, tmp_path: Path) -> None:
    path = _proposal(tmp_path, *MACRO_CHANGES)
    text = path.read_text(encoding="utf-8")
    from_file = apply_json("macros", "fix", "--apply", str(path), code=1, input="")
    from_text = apply_json("macros", "fix", "--proposal", text, code=1, input="")
    assert from_text == from_file
    before = (flavor / CHAR_MACROS).read_bytes()
    pin = f"{from_text.target_sha256}:{from_text.fixed_sha256}"
    done = apply_json("macros", "fix", "--proposal", text, "--yes", f"--expect={pin}")
    assert done.written and (flavor / CHAR_MACROS).read_bytes() != before
    (record,) = guard.history()
    assert record.label == f"macros fix --proposal 1/{CHARACTER}"
    undone = run("undo", "--yes")
    assert undone.exit_code == 0, (undone.stdout, undone.stderr)
    assert (flavor / CHAR_MACROS).read_bytes() == before


def test_macros_fix_without_either_is_unchanged(flavor: Path) -> None:
    result = run("macros", "fix", "--json", input="")
    assert result.exit_code in (0, 1), (result.stdout, result.stderr)
    assert "proposal_sha256" not in result.stdout


# ─── char binds names the bindings file in use (M25-19 code review) ──────────


def test_char_binds_names_the_bindings_file_the_record_says_is_in_use(flavor: Path) -> None:
    """The schema-5 record of the 71139 capture names the character's own
    set: `char binds --json` says so, the same choice `binds coach --apply`
    makes for the file it writes."""
    result = run("char", "binds", "--character", CHARACTER, "--json")
    assert result.exit_code == 0, (result.stdout, result.stderr)
    report = cli.CharBindsReport.model_validate_json(result.stdout)
    assert report.bindings_in_use == "character"
    assert cli.BINDINGS_IN_USE_WORDS["character"] == "the character uses its own key bindings"


def test_char_binds_says_null_when_the_record_cannot_tell(flavor: Path) -> None:
    """The 70888 capture's own schema-4 record has no binding set: nothing
    is guessed."""
    shutil.copy2(CAPTURE / "forever" / CHAR_RECORD, flavor / CHAR_RECORD)
    result = run("char", "binds", "--character", CHARACTER, "--json")
    assert result.exit_code == 0, (result.stdout, result.stderr)
    assert cli.CharBindsReport.model_validate_json(result.stdout).bindings_in_use is None
