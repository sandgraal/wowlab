"""`wowlab char advise` and `char proposal` (M25-20, ADR-0032 stage one,
docs/LAB_PLAN.md §16.5 F4 and the F3 note of 2026-12-01).

The install is the real `macos-70888` capture (`fixtures/macos-70888/`,
build 1.60.1.70888) copied into `tmp_path` with its flavor folder named as
its provenance row says (`_forever_`): one account (`LABACCOUNTA`), one
character (`1/Sandgraal-Rizzen`, a schema-4 record with gear, action bars,
bindings and spellbook), its real `macros-cache.txt` (29 macros, many named
" ") and `bindings-cache.wtf`. The packet written for it is compared with
`snapshots/char_advise/macos-70888-Sandgraal-Rizzen.txt` (the golden);
`WOWLAB_UPDATE_SNAPSHOTS=1` rewrites it instead. The coach's findings are
graded on one real combat log of the same character from a later capture
(`macos-71139/`, `cross-capture`, said in the test id), copied alone so
which log is the newest does not depend on file times.

Inputs labelled `constructed` are hostile or boundary cases (L8): a
character macro added to the copy's `macros-cache.txt` holding made-up
identifiers (an email address, a BattleTag, a player GUID, the home folder
and the account folder's name) beside another player's name, and proposals
written by the tests. Nothing here reads or writes a real install:
`WOWLAB_WOW_ROOT` points at the copy, and the user data and config folders
are redirected into `tmp_path`. No test makes a network request: the
socket's connect raises for the whole module.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import socket
import time
from pathlib import Path
from typing import Any

import platformdirs
import pytest
from typer.testing import CliRunner

from wowlab_core import advice, cli, install, proposal

FIXTURES = Path(__file__).resolve().parent / "fixtures"
CAPTURE = FIXTURES / "macos-70888"
LOG = FIXTURES / "macos-71139/forever/Logs/WoWCombatLog-080227_122158.txt"
SNAPSHOTS = Path(__file__).resolve().parent / "snapshots" / "char_advise"
UPDATE = os.environ.get("WOWLAB_UPDATE_SNAPSHOTS") == "1"
FLAVOR = "_forever_"  # the provenance row's flavor folder; tests may name it (L6)
ACCOUNT = "LABACCOUNTA"
WHO = "1/Sandgraal-Rizzen"
NAME = "Sandgraal-Rizzen"
CHAR_DIR = f"WTF/Account/{ACCOUNT}/{WHO}"

runner = CliRunner()


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: Any, **__: Any) -> None:
        raise AssertionError("a network request was made")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture(autouse=True)
def user_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data = tmp_path / "userdata" / "wowlab"
    config = tmp_path / "userconfig" / "wowlab"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: data)
    monkeypatch.setattr(platformdirs, "user_config_path", lambda *a, **k: config)
    return data


@pytest.fixture
def flavor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    shutil.copy2(CAPTURE / ".build.info", root / ".build.info")
    shutil.copytree(CAPTURE / "forever", root / FLAVOR)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.chdir(tmp_path)
    return root / FLAVOR


def run(*args: str, stdin: str | None = None) -> Any:
    return runner.invoke(cli.app, list(args), input=stdin, terminal_width=10_000)


def ok(*args: str) -> Any:
    result = run(*args)
    assert result.exit_code == 0, (result.stdout, result.stderr, result.exception)
    return result


def advise() -> cli.CharAdviseReport:
    return cli.CharAdviseReport.model_validate_json(ok("char", "advise", "--json").stdout)


def _state(path: Path) -> dict[str, tuple[bytes | None, int]]:
    return {
        p.relative_to(path).as_posix(): (
            p.read_bytes() if p.is_file() else None,
            p.stat().st_mtime_ns,
        )
        for p in sorted(path.rglob("*"))
    }


# ─── the packet ──────────────────────────────────────────────────────────────


def test_the_packet_matches_its_golden(flavor: Path, user_dirs: Path) -> None:
    report = advise()
    path = SNAPSHOTS / f"macos-70888-{NAME}.txt"
    if UPDATE:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(report.text, encoding="utf-8", newline="\n")
    assert path.is_file(), f"no snapshot {path.name}; run with WOWLAB_UPDATE_SNAPSHOTS=1"
    assert report.text == path.read_text(encoding="utf-8")


def test_the_packet_is_one_file_in_the_data_folder_and_the_install_is_untouched(
    flavor: Path, user_dirs: Path
) -> None:
    before = _state(flavor.parent)
    report = advise()
    assert _state(flavor.parent) == before
    written = user_dirs / "advice" / FLAVOR / ACCOUNT / "1" / f"{NAME}.txt"
    assert Path(report.file) == written
    data = written.read_bytes()
    assert data == report.text.encode("utf-8")
    assert report.bytes == len(data) and report.sha256 == hashlib.sha256(data).hexdigest()
    assert [p.name for p in written.parent.iterdir()] == [written.name]  # no temp left
    assert report.character == WHO and report.proposal_character == NAME
    assert {s.name: s.included for s in report.sections} == {
        "gear": True,
        "keys": True,
        "macros": True,
        "coach": True,
        "costs": True,
    }
    # A second run replaces the packet whole.
    assert advise().text == report.text
    assert [p.name for p in written.parent.iterdir()] == [written.name]


def test_the_packet_holds_the_parts_adr_0032_names(flavor: Path) -> None:
    text = advise().text
    for heading in (
        "## Gear",
        "## Keys",
        "## Macros",
        "## Key coach",
        "## Key costs",
        "## How to answer: a proposal",
        "## Three worked examples",
    ):
        assert f"\n{heading}\n" in text, heading
    assert "Main Hand: Curved Dagger of Magic (item 2632, item level 14, Uncommon)" in text
    assert "- 1: ACTIONBUTTON1: Action Button 1 (Action Bar): casts Corruption" in text
    # Macros by scope and id, the real capture's blank names kept as they are.
    assert '[character 0100000000000002] " ": 78 of 255 characters' in text
    assert "  | /cast [@mouseover,harm,nodead][harm,nodead] Corruption" in text
    assert "found (body line 2): spell-not-in-spellbook: 'Health Funnel'" in text
    assert "Modifiers add: ALT 2, CTRL 2, META 2, SHIFT 1" in text
    assert "[verify]" not in text and "(not yet confirmed)" in text


def test_the_packet_states_the_f3_rules_of_2026_12_01(flavor: Path) -> None:
    text = advise().text
    flat = " ".join(text.split())
    # Macros addressed by scope and id, never by name; names may repeat.
    assert "Macros are addressed by scope and id, never by name." in flat
    assert "a macro add may repeat a name" in flat
    # A patch is a plain unified diff; git's extended headers are refused.
    assert "diff is one plain unified diff of that one file" in flat
    assert "Git's extended headers (diff --git, index, rename, copy, mode, new file, " in flat
    assert "binary patches are refused" in flat
    # The code-line rule, read narrowly.
    assert "/run, /script, /console, /dump, /tinspect" in flat
    assert "a line of the same macro; it cannot be copied into another macro" in flat
    # Every op and every reason code the validator has is explained.
    for op in proposal.OPS:
        assert f'op = "{op}"  {advice.OP_WORDS[op]}' in text, op
    for rule in proposal.RULES:
        assert f"  {rule}: {advice.RULE_WORDS[rule]}\n" in text, rule
    assert set(advice.OP_WORDS) == set(proposal.OPS)
    assert set(advice.RULE_WORDS) == set(proposal.RULES)


def _examples(text: str) -> list[str]:
    """The three worked proposals, each line's two-space margin taken off."""
    part = text.split("## Three worked examples", 1)[1]
    blocks = re.split(r"\nExample \d: [^\n]*\n\n", part)[1:]
    out = []
    for block in blocks:
        body = block.split("\n\nIn a real proposal", 1)[0]
        body = re.split(r"\n\n(?=Example )", body)[0]
        out.append("\n".join(line[2:] for line in body.splitlines()) + "\n")
    return out


def test_the_worked_examples_are_proposals_the_checker_reads(flavor: Path) -> None:
    text = advise().text
    first, second, third = _examples(text)
    # Examples 1 and 2 pass for the fixture's character as they stand.
    for example in (first, second):
        result = ok("char", "proposal", example, "--json")
        checked = cli.ProposalCheckReport.model_validate_json(result.stdout)
        assert checked.ok, checked.reasons
    checked2 = cli.ProposalCheckReport.model_validate_json(
        ok("char", "proposal", second, "--json").stdout
    )
    assert checked2.changes[0].fields["body"] == (
        "#showtooltip Corruption\n/cast [@mouseover,harm,nodead][harm,nodead] Corruption"
    )
    # Example 3 is shaped right, and refused only for what this install lacks:
    # no account macro of that id, no such addon.
    result = run("char", "proposal", third, "--json")
    assert result.exit_code == 1
    refused = cli.ProposalCheckReport.model_validate_json(result.stdout)
    assert not refused.ok and refused.changes == []
    assert {r.rule for r in refused.reasons} <= {"macro-missing", "patch-addon", "patch-path"}
    assert "macro-missing" in {r.rule for r in refused.reasons}


def test_the_coach_part_holds_the_coachs_findings_cross_capture(flavor: Path) -> None:
    (flavor / "Logs").mkdir()
    shutil.copy2(LOG, flavor / "Logs" / LOG.name)
    text = advise().text
    coach = text.split("## Key coach", 1)[1].split("## Key costs", 1)[0]
    assert f"Combat log: {LOG.name}" in coach
    assert "- cast with no key: Skinning, 1 cast: on no action slot" in coach
    assert "- cannot judge bound-never-cast: withheld:" in coach


def test_redaction_leaves_names_and_takes_account_level_identifiers_constructed(
    flavor: Path,
) -> None:
    home = str(Path.home())
    macros = flavor / CHAR_DIR / "macros-cache.txt"
    hostile = (
        'VER 3 0100000000000099 "Mail" "134400"\n'
        "/w Othername-Otherrealm mail lab.player@example.invalid or Labtag#12345\n"
        f"/say {ACCOUNT} Player-9999-00000002 {home}/notes\n"
        "END\n"
    )
    macros.write_bytes(macros.read_bytes() + hostile.encode("utf-8"))
    report = advise()
    text = report.text
    assert "Othername-Otherrealm" in text  # another player's name stays (2026-11-23)
    assert "Sandgraal-Rizzen" in text and "Sandgraal" in text
    for gone in (
        "lab.player@example.invalid",
        "Labtag#12345",
        ACCOUNT,
        "Player-9999-00000002",
        home,
    ):
        assert gone not in text, gone
    assert "<EMAIL>" in text and "<BATTLETAG>" in text and "<ACCOUNT>" in text
    assert "<GUID>" in text and "<HOME>" in text
    # The file holds what was redacted, not the raw text.
    assert Path(report.file).read_text(encoding="utf-8") == text


def test_an_invisible_character_does_not_hide_an_address_or_a_tag_constructed(
    flavor: Path,
) -> None:
    """Each field is redacted before it is escaped, so a zero-width space
    before `@` or `#` cannot split the address or tag from its pattern."""
    zwsp = chr(0x200B)  # written by number, never as itself
    macros = flavor / CHAR_DIR / "macros-cache.txt"
    hostile = (
        'VER 3 0100000000000097 "Mail" "134400"\n'
        f"/w Othername lab.player{zwsp}@example.invalid or Labtag{zwsp}#12345\n"
        "END\n"
    )
    macros.write_bytes(macros.read_bytes() + hostile.encode("utf-8"))
    text = advise().text
    assert "example.invalid" not in text and "#12345" not in text
    assert "Labtag" not in text and "lab.player" not in text
    assert "/w Othername <EMAIL> or <BATTLETAG>" in text


def test_a_key_or_token_is_left_out_constructed(flavor: Path) -> None:
    macros = flavor / CHAR_DIR / "macros-cache.txt"
    tokens = (
        "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2",
        "sk-ant-" + "api03-abcdefGHIJKL0123456789",
        "deadbeefcafef00d" + "0123456789abcdef",
    )
    hostile = (
        'VER 3 0100000000000096 "Keys" "134400"\n'
        f"/say {tokens[0]}\n/say {tokens[1]}\n/say api_key={tokens[2]}\n"
        "END\n"
    )
    macros.write_bytes(macros.read_bytes() + hostile.encode("utf-8"))
    report = advise()
    for gone in tokens:
        assert gone not in report.text, gone
    assert "  | /say api_key=<KEY>\n" in report.text
    assert report.text.count("<KEY>") == 3
    # Key bindings and the grammar's examples are not key-shaped.
    assert 'key = "SHIFT-2"' in report.text and 'key = "CTRL-F"' in report.text


def test_the_token_pass_keeps_what_is_not_key_shaped_constructed() -> None:
    red = advice._tokens
    for kept in (
        "key = " + '"CTRL-SHIFT-' + 'NUMPAD1"',  # split so a secret scanner reads no key
        "keybind: ACTIONBUTTON12",
        'id = "0100000000000002"',
        "the sk-ill of a mage",
        "token: Mageweave",
        "keyring: 1",
    ):
        assert red(kept) == kept, kept
    assert red("api_key = " + "0123456789" + "abcdef0123") == "api_key = <KEY>"
    made_up = "aB3dE5gH7j" + "K9mN1pQ3sT5"  # constructed, split for the secret scanner
    assert red('password = "' + made_up + '"') == 'password = "<KEY>"'
    assert red("token: " + made_up) == "token: <KEY>"
    assert red("Authorization: Bearer abcdef123456.xyz") == "Authorization: Bearer <KEY>"


@pytest.mark.parametrize(
    "run",
    [
        "key-" * 1000 + "x",
        "key-" * 1000 + "=" + "a" * 4000,
        "_" * 4000 + ":",
        "a-" * 2000 + "b",
        "key=" * 4000,
        "eyJa-" * 1000,
    ],
    ids=["key-run", "key-run-value", "underscores", "hyphens", "key-equals", "jwt-no-dot"],
)
def test_the_token_pass_is_fast_on_a_long_word_run_constructed(run: str) -> None:
    """A long run of letters and hyphens (4,000 characters) took a pattern
    that searched for the keyword inside the run cubic time; it is taken
    whole now, so the pass stays linear."""
    started = time.perf_counter()
    advice._tokens(run)
    advice._tokens(f"/say {run} and {run}")
    assert time.perf_counter() - started < 0.5


def test_the_packet_names_no_path_and_no_account(flavor: Path, tmp_path: Path) -> None:
    text = advise().text
    assert str(tmp_path) not in text
    assert ACCOUNT not in text and "WTF/" not in text and "SavedVariables" not in text
    assert "WowLab.lua" not in text and "Player-" not in text


def test_a_control_character_in_a_macro_is_shown_never_applied_constructed(
    flavor: Path,
) -> None:
    macros = flavor / CHAR_DIR / "macros-cache.txt"
    rlo, separator = chr(0x202E), chr(0x2028)  # written by number, never as themselves
    hostile = f'VER 3 0100000000000098 "x" "134400"\n/say a{rlo}b{separator}c\x1bd\nEND\n'
    macros.write_bytes(macros.read_bytes() + hostile.encode("utf-8"))
    text = advise().text
    assert "  | /say a<U+202E>b<U+2028>c<U+001B>d\n" in text
    assert not {rlo, separator, "\x1b"} & set(text)


def test_text_output_says_where_and_what_next(flavor: Path) -> None:
    out = ok("char", "advise").stdout
    assert out.startswith(f"Advice packet for {WHO}: ")
    assert "5 parts written." in out
    assert "check the proposal it writes with wowlab char proposal --file" in out
    assert "notes: --notes shows them" in out


# ─── char proposal ─────────────────────────────────────────────────────

GOOD = (
    f'character = "{NAME}"\n\n[[change]]\nop = "bind"\nkey = "SHIFT-9"\ncommand = "ACTIONBUTTON8"\n'
)
CODE = (
    f'character = "{NAME}"\n\n[[change]]\nop = "macro set"\nscope = "character"\n'
    "id = \"0100000000000002\"\nbody = '''#showtooltip Corruption\n/run print(1)'''\n"
)


def test_a_passing_proposal_lists_its_changes(flavor: Path) -> None:
    out = ok("char", "proposal", GOOD, "--json").stdout
    report = cli.ProposalCheckReport.model_validate_json(out)
    assert report.ok and report.reasons == []
    assert [(c.op, c.fields) for c in report.changes] == [
        ("bind", {"key": "SHIFT-9", "command": "ACTIONBUTTON8"})
    ]
    text = ok("char", "proposal", GOOD).stdout
    assert text.startswith(f"The proposal passes for {WHO}: 1 change.")


def test_a_refused_proposal_exits_1_with_every_reason_constructed(flavor: Path) -> None:
    result = run("char", "proposal", CODE, "--json")
    assert result.exit_code == 1
    report = cli.ProposalCheckReport.model_validate_json(result.stdout)
    assert not report.ok and report.changes == []
    assert [(r.rule, r.change) for r in report.reasons] == [("code", 0)]
    text = run("char", "proposal", CODE)
    assert text.exit_code == 1
    assert "The proposal is refused for 1/Sandgraal-Rizzen: 1 reason." in text.stdout
    assert "code (change 1, line 2)" in text.stdout


def test_another_characters_proposal_is_refused_constructed(flavor: Path) -> None:
    other = GOOD.replace(NAME, "Someone-Else")
    result = run("char", "proposal", other, "--json")
    assert result.exit_code == 1
    report = cli.ProposalCheckReport.model_validate_json(result.stdout)
    assert "character" in {r.rule for r in report.reasons}


def test_file_and_stdin_read_the_same_proposal(flavor: Path, tmp_path: Path) -> None:
    path = tmp_path / "proposal.toml"
    path.write_text(GOOD, encoding="utf-8")
    by_file = ok("char", "proposal", "--file", str(path), "--json").stdout
    by_stdin = run("char", "proposal", "-", "--json", stdin=GOOD)
    assert by_stdin.exit_code == 0
    assert by_file == by_stdin.stdout == ok("char", "proposal", GOOD, "--json").stdout


def test_one_proposal_only(flavor: Path, tmp_path: Path) -> None:
    path = tmp_path / "proposal.toml"
    path.write_text(GOOD, encoding="utf-8")
    assert run("char", "proposal").exit_code == 2
    assert run("char", "proposal", GOOD, "--file", str(path)).exit_code == 2


def test_a_file_that_is_not_regular_is_refused_unread_constructed(
    flavor: Path, tmp_path: Path
) -> None:
    result = run("char", "proposal", "--file", str(tmp_path))
    assert result.exit_code == 1
    assert "is not a regular file" in result.stderr


def test_an_oversized_proposal_is_refused_for_size_constructed(
    flavor: Path, tmp_path: Path
) -> None:
    path = tmp_path / "big.toml"
    path.write_bytes(b"#" * (proposal.MAX_BYTES + 10))
    result = run("char", "proposal", "--file", str(path), "--json")
    assert result.exit_code == 1
    report = cli.ProposalCheckReport.model_validate_json(result.stdout)
    assert [r.rule for r in report.reasons] == ["size"]


def _patch(sha: str, diff: str) -> str:
    return (
        f'character = "{NAME}"\n\n[[change]]\nop = "patch"\naddon = "Baganator"\n'
        f'file = "Core.lua"\nversion = "850"\nsha256 = "{sha}"\n'
        f"diff = '''\n{diff}'''\n"
    )


def test_a_patch_is_read_from_the_flavors_addons_and_git_headers_are_refused_constructed(
    flavor: Path,
) -> None:
    # A made-up text file in the real Baganator folder (its TOC says 850).
    core = flavor / "Interface/AddOns/Baganator/Core.lua"
    core.write_bytes(b"local a = 1\nlocal delay = 5\n")
    sha = hashlib.sha256(core.read_bytes()).hexdigest()
    plain = "--- a/Core.lua\n+++ b/Core.lua\n@@ -2,1 +2,1 @@\n-local delay = 5\n+local delay = 2\n"
    report = cli.ProposalCheckReport.model_validate_json(
        ok("char", "proposal", _patch(sha, plain), "--json").stdout
    )
    assert report.ok and report.changes[0].op == "patch"
    assert "after" not in report.changes[0].fields
    assert core.read_bytes() == b"local a = 1\nlocal delay = 5\n"  # checked, never written
    git = "diff --git a/Core.lua b/Core.lua\nindex 0000000..1111111 100644\n" + plain
    result = run("char", "proposal", _patch(sha, git), "--json")
    assert result.exit_code == 1
    refused = cli.ProposalCheckReport.model_validate_json(result.stdout)
    assert [r.rule for r in refused.reasons] == ["format"]


def test_the_shared_proposal_character_is_the_records_and_the_macros(flavor: Path) -> None:
    """`_proposal_checked_character`, the one builder every checker uses: the
    record's binding commands, its learned spells (never a FutureSpell),
    both macro files, no frame, and the flavor's AddOns folder."""
    _, _, lay = cli._open_char(None, None, None)
    acct = cli._select_account(lay, None)
    checked, addons = cli._proposal_checked_character(lay, acct, WHO)
    assert checked.name == NAME and checked.frames == frozenset()
    assert "ACTIONBUTTON8" in checked.binding_commands
    assert checked.spells and checked.macros
    assert "character" in {m.scope for m in checked.macros}  # the capture has no account file
    assert addons is not None and addons.name == "AddOns" and addons.parent.name == "Interface"


def test_checking_writes_nothing(flavor: Path, user_dirs: Path) -> None:
    before = _state(flavor.parent)
    ok("char", "proposal", GOOD)
    run("char", "proposal", CODE)
    assert _state(flavor.parent) == before
    assert not (user_dirs / "advice").exists()


# ─── the library's file rules ────────────────────────────────────────────────


@pytest.mark.parametrize("bad", ["", ".", "..", "a/b", "a\\b", "a\x00b", " a"])
def test_a_part_that_is_not_one_folder_name_is_refused_constructed(
    bad: str, tmp_path: Path
) -> None:
    with pytest.raises(advice.AdviceError):
        advice.packet_path(("f", "a", "r", bad), tmp_path)


def test_save_refuses_a_folder_inside_an_install_constructed(tmp_path: Path) -> None:
    (tmp_path / "game").mkdir()
    (tmp_path / "game" / ".build.info").write_text("", encoding="utf-8")
    with pytest.raises(advice.AdviceError):
        advice.save("x\n", ("f", "a", "r", "c"), folder=tmp_path / "game" / "advice")
    assert not (tmp_path / "game" / "advice").exists()
