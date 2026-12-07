# Probe from review of m22/07-ui-parity; reproduces the parity check taking a comment for a run and missing a run whose argv is not one literal array.
"""`scripts/gen_ui_parity.py` decides what a part of `page.js` runs with two
regular expressions over its raw text (`runs_in`). Two ways that goes wrong,
each with its positive control (constructed: the shipped script with one line
added, and the shipped lists with one command moved):

- A control that names a command its part of the page never runs passes when
  the command's array, or a button's words, are only in a `//` comment there.
- A run the page makes is not seen, so "the page runs a command no control
  lists" passes, when its argv is built (`["snap", VERIFY]`, a spread, a
  `split`) or written with single quotes.

Nothing reads or writes an install.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[4]
SCRIPT = ROOT / "scripts" / "gen_ui_parity.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_ui_parity_m22_07_probe", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gen = _load()
CREW = "  // ─── the crew book (M19-06"
UNDO = "  function undoLastChange() {\n"


def _after_title(js: str, title: str, line: str) -> str:
    start = js.index(title)
    end = js.index("\n", start) + 1
    return js[:end] + line + "\n" + js[end:]


def _crew_list_claims_sync() -> tuple[tuple[Any, ...], dict[str, str]]:
    """The Crew list control also naming `crew sync`, which the crew book's
    part of the script never runs, and its reason taken out (constructed)."""
    controls = tuple(
        dataclasses.replace(c, commands=(*c.commands, "crew sync"))
        if c.anchor == "crew-table"
        else c
        for c in gen.CONTROLS
    )
    form_only = {k: v for k, v in gen.FORM_ONLY.items() if k != "crew sync"}
    return controls, form_only


def test_positive_control_a_claimed_command_with_no_run_fails_constructed() -> None:
    page = gen.Page.shipped()
    controls, form_only = _crew_list_claims_sync()
    found = gen.problems(gen.root_command(), page, controls=controls, form_only=form_only)
    assert (
        "control Characters > Crew > Everyone in the crew book (the table): 'crew sync' is not run in 'the crew book'"
        in (found)
    )


@pytest.mark.parametrize(
    "comment",
    [
        '  // a sync, ["crew", "sync"], is never run here',
        '  // no button is found by b.textContent === "crew sync"',
    ],
)
def test_a_comment_is_not_a_run_constructed(comment: str) -> None:
    shipped = gen.Page.shipped()
    page = gen.Page(shipped.html, _after_title(shipped.js, CREW, comment))
    controls, form_only = _crew_list_claims_sync()
    found = gen.problems(gen.root_command(), page, controls=controls, form_only=form_only)
    assert found, "a command named only in a comment counted as run, so its control passed"


def test_positive_control_a_literal_unlisted_run_fails_constructed() -> None:
    shipped = gen.Page.shipped()
    js = shipped.js.replace(UNDO, '  const extra = () => runJson(["snap", "verify"], {});\n' + UNDO)
    assert gen.problems(gen.root_command(), gen.Page(shipped.html, js))


@pytest.mark.parametrize(
    "run",
    [
        '  const VERIFY = "verify";\n  const extra = () => runJson(["snap", VERIFY], {});\n',
        '  const extra = () => runJson("snap verify".split(" "), {});\n',
        "  const extra = () => runJson(['snap', 'verify'], {});\n",
    ],
)
def test_a_run_whose_argv_is_not_one_literal_array_is_seen_constructed(run: str) -> None:
    shipped = gen.Page.shipped()
    js = shipped.js.replace(UNDO, run + UNDO)
    found = gen.problems(gen.root_command(), gen.Page(shipped.html, js))
    assert found, "the page runs snap verify from Backups and no control lists it, unseen"
