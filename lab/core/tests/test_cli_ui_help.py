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
        # M25-25: and `addons install --file`, whose archive comes from GitHub.
        "char sim-export --out, char simc --out, char proposal --file, addons install --file, crew scan-log PATH, share show --file, share diff --file, "
        "share save --file, binds coach --apply, macros fix --apply, snap export, snap rm, blizzard login, blizzard logout, art key "
        "set, art key remove, addons key set, addons key remove, art clear --pins, art add, "
        # M25-37: the desired-state file's path is never named from the page.
        "state import --out, state import --replace, state plan --file, "
        "mcp allow, "
        "mcp deny and wowlab mcp itself are not offered, so casc cat and char model write only "
        "to their default places, char sim-export and char simc write no file, "
        "a desired-state file is kept and planned only in wowlab's data folder and never "
        "written over, a proposal is dropped into the page rather than read from a file, "
        "an addon's archive comes from GitHub rather than a file on this computer, crew scan-log reads every "
        "combat log in the Logs folder it has not read before, a share string is pasted rather "
        "than read from a file, a proposal file is applied only in a terminal, a Blizzard API client, a SteamGridDB key and an addon site's "
        "key are added and removed in a terminal, every art pin is dropped at once only in a "
        "terminal, a picture of your own reaches art add only from Choose art's Use my image, "
        "which sends the picture itself and never a file's path, "
        "what wowlab mcp may hand your Claude Code is set only in a terminal, and "
        "wowlab mcp is started by Claude Code."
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


def test_the_scan_log_words_agree_with_crew_scan_log_help() -> None:
    """M22-27: the page runs `crew scan-log` without PATH, which reads every
    log in the Logs folder not read before (its own help says so), never
    only the newest one."""
    text = _help()
    assert "crew scan-log reads every combat log in the Logs folder it has not read before" in text
    assert "newest combat log" not in text
    result = runner.invoke(cli.app, ["crew", "scan-log", "--help"], terminal_width=200)
    assert result.exit_code == 0, result.output
    own = re.sub(r"\s+", " ", re.sub(r"[│╭╮╰╯─]", " ", result.output))
    assert "Without PATH every log in the Logs folder not read before is read" in own
