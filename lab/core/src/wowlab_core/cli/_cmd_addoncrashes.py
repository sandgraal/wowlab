"""`wowlab addons crashes` (M25-42): the crash reports in a flavor's Errors/."""

from typing import Annotated

import typer

from wowlab_core import crashreport
from wowlab_core.cli._common import (
    FlavorOpt,
    JsonOpt,
    NotesOpt,
    RootOpt,
    _emit,
    _handled,
    _open,
    _Out,
    _plural,
    _say,
    _say_notes,
    addons_app,
)

# ─── addons crashes ──────────────────────────────────────────────────────────


class AddonsCrashesReport(_Out):
    """`wowlab addons crashes --json`."""

    flavor_folder: str
    crashes: crashreport.CrashReports
    notes: list[str]


_CRASHES_WHAT = (
    "The game writes a report into Errors/ in its game version's folder when it stops "
    "abnormally; a crash may not always leave one. The reports seen so far are of the game "
    "stopped while it marked itself as hung (an exception of SIGTERM [HANG]). Each line here "
    "is one report: the time in its file name, which is your computer's local time, what "
    "stopped the game, and the game's process number."
)
_CRASHES_ADDONS = (
    "The reports wowlab has seen so far name no addon, so a crash is not tied to an addon "
    "here. A report of another kind may hold more than these lines; wowlab keeps every line "
    "of it and shows the ones it knows."
)
_CRASHES_SHARE = (
    "A report names the folder the game runs from, which can hold your computer's login "
    "name; take care where you share one. wowlab only reads these files."
)
_CRASHES_NOTES = [_CRASHES_WHAT, _CRASHES_ADDONS, _CRASHES_SHARE]

_CRASH_STATE_WORDS = {
    "too_large": "too large to read",
    "not_read": "not read",
    "not_text": "not text wowlab can read",
    "link": "a link, which wowlab does not follow",
    "not_a_file": "not a file",
    "unreadable": "could not be read",
}


def _crash_when(report: crashreport.CrashReport) -> str:
    return report.time.replace("T", " ") if report.time else "no date in its name"


def _crash_line(report: crashreport.CrashReport) -> str:
    bits = [_crash_when(report)]
    text = report.text
    if text is None:
        bits.append(_CRASH_STATE_WORDS.get(report.state, report.state))
        if report.detail:
            bits.append(f"({report.detail})")
    else:
        bits.append(text.exception or "no Exception line")
        pid = text.process_id if text.process_id is not None else report.name_process_id
        bits.append(f"process {pid}")
        if text.unclassified:
            bits.append(f"{_plural(text.unclassified, 'line')} wowlab does not recognise")
        if text.tail_lines:
            bits.append(f"{_plural(text.tail_lines, 'more line')} past wowlab's limit, not read")
    bits.append(report.file)
    return "  ".join(bits)


@addons_app.command("crashes", short_help="The game's crash reports in Errors/.")
@_handled
def addons_crashes(
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
    lines_out: Annotated[
        bool,
        typer.Option("--lines", help="Also print every line of each report as written."),
    ] = False,
) -> None:
    """The crash reports the game left in Errors/ of this game version's
    folder, newest first: when each was written, what stopped the game, and
    its process number. With --lines, every line of each report too. Reads
    only.

    \f
    JSON: AddonsCrashesReport."""
    _, chosen, lay = _open(root, flavor)
    crashes = crashreport.read_folder(lay.flavor_path, lines=lines_out)
    if json_out:
        _emit(
            AddonsCrashesReport(
                flavor_folder=chosen.folder, crashes=crashes, notes=list(_CRASHES_NOTES)
            )
        )
        return
    caveat: str | None = None
    if crashes.folder_state == "missing":
        _say("No Errors folder. A crash may not always leave a report here.")
    elif crashes.folder_state != "read":
        caveat = f"wowlab could not read the Errors folder: {crashes.folder_detail}."
    elif not crashes.reports:
        _say("No reports in Errors/. A crash may not always leave one here.")
    else:
        _say(f"{_plural(len(crashes.reports) + crashes.left_out, 'crash report')} in Errors/:")
        for report in crashes.reports:
            _say("  " + _crash_line(report))
            if report.body is not None:
                for line in report.body.lines:
                    _say("    " + line.text)
                for rest in report.body.tail.splitlines():
                    _say("    " + rest)
        if crashes.body_left_out:
            _say(
                f"  Lines left out for {_plural(crashes.body_left_out, 'report')}: wowlab's "
                "limit on lines it prints from this folder was reached"
            )
        if crashes.not_read:
            _say(
                f"  {_plural(crashes.not_read, 'report')} not read: wowlab's limit on what it "
                "reads from this folder was reached"
            )
        if crashes.left_out:
            _say(f"  and {_plural(crashes.left_out, 'older report')} not read")
    _say_notes(_CRASHES_NOTES, notes_out, caveat)
