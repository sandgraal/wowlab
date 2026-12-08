"""`wowlab market sync` and `market history` (M25-35): your own price history.

`market sync` reads the account-wide `Auctionator.lua` of the game version
folder (every account's, or `--account`'s) through `wowlab_core.auctionator`,
which parses it with `luadata` as data and decodes Auctionator's packed price
strings itself; nothing in the file is run (L3) and the install is opened
read-only (L1). It merges the rows into wowlab's own store
(`wowlab_core.marketstore`, under the user data directory, never in an
install), one row per item and scan day, written whole and atomically. A
file that cannot be read is named on stderr and makes the command exit 1
after the rest is printed; the store then holds what the other files gave.

`market history` reads only the store: the items that moved suddenly on
their newest day, or the items named, each with its days. It reads no
install.

`wowlab ui`'s Economy view runs both (ADR-0029); neither takes a path.
"""

from collections.abc import Sequence
from typing import Annotated

import typer

from wowlab_core import auctionator, luadata, marketstore
from wowlab_core.cli._common import (
    EXIT_ERROR,
    AccountOpt,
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
    _say_err,
    _say_notes,
    _select_account,
    market_app,
)
from wowlab_core.errors import WowlabError

# ─── shared ──────────────────────────────────────────────────────────────────

_MARKET_SOURCE = (
    "The prices come from the Auctionator addon: it records them when it scans the auction "
    "house or you post an item, and saves them when you log out or type /reload, so what is "
    "shown is as of your last logout or /reload. wowlab reads what it saved and never "
    "changes Auctionator's file."
)
_MARKET_FIGURES = (
    "For each item and day: low is the lowest price Auctionator saw or you posted that day, "
    "high the highest of the day's lowest prices, and on sale the most it counted on sale at "
    "once (older Auctionator data, and a day priced only from a price you posted, has no "
    "count). Prices are per item, in gold, silver and copper; a price Auctionator kept with a "
    "fraction of a copper is rounded down."
)
_MARKET_DAYS = (
    "A day is the day Auctionator was loaded (your login or your last /reload), counted from "
    "midnight on that computer, so a scan after midnight in a session that began the day "
    "before counts for the day before."
)
_MARKET_KEPT = (
    "Auctionator keeps a few weeks of days (its price history setting) and drops older ones. "
    "wowlab keeps every day it has synced, in its own data folder, so the history grows each "
    "time you sync. A day synced twice is kept once: the lower low, the higher high and the "
    "larger count. Prices are kept per realm as Auctionator names it: if your realm joins "
    "other realms, Auctionator may start a new name, and the history continues as a second "
    "realm."
)
_MARKET_NAMES = (
    "By Auctionator's own code, its price data holds no seller's or buyer's name, and wowlab "
    "keeps none: only the item, the day, the two prices and the count."
)
_MARKET_MOVES = (
    f"A sudden move: a day whose low is at least {marketstore.MOVE_RATIO:g} times the middle "
    f"value of the item's lows on up to {marketstore.MOVE_WINDOW} earlier days (at least "
    f"{marketstore.MOVE_MIN_DAYS}, within {marketstore.MOVE_LOOKBACK_DAYS} days), or at most "
    "that value divided by the same. A move may be one cheap or dear listing, or a price you "
    "posted, not a change in the market."
)
_MARKET_KEYS = (
    "An item is named by Auctionator's key: the item number, p: and a pet's species number, "
    "g: with an item number and an item level for gear of a high enough level, or gr: with an "
    "item number and a name ending for gear of the old auction house. The plain item number "
    "holds every listing of the item, at every item level and suffix together, beside any g: "
    "or gr: key for the same listing; a move there may only be a different version of the "
    "item selling."
)
_MARKET_SYNC_NOTES = [_MARKET_SOURCE, _MARKET_KEPT, _MARKET_NAMES, _MARKET_DAYS]
_MARKET_HISTORY_NOTES = [
    _MARKET_SOURCE,
    _MARKET_FIGURES,
    _MARKET_MOVES,
    _MARKET_KEYS,
    _MARKET_DAYS,
    _MARKET_NAMES,
]

_MARKET_DAYS_DEFAULT = 60
_MARKET_DAYS_MAX = 3650
_MARKET_LIMIT_DEFAULT = 20
_MARKET_LIMIT_MAX = 500
_MARKET_ITEMS_MAX = 50


def _market_money(copper: int | None) -> str:
    """Copper as gold, silver and copper, the page's rule too: gold with
    thousands separators, and a zero silver or copper left out when a
    larger coin is shown (`1,234g 5c`, `4s`, `0c`); `none` for None."""
    if copper is None:
        return "none"
    gold, rest = divmod(copper, 10_000)
    silver, cop = divmod(rest, 100)
    parts = [f"{gold:,}g"] if gold else []
    if silver:
        parts.append(f"{silver}s")
    if cop or not parts:
        parts.append(f"{cop}c")
    return " ".join(parts)


# ─── market sync ─────────────────────────────────────────────────────────────


class MarketSyncRealm(_Out):
    """One realm of one file: what Auctionator's file held (`items`,
    `rows`, and what was skipped: `skipped_items`, `skipped_days`,
    `days_without_high`, counts only; `rounded`, prices floored to copper;
    `unknown_fields`, record fields wowlab does not read; `chunks`, the
    numbered packed parts Auctionator 352 splits a realm into, 0 when it
    does not) and what the sync did to wowlab's book
    for it (`rows_added`, `rows_changed`, `rows_unchanged`, `rows_total`,
    `items_total`). `encoded`: Auctionator had packed the realm's data into
    one string (it does so at logout)."""

    realm: str
    encoded: bool
    items: int
    rows: int
    skipped_items: int
    skipped_days: int
    days_without_high: int
    rounded: int
    unknown_fields: int
    chunks: int
    rows_added: int
    rows_changed: int
    rows_unchanged: int
    rows_total: int
    items_total: int


class MarketSyncFile(_Out):
    """One `Auctionator.lua`: its path in the game version folder, its
    account folder, Auctionator's database version (`db_version`), each
    realm, and `error` (why it could not be read; then `realms` is empty)."""

    file: str
    account: str
    db_version: int | None
    realms: list[MarketSyncRealm]
    error: str | None


class MarketSyncReport(_Out):
    """`wowlab market sync --json`. `store` is the price history file;
    `written` whether this sync wrote it (false when no file gave a row).
    `warnings` are wowlab's own words about what was read."""

    flavor_folder: str
    store: str
    written: bool
    files: list[MarketSyncFile]
    warnings: list[str]
    notes: list[str]


@market_app.command("sync", short_help="Copy Auctionator's prices into your price history.")
@_handled
def market_sync(
    root: RootOpt = None,
    flavor: FlavorOpt = None,
    account: AccountOpt = None,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """Copy the prices the Auctionator addon saved into wowlab's own price
    history, one row per item and day, so days Auctionator drops are kept.
    Reads Auctionator's file and never changes it; writes only wowlab's own
    file in its data folder.

    \f
    JSON: MarketSyncReport."""
    _, chosen, lay = _open(root, flavor)
    only = _select_account(lay, account).folder if account is not None else None
    files = auctionator.auctionator_files(lay.saved_variables(), only)
    store_path = marketstore.default_path()
    store = marketstore.read(store_path)
    out_files: list[MarketSyncFile] = []
    warnings: list[str] = []
    failed: list[str] = []
    changed = False
    for f in files:
        try:
            database = auctionator.read(lay.flavor_path / f.path, root=lay.install_root)
        except (WowlabError, luadata.LuaDataError, OSError) as exc:
            out_files.append(
                MarketSyncFile(
                    file=f.path, account=f.account, db_version=None, realms=[], error=str(exc)
                )
            )
            failed.append(f.path)
            continue
        warnings.extend(f"{f.path}: {w}" for w in database.warnings)
        realms: list[MarketSyncRealm] = []
        for realm in database.realms:
            key = marketstore.BookKey(flavor=chosen.folder, account=f.account, realm=realm.realm)
            if realm.rows:
                store, merged = marketstore.merge(store, key, realm.rows)
                changed = True
                done = merged.model_dump(include={"rows_added", "rows_changed", "rows_unchanged"})
                totals = {"rows_total": merged.rows_total, "items_total": merged.items_total}
            else:
                book = next((b for b in store.books if b.key == key), None)
                held = sum(len(d) for d in book.items.values()) if book else 0
                done = {"rows_added": 0, "rows_changed": 0, "rows_unchanged": held}
                totals = {"rows_total": held, "items_total": len(book.items) if book else 0}
            realms.append(
                MarketSyncRealm(
                    realm=realm.realm,
                    encoded=realm.encoded,
                    items=realm.items,
                    rows=len(realm.rows),
                    skipped_items=realm.skipped_items,
                    skipped_days=realm.skipped_days,
                    days_without_high=realm.days_without_high,
                    rounded=realm.rounded,
                    unknown_fields=realm.unknown_fields,
                    chunks=realm.chunks,
                    **done,
                    **totals,
                )
            )
        out_files.append(
            MarketSyncFile(
                file=f.path,
                account=f.account,
                db_version=database.db_version,
                realms=realms,
                error=None,
            )
        )
    if changed:
        marketstore.write(store, store_path)
    report = MarketSyncReport(
        flavor_folder=chosen.folder,
        store=str(store_path),
        written=changed,
        files=out_files,
        warnings=warnings,
        notes=list(_MARKET_SYNC_NOTES),
    )
    if json_out:
        _emit(report)
    else:
        _say_market_sync(report, notes_out)
    for path in failed:
        _say_err(f"wowlab: {path} could not be read; the other files were synced")
    if failed:
        raise typer.Exit(EXIT_ERROR)


def _market_problems(r: MarketSyncRealm) -> str | None:
    """One line of what was not read as it stood in a realm's data, the
    counts above zero only (the Economy tab writes the same line); None
    when every count is zero."""
    parts = [
        f"{_plural(n, noun)} {what}"
        for n, noun, what in (
            (r.skipped_items, "item", "not read"),
            (r.skipped_days, "day", "not read"),
            (r.days_without_high, "day", "with a low or a count but no high price, left out"),
            (r.rounded, "price", "rounded down to copper"),
            (r.unknown_fields, "record field", "wowlab does not read"),
        )
        if n > 0
    ]
    return f"{r.realm}: " + ", ".join(parts) if parts else None


def _say_market_sync(report: MarketSyncReport, notes_out: bool) -> None:
    if not report.files:
        _say(
            "No Auctionator price data: no account of this game version has an Auctionator.lua. "
            "Scan at the auction house with Auctionator, then log out or type /reload."
        )
    for f in report.files:
        if f.error is not None:
            _say(f"{f.file}: not read: {f.error}")
            continue
        if not f.realms:
            _say(f"{f.file}: no realm's prices in it yet")
        for r in f.realms:
            _say(
                f"{r.realm}: {_plural(r.items, 'item')}, {_plural(r.rows, 'day')} of prices read; "
                f"{r.rows_added} new, {r.rows_changed} merged; "
                f"{_plural(r.rows_total, 'day')} of {_plural(r.items_total, 'item')} kept"
            )
            problems = _market_problems(r)
            if problems is not None:
                _say(problems)
    for warning in report.warnings:
        _say(warning)
    if report.written:
        _say(f"Price history: {report.store}")
    _say_notes(report.notes, notes_out, keep=[report.store])


# ─── market history ──────────────────────────────────────────────────────────


class MarketPoint(_Out):
    """One day of one item: `day` (Auctionator's day number), `date`,
    `low`, `high`, `available` (null with no count), and `move` (`up`,
    `down` or null; see the notes)."""

    day: int
    date: str
    low: int
    high: int
    available: int | None
    move: str | None


class MarketItem(_Out):
    """One item: its Auctionator key, what the key names (`kind`: `item`,
    `pet`, `gear`, `gear_suffix` or `other`), its item number (a pet's
    species for a pet; null for `other`), how many days the store holds
    (`days_kept`), the newest day's `move` and the middle value it was
    compared with (`median`), and the days shown (`points`, oldest first,
    the newest `--days` of them)."""

    key: str
    kind: str
    item_id: int | None
    days_kept: int
    move: str | None
    median: float | None
    points: list[MarketPoint]


class MarketBook(_Out):
    """One book of the store: game version folder, account folder, realm,
    when it was last synced (UTC), its newest day, how many items it holds
    (`items_total`), how many moved on their newest day (`moved_total`), and
    the items shown: the ones named, else those that moved, largest move
    first, at most `--limit`."""

    flavor: str
    account: str
    realm: str
    synced_at: str
    newest_date: str | None
    items_total: int
    moved_total: int
    items: list[MarketItem]


class MarketHistoryReport(_Out):
    """`wowlab market history --json`. `asked`: the item keys or numbers
    named (empty: the items that moved); `not_found`: those no book holds."""

    store: str
    asked: list[str]
    not_found: list[str]
    days: int
    books: list[MarketBook]
    notes: list[str]


def _market_matches(key: str, asked: str) -> bool:
    if key == asked:
        return True
    if asked.isascii() and asked.isdigit():
        kind, item_id = auctionator.key_kind(key)
        return kind in ("item", "gear", "gear_suffix") and item_id == int(asked)
    return False


def _market_item(key: str, days: Sequence[marketstore.Day], shown: int) -> MarketItem:
    kind, item_id = auctionator.key_kind(key)
    moves = marketstore.moves(days)
    newest_move, median = marketstore.move_of(days, len(days) - 1)
    start = max(0, len(days) - shown)
    points = [
        MarketPoint(
            day=d[0],
            date=auctionator.day_date(d[0]).isoformat(),
            low=d[1],
            high=d[2],
            available=d[3],
            move=moves[i],
        )
        for i, d in enumerate(days)
        if i >= start
    ]
    return MarketItem(
        key=key,
        kind=kind,
        item_id=item_id,
        days_kept=len(days),
        move=newest_move,
        median=median,
        points=points,
    )


def _market_size(item: MarketItem) -> float:
    """How large the newest day's move is, for the order."""
    if item.median is None or item.median <= 0 or not item.points:
        return 0.0
    ratio = item.points[-1].low / item.median
    return ratio if ratio >= 1 else (1 / ratio if ratio > 0 else float("inf"))


@market_app.command("history", short_help="Your price history: sudden moves, or items named.")
@_handled
def market_history(
    items: Annotated[
        list[str] | None,
        typer.Argument(
            metavar="[ITEM]...",
            help="Auctionator item keys or item numbers to show. Default: the items whose "
            "newest day was a sudden move.",
            show_default=False,
        ),
    ] = None,
    flavor: Annotated[
        str | None,
        typer.Option("--flavor", help="Only this game version folder's history."),
    ] = None,
    account: Annotated[
        str | None, typer.Option("--account", help="Only this account folder's history.")
    ] = None,
    realm: Annotated[
        str | None,
        typer.Option("--realm", help="Only this realm, as Auctionator names it."),
    ] = None,
    days: Annotated[
        int,
        typer.Option(
            "--days", min=1, max=_MARKET_DAYS_MAX, help="Show at most this many newest days."
        ),
    ] = _MARKET_DAYS_DEFAULT,
    limit: Annotated[
        int,
        typer.Option(
            "--limit",
            min=1,
            max=_MARKET_LIMIT_MAX,
            help="With no item named: show at most this many items per realm.",
        ),
    ] = _MARKET_LIMIT_DEFAULT,
    json_out: JsonOpt = False,
    notes_out: NotesOpt = False,
) -> None:
    """Your price history as wowlab synced it from Auctionator: with no
    item named, the items whose newest day was a sudden move, largest
    first; else the items named. Reads only wowlab's own file.

    \f
    JSON: MarketHistoryReport."""
    asked = list(items or [])
    if len(asked) > _MARKET_ITEMS_MAX:
        raise typer.BadParameter(f"name at most {_MARKET_ITEMS_MAX} items", param_hint="ITEM")
    store_path = marketstore.default_path()
    store = marketstore.read(store_path)
    found: set[str] = set()
    books: list[MarketBook] = []
    for book in store.books:
        k = book.key
        if (flavor, account, realm) != (None, None, None) and (
            (flavor is not None and k.flavor != flavor)
            or (account is not None and k.account != account)
            or (realm is not None and k.realm != realm)
        ):
            continue
        every = [_market_item(key, d, days) for key, d in book.items.items() if d]
        moved = sorted((i for i in every if i.move is not None), key=_market_size, reverse=True)
        if asked:
            shown = []
            for item in every:
                hits = [a for a in asked if _market_matches(item.key, a)]
                if hits:
                    found.update(hits)
                    shown.append(item)
        else:
            shown = moved[:limit]
        newest = max((d[-1][0] for d in book.items.values() if d), default=None)
        books.append(
            MarketBook(
                flavor=k.flavor,
                account=k.account,
                realm=k.realm,
                synced_at=book.synced_at,
                newest_date=auctionator.day_date(newest).isoformat()
                if newest is not None
                else None,
                items_total=len(book.items),
                moved_total=len(moved),
                items=shown,
            )
        )
    report = MarketHistoryReport(
        store=str(store_path),
        asked=asked,
        not_found=[a for a in asked if a not in found],
        days=days,
        books=books,
        notes=list(_MARKET_HISTORY_NOTES),
    )
    if json_out:
        _emit(report)
        return
    _say_market_history(report, notes_out)


def _say_market_history(report: MarketHistoryReport, notes_out: bool) -> None:
    if not report.books:
        _say("No price history yet: run wowlab market sync after Auctionator has scanned.")
    for book in report.books:
        _say(
            f"{book.realm} ({book.flavor}, {book.account}): {_plural(book.items_total, 'item')}, "
            f"newest day {book.newest_date or 'none'}, {book.moved_total} moved on their newest day"
        )
        if not book.items:
            _say(
                "  no item to show" if report.asked else "  no sudden move on any item's newest day"
            )
        for item in book.items:
            move = f", newest day moved {item.move}" if item.move else ""
            _say(f"  {item.key} ({_plural(item.days_kept, 'day')} kept{move})")
            for p in item.points:
                mark = f"  {p.move}" if p.move else ""
                count = "" if p.available is None else f"  {p.available} on sale"
                _say(
                    f"    {p.date}  low {_market_money(p.low)}  high {_market_money(p.high)}{count}{mark}"
                )
    for missing in report.not_found:
        _say(f"Not in the price history: {missing}")
    _say_notes(report.notes, notes_out, keep=[report.store])
