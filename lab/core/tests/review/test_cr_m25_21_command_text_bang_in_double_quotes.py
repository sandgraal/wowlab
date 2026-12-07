# Probe from review of m25/21-addons-table; reproduces `addonsQuote` putting `!` inside double quotes, which an interactive bash or zsh history-expands ("event not found").
"""The Addons page shows the whole terminal command for a plan too long to
show (`addonsCommandText`), quoting each value with `addonsQuote`: bare
when plain, else in double quotes with `"`, `\\`, `$` and `` ` `` escaped.
An interactive bash or zsh (macOS's default shell) also expands `!` inside
double quotes, and addon folders named `!BugGrabber`, `!Swatter` or
`!KalielsTracker` are common: the shown command fails with "event not
found" when pasted. Single quotes (with `'` as `'\\''`) suppress both.

Each value is quoted by the page's own `addonsQuote`, under Node, then
typed into an interactive `bash --norc -i` as `printf '[%s]\\n' <quoted>`;
the shell must print the value back unchanged. The other values are the
positive control (they already round-trip). Constructed (L8) values only;
nothing reads or writes an install.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from wowlab_core import ui

_SCRIPT = Path(ui.__file__).resolve().parent / "templates" / "page.js"

CONTROL = [
    'a"b',
    "a\\b",
    "a$HOME",
    "a`id`",
    "Kel'Thuzad/Labchard",
    "Area 52/Labchard",
    "90000001#6",
    "_classic_beta_",
]
BANG = ["!BugGrabber", "Foo!bar"]


def _quote(values: list[str], tmp_path: Path) -> list[str]:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH")
    text = _SCRIPT.read_text(encoding="utf-8")
    m = re.search(r"  function addonsQuote\(value\) \{\n.*?\n  \}\n", text, re.S)
    assert m, "addonsQuote not found"
    js = tmp_path / "quote.js"
    js.write_text(
        m.group(0) + f"console.log(JSON.stringify({json.dumps(values)}.map(addonsQuote)));\n",
        encoding="utf-8",
    )
    out = subprocess.run([node, str(js)], capture_output=True, text=True, check=True).stdout
    quoted: list[str] = json.loads(out)
    return quoted


def _echo(quoted: str) -> str:
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("bash is not on PATH")
    run = subprocess.run(
        [bash, "--norc", "--noprofile", "-i"],
        input=f"printf '[%s]\\n' {quoted}\nexit\n",
        capture_output=True,
        text=True,
        timeout=30,
    )
    found = re.findall(r"^\[(.*)\]$", run.stdout, re.M)
    return found[0] if found else "<nothing printed: " + run.stderr.strip()[-200:] + ">"


@pytest.mark.parametrize("value", CONTROL)
def test_a_value_round_trips_through_an_interactive_shell_positive_control(
    value: str, tmp_path: Path
) -> None:
    [quoted] = _quote([value], tmp_path)
    assert _echo(quoted) == value


@pytest.mark.parametrize("value", BANG)
def test_a_name_with_a_bang_round_trips_through_an_interactive_shell(
    value: str, tmp_path: Path
) -> None:
    [quoted] = _quote([value], tmp_path)
    assert _echo(quoted) == value, quoted
