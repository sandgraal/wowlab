"""One sentence about what can change your files, everywhere it is said (M16-02).

`docs/LAB_PLAN.md` §18.1 item 2: the page, `wowlab ui --help`, INSTALL.md and
the wiki's generated command reference say the same sentence, and none of the
sentences it replaced (which said the page changes nothing, or that commands
that change game files are not offered) is left in any of them.

Reads the package's templates, `cli.py`'s help and INSTALL.md; renders the
command reference in memory. Writes nothing.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

# The module test_check_wiki already loaded: loading it again would replace it
# in sys.modules and break identity checks elsewhere (as test_readme does).
from test_check_wiki import gen
from typer.testing import CliRunner

from wowlab_core import cli, ui

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = Path(ui.__file__).parent / "templates"
INSTALL = ROOT / "docs" / "INSTALL.md"

SENTENCE = (
    "Reading never changes anything. Eighteen commands can change game files; each shows "
    "a plan and runs only when you confirm, after a snapshot."
)

# The six, as the UI's confirm step offers them (the leaves with a confirm
# shape that write through the gate; snap gc and doctor change only the store).
SIX = {
    ("snap", "restore"),
    ("undo",),
    ("profile", "apply"),
    ("sv", "merge"),
    ("macros", "fix"),
    # M25-18: a proposal file, with --apply.
    ("binds", "coach"),
    ("addon", "install"),
    ("addon", "remove"),
    # M19-03: the crew book's write commands.
    ("crew", "forget"),
    ("crew", "rate"),
    ("crew", "note"),
    # M22-04: the records for the in-game tooltip, into WowLab.lua.
    ("crew", "send"),
    # M25-41: the addon fixes.
    ("addons", "disable"),
    ("addons", "enable"),
    ("cvar", "set"),
    ("sv", "remove-orphans"),
    # M25-25: an addon's release archive.
    ("addons", "install"),
    ("addons", "update"),
}

# Leaves that change game files from a terminal only: the page refuses
# their writing parameter (M25-18 security review), so there they only read.
# M25-19: none since `binds coach --proposal`, which the Keybinds view sends.
UI_READS_ONLY: set[tuple[str, ...]] = set()

# What the places said before, each contradicting the sentence.
OLD = (
    "nothing on this page changes your game files",
    "the Commands tab can save to wowlab's own data",
    "none of them touches the game folder",
    "this page never runs them",
    "are not offered in this version",
    "Nothing that changes a game file is, in this version",
    "Nothing that changes a game file is",
)


def _flat(text: str) -> str:
    """Whitespace collapsed to single spaces, so wrapping does not matter."""
    return re.sub(r"\s+", " ", text).strip()


def _page() -> str:
    return (TEMPLATES / "page.html").read_text(encoding="utf-8")


# M18-03: the banner's paragraph moved under the Explorer's About this data,
# and every view's intro became the closed About this data at its end.
def _about(view: str) -> str:
    match = re.search(
        rf'<section id="{view}"[^>]*>.*?<details class="about"><summary>About this data'
        r'</summary>\s*<p class="intro">(.*?)</p>',
        _page(),
        re.S,
    )
    assert match is not None
    return match.group(1)


def _banner() -> str:
    return _about("explorer-view")


def _commands_intro() -> str:
    return _about("commands-view")


def _hint_note() -> str:
    script = (TEMPLATES / "page.js").read_text(encoding="utf-8")
    match = re.search(r"function drawHints\(hints\) \{(.*?)\n  \}\n", script, re.S)
    assert match is not None
    return match.group(1)


def _install_ui_section() -> str:
    text = INSTALL.read_text(encoding="utf-8")
    match = re.search(r"\n## The explorer in your browser\n(.*?)\n## ", text, re.S)
    assert match is not None
    return match.group(1)


def _docstring() -> str:
    doc = cli.ui_command.__doc__
    assert doc is not None
    return doc


def _help() -> str:
    result = CliRunner().invoke(cli.app, ["ui", "--help"], env={"COLUMNS": "200"})
    assert result.exit_code == 0, result.output
    # Rich draws a box: drop its frame characters before collapsing whitespace.
    return re.sub(r"[│╭╮╰╯─]", " ", result.output)


def _reference_ui() -> str:
    page = gen.render()
    match = re.search(r"\n### wowlab ui\n(.*?)(?=\n#{2,3} |\Z)", page, re.S)
    assert match is not None, "the command reference has a wowlab ui section"
    return match.group(1)


PLACES = {
    "page banner": _banner,
    "Commands intro": _commands_intro,
    "Explorer hint note": _hint_note,
    "INSTALL.md UI section": _install_ui_section,
    "ui docstring": _docstring,
    "ui --help": _help,
    "command reference, wowlab ui": _reference_ui,
}


@pytest.mark.parametrize("place", sorted(PLACES))
def test_the_sentence_is_said_once_in_each_place(place: str) -> None:
    text = _flat(PLACES[place]())
    assert text.count(SENTENCE) == 1, f"{place}: {text[:400]}"


@pytest.mark.parametrize("place", sorted(PLACES))
def test_no_old_contradicting_sentence_is_left(place: str) -> None:
    text = _flat(PLACES[place]())
    for old in OLD:
        assert old not in text, f"{place} still says {old!r}"


def test_six_is_the_number_the_ui_offers() -> None:
    import typer

    leaves = ui._read_tree(typer.main.get_command(cli.app))
    confirmable = {path for path, leaf in leaves.items() if leaf.confirm is not None}
    # The two that change only wowlab's own store, and (M21-03) the two that
    # change only wowlab's own list of saved links.
    assert confirmable - SIX == {
        ("snap", "gc"),
        ("doctor",),
        ("char", "link", "set"),
        ("char", "link", "forget"),
        # M22-07: a held crew sync, which changes only wowlab's crew database.
        ("crew", "sync"),
        # M25-15: the two that change only wowlab's own file of notes.
        ("char", "note", "set"),
        ("char", "note", "clear"),
        # M25-48: the practice sessions and goals, which change only wowlab's
        # own practice.json, never a game file.
        ("log", "practice-save"),
        ("log", "practice-goal", "set"),
        ("log", "practice-goal", "remove"),
    }
    assert confirmable >= SIX


_NUMBER_WORDS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
    "twenty",
]


def _names(listed: str) -> set[tuple[str, ...]]:
    """`a b, c, d and e f` as command paths."""
    parts = re.split(r",\s*|\s+and\s+", listed.strip())
    return {tuple(p.split()) for p in parts if p}


def test_ui_help_names_the_commands_the_code_declares() -> None:
    """M19-14: `wowlab ui --help` said seven, after the crew book made it
    ten. The list it names, its count word, and the commands it says refuse
    after the plan come from the code: the confirm step's leaves less the
    store-only ones (`ui._STORE_ONLY`), and `cli.EXPECT_FIELDS`."""
    import typer

    leaves = ui._read_tree(typer.main.get_command(cli.app))
    writers = {p for p, leaf in leaves.items() if leaf.confirm is not None} - ui._STORE_ONLY
    # M22-07: a held crew sync pins its plan too, and changes no game file.
    refusers = set(cli.EXPECT_FIELDS) - ui._STORE_ONLY
    # M25-18: the count is the CLI's; the Commands tab's lists leave out the
    # leaves whose writing parameter the page refuses (`binds coach --apply`).
    page_writers = writers - UI_READS_ONLY
    page_refusers = refusers - UI_READS_ONLY
    text = _flat(_docstring())
    count = re.search(r"\b(\w+) commands can change game files", text)
    assert count is not None, text
    assert count.group(1).lower() == _NUMBER_WORDS[len(writers)]
    listed = re.search(r"The commands that change game files are (.*?), and `wowlab undo`", text)
    assert listed is not None, text
    assert _names(listed.group(1)) == page_writers
    refusing = re.search(r"Of these, (.*?) refuse when something changed after the plan", text)
    assert refusing is not None, text
    assert _names(refusing.group(1)) == page_refusers
    assert refusers <= writers
    for path in UI_READS_ONLY:
        assert path in writers and "apply" in ui._REFUSED_PARAMS[path], path
        assert f"{' '.join(path)} only reads there" in text, path
    # No second count of them, which would go stale on its own.
    assert "the seven" not in text.lower() and "any of the" not in text.lower()

    # INSTALL.md's commands tab names the same list.
    install_text = _flat(_install_ui_section())
    in_install = re.search(r"The commands that change game files are (.*?): each", install_text)
    assert in_install is not None, install_text
    assert _names(in_install.group(1).replace("`", "")) == page_writers
    assert "the seven" not in install_text.lower()

    # M25-18 (round 3): the Commands tab's own intro counts the same writers
    # and the same refusers, `binds coach --apply` among both.
    page = (Path(ui.__file__).parent / "templates" / "page.html").read_text(encoding="utf-8")
    (intro,) = [line for line in page.splitlines() if "Runs the commands of the" in line]
    intro = re.sub(r"<[^>]+>", "", intro)
    page_count = re.search(r"\b(\w+) commands can change game files", intro)
    assert page_count is not None and page_count.group(1).lower() == _NUMBER_WORDS[len(writers)]
    page_refuse = re.search(r"\b(\w+) of them refuse to run when something changed", intro)
    assert page_refuse is not None, intro
    assert page_refuse.group(1).lower() == _NUMBER_WORDS[len(refusers)]
    after = intro.split("refuse to run when something changed after the plan", 1)[1]
    for path in refusers:
        name = " ".join(path) + (" --apply" if path in UI_READS_ONLY else "")
        assert name in after, name


def test_install_lists_character_and_looks() -> None:
    section = _install_ui_section()
    assert "- **Character.**" in section
    assert "- **Looks.**" in section
