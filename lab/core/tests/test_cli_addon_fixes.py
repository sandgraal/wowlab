"""The addon fix commands (M25-41): `addons disable|enable`, `cvar set` and
`sv remove-orphans`, through Typer's runner.

Each is graded for its plan (no `--yes`: nothing written, the prompt
declined), its apply (one guard transaction, journaled), `wowlab undo`
(the old bytes back), its refusal while the client runs (exit 3, nothing
written, nothing journaled) and its `--expect` pin.

The install is the captured launch-client tree (`fixtures/macos-70888/`,
build 70888) copied into `tmp_path` with its flavor folder named as its
provenance row says (`_forever_`): its character `AddOns.txt` (51 lines,
CRLF, `enabled` and `disabled`), its `Config.wtf` (LF, no
`checkAddonVersion`), and its SavedVariables, of which `Purist.lua`
(account, with its `.lua.bak`, and character), `QuestieTrace.lua` and
`GodMacro.lua` belong to no installed addon. Inputs labelled `constructed` are boundary cases (L8).
Nothing here reads or writes a real install: `WOWLAB_WOW_ROOT` points at the
copy, the process table is a fake one and the user data directory is
redirected into `tmp_path`.
"""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path
from typing import Any

import platformdirs
import psutil
import pytest
from typer.testing import CliRunner

from wowlab_core import cli, guard, install, layout, wtfconfig, wtfedit

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CAPTURE = FIXTURES / "macos-70888"
FLAVOR = "_forever_"  # the provenance row's flavor folder; tests may name it (L6)
ACCOUNT = "LABACCOUNTA"
ACCOUNT_DIR = f"WTF/Account/{ACCOUNT}"
CHARACTER = "Sandgraal-Rizzen"
CHAR_DIR = f"{ACCOUNT_DIR}/1/{CHARACTER}"
ADDONS_TXT = f"{CHAR_DIR}/AddOns.txt"
CONFIG = "WTF/Config.wtf"
ORPHANS = sorted(
    [
        f"{ACCOUNT_DIR}/SavedVariables/Purist.lua",
        f"{ACCOUNT_DIR}/SavedVariables/Purist.lua.bak",
        f"{ACCOUNT_DIR}/SavedVariables/QuestieTrace.lua",
        f"{CHAR_DIR}/SavedVariables/GodMacro.lua",
        f"{CHAR_DIR}/SavedVariables/Purist.lua",
    ]
)

runner = CliRunner()


class FakeProcess:
    """The `psutil.Process` surface `wowlab_core.process` reads."""

    def __init__(self, pid: int, name: str, exe: str) -> None:
        self._pid, self._name, self._exe = pid, name, exe

    @property
    def pid(self) -> int:
        return self._pid

    def name(self) -> str:
        return self._name

    def exe(self) -> str:
        return self._exe

    def cmdline(self) -> list[str]:
        return [self._exe]

    def status(self) -> str:
        return "running"


def _use_table(monkeypatch: pytest.MonkeyPatch, *procs: FakeProcess) -> None:
    monkeypatch.setattr(psutil, "process_iter", lambda *a, **k: iter(procs))


@pytest.fixture(autouse=True)
def user_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    redirected = tmp_path / "userdata"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: redirected / "wowlab")
    return redirected / "wowlab"


@pytest.fixture(autouse=True)
def idle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A process table with no client in it."""
    _use_table(monkeypatch, FakeProcess(101, "python3", str(tmp_path / "elsewhere" / "python3")))


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FLAVOR)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.chdir(tmp_path)
    return root


@pytest.fixture
def flavor(root: Path) -> Path:
    return root / FLAVOR


def _running(flavor: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = flavor / "World of Warcraft Classic.app" / "Contents" / "MacOS" / "World of Warcraft"
    _use_table(monkeypatch, FakeProcess(7300, "World of Warcraft", str(exe)))


def run(*args: str, input: str | None = None) -> Any:
    return runner.invoke(cli.app, list(args), input=input, terminal_width=10_000)


def ok(*args: str, input: str | None = None) -> Any:
    result = run(*args, input=input)
    assert result.exit_code == 0, (result.stdout, result.stderr, result.exception)
    return result


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _snapshot_tree(flavor: Path) -> dict[str, bytes]:
    return {
        p.relative_to(flavor).as_posix(): p.read_bytes()
        for p in sorted((flavor / "WTF").rglob("*"))
        if p.is_file()
    }


def _undo() -> None:
    result = run("undo", "--yes")
    assert result.exit_code == 0, (result.stdout, result.stderr)


# ─── the declared shape ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("path", "pin"),
    [
        (("addons", "disable"), ("target_sha256", "edited_sha256")),
        (("addons", "enable"), ("target_sha256", "edited_sha256")),
        (("cvar", "set"), ("target_sha256", "edited_sha256")),
        (("sv", "remove-orphans"), ("orphans_sha256",)),
    ],
)
def test_each_pins_its_plan_and_the_ui_offers_it_with_the_declined_shape(
    path: tuple[str, ...], pin: tuple[str, ...]
) -> None:
    import typer

    from wowlab_core import ui

    assert cli.EXPECT_FIELDS[path] == pin
    leaf = ui._read_tree(typer.main.get_command(cli.app))[path]
    assert leaf.confirm == "declined" and leaf.excluded is None and leaf.pin == pin


# ─── addons disable / enable ─────────────────────────────────────────────────


def _state_json(*args: str) -> cli.AddonsStateReport:
    return cli.AddonsStateReport.model_validate_json(ok("addons", *args, "--json").stdout)


def test_disable_plan_writes_nothing(flavor: Path) -> None:
    before = (flavor / ADDONS_TXT).read_bytes()
    result = run("addons", "disable", "Questie", "--character", CHARACTER, input="")
    assert result.exit_code == 1, (result.stdout, result.stderr)
    assert f"Disable Questie for 1/{CHARACTER} in {ADDONS_TXT}:" in result.stdout
    assert "line 42:  Questie: enabled  ->  Questie: disabled" in result.stdout
    assert "are not yet confirmed" in result.stdout and "[verify]" not in result.stdout
    assert result.stderr.endswith(f"\n{cli.CONFIRM_DECLINED}\n")
    assert (flavor / ADDONS_TXT).read_bytes() == before
    assert guard.history() == ()


def test_disable_plan_json_names_its_pin(flavor: Path) -> None:
    before = (flavor / ADDONS_TXT).read_bytes()
    result = run("addons", "disable", "questie", "--character", CHARACTER, "--json", input="")
    assert result.exit_code == 1
    rep = cli.AddonsStateReport.model_validate_json(result.stdout)
    assert rep.addon == "Questie" and rep.installed is False and rep.previous == ["enabled"]
    assert rep.character == f"1/{CHARACTER}" and rep.file == ADDONS_TXT
    edit = wtfedit.set_addon_state(wtfconfig.parse_addons(before), "Questie", "disabled")
    assert rep.target_sha256 == _sha(before) and rep.edited_sha256 == _sha(edit.data)
    assert rep.written is False and rep.transaction is None


def test_disable_applies_one_line_and_undo_restores(flavor: Path) -> None:
    before = (flavor / ADDONS_TXT).read_bytes()
    tree = _snapshot_tree(flavor)
    rep = _state_json("disable", "Questie", "--character", CHARACTER, "--yes")
    after = (flavor / ADDONS_TXT).read_bytes()
    assert rep.written and _sha(after) == rep.edited_sha256
    assert after == before.replace(b"Questie: enabled\r\n", b"Questie: disabled\r\n")
    (record,) = guard.history()
    assert record.id == rep.transaction
    assert record.label == f"addons disable Questie 1/{CHARACTER}"
    assert [(p.path, p.before, p.after) for p in record.paths] == [
        (ADDONS_TXT, _sha(before), _sha(after))
    ]
    _undo()
    assert _snapshot_tree(flavor) == tree


def test_enable_a_disabled_addon_and_undo(flavor: Path) -> None:
    before = (flavor / ADDONS_TXT).read_bytes()
    out = ok("addons", "enable", "Purist", "--character", CHARACTER, "--yes").stdout
    assert f"Purist is now enabled for 1/{CHARACTER} in {ADDONS_TXT}." in out
    assert "`wowlab undo` puts the old file back." in out
    after = (flavor / ADDONS_TXT).read_bytes()
    assert after == before.replace(b"\r\nPurist: disabled\r\n", b"\r\nPurist: enabled\r\n")
    _undo()
    assert (flavor / ADDONS_TXT).read_bytes() == before


def test_an_installed_unlisted_addon_is_added_with_its_folder_spelling(flavor: Path) -> None:
    before = (flavor / ADDONS_TXT).read_bytes()
    text = before.replace(b"BanterBlocker: enabled\r\n", b"")
    (flavor / ADDONS_TXT).write_bytes(text)
    rep = _state_json("disable", "banterblocker", "--character", CHARACTER, "--yes")
    assert rep.installed and rep.addon == "BanterBlocker" and rep.previous == []
    assert (flavor / ADDONS_TXT).read_bytes() == text + b"BanterBlocker: disabled\r\n"


def test_already_in_that_state_writes_nothing(flavor: Path) -> None:
    before = (flavor / ADDONS_TXT).read_bytes()
    out = ok("addons", "disable", "Purist", "--character", CHARACTER).stdout
    assert "Purist is already disabled" in out and "Nothing to change." in out
    rep = _state_json("disable", "Purist", "--character", CHARACTER)
    assert rep.changes == [] and rep.edited_sha256 is None and not rep.written
    assert (flavor / ADDONS_TXT).read_bytes() == before
    assert guard.history() == ()


def test_an_addon_neither_installed_nor_listed_is_a_usage_error(flavor: Path) -> None:
    result = run("addons", "disable", "NoSuchAddon", "--character", CHARACTER, "--yes")
    assert result.exit_code == 2, (result.stdout, result.stderr)
    assert "no addon 'NoSuchAddon'" in result.stderr
    assert guard.history() == ()


def test_character_is_required() -> None:
    result = run("addons", "disable", "Questie")
    assert result.exit_code == 2


def test_no_addons_txt_is_refused_constructed(flavor: Path) -> None:
    (flavor / ADDONS_TXT).unlink()
    result = run("addons", "disable", "BanterBlocker", "--character", CHARACTER, "--yes")
    assert result.exit_code == 1, (result.stdout, result.stderr)
    assert "has no AddOns.txt: the game has not written one for this character folder" in (
        result.stderr
    )
    assert not (flavor / ADDONS_TXT).exists()
    assert guard.history() == ()


def test_addons_refused_while_the_client_runs(
    flavor: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = (flavor / ADDONS_TXT).read_bytes()
    _running(flavor, monkeypatch)
    result = run("addons", "disable", "Questie", "--character", CHARACTER, "--yes")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert "write gate" in result.stderr
    assert (flavor / ADDONS_TXT).read_bytes() == before
    assert guard.history() == ()


def test_addons_expect_lets_the_confirmed_run_write(flavor: Path) -> None:
    plan = run("addons", "disable", "Questie", "--character", CHARACTER, "--json", input="")
    rep = cli.AddonsStateReport.model_validate_json(plan.stdout)
    pin = ":".join(str(getattr(rep, f)) for f in cli.EXPECT_FIELDS[("addons", "disable")])
    done = _state_json("disable", "Questie", "--character", CHARACTER, "--yes", f"--expect={pin}")
    assert done.written


def test_addons_expect_refuses_a_file_changed_after_the_plan_constructed(flavor: Path) -> None:
    plan = run("addons", "disable", "Questie", "--character", CHARACTER, "--json", input="")
    rep = cli.AddonsStateReport.model_validate_json(plan.stdout)
    changed = (flavor / ADDONS_TXT).read_bytes() + b"Extra: enabled\r\n"
    (flavor / ADDONS_TXT).write_bytes(changed)
    result = run(
        "addons",
        "disable",
        "Questie",
        "--character",
        CHARACTER,
        "--yes",
        f"--expect={rep.target_sha256}:{rep.edited_sha256}",
    )
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert (flavor / ADDONS_TXT).read_bytes() == changed
    assert guard.history() == ()


@pytest.mark.parametrize("pin", ["abc", "a" * 64, "a" * 64 + ":" + "B" * 64])
def test_addons_expect_not_two_sha256s_is_a_usage_error(flavor: Path, pin: str) -> None:
    result = run("addons", "enable", "Questie", "--character", CHARACTER, f"--expect={pin}")
    assert result.exit_code == 2


# ─── cvar set ────────────────────────────────────────────────────────────────


def _cvar_json(*args: str) -> cli.CVarSetReport:
    return cli.CVarSetReport.model_validate_json(ok("cvar", "set", *args, "--json").stdout)


def test_cvar_plan_writes_nothing(flavor: Path) -> None:
    before = (flavor / CONFIG).read_bytes()
    result = run("cvar", "set", "checkAddonVersion", "0", input="")
    assert result.exit_code == 1, (result.stdout, result.stderr)
    assert (
        f'Set checkAddonVersion to "0" in {CONFIG}: out-of-date addons should load' in result.stdout
    )
    assert 'added:  SET checkAddonVersion "0"' in result.stdout
    assert "is not yet confirmed" in result.stdout and "[verify]" not in result.stdout
    assert result.stderr.endswith(f"\n{cli.CONFIRM_DECLINED}\n")
    assert (flavor / CONFIG).read_bytes() == before
    assert guard.history() == ()


def test_cvar_applies_and_undo_restores(flavor: Path) -> None:
    before = (flavor / CONFIG).read_bytes()
    rep = _cvar_json("CHECKADDONVERSION", "0", "--yes")
    after = (flavor / CONFIG).read_bytes()
    assert rep.written and rep.previous == [] and rep.name == "checkAddonVersion"
    assert after == before + b'SET checkAddonVersion "0"\n'
    assert _sha(after) == rep.edited_sha256 and _sha(before) == rep.target_sha256
    (record,) = guard.history()
    assert record.id == rep.transaction and record.label == "cvar set checkAddonVersion 0"
    again = _cvar_json("checkAddonVersion", "1", "--yes")
    assert again.previous == ["0"]
    assert (flavor / CONFIG).read_bytes() == before + b'SET checkAddonVersion "1"\n'
    _undo()
    assert (flavor / CONFIG).read_bytes() == after
    _undo()  # the undo record is the newest now; a second undo redoes it
    assert (flavor / CONFIG).read_bytes() == before + b'SET checkAddonVersion "1"\n'


def test_cvar_same_value_writes_nothing(flavor: Path) -> None:
    (flavor / CONFIG).write_bytes((flavor / CONFIG).read_bytes() + b'SET checkAddonVersion "1"\n')
    out = ok("cvar", "set", "checkAddonVersion", "1").stdout
    assert "is already" in out and "Nothing to change." in out
    assert guard.history() == ()


@pytest.mark.parametrize(("name", "value"), [("farclip", "8000"), ("checkAddonVersion", "yes")])
def test_cvar_other_names_or_values_are_usage_errors(flavor: Path, name: str, value: str) -> None:
    before = (flavor / CONFIG).read_bytes()
    result = run("cvar", "set", name, value, "--yes")
    assert result.exit_code == 2, (result.stdout, result.stderr)
    assert (flavor / CONFIG).read_bytes() == before


def test_cvar_refused_while_the_client_runs(flavor: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = (flavor / CONFIG).read_bytes()
    _running(flavor, monkeypatch)
    result = run("cvar", "set", "checkAddonVersion", "0", "--yes")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert (flavor / CONFIG).read_bytes() == before
    assert guard.history() == ()


def test_cvar_expect_pins_the_plan_constructed(flavor: Path) -> None:
    plan = run("cvar", "set", "checkAddonVersion", "0", "--json", input="")
    rep = cli.CVarSetReport.model_validate_json(plan.stdout)
    pin = f"{rep.target_sha256}:{rep.edited_sha256}"
    changed = (flavor / CONFIG).read_bytes() + b'SET farclip "7000"\n'
    (flavor / CONFIG).write_bytes(changed)
    refused = run("cvar", "set", "checkAddonVersion", "0", "--yes", f"--expect={pin}")
    assert refused.exit_code == 3, (refused.stdout, refused.stderr)
    assert (flavor / CONFIG).read_bytes() == changed
    plan = run("cvar", "set", "checkAddonVersion", "0", "--json", input="")
    rep = cli.CVarSetReport.model_validate_json(plan.stdout)
    done = _cvar_json(
        "checkAddonVersion", "0", "--yes", f"--expect={rep.target_sha256}:{rep.edited_sha256}"
    )
    assert done.written


def test_no_config_wtf_is_refused_constructed(flavor: Path) -> None:
    (flavor / CONFIG).unlink()
    result = run("cvar", "set", "checkAddonVersion", "0", "--yes")
    assert result.exit_code == 1, (result.stdout, result.stderr)
    assert not (flavor / CONFIG).exists()


# ─── sv remove-orphans ───────────────────────────────────────────────────────


def _orphans_json(*args: str) -> cli.SvRemoveOrphansReport:
    return cli.SvRemoveOrphansReport.model_validate_json(
        ok("sv", "remove-orphans", *args, "--json").stdout
    )


def test_orphans_are_the_ones_sv_list_lists(flavor: Path) -> None:
    listed = cli.SvListReport.model_validate_json(ok("sv", "list", "--orphans", "--json").stdout)
    assert sorted(f.path for f in listed.files) == ORPHANS
    result = run("sv", "remove-orphans", "--json", input="")
    assert result.exit_code == 1
    rep = cli.SvRemoveOrphansReport.model_validate_json(result.stdout)
    assert sorted(f.path for f in rep.files) == ORPHANS
    for f in rep.files:
        assert f.sha256 == _sha((flavor / f.path).read_bytes())
    assert rep.total_bytes == sum((flavor / p).stat().st_size for p in ORPHANS)
    assert rep.orphans_sha256 is not None and not rep.written


def test_orphans_plan_removes_nothing(flavor: Path) -> None:
    tree = _snapshot_tree(flavor)
    result = run("sv", "remove-orphans", input="")
    assert result.exit_code == 1, (result.stdout, result.stderr)
    assert "Remove 5 SavedVariables files of 3 addons" in result.stdout
    for path in ORPHANS:
        assert path in result.stdout
    assert result.stderr.endswith(f"\n{cli.CONFIRM_DECLINED}\n")
    assert _snapshot_tree(flavor) == tree
    assert guard.history() == ()


def test_orphans_removed_in_one_transaction_and_undo_brings_them_back(flavor: Path) -> None:
    tree = _snapshot_tree(flavor)
    rep = _orphans_json("--yes")
    assert rep.written
    for path in ORPHANS:
        assert not (flavor / path).exists()
    left = _snapshot_tree(flavor)
    assert left == {k: v for k, v in tree.items() if k not in ORPHANS}
    (record,) = guard.history()
    assert record.id == rep.transaction and record.label == "sv remove-orphans"
    assert sorted((p.path, p.before, p.after) for p in record.paths) == [
        (p, _sha(tree[p]), None) for p in ORPHANS
    ]
    _undo()
    assert _snapshot_tree(flavor) == tree


def test_orphans_of_one_addon_and_one_character(flavor: Path) -> None:
    tree = _snapshot_tree(flavor)
    rep = _orphans_json("--addon", "purist", "--character", CHARACTER, "--yes")
    assert [f.path for f in rep.files] == [f"{CHAR_DIR}/SavedVariables/Purist.lua"]
    assert rep.account == ACCOUNT and rep.character == f"1/{CHARACTER}"
    assert set(tree) - set(_snapshot_tree(flavor)) == {f"{CHAR_DIR}/SavedVariables/Purist.lua"}


def test_no_orphans_says_so(flavor: Path) -> None:
    out = ok("sv", "remove-orphans", "--addon", "Baganator").stdout
    assert "No SavedVariables file is left" in out
    rep = _orphans_json("--addon", "Baganator")
    assert rep.files == [] and rep.orphans_sha256 is None
    assert guard.history() == ()


def test_orphans_refused_while_the_client_runs(
    flavor: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = _snapshot_tree(flavor)
    _running(flavor, monkeypatch)
    result = run("sv", "remove-orphans", "--yes")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert _snapshot_tree(flavor) == tree
    assert guard.history() == ()


def test_orphans_expect_refuses_a_changed_file_constructed(flavor: Path) -> None:
    plan = run("sv", "remove-orphans", "--json", input="")
    rep = cli.SvRemoveOrphansReport.model_validate_json(plan.stdout)
    target = flavor / ORPHANS[0]
    target.write_bytes(target.read_bytes() + b"\n")
    tree = _snapshot_tree(flavor)
    result = run("sv", "remove-orphans", "--yes", f"--expect={rep.orphans_sha256}")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert _snapshot_tree(flavor) == tree
    assert guard.history() == ()


def test_orphans_expect_lets_the_confirmed_run_remove(flavor: Path) -> None:
    plan = run("sv", "remove-orphans", "--json", input="")
    rep = cli.SvRemoveOrphansReport.model_validate_json(plan.stdout)
    done = _orphans_json("--yes", f"--expect={rep.orphans_sha256}")
    assert done.written and done.orphans_sha256 == rep.orphans_sha256


def test_orphans_expect_with_nothing_left_is_refused(flavor: Path) -> None:
    plan = run("sv", "remove-orphans", "--json", input="")
    rep = cli.SvRemoveOrphansReport.model_validate_json(plan.stdout)
    _orphans_json("--yes")
    result = run("sv", "remove-orphans", "--yes", f"--expect={rep.orphans_sha256}")
    assert result.exit_code == 3


def test_orphans_expect_not_a_sha256_is_a_usage_error(flavor: Path) -> None:
    assert run("sv", "remove-orphans", "--expect=abc").exit_code == 2


# ─── review round 1 (M25-41) ─────────────────────────────────────────────────


def test_cvar_lone_cr_last_line_is_a_usage_refusal_with_json_constructed(flavor: Path) -> None:
    (flavor / CONFIG).write_bytes((flavor / CONFIG).read_bytes() + b'SET constructed "1"\r')
    result = run("cvar", "set", "checkAddonVersion", "0", "--yes", "--json")
    assert result.exit_code == 2, (result.stdout, result.stderr)
    assert "carriage return" in result.stdout
    assert guard.history() == ()


def test_a_blizzard_name_with_no_folder_gets_a_note_constructed(flavor: Path) -> None:
    data = (flavor / ADDONS_TXT).read_bytes() + b"Blizzard_CompactRaidFrames: enabled\r\n"
    (flavor / ADDONS_TXT).write_bytes(data)
    result = run(
        "addons", "disable", "Blizzard_CompactRaidFrames", "--character", CHARACTER, input=""
    )
    assert result.exit_code == 1, (result.stdout, result.stderr)
    assert "part of the game's own interface" in result.stdout
    assert "is not confirmed" in result.stdout


def test_enable_points_to_the_out_of_date_switch(flavor: Path) -> None:
    rep = cli.AddonsStateReport.model_validate_json(
        run(
            "addons", "enable", "BanterBlocker", "--character", CHARACTER, "--json", input=""
        ).stdout
    )
    # BanterBlocker is enabled already: nothing to change, no plan
    assert rep.changes == []
    result = run("addons", "disable", "BanterBlocker", "--character", CHARACTER, "--yes")
    assert result.exit_code == 0
    result = run("addons", "enable", "BanterBlocker", "--character", CHARACTER, input="")
    assert "wowlab cvar set checkAddonVersion 0" in result.stdout


def test_disable_names_the_installed_addons_that_need_it_constructed(flavor: Path) -> None:
    dep = flavor / "Interface" / "AddOns" / "NeedsBaganator"
    dep.mkdir()
    (dep / "NeedsBaganator.toc").write_bytes(
        b"## Interface: 11508\r\n## RequiredDeps: Baganator\r\nmain.lua\r\n"
    )
    result = run("addons", "disable", "Baganator", "--character", CHARACTER, input="")
    assert "Installed addons that need Baganator and will not load without it: " in result.stdout
    assert "NeedsBaganator" in result.stdout


def test_another_copy_for_the_same_first_name_is_named_and_left_constructed(
    flavor: Path,
) -> None:
    twin = flavor / ACCOUNT_DIR / "Rizzen" / "Sandgraal"
    twin.mkdir(parents=True)
    other = b"Questie: enabled\r\n"
    (twin / "AddOns.txt").write_bytes(other)
    rep = _state_json("disable", "Questie", "--character", f"1/{CHARACTER}", "--yes")
    twin_path = f"{ACCOUNT_DIR}/Rizzen/Sandgraal/AddOns.txt"
    assert any(twin_path in n and "did not change it" in n for n in rep.notes), rep.notes
    assert (twin / "AddOns.txt").read_bytes() == other


def _orphans_refused(flavor: Path) -> None:
    tree = _snapshot_tree(flavor)
    listed = cli.SvListReport.model_validate_json(ok("sv", "list", "--orphans", "--json").stdout)
    assert listed.files == [] and listed.notes[0].startswith("Not judged: ")
    result = run("sv", "remove-orphans", "--yes")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert "nothing was removed" in result.stderr
    assert _snapshot_tree(flavor) == tree
    assert guard.history() == ()


def test_orphans_refused_when_addons_folder_is_a_link_constructed(
    flavor: Path, tmp_path: Path
) -> None:
    real = tmp_path / "shared-AddOns"
    shutil.move(flavor / "Interface" / "AddOns", real)
    (flavor / "Interface" / "AddOns").symlink_to(real, target_is_directory=True)
    _orphans_refused(flavor)


def test_orphans_refused_when_interface_is_a_link_constructed(flavor: Path, tmp_path: Path) -> None:
    real = tmp_path / "shared-Interface"
    shutil.move(flavor / "Interface", real)
    (flavor / "Interface").symlink_to(real, target_is_directory=True)
    _orphans_refused(flavor)


def test_orphans_refused_when_addons_folder_is_missing_constructed(flavor: Path) -> None:
    (flavor / "Interface" / "AddOns").rename(flavor / "Interface" / "AddOns-off")
    _orphans_refused(flavor)


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs a POSIX non-root user"
)
def test_orphans_refused_when_addons_folder_is_unreadable_constructed(flavor: Path) -> None:
    folder = flavor / "Interface" / "AddOns"
    folder.chmod(0)
    try:
        _orphans_refused(flavor)
    finally:
        folder.chmod(0o755)


def test_orphans_refused_when_the_scan_is_truncated_constructed(
    flavor: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(layout.Limits.model_fields["max_entries"], "default", 3)
    layout.Limits.model_rebuild(force=True)
    assert layout.Limits().max_entries == 3
    try:
        scan = layout.Layout(flavor).addons_scan()
        assert scan.problem is not None and "more entries" in scan.problem
    finally:
        monkeypatch.undo()
        layout.Limits.model_rebuild(force=True)


def test_an_addon_folder_that_is_a_link_keeps_its_saved_data_constructed(
    flavor: Path, tmp_path: Path
) -> None:
    addons = flavor / "Interface" / "AddOns"
    shutil.move(addons / "BanterBlocker", tmp_path / "BanterBlocker")
    (addons / "BanterBlocker").symlink_to(tmp_path / "BanterBlocker", target_is_directory=True)
    banter = f"{ACCOUNT_DIR}/SavedVariables/BanterBlocker.lua"
    listed = cli.SvListReport.model_validate_json(ok("sv", "list", "--orphans", "--json").stdout)
    assert banter not in {f.path for f in listed.files}
    assert any("BanterBlocker" in n and "is a link" in n for n in listed.notes), listed.notes
    rep = _orphans_json("--yes")
    assert banter not in {f.path for f in rep.files}
    assert (flavor / banter).exists()


@pytest.mark.parametrize("change", ["problem", "unjudged"])
def test_orphans_rolled_back_when_the_addons_change_under_the_lock_constructed(
    flavor: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    tree = _snapshot_tree(flavor)
    real = layout.Layout.addons_scan
    calls = {"n": 0}

    def scan(self: layout.Layout) -> layout.AddonsScan:
        found = real(self)
        calls["n"] += 1
        if calls["n"] < 2:
            return found
        if change == "problem":
            return found.model_copy(update={"problem": "constructed"})
        return found.model_copy(update={"unjudged": ("Purist",)})

    monkeypatch.setattr(layout.Layout, "addons_scan", scan)
    result = run("sv", "remove-orphans", "--yes")
    assert result.exit_code == 3, (result.stdout, result.stderr)
    assert "rolled back" in result.stderr
    assert _snapshot_tree(flavor) == tree


def test_orphans_plan_names_the_curseforge_sync(flavor: Path) -> None:
    result = run("sv", "remove-orphans", input="")
    assert "CurseForge app" in result.stdout


# ─── review round 2 (M25-41) ─────────────────────────────────────────────────


def test_orphans_refused_when_addons_is_a_regular_file_constructed(flavor: Path) -> None:
    folder = flavor / "Interface" / "AddOns"
    shutil.rmtree(folder)
    folder.write_bytes(b"constructed: not a folder (a Finder alias, say)")
    _orphans_refused(flavor)


def test_orphans_refused_when_interface_is_a_regular_file_constructed(flavor: Path) -> None:
    folder = flavor / "Interface"
    shutil.rmtree(folder)
    folder.write_bytes(b"constructed: not a folder (a Finder alias, say)")
    _orphans_refused(flavor)
