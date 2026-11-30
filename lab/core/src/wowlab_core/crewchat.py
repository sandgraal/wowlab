"""crewchat: the chat the lab-addon's crew book keeps (schema 4, M22-12).

From schema 4 the crew book (`WowLabCrewDB`, `crewbook`) may hold three
more lists, each behind its own in-game switch in `reads`, every one off
until the player turns it on (ADR-0036 term 2, ADR-0040 (3)):

- `whispers`: each whisper the player got (`dir` `in`) or sent (`out`), with
  `at` (`time()`), `who` (the book's player key, as the roster keys a player:
  `Name-Realm`, or `<First>-<Second>` on Forever), `text` and, when the
  client gave it, `guid`;
- `invites`: each group invite the player got, with `at`, `who` and `guid`;
- `trades`: each Trade-channel line that named an item link, with `at` (the
  last time it was said), `first`, `times`, `who`, `text` (each link kept as
  its `[name]`), `items` (each link's item number and name) and `guid`.

`reads.combat` is the switch for reads in combat; nothing is read there yet.

Every value here is other people's text and is hostile input (ADR-0040 (3)).
This module reads it as data (no Lua is run, L3) and keeps an entry only
when it holds to the bounds the addon writes: a key and a text within their
byte limits, with no control character, no `|`, and no bidirectional
embedding, override or isolate; an entry that does not is counted, never
quoted. It writes nothing (L1) and imports no network module.

It also says what a Trade line asks for its items (`asked`): the first
amount of money written after each item, before the next one.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Collection, Iterable
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# The lab-addon's limits (Crew.lua): at most this many of each list in the
# book, and a text or a name of at most this many UTF-8 bytes once cleaned.
MAX_WHISPERS = 1000
MAX_INVITES = 200
MAX_TRADES = 1000
CHAT_MAX_BYTES = 255
KEY_MAX_BYTES = 128
TRADE_MAX_ITEMS = 8
# The largest time read: the last second of the year 9999.
TIME_MAX = 253_402_300_799
ITEM_ID_MAX = 2**31 - 1
TIMES_MAX = 1_000_000_000

Direction = Literal["in", "out"]
Side = Literal["sell", "buy"]

_GUID = re.compile(r"Player-[0-9]+-[0-9A-Fa-f]+\Z")
# The bidirectional embeddings, overrides and isolates (U+202A to U+202E,
# U+2066 to U+2069), which the addon removes: one could reorder a line.
_BIDI = frozenset(chr(c) for c in (*range(0x202A, 0x202F), *range(0x2066, 0x206A)))


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CrewReads(_Model):
    """The book's chat switches (`reads`), each false until turned on."""

    whispers: bool = False
    invites: bool = False
    trade: bool = False
    # Reads in combat: the switch is kept, and nothing is read there yet.
    combat: bool = False


class CrewWhisper(_Model):
    """One whisper the book keeps."""

    at: int
    dir: Direction
    who: str
    text: str
    guid: str | None = None


class CrewInvite(_Model):
    """One group invite the book keeps."""

    at: int
    who: str
    guid: str | None = None


class CrewTradeItem(_Model):
    """One item link of a Trade line: the item's number and its name as the
    link showed it."""

    id: int
    name: str


class CrewTrade(_Model):
    """One Trade-channel line the book keeps: `at` the last time it was
    said, `first` the first, `times` how often (the same line from the same
    player counts once more)."""

    at: int
    first: int | None = None
    times: int = 1
    who: str
    text: str
    items: list[CrewTradeItem] = Field(default_factory=list)
    guid: str | None = None


# The shapes of a name the addon could give no key (`chat_names`), never
# the name: no "-" and no home realm, a space and no "-", more than one "-"
# (a four-part name) or one at an end, as long as the bound, and empty.
NAME_SHAPES = ("bare", "space", "dashes", "long", "empty")


class CrewChat(_Model):
    """What a schema 4 book keeps of chat. `unread`: entries left out
    because they do not hold to the bounds (counted, never quoted);
    `unkeyed`: lines the addon could give no key (`chat_unkeyed`), and
    `names`, how many of each shape (`chat_names`, NAME_SHAPES); `skipped`:
    lines the addon skipped because the game marked a value secret
    (`chat_skipped`)."""

    reads: CrewReads = Field(default_factory=CrewReads)
    whispers: list[CrewWhisper] = Field(default_factory=list)
    invites: list[CrewInvite] = Field(default_factory=list)
    trades: list[CrewTrade] = Field(default_factory=list)
    unread: int = 0
    unkeyed: int | None = None
    names: dict[str, int] = Field(default_factory=dict)
    skipped: int | None = None

    def who_keys(self) -> list[str]:
        """Every player key the lists name, once each, in file order."""
        out: dict[str, None] = {}
        for who in (
            *(w.who for w in self.whispers),
            *(i.who for i in self.invites),
            *(t.who for t in self.trades),
        ):
            out.setdefault(who, None)
        return list(out)


# ─── the bounds ──────────────────────────────────────────────────────────────


def _bytes(text: str) -> int | None:
    try:
        return len(text.encode("utf-8"))
    except UnicodeEncodeError:  # a lone surrogate
        return None


def text_ok(text: object, most: int = CHAT_MAX_BYTES) -> bool:
    """Whether `text` is text the addon could have written: at most `most`
    UTF-8 bytes, with no control character (Unicode Cc), no lone surrogate,
    no `|` and no bidirectional embedding, override or isolate."""
    if not isinstance(text, str):
        return False
    size = _bytes(text)
    if size is None or size > most:
        return False
    return not any(c == "|" or c in _BIDI or unicodedata.category(c) == "Cc" for c in text)


def key_ok(key: object) -> bool:
    """A player key as the addon builds it (`Name-Realm`, or
    `<First>-<Second>` on Forever): non-empty text within
    `KEY_MAX_BYTES` holding a `-` with text after it, under `text_ok`."""
    return (
        isinstance(key, str)
        and text_ok(key, KEY_MAX_BYTES)
        and "-" in key
        and not key.startswith("-")
        and not key.endswith("-")
    )


def _whole(value: object, low: int, high: int) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            return None
        value = int(value)
    if isinstance(value, int) and low <= value <= high:
        return value
    return None


def guid_of(value: object) -> str | None:
    """`value` when it is a player GUID in the client's shape, else None."""
    return value if isinstance(value, str) and _GUID.match(value) else None


_guid = guid_of


def whole(value: object, low: int, high: int) -> int | None:
    """`value` as a whole number within [low, high], else None."""
    return _whole(value, low, high)


def _entries(value: object) -> list[object] | None:
    """A list's entries in order; an empty table may come back as a dict.
    None when it is not a list."""
    if value is None:
        return []
    if isinstance(value, dict):
        if not value:
            return []
        keys = list(value)
        if keys != list(range(1, len(keys) + 1)):
            return None
        return list(value.values())
    if isinstance(value, list):
        return list(value)
    return None


# ─── reading the book's lists ────────────────────────────────────────────────


def _whisper(entry: object) -> CrewWhisper | None:
    if not isinstance(entry, dict):
        return None
    at = _whole(entry.get("at"), 0, TIME_MAX)
    direction = entry.get("dir")
    who, text = entry.get("who"), entry.get("text")
    if at is None or direction not in ("in", "out") or not key_ok(who) or not text_ok(text):
        return None
    assert isinstance(who, str) and isinstance(text, str)
    return CrewWhisper(
        at=at,
        dir="in" if direction == "in" else "out",
        who=who,
        text=text,
        guid=_guid(entry.get("guid")),
    )


def _invite(entry: object) -> CrewInvite | None:
    if not isinstance(entry, dict):
        return None
    at = _whole(entry.get("at"), 0, TIME_MAX)
    who = entry.get("who")
    if at is None or not key_ok(who):
        return None
    assert isinstance(who, str)
    return CrewInvite(at=at, who=who, guid=_guid(entry.get("guid")))


def _items(value: object) -> list[CrewTradeItem] | None:
    entries = _entries(value)
    if entries is None or len(entries) > TRADE_MAX_ITEMS:
        return None
    out: list[CrewTradeItem] = []
    for item in entries:
        if not isinstance(item, dict):
            return None
        number = _whole(item.get("id"), 1, ITEM_ID_MAX)
        name = item.get("name")
        if number is None or not text_ok(name) or not name:
            return None
        assert isinstance(name, str)
        out.append(CrewTradeItem(id=number, name=name))
    return out


def _trade(entry: object) -> CrewTrade | None:
    if not isinstance(entry, dict):
        return None
    at = _whole(entry.get("at"), 0, TIME_MAX)
    who, text = entry.get("who"), entry.get("text")
    items = _items(entry.get("items"))
    times = _whole(entry.get("times", 1), 1, TIMES_MAX)
    first = entry.get("first")
    first_at = None if first is None else _whole(first, 0, TIME_MAX)
    if (
        at is None
        or times is None
        or (first is not None and first_at is None)
        or not key_ok(who)
        or not text_ok(text)
        or not items
    ):
        return None
    assert isinstance(who, str) and isinstance(text, str)
    return CrewTrade(
        at=at,
        first=first_at,
        times=times,
        who=who,
        text=text,
        items=items,
        guid=_guid(entry.get("guid")),
    )


def _reads(value: object) -> CrewReads:
    if not isinstance(value, dict):
        return CrewReads()
    return CrewReads(
        whispers=value.get("whispers") is True,
        invites=value.get("invites") is True,
        trade=value.get("trade") is True,
        combat=value.get("combat") is True,
    )


def read_chat(book: dict[Any, Any]) -> CrewChat:
    """The chat a schema 4 book (`WowLabCrewDB` as loaded) keeps. Never
    refuses the book: a list that is not a list, and an entry out of
    bounds, are counted in `unread`; at most the addon's limit of each list
    is read (the newest)."""
    unread = 0
    lists: dict[str, list[Any]] = {}
    readers = (
        ("whispers", _whisper, MAX_WHISPERS),
        ("invites", _invite, MAX_INVITES),
        ("trades", _trade, MAX_TRADES),
    )
    for name, reader, most in readers:
        entries = _entries(book.get(name))
        if entries is None:
            unread += 1
            lists[name] = []
            continue
        if len(entries) > most:
            unread += len(entries) - most
            entries = entries[-most:]
        kept = []
        for entry in entries:
            read = reader(entry)
            if read is None:
                unread += 1
            else:
                kept.append(read)
        lists[name] = kept
    unkeyed = _whole(book.get("chat_unkeyed"), 0, 2**53)
    shapes = book.get("chat_names")
    names: dict[str, int] = {}
    if isinstance(shapes, dict):
        for shape in NAME_SHAPES:
            count = _whole(shapes.get(shape), 1, 2**53)
            if count is not None:
                names[shape] = count
    return CrewChat(
        reads=_reads(book.get("reads")),
        unread=unread,
        unkeyed=unkeyed,
        names=names,
        skipped=_whole(book.get("chat_skipped"), 0, 2**53),
        **lists,
    )


def not_kept_lines(chat: CrewChat | None) -> list[str]:
    """What the book says of the chat lines it did not keep, in the
    player's words: the lines whose sender's name gave no key, by shape
    (never the name), and the lines the game marked secret."""
    if chat is None:
        return []
    out: list[str] = []
    if chat.unkeyed:
        words = {
            "bare": "a name with no realm or second name",
            "space": "a name with a space",
            "dashes": "a name with more than one -",
            "long": "a name too long",
            "empty": "no name",
        }
        shapes = ", ".join(f"{words[k]} {n:,}" for k, n in chat.names.items())
        lines = "chat line was" if chat.unkeyed == 1 else "chat lines were"
        out.append(
            f"{chat.unkeyed:,} {lines} not kept: the sender's name gave no key the crew book "
            "can match yet" + (f" ({shapes})" if shapes else "") + "."
        )
    if chat.skipped:
        lines = "chat line was" if chat.skipped == 1 else "chat lines were"
        out.append(f"{chat.skipped:,} {lines} not kept: the game marked a value secret.")
    return out


# ─── a name in a text (for a forget) ─────────────────────────────────────────

# What a typed name leaves out when compared (`crewbook.fold`): spaces and
# the two apostrophes; and, for a forget (M22-12 fix round 1), every Unicode
# format character (Cf: a zero-width joiner, a soft hyphen, a mark), each
# character taken in its compatibility form (NFKC: a fullwidth letter as the
# letter) and every dash (Pd: a non-breaking hyphen) as `-`, so an invisible
# or look-alike character cannot keep a name out of reach.
_IGNORED = frozenset(" '" + chr(0x2019))


def _fold_char(c: str) -> str:
    if c in _IGNORED or unicodedata.category(c) == "Cf":
        return ""
    out = []
    for n in unicodedata.normalize("NFKC", c):
        if n in _IGNORED or unicodedata.category(n) == "Cf":
            continue
        out.append("-" if unicodedata.category(n) == "Pd" else n.casefold())
    return "".join(out)


def name_fold(text: str) -> str:
    """`text` as a forget compares a name in it (`names`). Plain ASCII text
    has no format character, no compatibility form and no dash but `-`, so
    it is only case-folded without its spaces and apostrophes, at C speed
    (fix round 2: the per-character loop cost a forget 8 s at the limits)."""
    if text.isascii():
        return text.casefold().replace(" ", "").replace("'", "")
    return "".join(_fold_char(c) for c in unicodedata.normalize("NFC", text))


def _folded(text: str) -> tuple[str, list[int]]:
    t = unicodedata.normalize("NFC", text)
    chars: list[str] = []
    owner: list[int] = []
    for i, c in enumerate(t):
        for f in _fold_char(c):
            chars.append(f)
            owner.append(i)
    return "".join(chars), owner


def _word_char(c: str) -> bool:
    return unicodedata.category(c)[0] in ("L", "N")


def names(text: str, keys: Iterable[str]) -> bool:
    """Whether any of `keys` is in `text`, folded as typed names are, with
    no letter or digit directly before or after it: as a forget looks for
    a name (`crewedit.names_left`)."""
    wanted = [w for w in (name_fold(k) for k in keys) if w]
    if not any(w in name_fold(text) for w in wanted):
        return False  # the cheap test first: most texts hold no form of a name
    hay, owner = _folded(text)
    t = unicodedata.normalize("NFC", text)
    for key in keys:
        want, _ = _folded(key)
        if not want:
            continue
        at = hay.find(want)
        while at >= 0:
            first, last = owner[at], owner[at + len(want) - 1]
            before = t[first - 1] if first > 0 else ""
            after = t[last + 1] if last + 1 < len(t) else ""
            if not (before and _word_char(before)) and not (after and _word_char(after)):
                return True
            at = hay.find(want, at + 1)
    return False


def held_by(entry: dict[Any, Any], keys: Collection[str]) -> bool:
    """Whether a loaded chat entry is a forgotten player's: its `who` is
    one of `keys`, or its text names one of them."""
    who, text = entry.get("who"), entry.get("text")
    if isinstance(who, str) and who in keys:
        return True
    return isinstance(text, str) and names(text, keys)


# ─── what a Trade line asks ──────────────────────────────────────────────────

# An amount of money as players write it: a number with a unit (`50g`,
# `1.5k`, `20 gold`, `5s`), and the gold-silver-copper run (`5g50s`).
_MONEY = re.compile(
    r"(?<![0-9.,])([0-9]{1,9}(?:[.,][0-9]{1,2})?)\s*(k|g|gold|s|silver|c|copper)(?![a-z])",
    re.IGNORECASE | re.ASCII,
)
_UNIT = {"k": 10_000_000, "g": 10_000, "gold": 10_000, "s": 100, "silver": 100}
_SELL = re.compile(r"\b(wts|selling|sell)\b", re.IGNORECASE)
_BUY = re.compile(r"\b(wtb|buying|buy|lf)\b", re.IGNORECASE)
# The most an asked price may be: a million gold, in copper.
PRICE_MAX = 10_000_000_000


class Asked(_Model):
    """What a Trade line asks for one item: the price in copper and as it
    was written, or None when the line names none after the item."""

    item_id: int
    item_name: str
    copper: int | None = None
    written: str | None = None


def _copper(number: str, unit: str) -> int | None:
    scale = _UNIT.get(unit.lower(), 1)
    try:
        value = float(number.replace(",", "."))
    except ValueError:
        return None
    copper = round(value * scale)
    return copper if 0 < copper <= PRICE_MAX else None


def _money_runs(text: str) -> list[tuple[int, int, int, str]]:
    """Each amount of money in `text`: (start, end, copper, as written).
    Adjacent gold, silver and copper parts (`5g 50s`) are one amount."""
    runs: list[tuple[int, int, int, str]] = []
    for m in _MONEY.finditer(text):
        copper = _copper(m.group(1), m.group(2))
        if copper is None:
            continue
        if runs and text[runs[-1][1] : m.start()].strip() == "":
            start, _, total, _ = runs[-1]
            joined = total + copper
            if joined <= PRICE_MAX:
                runs[-1] = (start, m.end(), joined, text[start : m.end()])
                continue
        runs.append((m.start(), m.end(), copper, m.group(0)))
    return runs


def side(text: str) -> Side | None:
    """`sell` for a line that says WTS or selling, `buy` for WTB, buying or
    LF; None when it says neither (or both)."""
    sells, buys = bool(_SELL.search(text)), bool(_BUY.search(text))
    if sells == buys:
        return None
    return "sell" if sells else "buy"


def asked(text: str, items: list[CrewTradeItem]) -> list[Asked]:
    """What `text` asks for each of its `items`: the first amount after the
    item's `[name]` and before the next item's; for a line with one item
    and no amount after it, the one amount before it, if there is exactly
    one."""
    runs = _money_runs(text)
    spots: list[int | None] = []
    seek = 0
    for item in items:
        at = text.find(f"[{item.name}]", seek)
        spots.append(None if at < 0 else at)
        if at >= 0:
            seek = at + len(item.name) + 2
    out: list[Asked] = []
    for i, item in enumerate(items):
        spot = spots[i]
        found: tuple[int, int, int, str] | None = None
        if spot is not None:
            end = spot + len(item.name) + 2
            later = [s for s in spots[i + 1 :] if s is not None]
            stop = later[0] if later else len(text)
            found = next((r for r in runs if end <= r[0] < stop), None)
            if found is None and len(items) == 1:
                before = [r for r in runs if r[1] <= spot]
                found = before[0] if len(before) == 1 and len(runs) == 1 else None
        out.append(
            Asked(
                item_id=item.id,
                item_name=item.name,
                copper=found[2] if found else None,
                written=found[3] if found else None,
            )
        )
    return out


def money_words(copper: int) -> str:
    """A price as the game writes money: `12g 50s`, `75s`, `3c`."""
    gold, rest = divmod(copper, 10_000)
    silver, cop = divmod(rest, 100)
    parts = []
    if gold:
        parts.append(f"{gold:,}g")
    if silver:
        parts.append(f"{silver}s")
    if cop or not parts:
        parts.append(f"{cop}c")
    return " ".join(parts)
