"""practicestore: saved practice sessions and goals (M25-48).

A practice session is one segment's numbers (`practice.summarize`), kept so
the same numbers can be followed across days: the trend. A goal is a target
the player sets on one of those numbers ("Corruption uptime 95%", "global
cooldown busy 90%"); every segment and every saved session is graded
against the goals.

Only rates and shares are kept and compared, never raw counts: casts and
pauses a minute, damage a second, the share of the segment busy, idle, or
with a buff or debuff up, and the share of a cooldown's possible uses used,
so sessions of different lengths compare (as `practice.compare` does). The
segment's length is kept as context. Spells, buffs, debuffs and cooldowns
are kept by name, their ranks added (a cooldown's most cast rank), so the
same spell under another id in another build lines up.

One small file, ``<user data>/wowlab/practice.json``, never in an install
(L1): the folder is refused, before and after it is created, when it or any
folder above it holds ``.build.info`` or ``.flavor.info``. Only the CLI
writes it (`wowlab log practice-save`, `wowlab log practice-goal set` and
`remove`); the page runs those commands through their plan and Confirm.
The logs are never written: the numbers come from `practice`, which reads
them read-only.

The file is written whole, under a temporary name beside it, then renamed
over it: it is the old file or the new one, never half of either. Reading
is bounded: a file over ``MAX_STORE_BYTES`` is refused unread, and every
list in it has a bound its model checks. At most ``MAX_SESSIONS`` sessions
are kept: a save past that drops the oldest, and its plan says so.
"""

from __future__ import annotations

import json
import os
import re
import stat
import uuid
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import platformdirs
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from wowlab_core import practice
from wowlab_core.errors import WowlabError
from wowlab_core.lookstore import LookLocationError, refuse_install
from wowlab_core.snapshot import make_private_dirs

__all__ = [
    "CHANGED_MEANWHILE",
    "MAX_GOALS",
    "MAX_INT",
    "MAX_LABEL",
    "MAX_NAMED",
    "MAX_SESSIONS",
    "MAX_SPELL_TEXT",
    "MAX_STORE_BYTES",
    "METRICS",
    "STORE_FORMAT",
    "Goal",
    "GoalGrade",
    "Metric",
    "MetricInfo",
    "Named",
    "PracticeNumbers",
    "PracticeStoreError",
    "SavedSession",
    "StoreFile",
    "add_session",
    "default_path",
    "goal_words",
    "grade",
    "metric_info",
    "numbers_of",
    "parse_target",
    "read",
    "read_stamped",
    "remove_goal",
    "set_goal",
    "shown_value",
    "uptime_source",
    "value_of",
    "write",
]

STORE_FORMAT: Literal[1] = 1
MAX_STORE_BYTES = 8 * 1024 * 1024
MAX_SESSIONS = 200
MAX_GOALS = 20
MAX_NAMED = 30
"""Spells, cooldowns, buffs and debuffs kept per session, each: the largest."""
MAX_SPELL_TEXT = 128
MAX_LABEL = 80
MAX_INT = 2**31
"""The largest session number, segment number and next number kept."""
_WHAT = "saved practice sessions"
_TEXT = Field(min_length=1, max_length=512)
_NAME = Field(min_length=1, max_length=MAX_SPELL_TEXT)
# A number as a goal's target is typed: digits, at most four decimals.
_NUMBER = re.compile(r"\A[0-9]{1,9}(?:\.[0-9]{1,4})?\Z", re.ASCII)
_MAX_TARGET = 1e9

type Metric = Literal[
    "gcd-busy", "idle", "pauses", "longest-pause", "dps", "casts", "uptime", "cooldown-use"
]
type Kind = Literal["share", "rate", "seconds"]
type Direction = Literal["at_least", "at_most"]
type UptimeSource = Literal["on_units", "on_you"]
type Stamp = tuple[int, int, int] | None
"""A store file's modification time in nanoseconds, size and inode as read,
through a link as the read follows it, or None when there was no file. Every
write is a rename onto a new file, so the inode changes even when the time and
size do not."""

CHANGED_MEANWHILE = "practice.json changed meanwhile; run it again"


class PracticeStoreError(WowlabError):
    """The saved practice sessions and goals cannot be read or written, or a
    goal's target cannot be read."""


class _Model(BaseModel):
    # Every number finite: a hand-edited 1e400 or NaN is refused, never kept.
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class MetricInfo(_Model):
    """One number a goal may be set on: its name as `practice-goal set`
    takes it, what it is (`share`, 0 to 1; `rate`, a minute or a second;
    `seconds`), whether a goal on it is met at or above its target
    (`at_least`) or at or below (`at_most`), its words, and whether it
    needs a spell (`--spell`). `casts` without a spell is all your casts."""

    metric: Metric
    kind: Kind
    direction: Direction
    label: str
    unit: str
    spell: Literal["needed", "optional", "none"]


METRICS: tuple[MetricInfo, ...] = (
    MetricInfo(
        metric="gcd-busy",
        kind="share",
        direction="at_least",
        label="Busy casting or on the global cooldown",
        unit="%",
        spell="none",
    ),
    MetricInfo(
        metric="idle",
        kind="share",
        direction="at_most",
        label="Idle for a global cooldown or more",
        unit="%",
        spell="none",
    ),
    MetricInfo(
        metric="pauses",
        kind="rate",
        direction="at_most",
        label="Pauses over 3 s a minute",
        unit="a minute",
        spell="none",
    ),
    MetricInfo(
        metric="longest-pause",
        kind="seconds",
        direction="at_most",
        label="Longest pause",
        unit="s",
        spell="none",
    ),
    MetricInfo(
        metric="dps",
        kind="rate",
        direction="at_least",
        label="Damage a second",
        unit="a second",
        spell="none",
    ),
    MetricInfo(
        metric="casts",
        kind="rate",
        direction="at_least",
        label="Casts a minute",
        unit="a minute",
        spell="optional",
    ),
    MetricInfo(
        metric="uptime",
        kind="share",
        direction="at_least",
        label="Uptime",
        unit="%",
        spell="needed",
    ),
    MetricInfo(
        metric="cooldown-use",
        kind="share",
        direction="at_least",
        label="Cooldown use",
        unit="%",
        spell="needed",
    ),
)
_BY_METRIC: dict[str, MetricInfo] = {m.metric: m for m in METRICS}


def metric_info(metric: str) -> MetricInfo:
    """The metric of that name. Raises `PracticeStoreError` for another."""
    found = _BY_METRIC.get(metric)
    if found is None:
        names = ", ".join(m.metric for m in METRICS)
        raise PracticeStoreError(f"no number called {metric[:40]!r} (the numbers: {names})")
    return found


class Named(_Model):
    """One spell's number in a session, by name."""

    name: str = _NAME
    value: float


class PracticeNumbers(_Model):
    """A segment's numbers, as rates and shares (`numbers_of`): its length
    (context only), damage a second, the share busy casting or on the
    global cooldown, the share idle for a global cooldown or more (None
    without a timeline), pauses over `practice.PAUSE_SECONDS` a minute, the
    longest pause, your casts a minute, and by name each spell's casts a
    minute, each cooldown's use (casts out of the most the segment
    allowed), each buff's uptime on you and each of your debuffs' uptime on
    at least one unit. `assumed`: every cast was taken as a 1.5 s global
    cooldown (the game's spell table was not cached)."""

    seconds: float = Field(ge=0)
    dps: float = Field(ge=0)
    gcd_busy: float = Field(ge=0, le=1)
    idle_share: float | None = Field(default=None, ge=0, le=1)
    pauses_per_minute: float = Field(ge=0)
    longest_pause: float = Field(ge=0)
    casts_per_minute: float = Field(ge=0)
    spells: tuple[Named, ...] = Field(default=(), max_length=MAX_NAMED)
    cooldowns: tuple[Named, ...] = Field(default=(), max_length=MAX_NAMED)
    buffs: tuple[Named, ...] = Field(default=(), max_length=MAX_NAMED)
    debuffs: tuple[Named, ...] = Field(default=(), max_length=MAX_NAMED)
    assumed: bool = False


class SavedSession(_Model):
    """One kept segment: its number in the store (`id`, from 1, never
    reused while the store lasts), when it was kept (UTC, ISO 8601), the
    player's label, whose it is (the unit name as the log writes it), the
    log's file name, the segment's number in that log as listed then, its
    first and last times as the log writes them, the game version the log's
    header names, and its numbers."""

    id: int = Field(ge=1, le=MAX_INT)
    saved_at: str = Field(min_length=1, max_length=40)
    label: str | None = Field(default=None, min_length=1, max_length=MAX_LABEL)
    character: str | None = Field(default=None, max_length=512)
    log: str = _TEXT
    segment: int = Field(ge=1, le=MAX_INT)
    start: str = Field(min_length=1, max_length=64)
    end: str = Field(min_length=1, max_length=64)
    log_patch: str | None = Field(default=None, max_length=64)
    numbers: PracticeNumbers


class Goal(_Model):
    """A target on one number (`metric`), for one spell where the number is
    a spell's (`spell`, as typed; matched without regard to case), set at
    `set_at` (UTC, ISO 8601). A share's target is 0 to 1."""

    metric: Metric
    spell: str | None = Field(default=None, min_length=1, max_length=MAX_SPELL_TEXT)
    target: float = Field(ge=0, le=_MAX_TARGET)
    set_at: str = Field(min_length=1, max_length=40)


class StoreFile(_Model):
    format: Literal[1] = STORE_FORMAT
    next_id: int = Field(default=1, ge=1, le=MAX_INT)
    sessions: tuple[SavedSession, ...] = Field(default=(), max_length=MAX_SESSIONS)
    goals: tuple[Goal, ...] = Field(default=(), max_length=MAX_GOALS)


class GoalGrade(_Model):
    """One goal against one segment's numbers: the goal, its metric's
    direction, the segment's value (None when the segment has no such
    number: the spell was not cast or the buff never up there), whether it
    was met (None with no value), for an uptime where it was read
    (`source`: your debuff on at least one unit, or the buff on you), and
    the words for it."""

    goal: Goal
    direction: Direction
    value: float | None
    met: bool | None
    # An uptime goal's value: your debuff on other units, or the buff on you.
    source: UptimeSource | None = None
    words: str


def default_path() -> Path:
    """``<user data dir>/wowlab/practice.json``."""
    return platformdirs.user_data_path("wowlab") / "practice.json"


def _now(now: datetime | None) -> str:
    return (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ─── the numbers ─────────────────────────────────────────────────────────────


def _top(values: dict[str, float]) -> tuple[Named, ...]:
    ranked = sorted(values.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_NAMED]
    return tuple(Named(name=name[:MAX_SPELL_TEXT], value=value) for name, value in ranked if name)


def _shares(rows: Iterable[practice.BuffUptime]) -> dict[str, float]:
    out: dict[str, float] = {}
    for row in rows:
        out[row.spell_name] = round(min(1.0, out.get(row.spell_name, 0.0) + row.share), 4)
    return out


def numbers_of(summary: practice.PracticeSummary) -> PracticeNumbers:
    """A summary's numbers, as rates and shares. Ranks of one spell (one
    name, several ids) are added; of a cooldown's ranks, the most cast one's
    use is kept, as `practice.compare` does."""
    rate = summary.seconds  # at least 1 s
    spells: dict[str, float] = {}
    for use in summary.spells:
        spells[use.spell_name] = round(spells.get(use.spell_name, 0.0) + use.per_minute, 2)
    best: dict[str, practice.CooldownUse] = {}
    for cd in summary.cooldowns:
        held = best.get(cd.spell_name)
        if held is None or (cd.casts, -cd.spell_id) > (held.casts, -held.spell_id):
            best[cd.spell_name] = cd
    line = summary.timeline
    idle = (
        None
        if line is None
        else (round(min(1.0, line.idle_seconds / line.seconds), 4) if line.seconds > 0 else 0.0)
    )
    return PracticeNumbers(
        seconds=round(summary.segment.seconds, 3),
        dps=summary.dps,
        gcd_busy=round(min(1.0, summary.gcd.share), 4),
        idle_share=idle,
        pauses_per_minute=round(summary.gcd.pauses * 60 / rate, 2),
        longest_pause=summary.gcd.longest_pause,
        casts_per_minute=round(summary.casts * 60 / rate, 2),
        spells=_top(spells),
        cooldowns=_top({k: round(v.share, 4) for k, v in best.items()}),
        buffs=_top(_shares(summary.buffs)),
        debuffs=_top(_shares(summary.debuffs)),
        assumed=summary.timings == "assumed",
    )


def _named(rows: Sequence[Named], spell: str) -> float | None:
    key = spell.casefold()
    for row in rows:
        if row.name.casefold() == key:
            return row.value
    return None


def value_of(numbers: PracticeNumbers, metric: Metric, spell: str | None) -> float | None:
    """The number a goal on `metric` (and `spell`) reads, or None when the
    segment has none. `uptime` reads your debuff of that name on other
    units, and only when there is none, the buff of that name on you
    (`uptime_source`)."""
    if metric == "gcd-busy":
        return numbers.gcd_busy
    if metric == "idle":
        return numbers.idle_share
    if metric == "pauses":
        return numbers.pauses_per_minute
    if metric == "longest-pause":
        return numbers.longest_pause
    if metric == "dps":
        return numbers.dps
    if metric == "casts":
        return numbers.casts_per_minute if spell is None else _named(numbers.spells, spell)
    if spell is None:
        return None
    if metric == "cooldown-use":
        return _named(numbers.cooldowns, spell)
    debuff = _named(numbers.debuffs, spell)
    return debuff if debuff is not None else _named(numbers.buffs, spell)


def uptime_source(numbers: PracticeNumbers, spell: str) -> UptimeSource | None:
    """Where an uptime of `spell` is read from: your debuff of that name on
    other units (`on_units`), else the buff on you (`on_you`), else None."""
    if _named(numbers.debuffs, spell) is not None:
        return "on_units"
    if _named(numbers.buffs, spell) is not None:
        return "on_you"
    return None


def shown_value(info: MetricInfo, value: float) -> str:
    """A value in the metric's words: `87%`, `12.5 a minute`, `3.2 s`."""
    if info.kind == "share":
        return f"{value * 100:.0f}%"
    if info.kind == "seconds":
        return f"{value:.1f} s"
    return f"{value:,.1f} {info.unit}"


_SOURCE_WORDS: dict[str, str] = {"on_units": " (on at least one unit)", "on_you": " (on you)"}


def goal_words(goal: Goal, source: UptimeSource | None = None) -> str:
    """A goal in words: "Corruption uptime: at least 95%", and with
    `source`, where its uptime was read: "Corruption uptime (on at least
    one unit): at least 95%"."""
    info = metric_info(goal.metric)
    what = (
        info.label
        if goal.spell is None
        else f"{goal.spell} {info.label[0].lower()}{info.label[1:]}"
    )
    if source is not None:
        what += _SOURCE_WORDS[source]
    side = "at least" if info.direction == "at_least" else "at most"
    return f"{what}: {side} {shown_value(info, goal.target)}"


def grade(goals: Iterable[Goal], numbers: PracticeNumbers) -> list[GoalGrade]:
    """Each goal against one segment's numbers, in the goals' order."""
    out: list[GoalGrade] = []
    for goal in goals:
        info = metric_info(goal.metric)
        value = value_of(numbers, goal.metric, goal.spell)
        source = (
            uptime_source(numbers, goal.spell)
            if goal.metric == "uptime" and goal.spell is not None
            else None
        )
        said = goal_words(goal, source)
        if value is None:
            met: bool | None = None
            words = f"{said}; not in this segment"
        else:
            met = value >= goal.target if info.direction == "at_least" else value <= goal.target
            words = f"{said}; {shown_value(info, value)}, {'met' if met else 'not met'}"
        out.append(
            GoalGrade(
                goal=goal,
                direction=info.direction,
                value=value,
                met=met,
                source=source,
                words=words,
            )
        )
    return out


def parse_target(metric: Metric, text: str) -> float:
    """A goal's target as typed: a share as a percent (`95` or `95%`), a
    time in seconds (`3` or `3s`), a rate as a number. Raises
    `PracticeStoreError`."""
    info = metric_info(metric)
    raw = text.strip()
    if len(raw) > 20:
        raise PracticeStoreError("a target is a number, such as 95% or 2.5")
    if info.kind == "share":
        raw = raw.removesuffix("%").rstrip()
    elif info.kind == "seconds":
        raw = raw.removesuffix("s").rstrip()
    if not _NUMBER.match(raw):
        unit = {"share": "a percent, such as 95%", "seconds": "seconds, such as 3"}.get(
            info.kind, "a number, such as 2.5"
        )
        raise PracticeStoreError(f"the target for {metric} is {unit}")
    value = float(raw)
    if info.kind == "share":
        if value > 100:
            raise PracticeStoreError("a percent is at most 100")
        return round(value / 100, 6)
    return value


# ─── changes ─────────────────────────────────────────────────────────────────


def add_session(
    file: StoreFile,
    summary: practice.PracticeSummary,
    log: str,
    *,
    label: str | None = None,
    now: datetime | None = None,
) -> tuple[StoreFile, SavedSession, tuple[SavedSession, ...]]:
    """The file with `summary` kept as a new session, the session, and the
    oldest sessions dropped to stay at `MAX_SESSIONS`."""
    seg = summary.segment
    if label is not None:
        label = label.strip() or None
    if label is not None and (len(label) > MAX_LABEL or not label.isprintable()):
        raise PracticeStoreError(f"a label is at most {MAX_LABEL} printable characters")
    session = SavedSession(
        id=file.next_id,
        saved_at=_now(now),
        label=label,
        character=seg.name[:512] if seg.name else None,
        log=log,
        segment=seg.index,
        start=seg.start[:64],
        end=seg.end[:64],
        log_patch=summary.log_patch[:64] if summary.log_patch else None,
        numbers=numbers_of(summary),
    )
    kept = (*file.sessions, session)
    over = max(0, len(kept) - MAX_SESSIONS)
    after = file.model_copy(update={"sessions": kept[over:], "next_id": file.next_id + 1})
    return after, session, kept[:over]


def _same_goal(goal: Goal, metric: Metric, spell: str | None) -> bool:
    if goal.metric != metric:
        return False
    if goal.spell is None or spell is None:
        return goal.spell is spell
    return goal.spell.casefold() == spell.casefold()


def set_goal(
    file: StoreFile,
    metric: Metric,
    target: float,
    spell: str | None = None,
    *,
    now: datetime | None = None,
) -> tuple[StoreFile, Goal, Goal | None]:
    """The file with the goal set, the goal, and the one it replaces (same
    number and spell). Raises `PracticeStoreError` for a spell where the
    number takes none, none where it needs one, or past `MAX_GOALS`."""
    info = metric_info(metric)
    name = spell.strip() if spell is not None else None
    if name == "":
        name = None
    if name is not None and (len(name) > MAX_SPELL_TEXT or not name.isprintable()):
        raise PracticeStoreError(f"a spell's name is at most {MAX_SPELL_TEXT} printable characters")
    if info.spell == "none" and name is not None:
        raise PracticeStoreError(f"{metric} is not a spell's number: give no --spell")
    if info.spell == "needed" and name is None:
        raise PracticeStoreError(f"{metric} is a spell's number: name it with --spell")
    goal = Goal(metric=metric, spell=name, target=target, set_at=_now(now))
    old = next((g for g in file.goals if _same_goal(g, metric, name)), None)
    goals = tuple(goal if g is old else g for g in file.goals)
    if old is None:
        if len(file.goals) >= MAX_GOALS:
            raise PracticeStoreError(f"wowlab keeps at most {MAX_GOALS} goals")
        goals = (*goals, goal)
    return file.model_copy(update={"goals": goals}), goal, old


def remove_goal(
    file: StoreFile, metric: Metric, spell: str | None = None
) -> tuple[StoreFile, Goal | None]:
    """The file without the goal on that number and spell, and the goal
    dropped (None when there was none)."""
    name = spell.strip() if spell is not None else None
    old = next((g for g in file.goals if _same_goal(g, metric, name or None)), None)
    if old is None:
        return file, None
    return file.model_copy(update={"goals": tuple(g for g in file.goals if g is not old)}), old


# ─── the file ────────────────────────────────────────────────────────────────


def _read_bytes(path: Path) -> tuple[bytes, Stamp] | None:
    """The file's bytes and its stamp as read, or None when there is none."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise PracticeStoreError(f"{path}: {exc.strerror or exc}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise PracticeStoreError(f"{path} is not a regular file")
        if st.st_size > MAX_STORE_BYTES:
            raise PracticeStoreError(f"{path} is over the {MAX_STORE_BYTES}-byte limit")
        chunks: list[bytes] = []
        total = 0
        while total <= MAX_STORE_BYTES:
            chunk = os.read(fd, MAX_STORE_BYTES + 1 - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
    except OSError as exc:
        raise PracticeStoreError(f"{path}: {exc.strerror or exc}") from exc
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if len(data) > MAX_STORE_BYTES:
        raise PracticeStoreError(f"{path} is over the {MAX_STORE_BYTES}-byte limit")
    return data, (st.st_mtime_ns, st.st_size, st.st_ino)


def _stamp_now(path: Path) -> Stamp:
    """The file's stamp now, or None when there is none."""
    try:
        st = path.stat()  # follows a link, as the read's fstat does
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise PracticeStoreError(f"{path}: {exc.strerror or exc}") from exc
    return (st.st_mtime_ns, st.st_size, st.st_ino)


def _refuse(folder: Path) -> None:
    try:
        refuse_install(folder, _WHAT)
    except LookLocationError as exc:
        raise PracticeStoreError(str(exc)) from None


def read(path: Path | None = None) -> StoreFile:
    """The saved sessions and goals. No file: none. Raises
    `PracticeStoreError` for a file that cannot be read or is not one."""
    return read_stamped(path)[0]


def read_stamped(path: Path | None = None) -> tuple[StoreFile, Stamp]:
    """`read`, and the file's stamp as read (its modification time in
    nanoseconds, size and inode; None when there is no file), which `write`
    takes as `expect` to refuse replacing a file another run changed."""
    path = default_path() if path is None else path
    _refuse(path.parent)
    found = _read_bytes(path)
    if found is None:
        return StoreFile(), None
    data, stamp = found
    try:
        return StoreFile.model_validate_json(data), stamp
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"]) or "(top level)"
        raise PracticeStoreError(
            f"{path} is not a practice file ({exc.error_count()} problem(s); first at "
            f"{where}: {first['msg']})"
        ) from None


def _encoded(file: StoreFile) -> bytes:
    data = json.dumps(file.model_dump(mode="json"), separators=(",", ":"), ensure_ascii=True)
    data += "\n"
    return data.encode("ascii")


def _unchanged(path: Path, expect: Stamp | Literal["any"]) -> None:
    if expect != "any" and _stamp_now(path) != expect:
        raise PracticeStoreError(CHANGED_MEANWHILE)


def write(
    file: StoreFile, path: Path | None = None, *, expect: Stamp | Literal["any"] = "any"
) -> None:
    """Write the file whole: a temporary file beside it, renamed over it.
    The folder is refused before and after it is made when it is in an
    install. With `expect` (the stamp `read_stamped` gave), the file is
    replaced only if it is still as it was read: another run that saved or
    changed a goal meanwhile is refused (`CHANGED_MEANWHILE`), not lost; it
    is checked before the temporary file is written and again just before
    the rename. Raises `PracticeStoreError`."""
    path = default_path() if path is None else path
    _unchanged(path, expect)
    data = _encoded(file)
    if len(data) > MAX_STORE_BYTES:
        raise PracticeStoreError(
            f"the practice sessions would pass the {MAX_STORE_BYTES}-byte limit"
        )
    folder = path.parent
    try:
        _refuse(folder)
        make_private_dirs(folder)
        _refuse(folder)
    except OSError as exc:
        raise PracticeStoreError(f"{folder}: {exc.strerror or exc}") from exc
    temporary = folder / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        with temporary.open("xb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        _unchanged(path, expect)
        temporary.replace(path)
    except PracticeStoreError:
        temporary.unlink(missing_ok=True)
        raise
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise PracticeStoreError(f"{path}: {exc.strerror or exc}") from exc
