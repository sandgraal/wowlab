"""The player-output lint (M16-15, docs/LAB_PLAN.md §18.1 item 4, §6.11).

Everything a player reads from `wowlab` is checked here: every `--help`
screen (and its `-h` twin), and the text output, stdout and stderr, of the
read commands run on the fixture sandbox. That text carries no ticket id,
ADR id, invariant label (`L1`..`L8`), doc path or section sign, `[verify]`
marker, module path, constant name or model class name
(`.claude/rules/player-copy.md`). "(not yet confirmed)", which stands in for
`[verify]`, appears at most once in one report. `--json` is an interface and
is not linted.

The sandbox is the one `docs/handoffs/outside-evaluation-2026-10/_make_sandbox.sh`
builds: the captured tree (`fixtures/macos/`) copied into `tmp_path` with its
flavor folder named as its provenance row says (`_classic_beta_`), optionally
with one capture overlaid on it (`macos-70450`, `macos-70058`). Nothing here
reads or writes a real install: `WOWLAB_WOW_ROOT` names the copy, the user
data directory is redirected into `tmp_path`, `psutil.process_iter` is a fake
table with no client in it, and wago.tools is replayed from `fixtures/wago/`
(ADR-0012).

The allowlist: environment variable names the player sets, and the game's
own words. A word in UPPER_SNAKE case that occurs in the sandbox's own files
or in the recorded tables (a combat-log event, a binding name) is the game's,
not ours, and is admitted.
"""

from __future__ import annotations

import ast
import gzip
import importlib
import inspect
import pkgutil
import re
import shutil
import struct
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, BinaryIO

import _share_build as _share
import platformdirs
import psutil
import pytest
import typer
from _user_dirs import no_wowup_list
from pydantic import BaseModel
from typer.testing import CliRunner

import wowlab_core
from wowlab_core import casc, cli, install
from wowlab_core.gamedata import GameData, TableNotPublished

FIXTURES = Path(__file__).resolve().parent / "fixtures"
WAGO = FIXTURES / "wago"
FLAVOR = "_classic_beta_"  # the provenance row's flavor folder; tests may name it (L6)
ACCOUNT = "90000001#6"
TABLE_BUILD = "1.60.1.70009"  # the recorded customization tables
TALENT_BUILD = "1.60.1.70058"  # the recorded talent tables (M25-45)
OVERLAYS = ("", "macos-70450", "macos-70058")

runner = CliRunner()

# Environment variables the player sets, named in help on purpose.
ENV_NAMES = frozenset({"WOWLAB_WOW_ROOT", "WOWLAB_FLAVOR", "NO_COLOR"})
# The game's table names wago.tools serves, as the recordings name them
# (`wago/<Table>.<build>...`). One of them is also the name of a wowlab model
# (`TraitNode`); written in double quotes it is the game's word, a table
# name `char gear` tells the player to download (M21-07), and is admitted.
GAME_TABLES = frozenset(p.name.split(".", 1)[0] for p in WAGO.iterdir() if p.is_file())


# ─── the patterns ────────────────────────────────────────────────────────────


def _modules() -> list[str]:
    return sorted(m.name for m in pkgutil.iter_modules(wowlab_core.__path__))


def _model_modules() -> list[ModuleType]:
    """Every module models are defined in: each top-level module of the
    package, and each module of `wowlab_core.cli` (`_PART_NAMES`), imported
    here by name. Since the CLI imports a command's module only when the
    command runs (M15-22), the package alone holds none of their models, so
    reading it would make the lint depend on what ran first."""
    from wowlab_core.cli import _common

    found = [importlib.import_module(f"wowlab_core.{mod}") for mod in _modules()]
    found += [importlib.import_module(f"wowlab_core.cli.{p}") for p in _common._PART_NAMES]
    return found


def _model_names() -> frozenset[str]:
    """Every Pydantic model class defined in the package, by name, when the
    name is CamelCase with two humps or more (`DoctorReport`): a one-word
    name (`Install`, `Manifest`) is an ordinary English word."""
    names: set[str] = set()
    for module in _model_modules():
        for name, obj in vars(module).items():
            if (
                inspect.isclass(obj)
                and issubclass(obj, BaseModel)
                and obj.__module__.startswith("wowlab_core")
                and re.fullmatch(r"_?[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)+", name)
            ):
                names.add(name.lstrip("_"))
    return frozenset(names)


UPPER_SNAKE = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
CONFIRM = "(not yet confirmed)"


def _patterns() -> dict[str, re.Pattern[str]]:
    modules = "|".join(re.escape(m) for m in _modules())
    models = "|".join(sorted(_model_names(), key=len, reverse=True))
    return {
        "ticket id": re.compile(r"\bM1\d-\d+"),
        "ADR id": re.compile(r"\bADR-\d+"),
        "[verify]": re.compile(r"\[verify\]", re.IGNORECASE),
        "doc path": re.compile(r"LAB_PLAN|LAB_FORMATS|LAB_FILE_MAP|LAB_IDEAS|docs/|§\s?\d"),
        "invariant": re.compile(r"\bL[1-8]\b"),
        "module path": re.compile(
            rf"\bwowlab_core\.\w|\b(?:{modules})\.[A-Za-z_]\w*\(|`(?:{modules})`"
        ),
        "qualified name": re.compile(rf"\b(?:{modules})\.[A-Z]\w*"),
        "model class": re.compile(rf"\b(?:{models})\b"),
    }


PATTERNS = _patterns()


@dataclass(frozen=True)
class Install:
    """What the sandbox itself says: text printed as it was read from it is
    the install's, not wowlab's, and is not linted.

    `words`: the UPPER_SNAKE words of its files and of the recorded tables (a
    combat-log event, a table's column). `text`: its files, decoded, so that
    a hit whose surrounding text occurs verbatim in a file (a value `sv dump`
    prints, a reason the lab-addon wrote) is known to be the file's."""

    words: frozenset[str] = frozenset()
    text: str = ""

    @classmethod
    def of(cls, root: Path) -> Install:
        words: set[str] = set()
        texts: list[str] = []
        for path in sorted(p for p in root.rglob("*") if p.is_file()):
            text = path.read_bytes().decode("utf-8", "replace")
            texts.append(text)
            words.update(UPPER_SNAKE.findall(text))
        for path in sorted(p for p in WAGO.iterdir() if p.is_file()):
            data = path.read_bytes()
            if path.suffix == ".gz":
                data = gzip.decompress(data)
            words.update(UPPER_SNAKE.findall(data.decode("utf-8", "replace")))
        return cls(frozenset(words), "\n".join(texts))

    def says(self, line: str, start: int, end: int) -> bool:
        """Whether the text around `line[start:end]` occurs in a file."""
        context = line[max(0, start - 16) : end + 16]
        return bool(self.text) and context in self.text


def _quoted_table(line: str, start: int, end: int) -> bool:
    """Whether `line[start:end]` is a game table's name in double quotes."""
    return (
        line[start:end] in GAME_TABLES
        and line[start - 1 : start] == '"'
        and line[end : end + 1] == '"'
    )


def hits(text: str, install: Install | None = None) -> list[str]:
    """Every rule `text` breaks, as "<rule>: <the match in its line>"."""
    install = install or Install()
    found: list[str] = []
    for line in text.splitlines():
        shown = repr(line.strip()[:160])
        for rule, pattern in PATTERNS.items():
            for m in pattern.finditer(line):
                if rule == "model class" and _quoted_table(line, m.start(), m.end()):
                    continue
                if not install.says(line, m.start(), m.end()):
                    found.append(f"{rule}: {m.group()!r} in {shown}")
        for m in UPPER_SNAKE.finditer(line):
            word = m.group()
            if word in ENV_NAMES or word in install.words:
                continue
            if not install.says(line, m.start(), m.end()):
                found.append(f"UPPER_SNAKE: {word!r} in {shown}")
    if text.count(CONFIRM) > 1:
        found.append(f"{CONFIRM!r} printed {text.count(CONFIRM)} times")
    return found


# ─── the help screens ────────────────────────────────────────────────────────


def _root() -> Any:
    return typer.main.get_command(cli.app)


def _walk(cmd: Any, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], Any]]:
    yield path, cmd
    for name in sorted(getattr(cmd, "commands", None) or {}):
        yield from _walk(cmd.commands[name], (*path, name))


COMMANDS = list(_walk(_root()))


@pytest.mark.parametrize(
    ("path", "cmd"), COMMANDS, ids=[" ".join(p) or "wowlab" for p, _ in COMMANDS]
)
def test_help_screen_is_player_copy(path: tuple[str, ...], cmd: Any) -> None:
    long = runner.invoke(cli.app, [*path, "--help"], terminal_width=80)
    short = runner.invoke(cli.app, [*path, "-h"], terminal_width=80)
    assert long.exit_code == 0, (long.stdout, long.stderr)
    assert short.exit_code == 0, (short.stdout, short.stderr)
    assert short.stdout == long.stdout
    assert hits(long.stdout) == []


def test_the_model_lint_sees_a_model_of_every_command_module() -> None:
    """Every module of the CLI package that defines a model class with a
    CamelCase name has it in the lint's set, however the tests were ordered
    (the lazy CLI of M15-22 once hid them all)."""
    from wowlab_core.cli import _common

    names = _model_names()
    checked = 0
    for part in _common._PART_NAMES:
        module = importlib.import_module(f"wowlab_core.cli.{part}")
        own = {
            name
            for name, obj in vars(module).items()
            if inspect.isclass(obj)
            and issubclass(obj, BaseModel)
            and obj.__module__ == module.__name__
            and re.fullmatch(r"_?[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)+", name)
        }
        if own:
            checked += 1
            assert {n.lstrip("_") for n in own} <= names, part
    assert checked >= 10
    assert {"DoctorReport", "CrewReport", "CrewShowReport"} <= names


def test_lint_catches_what_it_is_for_constructed() -> None:
    """Constructed lines, one per rule: the lint is not vacuous."""
    for line in (
        "see M13-09",
        "(ADR-0029)",
        "a guess [verify]",
        "docs/LAB_PLAN.md",
        "§13.4",
        "out of scope (L7)",
        "wowlab_core.guard",
        "`guard.undo(expected_id=...)`",
        "JSON: snapshot.Manifest.",
        "JSON: DoctorReport.",
        "(GC_GRACE_SECONDS)",
        f"{CONFIRM} and again {CONFIRM}",
        # A model's name that is also a game table's is still ours unquoted.
        "the TraitNode table",
        "'TraitNode'",
        '"TraitNode',
        # A model's name in quotes that is no game table's.
        '"DoctorReport"',
    ):
        assert hits(line), line
    for line in (
        "Set WOWLAB_WOW_ROOT or NO_COLOR.",
        "Config.wtf, WowLab.lua and SavedVariables",
        "Level 15, version 1.60.1.70450",
        f"one {CONFIRM}",
        'for each of "TraitNode", "TraitNodeGroup" and "TraitNodeGroupXTraitNode"',
    ):
        assert hits(line) == [], line
    assert "TraitNode" in GAME_TABLES and "TraitNode" in _model_names()


@pytest.mark.parametrize(("path", "cmd"), [(p, c) for p, c in COMMANDS if p])
def test_every_command_has_a_short_help_that_fits(path: tuple[str, ...], cmd: Any) -> None:
    """Each command's line in its group's listing fits in 80 columns, uncut."""
    assert cmd.short_help, f"{' '.join(path)}: no short_help"
    parent = _root()
    for name in path[:-1]:
        parent = parent.commands[name]
    widest = min(max(len(n) for n in parent.commands), 30)
    assert 2 + widest + 2 + len(cmd.short_help) <= 80, (path, cmd.short_help)
    assert not cmd.short_help.endswith("...")
    assert hits(cmd.short_help) == []


# ─── the read commands on the sandbox ────────────────────────────────────────


class _Source:
    """wago.tools as recorded: the builds listing and the tables of fixtures/wago."""

    name = "fixtures"

    def fetch_builds(self, dest: BinaryIO) -> str:
        dest.write(gzip.decompress((WAGO / "builds.json.gz").read_bytes()))
        return "fixture:builds.json.gz"

    def fetch_table(self, table: str, build: str, dest: BinaryIO) -> str:
        plain = WAGO / f"{table}.{build}.csv"
        packed = WAGO / f"{table}.{build}.csv.gz"
        # M25-45: the talent names come from the committed ID-filtered subset.
        subset = WAGO / f"{table}.{build}.subset.csv"
        if plain.exists():
            dest.write(plain.read_bytes())
        elif packed.exists():
            dest.write(gzip.decompress(packed.read_bytes()))
        elif table == "SpellName" and subset.exists():
            dest.write(subset.read_bytes())
        else:
            raise TableNotPublished(table, build)
        return f"fixture:{table}.{build}.csv"


class _NoClient:
    """A process that is not the client."""

    def __init__(self, exe: str) -> None:
        self._exe = exe

    pid = 101

    def name(self) -> str:
        return "python3"

    def exe(self) -> str:
        return self._exe

    def cmdline(self) -> list[str]:
        return [self._exe]

    def status(self) -> str:
        return "running"


def sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, overlay: str) -> Path:
    """The fixture sandbox, as `_make_sandbox.sh <name> [overlay]` builds it."""
    no_wowup_list(monkeypatch, tmp_path / "wowup")
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(FIXTURES / "macos" / ".build.info", root / ".build.info")
    shutil.copytree(FIXTURES / "macos" / "forever", root / FLAVOR)
    if overlay:
        if (FIXTURES / overlay / ".build.info").is_file():
            shutil.copy2(FIXTURES / overlay / ".build.info", root / ".build.info")
        shutil.copytree(FIXTURES / overlay / "forever", root / FLAVOR, dirs_exist_ok=True)
    user = tmp_path / "userdata" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: user)
    # M22-11: `blizzard logout` and `login` reach the config folder.
    config = tmp_path / "userconfig" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_config_path", lambda *a, **k: config)
    process = _NoClient(str(tmp_path / "elsewhere" / "python3"))
    monkeypatch.setattr(psutil, "process_iter", lambda *a, **k: iter([process]))

    @contextmanager
    def replayed() -> Iterator[GameData]:
        yield GameData(_Source(), cache_dir=user / "gamedata")

    monkeypatch.setattr(cli, "_open_gamedata", replayed)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.chdir(tmp_path)
    return root


def _characters(flavor: Path) -> list[str]:
    account = flavor / "WTF" / "Account" / ACCOUNT
    return sorted(
        f"{realm.name}/{char.name}"
        for realm in account.iterdir()
        if realm.is_dir() and realm.name != "SavedVariables"
        for char in realm.iterdir()
        if char.is_dir()
    )


def read_commands(root: Path, tmp_path: Path) -> list[list[str]]:
    """The read commands of every leaf, with the arguments the sandbox offers.

    Commands that change the snapshot store or the user data directory
    (`snap create`, `profile save`, `looks save`) run first, so that the read
    commands after them have something to show; none of them touches the
    install."""
    flavor = root / FLAVOR
    sv_files = sorted(
        p.relative_to(flavor).as_posix() for p in (flavor / "WTF").rglob("*.lua") if p.is_file()
    )
    every_path = sorted(
        p.relative_to(flavor).as_posix() for p in flavor.rglob("*") if not p.is_symlink()
    )
    chars = _characters(flavor)
    cmds: list[list[str]] = [
        ["doctor", "--offline"],
        ["doctor"],
        ["install", "show"],
        ["snap", "create", "-m", "first"],
        ["snap", "create", "-m", "second"],
        ["snap", "list"],
        ["snap", "show", "{A}"],
        ["snap", "verify"],
        ["profile", "save", "mine", "--preset", "ui"],
        ["profile", "list"],
        ["profile", "show", "mine"],
        ["tree"],
        ["tree", "--explain"],
        ["tree", "--install"],
        ["tree", "WTF", "--explain"],
        ["filemap", "gaps"],
        ["explain", "."],
        *[["explain", p] for p in every_path],
        ["explain", "Data"],
        ["explain", "Cache"],
        ["explain", "Screenshots"],
        # M16-17: the tier, the reader and the row's path pattern
        *[["explain", p, "--verbose"] for p in (".", "Data", "Cache", "WTF/Config.wtf")],
        *[["explain", p, "--verbose"] for p in sv_files[:3]],
        ["sv", "list"],
        ["sv", "list", "--orphans"],
        ["sv", "list", "--orphans", "--notes"],
        ["sv", "list", "--unreadable"],
        ["sv", "list", "--unreadable", "--notes"],
        *[["sv", "dump", p] for p in sv_files],
        ["cvar", "list"],
        ["cvar", "list", "--scope", "account"],
        ["cvar", "get", "synchronizeBindings"],
        ["binds", "list"],
        ["binds", "coach"],
        ["macros", "list"],
        ["macros", "check"],
        ["addons", "list"],
        ["addons", "check"],
        ["addons", "check", "--notes"],
        # M25-22: the static scan; the capture has no game-data archives, so
        # the API check is left out and the answer says so.
        ["addons", "scan"],
        ["addons", "scan", "--notes"],
        ["addons", "crashes"],
        ["addons", "crashes", "--notes"],
        # M25-25: the pins, listed (none in the sandbox).
        ["addons", "pin"],
        ["log", "tail"],
        ["log", "practice"],
        ["log", "practice", "--segment", "1", "--notes"],
        # M25-14: the comparison and a window.
        ["log", "practice", "--segment", "1", "--with", "1", "--notes"],
        ["log", "practice", "--since", "0", "--until", "4000000000", "--notes"],
        # M25-48: trends and goals; a save and a goal as plans only (they
        # write into wowlab's user data directory).
        ["log", "practice-save", "--segment", "1", "--dry-run"],
        ["log", "practice-goal", "set", "uptime", "95%", "--spell", "Corruption", "--dry-run"],
        ["log", "practice-goal", "remove", "gcd-busy", "--dry-run"],
        ["log", "practice-goal", "list"],
        ["log", "practice-trends"],
        ["log", "practice-trends", "--notes"],
        # M25-37: the desired state; import writes only into wowlab's user
        # data directory (redirected into tmp_path), then plan reads it back.
        ["state", "plan"],
        ["state", "import", "--character", "Labchard"],
        ["state", "import", "--character", "Labchard", "--notes", "--replace"],
        ["state", "plan"],
        ["state", "plan", "--notes"],
        ["char", "list"],
        ["char", "list", "--summary"],
        ["char", "list", "--summary", "--notes"],
        ["char", "show"],
        ["char", "gear"],
        ["char", "binds"],
        ["char", "macros"],
        ["char", "history"],
        # M25-31: the spellbook; no game table is cached, so no icons.
        ["char", "spells"],
        ["char", "spells", "--notes"],
        ["char", "kept"],
        ["char", "kept", "--notes"],
        # M21-08: no game table is cached in the sandbox, so the talents are
        # left out and the line says how to get them.
        ["char", "sim-export"],
        ["char", "sim-export", "--notes"],
        # M25-36: the SimulationCraft profile and its note.
        ["char", "simc"],
        ["char", "simc", "--notes"],
        # M25-20: the packet is written into the sandbox's data folder.
        ["char", "advise"],
        ["char", "advise", "--notes"],
        # M25-39: the sandbox keeps no crew database, so it says so.
        ["char", "pvp"],
        ["char", "pvp", "--notes"],
        # A proposal written here (constructed): refused, every reason said.
        ["char", "proposal", 'character = "Nobody-Here"\n[[change]]\nop = "unbind"\nkey = "?"\n'],
        ["char", "proposal", 'character = "Nobody-Here"', "--notes"],
        # M21-03: nothing saved in the sandbox, so it says so.
        ["char", "link", "list"],
        *[
            [*cmd, "--character", c]
            for c in chars
            for cmd in (
                ["char", "show"],
                ["char", "gear"],
                # M25-15: no note saved in the sandbox, so it says so.
                ["char", "note", "show"],
                ["char", "binds"],
                ["char", "macros"],
                ["char", "history"],
                ["char", "spells"],  # M25-31
                ["char", "sim-export"],
                ["char", "simc"],
                ["char", "pvp"],
                ["binds", "list"],
                ["macros", "list"],
                ["macros", "check"],
                ["binds", "coach"],
            )
        ],
        # M15-06: the sandbox has no game-data archives, so both end in
        # their one error line, which is player copy too.
        ["casc", "stat", "--fdid", "1"],
        ["casc", "cat", "--fdid", "1"],
        # M15-11: likewise; its full text is linted by test_cli_char_model.py.
        ["char", "model"],
        # M22-06: the sandbox's versions have no recorded item tables, or its
        # records no class, so it ends in its one error line, which is player
        # copy too; its full text is linted in test_cli_char_twink.py.
        ["char", "twink"],
        # M19-02: the captures hold no crew book, so both say it is not
        # turned on; test_cli_crew.py runs them on constructed books.
        ["crew", "list"],
        ["crew", "list", "--notes"],
        ["crew", "show", "Inventeda-Fakerealm"],
        # M20-01: likewise; test_crewdb.py runs it on constructed books.
        ["crew", "sync"],
        # M20-09: likewise; test_crew_matches.py runs it on constructed books.
        ["crew", "matches"],
        ["crew", "matches", "--notes"],
        # M20-18: the captures' records hold no game id, so scan-log ends in
        # its refusal, which is player copy too; test_crew_world.py runs all
        # three on constructed logs and lints their text.
        ["crew", "scan-log"],
        ["crew", "list", "--world"],
        # M25-09: a page, and the filters a page adds.
        ["crew", "list", "--min-met", "2", "--limit", "5", "--offset", "5", "--sort", "seen"],
        ["crew", "list", "--class", "mage", "--min-level", "10", "--max-level", "20"],
        ["crew", "list", "--seen-since", "2026-01-01"],
        ["crew", "list", "--seen-since", "yesterday"],
        ["crew", "matches", "--world", "--notes"],
        # M22-12: likewise; test_crew_chat.py runs it on constructed books
        # and lints that text too.
        ["crew", "prices"],
        ["crew", "prices", "--notes"],
        # M22-08: the sandbox holds no QuestieDB and no item table, so both
        # say there is nothing to search; test_cli_lookup.py runs it on a
        # constructed QuestieDB slice and lints that text too.
        ["lookup", "claw"],
        ["lookup", "claw", "--notes"],
        # M22-05: the captures hold no game id and no earlier save, so both
        # say so; test_cli_live.py runs it on a constructed match and store.
        ["live", "recap"],
        ["live", "recap", "--notes"],
        # M22-01: the sandbox (macos/ and its overlays) holds no Spy file,
        # so list says so and show ends in its one error line;
        # test_cli_spy.py runs both on the Spy files of macos-71037/.
        ["spy", "list"],
        ["spy", "list", "--notes"],
        ["spy", "show", "Inventeda-Fakerealm"],
        # M25-35: the sandbox holds no Auctionator file, so sync says so and
        # the history is empty; test_cli_market.py runs both on a constructed
        # Auctionator file.
        ["market", "sync"],
        ["market", "sync", "--notes"],
        ["market", "history"],
        ["market", "history", "--notes"],
        ["db2", "builds"],
        ["db2", "fetch", "ChrClasses", "--build", TABLE_BUILD],
        ["db2", "head", "ChrClasses", "--build", TABLE_BUILD],
        ["names", "fetch"],
        ["looks", "races", "--build", TABLE_BUILD],
        ["looks", "options", "human", "--build", TABLE_BUILD],
        ["looks", "options", "human", "--sex", "0", "--build", TABLE_BUILD],
        ["looks", "save", "plain", "--race", "human", "--sex", "0", "--build", TABLE_BUILD],
        ["looks", "save", "other", "--race", "dwarf", "--sex", "1", "--build", TABLE_BUILD],
        ["looks", "show", "--build", TABLE_BUILD],
        ["looks", "show", "plain", "--build", TABLE_BUILD],
        ["looks", "compare", "plain", "other", "--build", TABLE_BUILD],
        ["looks", "page", "--out", str(tmp_path / "looks.html"), "--build", TABLE_BUILD],
        *[
            ["looks", "import-char", f"char{i}", "--character", c, "--build", TABLE_BUILD]
            for i, c in enumerate(chars)
        ],
        # M25-45: the talent commands on the recorded 70058 tables; a plan
        # typed, one refused, one with notes, the sandbox's characters
        # imported (one without class talents says why), then the reads.
        ["talents", "trees", "--build", TALENT_BUILD, "--notes"],
        ["talents", "tree", "1116", "--build", TALENT_BUILD, "--notes"],
        [
            "talents",
            "save",
            "typed",
            "--tree",
            "1116",
            "--rank",
            "105924=4",
            "--build",
            TALENT_BUILD,
        ],
        [
            "talents",
            "save",
            "over",
            "--tree",
            "1116",
            "--rank",
            "105924=6",
            "--build",
            TALENT_BUILD,
        ],
        [
            "talents",
            "save",
            "gated",
            "--tree",
            "1116",
            "--rank",
            "105874=1",
            "--build",
            TALENT_BUILD,
            "--notes",
        ],
        *[
            ["talents", "import-char", f"tal{i}", "--character", c, "--build", TALENT_BUILD]
            for i, c in enumerate(chars)
        ],
        ["talents", "show", "--build", TALENT_BUILD],
        ["talents", "show", "gated", "--build", TALENT_BUILD, "--notes"],
        ["talents", "compare", "typed", "gated", "--build", TALENT_BUILD, "--notes"],
        # M25-46: the 70058 capture's real export string, without and with
        # the tree, and a constructed string that is refused.
        ["talents", "decode", "CIdBa0K/6fjlwoPQnhZ43PxtUAAAAAAAA4EA", "--notes"],
        [
            "talents",
            "decode",
            "CIdBa0K/6fjlwoPQnhZ43PxtUAAAAAAAA4EA",
            "--tree",
            "1116",
            "--build",
            TALENT_BUILD,
            "--notes",
        ],
        ["talents", "decode", "CIdBa0K!"],
        # M25-47: each sandbox character's recorded talents on the recorded
        # 70058 tables (cached by the commands above), with the saved plans
        # on the same tree; one without class talents says why.
        *[["talents", "char", "--character", c, "--build", TALENT_BUILD, "--notes"] for c in chars],
        # M22-11: the sandbox keeps no Blizzard API client, so each says how to
        # add one and asks Blizzard nothing (test_cli_blizzard.py runs them
        # on constructed replies); login, given no input, saves nothing.
        ["blizzard", "status"],
        ["blizzard", "show", "Sandgraal-Rizzen", "--region", "us"],
        ["blizzard", "fetch", "Sandgraal-Rizzen", "--region", "us"],
        ["blizzard", "login"],
        ["blizzard", "logout"],
        # M25-33: nothing is saved in the sandbox, so compare says what to fetch.
        ["blizzard", "compare", "Sandgraal-Rizzen", "Gorvak-Rizzen", "--region", "us"],
        # M23-08: the art commands, on the redirected (empty) art folder; the
        # pin names an image the folder does not hold, so it is refused.
        ["art", "show"],
        ["art", "show", "--all"],
        ["art", "fill"],
        ["art", "choices", "--faction", "horde"],
        ["art", "pin", "0" * 64, "--slot", "hero", "--faction", "horde"],
        ["art", "unpin", "--faction", "horde"],
        ["art", "level"],
        ["art", "level", "install"],
        # M25-04: one of the project's own images added and pinned, then one
        # refused (a file that is not a picture: the test module itself).
        [
            "art",
            "add",
            str(FIXTURES / "images" / "lab-gradient-48x32.sips.png"),
            "--slot",
            "hero",
            "--character",
            next(
                c
                for c in chars
                if (
                    flavor / "WTF" / "Account" / ACCOUNT / c / "SavedVariables" / "WowLab.lua"
                ).is_file()
            ),
        ],
        ["art", "add", __file__, "--slot", "hero"],
        ["art", "list"],
        # M25-08: every class and race icon; the sandbox has no game
        # tables, so it says what to download.
        ["art", "icons"],
        ["art", "clear"],
        # M23-06: no key is kept in the sandbox; set, given no input, saves
        # nothing, and remove says none is kept.
        ["art", "key", "set"],
        ["art", "key", "remove"],
        # M25-24: `addons updates` with nothing named asks nothing and says
        # what to name (test_cli_addons_updates.py runs it on recorded
        # replies); no key is kept, set saves nothing, remove says so.
        ["addons", "updates"],
        ["addons", "key", "set", "github"],
        ["addons", "key", "remove", "github"],
        # M22-19: constructed share strings (`_share_build.py`): each kind of
        # answer, a refusal, a comparison, the Config.wtf one and a save into
        # the redirected data folder.
        ["share", "show", _share.elvui({"a": {"b": 1}}, "profile", "Main"), "--notes"],
        ["share", "show", "!GSE3!+QUJD"],
        ["share", "show", "!WA:2!abc"],
        ["share", "show", "not a share string"],
        ["share", "show", "!E2!@@@@"],
        ["share", "diff", _share.elvui({"a": 1}), _share.elvui({"a": 2, "b": "x"}), "--notes"],
        ["share", "diff", _share.grip_cvar({"lodObjectCullSize": 14}, label="Mine"), "--config"],
        ["share", "save", _share.elvui({"a": 1}, "global", None)],
        # M25-40: the call log, empty in the sandbox; allow refuses without a
        # terminal, and deny says the crew book is already off.
        ["mcp", "log"],
        ["mcp", "allow", "crew"],
        ["mcp", "deny", "crew"],
        ["snap", "diff", "{A}", "{B}"],
        # M16-04: the archive is written outside the install, then read back
        # (the store already holds it, so the import adds nothing).
        ["snap", "export", "{A}", str(tmp_path / "carried.zip")],
        ["snap", "import", str(tmp_path / "carried.zip")],
    ]
    return cmds


# Leaves that are not run here, and why: each changes an install (through the
# write gate) or runs a server, or removes from the store.
NOT_RUN = {
    ("addon", "install"): "writes into the install",
    ("addon", "remove"): "writes into the install",
    ("profile", "apply"): "writes into the install",
    ("profile", "delete"): "removes from the store",
    ("snap", "restore"): "writes into the install",
    ("snap", "gc"): "removes from the store",
    # M19-09: test_cli_snap_rm.py runs it on a constructed store and lints its text.
    ("snap", "rm"): "removes from the store",
    ("sv", "merge"): "writes into the install",
    ("macros", "fix"): "writes into the install",
    # M25-41: test_cli_addon_fixes.py runs them on a copy of a captured tree.
    ("addons", "disable"): "writes into the install",
    ("addons", "enable"): "writes into the install",
    ("cvar", "set"): "writes into the install",
    ("sv", "remove-orphans"): "writes into the install",
    # M25-25: test_cli_addons_install.py runs them on a copy of a captured tree.
    ("addons", "install"): "writes into the install",
    ("addons", "update"): "writes into the install",
    # M19-03: test_cli_crew_write.py runs them on constructed books.
    ("crew", "forget"): "writes into the install",
    ("crew", "rate"): "writes into the install",
    ("crew", "send"): "writes into the install",
    ("crew", "note"): "writes into the install",
    ("undo",): "writes into the install",
    # M21-03: test_cli_char_link.py runs them and checks their text.
    ("char", "link", "set"): "writes into wowlab's user data directory",
    ("char", "link", "forget"): "writes into wowlab's user data directory",
    # M25-15: test_cli_char_note.py runs them and checks their text.
    ("char", "note", "set"): "writes into wowlab's user data directory",
    ("char", "note", "clear"): "writes into wowlab's user data directory",
    ("ui",): "runs a local server",
}


def _leaf(args: list[str]) -> tuple[str, ...]:
    """The command path `args` names (its leading words that are commands)."""
    cmd, path = _root(), []
    for word in args:
        commands = getattr(cmd, "commands", None)
        if not commands or word not in commands:
            break
        cmd = commands[word]
        path.append(word)
    return tuple(path)


def _snapshot_ids() -> list[str]:
    result = runner.invoke(cli.app, ["snap", "list", "--json"])
    report = cli.SnapListReport.model_validate_json(result.stdout)
    return sorted(s.id for s in report.snapshots)


def run_read_commands(root: Path, tmp_path: Path) -> Iterator[tuple[list[str], Any]]:
    """Each read command, run, with its result; snapshot ids filled in."""
    ids: dict[str, str] = {}
    for args in read_commands(root, tmp_path):
        if any(a in ("{A}", "{B}") for a in args):
            if not ids:
                first, *_, last = _snapshot_ids()
                ids = {"{A}": first, "{B}": last}
            args = [ids.get(a, a) for a in args]
        yield args, runner.invoke(cli.app, args, terminal_width=80)


@pytest.mark.parametrize("overlay", OVERLAYS, ids=[o or "macos" for o in OVERLAYS])
def test_read_output_is_player_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, overlay: str
) -> None:
    root = sandbox(tmp_path, monkeypatch, overlay)
    install_says = Install.of(root)
    problems: list[str] = []
    ran: set[tuple[str, ...]] = set()
    added: list[tuple[int, str]] = []
    for args, result in run_read_commands(root, tmp_path):
        ran.add(_leaf(args))
        if args[:2] == ["art", "add"]:
            added.append((result.exit_code, result.stdout + result.stderr))
        if result.exception is not None and not isinstance(result.exception, SystemExit):
            problems.append(f"wowlab {' '.join(args)}: raised {result.exception!r}")
        for stream, text in (("stdout", result.stdout), ("stderr", result.stderr)):
            problems += [
                f"wowlab {' '.join(args)} ({stream}): {h}" for h in hits(text, install_says)
            ]
    assert problems == [], "\n".join(problems)
    # M25-04: the picture was added and pinned, and the file that is not one refused.
    (ok_code, ok_text), (no_code, no_text) = added
    assert ok_code == 0 and "Pinned it to hero for character:" in ok_text, ok_text
    assert no_code == 1 and "not added: the file is not a picture wowlab takes" in no_text
    leaves = {p for p, c in COMMANDS if p and not hasattr(c, "commands")}
    assert leaves - ran - set(NOT_RUN) == set(), "a leaf is neither run nor named in NOT_RUN"


# ─── the renderings ──────────────────────────────────────────────────────────


def test_verify_reads_not_yet_confirmed_once_per_run_constructed() -> None:
    """Constructed lines: the first marker of a run is said in words, any
    later one is left out, and pointers into the spec are left out."""
    cli._new_report()
    assert cli._player_copy("a guess [verify]; another **[verify]**.") == (
        f"a guess {CONFIRM}; another."
    )
    assert cli._player_copy("(the realm's id ([verify]))") == "(the realm's id)"
    assert cli._player_copy("crashed once (M11-03); out of scope (LAB_PLAN L7)") == (
        "crashed once; out of scope"
    )
    assert cli._player_copy("moves (GLOSSARY) and (docs/LAB_FORMATS.md, 2026-10-16)") == (
        "moves and"
    )
    assert cli._player_copy("/run print(1) (keeps ()) [x]") == "/run print(1) (keeps ()) [x]"
    cli._new_report()
    assert cli._player_copy("[verify]") == CONFIRM
    # A later marker the sentence needs reads in words; a quoted value is kept.
    assert cli._player_copy("whether it counts bytes is [verify].") == (
        "whether it counts bytes is not yet confirmed."
    )
    assert cli._player_copy("for Retail, [verify] on Forever") == (
        "for Retail, not yet confirmed on Forever"
    )
    assert cli._player_copy("the record has 'Spell [verify] (L3)' [verify]") == (
        "the record has 'Spell [verify] (L3)'"
    )
    cli._new_report(json_out=True)
    assert cli._player_copy("(L3) [verify]") == "(L3) [verify]"
    cli._new_report()


REFUSED = {
    "bom": (b"\xef\xbb\xbfX = 1\n", "starts with a UTF-8 byte-order mark"),
    "cut": (b'X = {\n  ["a"] = ', "the file ends early, at line 2"),
    "function": (b"X = function() end\n", "it holds a function, which saved data never does"),
    "call": (b"X = print(1)\n", "it holds a function call"),
    "table": (b'X = {\n  ["a"] = 1,\n', "the file ends before the table that opens at line 1"),
}


@pytest.mark.parametrize("case", sorted(REFUSED), ids=[f"{c}-constructed" for c in sorted(REFUSED)])
def test_lua_refusals_are_plain_words_and_json_keeps_the_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Constructed (hostile input, L8): a refused SavedVariables file is
    explained in words, with no rule id, no spec section and no Python byte
    literal; with --json, stderr keeps the parser's own message, rule and
    offending bytes included."""
    root = sandbox(tmp_path, monkeypatch, "")
    data, words = REFUSED[case]
    target = root / FLAVOR / "WTF" / "Account" / ACCOUNT / "SavedVariables" / "Refused.lua"
    target.write_bytes(data)
    rel = target.relative_to(root / FLAVOR).as_posix()
    text = runner.invoke(cli.app, ["sv", "dump", rel])
    assert text.exit_code == 1
    assert words in text.stderr
    assert "(at b'" not in text.stderr
    assert hits(text.stderr) == []
    as_json = runner.invoke(cli.app, ["sv", "dump", rel, "--json"])
    assert as_json.exit_code == 1
    assert "not SavedVariables data the parser accepts: line " in as_json.stderr
    assert "(at b'" in as_json.stderr


@pytest.mark.parametrize("case", sorted(REFUSED), ids=[f"{c}-constructed" for c in sorted(REFUSED)])
def test_sv_list_unreadable_says_the_same_words_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    """Constructed (hostile input, L8): `sv list --unreadable` (M16-131)
    lists the refused file with the same plain words, and nothing a player
    should not read."""
    root = sandbox(tmp_path, monkeypatch, "")
    data, words = REFUSED[case]
    target = root / FLAVOR / "WTF" / "Account" / ACCOUNT / "SavedVariables" / "Refused.lua"
    target.write_bytes(data)
    for args in (["sv", "list", "--unreadable"], ["sv", "list", "--unreadable", "--notes"]):
        out = runner.invoke(cli.app, args, terminal_width=200)
        assert out.exit_code == 0, out.stderr
        assert words in out.stdout
        assert "(at b'" not in out.stdout
        assert hits(out.stdout) == []
        assert out.stdout.count("(not yet confirmed)") == 1


def test_rule_ids_survive_in_json_runs_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Constructed: the parser's rule id is in the --json run's message only."""
    root = sandbox(tmp_path, monkeypatch, "")
    target = root / FLAVOR / "WTF" / "Account" / ACCOUNT / "SavedVariables" / "Refused.lua"
    target.write_bytes(b"X = function() end\n")
    rel = target.relative_to(root / FLAVOR).as_posix()
    assert "(L3)" in runner.invoke(cli.app, ["sv", "dump", rel, "--json"]).stderr
    assert "(L3)" not in runner.invoke(cli.app, ["sv", "dump", rel]).stderr


def test_json_commands_end_their_help_with_the_one_footer() -> None:
    """ "JSON: <model>" left the help screens for one shared footer."""
    for path, cmd in COMMANDS:
        if any("--json" in getattr(p, "opts", ()) for p in cmd.params):
            out = runner.invoke(cli.app, [*path, "--help"], terminal_width=200).stdout
            assert out.rstrip().endswith(cli.JSON_FOOTER), path
            assert "JSON:" not in out, path


# ─── install values print as read (review round 2) ───────────────────────────

# The reader refuses a skip-list entry or an unknown key that is not a plain
# lower-case name, so neither can be written "note (L1)" or hold "[verify]".
# A section's absent reason is text the addon wrote and the record keeps as
# it is: it carries the marker-like text here, and the unknown key is the
# bare `L1`.
UNKNOWN_KEY = "L1"
REASON = "note (L1) [verify] (M12-3) keep"
RECORDED_REASON = b'"no barber-shop visit recorded with the addon enabled"'


def test_char_show_prints_record_values_as_read_constructed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Constructed (boundary input, L8): a real record given an unknown key
    and an absent reason that look like the spec's markers. `char show`
    renders its own caveats but prints both values exactly as the file holds
    them; `--json` keeps them too."""
    root = sandbox(tmp_path, monkeypatch, "")
    record = (
        root
        / FLAVOR
        / "WTF"
        / "Account"
        / ACCOUNT
        / "1"
        / "Labcharb-Labrealmf"
        / "SavedVariables"
        / "WowLab.lua"
    )
    data = record.read_bytes()
    head = b"WowLabCharDB = {\r\n"  # the capture's own line ends
    assert data.count(head) == 1 and data.count(RECORDED_REASON) == 1
    data = data.replace(head, head + f'["{UNKNOWN_KEY}"] = 1,\r\n'.encode())
    record.write_bytes(data.replace(RECORDED_REASON, f'"{REASON}"'.encode()))
    args = ["char", "show", "--character", "1/Labcharb-Labrealmf"]
    text = runner.invoke(cli.app, args)
    assert text.exit_code == 0, text.stderr
    assert f"(kept in --json): {UNKNOWN_KEY}" in text.stdout, text.stdout
    assert REASON in text.stdout, text.stdout
    as_json = runner.invoke(cli.app, [*args, "--json"]).stdout
    assert REASON in as_json and f'"{UNKNOWN_KEY}"' in as_json


def test_a_record_value_in_what_a_key_does_prints_as_read_constructed() -> None:
    """Constructed: the record's value in a `does` line is kept as read; the
    marker in wowlab's own words around it is rendered."""
    holds = cli.keymap.Holds(
        type="macro", id=7, sub_type="spell (L3) [verify]", name=None, subtext=None
    )
    cli._new_report()
    does = cli.keymap._does(holds)
    out = cli._player_copy(does, cli._held_words(holds))
    assert "spell (L3) [verify]" in out
    assert out.count(CONFIRM) == 1
    cli._new_report()


# ─── casc's messages (M16-63) ────────────────────────────────────────────────


def _casc_strings() -> list[tuple[int, str]]:
    """Every string literal in `casc.py` that is not a docstring, with its
    line: the text its errors carry, f-string pieces included."""
    tree = ast.parse(inspect.getsource(casc))
    docs: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docs.add(id(first.value))
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs
    ]


def test_casc_message_strings_are_player_copy() -> None:
    """No `[verify]`, ADR id, ticket id, invariant or doc path in any string
    `casc` can put in front of a player."""
    rules = ("[verify]", "ADR id", "ticket id", "doc path", "invariant")
    found = [
        (line, hit) for line, text in _casc_strings() for hit in hits(text) if hit.startswith(rules)
    ]
    assert found == []


def _idx_with_extra_byte(bucket: int, extra: int) -> bytes:
    """An `.idx` header (version 7, spec 4/5/9/30) whose extra byte is set."""
    header = struct.pack("<HBBBBBBQ", 7, bucket, extra, 4, 5, 9, 30, 0xFFC0000000)
    header += bytes(16 - len(header))
    return struct.pack("<II", 16, casc.hashlittle(header)) + header + bytes(8)


def test_casc_extra_byte_refusal_is_player_copy_constructed() -> None:
    """Constructed: the refusal says the value is unknown in words, with no
    marker for a predicate."""
    with pytest.raises(casc.CascUnsupportedError) as caught:
        casc.parse_index_file(_idx_with_extra_byte(6, 1), 6, 1, "0600000001.idx")
    text = str(caught.value)
    assert "extra byte 1" in text and "not known" in text
    assert hits(text) == [], text


def test_casc_encrypted_block_refusal_is_player_copy_constructed() -> None:
    """Constructed: an `E` block's refusal names the key and says wowlab
    does not decrypt, with no ADR id."""
    body = b"E" + b"\x08" + bytes(range(8)) + b"\x08" + bytes(8) + b"S" + b"\xa5" * 40
    data = b"BLTE" + struct.pack(">I", 0) + body
    with pytest.raises(casc.EncryptedContent) as caught:
        casc.decode_blte(data)
    text = str(caught.value)
    assert "wowlab does not decrypt" in text
    assert hits(text) == [], text
