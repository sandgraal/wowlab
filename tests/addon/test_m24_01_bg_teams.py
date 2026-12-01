"""M24-01: the crew book keeps both teams of a Forever battleground.

On Forever a scoreboard row's `name` has no `-` and
`GetNormalizedRealmName()` gives an empty string (the owner's Arathi Basin
of 2026-11-30), so up to M24-01 `recordMatch` counted every row but the
player's own as `rows_unkeyed` and kept empty `team` and `foes`. Such a row
is now keyed by its GUID: the book's player with that `guid` first, else
`GetPlayerInfoByGUID`'s sixth value split at its one space.

Nothing here runs Lua (L3). Two halves, as in test_m21_11_api_fixes.py:

1. Source pins. The two new functions and the changed lines of
   `recordMatch` are pinned token for token, so an edit fails here until the
   pin and the model below change with it.
2. A stub client. The pinned code has a line-for-line Python model, and a
   stub stands in for the game and the book: the rows, the book's players,
   and what `GetPlayerInfoByGUID` gives for each GUID. Each case the ticket
   names is played through the model.

What the real client gives is [verify] until a battleground on Forever is
played with this code (M24-O1): that a row's `guid` is the player's GUID,
and that `GetPlayerInfoByGUID` names a scoreboard player.

CONSTRUCTED INPUT: every name, GUID and stub value below is invented.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
import test_lab_addon as g

CREW = g.ADDON / "Crew.lua"
UNKNOWNOBJECT = "Unknown"
SECRET = object()

# ─── 1. pins ────────────────────────────────────────────────────────────────

KEYS_BY_GUID = (
    "function keysByGuid ( ) if not crewOn ( ) then return end "
    "if crewBlocked ( ) then return end local byGuid = { } "
    "for key , entry in pairs ( WowLabCrewDB . players ) do "
    'if type ( key ) == "string" and type ( entry ) == "table" and '
    'type ( entry . guid ) == "string" then '
    "if byGuid [ entry . guid ] == nil then byGuid [ entry . guid ] = ns . String ( key ) "
    "else byGuid [ entry . guid ] = false end end end return byGuid end"
)
_BLANKS = " \t\n\r\x0b\x0c"  # as the renderer gives the Lua escapes
_SPLIT_LUA = f'"^([^{_BLANKS}%-]+) ([^{_BLANKS}%-]+)$"'
OWN_SECOND_PART = (
    "function ownSecondPart ( ) if not crewOn ( ) then return end "
    "if crewBlocked ( ) then return end "
    'if type ( UnitGUID ) ~= "function" or type ( GetPlayerInfoByGUID ) ~= "function" then '
    "return nil end "
    'local own = UnitGUID ( "player" ) '
    'if not secret ( own ) and type ( own ) == "string" and '
    'string . find ( own , "^Player%-" ) ~= nil then '
    "local _ , _ , _ , _ , _ , ownName = GetPlayerInfoByGUID ( own ) "
    'if not secret ( ownName ) and type ( ownName ) == "string" then '
    f"local _ , ownSecond = string . match ( ownName , {_SPLIT_LUA} ) "
    'if type ( ownSecond ) == "string" then return ownSecond end end end return nil end'
)
ROW_KEY_BY_GUID = (
    "function rowKeyByGuid ( guid , rowName ) if not crewOn ( ) then return end "
    "if crewBlocked ( ) then return end "
    'if type ( guid ) ~= "string" or string . find ( guid , "^Player%-" ) == nil then '
    "return nil end "
    'if type ( rowName ) ~= "string" then return nil end local key = nil '
    'if type ( GetPlayerInfoByGUID ) == "function" then '
    "local _ , _ , _ , _ , _ , name , realm = GetPlayerInfoByGUID ( guid ) "
    "if secret ( name ) or secret ( realm ) then addSkipped ( ) end "
    "if not secret ( name ) and not secret ( realm ) and "
    'type ( name ) == "string" and name ~= UNKNOWNOBJECT and '
    '( realm == nil or realm == "" ) then '
    f"local first , second = string . match ( name , {_SPLIT_LUA} ) "
    'if type ( first ) == "string" and type ( second ) == "string" then '
    'key = first .. "-" .. second end end end '
    "if key == nil then if guidKeys == nil then guidKeys = keysByGuid ( ) end "
    'if type ( guidKeys ) == "table" and type ( guidKeys [ guid ] ) == "string" then '
    "local known = ns . String ( guidKeys [ guid ] ) "
    'local _ , knownSecond = string . match ( known , "^([^%-]+)%-(.+)$" ) '
    "local ownSecond = ownSecondPart ( ) "
    'if type ( knownSecond ) == "string" and type ( ownSecond ) == "string" and '
    "knownSecond ~= ownSecond then key = known end end end "
    'if type ( key ) ~= "string" then return nil end '
    'local keyFirst , keySecond = string . match ( key , "^([^%-]+)%-(.+)$" ) '
    'if type ( keyFirst ) ~= "string" or type ( keySecond ) ~= "string" then '
    "return nil end "
    'if rowName == keyFirst or rowName == keyFirst .. " " .. keySecond then '
    "return key end return nil end"
)
ROW_LOOP = (
    "local unkeyed = 0 guidKeys = nil for i = 1 , # rows do "
    "local score = rows [ i ] local name = score . name local key = nil "
    "local ownGuid = mine ~= nil and score . guid == mine "
    'if type ( name ) == "string" and name ~= "" and name ~= UNKNOWNOBJECT then '
    'if string . find ( name , "-" , 1 , true ) ~= nil then key = name '
    'elseif home ~= nil then key = name .. "-" .. home '
    "elseif not ownGuid then if mine ~= nil then key = rowKeyByGuid ( score . guid , name ) "
    "end if key == nil then unkeyed = unkeyed + 1 end end end "
    "local isOwn = ( ownKey ~= nil and key == ownKey ) or ownGuid "
    "if isOwn then key = nil ownAt = i end keys [ i ] = ns . String ( key ) "
    'if type ( score . guid ) == "string" then resolveSeen [ score . guid ] = true end end '
    "guidKeys = nil local ownSide = nil"
)
GUID_KEYS_DECL = "local guidKeys = nil"


def pin_problems(crew: Path = CREW) -> list[str]:
    """Why Crew.lua (or an edited copy) is not the pinned M24-01 code."""
    problems: list[str] = []
    flow = g._Flow(crew, g._tokens(crew))
    text = g._render(flow.tokens)
    for label, pin in (
        ("keysByGuid", KEYS_BY_GUID),
        ("ownSecondPart", OWN_SECOND_PART),
        ("rowKeyByGuid", ROW_KEY_BY_GUID),
    ):
        if g._body(flow, label) != pin:
            problems.append(f"Crew.lua: {label} is not the pinned one")
    if text.count(ROW_LOOP) != 1 or ROW_LOOP not in g._body(flow, "recordMatch"):
        problems.append("Crew.lua: recordMatch does not key its rows as pinned")
    # Each reached only where pinned: keysByGuid from rowKeyByGuid, and
    # rowKeyByGuid from recordMatch's row loop.
    if (
        text.count("keysByGuid ( )") != 2
        or text.count("ownSecondPart ( )") != 2
        or text.count("rowKeyByGuid ( ") != 2
    ):
        problems.append("Crew.lua: the GUID keys are reached other than from the match pass")
    # The session table: declared once, written only in the two places.
    if text.count(GUID_KEYS_DECL) != 1:
        problems.append("Crew.lua: guidKeys is not declared once")
    if len(re.findall(r"(?<![\w.])guidKeys(?: \[ [^]]* \])? = (?!=)", text)) != 4:
        problems.append("Crew.lua: guidKeys is written other than where pinned")
    if "WowLabCrewDB . guidKeys" in text or "WowLabCrewDB . byGuid" in text:
        problems.append("Crew.lua: the GUID index is stored in the book")
    # GetPlayerInfoByGUID: resolveNames' ask, the row's and the owner's own.
    if (
        text.count("GetPlayerInfoByGUID ( guid )") != 2
        or text.count("GetPlayerInfoByGUID ( own )") != 1
        or text.count("GetPlayerInfoByGUID (") != 3
    ):
        problems.append("Crew.lua: GetPlayerInfoByGUID is asked other than where pinned")
    # M21-11's rule: the owner's own second name is never read in Crew.lua.
    if "UnitFullName" in text:
        problems.append("Crew.lua: UnitFullName is asked")
    return problems


def test_m24_01_the_changes_are_the_pinned_ones() -> None:
    assert pin_problems() == []


def test_m24_01_the_real_file_keeps_crew_lua_s_own_rules() -> None:
    """The new call sits behind the on and combat tests, is the whole value
    of a local, and its value is secret-tested before use; no parameter is
    indexed (the GUID index is a file local, not an argument)."""
    assert g._crew_problems(CREW, CREW.read_text(encoding="utf-8")) == []


_EDITS = {
    # Source text, matched as written (it holds Lua escapes).
    "two-spaces-allowed": (
        r'"^([^ \t\n\r\v\f%-]+) ([^ \t\n\r\v\f%-]+)$"',
        r'"^(%S+) (.+)$"',
    ),
    # Rendered (space-joined) fragments, matched over any layout.
    "no-space-allowed": (
        'if type ( first ) == "string" and type ( second ) == "string" then',
        'if type ( first ) == "string" then',
    ),
    "book-skipped": (
        "if guidKeys == nil then",
        "if false then",
    ),
    "still-unkeyed": (
        "if mine ~= nil then key = rowKeyByGuid",
        "if mine ~= nil then key = nil and rowKeyByGuid",
    ),
    "own-guid-unchecked": (
        "if mine ~= nil then key = rowKeyByGuid",
        "if true then key = rowKeyByGuid",
    ),
    "realm-ignored": ('( realm == nil or realm == "" )', "true"),
    "row-name-unchecked": ("if rowName == keyFirst or", "if true or"),
    "own-second-unchecked": ("knownSecond ~= ownSecond then", "true then"),
    "book-first": ("if key == nil then if guidKeys", "if true then if guidKeys"),
    "index-kept": ("guidKeys = nil local ownSide", "local ownSide"),
}


def _source_form(rendered: str) -> str:
    """A rendered (space-joined) fragment as a regex over the source."""
    parts = [re.escape(p) for p in rendered.split(" ")]
    return r"\s*".join(parts)


@pytest.mark.parametrize("tag", sorted(_EDITS), ids=[f"constructed-{t}" for t in sorted(_EDITS)])
def test_m24_01_constructed_edits_fail_the_pins(tag: str, tmp_path: Path) -> None:
    old, new = _EDITS[tag]
    source = CREW.read_text(encoding="utf-8")
    if old in source:
        edited, count = source.replace(old, new, 1), 1
    else:
        edited, count = re.subn(_source_form(old), lambda _m: new, source, count=1)
    assert count == 1, tag
    copy = tmp_path / "Crew.lua"
    copy.write_text(edited, encoding="utf-8")
    assert pin_problems(copy) != []


# ─── 2. the model and the stub client ───────────────────────────────────────


ME = "Player-1-FFFFFFFF"


@dataclass
class Client:
    """The game and the book as the match pass sees them. `info` maps a
    GUID to GetPlayerInfoByGUID's sixth value, or to its (sixth, seventh)
    values; a bare sixth value comes with a nil seventh."""

    rows: list[dict[str, Any]]
    mine: str | None = ME  # UnitGUID("player"); None when nil, empty or secret
    home: str | None = None  # homeRealm(): None on Forever
    players: dict[str, dict[str, Any]] = field(default_factory=dict)
    info: dict[Any, Any] = field(default_factory=dict)
    has_info: bool = True  # GetPlayerInfoByGUID exists
    asked: list[str] = field(default_factory=list)
    index_built: int = 0
    skipped: int = 0


def keys_by_guid(c: Client) -> dict[str, str | bool]:
    c.index_built += 1
    by_guid: dict[str, str | bool] = {}
    for key, entry in c.players.items():
        if isinstance(key, str) and isinstance(entry, dict) and isinstance(entry.get("guid"), str):
            if entry["guid"] not in by_guid:
                by_guid[entry["guid"]] = key
            else:
                by_guid[entry["guid"]] = False
    return by_guid


# The Lua pattern's listed blanks (space, \t, \n, \r, \v, \f) and `-`; not
# Python's \s, which also takes Unicode spaces the Lua list does not.
# fullmatch, and DOTALL for `.`, as Lua's `^...$` and `.` behave: Python's
# `$` would also match before a final newline.
_SPLIT = re.compile(r"([^ \t\n\r\x0b\x0c\-]+) ([^ \t\n\r\x0b\x0c\-]+)")
_KEY = re.compile(r"([^\-]+)-(.+)", re.DOTALL)


def _info(c: Client, guid: str) -> tuple[Any, Any]:
    c.asked.append(guid)
    answer = c.info.get(guid)
    return answer if isinstance(answer, tuple) else (answer, None)


def own_second_part(c: Client) -> str | None:
    """ownSecondPart: UnitGUID("player") (here `mine`), then the sixth value
    the game gives for it, split as a row's name is."""
    if not c.has_info or not isinstance(c.mine, str) or not c.mine.startswith("Player-"):
        return None
    name, _ = _info(c, c.mine)
    if isinstance(name, str):
        m = _SPLIT.fullmatch(name)
        if m:
            return m.group(2)
    return None


def row_key_by_guid(c: Client, guid: Any, row_name: Any, cache: dict[str, Any]) -> str | None:
    if not isinstance(guid, str) or not guid.startswith("Player-"):
        return None
    if not isinstance(row_name, str):
        return None
    key = None
    if c.has_info:
        name, realm = _info(c, guid)
        if name is SECRET or realm is SECRET:
            c.skipped += 1
        elif isinstance(name, str) and name != UNKNOWNOBJECT and realm in (None, ""):
            m = _SPLIT.fullmatch(name)
            if m:
                key = f"{m.group(1)}-{m.group(2)}"
    if key is None:
        if cache.get("keys") is None:
            cache["keys"] = keys_by_guid(c)
        known = cache["keys"].get(guid)
        if isinstance(known, str):
            m = _KEY.fullmatch(known)
            own = own_second_part(c)
            if m and isinstance(own, str) and m.group(2) != own:
                key = known
    if not isinstance(key, str):
        return None
    m = _KEY.fullmatch(key)
    if not m:
        return None
    if row_name in (m.group(1), f"{m.group(1)} {m.group(2)}"):
        return key
    return None


def match_keys(c: Client) -> tuple[list[str | None], int | None]:
    """recordMatch's row keys and `rows_unkeyed` (None when none)."""
    keys: list[str | None] = []
    unkeyed = 0
    cache: dict[str, Any] = {}
    for row in c.rows:
        name = row.get("name")
        key = None
        own_guid = c.mine is not None and row.get("guid") == c.mine
        if isinstance(name, str) and name not in ("", UNKNOWNOBJECT):
            if "-" in name:
                key = name
            elif c.home is not None:
                key = f"{name}-{c.home}"
            elif not own_guid:
                if c.mine is not None:
                    key = row_key_by_guid(c, row.get("guid"), name, cache)
                if key is None:
                    unkeyed += 1
        # ownKey (UnitName("player")-home) is left out here: every case
        # with a home realm has no row of the player's own name.
        if own_guid:
            key = None
        keys.append(key)
    return keys, (unkeyed if unkeyed > 0 else None)


def sides(c: Client, keys: list[str | None]) -> tuple[list[str], list[str]]:
    """`team` and `foes` as recordMatch splits them (not a shuffle)."""
    own_side = next((r["faction"] for r in c.rows if r.get("guid") == c.mine), None)
    team: list[str] = []
    foes: list[str] = []
    for key, row in zip(keys, c.rows, strict=True):
        side = row.get("faction")
        if key is not None and side is not None:
            (team if side == own_side else foes).append(key)
    return team, foes


def _row(name: str, guid: str, faction: int = 0) -> dict[str, Any]:
    return {"name": name, "guid": guid, "faction": faction}


def test_m24_01_the_client_s_name_comes_before_the_book() -> None:
    """Code review round 1: the game's name for the GUID is taken first, so
    a renamed player gets the name they have now."""
    c = Client(
        rows=[_row("Me", ME), _row("Tay", "Player-1-0000000B")],
        players={"Tay-Oldname": {"guid": "Player-1-0000000B", "met": 3}},
        info={ME: "Me Second", "Player-1-0000000B": "Tay Soulrend"},
    )
    assert match_keys(c) == ([None, "Tay-Soulrend"], None)
    assert c.index_built == 0


def test_m24_01_a_row_the_client_cannot_name_is_keyed_by_the_book() -> None:
    c = Client(
        rows=[_row("Me", ME), _row("Tay", "Player-1-0000000B")],
        players={"Tay-Soulrend": {"guid": "Player-1-0000000B", "met": 3}},
        info={ME: "Me Second"},
    )
    assert match_keys(c) == ([None, "Tay-Soulrend"], None)
    assert c.asked == ["Player-1-0000000B", ME]


@pytest.mark.parametrize(
    "own",
    [None, "Me", SECRET, "Me Second Third"],
    ids=[
        "constructed-nil",
        "constructed-no-second",
        "constructed-secret",
        "constructed-two-spaces",
    ],
)
def test_m24_01_without_the_owner_s_second_part_the_book_is_not_taken(own: Any) -> None:
    c = Client(
        rows=[_row("Me", ME), _row("Tay", "Player-1-0000000B")],
        players={"Tay-Soulrend": {"guid": "Player-1-0000000B"}},
        info={ME: own},
    )
    assert match_keys(c) == ([None, None], 1)


def test_m24_01_a_row_not_in_the_book_is_keyed_by_the_client() -> None:
    c = Client(
        rows=[_row("Me", ME), _row("Tay", "Player-1-0000000B")],
        mine=ME,
        info={"Player-1-0000000B": "Tay Soulrend"},
    )
    assert match_keys(c) == ([None, "Tay-Soulrend"], None)
    assert c.asked == ["Player-1-0000000B"]


@pytest.mark.parametrize(
    "answer",
    [
        "Tay",  # no space
        "Tay Soul Rend",  # two spaces
        "Tay  Soulrend",  # two spaces together
        " Tay",  # a space and nothing before it
        "Tay ",
        "Tay\tSoulrend",  # another blank
        "Tay-Realm Soulrend",  # a dash
        "Tay Soulrend\n",  # a final newline (Lua's `$` is the end)
        "",
        UNKNOWNOBJECT,
        None,
        22,
    ],
    ids=[
        "constructed-no-space",
        "constructed-two-spaces",
        "constructed-double-space",
        "constructed-leading-space",
        "constructed-trailing-space",
        "constructed-tab",
        "constructed-dash",
        "constructed-final-newline",
        "constructed-empty",
        "constructed-unknown",
        "constructed-nil",
        "constructed-number",
    ],
)
def test_m24_01_a_name_not_of_two_parts_leaves_the_row_unkeyed(answer: Any) -> None:
    c = Client(
        rows=[_row("Me", ME), _row("Tay", "Player-1-0000000B")],
        mine=ME,
        info={"Player-1-0000000B": answer},
    )
    assert match_keys(c) == ([None, None], 1)
    assert c.skipped == 0


def test_m24_01_a_secret_name_is_a_skip_and_unkeyed() -> None:
    c = Client(rows=[_row("Tay", "Player-1-0000000B")], info={"Player-1-0000000B": SECRET})
    assert match_keys(c) == ([None], 1)
    assert c.skipped == 1


def test_m24_01_no_client_call_leaves_the_row_unkeyed() -> None:
    c = Client(rows=[_row("Tay", "Player-1-0000000B")], has_info=False)
    assert match_keys(c) == ([None], 1)


@pytest.mark.parametrize(
    "guid",
    [None, "", "Creature-0-1-2-3-4-5", 7],
    ids=["constructed-none", "constructed-empty", "constructed-not-a-player", "constructed-number"],
)
def test_m24_01_a_row_without_a_player_guid_is_not_asked(guid: Any) -> None:
    c = Client(rows=[{"name": "Tay", "guid": guid, "faction": 0}], info={guid: "Tay Soulrend"})
    assert match_keys(c) == ([None], 1)
    assert c.asked == [] and c.index_built == 0


def test_m24_01_the_player_s_own_row_is_left_out_and_never_looked_up() -> None:
    c = Client(
        rows=[_row("Me", ME), _row("Tay", "Player-1-0000000B")],
        mine=ME,
        players={"Me-Second": {"guid": ME}},
        info={ME: "Me Second", "Player-1-0000000B": "Tay Soulrend"},
    )
    assert match_keys(c) == ([None, "Tay-Soulrend"], None)
    assert ME not in c.asked


@pytest.mark.parametrize(
    ("answer", "key"),
    [("Tay Soulrend", "Tay-Soulrend"), (None, None)],
    ids=["constructed-client-answers", "constructed-client-silent"],
)
def test_m24_01_a_row_is_never_keyed_by_the_owner_s_second_name(
    answer: Any, key: str | None
) -> None:
    """M21-11's rule, and code review round 1: from M20-17 to M21-11 the
    addon keyed a player with no realm `<name>-<the owner's second name>`
    and kept their GUID, so a book may hold `Tay-Rizzen` for Tay's GUID when
    the owner is "Me Rizzen". The game's name wins when it gives one; when it
    gives none, that book key is refused and the row is counted."""
    guid = "Player-1-0000000B"
    c = Client(
        rows=[_row("Me", ME), _row("Tay", guid)],
        players={"Tay-Rizzen": {"guid": guid}},
        info={ME: "Me Rizzen", guid: answer},
    )
    keys, unkeyed = match_keys(c)
    assert keys == [None, key]
    assert unkeyed == (None if key else 1)
    assert "Tay-Rizzen" not in keys


def test_m24_01_a_guid_two_players_share_is_not_taken_from_the_book() -> None:
    guid = "Player-1-0000000B"
    players = {"Tay-Old": {"guid": guid}, "Tay-Soulrend": {"guid": guid}}
    answers = Client(
        rows=[_row("Tay", guid)], players=players, info={ME: "Me Second", guid: "Tay Soulrend"}
    )
    assert match_keys(answers) == (["Tay-Soulrend"], None)
    silent = Client(rows=[_row("Tay", guid)], players=players, info={ME: "Me Second"})
    assert match_keys(silent) == ([None], 1)


def test_m24_01_the_book_index_is_built_once_a_pass() -> None:
    c = Client(
        rows=[_row(f"P{i}", f"Player-1-{i:08X}") for i in range(5)],
        players={f"P{i}-Second": {"guid": f"Player-1-{i:08X}"} for i in range(5)},
        info={ME: "Me Own"},
    )
    assert match_keys(c)[0] == [f"P{i}-Second" for i in range(5)]
    assert c.index_built == 1


def test_m24_01_dashed_names_and_a_home_realm_are_keyed_as_before() -> None:
    dashed = Client(
        rows=[_row("Tay-Other", "Player-1-0000000B")], info={"Player-1-0000000B": "X Y"}
    )
    assert match_keys(dashed) == (["Tay-Other"], None)
    homed = Client(
        rows=[_row("Tay", "Player-1-0000000B")], home="Home", info={"Player-1-0000000B": "X Y"}
    )
    assert match_keys(homed) == (["Tay-Home"], None)
    assert dashed.asked == [] and homed.asked == [] and dashed.index_built == 0


def test_m24_01_a_forever_scoreboard_keeps_both_teams() -> None:
    """A 30-row board shaped as the owner's Arathi Basin of 2026-11-30: no
    name with a `-`, no home realm; 15 a side; some players in the book,
    most named by the client, two the client gives no name."""
    rows = [_row("Me", ME, 0)]
    players: dict[str, dict[str, Any]] = {}
    info: dict[str, Any] = {}
    for i in range(1, 30):
        guid = f"Player-1-{i:08X}"
        rows.append(_row(f"P{i}", guid, 0 if i < 15 else 1))
        if i % 5 == 0:
            players[f"P{i}-Book"] = {"guid": guid}
        elif i in (7, 22):
            info[guid] = f"P{i}"  # no second part
        else:
            info[guid] = f"P{i} Second"
    info[ME] = "Me Own"
    c = Client(rows=rows, mine=ME, players=players, info=info)
    keys, unkeyed = match_keys(c)
    assert unkeyed == 2
    team, foes = sides(c, keys)
    assert len(team) == 13 and len(foes) == 14
    assert "P5-Book" in team and "P20-Book" in foes
    assert "P1-Second" in team and "P29-Second" in foes
    assert all(k is None or k.count("-") == 1 for k in keys)


def test_m24_01_without_the_own_guid_no_row_is_keyed_by_guid() -> None:
    """Review round 1: UnitGUID("player") nil, empty or secret leaves `mine`
    nil; on Forever the own row cannot then be told from the others, so no
    row takes the GUID path and the owner is never recorded as a teammate
    or foe under their own second name. Each row is counted, as before."""
    c = Client(
        rows=[_row("Me", "Player-1-0000000A"), _row("Tay", "Player-1-0000000B")],
        mine=None,
        players={"Tay-Soulrend": {"guid": "Player-1-0000000B"}},
        info={"Player-1-0000000A": "Me Second", "Player-1-0000000B": "Tay Soulrend"},
    )
    assert match_keys(c) == ([None, None], 2)
    assert c.asked == [] and c.index_built == 0


@pytest.mark.parametrize(
    ("realm", "key"),
    [(None, "Tay-Soulrend"), ("", "Tay-Soulrend"), ("Some Realm", None), (0, None)],
    ids=["constructed-nil", "constructed-empty", "constructed-a-realm", "constructed-number"],
)
def test_m24_01_a_seventh_value_with_a_realm_leaves_the_row_unkeyed(
    realm: Any, key: str | None
) -> None:
    c = Client(
        rows=[_row("Me", ME), _row("Tay", "Player-1-0000000B")],
        info={"Player-1-0000000B": ("Tay Soulrend", realm)},
    )
    assert match_keys(c) == ([None, key], None if key else 1)


def test_m24_01_a_secret_seventh_value_is_a_skip_and_unkeyed() -> None:
    c = Client(
        rows=[_row("Tay", "Player-1-0000000B")],
        info={"Player-1-0000000B": ("Tay Soulrend", SECRET)},
    )
    assert match_keys(c) == ([None], 1)
    assert c.skipped == 1


@pytest.mark.parametrize(
    ("row_name", "key"),
    [
        ("Tay", "Tay-Soulrend"),  # the first name alone
        ("Tay Soulrend", "Tay-Soulrend"),  # the whole name
        ("Rizz", None),  # another player's name
        ("Soulrend", None),  # the second part alone
        ("TaySoulrend", None),
    ],
    ids=[
        "constructed-first",
        "constructed-whole",
        "constructed-other",
        "constructed-second",
        "constructed-joined",
    ],
)
def test_m24_01_the_key_must_match_the_row_s_name(row_name: str, key: str | None) -> None:
    """Review round 1: which of `First` and `First Second` a row's `name`
    holds on Forever is not yet known, so both are taken and nothing else;
    from the client and from the book alike."""
    guid = "Player-1-0000000B"
    for c in (
        Client(rows=[_row(row_name, guid)], info={guid: "Tay Soulrend"}),
        Client(
            rows=[_row(row_name, guid)],
            players={"Tay-Soulrend": {"guid": guid}},
            info={ME: "Me Second"},
        ),
    ):
        assert match_keys(c) == ([key], None if key else 1)


@pytest.mark.parametrize(
    ("row_name", "answer", "key"),
    [
        # Accented letters are not blanks (Lua sees their UTF-8 bytes).
        ("Zoë", "Zoë Ånd", "Zoë-Ånd"),
        # A no-break space is not the one space.
        ("Tay", "Tay" + chr(0xA0) + "Soulrend", None),
    ],
    ids=["constructed-accented", "constructed-no-break-space"],
)
def test_m24_01_only_the_listed_blanks_split(row_name: str, answer: str, key: str | None) -> None:
    c = Client(rows=[_row(row_name, "Player-1-0000000B")], info={"Player-1-0000000B": answer})
    assert match_keys(c) == ([key], None if key else 1)
