# Probe from review of m25/14-practice-compare; reproduces a cooldown still running from the previous pull reported as ready and unused, with no caveat
"""Constructed (L8: boundary inputs, labelled; no real file is needed).

`practice._drift` takes every cooldown as ready when the segment begins.
At a training dummy the player pulls, stops, and pulls again: a segment
ends after `DEFAULT_GAP_SECONDS` (10 s) without activity, so a 60 s
cooldown used in the first pull is still running when the second pull
begins. Here it is used at 10 s, the second segment starts at 40 s, and it
is cast again at 70 s, the first moment the game allowed. wowlab says it
was first used 30 s into the segment and sat ready and unused for 30 s,
and `compare` marks that against the first pull. `summarize` reads the
whole log and sees the earlier cast (`_Casts.seen_elsewhere`), so the time
the cooldown came back is known.

Either the number accounts for the earlier cast, or the player is told,
in the standing notes `--notes` and the Practice page show, that these
numbers take each cooldown as ready when the segment began. Today neither
holds: the notes speak of cooldown use only.

The positive control is the same cooldown in a segment with no earlier
cast: it was ready at the start, and 30 s ready and unused is right.
"""

from __future__ import annotations

import re

from wowlab_core import combatlog, practice
from wowlab_core.cli import _cmd_log

# The constructed log's shapes, as test_practice.py writes them.
_ME = 'Player-1-0000000A,"Me-Realm-",0x511,0x80000000'
_DUMMY = 'Creature-0-1-1-1-31146-0000000001,"Training Dummy",0xa28,0x80000000'
_ADV = ",".join(["Player-1-0000000A", "0000000000000000", *["0"] * 17])
_HEADER = "COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,1.60.1,PROJECT_ID,18"
TIMINGS = {686: practice.SpellTiming(gcd_ms=1500, cooldown_ms=0)}


def _rec(seconds: float, body: str) -> str:
    whole = int(seconds)
    return f"1/2/2026 10:{whole // 60:02d}:{whole % 60:02d}.000-4  {body}\r\n"


def _cast(t: float, spell: int, name: str) -> str:
    return _rec(t, f'SPELL_CAST_SUCCESS,{_ME},{_DUMMY},{spell},"{name}",0x20,{_ADV}')


def _entries(text: str) -> list[combatlog.Entry]:
    return list(combatlog.tokenize(text.encode()))


_TIMINGS = {**TIMINGS, 9001: practice.SpellTiming(gcd_ms=1500, cooldown_ms=60000)}


def _second_segment(first_pull_uses_it: bool) -> practice.CooldownUse:
    text = "".join(
        [
            _rec(0.0, _HEADER),
            _cast(
                10.0,
                9001 if first_pull_uses_it else 686,
                "Invented Burst" if first_pull_uses_it else "Shadow Bolt",
            ),
            _cast(12.0, 686, "Shadow Bolt"),
            # 28 s of nothing: a new segment from 40 s.
            _cast(40.0, 686, "Shadow Bolt"),
            _cast(48.0, 686, "Shadow Bolt"),
            _cast(56.0, 686, "Shadow Bolt"),
            _cast(64.0, 686, "Shadow Bolt"),
            _cast(70.0, 9001, "Invented Burst"),
            _cast(80.0, 686, "Shadow Bolt"),
        ]
    )
    entries = _entries(text)
    segments = practice.find_segments(entries).segments
    assert len(segments) == 2
    summary = practice.summarize(entries, segments[1], _TIMINGS)
    (cd,) = (c for c in summary.cooldowns if c.spell_name == "Invented Burst")
    return cd


def _notes_say_ready_at_start() -> bool:
    notes = " ".join(_cmd_log._practice_notes(practice.DEFAULT_GAP_SECONDS, True))
    # A whole word: "already" is in the cooldown-use note.
    return re.search(r"\bready\b", notes, re.IGNORECASE) is not None


def test_positive_control_a_cooldown_never_used_before_was_ready_constructed() -> None:
    cd = _second_segment(first_pull_uses_it=False)
    assert (cd.first_use, cd.ready_unused) == (30.0, 30.0)


def test_a_cooldown_running_from_the_last_pull_is_not_ready_and_unused_constructed() -> None:
    cd = _second_segment(first_pull_uses_it=True)
    # Used the moment it came back: nothing sat ready, unless the player is
    # told these numbers take it as ready at the segment's start.
    assert cd.ready_unused == 0.0 or _notes_say_ready_at_start(), (
        f"first_use={cd.first_use} ready_unused={cd.ready_unused}; "
        "the notes do not say the cooldown is taken as ready at the start"
    )
