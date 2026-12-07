"""Practice: compare attempts and see the gaps (M25-14).

A segment's timeline (each cast and each idle stretch of a global cooldown
or more), cooldown drift, two segments compared side by side with the
differences marked, and a window (`--since`, `--until`) that reads a match
from the Live card as one segment; through the library and `wowlab log
practice`.

Graded on the constructed training-dummy log of `test_practice.py`
(labelled `constructed`: every number is known in advance) and on three
real logs: the owner's beta fight (`fixtures/macos/`, build 1.60.1.70009),
the owner's open-world fight (`fixtures/macos-71139/`, build 1.60.1.71139),
and the launch-client slice (`fixtures/macos-71037/`), with the recorded
`SpellCooldowns` subset of 1.60.1.71037 as the spell timing table. No test
reads a real install; the CLI runs on a tree copied into `tmp_path`.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import platformdirs
import pytest
from test_practice import (
    _HEADER,
    BETA,
    CONSTRUCTED,
    FIXTURES,
    FLAVOR,
    LAUNCH,
    TIMING_CSV,
    TIMINGS,
    _cast,
    _entries,
    _rec,
    _scan,
)
from typer.testing import CliRunner

from wowlab_core import cli, combatlog, gamedata, install, practice, worldpvp
from wowlab_core.cli import PracticeReport

PVP = FIXTURES / "macos-71139" / "forever" / "Logs" / "WoWCombatLog-080227_122158.txt"
WARRIOR = "Player-9998-00000004"  # the launch slice's warrior, as test_practice reads it

runner = CliRunner()


def _table() -> dict[int, practice.SpellTiming]:
    return practice.timings_from_rows(gamedata._iter_rows(TIMING_CSV))


def _real(path: Path) -> practice.PracticeSummary:
    (segment,) = practice.find_segments(combatlog.read_log(path)).segments
    return practice.summarize(combatlog.read_log(path), segment, _table())


# ─── the timeline ────────────────────────────────────────────────────────────


def test_the_timeline_of_the_dummy_session_constructed() -> None:
    s = practice.summarize(_entries(), _scan().segments[0], TIMINGS)
    t = s.timeline
    assert t is not None
    assert t.seconds == 15.0
    # Shadow Bolt's 2 s cast from the segment's start; two Corruptions on a
    # 1.5 s global cooldown; Amplify Curse (none) and Shoot (no row) take no time.
    assert [(c.spell_name, c.at, c.start, c.end) for c in t.casts] == [
        ("Shadow Bolt", 2.0, 0.0, 2.0),
        ("Corruption", 3.0, 3.0, 4.5),
        ("Amplify Curse", 5.0, 5.0, 5.0),
        ("Shoot", 7.0, 7.0, 7.0),
        ("Corruption", 11.0, 11.0, 12.5),
    ]
    # 2.0 to 3.0 is shorter than a global cooldown: not on the strip.
    assert [(i.start, i.end, i.seconds, i.gcds, i.after, i.before) for i in t.idle] == [
        (4.5, 11.0, 6.5, 4, "Corruption", "Corruption"),
        (12.5, 15.0, 2.5, 1, "Corruption", None),
    ]
    assert (t.idle_gcds, t.idle_seconds, t.short_idle_seconds) == (5, 9.0, 1.0)


def test_a_one_cast_segment_has_a_timeline_of_no_length_constructed() -> None:
    s = practice.summarize(_entries(), _scan().segments[1], TIMINGS)
    assert s.timeline is not None
    assert s.timeline.seconds == 0.0
    assert [(c.at, c.start, c.end) for c in s.timeline.casts] == [(0.0, 0.0, 0.0)]
    assert s.timeline.idle == ()


@pytest.mark.parametrize("log", [BETA, PVP], ids=["beta-fight", "open-world-fight"])
def test_a_real_timeline_adds_up(log: Path) -> None:
    """Busy, idle on the strip and the short idle stretches make the whole
    segment; each cast lies inside it, in order."""
    s = _real(log)
    t = s.timeline
    assert t is not None
    assert len(t.casts) == s.casts
    assert t.idle_seconds + t.short_idle_seconds + s.gcd.busy_seconds == pytest.approx(
        t.seconds, abs=0.01
    )
    assert [c.at for c in t.casts] == sorted(c.at for c in t.casts)
    for c in t.casts:
        assert 0 <= c.start <= c.end <= t.seconds and c.start <= c.at <= t.seconds
    for i in t.idle:
        assert i.gcds == int(i.seconds // practice.IDLE_GCD_SECONDS) >= 1
    assert t.idle_gcds == sum(i.gcds for i in t.idle)


def test_the_beta_fights_idle_stretches() -> None:
    """Re-graded in review (D1): the Shadow Bolt the bat's Ravage
    interrupted was being cast for 1.9 s, so it is busy, not idle, and the
    stretch after it names the interruption and the debuff."""
    t = _real(BETA).timeline
    assert t is not None
    assert [(f.spell_name, f.start, f.at, f.reason) for f in t.fails] == [
        ("Shadow Bolt", 9.873, 11.779, "Interrupted")
    ]
    assert [(i.start, i.seconds, i.gcds, i.after, i.before) for i in t.idle] == [
        (6.759, 3.114, 2, "Bane of Agony", "Bane of Agony"),
        (11.779, 3.844, 2, "Bane of Agony", "Bane of Agony"),
        (24.461, 1.617, 1, "Shadow Bolt", None),
    ]
    first, interrupted, last = t.idle
    assert (first.failed, first.debuffs, first.died) == ((), (), False)
    assert (interrupted.failed, interrupted.failed_count) == (("Interrupted",), 1)
    assert (interrupted.debuffs, interrupted.debuffs_count) == (("Ravage",), 1)
    assert not last.died and not any(i.after_no_row for i in t.idle)


def test_the_open_world_fight_names_the_stun_the_death_and_the_wand() -> None:
    """The owner's open-world fight: stunned (Cheap Shot), blinded, killed;
    Shoot (the wand) and Skinning have no row in the recorded table, so the
    time after them is not known to be idle."""
    t = _real(PVP).timeline
    assert t is not None
    wand, fight = t.idle
    assert (wand.after, wand.after_no_row) == ("Shoot", True)
    assert fight.died is True
    assert {"Cheap Shot", "Blind"} <= set(fight.debuffs)
    assert "Can't do that while stunned" in fight.failed
    assert fight.failed_count == len(t.fails) == 38
    assert len(fight.failed) == practice.MAX_IDLE_NOTES
    assert fight.casts_inside == 5 and fight.after_no_row is True


def test_a_cast_that_fails_while_being_cast_is_busy_constructed() -> None:
    """A 2 s cast interrupted at 12 s: busy from 10 to 12, then idle."""
    text = "".join(
        [
            _rec(0.0, _HEADER),
            _cast(10.0, 686, "Shadow Bolt", "SPELL_CAST_START"),
            _rec(
                12.0,
                'SPELL_CAST_FAILED,Player-1-0000000A,"Me-Realm-",0x511,0x80000000,'
                '0000000000000000,nil,0x80000000,0x80000000,686,"Shadow Bolt",0x20,"Interrupted"',
            ),
            _cast(20.0, 172, "Corruption"),
        ]
    )
    entries = _entries(text)
    (segment,) = practice.find_segments(entries).segments
    s = practice.summarize(entries, segment, TIMINGS)
    assert s.timeline is not None
    assert [(f.start, f.at, f.reason) for f in s.timeline.fails] == [(0.0, 2.0, "Interrupted")]
    (idle,) = s.timeline.idle
    assert (idle.start, idle.end, idle.failed) == (2.0, 10.0, ("Interrupted",))
    assert s.gcd.busy_seconds == 2.0  # the cast; Corruption's ends past the segment


def test_the_timeline_is_quick_at_the_cast_cap_constructed() -> None:
    """S1: `MAX_SEGMENT_CASTS` casts, each followed by an idle stretch, as a
    hostile or very long log could hold: the strip is built in seconds, not
    minutes (it was quadratic)."""
    import time

    n = practice.MAX_SEGMENT_CASTS
    casts = practice._Casts(None)
    for k in range(n):
        casts.success((686 + k % 7, "Shadow Bolt"), 1000.0 + 3.0 * k)
    began = time.perf_counter()
    t = practice._timeline(casts, practice._Inside(), 1000.0, 1000.0 + 3.0 * n)
    took = time.perf_counter() - began
    assert len(t.casts) == n and len(t.idle) == n
    assert t.idle[1].after == "Shadow Bolt" and t.idle[1].before == "Shadow Bolt"
    assert took < 10.0, took


# ─── cooldown drift ──────────────────────────────────────────────────────────


def test_cooldown_drift_constructed() -> None:
    """A 10 s cooldown used at once, then 5 s after it was ready again; the
    segment ends 5 s after it was used, before it is ready."""
    text = "".join(
        [
            _rec(0.0, _HEADER),
            _cast(10.0, 9001, "Invented Strike"),
            _cast(25.0, 9001, "Invented Strike"),
            _cast(30.0, 686, "Shadow Bolt"),
        ]
    )
    timings = {**TIMINGS, 9001: practice.SpellTiming(gcd_ms=1500, cooldown_ms=10000)}
    entries = _entries(text)
    (segment,) = practice.find_segments(entries, gap=20.0).segments
    s = practice.summarize(entries, segment, timings)
    (cd,) = (c for c in s.cooldowns if c.spell_name == "Invented Strike")
    assert (cd.casts, cd.first_use, cd.drift, cd.ready_unused) == (2, 0.0, 5.0, 5.0)
    assert (cd.ready_from, cd.ready_unused_share) == (0.0, 0.25)


def test_a_cooldown_running_from_an_earlier_pull_is_ready_when_it_came_back_constructed() -> None:
    """C1: used at 10 s, a 30 s cooldown is back at 40 s; the second pull
    starts at 30 s and uses it at 45 s: 5 s ready and unused, ready 10 s in."""
    text = "".join(
        [
            _rec(0.0, _HEADER),
            _cast(10.0, 9001, "Invented Strike"),
            _cast(30.0, 686, "Shadow Bolt"),
            _cast(38.0, 686, "Shadow Bolt"),
            _cast(45.0, 9001, "Invented Strike"),
            _cast(50.0, 686, "Shadow Bolt"),
        ]
    )
    timings = {**TIMINGS, 9001: practice.SpellTiming(gcd_ms=1500, cooldown_ms=30000)}
    entries = _entries(text)
    first, second = practice.find_segments(entries).segments
    s = practice.summarize(entries, second, timings)
    (cd,) = (c for c in s.cooldowns if c.spell_name == "Invented Strike")
    assert (cd.ready_from, cd.first_use, cd.ready_unused) == (10.0, 15.0, 5.0)
    # The first pull's own reading is unchanged: ready from its start.
    s1 = practice.summarize(entries, first, timings)
    (cd1,) = (c for c in s1.cooldowns if c.spell_name == "Invented Strike")
    assert cd1.ready_from == 0.0


def test_an_unused_cooldown_sat_ready_the_whole_segment_constructed() -> None:
    s = practice.summarize(_entries(), _scan().segments[0], TIMINGS)
    by_name = {c.spell_name: c for c in s.cooldowns}
    assert (by_name["Death Coil"].first_use, by_name["Death Coil"].drift) == (None, None)
    assert by_name["Death Coil"].ready_unused == 15.0
    # Used once, 5 s in, and not ready again before the end.
    curse = by_name["Amplify Curse"]
    assert (curse.first_use, curse.drift, curse.ready_unused) == (5.0, None, 5.0)


def test_real_cooldown_drift_on_the_launch_slice() -> None:
    lines = list(combatlog.read_log(LAUNCH))
    (segment,) = practice.find_segments(lines, guids=[WARRIOR]).segments
    s = practice.summarize(lines, segment, _table())
    bloodrage = next(c for c in s.cooldowns if c.spell_name == "Bloodrage")
    assert bloodrage.casts == 1 and bloodrage.drift is None
    assert bloodrage.first_use is not None and 0 <= bloodrage.first_use <= segment.seconds
    # Used once with a 60 s cooldown in a 25.6 s segment: ready only until then.
    assert bloodrage.ready_unused == pytest.approx(bloodrage.first_use)
    for cd in s.cooldowns:
        assert 0 <= cd.ready_unused <= segment.seconds
        assert (cd.first_use is None) == (cd.casts == 0)


# ─── comparing ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("kind", "base", "attempt", "marked"),
    [
        ("share", 0.50, 0.55, True),
        ("share", 0.50, 0.549, False),
        ("share", 0.50, 0.45, True),
        ("rate", 10.0, 11.0, True),
        ("rate", 10.0, 10.9, False),
        ("rate", 2.0, 2.4, False),  # a fifth, but under half a cast a minute
        ("rate", 0.0, 0.5, True),
        ("seconds", 2.0, 3.0, True),
        ("seconds", 2.0, 2.9, False),
        ("count", 3.0, 4.0, True),
        ("count", 3.0, 3.0, False),
    ],
)
def test_what_is_marked_constructed(kind: Any, base: float, attempt: float, marked: bool) -> None:
    c = practice._compared(base, attempt, kind)
    assert c.marked is marked
    assert c.change == pytest.approx(attempt - base)


def test_a_number_known_on_one_side_only_is_marked_constructed() -> None:
    assert practice._compared(None, 1.0, "seconds").model_dump() == {
        "kind": "seconds",
        "base": None,
        "attempt": 1.0,
        "change": None,
        "marked": True,
    }
    assert practice._compared(None, None, "seconds").marked is False


def test_a_segment_against_itself_marks_nothing() -> None:
    s = _real(BETA)
    c = practice.compare(s, s)
    assert c.marked == 0
    assert {r.per_minute.change for r in c.spells} == {0.0}
    assert c.gcd_busy.change == 0.0


def test_compare_two_segments_of_one_log_constructed() -> None:
    first, second, _ = (practice.summarize(_entries(), seg, TIMINGS) for seg in _scan().segments)
    c = practice.compare(second, first)
    assert c.seconds.model_dump() == {
        "kind": "seconds",
        "base": 1.0,
        "attempt": 15.0,
        "change": 14.0,
        "marked": False,  # the length is context, never marked
    }
    assert (c.gcd_busy.base, c.gcd_busy.attempt, c.gcd_busy.marked) == (0.0, 0.3333, True)
    # Absolute counts became rates and shares (D5): 9 s idle of 15 s.
    assert (c.idle_share.base, c.idle_share.attempt) == (0.0, 0.6)
    assert (c.pauses_per_minute.base, c.pauses_per_minute.attempt) == (0.0, 4.0)
    assert (c.no_gcd_data.base, c.no_gcd_data.attempt, c.no_gcd_data.marked) == (0.0, 1.0, False)
    rows = {r.spell_name: r for r in c.spells}
    assert (rows["Shadow Bolt"].base_casts, rows["Shadow Bolt"].attempt_casts) == (1, 1)
    # One cast in 1 s (counted as a minute's 60) against one in 15 s.
    assert (rows["Shadow Bolt"].per_minute.base, rows["Shadow Bolt"].per_minute.attempt) == (
        60.0,
        4.0,
    )
    assert (rows["Corruption"].base_casts, rows["Corruption"].per_minute.base) == (0, 0.0)
    assert c.spells[0].spell_name == "Corruption"  # most cast first
    buffs = {b.spell_name: b.uptime for b in c.buffs}
    assert (buffs["Amplify Curse"].base, buffs["Amplify Curse"].attempt) == (0.0, 0.6667)
    cds = {r.spell_name: r for r in c.cooldowns}
    assert (cds["Amplify Curse"].use.base, cds["Amplify Curse"].use.attempt) == (0.0, 1.0)
    # Never cast on either side: no lateness and no time ready to compare (D4).
    assert (cds["Death Coil"].drift, cds["Death Coil"].ready_unused) == (None, None)
    assert (cds["Death Coil"].base_casts, cds["Death Coil"].attempt_casts) == (0, 0)
    # Cast on one side: ready and unused compared as a share of each segment.
    curse = cds["Amplify Curse"].ready_unused
    assert curse is not None and (curse.kind, curse.attempt) == ("share", 0.3333)
    # Arcane Intellect was on before logging began (D9).
    carried = {b.spell_name: b.on_before_log for b in c.buffs}
    assert carried["Arcane Intellect"] is True and carried["Amplify Curse"] is False
    expected = sum(
        x.marked for x in (c.dps, c.gcd_busy, c.pauses_per_minute, c.longest_pause, c.idle_share)
    )
    expected += sum(r.per_minute.marked for r in c.spells)
    for r in c.cooldowns:
        expected += r.use.marked + sum(x.marked for x in (r.drift, r.ready_unused) if x)
    expected += sum(r.uptime.marked for r in c.buffs)
    assert c.marked == expected > 0


def test_two_real_fights_compare_by_spell_name() -> None:
    """The beta fight and the launch-era open-world fight of one warlock: a
    spell's id differs between them (another rank or build), its name does
    not, and the two line up as one row."""
    beta, pvp = _real(BETA), _real(PVP)
    c = practice.compare(beta, pvp)
    rows = {r.spell_name: r for r in c.spells}
    assert rows["Corruption"].spell_ids == (172, 6223)
    assert (rows["Corruption"].base_casts, rows["Corruption"].attempt_casts) == (2, 2)
    assert rows["Bane of Agony"].spell_ids == (980, 1014)
    assert (rows["Immolate"].base_casts, rows["Immolate"].attempt_casts) == (1, 0)
    assert (rows["Shoot"].base_casts, rows["Shoot"].attempt_casts) == (0, 3)
    assert rows["Shoot"].per_minute.marked and rows["Immolate"].per_minute.marked
    assert c.gcd_busy.base == beta.gcd.share and c.gcd_busy.attempt == pvp.gcd.share
    assert c.gcd_busy.marked
    assert len(c.spells) == len({u.spell_name for u in (*beta.spells, *pvp.spells)})


# ─── a window ────────────────────────────────────────────────────────────────


def _times(path: Path) -> tuple[int, int, practice.PracticeSegment]:
    (segment,) = practice.find_segments(combatlog.read_log(path)).segments
    since, until = worldpvp.seconds_of(segment.start), worldpvp.seconds_of(segment.end)
    assert since is not None and until is not None
    return since, until, segment


def test_a_window_is_one_segment_whatever_the_pauses() -> None:
    since, until, whole = _times(PVP)
    # With a 1 s gap the fight falls apart into many segments ...
    assert len(practice.find_segments(combatlog.read_log(PVP), gap=1.0).segments) > 1
    # ... and inside a window it stays one, with every cast.
    scan = practice.find_segments(combatlog.read_log(PVP), gap=1.0, since=since, until=until)
    (segment,) = scan.segments
    assert (segment.casts, segment.damage, segment.first_line) == (
        whole.casts,
        whole.damage,
        whole.first_line,
    )
    assert (scan.since, scan.until) == (since, until)


def test_a_window_keeps_only_what_is_inside_it() -> None:
    since, _, whole = _times(PVP)
    scan = practice.find_segments(combatlog.read_log(PVP), since=since + 20, until=since + 30)
    (segment,) = scan.segments
    assert 0 < segment.casts < whole.casts
    t0 = worldpvp.seconds_of(segment.start)
    t1 = worldpvp.seconds_of(segment.end)
    assert t0 is not None and t1 is not None and since + 20 <= t0 <= t1 <= since + 30


def test_a_window_with_nothing_of_yours_is_empty() -> None:
    since, until, _ = _times(PVP)
    assert practice.find_segments(combatlog.read_log(PVP), since=until + 1).segments == ()
    assert practice.find_segments(combatlog.read_log(PVP), until=since - 1).segments == ()


def test_a_window_on_the_constructed_log_constructed() -> None:
    """The dummy log's two first segments, 15 s apart, are one in a window
    over both; the log header at 41 s still splits the third off."""
    start = worldpvp.seconds_of(_scan().segments[0].start)
    assert start is not None
    scan = practice.find_segments(_entries(), since=start, until=start + 100)
    assert [s.casts for s in scan.segments] == [6, 1]
    assert CONSTRUCTED.count("COMBAT_LOG_VERSION") == 2


# ─── wowlab log practice ─────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def user_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    redirected = tmp_path / "userdata"
    monkeypatch.setattr(platformdirs, "user_data_path", lambda *a, **k: redirected / "wowlab")
    return redirected / "wowlab"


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
    monkeypatch.chdir(tmp_path)
    return root


def run(*args: str) -> Any:
    return runner.invoke(cli.app, list(args))


def _report(*args: str) -> PracticeReport:
    result = run("log", "practice", *args, "--json")
    assert result.exit_code == 0, (result.stdout, result.stderr)
    return PracticeReport.model_validate_json(result.stdout)


def test_cli_summary_carries_the_timeline(root: Path) -> None:
    report = _report("--file", BETA.name, "--segment", "1")
    assert report.summary is not None and report.summary.timeline is not None
    assert len(report.summary.timeline.casts) == report.summary.casts == 6
    assert (report.other, report.comparison, report.since, report.until) == (None,) * 4
    text = run("log", "practice", "--file", BETA.name, "--segment", "1").stdout
    text = " ".join(text.split())
    assert "Idle for a global cooldown or more: 3 times" in text
    assert (
        "at 11.8 s: 3.8 s idle, after Bane of Agony and before Bane of Agony; "
        "failed: Interrupted; debuffs on you: Ravage"
    ) in text


def test_cli_compares_two_logs(root: Path) -> None:
    report = _report("--file", PVP.name, "--segment", "1", "--with", "1", "--with-file", BETA.name)
    assert report.file == f"Logs/{PVP.name}"
    assert report.other_file == f"Logs/{BETA.name}"
    assert report.summary is not None and report.other is not None
    assert report.comparison is not None
    assert report.comparison == practice.compare(report.other, report.summary)
    rows = {r.spell_name: r for r in report.comparison.spells}
    assert (rows["Corruption"].base_casts, rows["Corruption"].attempt_casts) == (2, 2)
    assert cli._PRACTICE_COMPARE in report.notes
    # Both logs name the same patch, which is the table's (D6).
    assert report.builds_words is not None and report.builds_words.startswith(
        "Both logs' headers name only the patch (1.60.1)"
    )
    assert report.builds_words in report.notes
    result = run("log", "practice", "--file", PVP.name, "--segment", "1", "--with", "1",
                 "--with-file", BETA.name)  # fmt: skip
    assert result.exit_code == 0, result.stderr
    text = " ".join(result.stdout.split())
    assert f"Segment 1 of Logs/{BETA.name} (base) → segment 1 of Logs/{PVP.name}:" in text
    assert "Shoot: 0.0 → 4.3 (+4.3) * (0 and 3 casts)" in text
    # Each side's idle summary and casts with no row (D2, D7).
    for side in (report.other, report.summary):
        assert side.timeline is not None
        idle = f"idle for a global cooldown or more {len(side.timeline.idle)} times"
        assert idle in text
    assert "Base: idle for a global cooldown or more" in text
    assert "Segment 1: idle for a global cooldown or more" in text
    assert "Casts of spells with no row in the spell table: 0 → 0" in text
    assert "* marks a difference worth a look" in text


def test_cli_compares_within_one_log(root: Path) -> None:
    report = _report("--file", BETA.name, "--segment", "1", "--with", "1")
    assert report.other_file == report.file
    assert report.comparison is not None and report.comparison.marked == 0


def test_cli_reads_a_window_as_one_segment(root: Path) -> None:
    since, until, whole = _times(PVP)
    report = _report("--file", PVP.name, "--gap", "1", "--since", str(since), "--until", str(until))
    assert (report.since, report.until) == (since, until)
    (segment,) = report.segments
    assert segment.casts == whole.casts
    assert any(n.startswith("Between the two times given") for n in report.notes)
    summary = _report(
        "--file", PVP.name, "--since", str(since), "--until", str(until), "--segment", "1"
    ).summary
    assert summary is not None and summary.casts == whole.casts
    empty = run("log", "practice", "--file", PVP.name, "--since", str(until + 10))
    assert empty.exit_code == 0
    assert "No casts or damage of yours in Logs/" in empty.stdout
    assert "between those times." in empty.stdout


def test_cli_a_window_and_a_comparison(root: Path) -> None:
    """`--with` is numbered as the log lists without the window."""
    since, until, _ = _times(PVP)
    report = _report(
        "--file", PVP.name, "--since", str(since + 20), "--until", str(until),
        "--segment", "1", "--with", "1",
    )  # fmt: skip
    assert report.other is not None and report.summary is not None
    assert report.other.casts > report.summary.casts


@pytest.mark.parametrize(
    ("args", "said"),
    [
        (["--with", "1"], "--with compares with --segment"),
        (["--segment", "1", "--with-file", BETA.name], "--with-file names the log of --with"),
        (["--since", "20", "--until", "10"], "--until is before --since"),
        (["--segment", "1", "--with", "1", "--with-file", "../Config.wtf"], "no combat log"),
        (["--file", BETA.name, "--segment", "1", "--with", "2"], "no segment 2 in"),
    ],
    ids=["with-alone", "with-file-alone", "until-first", "unknown-with-file", "no-such-with"],
)
def test_cli_refusals(root: Path, args: list[str], said: str) -> None:
    result = run("log", "practice", *args)
    assert result.exit_code == 2
    assert said in result.stderr


def test_cli_compare_reads_only(root: Path) -> None:
    """L1: the install's bytes and times are what they were."""
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}
    args = ["log", "practice", "--file", PVP.name, "--segment", "1"]
    assert run(*args, "--with", "1", "--with-file", BETA.name).exit_code == 0
    assert run(*args, "--since", "0", "--until", "4000000000").exit_code == 0
    after = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in root.rglob("*") if p.is_file()}
    assert after == before


def test_the_notes_say_the_window_and_the_comparison() -> None:
    plain = cli._practice_notes(10.0, True)
    assert cli._PRACTICE_TIMELINE in plain
    assert cli._PRACTICE_WINDOW not in plain and cli._PRACTICE_COMPARE not in plain
    windowed = cli._practice_notes(10.0, True, window=True, compared=True)
    assert cli._PRACTICE_WINDOW in windowed and cli._PRACTICE_COMPARE in windowed
    assert not any("longer than 10 s" in n for n in windowed)


def test_the_json_names_every_new_field(root: Path) -> None:
    data = json.loads(
        run(
            "log", "practice", "--file", PVP.name, "--segment", "1", "--with", "1",
            "--with-file", BETA.name, "--json",
        ).stdout
    )  # fmt: skip
    assert {"since", "until", "other_file", "other", "comparison"} <= set(data)
    assert data["builds_words"].startswith("Both logs' headers")
    assert data["summary"]["log_patch"] == "1.60.1"
    assert set(data["summary"]["timeline"]) == {
        "seconds",
        "casts",
        "fails",
        "idle",
        "idle_gcds",
        "idle_seconds",
        "short_idle_seconds",
    }
    assert set(data["comparison"]) == {
        "seconds",
        "dps",
        "gcd_busy",
        "pauses_per_minute",
        "longest_pause",
        "idle_share",
        "no_gcd_data",
        "spells",
        "cooldowns",
        "buffs",
        "marked",
    }


def test_logs_of_other_versions_are_said_constructed() -> None:
    """D6: a base log whose header names another patch than the other log's
    and the table's is said, as the one caveat."""
    beta, pvp = _real(BETA), _real(PVP)
    older = beta.model_copy(update={"log_patch": "1.59.0"})
    assert cli._builds_differ(pvp, older, "1.60.1.71037")
    words = cli._builds_words(pvp, older, "1.60.1.71037", True)
    assert words is not None
    assert words.startswith(
        "The base's log was written by game version 1.59.0 and the other's by 1.60.1"
    )
    assert "1.60.1.71037" in words
    assert cli._builds_words(pvp, beta, "1.60.1.71037", False) is None


# ─── review round 2: what began in the busy run before a stretch ─────────────

_FAILED_LINE = (
    'SPELL_CAST_FAILED,Player-1-0000000A,"Me-Realm-",0x511,0x80000000,'
    '0000000000000000,nil,0x80000000,0x80000000,{spell},"{name}",0x20,"{reason}"'
)


def _me_aura(t: float, event: str, spell: int, name: str, kind: str) -> str:
    return _rec(
        t,
        f'{event},Creature-0-1-1-1-31146-0000000001,"Training Dummy",0xa28,0x80000000,'
        f'Player-1-0000000A,"Me-Realm-",0x511,0x80000000,{spell},"{name}",0x1,{kind}',
    )


def _idle_of(text: str) -> tuple[practice.IdleStretch, ...]:
    entries = _entries(text)
    (segment,) = practice.find_segments(entries, gap=30.0).segments
    s = practice.summarize(entries, segment, TIMINGS)
    assert s.timeline is not None
    return s.timeline.idle


def test_a_stun_applied_in_the_busy_run_is_named_in_the_stretch_after_constructed() -> None:
    """Corruption at 10 s keeps you busy to 11.5 s; a stun lands at 11 s and
    lifts at 16 s; the next cast is at 20 s. The stun is named in the idle
    stretch from 11.5 s, though it was applied before it began."""
    idle = _idle_of(
        "".join(
            [
                _rec(0.0, _HEADER),
                _cast(10.0, 172, "Corruption"),
                _me_aura(11.0, "SPELL_AURA_APPLIED", 1833, "Invented Stun", "DEBUFF"),
                _me_aura(16.0, "SPELL_AURA_REMOVED", 1833, "Invented Stun", "DEBUFF"),
                _cast(20.0, 172, "Corruption"),
                # A second stretch the stun, removed at 16 s, is not named in.
                _cast(30.0, 686, "Shadow Bolt"),
            ]
        )
    )
    first, second = idle
    assert (first.start, first.debuffs, first.debuffs_count) == (1.5, ("Invented Stun",), 1)
    assert second.debuffs == ()


def test_a_debuff_removed_before_the_stretch_is_not_named_constructed() -> None:
    idle = _idle_of(
        "".join(
            [
                _rec(0.0, _HEADER),
                _cast(10.0, 172, "Corruption"),
                _me_aura(10.5, "SPELL_AURA_APPLIED", 1833, "Invented Stun", "DEBUFF"),
                _me_aura(11.0, "SPELL_AURA_REMOVED", 1833, "Invented Stun", "DEBUFF"),
                _cast(20.0, 172, "Corruption"),
            ]
        )
    )
    (stretch,) = idle
    assert stretch.debuffs == ()


def test_a_death_in_the_busy_run_is_named_in_the_stretch_after_constructed() -> None:
    """Killed at 11 s, while Corruption's global cooldown (10 to 11.5 s) ran:
    the idle stretch from 11.5 s says you died."""
    idle = _idle_of(
        "".join(
            [
                _rec(0.0, _HEADER),
                _cast(10.0, 172, "Corruption"),
                _rec(
                    11.0,
                    "UNIT_DIED,0000000000000000,nil,0x80000000,0x80000000,"
                    'Player-1-0000000A,"Me-Realm-",0x511,0x80000000,0',
                ),
                _cast(20.0, 172, "Corruption"),
            ]
        )
    )
    (stretch,) = idle
    assert (stretch.start, stretch.died) == (1.5, True)


def test_a_key_pressed_again_mid_cast_does_not_end_the_cast_constructed() -> None:
    """A 2.5 s Shadow Bolt from 10 s, the key pressed again at 11 s ("Another
    action is in progress"), the bolt lands at 12.5 s: busy from 10 s, and
    the re-press is a failure that took no time."""
    entries = _entries(
        "".join(
            [
                _rec(0.0, _HEADER),
                _cast(10.0, 686, "Shadow Bolt", "SPELL_CAST_START"),
                _rec(
                    11.0,
                    _FAILED_LINE.format(
                        spell=686, name="Shadow Bolt", reason="Another action is in progress"
                    ),
                ),
                _cast(12.5, 686, "Shadow Bolt"),
                _cast(20.0, 172, "Corruption"),
            ]
        )
    )
    (segment,) = practice.find_segments(entries).segments
    s = practice.summarize(entries, segment, TIMINGS)
    assert s.timeline is not None
    (bolt, _) = s.timeline.casts
    assert (bolt.start, bolt.at, bolt.end) == (0.0, 2.5, 2.5)
    assert [(f.start, f.at) for f in s.timeline.fails] == [(1.0, 1.0)]
    (idle,) = s.timeline.idle
    assert idle.start == 2.5
