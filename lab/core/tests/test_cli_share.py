"""`wowlab share show|diff|save` (M22-19).

Every share string is CONSTRUCTED by `_share_build.py` (no addon's string
is copied; `docs/LAB_FORMATS.md` §18). `diff --config` reads the real
captured `Config.wtf` (`fixtures/macos/`, copied into `tmp_path`, its
provenance row's flavor folder); the user data directory is redirected into
`tmp_path`. Nothing reads or writes a real install, and the install copy is
checked to be unchanged after every command here.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest
from _share_build import elvui, grip_cvar
from _user_dirs import redirect_user_dirs
from typer.testing import CliRunner

from wowlab_core import cli, install, sharestring

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CAPTURE = FIXTURES / "macos"
FLAVOR = "_classic_beta_"  # the provenance row's flavor folder; tests may name it (L6)

runner = CliRunner()


def _tree_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        digest.update(path.relative_to(root).as_posix().encode())
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    redirect_user_dirs(monkeypatch, folder)
    return folder


@pytest.fixture
def root(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FLAVOR)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.chdir(tmp_path)
    before = _tree_hash(root)
    yield root
    assert _tree_hash(root) == before, "a share command changed the install"


def run(*args: str, input: str | None = None) -> Any:
    return runner.invoke(cli.app, list(args), input=input, terminal_width=200)


def _json(model: Any, *args: str, input: str | None = None) -> Any:
    result = run(*args, "--json", input=input)
    assert result.exit_code == 0, result.output
    return model.model_validate_json(result.stdout)


PROFILE = {"unitframe": {"units": {"player": {"width": 270, "name": "Me"}}}, "list": [1, True]}


# ─── show ────────────────────────────────────────────────────────────────────


def test_show_text_and_json_constructed(root: Path) -> None:
    text = elvui(PROFILE, "profile", "Main")
    result = run("share", "show", text)
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        'An ElvUI export of the profile "Main": 4 values.',
        "  unitframe.units.player.width = 270",
        '  unitframe.units.player.name = "Me"',
        "  list[1] = 1",
        "  list[2] = true",
        "2 notes: --notes shows them",
    ]
    report = _json(cli.ShareShowReport, "share", "show", text)
    assert (report.kind, report.state, report.values) == ("elvui", "decoded", 4)
    assert report.words == 'An ElvUI export of the profile "Main": 4 values.'
    assert report.caveat is None and report.notes == cli._SHARE_NOTES
    noted = run("share", "show", text, "--notes").stdout
    assert "(not yet confirmed)" in noted and "[verify]" not in noted


def test_show_rows_lists_the_first_and_counts_the_rest_constructed(root: Path) -> None:
    text = elvui({"n": list(range(10))}, "global", None)
    result = run("share", "show", text, "--rows", "3")
    lines = result.stdout.splitlines()
    assert lines[0] == "An ElvUI export of global settings: 10 values."
    assert lines[1:4] == ["  n[1] = 0", "  n[2] = 1", "  n[3] = 2"]
    assert lines[4] == "7 more values not listed; --rows lists more."
    report = _json(cli.ShareShowReport, "share", "show", text, "--rows", "3")
    assert (len(report.rows), report.rows_left_out) == (3, 7)


def test_show_each_answer_that_is_not_a_listing_constructed(root: Path) -> None:
    sealed = run("share", "show", "!GSE3!+QUJD")
    assert sealed.exit_code == 0
    assert sealed.stdout.splitlines()[0] == (
        "A GSE sequence sealed by gse.tools: protected content, not shown."
    )
    marked = run("share", "show", sharestring_gse_marked())
    assert "marked by its author as protected: protected content, not shown." in marked.stdout
    known = run("share", "show", "!WA:2!abc")
    assert known.stdout.splitlines()[0] == (
        "A WeakAuras export. wowlab recognises it and does not read what it holds."
    )
    unknown = run("share", "show", "hello there")
    assert unknown.exit_code == 0
    assert unknown.stdout.startswith("Not a share string wowlab recognises. It knows the strings")
    assert "!GEMSCP1! (GRIP-EMS)" in unknown.stdout


def sharestring_gse_marked() -> str:
    from _share_build import cbor_string

    return cbor_string("!GSE3!", {"MetaData": {"noExport": True}, "Macros": []})


def test_show_refuses_a_hostile_string_with_one_line_constructed(root: Path) -> None:
    result = run("share", "show", "!E2!@@@@")
    assert result.exit_code == 1
    assert result.stdout == ""
    assert "this ElvUI string is not base64" in result.stderr
    as_json = run("share", "show", "!E2!@@@@", "--json")
    assert as_json.exit_code == 1
    error = cli.ErrorReport.model_validate_json(as_json.stdout)
    assert error.kind == "ShareError" and "not base64" in error.message


def test_show_reads_stdin_and_a_file_constructed(root: Path, tmp_path: Path) -> None:
    text = elvui({"a": 1}, "global", None)
    piped = _json(cli.ShareShowReport, "share", "show", "-", input=text + "\n")
    assert piped.state == "decoded"
    implicit = _json(cli.ShareShowReport, "share", "show", input=text)
    assert implicit.sha256 == piped.sha256
    kept = tmp_path / "kept.txt"
    kept.write_text(text[:20] + "\n" + text[20:] + "\n", encoding="utf-8")
    from_file = _json(cli.ShareShowReport, "share", "show", "--file", str(kept))
    assert from_file.sha256 == piped.sha256


def test_show_with_no_string_or_two_is_a_usage_error(root: Path, tmp_path: Path) -> None:
    nothing = run("share", "show", input="")
    assert nothing.exit_code == 2 and "no share string given" in nothing.stderr
    blank = run("share", "show", "   ")
    assert blank.exit_code == 2
    kept = tmp_path / "kept.txt"
    kept.write_text("!WA:2!abc", encoding="utf-8")
    two = run("share", "show", "!WA:2!abc", "--file", str(kept))
    assert two.exit_code == 2 and "give one share string to show" in two.stderr
    missing = run("share", "show", "--file", str(tmp_path / "gone.txt"))
    assert missing.exit_code == 1


# ─── diff ────────────────────────────────────────────────────────────────────


def test_diff_two_strings_constructed(root: Path) -> None:
    first = elvui({"a": 1, "b": "x", "gone": True})
    second = elvui({"a": 2, "b": "x", "new": [1]})
    result = run("share", "diff", first, second)
    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines() == [
        "The second string differs from the first in 3 values.",
        "  changed  a: 1 → 2",
        "  removed  gone (was true)",
        "  added    new[1] = 1",
        "2 notes: --notes shows them",
    ]
    report = _json(cli.ShareDiffReport, "share", "diff", first, second)
    assert report.against == "string" and report.config is None
    assert report.comparison is not None and len(report.comparison.changes) == 3
    same = run("share", "diff", first, " " + first)
    assert same.stdout.splitlines()[0] == "The two are the same string."
    sealed = run("share", "diff", first, "!GSE3!+QUJD")
    assert sealed.stdout.splitlines()[0] == (
        "These two cannot be compared: the second is protected content, not shown."
    )


def test_diff_a_cvar_profile_with_config_wtf(root: Path) -> None:
    # The capture's Config.wtf (real): `lodObjectCullSize "14"` on line 10,
    # `RAIDlodObjectCullSize "27"` on line 118, no nameplateMaxDistance.
    profile = grip_cvar(
        {"lodobjectcullsize": 14, "RAIDlodObjectCullSize": 20, "nameplateMaxDistance": 41},
        label="Twink PvP",
    )
    result = run("share", "diff", profile, "--config")
    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0] == (
        'A GRIP-EMS CVar profile (label "Twink PvP"; CVars 3), against WTF/Config.wtf: '
        "1 the same, 1 different, 1 not set there."
    )
    assert lines[1:4] == [
        "  same     lodobjectcullsize = 14",
        "  differs  RAIDlodObjectCullSize: profile 20, Config.wtf 27 (line 118)",
        "  not set  nameplateMaxDistance: profile 41",
    ]
    report = _json(cli.ShareDiffReport, "share", "diff", profile, "--config")
    assert report.against == "config" and report.config_file == "WTF/Config.wtf"
    assert report.config is not None
    assert [(c.state, c.config_line) for c in report.config.cvars] == [
        ("same", 10),
        ("differs", 118),
        ("not_set", None),
    ]
    assert cli._WHAT_THE_FILE_SAYS in report.notes


def test_diff_config_refuses_another_kind_and_the_wrong_count_constructed(root: Path) -> None:
    other = run("share", "diff", elvui({"a": 1}), "--config")
    assert other.exit_code == 1 and "only a GRIP-EMS CVar profile" in other.stderr
    one = run("share", "diff", elvui({"a": 1}))
    assert one.exit_code == 2 and "give two share strings to compare" in one.stderr
    two = run("share", "diff", "!WA:2!a", "!WA:2!b", "--config")
    assert two.exit_code == 2
    piped_twice = run("share", "diff", "-", "-", input="!WA:2!a")
    assert (
        piped_twice.exit_code == 2
        and "only one string can be read from stdin" in piped_twice.stderr
    )


# ─── save ────────────────────────────────────────────────────────────────────


def test_save_keeps_a_copy_in_the_data_folder_constructed(root: Path, home: Path) -> None:
    text = elvui(PROFILE, "profile", "Main")
    first = _json(cli.ShareSaveReport, "share", "save", text)
    assert first.saved and first.kind == "elvui"
    kept = Path(first.path)
    assert kept.parent == sharestring.default_folder()
    assert home in kept.parents and root not in kept.parents
    assert kept.read_text(encoding="utf-8") == text + "\n"
    again = run("share", "save", text)
    assert again.exit_code == 0
    assert again.stdout.splitlines()[0].startswith("Already saved: ")
    refused = run("share", "save", "hello")
    assert refused.exit_code == 1 and "not saved" in refused.stderr
    shown = _json(cli.ShareShowReport, "share", "show", "--file", first.path)
    assert shown.sha256 == first.sha256


def test_the_reports_round_trip_constructed(root: Path) -> None:
    text = elvui({"a": 1})
    for model, args in (
        (cli.ShareShowReport, ("share", "show", text)),
        (cli.ShareDiffReport, ("share", "diff", text, text)),
    ):
        result = run(*args, "--json")
        parsed = model.model_validate_json(result.stdout)
        assert json.loads(result.stdout) == json.loads(parsed.model_dump_json())
