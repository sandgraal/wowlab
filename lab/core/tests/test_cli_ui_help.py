"""`wowlab ui --help` (M18-11): it says that Keybinds holds the keys and
the macros, and it names every command the page will not run, as the
server refuses them."""

from __future__ import annotations

import re

from typer.testing import CliRunner

from wowlab_core import cli, ui

runner = CliRunner()


def _help() -> str:
    result = runner.invoke(cli.app, ["ui", "--help"], terminal_width=200)
    assert result.exit_code == 0, result.output
    # Rich's box and wrapping removed, so a sentence reads as one line.
    text = re.sub(r"[│╭╮╰╯─]", " ", result.output)
    return re.sub(r"\s+", " ", text)


def test_keybinds_holds_the_keys_and_the_macros() -> None:
    assert "Keybinds shows a character's key bindings and macros." in _help()


def test_every_command_the_page_refuses_is_named() -> None:
    text = _help()
    sentence = (
        "ui itself, log tail --follow, looks page --out, casc cat --out, char model --out, "
        "char sim-export --out, crew scan-log PATH, share show --file, share diff --file, "
        "share save --file, snap export, snap rm, blizzard login and blizzard logout are not "
        "offered, so casc cat and char model write only to their default places, char "
        "sim-export writes no file, crew scan-log reads only the newest combat log, a share "
        "string is pasted rather than read from a file and a Blizzard API client is added and "
        "removed in a terminal."
    )
    assert sentence in text
    # Each leaf the server refuses whole is in the sentence.
    for path in ui._EXCLUDED_LEAVES:
        words = "ui itself" if path == ("ui",) else " ".join(path)
        assert words in sentence, path
    # And each parameter it refuses (M15-06: casc cat --out; M15-11: char model --out).
    # M20-18: crew scan-log's PATH argument, named as its help names it.
    for path, names in ui._REFUSED_PARAMS.items():
        for name in names:
            option = f"{' '.join(path)} --{name.replace('_', '-')}"
            argument = f"{' '.join(path)} {name.upper()}"
            assert option in sentence or argument in sentence, (path, name)
