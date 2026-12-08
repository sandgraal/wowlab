"""`wowlab addons list` and `addons check` (M16-111), `addons disable` and
`addons enable` (M25-41), `addons scan` (M25-22)."""

import hashlib
import re
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Annotated, Literal

import typer

from wowlab_core import (
    addoncheck,
    addonhealth,
    addonsource,
    apidocs,
    casc,
    install,
    layout,
    snapshot,
    wtfconfig,
    wtfedit,
)
from wowlab_core.cli._cmd_cvar import (
    EditExpectOpt,
    _check_edit_pins,
    _edit_expect,
    _print_changes,
    _write_edit,
)
from wowlab_core.cli._common import (
    EXIT_ERROR,
    EXIT_REFUSED,
    EXIT_USAGE,
    AccountOpt,
    CliError,
    FlavorOpt,
    JsonOpt,
    NotesOpt,
    RootOpt,
    YesOpt,
    _bytes,
    _confirm,
    _emit,
    _handled,
    _home_words,
    _listed,
    _open,
    _Out,
    _player_copy,
    _plural,
    _say,
    _say_err,
    _say_notes,
    _select_account,
    _select_character,
    _wtf_file,
    addons_app,
)

# ─── addons ──────────────────────────────────────────────────────────────────


# A TOC larger than wowlab reads whole is read in part, its header only, and
# what it declares after its file list is not seen: every absence in it is
# said as limited to the part read.
_PARTIAL = (
    "too large to read whole; only the lines before its file list were read, "
    "and anything it declares after them was not seen"
)
_BEFORE_FILES = " before its file list"

_UI_ESCAPE = re.compile(r"\|c[0-9A-Fa-f]{8}|\|r")


def _ui_text(text: str) -> str:
    """A TOC title without the client's colour escapes (`|cAARRGGBB`, `|r`)."""
    return _UI_ESCAPE.sub("", text)


class AddonsReport(_Out):
    """`wowlab addons list --json`."""

    flavor_folder: str
    addons: list[layout.Addon]
    # Where each folder came from, as the addon managers wowlab reads
    # recorded it (M22-16, M22-25): WowUp's and the CurseForge app's records
    # of this game folder, in that order.
    sources: addonsource.AddonSources
    # What each folder holds on disk, one per addon in the same order
    # (M25-21): its files, their bytes and the newest file time.
    sizes: list[layout.AddonSize]


_SOURCES_FOLDERS = (
    "WowUp and the CurseForge app each keep one list for every game folder they manage and "
    "record which game folder each addon went into; only this game folder's records are "
    "matched to its addons. A folder here that shares a name with an addon an app installed "
    "into another game folder is not counted as that app's."
)
_SOURCES_STALE = (
    "A record no longer matches this folder when a folder it lists is not here, or when "
    "the addon's TOC files give a version and none of them agrees with the version the app "
    "installed: the folder changed after the app installed it, by another of the app's "
    "records that carries the same folder, by hand, or by another app. CurseForge records "
    "only the name of the file it installed, such as Auctionator-352.zip; a name with no "
    "version in it is not compared."
)
_SOURCES_UPDATE = (
    "An update is the one the app knew of when it last checked; wowlab fetches nothing, "
    "so a newer one may exist. CurseForge's latest file is called an update only when it "
    "is dated later than the one installed (not yet confirmed)."
)
_SOURCES_OTHERS = (
    "Only the lists of WowUp and the CurseForge app are read. An addon installed by hand, "
    "or by another app, shows as in neither list."
)
_SOURCES_NOTES = [_SOURCES_FOLDERS, _SOURCES_STALE, _SOURCES_UPDATE, _SOURCES_OTHERS]


def _size_words(size: layout.AddonSize) -> str:
    """What one folder holds on disk, as `sizes` in --json says it (M25-21)."""
    if size.files is None or size.bytes is None:
        return "size not read: wowlab stopped at its limit of entries before this folder"
    words = f"{_plural(size.files, 'file')}, {_bytes(size.bytes)}"
    if size.changed_ns is not None:
        words += f"; newest file time on disk {_source_date(size.changed_ns)}"
    if not size.complete:
        words += "; wowlab could not look at all of it (a link, an unreadable entry or its limit)"
    return words


def _source_date(mtime_ns: int) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(mtime_ns // 1_000_000_000))


def _toc_words(versions: Sequence[addonsource.TocVersion]) -> str:
    """The present folders' `## Version:` lines, each with the folders that
    carry it: "the TOC here says 868", or "the TOCs here say 12.1.25
    (DBM-Core and 6 more), a8e9f0e (DBM-VPVEM)"."""
    if len(versions) == 1 and len(versions[0].folders) == 1:
        return f"the TOC here says {versions[0].version}"
    parts = []
    for v in versions:
        more = len(v.folders) - 1
        parts.append(f"{v.version} ({v.folders[0]}{f' and {more} more' if more else ''})")
    return "the TOCs here say " + ", ".join(parts)


_Matches = Mapping[tuple[addonsource.Manager, str], addonsource.RecordMatch]


def _shown_version(match: addonsource.RecordMatch, version: str) -> str:
    """A version as said: CurseForge's is the name of a file."""
    if not match.version_is_file_name:
        return version
    if match.version_in_name is False and version == match.installed_version:
        return f"file {version} names no version; not compared"
    return f"file {version}"


def _record_name(match: addonsource.RecordMatch) -> str:
    return match.name or match.record_id


def _source_record_words(match: addonsource.RecordMatch, matches: _Matches) -> str:
    """What one record says about its addon, for the line of each folder it
    claims."""
    app = match.manager
    recorded = match.installed_version
    latest = match.latest_version
    if match.stale:
        # One sentence that names the app and the record; the site in brackets.
        if not match.provider_known:
            whose = f"{app}'s {_record_name(match)} record (it does not know where it came from)"
        elif match.provider and match.provider.casefold() != app.casefold():
            whose = f"{app}'s {_record_name(match)} record (from {match.provider})"
        else:
            whose = f"{app}'s {_record_name(match)} record"
        words = f"{whose} no longer matches this folder"
        if recorded:
            words += f": it installed {_shown_version(match, recorded)}"
            if match.version_check == "differs":
                words += f", {_toc_words(match.toc_versions)}"
        if match.folders_missing:
            words += f"; not here: {', '.join(match.folders_missing)}"
        for other_id in match.also_installed_by:
            other = matches.get((app, other_id))
            if other is None:
                continue
            installed = other.installed_version
            shown = f" ({_shown_version(other, installed)})" if installed else ""
            words += f"; {app}'s {_record_name(other)} record{shown} also installs this folder"
        return words
    if not match.provider_known:
        source = f"in {app}'s list, which does not know where it came from"
    elif match.provider and match.provider.casefold() == app.casefold():
        source = f"through the {app} app"
    elif match.provider:
        source = f"from {match.provider} through {app}"
    else:
        source = f"through {app}"
    words = f"{source}, {_shown_version(match, recorded)}" if recorded else source
    if match.ignored:
        words += f", {app} marks it ignored"
    if match.update_available and latest:
        words += f", update {_shown_version(match, latest)} available"
    elif match.other_file_listed and latest:
        words += f", {app} lists another file, {latest}"
    return words


def _lists(managers: Sequence[str]) -> str:
    """ "WowUp's list", or "WowUp's or CurseForge's list"."""
    return " or ".join(f"{m}'s" for m in managers) + " list"


def _scope_lines(sources: addonsource.AddonSources) -> list[str]:
    """What is said first: which game folders each app's list is for."""
    lines = []
    for file, scope in zip(sources.files, sources.scopes, strict=True):
        if file.state != "read":
            continue
        app = file.manager
        others = "; ".join(
            f"{_home_words(o.folder)} ({_plural(o.records, 'addon')})" for o in scope.others
        )
        hinted = sum(1 for f in sources.folders if any(c.manager == app for c in f.same_name_as))
        shares = (
            f", and {_plural(hinted, 'folder')} here "
            f"{'shares' if hinted == 1 else 'share'} a name with one of them"
            if hinted
            else ""
        )
        if scope.manages is False and not scope.by_name:
            line = f"{app} does not manage this game folder"
            line += f"; its list is for {others}" if others else "; its list holds no addon"
            lines.append(line + shares + ".")
            continue
        if scope.by_name:
            if file.settings_state == "missing":
                why = "its settings file is not there"
            elif file.settings_state == "unreadable":
                why = f"its settings file could not be read: {file.settings_error}"
            else:
                # CurseForge's game folders are in its list itself.
                where = (
                    "its list does not describe"
                    if file.settings_path == file.path
                    else "its settings do not list"
                )
                why = (
                    f"{_plural(scope.by_name, 'record')} "
                    f"{'names' if scope.by_name == 1 else 'name'} a game folder {where}"
                )
            lines.append(
                f"wowlab cannot tell which game folder {app}'s list is for ({why}), so its "
                "records are matched to these addons by folder name."
            )
        if others:
            lines.append(f"{app}'s list also holds addons for {others}{shares}.")
    return lines


@addons_app.command("list", short_help="Every folder under Interface/AddOns/ with its TOC files.")
@_handled
def addons_list(
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """Every folder under Interface/AddOns/ with its TOC files, how many
    files and bytes it holds and its newest file time on disk, and where it
    came from when the WowUp app or the CurseForge app installed it into this
    game folder: the site, the version, an update the app knew of, and
    whether its record still matches the folder. A folder in neither list is marked,
    and so is one both apps list. Reads only; the apps' own files are read,
    never changed, and nothing is fetched.

    \f
    JSON: AddonsReport."""
    _, chosen, lay = _open(root, flavor)
    addons = list(lay.addons())
    files = addonsource.read_managers()
    sources = addonsource.match_sources(addons, files, lay.flavor_path)
    report = AddonsReport(
        flavor_folder=chosen.folder,
        addons=addons,
        sources=sources,
        sizes=list(lay.addon_sizes(a.name for a in addons)),
    )
    if json_out:
        _emit(report)
        return
    for line in _scope_lines(sources):
        _say(line)
    if not addons:
        _say("No addon folders.")
    matches = {(m.manager, m.record_id): m for m in sources.records}
    for a, where, size in zip(addons, sources.folders, report.sizes, strict=True):
        toc = next((t for t in a.tocs if t.file == a.selected_toc), None)
        doc = toc.document if toc else None
        title = _ui_text(doc.get("Title") or "") if doc else None
        declared = doc.interface if doc else None
        bits = [a.name]
        if title:
            bits.append(f'"{title}"')
        if a.selection == "depends_on_game_type":
            bits.append(f"{len(a.tocs)} TOC files; which one loads depends on the game type")
        elif a.selection == "no_toc":
            bits.append("no TOC file named after the folder; the client does not load it")
        if declared is not None:
            bits.append(f"TOC declares Interface {declared.text}")
        bits.extend(
            f"{t.file} is {_PARTIAL}"
            for t in a.tocs
            if t.document is not None and t.document.partial
        )
        if a.blizzard:
            bits.append("named like a Blizzard addon")
        for claim in where.claims:
            bits.append(_source_record_words(matches[(claim.manager, claim.record_id)], matches))
        if len(where.managers) > 1:
            bits.append(f"both {' and '.join(where.managers)} list it")
        if where.unclaimed:
            bits.append(f"not in {_lists(sources.judged_by)}")
        _say("  ".join(bits))
        _say(f"    {_size_words(size)}")
    for app in addonsource.MANAGERS:
        elsewhere = [
            m for m in sources.records if m.manager == app and "no_folder_here" in m.stale_why
        ]
        if elsewhere:
            names = ", ".join(m.name or m.record_id for m in elsewhere)
            their = "its" if len(elsewhere) == 1 else "their"
            _say(f"{app} also lists {names}, with none of {their} folders here.")
    unread: list[str] = []
    read = False
    keep: list[str] = []
    for file in sources.files:
        where_file = _home_words(file.path)
        if file.state == "read" and file.written_ns is not None:
            read = True
            _say(
                f"{file.manager}'s list: {where_file}, last written "
                f"{_source_date(file.written_ns)}, {_plural(len(file.records), 'addon')}."
            )
        elif file.state == "unreadable":
            unread.append(f"{file.manager}'s list at {where_file}: {file.error}")
            keep += [where_file, file.error or ""]
    caveat = f"wowlab could not read {'; nor '.join(unread)}." if unread else None
    if read or caveat is not None:
        _say_notes(_SOURCES_NOTES, notes_out, caveat, keep=keep)


class AddonsCheckReport(_Out):
    """`wowlab addons check --json`."""

    flavor_folder: str
    check: addoncheck.AddonsCheck
    notes: list[str]  # the caveat, if any, then the standing notes


_CHECK_OUT_OF_DATE = (
    "An interface that differs from the client's makes the client list the addon as out of "
    "date; it does not change what the addon can call. This client's interface is worked out "
    "from its version: major x 10000 + minor x 100 + patch."
)
_CHECK_DEFAULT = (
    "An addon that a character's AddOns.txt does not list is at the client's default for that "
    "character, so a missing name does not mean disabled. When a character has two folders "
    "that each hold an AddOns.txt, which one the client reads is not known [verify]."
)
_CHECK_BLIZZARD = (
    "A Blizzard_ dependency is taken to be one of the client's own addons, which load from "
    "game data, not from Interface/AddOns/ [verify]. wowlab cannot see which ones this client "
    "ships, so it never counts one as missing."
)
_CHECK_DEPS = (
    "Only RequiredDeps and Dependencies are checked; OptionalDeps and other Dep-prefixed "
    "directives (which the client may also treat as required [verify]) are not."
)


def _check_caveat(check: addoncheck.AddonsCheck) -> str | None:
    """The one caveat that applies to this result, if any."""
    if check.client_interface is None:
        return (
            "wowlab cannot tell this client's interface: the flavor's version is not known, "
            "so no addon's interface is judged."
        )
    unread = [t for t in check.addons_txt if t.error is not None]
    if unread:
        return (
            f"{_plural(len(unread), 'AddOns.txt file')} could not be read, so the characters "
            "shown may be incomplete: " + "; ".join(f"{t.path}: {t.error}" for t in unread)
        )
    return None


_TocRole = Literal["only", "several", "another game type"]


def _check_interface(toc: addoncheck.TocCheck, interface: int | None, role: _TocRole) -> str:
    """`role`: the addon's one TOC; one of several; or one of several when
    another one matches this client, so this one is for another game type."""
    if toc.interface_status == "unread":
        return f"not read: {toc.error}"
    if toc.interface_status == "none":
        return "no ## Interface: line" + (_BEFORE_FILES if toc.partial else "")
    if toc.interface_status == "matches":
        return f"{toc.interface}: matches this client"
    if toc.interface_status == "differs":
        if role == "another game type":
            # wowlab's own words, rendered for a player; the interface is the TOC's.
            return f"{toc.interface}: " + _player_copy("taken to be for another game type [verify]")
        if role == "several":
            return f"{toc.interface}: not this client's {interface}"
        return f"{toc.interface}: this client is {interface}, so it is out of date"
    return f"{toc.interface}: this client's is not known"


def _check_toc_lines(
    toc: addoncheck.TocCheck, interface: int | None, indent: str, role: _TocRole
) -> list[str]:
    lines = [f"{indent}interface   {_check_interface(toc, interface, role)}"]
    if toc.interface_status == "unread":
        return lines
    if toc.partial:
        lines.append(f"{indent}read        {_PARTIAL}")
    if toc.dependencies:
        words = {
            "installed": "installed",
            "installed_no_toc": "installed, but has no TOC the client loads",
            "missing": "not installed",
            "blizzard": "the client's own",
        }
        deps = ", ".join(f"{d.name} ({words[d.status]})" for d in toc.dependencies)
        lines.append(f"{indent}needs       {deps}")
    else:
        lines.append(
            f"{indent}needs       "
            + ("none declared" + _BEFORE_FILES if toc.partial else "nothing")
        )
    lines.append(
        f"{indent}loads       "
        + (
            "on demand: only when another addon or the client asks for it"
            if toc.load_on_demand
            else "at login, when enabled"
            + (f" (no LoadOnDemand{_BEFORE_FILES})" if toc.partial else "")
        )
    )
    unversioned = "not given" + (_BEFORE_FILES if toc.partial else "")
    lines.append(f"{indent}version     {_ui_text(toc.version) if toc.version else unversioned}")
    return lines


def _check_characters(addon: addoncheck.AddonCheck, files: int) -> str:
    if files == 0:
        return "no character folder holds an AddOns.txt"
    if not addon.characters:
        if files == 1:
            return "not listed in the one AddOns.txt found"
        return f"not listed in any of the {files} AddOns.txt files found"
    groups: dict[str, list[str]] = {}
    for c in addon.characters:
        groups.setdefault(c.state, []).append(f"{c.realm_folder}/{c.character_folder}")
    return "; ".join(f"{state} for {', '.join(names)}" for state, names in groups.items())


@addons_app.command(
    "check", short_help="Each addon against this client: interface, dependencies, characters."
)
@_handled
def addons_check(
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """Check each folder under Interface/AddOns/: its TOC's interface against
    this client's, a required dependency that is not installed, whether it
    loads on demand, its version, and which characters' AddOns.txt list it.
    Reads only; nothing is fetched.

    \f
    JSON: AddonsCheckReport."""
    _, chosen, lay = _open(root, flavor)
    check = addoncheck.check_addons(lay, chosen.version)
    caveat = _check_caveat(check)
    standing = [_CHECK_OUT_OF_DATE, _CHECK_DEFAULT, _CHECK_BLIZZARD, _CHECK_DEPS]
    report = AddonsCheckReport(
        flavor_folder=chosen.folder,
        check=check,
        notes=[caveat, *standing] if caveat is not None else standing,
    )
    if json_out:
        _emit(report)
        return
    addons = check.addons
    if not addons:
        _say("No addon folders.")
    else:
        missing = sum(1 for a in addons if a.missing_dependencies)
        differs = sum(1 for a in addons if a.out_of_date)
        none_for_client = sum(1 for a in addons if a.no_toc_for_client)
        unloaded = sum(1 for a in addons if a.selection == "no_toc")
        unloadable = sum(1 for a in addons if a.unloadable_dependencies)
        bits = [f"{missing} missing a required addon", f"{differs} out of date"]
        if unloadable:
            bits.append(f"{unloadable} needing an addon that has no TOC the client loads")
        if none_for_client:
            bits.append(f"{none_for_client} with several TOCs, none for this client's interface")
        if unloaded:
            bits.append(f"{unloaded} with no TOC the client loads")
        interface = (
            f"this client's interface is {check.client_interface}"
            if check.client_interface is not None
            else "this client's interface is not known"
        )
        _say(f"{_plural(len(addons), 'addon')}: {', '.join(bits)}; {interface}.")
    files = len(check.addons_txt)
    for a in addons:
        _say()
        head = [a.name]
        titled = next((t.title for t in a.tocs if t.title), None)
        if titled:
            head.append(f'"{_ui_text(titled)}"')
        if a.blizzard:
            head.append("named like a Blizzard addon")
        _say("  ".join(head))
        if a.selection == "no_toc":
            _say("  no TOC file named after the folder; the client does not load it")
        elif len(a.tocs) == 1:
            for line in _check_toc_lines(a.tocs[0], check.client_interface, "  ", "only"):
                _say(line)
        else:
            _say(f"  {len(a.tocs)} TOC files; which one loads depends on the game type")
            one_match = sum(1 for t in a.tocs if t.interface_status == "matches") == 1
            for toc in a.tocs:
                role: _TocRole = "another game type" if one_match else "several"
                _say(f"  {toc.file}")
                for line in _check_toc_lines(toc, check.client_interface, "    ", role):
                    _say(line)
        _say(f"  characters  {_check_characters(a, files)}")
    if addons:
        _say()
    _say_notes(standing, notes_out, caveat, keep=[t.path for t in check.addons_txt])


# ─── addons scan (M25-22) ────────────────────────────────────────────────────

_SCAN_FLAGS = (
    "A flag says what is in an addon's code, not that it is wrong: libraries build code "
    "from text on purpose, packed data is normal in a database addon, and many addons set a "
    "global or two by design."
)
_SCAN_LIMITS = (
    "Only the addons' .lua files are read, as text; nothing in them is run. Every .lua file in "
    "an addon's folder is read, whether or not the addon loads it. XML files are not read: "
    "their scripts, the files their <Include> and <Script> lines name, and the globals they "
    "or Bindings.xml name, so code that sets a global the XML relies on is flagged although "
    "the XML needs it. A function handed to a timer or an OnUpdate script by its name, "
    "rather than written in place, is not followed."
)
_SCAN_API = (
    "Calls such as C_Something.Function() are checked against the API documentation inside "
    "this game version's own files. A call is flagged although it works when the game's own "
    "interface code adds the function (it is not documented), when another addon or a "
    "library the addon carries adds it, or when the code runs only on another game version "
    "(behind a version check)."
)
_SCAN_NOTES = [_SCAN_FLAGS, _SCAN_LIMITS, _SCAN_API]
# The API check left out; `--json` says why in `scan.api.reason`.
_SCAN_NO_API = (
    "Calls were not checked against the game's API documentation: wowlab could not read it "
    "from this game version's own files (--json says why)."
)
_SCAN_SHOWN = 10  # flags printed per addon in the text answer

_SCAN_KIND_WORDS: dict[addonhealth.FlagKind, str] = {
    "runs_text_as_code": "runs text as code",
    "long_line": "very long lines",
    "escaped_text": "escaped text",
    "encoded_blob": "packed data",
    "send_from_timer": "sends from a timer",
    "onupdate_every_frame": "works every frame",
    "sets_global": "sets globals",
    "toc_file_missing": "TOC names a missing file",
    "api_not_documented": "API not in the documentation",
}


class AddonsScanReport(_Out):
    """`wowlab addons scan --json`."""

    flavor_folder: str
    scan: addonhealth.AddonsHealth
    notes: list[str]


def _api_check(
    inst: install.Install, chosen: install.Flavor
) -> tuple[Mapping[str, frozenset[str]] | None, addonhealth.ApiCheck]:
    """The client's API documentation from the game-data archives, or why
    it could not be read (the check is then left out)."""
    try:
        docs = apidocs.read_api_docs(casc.open_source(inst, chosen))
    except (casc.CascError, apidocs.ApiDocsUnavailable, OSError) as exc:
        return None, addonhealth.ApiCheck(
            state="not_read",
            version=None,
            namespaces=0,
            functions=0,
            files=0,
            unread_files=0,
            reason=str(exc),
        )
    return docs.namespaces, addonhealth.ApiCheck(
        state="read",
        version=docs.version,
        namespaces=len(docs.namespaces),
        functions=docs.functions,
        files=docs.files,
        unread_files=len(docs.unread),
        reason=None,
    )


def _scan_counts(counts: Mapping[addonhealth.FlagKind, int]) -> str:
    return ", ".join(f"{_SCAN_KIND_WORDS[k]} {n}" for k, n in counts.items())


@addons_app.command("scan", short_help="Flag code worth a look in each addon, without running it.")
@_handled
def addons_scan(
    folders: Annotated[
        list[str] | None,
        typer.Argument(help="Addon folders under Interface/AddOns/ to scan; all when none."),
    ] = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """Read every addon's Lua files and TOCs as text, without running them,
    and flag what is worth a look, each with its file and line: code built
    from text (loadstring, RunScript), escaped text, packed data and very
    long lines, messages sent from a timer, OnUpdate scripts that do heavy
    work on every frame, globals set, files a TOC names that are not there,
    and calls the game's own API documentation does not list. A flag is not
    a verdict. Reads only; nothing is fetched.

    \f
    JSON: AddonsScanReport."""
    inst, chosen, lay = _open(root, flavor)
    addons = list(lay.addons())
    if folders:
        by_name = {wtfconfig.fold_name(a.name): a for a in addons}
        unknown = [f for f in folders if wtfconfig.fold_name(f) not in by_name]
        if unknown:
            raise CliError(
                f"no addon folder {', '.join(repr(u) for u in unknown)} under Interface/AddOns/ "
                "(wowlab addons list shows the installed ones)",
                EXIT_USAGE,
            )
        wanted = dict.fromkeys(wtfconfig.fold_name(f) for f in folders)
        addons = [by_name[w] for w in wanted]
    docs, api = _api_check(inst, chosen)
    scan = addonhealth.scan_addons(lay, addons, docs, api)
    # The one caveat that applies: the API check left out, or, when it
    # flagged a call, why a flagged call may still work.
    caveat: str | None = None
    if api.state == "not_read":
        caveat = _SCAN_NO_API
    elif any(a.counts.get("api_not_documented") for a in scan.addons):
        caveat = _SCAN_API
    report = AddonsScanReport(
        flavor_folder=chosen.folder,
        scan=scan,
        notes=[caveat, *_SCAN_NOTES] if caveat == _SCAN_NO_API else _SCAN_NOTES,
    )
    if json_out:
        _emit(report)
        return
    flagged = [a for a in scan.addons if a.counts]
    files = sum(a.files_scanned for a in scan.addons)
    if not scan.addons:
        _say("No addon folders.")
    else:
        head = (
            f"{_plural(len(scan.addons), 'addon')} scanned, {_plural(files, 'Lua file')}: "
            f"{len(flagged)} with flags."
        )
        if api.state == "read":
            head += (
                f" Calls checked against the API documentation of {api.version} "
                f"({_plural(api.namespaces, 'namespace')})."
            )
            if api.unread_files:
                head += f" {api.unread_files} of its {api.files} files could not be read."

        _say(head)
    for a in scan.addons:
        if not a.counts and not a.not_scanned:
            continue
        _say()
        _say(f"{a.name}  {_scan_counts(a.counts)}" if a.counts else a.name)
        for flag in a.flags[:_SCAN_SHOWN]:
            where = f"{flag.file}:{flag.line}" if flag.line is not None else flag.file
            _say(f"  {where}  {flag.detail}")
        more = sum(a.counts.values()) - min(len(a.flags), _SCAN_SHOWN)
        if more > 0:
            _say(f"  and {more} more (--json lists up to {addonhealth.MAX_SHOWN} of each kind)")
        for skipped in a.not_scanned:
            _say(f"  not scanned  {skipped.file}  {skipped.reason}")
    if scan.addons:
        _say()
    _say_notes(_SCAN_NOTES, notes_out, caveat)


# ─── addons disable / enable (M25-41) ────────────────────────────────────────

_STATE_UNCONFIRMED = (
    "The game writes AddOns.txt itself, so wowlab changes it only while the game is closed. "
    "Whether the game keeps a change made this way, and which copy it reads when a character "
    "has two folders that each hold an AddOns.txt, are not yet confirmed: wowlab changes only "
    "the one in the folder named. `wowlab undo` puts the old file back."
)
# Situational notes on the plan (M25-41 domain review).
_STATE_BLIZZARD = (
    "{addon} has no folder under Interface/AddOns/: it is part of the game's own interface, "
    "and whether the game honours this line for it is not confirmed."
)
_STATE_ENABLE_OUT_OF_DATE = (
    'If {addon} is made for another game version, the game still skips it unless "Load out '
    'of date AddOns" is on: `wowlab cvar set checkAddonVersion 0`.'
)
_STATE_DEPENDENTS = "Installed addons that need {addon} and will not load without it: {names}."
_STATE_OTHER_COPY = (
    "{path} is another AddOns.txt for a character of this first name in this account; "
    "wowlab did not change it."
)
# The TOC directives that name a required addon (as `addoncheck` reads them).
_REQUIRED_KEYS = ("RequiredDeps", "Dependencies")


def _dependents(addons: Sequence[layout.Addon], addon: str) -> list[str]:
    """Installed addons whose own TOC requires `addon` (folded names)."""
    folded = wtfconfig.fold_name(addon)
    out: list[str] = []
    for a in addons:
        if wtfconfig.fold_name(a.name) == folded:
            continue
        for toc in a.tocs:
            doc = toc.document
            if not toc.matches_folder or doc is None:
                continue
            needed = [n for k in _REQUIRED_KEYS for n in doc.list_value(k)]
            if any(wtfconfig.fold_name(n) == folded for n in needed):
                out.append(a.name)
                break
    return out


def _other_copies(account: layout.Account, char: layout.Character) -> list[str]:
    """Other character folders of `account` with the same first name that
    hold an AddOns.txt (LAB_FILE_MAP: a character may have two)."""
    first = wtfconfig.fold_name(char.first_name)
    return [
        f"{c.path}/{name}"
        for r in account.realms
        for c in r.characters
        if c.path != char.path and wtfconfig.fold_name(c.first_name) == first
        for name in c.files
        if name.casefold() == "addons.txt"
    ]


class AddonsStateReport(_Out):
    """`wowlab addons disable|enable --json`: the change to one character's
    AddOns.txt, and whether it wrote."""

    flavor_folder: str
    account: str
    character: str  # "<realm folder>/<character folder>"
    file: str  # relative to the flavor folder
    addon: str  # as the file spells it, or the installed folder's name when it is added
    installed: bool  # a folder of that name is under Interface/AddOns/
    state: Literal["enabled", "disabled"]
    previous: list[str]  # the state words the file had for it, in file order; [] when unlisted
    changes: list[wtfedit.LineChange]
    added_break: bool  # the file's last line had no line break and gets one
    written: bool
    transaction: str | None  # the journal record of the write (`wowlab undo` reverses it)
    # The file's SHA-256 as read, and of the bytes the change writes (None
    # when there is nothing to change); `--expect` compares a later run's.
    target_sha256: str
    edited_sha256: str | None
    notes: list[str]


def _addons_set(
    state: Literal["enabled", "disabled"],
    addon: str,
    character: str,
    expect: str | None,
    account: str | None,
    yes: bool,
    root: Path | None,
    flavor: str | None,
    json_out: bool,
) -> None:
    verb = "disable" if state == "disabled" else "enable"
    expect_target, expect_edited = _edit_expect(expect)
    store = snapshot.SnapshotStore()
    _, chosen, lay = _open(root, flavor)
    acct = _select_account(lay, account)
    target, found = _wtf_file(lay, "AddOns.txt", "character", acct.folder, character)
    who = target.character or character
    if found is None:
        raise CliError(
            f"{who} has no AddOns.txt: the game has not written one for this character folder "
            "yet (when it does is not confirmed); nothing was written",
            EXIT_REFUSED if expect is not None else EXIT_ERROR,
        )
    rel = found.path
    doc = _listed(wtfconfig.read_addons, lay, rel)
    folded = wtfconfig.fold_name(addon)
    installed = lay.addons()
    folders = [a.name for a in installed if wtfconfig.fold_name(a.name) == folded]
    if doc.state_of(addon) is None and not folders:
        raise CliError(
            f"no addon {addon!r}: Interface/AddOns/ has no folder of that name and {rel} does "
            "not list it (wowlab addons list shows the installed ones)",
            EXIT_USAGE,
        )
    try:
        edit = wtfedit.set_addon_state(doc, folders[0] if folders else addon, state)
    except wtfedit.EditError as exc:
        raise CliError(str(exc), EXIT_USAGE) from exc
    before = hashlib.sha256(doc.to_bytes()).hexdigest()
    after = hashlib.sha256(edit.data).hexdigest() if edit.changed else None
    char = _select_character(acct, character)
    situational: list[str] = []
    if not folders and wtfconfig.fold_name(edit.addon).startswith("blizzard_"):
        situational.append(_STATE_BLIZZARD.format(addon=edit.addon))
    if state == "enabled" and folders:
        situational.append(_STATE_ENABLE_OUT_OF_DATE.format(addon=edit.addon))
    if state == "disabled":
        needing = _dependents(installed, edit.addon)
        if needing:
            situational.append(_STATE_DEPENDENTS.format(addon=edit.addon, names=", ".join(needing)))
    situational += [_STATE_OTHER_COPY.format(path=p) for p in _other_copies(acct, char)]

    def report(*, written: bool = False, transaction: str | None = None) -> AddonsStateReport:
        return AddonsStateReport(
            flavor_folder=chosen.folder,
            account=acct.folder,
            character=who,
            file=rel,
            addon=edit.addon,
            installed=bool(folders),
            state=state,
            previous=edit.previous,
            changes=edit.changes,
            added_break=edit.added_break,
            written=written,
            transaction=transaction,
            target_sha256=before,
            edited_sha256=after,
            notes=[*situational, _STATE_UNCONFIRMED],
        )

    try:
        _check_edit_pins(rel, before, after, expect_target, expect_edited)
    except CliError:
        if json_out:
            _emit(report())
        raise
    if not edit.changed:
        if json_out:
            _emit(report())
            return
        _say(f"{edit.addon} is already {state} for {who} in {rel}. Nothing to change.")
        return
    show = _say if not json_out else _say_err
    if not yes:
        show(f"{verb.capitalize()} {edit.addon} for {who} in {rel}:")
        _print_changes(show, edit.changes)
        show(f"  replace  {rel}  ({_bytes(len(edit.data))})")
        for note in situational:
            show(note)
        show(_player_copy(_STATE_UNCONFIRMED))
    try:
        _confirm("Write the change?", yes)
    except typer.Exit:
        if json_out:
            _emit(report())
        raise
    record = _write_edit(
        chosen,
        store,
        rel,
        edit.data,
        label=f"addons {verb} {edit.addon} {who}",
        before=before,
        expect_target=expect_target,
        expect_edited=expect_edited,
    )
    done = report(written=True, transaction=record)
    if json_out:
        _emit(done)
        return
    _say(f"{edit.addon} is now {state} for {who} in {rel}. `wowlab undo` puts the old file back.")


AddonNameArg = Annotated[
    str,
    typer.Argument(
        help="The addon's folder name under Interface/AddOns/, or a name the character's "
        "AddOns.txt lists (compared without case)."
    ),
]
RequiredCharacterOpt = Annotated[
    str,
    typer.Option(
        "--character",
        help="Character folder, as <Character> or <Realm folder>/<Character> when the name "
        "alone is ambiguous.",
    ),
]


@addons_app.command("disable", short_help="Turn an addon off for one character (asks first).")
@_handled
def addons_disable(
    addon: AddonNameArg,
    character: RequiredCharacterOpt,
    expect: EditExpectOpt = None,
    account: AccountOpt = None,
    yes: YesOpt = False,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Turn an addon off for one character, as the AddOns list at the
    character screen does: its line in that character's AddOns.txt says
    disabled, or one line is added; nothing else in the file changes.

    Shows the plan and asks first, then writes through the write gate: the
    game must be closed, a snapshot is taken first, and `wowlab undo` puts
    the old file back. That the game keeps a change made this way is not yet
    confirmed.

    \f
    JSON: AddonsStateReport."""
    _addons_set("disabled", addon, character, expect, account, yes, root, flavor, json_out)


@addons_app.command("enable", short_help="Turn an addon on for one character (asks first).")
@_handled
def addons_enable(
    addon: AddonNameArg,
    character: RequiredCharacterOpt,
    expect: EditExpectOpt = None,
    account: AccountOpt = None,
    yes: YesOpt = False,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
) -> None:
    """Turn an addon on for one character, as the AddOns list at the
    character screen does: its line in that character's AddOns.txt says
    enabled, or one line is added; nothing else in the file changes.

    Shows the plan and asks first, then writes through the write gate: the
    game must be closed, a snapshot is taken first, and `wowlab undo` puts
    the old file back. That the game keeps a change made this way is not yet
    confirmed.

    \f
    JSON: AddonsStateReport."""
    _addons_set("enabled", addon, character, expect, account, yes, root, flavor, json_out)
