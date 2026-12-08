"""`wowlab log practice-save`, `log practice-goal set|remove|list` and
`log practice-trends` (M25-48): practice sessions kept, goals set on their
numbers, and the numbers followed across sessions.

They keep a small file in wowlab's own data folder (`practicestore`), never
in the game folder; the combat logs are only read, through `practice`.
Saving a segment and setting or removing a goal show their plan and ask
first (`--dry-run`, `--yes`), so the page runs them through its plan and
Confirm (ADR-0029)."""

from pathlib import Path
from typing import Annotated

import typer

from wowlab_core import combatlog, practice, practicestore
from wowlab_core.cli._cmd_log import (
    MAX_GAP_SECONDS,
    _logs_dir,
    _practice_clock,
    _practice_counted,
    _practice_timings,
    _rel,
)
from wowlab_core.cli._common import (
    EXIT_USAGE,
    CliError,
    FlavorOpt,
    JsonOpt,
    NotesOpt,
    RootOpt,
    YesOpt,
    _confirm,
    _emit,
    _handled,
    _home_words,
    _open,
    _Out,
    _say,
    _say_notes,
    _say_prose,
    log_app,
)

practice_goal_app = typer.Typer(
    help="Goals on your practice numbers, such as an uptime or how busy your global cooldown "
    "kept you; every segment is graded against them. Kept in wowlab's own data folder.",
    no_args_is_help=True,
)
log_app.add_typer(
    practice_goal_app,
    name="practice-goal",
    short_help="Set, remove or list your practice goals.",
)

PracticeDryRunOpt = Annotated[
    bool, typer.Option("--dry-run", help="Show the plan and change nothing.")
]
_PRACTICE_KEPT_NOTES = [
    "Sessions are compared by rates and shares (casts and pauses a minute, damage a second, "
    "the share of the segment busy or idle, a buff's or debuff's uptime, a cooldown's use), "
    "so sessions of different lengths compare; the longest pause is in seconds.",
    "A debuff's uptime is the share of the segment at least one unit had your debuff of that "
    "name, its ranks counted once; an uptime goal reads your debuff of that name, and only "
    "when there is none, the buff of that name on you.",
    "A debuff whose removal the log never shows (the unit out of sight, or your death) "
    "counts to the segment's end.",
    "Busy and idle compare only between sessions timed the same way: a session marked "
    "timings assumed took every cast as a 1.5 s global cooldown, without the game's spell "
    "table.",
    "Idle time counts whole global cooldowns of 1.5 s, and a stretch says what the log shows "
    "in it: casts that failed, debuffs put on you, and your death. A session in a battleground "
    "holds time that was not yours to use.",
    f"wowlab keeps at most {practicestore.MAX_SESSIONS} sessions, dropping the oldest, and "
    f"{practicestore.MAX_GOALS} goals.",
]
_STORE_UNREAD = "wowlab's file of practice sessions and goals cannot be read: {}"


def _store_read() -> practicestore.StoreFile:
    try:
        return practicestore.read()
    except practicestore.PracticeStoreError as exc:
        raise CliError(_STORE_UNREAD.format(exc)) from None


def _store_read_stamped() -> tuple[practicestore.StoreFile, practicestore.Stamp]:
    """The store and its stamp as read, for a change written back with
    `_store_write`: a run that changed the file meanwhile is refused."""
    try:
        return practicestore.read_stamped()
    except practicestore.PracticeStoreError as exc:
        raise CliError(_STORE_UNREAD.format(exc)) from None


def _store_write(file: practicestore.StoreFile, stamp: practicestore.Stamp) -> None:
    try:
        practicestore.write(file, expect=stamp)
    except practicestore.PracticeStoreError as exc:
        raise CliError(str(exc)) from None


def _store_path() -> str:
    return str(practicestore.default_path())


def _session_words(s: practicestore.SavedSession) -> str:
    who = f", {s.character}" if s.character else ""
    label = f" ({s.label})" if s.label else ""
    return (
        f"session {s.id}{label}: segment {s.segment} of {s.log}, "
        f"{_practice_clock(s.start)} to {_practice_clock(s.end)}, "
        f"{s.numbers.seconds:.0f} s{who}"
    )


# ─── log practice-save ───────────────────────────────────────────────────────


class PracticeSaveReport(_Out):
    """`wowlab log practice-save --json`: whether this was a dry run, whether
    the file changes (`changed`, always true: a save adds a session), the
    plan in words (`plan_lines`), wowlab's file (`file`), the session kept
    (`session`, its `id` the one it gets), the oldest sessions dropped to
    stay at the limit (`dropped`), and how many sessions there are after."""

    dry_run: bool
    changed: bool
    plan_lines: list[str]
    file: str
    session: practicestore.SavedSession
    dropped: list[practicestore.SavedSession]
    sessions: int


@log_app.command(
    "practice-save",
    short_help="Keep one segment's numbers, to follow them across sessions.",
)
@_handled
def log_practice_save(
    segment: Annotated[
        int,
        typer.Option(
            "--segment",
            min=1,
            help="The segment to keep, by its number in the list log practice shows.",
        ),
    ],
    file: Annotated[
        str | None,
        typer.Option("--file", help="The combat log's file name under Logs/. Default: the newest."),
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
    since: Annotated[
        int | None,
        typer.Option(
            "--since",
            min=0,
            help="Only your activity from this time on, in seconds since 1970, as log "
            "practice takes it.",
        ),
    ] = None,
    until: Annotated[
        int | None,
        typer.Option(
            "--until",
            min=0,
            help="Only your activity up to this time, in seconds since 1970, as log "
            "practice takes it.",
        ),
    ] = None,
    label: Annotated[
        str | None,
        typer.Option("--label", help="A few words to know the session by, such as a rotation."),
    ] = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    dry_run: PracticeDryRunOpt = False,
    yes: YesOpt = False,
    json_out: JsonOpt = False,
) -> None:
    """Keep the numbers of one segment of a combat log as a practice session:
    casts a minute per spell, how busy your global cooldown kept you, how
    much of it you sat idle, cooldown use, buff and debuff uptime and damage
    a second. log practice-trends then shows them across sessions, graded
    against your goals.

    The numbers are kept in a small file in wowlab's own data folder; the
    combat log is only read, and nothing in the game folder changes. Shows
    the plan and asks first.

    \f
    JSON: PracticeSaveReport."""
    if since is not None and until is not None and until < since:
        raise CliError("--until is before --since", EXIT_USAGE)
    _, chosen, lay = _open(root, flavor)
    logs_dir = _logs_dir(lay)
    logs = combatlog.find_logs(logs_dir) if logs_dir is not None else []
    names = [p.name for p in logs]
    if file is not None and file not in names:
        listed = ", ".join(names) or "none"
        raise CliError(f"no combat log {file!r} under Logs/ (logs: {listed})", EXIT_USAGE)
    path: Path | None = (
        next(p for p in logs if p.name == file) if file else (logs[-1] if logs else None)
    )
    if path is None:
        raise CliError("no combat log under Logs/ to keep a segment of", EXIT_USAGE)
    scan = practice.find_segments(
        combatlog.read_log(path, events=practice.PRACTICE_EVENTS), gap=gap, since=since, until=until
    )
    if segment > len(scan.segments):
        raise CliError(
            f"no segment {segment} in {path.name} "
            f"({_practice_counted(len(scan.segments), 'segment')})",
            EXIT_USAGE,
        )
    summary = practice.summarize(
        combatlog.read_log(path, events=practice.PRACTICE_EVENTS),
        scan.segments[segment - 1],
        _practice_timings(chosen.version),
    )
    stored, stamp = _store_read_stamped()
    try:
        after, session, dropped = practicestore.add_session(stored, summary, path.name, label=label)
    except practicestore.PracticeStoreError as exc:
        raise CliError(str(exc), EXIT_USAGE) from None
    plan = [f"Keep {_session_words(session)}"]
    plan += [f"Drop the oldest, {_session_words(d)}" for d in dropped]
    rel = _rel(lay, path)

    def report(done: bool) -> PracticeSaveReport:
        return PracticeSaveReport(
            dry_run=not done,
            changed=True,
            plan_lines=plan,
            file=_store_path(),
            session=session,
            dropped=list(dropped),
            sessions=len(after.sessions if done else stored.sessions),
        )

    if dry_run:
        if json_out:
            _emit(report(False))
            return
        for line in plan:
            _say_prose(line, keep=[rel])
        _say("Nothing was changed (a dry run).")
        return
    if not json_out:
        for line in plan:
            _say_prose(line, keep=[rel])
    _confirm("Keep this session?", yes)
    _store_write(after, stamp)
    if json_out:
        _emit(report(True))
        return
    where = _home_words(_store_path())
    _say_prose(f"Kept in {where}. wowlab log practice-trends shows your sessions.", keep=[where])


# ─── log practice-goal set|remove|list ───────────────────────────────────────

MetricArg = Annotated[
    str,
    typer.Argument(
        metavar="NUMBER",
        help="gcd-busy, idle, pauses, longest-pause, dps, casts, uptime or cooldown-use.",
    ),
]
GoalSpellOpt = Annotated[
    str | None,
    typer.Option(
        "--spell",
        help="The spell, buff or debuff, by name as the combat log writes it: needed for "
        "uptime and cooldown-use, and for casts of one spell.",
    ),
]


class PracticeGoalChangeReport(_Out):
    """`wowlab log practice-goal set|remove --json`: whether this was a dry
    run, whether the file changes, the plan in words, wowlab's file, the
    goal set (`goal`, `set` only), the goal it replaces or removes
    (`dropped`), and every goal after the change."""

    dry_run: bool
    changed: bool
    plan_lines: list[str]
    file: str
    goal: practicestore.Goal | None
    dropped: practicestore.Goal | None
    goals: list[practicestore.Goal]


class PracticeGoalListReport(_Out):
    """`wowlab log practice-goal list --json`: wowlab's file, every goal
    with its words (`words`, in the same order), and the numbers a goal may
    be set on (`metrics`)."""

    file: str
    goals: list[practicestore.Goal]
    words: list[str]
    metrics: list[practicestore.MetricInfo]


def _metric(name: str) -> practicestore.Metric:
    try:
        return practicestore.metric_info(name).metric
    except practicestore.PracticeStoreError as exc:
        raise CliError(str(exc), EXIT_USAGE) from None


def _goal_change(
    stored: practicestore.StoreFile,
    stamp: practicestore.Stamp,
    after: practicestore.StoreFile,
    plan: list[str],
    changed: bool,
    goal: practicestore.Goal | None,
    dropped: practicestore.Goal | None,
    question: str,
    dry_run: bool,
    yes: bool,
    json_out: bool,
) -> None:
    def report(done: bool) -> PracticeGoalChangeReport:
        return PracticeGoalChangeReport(
            dry_run=not done,
            changed=changed,
            plan_lines=plan,
            file=_store_path(),
            goal=goal,
            dropped=dropped,
            goals=list((after if done else stored).goals),
        )

    if dry_run or not changed:
        if json_out:
            _emit(report(False))
            return
        for line in plan:
            _say_prose(line)
        if dry_run and changed:
            _say("Nothing was changed (a dry run).")
        return
    if not json_out:
        for line in plan:
            _say_prose(line)
    _confirm(question, yes)
    _store_write(after, stamp)
    if json_out:
        _emit(report(True))
        return
    where = _home_words(_store_path())
    _say_prose(f"Kept in {where}.", keep=[where])


@practice_goal_app.command("set", short_help="Set a goal on one of your practice numbers.")
@_handled
def practice_goal_set(
    metric: MetricArg,
    target: Annotated[
        str,
        typer.Argument(
            metavar="TARGET",
            help="A percent for gcd-busy, idle, uptime and cooldown-use (95 or 95%), seconds "
            "for longest-pause, a number a minute for pauses and casts, a second for dps.",
        ),
    ],
    spell: GoalSpellOpt = None,
    dry_run: PracticeDryRunOpt = False,
    yes: YesOpt = False,
    json_out: JsonOpt = False,
) -> None:
    """Set a goal on one number of your practice: gcd-busy (the share of the
    segment busy casting or on the global cooldown, at least), idle (the
    share idle for a global cooldown or more, at most), pauses (over 3 s a
    minute, at most), longest-pause (at most), dps (at least), casts (a
    minute, at least; of one spell with --spell), uptime (of a debuff of
    yours on others or a buff on you, with --spell, at least) or
    cooldown-use (the share of its possible uses, with --spell, at least).
    A new goal on the same number and spell replaces the old one.

    log practice --segment and log practice-trends grade each segment
    against your goals. Kept in wowlab's own data folder; nothing in the
    game folder changes. Shows the plan and asks first.

    \f
    JSON: PracticeGoalChangeReport."""
    name = _metric(metric)
    try:
        value = practicestore.parse_target(name, target)
    except practicestore.PracticeStoreError as exc:
        raise CliError(str(exc), EXIT_USAGE) from None
    stored, stamp = _store_read_stamped()
    try:
        after, goal, old = practicestore.set_goal(stored, name, value, spell)
    except practicestore.PracticeStoreError as exc:
        raise CliError(str(exc), EXIT_USAGE) from None
    words = practicestore.goal_words(goal)
    # The same number and spell (in any case) with the same target.
    same = old is not None and old.target == goal.target
    if old is not None and same:
        plan = [f"The goal is already {practicestore.goal_words(old)}; nothing would change."]
        after = stored
    elif old is not None:
        plan = [f"Goal: {practicestore.goal_words(old)} -> {words}"]
    else:
        plan = [f"New goal: {words}"]
    _goal_change(
        stored,
        stamp,
        after,
        plan,
        not same,
        goal,
        None if same else old,
        "Set this goal?",
        dry_run,
        yes,
        json_out,
    )


@practice_goal_app.command("remove", short_help="Remove one of your practice goals.")
@_handled
def practice_goal_remove(
    metric: MetricArg,
    spell: GoalSpellOpt = None,
    dry_run: PracticeDryRunOpt = False,
    yes: YesOpt = False,
    json_out: JsonOpt = False,
) -> None:
    """Remove the goal on one number (and spell, with --spell). Kept in
    wowlab's own data folder; nothing in the game folder changes. Shows the
    plan and asks first.

    \f
    JSON: PracticeGoalChangeReport."""
    name = _metric(metric)
    stored, stamp = _store_read_stamped()
    after, old = practicestore.remove_goal(stored, name, spell)
    if old is None:
        what = name if not spell else f"{name} of {spell.strip()}"
        plan = [f"There is no goal on {what}; nothing would change."]
    else:
        plan = [f"Remove the goal {practicestore.goal_words(old)}"]
    _goal_change(
        stored,
        stamp,
        after,
        plan,
        old is not None,
        None,
        old,
        "Remove this goal?",
        dry_run,
        yes,
        json_out,
    )


@practice_goal_app.command("list", short_help="Your practice goals.")
@_handled
def practice_goal_list(json_out: JsonOpt = False) -> None:
    """Your practice goals, from wowlab's own data folder. Reads only.

    \f
    JSON: PracticeGoalListReport."""
    stored = _store_read()
    words = [practicestore.goal_words(g) for g in stored.goals]
    if json_out:
        _emit(
            PracticeGoalListReport(
                file=_store_path(),
                goals=list(stored.goals),
                words=words,
                metrics=list(practicestore.METRICS),
            )
        )
        return
    if not words:
        _say("No practice goals. Set one with wowlab log practice-goal set.")
        return
    _say("Your practice goals:")
    for w in words:
        _say(f"  {w}")


# ─── log practice-trends ─────────────────────────────────────────────────────


class PracticeTrendRow(_Out):
    """One kept session, graded against every goal (in the goals' order)."""

    session: practicestore.SavedSession
    grades: list[practicestore.GoalGrade]
    met: int


class PracticeTrendsReport(_Out):
    """`wowlab log practice-trends --json`: wowlab's file, the character
    asked for (`character`, null for all), every character with a kept
    session (`characters`, as the log writes the name), the sessions kept,
    oldest first by when the segment began, each graded against the goals
    (`rows`), the goals and
    their words, the numbers a goal may be set on (`metrics`), and the
    standing notes."""

    file: str
    character: str | None
    characters: list[str]
    rows: list[PracticeTrendRow]
    goals: list[practicestore.Goal]
    goal_words: list[str]  # each goal in words, in the same order
    metrics: list[practicestore.MetricInfo]
    notes: list[str]


def _who_matches(name: str | None, asked: str) -> bool:
    if name is None:
        return False
    key = asked.casefold()
    return name.casefold() == key or name.split("-", 1)[0].casefold() == key


def _session_when(timestamp: str) -> str:
    """A log timestamp's date and time of day to the second, as written."""
    day = timestamp.split(" ", 1)[0] if " " in timestamp.strip() else ""
    return f"{day} {_practice_clock(timestamp)}".strip()


def _session_order(s: practicestore.SavedSession) -> tuple[float, int]:
    """A session's place: when its segment began, as the log wrote it (a
    start that does not read goes last), then the order it was kept."""
    at = practice.moment(s.start)
    return (at if at is not None else float("inf"), s.id)


def _trend_line(row: PracticeTrendRow) -> str:
    n = row.session.numbers
    idle = f", idle {n.idle_share * 100:.0f}%" if n.idle_share is not None else ""
    goals = f"; goals met {row.met} of {len(row.grades)}" if row.grades else ""
    who = f", {row.session.character}" if row.session.character else ""
    assumed = " (timings assumed)" if n.assumed else ""
    return (
        f"  {row.session.id}. {_session_when(row.session.start)}{who}, "
        f"{n.seconds:.0f} s{', ' + row.session.label if row.session.label else ''}{assumed}: "
        f"busy {n.gcd_busy * 100:.0f}%{idle}, {n.casts_per_minute:.1f} casts a minute, "
        f"{n.dps:,.1f} damage a second{goals}"
    )


@log_app.command(
    "practice-trends",
    short_help="Your kept practice sessions, graded against your goals.",
)
@_handled
def log_practice_trends(
    character: Annotated[
        str | None,
        typer.Option(
            "--character",
            help="Only this character's sessions, by name as the combat log writes it "
            "(the name alone, or with its realm).",
        ),
    ] = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """The practice sessions you kept with log practice-save, oldest first:
    how busy your global cooldown kept you, how much you sat idle, casts a
    minute and damage a second, each graded against your goals. Reads
    wowlab's own data folder only.

    \f
    JSON: PracticeTrendsReport."""
    stored = _store_read()
    characters = list(dict.fromkeys(s.character for s in stored.sessions if s.character))
    sessions = [
        s
        for s in stored.sessions
        if character is None or _who_matches(s.character, character.strip())
    ]
    # Oldest first by when the segment began in its log, not when it was kept.
    sessions.sort(key=_session_order)
    rows = []
    for s in sessions:
        grades = practicestore.grade(stored.goals, s.numbers)
        rows.append(PracticeTrendRow(session=s, grades=grades, met=sum(1 for g in grades if g.met)))
    report = PracticeTrendsReport(
        file=_store_path(),
        character=character,
        characters=characters,
        rows=rows,
        goals=list(stored.goals),
        goal_words=[practicestore.goal_words(g) for g in stored.goals],
        metrics=list(practicestore.METRICS),
        notes=list(_PRACTICE_KEPT_NOTES),
    )
    if json_out:
        _emit(report)
        return
    if not rows:
        whose = f" for {character}" if character is not None else ""
        _say(f"No practice sessions kept{whose}. Keep one with wowlab log practice-save.")
    else:
        _say(f"{_practice_counted(len(rows), 'practice session')}, oldest first:")
        if character is None and len(characters) > 1:
            _say("  all characters; --character to pick one")
        for row in rows:
            _say(_trend_line(row))
    if stored.goals:
        _say("Goals:")
        for g in stored.goals:
            _say(f"  {practicestore.goal_words(g)}")
    _say_notes(report.notes, notes_out)
