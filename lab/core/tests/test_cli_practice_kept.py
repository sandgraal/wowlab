"""`wowlab log practice-save`, `log practice-goal set|remove|list` and
`log practice-trends` (M25-48), and the goals in `log practice --segment`.

Run on a tree copied into `tmp_path` holding two real logs, the owner's beta
fight (`fixtures/macos/`) and open-world fight (`fixtures/macos-71139/`),
with the user data directory redirected into `tmp_path`. The goals and the
two-session trends are CONSTRUCTED (labelled in the test names) on those
real segments: the numbers come from the logs, the targets are chosen. No
test reads or writes a real install; every one that writes checks the tree
is unchanged (L1).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import platformdirs
import pytest
from test_practice import BETA, FIXTURES, FLAVOR
from typer.testing import CliRunner

from wowlab_core import cli, install, practicestore
from wowlab_core.cli import (
    PracticeGoalChangeReport,
    PracticeGoalListReport,
    PracticeReport,
    PracticeSaveReport,
    PracticeTrendsReport,
)

PVP = FIXTURES / "macos-71139" / "forever" / "Logs" / "WoWCombatLog-080227_122158.txt"
runner = CliRunner()


@pytest.fixture(autouse=True)
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    redirected = tmp_path / "userdata"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: redirected / "wowlab")
    return redirected / "wowlab" / "practice.json"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "World of Warcraft"
    flavor = root / FLAVOR
    (flavor / "Logs").mkdir(parents=True)
    shutil.copy2(FIXTURES / "macos-71037" / ".build.info", root / ".build.info")
    shutil.copy2(FIXTURES / "macos-71037" / "forever" / ".flavor.info", flavor / ".flavor.info")
    for log in (BETA, PVP):
        shutil.copy2(log, flavor / "Logs" / log.name)
    monkeypatch.setenv(install.ENV_ROOT, str(root))
    monkeypatch.delenv(install.ENV_FLAVOR, raising=False)
    monkeypatch.chdir(tmp_path)
    return root


def _state(root: Path) -> dict[Path, tuple[bytes, int]]:
    return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}


def run(*args: str) -> Any:
    return runner.invoke(cli.app, list(args))


def _ok(*args: str) -> str:
    result = run(*args)
    assert result.exit_code == 0, (args, result.stdout, result.stderr)
    return str(result.stdout)


def _flat(text: str) -> str:
    return " ".join(text.split())


# ─── log practice-save ───────────────────────────────────────────────────────


def test_save_plans_then_keeps_a_segment(root: Path, store: Path) -> None:
    before = _state(root)
    plan = PracticeSaveReport.model_validate_json(
        _ok("log", "practice-save", "--file", BETA.name, "--segment", "1", "--dry-run", "--json")
    )
    assert plan.dry_run is True and plan.changed is True and plan.sessions == 0
    assert plan.plan_lines[0].startswith(f"Keep session 1: segment 1 of {BETA.name}, 02:16:35 to")
    assert plan.file == str(store) and not store.exists()
    done = PracticeSaveReport.model_validate_json(
        _ok(
            "log", "practice-save", "--file", BETA.name, "--segment", "1",
            "--label", "warlock dummy", "--yes", "--json",
        )
    )  # fmt: skip
    assert done.dry_run is False and done.sessions == 1
    kept = practicestore.read(store)
    assert kept.sessions == (done.session,)
    s = done.session
    assert (s.id, s.label, s.log, s.segment, s.log_patch) == (
        1, "warlock dummy", BETA.name, 1, "1.60.1"
    )  # fmt: skip
    assert {r.name: r.value for r in s.numbers.debuffs}["Corruption"] == 0.6751
    assert _state(root) == before  # L1: the log and the game folder are only read


def test_save_asks_first_and_a_no_keeps_nothing(root: Path, store: Path) -> None:
    result = runner.invoke(cli.app, ["log", "practice-save", "--segment", "1"], input="n\n")
    assert result.exit_code == 1
    assert "Keep session 1" in _flat(result.stdout)
    assert not store.exists()


def test_save_text_says_where_it_kept_it(root: Path, store: Path) -> None:
    text = _flat(_ok("log", "practice-save", "--file", PVP.name, "--segment", "1", "--yes"))
    assert f"Keep session 1: segment 1 of {PVP.name}" in text
    assert "wowlab log practice-trends shows your sessions." in text


def test_save_keeps_a_window_as_one_segment(root: Path, store: Path) -> None:
    out = PracticeSaveReport.model_validate_json(
        _ok(
            "log", "practice-save", "--file", PVP.name, "--segment", "1",
            "--since", "0", "--until", "4000000000", "--yes", "--json",
        )
    )  # fmt: skip
    assert out.session.log == PVP.name and out.session.segment == 1


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (["--segment", "9"], "no segment 9 in"),
        (["--segment", "1", "--file", "nope.txt"], "no combat log 'nope.txt'"),
        (["--segment", "1", "--since", "5", "--until", "4"], "--until is before --since"),
        (["--segment", "1", "--label", "a\tb"], "a label is at most 80"),
    ],
    ids=["no-such-segment", "unknown-log", "until-first", "control-in-label"],
)
def test_save_refusals(root: Path, store: Path, args: list[str], said: str) -> None:
    result = run("log", "practice-save", *args, "--yes")
    assert result.exit_code == 2, result.stdout
    assert said in result.stderr
    assert not store.exists()


def test_save_drops_the_oldest_past_the_bound(
    root: Path, store: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(practicestore, "MAX_SESSIONS", 2)
    for _ in range(2):
        _ok("log", "practice-save", "--segment", "1", "--yes")
    out = PracticeSaveReport.model_validate_json(
        _ok("log", "practice-save", "--segment", "1", "--yes", "--json")
    )
    assert [d.id for d in out.dropped] == [1]
    assert any(line.startswith("Drop the oldest, session 1:") for line in out.plan_lines)
    assert [s.id for s in practicestore.read(store).sessions] == [2, 3]


def test_an_unreadable_store_is_said_and_left_alone(root: Path, store: Path) -> None:
    store.parent.mkdir(parents=True)
    store.write_text("not json", encoding="ascii")
    result = run("log", "practice-save", "--segment", "1", "--yes")
    assert result.exit_code == 1
    assert "practice sessions and goals cannot be read" in _flat(result.stderr)
    assert store.read_text(encoding="ascii") == "not json"


# ─── log practice-goal ───────────────────────────────────────────────────────


def test_goal_set_remove_and_list(root: Path, store: Path) -> None:
    plan = PracticeGoalChangeReport.model_validate_json(
        _ok("log", "practice-goal", "set", "uptime", "95%", "--spell", "Corruption",
            "--dry-run", "--json")
    )  # fmt: skip
    assert plan.plan_lines == ["New goal: Corruption uptime: at least 95%"]
    assert plan.changed is True and plan.goals == [] and not store.exists()
    done = PracticeGoalChangeReport.model_validate_json(
        _ok("log", "practice-goal", "set", "uptime", "95", "--spell", "Corruption", "--yes",
            "--json")
    )  # fmt: skip
    assert done.goal is not None and done.goal.target == 0.95 and done.goals == [done.goal]
    again = PracticeGoalChangeReport.model_validate_json(
        _ok("log", "practice-goal", "set", "uptime", "95", "--spell", "corruption", "--json")
    )
    assert again.changed is False  # the same goal: nothing to confirm
    assert again.plan_lines == [
        "The goal is already Corruption uptime: at least 95%; nothing would change."
    ]
    changed = PracticeGoalChangeReport.model_validate_json(
        _ok("log", "practice-goal", "set", "uptime", "90", "--spell", "Corruption", "--yes",
            "--json")
    )  # fmt: skip
    assert changed.dropped == done.goal
    assert changed.plan_lines == [
        "Goal: Corruption uptime: at least 95% -> Corruption uptime: at least 90%"
    ]
    _ok("log", "practice-goal", "set", "gcd-busy", "90", "--yes")
    listed = PracticeGoalListReport.model_validate_json(
        _ok("log", "practice-goal", "list", "--json")
    )
    assert listed.words == [
        "Corruption uptime: at least 90%",
        "Busy casting or on the global cooldown: at least 90%",
    ]
    assert [m.metric for m in listed.metrics] == [m.metric for m in practicestore.METRICS]
    text = _flat(_ok("log", "practice-goal", "list"))
    assert "Your practice goals: Corruption uptime: at least 90%" in text
    removed = PracticeGoalChangeReport.model_validate_json(
        _ok("log", "practice-goal", "remove", "uptime", "--spell", "CORRUPTION", "--yes", "--json")
    )
    assert removed.dropped is not None and removed.dropped.spell == "Corruption"
    assert [g.metric for g in removed.goals] == ["gcd-busy"]
    none = PracticeGoalChangeReport.model_validate_json(
        _ok("log", "practice-goal", "remove", "uptime", "--spell", "Corruption", "--json")
    )
    assert none.changed is False and none.plan_lines == [
        "There is no goal on uptime of Corruption; nothing would change."
    ]


@pytest.mark.parametrize(
    "args",
    [
        ["log", "practice-goal", "set", "dps", "10", "--yes"],
        ["log", "practice-goal", "remove", "gcd-busy", "--yes"],
        ["log", "practice-save", "--segment", "1", "--yes"],
    ],
    ids=["goal-set", "goal-remove", "save"],
)
def test_a_change_made_meanwhile_is_not_lost(
    root: Path, store: Path, monkeypatch: pytest.MonkeyPatch, args: list[str]
) -> None:
    """Another run writes the store after this one read it (here, while it
    asks): this run is refused and the other run's change is kept."""
    _ok("log", "practice-goal", "set", "gcd-busy", "90", "--yes")

    def meanwhile(question: str, yes: bool) -> None:
        other = practicestore.read(store)
        changed, _, _ = practicestore.set_goal(other, "idle", 0.1)
        practicestore.write(changed, store)

    monkeypatch.setattr(cli, "_confirm", meanwhile)
    result = run(*args)
    assert result.exit_code == 1, result.stdout
    assert "practice.json changed meanwhile; run it again" in _flat(result.stderr)
    kept = practicestore.read(store)
    assert [g.metric for g in kept.goals] == ["gcd-busy", "idle"] and kept.sessions == ()


def test_no_goals_listed(root: Path, store: Path) -> None:
    assert "No practice goals." in _ok("log", "practice-goal", "list")


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (["set", "bogus", "95"], "no number called 'bogus'"),
        (["set", "uptime", "95"], "name it with --spell"),
        (["set", "gcd-busy", "95", "--spell", "Corruption"], "give no --spell"),
        (["set", "gcd-busy", "150"], "a percent is at most 100"),
        (["set", "dps", "fast"], "a number"),
        (["remove", "bogus"], "no number called"),
    ],
    ids=["unknown", "no-spell", "spell-not-taken", "over-100", "not-a-number", "remove-unknown"],
)
def test_goal_refusals(root: Path, store: Path, args: list[str], said: str) -> None:
    result = run("log", "practice-goal", *args, "--yes")
    assert result.exit_code == 2, result.stdout
    assert said in result.stderr
    assert not store.exists()


# ─── grading and trends ──────────────────────────────────────────────────────


def test_log_practice_grades_a_segment_against_the_goals_constructed(root: Path) -> None:
    """The beta fight: Corruption up 67.51% (goal 95%: not met), busy 60.5%
    with every cast taken as 1.5 s (goal at least 50%: met), and no Death
    Coil in it (not graded)."""
    _ok("log", "practice-goal", "set", "uptime", "95", "--spell", "Corruption", "--yes")
    _ok("log", "practice-goal", "set", "gcd-busy", "50", "--yes")
    _ok("log", "practice-goal", "set", "cooldown-use", "50", "--spell", "Death Coil", "--yes")
    report = PracticeReport.model_validate_json(
        _ok("log", "practice", "--file", BETA.name, "--segment", "1", "--json")
    )
    assert [(g.goal.metric, g.value, g.met) for g in report.goals] == [
        ("uptime", 0.6751, False),
        ("gcd-busy", 0.605, True),
        ("cooldown-use", None, None),
    ]
    text = _flat(_ok("log", "practice", "--file", BETA.name, "--segment", "1"))
    assert "Your debuffs on others (up on at least one): Bane of Agony: 80% (20.8 s)" in text
    assert (
        "Goals: 1 of 3 met Corruption uptime (on at least one unit): at least 95%; 68%, not met"
    ) in text
    assert "Death Coil cooldown use: at least 50%; not in this segment" in text
    # The list of segments grades nothing.
    assert PracticeReport.model_validate_json(_ok("log", "practice", "--json")).goals == []


def test_a_debuff_on_before_logging_began_is_said(root: Path) -> None:
    """The open-world fight: Corruption is first seen removed from a unit."""
    report = PracticeReport.model_validate_json(
        _ok("log", "practice", "--file", PVP.name, "--segment", "1", "--json")
    )
    assert report.summary is not None
    corruption = next(d for d in report.summary.debuffs if d.spell_name == "Corruption")
    assert corruption.on_before_log is True
    text = _flat(_ok("log", "practice", "--file", PVP.name, "--segment", "1"))
    assert (
        f"Corruption: {corruption.share * 100:.0f}% ({corruption.seconds:.1f} s) "
        "(on before logging began)"
    ) in text


def test_log_practice_says_an_unreadable_store_and_still_reads(root: Path, store: Path) -> None:
    store.parent.mkdir(parents=True)
    store.write_text("[]", encoding="ascii")
    report = PracticeReport.model_validate_json(_ok("log", "practice", "--segment", "1", "--json"))
    assert report.goals == [] and report.summary is not None
    assert cli._PRACTICE_GOALS_UNREAD in report.notes


def test_trends_across_two_sessions_constructed(root: Path) -> None:
    """Two real fights kept out of order (the later fight first), two goals:
    each session graded, oldest first by when the fight began."""
    _ok("log", "practice-save", "--file", PVP.name, "--segment", "1", "--yes")
    _ok("log", "practice-save", "--file", BETA.name, "--segment", "1", "--label", "beta", "--yes")
    _ok("log", "practice-goal", "set", "uptime", "60", "--spell", "Corruption", "--yes")
    _ok("log", "practice-goal", "set", "idle", "50", "--yes")
    report = PracticeTrendsReport.model_validate_json(_ok("log", "practice-trends", "--json"))
    # The beta fight (2026) began before the open-world fight (2027).
    assert [r.session.id for r in report.rows] == [2, 1]
    assert [r.session.label for r in report.rows] == ["beta", None]
    beta, pvp = report.rows
    assert [g.met for g in beta.grades] == [True, True] and beta.met == 2
    assert beta.grades[0].source == "on_units"
    assert beta.grades[0].words.startswith(
        "Corruption uptime (on at least one unit): at least 60%; "
    )
    corruption = {d.name: d.value for d in pvp.session.numbers.debuffs}["Corruption"]
    assert pvp.grades[0].value == corruption and pvp.grades[0].met is (corruption >= 0.6)
    assert report.goal_words == [
        "Corruption uptime: at least 60%",
        "Idle for a global cooldown or more: at most 50%",
    ]
    assert len(report.characters) == 2 and report.character is None
    assert report.notes and report.metrics[0].metric == "gcd-busy"
    # One character's sessions, by the name alone or with its realm.
    who = beta.session.character
    assert who is not None
    for asked in (who, who.split("-", 1)[0].upper()):
        only = PracticeTrendsReport.model_validate_json(
            _ok("log", "practice-trends", "--character", asked, "--json")
        )
        assert [r.session.id for r in only.rows] == [2]
    text = _flat(_ok("log", "practice-trends"))
    assert (
        "2 practice sessions, oldest first: all characters; --character to pick one "
        f"2. 4/1/2026 02:16:35, {who}, 26 s, beta (timings assumed): busy"
    ) in text
    assert "goals met 2 of 2" in text
    assert "Goals: Corruption uptime: at least 60%" in text
    one = _flat(_ok("log", "practice-trends", "--character", who))
    assert "all characters" not in one
    notes = _flat(_ok("log", "practice-trends", "--notes"))
    assert "counts to the segment's end" in notes and "timed the same way" in notes


def test_no_sessions_kept(root: Path) -> None:
    assert "No practice sessions kept." in _ok("log", "practice-trends")
    assert "No practice sessions kept for Nobody." in _ok(
        "log", "practice-trends", "--character", "Nobody"
    )
    report = json.loads(_ok("log", "practice-trends", "--json"))
    assert report["rows"] == [] and report["goals"] == []


def test_every_change_leaves_the_game_folder_alone(root: Path, store: Path) -> None:
    """L1: the logs and the game folder are read only, whatever runs."""
    before = _state(root)
    _ok("log", "practice-save", "--segment", "1", "--yes")
    _ok("log", "practice-goal", "set", "dps", "10", "--yes")
    _ok("log", "practice-goal", "remove", "dps", "--yes")
    _ok("log", "practice-trends")
    _ok("log", "practice", "--segment", "1")
    assert _state(root) == before
    assert store.is_file() and root not in store.parents
