"""`make test-parser` runs the talent-string and share-string decoders' tests (M25-52).

`make test-parser` is the gate for a format parser (AGENTS.md). It ran
`-m parser lab/core/tests/parser` only, so `test_talentstring.py` (the
loadout-string decoder) and `test_sharestring.py` (addon share strings),
which sit beside their modules' other tests, were never in it. These checks
read the Makefile and the two test files as text: the files are on the
target's paths, and every test in them carries the `parser` marker.
"""

from __future__ import annotations

import ast
import re
import shlex
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NAMED = ("lab/core/tests/test_talentstring.py", "lab/core/tests/test_sharestring.py")


def _makefile() -> str:
    return (ROOT / "Makefile").read_text(encoding="utf-8")


def _parser_paths() -> list[str]:
    """The paths `make test-parser`'s pytest collects, variables expanded."""
    text = _makefile()
    lines = text.splitlines()
    (start,) = [i for i, line in enumerate(lines) if line.startswith("test-parser:")]
    (command,) = [line[1:] for line in lines[start + 1 : start + 2] if line.startswith("\t")]

    def expand(word: str) -> list[str]:
        named = re.fullmatch(r"\$\((\w+)\)", word)
        if named is None:
            return [word]
        found = re.search(rf"^{named.group(1)}\s*:?=\s*(.*)$", text, re.MULTILINE)
        assert found, f"the Makefile defines {named.group(1)}"
        return [w for part in shlex.split(found.group(1)) for w in expand(part)]

    words = shlex.split(command)
    args = words[words.index("pytest") + 1 :]
    assert args[:2] == ["-m", "parser"], command
    return [p for w in args[2:] for p in expand(w)]


def test_the_parser_directory_stays_on_the_target() -> None:
    assert "lab/core/tests/parser" in _parser_paths()


@pytest.mark.parametrize("path", NAMED)
def test_the_decoder_tests_are_on_the_target_and_marked(path: str) -> None:
    assert path in _parser_paths()
    tree = ast.parse((ROOT / path).read_bytes(), filename=path)
    marks = [
        ast.unparse(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets)
    ]
    assert marks == ["pytest.mark.parser"], marks
