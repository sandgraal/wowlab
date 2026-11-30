# Probe from review of m23/art-copy-fixes; reproduces `art show --all` suggesting an `art fill` command that fails
"""Constructed (not a real capture): the owner's `macos-70450` install set up
as `test_cli_art.py` does, in `tmp_path`, with one change per case:

- a second character folder of the same name on another realm folder, with
  no `WowLab.lua`: `_art_fill_command` only counts the rows that have a
  lab-addon record, but `_select_character` refuses a bare name that matches
  two character folders of the account, so the bare name it suggests fails;
- a second account folder, `--account` given to `show --all`: the hint drops
  `--account` because the rows span one account, and `_select_account`
  refuses to choose between two.

The positive control is the unchanged install, where the hint (given the
same --account and --flavor) runs. Nothing reads or writes a real install.
"""

from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_cli_art import ACCOUNT, FLAVOR, _run, config_dir, runner, tables
from test_ui_character_header import data_dir, home, install70450

from wowlab_core import cli

__all__ = ["config_dir", "data_dir", "home", "install70450", "tables"]


def _hint(out: str) -> list[str]:
    found = re.search(r"`(wowlab art fill [^`]*)`", out)
    assert found, out
    return shlex.split(found.group(1))[1:]


def _show_all() -> str:
    return str(_run("show", "--all", "--account", ACCOUNT, "--flavor", FLAVOR).stdout)


def test_positive_control_the_hint_runs(tables: str) -> None:
    done = runner.invoke(cli.app, [*_hint(_show_all()), "--account", ACCOUNT, "--flavor", FLAVOR])
    assert done.exit_code == 0, done.output


def test_hint_names_a_character_that_shares_its_folder_name_constructed(
    tables: str, install70450: Path
) -> None:
    other = install70450 / FLAVOR / "WTF" / "Account" / ACCOUNT / "2" / "Dangling-Participle"
    other.mkdir(parents=True)
    (other / "bindings-cache.wtf").write_text("")  # constructed
    done = runner.invoke(cli.app, [*_hint(_show_all()), "--account", ACCOUNT, "--flavor", FLAVOR])
    assert done.exit_code == 0, done.output


def test_hint_drops_the_account_when_the_install_has_two_constructed(
    tables: str, install70450: Path
) -> None:
    (install70450 / FLAVOR / "WTF" / "Account" / "90000002#1").mkdir()
    done = runner.invoke(cli.app, [*_hint(_show_all()), "--flavor", FLAVOR])
    assert done.exit_code == 0, done.output
