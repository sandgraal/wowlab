"""Grades for `scripts/gen_ui_parity.py` and the page it writes (M22-07).

`docs/UI_PARITY.md` is the committed list of every `wowlab` command and
option and every control of `wowlab ui` that runs one. These tests fail when
it is stale, when a command has no control and no written reason for having
none, when a control names a command its part of the page never runs, and
when the page runs a command no control lists. `lab/core/tests/test_ui_parity.py`
still proves that the Commands form reaches every command the server offers;
this file adds the controls beside it.

The tree here is the real app, walked again independently of the script so
a command the script skips is caught, not agreed with. Inputs named
`constructed` are a dummy command added to the tree, or the page's script
with a line added or a name changed, each to show a check can fail.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Annotated, Any

import pytest
import typer

from wowlab_core import cli, ui

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "gen_ui_parity.py"
PAGE = ROOT / "docs" / "UI_PARITY.md"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gen_ui_parity", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


gen = _load()


def _tree() -> Any:
    return typer.main.get_command(cli.app)


def _walk(cmd: Any, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], Any]]:
    if hasattr(cmd, "commands"):
        for name in sorted(cmd.commands):
            yield from _walk(cmd.commands[name], (*path, name))
    else:
        yield path, cmd


def _with_dummy() -> Any:
    """The real tree with one read command no UI code has seen (constructed)."""
    extra = typer.Typer()

    @extra.command("reach-dummy")
    def reach_dummy(
        level: Annotated[int, typer.Option("--level")] = 1,
        json_out: Annotated[bool, typer.Option("--json")] = False,
    ) -> None:
        """A dummy read command."""

    tree = _tree()
    tree.add_command(typer.main.get_command(extra), "reach-dummy")
    return tree


@pytest.fixture(scope="module")
def page() -> Any:
    return gen.Page.shipped()


def _problems(page: Any, tree: Any = None, **change: Any) -> list[str]:
    result: list[str] = gen.problems(_tree() if tree is None else tree, page, **change)
    return result


# ─── the committed lists ─────────────────────────────────────────────────────


def test_the_committed_page_is_current() -> None:
    ok, diff = gen.check(PAGE, gen.render(_tree()))
    assert ok, (
        f"{PAGE} is stale: run uv run python scripts/gen_ui_parity.py --out docs/UI_PARITY.md\n{diff}"
    )


def test_the_lists_hold_to_the_tree_and_the_page(page: Any) -> None:
    assert _problems(page) == []


def test_the_script_checks_and_writes(tmp_path: Path) -> None:
    out = tmp_path / "parity.md"
    assert gen.main(["--out", str(out)]) == 0
    assert out.read_bytes() == PAGE.read_bytes()
    assert gen.main(["--check", str(out)]) == 0
    out.write_text(out.read_text(encoding="utf-8") + "stale\n", encoding="utf-8")
    assert gen.main(["--check", str(out)]) == 1


def test_every_command_and_option_is_on_the_page_once() -> None:
    """Walked here with Click alone: every leaf has one row, which names
    every parameter the leaf declares, hidden ones included."""
    text = PAGE.read_text(encoding="utf-8")
    rows = {
        line.split(" | ")[0].removeprefix("| ").strip("`"): line
        for line in text.splitlines()
        if line.startswith("| `")
    }
    leaves = dict(_walk(_tree()))
    assert len(rows) == len(leaves)
    for path, cmd in leaves.items():
        row = rows[" ".join(path)]
        for param in cmd.params:
            if param.param_type_name == "argument":
                assert f"`{str(param.name).upper()}`" in row, (path, param.name)
            else:
                assert any(f"`{o}`" in row for o in param.opts), (path, param.opts)


def test_every_command_the_server_refuses_quotes_its_reason() -> None:
    text = PAGE.read_text(encoding="utf-8")
    refused = {p: leaf.excluded for p, leaf in ui._read_tree(_tree()).items() if leaf.excluded}
    # The owner's rulings on commands that stay on the command line.
    assert {
        ("ui",),
        ("snap", "rm"),
        ("snap", "export"),
        ("blizzard", "login"),
        ("blizzard", "logout"),
    } <= set(refused)
    for path, reason in refused.items():
        row = next(line for line in text.splitlines() if line.startswith(f"| `{' '.join(path)}` |"))
        assert row.endswith(f"| Command line only: {reason} |"), row
        assert " ".join(path) not in gen.FORM_ONLY


def test_every_offered_command_has_a_control_or_a_reason() -> None:
    leaves = ui._read_tree(_tree())
    controlled = {c for control in gen.CONTROLS for c in control.commands}
    for path, leaf in leaves.items():
        name = " ".join(path)
        if leaf.excluded is None:
            assert (name in controlled) != (name in gen.FORM_ONLY), name
            assert name in controlled or gen.FORM_ONLY[name].strip(), name


def test_undo_has_a_control_on_backups() -> None:
    # M25-02: the install dialog's Undo runs `undo` too, for its own install.
    controls = {(c.where, c.anchor) for c in gen.CONTROLS if "undo" in c.commands}
    assert controls == {
        ("Backups", "backup-undo"),
        ("Characters > All characters", "Install the wowlab addon"),
    }


# ─── each check can fail ─────────────────────────────────────────────────────


def test_a_new_command_with_no_control_and_no_reason_fails_constructed(page: Any) -> None:
    assert _problems(page, _with_dummy()) == [
        "'reach-dummy' has no control in the UI and no reason in FORM_ONLY: "
        "add a control to the page and to CONTROLS in scripts/gen_ui_parity.py, "
        "or say in FORM_ONLY why it has none"
    ]


def test_a_new_command_with_a_written_reason_passes_constructed(page: Any) -> None:
    reasons = {**gen.FORM_ONLY, "reach-dummy": "a dummy with no panel"}
    assert _problems(page, _with_dummy(), form_only=reasons) == []


def test_a_new_command_with_an_empty_reason_fails_constructed(page: Any) -> None:
    reasons = {**gen.FORM_ONLY, "reach-dummy": "  "}
    assert _problems(page, _with_dummy(), form_only=reasons) == [
        "FORM_ONLY 'reach-dummy': no written reason"
    ]


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("no such", "FORM_ONLY 'no such': not a command"),
        ("char gear", "FORM_ONLY 'char gear': it has a control, so it needs no reason"),
        ("snap rm", "FORM_ONLY 'snap rm': the server refuses it, for its own reason"),
    ],
)
def test_a_reason_that_is_not_needed_fails(page: Any, command: str, expected: str) -> None:
    assert _problems(page, form_only={**gen.FORM_ONLY, command: "some reason"}) == [expected]


def _swap(name: str, **change: Any) -> tuple[Any, ...]:
    return tuple(
        dataclasses.replace(c, **change) if c.name == name and c.where == "Backups" else c
        for c in gen.CONTROLS
    )


def test_a_control_whose_element_is_gone_fails(page: Any) -> None:
    controls = _swap("Undo the last change… (opens its form)", anchor="backup-gone")
    assert _problems(page, controls=controls) == [
        "control Backups > Undo the last change… (opens its form): its element 'backup-gone' is not in the page"
    ]


def test_a_control_naming_a_command_its_part_never_runs_fails(page: Any) -> None:
    controls = _swap("Take a backup now", commands=("snap create", "snap diff", "snap gc"))
    found = _problems(
        page,
        controls=controls,
        form_only={k: v for k, v in gen.FORM_ONLY.items() if k != "snap gc"},
    )
    assert found == [
        "control Backups > Take a backup now: 'snap gc' is not run in 'backups on the Account tab'"
    ]


def test_a_control_naming_no_command_or_a_refused_one_fails(page: Any) -> None:
    controls = _swap("Take a backup now", commands=("snap create", "snap diff", "snap nothing"))
    assert _problems(page, controls=controls) == [
        "control Backups > Take a backup now: 'snap nothing' is not a command"
    ]
    controls = _swap("Take a backup now", commands=("snap create", "snap diff", "snap rm"))
    found = _problems(page, controls=controls)
    assert "control Backups > Take a backup now: 'snap rm' is refused by the server" in found


@pytest.mark.parametrize(("section", "count"), [("no such part", 0), ("the", None)])
def test_a_section_that_is_not_one_part_fails(page: Any, section: str, count: int | None) -> None:
    controls = _swap("Take a backup now", section=section)
    found = _problems(page, controls=controls)
    parts = [t for t, _ in gen.sections(page.js) if t.startswith(section)]
    assert len(parts) != 1 and (count is None or len(parts) == count)
    assert (
        f"control Backups > Take a backup now: {len(parts)} parts of page.js start {section!r}, not one"
    ) in found


def test_a_control_run_from_two_parts_needs_both(page: Any) -> None:
    """The crew book's rate, note and forget are run from two parts of the
    script; naming only one leaves the other's runs unlisted."""
    [control] = [c for c in gen.CONTROLS if c.name == "Rate, note, forget"]
    assert len(control.parts) == 2
    one = tuple(
        dataclasses.replace(c, section=c.parts[0]) if c is control else c for c in gen.CONTROLS
    )
    found = _problems(page, controls=one)
    [second] = [t for t, _ in gen.sections(page.js) if t.startswith(control.parts[1])]
    for command in control.commands:
        assert f"page.js runs {command!r} in {second!r}, and no control there lists it" in found
    both = tuple(
        dataclasses.replace(c, section=(*c.parts, "no such part")) if c is control else c
        for c in gen.CONTROLS
    )
    assert _problems(page, controls=both) == [
        "control Characters > Crew > Rate, note, forget: 0 parts of page.js start 'no such part', not one"
    ]


def test_a_command_the_page_runs_that_no_control_lists_fails_constructed(page: Any) -> None:
    """A run added to the backups part of the script (constructed), with no
    control naming it, is a problem even though the command has a reason."""
    marker = "  function undoLastChange() {\n"
    assert page.js.count(marker) == 1
    js = page.js.replace(
        marker, '  const extra = () => runJson(["snap", "verify"], {});\n' + marker
    )
    found = _problems(gen.Page(page.html, js))
    assert found == [
        "page.js runs 'snap verify' in 'backups on the Account tab (M17-04, §19 CW-3)', "
        "and no control there lists it"
    ]


def test_an_opener_counts_as_running_its_command_constructed(page: Any) -> None:
    """The undo opener finds the Commands form's button by its words; with
    other words the script runs nothing for undo, and its control fails."""
    needle = 'textContent === "undo"'
    assert page.js.count(needle) == 1
    js = page.js.replace(needle, 'textContent === "undo now"')
    assert (
        "control Backups > Undo the last change… (opens its form): 'undo' is not run in "
        "'backups on the Account tab'" in (_problems(gen.Page(page.html, js)))
    )


def test_the_explorer_preview_lists_what_explain_offers(page: Any) -> None:
    views = gen.explorer_views()
    [preview] = [c for c in gen.CONTROLS if c.explorer]
    assert set(preview.commands) == views
    assert {"install show", "sv dump", "cvar list", "log tail"} <= views
    found = _problems(page, views=views | {"char show"})
    assert (
        "control Advanced > Explorer > Preview: explain offers 'char show', which it does not list"
        in found
    )
    found = _problems(page, views=views - {"log tail"})
    assert "control Advanced > Explorer > Preview: 'log tail' is not a view explain offers" in found


def test_runs_in_reads_commands_and_not_tab_names() -> None:
    leaves = {" ".join(p) for p, _ in _walk(_tree())}
    text = (
        'runJson(["char", "gear"], {}); showTab(["live"]); x(["account", "character"]); '
        'b.textContent === "snap restore"; say("run wowlab undo in a terminal")'
    )
    assert gen.runs_in(text, leaves) == {"char gear", "snap restore"}


# ─── what counts as a run (review of M22-07) ─────────────────────────────────


@pytest.mark.parametrize(
    ("js", "kept"),
    [
        ('a(); // ["crew", "sync"]\nb();', "a(); " + " " * 19 + "\nb();"),
        ('a(); /* ["crew",\n"sync"] */ b();', "a(); " + " " * 11 + "\n" + " " * 10 + " b();"),
        ('const u = "https://x"; // gone', 'const u = "https://x";        '),
        ("const r = /`[^`]+`/g; // gone", "const r = /`[^`]+`/g;        "),
        ("const h = a / b; // gone", "const h = a / b;        "),
        ("x = '//' + `//`;", "x = '//' + `//`;"),
        # A quote left open ends at the line end: the next line reads fresh.
        (
            'if (ok) /"/.test(s);\nconst u = "a//b"; // gone',
            'if (ok) /"/.test(s);\nconst u = "a//b";        ',
        ),
        ("const t = `a\n//b`;", "const t = `a\n//b`;"),
    ],
)
def test_code_only_takes_out_comments_and_nothing_else(js: str, kept: str) -> None:
    assert gen.code_only(js) == kept


def _with_line(page: Any, line: str) -> Any:
    marker = "  function undoLastChange() {\n"
    assert page.js.count(marker) == 1
    return gen.Page(page.html, page.js.replace(marker, line + "\n" + marker))


@pytest.mark.parametrize(
    "line",
    [
        "  const extra = (c) => runJson(c, {});",
        "  const extra = () => postRun({ command: picked, params: {} });",
        "  const extra = (body) => postRun(body);",
        '  const extra = () => fetch(api("/api/run"), {});',
        "  const extra = () => fetch(api('/api/run'), {});",
        "  const extra = () => fetch(api(`/api/run`), {});",
    ],
)
def test_a_run_whose_command_is_not_named_fails_constructed(page: Any, line: str) -> None:
    found = gen.problems(_tree(), _with_line(page, line))
    assert found and all("backups on the Account tab" in f for f in found), found


def test_a_run_named_by_a_bound_array_passes_constructed(page: Any) -> None:
    line = '  const VERIFY = ["snap", "verify"];\n  const extra = () => runJson(VERIFY, {});'
    found = gen.problems(_tree(), _with_line(page, line))
    # The run is seen, so the only problem is that no control lists it.
    assert found == [
        "page.js runs 'snap verify' in 'backups on the Account tab (M17-04, §19 CW-3)', "
        "and no control there lists it"
    ]


def test_every_dynamic_run_is_pinned_once(page: Any) -> None:
    assert ("the detail pane", "runJson(command") in gen.DYNAMIC_RUNS
    preview = "      const reply = await runJson(command, params);\n"
    assert page.js.count(preview) == 1
    gone = gen.Page(page.html, page.js.replace(preview, ""))
    assert (
        "DYNAMIC_RUNS ('the detail pane', 'runJson(command') is found 0 times, not once"
        in gen.problems(_tree(), gone)
    )
