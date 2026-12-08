"""A lone surrogate in a proposal given as text (M25-52).

A Windows terminal can hand Python an argument holding a lone surrogate
(half of a pair the console split). `surrogateescape` carries only
U+DC80..U+DCFF, the bytes a terminal could not decode, which the validator
then refuses as not UTF-8; any other lone surrogate cannot be encoded at
all. `binds coach --proposal`, `macros fix --proposal` and `char proposal
TEXT` answer it with a usage error that says where it is, never a
traceback, and write nothing.

The install and the redirections are `test_cli_proposal_apply.py`'s (the
captured launch-client tree `fixtures/macos-70888/` with the real schema-5
record from `fixtures/macos-71139/`, copied into `tmp_path`). Every
proposal here is constructed (hostile input). Nothing reads or writes a
real install.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import test_cli_proposal_apply as apply_tests
from test_cli_proposal_apply import BIND_CHANGES, _proposal, run

from wowlab_core import guard

user_data = apply_tests.user_data
idle = apply_tests.idle
flavor = apply_tests.flavor

LONE = "\ud83d"  # the first half of an emoji's surrogate pair


@pytest.mark.parametrize(
    "command",
    [("binds", "coach", "--proposal"), ("macros", "fix", "--proposal"), ("char", "proposal")],
    ids=["binds-coach", "macros-fix", "char-proposal"],
)
@pytest.mark.parametrize("json_out", [False, True], ids=["text", "json"])
def test_constructed_a_lone_surrogate_is_a_usage_error(
    flavor: Path, tmp_path: Path, command: tuple[str, ...], json_out: bool
) -> None:
    text = _proposal(tmp_path, *BIND_CHANGES).read_text(encoding="utf-8")
    at = text.index("\n") + 1
    spoiled = text[:at] + LONE + text[at:]
    before = {p: p.read_bytes() for p in flavor.rglob("*") if p.is_file()}
    args = [*command, spoiled, "--yes"] if command[0] != "char" else [*command, spoiled]
    result = run(*args, *(["--json"] if json_out else []), input="")
    assert result.exit_code == 2, (result.stdout, result.stderr, result.exception)
    assert not isinstance(result.exception, UnicodeError)
    assert "Traceback" not in result.stderr
    assert f"U+D83D at character {at + 1}" in result.stderr
    assert "give the file instead" in result.stderr
    assert {p: p.read_bytes() for p in flavor.rglob("*") if p.is_file()} == before
    assert guard.history() == ()


def test_constructed_an_undecodable_byte_still_reaches_the_validator(
    flavor: Path, tmp_path: Path
) -> None:
    """U+DC80..U+DCFF is a byte the terminal could not decode: it is kept,
    and the validator refuses the proposal as not UTF-8 (exit 1), as before."""
    text = _proposal(tmp_path, *BIND_CHANGES).read_text(encoding="utf-8")
    result = run("char", "proposal", "\udcff" + text, "--json")
    assert result.exit_code == 1, (result.stdout, result.stderr, result.exception)
    assert "U+DCFF" not in result.stderr
