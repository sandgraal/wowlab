"""`wowlab live recap` (M22-05): the latest match the combat logs show, and
what changed since the character's save before the newest one.

It reads only: the install (L1), the snapshot store and wowlab's crew
database, which it never syncs or changes. The Live view of `wowlab ui` runs
it when the files it watches change (`live.Watcher`). Every name, realm,
zone and item name is other people's or the game's text: printed only
through `_say`, which escapes control characters; `--json` is ASCII-escaped
as everywhere.
"""

import os
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

import pydantic

from wowlab_core import (
    charhistory,
    charname,
    combatlog,
    crewbook,
    gear,
    labaddon,
    layout,
    live,
    luadata,
    snapshot,
    worldpvp,
)
from wowlab_core.cli._cmd_char import _gear_change_words, _history_names
from wowlab_core.cli._cmd_log import _logs_dir
from wowlab_core.cli._common import (
    AccountOpt,
    CharacterOpt,
    CliError,
    FlavorOpt,
    JsonOpt,
    NotesOpt,
    RootOpt,
    _emit,
    _handled,
    _is_lab_file,
    _lab_char_file,
    _listed,
    _local_time,
    _map_table,
    _map_table_line,
    _open_char,
    _Out,
    _plural,
    _say,
    _say_notes,
    _select_account,
    live_app,
)
from wowlab_core.errors import WowlabError

_LIVE_READ_ERRORS = (WowlabError, luadata.LuaDataError, OSError)
_LIVE_MAX_LOGS = 1000  # the newest logs looked at, as `crew scan-log` looks

_LIVE_NOTES = [
    "The game saves addon data, the crew book included, only at /reload or logout. The "
    "match recap reads the combat log, which the game writes as you play, a little at a time.",
    "A match shows its fights only when the combat log was on during it. The lab-addon turns "
    "the combat log on in a battleground 15 s after the loading screen and says so in chat. "
    "Do not type /combatlog then: it switches the log off.",
    "Gear, currency and level changes compare your last save with the save before it that "
    "your backups hold: take a backup after you play (wowlab snap create) to compare the next "
    "session with it.",
    "New items count everything Syndicator lists for the character: bags, bank, mail, "
    "auctions and what you wear. An item moved from one to another is not new.",
    "Not yet confirmed: how a battleground and its end show in the combat log, the arena's "
    "result line, the layout of Syndicator's saved file, whether an expired auction coming "
    "back by mail is counted twice, and whether a hunter's Feign Death is logged as a death.",
]


class LiveRecapReport(_Out):
    """`wowlab live recap --json`: the latest match the newest combat logs
    show (`match`, null when they show none; `match_words` says why) and
    what changed since the save before the newest of one character's
    lab-addon record (`session`, null when there is none; `session_words`
    says why), for one game account. `characters` counts your characters
    the combat log can name (their game id is in the lab-addon's file);
    `logs` how many combat logs were looked at. `lines` are the lines the
    text output prints. `map_table`, `map_version` and `map_words`: the
    game's map table the open-world rule read, as `crew scan-log` reads it
    (M22-22). Each opponent of `match` and of `session` carries `crew`
    (M25-10): what the crew book and wowlab's crew database hold of them,
    null for one not in them; `crew_words` says why none could be joined
    when the crew database could not be read. `crew_book`: the account's
    crew book as read (`on`, `off` or `not_turned_on`, the book's own
    state), not there (`missing`), or not readable (`unreadable`); the
    session's matches are counted only from a book that is on. `result_words`: the text output's line on the
    match's result (its result and source, or why there is none), null
    with no match."""

    flavor_folder: str
    account: str
    character: str | None  # "<realm folder>/<character folder>"
    chosen_by: Literal["--character", "latest"] | None
    characters: int
    logs: int
    match: live.MatchRecap | None
    match_words: str | None
    session: live.SessionRecap | None
    session_words: str | None
    lines: list[str]
    notes: list[str]
    # M22-22: the game's map table the open-world rule read (`read`,
    # `missing`, `unreadable` or `no_version`), the game version it was
    # looked for under, and what the text says when it was not read.
    map_table: Literal["read", "missing", "unreadable", "no_version"] = "no_version"
    map_version: str | None = None
    map_words: str | None = None
    # The open-world encounters since the earlier save that were set aside
    # because their map is not in the game's map table, and those map ids
    # (at most `worldpvp.MAX_UNKNOWN_MAPS`), as `crew scan-log` sets them aside.
    world_set_aside: int = 0
    world_set_aside_maps: list[int] = pydantic.Field(default_factory=list)
    crew_words: str | None = None
    crew_book: Literal["on", "off", "not_turned_on", "missing", "unreadable"] = "missing"
    result_words: str | None = None


def _set_aside_words(count: int, ids: list[int]) -> str:
    """The Live recap's line on encounters set aside as on maps the game's
    map table does not hold (M22-22)."""
    shown = ", ".join(str(i) for i in ids[: worldpvp.MAX_UNKNOWN_MAPS])
    named = f" ({'map' if len(ids) == 1 else 'maps'} {shown})" if ids else ""
    return (
        f"Set aside: {_plural(count, 'encounter')} on a place the game's map table does not "
        f"hold{named}, so wowlab cannot tell whether {'it was' if count == 1 else 'they were'} "
        "in the open world: not counted here, as crew scan-log keeps them apart."
    )


class _LiveBook:
    """The account's crew book as the recap needs it: its matches, why
    there are none (`note`), whether it is on, and when it was saved."""

    def __init__(
        self,
        matches: list[crewbook.CrewMatch],
        note: str | None = None,
        on: bool = False,
        saved_ns: int | None = None,
        book: crewbook.CrewBook | None = None,
    ) -> None:
        self.matches = matches
        self.note = note
        self.on = on
        self.saved_ns = saved_ns
        self.book = book


def _live_book(lay: layout.Layout, account: str) -> _LiveBook:
    """The crew book of the account."""
    files = [f for f in lay.saved_variables("account") if f.account == account and _is_lab_file(f)]
    if not files:
        return _LiveBook([])
    try:
        book = crewbook.parse_book(_listed(labaddon.read_file_bytes, lay, files[0].path))
    except _LIVE_READ_ERRORS as exc:
        return _LiveBook([], note=f"the crew book could not be read: {exc}")
    return _LiveBook(
        list(book.matches), on=book.state == "on", saved_ns=files[0].mtime_ns, book=book
    )


def _live_crew(
    flavor_folder: str, account: str, book: crewbook.CrewBook | None, second_names: bool
) -> tuple[dict[str, live.OpponentCrew], str | None]:
    """What the crew book and wowlab's crew database hold of each player,
    by stored key (M25-10). The matches against you and the ones your side
    won are what the next sync would store (`crewdb.pending_faced`): the
    database's totals plus what the saved book added since the last sync,
    so a /reload shows at once. Class and race: the database's, else the
    book's. Nemesis and rival team: the database's record (only it adds
    one up). The words say why the database was not read, when it could
    not be; the book's own entries are kept then."""
    from wowlab_core import crewdb  # lazy, as in `live_recap`

    crew: dict[str, live.OpponentCrew] = {}
    for p in book.players if book is not None else []:
        pvp = book.pvp.get(p.key) if book is not None else None
        crew[p.key] = live.OpponentCrew(
            class_token=p.class_token,
            race=p.race,
            faced=(pvp.faced or 0) if pvp is not None else 0,
            faced_won=(pvp.faced_won or 0) if pvp is not None else 0,
        )
    try:
        rows = crewdb.read(flavor_folder, account, book, second_names=second_names)
        pending = crewdb.pending_faced(flavor_folder, account, book) if book is not None else {}
    except crewdb.CrewDbError as exc:
        return crew, str(exc)
    for key, (faced, won) in pending.items():
        if key in crew:
            crew[key] = crew[key].model_copy(update={"faced": faced, "faced_won": won})
    for r in rows:
        held = crew.get(r.key)
        record = r.record
        crew[r.key] = live.OpponentCrew(
            class_token=r.class_token or (held.class_token if held is not None else None),
            race=r.race or (held.race if held is not None else None),
            faced=held.faced if held is not None else r.faced,
            faced_won=held.faced_won if held is not None else r.faced_won,
            nemesis=record is not None and record.personal.nemesis,
            rival=record is not None and record.team.rival,
        )
    return crew, None


def _live_syndicator(lay: layout.Layout, account: str) -> layout.SavedVariablesFile | None:
    for f in lay.saved_variables("account"):
        if (
            f.account == account
            and not f.backup
            and f.addon is not None
            and f.addon.casefold() == "syndicator"
        ):
            return f
    return None


def _live_names(target: layout.SavedVariablesFile) -> list[str]:
    """How Syndicator may name the character: the folder name; `First
    Second` for a `First-Second` folder (the in-game form); and
    `Name-Realm` under a realm-name folder (a digits-only folder names no
    realm)."""
    folder = target.character_folder or ""
    realm = target.realm_folder or ""
    numeric = charname.is_numeric_folder(realm)
    out = [folder]
    first, second = charname.split_folder(folder, numeric=numeric)
    if second is not None:
        out.append(charname.game_name(first, second))
    elif "-" in folder:
        out.append(folder.replace("-", " ", 1))
    if realm and not numeric:
        out.append(f"{folder}-{realm}")
    return out


def _live_items_before(
    store: snapshot.SnapshotStore, snapshot_id: str | None, path: str, names: Sequence[str]
) -> list[live.ItemCount] | str | None:
    if snapshot_id is None:
        return None
    try:
        manifest = store.show(snapshot_id)
    except _LIVE_READ_ERRORS as exc:
        return f"the snapshot with the earlier save could not be read: {exc}"
    entry = manifest.entry(path)
    if entry is None or entry.kind != "file" or entry.sha256 is None:
        return None
    if entry.size > luadata.MAX_FILE_BYTES:
        return "the earlier copy of Syndicator's file is too large to read"
    try:
        data = store.read_object(entry.sha256, size=entry.size)
    except _LIVE_READ_ERRORS as exc:
        return f"the earlier copy of Syndicator's file could not be read: {exc}"
    return live.syndicator_items(data, names)


def _live_matches(n: int) -> str:
    return f"{n} match" if n == 1 else f"{n} matches"


def _live_when(seconds: int | None) -> str:
    return _local_time(seconds * 1_000_000_000) if seconds is not None else "an unknown time"


def _live_result_line(m: live.MatchRecap, book: _LiveBook) -> str:
    """The text output's line on the match's result."""
    if m.result is not None:
        source = "the combat log" if m.result_from == "log" else "the crew book"
        return f"  Result: {m.result} (from {source})."
    return _live_result_words(m, book)


def _live_result_words(m: live.MatchRecap, book: _LiveBook) -> str:
    """Where the result is when neither the log nor the book gave it."""
    if not book.on:
        return (
            "  Result: not in the combat log, and the crew book is not on (turn it on in game "
            "with /wowlab crew on)."
        )
    if m.ended_by is None:
        return (
            "  Result: not in the combat log yet; the crew book saves it at the first /reload or "
            "logout after the match ends."
        )
    # With the log off there, the match's last line is the zone line in: only
    # a save after the line that ended it can hold the match.
    after = m.end if m.logged else (m.end_at_latest if m.end_at_latest is not None else m.end)
    if book.saved_ns is not None and after is not None and book.saved_ns // 10**9 > after:
        return (
            "  Result: not in the combat log, and the crew book saved after this match holds no "
            "match on this map near that time."
        )
    return "  Result: not in the combat log; the crew book saves it at your next /reload or logout."


def _live_match_lines(m: live.MatchRecap, book: _LiveBook) -> list[str]:
    where = m.zone or "a place the log did not name"
    ended = {
        "left": "over: you left it",
        "match_end": "over: the log shows its end",
        "new_log": "over: a newer combat log began after it",
        None: "the log shows no end yet",
    }[m.ended_by]
    kind = "Arena" if m.arena else "Match"
    if m.unknown_map:  # M22-22: not known to be a match
        map_id = f" (map {m.instance_id})" if m.instance_id is not None else ""
        kind = f"A place the game's map table does not hold{map_id}"
    if m.logged:
        span = f"from {_live_when(m.start)} to {_live_when(m.end)}"
    elif m.end_at_latest is None:  # the log was off, and shows no end yet
        span = f"from {_live_when(m.start)}"
    else:  # the log was off: only when it left is known
        span = f"from {_live_when(m.start)}, over by {_live_when(m.end_at_latest)} at the latest"
    lines = [f"{kind}: {where}, {span}, {ended}."]
    lines.append(_live_result_line(m, book))
    if m.killing_blows is None or m.deaths is None:
        lines.append(
            "  Your killing blows and deaths: not known. The combat log holds nothing of this "
            "match but its zone line: it was off."
        )
    else:
        lines.append(f"  Your killing blows: {m.killing_blows}; your deaths: {m.deaths}.")
    if m.log_gaps:
        lines.append(
            "  The combat log was switched off and on again during this match, so it holds only "
            "part of it."
        )
    if not m.opponents:
        if m.logged:
            lines.append("  The combat log shows no fight with another player there.")
    else:
        lines.append(f"  Who you fought ({len(m.opponents)}):")
        for o in m.opponents:
            how = [_plural(o.hits, "hit")]
            if o.killed_by_you:
                how.append("you killed them")
            if o.killed_you:
                how.append("they killed you")
            lines.append(f"    {o.key}: {', '.join(how)}")
    if m.book_foes:
        lines.append(f"  On the other team, by the scoreboard: {', '.join(m.book_foes)}.")
    return lines


def _live_session_lines(s: live.SessionRecap) -> list[str]:
    if s.since_ns is None:
        return [
            f"Your last save ({_local_time(s.saved_at_ns)}): "
            f"{s.not_compared or 'nothing to compare'}."
        ]
    snap = f", backup {s.since_snapshot}" if s.since_snapshot else ""
    lines = [
        f"Your last save ({_local_time(s.saved_at_ns)}), against the save before it that "
        f"your backups hold ({_local_time(s.since_ns)}{snap}):"
    ]
    if s.level_before is not None and s.level_after is not None:
        if s.level_after != s.level_before:
            lines.append(f"  Level {s.level_before} to {s.level_after}.")
        else:
            lines.append(f"  Level {s.level_after}, no change.")
    if s.gear_not_compared is not None:
        lines.append(f"  Gear not compared: {s.gear_not_compared}.")
    lines += [_gear_change_words(g) for g in s.gear_changes]
    if s.currencies_not_compared is not None:
        lines.append(f"  Currencies not compared: {s.currencies_not_compared}.")
    for c in s.currency_changes:
        name = c.name or f"currency {c.id}"
        lines.append(
            f"  {name}: {c.before if c.before is not None else 'none'} to "
            f"{c.after if c.after is not None else 'none'}"
        )
    if not s.gear_changes and not s.currency_changes and s.gear_not_compared is None:
        lines.append("  No gear or currency changes.")
    if s.items_note is not None:
        lines.append(f"  New items: {s.items_note}.")
    elif s.new_items:
        lines.append(f"  New items, from Syndicator ({len(s.new_items)}):")
        for n in s.new_items:
            name = n.name or f"item {n.item_id}"
            lines.append(f"    {name}: {n.before} to {n.after}")
    else:
        lines.append("  No new items in Syndicator's list.")
    if s.matches:
        won = sum(1 for m in s.matches if m.won is True)
        lost = sum(1 for m in s.matches if m.won is False)
        lines.append(f"  {_live_matches(len(s.matches))}: {won} won, {lost} lost.")
    if s.opponents:
        lines.append(f"  Players met against you ({len(s.opponents)}):")
        for o in s.opponents:
            how = []
            if o.matches:
                how.append(_live_matches(o.matches))
            if o.encounters:
                how.append(f"{_plural(o.encounters, 'fight')} in the open world")
            if o.killed_by_you:
                how.append("you killed them")
            if o.killed_you:
                how.append("they killed you")
            lines.append(f"    {o.key}: {', '.join(how)}")
    else:
        lines.append("  No players met against you.")
    if s.world_note is not None:
        lines.append(f"  Not read: {s.world_note}.")
    return lines


@live_app.command(
    "recap",
    short_help="Latest match; your last save, against an earlier one your backups hold.",
)
@_handled
def live_recap(
    character: CharacterOpt = None,
    account: AccountOpt = None,
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """The latest battleground or arena the combat log shows: who you
    fought, your killing blows and deaths, and the result when the log or
    the crew book has it. Then the character's last save against the
    save before it that your backups hold: level, gear and currencies from
    the lab-addon's record, new items from Syndicator, and the players you
    met. Without --character, the character whose lab-addon file was
    written last. Reads only; the Live view of wowlab ui shows the same and
    refreshes it by itself.

    \f
    JSON: LiveRecapReport."""
    _, chosen, lay = _open_char(root, flavor, account)
    acct = _select_account(lay, account)
    # Imported here: only `crew` loads the crew database's module until a
    # recap is asked for (the lazy CLI).
    from wowlab_core import crewdb
    from wowlab_core.cli._cmd_crew import _owner_guids

    owners, _without = _owner_guids(lay, acct.folder)
    folder = _logs_dir(lay)
    logs = combatlog.find_logs(folder)[-_LIVE_MAX_LOGS:] if folder is not None else []
    book = _live_book(lay, acct.folder)
    # Forever: a player in the log is keyed `First-Second`, as the book keys them.
    second = layout.has_second_names(lay)
    matches, book_note = book.matches, book.note
    try:
        pvp_maps = crewdb.world_maps(chosen.folder, acct.folder)
    except crewdb.CrewDbError:
        pvp_maps = set()  # the book's own maps still count
    pvp_maps |= {m.map_id for m in matches if m.map_id is not None}
    # M22-22: the open world as `crew scan-log` tells it, by the game's map
    # table for this flavor's version when it is cached.
    table = _map_table(chosen.version)
    map_words = _map_table_line(table, chosen.folder)
    aside: list[worldpvp.WorldEncounter] = []  # set aside: maps the table does not hold

    match: live.MatchRecap | None = None
    match_words: str | None
    if not owners:
        match_words = (
            "wowlab does not know which characters are yours yet: log in once with the "
            "lab-addon on, then /reload."
        )
    elif not logs:
        match_words = "No combat log: type /combatlog in game to start one."
    else:
        unread: list[str] = []
        match = live.match_recap(
            logs,
            owners,
            pvp_maps=pvp_maps,
            book=matches,
            notes=unread,
            second_names=second,
            maps=table.usable(),
        )
        if match is not None:
            match_words = None
        elif unread:
            match_words = unread[0][0].upper() + unread[0][1:] + "."
        else:
            match_words = "The combat logs show no match."

    files = [f for f in lay.saved_variables() if f.account == acct.folder and _is_lab_file(f)]
    session: live.SessionRecap | None = None
    session_words: str | None = None
    target: layout.SavedVariablesFile | None = None
    how: Literal["--character", "latest"] | None = None
    try:
        target, how, _tie = _lab_char_file(acct, files, character)
    except CliError as exc:
        if character is not None:
            raise
        session_words = str(exc)
    if target is not None:
        session, session_words = _live_session(
            lay,
            chosen.folder,
            chosen.version,
            acct.folder,
            target,
            logs,
            owners,
            pvp_maps,
            matches,
            second,
            table.usable(),
            aside,
        )
        if book_note is not None and session is not None:
            session_words = book_note

    # M25-10: each opponent joined to the crew book, read only when there is one.
    crew_words: str | None = None
    if (match is not None and match.opponents) or (session is not None and session.opponents):
        crew, crew_words = _live_crew(chosen.folder, acct.folder, book.book, second)
        match, session = live.join_crew(match, session, crew)

    lines: list[str] = []
    lines += _live_match_lines(match, book) if match is not None else [match_words or ""]
    lines.append("")
    if session is not None:
        lines += _live_session_lines(session)
    if session_words is not None:
        lines.append(session_words)
    if map_words is not None and owners and logs:
        lines.append(map_words)
    aside_ids = list(dict.fromkeys(e.instance_id for e in aside if e.instance_id is not None))
    if aside:
        lines.append(_set_aside_words(len(aside), aside_ids))
    report = LiveRecapReport(
        flavor_folder=chosen.folder,
        account=acct.folder,
        character=f"{target.realm_folder}/{target.character_folder}" if target else None,
        chosen_by=how,
        characters=len(owners),
        logs=len(logs),
        match=match,
        match_words=match_words,
        session=session,
        session_words=session_words,
        lines=lines,
        notes=_LIVE_NOTES,
        map_table=table.state,
        map_version=table.version,
        map_words=map_words,
        world_set_aside=len(aside),
        world_set_aside_maps=aside_ids[: worldpvp.MAX_UNKNOWN_MAPS],
        crew_words=crew_words,
        crew_book=book.book.state
        if book.book is not None
        else "unreadable"
        if book_note
        else "missing",
        result_words=_live_result_line(match, book).strip() if match is not None else None,
    )
    if json_out:
        _emit(report)
        return
    if target is not None:
        _say(f"Character: {report.character} in account {acct.folder}")
    for line in lines:
        _say(line)
    _say_notes(_LIVE_NOTES, notes_out)


def _live_session(
    lay: layout.Layout,
    flavor_folder: str,
    version: str | None,
    account: str,
    target: layout.SavedVariablesFile,
    logs: Sequence[Path],
    owners: dict[str, str | None],
    pvp_maps: set[int],
    matches: Sequence[crewbook.CrewMatch],
    second_names: bool = False,
    maps: dict[int, int] | None = None,
    set_aside: list[worldpvp.WorldEncounter] | None = None,
) -> tuple[live.SessionRecap | None, str | None]:
    try:
        table = gear.load_slot_table()
    except gear.SlotTableError as exc:
        raise CliError(f"the slot table cannot be used: {exc}") from exc
    live_path = lay.flavor_path / target.path
    try:
        live_st: os.stat_result | None = os.lstat(live_path)
    except OSError:
        live_st = None
    live_ns = live_st.st_mtime_ns if live_st is not None else target.mtime_ns

    def read_live() -> bytes:
        try:
            return snapshot.read_regular_file(
                live_path, limit=luadata.MAX_FILE_BYTES, expect=live_st, root=lay.install_root
            )
        except snapshot.LinkedPathError as exc:
            raise exc.changed_while_read(lay.flavor_path) from exc

    spec_name, currency_name = _history_names(version)
    store = snapshot.SnapshotStore()
    history = charhistory.collect(
        store,
        f"{flavor_folder}/{target.path}",
        live=(live_ns, read_live),
        table=table.table,
        spec_name=spec_name,
        currency_name=currency_name,
    )
    if not history.rows:
        return None, "No save of this character could be read."
    before = live.earlier_row(history)

    names = _live_names(target)
    syn = _live_syndicator(lay, account)
    after: list[live.ItemCount] | str | None = None
    earlier: list[live.ItemCount] | str | None = None
    if syn is not None:
        try:
            after = live.syndicator_items(
                _listed(snapshot.read_regular_file, lay, syn.path, limit=luadata.MAX_FILE_BYTES),
                names,
            )
        except _LIVE_READ_ERRORS as exc:
            after = f"Syndicator's file could not be read: {exc}"
        if before is not None and before.snapshots:
            earlier = _live_items_before(
                store, before.snapshots[-1], f"{flavor_folder}/{syn.path}", names
            )

    world: list[worldpvp.WorldEncounter] = []
    world_note: str | None = None
    if before is not None and owners:
        world, world_note = live.world_since(
            logs,
            owners,
            before.saved_at_ns,
            pvp_maps=pvp_maps,
            second_names=second_names,
            maps=maps,
            set_aside=set_aside,
        )
    elif before is not None:
        world_note = "the open world: wowlab does not know which characters are yours yet"
    recap = live.session_recap(
        history,
        items_before=earlier,
        items_after=after,
        book=matches,
        world=world,
        world_note=world_note,
    )
    return recap, None
