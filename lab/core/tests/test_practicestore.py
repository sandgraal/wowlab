"""practicestore: saved practice sessions and goals (M25-48).

The numbers a session keeps (rates and shares, by spell name), how a goal
grades them, the targets a goal takes, and the file under the user data
directory: written whole, read bounded, never in an install.

The sessions here are CONSTRUCTED (labelled in each test's name): numbers
chosen so every grade is known in advance. One test reads the owner's beta
fight (`fixtures/macos/`, a real log with a provenance row) through
`practice.summarize`, so the numbers kept are the summary's. No test reads
or writes a real install; the store lives in `tmp_path`.
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from _user_dirs import redirect_user_dirs
from test_practice import BETA

from wowlab_core import combatlog, practice, practicestore
from wowlab_core.practicestore import Goal, Named, PracticeNumbers, PracticeStoreError, StoreFile

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=UTC)


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    redirect_user_dirs(monkeypatch, tmp_path / "home")
    return practicestore.default_path()


def _beta() -> practice.PracticeSummary:
    (segment,) = practice.find_segments(combatlog.read_log(BETA)).segments
    return practice.summarize(combatlog.read_log(BETA), segment)


def _numbers(**more: object) -> PracticeNumbers:
    base: dict[str, object] = {
        "seconds": 60.0,
        "dps": 120.0,
        "gcd_busy": 0.88,
        "idle_share": 0.08,
        "pauses_per_minute": 2.0,
        "longest_pause": 4.0,
        "casts_per_minute": 30.0,
        "spells": (Named(name="Corruption", value=4.0), Named(name="Shadow Bolt", value=20.0)),
        "cooldowns": (Named(name="Death Coil", value=0.5),),
        "buffs": (Named(name="Demon Armor", value=1.0),),
        "debuffs": (Named(name="Corruption", value=0.93),),
    }
    base.update(more)
    return PracticeNumbers.model_validate(base)


def _goal(metric: practicestore.Metric, target: float, spell: str | None = None) -> Goal:
    return Goal(metric=metric, spell=spell, target=target, set_at="2026-12-07T12:00:00Z")


# ─── the numbers ─────────────────────────────────────────────────────────────


def test_the_numbers_of_a_real_fight_are_its_rates_and_shares() -> None:
    s = _beta()
    n = practicestore.numbers_of(s)
    assert n.seconds == s.segment.seconds
    assert n.dps == s.dps and n.gcd_busy == s.gcd.share
    assert n.pauses_per_minute == round(s.gcd.pauses * 60 / s.seconds, 2)
    assert n.casts_per_minute == round(s.casts * 60 / s.seconds, 2)
    assert s.timeline is not None
    assert n.idle_share == round(s.timeline.idle_seconds / s.timeline.seconds, 4)
    assert {r.name: r.value for r in n.debuffs}["Corruption"] == 0.6751
    assert {r.name: r.value for r in n.spells}["Corruption"] == 4.6
    assert n.assumed is True  # no spell table was given


def test_ranks_of_one_spell_are_added_by_name_constructed() -> None:
    s = _beta()
    two = s.model_copy(
        update={
            "spells": (*s.spells, s.spells[0].model_copy(update={"spell_id": 99_999})),
            "debuffs": (*s.debuffs, s.debuffs[0].model_copy(update={"spell_id": 99_998})),
        }
    )
    n = practicestore.numbers_of(two)
    first = s.spells[0]
    assert {r.name: r.value for r in n.spells}[first.spell_name] == round(2 * first.per_minute, 2)
    assert {r.name: r.value for r in n.debuffs}[s.debuffs[0].spell_name] == 1.0  # at most 1


# ─── grading ─────────────────────────────────────────────────────────────────


def test_each_goal_is_graded_constructed() -> None:
    goals = [
        _goal("gcd-busy", 0.9),  # 88%: not met
        _goal("idle", 0.1),  # 8%, at most 10%: met
        _goal("uptime", 0.95, "corruption"),  # 93%, any case: not met
        _goal("uptime", 0.9, "Demon Armor"),  # a buff on you, 100%: met
        _goal("cooldown-use", 0.5, "Death Coil"),  # exactly the target: met
        _goal("casts", 25.0),  # all casts, 30 a minute: met
        _goal("casts", 5.0, "Corruption"),  # 4 a minute: not met
        _goal("uptime", 0.5, "Immolate"),  # not in this segment
        _goal("longest-pause", 3.0),  # 4 s, at most 3: not met
        _goal("pauses", 2.0),  # 2 a minute, at most 2: met
        _goal("dps", 100.0),  # met
    ]
    grades = practicestore.grade(goals, _numbers())
    assert [(g.value, g.met) for g in grades] == [
        (0.88, False),
        (0.08, True),
        (0.93, False),
        (1.0, True),
        (0.5, True),
        (30.0, True),
        (4.0, False),
        (None, None),
        (4.0, False),
        (2.0, True),
        (120.0, True),
    ]
    assert grades[2].words == "corruption uptime (on at least one unit): at least 95%; 93%, not met"
    assert grades[2].source == "on_units"
    assert grades[3].words == "Demon Armor uptime (on you): at least 90%; 100%, met"
    assert grades[3].source == "on_you"
    assert grades[7].source is None
    assert grades[7].words == "Immolate uptime: at least 50%; not in this segment"
    assert grades[1].direction == "at_most"


def test_an_uptime_reads_the_debuff_before_a_buff_of_one_name_constructed() -> None:
    """A name that is both a buff on you and your debuff on others: the
    debuff is read, even where the buff's share is larger."""
    n = _numbers(buffs=(Named(name="Haunt", value=0.9),), debuffs=(Named(name="Haunt", value=0.4),))
    assert practicestore.value_of(n, "uptime", "haunt") == 0.4
    assert practicestore.uptime_source(n, "haunt") == "on_units"
    (g,) = practicestore.grade([_goal("uptime", 0.5, "Haunt")], n)
    assert (g.value, g.met, g.source) == (0.4, False, "on_units")
    assert g.words == "Haunt uptime (on at least one unit): at least 50%; 40%, not met"
    buff_only = _numbers(buffs=(Named(name="Haunt", value=0.9),), debuffs=())
    assert practicestore.value_of(buff_only, "uptime", "Haunt") == 0.9
    assert practicestore.uptime_source(buff_only, "Haunt") == "on_you"


def test_idle_without_a_timeline_is_not_graded_constructed() -> None:
    (g,) = practicestore.grade([_goal("idle", 0.1)], _numbers(idle_share=None))
    assert (g.value, g.met) == (None, None)


@pytest.mark.parametrize(
    ("metric", "text", "value"),
    [
        ("gcd-busy", "90", 0.9),
        ("gcd-busy", "90%", 0.9),
        ("uptime", " 95.5 % ", 0.955),
        ("longest-pause", "3s", 3.0),
        ("longest-pause", "2.25", 2.25),
        ("dps", "1500", 1500.0),
        ("pauses", "0", 0.0),
    ],
)
def test_targets_as_typed_constructed(
    metric: practicestore.Metric, text: str, value: float
) -> None:
    assert practicestore.parse_target(metric, text) == value


@pytest.mark.parametrize(
    ("metric", "text", "said"),
    [
        ("gcd-busy", "101", "at most 100"),
        ("gcd-busy", "-5", "a percent"),
        ("gcd-busy", "0.9.1", "a percent"),
        ("dps", "1e9", "a number"),
        ("dps", "", "a number"),
        ("dps", "9" * 21, "a target is a number"),
        ("longest-pause", "3m", "seconds"),
        ("dps", "١٢", "a number"),  # Arabic-Indic digits are not read
    ],
)
def test_targets_that_do_not_read_are_refused_constructed(
    metric: practicestore.Metric, text: str, said: str
) -> None:
    with pytest.raises(PracticeStoreError, match=said):
        practicestore.parse_target(metric, text)


def test_an_unknown_number_is_refused_constructed() -> None:
    with pytest.raises(PracticeStoreError, match="no number called 'bogus'"):
        practicestore.metric_info("bogus")


# ─── changes ─────────────────────────────────────────────────────────────────


def test_set_replaces_the_goal_on_the_same_number_and_spell_constructed() -> None:
    f = StoreFile()
    f, first, old = practicestore.set_goal(f, "uptime", 0.9, "Corruption", now=NOW)
    assert old is None
    f, second, old = practicestore.set_goal(f, "uptime", 0.95, "  corruption ", now=NOW)
    assert old == first and f.goals == (second,) and second.spell == "corruption"
    f, other, old = practicestore.set_goal(f, "uptime", 0.5, "Immolate", now=NOW)
    assert old is None and f.goals == (second, other)
    f, dropped = practicestore.remove_goal(f, "uptime", "CORRUPTION")
    assert dropped == second and f.goals == (other,)
    assert practicestore.remove_goal(f, "uptime", "Corruption") == (f, None)


@pytest.mark.parametrize(
    ("metric", "spell", "said"),
    [
        ("gcd-busy", "Corruption", "give no --spell"),
        ("uptime", None, "name it with --spell"),
        ("uptime", "   ", "name it with --spell"),
        ("uptime", "x" * 129, "at most 128 printable"),
        ("uptime", "Bad\u202eName", "at most 128 printable"),
    ],
)
def test_a_goal_that_does_not_fit_its_number_is_refused_constructed(
    metric: practicestore.Metric, spell: str | None, said: str
) -> None:
    with pytest.raises(PracticeStoreError, match=said):
        practicestore.set_goal(StoreFile(), metric, 0.5, spell)


def test_goals_are_bounded_constructed() -> None:
    f = StoreFile()
    for k in range(practicestore.MAX_GOALS):
        f, _, _ = practicestore.set_goal(f, "casts", 1.0, f"Spell {k}")
    with pytest.raises(PracticeStoreError, match="at most 20 goals"):
        practicestore.set_goal(f, "casts", 1.0, "One more")
    # Replacing one is still allowed at the bound.
    f, _, old = practicestore.set_goal(f, "casts", 2.0, "Spell 0")
    assert old is not None and len(f.goals) == practicestore.MAX_GOALS


def test_a_save_past_the_bound_drops_the_oldest() -> None:
    s = _beta()
    f = StoreFile()
    for _ in range(practicestore.MAX_SESSIONS):
        f, _, dropped = practicestore.add_session(f, s, BETA.name, now=NOW)
        assert dropped == ()
    f, kept, dropped = practicestore.add_session(f, s, BETA.name, label="next", now=NOW)
    assert [d.id for d in dropped] == [1]
    assert len(f.sessions) == practicestore.MAX_SESSIONS
    assert f.sessions[-1] == kept and kept.id == practicestore.MAX_SESSIONS + 1
    assert kept.label == "next" and kept.character == s.segment.name
    assert kept.log == BETA.name and kept.segment == 1 and kept.log_patch == "1.60.1"
    assert kept.saved_at == "2026-12-07T12:00:00Z" and f.next_id == kept.id + 1


@pytest.mark.parametrize("label", ["x" * 81, "tab\there"])
def test_a_label_that_does_not_fit_is_refused_constructed(label: str) -> None:
    with pytest.raises(PracticeStoreError, match="a label is at most 80"):
        practicestore.add_session(StoreFile(), _beta(), BETA.name, label=label)


# ─── the file ────────────────────────────────────────────────────────────────


def test_no_file_is_no_sessions_and_no_goals(data: Path) -> None:
    assert practicestore.read() == StoreFile()
    assert not data.exists()


def test_the_file_round_trips_whole(data: Path) -> None:
    f, _, _ = practicestore.add_session(StoreFile(), _beta(), BETA.name, label="dummy", now=NOW)
    f, _, _ = practicestore.set_goal(f, "uptime", 0.95, "Corruption", now=NOW)
    practicestore.write(f)
    assert practicestore.read() == f
    assert [p.name for p in data.parent.iterdir()] == ["practice.json"]  # no temporary left
    assert json.loads(data.read_text(encoding="ascii"))["format"] == 1
    if os.name == "posix":
        assert data.parent.stat().st_mode & 0o777 == 0o700


def test_a_file_that_is_not_one_is_refused_constructed(data: Path) -> None:
    data.parent.mkdir(parents=True)
    data.write_text('{"format": 2}', encoding="ascii")
    with pytest.raises(PracticeStoreError, match="is not a practice file"):
        practicestore.read()
    data.write_text('{"format": 1, "sessions": [], "goals": [], "extra": 1}', encoding="ascii")
    with pytest.raises(PracticeStoreError, match="is not a practice file"):
        practicestore.read()


def test_a_file_past_the_bound_is_refused_unread_constructed(data: Path) -> None:
    data.parent.mkdir(parents=True)
    with data.open("wb") as out:
        out.truncate(practicestore.MAX_STORE_BYTES + 1)
    with pytest.raises(PracticeStoreError, match="over the"):
        practicestore.read()


def test_a_folder_in_its_place_is_refused_constructed(data: Path) -> None:
    data.mkdir(parents=True)
    with pytest.raises(PracticeStoreError):
        practicestore.read()


def test_a_list_past_its_bound_in_the_file_is_refused_constructed(data: Path) -> None:
    goal = _goal("dps", 1.0).model_dump(mode="json")
    data.parent.mkdir(parents=True)
    body = {"format": 1, "goals": [goal] * (practicestore.MAX_GOALS + 1)}
    data.write_text(json.dumps(body), encoding="ascii")
    with pytest.raises(PracticeStoreError, match="is not a practice file"):
        practicestore.read()


@pytest.mark.parametrize(
    ("body", "where"),
    [
        ('{"format": 1, "next_id": ' + "9" * 5000 + "}", "top level"),
        ('{"format": 1, "next_id": 2147483649}', "next_id"),
        (
            '{"format": 1, "goals": [{"metric": "dps", "target": 1e400, "set_at": "x"}]}',
            "goals.0.target",
        ),
        (
            '{"format": 1, "goals": [{"metric": "dps", "target": NaN, "set_at": "x"}]}',
            "goals.0.target",
        ),
    ],
    ids=["5000-digit-next-id", "next-id-past-2**31", "1e400-target", "nan-target"],
)
def test_hostile_numbers_are_refused_cleanly_constructed(data: Path, body: str, where: str) -> None:
    """CONSTRUCTED hostile files: a number too long or too large, and a
    float that is not finite, refused as a practice file, never a traceback."""
    data.parent.mkdir(parents=True)
    data.write_text(body, encoding="ascii")
    with pytest.raises(PracticeStoreError, match="is not a practice file") as caught:
        practicestore.read()
    assert where in str(caught.value)


def test_a_value_past_finite_in_a_session_is_refused_constructed(data: Path) -> None:
    f, _, _ = practicestore.add_session(StoreFile(), _beta(), BETA.name, now=NOW)
    text = json.dumps(f.model_dump(mode="json")).replace('"dps": ', '"dps": 1e400, "x": ', 1)
    data.parent.mkdir(parents=True)
    data.write_text(text, encoding="ascii")
    with pytest.raises(PracticeStoreError, match="is not a practice file"):
        practicestore.read()


def test_a_write_refuses_a_file_changed_since_it_was_read(data: Path) -> None:
    """Two runs read the store; the first writes its change; the second is
    refused rather than replacing the first one's change."""
    practicestore.write(StoreFile())
    first, stamp_a = practicestore.read_stamped()
    second, stamp_b = practicestore.read_stamped()
    assert stamp_a == stamp_b is not None
    one, _, _ = practicestore.set_goal(first, "dps", 10.0)
    practicestore.write(one, expect=stamp_a)
    two, _, _ = practicestore.set_goal(second, "gcd-busy", 0.9)
    with pytest.raises(PracticeStoreError, match=re.escape(practicestore.CHANGED_MEANWHILE)):
        practicestore.write(two, expect=stamp_b)
    assert practicestore.read() == one  # the first change is kept
    assert [p.name for p in data.parent.iterdir()] == ["practice.json"]  # no temporary left


def test_a_write_refuses_a_file_made_since_none_was_read(data: Path) -> None:
    empty, stamp = practicestore.read_stamped()
    assert stamp is None
    practicestore.write(StoreFile(next_id=5))
    with pytest.raises(PracticeStoreError, match="changed meanwhile"):
        practicestore.write(empty, expect=stamp)
    assert practicestore.read().next_id == 5


def test_never_inside_an_install_constructed(tmp_path: Path) -> None:
    """L1: a store path inside a game folder is refused before anything is written."""
    root = tmp_path / "World of Warcraft"
    root.mkdir()
    (root / ".build.info").write_text("", encoding="ascii")
    inside = root / "_forever_" / "wowlab" / "practice.json"
    with pytest.raises(PracticeStoreError, match="inside a game install"):
        practicestore.write(StoreFile(), inside)
    with pytest.raises(PracticeStoreError, match="inside a game install"):
        practicestore.read(inside)
    assert not (root / "_forever_").exists()
