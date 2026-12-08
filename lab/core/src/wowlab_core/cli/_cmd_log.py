"""`wowlab log tail`, `wowlab log practice` (M22-20), and the combat-log
folder helpers other commands share (M16-111)."""

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal

import typer
from pydantic import Field, RootModel

from wowlab_core import (
    combatlog,
    gamedata,
    layout,
    longpath,
    practice,
    practicestore,
)
from wowlab_core.cli._common import (
    EXIT_OK,
    EXIT_USAGE,
    CliError,
    FlavorOpt,
    JsonOpt,
    NotesOpt,
    RootOpt,
    _emit,
    _handled,
    _json_text,
    _map_strings,
    _note,
    _open,
    _Out,
    _Report,
    _say,
    _say_err,
    _say_notes,
    log_app,
)

# ─── log ─────────────────────────────────────────────────────────────────────

_LOG_POLL = 0.5  # seconds between looks at the log while following
_follow_sleep: Callable[[float], None] = time.sleep  # a test replaces it
MAX_TAIL_LINES = 100_000
_NO_LOG = (
    "no combat log under Logs/ (the client creates one when combat logging is turned on, "
    "by /combatlog or by an addon)"
)
_BATCHES = (
    "the client adds to this file in batches, and only while combat logging is on: the "
    "latest events may not be on disk yet, and if logging is off, this file ends where "
    "logging was turned off or the client closed"
)
_STILL_WRITING = "the last line is still being written and is not shown"


class LogFollowing(_Out):
    """From here on, lines come from `file` (`log tail --follow`)."""

    kind: Literal["following"] = "following"
    file: str  # relative to the flavor folder
    reason: Literal["start", "rotated", "truncated", "replaced"]


type LogEntry = Annotated[
    combatlog.Record | combatlog.Unparsed | LogFollowing, Field(discriminator="kind")
]


class LogTailLine(RootModel[LogEntry]):
    """`wowlab log tail --follow --json`: one per line of output."""


class LogTailReport(_Out):
    """`wowlab log tail --json`."""

    file: str | None  # relative to the flavor folder; None when there is no combat log
    entries: list[combatlog.Entry]
    notes: list[
        str
    ]  # the caveats the text output also prints (the no-log message on stdout, the others on stderr)


def _logs_dir(lay: layout.Layout) -> Path | None:
    """The flavor's `Logs/` folder, however its case is spelled, or None."""
    for child in sorted(longpath.iterdir(lay.flavor_path)):
        if child.name.casefold() == "logs" and longpath.is_dir(child):
            return child
    return None


def _rel(lay: layout.Layout, path: Path) -> str:
    try:
        return path.relative_to(lay.flavor_path).as_posix()
    except ValueError:
        return str(path)


_FOLLOWING_WORDS = {
    "start": "",
    "rotated": " (a new log file)",
    "truncated": " (the file shrank or its earlier bytes changed; reading it from the start)",
    "replaced": " (a different file under this name; reading it from the start)",
}


def _print_log_entry(entry: combatlog.Entry | LogFollowing, json_out: bool) -> None:
    if json_out:
        line = LogTailLine(entry).model_dump(mode="json")
        _Report.printed = True
        typer.echo(json.dumps(_map_strings(line, _json_text), ensure_ascii=True))
    elif isinstance(entry, LogFollowing):
        _say(f"==> {entry.file}{_FOLLOWING_WORDS[entry.reason]} <==")
    elif isinstance(entry, combatlog.Unparsed):
        cut = ""
        if entry.truncated:
            kept = len(entry.raw.encode("utf-8", "surrogateescape"))  # bytes, not characters
            cut = f" (cut to its first {kept} of {entry.length} bytes)"
        _say(f"(not tokenized: {entry.reason}){cut} {entry.raw}")
    else:
        _say(entry.raw)


def _follow_log(
    lay: layout.Layout,
    newest: Path | None,
    end: int | None,
    entries: list[combatlog.Entry],
    json_out: bool,
) -> None:
    """`log tail --follow`: print as the client appends, until Ctrl-C."""
    logs = _logs_dir(lay)
    if newest is None:
        _note("{}; waiting for one", _NO_LOG)
    while logs is None:
        _follow_sleep(_LOG_POLL)
        logs = _logs_dir(lay)
    # With no log when the command started, the first one found is read whole.
    stream = combatlog.follow(
        newest or logs,
        offset=end if newest is not None else 0,
        poll_interval=_LOG_POLL,
        sleep=_follow_sleep,
    )
    noted = False
    try:
        for item in stream:
            if isinstance(item, combatlog.Following):
                _print_log_entry(
                    LogFollowing(file=_rel(lay, item.path), reason=item.reason), json_out
                )
                if not noted:
                    _note(_BATCHES)
                    noted = True
                if item.reason == "start":
                    for entry in entries:
                        _print_log_entry(entry, json_out)
                    entries = []
            else:
                _print_log_entry(item, json_out)
    finally:
        stream.close()


@log_app.command("tail", short_help="The last lines of the newest combat log.")
@_handled
def log_tail(
    follow: Annotated[
        bool,
        typer.Option(
            "--follow",
            "-f",
            help="Keep printing lines as the client appends them, including in a "
            "new log file, until interrupted. Waits for a log if there is none yet.",
        ),
    ] = False,
    lines: Annotated[
        int,
        typer.Option(
            "--lines",
            "-n",
            min=0,
            max=MAX_TAIL_LINES,
            help=f"How many of the last lines to print (at most {MAX_TAIL_LINES:,}).",
        ),
    ] = 10,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """The last lines of the newest combat log (Logs/WoWCombatLog*.txt), tokenized.

    \f
    JSON: LogTailReport; with --follow, one LogTailLine per line of output."""
    # Line-delimited before anything can fail: an error is one line too.
    _Report.lines = follow and json_out
    _, _, lay = _open(root, flavor)
    logs = _logs_dir(lay)
    newest = combatlog.newest_log(logs) if logs is not None else None
    entries: list[combatlog.Entry] = []
    end: int | None = None
    notes = [_NO_LOG]
    if newest is not None:
        # Before the read: a line finished since is not "partial".
        size = longpath.stat(newest).st_size
        entries, end = combatlog.tail(newest, lines)
        notes = [_BATCHES] + ([_STILL_WRITING] if end < size else [])
    if follow:
        try:
            _follow_log(lay, newest, end, entries, json_out)
        except KeyboardInterrupt:
            raise typer.Exit(EXIT_OK) from None
        return
    report = LogTailReport(file=_rel(lay, newest) if newest else None, entries=entries, notes=notes)
    if json_out:
        _emit(report)
        return
    if newest is None:
        _say(_NO_LOG)
        return
    _print_log_entry(LogFollowing(file=_rel(lay, newest), reason="start"), json_out)
    for entry in entries:
        _print_log_entry(entry, json_out)
    for note in notes:
        _say_err(note)


# ─── log practice (M22-20) ───────────────────────────────────────────────────

MAX_GAP_SECONDS = 600.0
_PRACTICE_NOTES = [
    "Only what the client wrote while combat logging was on, and only what it showed you. "
    "Damage counts your own hits and your pets' and summons' as the log recorded them; what "
    "other players' hits the log recorded on the same targets is left out.",
    "Global cooldowns and cooldowns come from the game's spell table for the installed "
    "version; haste and talents that shorten them are not read, and a log recorded before "
    "a patch may not match that table.",
    "Cooldown use counts at most the cooldown's length into the segment, plus one: a cooldown "
    "several spells share, one already running when the segment starts, and one that starts "
    "only when the effect ends each allow fewer. When a cooldown was first used, how late each "
    "later use came, and how long it sat ready and unused take it as ready when the segment "
    "began, unless your last use of it earlier in the same log shows it still running then; "
    "a shared cooldown, one used before the log began, and one that starts when the effect "
    "ends make these read later and longer than they were.",
    "wowlab counts only the global cooldown of a channelled spell; it reads no channel's end.",
    "Buffs are the ones on you, from their applied, refreshed and removed lines; one "
    "refreshed or removed with no applied line before it was on you when logging began.",
]
_PRACTICE_FALLBACK = (
    "Without the game's spell table every cast, auto-repeat shots included, is taken as a "
    "1.5 s global cooldown, and cooldown use is not shown."
)


_PRACTICE_WINDOW = (
    "Between the two times given, your casts and your and your pets' hits are one "
    "segment, however long the pauses; a new log header, or another of your characters, "
    "starts a new one. A battleground's match holds the wait before the gates open, your "
    "deaths and the waits at the graveyard: idle time there was not yours to use, and the "
    "idle stretches name the deaths and the debuffs on you the log shows."
)
_PRACTICE_COMPARE = (
    "Two segments compare by rates and shares (casts and pauses a minute, the share of the "
    "segment idle, a cooldown's time ready and unused as a share of the segment), so segments "
    "of different lengths compare; the longest pause is in seconds. A difference is marked when "
    "a share moved by 5 points or more, a rate by a tenth of the first or more and at least "
    "0.5, or a time by a second or more. The casts of spells with no row in the spell table are "
    "shown for each side and not marked: their time counts as none, so a side with many looks "
    "idler than it was."
)
_PRACTICE_TIMELINE = (
    "Idle time is time off the global cooldown and not casting; a stretch counts in whole "
    "global cooldowns of 1.5 s, as wowlab reads no haste. A cast that failed while being cast "
    "counts as busy from its start to its failure. A channelled spell counts for its global "
    "cooldown only, so the rest of the channel shows as idle. Only a wand or auto-repeat "
    "shot's logged cast counts; the time between shots shows as idle. A spell with no row in "
    "the spell table counts as taking no time; an idle stretch says when the cast before it "
    "has no row, and how many such casts fell inside it. Each stretch names what the log shows in "
    "it: casts that failed and why, debuffs put on you, and your death."
)


def _practice_notes(
    gap: float, table: bool, window: bool = False, compared: bool = False
) -> list[str]:
    """The standing notes of one run: the gap it used (or the window), the
    timing note that is true of it, and the comparison's when it compared."""
    segment = (
        _PRACTICE_WINDOW
        if window
        else (
            f"A segment is a run of your casts and of your and your pets' hits with no pause "
            f"longer than {gap:g} s; a new log header, or another of your characters, starts "
            "a new one."
        )
    )
    notes = [_PRACTICE_NOTES[0], segment, *_PRACTICE_NOTES[1:]]
    if not table:
        notes[2] = _PRACTICE_FALLBACK
        notes.remove(_PRACTICE_NOTES[2])
    notes.append(_PRACTICE_TIMELINE)
    if compared:
        notes.append(_PRACTICE_COMPARE)
    return notes


class PracticeReport(_Out):
    """`wowlab log practice --json`: the segments of one combat log, and
    with `--segment` the summary of one of them, its timeline included.
    `since` and `until` are the window given (`--since`, `--until`), null
    when none. With `--with`, `other_file` and `other` are the segment it is
    compared against (of `--with-file`, or of the same log), and
    `comparison` the two side by side (`summary` is the attempt, `other`
    the base); all three are null without it."""

    file: str | None  # relative to the flavor folder; None when there is no combat log
    logs: list[str]  # every combat log's file name under Logs/, oldest first
    gap: float  # seconds: a longer pause starts a new segment
    segments: list[practice.PracticeSegment]
    segments_left_out: int = 0
    summary: practice.PracticeSummary | None = None
    since: int | None = None
    until: int | None = None
    other_file: str | None = None
    other: practice.PracticeSummary | None = None
    comparison: practice.PracticeComparison | None = None
    # With --with: the sentence on the game versions the two logs' headers
    # name against the spell table's version, null when there is none to say.
    builds_words: str | None = None
    # M25-48: with --segment, the summary graded against each goal kept by
    # `log practice-goal set` (empty when none is set).
    goals: list[practicestore.GoalGrade] = Field(default_factory=list)
    # Whether the installed version's spell timing table is cached (`table`),
    # or not (`missing`: every global cooldown is assumed 1.5 s and no
    # cooldown use is given), the version looked for, and the wowlab
    # arguments that download the table when it is missing.
    timings: Literal["table", "missing"]
    timing_build: str | None
    fetch: list[str] | None = None
    notes: list[str]


def _practice_timings(version: str | None) -> dict[int, practice.SpellTiming] | None:
    """The spell timings cached for `version`, or None. Never fetches."""
    if version is None:
        return None
    try:
        rows = gamedata.cached_rows(practice.TIMING_TABLE, version)
        return practice.timings_from_rows(rows) if rows is not None else None
    except (ValueError, OSError, gamedata.GameDataError):
        return None


def _practice_clock(timestamp: str) -> str:
    """A log timestamp's time of day to the second, as written."""
    return timestamp.rpartition(" ")[2].split(".", 1)[0]


def _practice_counted(n: int, word: str) -> str:
    return f"{n:,} {word}" if n == 1 else f"{n:,} {word}s"


def _practice_pct(share: float) -> str:
    return f"{share * 100:.0f}%"


def _say_segments(report: PracticeReport) -> None:
    _say(f"Segments in {report.file}:")
    for seg in report.segments:
        hit = f", {', '.join(seg.targets)}" if seg.targets else ""
        _say(
            f"  {seg.index}. {_practice_clock(seg.start)} to {_practice_clock(seg.end)}, {seg.seconds:.0f} s, "
            f"{_practice_counted(seg.casts, 'cast')}, {seg.damage:,} damage{hit}"
        )
    if report.segments_left_out:
        _say(f"  and {_practice_counted(report.segments_left_out, 'more segment')} not listed")
    _say("Pick one with --segment N.")


def _say_practice(report: PracticeReport, s: practice.PracticeSummary) -> None:
    seg = s.segment
    who = f", {seg.name}" if seg.name else ""
    _say(f"Segment {seg.index} of {report.file}: {s.seconds:.1f} s{who}")
    d = s.damage
    _say(f"Damage: {d.total:,} ({s.dps:,.1f} per second)")
    for src in d.by_source:
        label = "you" if src.you else (src.name or src.guid)
        _say(f"  {label}: {src.amount:,} ({_practice_pct(src.share)})")
    if d.others_on_targets:
        _say(
            f"  left out: {d.others_on_targets:,} in other players' hits the log recorded "
            "on the same targets"
        )
    _say(f"Casts: {s.casts:,}")
    for sp in s.spells:
        every = f", every {sp.median_gap:.1f} s" if sp.median_gap is not None else ""
        _say(f"  {sp.spell_name}: {sp.casts:,} ({sp.per_minute:.1f} a minute{every})")
    g = s.gcd
    _say(
        f"Casting or on the global cooldown: {g.busy_seconds:.1f} s of {s.seconds:.1f} s "
        f"({_practice_pct(g.share)}), "
        f"{_practice_counted(g.pauses, 'pause')} over {practice.PAUSE_SECONDS:.0f} s, "
        f"longest idle {g.longest_pause:.1f} s"
    )
    if g.no_gcd_data:
        _say(
            f"  {_practice_counted(g.no_gcd_data, 'cast')} of spells with no global "
            "cooldown in the spell table, counted as none"
        )
    if s.cooldowns:
        _say("Cooldowns:")
        for cd in s.cooldowns:
            _say(
                f"  {cd.spell_name} ({cd.cooldown_ms / 1000:g} s): {cd.casts:,} of at most "
                f"{cd.possible:,} ({_practice_pct(cd.share)})"
            )
    if s.buffs:
        _say("Buffs on you:")
        for b in s.buffs:
            _say(f"  {b.spell_name}: {_practice_pct(b.share)} ({b.seconds:.1f} s)")
    if s.debuffs:
        _say("Your debuffs on others (up on at least one):")
        for b in s.debuffs:
            before = " (on before logging began)" if b.on_before_log else ""
            _say(f"  {b.spell_name}: {_practice_pct(b.share)} ({b.seconds:.1f} s){before}")
    _say_timeline(s)


_TIMELINE_SHOWN = 5


def _say_timeline(s: practice.PracticeSummary) -> None:
    """The idle stretches of a summary's timeline, the longest five, in
    order."""
    line = s.timeline
    if line is None:
        return
    if not line.idle:
        _say("Idle for a global cooldown or more: never")
        return
    _say(
        f"Idle for a global cooldown or more: {_practice_counted(len(line.idle), 'time')}, "
        f"{_practice_counted(line.idle_gcds, 'global cooldown')} in all "
        f"({line.idle_seconds:.1f} s)"
    )
    longest = sorted(line.idle, key=lambda i: (-i.seconds, i.start))[:_TIMELINE_SHOWN]
    for idle in sorted(longest, key=lambda i: i.start):
        around = []
        if idle.after:
            around.append(f"after {idle.after}")
        if idle.before:
            around.append(f"before {idle.before}")
        where = f", {' and '.join(around)}" if around else ""
        inside = _idle_inside(idle)
        _say(f"  at {idle.start:.1f} s: {idle.seconds:.1f} s idle{where}{inside}")
    if len(line.idle) > len(longest):
        _say(f"  and {_practice_counted(len(line.idle) - len(longest), 'shorter one')}")


def _idle_names(names: tuple[str, ...], count: int) -> str:
    more = count - len(names)
    return ", ".join(names) + (f" and {more:,} more" if more > 0 else "")


def _idle_inside(idle: practice.IdleStretch) -> str:
    """What the log shows inside an idle stretch, as `; …` clauses."""
    said: list[str] = []
    if idle.died:
        said.append("you died")
    if idle.failed:
        said.append(f"failed: {_idle_names(idle.failed, idle.failed_count)}")
    if idle.debuffs:
        said.append(f"debuffs on you: {_idle_names(idle.debuffs, idle.debuffs_count)}")
    if idle.casts_inside:
        said.append(f"{_practice_counted(idle.casts_inside, 'cast')} counted as taking no time")
    if idle.after_no_row and idle.after:
        said.append(f"{idle.after} has no row in the spell table")
    return "".join(f"; {x}" for x in said)


def _idle_words(s: practice.PracticeSummary) -> str:
    """One side's idle summary and its casts with no row, for a comparison."""
    line = s.timeline
    idle = (
        "never idle for a global cooldown or more"
        if line is None or not line.idle
        else f"idle for a global cooldown or more {_practice_counted(len(line.idle), 'time')}, "
        f"{line.idle_seconds:.1f} s in all"
    )
    return (
        f"{idle}; {_practice_counted(s.gcd.no_gcd_data, 'cast')} of spells with no row in the "
        "spell table"
    )


def _compared_value(v: float | None, unit: str) -> str:
    if v is None:
        return "none"
    if unit == "%":
        return _practice_pct(v)
    if unit == "s":
        return f"{v:.1f} s"
    if unit == "n":
        return f"{v:,.0f}"
    return f"{v:,.1f}"


def _compared_text(c: practice.Compared, unit: str) -> str:
    """`base → attempt (change)` for one compared number, `*` at the end
    when it is marked. `unit`: `%` (a share), `s` (seconds), `n` (a count),
    anything else a rate."""
    text = f"{_compared_value(c.base, unit)} → {_compared_value(c.attempt, unit)}"
    if c.change:
        if unit == "%":
            change = f"{c.change * 100:+.0f} points"
        elif unit == "s":
            change = f"{c.change:+.1f} s"
        elif unit == "n":
            change = f"{c.change:+,.0f}"
        else:
            change = f"{c.change:+,.1f}"
        text += f" ({change})"
    return text + (" *" if c.marked else "")


def _say_compare(
    report: PracticeReport,
    s: practice.PracticeSummary,
    o: practice.PracticeSummary,
    c: practice.PracticeComparison,
) -> None:
    _say(
        f"Segment {o.segment.index} of {report.other_file} (base) → segment {s.segment.index} "
        f"of {report.file}:"
    )
    _say(f"  Base: {_idle_words(o)}")
    _say(f"  Segment {s.segment.index}: {_idle_words(s)}")
    _say(f"  Length: {_compared_text(c.seconds, 's')}")
    _say(f"  Damage a second: {_compared_text(c.dps, 'r')}")
    _say(f"  Casting or on the global cooldown: {_compared_text(c.gcd_busy, '%')}")
    _say(
        f"  Pauses over {practice.PAUSE_SECONDS:.0f} s a minute: "
        f"{_compared_text(c.pauses_per_minute, 'r')}"
    )
    _say(f"  Longest idle: {_compared_text(c.longest_pause, 's')}")
    _say(
        f"  Share of the segment idle for a global cooldown or more: "
        f"{_compared_text(c.idle_share, '%')}"
    )
    _say(f"  Casts of spells with no row in the spell table: {_compared_text(c.no_gcd_data, 'n')}")
    if c.spells:
        _say("Casts a minute:")
        for sp in c.spells:
            _say(
                f"  {sp.spell_name}: {_compared_text(sp.per_minute, 'r')} "
                f"({sp.base_casts:,} and {sp.attempt_casts:,} casts)"
            )
    if c.cooldowns:
        _say("Cooldowns:")
        for cd in c.cooldowns:
            parts = [f"used {_compared_text(cd.use, '%')}"]
            if cd.drift is not None:
                parts.append(f"late on average {_compared_text(cd.drift, 's')}")
            if cd.ready_unused is not None:
                parts.append(
                    f"ready and unused, of the segment {_compared_text(cd.ready_unused, '%')}"
                )
            _say(f"  {cd.spell_name} ({cd.cooldown_ms / 1000:g} s): {'; '.join(parts)}")
    if c.buffs:
        _say("Buffs on you:")
        for b in c.buffs:
            carried = " (on you when logging began)" if b.on_before_log else ""
            _say(f"  {b.spell_name}: {_compared_text(b.uptime, '%')}{carried}")
    _say(f"* marks a difference worth a look ({c.marked:,} marked).")


_PRACTICE_GOALS_UNREAD = (
    "Your practice goals were not read: wowlab's file of practice sessions and goals cannot "
    "be read (wowlab log practice-goal list says why)."
)


def _practice_goals(
    summary: practice.PracticeSummary | None,
) -> tuple[list[practicestore.GoalGrade], str | None]:
    """`summary` graded against the goals kept (M25-48), and the note to
    add when they cannot be read. Reads wowlab's own file only."""
    if summary is None:
        return [], None
    try:
        kept = practicestore.read()
    except practicestore.PracticeStoreError:
        return [], _PRACTICE_GOALS_UNREAD
    return practicestore.grade(kept.goals, practicestore.numbers_of(summary)), None


def _say_goals(goals: list[practicestore.GoalGrade]) -> None:
    """The goals against this segment, one line each, after a count."""
    if not goals:
        return
    met = sum(1 for g in goals if g.met)
    _say(f"Goals: {met} of {len(goals)} met")
    for g in goals:
        _say(f"  {g.words}")


def _patch_of(version: str | None) -> str | None:
    """The patch of a version (1.60.1 of 1.60.1.71037), as a log header names it."""
    return ".".join(version.split(".")[:3]) if version else None


def _builds_differ(
    s: practice.PracticeSummary, o: practice.PracticeSummary | None, version: str | None
) -> bool:
    patches = {s.log_patch, o.log_patch if o is not None else None, _patch_of(version)}
    return len(patches - {None}) > 1


def _builds_words(
    s: practice.PracticeSummary, o: practice.PracticeSummary, version: str | None, two: bool
) -> str | None:
    """What the two logs' headers say of the game version they were written
    by, against the spell table both are timed with (D6); None when it is
    one log and its patch is the table's."""
    table = f"the spell table of {version}" if version else "a 1.5 s global cooldown for every cast"
    if _builds_differ(s, o, version):
        a, b = o.log_patch or "a version its header does not name", s.log_patch or "not named"
        return (
            f"The base's log was written by game version {a} and the other's by {b}; both are "
            f"timed with {table}, so a spell whose timing changed between them is read wrongly "
            "on one side."
        )
    if two:
        return (
            f"Both logs' headers name only the patch ({s.log_patch or 'not named'}), not the "
            f"build: a log from another build of it is timed with {table} too."
        )
    return None


@log_app.command(
    "practice",
    short_help="Casts, cooldowns and buffs in one stretch of a combat log.",
)
@_handled
def log_practice(
    file: Annotated[
        str | None,
        typer.Option("--file", help="The combat log's file name under Logs/. Default: the newest."),
    ] = None,
    segment: Annotated[
        int | None,
        typer.Option(
            "--segment",
            min=1,
            help="The segment to summarize, by its number in the list. Without it, the "
            "segments are listed.",
        ),
    ] = None,
    gap: Annotated[
        float,
        typer.Option(
            "--gap",
            min=1.0,
            max=MAX_GAP_SECONDS,
            help="Seconds without a cast or a hit of yours that end a segment.",
        ),
    ] = practice.DEFAULT_GAP_SECONDS,
    with_segment: Annotated[
        int | None,
        typer.Option(
            "--with",
            min=1,
            help="Compare --segment with this segment, by its number in the list of "
            "--with-file's segments (or of the same log's), as listed without --since and "
            "--until.",
        ),
    ] = None,
    with_file: Annotated[
        str | None,
        typer.Option(
            "--with-file",
            help="The combat log's file name under Logs/ that --with is in. Default: the "
            "same log as --segment.",
        ),
    ] = None,
    since: Annotated[
        int | None,
        typer.Option(
            "--since",
            min=0,
            help="Only your activity from this time on, in seconds since 1970 (as live "
            "recap --json gives a match's start). Between --since and --until it is one "
            "segment, however long the pauses.",
        ),
    ] = None,
    until: Annotated[
        int | None,
        typer.Option(
            "--until",
            min=0,
            help="Only your activity up to this time, in seconds since 1970 (as live "
            "recap --json gives a match's end).",
        ),
    ] = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """Your casts per spell, how busy your global cooldown kept you, how often
    you used each cooldown and how long each buff was on you, for one
    stretch of play in a combat log, such as a session at a training dummy,
    and where you sat idle for a global cooldown or more.

    Without --segment, lists the log's segments: runs of your casts and of
    your and your pets' damage. With --with, compares two segments, of one
    log or of two, side by side and marks the differences. Reads the log
    only; nothing is written.

    \f
    JSON: PracticeReport."""
    _, chosen, lay = _open(root, flavor)
    if with_segment is not None and segment is None:
        raise CliError("--with compares with --segment: give --segment too", EXIT_USAGE)
    if with_file is not None and with_segment is None:
        raise CliError("--with-file names the log of --with: give --with too", EXIT_USAGE)
    if since is not None and until is not None and until < since:
        raise CliError("--until is before --since", EXIT_USAGE)
    logs_dir = _logs_dir(lay)
    logs = combatlog.find_logs(logs_dir) if logs_dir is not None else []
    names = [p.name for p in logs]
    for given in (file, with_file):
        if given is not None and given not in names:
            listed = ", ".join(names) or "none"
            raise CliError(f"no combat log {given!r} under Logs/ (logs: {listed})", EXIT_USAGE)
    windowed = since is not None or until is not None
    version = chosen.version
    timings = _practice_timings(version)
    fetch = (
        None
        if timings is not None or version is None
        else ["db2", "fetch", practice.TIMING_TABLE, "--build", version]
    )
    path = next(p for p in logs if p.name == file) if file else (logs[-1] if logs else None)
    have: Literal["table", "missing"] = "table" if timings is not None else "missing"
    if path is None:
        empty = PracticeReport(
            file=None,
            logs=names,
            gap=gap,
            segments=[],
            timings=have,
            timing_build=version,
            fetch=fetch,
            notes=[_NO_LOG],
            since=since,
            until=until,
        )
        if json_out:
            _emit(empty)
            return
        _say(_NO_LOG)
        return
    scan = practice.find_segments(
        combatlog.read_log(path, events=practice.PRACTICE_EVENTS),
        gap=gap,
        since=since,
        until=until,
    )
    summary: practice.PracticeSummary | None = None
    other: practice.PracticeSummary | None = None
    other_path: Path | None = None
    comparison: practice.PracticeComparison | None = None
    if segment is not None:
        if segment > len(scan.segments):
            raise CliError(
                f"no segment {segment} in {path.name} ({_practice_counted(len(scan.segments), 'segment')})",
                EXIT_USAGE,
            )
        if with_segment is not None:
            other_path = next(p for p in logs if p.name == with_file) if with_file else path
            # `--with` is numbered as the log lists without a window.
            other_scan = (
                scan
                if other_path == path and not windowed
                else practice.find_segments(
                    combatlog.read_log(other_path, events=practice.PRACTICE_EVENTS), gap=gap
                )
            )
            if with_segment > len(other_scan.segments):
                raise CliError(
                    f"no segment {with_segment} in {other_path.name} "
                    f"({_practice_counted(len(other_scan.segments), 'segment')})",
                    EXIT_USAGE,
                )
            other = practice.summarize(
                combatlog.read_log(other_path, events=practice.PRACTICE_EVENTS),
                other_scan.segments[with_segment - 1],
                timings,
            )
        summary = practice.summarize(
            combatlog.read_log(path, events=practice.PRACTICE_EVENTS),
            scan.segments[segment - 1],
            timings,
        )
        if other is not None:
            comparison = practice.compare(other, summary)
    builds = (
        _builds_words(summary, other, version, other_path != path)
        if summary is not None and other is not None
        else None
    )
    goals, goals_unread = _practice_goals(summary)
    report = PracticeReport(
        file=_rel(lay, path),
        logs=names,
        gap=gap,
        segments=list(scan.segments),
        segments_left_out=scan.segments_left_out,
        summary=summary,
        timings=have,
        timing_build=version,
        fetch=fetch,
        notes=[
            _BATCHES,
            *_practice_notes(gap, timings is not None, windowed, comparison is not None),
        ],
        since=since,
        until=until,
        other_file=_rel(lay, other_path) if other_path is not None else None,
        other=other,
        comparison=comparison,
        builds_words=builds,
        goals=goals,
    )
    if builds is not None:
        report.notes.append(builds)
    if goals_unread is not None:
        report.notes.append(goals_unread)
    if json_out:
        _emit(report)
        return
    caveat: str | None = None
    if not scan.segments:
        between = " between those times" if windowed else ""
        _say(f"No casts or damage of yours in {report.file}{between}.")
    elif summary is None:
        _say_segments(report)
    else:
        if other is not None and comparison is not None:
            _say_compare(report, summary, other, comparison)
        else:
            _say_practice(report, summary)
        _say_goals(goals)
        if fetch is not None:
            caveat = (
                "Every cast, auto-repeat shots included, was taken as a 1.5 s global "
                "cooldown and cooldown use is not shown: "
                f"wowlab {' '.join(fetch)} downloads the game's spell timings once."
            )
        elif builds is not None and _builds_differ(summary, other, version):
            caveat = builds
    _say_notes(report.notes, notes_out, caveat=caveat)
